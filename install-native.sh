#!/bin/bash
# ==============================================================================
# Instalador nativo (sin Docker) de JZCafe
# ==============================================================================
# Para Debian 12/13 y Ubuntu 24.04 (apt, Python 3.11 o mas nuevo). Correr como root desde la raiz de un
# clon del repositorio:
#
#   sudo ./install-native.sh
#   sudo JZCAFE_DOMAIN=cafe.cliente.com ./install-native.sh   dominio publico con el que se va a entrar
#
# Queda asi:
#   /opt/jzcafe/src/                 clon de git del que se actualiza (lo usa jzcafe-actualizar)
#   /opt/jzcafe/releases/<version>/  codigo + su propio venv (una carpeta por version; version = commit)
#   /opt/jzcafe/current              enlace a la version en uso (el actualizador lo cambia)
#   /etc/jzcafe/jzcafe.env          configuracion y secretos (root:jzcafe, 0640)
#   /var/lib/jzcafe/fotos             fotos de productos (PHOTOS_DIR): fuera del codigo, no cambian con la version
#   /var/backups/jzcafe/              respaldos de la base y de las fotos (los hace jzcafe-actualizar)
#   servicio systemd "jzcafe"        uvicorn en 0.0.0.0:8070, un worker
#   base "jzcafe_db" y rol "jzcafe" propios en el PostgreSQL del servidor (el esquema lo crea la app al arrancar: migrations/)
#   Sin proxy propio: el HTTPS lo pone el proxy del servidor (Nginx Proxy Manager), que reenvia el dominio al
#   puerto del servicio (la sesion usa cookies Secure: sin HTTPS no se puede ingresar desde otra PC)
#   /usr/local/sbin/jzcafe-actualizar  actualizador (respaldo, chequeo y vuelta atras)
#
# Idempotente: se puede volver a correr. Los secretos ya generados y lo cargado a mano en el .env no se pisan.
# Sin compilador: las dependencias se instalan solo con paquetes binarios (wheels) verificando los hashes de
# requirements.txt; si hay una carpeta wheelhouse/ al lado, se usa esa (sin internet).
#
# Es independiente de la instalacion con Docker (install.sh): no se pueden usar las dos en el mismo puerto.
#
# Variables opcionales:
#   JZCAFE_DOMAIN=cafe.cliente.com   dominio publico con el que se entra
#   JZCAFE_BIND=0.0.0.0               interfaz donde escucha el servicio (el proxy tiene que llegar)
#   JZCAFE_PORT=8070                  puerto del servicio
#   JZCAFE_PROXY_IP=192.168.0.37      IP del proxy si esta en otro equipo (se suma a TRUSTED_PROXIES)
#   JZCAFE_REPO_URL=...               repositorio del que se actualiza (por defecto, el origin de este clon)
# ==============================================================================

set -euo pipefail

APP_NAME="jzcafe"
APP_USER="jzcafe"
BASE_DIR="${JZCAFE_DIR:-/opt/jzcafe}"
RELEASES="$BASE_DIR/releases"
SRC="$BASE_DIR/src"
ENV_DIR="/etc/$APP_NAME"
ENV_FILE="$ENV_DIR/$APP_NAME.env"
SERVICE="$APP_NAME"
DB_NAME="jzcafe_db"
DB_USER="jzcafe"
ACTUALIZADOR="/usr/local/sbin/jzcafe-actualizar"
TRUSTED_DEFAULT="127.0.0.1/32,::1/128"   # el mismo default que la app (app/config.py)
FOTOS_DIR="/var/lib/$APP_NAME/fotos"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd /   # psql como postgres no puede entrar a la carpeta desde la que se corre (por ejemplo /root)

valor_env() { [ -f "$ENV_FILE" ] && sed -n "s/^$1=//p" "$ENV_FILE" | tail -n1 || true; }

echo "=================================================="
echo "Instalador nativo de JZCafe"
echo "=================================================="

# 1. Privilegios, sistema y ubicacion
if [ "$EUID" -ne 0 ]; then
  echo "Error: correr como root (sudo ./install-native.sh)." >&2
  exit 1
fi
if [ ! -f /etc/debian_version ]; then
  echo "Error: este instalador es para Debian/Ubuntu (apt)." >&2
  exit 1
fi
if [ ! -f "$SCRIPT_DIR/app/main.py" ] || [ ! -f "$SCRIPT_DIR/requirements.txt" ] || [ ! -d "$SCRIPT_DIR/migrations" ]; then
  echo "Error: correr el script desde la raiz del repo (faltan app/main.py, requirements.txt o migrations)." >&2
  exit 1
fi

# Configuracion: lo pedido, lo de la instalacion anterior o el valor por defecto.
APP_PORT="${JZCAFE_PORT:-$(valor_env APP_PORT)}"; APP_PORT="${APP_PORT:-8070}"
DOMAIN="${JZCAFE_DOMAIN:-$(valor_env JZCAFE_DOMAIN)}"
DOMAIN="${DOMAIN#https://}"; DOMAIN="${DOMAIN#http://}"; DOMAIN="${DOMAIN%/}"
APP_BIND="${JZCAFE_BIND:-$(valor_env JZCAFE_BIND)}"; APP_BIND="${APP_BIND:-0.0.0.0}"
PROXY_IP="${JZCAFE_PROXY_IP:-}"
if [ -n "$DOMAIN" ] && ! [[ "$DOMAIN" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]]; then
  echo "Error: dominio invalido: $DOMAIN" >&2
  exit 1
fi
if ! [[ "$APP_PORT" =~ ^[0-9]+$ ]]; then
  echo "Error: puerto invalido: $APP_PORT" >&2
  exit 1
fi
if ! [[ "$APP_BIND" =~ ^[0-9A-Fa-f.:]+$ ]]; then
  echo "Error: JZCAFE_BIND invalido: $APP_BIND" >&2
  exit 1
fi
if [ -n "$PROXY_IP" ] && ! [[ "$PROXY_IP" =~ ^[0-9A-Fa-f.:]+(/[0-9]+)?$ ]]; then
  echo "Error: JZCAFE_PROXY_IP invalida: $PROXY_IP" >&2
  exit 1
fi

# 2. Paquetes del sistema (sin compilador ni cabeceras de Python)
echo "Instalando paquetes del sistema..."
apt-get update -qq
apt-get install -y -qq python3 python3-venv postgresql postgresql-client openssl curl rsync git ca-certificates \
  iproute2 sudo > /dev/null
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
  echo "Error: hace falta Python 3.11 o mas nuevo (este sistema tiene $(python3 --version 2>&1))." >&2
  echo "Sistemas soportados: Debian 12, Debian 13, Ubuntu 24.04." >&2
  exit 1
fi
IP_SERVIDOR="$(hostname -I 2>/dev/null | awk '{print $1}')"
if [ -z "$IP_SERVIDOR" ]; then
  IP_SERVIDOR="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "src") print $(i + 1)}')"
fi
IP_SERVIDOR="${IP_SERVIDOR:-<IP del servidor>}"
if [ "$APP_BIND" = "0.0.0.0" ] || [ "$APP_BIND" = "::" ]; then
  DESTINO="$IP_SERVIDOR"; LOCAL="127.0.0.1"
else
  DESTINO="$APP_BIND"; LOCAL="$APP_BIND"
fi

# El puerto local tiene que estar libre (por ejemplo, ocupado por la instalacion con Docker).
OCUPANTE="$(ss -ltnpH "( sport = :$APP_PORT )" 2>/dev/null || true)"
if [ -n "$OCUPANTE" ] && ! systemctl is-active --quiet "$SERVICE" 2>/dev/null; then
  echo "Error: el puerto $APP_PORT ya esta en uso:" >&2
  echo "$OCUPANTE" >&2
  echo "Si es JZCafe con Docker (install.sh), no se pueden usar las dos instalaciones en el mismo puerto." >&2
  echo "Usar otro puerto con JZCAFE_PORT=8071 o detener la de Docker (docker compose down)." >&2
  exit 1
fi

# 3. Usuario de sistema sin login (no es dueno del codigo: solo lo lee)
if ! id "$APP_USER" &> /dev/null; then
  echo "Creando usuario de sistema $APP_USER..."
  useradd --system --no-create-home --home-dir "$BASE_DIR" --shell /usr/sbin/nologin "$APP_USER"
fi

# 4. Version (commit de git) y clon del que se actualiza
GIT="git -c safe.directory=*"
if $GIT -C "$SCRIPT_DIR" rev-parse --git-dir > /dev/null 2>&1; then
  VERSION="$($GIT -C "$SCRIPT_DIR" rev-parse --short=12 HEAD)"
  if [ -n "$($GIT -C "$SCRIPT_DIR" status --porcelain --untracked-files=no)" ]; then
    VERSION="$VERSION-local"   # con cambios sin commit: se instala igual, pero se marca
  fi
  REPO_URL="${JZCAFE_REPO_URL:-$($GIT -C "$SCRIPT_DIR" remote get-url origin 2>/dev/null || true)}"
else
  VERSION="local-$(date +%Y%m%d%H%M%S)"
  REPO_URL="${JZCAFE_REPO_URL:-}"
fi
REPO_URL="${REPO_URL:-$(valor_env JZCAFE_REPO_URL)}"
REPO_URL="${REPO_URL:-https://github.com/Jonnyonz/JZCafe.git}"
echo "Version a instalar: $VERSION"
mkdir -p "$BASE_DIR"
if [ ! -d "$SRC/.git" ]; then
  echo "Clonando $REPO_URL en $SRC (de ahi se actualiza)..."
  if ! $GIT clone --quiet "$REPO_URL" "$SRC"; then
    echo "Aviso: no se pudo clonar $REPO_URL; jzcafe-actualizar no va a funcionar hasta que exista $SRC." >&2
  fi
fi

# 5. Codigo y entorno virtual de esta version
DEST="$RELEASES/$VERSION"
echo "Instalando la version $VERSION en $DEST..."
mkdir -p "$RELEASES"
rsync -a --delete --exclude '.git' --exclude 'venv' --exclude '.venv' --exclude 'wheelhouse' --exclude 'backups' \
  --exclude '__pycache__' --exclude '.env' --exclude 'data' "$SCRIPT_DIR"/ "$DEST"/
echo "$VERSION" > "$DEST/.jzcafe-version"
if [ ! -x "$DEST/venv/bin/python" ]; then
  python3 -m venv "$DEST/venv"
fi
PIP_ORIGEN=()
if [ -d "$SCRIPT_DIR/wheelhouse" ]; then
  echo "Usando wheelhouse/ (sin internet)."
  PIP_ORIGEN=(--no-index --find-links "$SCRIPT_DIR/wheelhouse")
fi
"$DEST/venv/bin/pip" install --quiet --disable-pip-version-check --require-hashes --only-binary=:all: \
  "${PIP_ORIGEN[@]}" -r "$DEST/requirements.txt"
chown -R root:root "$DEST"
chmod -R a+rX,go-w "$DEST"

# 6. PostgreSQL: rol y base propios en el cluster del servidor
echo "Verificando PostgreSQL..."
systemctl enable --now postgresql > /dev/null
ROL_EXISTE=$(sudo -u postgres psql -tAc "SELECT 1 FROM pg_roles WHERE rolname='$DB_USER'")
BASE_EXISTE=$(sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='$DB_NAME'")
PRIMERA=0
if [ -f "$ENV_FILE" ]; then
  echo "Ya existe $ENV_FILE: se reutilizan los secretos (no se pisan)."
  DB_PASSWORD="$(valor_env DATABASE_URL | sed -n 's|^postgresql://[^:]*:\([^@]*\)@.*|\1|p')"
  SECRET_KEY="$(valor_env SECRET_KEY)"
  if [ -z "$DB_PASSWORD" ] || [ -z "$SECRET_KEY" ]; then
    echo "Error: $ENV_FILE no tiene DATABASE_URL o SECRET_KEY. Revisar a mano." >&2
    exit 1
  fi
  SETUP_TOKEN="$(valor_env SETUP_TOKEN)"
  if [ "$ROL_EXISTE" != "1" ]; then
    echo "Error: $ENV_FILE existe pero el rol $DB_USER no existe en PostgreSQL. Revisar a mano." >&2
    exit 1
  fi
else
  if [ "$ROL_EXISTE" = "1" ]; then
    echo "Error: el rol $DB_USER ya existe en PostgreSQL pero no hay $ENV_FILE con su clave." >&2
    echo "No se genera una clave nueva porque romperia el acceso existente. Revisar a mano." >&2
    exit 1
  fi
  echo "Generando secretos..."
  PRIMERA=1
  DB_PASSWORD="$(openssl rand -hex 24)"   # hexadecimal: va tal cual dentro de DATABASE_URL
  SECRET_KEY="$(openssl rand -hex 32)"
  SETUP_TOKEN="$(openssl rand -hex 24)"
fi
if [ "$ROL_EXISTE" != "1" ]; then
  echo "Creando rol $DB_USER..."
  sudo -u postgres psql -q -v ON_ERROR_STOP=1 -c "CREATE ROLE $DB_USER LOGIN PASSWORD '$DB_PASSWORD';"
fi
if [ "$BASE_EXISTE" != "1" ]; then
  echo "Creando base $DB_NAME..."
  sudo -u postgres psql -q -v ON_ERROR_STOP=1 -c "CREATE DATABASE $DB_NAME OWNER $DB_USER;"
fi
# Esquema: lo crea y lo actualiza la app al arrancar (migrations/, tabla schema_version).

# 7. Configuracion (se reescribe con los mismos secretos; root:jzcafe 0640)
echo "Escribiendo $ENV_FILE..."
mkdir -p "$ENV_DIR"
# Fotos de productos: fuera de releases/, asi no cambian con la version. Solo las lee y escribe la app.
install -d -m 0750 -o "$APP_USER" -g "$APP_USER" "/var/lib/$APP_NAME" "$FOTOS_DIR"
if [ "$PRIMERA" = "1" ]; then
  ADICIONALES="COOKIE_SECURE=1"$'\n'"KITCHEN_PRINTER="
else
  # Lo que el administrador agrego a mano se conserva.
  ADICIONALES="$(grep -Ev '^(#|$|DATABASE_URL=|SECRET_KEY=|SETUP_TOKEN=|TRUSTED_PROXIES=|APP_PORT=|PHOTOS_DIR=|JZCAFE_(DOMAIN|BIND|INSTALACION|REPO_URL)=|PYTHONDONTWRITEBYTECODE=|TZ=)' "$ENV_FILE" || true)"
fi
PROXIES="$(valor_env TRUSTED_PROXIES)"; PROXIES="${PROXIES:-$TRUSTED_DEFAULT}"
if [ -n "$PROXY_IP" ] && ! tr ',' '\n' <<< "$PROXIES" | tr -d ' ' | grep -qxF "$PROXY_IP"; then
  PROXIES="$PROXIES,$PROXY_IP"
  echo "Se agrega $PROXY_IP a TRUSTED_PROXIES."
fi
ZONA="$(valor_env TZ)"; ZONA="${ZONA:-${TZ:-America/Argentina/Buenos_Aires}}"
TMP_ENV="$(mktemp "$ENV_DIR/.env.XXXXXX")"
cat > "$TMP_ENV" <<EOF
# Generado por install-native.sh (se vuelve a escribir en cada instalacion; las lineas de abajo de
# PYTHONDONTWRITEBYTECODE, que son las que se cargan a mano, se conservan). No versionar ni copiar a otro servidor.
# Despues de cambiar algo: sudo systemctl restart jzcafe
DATABASE_URL=postgresql://$DB_USER:$DB_PASSWORD@127.0.0.1:5432/$DB_NAME
SECRET_KEY=$SECRET_KEY
SETUP_TOKEN=$SETUP_TOKEN
TRUSTED_PROXIES=$PROXIES
PHOTOS_DIR=$FOTOS_DIR
APP_PORT=$APP_PORT
JZCAFE_BIND=$APP_BIND
JZCAFE_DOMAIN=$DOMAIN
JZCAFE_INSTALACION=nativa
JZCAFE_REPO_URL=$REPO_URL
TZ=$ZONA
PYTHONDONTWRITEBYTECODE=1
EOF
if [ -n "$ADICIONALES" ]; then
  printf '%s\n' "$ADICIONALES" >> "$TMP_ENV"
fi
chown root:"$APP_USER" "$TMP_ENV"
chmod 640 "$TMP_ENV"
mv -f "$TMP_ENV" "$ENV_FILE"

# 8. Version en uso y servicio systemd
ln -sfn "$DEST" "$BASE_DIR/current.tmp"
mv -Tf "$BASE_DIR/current.tmp" "$BASE_DIR/current"

echo "Escribiendo el servicio systemd..."
cat > "/etc/systemd/system/$SERVICE.service" <<EOF
[Unit]
Description=JZCafe (cafeteria: QR, camarero, cocina y stock)
After=network-online.target postgresql.service
Wants=network-online.target

[Service]
User=$APP_USER
Group=$APP_USER
WorkingDirectory=$BASE_DIR/current
EnvironmentFile=$ENV_FILE
ExecStart=$BASE_DIR/current/venv/bin/uvicorn app.main:create_app --factory --host $APP_BIND --port $APP_PORT --workers 1 --no-proxy-headers
Restart=on-failure
RestartSec=5
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=$FOTOS_DIR
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
RestrictRealtime=yes
RestrictNamespaces=yes
LockPersonality=yes
SystemCallArchitectures=native
CapabilityBoundingSet=
AmbientCapabilities=
UMask=0077
MemoryMax=256M

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable "$SERVICE" > /dev/null
systemctl restart "$SERVICE"

echo "Esperando que el servicio responda..."
OK=0
for _ in $(seq 1 45); do
  if curl -fsS --max-time 5 "http://$LOCAL:$APP_PORT/api/health" > /dev/null 2>&1; then
    OK=1
    break
  fi
  sleep 2
done
if [ "$OK" != "1" ]; then
  echo "Error: el servicio no responde en http://$LOCAL:$APP_PORT." >&2
  echo "Ver el detalle con: journalctl -u $SERVICE -n 50 --no-pager" >&2
  exit 1
fi
echo "Servicio en marcha (version $VERSION)."

# 9. Actualizador
install -m 0755 "$DEST/tools/jzcafe-actualizar" "$ACTUALIZADOR"

# 10. Resumen
ADMINS=$(sudo -u postgres psql -d "$DB_NAME" -tAc "SELECT count(*) FROM users" 2>/dev/null || echo 0)
echo ""
echo "================================================================="
echo "INSTALACION COMPLETADA - JZCafe $VERSION"
echo "================================================================="
echo "Escuchando en: http://$DESTINO:$APP_PORT"
if [ -n "$DOMAIN" ]; then
  echo "Direccion publica: https://$DOMAIN (tiene que llegar a http://$DESTINO:$APP_PORT)"
fi
echo "Fotos de productos: $FOTOS_DIR. Respaldar esa carpeta junto con la base ($DB_NAME)."
if [ "$ADMINS" = "0" ] && [ -n "$SETUP_TOKEN" ]; then
  echo ""
  echo "Falta crear el primer administrador. Token de configuracion inicial (SETUP_TOKEN):"
  echo "  $SETUP_TOKEN"
  echo "Crearlo entrando a la app desde el navegador (pide este token), o desde este servidor:"
  echo "  curl -X POST http://$LOCAL:$APP_PORT/api/setup -H 'Content-Type: application/json' \\"
  echo "    -d '{\"setup_token\":\"$SETUP_TOKEN\",\"username\":\"admin\",\"password\":\"UNA-CLAVE-LARGA\"}'"
  echo "Despues, vaciar el token: dejar SETUP_TOKEN= en $ENV_FILE y correr: sudo systemctl restart $SERVICE"
elif [ -n "$SETUP_TOKEN" ]; then
  echo ""
  echo "Ya hay un administrador y SETUP_TOKEN sigue cargado: vaciarlo (SETUP_TOKEN= en $ENV_FILE)"
  echo "y correr: sudo systemctl restart $SERVICE"
fi
echo ""
echo "Para actualizar mas adelante: sudo jzcafe-actualizar"
echo "================================================================="
