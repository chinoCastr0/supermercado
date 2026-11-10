"""Calendario comercial y agregaciones exactas de pedidos.

totals() es la referencia en memoria; la API calcula lo mismo con SQL
(ver api/orders.py::sql_totals) y las pruebas comparan ambos."""
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo
import unicodedata

ZONE = ZoneInfo("America/Argentina/Buenos_Aires")
ZERO = Decimal("0.00")


def today():
    return datetime.now(ZONE).date()


def is_business_day(day: date) -> bool:
    return day.weekday() != 6


def business_day(day: date) -> date:
    while not is_business_day(day):
        day += timedelta(days=1)
    return day


def week_start(day: date) -> date:
    day = business_day(day)
    return day - timedelta(days=day.weekday())


def raw_from(day: date) -> date:
    """Primer día crudo d tal que business_day(d) >= day (el domingo previo al lunes).

    Traduce rangos sobre fechas hábiles a rangos SQL sobre la columna cruda,
    para que las consultas usen índices sin replicar el calendario en SQL."""
    previous = day - timedelta(days=1)
    return previous if not is_business_day(previous) else day


def raw_to(day: date) -> date:
    """Último día crudo d tal que business_day(d) <= day."""
    return day - timedelta(days=1) if not is_business_day(day) else day


def supplier_key(name: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", name.strip().casefold()) if not unicodedata.combining(c))


def calendar_state(order, day: date):
    """Proyección pura desde el último calendario persistido, sin modificarlo."""
    expected = business_day(order.expected_date)
    target = business_day(day)
    count = order.reschedule_count
    missed = list(order.missed_closures or [])
    while not order.delivered and not getattr(order, "cancelled_at", None) and expected < target:
        if not is_business_day(expected + timedelta(days=1)):
            missed.append(expected.isoformat())
        expected = business_day(expected + timedelta(days=1))
        count += 1
    return {"expected_date": expected, "reschedule_count": count, "missed_closures": missed}


def project_order(values, day: date):
    """Copia de lectura sin instrumentación ORM ni listas compartidas con la fila."""
    snapshot = SimpleNamespace(**values)
    return SimpleNamespace(**{**values, **calendar_state(snapshot, day)})


def reschedule(order, day: date):
    """Materializa el calendario sólo dentro de una escritura autorizada.

    Ejecutar antes de cambiar fecha/entrega para conservar los cierres vencidos.
    Una transición por día hábil perdido; domingo no suma una transición.
    """
    for field, value in calendar_state(order, day).items():
        setattr(order, field, value)


def merge_supplier_groups(groups):
    """Agrupa filas (key, nombre, total, primer id) igual que totals():

    el nombre visible es el del pedido más antiguo de cada clave y, a igual
    total, se conserva el orden de primera aparición."""
    merged = {}
    for key, name, total, first_id in sorted(groups, key=lambda g: g[3]):
        group = merged.setdefault(key, {"name": name, "total": ZERO})
        group["total"] += total
    return sorted(merged.values(), key=lambda g: g["total"], reverse=True)


def totals(orders):
    total = sum((o.total for o in orders), ZERO)
    paid = sum((o.total for o in orders if o.payment_status == "paid"), ZERO)
    suppliers = {}
    for o in orders:
        group = suppliers.setdefault(o.supplier_key, {"name": o.supplier, "total": ZERO})
        group["total"] += o.total
    return {
        "total": total, "paid": paid, "debt": total - paid,
        "cash": sum((o.cash_amount for o in orders), ZERO),
        "mp": sum((o.mp_amount for o in orders), ZERO),
        "white": sum((o.total for o in orders if o.billing == "white"), ZERO),
        "black": sum((o.total for o in orders if o.billing == "black"), ZERO),
        "suppliers": sorted(suppliers.values(), key=lambda g: g["total"], reverse=True),
    }
