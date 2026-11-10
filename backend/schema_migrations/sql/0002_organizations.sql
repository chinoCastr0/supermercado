-- Frozen Alembic asset; transaction owned by scripts.migrate_database. See docs/MIGRACIONES.md.

DO $$
BEGIN
    IF (EXISTS (SELECT 1 FROM products) OR EXISTS (SELECT 1 FROM product_price_changes)
        OR EXISTS (SELECT 1 FROM print_batches) OR EXISTS (SELECT 1 FROM missing_products))
       AND coalesce(current_setting('app.bootstrap_organization_id', true), '')
            !~ '^org_[A-Za-z0-9]+$' THEN
        RAISE EXCEPTION 'Definir app.bootstrap_organization_id con un ID org_... de Clerk';
    END IF;
END $$;

ALTER TABLE products ADD COLUMN IF NOT EXISTS organization_id VARCHAR(64);
ALTER TABLE product_price_changes ADD COLUMN IF NOT EXISTS organization_id VARCHAR(64);
ALTER TABLE product_price_changes ADD COLUMN IF NOT EXISTS changed_by VARCHAR(64);
ALTER TABLE print_batches ADD COLUMN IF NOT EXISTS organization_id VARCHAR(64);
ALTER TABLE missing_products ADD COLUMN IF NOT EXISTS organization_id VARCHAR(64);

UPDATE products
    SET organization_id = current_setting('app.bootstrap_organization_id')
    WHERE organization_id IS NULL;
UPDATE product_price_changes
    SET organization_id = current_setting('app.bootstrap_organization_id')
    WHERE organization_id IS NULL;
UPDATE print_batches
    SET organization_id = current_setting('app.bootstrap_organization_id')
    WHERE organization_id IS NULL;
UPDATE missing_products
    SET organization_id = current_setting('app.bootstrap_organization_id')
    WHERE organization_id IS NULL;

ALTER TABLE products ALTER COLUMN organization_id SET NOT NULL;
ALTER TABLE product_price_changes ALTER COLUMN organization_id SET NOT NULL;
ALTER TABLE print_batches ALTER COLUMN organization_id SET NOT NULL;
ALTER TABLE missing_products ALTER COLUMN organization_id SET NOT NULL;

CREATE INDEX IF NOT EXISTS ix_products_organization_id
    ON products (organization_id);
CREATE INDEX IF NOT EXISTS ix_product_price_changes_organization_id
    ON product_price_changes (organization_id);
CREATE INDEX IF NOT EXISTS ix_print_batches_organization_id
    ON print_batches (organization_id);
CREATE INDEX IF NOT EXISTS ix_missing_products_organization_id
    ON missing_products (organization_id);

ALTER TABLE products DROP CONSTRAINT IF EXISTS products_barcode_key;
DROP INDEX IF EXISTS ix_products_barcode;
CREATE UNIQUE INDEX IF NOT EXISTS uq_products_organization_barcode
    ON products (organization_id, barcode);

DROP INDEX IF EXISTS uq_missing_products_pending_product;
CREATE UNIQUE INDEX IF NOT EXISTS uq_missing_products_org_pending_product
    ON missing_products (organization_id, product_id)
    WHERE status = 'pending' AND product_id IS NOT NULL;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM pg_index i
        JOIN pg_class t ON t.oid = i.indrelid
        JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = i.indkey[0]
        WHERE t.relname = 'products'
          AND i.indisunique
          AND i.indnatts = 1
          AND a.attname = 'barcode'
    ) THEN
        RAISE EXCEPTION 'Queda un índice único global sobre products.barcode';
    END IF;
END $$;
