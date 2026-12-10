"""Las pantallas de JZBill adentro de JZCafe: /facturacion/... se reenvia al contenedor de JZBill (BILL_URL).

JZBill no publica puerto ni tiene dominio propio: solo se llega por aca, y solo con sesion de administrador de
JZCafe. Adentro JZBill sigue pidiendo su propio usuario y validando su propio CSRF (por eso esta ruta no exige el
de JZCafe). Las dos apps usan una cookie de sesion con el mismo nombre: la de JZBill viaja al navegador como
`bill_session` y limitada a /facturacion; la de JZCafe nunca se le manda a JZBill.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from jztech_core import real_ip
from jztech_core.sessions import SESSION_COOKIE_NAME

from app import billing
from app.auth import session_user

PREFIX = "/facturacion"
BILL_COOKIE = "bill_session"
# ponytail: el pedido y la respuesta se leen enteros en memoria; alcanza para pantallas, PDF y CSV.
# Si JZBill llega a mover archivos grandes, pasar a reenvio por partes.
MAX_UPLOAD = 32 * 1024 * 1024
REQUEST_HEADERS = ("content-type", "x-csrf-token", "accept", "if-none-match")
RESPONSE_HEADERS = ("content-type", "content-disposition", "cache-control", "etag")

router = APIRouter(include_in_schema=False)


async def admin_session(request: Request) -> dict[str, Any]:
    try:
        user = await session_user(request)
    except HTTPException:
        if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
            # Una pagina abierta sin sesion (o con la sesion vencida) vuelve al ingreso de JZCafe.
            raise HTTPException(status_code=303, headers={"Location": "/"})
        raise
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="No tenes permiso para esta accion.")
    return user


@router.get(PREFIX)
async def raiz(user: dict = Depends(admin_session)) -> RedirectResponse:
    # Con la barra final, las direcciones relativas de las paginas de JZBill caen adentro de /facturacion/.
    return RedirectResponse(PREFIX + "/")


@router.api_route(PREFIX + "/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def reenviar(path: str, request: Request, user: dict = Depends(admin_session)) -> Response:
    settings = request.app.state.settings
    if not settings.bill_url:
        raise HTTPException(status_code=404, detail="La facturacion no esta configurada.")
    if not (request.headers.get("content-length") or "0").isdigit() or int(request.headers.get("content-length") or 0) > MAX_UPLOAD:
        raise HTTPException(status_code=413, detail="El archivo es demasiado grande.")
    body = await request.body()
    headers = {h: request.headers[h] for h in REQUEST_HEADERS if h in request.headers}
    cookies = {SESSION_COOKIE_NAME: request.cookies.get(BILL_COOKIE), "csrf_token": request.cookies.get("csrf_token")}
    if any(cookies.values()):
        headers["Cookie"] = "; ".join(f"{k}={quote(v, safe='')}" for k, v in cookies.items() if v)
    # JZBill confia en este dato solo si JZCafe esta en sus TRUSTED_PROXIES (lo deja asi el compose).
    headers["X-Forwarded-For"] = real_ip(request, settings.trusted_proxies)
    target = "/" + quote(path) + (f"?{request.url.query}" if request.url.query else "")
    try:
        status, bill_headers, content = await asyncio.to_thread(billing.raw, settings, request.method, target, body or None, headers)
    except billing.BillingError as e:
        raise HTTPException(status_code=502, detail=str(e))

    response = Response(content=content, status_code=status)
    for h in RESPONSE_HEADERS:
        if bill_headers.get(h):
            response.headers[h] = bill_headers[h]
    if (bill_headers.get("location") or "").startswith("/"):
        response.headers["location"] = PREFIX + bill_headers["location"]
    for cookie in bill_headers.get_all("set-cookie") or []:
        if cookie.startswith(SESSION_COOKIE_NAME + "="):
            cookie = BILL_COOKIE + cookie[len(SESSION_COOKIE_NAME):]
        response.headers.append("set-cookie", re.sub(r"(?i);\s*path=[^;]*", "", cookie) + f"; Path={PREFIX}")
    # La politica de contenido de la pagina es la de JZBill (main.Cabeceras la respeta).
    request.state.csp = bill_headers.get("content-security-policy")
    return response
