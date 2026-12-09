-- Reservas (segunda etapa): solo el modelo. Ninguna ruta lo usa todavia.
-- Flujo previsto: se crea 'pendiente' con vencimiento; el cliente confirma por WhatsApp
-- (el bot consume la API, no toca la base); puede cancelar con su token; se le manda un
-- recordatorio; si no viene queda 'no_show'.

CREATE TABLE reservations (
    id BIGSERIAL PRIMARY KEY,
    customer_name TEXT NOT NULL CHECK (length(customer_name) BETWEEN 1 AND 120),
    -- Numero de WhatsApp en formato internacional, solo digitos.
    phone TEXT NOT NULL CHECK (phone ~ '^\+?[0-9]{8,15}$'),
    party_size INTEGER NOT NULL CHECK (party_size BETWEEN 1 AND 50),
    reserved_for TIMESTAMPTZ NOT NULL,
    -- La mesa se puede asignar despues.
    table_id BIGINT REFERENCES tables (id),
    status TEXT NOT NULL DEFAULT 'pendiente' CHECK (status IN (
        'pendiente', 'confirmada', 'cancelada', 'cumplida', 'no_show', 'vencida'
    )),
    -- Una reserva pendiente que nadie confirma se libera sola en este momento.
    hold_expires_at TIMESTAMPTZ NOT NULL,
    -- Igual que el QR de las mesas: el token viaja en el enlace y aca queda solo su hash.
    cancel_token_hash TEXT NOT NULL UNIQUE,
    reminder_sent_at TIMESTAMPTZ,
    notes TEXT NOT NULL DEFAULT '' CHECK (length(notes) <= 300),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Agenda del dia: solo las reservas que todavia ocupan lugar.
CREATE INDEX reservations_agenda_idx ON reservations (reserved_for) WHERE status IN ('pendiente', 'confirmada');
