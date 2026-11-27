"""Nombre opcional de venta, independiente de la identidad del cajero."""
from pathlib import Path
from alembic import op

revision = "0013_sale_name"
down_revision = "0012_growth_indexes"
branch_labels = None
depends_on = None


def upgrade():
    sql = (Path(__file__).resolve().parents[2] / "schema_migrations" / "sql" / "0013_sale_name.sql").read_text(encoding="utf-8")
    op.get_bind().exec_driver_sql(sql)


def downgrade():
    raise RuntimeError("Downgrade deshabilitado: usar migración correctiva revisada.")
