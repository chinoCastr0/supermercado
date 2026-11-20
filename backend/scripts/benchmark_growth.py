"""Mediciones de crecimiento contra PostgreSQL DESCARTABLE (docs/VALIDACION_DESPLIEGUE.md).

Crea una base nueva por tamaño dentro de la instancia indicada en
TEST_POSTGRES_URL (exige TEST_POSTGRES_DISPOSABLE=1, loopback y nombre
*_disposable, igual que tests/conftest.py), la migra con la cadena Alembic,
carga datos sintéticos y la elimina al terminar. Nunca usar DATABASE_URL.

Uso, desde backend:
    python -m scripts.benchmark_growth 1000 20000 100000

Para cada tamaño N carga N productos, N pedidos (730 días, 2 % anulados) y N
ventas de 3 ítems (100 días). Mide lo que dispara cada pantalla: peticiones,
bytes de respuesta, sentencias SQL, mediana de 3 corridas y pico de memoria
Python (tracemalloc, una corrida extra). Para carteles e importación mide la
duración de la transacción y el tiempo con filas de productos bloqueadas.
"""
import json
import os
import random
import statistics
import sys
import time
import tracemalloc
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, insert, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

import app.models  # noqa: F401  Registra los modelos.
from app import permissions
from app.auth import AuthContext, get_auth_context
from app.database import get_db
from app.models.order import Order
from app.models.product import Product
from app.models.sale import Sale, SaleItem
from app.services import orders as order_service
from scripts.migrate_database import upgrade_database

ORG = "org_bench"
ADMIN = AuthContext("bench_admin", ORG, "org:admin", permissions.ALL)
TODAY = date(2026, 11, 6)  # viernes
SALES_DAY = date(2026, 11, 5)


def disposable_url():
    url = make_url(os.environ["TEST_POSTGRES_URL"])
    if (os.getenv("TEST_POSTGRES_DISPOSABLE") != "1" or url.host not in {"127.0.0.1", "localhost"}
            or not (url.database or "").endswith("_disposable")):
        raise SystemExit("Requiere TEST_POSTGRES_DISPOSABLE=1, loopback y base *_disposable")
    return url


def fresh_database(tag):
    url = disposable_url()
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    name = f"bench_{tag}_{uuid4().hex[:8]}"
    with admin.connect() as connection:
        assert connection.scalar(text("SELECT current_database()")) == url.database
        connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
    admin.dispose()
    engine = create_engine(url.set(database=name))
    upgrade_database(engine)
    return engine, name


def drop_database(engine, name):
    engine.dispose()
    admin = create_engine(disposable_url(), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.exec_driver_sql(f'DROP DATABASE "{name}" WITH (FORCE)')
    admin.dispose()


def seed(engine, n, rng_seed=7):
    """Datos sintéticos deterministas: 1/3 de carteles pendientes, 30 % de deudas."""
    rng = random.Random(rng_seed)
    now = datetime(2026, 11, 1, tzinfo=timezone.utc)
    words = ["Arroz", "Fideos", "Leche", "Yerba", "Aceite", "Azucar", "Harina", "Galletitas", "Cafe", "Te", "Jabon", "Detergente"]
    products, orders = [], []
    for i in range(n):
        printed = i % 3 != 0
        products.append(dict(organization_id=ORG, barcode=f"{7790000000000 + i}", name=f"{words[i % len(words)]} {i:06d}",
                             price=Decimal(rng.randint(100, 900000)) / 100, weight=Decimal(500), weight_unit="g",
                             revision=1, label_version=1, printed_label_version=1 if printed else None,
                             printed_at=now if printed else None, last_updated=now - timedelta(minutes=i)))
        order_date = TODAY - timedelta(days=rng.randint(0, 730))
        if order_date.weekday() == 6:
            order_date -= timedelta(days=1)
        expected = order_date + timedelta(days=rng.randint(0, 6))
        if expected.weekday() == 6:
            expected += timedelta(days=1)
        delivered = expected < TODAY - timedelta(days=3) or rng.random() < 0.3
        total = Decimal(rng.randint(10000, 5000000)) / 100
        cash = (total / 2).quantize(Decimal("0.01"))
        orders.append(dict(organization_id=ORG, supplier=f"Proveedor {i % 40}", supplier_key=f"proveedor {i % 40}",
                           total=total, order_date=order_date, original_expected_date=expected, expected_date=expected,
                           delivered=delivered, arrived_date=expected if delivered else None,
                           payment_status="paid" if rng.random() < 0.7 else "debt", payment_method="mixed",
                           cash_amount=cash, mp_amount=total - cash, billing="white" if i % 2 else "black", notes="",
                           reschedule_count=0, missed_closures=[], revision=1, cancelled_at=now if i % 50 == 0 else None))
    with engine.begin() as connection:
        for start in range(0, n, 5000):
            connection.execute(insert(Product.__table__), products[start:start + 5000])
            connection.execute(insert(Order.__table__), orders[start:start + 5000])
    days = [SALES_DAY - timedelta(days=k) for k in range(100)]
    with engine.begin() as connection:
        rows = [dict(organization_id=ORG, client_id=str(uuid4()), cashier="bench", date=days[i % 100],
                     created_at=now + timedelta(seconds=i), total=Decimal("300.00"), paid=Decimal("300.00"),
                     change=Decimal("0.00")) for i in range(n)]
        ids = []
        for start in range(0, n, 5000):
            result = connection.execute(insert(Sale.__table__).returning(Sale.__table__.c.id), rows[start:start + 5000])
            ids.extend(row[0] for row in result)
        items = []
        for sale_id in ids:
            items.extend(dict(organization_id=ORG, sale_id=sale_id, kind="manual", product_id=None, name=f"Item {k}",
                              barcode="", price=Decimal("100.00"), quantity=1, subtotal=Decimal("100.00")) for k in range(3))
            if len(items) >= 15000:
                connection.execute(insert(SaleItem.__table__), items)
                items = []
        if items:
            connection.execute(insert(SaleItem.__table__), items)
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql("VACUUM ANALYZE")


class Probe:
    """Cuenta sentencias y mide transacciones y tramos con FOR UPDATE."""

    def __init__(self, engine):
        self.reset()
        event.listen(engine, "before_cursor_execute", self._before)
        event.listen(engine, "commit", self._end)
        event.listen(engine, "rollback", self._end)

    def reset(self):
        self.statements, self.tx_start, self.lock_start, self.tx_ms, self.lock_ms = 0, {}, {}, [], []

    def _before(self, conn, cursor, statement, params, context, executemany):
        self.statements += 1
        key = id(conn.connection.dbapi_connection)
        self.tx_start.setdefault(key, time.perf_counter())
        if "FOR UPDATE" in statement:
            self.lock_start.setdefault(key, time.perf_counter())

    def _end(self, conn):
        key = id(conn.connection.dbapi_connection)
        now = time.perf_counter()
        if key in self.tx_start:
            self.tx_ms.append((now - self.tx_start.pop(key)) * 1000)
        if key in self.lock_start:
            self.lock_ms.append((now - self.lock_start.pop(key)) * 1000)


def client_for(engine):
    order_service.today = lambda: TODAY
    from app.api import cash_closures, labels, orders, products, sales
    api = FastAPI()
    for module in (products, labels, orders, sales, cash_closures):
        api.include_router(module.router)

    def session_per_request():
        with Session(engine) as db:
            yield db
    api.dependency_overrides[get_db] = session_per_request
    api.dependency_overrides[get_auth_context] = lambda: ADMIN
    return TestClient(api)


def measure(probe, scenario, repeats=3):
    times, statements, result = [], [], None
    for _ in range(repeats):
        probe.reset()
        started = time.perf_counter()
        result = scenario()
        times.append((time.perf_counter() - started) * 1000)
        statements.append(probe.statements)
    tracemalloc.start()
    scenario()
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {"ms": round(statistics.median(times), 1), "requests": result[0], "bytes": result[1],
            "statements": statements[-1], "peak_mib": round(peak / 2**20, 1)}


def get(client, *paths):
    def scenario():
        size = 0
        for path in paths:
            response = client.get(path)
            assert response.status_code == 200, response.text
            size += len(response.content)
        return len(paths), size
    return scenario


def run(n):
    engine, name = fresh_database(f"n{n}")
    try:
        seed(engine, n)
        probe = Probe(engine)
        client = client_for(engine)
        out = {
            # Pantalla de inventario: una página + indicadores (antes: todas las páginas de 500).
            "inventario_todos": measure(probe, get(client, "/products/page?page=1&page_size=10&sort=updated-desc")),
            "inventario_pendientes": measure(probe, get(client, "/products/page?page=1&page_size=10&sort=updated-desc&print_status=pending")),
            "inventario_pagina_500": measure(probe, get(client, f"/products/page?page={max(1, n // 20)}&page_size=10&sort=name")),
            "inventario_busqueda": measure(probe, get(client, "/products/page?page=1&page_size=10&sort=name&search=leche")),
            # Pedidos: mes visible + panel + proveedores (antes: activos + anulados completos + proveedores).
            "pedidos_pantalla": measure(probe, get(client, "/orders?expected_from=2026-11-01&expected_to=2026-11-30",
                                                   "/orders/summary", "/orders/suppliers")),
            "pedidos_anulados_p1": measure(probe, get(client, "/orders/cancelled?page=1&page_size=20")),
            "pedidos_informe_mes": measure(probe, get(client, "/orders/reports?period=month&date=2026-10-15",
                                                      "/orders/period?start=2026-10-01&end=2026-10-31&page=1&page_size=20")),
            "ventas_dia": measure(probe, get(client, f"/sales?date={SALES_DAY.isoformat()}&page=1&page_size=50")),
            "cierre_borrador": measure(probe, get(client, f"/cash-closures/{SALES_DAY.isoformat()}")),
        }
        with engine.connect() as connection:
            ids = list(connection.scalars(text("SELECT id FROM products ORDER BY id LIMIT 500")))
        probe.reset()
        started = time.perf_counter()
        response = client.post("/labels/generate", json={"product_ids": ids})
        assert response.status_code == 200, response.text
        out["carteles_500"] = {"ms": round((time.perf_counter() - started) * 1000, 1), "tx_ms": round(max(probe.tx_ms), 1),
                               "lock_ms": round(max(probe.lock_ms or [0]), 1), "bytes": len(response.content)}
        with engine.connect() as connection:
            existing = list(connection.execute(text("SELECT barcode, price FROM products ORDER BY id DESC LIMIT 2500")))
        lines = ["barcode,name,price"] + [f"{barcode},X,{price + 1}" for barcode, price in existing]
        lines += [f"99{k:011d},Nuevo {k},123.45" for k in range(5000 - len(existing))]
        probe.reset()
        started = time.perf_counter()
        response = client.post("/products/import", files={"file": ("p.csv", "\n".join(lines).encode(), "text/csv")})
        assert response.status_code == 200, response.text
        out["importacion_5000"] = {"ms": round((time.perf_counter() - started) * 1000, 1), "tx_ms": round(max(probe.tx_ms), 1),
                                   "lock_ms": round(max(probe.lock_ms or [0]), 1)}
        out["explain"] = explain(engine)
        return out
    finally:
        drop_database(engine, name)


def explain(engine):
    """Planes reales de las consultas que justifican los índices (primera línea relevante)."""
    queries = {
        "products_page_updated": "SELECT id FROM products WHERE organization_id = :org ORDER BY last_updated DESC, id DESC LIMIT 10",
        "products_pending_count": ("SELECT count(id) FROM products WHERE organization_id = :org AND (printed_at IS NULL "
                                   "OR printed_label_version IS NULL OR printed_label_version <> label_version)"),
        "orders_pending_overdue": ("SELECT id FROM orders WHERE organization_id = :org AND cancelled_at IS NULL "
                                   "AND delivered IS false AND expected_date < :day"),
        "sales_day_page": ("SELECT id FROM sales WHERE organization_id = :org AND date = :sday "
                           "ORDER BY created_at DESC, id DESC LIMIT 50"),
    }
    plans = {}
    with engine.connect() as connection:
        for key, sql in queries.items():
            lines = list(connection.scalars(text("EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF, SUMMARY ON) " + sql),
                                            {"org": ORG, "day": TODAY, "sday": SALES_DAY}))
            plans[key] = [line.strip() for line in lines if "Scan" in line or "Execution Time" in line]
    return plans


if __name__ == "__main__":
    for size in [int(value) for value in sys.argv[1:]] or [1000]:
        print(size, json.dumps(run(size), ensure_ascii=False), flush=True)
