"""Deprecated compatibility entry point; all evolution goes through Alembic."""
from scripts.migrate_database import upgrade_database


def migrate_organizations(engine, organization_id, *, dry_run=False):
    import re
    if not re.fullmatch(r"org_[A-Za-z0-9]{1,60}", organization_id or ""):
        raise RuntimeError("BOOTSTRAP_ORGANIZATION_ID debe ser un ID org_... explícito")
    result = upgrade_database(engine, organization_id=organization_id, dry_run=dry_run)
    return {table: result["rows_preserved"].get(table, 0) for table in (
        "products", "product_price_changes", "print_batches", "missing_products", "print_batch_items"
    )}


if __name__ == "__main__":
    raise SystemExit("Comando retirado: usar python -m scripts.migrate_database upgrade --organization-id org_...; ver docs/MIGRACIONES.md")
