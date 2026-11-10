"""Frozen transition 0008_order_idempotency."""
from pathlib import Path
from alembic import op

revision = "0008_order_idempotency"
down_revision = "0007_revisions"
branch_labels = None
depends_on = None


def upgrade():
    sql = (Path(__file__).resolve().parents[2] / "schema_migrations" / "sql" / "0008_order_idempotency.sql").read_text(encoding="utf-8")
    op.get_bind().exec_driver_sql(sql)


def downgrade():
    raise RuntimeError("Downgrade destructivo deshabilitado: usar migración correctiva revisada.")
