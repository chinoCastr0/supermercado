"""Migración con legado y carreras de pagos/anulaciones en PostgreSQL descartable."""
import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.models.order import OrderEvent, OrderPayment
from scripts.migrate_database import alembic_config, upgrade_database
from test_concurrency_postgres import pg_api, race, LOCK_ORDER, client, create_order_body


def test_legacy_baseline_is_not_a_fabricated_payment(pg_engine):
    with pg_engine.begin() as c:
        command.upgrade(alembic_config(c), "0008_order_idempotency")
        c.exec_driver_sql("""INSERT INTO orders(organization_id,supplier,supplier_key,total,order_date,original_expected_date,
            expected_date,delivered,payment_status,payment_method,cash_amount,mp_amount,billing,notes,reschedule_count,missed_closures,revision)
            VALUES ('org_a','Legado','legado',100.01,'2026-10-16','2026-10-17','2026-10-19',true,'paid','mixed',50.00,50.01,'white','nota',1,'["2026-10-17"]',4)""")
        before = dict(c.execute(text("SELECT * FROM orders")).mappings().one())
    upgrade_database(pg_engine)
    upgrade_database(pg_engine)
    with Session(pg_engine) as db:
        baseline = db.query(OrderEvent).one()
        assert baseline.kind == "legacy" and baseline.actor_id is None and baseline.before is None
        assert baseline.after["revision"] == 4 and baseline.after["payment_status"] == "paid"
        assert baseline.after["total"] == "100.01" and baseline.occurred_at
        assert db.query(OrderPayment).count() == 0
        after = dict(db.execute(text("SELECT * FROM orders")).mappings().one())
        assert after.pop("cancelled_at") is None
        assert after == before


@pytest.mark.parametrize("first_action,second_action", [("pay", "pay"), ("pay", "cancel"), ("cancel", "pay"), ("cancel", "cancel")])
def test_concurrent_actions_record_only_winner(pg_api, first_action, second_action):
    app, engine = pg_api
    row = client(app).post("/orders", json=create_order_body()).json()
    def action(name):
        return lambda c: c.post(f'/orders/{row["id"]}/{name}', json={"expected_revision": 1})
    first, second = race(app, engine, LOCK_ORDER, {"id": row["id"]}, action(first_action), action(second_action))
    assert first.status_code == 200 and second.status_code == 409
    with Session(engine) as db:
        events = db.query(OrderEvent).order_by(OrderEvent.sequence).all()
        assert [e.kind for e in events] == ["created", "paid" if first_action == "pay" else "cancelled"]
        assert db.query(OrderPayment).count() == (1 if first_action == "pay" else 0)
        assert events[-1].after["revision"] == 2
