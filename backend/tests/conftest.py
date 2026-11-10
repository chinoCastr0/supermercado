"""Explicitly disposable PostgreSQL; each test gets a NEW database.

No fixture drops public on a supplied database. The supplied URL must identify
a loopback disposable maintenance database, with explicit opt-in. Only databases
created by this fixture are removed afterwards.
"""
import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


@pytest.fixture
def pg_engine():
    value = os.getenv("TEST_POSTGRES_URL")
    if not value:
        pytest.skip("TEST_POSTGRES_URL no definida")
    url = make_url(value)
    if (os.getenv("TEST_POSTGRES_DISPOSABLE") != "1"
        or url.host not in {"127.0.0.1", "localhost"}
        or not (url.database or "").endswith("_disposable")):
        pytest.fail("PostgreSQL requiere TEST_POSTGRES_DISPOSABLE=1, loopback y base *_disposable")
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    name = "migration_test_" + uuid4().hex
    with admin.connect() as connection:
        assert connection.scalar(text("SELECT current_database()")) == url.database
        connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
    engine = create_engine(url.set(database=name))
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE "{name}" WITH (FORCE)')
        admin.dispose()
