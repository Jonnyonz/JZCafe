"""Sesion, CSRF y roles. Toda ruta que no sea publica pasa por current_user."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import Depends, HTTPException, Request
from jztech_core import enforce_csrf, verify_session
from jztech_core.sessions import SESSION_COOKIE_NAME

ROLES = ("admin", "camarero", "cocina")


async def current_user(request: Request) -> dict[str, Any]:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="Sesion requerida.")

    pool = request.app.state.pool
    user_id = await verify_session(pool, token)
    if user_id is None:
        raise HTTPException(status_code=401, detail="Sesion invalida o vencida.")

    row = await pool.fetchrow(
        "SELECT id, username, role FROM users WHERE id = $1 AND active",
        int(user_id),
    )
    if row is None:
        raise HTTPException(status_code=401, detail="Usuario inactivo.")

    user = {"id": row["id"], "username": row["username"], "role": row["role"]}
    # CSRF se exige en POST/PUT/PATCH/DELETE y queda atado al usuario de la sesion.
    await enforce_csrf(request, request.app.state.settings.secret_key, str(user["id"]))
    return user


def require_role(*roles: str) -> Callable[..., Any]:
    """Dependencia que exige sesion (via current_user) y uno de los roles indicados."""
    allowed = set(roles)
    unknown = allowed - set(ROLES)
    if unknown:
        raise ValueError(f"Rol desconocido: {', '.join(sorted(unknown))}")

    async def _dependency(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
        if user["role"] not in allowed:
            raise HTTPException(status_code=403, detail="No tenes permiso para esta accion.")
        return user

    return _dependency
