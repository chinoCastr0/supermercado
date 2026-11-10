"""Endpoints transaccionales para generación y confirmación de carteles.

Lotes y productos se leen siempre dentro de la organización activa; los ítems
de un lote heredan la organización del lote (FK batch_id)."""

from datetime import datetime, timezone
import json
import logging
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func
from app.tenancy import TenantStore, for_org

from app import permissions
from app.auth import AuthContext, require_permission
from app.dependencies import get_tenant_db
from app.models.print_batch import PrintBatch, PrintBatchItem
from app.models.product import Product
from app.schemas.product import (
    BatchConfirmationResponse,
    LabelGenerationRequest,
    MAX_LABEL_PRODUCTS,
    PrintStatusResponse,
    ProductPrintStatusUpdate,
)
from app.concurrency import translate_lock_errors
from app.services.label_pdf import LabelProductSnapshot, build_labels_pdf, partition_printable
from app.services.product_queries import PENDING_LABEL, product_conditions, product_order
from app.tenancy import get_owned


router = APIRouter(prefix="/labels", tags=["Labels"])
logger = logging.getLogger(__name__)


def _products_in_requested_order(
    db: TenantStore,
    product_ids: list[int],
    organization_id: str,
) -> list[Product]:
    """Deduplica IDs y restaura su orden, sin bloquear filas.

    IDs de otra organización se informan como inexistentes."""
    db = for_org(db, organization_id)
    unique_ids = list(dict.fromkeys(product_ids))
    statement = db.select(Product).where(
        Product.organization_id == organization_id,
        Product.id.in_(unique_ids),
    )
    products = db.scalars(statement).all()
    by_id = {product.id: product for product in products}
    missing = [product_id for product_id in unique_ids if product_id not in by_id]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No existen los productos: {', '.join(map(str, missing))}",
        )
    return [by_id[product_id] for product_id in unique_ids]


@router.get("/pending-count")
def pending_count(
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(require_permission(permissions.PRODUCTS_READ)),
) -> dict[str, int]:
    """Cuenta carteles cuya versión vigente aún no tiene confirmación."""
    db = for_org(db, ctx.org_id)
    count = db.scalar(
        db.select(func.count(Product.id)).where(
            Product.organization_id == ctx.org_id,
            PENDING_LABEL,
        )
    )
    return {"pending_count": int(count or 0)}


@router.put("/status", response_model=PrintStatusResponse)
def set_print_status(
    payload: ProductPrintStatusUpdate,
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(require_permission(permissions.LABELS_PRINT)),
) -> PrintStatusResponse:
    """Valida todas las versiones bajo bloqueo antes de modificar la selección."""
    db = for_org(db, ctx.org_id)
    with translate_lock_errors(db):
        return _set_print_status_locked(db, ctx, payload)


def _set_print_status_locked(db: TenantStore, ctx: AuthContext, payload: ProductPrintStatusUpdate) -> PrintStatusResponse:
    requested = {item.id: item.expected_label_version for item in payload.products}
    products = db.scalars(
        db.select(Product).where(Product.organization_id == ctx.org_id, Product.id.in_(requested))
        .order_by(Product.id).with_for_update().execution_options(populate_existing=True)
    ).all()
    missing = sorted(set(requested) - {product.id for product in products})
    if missing:
        db.rollback()
        raise HTTPException(404, detail={
            "code": "label_products_missing",
            "message": "Hay productos seleccionados que ya no existen. No se modificó ningún cartel. Recargá y revisá la selección.",
            "missing_product_ids": missing,
        })
    conflicts = [
        {"id": product.id, "expected_label_version": requested[product.id], "current_label_version": product.label_version}
        for product in products if product.label_version != requested[product.id]
    ]
    if conflicts:
        db.rollback()
        raise HTTPException(409, detail={
            "code": "label_version_conflict",
            "message": "Cambió el contenido de uno o más carteles. No se modificó ningún cartel. Recargá y revisá la selección antes de confirmar otra vez.",
            "conflicts": conflicts,
        })
    now = datetime.now(timezone.utc)
    for product in products:
        if payload.printed:
            product.printed_label_version = product.label_version
            product.printed_at = now
        else:
            product.printed_label_version = None
            product.printed_at = None
    db.commit()
    return PrintStatusResponse(updated_count=len(products))


def _resolve_selection(db: TenantStore, payload: LabelGenerationRequest, organization_id: str) -> list[Product]:
    """Lectura sin bloqueo: un único SELECT ve un estado consistente del catálogo.

    No hace falta FOR UPDATE: el lote guarda la versión de cada cartel y la
    confirmación posterior sólo marca los que siguen vigentes."""
    if payload.product_ids is not None:
        return _products_in_requested_order(db, payload.product_ids, organization_id)
    selection = payload.selection
    # «Seleccionar todos los pendientes»: siempre limitado a pendientes.
    conditions, relevance = product_conditions(organization_id, selection.filter.print_status, selection.filter.search)
    conditions.append(PENDING_LABEL)  # Con filtro «impresos» el conjunto queda vacío.
    if selection.exclude_ids:
        conditions.append(Product.id.not_in(selection.exclude_ids))
    products = db.scalars(
        db.select(Product).where(*conditions)
        .order_by(*product_order(selection.sort, relevance))
        .limit(MAX_LABEL_PRODUCTS + 1)
    ).all()
    if len(products) > MAX_LABEL_PRODUCTS:
        raise HTTPException(422, {
            "code": "label_selection_too_large",
            "message": f"La selección supera {MAX_LABEL_PRODUCTS} carteles. Acotá la búsqueda.",
        })
    if not products:
        raise HTTPException(422, {"code": "label_selection_empty", "message": "No hay carteles pendientes en esta selección."})
    return list(products)


def _pdf_response(content: bytes, batch_id: str, product_count: int, filename: str, warnings: list[dict]) -> Response:
    skipped_ids = [warning["product_id"] for warning in warnings]
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{filename}"',
            "X-Print-Batch-Id": batch_id,
            "X-Print-Product-Count": str(product_count),
            "X-Print-Skipped-Ids": ",".join(map(str, skipped_ids)),
            "X-Print-Warnings": json.dumps(warnings, ensure_ascii=True),
        },
    )


@router.post(
    "/generate",
    response_class=Response,
    responses={status.HTTP_200_OK: {"content": {"application/pdf": {}}}},
)
def generate_labels(
    payload: LabelGenerationRequest,
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(require_permission(permissions.LABELS_PRINT)),
) -> Response:
    """Persiste primero un snapshot durable y recién después renderiza el PDF.

    1) Lee la selección sin bloquear productos. 2) Inserta lote e ítems con
    los valores leídos y confirma: la transacción sólo dura esas escrituras.
    3) Renderiza desde el snapshot, sin transacción abierta. Si el render falla,
    el lote ya existe (estado generated) y GET /labels/batches/{id}/pdf permite
    reintentar con el mismo contenido; responde 500 label_render_failed con
    batch_id. Ningún producto queda bloqueado durante el render."""
    db = for_org(db, ctx.org_id)
    products = _resolve_selection(db, payload, ctx.org_id)
    snapshots = [
        LabelProductSnapshot(
            id=product.id,
            barcode=product.barcode,
            name=product.name,
            price=product.price,
            weight=product.weight,
            weight_unit=product.weight_unit,
        )
        for product in products
    ]
    label_versions = {product.id: product.label_version for product in products}
    printable, skipped = partition_printable(snapshots)
    if not printable:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Ningún producto tiene un código de barras representable.",
        )

    batch = PrintBatch(
        id=str(uuid4()), status="generated", organization_id=ctx.org_id
    )
    db.add(batch)
    for position, snapshot in enumerate(printable):
        db.add(
            PrintBatchItem(
                batch_id=batch.id,
                product_id=snapshot.id,
                label_version=label_versions[snapshot.id],
                position=position,
                snapshot_barcode=snapshot.barcode,
                snapshot_name=snapshot.name,
                snapshot_price=snapshot.price,
                snapshot_weight=snapshot.weight,
                snapshot_weight_unit=snapshot.weight_unit,
            )
        )
    batch_id = batch.id
    db.commit()

    warnings = [
        {
            "product_id": warning.product_id,
            "name": warning.product_name,
            "reason": warning.reason,
        }
        for warning in skipped
    ]
    try:
        pdf_result = build_labels_pdf(printable)
    except Exception:
        logger.exception("Falló el render del lote %s", batch_id)
        raise HTTPException(500, {
            "code": "label_render_failed",
            "batch_id": batch_id,
            "message": "El lote quedó guardado pero no se pudo generar el PDF. Reintentá la descarga del lote.",
        }) from None
    timestamp = datetime.now().strftime("%Y%m%d-%H%M")
    return _pdf_response(pdf_result.content, batch_id, len(pdf_result.generated_product_ids),
                         f"carteles-precios-{timestamp}.pdf", warnings)


@router.get(
    "/batches/{batch_id}/pdf",
    response_class=Response,
    responses={status.HTTP_200_OK: {"content": {"application/pdf": {}}}},
)
def reprint_batch_pdf(
    batch_id: str,
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(require_permission(permissions.LABELS_PRINT)),
) -> Response:
    """Reconstruye desde snapshots; rechaza lotes históricos incompletos."""
    db = for_org(db, ctx.org_id)
    batch = get_owned(db, PrintBatch, batch_id, ctx.org_id)
    if batch is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Lote de impresión no encontrado.",
        )

    items = db.scalars(
        db.select(PrintBatchItem)
        .where(PrintBatchItem.batch_id == batch_id)
        .order_by(PrintBatchItem.position, PrintBatchItem.product_id)
    ).all()
    if not items or any(
        item.position is None
        or item.snapshot_barcode is None
        or item.snapshot_name is None
        or item.snapshot_price is None
        for item in items
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Este lote histórico no conserva una copia completa y no puede "
                "reimprimirse con garantías."
            ),
        )

    snapshots = [
        LabelProductSnapshot(
            id=item.product_id,
            barcode=item.snapshot_barcode,
            name=item.snapshot_name,
            price=item.snapshot_price,
            weight=item.snapshot_weight,
            weight_unit=item.snapshot_weight_unit,
        )
        for item in items
    ]
    db.rollback()  # Sólo lectura: libera la conexión antes del render.
    pdf_result = build_labels_pdf(snapshots)
    return _pdf_response(pdf_result.content, batch_id, len(pdf_result.generated_product_ids),
                         f"carteles-precios-lote-{batch_id}.pdf", [])


@router.post(
    "/batches/{batch_id}/confirm",
    response_model=BatchConfirmationResponse,
)
def confirm_batch(
    batch_id: str,
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(require_permission(permissions.LABELS_PRINT)),
) -> BatchConfirmationResponse:
    """Compara versiones bajo bloqueo y confirma las coincidencias.

    Orden de bloqueos: primero el lote (serializa confirmaciones del mismo lote),
    después sus productos por id ascendente, igual que el resto de operaciones
    masivas. Una edición concurrente espera o hace esperar: nunca se marca una
    versión distinta de la impresa."""
    db = for_org(db, ctx.org_id)
    with translate_lock_errors(db):
        return _confirm_locked(db, ctx, batch_id)


def _confirm_locked(db: TenantStore, ctx: AuthContext, batch_id: str) -> BatchConfirmationResponse:
    batch = get_owned(db, PrintBatch, batch_id, ctx.org_id, lock=True)
    if batch is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Lote de impresión no encontrado.",
        )

    items = db.scalars(
        db.select(PrintBatchItem).where(PrintBatchItem.batch_id == batch_id)
        .order_by(PrintBatchItem.position, PrintBatchItem.product_id)
    ).all()
    products = db.scalars(
        db.select(Product).where(
            Product.organization_id == ctx.org_id,
            Product.id.in_([item.product_id for item in items]),
        ).order_by(Product.id).with_for_update().execution_options(populate_existing=True)
    ).all()
    by_id = {product.id: product for product in products}
    stale_ids: list[int] = []
    missing_ids: list[int] = []
    confirmed_ids: list[int] = []
    now = datetime.now(timezone.utc)

    for item in items:
        product = by_id.get(item.product_id)
        if product is None:
            missing_ids.append(item.product_id)
        elif product.label_version != item.label_version:
            stale_ids.append(item.product_id)
        else:
            product.printed_label_version = item.label_version
            product.printed_at = now
            confirmed_ids.append(item.product_id)

    batch.confirmed_at = now
    batch.status = "confirmed" if not stale_ids and not missing_ids else "partial"
    db.commit()
    return BatchConfirmationResponse(
        batch_id=batch_id,
        marked_count=len(confirmed_ids),
        confirmed_product_ids=confirmed_ids,
        stale_product_ids=stale_ids,
        missing_product_ids=missing_ids,
    )
