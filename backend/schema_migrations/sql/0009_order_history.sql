-- Frozen transition: the migration timestamp is NOT the historical creation/payment time.
ALTER TABLE orders ADD COLUMN cancelled_at TIMESTAMPTZ;
CREATE TABLE order_payments (
    id SERIAL PRIMARY KEY,
    organization_id VARCHAR(64) NOT NULL,
    order_id INTEGER NOT NULL,
    actor_id VARCHAR(255) NOT NULL,
    paid_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    total NUMERIC(12,2) NOT NULL,
    cash_amount NUMERIC(12,2) NOT NULL,
    mp_amount NUMERIC(12,2) NOT NULL,
    payment_method VARCHAR(8) NOT NULL,
    CONSTRAINT uq_order_payment UNIQUE (organization_id, order_id),
    CONSTRAINT ck_order_payment_amounts CHECK (total > 0 AND cash_amount >= 0 AND mp_amount >= 0 AND round(cash_amount + mp_amount, 2) = total),
    CONSTRAINT ck_order_payment_method CHECK (payment_method IN ('cash', 'mp', 'mixed'))
);
CREATE TABLE order_events (
    id SERIAL PRIMARY KEY,
    organization_id VARCHAR(64) NOT NULL,
    order_id INTEGER NOT NULL,
    sequence INTEGER NOT NULL,
    kind VARCHAR(32) NOT NULL,
    changes JSON NOT NULL,
    actor_id VARCHAR(255),
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    before JSON,
    after JSON NOT NULL,
    CONSTRAINT uq_order_event_sequence UNIQUE (organization_id, order_id, sequence)
);
INSERT INTO order_events(organization_id, order_id, sequence, kind, changes, actor_id, before, after)
SELECT organization_id, id, 1, 'legacy', '["legacy"]'::json, NULL, NULL,
    (to_jsonb(o) || jsonb_build_object(
        'total', to_char(total, 'FM9999999990.00'),
        'cash_amount', to_char(cash_amount, 'FM9999999990.00'),
        'mp_amount', to_char(mp_amount, 'FM9999999990.00')) )::json
FROM orders o;
