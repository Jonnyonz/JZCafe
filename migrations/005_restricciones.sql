-- Restricciones alimentarias por item: cocina las ve resaltadas y salen en la comanda impresa.
-- El detalle (a que es la alergia) va en notes.
ALTER TABLE order_items
    ADD COLUMN diet TEXT[] NOT NULL DEFAULT '{}'
    CHECK (diet <@ ARRAY['sin_tacc', 'sin_azucar', 'alergia']::text[]);
