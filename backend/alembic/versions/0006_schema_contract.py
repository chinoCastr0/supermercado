"""Frozen transition 0006_schema_contract. Never import live application models."""
from pathlib import Path
from alembic import op

revision = '0006_schema_contract'
down_revision = '0005_orders'
branch_labels = None
depends_on = None


def upgrade():
    sql = (Path(__file__).resolve().parents[2] / 'schema_migrations' / 'sql' / '0006_schema_contract.sql').read_text(encoding='utf-8')
    op.get_bind().exec_driver_sql(sql)


def downgrade():
    raise RuntimeError('Downgrade destructivo deshabilitado: restaurar backup o migración correctiva revisada.')
