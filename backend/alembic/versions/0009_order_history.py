"""Durable order history and explicit legacy baseline."""
from pathlib import Path
from alembic import op

revision = "0009_order_history"
down_revision = "0008_order_idempotency"
branch_labels = None
depends_on = None


def upgrade():
    sql = (Path(__file__).resolve().parents[2] / "schema_migrations" / "sql" / "0009_order_history.sql").read_text(encoding="utf-8")
    op.get_bind().exec_driver_sql(sql)


def downgrade():
    raise RuntimeError("Downgrade destructivo deshabilitado: usar migración correctiva revisada.")
