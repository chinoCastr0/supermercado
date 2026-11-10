from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api import health
from app import readiness


def test_liveness_independent_readiness_failure_and_recovery(monkeypatch):
    app = FastAPI()
    app.include_router(health.router)
    state = {"fail": True}

    def check():
        if state["fail"]:
            raise RuntimeError("postgresql://private:password@internal/database")

    monkeypatch.setattr(health, "check_readiness", check)
    with TestClient(app) as client:
        for path in ("/health", "/health/live"):
            assert client.get(path).json() == {"status": "ok"}
        response = client.get("/health/ready")
        assert response.status_code == 503
        assert response.json() == {"status": "unavailable"}
        assert response.headers["cache-control"] == "no-store"
        state["fail"] = False
        assert client.get("/health/ready").json() == {"status": "ready"}


def test_readiness_revision_and_database_recovery(pg_engine, monkeypatch):
    from sqlalchemy import create_engine, text
    from scripts.migrate_database import upgrade_database
    monkeypatch.setattr(readiness, "probe_engine", lambda: pg_engine)
    assert health.readiness().status_code == 503
    upgrade_database(pg_engine)
    assert health.readiness().status_code == 200
    with pg_engine.begin() as connection:
        connection.execute(text("UPDATE alembic_version SET version_num = 'outdated'"))
    assert health.readiness().status_code == 503
    with pg_engine.begin() as connection:
        connection.execute(text("UPDATE alembic_version SET version_num = :head"), {"head": readiness.HEAD})
    assert health.readiness().status_code == 200
    # Real connection failure, without stopping or changing the shared server.
    unavailable = create_engine(pg_engine.url.set(database=pg_engine.url.database + "_absent"),
                                connect_args={"connect_timeout": 2})
    try:
        monkeypatch.setattr(readiness, "probe_engine", lambda: unavailable)
        assert health.readiness().status_code == 503
    finally:
        unavailable.dispose()
    monkeypatch.setattr(readiness, "probe_engine", lambda: pg_engine)
    assert health.readiness().status_code == 200
