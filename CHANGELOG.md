# Cambios

## 0.1.0 — 2026-12-09

Primera versión completa: núcleo de backend más la interfaz web.

- **Interfaz web** en HTML y JavaScript sobre `suite.css`, sin nada inline (la política de contenido lo prohíbe):
  inicio y login, camarero, cocina, administración, ticket y la página del cliente.
- **Cliente por QR** (`/m/<token>`): menú con fotos y precios, cantidad y aclaración por producto, envío del
  pedido y estado de cada item. Reintentar un envío no duplica el pedido.
- **Camarero**: mesas, toma del pedido, envío a cocina, anulación, entrega y cierre con medio de pago. Tocar una
  mesa libre ya no abre la cuenta: se abre al mandar el primer pedido.
- **Camarero sin conexión**: el pedido se guarda primero en el equipo y se manda solo, en orden, cuando vuelve
  la red (`POST /api/staff/tables/{id}/orders`, que no duplica por `client_item_id`). Un service worker deja
  abrir la pantalla sin red. Anular, entregar y cerrar necesitan conexión.
- **Cocina**: comandas pendientes por mesa. Opcionalmente cada comanda sale también por una impresora térmica
  de red (`KITCHEN_PRINTER=host:puerto`, ESC/POS); si la impresora falla, el pedido no se pierde.
- **Administración**: menú (categorías, productos, receta, foto), stock (insumos, lotes, mermas), mesas con QR
  imprimible, usuarios (alta, desactivar, cambio de clave) y reportes.
- **Fotos de productos**: JPG, PNG o WebP de hasta 2 MB. El tipo se decide por los primeros bytes del archivo y
  el nombre lo pone el servidor (`PHOTOS_DIR`).
- **Ticket** imprimible al cerrar la cuenta. No es factura: la facturación electrónica va en una segunda etapa.
- **Reservas**: queda creado solo el modelo (tabla `reservations`); todavía no hay rutas ni pantalla.
- `tzdata` y `segno` (QR en SVG) pasan a ser dependencias.
