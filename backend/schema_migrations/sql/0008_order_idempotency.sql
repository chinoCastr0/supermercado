-- Claves nuevas solamente: no inventar identidades para pedidos históricos.
-- Sin FK: una eliminación no habilita recrear el pedido por un reintento tardío.
CREATE TABLE order_creations (
    organization_id VARCHAR(64) NOT NULL,
    client_id VARCHAR(36) NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    order_id INTEGER NOT NULL,
    PRIMARY KEY (organization_id, client_id)
);
