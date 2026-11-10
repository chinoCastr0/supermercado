"""Importes estrictos de caja y pedidos; no acepta formatos locales del catálogo."""
from decimal import Decimal
from typing import Annotated
import re
from pydantic import BeforeValidator, Field


def decimal_text(value):
    if not isinstance(value, (str, Decimal)) or not re.fullmatch(r"\d+(\.\d{1,2})?", str(value)):
        raise ValueError("El importe debe ser un string decimal no negativo")
    return Decimal(value)

Amount = Annotated[Decimal, BeforeValidator(decimal_text), Field(ge=0, max_digits=12, decimal_places=2)]
Price = Annotated[Decimal, BeforeValidator(decimal_text), Field(gt=0, max_digits=12, decimal_places=2)]

