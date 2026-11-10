"""Contratos de ventas: dinero decimal estricto y detalle discriminado."""
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field
from app.schemas.money import Amount, Price, decimal_text  # Reexports compatibles.

class ProductLine(BaseModel):
    kind: Literal["product"]
    product_id: int = Field(ge=1)
    price: Price
    quantity: int = Field(strict=True, ge=1, le=1000000)

class ManualLine(BaseModel):
    kind: Literal["manual"]
    name: str = Field(default="Producto manual", max_length=255)
    price: Price
    quantity: int = Field(strict=True, ge=1, le=1000000)

class SaleCreate(BaseModel):
    client_id: UUID
    paid: Amount | None = None
    items: list[Annotated[ProductLine | ManualLine, Field(discriminator="kind")]] = Field(min_length=1, max_length=1000)

class ItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    kind: str
    product_id: int | None
    name: str
    barcode: str
    price: Decimal
    quantity: int
    subtotal: Decimal

class SaleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    client_id: str
    cashier: str
    date: date
    created_at: datetime
    total: Decimal
    paid: Decimal
    change: Decimal
    items: list[ItemResponse]

class SalesResponse(BaseModel):
    """total y count describen el día completo; sales es sólo la página pedida."""
    date: date
    total: Decimal
    count: int
    page: int
    page_size: int
    sales: list[SaleResponse]
