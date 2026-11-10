"""Test-only entrypoint. Not imported by app.main or copied into its image.

Always uses a newly created temporary SQLite database, never environment DBs.
No flag in the production application can enable this identity provider.
"""
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import asynccontextmanager

os.environ.update(PYTHON_DOTENV_DISABLED="1", POSTGRES_HOST="",
                  DATABASE_URL="sqlite:///:memory:", CLERK_SECRET_KEY="sk_test_fake_offline")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi import HTTPException, Request
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.main import app
from app.database import Base, get_db
from app.auth import AuthContext, get_auth_context
from app import permissions


@asynccontextmanager
async def disposable_lifespan(app):
    with TemporaryDirectory(prefix="supermercado-e2e-") as directory:
        engine = create_engine("sqlite:///" + str(Path(directory) / "disposable.db"),
                               connect_args={"check_same_thread": False})
        Base.metadata.create_all(engine)

        def database():
            with Session(engine) as session:
                yield session

        app.dependency_overrides[get_db] = database
        try:
            yield
        finally:
            app.dependency_overrides.pop(get_db, None)
            engine.dispose()


def test_identity(request: Request):
    value = request.headers.get("authorization", "").removeprefix("Bearer ")
    parts = value.split(":")
    if len(parts) != 3 or parts[0] != "e2e" or not parts[1].startswith("org_e2e_") or parts[2] not in {"admin", "member"}:
        raise HTTPException(401, "Test identity required")
    role = "org:" + parts[2]
    return AuthContext("user_e2e_" + parts[2], parts[1], role,
                       permissions.ALL if role == "org:admin" else frozenset({permissions.PRODUCTS_READ}))


app.router.lifespan_context = disposable_lifespan
app.dependency_overrides[get_auth_context] = test_identity

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8019)
