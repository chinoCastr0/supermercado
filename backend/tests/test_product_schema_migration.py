"""Startup refuses unversioned schemas; Alembic retires active explicitly."""
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import Session

import app.database as database
import app.models
from app.api.products import export_register_products
from app.models.product import Product
from org_context import ADMIN_A, ORG_A
from scripts.remove_product_activity import remove_product_activity


@pytest.fixture
def legacy_engine(pg_engine):
    engine = pg_engine
    database.Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE sales DROP COLUMN name")
        connection.execute(text(
            "ALTER TABLE products ADD COLUMN active BOOLEAN NOT NULL DEFAULT FALSE"
        ))
        connection.execute(text("DROP TABLE order_creations"))
        # Índices de 0012_growth_indexes (los parciales de orders caen con cancelled_at).
        connection.exec_driver_sql("DROP INDEX ix_products_org_updated, ix_products_org_name, ix_products_org_price, ix_products_org_pending_updated, ix_sales_org_date_created")
        connection.execute(text("DROP TABLE cash_closure_events"))
        connection.execute(text("DROP TABLE order_events, order_payments"))
        connection.exec_driver_sql("ALTER TABLE orders DROP CONSTRAINT uq_orders_org_id")
        connection.exec_driver_sql("ALTER TABLE sale_items DROP CONSTRAINT fk_sale_items_org_sale")
        connection.exec_driver_sql("ALTER TABLE sales DROP CONSTRAINT uq_sales_org_id")
        connection.exec_driver_sql("ALTER TABLE sale_items ADD CONSTRAINT sale_items_sale_id_fkey FOREIGN KEY (sale_id) REFERENCES sales(id)")
        connection.execute(text("ALTER TABLE orders DROP COLUMN cancelled_at"))
        # Las bases con active se crearon con el ORM anterior a 0007_revisions.
        connection.execute(text("ALTER TABLE orders DROP COLUMN revision"))
        connection.execute(text("ALTER TABLE cash_closures DROP COLUMN revision"))
    with Session(engine) as db:
        db.add(Product(organization_id=ORG_A, barcode="001", name="Leche", price=Decimal("10.00")))
        db.commit()
    yield engine
    engine.dispose()


def test_startup_does_not_drop_activity(monkeypatch, legacy_engine):
    monkeypatch.setattr(database, "engine", legacy_engine)
    statements = []
    event.listen(legacy_engine, "before_cursor_execute",
                 lambda conn, cursor, statement, params, context, many: statements.append(statement))
    with pytest.raises(RuntimeError, match="sin versión"):
        database.initialize_database()
    with pytest.raises(RuntimeError, match="sin versión"):
        database.initialize_database()
    assert "active" in {c["name"] for c in inspect(legacy_engine).get_columns("products")}
    assert not any("ALTER" in sql.upper() and "ACTIVE" in sql.upper() for sql in statements)
    with Session(legacy_engine) as db:
        assert db.get(Product, 1).barcode == "001"


def test_explicit_migration_preserves_and_exports_all_products(legacy_engine):
    with legacy_engine.connect() as connection:
        before = connection.execute(text("SELECT id, barcode, name, price FROM products")).all()
    remove_product_activity(legacy_engine)
    remove_product_activity(legacy_engine)
    assert "active" not in {c["name"] for c in inspect(legacy_engine).get_columns("products")}
    with legacy_engine.connect() as connection:
        assert connection.execute(text("SELECT id, barcode, name, price FROM products")).all() == before
    with Session(legacy_engine) as db:
        db.add(Product(organization_id=ORG_A, barcode="002", name="Pan", price=Decimal("20.00")))
        db.commit()
        response = export_register_products(db, ADMIN_A)
        assert response.body[25:40].rstrip() == b"002"
        assert response.body[83:98].rstrip() == b"001"
