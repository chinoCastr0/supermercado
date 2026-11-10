"""Composición de FastAPI: rutas, CORS y disponibilidad del proceso.

El lifespan valida el esquema sin DDL; importar este módulo no migra la base.
Las rutas de negocio exigen una sesión de Clerk válida con organización activa
y el permiso de cada endpoint (ver app.auth). Los probes públicos distinguen
proceso vivo (/health, /health/live) de conexión y revisión de PostgreSQL
(/health/ready)."""

from contextlib import asynccontextmanager

import app.models  # Registra los modelos; no crea tablas.
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.products import router as products_router
from app.api.labels import router as labels_router
from app.api.offers import router as offers_router
from app.api.missing_products import router as missing_products_router
from app.api.members import router as members_router
from app.api.sales import router as sales_router
from app.api.cash_closures import router as closures_router
from app.api.orders import router as orders_router
from app.auth import get_auth_context
from app.config import get_allowed_origins
from app.database import initialize_database
from app.api.health import router as health_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize_database()
    yield


app = FastAPI(
    title="Sistema Supermercado",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_allowed_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "Content-Disposition",
        "X-Print-Batch-Id",
        "X-Print-Product-Count",
        "X-Print-Skipped-Ids",
        "X-Print-Warnings",
    ],
)

# Base para todo router de negocio: sesión válida y organización activa. Cada
# endpoint agrega además require_permission(...) según su acción.
_auth = [Depends(get_auth_context)]
app.include_router(products_router, dependencies=_auth)
app.include_router(labels_router, dependencies=_auth)
app.include_router(offers_router, dependencies=_auth)
app.include_router(missing_products_router, dependencies=_auth)
app.include_router(members_router, dependencies=_auth)
app.include_router(sales_router, dependencies=_auth)
app.include_router(closures_router, dependencies=_auth)
app.include_router(orders_router, dependencies=_auth)
app.include_router(health_router)


@app.get("/")
def root() -> dict[str, str]:
    """Devuelve un mensaje informativo; no comprueba acceso a la base."""
    return {
        "message": "API del supermercado funcionando",
    }
