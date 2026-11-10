from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from app.money import parse_money
from app.schemas.money import Amount, Price
from app.services.orders import is_business_day, supplier_key, today


class OrderWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    supplier: str = Field(min_length=1, max_length=255)
    total: Price
    order_date: date = Field(default_factory=today)
    expected_date: date
    delivered: bool = False
    payment_status: Literal["paid", "debt"] = "debt"
    payment_method: Literal["cash", "mp", "mixed"] = "cash"
    cash_amount: Amount | None = None
    mp_amount: Amount | None = None
    billing: Literal["white", "black"]
    notes: str = Field(default="", max_length=10000)

    @field_validator("supplier")
    @classmethod
    def clean_supplier(cls, value):
        if not supplier_key(value):
            raise ValueError("Ingresá un proveedor")
        return value.strip()

    @model_validator(mode="after")
    def validate_order(self):
        if self.expected_date < self.order_date:
            raise ValueError("La llegada no puede ser anterior al pedido")
        if not is_business_day(self.expected_date):
            raise ValueError("Los domingos el negocio está cerrado")
        self.total = parse_money(self.total)
        if self.payment_method == "mixed":
            if self.cash_amount is None or self.mp_amount is None or self.cash_amount + self.mp_amount != self.total:
                raise ValueError("Efectivo + Mercado Pago deben sumar el total")
        else:
            cash = self.total if self.payment_method == "cash" else Decimal("0.00")
            mp = self.total - cash
            if self.cash_amount not in (None, cash) or self.mp_amount not in (None, mp):
                raise ValueError("Los importes no corresponden al medio de pago")
            self.cash_amount, self.mp_amount = cash, mp
        return self


class OrderCreate(OrderWrite):
    client_id: UUID
    # El contenido del intento no debe depender del día del reintento.
    order_date: date


class OrderUpdate(OrderWrite):
    """Reemplazo de datos editables; exige la revisión que vio el operador."""
    expected_revision: int = Field(ge=1)


class DeliveryWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    delivered: bool
    expected_revision: int = Field(ge=1)


class OrderAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)


class OrderResponse(OrderWrite):
    model_config = ConfigDict(from_attributes=True)
    id: int
    supplier_key: str
    original_expected_date: date
    arrived_date: date | None
    reschedule_count: int
    revision: int
    cancelled_at: datetime | None
