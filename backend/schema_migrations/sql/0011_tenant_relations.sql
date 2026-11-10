-- Constraints validate existing rows. Any orphan/cross-tenant relation aborts
-- the entire migration, without silently assigning, deleting or repairing data.
ALTER TABLE sales ADD CONSTRAINT uq_sales_org_id UNIQUE (organization_id, id);
-- Recognition compares semantics, not constraint names (ORM/custom naming).
DO $$
DECLARE old_name text;
BEGIN
    SELECT conname INTO STRICT old_name FROM pg_constraint
    WHERE conrelid = 'sale_items'::regclass AND confrelid = 'sales'::regclass
      AND contype = 'f';
    EXECUTE 'ALTER TABLE sale_items DROP CONSTRAINT ' || quote_ident(old_name);
END $$;
ALTER TABLE sale_items ADD CONSTRAINT fk_sale_items_org_sale
    FOREIGN KEY (organization_id, sale_id) REFERENCES sales (organization_id, id);
ALTER TABLE orders ADD CONSTRAINT uq_orders_org_id UNIQUE (organization_id, id);
ALTER TABLE order_events ADD CONSTRAINT fk_order_events_org_order
    FOREIGN KEY (organization_id, order_id) REFERENCES orders (organization_id, id);
ALTER TABLE order_payments ADD CONSTRAINT fk_order_payments_org_order
    FOREIGN KEY (organization_id, order_id) REFERENCES orders (organization_id, id);
ALTER TABLE cash_closure_events ADD CONSTRAINT fk_closure_events_org_date
    FOREIGN KEY (organization_id, date) REFERENCES cash_closures (organization_id, date);
