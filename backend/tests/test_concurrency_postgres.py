"""Carreras reales de pedidos y cierres con sesiones PostgreSQL independientes.

Cada petición HTTP usa su propia Session/conexión. Para que el intercalado sea
determinista, una conexión adicional retiene la fila (o la clave única); las
peticiones se encolan de a una (la siguiente parte cuando la anterior ya espera
el lock, y PostgreSQL atiende esa cola en orden) y se libera el lock cuando
todas esperan. Así se prueban ambos órdenes, no el que salga por azar.
Requiere la base descartable de conftest.pg_engine; sin ella se omite.
"""
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import FastAPI, Header
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import permissions
from app.api.cash_closures import router as closures_router
from app.api.orders import router as orders_router
from app.api.sales import router as sales_router
from app.auth import AuthContext, get_auth_context
from app.database import get_db
from app.services import orders as service
from scripts.migrate_database import upgrade_database

DAY = "2026-10-17"
ADMIN = AuthContext("admin", "org_a", "org:admin", permissions.ALL)
LOCK_ORDER = "SELECT id FROM orders WHERE id = :id FOR UPDATE"
LOCK_CLOSURE = "SELECT id FROM cash_closures WHERE organization_id = 'org_a' AND date = :day FOR UPDATE"


@pytest.fixture
def pg_api(pg_engine, monkeypatch):
    upgrade_database(pg_engine)  # Esquema real de la cadena Alembic, incluida 0007.
    monkeypatch.setattr(service, "today", lambda: date(2026, 10, 17))
    app = FastAPI()
    for router in (orders_router, closures_router, sales_router):
        app.include_router(router)

    def session_per_request():
        db = Session(pg_engine)
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = session_per_request
    app.dependency_overrides[get_auth_context] = lambda: ADMIN
    yield app, pg_engine


def client(app):
    return TestClient(app)


def waiting_on_locks(engine, expected, timeout=15):
    """Espera a que `expected` backends de esta base estén bloqueados por un lock."""
    with engine.connect() as probe:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            count = probe.scalar(text("""
                SELECT count(*) FROM pg_stat_activity
                WHERE datname = current_database() AND wait_event_type = 'Lock'
            """))
            probe.rollback()
            if count >= expected:
                return
            time.sleep(0.05)
    raise AssertionError(f"No hubo {expected} sesiones esperando el lock")


@contextmanager
def held(engine, sql, params):
    """Conexión independiente que retiene un lock hasta salir del bloque."""
    connection = engine.connect()
    transaction = connection.begin()
    connection.execute(text(sql), params)
    try:
        yield
    finally:
        transaction.rollback()
        connection.close()


def race(app, engine, lock_sql, lock_params, *calls):
    """Encola las llamadas en el orden dado detrás del lock y luego lo libera."""
    with ThreadPoolExecutor(len(calls)) as pool:
        futures = []
        with held(engine, lock_sql, lock_params):
            for position, call in enumerate(calls, start=1):
                futures.append(pool.submit(call, client(app)))
                waiting_on_locks(engine, position)
        return [future.result(timeout=30) for future in futures]


def order_body(**changes):
    return {"supplier": "Proveedor", "total": "100.00", "order_date": "2026-10-16",
            "expected_date": DAY, "billing": "white", **changes}


def create_order_body(**changes):
    return {"client_id": str(uuid4()), **order_body(**changes)}


@pytest.mark.parametrize("different", [False, True])
def test_simultaneous_order_creation(pg_api, different):
    app, engine = pg_api
    payload = create_order_body()
    other = {**payload, "notes": "diferente"} if different else payload
    responses = race(app, engine, "LOCK TABLE order_creations IN SHARE MODE", {},
                     lambda c: c.post("/orders", json=payload),
                     lambda c: c.post("/orders", json=other))
    assert sorted(r.status_code for r in responses) == ([201, 409] if different else [201, 201])
    if different:
        assert next(r for r in responses if r.status_code == 409).json()["detail"]["code"] == "idempotency_conflict"
    else:
        assert responses[0].json()["id"] == responses[1].json()["id"]
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM orders")) == 1
        assert connection.scalar(text("SELECT count(*) FROM order_creations")) == 1
    with client(app) as c:
        winner = next(r.json() for r in responses if r.status_code == 201)
        winning_payload = payload if winner["notes"] == "" else other
        assert c.post("/orders", json=winning_payload).json()["id"] == winner["id"]
        assert c.post("/orders", json={**payload, "client_id": str(uuid4())}).json()["id"] != winner["id"]


def test_concurrent_creation_key_is_scoped_to_organization(pg_api):
    app, engine = pg_api
    def identity(x_test_org: str = Header()):
        return AuthContext("admin", x_test_org, "org:admin", permissions.ALL)
    app.dependency_overrides[get_auth_context] = identity
    payload = create_order_body()
    responses = race(app, engine, "LOCK TABLE order_creations IN SHARE MODE", {},
                     lambda c: c.post("/orders", json=payload, headers={"x-test-org": "org_a"}),
                     lambda c: c.post("/orders", json={**payload, "notes": "B"}, headers={"x-test-org": "org_b"}))
    assert [r.status_code for r in responses] == [201, 201]
    assert responses[0].json()["id"] != responses[1].json()["id"]
    with client(app) as c:
        for org, response, notes in zip(("org_a", "org_b"), responses, ("", "B"), strict=True):
            retry = c.post("/orders", json={**payload, "notes": notes}, headers={"x-test-org": org})
            assert retry.json()["id"] == response.json()["id"]
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM orders")) == 2


def amounts(cash, revision):
    return {"amounts": {"cash": [cash, "0.00"], "transfers": ["0.00"], "posnet": ["0.00"], "orders": ["0.00"]},
            "expected_revision": revision}


def closure_row(engine):
    with engine.connect() as connection:
        return connection.execute(text(
            "SELECT amounts, total, status, revision, confirmed_at, sales_total FROM cash_closures"
        )).mappings().one()


def order_row(engine):
    with engine.connect() as connection:
        return connection.execute(text("SELECT total, notes, delivered, revision FROM orders")).one()


def test_two_sessions_edit_same_order(pg_api):
    app, engine = pg_api
    order = client(app).post("/orders", json=create_order_body()).json()
    path = f"/orders/{order['id']}"
    # Ambos operadores leyeron la revisión 1 en sesiones distintas.
    assert [client(app).get("/orders?expected_from=2026-10-01&expected_to=2026-11-30").json()[0]["revision"] for _ in range(2)] == [1, 1]
    first, second = race(app, engine, LOCK_ORDER, {"id": order["id"]},
                         lambda c: c.put(path, json=order_body(total="200.00", notes="A", expected_revision=1)),
                         lambda c: c.put(path, json=order_body(total="300.00", notes="B", expected_revision=1)))
    assert (first.status_code, second.status_code) == (200, 409)
    detail = second.json()["detail"]
    assert detail["code"] == "revision_conflict" and detail["current"] == first.json()
    row = order_row(engine)
    assert (row.total, row.notes, row.revision) == (Decimal("200.00"), "A", 2)


@pytest.mark.parametrize("delivery_first", [True, False])
def test_delivery_and_edit_of_same_order_do_not_lose_updates(pg_api, delivery_first):
    app, engine = pg_api
    order = client(app).post("/orders", json=create_order_body()).json()
    path = f"/orders/{order['id']}"
    deliver = lambda c: c.patch(path + "/delivery", json={"delivered": True, "expected_revision": 1})
    edit = lambda c: c.put(path, json=order_body(notes="editado", expected_revision=1))
    calls = (deliver, edit) if delivery_first else (edit, deliver)
    first, second = race(app, engine, LOCK_ORDER, {"id": order["id"]}, *calls)
    assert (first.status_code, second.status_code) == (200, 409)
    row = order_row(engine)
    # Gana exactamente una escritura completa; la otra no revierte ni mezcla.
    assert (row.delivered, row.notes, row.revision) == ((True, "", 2) if delivery_first else (False, "editado", 2))


def test_stale_delete_does_not_remove_newer_edit(pg_api):
    app, engine = pg_api
    order = client(app).post("/orders", json=create_order_body()).json()
    path = f"/orders/{order['id']}"
    edit, delete = race(app, engine, LOCK_ORDER, {"id": order["id"]},
                        lambda c: c.put(path, json=order_body(notes="nuevo", expected_revision=1)),
                        lambda c: c.delete(path + "?expected_revision=1"))
    assert (edit.status_code, delete.status_code) == (200, 409)
    assert order_row(engine).notes == "nuevo"


def test_two_sessions_edit_same_closure(pg_api):
    app, engine = pg_api
    path = f"/cash-closures/{DAY}"
    assert client(app).put(path, json=amounts("1.00", 0)).json()["revision"] == 1
    first, second = race(app, engine, LOCK_CLOSURE, {"day": DAY},
                         lambda c: c.put(path, json=amounts("2.00", 1)),
                         lambda c: c.put(path, json=amounts("3.00", 1)))
    assert (first.status_code, second.status_code) == (200, 409)
    assert second.json()["detail"]["current"]["amounts"]["cash"][0] == "2.00"
    row = closure_row(engine)
    assert (row["amounts"]["cash"][0], row["revision"], row["status"]) == ("2.00", 2, "draft")


def test_two_sessions_create_same_closure(pg_api):
    app, engine = pg_api
    path = f"/cash-closures/{DAY}"
    # Un INSERT sin confirmar retiene la clave única (organización, fecha):
    # ambas peticiones ven "no existe" y esperan en su propio INSERT.
    insert = """INSERT INTO cash_closures(organization_id, date, amounts, total, sales_total, status)
                VALUES ('org_a', :day, '{}', 0, 0, 'draft')"""
    first, second = race(app, engine, insert, {"day": DAY},
                         lambda c: c.put(path, json=amounts("2.00", 0)),
                         lambda c: c.put(path, json=amounts("3.00", 0)))
    # Unique-index waiters can race again after the held INSERT rolls back.
    # Arrival order does not guarantee which INSERT wins the uniqueness check.
    assert sorted([first.status_code, second.status_code]) == [200, 409]
    winner, loser = (first, second) if first.status_code == 200 else (second, first)
    expected = "2.00" if first.status_code == 200 else "3.00"
    detail = loser.json()["detail"]
    assert winner.json()["amounts"]["cash"][0] == expected
    assert detail["code"] == "revision_conflict" and detail["current"]["amounts"]["cash"][0] == expected
    row = closure_row(engine)
    assert (row["revision"], row["amounts"]["cash"][0]) == (1, expected)


def sale_day(app):
    sale = {"client_id": str(uuid4()), "items": [{"kind": "manual", "name": "Pan", "price": "5.00", "quantity": 1}]}
    created = client(app).post("/sales", json=sale)
    assert created.status_code == 201
    return created.json()["date"]  # Fecha civil del servidor para ventas.


def test_change_between_save_and_confirm_sequential(pg_api):
    app, engine = pg_api
    day = sale_day(app)
    path = f"/cash-closures/{day}"
    reviewer, other = client(app), client(app)
    assert reviewer.put(path, json=amounts("1.00", 0)).status_code == 200
    assert other.put(path, json=amounts("9.00", 1)).status_code == 200
    stale = reviewer.post(path + "/confirm", json=amounts("1.00", 1))
    assert stale.status_code == 409
    assert stale.json()["detail"]["current"]["amounts"]["cash"][0] == "9.00"
    row = closure_row(engine)
    assert (row["status"], row["amounts"]["cash"][0], row["revision"]) == ("draft", "9.00", 2)


@pytest.mark.parametrize("confirm_first", [True, False])
def test_change_between_save_and_confirm_concurrent(pg_api, confirm_first):
    app, engine = pg_api
    day = sale_day(app)
    path = f"/cash-closures/{day}"
    assert client(app).put(path, json=amounts("1.00", 0)).status_code == 200
    confirm = lambda c: c.post(path + "/confirm", json=amounts("5.00", 1))
    save = lambda c: c.put(path, json=amounts("7.00", 1))
    first, second = race(app, engine, LOCK_CLOSURE, {"day": day}, *((confirm, save) if confirm_first else (save, confirm)))
    assert (first.status_code, second.status_code) == (200, 409)
    row = closure_row(engine)
    assert row["revision"] == 2
    if confirm_first:
        # Lo confirmado es exactamente lo revisado, con la foto de ventas de ese momento.
        assert (row["status"], row["amounts"]["cash"][0], row["total"], row["sales_total"]) == (
            "confirmed", "5.00", Decimal("5.00"), Decimal("5.00"))
        sale_day(app)  # Venta posterior: no altera la foto confirmada.
        after = client(app).get(path).json()
        assert (after["sales_total"], after["difference"]) == ("5.00", "0.00")
    else:
        assert (row["status"], row["amounts"]["cash"][0], row["confirmed_at"]) == ("draft", "7.00", None)


@pytest.mark.parametrize("reopen_first", [True, False])
def test_concurrent_confirm_and_reopen(pg_api, reopen_first):
    app, engine = pg_api
    path = f"/cash-closures/{DAY}"
    setup = client(app)
    assert setup.put(path, json=amounts("1.00", 0)).status_code == 200
    assert setup.post(path + "/confirm", json=amounts("1.00", 1)).json()["revision"] == 2
    # Un admin reabre lo confirmado (rev 2) mientras otra pestaña, con el borrador
    # viejo (rev 1) y otros importes, intenta confirmar.
    reopen = lambda c: c.post(path + "/reopen", json={"expected_revision": 2})
    confirm = lambda c: c.post(path + "/confirm", json=amounts("8.00", 1))
    first, second = race(app, engine, LOCK_CLOSURE, {"day": DAY}, *((reopen, confirm) if reopen_first else (confirm, reopen)))
    statuses = {"reopen": (first if reopen_first else second).status_code,
                "confirm": (second if reopen_first else first).status_code}
    assert statuses == {"reopen": 200, "confirm": 409}
    row = closure_row(engine)
    assert (row["status"], row["revision"], row["amounts"]["cash"][0], row["confirmed_at"]) == ("draft", 3, "1.00", None)


def test_concurrent_reopens_and_confirm_after_reopen(pg_api):
    app, engine = pg_api
    path = f"/cash-closures/{DAY}"
    setup = client(app)
    assert setup.put(path, json=amounts("1.00", 0)).status_code == 200
    assert setup.post(path + "/confirm", json=amounts("1.00", 1)).json()["revision"] == 2
    # Dos reaperturas simultáneas de la misma revisión: una sola transición.
    first, second = race(app, engine, LOCK_CLOSURE, {"day": DAY},
                         lambda c: c.post(path + "/reopen", json={"expected_revision": 2}),
                         lambda c: c.post(path + "/reopen", json={"expected_revision": 2}))
    assert (first.status_code, second.status_code) == (200, 200)
    assert first.json()["revision"] == second.json()["revision"] == 3
    # Confirmar la revisión reabierta, y luego una reapertura vieja: no reabre lo nuevo.
    confirm, stale_reopen = race(app, engine, LOCK_CLOSURE, {"day": DAY},
                                 lambda c: c.post(path + "/confirm", json=amounts("2.00", 3)),
                                 lambda c: c.post(path + "/reopen", json={"expected_revision": 2}))
    assert (confirm.status_code, stale_reopen.status_code) == (200, 409)
    row = closure_row(engine)
    assert (row["status"], row["revision"], row["amounts"]["cash"][0]) == ("confirmed", 4, "2.00")
