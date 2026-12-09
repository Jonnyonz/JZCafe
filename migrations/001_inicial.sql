-- JZCafe · esquema inicial.
-- Montos en centavos (INTEGER). Cantidades de insumos con 3 decimales (g, ml).
-- Las sesiones usan la tabla de jztech-core (mismo DDL que sessions.CREATE_TABLE_SQL).

CREATE TABLE IF NOT EXISTS jztech_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS jztech_sessions_user_id_idx ON jztech_sessions (user_id);

CREATE TABLE users (
    id BIGSERIAL PRIMARY KEY,
    username TEXT NOT NULL UNIQUE CHECK (length(username) BETWEEN 3 AND 40),
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'camarero', 'cocina')),
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE categories (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE CHECK (length(name) BETWEEN 1 AND 60),
    position INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE products (
    id BIGSERIAL PRIMARY KEY,
    category_id BIGINT NOT NULL REFERENCES categories (id),
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    description TEXT NOT NULL DEFAULT '' CHECK (length(description) <= 500),
    price_cents INTEGER NOT NULL CHECK (price_cents >= 0),
    active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE ingredients (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE CHECK (length(name) BETWEEN 1 AND 120),
    unit TEXT NOT NULL CHECK (unit IN ('g', 'ml', 'unidad'))
);

CREATE TABLE recipe_items (
    product_id BIGINT NOT NULL REFERENCES products (id) ON DELETE CASCADE,
    ingredient_id BIGINT NOT NULL REFERENCES ingredients (id),
    quantity NUMERIC(12, 3) NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (product_id, ingredient_id)
);

CREATE TABLE stock_lots (
    id BIGSERIAL PRIMARY KEY,
    ingredient_id BIGINT NOT NULL REFERENCES ingredients (id),
    quantity NUMERIC(12, 3) NOT NULL CHECK (quantity >= 0),
    expires_on DATE,
    received_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Orden FEFO: primero el que vence antes; los lotes sin vencimiento al final.
CREATE INDEX stock_lots_fefo_idx ON stock_lots (ingredient_id, expires_on NULLS LAST, received_at, id);

CREATE TABLE stock_movements (
    id BIGSERIAL PRIMARY KEY,
    ingredient_id BIGINT NOT NULL REFERENCES ingredients (id),
    lot_id BIGINT REFERENCES stock_lots (id),
    delta NUMERIC(12, 3) NOT NULL CHECK (delta <> 0),
    reason TEXT NOT NULL CHECK (reason IN (
        'ingreso', 'venta', 'sin_stock_registrado', 'anulacion_venta', 'merma'
    )),
    order_item_id BIGINT,
    user_id BIGINT REFERENCES users (id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE tables (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE CHECK (length(name) BETWEEN 1 AND 40),
    -- Solo el hash del token del QR; el token en claro se muestra una vez al crear o rotar.
    token_hash TEXT NOT NULL UNIQUE,
    active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE orders (
    id BIGSERIAL PRIMARY KEY,
    table_id BIGINT NOT NULL REFERENCES tables (id),
    status TEXT NOT NULL CHECK (status IN ('abierta', 'cerrada')),
    source TEXT NOT NULL CHECK (source IN ('qr', 'camarero')),
    opened_by BIGINT REFERENCES users (id),
    opened_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    closed_at TIMESTAMPTZ,
    payment_method TEXT CHECK (payment_method IN ('efectivo', 'tarjeta', 'mercadopago', 'transferencia')),
    total_cents INTEGER CHECK (total_cents >= 0),
    CHECK ((status = 'cerrada') = (closed_at IS NOT NULL))
);
-- Una sola cuenta abierta por mesa.
CREATE UNIQUE INDEX orders_one_open_per_table ON orders (table_id) WHERE status = 'abierta';

CREATE TABLE order_items (
    id BIGSERIAL PRIMARY KEY,
    -- UUID generado en el dispositivo: si un pedido se reenvia, no se duplica.
    client_item_id UUID UNIQUE,
    order_id BIGINT NOT NULL REFERENCES orders (id),
    product_id BIGINT NOT NULL REFERENCES products (id),
    quantity INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 20),
    -- Precio congelado al momento del pedido.
    unit_price_cents INTEGER NOT NULL CHECK (unit_price_cents >= 0),
    notes TEXT NOT NULL DEFAULT '' CHECK (length(notes) <= 200),
    status TEXT NOT NULL CHECK (status IN ('borrador', 'pendiente', 'lista', 'entregada', 'anulada')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    sent_at TIMESTAMPTZ,
    ready_at TIMESTAMPTZ,
    CHECK ((status = 'borrador') = (sent_at IS NULL))
);
CREATE INDEX order_items_order_idx ON order_items (order_id);
CREATE INDEX order_items_kitchen_idx ON order_items (status, sent_at);

ALTER TABLE stock_movements
    ADD CONSTRAINT stock_movements_order_item_fk FOREIGN KEY (order_item_id) REFERENCES order_items (id);
CREATE INDEX stock_movements_order_item_idx ON stock_movements (order_item_id);
