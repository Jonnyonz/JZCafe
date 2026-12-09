"""Operacion de mesa: camarero (y administrador). Requiere sesion y CSRF."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app import services
from app.auth import require_role
from app.domain import MAX_QTY_PER_ITEM

router = APIRouter(prefix="/api/staff", tags=["personal"])
STAFF = require_role("camarero", "admin")


class ItemCreate(BaseModel):
    product_id: int = Field(ge=1)
    quantity: int = Field(ge=1, le=MAX_QTY_PER_ITEM)
    notes: str = Field(default="", max_length=200)


class CloseIn(BaseModel):
    payment_method: Literal["efectivo", "tarjeta", "mercadopago", "transferencia"]


@router.get("/tables")
async def list_tables(request: Request, user: dict = Depends(STAFF)) -> list[dict]:
    rows = await request.app.state.pool.fetch(
        """
        SELECT t.id, t.name, o.id AS pedido
        FROM tables t
        LEFT JOIN orders o ON o.table_id = t.id AND o.status = 'abierta'
        WHERE t.active
        ORDER BY t.name
        """
    )
    return [{"id": r["id"], "nombre": r["name"], "pedido": r["pedido"]} for r in rows]


@router.post("/tables/{table_id}/open")
async def open_table(table_id: int, request: Request, user: dict = Depends(STAFF)) -> dict:
    pool = request.app.state.pool
    exists = await pool.fetchval("SELECT 1 FROM tables WHERE id = $1 AND active", table_id)
    if not exists:
        raise HTTPException(status_code=404, detail="Mesa no encontrada.")
    async with pool.acquire() as conn:
        async with conn.transaction():
            order_id = await services.get_or_open_order(conn, table_id, "camarero", user["id"])
    return {"pedido": order_id}


@router.get("/orders/{order_id}")
async def get_order(order_id: int, request: Request, user: dict = Depends(STAFF)) -> dict:
    pool = request.app.state.pool
    order = await pool.fetchrow(
        """
        SELECT o.id, o.status, t.name AS mesa
        FROM orders o JOIN tables t ON t.id = o.table_id
        WHERE o.id = $1
        """,
        order_id,
    )
    if order is None:
        raise HTTPException(status_code=404, detail="Pedido no encontrado.")
    items = await pool.fetch(
        """
        SELECT oi.id, p.name, oi.quantity, oi.unit_price_cents, oi.notes, oi.status
        FROM order_items oi JOIN products p ON p.id = oi.product_id
        WHERE oi.order_id = $1
        ORDER BY oi.id
        """,
        order_id,
    )
    return {
        "id": order["id"],
        "mesa": order["mesa"],
        "estado": order["status"],
        "items": [
            {
                "id": i["id"],
                "nombre": i["name"],
                "cantidad": i["quantity"],
                "precio_centavos": i["unit_price_cents"],
                "notas": i["notes"],
                "estado": i["status"],
            }
            for i in items
        ],
    }


@router.post("/orders/{order_id}/items", status_code=201)
async def add_draft_item(order_id: int, body: ItemCreate, request: Request, user: dict = Depends(STAFF)) -> dict:
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        async with conn.transaction():
            await services.require_open_order(conn, order_id)
            created = await services.add_items(
                conn,
                order_id,
                [body.model_dump()],
                status="borrador",
                user_id=user["id"],
            )
    return {"items_nuevos": len(created)}


@router.post("/orders/{order_id}/send")
async def send_to_kitchen(order_id: int, request: Request, user: dict = Depends(STAFF)) -> dict:
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        async with conn.transaction():
            await services.require_open_order(conn, order_id)
            sent = await services.send_drafts(conn, order_id, user["id"])
    return {"enviados": sent}


@router.post("/items/{item_id}/cancel")
async def cancel_item(item_id: int, request: Request, user: dict = Depends(STAFF)) -> dict:
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                SELECT oi.status, oi.order_id, o.status AS estado_cuenta
                FROM order_items oi JOIN orders o ON o.id = oi.order_id
                WHERE oi.id = $1
                FOR UPDATE OF oi
                """,
                item_id,
            )
            if row is None:
                raise HTTPException(status_code=404, detail="Item no encontrado.")
            if row["estado_cuenta"] != "abierta":
                raise HTTPException(status_code=409, detail="La cuenta ya esta cerrada.")
            if row["status"] not in ("borrador", "pendiente"):
                raise HTTPException(status_code=409, detail="El item ya esta en preparacion o entregado.")
            if row["status"] == "pendiente":
                await services.revert_item_stock(conn, item_id, user["id"])
            await conn.execute("UPDATE order_items SET status = 'anulada' WHERE id = $1", item_id)
    return {"ok": True}


@router.post("/items/{item_id}/delivered")
async def mark_delivered(item_id: int, request: Request, user: dict = Depends(STAFF)) -> dict:
    updated = await request.app.state.pool.fetchrow(
        "UPDATE order_items SET status = 'entregada' WHERE id = $1 AND status = 'lista' RETURNING id",
        item_id,
    )
    if updated is None:
        raise HTTPException(status_code=409, detail="El item no esta listo para entregar.")
    return {"ok": True}


@router.post("/orders/{order_id}/close")
async def close(order_id: int, body: CloseIn, request: Request, user: dict = Depends(STAFF)) -> dict:
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        async with conn.transaction():
            await services.require_open_order(conn, order_id)
            total = await services.close_order(conn, order_id, body.payment_method)
    return {"total_centavos": total}


@router.get("/menu")
async def menu(request: Request, user: dict = Depends(STAFF)) -> list[dict]:
    rows = await request.app.state.pool.fetch(
        """
        SELECT p.id, p.name, p.price_cents, c.name AS categoria
        FROM products p JOIN categories c ON c.id = p.category_id
        WHERE p.active
        ORDER BY c.position, c.name, p.name
        """
    )
    return [
        {"id": r["id"], "nombre": r["name"], "precio_centavos": r["price_cents"], "categoria": r["categoria"]}
        for r in rows
    ]
