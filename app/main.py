"""Aplicacion JZCafe (FastAPI). Arranque: uvicorn app.main:create_app --factory"""

from __future__ import annotations

from contextlib import asynccontextmanager

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.openapi.utils import get_openapi
from fastapi.staticfiles import StaticFiles
from jztech_core import (
    SecurityHeadersMiddleware,
    configure_logging,
    install_generic_error_handler,
    montar_ui,
)

from app.config import Settings, load_settings
from app.db import create_pool, migrate
from app.options import Options, load_options
from app.routers import admin, auth_routes, bill_proxy, kitchen, public, reservations, staff, v1
from app.security import RateLimiter

# Rutas sin sesion. Cualquier otra debe depender de current_user (lo verifica el test de denegar por defecto).
PUBLIC_PATHS = [
    "/api/health",
    "/api/setup",
    "/api/auth/login",
    "/api/public/tables/{token}/menu",
    "/api/public/tables/{token}/orders",
    "/api/public/tables/{token}/order",
    "/jz/suite.css",
    "/m/{token}",
    "/api/public/reservations/info",
    "/api/public/reservations/slots",
    "/api/public/reservations",
    "/api/public/reservations/by-token/{token}",
    "/api/public/reservations/by-token/{token}/cancel",
    "/r/{token}",
    "/api/v1/openapi.json",
]
# Rutas de la API de integraciones: no usan sesion, las protege la clave Bearer (app.routers.v1.api_key).
API_PATHS = [route.path for route in v1.router.routes]
# Pantallas de JZBill reenviadas: exigen sesion de administrador (bill_proxy.admin_session), sin el CSRF de JZCafe.
BILL_PATHS = [route.path for route in bill_proxy.router.routes]


class Cabeceras(SecurityHeadersMiddleware):
    """Las paginas de JZBill reenviadas llevan la politica de contenido de JZBill, no la de JZCafe."""

    async def dispatch(self, request, call_next):
        response = await super().dispatch(request, call_next)
        csp = getattr(request.state, "csp", None)
        if csp:
            response.headers["Content-Security-Policy"] = csp
        return response


class Estaticos(StaticFiles):
    """La interfaz se revalida en cada carga (ETag): tras actualizar, nadie queda con un script viejo en cache."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    configure_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        pool = await create_pool(settings.database_url)
        try:
            await migrate(pool)
            app.state.options = await load_options(pool)
            app.state.pool = pool
            yield
        finally:
            await pool.close()

    app = FastAPI(
        title="JZCafe",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.options = Options()  # las guardadas se cargan al arrancar (lifespan)
    app.state.print_tasks = set()  # comandas saliendo a la impresora de cocina
    # Login y configuracion inicial: 5 intentos cada 15 minutos por IP.
    app.state.login_limiter = RateLimiter(limit=5, window_seconds=15 * 60)
    # Pedidos desde QR: 30 por minuto por IP.
    app.state.order_limiter = RateLimiter(limit=30, window_seconds=60)
    # Reservas por la pagina publica: 10 por hora por IP.
    app.state.booking_limiter = RateLimiter(limit=10, window_seconds=60 * 60)
    # API de integraciones: 120 llamadas por minuto por clave.
    app.state.api_limiter = RateLimiter(limit=120, window_seconds=60)

    app.add_middleware(Cabeceras, hsts=settings.cookie_secure)
    install_generic_error_handler(app, "jzcafe")
    app.state.suite_css_href = montar_ui(app)

    @app.get("/api/health", tags=["sistema"])
    async def health() -> dict:
        return {"ok": True}

    app.include_router(auth_routes.router)
    app.include_router(public.router)
    app.include_router(staff.router)
    app.include_router(reservations.router)
    app.include_router(kitchen.router)
    app.include_router(admin.router)
    app.include_router(v1.router)
    app.include_router(bill_proxy.router)

    api_schema = get_openapi(
        title="JZCafe API",
        version="v1",
        description="API para integraciones. Cada llamada lleva `Authorization: Bearer jzc_...`; "
        "la clave se genera en Administración, pestaña API. Importes en centavos; errores como `{\"detail\": ...}`.",
        routes=v1.router.routes,
    )

    @app.get("/api/v1/openapi.json", include_in_schema=False)
    async def openapi_v1() -> dict:
        return api_schema

    # Interfaz web: solo archivos estaticos, sin datos. Va al final para no tapar /api.
    static = Path(__file__).parent / "static"

    @app.get("/m/{token}", include_in_schema=False)
    async def pagina_mesa(token: str) -> FileResponse:
        # La misma pagina para cualquier token: la mesa la valida la API publica.
        return FileResponse(static / "cliente.html", headers={"Cache-Control": "no-store"})

    @app.get("/r/{token}", include_in_schema=False)
    async def pagina_reserva(token: str) -> FileResponse:
        # El enlace de cancelacion que recibe el cliente: la reserva la valida la API publica.
        return FileResponse(static / "reservar.html", headers={"Cache-Control": "no-store"})

    # Fotos de productos: las sube el administrador, validadas y con nombre aleatorio.
    settings.photos_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/fotos", StaticFiles(directory=settings.photos_dir), name="fotos")
    app.mount("/", Estaticos(directory=static, html=True), name="static")

    return app
