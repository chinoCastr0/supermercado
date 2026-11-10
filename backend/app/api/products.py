"""Operaciones HTTP de catálogo, precios, importación y exportación.

Las escrituras coordinan producto, historial y versión del cartel en una sesión.
Toda consulta filtra por la organización activa (ctx.org_id) y cada endpoint
exige su permiso de Clerk; un id de otra organización responde 404.
Este módulo todavía mezcla transporte, consultas y reglas de negocio; extraer
casos de uso antes de agregar otros adaptadores que deban aplicar esas reglas."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from pydantic import ValidationError
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from app.tenancy import TenantStore, for_org
from app.concurrency import translate_lock_errors

from app import permissions
from app.auth import AuthContext, ensure_permission, get_auth_context, require_permission
from app.dependencies import get_tenant_db
from app.models.price_change import ProductPriceChange
from app.models.product import Product
from app.schemas.product import (
    BulkDeleteRequest,
    BulkDeleteResponse,
    BulkPriceUpdateRequest,
    BulkPriceUpdateResponse,
    ProductCreate,
    ProductPage,
    ProductPriceChangeResponse,
    ProductResponse,
    ProductSort,
    ProductSummary,
    ProductUpdate,
)
from app.services.excel_import import parse_excel_rows
from app.services.product_queries import MAX_PAGE_SIZE, PENDING_LABEL, product_conditions, product_order
from app.services.label_state import mark_label_pending, visible_label_changed
from app.services.register_export import RegisterExportError, build_presur_file
from app.tenancy import get_owned


router = APIRouter(
    prefix="/products",
    tags=["Products"],
)
IMPORT_QUERY_BATCH_SIZE = 500
@router.post(
    "",
    response_model=ProductResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_product(
    product_data: ProductCreate,
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(require_permission(permissions.PRODUCTS_MANAGE)),
) -> Product:
    """Inserta producto e historial inicial en una misma transacción.

    El precio inicial no es un cambio de precio: alcanza con products:manage."""
    db = for_org(db, ctx.org_id)
    product = Product(**product_data.model_dump(), organization_id=ctx.org_id)
    try:
        db.add(product)
        db.flush()
        db.add(
            ProductPriceChange(
                product_id=product.id,
                barcode=product.barcode,
                old_price=None,
                new_price=product.price,
                source="manual_create",
                organization_id=ctx.org_id,
                changed_by=ctx.user_id,
            )
        )
        db.commit()
    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ya existe un producto con ese código de barras",
        )

    db.refresh(product)

    return product


@router.get(
    "",
    response_model=list[ProductResponse],
)
def list_products(
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(require_permission(permissions.PRODUCTS_READ)),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    print_status: str = Query(default="all", pattern="^(all|pending|printed)$"),
    search: Annotated[str, Query(max_length=200)] = "",
) -> list[Product]:
    """Búsqueda acotada (selector de referencia): relevancia, sin total global.

    La pantalla de inventario usa /products/page, con orden e indicadores."""
    db = for_org(db, ctx.org_id)
    conditions, relevance = product_conditions(ctx.org_id, print_status, search)
    statement = (
        db.select(Product)
        .where(*conditions)
        .order_by(*product_order("relevance", relevance))
        .offset(skip)
        .limit(limit)
    )
    return list(db.scalars(statement).all())


@router.get("/page", response_model=ProductPage)
def product_page(
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(require_permission(permissions.PRODUCTS_READ)),
    page: int = Query(default=1, ge=1, le=100_000),
    page_size: int = Query(default=10, ge=1, le=MAX_PAGE_SIZE),
    sort: ProductSort = "updated-desc",
    print_status: str = Query(default="all", pattern="^(all|pending|printed)$"),
    search: Annotated[str, Query(max_length=200)] = "",
) -> ProductPage:
    """Una página ordenada en SQL, con total e indicadores del filtro completo.

    Los indicadores salen de una única agregación (COUNT con FILTER) sobre el
    mismo WHERE; no dependen de la página ni descargan filas. Una página más
    allá del final devuelve items vacíos con el total real."""
    db = for_org(db, ctx.org_id)
    db.read_snapshot()  # Total, indicadores y página de una misma foto.
    conditions, relevance = product_conditions(ctx.org_id, print_status, search)
    total, pending = db.execute(
        db.select(
            func.count(Product.id),
            func.count(Product.id).filter(PENDING_LABEL),
        ).where(*conditions)
    ).one()
    items = db.scalars(
        db.select(Product)
        .where(*conditions)
        .order_by(*product_order(sort, relevance))
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return ProductPage(
        items=[ProductResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
        sort=sort,
        summary=ProductSummary(total=total, pending=pending),
    )


@router.get(
    "/export/register",
    response_class=Response,
    responses={
        status.HTTP_200_OK: {
            "content": {"application/octet-stream": {}},
            "description": "Archivo PRESUR1.DAT listo para la caja registradora",
        }
    },
)
def export_register_products(
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(require_permission(permissions.EXPORT_REGISTER)),
) -> Response:
    """Descarga todos los productos de la organización en el formato de la caja."""
    db = for_org(db, ctx.org_id)
    products = db.scalars(
        db.select(Product)
        .where(Product.organization_id == ctx.org_id)
        .order_by(Product.id)
    ).all()

    try:
        content = build_presur_file(products)
    except RegisterExportError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    return Response(
        content=content,
        media_type="application/octet-stream",
        headers={"Content-Disposition": 'attachment; filename="PRESUR1.DAT"'},
    )


@router.get(
    "/by-barcode",
    response_model=ProductResponse,
)
def get_product_by_barcode(
    barcode: str = Query(min_length=1, max_length=50),
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(require_permission(permissions.PRODUCTS_READ)),
) -> Product:
    """Busca un producto por el valor textual exacto de su código de barras."""
    db = for_org(db, ctx.org_id)
    product = db.scalar(
        db.select(Product).where(
            Product.organization_id == ctx.org_id,
            Product.barcode == barcode.strip(),
        )
    )
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f'No existe un producto con el código de barras "{barcode}".',
        )
    return product


@router.get(
    "/{product_id}",
    response_model=ProductResponse,
)
def get_product(
    product_id: int,
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(require_permission(permissions.PRODUCTS_READ)),
) -> Product:
    """Obtiene la identidad interna o responde 404 si no existe en la organización."""
    db = for_org(db, ctx.org_id)
    product = get_owned(db, Product, product_id, ctx.org_id)

    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Producto no encontrado",
        )

    return product


@router.get(
    "/{product_id}/price-history",
    response_model=list[ProductPriceChangeResponse],
)
def get_product_price_history(
    product_id: int,
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(require_permission(permissions.PRODUCTS_READ)),
) -> list[ProductPriceChange]:
    """Lista eventos incluso si el producto fue borrado; actualmente sin paginar."""
    db = for_org(db, ctx.org_id)
    return list(
        db.scalars(
            db.select(ProductPriceChange)
            .where(
                ProductPriceChange.organization_id == ctx.org_id,
                ProductPriceChange.product_id == product_id,
            )
            .order_by(ProductPriceChange.id)
        ).all()
    )


@router.put(
    "/bulk-price",
    response_model=BulkPriceUpdateResponse,
)
def bulk_update_price(
    payload: BulkPriceUpdateRequest,
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(require_permission(permissions.PRICES_EDIT)),
) -> BulkPriceUpdateResponse:
    """Aplica un precio absoluto solo si todo el lote conserva su revision."""
    db = for_org(db, ctx.org_id)

    with translate_lock_errors(db):
        requested = {item.id: item for item in payload.products}
        products = db.scalars(
            db.select(Product)
            .where(Product.organization_id == ctx.org_id, Product.id.in_(requested))
            .order_by(Product.id)
            .with_for_update()
        ).all()
        by_id = {product.id: product for product in products}
        missing_ids = sorted(set(requested) - set(by_id))
        if missing_ids:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "message": "Hay productos seleccionados que ya no existen.",
                    "missing_product_ids": missing_ids,
                },
            )

        conflicts = [
            {
                "id": product.id,
                "expected_revision": requested[product.id].expected_revision,
                "current_revision": product.revision,
            }
            for product in products
            if product.revision != requested[product.id].expected_revision
        ]
        if conflicts:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": (
                        "Uno o mas productos cambiaron. Recarga y revisa la "
                        "seleccion antes de volver a intentar."
                    ),
                    "conflicts": conflicts,
                },
            )

        changed_products = [
            product for product in products if product.price != payload.price
        ]
        for product in changed_products:
            old_price = product.price
            mark_label_pending(product)
            product.price = payload.price
            product.revision += 1
            db.add(
                ProductPriceChange(
                    product_id=product.id,
                    barcode=product.barcode,
                    old_price=old_price,
                    new_price=product.price,
                    source="bulk_manual_update",
                    organization_id=ctx.org_id,
                    changed_by=ctx.user_id,
                )
            )

        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No se pudo aplicar el lote; ningun precio fue modificado.",
            ) from None

        return BulkPriceUpdateResponse(
            updated_count=len(changed_products),
            unchanged_count=len(products) - len(changed_products),
        )


@router.delete(
    "/bulk",
    response_model=BulkDeleteResponse,
)
def bulk_delete_products(
    payload: BulkDeleteRequest,
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(require_permission(permissions.PRODUCTS_MANAGE)),
) -> BulkDeleteResponse:
    """Elimina la seleccion completa o no elimina ningun producto."""
    db = for_org(db, ctx.org_id)

    with translate_lock_errors(db):
        requested_ids = set(payload.product_ids)
        products = db.scalars(
            db.select(Product)
            .where(Product.organization_id == ctx.org_id, Product.id.in_(requested_ids))
            .order_by(Product.id)
            .with_for_update()
        ).all()
        found_ids = {product.id for product in products}
        missing_ids = sorted(requested_ids - found_ids)
        if missing_ids:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "message": "Hay productos seleccionados que ya no existen.",
                    "missing_product_ids": missing_ids,
                },
            )

        for product in products:
            db.delete(product)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No se pudo eliminar el lote; ningun producto fue eliminado.",
            ) from None

        return BulkDeleteResponse(deleted_count=len(products))


@router.put(
    "/{product_id}",
    response_model=ProductResponse,
)
def update_product(
    product_id: int,
    product_data: ProductUpdate,
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(get_auth_context),
) -> Product:
    """Bloquea la fila, verifica revisión y audita cambios efectivos de precio.

    El permiso depende de lo que cambia: precio exige prices:edit y el resto
    de los campos products:manage."""
    db = for_org(db, ctx.org_id)
    ensure_permission(ctx, permissions.PRODUCTS_READ)
    product = get_owned(db, Product, product_id, ctx.org_id, lock=True)

    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Producto no encontrado",
        )

    update_data = product_data.model_dump(exclude_unset=True)
    expected_revision = update_data.pop("expected_revision")
    if product.revision != expected_revision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "El producto cambió desde que se abrió. Recargá la lista "
                "y revisá el precio antes de volver a guardar."
            ),
        )

    changed_data = {
        field: value
        for field, value in update_data.items()
        if getattr(product, field) != value
    }
    if not changed_data:
        return product

    if "price" in changed_data:
        ensure_permission(ctx, permissions.PRICES_EDIT)
    if set(changed_data) - {"price"}:
        ensure_permission(ctx, permissions.PRODUCTS_MANAGE)

    # El DTO sólo valida el peso y la unidad que llegaron juntos en esta
    # petición; una actualización parcial puede enviar uno solo y dejar el
    # producto con el otro campo desactualizado. Se valida el estado final
    # fusionado con lo persistido, no sólo lo enviado. Ver A03.
    if "weight" in changed_data or "weight_unit" in changed_data:
        final_weight = changed_data.get("weight", product.weight)
        final_weight_unit = changed_data.get("weight_unit", product.weight_unit)
        if (final_weight is None) != (final_weight_unit is None):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="El peso y su unidad deben informarse juntos.",
            )

    if visible_label_changed(product, changed_data):
        mark_label_pending(product)

    old_price = product.price
    for field, value in changed_data.items():
        setattr(product, field, value)
    product.revision += 1
    if "price" in changed_data:
        db.add(
            ProductPriceChange(
                product_id=product.id,
                barcode=product.barcode,
                old_price=old_price,
                new_price=product.price,
                source="manual_update",
                organization_id=ctx.org_id,
                changed_by=ctx.user_id,
            )
        )

    try:
        db.commit()
    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ya existe otro producto con ese código de barras",
        )

    db.refresh(product)

    return product


@router.delete(
    "/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_product(
    product_id: int,
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(require_permission(permissions.PRODUCTS_MANAGE)),
) -> None:
    """Borra definitivamente el producto; no verifica la revisión del cliente."""
    db = for_org(db, ctx.org_id)
    product = get_owned(db, Product, product_id, ctx.org_id)

    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Producto no encontrado",
        )

    db.delete(product)
    db.commit()


@router.post(
    "/import",
    status_code=status.HTTP_200_OK,
)
def import_products(
    file: UploadFile = File(...),
    db: TenantStore = Depends(get_tenant_db),
    ctx: AuthContext = Depends(require_permission(permissions.PRODUCTS_MANAGE)),
) -> dict[str, int | list[str]]:
    """Deduplica por barcode y confirma todo junto; sólo aumenta precios existentes.

    Si el archivo sube precios existentes exige además prices:edit; sin ese
    permiso no se aplica ninguna fila (todo o nada)."""
    db = for_org(db, ctx.org_id)
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Debe adjuntar un archivo",
        )

    try:
        parsed = parse_excel_rows(file.file.read(), file.filename)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    # Motivos legibles para filas que el archivo no pudo aportar; antes se
    # perdían en silencio y una importación podía "tener éxito" sin cargar
    # nada. Ver A02.
    invalid_rows: list[str] = [
        f"Fila {item.row_number}: {item.reason}" for item in parsed.skipped
    ]

    skipped_barcodes: list[str] = []
    rows_by_barcode: dict[str, dict] = {}
    for row in parsed.rows:
        barcode = row["barcode"].strip()
        if not barcode:
            skipped_barcodes.append(row["name"])
            continue
        # Si el archivo repite un código, la última fila es la versión vigente.
        rows_by_barcode[barcode] = row

    with translate_lock_errors(db):
        return _apply_import(db, ctx, rows_by_barcode, invalid_rows, skipped_barcodes)


def _lock_existing_by_barcode(db: TenantStore, organization_id: str, barcodes: list[str]) -> dict[str, Product]:
    """Bloquea los productos existentes en el orden global (id ascendente).

    1) Resuelve ids sin bloquear. 2) Bloquea por bloques de ids ordenados, cada
    uno con ORDER BY id: el orden total de adquisición es id ascendente, igual
    que en cambios masivos y carteles, y no depende del orden del archivo.
    Un producto cuyo código cambió entre ambos pasos deja de considerarse
    existente; si su código se reutilizó, la unicidad aborta todo el archivo."""
    ids: list[int] = []
    for start in range(0, len(barcodes), IMPORT_QUERY_BATCH_SIZE):
        chunk = barcodes[start : start + IMPORT_QUERY_BATCH_SIZE]
        ids.extend(db.scalars(
            db.select(Product.id).where(
                Product.organization_id == organization_id, Product.barcode.in_(chunk)
            )
        ).all())
    ids.sort()
    wanted = set(barcodes)
    locked: dict[str, Product] = {}
    for start in range(0, len(ids), IMPORT_QUERY_BATCH_SIZE):
        chunk = ids[start : start + IMPORT_QUERY_BATCH_SIZE]
        products = db.scalars(
            db.select(Product)
            .where(Product.organization_id == organization_id, Product.id.in_(chunk))
            .order_by(Product.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
        locked.update({p.barcode: p for p in products if p.barcode in wanted})
    return locked


def _apply_import(db, ctx, rows_by_barcode, invalid_rows, skipped_barcodes):
    """Tramo transaccional de la importación: todo el archivo o nada."""
    existing_by_barcode = _lock_existing_by_barcode(db, ctx.org_id, list(rows_by_barcode))

    imported_count = 0
    updated_count = 0
    price_updated_count = 0
    preserved_price_barcodes: list[str] = []
    new_products: list[Product] = []
    for barcode, row in rows_by_barcode.items():
        existing_product = existing_by_barcode.get(barcode)
        if existing_product is None:
            # Un barcode nuevo persiste todos sus campos: debe cumplir las
            # mismas reglas que el alta manual (límites de caja, peso y
            # unidad) para no crear datos que luego bloqueen la exportación
            # o no puedan editarse con el mismo contenido. Ver A09.
            try:
                validated = ProductCreate(**row)
            except ValidationError as exc:
                invalid_rows.append(
                    f'Código "{barcode}": {exc.errors()[0]["msg"].removeprefix("Value error, ")}'
                )
                continue
            product = Product(
                **validated.model_dump(),
                organization_id=ctx.org_id,
                last_updated=row["last_updated"],
            )
            new_products.append(product)
            imported_count += 1
        else:
            updated_count += 1
            # Para un barcode existente, la importacion solo puede aumentar el
            # precio. Nombre, estado, peso, unidad y fechas pertenecen al
            # registro existente y nunca se copian desde el archivo.
            if row["price"] <= existing_product.price:
                if row["price"] < existing_product.price:
                    preserved_price_barcodes.append(barcode)
                continue

            old_price = existing_product.price
            mark_label_pending(existing_product)
            existing_product.price = row["price"]
            existing_product.revision += 1
            price_updated_count += 1
            db.add(
                ProductPriceChange(
                    product_id=existing_product.id,
                    barcode=existing_product.barcode,
                    old_price=old_price,
                    new_price=existing_product.price,
                    source="import_update",
                    organization_id=ctx.org_id,
                    changed_by=ctx.user_id,
                )
            )

    if price_updated_count and not ctx.has(permissions.PRICES_EDIT):
        db.rollback()
        ensure_permission(ctx, permissions.PRICES_EDIT)

    # Las altas esperan en el índice único si otra importación inserta el mismo
    # código: insertarlas ordenadas por código evita esperas cruzadas.
    new_products.sort(key=lambda product: product.barcode)
    db.add_all(new_products)
    try:
        db.flush()
        db.add_all(
            [
                ProductPriceChange(
                    product_id=product.id,
                    barcode=product.barcode,
                    old_price=None,
                    new_price=product.price,
                    source="import_create",
                    organization_id=ctx.org_id,
                    changed_by=ctx.user_id,
                )
                for product in new_products
            ]
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Hubo un conflicto al importar los productos",
        ) from None

    return {
        "imported_count": imported_count,
        "updated_count": updated_count,
        "price_updated_count": price_updated_count,
        "preserved_price_barcodes": preserved_price_barcodes,
        "skipped_barcodes": skipped_barcodes,
        "invalid_rows": invalid_rows,
    }
