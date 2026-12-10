"""Rutas publicas, sin login: menu y pedidos desde el QR de cada mesa.

Lo unico que identifica la mesa es un token aleatorio (solo su hash se guarda).
Estas rutas no devuelven datos de otras mesas ni de la caja.
"""

from __future__ import annotations

from datetime import date, time, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from jztech_core.net import real_ip
from pydantic import BaseModel, Field

from app.options import opts

from app import services
from app.domain import LOCAL_TZ, MAX_ITEMS_PER_REQUEST, MAX_QTY_PER_ITEM, local_today
from app.printing import print_kitchen
from app.routers import reservations as res
from app.security import hash_table_token

router = APIRouter(prefix="/api/public", tags=["publico"])


class ItemIn(BaseModel):
    client_item_id: UUID
    product_id: int = Field(ge=1)
    quantity: int = Field(ge=1, le=MAX_QTY_PER_ITEM)
    notes: str = Field(default="", max_length=200)
    diet: list[Annotated[str, Field(min_length=1, max_length=30)]] = Field(default_factory=list, max_length=12)


class OrderIn(BaseModel):
    items: list[ItemIn] = Field(min_length=1, max_length=MAX_ITEMS_PER_REQUEST)


async def _table_by_token(request: Request, token: str) -> dict:
    if not 20 <= len(token) <= 64:
        raise HTTPException(status_code=404, detail="Mesa no encontrada.")
    row = await request.app.state.pool.fetchrow(
        """
        SELECT COALESCE(p.id, t.id) AS id, COALESCE(p.name, t.name) AS name
        FROM tables t LEFT JOIN tables p ON p.id = t.merged_into AND p.active
        WHERE t.token_hash = $1 AND t.active
        """,
        hash_table_token(token),
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Mesa no encontrada.")
    return dict(row)


@router.get("/tables/{token}/menu")
async def menu(token: str, request: Request) -> dict:
    table = await _table_by_token(request, token)
    rows = await request.app.state.pool.fetch(
        """
        SELECT c.id AS cat_id, c.name AS cat_name, p.id, p.name, p.description, p.price_cents, p.photo
        FROM products p
        JOIN categories c ON c.id = p.category_id
        WHERE p.active
        ORDER BY c.position, c.name, p.name
        """
    )
    categorias: dict[int, dict] = {}
    for r in rows:
        bucket = categorias.setdefault(r["cat_id"], {"nombre": r["cat_name"], "productos": []})
        bucket["productos"].append(
            {
                "id": r["id"],
                "nombre": r["name"],
                "descripcion": r["description"],
                "precio_centavos": r["price_cents"],
                "foto": f"/fotos/{r['photo']}" if r["photo"] else None,
            }
        )
    o = opts(request)
    return {
        "mesa": table["name"],
        "categorias": list(categorias.values()),
        "config": o.model_dump(include={"nombre_local", "moneda", "dietas", "max_cantidad", "max_lineas"}),
    }


@router.post("/tables/{token}/orders", status_code=201)
async def create_order(token: str, body: OrderIn, request: Request) -> dict:
    app = request.app
    ip = real_ip(request, app.state.settings.trusted_proxies)
    if not app.state.order_limiter.hit(ip):
        raise HTTPException(status_code=429, detail="Demasiados pedidos. Espera un momento.")

    table = await _table_by_token(request, token)
    async with app.state.pool.acquire() as conn:
        async with conn.transaction():
            order_id = await services.get_or_open_order(conn, table["id"], "qr", None)
            created = await services.add_items(
                conn,
                order_id,
                [item.model_dump() for item in body.items],
                status="pendiente",
                user_id=None,
                opts=opts(request),
            )
    print_kitchen(app, created)
    return {"pedido": order_id, "items_nuevos": len(created)}


@router.get("/tables/{token}/order")
async def current_order(token: str, request: Request) -> dict:
    """Estado de la cuenta abierta de la mesa, para que el cliente siga su pedido."""
    table = await _table_by_token(request, token)
    pool = request.app.state.pool
    order = await pool.fetchrow(
        "SELECT id FROM orders WHERE table_id = $1 AND status = 'abierta'",
        table["id"],
    )
    if order is None:
        return {"mesa": table["name"], "items": []}
    rows = await pool.fetch(
        """
        SELECT p.name, oi.quantity, oi.status
        FROM order_items oi JOIN products p ON p.id = oi.product_id
        WHERE oi.order_id = $1 AND oi.status <> 'anulada' AND oi.status <> 'borrador'
        ORDER BY oi.id
        """,
        order["id"],
    )
    return {
        "mesa": table["name"],
        "items": [{"nombre": r["name"], "cantidad": r["quantity"], "estado": r["status"]} for r in rows],
    }


# --- Reservas por la pagina publica (/reservar.html) ---
# Entran pendientes y sin mesa: el personal las confirma y les asigna mesa. Si nadie las confirma, vencen solas.


class BookingIn(BaseModel):
    customer_name: str = Field(min_length=1, max_length=120)
    phone: str = Field(max_length=30)
    party_size: int = Field(ge=1, le=50)
    day: date
    at: time
    notes: str = Field(default="", max_length=300)


def _booking_open(request: Request):
    o = opts(request)
    if not o.reserva_online:
        raise HTTPException(status_code=404, detail="Este local no toma reservas por esta pagina.")
    return o


@router.get("/reservations/info")
async def booking_info(request: Request) -> dict:
    """Lo que la pagina necesita para armar el formulario. No dice nada de la agenda."""
    o = opts(request)
    today = local_today()
    return {
        "local": o.nombre_local,
        "habilitada": o.reserva_online,
        "max_personas": o.reserva_max_personas,
        "desde": today.isoformat(),
        "hasta": (today + timedelta(days=o.reserva_dias_adelante)).isoformat(),
    }


@router.get("/reservations/slots")
async def booking_slots(day: date, request: Request, personas: int = Query(default=2, ge=1, le=50)) -> list[str]:
    """Turnos de ese dia donde todavia hay lugar para esa cantidad de personas."""
    o = _booking_open(request)
    if not 0 <= (day - local_today()).days <= o.reserva_dias_adelante or personas > o.reserva_max_personas:
        return []
    async with request.app.state.pool.acquire() as conn:
        return await res.free_slots(conn, o, day, personas)


@router.post("/reservations", status_code=201)
async def book(body: BookingIn, request: Request) -> dict:
    app = request.app
    o = _booking_open(request)
    if not app.state.booking_limiter.hit(real_ip(request, app.state.settings.trusted_proxies)):
        raise HTTPException(status_code=429, detail="Demasiadas reservas desde esta conexion. Proba mas tarde.")
    if body.party_size > o.reserva_max_personas:
        raise HTTPException(
            status_code=400, detail=f"Por esta pagina se reserva hasta para {o.reserva_max_personas} personas. Para mas, comunicate con el local."
        )
    if not 0 <= (body.day - local_today()).days <= o.reserva_dias_adelante:
        raise HTTPException(status_code=400, detail="Ese horario no esta disponible.")
    async with app.state.pool.acquire() as conn:
        async with conn.transaction():
            # De a una: dos reservas a la vez no pueden pasar las dos el control de cupo.
            await conn.execute("SELECT pg_advisory_xact_lock(7070)")
            if body.at.strftime("%H:%M") not in await res.free_slots(conn, o, body.day, body.party_size):
                raise HTTPException(status_code=409, detail="Ese horario ya no esta disponible. Elegi otro.")
            created, cancel_path = await res.create_reservation(
                conn, o, res.ReservationIn(**body.model_dump(), table_id=None), confirmed=False
            )
    res.notify(app, "creada", created, source="web", cancel_path=cancel_path)
    return {"dia": body.day.isoformat(), "hora": created["hora"], "personas": created["personas"], "cancelar": cancel_path}


async def _booking_by_token(conn, token: str, lock: str = ""):
    row = None
    if 20 <= len(token) <= 64:
        await res.expire_holds(conn)
        row = await conn.fetchrow(
            "SELECT id, customer_name, party_size, reserved_for, status FROM reservations WHERE cancel_token_hash = $1" + lock,
            res.token_hash(token),
        )
    if row is None:
        raise HTTPException(status_code=404, detail="Reserva no encontrada.")
    return row


def _booking_view(request: Request, row, status: str | None = None) -> dict:
    when = row["reserved_for"].astimezone(LOCAL_TZ)
    return {
        "local": opts(request).nombre_local,
        "nombre": row["customer_name"],
        "personas": row["party_size"],
        "dia": when.date().isoformat(),
        "hora": when.strftime("%H:%M"),
        "estado": status or row["status"],
    }


@router.get("/reservations/by-token/{token}")
async def booking_view(token: str, request: Request) -> dict:
    """La reserva de quien tiene el enlace de cancelacion. No devuelve el telefono ni las notas."""
    async with request.app.state.pool.acquire() as conn:
        return _booking_view(request, await _booking_by_token(conn, token))


@router.post("/reservations/by-token/{token}/cancel")
async def booking_cancel(token: str, request: Request) -> dict:
    app = request.app
    async with app.state.pool.acquire() as conn:
        async with conn.transaction():
            row = await _booking_by_token(conn, token, " FOR UPDATE")
            if row["status"] == "cancelada":
                return _booking_view(request, row)
            if row["status"] not in res.ACTIVE:
                raise HTTPException(status_code=409, detail="Esta reserva ya no se puede cancelar.")
            changed, before = await res.change_reservation(conn, opts(request), row["id"], res.ReservationPatch(status="cancelada"))
    res.notify_change(app, changed, before, source="cliente")
    return _booking_view(request, row, "cancelada")
