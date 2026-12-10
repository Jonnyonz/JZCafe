-- Facturacion con JZBill: la factura de cada cuenta cerrada. El comprobante vive en JZBill;
-- aca queda su id (para pedir el PDF), el numero completo y el CAE para mostrarlos en el ticket.
ALTER TABLE orders
    ADD COLUMN invoice_id UUID,
    ADD COLUMN invoice_number TEXT CHECK (length(invoice_number) <= 120),
    ADD COLUMN invoice_cae TEXT CHECK (length(invoice_cae) <= 20);
