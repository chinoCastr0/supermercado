"""Reconocimiento de sólo lectura antes de adoptar o arrancar un esquema.

El manifest es independiente del ORM vigente y sus perfiles se verifican contra
PostgreSQL descartable, incluida 0013. Los defaults aceptados corresponden al SQL
o al ORM. Restricciones y predicados se comparan según los interpreta PostgreSQL.
Un esquema desconocido se rechaza, incluso si fue marcado con una revisión falsa.
"""
import json
import re
from pathlib import Path

from sqlalchemy import inspect, text

ROOT = Path(__file__).resolve().parent
HEAD = "0013_sale_name"
STAGES = {
    "0001_legacy": {"products", "product_price_changes", "print_batches", "print_batch_items", "missing_products"},
    "0002_organizations": {"products", "product_price_changes", "print_batches", "print_batch_items", "missing_products"},
    "0003_roles": {"products", "product_price_changes", "print_batches", "print_batch_items", "missing_products", "member_roles"},
    "0004_cash": {"products", "product_price_changes", "print_batches", "print_batch_items", "missing_products", "member_roles", "sales", "sale_items", "cash_closures"},
    "0005_orders": {"products", "product_price_changes", "print_batches", "print_batch_items", "missing_products", "member_roles", "sales", "sale_items", "cash_closures", "orders"},
}
STAGES["0006_schema_contract"] = STAGES["0005_orders"]
STAGES["0007_revisions"] = STAGES["0005_orders"]
STAGES["0008_order_idempotency"] = STAGES["0005_orders"] | {"order_creations"}
STAGES["0009_order_history"] = STAGES["0008_order_idempotency"] | {"order_events", "order_payments"}
STAGES["0010_closure_history"] = STAGES["0009_order_history"] | {"cash_closure_events"}
STAGES["0011_tenant_relations"] = STAGES["0010_closure_history"]
STAGES["0012_growth_indexes"] = STAGES["0011_tenant_relations"]
STAGES[HEAD] = STAGES["0012_growth_indexes"]
# Sólo estas etapas existieron sin Alembic (SQL histórico); 0006+ nacen versionadas.
UNVERSIONED_STAGES = ("0001_legacy", "0002_organizations", "0003_roles", "0004_cash", "0005_orders")
HELP = "Hacer backup, detener escritores y ejecutar python -m scripts.migrate_database upgrade (ver docs/MIGRACIONES.md)."


class SchemaError(RuntimeError):
    pass


def require_postgres(connection):
    if connection.dialect.name != "postgresql":
        raise SchemaError("Las migraciones y el arranque requieren PostgreSQL; SQLite sólo sirve para tests unitarios.")
    if connection.scalar(text("SELECT current_schema()")) != "public":
        raise SchemaError("Se requiere schema public como esquema activo; revisar search_path.")


def table_names(connection):
    return set(connection.scalars(text("""
        SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f')
    """))) - {"alembic_version"}


def signature(connection, table):
    """Stable semantic signature, excluding object names but not their behavior."""
    columns = {}
    for col in inspect(connection).get_columns(table, schema="public"):
        default = col.get("default")
        if default and default.startswith("nextval("):
            sequence = connection.scalar(text("SELECT pg_get_serial_sequence(:table, :column)"),
                                         {"table": f"public.{table}", "column": col["name"]})
            expression = re.fullmatch(r"nextval\('([^']+)'::regclass\)", default)
            referenced = expression[1].replace('"', '') if expression else None
            if not sequence or referenced not in {sequence, sequence.removeprefix("public.")}:
                raise SchemaError(f"{table}.{col['name']}: secuencia no reconocida")
            options = connection.execute(text("""
                SELECT seqtypid::regtype::text, seqincrement, seqmin, seqmax, seqcycle
                FROM pg_sequence WHERE seqrelid=to_regclass(:sequence)
            """), {"sequence": sequence}).one()
            if tuple(options) != ("integer", 1, 1, 2147483647, False):
                raise SchemaError(f"{table}.{col['name']}: opciones de secuencia no reconocidas")
            default = "<owned serial>"
        columns[col["name"]] = {
            "type": str(col["type"].compile(dialect=connection.dialect)),
            "nullable": col["nullable"], "default": default,
            "identity": col.get("identity"), "computed": col.get("computed"),
        }
    constraints = sorted(connection.scalars(text("""
        SELECT pg_get_constraintdef(oid, true) FROM pg_constraint
        WHERE conrelid=to_regclass(:table) AND contype NOT IN ('u','n')
    """), {"table": f"public.{table}"}))
    indexes = []
    for row in connection.execute(text("""
        SELECT i.indisunique, i.indisvalid, i.indisready, am.amname,
               ARRAY(SELECT pg_get_indexdef(i.indexrelid, k, true)
                     FROM generate_series(1, i.indnatts) k) AS keys,
               i.indnkeyatts, pg_get_expr(i.indpred, i.indrelid, true) AS predicate
        FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid
        JOIN pg_am am ON am.oid=c.relam WHERE i.indrelid=to_regclass(:table)
        AND NOT i.indisprimary
    """), {"table": f"public.{table}"}):
        indexes.append(list(row))
    indexes.sort(key=lambda x: json.dumps(x, sort_keys=True))
    special = connection.scalar(text("""
        SELECT c.relrowsecurity OR c.relforcerowsecurity OR c.relkind <> 'r'
            OR EXISTS (SELECT 1 FROM pg_trigger t WHERE t.tgrelid=c.oid AND NOT t.tgisinternal)
            OR EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid=c.oid)
            OR EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conrelid=c.oid AND k.contype='u' AND k.condeferrable)
            OR EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid=c.oid AND i.indnullsnotdistinct)
            OR EXISTS (SELECT 1 FROM pg_attribute a JOIN pg_type t ON a.atttypid=t.oid
                       WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
                       AND a.attcollation<>t.typcollation)
        FROM pg_class c WHERE c.oid=to_regclass(:table)
    """), {"table": f"public.{table}"})
    return {"columns": columns, "constraints": constraints, "indexes": indexes, "special": special}


def schema_errors(connection, revision, *, legacy=False):
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    expected = {table: manifest["profiles"][profile]
                for table, profile in manifest["revisions"][revision].items()}
    actual_tables = table_names(connection)
    errors = []
    if actual_tables != set(expected):
        errors.append(f"tablas faltantes={sorted(set(expected)-actual_tables)}, desconocidas={sorted(actual_tables-set(expected))}")
    for table in sorted(actual_tables & set(expected)):
        actual = signature(connection, table)
        contract = expected[table]
        # active is a documented legacy field, retired only by revision 0006.
        if legacy and table == "products" and "active" in actual["columns"]:
            active = actual["columns"].pop("active")
            if (active["type"] != "BOOLEAN" or active["computed"] or active["identity"]
                or active["default"] not in (None, "true", "false")):
                errors.append("products.active no es el booleano legado reconocido")
        if set(actual["columns"]) != set(contract["columns"]):
            errors.append(f"{table}: columnas faltantes={sorted(set(contract['columns'])-set(actual['columns']))}, desconocidas={sorted(set(actual['columns'])-set(contract['columns']))}")
        for name in actual["columns"].keys() & contract["columns"].keys():
            if actual["columns"][name] not in contract["columns"][name]:
                errors.append(f"{table}.{name}: tipo/nulabilidad/default no reconocido: {actual['columns'][name]}")
        for field in ("constraints", "indexes", "special"):
            if actual[field] not in contract[field]:
                errors.append(f"{table}: {field} incompatible: {actual[field]}")
    return errors


def assert_schema(connection, revision, *, legacy=False):
    errors = schema_errors(connection, revision, legacy=legacy)
    if errors:
        raise SchemaError("Esquema no reconocido para " + revision + ":\n- " + "\n- ".join(errors) + "\n" + HELP)


def current_revision(connection):
    if not inspect(connection).has_table("alembic_version", schema="public"):
        return None
    columns = inspect(connection).get_columns("alembic_version", schema="public")
    if (len(columns) != 1 or columns[0]["name"] != "version_num"
        or str(columns[0]["type"]) != "VARCHAR(32)" or columns[0]["nullable"]
        or inspect(connection).get_pk_constraint("alembic_version", schema="public")["constrained_columns"] != ["version_num"]):
        raise SchemaError("Tabla alembic_version no reconocida")
    rows = list(connection.scalars(text("SELECT version_num FROM public.alembic_version")))
    if len(rows) != 1 or rows[0] not in STAGES:
        raise SchemaError(f"Revisión Alembic desconocida o ambigua: {rows}. " + HELP)
    return rows[0]


def recognize(connection):
    require_postgres(connection)
    revision = current_revision(connection)
    if revision:
        assert_schema(connection, revision, legacy=revision != HEAD)
        return revision
    names = table_names(connection)
    if not names:
        return None
    # Conservar la adopción del ORM de la entrega anterior, además del actual.
    for orm_revision in (HEAD, "0012_growth_indexes", "0011_tenant_relations", "0010_closure_history", "0009_order_history", "0008_order_idempotency", "0007_revisions"):
        if names == STAGES[orm_revision] and not schema_errors(connection, orm_revision):
            return orm_revision
    candidates = [r for r in UNVERSIONED_STAGES if STAGES[r] == names]
    if "products" in names:
        has_org = any(c["name"] == "organization_id" for c in inspect(connection).get_columns("products", schema="public"))
        candidates = [r for r in candidates if (r != "0001_legacy") == has_org]
    if len(candidates) != 1:
        raise SchemaError(f"Esquema sin versión no reconocible: tablas={sorted(names)}. " + HELP)
    assert_schema(connection, candidates[0], legacy=True)
    return candidates[0]


def check_database(engine):
    """No DDL/DML: startup rejects even correctly stamped but drifted databases."""
    with engine.connect() as connection:
        require_postgres(connection)
        revision = current_revision(connection)
        if revision != HEAD:
            raise SchemaError(f"Esquema incompatible: revisión={revision or 'sin versión'}, requerida={HEAD}. " + HELP)
        assert_schema(connection, HEAD)
