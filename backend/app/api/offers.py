"""Generación puntual de ofertas PDF, sin cambios en productos ni lotes."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, StringConstraints, model_validator
from app.tenancy import TenantStore, for_org

from app import permissions
from app.auth import AuthContext, require_permission
from app.dependencies import get_tenant_db
from app.models.product import Product
from app.services.offer_ticket_pdf import build_offer_ticket_pdf
from app.tenancy import get_owned

router = APIRouter(prefix="/offers", tags=["Offers"])


class OfferTicketItem(BaseModel):
    """Datos transitorios para una tirada de tickets del producto guardado."""

    product_id: int = Field(gt=0, strict=True)
    promo_text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    copies: int = Field(default=1, ge=1, le=1000, strict=True)


class OfferTicketRequest(BaseModel):
    """Limita el trabajo total antes de consultar productos o generar paginas."""
    items: list[OfferTicketItem] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def total_limit(self):
        if sum(item.copies for item in self.items) > 1000:
            raise ValueError("Se admiten hasta 1000 tickets en total.")
        return self


@router.post("/tickets", response_class=Response,
             responses={200: {"content": {"application/pdf": {}}}})
def generate_offer_tickets(
    payload: OfferTicketRequest,
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(require_permission(permissions.LABELS_PRINT)),
) -> Response:
    """Valida toda la cola con aislamiento y devuelve el PDF sin escrituras."""
    db = for_org(db, ctx.org_id)
    items = []
    for index, item in enumerate(payload.items):
        product = get_owned(db, Product, item.product_id, ctx.org_id)
        detail = {"item_index": index, "product_id": item.product_id}
        if product is None:
            raise HTTPException(status_code=404, detail=detail | {"message": "Producto no encontrado en esta organizacion."})
        from app.services.label_pdf import barcode_spec
        if barcode_spec(product.barcode) is None:
            raise HTTPException(status_code=422, detail=detail | {"message": "El codigo de barras no es representable."})
        items.append((product, item.promo_text, item.copies))
    content = build_offer_ticket_pdf(items)
    return Response(content=content, media_type="application/pdf", headers={
        "Content-Disposition": 'inline; filename="ofertas.pdf"',
    })
