-- Frozen Alembic asset; transaction owned by scripts.migrate_database. See docs/MIGRACIONES.md.
-- Revisiones persistentes para control de concurrencia optimista (docs/PEDIDOS.md, docs/caja.md).
-- Las filas existentes empiezan en 1; no se modifica ningún otro dato.
ALTER TABLE orders ADD COLUMN revision INTEGER NOT NULL DEFAULT 1;
ALTER TABLE cash_closures ADD COLUMN revision INTEGER NOT NULL DEFAULT 1;
