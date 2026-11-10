"""Carreras reales con base nueva por test; infraestructura descartable existente."""
import pytest
from sqlalchemy.orm import Session
from app.api.labels import router as labels_router
from app.api.products import router as products_router
from app.models.product import Product
from test_concurrency_postgres import pg_api, race, ADMIN
from test_manual_label_status import seed, payload


@pytest.mark.parametrize("change_first", [True, False])
@pytest.mark.parametrize("delete", [True, False])
def test_manual_mark_serializes_with_content_change(pg_api, change_first, delete):
    app, engine = pg_api
    app.include_router(labels_router)
    app.include_router(products_router)
    first, second = seed(engine, ADMIN.org_id), seed(engine, ADMIN.org_id, "LABEL-2")
    def change(c):
        return c.delete(f"/products/{first}") if delete else c.put(f"/products/{first}", json={"price": "200.00", "expected_revision": 1})
    def mark(c):
        return c.put("/labels/status", json=payload(second, first))
    calls = (change, mark) if change_first else (mark, change)
    responses = race(app, engine, "SELECT id FROM products WHERE id = :id FOR UPDATE", {"id": first}, *calls)
    mutation, marking = responses if change_first else responses[::-1]
    assert mutation.status_code == (204 if delete else 200)
    assert marking.status_code == ((404 if delete else 409) if change_first else 200)
    with Session(engine) as db:
        current = db.get(Product, first)
        assert current is None if delete else not current.printed
        assert db.get(Product, second).printed == (not change_first)
