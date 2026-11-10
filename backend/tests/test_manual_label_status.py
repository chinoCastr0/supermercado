"""Contrato HTTP de marcado manual; SQLite descartable en memoria."""
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.models
from app.api.labels import router as labels_router
from app.api.products import router as products_router
from app.auth import get_auth_context
from app.database import Base, get_db
from app.models.product import Product
from org_context import ADMIN_A, ORG_A, ORG_B


def seed(engine, organization=ORG_A, barcode="LABEL-1"):
    with Session(engine) as db:
        product = Product(organization_id=organization, barcode=barcode, name="Producto", price=Decimal("100.00"))
        db.add(product)
        db.commit()
        return product.id


def payload(*ids, printed=True, version=1):
    return {"products": [{"id": id, "expected_label_version": version} for id in ids], "printed": printed}


@pytest.fixture
def api():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    app = FastAPI()
    app.include_router(labels_router)
    app.include_router(products_router)
    def session():
        with Session(engine) as db:
            yield db
    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_auth_context] = lambda: ADMIN_A
    with TestClient(app) as client:
        yield client, engine
    engine.dispose()


@pytest.mark.parametrize("printed", [True, False])
@pytest.mark.parametrize("multiple", [True, False])
def test_price_changed_rejects_entire_selection(api, printed, multiple):
    client, engine = api
    first, second = seed(engine), seed(engine, barcode="LABEL-2")
    assert client.put("/labels/status", json=payload(second)).status_code == 200
    with Session(engine) as db:
        unchanged_timestamp = db.get(Product, second).printed_at
    observed = payload(*(second, first) if multiple else (first,), printed=printed)
    changed = client.put(f"/products/{first}", json={"price": "200.00", "expected_revision": 1})
    assert changed.status_code == 200, changed.text
    response = client.put("/labels/status", json=observed)
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "label_version_conflict"
    assert detail["conflicts"] == [{"id": first, "expected_label_version": 1, "current_label_version": 2}]
    with Session(engine) as db:
        assert not db.get(Product, first).printed
        assert db.get(Product, second).printed  # ni siquiera se desmarca el válido
        assert db.get(Product, second).printed_at == unchanged_timestamp


def test_multiple_success_and_retry_do_not_change_content_versions(api):
    client, engine = api
    ids = [seed(engine), seed(engine, barcode="LABEL-2")]
    for _ in range(2):
        response = client.put("/labels/status", json=payload(*ids))
        assert response.status_code == 200 and response.json() == {"updated_count": 2}
    with Session(engine) as db:
        assert all(db.get(Product, id).printed for id in ids)
        assert all((db.get(Product, id).revision, db.get(Product, id).label_version) == (1, 1) for id in ids)
    assert client.put("/labels/status", json=payload(*ids, printed=False)).status_code == 200
    with Session(engine) as db:
        assert all(not db.get(Product, id).printed for id in ids)


def test_revision_without_label_change_does_not_conflict(api):
    client, engine = api
    id = seed(engine)
    with Session(engine) as db:
        db.get(Product, id).revision = 3
        db.commit()
    assert client.put("/labels/status", json=payload(id)).status_code == 200


@pytest.mark.parametrize("foreign", [False, True])
def test_missing_and_foreign_are_indistinguishable_and_atomic(api, foreign):
    client, engine = api
    own = seed(engine)
    missing = seed(engine, ORG_B if foreign else ORG_A, "LABEL-2")
    if not foreign:
        assert client.delete(f"/products/{missing}").status_code == 204
    response = client.put("/labels/status", json=payload(own, missing))
    assert response.status_code == 404
    assert response.json()["detail"]["missing_product_ids"] == [missing]
    with Session(engine) as db:
        assert not db.get(Product, own).printed
        if foreign:
            assert not db.get(Product, missing).printed


@pytest.mark.parametrize("body", [
    {"product_ids": [1], "printed": True},
    {"products": [{"id": 1}], "printed": True},
    payload(1, version=0), payload(1, 1), payload(),
])
def test_requires_unique_versioned_targets(api, body):
    client, _ = api
    assert client.put("/labels/status", json=body).status_code == 422


def test_batch_still_confirms_only_matching_snapshots(api):
    client, engine = api
    ids = [seed(engine, barcode=f"LABEL-{i}") for i in range(3)]
    generated = client.post("/labels/generate", json={"product_ids": ids})
    assert generated.status_code == 200, generated.text
    batch = generated.headers["X-Print-Batch-Id"]
    assert client.put(f"/products/{ids[0]}", json={"price": "200.00", "expected_revision": 1}).status_code == 200
    assert client.delete(f"/products/{ids[1]}").status_code == 204
    for _ in range(2):
        confirmation = client.post(f"/labels/batches/{batch}/confirm")
        assert confirmation.status_code == 200
        assert confirmation.json() == {"batch_id": batch, "marked_count": 1, "confirmed_product_ids": [ids[2]], "stale_product_ids": [ids[0]], "missing_product_ids": [ids[1]]}
    with Session(engine) as db:
        assert not db.get(Product, ids[0]).printed
        assert db.get(Product, ids[2]).printed
