"""Authenticated repository dependency, separate from raw infrastructure sessions."""
from fastapi import Depends
from app.auth import AuthContext, get_auth_context
from app.database import get_db
from app.tenancy import TenantStore, for_org


def get_tenant_db(db=Depends(get_db), ctx: AuthContext = Depends(get_auth_context)) -> TenantStore:
    return for_org(db, ctx.org_id)
