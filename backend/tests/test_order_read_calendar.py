"""Lecturas puras, reloj controlado y conservación de cierres semanales."""
from datetime import date
from sqlalchemy import event, select
import pytest

from app.auth import AuthContext
from app.models.order import Order
from test_orders import api, body, create

# Ventana obligatoria del calendario (máximo 62 días) que cubre las fechas de estas pruebas.
ORDERS = "/orders?expected_from=2026-10-01&expected_to=2026-12-01"


def snapshot(db):
    return [dict(row) for row in db.execute(select(Order.__table__).order_by(Order.id)).mappings()]


def test_gets_only_select_and_never_commit_or_dirty_the_session(api):
    client, db, _, clock = api
    create(client)
    before = snapshot(db)
    clock["day"] = date(2026, 10, 26)
    statements, commits = [], []
    def capture(conn, cursor, statement, parameters, context, many):
        statements.append(statement.upper())
    def commit(session):
        commits.append(True)
    event.listen(db.bind, "before_cursor_execute", capture)
    event.listen(db, "after_commit", commit)
    try:
        for _ in range(3):
            assert client.get(ORDERS).json()[0]["reschedule_count"] == 7
            for period in ("week", "month"):
                response = client.get(f"/orders/reports?period={period}&date=2026-10-20")
                assert response.status_code == 200
        assert statements and all(sql.lstrip().startswith("SELECT") and "FOR UPDATE" not in sql for sql in statements)
        assert not commits and not db.dirty and not db.new and not db.deleted
        assert snapshot(db) == before
    finally:
        event.remove(db.bind, "before_cursor_execute", capture)
        event.remove(db, "after_commit", commit)


def test_time_projection_then_receipt_preserves_historical_alerts(api):
    client, db, _, clock = api
    order = create(client)
    before = snapshot(db)
    for day, expected, count in [(18, "2026-10-19", 1), (19, "2026-10-19", 1), (20, "2026-10-20", 2), (25, "2026-10-26", 7)]:
        clock["day"] = date(2026, 10, day)
        current = client.get(ORDERS).json()[0]
        assert (current["expected_date"], current["reschedule_count"]) == (expected, count)
        assert current["original_expected_date"] == "2026-10-17" and current["revision"] == 1
        assert snapshot(db) == before
    clock["day"] = date(2026, 10, 26)
    response = client.patch(f'/orders/{order["id"]}/delivery', json={"delivered": True, "expected_revision": 1})
    assert response.status_code == 200
    stored = snapshot(db)[0]
    assert stored["missed_closures"] == ["2026-10-17", "2026-10-24"]
    assert stored["reschedule_count"] == 7 and stored["arrived_date"] == date(2026, 10, 26)
    clock["day"] = date(2026, 12, 1)
    report = client.get("/orders/reports?period=month&date=2026-10-01").json()
    assert [alert["closing"] for alert in report["missed"]] == ["2026-10-17", "2026-10-24"]
    assert all(alert["orders"][0]["reschedule_count"] == 7 for alert in report["missed"])
    assert snapshot(db)[0] == stored


@pytest.mark.parametrize("read_first", [False, True])
def test_edit_materializes_alerts_before_replacing_calendar(api, read_first):
    client, db, _, clock = api
    order = create(client)
    clock["day"] = date(2026, 10, 26)
    if read_first:
        assert client.get(ORDERS).status_code == 200
    edited = client.put(f'/orders/{order["id"]}', json=body(expected_date="2026-11-03", expected_revision=1))
    assert edited.status_code == 200
    stored = snapshot(db)[0]
    assert stored["reschedule_count"] == 8  # siete automáticas + una manual
    assert stored["missed_closures"] == ["2026-10-17", "2026-10-24"]
    assert stored["original_expected_date"] == date(2026, 10, 17)
    clock["day"] = date(2026, 11, 2)
    historical = client.get("/orders/reports?period=week&date=2026-10-19").json()
    assert historical["total"] == "0.00"  # compra fuera de la semana
    assert [a["closing"] for a in historical["missed"]] == ["2026-10-24"]
    assert historical["missed"][0]["orders"][0]["id"] == order["id"]
    assert client.get("/orders/reports?period=month&date=2026-11-01").json()["missed"] == []
    assert snapshot(db)[0] == stored
    assert client.delete(f'/orders/{order["id"]}?expected_revision=2').status_code == 204
    assert client.get("/orders/reports?period=month&date=2026-10-01").json()["missed"] == []


def test_projection_scoped_to_org_and_business_period(api):
    client, db, identity, clock = api
    clock["day"] = date(2026, 10, 31)
    create(client, order_date="2026-10-31", expected_date="2026-10-31", total="10.00")
    create(client, order_date="2026-11-01", expected_date="2026-11-02", total="20.00")
    identity["ctx"] = AuthContext("admin_b", "org_b", "org:admin", frozenset())
    create(client, order_date="2026-10-31", expected_date="2026-10-31", total="900.00")
    before = snapshot(db)
    clock["day"] = date(2026, 11, 9)
    identity["ctx"] = AuthContext("admin", "org_a", "org:admin", frozenset())
    assert len(client.get(ORDERS).json()) == 2
    october = client.get("/orders/reports?period=month&date=2026-10-01").json()
    november = client.get("/orders/reports?period=month&date=2026-11-01").json()
    assert october["total"] == "10.00" and november["total"] == "20.00"
    assert [a["closing"] for a in october["missed"]] == ["2026-10-31"]
    assert [a["closing"] for a in november["missed"]] == ["2026-11-07"]
    assert len(november["missed"][0]["orders"]) == 2
    assert client.get("/orders/reports?period=week&date=2026-11-01").json()["total"] == "20.00"
    identity["ctx"] = AuthContext("admin_b", "org_b", "org:admin", frozenset())
    assert len(client.get(ORDERS).json()) == 1
    assert client.get("/orders/reports?period=month&date=2026-10-01").json()["total"] == "900.00"
    assert snapshot(db) == before
