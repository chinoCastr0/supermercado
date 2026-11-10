"""Borradores, confirmación y reapertura de cierres con control optimista.

Cada escritura bloquea la fila y exige la revisión que vio el operador
(0 = todavía no existe). Confirmar recibe los importes revisados y los guarda
y congela en la misma transacción: no depende de un guardado previo. Una
revisión vieja devuelve 409 con el estado vigente y no modifica nada.
"""
from datetime import date as Date, datetime, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import IntegrityError
from app.tenancy import TenantStore, for_org
from app import permissions
from app.auth import AuthContext, require_permission, require_admin
from app.concurrency import revision_conflict
from app.dependencies import get_tenant_db
from app.models.cash_closure import CashClosure, CashClosureEvent
from app.schemas.cash_closure import ClosureResponse, ClosureWrite, ReopenWrite
from app.services.sales_totals import bounded, sales_total

router = APIRouter(prefix="/cash-closures", tags=["Cash closures"])
manage_access = require_permission(permissions.CLOSURES_MANAGE)
STALE = "Otro usuario modificó este cierre después de que lo abriste. No se guardó ningún cambio."


def get_closure(db, org, date, lock=False):
    db = for_org(db, org)
    query = db.select(CashClosure).where(CashClosure.organization_id == org, CashClosure.date == date)
    return db.scalar(query.with_for_update() if lock else query)


def response(record, db, org, date):
    db = for_org(db, org)
    system = record.sales_total if record and record.status == "confirmed" else sales_total(db, org, date)
    total = record.total if record else Decimal("0.00")
    return {"date": date, "amounts": record.amounts if record else {
        "cash": ["0.00", "0.00"], "transfers": ["0.00"], "posnet": ["0.00"], "orders": ["0.00"]},
        "total": total, "sales_total": system, "difference": total-system,
        "status": record.status if record else "draft",
        "confirmed_at": record.confirmed_at if record else None,
        "revision": record.revision if record else 0}


def conflict(db, org, date, message=STALE):
    """Descarta la transacción y devuelve el estado confirmado actual."""
    db = for_org(db, org)
    db.rollback()
    current = ClosureResponse.model_validate(response(get_closure(db, org, date), db, org, date)).model_dump(mode="json")
    db.rollback()
    return revision_conflict(message, current)


def normalized(payload):
    amounts = payload.amounts.model_dump()
    stored = {key: [format(value, ".2f") for value in values] for key, values in amounts.items()}
    total = bounded(sum((amount for group in amounts.values() for amount in group), Decimal("0.00")))
    return stored, total


def record_event(db, record, ctx, kind):
    # Usar sólo valores persistidos: reabrir no recalcula la foto de ventas previa.
    db = for_org(db, ctx.org_id)
    try:
        db.flush()  # El padre existe antes de insertar el evento; mismo commit.
    except IntegrityError:
        raise conflict(db, ctx.org_id, record.date,
                       "Otro usuario creó este cierre mientras lo editabas. No se guardó ningún cambio.")
    snapshot = ClosureResponse.model_validate({
        "date": record.date, "amounts": record.amounts, "total": record.total,
        "sales_total": record.sales_total, "difference": record.total - record.sales_total,
        "status": record.status, "confirmed_at": record.confirmed_at, "revision": record.revision,
    }).model_dump(mode="json")
    db.add(CashClosureEvent(organization_id=ctx.org_id, date=record.date,
        revision=record.revision, kind=kind, actor_id=ctx.user_id, snapshot=snapshot))


def writable(db, ctx, date, payload):
    """Fila bloqueada (o None si no existe) cuya revisión coincide con la esperada."""
    db = for_org(db, ctx.org_id)
    record = get_closure(db, ctx.org_id, date, True)
    if (record.revision if record else 0) != payload.expected_revision:
        raise conflict(db, ctx.org_id, date)
    if record and record.status == "confirmed":
        raise HTTPException(409, "El cierre está confirmado. Un administrador debe reabrirlo.")
    if record is None:
        # Se agrega a la sesión al final: sales_total no debe autoflushear una fila incompleta.
        record = CashClosure(organization_id=ctx.org_id, date=date, status="draft", revision=0)
    return record


def commit(db, ctx, date):
    db = for_org(db, ctx.org_id)
    try:
        db.commit()
    except IntegrityError:
        # Creación simultánea: la unicidad (organización, fecha) decide.
        raise conflict(db, ctx.org_id, date, "Otro usuario creó este cierre mientras lo editabas. No se guardó ningún cambio.")


@router.get("/{date}", response_model=ClosureResponse)
def read_closure(date: Date, db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(manage_access)):
    db = for_org(db, ctx.org_id)
    return response(get_closure(db, ctx.org_id, date), db, ctx.org_id, date)


@router.get("/{date}/history")
def history(date: Date, after_revision: int = Query(default=0, ge=0),
            limit: int = Query(default=100, ge=1, le=500),
            db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(manage_access)):
    db = for_org(db, ctx.org_id)
    rows = db.scalars(db.select(CashClosureEvent).where(
        CashClosureEvent.organization_id == ctx.org_id, CashClosureEvent.date == date,
        CashClosureEvent.revision > after_revision).order_by(CashClosureEvent.revision).limit(limit)).all()
    return [{"id": row.id, "kind": row.kind, "actor_id": row.actor_id,
             "occurred_at": row.occurred_at, "revision": row.revision, "snapshot": row.snapshot} for row in rows]


@router.put("/{date}", response_model=ClosureResponse)
def save_closure(date: Date, payload: ClosureWrite, db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(manage_access)):
    db = for_org(db, ctx.org_id)
    record = writable(db, ctx, date, payload)
    record.amounts, record.total = normalized(payload)
    record.sales_total = sales_total(db, ctx.org_id, date)
    record.revision += 1
    db.add(record)
    commit(db, ctx, date)
    return response(record, db, ctx.org_id, date)


@router.post("/{date}/confirm", response_model=ClosureResponse)
def confirm_closure(date: Date, payload: ClosureWrite, db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(manage_access)):
    """Guarda y congela exactamente los importes enviados, en una transacción.

    Reintento tras perder la respuesta: si la única escritura posterior a la
    revisión esperada fue esta misma confirmación (mismos importes), devuelve
    el cierre confirmado sin tomar otra foto de ventas."""
    db = for_org(db, ctx.org_id)
    amounts, total = normalized(payload)
    current = get_closure(db, ctx.org_id, date, True)
    if (current and current.status == "confirmed" and current.revision == payload.expected_revision + 1
            and current.amounts == amounts):
        return response(current, db, ctx.org_id, date)
    record = writable(db, ctx, date, payload)
    record.amounts, record.total = amounts, total
    record.sales_total = sales_total(db, ctx.org_id, date)
    record.status = "confirmed"
    record.confirmed_at = datetime.now(timezone.utc)
    record.revision += 1
    db.add(record)
    record_event(db, record, ctx, "confirmed")
    commit(db, ctx, date)
    return response(record, db, ctx.org_id, date)


@router.post("/{date}/reopen", response_model=ClosureResponse)
def reopen_closure(date: Date, payload: ReopenWrite, db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(require_admin)):
    db = for_org(db, ctx.org_id)
    record = get_closure(db, ctx.org_id, date, True)
    if record is None:
        raise HTTPException(404, "Cierre no encontrado.")
    if (record.status == "draft" and record.revision == payload.expected_revision + 1
            and db.scalar(db.select(CashClosureEvent.id).where(
                CashClosureEvent.organization_id == ctx.org_id, CashClosureEvent.date == date,
                CashClosureEvent.revision == record.revision, CashClosureEvent.kind == "reopened"))):
        return response(record, db, ctx.org_id, date)  # Reintento de esta misma reapertura.
    if record.revision != payload.expected_revision:
        raise conflict(db, ctx.org_id, date)
    if record.status != "confirmed":
        raise HTTPException(409, "El cierre no está confirmado.")
    record.status = "draft"
    record.confirmed_at = None
    record.revision += 1
    record_event(db, record, ctx, "reopened")
    db.commit()
    return response(record, db, ctx.org_id, date)
