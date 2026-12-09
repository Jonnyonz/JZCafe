-- Opciones del local editables desde Administracion (los valores por defecto viven en app/options.py).
CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value JSONB NOT NULL
);

-- Mesas: asientos, y union de mesas (la mesa unida apunta a la principal y comparte su cuenta).
ALTER TABLE tables ADD COLUMN seats INTEGER NOT NULL DEFAULT 4 CHECK (seats BETWEEN 1 AND 99);
ALTER TABLE tables ADD COLUMN merged_into BIGINT REFERENCES tables (id) CHECK (merged_into <> id);

-- Restricciones alimentarias y medios de pago pasan a ser listas configurables: se guarda el nombre
-- tal como esta en las opciones, y la validacion la hace la aplicacion.
ALTER TABLE order_items DROP CONSTRAINT order_items_diet_check;
UPDATE order_items
SET diet = array_replace(array_replace(array_replace(diet, 'sin_tacc', 'Sin TACC'), 'sin_azucar', 'Sin azúcar'), 'alergia', 'Alergia')
WHERE diet <> '{}';
ALTER TABLE order_items ADD CONSTRAINT order_items_diet_check CHECK (cardinality(diet) <= 12);

ALTER TABLE orders DROP CONSTRAINT orders_payment_method_check;
UPDATE orders SET payment_method = CASE payment_method
    WHEN 'efectivo' THEN 'Efectivo' WHEN 'tarjeta' THEN 'Tarjeta'
    WHEN 'mercadopago' THEN 'Mercado Pago' WHEN 'transferencia' THEN 'Transferencia'
    ELSE payment_method END
WHERE payment_method IS NOT NULL;
ALTER TABLE orders ADD CONSTRAINT orders_payment_method_check CHECK (length(payment_method) BETWEEN 1 AND 30);

-- La cantidad maxima por item tambien es una opcion; la base solo pone un techo.
ALTER TABLE order_items DROP CONSTRAINT order_items_quantity_check;
ALTER TABLE order_items ADD CONSTRAINT order_items_quantity_check CHECK (quantity BETWEEN 1 AND 99);

-- Claves de API que ademas manejan reservas (por ejemplo, un asistente de WhatsApp).
ALTER TABLE api_keys DROP CONSTRAINT api_keys_scope_check;
ALTER TABLE api_keys ADD CONSTRAINT api_keys_scope_check CHECK (scope IN ('lectura', 'pedidos', 'reservas'));
