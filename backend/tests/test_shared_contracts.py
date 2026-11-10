"""Límites compartidos: dependencias y contratos monetarios preservados."""
import ast
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import TypeAdapter, ValidationError

from app.schemas.money import Amount, Price
from app.services.sales_totals import bounded


def test_controllers_and_services_do_not_import_controllers():
    root = Path(__file__).resolve().parents[1] / "app"
    for path in [*(root / "api").glob("*.py"), *(root / "services").glob("*.py")]:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith("app.api"), path
            if isinstance(node, ast.Import):
                assert not any(alias.name.startswith("app.api") for alias in node.names), path


@pytest.mark.parametrize("value", [1, 0.1, True, "1,20", " 1.20 ", "1.234", "-1", "NaN", "Infinity", "9999999999999.99"])
@pytest.mark.parametrize("contract", [Amount, Price])
def test_strict_shared_money_rejects_previous_invalid_inputs(contract, value):
    with pytest.raises(ValidationError):
        TypeAdapter(contract).validate_python(value)


def test_money_zero_positive_limit_and_serialization():
    amount, price = TypeAdapter(Amount), TypeAdapter(Price)
    assert amount.validate_python("0.00") == Decimal("0.00")
    with pytest.raises(ValidationError):
        price.validate_python("0.00")
    for adapter in [amount, price]:
        value = adapter.validate_python("9999999999.99")
        assert adapter.dump_json(value) == b'"9999999999.99"'
    assert bounded(Decimal("9999999999.99")) == Decimal("9999999999.99")
    with pytest.raises(HTTPException) as error:
        bounded(Decimal("10000000000.00"))
    assert error.value.status_code == 422
    assert error.value.detail == "El total excede el máximo permitido."
