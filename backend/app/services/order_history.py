"""Snapshots exactos y eventos de pedidos; sin commit ni consultas con efectos."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import func
from app.models.order import Order, OrderEvent
from app.tenancy import for_org


def snapshot(order):
    def encode(value):
        if isinstance(value, Decimal):
            return format(value, ".2f")
        if isinstance(value, (date, datetime)):
            return value.isoformat()
        if isinstance(value, list):
            return list(value)
        return value
    return {column.key: encode(getattr(order, column.key)) for column in Order.__table__.columns}


def record(db, row, actor_id, kind, before, changes=None):
    """El caller mantiene bloqueada la fila hasta confirmar estado y evento juntos."""
    db = for_org(db, row.organization_id)
    db.flush()
    sequence = db.scalar(db.select(func.max(OrderEvent.sequence)).where(
        OrderEvent.organization_id == row.organization_id, OrderEvent.order_id == row.id)) or 0
    event = OrderEvent(organization_id=row.organization_id, order_id=row.id,
                       sequence=sequence + 1, kind=kind, changes=changes or [kind],
                       actor_id=actor_id, before=before, after=snapshot(row))
    db.add(event)
    return event
