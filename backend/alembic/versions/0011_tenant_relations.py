"""Enforce organization ownership on durable parent/child relationships."""
from pathlib import Path
from alembic import op

revision = "0011_tenant_relations"
down_revision = "0010_closure_history"
branch_labels = None
depends_on = None


def upgrade():
    sql = (Path(__file__).resolve().parents[2] / "schema_migrations/sql/0011_tenant_relations.sql").read_text(encoding="utf-8")
    op.get_bind().exec_driver_sql(sql)


def downgrade():
    raise RuntimeError("Downgrade de aislamiento deshabilitado: usar migración correctiva revisada.")
