"""Infrastructure-only probe. Never queries tenant/business tables."""
from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app.database import DATABASE_URL
from schema_migrations.schema import HEAD


@lru_cache(maxsize=1)
def probe_engine():
    return create_engine(DATABASE_URL, poolclass=NullPool, connect_args={
        "connect_timeout": 2, "options": "-c statement_timeout=2000 -c lock_timeout=2000",
    })


def check_readiness():
    # Independent connection: a saturated business pool cannot hold this probe.
    with probe_engine().connect() as connection:
        connection.execute(text("SELECT 1"))
        versions = list(connection.scalars(text("SELECT version_num FROM alembic_version")))
        if versions != [HEAD]:
            raise RuntimeError("schema revision mismatch")
