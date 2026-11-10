"""Only the checked runner may adopt or mutate a database.

Sharing its connection makes recognition, stamping, DDL and verification one
PostgreSQL transaction. Direct stamp/upgrade would bypass the schema contract.
"""
from alembic import context

config = context.config
connection = config.attributes.get("connection")
if connection is None or not config.attributes.get("checked_runner"):
    raise RuntimeError("Usar python -m scripts.migrate_database check|upgrade; stamp directo no está permitido.")
if context.is_offline_mode():
    raise RuntimeError("La migración exige inspeccionar PostgreSQL; modo offline no permitido.")
context.configure(connection=connection, target_metadata=None, transactional_ddl=True)
with context.begin_transaction():
    context.run_migrations()
