"""Conflictos recuperables de concurrencia, siempre sin cambios parciales.

revision_conflict: control optimista (409) con el estado vigente. El cliente
compara `current` con su borrador y decide explícitamente; el servidor nunca
fusiona ni sobrescribe. `code` permite distinguirlo de otros 409.

lock_conflict: PostgreSQL abortó la transacción por interbloqueo (40P01),
bloqueo no disponible (55P03) o serialización (40001). Se hace rollback de
toda la transacción y se responde 409 `lock_conflict` con retryable=true: la
operación completa puede repetirse tal cual porque no se aplicó nada.

Orden único de adquisición de bloqueos sobre productos (ver docs/ARQUITECTURA.md):
cada operación que bloquea varias filas de `products` lo hace con
`ORDER BY id` ascendente, en bloques también ascendentes; las altas nuevas se
insertan ordenadas por código de barras después de terminar los bloqueos.
Un lote de impresión se bloquea antes que sus productos.
"""
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException
from sqlalchemy.exc import DBAPIError

REVISION_CONFLICT = "revision_conflict"
LOCK_CONFLICT = "lock_conflict"
TRANSIENT_LOCK_CODES = frozenset({"40P01", "55P03", "40001"})


def revision_conflict(message: str, current: dict | None) -> HTTPException:
    return HTTPException(409, {
        "code": REVISION_CONFLICT,
        "message": message,
        "current_revision": current["revision"] if current else None,
        "current": current,
    })


def lock_error_code(exc: BaseException) -> str | None:
    """SQLSTATE de un error transitorio de bloqueo, o None si es otro error."""
    if not isinstance(exc, DBAPIError):
        return None
    original = getattr(exc, "orig", None)
    code = getattr(original, "pgcode", None) or getattr(original, "sqlstate", None)
    return code if code in TRANSIENT_LOCK_CODES else None


def lock_conflict(code: str) -> HTTPException:
    return HTTPException(409, {
        "code": LOCK_CONFLICT,
        "sqlstate": code,
        "retryable": True,
        "message": (
            "Otra operación estaba modificando los mismos productos. No se aplicó "
            "ningún cambio; podés repetir la operación."
        ),
    })


@contextmanager
def translate_lock_errors(db) -> Iterator[None]:
    """Convierte errores transitorios de bloqueo en 409 tras revertir todo."""
    try:
        yield
    except DBAPIError as exc:
        code = lock_error_code(exc)
        if code is None:
            raise
        db.rollback()
        raise lock_conflict(code) from None
