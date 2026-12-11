# Cambios

## 0.11.1 — 2026-12-11

El diseño nuevo en todo el sistema (solo interfaz; sin migración ni cambios de API).

- **Inicio, Administración (todas las pestañas), Reservas y Ticket** usan los mismos colores, tipografías,
  botones y tarjetas que las pantallas del camarero y el cliente. Conservan la barra lateral.
- En estas pantallas el botón **Tema oscuro** sigue funcionando, ahora con los tonos cálidos de la cocina.
- La **reserva pública** lleva la misma cabecera que el menú del cliente y queda siempre en claro.
- Los importes dejan la letra monoespaciada.

No cambia el módulo de Facturación (`/facturacion/`), que es la interfaz de JZBill.

## 0.11.0 — 2026-12-10

Rediseño visual de las pantallas del cliente, el camarero y la cocina (fase 1: solo interfaz). No cambia rutas,
API ni base de datos; no trae migración. Administración, Reservas e Inicio siguen con el marco de la Suite.

- **Colores y componentes propios** para estas pantallas: fondo cálido, un solo verde de marca y los mismos
  colores de estado en todos lados (en cocina = ámbar, listo = verde, demorado = rojo), siempre con el estado
  escrito además de pintado. Botones de 48 px o más. El cliente y el camarero quedan siempre en claro y la
  cocina siempre en oscuro, sin depender del tema de la Suite.
- **Cliente (QR)**: categorías arriba en píldoras, productos con foto grande y un **+** para sumar de un toque.
  Tocar el producto abre su detalle (restricciones, aclaración y cantidad). **Ver mi pedido** muestra lo elegido
  antes de enviarlo, con la restricción para todo el pedido. Arriba, un aviso dice cuántos productos están en
  preparación o listos. El botón Atrás del teléfono vuelve entre estas vistas.
- **Camarero**: barra de íconos en lugar de la barra lateral, grilla de mesas con su estado (libre, en cocina,
  listo para servir, reservada) y el total, y la cuenta de la mesa elegida en un panel al costado. **Entregado**
  marca de una vez todos los platos listos; **N platos listos** filtra las mesas que tienen algo para llevar.
  Anular, quitar, unir mesas y pasar la cuenta siguen estando: al tocar el renglón o en **Más**. En el teléfono la
  cuenta ocupa toda la pantalla y la barra de íconos va abajo.
- **Cocina**: comandas con cabecera de color según la espera (los minutos de Configuración), letra grande, reloj
  y punto de "En vivo". **Listo** marca toda la comanda; tocar un plato lo marca solo a él.
- Los importes de estas pantallas se muestran sin decimales cuando son redondos (`$ 9.800`).
- La página pública de reservas toma los colores nuevos.
- **Tipografías propias** (Inter y Bricolage Grotesque), alojadas en el servidor: no se piden a Google y andan
  sin conexión.

Pendiente (necesita cambios de servidor, fase 2): opciones de producto con precio (tamaño, leche, extras),
llamado al mozo, estaciones de cocina y barra, zonas de mesas, estado "pide la cuenta", caja, y mostrar hace
cuánto se abrió la cuenta y quién cargó cada comanda.

## 0.10.0 — 2026-12-10

Facturación electrónica (ARCA) con JZBill como módulo. Es opcional: sin activarla, todo sigue igual.
Trae la migración 007.

- **Factura al cerrar la cuenta**: con la facturación conectada, cerrar una cuenta emite la factura y el ticket
  muestra el número y el CAE, con **Ver factura** (el PDF). Hoy factura a consumidor final.
- **Si la facturación no responde** (JZBill o ARCA caídos), la cuenta se cierra igual: el ticket dice "Factura
  pendiente" y trae el botón **Facturar** para reintentar. Reintentar nunca emite dos facturas de la misma cuenta.
- **JZBill adentro de JZCafe**: es un contenedor más de la instalación, sin puerto ni dirección propia. Se activa
  una vez con `sudo JZC_FACTURACION=1 ./install.sh`; desde ahí, cada `./install.sh` actualiza también JZBill y
  respalda su base (`backups/jzbill-*.sql.gz`). Usa otra base en el mismo PostgreSQL.
- **Pantallas de facturación en `/facturacion/`** (menú Facturación, solo administrador): razón social,
  certificado de ARCA, puntos de venta y comprobantes. JZBill pide su propio usuario. Para conectar: crear en
  Integraciones una clave de API para JZCafe y cargarla en `BILL_API_KEY` del `.env`.
- Variables nuevas: `BILL_URL` y `BILL_API_KEY`. Respaldar aparte `bill/clave-secretos`: cifra los certificados.
- Pendiente: la venta facturada no genera movimiento en la caja de JZBill, la factura sale en hoja A4 (no en
  ticket de 80 mm) y la instalación nativa todavía no suma JZBill.

## 0.9.0 — 2026-12-10

Refinamientos de reservas, mesas y reportes. No trae migración.

- **Cupo por horario en la reserva pública**: la página deja de ofrecer un horario cuando las reservas vigentes
  dentro del turno, más las personas que se piden, superan el cupo. El cupo son los asientos de las mesas activas
  o, si se carga, el número de "Personas a la vez" de Configuración. Los horarios se recalculan al cambiar la
  cantidad de personas. Las reservas que carga el personal o entran por la API no tienen este límite.
- **Reservas sin confirmar a la vista**: número al lado de Reservas en el menú, indicador en Inicio y, en la
  agenda, un aviso con las pendientes de otros días (un toque lleva a ese día).
- **Pasar la cuenta a otra mesa**: desde la cuenta abierta se elige una mesa libre y la cuenta se muda entera.
- **Mesas y QR**: el nombre se edita en la misma fila (ya no con un cuadro del navegador) y la fila entra en un
  renglón; la etiqueta de estado aparece solo en las desactivadas.
- **Reportes**: ventas entre dos fechas (con atajos Hoy, 7 y 30 días): total, cuentas, promedio por cuenta,
  ventas por día, por medio de pago y más vendidos. Antes solo había "más vendidos" de 30 días fijos.
- **API**: `GET /api/v1/reportes/ventas` suma `por_dia`; las reservas suman `dia`.
- Reservar un horario que ya no está disponible responde 409 (antes 400).

## 0.8.0 — 2026-12-09

Reservas, segunda etapa: el cliente reserva solo, puede cancelar con su enlace, y el sistema avisa a otro
(por ejemplo n8n, para WhatsApp). No trae migración.

- **Página pública `/reservar.html`**: fecha, personas, hora, nombre y teléfono. Ofrece solo los horarios que el
  local cargó. La reserva entra **pendiente y sin mesa**: el personal la confirma (botón nuevo **Confirmar** en
  Reservas) y le asigna mesa. Si nadie la confirma dentro del plazo, vence sola. Viene **apagada**: se prende en
  Configuración después de cargar los horarios.
- **Enlace de cancelación** (`/r/<token>`): al terminar, el cliente recibe un enlace para ver el estado de su
  reserva y cancelarla. Muestra nombre, día, hora y personas; no el teléfono ni las notas. En la base queda solo
  el hash del token.
- **Configuración, Reservas**: prender la reserva pública, horarios por día (varias franjas por día), un turno
  cada tantos minutos, máximo de personas por reserva y hasta cuántos días adelante.
- **Aviso a otro sistema**: si se carga una dirección, JZCafe le manda un POST con
  `{"evento": "reserva.creada" | "reserva.confirmada" | "reserva.cancelada", "origen": "web" | "personal" | "api" | "cliente", "reserva": {...}, "cancelar": "/r/..."}`.
  El enlace de cancelación viaja solo en `reserva.creada`. Si el otro sistema no responde, la reserva queda
  guardada igual y el fallo se anota en el registro. La dirección la ve solo el administrador.
- **API**: `POST /api/v1/reservas` devuelve además `cancelar`, la ruta del enlace para el cliente.
- Límite: 10 reservas por hora por IP en la página pública.

La página pública no controla cuántas reservas entran en un mismo horario: decide el personal al confirmar.

## 0.7.0 — 2026-12-09

El sistema se adapta a cada local: configuración editable, asientos y unión de mesas, y reservas en la API.
Trae una migración (006), que se aplica sola al arrancar.

- **Administración, pestaña Configuración**: nombre del local, moneda, unidades máximas por producto y productos
  por envío, medios de pago, restricciones alimentarias (con la marca "pide detalle"), minutos de los avisos ámbar
  y rojo de cocina, duración del turno de una reserva, anticipación del aviso en Mesas, plazo para confirmar una
  reserva pendiente, días de aviso de vencimientos y escalones del descuento sugerido. Rige desde el pedido
  siguiente; lo ya cargado no cambia.
- **Zona horaria** del local con la variable `TIMEZONE` (vacía = Buenos Aires).
- **Asientos por mesa**: se cargan al crear la mesa y se editan en Mesas y QR (también el nombre). Se ven en Mesas
  y al elegir la mesa de una reserva.
- **Unir mesas**: desde la cuenta de una mesa libre se la une a otra. Comparten una sola cuenta (la de la
  principal), también para el QR de la mesa unida, y la principal suma los asientos. Se separan desde la principal.
  No hay cadenas: una mesa unida no recibe otras, y una mesa con cuenta abierta no se une.
- **Reservas en la API** (`/api/v1/reservas`), con el alcance nuevo de clave *lectura y reservas*: listar por día
  y teléfono, crear, confirmar y cancelar. La reserva creada por la API nace **pendiente** y, si nadie la confirma
  dentro del plazo de la configuración, pasa a **vencida** y libera la mesa.

**Cambios que pueden afectar a una integración:**

- Los medios de pago y las restricciones se guardan y se devuelven con el nombre de la configuración (`Efectivo`,
  `Sin TACC`) en vez de la clave (`efectivo`, `sin_tacc`). La migración convierte lo ya cargado. Al enviar, las
  claves viejas se siguen aceptando: se compara sin mayúsculas, acentos ni guiones.
- `GET /api/v1/mesas` suma `asientos` y `unida_a`.
- Una restricción desconocida responde 400 (antes 422).

Siguen fijos en el código los límites de seguridad (intentos de ingreso, llamadas por minuto, tamaño de foto) y
los tiempos de refresco de las pantallas.

## 0.6.0 — 2026-12-09

Reservas, primera etapa: la agenda la carga y la maneja el personal. No trae migración (la tabla existía desde la 0.1.0).

- **Pantalla Reservas** (camarero y administrador): agenda por día con hora, nombre, personas, teléfono, notas y mesa.
  Se da de alta, se edita, se le asigna o cambia la mesa y se marca **Llegó**, **No vino** o **Cancelar** (y se puede reabrir).
- **Una mesa no se reserva dos veces en el mismo turno**: dos reservas vigentes de la misma mesa tienen que estar a
  90 minutos o más. La reserva también puede quedar sin mesa y asignarse después.
- **Aviso en Mesas**: la mesa con una reserva dentro de las próximas 3 horas muestra la hora, el nombre y las personas.
- **Inicio**: contador de reservas de hoy con la hora de la próxima.
- Al ingresar, el camarero sigue yendo directo a Mesas.

Todavía no hay reserva hecha por el cliente, confirmación por WhatsApp ni reservas en la API: quedan para la etapa siguiente.

## 0.5.1 — 2026-12-09

- **Restricción para todo el pedido**: en el menú del QR y en la cuenta del camarero hay un bloque para marcar
  Sin TACC, Sin azúcar o Alergia (con su detalle) una sola vez; al enviar se aplica a todos los productos de ese
  envío. Marcar producto por producto sigue existiendo, para la mesa donde solo uno tiene la restricción.
- **Cartel en cocina**: cuando toda la comanda comparte una restricción, sale un cartel rojo arriba de la tarjeta
  ("Toda la comanda: Sin TACC") en vez de repetirlo en cada renglón. En la comanda impresa sale una vez arriba
  (`!! TODO: SIN TACC !!`). Lo que es de un solo producto sigue en su renglón.

## 0.5.0 — 2026-12-09

Cocina ordenada por comanda y restricciones alimentarias por producto. Trae una migración (005), que se aplica sola al arrancar.

- **Comanda por envío**: cada vez que una mesa manda un pedido es una tarjeta propia en Cocina, con la mesa, el número
  de pedido de esa mesa y la hora. Antes, todo lo de una mesa se mezclaba en una sola tarjeta.
- **La comanda sale de pantalla cuando está completa**: los productos ya marcados quedan tachados en la tarjeta hasta
  que sale el último. Se marca producto por producto o toda junta con **Comanda lista**.
- **Restricciones alimentarias por producto**: **Sin TACC**, **Sin azúcar** y **Alergia**. Las marca el cliente desde
  el QR o el camarero al tomar el pedido. Con Alergia hay que escribir a qué: sin eso el pedido no se envía.
- **Alerta en cocina**: el producto marcado lleva la restricción en rojo y en grande, y la tarjeta queda con borde rojo.
  También sale en la comanda impresa (`!! SIN TACC !!`) y en la cuenta del camarero, para saber qué plato es de quién.
- **API**: los items aceptan `diet` al crear pedidos y devuelven `dieta` en `/pedidos` y `/cocina`.

La alerta avisa; no reemplaza el cuidado de la cocina (utensilios y superficies separados para sin TACC).

## 0.4.1 — 2026-12-09

- **Corregido: el Inicio quedaba en blanco al volver desde otra pantalla** en navegadores que conservaban una copia
  vieja de los scripts (guardada cuando un proxy les ponía vencimiento). El respaldo sin conexión del camarero
  pedía los archivos sin obligar a revalidarlos, así que esa copia se usaba como buena; solo Ctrl+F5 la salteaba.
  Ahora siempre revalida con el servidor.

## 0.4.0 — 2026-12-09

Rediseño de toda la interfaz con el sistema visual de la Suite (el de JZPass y Tracker360). No cambia el servidor.

- **Marco común**: barra lateral oscura con la navegación del rol (Inicio, Mesas, Cocina y, para el administrador,
  cada sección de Administración), el usuario, el cambio de tema y el cierre de sesión. En el celular es un
  cajón que se abre desde el encabezado.
- **Tema claro y oscuro**: sigue al del equipo y se puede cambiar; queda guardado en el navegador.
- **Inicio** con los números del momento según el rol: mesas con cuenta abierta, pedidos en cocina con la espera
  del más viejo y lotes por vencer.
- **Camarero**: el menú a la izquierda y la cuenta fija a la derecha, con el total grande. En el celular, la
  cuenta arriba y botones de 44 px o más.
- **Cocina**: una tarjeta por mesa en grilla, con cuánto hace que espera (ámbar desde los 8 minutos, rojo desde 15).
- **Administración**: pestañas subrayadas y dirección propia por sección (`/admin.html#stock`); la lista a la
  izquierda y los formularios de alta a la derecha. Los formularios de edición se abren como panel lateral.
- **Cliente por QR**: encabezado oscuro con la mesa, botones de cantidad redondos y barra de envío más grande.
- Iconos solo en SVG. Sin fuentes ni scripts de terceros.

## 0.3.0 — 2026-12-09

API para integraciones, con la misma forma que la del resto de la Suite.

- **`/api/v1`** con claves `Authorization: Bearer jzc_...`, sin sesión ni CSRF. Errores como `{"detail": ...}`,
  importes en centavos, descripción en `/api/v1/openapi.json`.
- **Consultas**: `GET /menu`, `/mesas`, `/pedidos` (filtros `estado` y `mesa`, paginado con `after` y `limit`),
  `/pedidos/{id}`, `/cocina`, `/stock` y `/reportes/ventas?desde&hasta` (por medio de pago y por producto).
- **Crear pedidos**: `POST /mesas/{id}/pedidos`. Va a cocina y descuenta stock igual que un pedido del camarero;
  el precio lo pone el servidor y reenviar el mismo `client_item_id` no duplica. Las cuentas abiertas así quedan
  con origen `api`.
- **Claves** desde Administración, pestaña *API*: alcance *solo lectura* o *lectura y pedidos*. La clave se
  muestra una sola vez (se guarda solo su hash), se ve cuándo se usó por última vez y se puede revocar.
- Límite de 120 llamadas por minuto por clave.

## 0.2.2 — 2026-12-09

- **La interfaz ya no queda vieja en el navegador después de actualizar**: las páginas y los scripts se sirven con
  `Cache-Control: no-cache`, así que el navegador pregunta siempre si cambiaron. Antes, tras actualizar el
  servidor, se seguía viendo la pantalla anterior hasta forzar la recarga (por eso la configuración inicial de la
  0.2.1 no aparecía en un navegador que ya había abierto la app).

## 0.2.1 — 2026-12-09

- **Configuración inicial en pantalla**: en una instalación nueva, sin usuarios, la página de inicio muestra un
  formulario para crear el primer administrador con el token del instalador. Antes aparecía el login, que no
  tenía con quién ingresar, y el administrador solo se podía crear con un comando.

## 0.2.0 — 2026-12-09

Instaladores, como el resto de la Suite. No cambia el código de la aplicación.

- **Instalador con Docker** (`install.sh`, `Dockerfile`, `compose.yml`): app y PostgreSQL en contenedores, puerto
  8070, sin proxy propio (el HTTPS lo pone Nginx Proxy Manager). Genera `.env` con claves aleatorias. Al
  volver a correrlo actualiza: trae la versión nueva, respalda la base y las fotos en `backups/` y reconstruye.
  Las fotos de productos van a un volumen propio (`fotos`).
- **Instalador nativo** (`install-native.sh`) para Debian 12/13 y Ubuntu 24.04: servicio systemd `jzcafe`, una
  carpeta por versión en `/opt/jzcafe/releases`, configuración en `/etc/jzcafe/jzcafe.env` y fotos en
  `/var/lib/jzcafe/fotos`, fuera del código. Sin compilador.
- **Actualizador** `jzcafe-actualizar` (instalación nativa): respalda la base y las fotos, cambia de versión y,
  si la nueva no responde, vuelve sola a la anterior (con la base y las fotos como estaban). `--buscar` y `--volver`.
- **Primer administrador**: los instaladores generan `SETUP_TOKEN`, lo muestran con el comando para crear el
  administrador y avisan cómo vaciarlo después.
- **Dependencias con hashes**: `requirements.txt` fija todo, incluido el *wheel* de `jztech-core` 0.2.0 del
  release. `jztech-core` pasa a figurar en `requirements.in`.
- **Imagen Docker** en GitHub Container Registry (`ghcr.io/jonnyonz/jzcafe`), publicada por un flujo de GitHub
  Actions al subir un tag `vX.Y.Z`. La versión es el primer título de este archivo.
- `.env.example` suma las variables de la instalación con Docker.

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
