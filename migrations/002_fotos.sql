-- Foto de cada producto: solo el nombre del archivo (aleatorio, lo genera el servidor).
ALTER TABLE products
    ADD COLUMN photo TEXT CHECK (photo ~ '^[0-9a-f]{32}\.(jpg|png|webp)$');
