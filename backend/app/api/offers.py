"""Generación puntual de ofertas PDF, sin cambios en productos ni lotes."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, StringConstraints
from app.tenancy import TenantStore, for_org

from app import permissions
from app.auth import AuthContext, require_permission
from app.dependencies import get_tenant_db
from app.models.product import Product
from app.services.offer_ticket_pdf import build_offer_ticket_pdf
from app.tenancy import get_owned

router = APIRouter(prefix="/offers", tags=["Offers"])


class OfferTicketRequest(BaseModel):
    """Datos transitorios para una tirada de tickets del producto guardado."""

    product_id: int = Field(gt=0, strict=True)
    promo_text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    copies: int = Field(default=1, ge=1, le=1000, strict=True)


@router.post("/ticket", response_class=Response,
             responses={200: {"content": {"application/pdf": {}}}})
def generate_offer_ticket(
    payload: OfferTicketRequest,
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(require_permission(permissions.LABELS_PRINT)),
) -> Response:
    """Lee el producto de la organización y devuelve un PDF sin escrituras en la base."""
    db = for_org(db, ctx.org_id)
    product = get_owned(db, Product, payload.product_id, ctx.org_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Producto no encontrado.")
    try:
        content = build_offer_ticket_pdf(product, payload.promo_text, payload.copies)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return Response(content=content, media_type="application/pdf", headers={
        "Content-Disposition": f'inline; filename="oferta-{product.id}.pdf"',
    })
