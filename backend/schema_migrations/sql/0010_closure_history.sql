CREATE TABLE cash_closure_events (
    id SERIAL PRIMARY KEY,
    organization_id VARCHAR(64) NOT NULL,
    date DATE NOT NULL,
    revision INTEGER NOT NULL,
    kind VARCHAR(16) NOT NULL,
    actor_id VARCHAR(255),
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    snapshot JSON NOT NULL,
    CONSTRAINT uq_closure_event_revision UNIQUE (organization_id, date, revision)
);
-- Observed state only: migration time is not the historical confirmation time.
INSERT INTO cash_closure_events(organization_id, date, revision, kind, actor_id, snapshot)
SELECT organization_id, date, revision, 'legacy', NULL,
    json_build_object('date', date, 'revision', revision, 'status', status,
        'amounts', amounts, 'confirmed_at', confirmed_at,
        'total', to_char(total, 'FM9999999990.00'),
        'sales_total', to_char(sales_total, 'FM9999999990.00'),
        'difference', to_char(total - sales_total, 'FM9999999990.00'))
FROM cash_closures;
