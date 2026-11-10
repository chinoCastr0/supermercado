"""Registro atómico e idempotente y consulta diaria de ventas."""
from datetime import date as Date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import IntegrityError
from app.tenancy import TenantStore, for_org
from app import permissions
from app.auth import AuthContext, require_permission
from app.dependencies import get_tenant_db
from app.models.product import Product
from app.models.sale import Sale, SaleItem
from app.schemas.sale import SaleCreate, SaleResponse, SalesResponse
from app.services.sales_totals import bounded, day_totals, sales_total, MAX_AMOUNT
from app.tenancy import get_owned

router = APIRouter(prefix="/sales", tags=["Sales"])
ZONE = ZoneInfo("America/Argentina/Buenos_Aires")
MAX_PAGE_SIZE = 200

def today():
    return datetime.now(ZONE).date()

@router.post("", response_model=SaleResponse, status_code=201)
def create_sale(payload: SaleCreate, db: TenantStore = Depends(get_tenant_db), ctx: AuthContext = Depends(require_permission(permissions.SALES_CREATE))):
    db = for_org(db, ctx.org_id)
    client_id = str(payload.client_id)
    query = db.select(Sale).where(Sale.organization_id == ctx.org_id, Sale.client_id == client_id)
    existing = db.scalar(query)
    if existing is not None:
        return existing
    items = []
    for line in payload.items:
        product = None
        if line.kind == "product":
            product = get_owned(db, Product, line.product_id, ctx.org_id)
            if product is None:
                raise HTTPException(422, "El producto referenciado no existe.")
        items.append(SaleItem(
            organization_id=ctx.org_id, kind=line.kind,
            product_id=product.id if product else None,
            name=product.name if product else (line.name.strip() or "Producto manual"),
            barcode=product.barcode if product else "",
            price=line.price, quantity=line.quantity, subtotal=bounded(line.price * line.quantity),
        ))
    total = bounded(sum((item.subtotal for item in items), Decimal("0.00")))
    paid = payload.paid if payload.paid is not None else total
    if paid < total:
        raise HTTPException(422, "El pago no alcanza.")
    sale = Sale(organization_id=ctx.org_id, client_id=client_id, cashier=ctx.user_id,
                date=today(), total=total, paid=paid, change=paid-total, items=items)
    db.add(sale)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(query)
        if existing is not None:
            return existing
        raise
    db.refresh(sale)
    return sale

@router.get("", response_model=SalesResponse)
def list_sales(date: Date | None = Query(default=None), page: int = Query(default=1, ge=1, le=100_000),
               page_size: int = Query(default=50, ge=1, le=MAX_PAGE_SIZE), db: TenantStore = Depends(get_tenant_db),
               ctx: AuthContext = Depends(require_permission(permissions.SALES_READ))):
    """Total y cantidad del día completo; detalle sólo de la página pedida.

    Orden estable: más recientes primero (created_at, id descendentes). El
    detalle de cada venta de la página se carga con una consulta adicional."""
    db = for_org(db, ctx.org_id)
    db.read_snapshot()  # Total, indicadores y página de una misma foto.
    selected = date or today()
    total, count = day_totals(db, ctx.org_id, selected)
    sales = db.scalars(db.select(Sale).where(Sale.organization_id == ctx.org_id, Sale.date == selected)
                       .order_by(Sale.created_at.desc(), Sale.id.desc())
                       .offset((page - 1) * page_size).limit(page_size)).all()
    return {"date": selected, "total": total, "count": count, "page": page, "page_size": page_size, "sales": sales}
