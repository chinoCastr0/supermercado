"""Indexes for server-side pagination, sorting and SQL aggregates."""
from pathlib import Path
from alembic import op

revision = "0012_growth_indexes"
down_revision = "0011_tenant_relations"
branch_labels = None
depends_on = None


def upgrade():
    sql = (Path(__file__).resolve().parents[2] / "schema_migrations" / "sql" / "0012_growth_indexes.sql").read_text(encoding="utf-8")
    op.get_bind().exec_driver_sql(sql)


def downgrade():
    raise RuntimeError("Downgrade deshabilitado: usar migración correctiva revisada.")
