"""Login, sesion, logout y configuracion inicial (primer administrador)."""

from __future__ import annotations

import secrets
from app import billing
from app.options import PRIVATE
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from jztech_core import (
    clear_session_cookie,
    create_session,
    generate_csrf_token,
    hash_password,
    needs_rehash,
    revoke_session,
    set_session_cookie,
    verify_password,
    verify_setup_token,
)
from jztech_core.net import real_ip
from jztech_core.sessions import SESSION_COOKIE_NAME
from pydantic import BaseModel, Field

from app.auth import current_user

router = APIRouter(prefix="/api", tags=["sesion"])

# Hash de referencia: si el usuario no existe, se verifica igual para no revelar
# por tiempo de respuesta que un nombre de usuario existe o no.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


class LoginIn(BaseModel):
    username: str = Field(min_length=3, max_length=40)
    password: str = Field(min_length=1, max_length=200)


class SetupIn(BaseModel):
    setup_token: str = Field(min_length=1, max_length=200)
    username: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=12, max_length=200)


@router.post("/auth/login")
async def login(body: LoginIn, request: Request, response: Response) -> dict:
    app = request.app
    ip = real_ip(request, app.state.settings.trusted_proxies)
    if not app.state.login_limiter.hit(ip):
        raise HTTPException(status_code=429, detail="Demasiados intentos. Espera unos minutos.")

    pool = app.state.pool
    row = await pool.fetchrow(
        "SELECT id, password_hash, role, active FROM users WHERE username = $1",
        body.username,
    )
    if row is None:
        verify_password(body.password, _DUMMY_HASH)
        raise HTTPException(status_code=401, detail="Usuario o clave incorrectos.")
    if not verify_password(body.password, row["password_hash"]) or not row["active"]:
        raise HTTPException(status_code=401, detail="Usuario o clave incorrectos.")

    if needs_rehash(row["password_hash"]):
        await pool.execute(
            "UPDATE users SET password_hash = $2 WHERE id = $1",
            row["id"],
            hash_password(body.password),
        )

    token = await create_session(pool, str(row["id"]))
    set_session_cookie(response, token, secure=app.state.settings.cookie_secure)
    return {"usuario": body.username, "rol": row["role"]}


@router.get("/auth/me")
async def me(request: Request, user: dict = Depends(current_user)) -> dict:
    return {
        "usuario": user["username"],
        "rol": user["role"],
        "csrf_token": generate_csrf_token(request.app.state.settings.secret_key, str(user["id"])),
        # Opciones del local que las pantallas necesitan (moneda, restricciones, medios de pago, tiempos).
        # `facturacion`: hay un JZBill conectado, asi que cada cuenta cerrada lleva factura.
        "config": {**request.app.state.options.model_dump(exclude=PRIVATE), "facturacion": billing.enabled(request.app.state.settings),
                   # Hay un JZBill para administrar en /facturacion/ (aunque todavia falte la clave para facturar).
                   "facturacion_pantallas": bool(request.app.state.settings.bill_url)},
    }


@router.post("/auth/logout")
async def logout(request: Request, response: Response, user: dict = Depends(current_user)) -> dict:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if token:
        await revoke_session(request.app.state.pool, token)
    clear_session_cookie(response, secure=request.app.state.settings.cookie_secure)
    return {"ok": True}


@router.get("/setup")
async def setup_status(request: Request) -> dict:
    """Dice si falta crear el primer administrador, para que la pagina de inicio muestre el formulario."""
    app = request.app
    if not app.state.settings.setup_token:
        return {"pendiente": False}
    return {"pendiente": not await app.state.pool.fetchval("SELECT EXISTS (SELECT 1 FROM users)")}


@router.post("/setup", status_code=201)
async def setup(body: SetupIn, request: Request) -> dict:
    """Crea el primer administrador. Solo funciona con SETUP_TOKEN configurado y sin usuarios."""
    app = request.app
    if not app.state.settings.setup_token:
        raise HTTPException(status_code=404, detail="No disponible.")
    ip = real_ip(request, app.state.settings.trusted_proxies)
    if not app.state.login_limiter.hit("setup:" + ip):
        raise HTTPException(status_code=429, detail="Demasiados intentos. Espera unos minutos.")
    if not verify_setup_token(app.state.settings.setup_token, body.setup_token):
        raise HTTPException(status_code=403, detail="Token de configuracion invalido.")

    pool = app.state.pool
    async with pool.acquire() as conn:
        async with conn.transaction():
            # Bloquea la tabla para que dos configuraciones simultaneas no creen dos administradores.
            await conn.execute("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE")
            count = await conn.fetchval("SELECT count(*) FROM users")
            if count:
                raise HTTPException(status_code=409, detail="La aplicacion ya esta configurada.")
            await conn.execute(
                "INSERT INTO users (username, password_hash, role) VALUES ($1, $2, 'admin')",
                body.username,
                hash_password(body.password),
            )
    return {"ok": True, "usuario": body.username}
