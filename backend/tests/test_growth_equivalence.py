"""Los listados paginados y agregados SQL equivalen a la lógica anterior en memoria.

Se cargan datos aleatorios reproducibles (domingos, pendientes vencidos, alertas
guardadas, anulados, otra organización) y se compara cada endpoint nuevo con la
implementación previa (proyección de todo el historial + sumas Python/cliente).
Corre en SQLite y, con la base descartable de conftest.pg_engine, en PostgreSQL.
"""
import calendar
import random
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app import permissions
from app.api import labels, orders, products, sales
from app.auth import AuthContext, get_auth_context
from app.database import Base, get_db
from app.models.order import Order
from app.models.print_batch import PrintBatchItem
from app.models.product import Product
from app.models.sale import Sale
from app.schemas.order import OrderResponse
from app.services import orders as service

ORG, OTHER = "org_a", "org_b"
ADMIN = AuthContext("admin", ORG, "org:admin", permissions.ALL)


@pytest.fixture(params=["sqlite", "postgres"])
def engine(request):
    if request.param == "sqlite":
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        yield engine
        engine.dispose()
    else:
        from scripts.migrate_database import upgrade_database
        engine = request.getfixturevalue("pg_engine")
        upgrade_database(engine)
        yield engine


@pytest.fixture
def client(engine, monkeypatch):
    clock = {"day": date(2026, 10, 17)}
    monkeypatch.setattr(service, "today", lambda: clock["day"])
    api = FastAPI()
    for module in (products, labels, orders, sales):
        api.include_router(module.router)

    def session_per_request():
        with Session(engine) as db:
            yield db
    api.dependency_overrides[get_db] = session_per_request
    api.dependency_overrides[get_auth_context] = lambda: ADMIN
    with TestClient(api) as test_client:
        yield test_client, clock


def money(value):
    return format(Decimal(value).quantize(Decimal("0.01")), ".2f")


# ---------------------------------------------------------------- pedidos

def seed_orders(engine, rng, count=260):
    rows = []
    for index in range(count):
        org = OTHER if index % 7 == 0 else ORG
        order_date = date(2026, 9, 1) + timedelta(days=rng.randint(0, 100))  # incluye domingos
        expected = order_date + timedelta(days=rng.randint(0, 9))  # también domingos
        delivered = rng.random() < 0.5
        total = Decimal(rng.randint(1, 900000)) / 100
        cash = (total * Decimal(rng.choice([0, 1, 0.5])).quantize(Decimal("0.01"))).quantize(Decimal("0.01"))
        missed = []
        if rng.random() < 0.2:
            saturday = expected + timedelta(days=(5 - expected.weekday()) % 7)
            missed = [saturday.isoformat()]
        name = rng.choice(["Café Pérez", "CAFE PEREZ", "Lácteos Sur", "lacteos sur", "Almacén"])
        rows.append(dict(
            organization_id=org, supplier=name, supplier_key=service.supplier_key(name), total=total,
            order_date=order_date, original_expected_date=expected, expected_date=expected, delivered=delivered,
            arrived_date=expected if delivered else None, payment_status=rng.choice(["paid", "debt"]),
            payment_method="mixed", cash_amount=cash, mp_amount=total - cash, billing=rng.choice(["white", "black"]),
            notes="", reschedule_count=rng.randint(0, 2), missed_closures=missed, revision=1,
            cancelled_at=datetime(2026, 10, 1, tzinfo=timezone.utc) + timedelta(hours=index) if rng.random() < 0.08 else None))
    with engine.begin() as connection:
        connection.execute(insert(Order.__table__), rows)


def all_projected(engine, day):
    """Lógica anterior: proyectar todo el historial activo de la organización."""
    with engine.connect() as connection:
        rows = connection.execute(select(Order.__table__).where(
            Order.organization_id == ORG, Order.cancelled_at.is_(None)).order_by(Order.id)).mappings().all()
    return [service.project_order(row, day) for row in rows]


def as_json(items):
    return jsonable_encoder([OrderResponse.model_validate(o) for o in items])


def old_report(rows, period, when, day):
    """Copia de api/orders.py::report antes de las agregaciones SQL."""
    start = service.week_start(when) if period == "week" else when.replace(day=1)
    end = start + timedelta(days=5) if period == "week" else when.replace(day=calendar.monthrange(when.year, when.month)[1])
    selected = [o for o in rows if start <= service.business_day(o.order_date) <= end]
    weeks, cursor = [], service.week_start(start)
    while cursor <= end:
        week_end = cursor + timedelta(days=5)
        weeks.append({"start": cursor, "end": week_end, **service.totals(
            [o for o in selected if cursor <= service.business_day(o.order_date) <= week_end])})
        cursor += timedelta(days=7)
    missed = []
    for week in weeks:
        closing = week["end"]
        if closing > end or closing >= day:
            continue
        late = [o for o in rows if closing.isoformat() in (o.missed_closures or [])]
        if late:
            missed.append({"closing": closing, "orders": [OrderResponse.model_validate(o) for o in late]})
    result = {"start": start, "end": end, **service.totals(selected), "weeks": weeks, "missed": missed}
    return jsonable_encoder(result, custom_encoder={Decimal: money}), selected


def old_summary(rows, today):
    """Lógica que antes calculaba el cliente (OrdersView y readyMoney) sobre todo el historial."""
    due = [o for o in rows if not o.delivered and service.business_day(o.expected_date) == today]
    ready, cursor = [], service.business_day(today)
    while len(ready) < 6:
        owed = [o for o in rows if o.payment_status == "debt" and service.business_day(o.expected_date) == cursor]
        ready.append({"date": cursor.isoformat(), "cash": money(sum((o.cash_amount for o in owed), Decimal(0))),
                      "mp": money(sum((o.mp_amount for o in owed), Decimal(0)))})
        cursor = service.business_day(cursor + timedelta(days=1))
    overdue = [o for o in rows if o.delivered and o.payment_status == "debt" and service.business_day(o.expected_date) < today]
    return {"due": as_json(sorted(due, key=lambda o: o.id)), "ready": ready, "overdue": {
        "count": len(overdue), "cash": money(sum((o.cash_amount for o in overdue), Decimal(0))),
        "mp": money(sum((o.mp_amount for o in overdue), Decimal(0)))}}


# Sábado, domingo, lunes y miércoles: cambian target, raw_from y vencidos.
@pytest.mark.parametrize("today", [date(2026, 10, 17), date(2026, 10, 18), date(2026, 10, 19), date(2026, 11, 4)])
def test_order_reads_match_previous_in_memory_logic(engine, client, today):
    test_client, clock = client
    clock["day"] = today
    seed_orders(engine, random.Random(today.toordinal()))
    rows = all_projected(engine, today)

    # Ventanas del calendario: mismo conjunto que filtrar todo el historial, orden estable.
    for first, last in [(date(2026, 10, 1), date(2026, 10, 31)), (date(2026, 11, 1), date(2026, 11, 30)),
                        (date(2026, 10, 18), date(2026, 10, 19)), (date(2026, 9, 1), date(2026, 10, 31))]:
        response = test_client.get(f"/orders?expected_from={first}&expected_to={last}")
        assert response.status_code == 200, response.text
        expected = [o for o in rows if first <= service.business_day(o.expected_date) <= last]
        expected.sort(key=lambda o: (o.expected_date, o.id))
        assert response.json() == as_json(expected)

    summary = test_client.get("/orders/summary").json()
    reference = old_summary(rows, today)
    assert {k: summary[k] for k in ("due", "ready", "overdue")} == reference
    with engine.connect() as connection:
        cancelled = connection.execute(select(Order.id).where(
            Order.organization_id == ORG, Order.cancelled_at.is_not(None))
            .order_by(Order.cancelled_at.desc(), Order.id.desc())).scalars().all()
    assert summary["cancelled_count"] == len(cancelled)
    seen = []
    for page in range(1, 4):
        body = test_client.get(f"/orders/cancelled?page={page}&page_size=7").json()
        assert body["total"] == len(cancelled)
        seen += [o["id"] for o in body["items"]]
    assert seen == cancelled[:21]

    for period, when in [("month", date(2026, 10, 1)), ("month", date(2026, 11, 1)), ("week", date(2026, 10, 17)),
                         ("week", date(2026, 10, 18)), ("month", date(2026, 9, 1))]:
        new = test_client.get(f"/orders/reports?period={period}&date={when}").json()
        old, selected = old_report(rows, period, when, today)
        assert new["order_count"] == len(selected)
        assert {k: v for k, v in new.items() if k not in {"order_count", "income", "estimated_profit", "income_note"}} == old
        # El detalle paginado recorre exactamente los pedidos imputados al período.
        listed = []
        for page in range(1, 40):
            body = test_client.get(f"/orders/period?start={old['start']}&end={old['end']}&page={page}&page_size=10").json()
            assert body["total"] == len(selected)
            listed += body["items"]
            if len(listed) >= body["total"]:
                break
        assert listed == as_json(sorted(selected, key=lambda o: (o.order_date, o.id)))

    with engine.connect() as connection:
        named = connection.execute(select(Order.supplier_key, Order.supplier).where(
            Order.organization_id == ORG, Order.cancelled_at.is_(None)).order_by(Order.id)).all()
    assert test_client.get("/orders/suppliers").json() == sorted(dict(named).values(), key=service.supplier_key)


def test_order_window_and_period_limits(client):
    test_client, _ = client
    assert test_client.get("/orders").status_code == 422  # ventana obligatoria
    assert test_client.get("/orders?expected_from=2026-10-01&expected_to=2026-12-03").status_code == 422
    assert test_client.get("/orders?expected_from=2026-10-02&expected_to=2026-10-01").status_code == 422
    assert test_client.get("/orders?expected_from=2026-10-01&expected_to=2026-12-02").status_code == 200
    assert test_client.get("/orders/cancelled?page_size=101").status_code == 422
    assert test_client.get("/orders/period?start=2026-10-01&end=2026-11-02").status_code == 422


# -------------------------------------------------------------- productos

def seed_products(engine, rng, count=230):
    base = datetime(2026, 10, 1, tzinfo=timezone.utc)
    rows = []
    for index in range(count):
        org = OTHER if index % 9 == 0 else ORG
        state = rng.choice(["new", "printed", "stale"])
        rows.append(dict(organization_id=org, barcode=f"77900{index:08d}", name=rng.choice(["Leche", "Pan", "Yerba"]) + f" {rng.randint(1, 40)}",
                         price=Decimal(rng.choice([100, 250, 999])) / 100 * rng.randint(1, 5), weight=None, weight_unit=None,
                         revision=1, label_version=2, printed_label_version={"new": None, "printed": 2, "stale": 1}[state],
                         printed_at=None if state == "new" else base,
                         last_updated=base + timedelta(minutes=rng.choice([0, 5, 5, 10]))))  # empates de orden
    with engine.begin() as connection:
        connection.execute(insert(Product.__table__), rows)


def full_order(engine, conditions, order_by):
    with engine.connect() as connection:
        return connection.execute(select(Product.id).where(*conditions).order_by(*order_by)).scalars().all()


@pytest.mark.parametrize("sort", ["name", "price-asc", "price-desc", "updated-desc", "relevance"])
@pytest.mark.parametrize("status,search", [("all", ""), ("pending", ""), ("printed", ""), ("all", "leche"), ("pending", "pan 1")])
def test_product_pages_are_stable_and_summary_covers_the_whole_filter(engine, client, sort, status, search):
    test_client, _ = client
    seed_products(engine, random.Random(11))
    from app.services.product_queries import product_conditions, product_order
    conditions, relevance = product_conditions(ORG, status, search)
    expected = full_order(engine, conditions, product_order(sort, relevance))
    with engine.connect() as connection:
        rows = connection.execute(select(Product.id, Product.printed_at, Product.printed_label_version,
                                         Product.label_version).where(Product.id.in_(expected))).all()
    # Referencia Python de Product.printed, independiente del predicado SQL.
    pending = [row.id for row in rows if row.printed_at is None or row.printed_label_version != row.label_version]
    listed = []
    for page in range(1, 40):
        body = test_client.get("/products/page", params={"page": page, "page_size": 9, "sort": sort,
                                                         "print_status": status, "search": search}).json()
        assert body["total"] == len(expected) and body["summary"] == {"total": len(expected), "pending": len(pending)}
        listed += [item["id"] for item in body["items"]]
        if not body["items"]:
            break
    assert listed == expected  # sin repetidos ni faltantes entre páginas
    legacy = test_client.get("/products", params={"limit": 500, "print_status": status, "search": search}).json()
    assert sorted(listed) == sorted(item["id"] for item in legacy)  # mismo conjunto que la búsqueda acotada


def test_product_page_limits(client):
    test_client, _ = client
    assert test_client.get("/products/page?page_size=101").status_code == 422
    assert test_client.get("/products/page?sort=random").status_code == 422
    empty = test_client.get("/products/page?page=50").json()
    assert empty["items"] == [] and empty["total"] == 0


def test_label_filter_selection_resolves_pending_on_server(engine, client):
    test_client, _ = client
    seed_products(engine, random.Random(5))
    from app.services.product_queries import PENDING_LABEL, product_conditions, product_order
    conditions, relevance = product_conditions(ORG, "all", "leche")
    candidates = full_order(engine, [*conditions, PENDING_LABEL], product_order("price-desc", relevance))
    excluded = candidates[:3]
    response = test_client.post("/labels/generate", json={"selection": {
        "filter": {"search": "leche", "print_status": "all"}, "sort": "price-desc", "exclude_ids": excluded}})
    assert response.status_code == 200, response.text
    with engine.connect() as connection:
        items = connection.execute(select(PrintBatchItem.product_id).where(
            PrintBatchItem.batch_id == response.headers["X-Print-Batch-Id"]).order_by(PrintBatchItem.position)).scalars().all()
    assert items == [product_id for product_id in candidates if product_id not in excluded]
    assert int(response.headers["X-Print-Product-Count"]) == len(items)
    # «Impresos» ∩ pendientes es vacío; los dos modos son excluyentes.
    empty = test_client.post("/labels/generate", json={"selection": {"filter": {"print_status": "printed"}}})
    assert empty.status_code == 422 and empty.json()["detail"]["code"] == "label_selection_empty"
    both = test_client.post("/labels/generate", json={"product_ids": [1], "selection": {"filter": {}}})
    assert both.status_code == 422
    assert test_client.post("/labels/generate", json={}).status_code == 422


def test_label_filter_selection_has_an_explicit_limit(engine, client, monkeypatch):
    test_client, _ = client
    seed_products(engine, random.Random(5))
    monkeypatch.setattr(labels, "MAX_LABEL_PRODUCTS", 3)
    response = test_client.post("/labels/generate", json={"selection": {"filter": {"print_status": "pending"}}})
    assert response.status_code == 422 and response.json()["detail"]["code"] == "label_selection_too_large"


def test_render_failure_keeps_snapshot_and_reprint_retries(engine, client, monkeypatch):
    test_client, _ = client
    seed_products(engine, random.Random(5))
    ids = full_order(engine, [Product.organization_id == ORG], [Product.id])[:4]
    original = labels.build_labels_pdf

    def broken(snapshots):
        raise RuntimeError("reportlab falló")
    monkeypatch.setattr(labels, "build_labels_pdf", broken)
    failed = test_client.post("/labels/generate", json={"product_ids": ids})
    assert failed.status_code == 500
    detail = failed.json()["detail"]
    assert detail["code"] == "label_render_failed"
    with engine.connect() as connection:
        stored = connection.execute(select(PrintBatchItem.product_id).where(
            PrintBatchItem.batch_id == detail["batch_id"]).order_by(PrintBatchItem.position)).scalars().all()
    assert stored == ids  # el snapshot quedó confirmado antes del render
    monkeypatch.setattr(labels, "build_labels_pdf", original)
    retry = test_client.get(f"/labels/batches/{detail['batch_id']}/pdf")
    assert retry.status_code == 200 and retry.content.startswith(b"%PDF")
    assert retry.headers["X-Print-Product-Count"] == "4"
    confirmed = test_client.post(f"/labels/batches/{detail['batch_id']}/confirm").json()
    assert confirmed["marked_count"] == 4


# ----------------------------------------------------------------- ventas

def test_sales_total_and_pages_cover_the_whole_day(engine, client):
    test_client, _ = client
    day = date(2026, 10, 16)
    rng = random.Random(3)
    base = datetime(2026, 10, 16, 12, tzinfo=timezone.utc)
    rows = [dict(organization_id=OTHER if index % 5 == 0 else ORG, client_id=str(uuid4()), cashier="c",
                 date=day if index % 4 else day - timedelta(days=1), created_at=base + timedelta(seconds=rng.choice([0, 1, 2])),
                 total=Decimal(rng.randint(1, 99999)) / 100, paid=Decimal("1000.00"), change=Decimal("0.00"))
            for index in range(120)]
    with engine.begin() as connection:
        connection.execute(insert(Sale.__table__), rows)
        own = connection.execute(select(Sale.id, Sale.total).where(Sale.organization_id == ORG, Sale.date == day)
                                 .order_by(Sale.created_at.desc(), Sale.id.desc())).all()
    listed = []
    for page in range(1, 10):
        body = test_client.get(f"/sales?date={day}&page={page}&page_size=13").json()
        assert body["count"] == len(own)
        assert body["total"] == money(sum((total for _, total in own), Decimal(0)))
        listed += [sale["id"] for sale in body["sales"]]
    assert listed == [sale_id for sale_id, _ in own]
    assert test_client.get(f"/sales?date={day}&page_size=201").status_code == 422
