"""Consultas proyectan calendario sin escribir ni bloquear filas.

Editar, registrar entrega y eliminar exigen la revisión que vio el operador:
se compara después de bloquear la fila y una revisión vieja devuelve 409 sin
cambios. La reprogramación automática no incrementa la revisión.
"""
import calendar
import hashlib
import json
from datetime import date as Date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from sqlalchemy import String, and_, case, cast, func, not_, or_
from sqlalchemy.exc import IntegrityError
from app.tenancy import TenantStore, for_org
from app import permissions
from app.auth import AuthContext, require_admin, require_permission
from app.dependencies import get_tenant_db
from app.models.order import Order, OrderCreation, OrderEvent, OrderPayment
from app.concurrency import revision_conflict
from app.schemas.order import DeliveryWrite, OrderResponse, OrderUpdate, OrderCreate, OrderAction
from app.services import orders as service
from app.services import order_history as history
from app.services.orders import ZERO
from app.tenancy import get_owned

router = APIRouter(prefix="/orders", tags=["Orders"])
read_access = require_permission(permissions.ORDERS_READ)
delivery_access = require_permission(permissions.ORDERS_DELIVER)


MAX_WINDOW_DAYS = 62
MAX_WINDOW_ORDERS = 5000
MAX_PAGE_SIZE = 100
READY_DAYS = 6


def active(org):
    return [Order.organization_id == org, Order.cancelled_at.is_(None)]


def pending_overdue(target):
    """Pendientes activos con fecha guardada anterior al día hábil de referencia.

    calendar_state los proyecta exactamente a `target`."""
    return and_(Order.delivered.is_(False), Order.expected_date < target)


def projected_raw(target):
    """Fecha prevista proyectada, cruda: business_day() de este valor es la que
    devuelve calendar_state para pedidos activos. Sirve para filtrar/agrupar/ordenar."""
    return case((pending_overdue(target), target), else_=Order.expected_date)


def project_rows(db, statement, day):
    # Leer mappings evita que una proyección pueda ensuciar instancias ORM.
    with db.no_autoflush:
        rows = db.execute(statement).mappings().all()
    return [service.project_order(row, day) for row in rows]


def window_condition(start, end, target):
    """Pedidos activos cuya fecha prevista proyectada cae en [start, end].

    La rama BETWEEN usa ix_orders_org_expected; los pendientes vencidos (que se
    proyectan a target) usan el índice parcial de pendientes."""
    lo, hi = service.raw_from(start), service.raw_to(end)
    condition = and_(Order.expected_date.between(lo, hi), not_(pending_overdue(target)))
    if lo <= target <= hi:
        condition = or_(condition, pending_overdue(target))
    return condition


def page_info(page, page_size, total):
    return {"page": page, "page_size": page_size, "total": total}


def projected_response(row, day):
    return OrderResponse.model_validate(service.project_order(
        {column.key: getattr(row, column.key) for column in Order.__table__.columns}, day))


def owned(db, ctx, id, expected_revision):
    """Fila bloqueada y vigente; la comparación ocurre después del FOR UPDATE."""
    db = for_org(db, ctx.org_id)
    row = get_owned(db, Order, id, ctx.org_id, lock=True)
    if row is None:
        raise HTTPException(404, "Pedido no encontrado. Puede que otro usuario lo haya eliminado.")
    if row.revision != expected_revision:
        current = projected_response(row, service.today()).model_dump(mode="json")
        db.rollback()
        raise revision_conflict("Otro usuario modificó este pedido después de que lo abriste. No se guardó ningún cambio.", current)
    if row.cancelled_at is not None:
        raise HTTPException(409, {"code": "order_cancelled", "message": "El pedido está anulado y no admite cambios."})
    return row


def mark_delivery(row, delivered):
    if delivered and not row.delivered:
        day = service.today()
        if not service.is_business_day(day) or day < row.order_date:
            raise HTTPException(422, "La llegada debe registrarse en un día hábil posterior o igual al pedido")
        row.arrived_date = day
    elif not delivered:
        row.arrived_date = None
    row.delivered = delivered


@router.get("", response_model=list[OrderResponse])
def list_orders(expected_from: Date, expected_to: Date, db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(read_access)):
    """Pedidos activos cuya llegada prevista (proyectada) cae en la ventana.

    La ventana es obligatoria (máximo 63 días): el calendario pide su mes y
    nunca el historial completo. Orden: fecha prevista proyectada, id."""
    db = for_org(db, ctx.org_id)
    db.read_snapshot()  # Total, indicadores y página de una misma foto.
    if expected_to < expected_from or (expected_to - expected_from).days > MAX_WINDOW_DAYS:
        raise HTTPException(422, f"La ventana debe tener entre 1 y {MAX_WINDOW_DAYS + 1} días")
    day = service.today()
    target = service.business_day(day)
    statement = (db.select(Order.__table__).where(*active(ctx.org_id), window_condition(expected_from, expected_to, target))
                 .order_by(projected_raw(target), Order.id).limit(MAX_WINDOW_ORDERS + 1))
    rows = project_rows(db, statement, day)
    if len(rows) > MAX_WINDOW_ORDERS:
        raise HTTPException(422, f"La ventana supera {MAX_WINDOW_ORDERS} pedidos; acotá el período.")
    # El SQL ordena por fecha cruda; un domingo se proyecta al lunes siguiente.
    return sorted(rows, key=lambda row: (row.expected_date, row.id))


@router.get("/summary")
def summary(db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(read_access)):
    """Indicadores del panel calculados sobre todos los pedidos activos, en SQL.

    due: pendientes que hoy (día hábil) deben llegar, con su detalle.
    ready: deuda en efectivo/MP por llegada prevista para los próximos 6 días hábiles.
    overdue: deuda de pedidos ya recibidos con llegada anterior a hoy.
    Mismas reglas que calculaba el cliente sobre la lista completa."""
    db = for_org(db, ctx.org_id)
    db.read_snapshot()  # Total, indicadores y página de una misma foto.
    day = service.today()
    target = service.business_day(day)
    due = []
    if service.is_business_day(day):
        due = project_rows(db, db.select(Order.__table__).where(
            *active(ctx.org_id), Order.delivered.is_(False), Order.expected_date <= day)
            .order_by(Order.id), day)  # Todos se proyectan a hoy.
    ready_days = [target]
    while len(ready_days) < READY_DAYS:
        ready_days.append(service.business_day(ready_days[-1] + timedelta(days=1)))
    key = projected_raw(target)
    buckets = {d: [ZERO, ZERO] for d in ready_days}
    for raw, cash, mp in db.execute(db.select(key, func.sum(Order.cash_amount), func.sum(Order.mp_amount))
            .where(*active(ctx.org_id), Order.payment_status == "debt",
                   key.between(service.raw_from(ready_days[0]), service.raw_to(ready_days[-1])))
            .group_by(key)).all():
        bucket = buckets[service.business_day(raw)]
        bucket[0] += cash
        bucket[1] += mp
    overdue_count, overdue_cash, overdue_mp = db.execute(db.select(
        func.count(Order.id), func.coalesce(func.sum(Order.cash_amount), 0), func.coalesce(func.sum(Order.mp_amount), 0))
        .where(*active(ctx.org_id), Order.delivered.is_(True), Order.payment_status == "debt",
               Order.expected_date < service.raw_from(day))).one()
    cancelled = db.scalar(db.select(func.count(Order.id)).where(
        Order.organization_id == ctx.org_id, Order.cancelled_at.is_not(None)))
    return jsonable_encoder({
        "today": day,
        "due": [OrderResponse.model_validate(o) for o in due],
        "ready": [{"date": d, "cash": cash, "mp": mp} for d, (cash, mp) in buckets.items()],
        "overdue": {"count": overdue_count, "cash": Decimal(overdue_cash), "mp": Decimal(overdue_mp)},
        "cancelled_count": cancelled,
    }, custom_encoder={Decimal: money})


@router.get("/cancelled")
def cancelled_orders(page: int = Query(default=1, ge=1, le=100_000), page_size: int = Query(default=20, ge=1, le=MAX_PAGE_SIZE),
                     db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(read_access)):
    """Anulados paginados, más recientes primero (cancelled_at, id descendentes)."""
    db = for_org(db, ctx.org_id)
    db.read_snapshot()  # Total, indicadores y página de una misma foto.
    condition = [Order.organization_id == ctx.org_id, Order.cancelled_at.is_not(None)]
    total = db.scalar(db.select(func.count(Order.id)).where(*condition))
    rows = project_rows(db, db.select(Order.__table__).where(*condition)
                        .order_by(Order.cancelled_at.desc(), Order.id.desc())
                        .offset((page - 1) * page_size).limit(page_size), service.today())
    return {"items": [OrderResponse.model_validate(o) for o in rows], **page_info(page, page_size, total)}


@router.get("/suppliers", response_model=list[str])
def suppliers(db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(read_access)):
    """Un nombre por proveedor normalizado: el del pedido activo más reciente."""
    db = for_org(db, ctx.org_id)
    rows = db.execute(db.select(Order.supplier_key, Order.supplier, func.max(Order.id))
                      .where(*active(ctx.org_id)).group_by(Order.supplier_key, Order.supplier)).all()
    latest = {}
    for key, name, last_id in sorted(rows, key=lambda row: row[2]):
        latest[key] = name
    return sorted(latest.values(), key=service.supplier_key)


def period_bounds(period, date):
    start = service.week_start(date) if period == "week" else date.replace(day=1)
    end = start + timedelta(days=5) if period == "week" else date.replace(day=calendar.monthrange(date.year, date.month)[1])
    return start, end


def imputed_between(start, end):
    """Imputación por fecha del pedido: business_day(order_date) en [start, end]."""
    return Order.order_date.between(service.raw_from(start), service.raw_to(end))


def sql_totals(db, org, start, end):
    """Equivalente SQL de service.totals() sobre los pedidos activos imputados al rango."""
    where = [*active(org), imputed_between(start, end)]
    paid = Order.payment_status == "paid"
    total, paid_total, cash, mp, white, black, count = db.execute(db.select(
        func.coalesce(func.sum(Order.total), 0),
        func.coalesce(func.sum(Order.total).filter(paid), 0),
        func.coalesce(func.sum(Order.cash_amount), 0),
        func.coalesce(func.sum(Order.mp_amount), 0),
        func.coalesce(func.sum(Order.total).filter(Order.billing == "white"), 0),
        func.coalesce(func.sum(Order.total).filter(Order.billing == "black"), 0),
        func.count(Order.id)).where(*where)).one()
    groups = db.execute(db.select(Order.supplier_key, Order.supplier, func.sum(Order.total), func.min(Order.id))
                        .where(*where).group_by(Order.supplier_key, Order.supplier)).all()
    total, paid_total = Decimal(total), Decimal(paid_total)
    return {"total": total, "paid": paid_total, "debt": total - paid_total, "cash": Decimal(cash), "mp": Decimal(mp),
            "white": Decimal(white), "black": Decimal(black),
            "suppliers": service.merge_supplier_groups(groups)}, count


def money(amount):
    return format(Decimal(amount).quantize(Decimal("0.01")), ".2f")


@router.get("/reports")
def report(period: Literal["week", "month"], date: Date, db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(require_admin)):
    """Totales del período con agregaciones SQL; el detalle se pagina en /orders/period."""
    db = for_org(db, ctx.org_id)
    db.read_snapshot()  # Total, indicadores y página de una misma foto.
    start, end = period_bounds(period, date)
    day = service.today()
    target = service.business_day(day)
    totals, order_count = sql_totals(db, ctx.org_id, start, end)
    weeks = []
    cursor = service.week_start(start)
    # If the month begins on Sunday, its first business week starts Monday.
    while cursor <= end:
        week_end = cursor + timedelta(days=5)
        week_totals, _ = sql_totals(db, ctx.org_id, max(cursor, start), min(week_end, end))
        weeks.append({"start": cursor, "end": week_end, **week_totals})
        cursor += timedelta(days=7)
    missed = []
    for week in weeks:
        closing = week["end"]
        if closing > end or closing >= day:
            continue
        # Candidatos: cierre ya guardado en missed_closures o pendiente cuya
        # proyección atraviesa ese sábado; la proyección decide exactamente.
        stored = cast(Order.missed_closures, String).like(f'%"{closing.isoformat()}"%')
        candidates = or_(stored, and_(Order.delivered.is_(False), Order.expected_date <= closing))
        rows = project_rows(db, db.select(Order.__table__).where(*active(ctx.org_id), candidates)
                            .order_by(Order.id), day)
        late = [o for o in rows if closing.isoformat() in (o.missed_closures or [])]
        if late:
            missed.append({"closing": closing, "orders": [OrderResponse.model_validate(o) for o in late]})
    result = {"start": start, "end": end, "order_count": order_count,
              **totals, "weeks": weeks, "missed": missed,
              "income": None, "estimated_profit": None,
              "income_note": "Los pedidos son compras comprometidas, no costo de mercadería vendida. Las ventas registradas pueden ser parciales y los cierres incluyen otros cobros; sumarlos duplicaría ingresos. Falta conciliar ventas completas, inventario y pagos para estimar ganancia bruta."}
    return jsonable_encoder(result, custom_encoder={Decimal: money})


@router.get("/period")
def period_orders(start: Date, end: Date, page: int = Query(default=1, ge=1, le=100_000),
                  page_size: int = Query(default=20, ge=1, le=MAX_PAGE_SIZE),
                  db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(require_admin)):
    """Detalle paginado de los pedidos imputados al período del informe.

    Orden estable: fecha del pedido, id. total coincide con order_count del informe."""
    db = for_org(db, ctx.org_id)
    db.read_snapshot()  # Total, indicadores y página de una misma foto.
    if end < start or (end - start).days > 31:
        raise HTTPException(422, "Período inválido")
    where = [*active(ctx.org_id), imputed_between(start, end)]
    total = db.scalar(db.select(func.count(Order.id)).where(*where))
    rows = project_rows(db, db.select(Order.__table__).where(*where).order_by(Order.order_date, Order.id)
                        .offset((page - 1) * page_size).limit(page_size), service.today())
    return {"items": [OrderResponse.model_validate(o) for o in rows], **page_info(page, page_size, total)}


@router.get("/{id}/history")
def order_history(id: int, after_sequence: int = Query(default=0, ge=0), limit: int = Query(default=100, ge=1, le=500),
                  db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(require_admin)):
    db = for_org(db, ctx.org_id)
    if get_owned(db, Order, id, ctx.org_id) is None:
        raise HTTPException(404, "Pedido no encontrado")
    events = db.scalars(db.select(OrderEvent).where(OrderEvent.organization_id == ctx.org_id,
        OrderEvent.order_id == id, OrderEvent.sequence > after_sequence).order_by(OrderEvent.sequence).limit(limit)).all()
    return [{"id": e.id, "sequence": e.sequence, "kind": e.kind, "changes": e.changes,
             "actor_id": e.actor_id, "occurred_at": e.occurred_at, "before": e.before, "after": e.after} for e in events]


@router.get("/payments")
def payments(start: Date, end: Date, after_id: int = Query(default=0, ge=0), limit: int = Query(default=100, ge=1, le=500),
             db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(require_admin)):
    db = for_org(db, ctx.org_id)
    if end < start or end == Date.max:
        raise HTTPException(422, "Período de pagos inválido")
    bounds = [OrderPayment.organization_id == ctx.org_id,
              OrderPayment.paid_at >= datetime.combine(start, time.min, service.ZONE),
              OrderPayment.paid_at < datetime.combine(end + timedelta(days=1), time.min, service.ZONE)]
    totals = db.execute(db.select(func.sum(OrderPayment.total), func.sum(OrderPayment.cash_amount), func.sum(OrderPayment.mp_amount)).where(*bounds)).one()
    rows = db.scalars(db.select(OrderPayment).where(*bounds, OrderPayment.id > after_id).order_by(OrderPayment.id).limit(limit)).all()
    return jsonable_encoder({"start": start, "end": end, "total": totals[0] or Decimal("0.00"),
        "cash": totals[1] or Decimal("0.00"), "mp": totals[2] or Decimal("0.00"),
        "payments": [{"id": p.id, "order_id": p.order_id, "actor_id": p.actor_id, "paid_at": p.paid_at,
                      "total": p.total, "cash_amount": p.cash_amount, "mp_amount": p.mp_amount, "payment_method": p.payment_method} for p in rows]},
        custom_encoder={Decimal: lambda amount: format(amount, ".2f")})


@router.post("/{id}/pay", response_model=OrderResponse)
def pay_order(id: int, payload: OrderAction, db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(require_admin)):
    db = for_org(db, ctx.org_id)
    row = owned(db, ctx, id, payload.expected_revision)
    if row.payment_status == "paid":
        raise HTTPException(409, {"code": "already_paid", "message": "El pedido ya figura pagado. No se registró otro pago."})
    before = history.snapshot(row)
    service.reschedule(row, service.today())
    row.payment_status = "paid"
    row.revision += 1
    db.add(OrderPayment(organization_id=ctx.org_id, order_id=row.id, actor_id=ctx.user_id,
                       total=row.total, cash_amount=row.cash_amount, mp_amount=row.mp_amount, payment_method=row.payment_method))
    history.record(db, row, ctx.user_id, "paid", before)
    db.commit()
    return row


@router.post("", response_model=OrderResponse, status_code=201)
def create_order(payload: OrderCreate, db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(require_admin)):
    db = for_org(db, ctx.org_id)
    content = payload.model_dump(mode="json", exclude={"client_id"})
    for field in ("total", "cash_amount", "mp_amount"):
        content[field] = format(getattr(payload, field), ".2f")
    fingerprint = hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    key = (ctx.org_id, str(payload.client_id))

    def replay(existing):
        if existing.content_hash != fingerprint:
            raise HTTPException(409, {"code": "idempotency_conflict", "message": "El identificador ya fue usado con otro contenido."})
        original = get_owned(db, Order, existing.order_id, ctx.org_id)
        if original is None:
            raise HTTPException(409, {"code": "order_deleted", "message": "El pedido de este intento fue eliminado. No se volverá a crear."})
        return projected_response(original, service.today())

    existing = db.get(OrderCreation, key)
    if existing is not None:
        return replay(existing)
    if payload.payment_status != "debt":
        raise HTTPException(422, "Creá el pedido con deuda y registrá el pago completo mediante su confirmación explícita.")
    values = payload.model_dump(exclude={"delivered", "client_id"})
    row = Order(**values, organization_id=ctx.org_id, supplier_key=service.supplier_key(payload.supplier), original_expected_date=payload.expected_date, reschedule_count=0, delivered=False)
    service.reschedule(row, service.today())
    mark_delivery(row, payload.delivered)
    db.add(row)
    try:
        db.flush()
        db.add(OrderCreation(organization_id=key[0], client_id=key[1], content_hash=fingerprint, order_id=row.id))
        history.record(db, row, ctx.user_id, "created", None,
                       ["created", "received"] if row.delivered else ["created"])
        db.commit()
    except IntegrityError:
        # La unicidad decide el ganador; también revierte la fila del perdedor.
        db.rollback()
        existing = db.get(OrderCreation, key)
        if existing is not None:
            return replay(existing)
        raise
    return row


@router.put("/{id}", response_model=OrderResponse)
def update_order(id: int, payload: OrderUpdate, db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(require_admin)):
    db = for_org(db, ctx.org_id)
    row = owned(db, ctx, id, payload.expected_revision)
    if payload.payment_status != row.payment_status:
        raise HTTPException(409, {"code": "payment_action_required", "message": "Editar no registra ni revierte pagos. Usá la confirmación de pago completo."})
    if row.payment_status == "paid" and any(getattr(payload, key) != getattr(row, key) for key in ("total", "payment_method", "cash_amount", "mp_amount")):
        raise HTTPException(409, {"code": "paid_order_locked", "message": "Un pedido pagado no permite cambiar importe ni medio de pago."})
    before = history.snapshot(row)
    service.reschedule(row, service.today())
    if payload.order_date > row.original_expected_date:
        raise HTTPException(422, "La fecha del pedido no puede superar la llegada original")
    if row.arrived_date and payload.delivered and payload.order_date > row.arrived_date:
        raise HTTPException(422, "La fecha del pedido no puede superar la llegada real")
    if row.expected_date != payload.expected_date:
        row.reschedule_count += 1
    for key, value in payload.model_dump(exclude={"delivered", "expected_revision"}).items():
        setattr(row, key, value)
    row.supplier_key = service.supplier_key(row.supplier)
    mark_delivery(row, payload.delivered)
    service.reschedule(row, service.today())
    row.revision += 1
    changes = ["edited"]
    if before["delivered"] != row.delivered:
        changes.append("received" if row.delivered else "delivery_reverted")
    history.record(db, row, ctx.user_id, "edited", before, changes)
    db.commit()
    return row


@router.patch("/{id}/delivery", response_model=OrderResponse)
def delivery(id: int, payload: DeliveryWrite, db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(delivery_access)):
    db = for_org(db, ctx.org_id)
    row = owned(db, ctx, id, payload.expected_revision)
    before = history.snapshot(row)
    service.reschedule(row, service.today())
    if not payload.delivered and row.delivered and ctx.org_role != permissions.ADMIN_ROLE:
        raise HTTPException(403, "Sólo un administrador puede revertir una entrega")
    if payload.delivered != row.delivered:
        mark_delivery(row, payload.delivered)
        row.revision += 1
    service.reschedule(row, service.today())
    if history.snapshot(row) != before:
        kind = ("received" if row.delivered else "delivery_reverted") if before["delivered"] != row.delivered else "calendar_advanced"
        history.record(db, row, ctx.user_id, kind, before)
    db.commit()
    return row


@router.delete("/{id}", status_code=204)
def delete_order(id: int, expected_revision: int = Query(ge=1), db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(require_admin)):
    db = for_org(db, ctx.org_id)
    cancel(id, expected_revision, db, ctx)


def cancel(id, expected_revision, db, ctx):
    db = for_org(db, ctx.org_id)
    row = owned(db, ctx, id, expected_revision)
    if row.payment_status == "paid":
        raise HTTPException(409, {"code": "paid_order_locked", "message": "No se puede anular un pedido pagado. Las devoluciones no están implementadas."})
    before = history.snapshot(row)
    service.reschedule(row, service.today())
    row.cancelled_at = db.server_now()
    row.revision += 1
    history.record(db, row, ctx.user_id, "cancelled", before)
    db.commit()
    return row


@router.post("/{id}/cancel", response_model=OrderResponse)
def cancel_order(id: int, payload: OrderAction, db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(require_admin)):
    db = for_org(db, ctx.org_id)
    return cancel(id, payload.expected_revision, db, ctx)
