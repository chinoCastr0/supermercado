"""Lecturas en transacciones READ ONLY y simultaneidad real con escrituras."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Event

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api import orders as api
from app.database import get_db
from app.services import orders as service
from test_concurrency_postgres import pg_api, create_order_body, client, held, LOCK_ORDER


WINDOW = "/orders?expected_from=2026-10-01&expected_to=2026-11-30"
PATHS = [WINDOW, "/orders/summary", "/orders/cancelled", "/orders/period?start=2026-10-12&end=2026-10-17",
         "/orders/reports?period=week&date=2026-10-17", "/orders/reports?period=month&date=2026-10-01"]


def first_order(path, body):
    """El pedido de la prueba según la forma de cada lectura."""
    if path == WINDOW:
        return body[0]
    if path == "/orders/summary":
        return body["due"][0]
    if "reports" in path:
        return body["missed"][0]["orders"][0]
    return body["items"][0]


def test_gets_read_only_even_while_row_is_locked_by_writer(pg_api, monkeypatch):
    app, engine = pg_api
    with client(app) as c:
        row = c.post("/orders", json=create_order_body()).json()
    monkeypatch.setattr(service, "today", lambda: date(2026, 10, 26))
    def read_only_session():
        with Session(engine) as db:
            db.execute(text("SET TRANSACTION READ ONLY"))
            db.execute(text("SET LOCAL statement_timeout = '2s'"))
            yield db
    app.dependency_overrides[get_db] = read_only_session
    with engine.connect() as connection:
        before = connection.execute(text("SELECT * FROM orders ORDER BY id")).mappings().all()
    with held(engine, LOCK_ORDER, {"id": row["id"]}):
        with client(app) as c:
            for _ in range(2):
                for path in PATHS:
                    response = c.get(path)
                    assert response.status_code == 200, response.text
                    if path == WINDOW:
                        assert response.json()[0]["reschedule_count"] == 7
    with engine.connect() as connection:
        assert connection.execute(text("SELECT * FROM orders ORDER BY id")).mappings().all() == before


@pytest.mark.parametrize("path", [p for p in PATHS if p != "/orders/cancelled"])
@pytest.mark.parametrize("receive", [True, False])
def test_open_read_transaction_does_not_block_receipt_or_edit(pg_api, monkeypatch, path, receive):
    app, engine = pg_api
    with client(app) as c:
        row = c.post("/orders", json=create_order_body()).json()
    monkeypatch.setattr(service, "today", lambda: date(2026, 10, 26))
    loaded, release = Event(), Event()
    original = api.project_rows
    def paused_reads(*args):
        result = original(*args)
        loaded.set()
        assert release.wait(10), "La prueba no liberó la lectura"
        return result
    monkeypatch.setattr(api, "project_rows", paused_reads)
    def read():
        with client(app) as c:
            return c.get(path)
    def write():
        with client(app) as c:
            if receive:
                return c.patch(f'/orders/{row["id"]}/delivery', json={"delivered": True, "expected_revision": 1})
            return c.put(f'/orders/{row["id"]}', json={
                "supplier": "Editado", "total": "200.00", "order_date": "2026-10-16",
                "expected_date": "2026-10-26", "billing": "white", "expected_revision": 1,
            })
    with ThreadPoolExecutor(2) as pool:
        reading = pool.submit(read)
        try:
            assert loaded.wait(5)
            # La transacción de lectura sigue abierta; la escritura debe terminar.
            written = pool.submit(write).result(timeout=5)
            assert written.status_code == 200, written.text
        finally:
            release.set()
        response = reading.result(timeout=5)
    assert response.status_code == 200
    snapshot = first_order(path, response.json())
    assert snapshot["revision"] == 1 and snapshot["delivered"] is False
    assert snapshot["total"] == "100.00"  # copia coherente aunque la escritura termine
    monkeypatch.setattr(api, "project_rows", original)
    with client(app) as c:
        latest = c.get(WINDOW).json()[0]
    assert latest["revision"] == 2
    assert latest["delivered"] if receive else latest["total"] == "200.00"
