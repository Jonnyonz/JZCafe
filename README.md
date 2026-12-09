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

## Requisitos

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

`requirements-dev.in` incluye las dependencias de runtime; las versiones de FastAPI y Starlette coinciden con las del resto de la Suite (ver `jztech-core`, sección Compatibilidad).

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

En producción va detrás de un proxy con HTTPS (por ejemplo, Caddy o un túnel de Cloudflare). Configurar `TRUSTED_PROXIES` con la IP del proxy; si no, el límite de intentos se aplicaría a la IP del proxy y no a la del cliente.

## Pantallas

| Dirección | Quién | Qué hace |
|---|---|---|
| `/` | todos | Login e inicio con las pantallas del rol |
| `/camarero.html` | camarero, admin | Mesas, pedido, anular, entregar, cerrar y ticket |
| `/cocina.html` | cocina, admin | Comandas pendientes, marcar lista |
| `/admin.html` | admin | Menú, recetas, fotos, stock, mesas (QR), usuarios y reportes |
| `/m/<token>` | cliente | Menú de la mesa, pedido y su estado. Es la dirección que lleva el QR |

**Sin conexión.** El camarero puede seguir tomando pedidos si se corta la red: quedan guardados en su equipo y se mandan solos, en orden, cuando vuelve. Para que la pantalla también *abra* sin red hace falta HTTPS (el service worker no funciona por HTTP, salvo en `localhost`). Anular, entregar y cerrar cuentas necesitan conexión. Si el camarero cierra sesión con pedidos en cola, esos pedidos quedan en el equipo hasta que alguien vuelva a ingresar.

**Impresora de cocina.** Con `KITCHEN_PRINTER=host:puerto` cada comanda sale además por una impresora térmica de red (ESC/POS, normalmente puerto 9100). El servidor tiene que llegar a la impresora por la red: sirve cuando JZCafe corre en el local. La pantalla de cocina muestra siempre lo mismo, así que si la impresora está apagada o sin papel el pedido no se pierde.

**Fotos.** Se suben desde Administración, de a una por producto: JPG, PNG o WebP de hasta 2 MB. Quedan en `PHOTOS_DIR` (por defecto `data/fotos`), que hay que incluir en los respaldos.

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
  routers/         rutas: auth, public (QR), staff (mesa), kitchen, admin
migrations/        esquema SQL versionado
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
- Ticket de cierre (no es factura).

Pendiente:

- Reservas con confirmación por WhatsApp (segunda etapa). Está creado solo el modelo: tabla `reservations`.
- Facturación electrónica (segunda etapa, con JZBill).
- Instaladores (Docker y nativo) como el resto de la Suite.

## Licencia

Copyright (C) 2026 Jonnyonz y colaboradores.

JZCafe es software libre: podés redistribuirlo y/o modificarlo bajo los términos de la GNU Affero General Public License, versión 3 o posterior. Se distribuye SIN NINGUNA GARANTÍA. Ver [LICENSE](LICENSE).
