# JZCafe

Sistema para cafeterías y bares, parte de la **JZTech Suite**:

- **Menú por QR en cada mesa**, sin login para el cliente: el cliente ve precios y manda su pedido.
- **Pedidos del camarero** con borradores, envío a cocina, anulaciones y cierre de cuenta.
- **Pantalla de cocina** con las comandas pendientes.
- **Stock con recetas y vencimientos**: descuento por receta en orden FEFO (primero en vencer, primero en salir), mermas y sugerencias de descuento para productos próximos a vencer.
- **Reportes** de productos más vendidos.
- **Panel de administración** para menú, recetas, stock, mesas, usuarios y reportes.

La interfaz web viene incluida (HTML + JavaScript sobre `suite.css`, sin frameworks). Ver la sección *Pantallas*. Los cambios de cada versión están en [CHANGELOG.md](CHANGELOG.md).

Licencia: **GNU AGPLv3**, ver [LICENSE](LICENSE).

---

## Instalación en un servidor

Hay dos instaladores, independientes entre sí (no usar los dos en el mismo puerto). Ninguno levanta un proxy: el HTTPS lo pone el proxy del servidor (Nginx Proxy Manager) apuntando a `http://<servidor>:8070`. Cargar la IP exacta de ese proxy en `TRUSTED_PROXIES`.

**Con Docker** (app + PostgreSQL en contenedores):

```bash
git clone https://github.com/Jonnyonz/JZCafe.git && cd JZCafe
sudo ./install.sh
```

Genera `.env` con claves aleatorias y deja la app en el puerto 8070. Si el código está parado en el tag de su versión baja la imagen publicada (`ghcr.io/jonnyonz/jzcafe:vX.Y.Z`); si no, o con `JZC_BUILD=1`, la compila ahí mismo. Para actualizar se vuelve a correr: trae la versión nueva (`git pull --ff-only`), respalda la base y las fotos en `backups/` y reconstruye. `JZC_NO_UPDATE=1` reconstruye sin traer código. La base vive en el volumen `db` y las fotos en el volumen `fotos`.

**Facturación electrónica (opcional, solo con Docker).** `sudo JZC_FACTURACION=1 ./install.sh` suma JZBill, el facturador de ARCA de la Suite, como un contenedor más (`bill`): no publica puerto ni necesita dirección propia, usa otra base en el mismo PostgreSQL y queda activado para las corridas siguientes, que también lo actualizan y respaldan su base. Sus pantallas se ven en JZCafe, menú **Facturación** (`/facturacion/`, solo administrador): ahí se crea el administrador de JZBill con el token que muestra el instalador, se cargan la razón social, el certificado de ARCA y el punto de venta, y en Integraciones se crea una clave de API para JZCafe. Esa clave va en `BILL_API_KEY=` del `.env` (después, `docker compose up -d`). Desde ahí, cada cuenta cerrada sale con factura; si JZBill o ARCA no responden, la cuenta se cierra igual y la factura se reintenta desde el ticket. Guardar aparte de la base `bill/clave-secretos`: cifra los certificados.

**Nativo** (Debian 12/13 o Ubuntu 24.04, sin Docker ni compilador):

```bash
git clone https://github.com/Jonnyonz/JZCafe.git && cd JZCafe
sudo ./install-native.sh                      # opcionales: JZCAFE_DOMAIN, JZCAFE_PORT, JZCAFE_PROXY_IP
```

| Dónde | Qué |
|---|---|
| `/opt/jzcafe/releases/<versión>/` | código y su entorno virtual, una carpeta por versión (`current` apunta a la que está en uso) |
| `/etc/jzcafe/jzcafe.env` | configuración y secretos (`root:jzcafe`, 0640) |
| `/var/lib/jzcafe/fotos` | fotos de productos (`PHOTOS_DIR`), fuera del código |
| `/var/backups/jzcafe/` | respaldos de la base y de las fotos que hace el actualizador |
| servicio `jzcafe` | uvicorn en el puerto 8070, un worker |

Se puede volver a correr: no pisa los secretos ni lo cargado a mano en el `.env`. Para actualizar: `sudo jzcafe-actualizar` (`--buscar` solo avisa si hay versión nueva, `--volver` vuelve a la anterior). Antes de cambiar respalda la base y las fotos, y si la versión nueva no responde vuelve sola a la anterior.

**Primer administrador.** Los dos instaladores generan `SETUP_TOKEN`, lo muestran al terminar y avisan cómo vaciarlo después. Mientras no haya usuarios, la página de inicio muestra el formulario *Configuración inicial* (token, usuario y clave); también se puede crear con el comando `curl` que muestra el instalador (`POST /api/setup`). Con el token vacío esa ruta queda deshabilitada.

**Respaldos.** Hay que guardar dos cosas: la base y las fotos. Los instaladores las respaldan juntas en cada actualización; para un respaldo periódico, copiar esas dos cosas fuera del servidor.

**Dependencias.** `requirements.txt` fija todas las versiones con hashes (incluido el *wheel* de `jztech-core` del release) y se instala con `pip install --require-hashes --only-binary=:all:`. Se regenera desde `requirements.in` con el comando que figura en ese archivo.

## Requisitos (desarrollo)

- Python 3.11 a 3.13
- PostgreSQL 14 o superior
- Zona horaria del sistema con datos de tzdata (en Linux, paquete `tzdata`)

## Instalación para desarrollo

```bash
git clone https://github.com/Jonnyonz/JZCafe.git
cd JZCafe
python3 -m venv .venv
. .venv/bin/activate
pip install -e ../jztech-core          # librería compartida, desde el repo hermano
pip install -r requirements-dev.in     # o: pip-compile requirements-dev.in primero
cp .env.example .env                   # completar DATABASE_URL y SECRET_KEY
```

`requirements-dev.in` incluye las dependencias de runtime (también `jztech-core`, desde el *wheel* del release; la instalación editable de arriba lo reemplaza). Las versiones de FastAPI y Starlette coinciden con las del resto de la Suite (ver `jztech-core`, sección Compatibilidad).

## Base de datos

```bash
createuser --pwprompt jzcafe
createdb --owner jzcafe jzcafe
```

Las migraciones (`migrations/`) se aplican solas al arrancar la app, una vez cada una.

## Primer administrador

1. Definir `SETUP_TOKEN` en `.env` con un valor largo y aleatorio.
2. Llamar una vez a `POST /api/setup` con `setup_token`, `username` y `password` (mínimo 12 caracteres).
3. Vaciar `SETUP_TOKEN` en `.env` y reiniciar la app. Con el token vacío, la ruta queda deshabilitada.

## Ejecutar

```bash
uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```

En producción se instala con uno de los instaladores (ver *Instalación en un servidor*) y va detrás de un proxy con HTTPS. Configurar `TRUSTED_PROXIES` con la IP del proxy; si no, el límite de intentos se aplicaría a la IP del proxy y no a la del cliente.

## Pantallas

| Dirección | Quién | Qué hace |
|---|---|---|
| `/` | todos | Login e inicio con las pantallas del rol |
| `/camarero.html` | camarero, admin | Mesas, pedido, anular, entregar, cerrar y ticket |
| `/cocina.html` | cocina, admin | Comandas pendientes, marcar lista |
| `/reservas.html` | camarero, admin | Agenda de reservas por día: alta, mesa, llegó, no vino, cancelar |
| `/admin.html` | admin | Menú, recetas, fotos, stock, mesas (QR), usuarios y reportes |
| `/m/<token>` | cliente | Menú de la mesa, pedido y su estado. Es la dirección que lleva el QR |
| `/reservar.html` | cliente | Pedir una reserva en los horarios del local (se prende en Configuración) |
| `/r/<token>` | cliente | Ver la propia reserva y cancelarla. Es el enlace que recibe al reservar |

**Configuración del local.** Lo que cambia de un lugar a otro (nombre, moneda, medios de pago, restricciones alimentarias, tiempos de cocina y de reservas, límites de pedido, avisos de vencimiento) se edita en Administración, pestaña *Configuración*, y se guarda en la base. La zona horaria va en `TIMEZONE` del `.env`.

**Reservas y WhatsApp.** JZCafe no habla con WhatsApp: en Configuración se carga una dirección (por ejemplo, un webhook de n8n) que recibe un POST cuando una reserva se crea, se confirma o se cancela, con los datos de la reserva y, al crearla, la ruta del enlace de cancelación. Ese otro sistema manda el mensaje y, si el cliente responde, confirma o cancela por `/api/v1/reservas` con una clave de alcance *lectura y reservas*. Para el recordatorio alcanza con consultar `GET /api/v1/reservas?dia=...`.

**Aspecto.** Usa el sistema visual de la Suite (`/jz/suite.css`): barra lateral con la navegación del rol y tema claro u oscuro, que sigue al del equipo y se cambia desde la barra lateral.

**Sin conexión.** El camarero puede seguir tomando pedidos si se corta la red: quedan guardados en su equipo y se mandan solos, en orden, cuando vuelve. Para que la pantalla también *abra* sin red hace falta HTTPS (el service worker no funciona por HTTP, salvo en `localhost`). Anular, entregar y cerrar cuentas necesitan conexión. Si el camarero cierra sesión con pedidos en cola, esos pedidos quedan en el equipo hasta que alguien vuelva a ingresar.

**Impresora de cocina.** Con `KITCHEN_PRINTER=host:puerto` cada comanda sale además por una impresora térmica de red (ESC/POS, normalmente puerto 9100). El servidor tiene que llegar a la impresora por la red: sirve cuando JZCafe corre en el local. La pantalla de cocina muestra siempre lo mismo, así que si la impresora está apagada o sin papel el pedido no se pierde.

**Fotos.** Se suben desde Administración, de a una por producto: JPG, PNG o WebP de hasta 2 MB. Quedan en `PHOTOS_DIR` (por defecto `data/fotos`), que hay que incluir en los respaldos.

## API para integraciones

Para el bot de WhatsApp, tableros u otros sistemas. Las claves se generan en Administración, pestaña *API*, con alcance *solo lectura*, *lectura y pedidos* o *lectura y reservas*; se muestran una sola vez y se pueden revocar.

```bash
curl -H "Authorization: Bearer jzc_..." https://<servidor>/api/v1/menu
```

| Ruta | Qué devuelve |
|---|---|
| `GET /api/v1/menu` | Productos visibles por categoría |
| `GET /api/v1/mesas` | Mesas activas con sus asientos, a cuál están unidas y su cuenta abierta |
| `GET /api/v1/pedidos` | Cuentas; filtros `estado`, `mesa`; paginado con `after` y `limit` |
| `GET /api/v1/pedidos/{id}` | Una cuenta con sus items y estados |
| `POST /api/v1/mesas/{id}/pedidos` | Manda items a cocina (alcance *pedidos*) |
| `GET /api/v1/cocina` | Items pendientes en cocina |
| `GET /api/v1/reservas` | Reservas de un día (`dia`), opcionalmente de un `telefono` |
| `POST /api/v1/reservas` | Crea una reserva, pendiente o confirmada (alcance *reservas*) |
| `POST /api/v1/reservas/{id}/confirmar` | Confirma una pendiente (alcance *reservas*) |
| `POST /api/v1/reservas/{id}/cancelar` | Cancela una reserva (alcance *reservas*) |
| `GET /api/v1/stock` | Stock por insumo y próximo vencimiento |
| `GET /api/v1/reportes/ventas` | Ventas entre `desde` y `hasta`, por medio de pago y por producto |

La descripción completa (campos y tipos) está en `/api/v1/openapi.json`, que es pública. Los errores salen como `{"detail": "..."}` y los importes en centavos. Para crear un pedido, cada item lleva un `client_item_id` (UUID) generado por quien llama: ante un corte se reenvía lo mismo y no se duplica. Límite: 120 llamadas por minuto por clave.

## Pruebas

```bash
pytest                                   # dominio y seguridad; las pruebas de API se omiten
TEST_DATABASE_URL=postgresql://usuario:clave@127.0.0.1/jzcafe_test pytest
```

Las pruebas de API borran el esquema `public` de la base indicada. Por seguridad, el nombre de esa base tiene que contener `test`.

## Seguridad

- Las claves se guardan con Argon2id (jztech-core).
- Las sesiones son opacas, en cookie `HttpOnly`, `Secure` y `SameSite=Strict`; en la base solo se guarda su hash.
- Todo POST, PUT, PATCH y DELETE de una sesión exige token CSRF atado al usuario.
- Cada ruta que no es pública depende de la sesión; el test `test_deny_by_default` falla si aparece una ruta sin protección.
- Los tokens de las mesas (QR) son aleatorios y solo se guarda su hash. Se muestran una vez al crear o rotar la mesa.
- Las rutas públicas no devuelven datos de otras mesas ni de la caja, y el precio y el total los calcula siempre el servidor.
- Los pedidos desde el QR no pueden duplicarse: cada item lleva un UUID generado en el dispositivo.
- Límites de intentos de login y de pedidos por IP.

**Atención:** el token de la mesa viaja en la ruta (`/api/public/tables/{token}/...`). Si el servidor de acceso registra las URL (por ejemplo, el log de acceso de uvicorn o del proxy), el token queda en el log. Configurar el proxy para no registrar esas rutas o para registrarlas sin la parte del token.

## Variables de entorno

Ver [.env.example](.env.example). Nada de secretos en el repositorio: `.env` está en `.gitignore`.

## Estructura

```
app/
  config.py        configuración desde variables de entorno
  db.py            pool de PostgreSQL y migraciones
  domain.py        lógica pura: FEFO, totales, sugerencias de descuento
  services.py      operaciones de varias tablas (stock, pedidos, cierre)
  auth.py          sesión, CSRF y roles
  security.py      tokens de mesa, tipo de imagen y límites de intentos
  printing.py      comanda de cocina por impresora de red
  static/          interfaz web (una página y un módulo JS por pantalla)
  main.py          fábrica de la aplicación
  routers/         rutas: auth, public (QR), staff (mesa), kitchen, admin, v1 (API de integraciones)
migrations/        esquema SQL versionado
install.sh         instalador y actualizador con Docker (Dockerfile, compose.yml)
install-native.sh  instalador nativo; tools/jzcafe-actualizar es su actualizador
tests/             pruebas de dominio, seguridad y API
```

## Estado

Hecho:

- Esquema, migraciones y configuración.
- Sesiones, roles, CSRF y configuración inicial.
- Menú público por mesa y pedidos desde el QR, con descuento de stock por receta en FEFO.
- Flujo del camarero: abrir mesa, borradores, enviar, anular, entregar y cerrar.
- Pantalla de cocina (API).
- Administración de productos, recetas, insumos, lotes, mermas, mesas y usuarios.
- Reportes de productos más vendidos y de vencimientos con descuento sugerido.

- Interfaz web para cliente, camarero, cocina y administración.
- Fotos de productos, comandas a impresora de cocina por red y cola sin conexión del camarero.
- Ticket de cierre, con factura electrónica (ARCA) si está conectado JZBill como módulo de facturación.
- Instaladores con Docker y nativo, con actualizador, e imagen en GitHub Container Registry.

Pendiente:

- Reservas: el flujo de WhatsApp, que se arma fuera de JZCafe (n8n) con el aviso de reservas y la API.
- Facturación: movimiento de caja por cada venta, factura en formato ticket de 80 mm, facturas A/B y JZBill en la instalación nativa.

## Licencia

Copyright (C) 2026 Jonnyonz y colaboradores.

JZCafe es software libre: podés redistribuirlo y/o modificarlo bajo los términos de la GNU Affero General Public License, versión 3 o posterior. Se distribuye SIN NINGUNA GARANTÍA. Ver [LICENSE](LICENSE).
