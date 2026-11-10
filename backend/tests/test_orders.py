"""Contratos HTTP: organización, dinero, calendario e informes de pedidos."""
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
import app.models
from app import permissions
from app.auth import AuthContext, get_auth_context
from app.database import Base, get_db
from app.api.orders import router
from app.models.order import Order
from app.services import orders as service

# Ventana obligatoria del calendario (máximo 62 días) que cubre las fechas de estas pruebas.
ORDERS = "/orders?expected_from=2026-10-01&expected_to=2026-12-01"


@pytest.fixture
def api(monkeypatch):
    clock = {"day": date(2026, 10, 17)}  # sábado
    monkeypatch.setattr(service, "today", lambda: clock["day"])
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = Session(engine)
    app = FastAPI()
    app.include_router(router)
    identity = {"ctx": AuthContext("admin", "org_a", "org:admin", frozenset())}
    app.dependency_overrides[get_auth_context] = lambda: identity["ctx"]
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as client:
        yield client, db, identity, clock
    db.close()
    engine.dispose()


def body(**changes):
    return {"supplier": "  Café Pérez  ", "total": "100.01", "order_date": "2026-10-16", "expected_date": "2026-10-17", "billing": "white", **changes}


def create(client, **changes):
    paid = changes.get("payment_status") == "paid"
    if paid:
        changes = {**changes, "payment_status": "debt"}
    response = client.post("/orders", json={"client_id": str(uuid4()), **body(**changes)})
    assert response.status_code == 201, response.text
    if paid:
        response = client.post(f'/orders/{response.json()["id"]}/pay', json={"expected_revision": 1})
        assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("changes", [
    {"supplier": " "}, {"total": "0.00"}, {"total": 0.1}, {"total": "1.001"},
    {"total": "10000000000.00"}, {"total": "NaN"}, {"total": "-1.00"},
    {"expected_date": "2026-10-15"}, {"expected_date": "2026-10-18"},
    {"payment_method": "mixed", "cash_amount": "50.00", "mp_amount": "50.00"},
    {"payment_method": "mixed"}, {"cash_amount": "1.00"}, {"billing": "other"},
])
def test_validation(api, changes):
    client, *_ = api
    assert client.post("/orders", json={"client_id": str(uuid4()), **body(**changes)}).status_code == 422


def test_defaults_and_mixed(api):
    client, _, _, _ = api
    order = create(client)
    assert order["supplier"] == "Café Pérez"
    assert order["supplier_key"] == "cafe perez"
    assert order["cash_amount"] == "100.01" and order["mp_amount"] == "0.00"
    assert not order["delivered"] and order["payment_status"] == "debt"
    assert order["original_expected_date"] == "2026-10-17"
    mixed = create(client, supplier="CAFE PEREZ", payment_method="mixed", cash_amount="50.00", mp_amount="50.01")
    assert mixed["cash_amount"] == "50.00"
    assert len(client.get("/orders/suppliers").json()) == 1


def test_creation_retries_original_content_and_isolation(api):
    client, db, identity, clock = api
    payload = {"client_id": str(uuid4()), **body()}
    first = client.post("/orders", json=payload)
    assert first.status_code == 201
    original = first.json()
    # Respuesta perdida: el cliente no necesita conocer el ID del servidor.
    assert client.post("/orders", json=payload).json() == original
    equivalent = {**payload, "total": "0100.01", "supplier": "Café Pérez", "cash_amount": "100.01", "mp_amount": "0"}
    assert client.post("/orders", json=equivalent).json()["id"] == original["id"]
    assert client.put(f'/orders/{original["id"]}', json=body(notes="editado", expected_revision=1)).status_code == 200
    clock["day"] = date(2026, 10, 20)
    client.get(ORDERS)
    replay = client.post("/orders", json=payload)
    assert replay.status_code == 201 and replay.json()["id"] == original["id"]
    assert replay.json()["notes"] == "editado" and replay.json()["revision"] == 2
    conflict = client.post("/orders", json={**payload, "notes": "otro contenido"})
    assert conflict.status_code == 409 and conflict.json()["detail"]["code"] == "idempotency_conflict"
    identity["ctx"] = AuthContext("other", "org_b", "org:admin", permissions.ALL)
    other = client.post("/orders", json={**payload, "notes": "otra organización"})
    assert other.status_code == 201 and other.json()["id"] != original["id"]
    identity["ctx"] = AuthContext("admin", "org_a", "org:admin", permissions.ALL)
    newer = client.post("/orders", json={**payload, "client_id": str(uuid4())})
    assert newer.status_code == 201 and newer.json()["id"] != original["id"]
    assert db.query(Order).count() == 3


def test_deleted_creation_key_is_retained(api):
    client, db, *_ = api
    payload = {"client_id": str(uuid4()), **body()}
    original = client.post("/orders", json=payload).json()
    assert client.delete(f'/orders/{original["id"]}?expected_revision=1').status_code == 204
    replay = client.post("/orders", json=payload)
    assert replay.status_code == 201 and replay.json()["cancelled_at"] is not None
    assert replay.json()["id"] == original["id"]
    assert db.query(Order).count() == 1


def test_creation_requires_stable_key_and_date(api):
    client, *_ = api
    assert client.post("/orders", json=body()).status_code == 422
    assert client.post("/orders", json={"client_id": "invalid", **body()}).status_code == 422
    payload = {"client_id": str(uuid4()), **body()}
    del payload["order_date"]
    assert client.post("/orders", json=payload).status_code == 422


def test_rollover_idempotent_and_sunday_legacy(api):
    client, db, _, clock = api
    row = create(client)
    clock["day"] = date(2026, 10, 18)
    for _ in range(3):
        current = client.get(ORDERS).json()[0]
        assert current["expected_date"] == "2026-10-19"
        assert current["reschedule_count"] == 1
    clock["day"] = date(2026, 10, 20)
    current = client.get(ORDERS).json()[0]
    assert current["reschedule_count"] == 2
    assert current["original_expected_date"] == "2026-10-17"
    record = db.get(Order, row["id"])
    # La consulta sólo proyectó las dos transiciones: no las guardó.
    assert record.reschedule_count == 0 and record.expected_date == date(2026, 10, 17)
    record.expected_date = date(2026, 10, 25)
    db.commit()
    assert client.get(ORDERS).json()[0]["expected_date"] == "2026-10-26"
    assert client.get(ORDERS).json()[0]["reschedule_count"] == 0


def test_delivery_date_and_saturday_alert_survives_arrival(api):
    client, _, _, clock = api
    row = create(client)
    path = f'/orders/{row["id"]}/delivery'
    clock["day"] = date(2026, 10, 18)
    assert client.patch(path, json={"delivered": True, "expected_revision": 1}).status_code == 422
    clock["day"] = date(2026, 10, 19)
    arrived = client.patch(path, json={"delivered": True, "expected_revision": 1}).json()
    assert arrived["arrived_date"] == "2026-10-19"
    assert arrived["revision"] == 2
    clock["day"] = date(2026, 10, 20)
    again = client.patch(path, json={"delivered": True, "expected_revision": 2}).json()
    assert (again["arrived_date"], again["revision"]) == ("2026-10-19", 2)
    report = client.get("/orders/reports?period=week&date=2026-10-17").json()
    assert report["missed"][0]["orders"][0]["id"] == row["id"]
    assert report["missed"][0]["closing"] == "2026-10-17"
    assert client.get(ORDERS).json()[0]["reschedule_count"] == 1


def test_organization_isolation(api):
    client, db, identity, clock = api
    row = create(client)
    identity["ctx"] = AuthContext("other", "org_b", "org:admin", permissions.ALL)
    clock["day"] = date(2026, 10, 20)
    assert client.get(ORDERS).json() == []
    assert client.get("/orders/suppliers").json() == []
    assert client.get("/orders/reports?period=month&date=2026-10-01").json()["total"] == "0.00"
    path = f'/orders/{row["id"]}'
    assert client.put(path, json=body(expected_revision=1)).status_code == 404
    assert client.patch(path + "/delivery", json={"delivered": True, "expected_revision": 1}).status_code == 404
    assert client.delete(path + "?expected_revision=1").status_code == 404
    assert db.get(Order, row["id"]).reschedule_count == 0


@pytest.mark.parametrize("role", ["org:member", "org:encargado"])
def test_role_permissions(api, role):
    client, _, identity, _ = api
    row = create(client)
    identity["ctx"] = AuthContext("employee", "org_a", role, frozenset())
    assert client.get(ORDERS).status_code == 200
    assert client.get("/orders/suppliers").status_code == 200
    assert client.post("/orders", json=body()).status_code == 403
    path = f'/orders/{row["id"]}'
    assert client.put(path, json=body(expected_revision=1)).status_code == 403
    assert client.delete(path + "?expected_revision=1").status_code == 403
    assert client.get("/orders/reports?period=week&date=2026-10-17").status_code == 403
    assert client.patch(path + "/delivery", json={"delivered": True, "expected_revision": 1}).status_code == 200
    assert client.patch(path + "/delivery", json={"delivered": False, "expected_revision": 2}).status_code == 403
    assert client.patch(path + "/delivery", json={"delivered": True, "expected_revision": 2, "total": "1.00"}).status_code == 422


def test_report_totals_and_month_week_boundaries(api):
    client, _, _, clock = api
    create(client, payment_method="mixed", cash_amount="50.00", mp_amount="50.01")
    create(client, supplier="CAFE PEREZ", total="20.00", payment_method="mp", payment_status="paid", billing="black")
    create(client, supplier="Otro", total="10.00", order_date="2026-10-04", expected_date="2026-10-05")
    clock["day"] = date(2026, 10, 19)
    week = client.get("/orders/reports?period=week&date=2026-10-17").json()
    assert (week["start"], week["end"]) == ("2026-10-12", "2026-10-17")
    assert (week["total"], week["paid"], week["debt"]) == ("120.01", "20.00", "100.01")
    assert (week["cash"], week["mp"], week["white"], week["black"]) == ("50.00", "70.01", "100.01", "20.00")
    assert week["suppliers"] == [{"name": "Café Pérez", "total": "120.01"}]
    month = client.get("/orders/reports?period=month&date=2026-10-01").json()
    assert month["total"] == "130.01"
    assert sum((Decimal(w["total"]) for w in month["weeks"]), Decimal(0)) == Decimal("130.01")
    assert month["income"] is None and month["income_note"]
    assert client.get("/orders/reports?period=week&date=2026-10-18").json()["start"] == "2026-10-19"


def test_edit_original_and_delete(api):
    client, _, _, _ = api
    row = create(client)
    path = f'/orders/{row["id"]}'
    changed = client.put(path, json=body(expected_date="2026-10-19", expected_revision=1)).json()
    assert changed["original_expected_date"] == "2026-10-17"
    assert changed["reschedule_count"] == 1
    assert client.put(path, json=body(order_date="2026-10-19", expected_date="2026-10-20", expected_revision=2)).status_code == 422
    assert client.delete(path + "?expected_revision=2").status_code == 204
    assert client.get(ORDERS).json() == []


def test_timezone(monkeypatch):
    class Clock:
        @staticmethod
        def now(zone):
            return datetime(2026, 10, 18, 1, tzinfo=timezone.utc).astimezone(zone)
    monkeypatch.setattr(service, "datetime", Clock)
    assert service.today() == date(2026, 10, 17)


def test_stale_edit_returns_conflict_without_partial_changes(api):
    client, db, _, _ = api
    row = create(client)
    path = f'/orders/{row["id"]}'
    assert row["revision"] == 1
    assert client.put(path, json=body()).status_code == 422  # sin revisión esperada
    first = client.put(path, json=body(total="200.00", expected_revision=1))
    assert first.status_code == 200 and first.json()["revision"] == 2
    stale = client.put(path, json=body(total="300.00", notes="pisado", expected_date="2026-10-19", expected_revision=1))
    assert stale.status_code == 409
    detail = stale.json()["detail"]
    assert detail["code"] == "revision_conflict" and detail["current_revision"] == 2
    assert detail["current"]["total"] == "200.00" and detail["current"]["revision"] == 2
    db.expire_all()
    saved = db.get(Order, row["id"])
    assert (saved.total, saved.notes, saved.reschedule_count, saved.revision) == (Decimal("200.00"), "", 0, 2)


def test_delivery_and_delete_require_current_revision(api):
    client, db, identity, _ = api
    row = create(client)
    path = f'/orders/{row["id"]}'
    identity["ctx"] = AuthContext("employee", "org_a", "org:member", frozenset())
    assert client.patch(path + "/delivery", json={"delivered": True}).status_code == 422
    assert client.patch(path + "/delivery", json={"delivered": True, "expected_revision": 1}).json()["revision"] == 2
    identity["ctx"] = AuthContext("admin", "org_a", "org:admin", frozenset())
    # El formulario abierto antes de la entrega no puede revertirla en silencio.
    reverted = client.put(path, json=body(delivered=False, expected_revision=1))
    assert reverted.status_code == 409 and reverted.json()["detail"]["current"]["delivered"] is True
    assert client.patch(path + "/delivery", json={"delivered": False, "expected_revision": 1}).status_code == 409
    assert client.delete(path).status_code == 422
    assert client.delete(path + "?expected_revision=1").status_code == 409
    db.expire_all()
    assert db.get(Order, row["id"]).delivered is True
    assert client.delete(path + "?expected_revision=2").status_code == 204
    gone = client.put(path, json=body(expected_revision=2))
    assert gone.status_code == 409


def test_automatic_reschedule_does_not_bump_revision(api):
    client, _, _, clock = api
    row = create(client)
    clock["day"] = date(2026, 10, 20)
    current = client.get(ORDERS).json()[0]
    assert current["reschedule_count"] == 2 and current["revision"] == 1
    edited = client.put(f'/orders/{row["id"]}', json=body(expected_date="2026-10-21", order_date="2026-10-16", expected_revision=1))
    assert edited.status_code == 200, edited.text
    assert edited.json()["revision"] == 2
