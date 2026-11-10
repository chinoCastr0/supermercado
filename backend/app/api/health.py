"""Public probes: no identities, connection strings or exception details."""
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from app.readiness import check_readiness

router = APIRouter(tags=["Health"])


@router.get("/health", include_in_schema=False)
@router.get("/health/live", include_in_schema=False)
def liveness():
    return JSONResponse({"status": "ok"}, headers={"Cache-Control": "no-store"})


@router.get("/health/ready", include_in_schema=False)
def readiness():
    try:
        check_readiness()
    except Exception:
        return JSONResponse({"status": "unavailable"}, status_code=503,
                            headers={"Cache-Control": "no-store"})
    return JSONResponse({"status": "ready"}, headers={"Cache-Control": "no-store"})
