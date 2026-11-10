"""Consultas de catálogo compartidas: filtro, relevancia y orden estable.

La página del inventario, sus indicadores y la selección por filtro de carteles
usan exactamente estas condiciones, para representar el mismo conjunto."""
from decimal import Decimal, InvalidOperation
import re

from sqlalchemy import and_, case, func, or_

from app.models.product import Product

_PRESENTATION_SUFFIX = re.compile(
    r"(?<!\w)(?P<weight>\d+(?:[.,]\d+)?)\s*(?P<unit>kg|g|ml|l|u)?\s*$",
    re.IGNORECASE,
)


def _like_pattern(value: str, *, leading_wildcard: bool = True) -> str:
    """Escapa comodines del usuario para que LIKE busque texto literal."""
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{'%' if leading_wildcard else ''}{escaped}%"


def _search_parts(search: str) -> tuple[list[str], Decimal | None, str | None]:
    """Separa términos del nombre y una presentación numérica al final."""
    normalized = " ".join(search.strip().lower().split())
    match = _PRESENTATION_SUFFIX.search(normalized)
    if not match:
        return normalized.split(), None, None
    try:
        weight = Decimal(match.group("weight").replace(",", "."))
    except InvalidOperation:
        return normalized.split(), None, None
    name = normalized[: match.start()].strip()
    return name.split(), weight, match.group("unit").lower() if match.group("unit") else None


MAX_PAGE_SIZE = 100
# La misma expresión que el índice parcial ix_products_org_pending_updated:
# PostgreSQL sólo usa un índice parcial si la consulta implica su predicado.
PENDING_LABEL = or_(
    Product.printed_at.is_(None),
    Product.printed_label_version.is_(None),
    Product.printed_label_version != Product.label_version,
)
PRINTED_LABEL = and_(
    Product.printed_at.is_not(None),
    Product.printed_label_version == Product.label_version,
)


def product_conditions(organization_id: str, print_status: str, search: str):
    """Condiciones SQL de un filtro y expresión de relevancia (None sin búsqueda).

    Compartidas por la página, sus indicadores y la selección por filtro de
    carteles: los tres representan exactamente el mismo conjunto."""
    conditions = [Product.organization_id == organization_id]
    if print_status == "printed":
        conditions.append(PRINTED_LABEL)
    elif print_status == "pending":
        conditions.append(PENDING_LABEL)
    normalized_search = " ".join(search.strip().lower().split())
    relevance = None
    if normalized_search:
        name_terms, weight, unit = _search_parts(normalized_search)
        barcode_match = Product.barcode.ilike(
            _like_pattern(normalized_search), escape="\\"
        )
        name_conditions = [
            Product.name.ilike(_like_pattern(term), escape="\\")
            for term in name_terms
        ]
        if weight is not None:
            presentation = [Product.weight == weight]
            if unit:
                presentation.append(func.lower(Product.weight_unit) == unit)
            structured = and_(*name_conditions, *presentation)
        else:
            structured = and_(*name_conditions)
        conditions.append(or_(barcode_match, structured))
        name_prefix = " ".join(name_terms)
        relevance = case(
            (Product.barcode == search.strip(), 0),
            (
                func.lower(Product.name).like(
                    _like_pattern(name_prefix, leading_wildcard=False),
                    escape="\\",
                ),
                1,
            ) if name_prefix else (barcode_match, 2),
            else_=2,
        )
    return conditions, relevance


def product_order(sort: str, relevance):
    """Orden total y estable: cada criterio termina en id para paginar sin saltos."""
    if sort == "price-asc":
        return [Product.price, Product.id]
    if sort == "price-desc":
        return [Product.price.desc(), Product.id.desc()]
    if sort == "updated-desc":
        return [Product.last_updated.desc(), Product.id.desc()]
    if sort == "relevance" and relevance is not None:
        return [relevance, Product.name, Product.id]
    return [Product.name, Product.id]
