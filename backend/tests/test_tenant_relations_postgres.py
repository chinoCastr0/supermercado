"""Explicit disposable PostgreSQL: upgrade validation and failed upgrade rollback."""
import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from scripts.migrate_database import alembic_config, upgrade_database
from schema_migrations.schema import check_database, current_revision
from test_tenant_store import test_database_rejects_cross_organization_parent_even_without_repository as check_relation


@pytest.mark.parametrize('kind',['sale_item','order_event','order_payment','closure_event'])
def test_database_relationships(pg_engine,kind):
    upgrade_database(pg_engine)
    check_database(pg_engine)
    with Session(pg_engine) as db:
        check_relation(db,kind)


def test_legacy_cross_organization_relation_aborts_upgrade(pg_engine):
    with pg_engine.begin() as c:
        command.upgrade(alembic_config(c),'0010_closure_history')
        c.exec_driver_sql("""INSERT INTO sales(organization_id,client_id,cashier,date,total,paid,change)
            VALUES ('b','test','user','2026-11-07',1,1,0)""")
        c.exec_driver_sql("""INSERT INTO sale_items(organization_id,sale_id,kind,name,barcode,price,quantity,subtotal)
            VALUES ('a',1,'manual','Similar','',1,1,1)""")
    with pytest.raises(IntegrityError):
        upgrade_database(pg_engine)
    with pg_engine.connect() as c:
        assert current_revision(c)=='0010_closure_history'
        assert c.scalar(text('SELECT organization_id FROM sale_items'))=='a'
        assert c.scalar(text("SELECT count(*) FROM pg_constraint WHERE conname='uq_sales_org_id'"))==0
