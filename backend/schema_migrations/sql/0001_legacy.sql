-- Frozen Alembic asset; transaction owned by scripts.migrate_database. See docs/MIGRACIONES.md.
CREATE TABLE products (
id SERIAL PRIMARY KEY, barcode VARCHAR(50) NOT NULL, name VARCHAR(255) NOT NULL,
price NUMERIC(12,2) NOT NULL, weight NUMERIC(10,2), weight_unit VARCHAR(2),
last_updated TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX ix_products_id ON products(id);
CREATE UNIQUE INDEX ix_products_barcode ON products(barcode);
CREATE INDEX ix_products_name ON products(name);
ALTER TABLE products
    ADD COLUMN IF NOT EXISTS label_version INTEGER NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS printed_label_version INTEGER,
    ADD COLUMN IF NOT EXISTS printed_at TIMESTAMP WITH TIME ZONE;

CREATE TABLE IF NOT EXISTS print_batches (
    id VARCHAR(36) PRIMARY KEY,
    status VARCHAR(20) NOT NULL,
    generated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    confirmed_at TIMESTAMP WITH TIME ZONE
);

CREATE TABLE IF NOT EXISTS print_batch_items (
    batch_id VARCHAR(36) NOT NULL REFERENCES print_batches(id) ON DELETE CASCADE,
    product_id INTEGER NOT NULL,
    label_version INTEGER NOT NULL,
    PRIMARY KEY (batch_id, product_id)
);

ALTER TABLE products
    ADD COLUMN IF NOT EXISTS revision INTEGER NOT NULL DEFAULT 1;

ALTER TABLE print_batch_items
    ADD COLUMN IF NOT EXISTS position INTEGER,
    ADD COLUMN IF NOT EXISTS snapshot_barcode VARCHAR(50),
    ADD COLUMN IF NOT EXISTS snapshot_name VARCHAR(255),
    ADD COLUMN IF NOT EXISTS snapshot_price NUMERIC(12, 2),
    ADD COLUMN IF NOT EXISTS snapshot_weight NUMERIC(10, 2),
    ADD COLUMN IF NOT EXISTS snapshot_weight_unit VARCHAR(2);

CREATE TABLE IF NOT EXISTS product_price_changes (
    id SERIAL PRIMARY KEY,
    product_id INTEGER NOT NULL,
    barcode VARCHAR(50) NOT NULL,
    old_price NUMERIC(12, 2),
    new_price NUMERIC(12, 2) NOT NULL,
    source VARCHAR(30) NOT NULL,
    changed_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_product_price_changes_product_id
    ON product_price_changes (product_id);

CREATE TABLE IF NOT EXISTS missing_products (
    id SERIAL PRIMARY KEY,
    product_id INTEGER,
    name VARCHAR(255) NOT NULL,
    quantity VARCHAR(120),
    notes VARCHAR(500),
    status VARCHAR(20) NOT NULL DEFAULT 'pending',
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    resolved_at TIMESTAMP WITH TIME ZONE
);

CREATE INDEX IF NOT EXISTS ix_missing_products_product_id
    ON missing_products (product_id);
CREATE INDEX IF NOT EXISTS ix_missing_products_name
    ON missing_products (name);
CREATE INDEX IF NOT EXISTS ix_missing_products_status
    ON missing_products (status);

CREATE UNIQUE INDEX IF NOT EXISTS uq_missing_products_pending_product
    ON missing_products (product_id)
    WHERE status = 'pending' AND product_id IS NOT NULL;
