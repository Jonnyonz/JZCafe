FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# Dependencias con hashes y solo wheels (sin compilar), igual que la instalacion nativa.
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.txt

COPY app/ app/
COPY migrations/ migrations/

# /datos/fotos es el volumen de las fotos de productos: nace con el dueno de la app.
RUN groupadd --system --gid 10001 jzcafe && useradd --system --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin jzcafe \
    && mkdir -p /datos/fotos && chown -R 10001:10001 /datos
ENV PHOTOS_DIR=/datos/fotos
VOLUME /datos/fotos
USER jzcafe

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"

# Un solo worker: los limites de intentos viven en memoria.
# La IP real la resuelve la app con TRUSTED_PROXIES (jztech_core.net), no uvicorn.
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-proxy-headers"]
