"""Carteles e importaciones concurrentes con sesiones PostgreSQL reales.

Requiere la base descartable de conftest.pg_engine; sin ella se omite.
Cada petición usa su propia Session/conexión. Los intercalados se fuerzan con
bloqueos retenidos por otra conexión y con pausas en puntos exactos (después
del primer bloque de FOR UPDATE), y se verifica en pg_stat_activity que una
sesión realmente espera antes de liberar la otra.
"""
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event, insert, text
from sqlalchemy.orm import Session

from app import permissions
from app.api import labels, products
from app.auth import AuthContext, get_auth_context
from app.database import get_db
from app.models.product import Product
from scripts.migrate_database import upgrade_database
from test_concurrency_postgres import held, waiting_on_locks

ORG = "org_a"
ADMIN = AuthContext("admin", ORG, "org:admin", permissions.ALL)


@pytest.fixture
def pg(pg_engine):
    upgrade_database(pg_engine)
    api = FastAPI()
    api.include_router(products.router)
    api.include_router(labels.router)

    def session_per_request():
        with Session(pg_engine) as db:
            # Si algo bloqueara de más, la prueba falla en lugar de colgarse.
            db.execute(text("SET lock_timeout = '120s'"))
            db.commit()
            yield db
    api.dependency_overrides[get_db] = session_per_request
    api.dependency_overrides[get_auth_context] = lambda: ADMIN
    yield api, pg_engine


def seed(engine, count):
    with engine.begin() as connection:
        connection.execute(insert(Product.__table__), [dict(
            organization_id=ORG, barcode=f"{1000 + index}", name=f"Producto {index}", price=Decimal("100.00"),
            revision=1, label_version=1) for index in range(count)])
        return list(connection.scalars(text("SELECT id FROM products ORDER BY id")))


def csv(barcodes, price):
    return ("barcode,name,price\n" + "\n".join(f"{barcode},X,{price}" for barcode in barcodes)).encode()


def import_file(api, content, name="p.csv"):
    with TestClient(api) as client:
        return client.post("/products/import", files={"file": (name, content, "text/csv")})


def test_generation_does_not_wait_for_product_locks_and_commits_before_render(pg, monkeypatch):
    api, engine = pg
    ids = seed(engine, 3)
    rendering, release = threading.Event(), threading.Event()
    original = labels.build_labels_pdf

    def slow_render(snapshots):
        rendering.set()
        assert release.wait(15), "La prueba no liberó el render"
        return original(snapshots)
    monkeypatch.setattr(labels, "build_labels_pdf", slow_render)
    # Otra transacción retiene un producto: antes, generar esperaba este bloqueo.
    with held(engine, "SELECT id FROM products WHERE id = :id FOR UPDATE", {"id": ids[0]}):
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(lambda: TestClient(api).post("/labels/generate", json={"product_ids": ids}))
            assert rendering.wait(15), "La generación esperó el bloqueo del producto"
            # Durante el render: el lote ya está confirmado y nada bloquea productos.
            with engine.connect() as connection:
                assert connection.scalar(text("SELECT count(*) FROM print_batch_items")) == 3
                assert connection.scalar(text("""SELECT count(*) FROM pg_locks l JOIN pg_class c ON c.oid = l.relation
                    WHERE c.relname = 'products' AND l.mode = 'RowShareLock'
                    AND l.pid <> pg_backend_pid()""")) <= 1  # sólo la conexión que retiene la fila
            release.set()
            response = future.result(timeout=30)
    assert response.status_code == 200, response.text
    assert response.headers["X-Print-Product-Count"] == "3"


def test_price_change_during_render_never_confirms_new_version(pg, monkeypatch):
    api, engine = pg
    ids = seed(engine, 2)
    rendering, release = threading.Event(), threading.Event()
    original = labels.build_labels_pdf

    def slow_render(snapshots):
        rendering.set()
        assert release.wait(15)
        return original(snapshots)
    monkeypatch.setattr(labels, "build_labels_pdf", slow_render)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(lambda: TestClient(api).post("/labels/generate", json={"product_ids": ids}))
        assert rendering.wait(15)
        with TestClient(api) as client:  # La edición no espera al render.
            edited = client.put(f"/products/{ids[0]}", json={"price": "150.00", "expected_revision": 1})
        assert edited.status_code == 200, edited.text
        release.set()
        generated = future.result(timeout=30)
    with TestClient(api) as client:
        confirmed = client.post(f"/labels/batches/{generated.headers['X-Print-Batch-Id']}/confirm").json()
    assert confirmed["marked_count"] == 1 and confirmed["stale_product_ids"] == [ids[0]]


def test_batch_confirmation_waits_for_in_flight_edit_and_rejects_new_version(pg):
    api, engine = pg
    ids = seed(engine, 2)
    with TestClient(api) as client:
        batch = client.post("/labels/generate", json={"product_ids": ids}).headers["X-Print-Batch-Id"]
    with engine.connect() as writer:
        # Edición en curso: bloquea la fila y cambia la versión antes de confirmar.
        writer.execute(text("UPDATE products SET label_version = label_version + 1, revision = revision + 1 WHERE id = :id"),
                       {"id": ids[1]})
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(lambda: TestClient(api).post(f"/labels/batches/{batch}/confirm"))
            waiting_on_locks(engine, 1)  # La confirmación espera la fila (antes leía sin bloqueo).
            writer.commit()
            confirmed = future.result(timeout=30).json()
    assert confirmed["marked_count"] == 1 and confirmed["stale_product_ids"] == [ids[1]]
    with engine.connect() as connection:
        printed = dict(connection.execute(text("SELECT id, printed_label_version FROM products")).all())
    assert printed == {ids[0]: 1, ids[1]: None}


class PauseAfterFirstLock:
    """Pausa la primera petición que ejecuta SELECT ... FOR UPDATE, justo después.

    La segunda operación se lanza recién cuando la primera ya está pausada, así
    que el primer FOR UPDATE observado es siempre el de la primera."""

    def __init__(self, engine):
        self.locked, self.release = threading.Event(), threading.Event()
        self.engine = engine
        self.guard = threading.Lock()
        event.listen(engine, "after_cursor_execute", self)

    def __call__(self, conn, cursor, statement, params, context, executemany):
        if "FOR UPDATE" not in statement:
            return
        with self.guard:
            first = not self.locked.is_set()
            self.locked.set()
        if first:
            assert self.release.wait(20), "La prueba no liberó la pausa"

    def remove(self):
        event.remove(self.engine, "after_cursor_execute", self)


def legacy_lock_existing_by_barcode(db, organization_id, barcodes):
    """Estrategia anterior (para el control negativo): bloques en orden del archivo, sin ORDER BY."""
    locked = {}
    for start in range(0, len(barcodes), products.IMPORT_QUERY_BATCH_SIZE):
        chunk = barcodes[start:start + products.IMPORT_QUERY_BATCH_SIZE]
        rows = db.scalars(db.select(Product).where(Product.organization_id == organization_id,
                                                   Product.barcode.in_(chunk)).with_for_update()).all()
        locked.update({row.barcode: row for row in rows})
    return locked


def run_crossed_imports(api, engine, low, high):
    """A importa [low, high] y B [high, low]; A se pausa tras bloquear su primer bloque."""
    pause = PauseAfterFirstLock(engine)
    try:
        with ThreadPoolExecutor(1, thread_name_prefix="import-a") as pool_a, \
                ThreadPoolExecutor(1, thread_name_prefix="import-b") as pool_b:
            first = pool_a.submit(import_file, api, csv(low + high, "110.00"))
            assert pause.locked.wait(20)
            second = pool_b.submit(import_file, api, csv(high + low, "120.00"))
            waiting_on_locks(engine, 1)  # B ya espera una fila que retiene A.
            pause.release.set()
            return first.result(timeout=60), second.result(timeout=60)
    finally:
        pause.release.set()
        pause.remove()


def price_history(engine):
    with engine.connect() as connection:
        return connection.execute(text(
            "SELECT new_price, count(*) FROM product_price_changes GROUP BY new_price ORDER BY new_price")).all()


def test_crossed_imports_do_not_deadlock_with_global_id_order(pg):
    api, engine = pg
    seed(engine, 1000)
    low = [str(1000 + index) for index in range(500)]
    high = [str(1500 + index) for index in range(500)]
    first, second = run_crossed_imports(api, engine, low, high)
    assert (first.status_code, second.status_code) == (200, 200), (first.text, second.text)
    assert first.json()["price_updated_count"] == 1000 and second.json()["price_updated_count"] == 1000
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(DISTINCT price) FROM products")) == 1
        assert connection.scalar(text("SELECT min(price) FROM products")) == Decimal("120.00")
    assert price_history(engine) == [(Decimal("110.00"), 1000), (Decimal("120.00"), 1000)]


def test_legacy_lock_order_deadlocks_and_loser_is_rolled_back_atomically(pg, monkeypatch):
    """Control negativo: con el orden anterior la carrera produce 40P01; se traduce
    en 409 lock_conflict sin cambios parciales, y el ganador queda completo."""
    api, engine = pg
    seed(engine, 1000)
    monkeypatch.setattr(products, "_lock_existing_by_barcode", legacy_lock_existing_by_barcode)
    low = [str(1000 + index) for index in range(500)]
    high = [str(1500 + index) for index in range(500)]
    first, second = run_crossed_imports(api, engine, low, high)
    statuses = sorted([first.status_code, second.status_code])
    assert statuses == [200, 409], (first.text, second.text)
    loser = first if first.status_code == 409 else second
    detail = loser.json()["detail"]
    assert detail["code"] == "lock_conflict" and detail["sqlstate"] == "40P01" and detail["retryable"] is True
    winner_price = Decimal("110.00") if first.status_code == 200 else Decimal("120.00")
    with engine.connect() as connection:
        assert connection.execute(text("SELECT DISTINCT price FROM products")).scalars().all() == [winner_price]
    assert price_history(engine) == [(winner_price, 1000)]


def test_bulk_price_and_import_share_lock_order(pg):
    api, engine = pg
    ids = seed(engine, 1000)
    pause = PauseAfterFirstLock(engine)
    reversed_barcodes = [str(1000 + index) for index in reversed(range(1000))]
    try:
        with ThreadPoolExecutor(1, thread_name_prefix="import-a") as pool_a, \
                ThreadPoolExecutor(1, thread_name_prefix="bulk-b") as pool_b:
            imported = pool_a.submit(import_file, api, csv(reversed_barcodes, "130.00"))
            assert pause.locked.wait(20)
            bulk = pool_b.submit(lambda: TestClient(api).put("/products/bulk-price", json={
                "price": "90.00", "products": [{"id": product_id, "expected_revision": 1} for product_id in ids]}))
            waiting_on_locks(engine, 1)
            pause.release.set()
            try:
                imported, bulk = imported.result(timeout=240), bulk.result(timeout=240)
            except Exception:
                with engine.connect() as probe:
                    print("Sesiones al vencer:", probe.execute(text("SELECT pid, state, wait_event_type, left(query, 120) FROM pg_stat_activity WHERE datname = current_database()")).all())
                raise
    finally:
        pause.release.set()
        pause.remove()
    assert imported.status_code == 200, imported.text
    # Sin interbloqueo: el masivo espera y detecta revisiones nuevas (409 optimista, atómico).
    assert bulk.status_code == 409 and "conflicts" in bulk.json()["detail"]
    with engine.connect() as connection:
        assert connection.execute(text("SELECT DISTINCT price FROM products")).scalars().all() == [Decimal("130.00")]
