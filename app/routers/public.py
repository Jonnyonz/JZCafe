"""Rutas publicas, sin login: menu y pedidos desde el QR de cada mesa.

Lo unico que identifica la mesa es un token aleatorio (solo su hash se guarda).
Estas rutas no devuelven datos de otras mesas ni de la caja.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from jztech_core.net import real_ip
from pydantic import BaseModel, Field

from app.options import opts

from app import services
from app.domain import MAX_ITEMS_PER_REQUEST, MAX_QTY_PER_ITEM
from app.printing import print_kitchen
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
