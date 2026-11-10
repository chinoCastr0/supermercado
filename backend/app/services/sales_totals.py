"""Totales compartidos por ventas y cierres.

Recibe organización explícita y conserva la transacción del llamador: no abre
sesiones ni hace commit/rollback. Mantiene el error 422 histórico al desbordar.
"""
from datetime import date as Date
from decimal import Decimal
from fastapi import HTTPException
from sqlalchemy import func
from app.models.sale import Sale
from app.tenancy import TenantStore, for_org

MAX_AMOUNT = Decimal("9999999999.99")


def bounded(value: Decimal):
    if value > MAX_AMOUNT:
        raise HTTPException(422, "El total excede el máximo permitido.")
    return value

def day_totals(db: TenantStore, org: str, date: Date) -> tuple[Decimal, int]:
    """Suma y cantidad del día en SQL: no hidrata ventas ni su detalle."""
    db = for_org(db, org)
    total, count = db.execute(db.select(func.coalesce(func.sum(Sale.total), 0), func.count(Sale.id))
                              .where(Sale.organization_id == org, Sale.date == date)).one()
    return Decimal(total).quantize(Decimal("0.01")), int(count)

def sales_total(db: TenantStore, org: str, date: Date):
    return bounded(day_totals(db, org, date)[0])

