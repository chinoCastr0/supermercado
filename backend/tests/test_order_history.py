"""Historia durable de pedidos: contrato y atomicidad en SQLite descartable."""
import pytest
from uuid import uuid4
from sqlalchemy import event
from app.auth import AuthContext
from app.models.order import Order, OrderEvent
from app.models.order import OrderPayment
from datetime import datetime, timedelta
from app.services.orders import ZONE
from app.services.order_history import snapshot
from test_orders import api, create, body

# Ventana obligatoria del calendario (máximo 62 días) que cubre las fechas de estas pruebas.
ORDERS = "/orders?expected_from=2026-10-01&expected_to=2026-12-01"


def test_reconstruct_creation_edit_receipt_and_reversal(api):
    client, db, identity, _ = api
    row = create(client)
    path = f'/orders/{row["id"]}'
    assert client.put(path, json=body(total="200.00", expected_revision=1)).status_code == 200
    identity["ctx"] = AuthContext("employee", "org_a", "org:member", frozenset())
    assert client.patch(path + "/delivery", json={"delivered": True, "expected_revision": 2}).status_code == 200
    identity["ctx"] = AuthContext("admin", "org_a", "org:admin", frozenset())
    assert client.patch(path + "/delivery", json={"delivered": False, "expected_revision": 3}).status_code == 200
    events = client.get(path + "/history").json()
    assert [e["kind"] for e in events] == ["created", "edited", "received", "delivery_reverted"]
    assert [e["actor_id"] for e in events] == ["admin", "admin", "employee", "admin"]
    assert [e["sequence"] for e in events] == [1, 2, 3, 4]
    assert all(e["occurred_at"] for e in events)
    assert events[0]["before"] is None
    for previous, current in zip(events, events[1:]):
        assert previous["after"] == current["before"]
    db.expire_all()
    assert events[-1]["after"] == snapshot(db.get(Order, row["id"]))
    assert client.get(path + "/history?after_sequence=2&limit=1").json() == events[2:3]
    assert client.put(path + "/history", json={}).status_code == 405
    assert client.delete(path + "/history").status_code == 405


def test_event_failure_rolls_back_order_and_no_event_for_rejected_edit(api):
    client, db, _, _ = api
    row = create(client)
    path = f'/orders/{row["id"]}'
    def fail(mapper, connection, target):
        raise RuntimeError("event storage unavailable")
    event.listen(OrderEvent, "before_insert", fail)
    try:
        with pytest.raises(RuntimeError, match="event storage unavailable"):
            client.put(path, json=body(total="200.00", expected_revision=1))
    finally:
        event.remove(OrderEvent, "before_insert", fail)
        db.rollback()  # Fixture shares Session; production get_db closes it per request.
    assert str(db.get(Order, row["id"]).total) == "100.01"
    assert client.put(path, json=body(expected_revision=5)).status_code == 409
    assert len(client.get(path + "/history").json()) == 1


def test_history_permissions_and_tenant_scope(api):
    client, _, identity, _ = api
    row = create(client)
    path = f'/orders/{row["id"]}/history'
    identity["ctx"] = AuthContext("employee", "org_a", "org:member", frozenset())
    assert client.get(path).status_code == 403
    identity["ctx"] = AuthContext("other", "org_b", "org:admin", frozenset())
    assert client.get(path).status_code == 404


def test_explicit_full_payment_is_durable_and_locks_financial_fields(api):
    client, db, _, _ = api
    row = create(client, payment_method="mixed", cash_amount="50.00", mp_amount="50.01")
    path = f'/orders/{row["id"]}'
    assert client.put(path, json=body(payment_status="paid", expected_revision=1)).status_code == 409
    assert db.query(OrderPayment).count() == 0
    paid = client.post(path + "/pay", json={"expected_revision": 1})
    assert paid.status_code == 200 and paid.json()["revision"] == 2
    assert client.post(path + "/pay", json={"expected_revision": 1}).status_code == 409
    assert client.post(path + "/pay", json={"expected_revision": 2}).status_code == 409
    assert db.query(OrderPayment).count() == 1
    payment = db.query(OrderPayment).one()
    assert str(payment.total) == "100.01" and payment.actor_id == "admin" and payment.paid_at
    for changes in ({"total": "200.00"}, {"payment_method": "cash"}, {"payment_status": "debt"}):
        values = body(payment_method="mixed", cash_amount="50.00", mp_amount="50.01", payment_status="paid", expected_revision=2)
        if "total" in changes:
            values.update(cash_amount="100.00", mp_amount="100.00")
        if changes.get("payment_method") == "cash":
            values.update(cash_amount="100.01", mp_amount="0.00")
        assert client.put(path, json={**values, **changes}).status_code == 409
    assert client.delete(path + "?expected_revision=2").status_code == 409
    assert client.post(path + "/cancel", json={"expected_revision": 2}).status_code == 409
    allowed = client.put(path, json=body(payment_method="mixed", cash_amount="50.00", mp_amount="50.01", payment_status="paid", notes="nota", expected_revision=2))
    assert allowed.status_code == 200
    events = client.get(path + "/history").json()
    assert [e["kind"] for e in events] == ["created", "paid", "edited"]
    assert events[1]["after"]["total"] == "100.01"
    today = datetime.now(ZONE).date()
    report = client.get(f"/orders/payments?start={today}&end={today}").json()
    assert (report["total"], report["cash"], report["mp"]) == ("100.01", "50.00", "50.01")
    assert report["payments"][0]["order_id"] == row["id"]
    previous = today - timedelta(days=1)
    assert client.get(f"/orders/payments?start={previous}&end={previous}").json()["total"] == "0.00"


def test_cancellation_preserves_history_and_excludes_current_reports(api):
    client, db, _, clock = api
    row = create(client)
    path = f'/orders/{row["id"]}'
    clock["day"] = clock["day"] + timedelta(days=2)
    cancelled = client.post(path + "/cancel", json={"expected_revision": 1})
    assert cancelled.status_code == 200 and cancelled.json()["cancelled_at"]
    active = client.get(ORDERS)
    assert active.status_code == 200, active.text
    assert [order["id"] for order in active.json()] == []
    archived = client.get("/orders/cancelled?page=1&page_size=20")
    assert archived.status_code == 200, archived.text
    assert archived.json()["total"] == 1
    assert [order["id"] for order in archived.json()["items"]] == [row["id"]]
    report_response = client.get("/orders/reports?period=month&date=2026-10-01")
    assert report_response.status_code == 200, report_response.text
    report = report_response.json()
    assert report["total"] == "0.00" and report["missed"] == []
    history = client.get(path + "/history")
    assert history.status_code == 200, history.text
    events = history.json()
    assert all(e["after"]["id"] == row["id"] for e in events)
    assert [e["kind"] for e in events] == ["created", "cancelled"]
    assert events[-1]["after"]["missed_closures"] == ["2026-10-17"]
    assert db.get(Order, row["id"]) is not None
    for endpoint, data in ((path + "/pay", {"expected_revision": 2}), (path + "/cancel", {"expected_revision": 2})):
        assert client.post(endpoint, json=data).status_code == 409
    assert client.patch(path + "/delivery", json={"delivered": True, "expected_revision": 2}).status_code == 409
    assert client.put(path, json=body(expected_revision=2)).status_code == 409
    assert len(client.get(path + "/history").json()) == 2


def test_payment_and_cancellation_permissions_isolation_and_no_spoofing(api):
    client, _, identity, _ = api
    row = create(client)
    path = f'/orders/{row["id"]}'
    assert client.post(path + "/pay", json={"expected_revision": 1, "actor_id": "forged"}).status_code == 422
    assert client.post(path + "/pay", json={"expected_revision": 1}).status_code == 200
    for role in ("org:member", "org:encargado"):
        identity["ctx"] = AuthContext("employee", "org_a", role, frozenset())
        for operation in ("pay", "cancel"):
            assert client.post(path + "/" + operation, json={"expected_revision": 1}).status_code == 403
        assert client.get("/orders/payments?start=2026-01-01&end=2026-12-31").status_code == 403
    identity["ctx"] = AuthContext("other", "org_b", "org:admin", frozenset())
    for operation in ("pay", "cancel"):
        assert client.post(path + "/" + operation, json={"expected_revision": 1}).status_code == 404
    assert client.get("/orders/payments?start=2026-01-01&end=2026-12-31").json()["payments"] == []


def test_failed_payment_event_rolls_back_payment_and_state(api):
    client, db, _, _ = api
    row = create(client)
    def fail(mapper, connection, target):
        raise RuntimeError("event failed")
    event.listen(OrderEvent, "before_insert", fail)
    try:
        with pytest.raises(RuntimeError, match="event failed"):
            client.post(f'/orders/{row["id"]}/pay', json={"expected_revision": 1})
    finally:
        event.remove(OrderEvent, "before_insert", fail)
        db.rollback()
    assert db.query(OrderPayment).count() == 0
    assert db.get(Order, row["id"]).payment_status == "debt"
    assert db.get(Order, row["id"]).revision == 1


def test_creation_retry_and_delivery_noop_do_not_duplicate_history(api):
    client, _, _, _ = api
    data = {"client_id": str(uuid4()), **body()}
    first = client.post("/orders", json=data).json()
    assert client.post("/orders", json=data).json()["id"] == first["id"]
    path = f'/orders/{first["id"]}'
    assert client.patch(path + "/delivery", json={"delivered": False, "expected_revision": 1}).status_code == 200
    assert len(client.get(path + "/history").json()) == 1
    assert client.post("/orders", json={"client_id": str(uuid4()), **body(payment_status="paid")}).status_code == 422
