"""Single entry point: inspect/adopt/upgrade using Alembic in one transaction."""
import argparse
from pathlib import Path
import re

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from schema_migrations.schema import (
    HEAD, SchemaError, assert_schema, current_revision, recognize, require_postgres,
)

ROOT = Path(__file__).resolve().parents[1]


def alembic_config(connection):
    config = Config(str(ROOT / "alembic.ini"))
    config.attributes.update(connection=connection, checked_runner=True)
    return config


def upgrade_database(engine, *, organization_id=None, dry_run=False):
    """Never stamp an unrecognized schema; failure rolls back adoption and DDL."""
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            require_postgres(connection)
            connection.execute(text("SET LOCAL lock_timeout = '5s'"))
            if not connection.scalar(text("SELECT pg_try_advisory_xact_lock(1937076273, 20261105)")):
                raise SchemaError("Otra migración está en ejecución; reintentar cuando termine.")
            recognize(connection)  # Fail clearly before attempting locks on unknown objects.
            # Writers must be stopped operationally. Lock every existing table
            # to keep schema recognition and preservation checks stable.
            from schema_migrations.schema import table_names
            names = sorted(table_names(connection))
            if names:
                quoted = ', '.join('public.' + connection.dialect.identifier_preparer.quote(n) for n in names)
                connection.exec_driver_sql(f"LOCK TABLE {quoted} IN ACCESS EXCLUSIVE MODE")
            revision = recognize(connection)
            needs_org = revision == "0001_legacy" and any(
                connection.scalar(text(f'SELECT EXISTS (SELECT 1 FROM public.{table})'))
                for table in ("products", "product_price_changes", "print_batches", "missing_products")
            )
            if needs_org and not re.fullmatch(r"org_[A-Za-z0-9]{1,60}", organization_id or ""):
                raise SchemaError("La base anterior a organizaciones contiene datos: indicar --organization-id org_... explícito; no se asignará dueño por defecto.")
            connection.execute(text("SELECT set_config('app.bootstrap_organization_id', :org, true)"),
                               {"org": organization_id if needs_org else ""})
            before = {table: connection.scalar(text(f'SELECT count(*) FROM public.{table}')) for table in names}
            config = alembic_config(connection)
            if revision and current_revision(connection) is None:
                command.stamp(config, revision)
            command.upgrade(config, "head")
            assert_schema(connection, HEAD)
            if current_revision(connection) != HEAD:
                raise SchemaError("La revisión final no coincide con la requerida")
            for table, count in before.items():
                if connection.scalar(text(f'SELECT count(*) FROM public.{table}')) != count:
                    raise SchemaError(f"Cambió el conteo de {table}; se revierte toda la migración")
            result = {"from": revision or "empty", "to": HEAD, "rows_preserved": before, "dry_run": dry_run}
            if dry_run:
                transaction.rollback()
            else:
                transaction.commit()
            return result
        except BaseException:
            transaction.rollback()
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "upgrade"))
    parser.add_argument("--organization-id", help="Dueño explícito de todos los datos pre-organizaciones")
    parser.add_argument("--dry-run", action="store_true", help="Ejecutar y verificar con rollback; sólo upgrade")
    args = parser.parse_args()
    if args.action == "check" and (args.dry_run or args.organization_id):
        parser.error("check es sólo lectura y no acepta opciones de upgrade")
    from dotenv import load_dotenv
    from app.config import get_database_url
    load_dotenv()
    engine = create_engine(get_database_url())
    try:
        if args.action == "upgrade":
            print(upgrade_database(engine, organization_id=args.organization_id, dry_run=args.dry_run))
        else:
            with engine.connect() as connection:
                revision = recognize(connection)
                recorded = current_revision(connection)
            print(f"Esquema reconocido: {revision or 'vacío'}; versión registrada: {recorded or 'ninguna'}; requerida: {HEAD}")
            if recorded != HEAD:
                print("Pendiente: python -m scripts.migrate_database upgrade (ver docs/MIGRACIONES.md)")
                return 1
        return 0
    except SchemaError as error:
        print(str(error))
        return 1
    except DBAPIError as error:
        detail = getattr(getattr(error.orig, "diag", None), "message_primary", None)
        print(f"PostgreSQL rechazó la operación ({getattr(error.orig, 'pgcode', 'sin SQLSTATE')}): {detail or 'comprobar conexión y permisos'}. Ejecutar check al reconectar para determinar el estado; ver docs/MIGRACIONES.md.")
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
