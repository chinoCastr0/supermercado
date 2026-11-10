-- Frozen Alembic asset; transaction owned by scripts.migrate_database. See docs/MIGRACIONES.md.
CREATE TABLE IF NOT EXISTS orders (
    id SERIAL PRIMARY KEY,
    organization_id VARCHAR(64) NOT NULL,
    supplier VARCHAR(255) NOT NULL,
    supplier_key VARCHAR(512) NOT NULL,
    total NUMERIC(12,2) NOT NULL,
    order_date DATE NOT NULL,
    original_expected_date DATE NOT NULL,
    expected_date DATE NOT NULL,
    delivered BOOLEAN NOT NULL DEFAULT FALSE,
    arrived_date DATE,
    payment_status VARCHAR(8) NOT NULL DEFAULT 'debt',
    payment_method VARCHAR(8) NOT NULL DEFAULT 'cash',
    cash_amount NUMERIC(12,2) NOT NULL,
    mp_amount NUMERIC(12,2) NOT NULL,
    billing VARCHAR(8) NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    reschedule_count INTEGER NOT NULL DEFAULT 0,
    missed_closures JSON NOT NULL DEFAULT '[]',
    CONSTRAINT ck_orders_amounts CHECK (total > 0 AND cash_amount >= 0 AND mp_amount >= 0 AND round(cash_amount + mp_amount, 2) = total),
    CONSTRAINT ck_orders_states CHECK (payment_status IN ('paid', 'debt') AND payment_method IN ('cash', 'mp', 'mixed') AND billing IN ('white', 'black')),
    CONSTRAINT ck_orders_dates CHECK (expected_date >= order_date AND original_expected_date >= order_date AND reschedule_count >= 0)
);
CREATE INDEX IF NOT EXISTS ix_orders_org_expected ON orders (organization_id, expected_date);
CREATE INDEX IF NOT EXISTS ix_orders_org_order_date ON orders (organization_id, order_date);
