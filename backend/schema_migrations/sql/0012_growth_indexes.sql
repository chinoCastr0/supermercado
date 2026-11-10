-- Índices para listados paginados y agregaciones SQL (docs/RENDIMIENTO.md).
-- Sólo agrega índices: no modifica filas ni restricciones. CREATE INDEX toma
-- un bloqueo SHARE (bloquea escrituras, no lecturas) mientras se construye;
-- el runner ya exige detener escritores y ejecuta todo en una transacción.

-- Inventario: ORDER BY <criterio>, id con LIMIT/OFFSET dentro de la organización.
-- last_updated DESC, id DESC usa el mismo índice recorrido hacia atrás.
CREATE INDEX ix_products_org_updated ON products (organization_id, last_updated, id);
CREATE INDEX ix_products_org_name ON products (organization_id, name, id);
CREATE INDEX ix_products_org_price ON products (organization_id, price, id);
-- Carteles pendientes: el predicado es idéntico a product_queries.PENDING_LABEL
-- para que PostgreSQL pueda usar el índice parcial en conteos y páginas.
CREATE INDEX ix_products_org_pending_updated ON products (organization_id, last_updated, id)
    WHERE printed_at IS NULL OR printed_label_version IS NULL OR printed_label_version <> label_version;

-- Pedidos pendientes vencidos (se proyectan a hoy) y panel de llegadas.
CREATE INDEX ix_orders_org_pending_expected ON orders (organization_id, expected_date)
    WHERE delivered IS FALSE AND cancelled_at IS NULL;
-- Anulados paginados por fecha de anulación.
CREATE INDEX ix_orders_org_cancelled ON orders (organization_id, cancelled_at, id)
    WHERE cancelled_at IS NOT NULL;

-- Ventas del día: total/conteo y página ordenada por created_at, id.
CREATE INDEX ix_sales_org_date_created ON sales (organization_id, date, created_at, id);
