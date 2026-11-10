"""Deprecated compatibility function: no independent SQL migration remains."""
from scripts.migrate_database import upgrade_database


def remove_product_activity(engine):
    return upgrade_database(engine)


if __name__ == "__main__":
    raise SystemExit("Comando retirado: usar python -m scripts.migrate_database upgrade; ver docs/MIGRACIONES.md")
