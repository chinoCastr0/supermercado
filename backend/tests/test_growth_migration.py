"""0012_growth_indexes: sólo índices; conserva filas y adopta el ORM de 0011."""
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

import app.models  # noqa: F401
from app.database import Base
from app.models.product import Product
from schema_migrations.schema import HEAD, check_database, recognize
from scripts.migrate_database import upgrade_database

NEW_INDEXES = ("ix_products_org_updated", "ix_products_org_name", "ix_products_org_price",
               "ix_products_org_pending_updated", "ix_orders_org_pending_expected",
               "ix_orders_org_cancelled", "ix_sales_org_date_created")


def test_0011_orm_schema_is_recognized_and_upgraded_without_touching_rows(pg_engine):
    Base.metadata.create_all(pg_engine)
    with pg_engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE sales DROP COLUMN name")
        connection.exec_driver_sql("DROP INDEX " + ", ".join(NEW_INDEXES))
        assert recognize(connection) == "0011_tenant_relations"
    with Session(pg_engine) as db:
        db.add_all([Product(organization_id="org_Keep", barcode=f"00{i}", name=f"P{i}", price=Decimal("1.50"))
                    for i in range(3)])
        db.commit()
    with pg_engine.connect() as connection:
        before = connection.execute(text("SELECT * FROM products ORDER BY id")).mappings().all()
    result = upgrade_database(pg_engine)
    assert result["from"] == "0011_tenant_relations" and result["to"] == HEAD == "0013_sale_name"
    assert result["rows_preserved"]["products"] == 3
    check_database(pg_engine)
    with pg_engine.connect() as connection:
        assert connection.execute(text("SELECT * FROM products ORDER BY id")).mappings().all() == before
        present = set(connection.scalars(text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")))
    assert set(NEW_INDEXES) <= present
    assert upgrade_database(pg_engine)["from"] == HEAD  # Reejecutar no cambia nada.


def test_current_orm_matches_head_contract(pg_engine):
    Base.metadata.create_all(pg_engine)
    with pg_engine.connect() as connection:
        assert recognize(connection) == HEAD
