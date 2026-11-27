"""Integration tests on isolated PostgreSQL databases, never the business DB."""
from datetime import date
from decimal import Decimal

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import Session

import app.models
from app.database import Base
from app.models.product import Product
from schema_migrations.schema import HEAD, ROOT, SchemaError, check_database, current_revision, recognize
from scripts.migrate_database import alembic_config, upgrade_database


def historical(connection, end):
    """Independent historical SQL fixtures, not the new migration assets."""
    from test_organizations_migration import LEGACY_PRODUCTS, LEGACY_MIGRATIONS, MIGRATIONS
    connection.exec_driver_sql(LEGACY_PRODUCTS)
    for filename in LEGACY_MIGRATIONS:
        connection.exec_driver_sql((MIGRATIONS / filename).read_text(encoding="utf-8"))
    if end == "0001_legacy":
        return
    connection.execute(text("SELECT set_config('app.bootstrap_organization_id','org_Fixture',true)"))
    following = [("0002_organizations", "20261003_add_organizations.sql"),
                 ("0003_roles", "20261005_add_member_roles.sql"),
                 ("0004_cash", "20261017_add_sales_cash_closures.sql"),
                 ("0005_orders", "20261022_add_orders.sql")]
    for revision, filename in following:
        sql = (MIGRATIONS / filename).read_text(encoding="utf-8")
        sql = '\n'.join(line for line in sql.splitlines() if line.strip() not in {"BEGIN;", "COMMIT;"})
        connection.exec_driver_sql(sql)
        if revision == end:
            return


def rows(connection, table):
    return list(connection.execute(text(f'SELECT * FROM {table} ORDER BY 1')).mappings())


@pytest.mark.parametrize("versioned", [True, False])
def test_sale_name_0013_preserves_sales_and_supports_0012_adoption(pg_engine, versioned):
    with pg_engine.begin() as connection:
        command.upgrade(alembic_config(connection), "0012_growth_indexes")
        connection.exec_driver_sql("""
            INSERT INTO sales(organization_id, client_id, cashier, date, created_at, total, paid, change)
            VALUES ('org_Keep', 'old-sale', 'cashier', '2026-11-25', now(), 12.34, 20, 7.66)
        """)
        before = dict(rows(connection, "sales")[0])
        if not versioned:
            connection.exec_driver_sql("DROP TABLE alembic_version")
        assert recognize(connection) == "0012_growth_indexes"
    upgrade_database(pg_engine, dry_run=True)
    with pg_engine.connect() as connection:
        assert "name" not in rows(connection, "sales")[0]
        assert current_revision(connection) == ("0012_growth_indexes" if versioned else None)
    assert upgrade_database(pg_engine)["to"] == HEAD == "0013_sale_name"
    check_database(pg_engine)
    with pg_engine.begin() as connection:
        after = dict(rows(connection, "sales")[0])
        assert after.pop("name") is None
        assert after == before
        connection.execute(text("UPDATE sales SET name=:name"), {"name": "Mesa 4"})
    assert upgrade_database(pg_engine)["from"] == HEAD
    with pg_engine.connect() as connection:
        assert rows(connection, "sales")[0]["name"] == "Mesa 4"


def test_empty_upgrade_idempotent_and_readonly_startup(pg_engine):
    result = upgrade_database(pg_engine)
    assert result["from"] == "empty"
    statements = []
    event.listen(pg_engine, "before_cursor_execute",
                 lambda conn, cursor, sql, params, ctx, many: statements.append(sql))
    check_database(pg_engine)
    assert not any(sql.lstrip().split()[0].upper() in {"CREATE", "ALTER", "DROP", "INSERT", "UPDATE", "DELETE"} for sql in statements)
    assert upgrade_database(pg_engine)["from"] == HEAD
    with Session(pg_engine) as db:
        db.add(Product(organization_id="org_A", barcode="0001", name="Prueba", price=Decimal("1234.56")))
        db.commit()
        assert db.query(Product).one().price == Decimal("1234.56")


@pytest.mark.parametrize("stage", ["0001_legacy", "0002_organizations", "0003_roles", "0004_cash", "0005_orders"])
def test_recognizes_historical_stages_and_preserves_data(pg_engine, stage):
    with pg_engine.begin() as connection:
        historical(connection, stage)
        if stage == "0001_legacy":
            from test_organizations_migration import LEGACY_DATA
            connection.exec_driver_sql(LEGACY_DATA)
        else:
            connection.exec_driver_sql("INSERT INTO products(organization_id,barcode,name,price) VALUES ('org_Existing','001','Leche',1234.56)")
        old = rows(connection, "products")
        assert recognize(connection) == stage
    with pytest.raises(SchemaError, match="sin versión"):
        check_database(pg_engine)
    result = upgrade_database(pg_engine, organization_id="org_Explicit")
    assert result["from"] == stage
    check_database(pg_engine)
    with pg_engine.connect() as connection:
        actual = rows(connection, "products")
        for before, after in zip(old, actual, strict=True):
            assert all(after[k] == v for k, v in before.items())
            assert after["organization_id"] == ("org_Explicit" if stage == "0001_legacy" else "org_Existing")


def test_current_orm_adoption_preserves_all_business_entities(pg_engine):
    Base.metadata.create_all(pg_engine)
    # Use the application ORM to exercise its timestamp/default behavior.
    from app.models.sale import Sale, SaleItem
    from app.models.cash_closure import CashClosure
    from app.models.order import Order
    from app.models.print_batch import PrintBatch, PrintBatchItem
    from app.models.price_change import ProductPriceChange
    from app.models.missing_product import MissingProduct
    from app.models.member_role import MemberRole
    with Session(pg_engine) as db:
        db.add(Product(organization_id="org_Keep", barcode="001", name="Leche", price=Decimal("12.34")))
        db.add(ProductPriceChange(organization_id="org_Keep", product_id=1, barcode="001", new_price=Decimal("12.34"), source="manual_create"))
        db.add(PrintBatch(id="batch", organization_id="org_Keep"))
        db.flush()
        db.add(PrintBatchItem(batch_id="batch", product_id=1, label_version=1, position=0, snapshot_price=Decimal("12.34"), snapshot_name="Leche", snapshot_barcode="001"))
        db.add(MissingProduct(organization_id="org_Keep", name="Pan", product_id=1))
        db.add(MemberRole(organization_id="org_Keep", user_id="user_1", role="encargado", updated_by="user_admin"))
        db.add(Sale(organization_id="org_Keep", client_id="sale-client", cashier="user_1", date=date(2026,10,17), total=Decimal("12.34"), paid=Decimal("20"), change=Decimal("7.66"), items=[SaleItem(organization_id="org_Keep", kind="product", product_id=1, name="Leche", barcode="001", price=Decimal("12.34"), quantity=1, subtotal=Decimal("12.34"))]))
        db.add(CashClosure(organization_id="org_Keep", date=date(2026,10,17), amounts={"cash":["12.34","0.00"]}, total=Decimal("12.34"), sales_total=Decimal("12.34")))
        db.add(Order(organization_id="org_Keep", supplier="Proveedor", supplier_key="proveedor", total=Decimal("100"), order_date=date(2026,10,17), original_expected_date=date(2026,10,17), expected_date=date(2026,10,17), cash_amount=Decimal("100"), mp_amount=Decimal("0"), billing="white"))
        db.commit()
    with pg_engine.connect() as connection:
        before = {t: rows(connection, t) for t in Base.metadata.tables}
    upgrade_database(pg_engine)
    with pg_engine.connect() as connection:
        assert {t: rows(connection, t) for t in Base.metadata.tables} == before
    check_database(pg_engine)


def test_versioned_pending_database_upgrades(pg_engine):
    with pg_engine.begin() as connection:
        command.upgrade(alembic_config(connection), "0003_roles")
        assert current_revision(connection) == "0003_roles"
    with pytest.raises(SchemaError, match="0003_roles"):
        check_database(pg_engine)
    upgrade_database(pg_engine)
    check_database(pg_engine)


def test_preorg_requires_explicit_owner_and_dry_run_rolls_back(pg_engine):
    with pg_engine.begin() as connection:
        historical(connection, "0001_legacy")
        connection.exec_driver_sql("INSERT INTO products(barcode,name,price) VALUES ('001','Leche',12.34)")
    with pytest.raises(SchemaError, match="organization-id"):
        upgrade_database(pg_engine)
    upgrade_database(pg_engine, organization_id="org_Chosen", dry_run=True)
    with pg_engine.connect() as connection:
        assert current_revision(connection) is None
        assert recognize(connection) == "0001_legacy"
        assert "organization_id" not in rows(connection, "products")[0]


@pytest.mark.parametrize("ddl,diagnostic", [
    ("ALTER TABLE products ALTER COLUMN price TYPE numeric(10,3)", "products.price"),
    ("ALTER SEQUENCE products_id_seq INCREMENT BY 2", "secuencia"),
    ("ALTER TABLE products ALTER COLUMN organization_id DROP NOT NULL", "products.organization_id"),
    ("DROP INDEX uq_products_organization_barcode", "indexes"),
    ("ALTER TABLE orders DROP CONSTRAINT ck_orders_amounts", "constraints"),
    ("ALTER TABLE sale_items DROP CONSTRAINT sale_items_sale_id_fkey", "constraints"),
    ("ALTER TABLE products ADD COLUMN surprise TEXT", "desconocidas"),
    ("CREATE TABLE surprise(id integer)", "no reconocible"),
    ("DROP INDEX uq_missing_products_org_pending_product; CREATE UNIQUE INDEX uq_missing_products_org_pending_product ON missing_products(organization_id, product_id)", "indexes"),
])
def test_unknown_schema_is_not_stamped_or_repaired(pg_engine, ddl, diagnostic):
    with pg_engine.begin() as connection:
        historical(connection, "0005_orders")
        connection.exec_driver_sql(ddl)
    with pytest.raises(SchemaError, match=diagnostic):
        upgrade_database(pg_engine)
    with pg_engine.connect() as connection:
        assert not inspect(connection).has_table("alembic_version")


def test_falsely_stamped_or_future_revision_rejected(pg_engine):
    upgrade_database(pg_engine)
    with pg_engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE products DROP COLUMN weight")
    with pytest.raises(SchemaError, match="weight"):
        check_database(pg_engine)
    with pytest.raises(SchemaError, match="weight"):
        upgrade_database(pg_engine)
    with pg_engine.begin() as connection:
        connection.exec_driver_sql("UPDATE alembic_version SET version_num='future'")
    with pytest.raises(SchemaError, match="desconocida"):
        check_database(pg_engine)


def test_verification_failure_rolls_back_ddl_data_and_stamp(pg_engine, monkeypatch):
    with pg_engine.begin() as connection:
        historical(connection, "0001_legacy")
        connection.exec_driver_sql("INSERT INTO products(barcode,name,price) VALUES ('001','Leche',12.34)")
    from scripts import migrate_database
    def fail(*args, **kwargs):
        raise SchemaError("injected final verification failure")
    monkeypatch.setattr(migrate_database, "assert_schema", fail)
    with pytest.raises(SchemaError, match="injected"):
        upgrade_database(pg_engine, organization_id="org_Chosen")
    with pg_engine.connect() as connection:
        assert current_revision(connection) is None
        assert recognize(connection) == "0001_legacy"
        assert rows(connection, "products")[0]["price"] == Decimal("12.34")


def test_concurrent_migrator_is_rejected(pg_engine):
    with pg_engine.begin() as other:
        other.execute(text("SELECT pg_advisory_xact_lock(1937076273, 20261105)"))
        with pytest.raises(SchemaError, match="Otra migración"):
            upgrade_database(pg_engine)


def test_sqlite_startup_never_creates_tables():
    engine = create_engine("sqlite:///:memory:")
    with pytest.raises(SchemaError, match="PostgreSQL"):
        check_database(engine)
    assert inspect(engine).get_table_names() == []


def test_direct_stamp_is_disabled():
    config = Config(str(ROOT.parent / "alembic.ini"))
    with pytest.raises(RuntimeError, match="stamp directo"):
        command.stamp(config, "head")


def test_startup_lifespan_checks_without_migrating(pg_engine, monkeypatch):
    from fastapi.testclient import TestClient
    import app.database as database
    from app.main import app
    monkeypatch.setattr(database, "engine", pg_engine)
    with pytest.raises(SchemaError, match="sin versión"):
        with TestClient(app):
            pass
    assert inspect(pg_engine).get_table_names() == []
    upgrade_database(pg_engine)
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}


def test_sql_error_rolls_back_entire_upgrade(pg_engine, monkeypatch):
    with pg_engine.begin() as connection:
        historical(connection, "0003_roles")
    original = command.upgrade
    def broken(config, target):
        original(config, target)
        config.attributes["connection"].exec_driver_sql("ALTER TABLE table_that_does_not_exist ADD COLUMN nope integer")
    monkeypatch.setattr(command, "upgrade", broken)
    from sqlalchemy.exc import DBAPIError
    with pytest.raises(DBAPIError):
        upgrade_database(pg_engine)
    with pg_engine.connect() as connection:
        assert current_revision(connection) is None
        assert recognize(connection) == "0003_roles"


def test_empty_dry_run_does_not_leave_version_table(pg_engine):
    upgrade_database(pg_engine, dry_run=True)
    assert inspect(pg_engine).get_table_names() == []


def test_startup_with_runtime_role_without_ddl_permissions(pg_engine):
    from uuid import uuid4
    upgrade_database(pg_engine)
    role = "runtime_test_" + uuid4().hex
    with pg_engine.begin() as connection:
        connection.exec_driver_sql(f'CREATE ROLE "{role}" NOLOGIN')
        connection.exec_driver_sql(f'GRANT USAGE ON SCHEMA public TO "{role}"')
        connection.exec_driver_sql(f'GRANT SELECT ON ALL TABLES IN SCHEMA public TO "{role}"')
    runtime = create_engine(pg_engine.url, connect_args={"options": f"-c role={role}"})
    try:
        with runtime.connect() as connection:
            assert not connection.scalar(text("SELECT has_schema_privilege(current_user, 'public', 'CREATE')"))
        check_database(runtime)
    finally:
        runtime.dispose()
        with pg_engine.begin() as connection:
            connection.exec_driver_sql(f'DROP OWNED BY "{role}"')
            connection.exec_driver_sql(f'DROP ROLE "{role}"')


def test_revisions_upgrade_preserves_orders_and_closures(pg_engine):
    with pg_engine.begin() as connection:
        command.upgrade(alembic_config(connection), "0006_schema_contract")
        connection.exec_driver_sql("""
            INSERT INTO orders(organization_id, supplier, supplier_key, total, order_date, original_expected_date,
                               expected_date, delivered, payment_status, payment_method, cash_amount, mp_amount,
                               billing, notes, reschedule_count, missed_closures)
            VALUES ('org_Keep', 'Proveedor', 'proveedor', 100.01, '2026-10-16', '2026-10-17', '2026-10-19',
                    false, 'debt', 'mixed', 50.00, 50.01, 'white', 'nota', 1, '["2026-10-17"]');
            INSERT INTO cash_closures(organization_id, date, amounts, total, sales_total, status, confirmed_at)
            VALUES ('org_Keep', '2026-10-17', '{"cash": ["1.00", "0.00"]}', 1.00, 0.30, 'confirmed', now());
        """)
        before = {t: rows(connection, t) for t in ("orders", "cash_closures")}
    with pytest.raises(SchemaError, match="0006_schema_contract"):
        check_database(pg_engine)
    assert upgrade_database(pg_engine)["from"] == "0006_schema_contract"
    check_database(pg_engine)
    with pg_engine.connect() as connection:
        for table, old in before.items():
            (row,) = rows(connection, table)
            after = dict(row)
            assert after.pop("revision") == 1
            if table == "orders":
                assert after.pop("cancelled_at") is None
            assert dict(after) == dict(old[0])


def test_order_idempotency_upgrade_from_0007(pg_engine):
    with pg_engine.begin() as connection:
        command.upgrade(alembic_config(connection), "0007_revisions")
        connection.exec_driver_sql("""
            INSERT INTO orders(organization_id, supplier, supplier_key, total, order_date, original_expected_date,
                expected_date, delivered, payment_status, payment_method, cash_amount, mp_amount,
                billing, notes, reschedule_count, missed_closures, revision)
            VALUES ('org_Keep', 'Proveedor', 'proveedor', 100.01, '2026-10-16', '2026-10-17', '2026-10-19',
                false, 'debt', 'mixed', 50.00, 50.01, 'white', 'nota', 1, '[]', 4)
        """)
        before = rows(connection, "orders")
    assert upgrade_database(pg_engine)["from"] == "0007_revisions"
    check_database(pg_engine)
    with pg_engine.connect() as connection:
        assert [{k: v for k, v in row.items() if k != "cancelled_at"} for row in rows(connection, "orders")] == [dict(row) for row in before]
        assert connection.scalar(text("SELECT count(*) FROM order_creations")) == 0


def test_previous_unversioned_orm_still_adoptable(pg_engine):
    Base.metadata.create_all(pg_engine)
    with pg_engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE sales DROP COLUMN name")
        connection.exec_driver_sql("DROP TABLE order_creations")
        # Índices de 0012_growth_indexes (los parciales de orders caen con cancelled_at).
        connection.exec_driver_sql("DROP INDEX ix_products_org_updated, ix_products_org_name, ix_products_org_price, ix_products_org_pending_updated, ix_sales_org_date_created")
        connection.exec_driver_sql("DROP TABLE cash_closure_events")
        connection.exec_driver_sql("DROP TABLE order_events, order_payments")
        connection.exec_driver_sql("ALTER TABLE orders DROP CONSTRAINT uq_orders_org_id")
        connection.exec_driver_sql("ALTER TABLE sale_items DROP CONSTRAINT fk_sale_items_org_sale")
        connection.exec_driver_sql("ALTER TABLE sales DROP CONSTRAINT uq_sales_org_id")
        connection.exec_driver_sql("ALTER TABLE sale_items ADD CONSTRAINT sale_items_sale_id_fkey FOREIGN KEY (sale_id) REFERENCES sales(id)")
        connection.exec_driver_sql("ALTER TABLE orders DROP COLUMN cancelled_at")
        assert recognize(connection) == "0007_revisions"
    assert upgrade_database(pg_engine)["from"] == "0007_revisions"
    check_database(pg_engine)
