-- API para integraciones (/api/v1): claves Bearer. De la clave solo se guarda el hash; se muestra una vez al crearla.
-- Alcances: 'lectura' (solo consultas) y 'pedidos' (ademas crea pedidos).

CREATE TABLE api_keys (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 60),
    key_hash TEXT NOT NULL UNIQUE,
    -- Primeros caracteres de la clave, para reconocerla en la lista.
    hint TEXT NOT NULL,
    scope TEXT NOT NULL CHECK (scope IN ('lectura', 'pedidos')),
    created_by BIGINT REFERENCES users (id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ
);

-- Los pedidos que entran por la API quedan identificados.
ALTER TABLE orders DROP CONSTRAINT orders_source_check;
ALTER TABLE orders ADD CONSTRAINT orders_source_check CHECK (source IN ('qr', 'camarero', 'api'));
