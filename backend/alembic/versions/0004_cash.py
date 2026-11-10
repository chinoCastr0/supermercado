"""Frozen transition 0004_cash. Never import live application models."""
from pathlib import Path
from alembic import op

revision = '0004_cash'
down_revision = '0003_roles'
branch_labels = None
depends_on = None


def upgrade():
    sql = (Path(__file__).resolve().parents[2] / 'schema_migrations' / 'sql' / '0004_cash.sql').read_text(encoding='utf-8')
    op.get_bind().exec_driver_sql(sql)


def downgrade():
    raise RuntimeError('Downgrade destructivo deshabilitado: restaurar backup o migración correctiva revisada.')
