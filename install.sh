#!/bin/bash
# ==============================================================================
# Instalador y ACTUALIZADOR con Docker de JZCafe. Correr como root en la carpeta del repo:
#   sudo ./install.sh                       instala o actualiza
#   sudo JZC_NO_UPDATE=1 ./install.sh       reconstruye sin traer codigo nuevo
#   sudo JZC_BUILD=1 ./install.sh           compila la imagen aca en vez de bajar la publicada
#   sudo JZC_FACTURACION=1 ./install.sh     suma la facturacion (JZBill como modulo); queda activada para siempre
#
# Primera vez: genera .env con claves aleatorias (base, SECRET_KEY y SETUP_TOKEN) y muestra como crear el
# primer administrador.
# Si se vuelve a correr: trae la ultima version (git pull --ff-only: solo avanza; con cambios locales o sin
# conexion se detiene sin tocar nada), conserva .env, respalda la base y las fotos en backups/ y reconstruye.
# Nunca corre solo: actualizar es siempre una decision de quien lo ejecuta.
# No levanta ningun proxy: el HTTPS lo da Nginx Proxy Manager hacia http://<servidor>:APP_PORT (8070).
# ==============================================================================
set -euo pipefail
cd "$(dirname "$0")"

if [ "$(id -u)" -ne 0 ]; then
    echo "ERROR: correr con sudo (hace falta para Docker y para los permisos de .env)."
    exit 1
fi
for cmd in docker openssl curl; do
    command -v "$cmd" > /dev/null || { echo "ERROR: falta $cmd."; exit 1; }
done
docker compose version > /dev/null 2>&1 || { echo "ERROR: falta el plugin 'docker compose'."; exit 1; }

# 0. Codigo nuevo (si es un clon de git). Solo avanza: nunca pisa cambios locales. El codigo tiene que quedar
# legible por todos (umask 022): la imagen lo copia tal cual y la app corre sin root (uid 10001).
umask 022
if [ -d .git ]; then
    git -c safe.directory="$PWD" ls-files -z | xargs -0 chmod a+r
fi
if [ -d .git ] && [ "${JZC_NO_UPDATE:-}" != "1" ]; then
    GIT="git -c safe.directory=$PWD"
    ANTES=$($GIT rev-parse --short HEAD)
    echo "Buscando actualizaciones..."
    if ! $GIT pull --ff-only --quiet; then
        echo "ERROR: no se pudo traer la version nueva (cambios locales en $PWD o sin conexion)."
        echo "No se toco nada: la version instalada sigue funcionando ($ANTES)."
        exit 1
    fi
    DESPUES=$($GIT rev-parse --short HEAD)
    if [ "$ANTES" = "$DESPUES" ]; then echo "Ya estaba en la ultima version ($DESPUES)."; else echo "Actualizado: $ANTES -> $DESPUES"; fi
    # El instalador nuevo sigue con el resto. Se relanza con bash y por nombre (ya estamos en su carpeta).
    exec env JZC_NO_UPDATE=1 bash "$(basename "$0")" "$@"
fi

# Desde aca, lo que se crea (.env, respaldos) queda solo para root.
umask 077

# 1. Configuracion (solo la primera vez).
if [ ! -f .env ]; then
    sed -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|" \
        -e "s|^SECRET_KEY=.*|SECRET_KEY=$(openssl rand -hex 32)|" \
        -e "s|^SETUP_TOKEN=.*|SETUP_TOKEN=$(openssl rand -hex 24)|" \
        .env.example > .env
    chmod 600 .env
    echo "Configuracion generada en $PWD/.env"
fi
leer() { grep -E "^$1=" .env | tail -n1 | cut -d= -f2-; }

# 1b. Facturacion (opcional): JZBill, el facturador de ARCA, como un contenedor mas de esta instalacion. No
# publica puerto: se usa desde JZCafe (/facturacion/). Una vez activada, cada corrida de este instalador
# tambien actualiza JZBill.
if [ "${JZC_FACTURACION:-}" = "1" ] && ! grep -q '^COMPOSE_PROFILES=.*facturacion' .env; then
    sed -i '/^COMPOSE_PROFILES=/d;/^BILL_URL=/d;/^BILL_DB_PASSWORD=/d;/^BILL_SETUP_TOKEN=/d' .env
    grep -q '^BILL_API_KEY=' .env || echo "BILL_API_KEY=" >> .env
    {
        echo "COMPOSE_PROFILES=facturacion"
        echo "BILL_URL=http://bill:8000"
        echo "BILL_DB_PASSWORD=$(openssl rand -hex 24)"
        echo "BILL_SETUP_TOKEN=$(openssl rand -hex 24)"
    } >> .env
    echo "Facturacion activada (JZBill)."
fi
FACTURACION=0
if grep -q '^COMPOSE_PROFILES=.*facturacion' .env; then
    FACTURACION=1
    # Clave maestra de JZBill: cifra los certificados de ARCA. Si se pierde, hay que volver a cargarlos.
    mkdir -p bill
    [ -s bill/clave-secretos ] || openssl rand -base64 32 > bill/clave-secretos
    chown 10001:10001 bill/clave-secretos
    chmod 400 bill/clave-secretos
    # La cookie de JZBill sigue a la de JZCafe: sin HTTPS (COOKIE_SECURE=0) tampoco puede ser Secure.
    sed -i '/^BILL_COOKIES_SECURE=/d' .env
    if [ "$(leer COOKIE_SECURE)" = "0" ]; then echo "BILL_COOKIES_SECURE=false" >> .env; fi
fi

# 2. Respaldo de la base y de las fotos antes de reconstruir (si ya estaba corriendo).
SELLO="$(date -u +%Y%m%d-%H%M%S)"
if docker compose ps --status running --services 2>/dev/null | grep -qx db; then
    mkdir -p backups
    docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' | gzip > "backups/jzcafe-$SELLO.sql.gz"
    echo "Base respaldada en backups/jzcafe-$SELLO.sql.gz"
    if [ "$FACTURACION" = "1" ] && docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT 1 FROM pg_database WHERE datname = '\''jzbill'\''"' | grep -q 1; then
        docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" jzbill' | gzip > "backups/jzbill-$SELLO.sql.gz"
        echo "Base de facturacion respaldada en backups/jzbill-$SELLO.sql.gz"
    fi
fi
if docker compose ps --status running --services 2>/dev/null | grep -qx app; then
    mkdir -p backups
    docker compose exec -T app tar -czf - -C /datos fotos > "backups/jzcafe-$SELLO-fotos.tar.gz"
    echo "Fotos respaldadas en backups/jzcafe-$SELLO-fotos.tar.gz"
fi

# 3. Imagen de la app: se baja la publicada de esta version (GitHub Container Registry) y, si no se puede, se
# compila en este servidor. Solo se baja si el codigo esta parado justo en el tag de su version (v<version>):
# asi la imagen y el codigo son lo mismo. La version es el primer titulo "## X.Y.Z" de CHANGELOG.md.
IMAGEN=""
# Sin "| head": con pipefail, cortar la salida de sed a la primera linea puede abortar el instalador.
VERSION="$(sed -n '/^## [0-9]/{s/^## \([0-9][0-9.]*\).*/\1/p;q;}' CHANGELOG.md)"
if [ "${JZC_BUILD:-}" != "1" ] && [ -n "$VERSION" ] && [ -d .git ] \
    && [ "$(git -c safe.directory="$PWD" describe --tags --exact-match HEAD 2> /dev/null)" = "v$VERSION" ]; then
    IMAGEN="ghcr.io/jonnyonz/jzcafe:v$VERSION"
    echo "Bajando la imagen de JZCafe $VERSION..."
    if ! docker pull -q "$IMAGEN" > /dev/null 2>&1; then
        echo "No se pudo bajar $IMAGEN (no esta publicada o no hay conexion): se compila en este servidor."
        IMAGEN=""
    fi
fi
# 3b. Facturacion: base propia de JZBill en el mismo PostgreSQL y su imagen publicada. JZBill no se compila
# aca; si la imagen no se puede bajar y no hay una anterior, JZCafe arranca igual, sin facturar.
if [ "$FACTURACION" = "1" ]; then
    docker compose up -d --wait db
    CLAVE_BILL="$(leer BILL_DB_PASSWORD)"   # hexadecimal: se puede escribir tal cual en el SQL
    docker compose exec -T db sh -c 'psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<SQL
DO \$\$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'jzbill') THEN CREATE ROLE jzbill LOGIN; END IF;
END \$\$;
ALTER ROLE jzbill PASSWORD '$CLAVE_BILL';
SELECT 'CREATE DATABASE jzbill OWNER jzbill' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'jzbill') \gexec
SQL
    IMAGEN_BILL="ghcr.io/jonnyonz/jzbill:${JZC_BILL_TAG:-latest}"
    echo "Bajando la imagen de JZBill..."
    if ! docker pull -q "$IMAGEN_BILL" > /dev/null 2>&1 && ! docker image inspect "$IMAGEN_BILL" > /dev/null 2>&1; then
        echo "AVISO: no se pudo bajar $IMAGEN_BILL. JZCafe arranca sin facturacion; volver a correr ./install.sh."
        export COMPOSE_PROFILES=""
        FACTURACION=0
    fi
    sed -i '/^JZB_IMAGE=/d' .env
    echo "JZB_IMAGE=$IMAGEN_BILL" >> .env
fi

# JZC_IMAGE queda en el .env para que un "docker compose up -d" a mano use la misma imagen.
sed -i '/^JZC_IMAGE=/d' .env
if [ -n "$IMAGEN" ]; then
    echo "JZC_IMAGE=$IMAGEN" >> .env
    docker compose up -d --no-build
    echo "Imagen: $IMAGEN"
else
    docker compose up -d --build
    echo "Imagen: compilada en este servidor"
fi

# 4. Esperar a que responda.
PUERTO="$(leer APP_PORT)"
PUERTO="${PUERTO:-8070}"
for i in $(seq 1 30); do
    if curl -fsS "http://127.0.0.1:${PUERTO}/api/health" > /dev/null 2>&1; then
        TOKEN="$(leer SETUP_TOKEN)"
        USUARIOS="$(docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM users"' 2> /dev/null | tr -d '[:space:]' || true)"
        echo "=================================================="
        echo "  JZCafe funcionando en http://<este servidor>:${PUERTO}"
        echo "  Respaldar: la base y las fotos (cada corrida de install.sh las deja en $PWD/backups)."
        if [ "${USUARIOS:-0}" = "0" ] && [ -n "$TOKEN" ]; then
            echo ""
            echo "  Falta crear el primer administrador. Token de configuracion inicial (SETUP_TOKEN):"
            echo "    $TOKEN"
            echo "  Crearlo entrando a la app desde el navegador (pide este token), o desde este servidor:"
            echo "    curl -X POST http://127.0.0.1:${PUERTO}/api/setup -H 'Content-Type: application/json' \\"
            echo "      -d '{\"setup_token\":\"$TOKEN\",\"username\":\"admin\",\"password\":\"UNA-CLAVE-LARGA\"}'"
            echo "  Despues, vaciar el token: dejar SETUP_TOKEN= en $PWD/.env y correr: docker compose up -d"
        elif [ -n "$TOKEN" ]; then
            echo ""
            echo "  Ya hay un administrador y SETUP_TOKEN sigue cargado: vaciarlo (SETUP_TOKEN= en"
            echo "  $PWD/.env) y correr: docker compose up -d"
        fi
        if [ "$FACTURACION" = "1" ]; then
            echo ""
            echo "  Facturacion (JZBill): entrar como administrador y abrir Facturacion en el menu."
            echo "  Respaldar APARTE de la base: $PWD/bill/clave-secretos (cifra los certificados de ARCA)."
            if [ -z "$(leer BILL_API_KEY)" ]; then
                echo "  Falta conectarla. 1) Crear el administrador de JZBill con este token:"
                echo "       $(leer BILL_SETUP_TOKEN)"
                echo "     2) Cargar la razon social, el certificado de ARCA y el punto de venta."
                echo "     3) En Integraciones, Claves de API: crear una clave para JZCafe y pegarla en"
                echo "        BILL_API_KEY= de $PWD/.env. Despues: docker compose up -d"
            fi
        fi
        echo "=================================================="
        exit 0
    fi
    sleep 2
done
echo "ERROR: la app no respondio. Ver: docker compose logs app"
exit 1
