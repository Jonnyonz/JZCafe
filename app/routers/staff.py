"""Operacion de mesa: camarero (y administrador). Requiere sesion y CSRF."""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.options import opts

from app import billing, services
from app.auth import require_role
from app.domain import LOCAL_TZ, MAX_ITEMS_PER_REQUEST, MAX_QTY_PER_ITEM
from app.printing import print_kitchen

router = APIRouter(prefix="/api/staff", tags=["personal"])
STAFF = require_role("camarero", "admin")


class ItemCreate(BaseModel):
    product_id: int = Field(ge=1)
    quantity: int = Field(ge=1, le=MAX_QTY_PER_ITEM)
    notes: str = Field(default="", max_length=200)
    diet: list[Annotated[str, Field(min_length=1, max_length=30)]] = Field(default_factory=list, max_length=12)


class OrderItemIn(ItemCreate):
    client_item_id: UUID


class OrderIn(BaseModel):
    items: list[OrderItemIn] = Field(min_length=1, max_length=MAX_ITEMS_PER_REQUEST)


class MergeIn(BaseModel):
    into: int = Field(ge=1)


class CloseIn(BaseModel):
    payment_method: str = Field(min_length=1, max_length=30)


@router.get("/tables")
async def list_tables(request: Request, user: dict = Depends(STAFF)) -> list[dict]:
    """Mesas activas. Una mesa unida a otra comparte la cuenta de la principal; la principal suma sus asientos."""
    rows = await request.app.state.pool.fetch(
        """
        SELECT t.id, t.name, t.seats, t.merged_into, p.name AS parent_name, o.id AS pedido,
               (SELECT COALESCE(SUM(c.seats), 0) FROM tables c WHERE c.merged_into = t.id AND c.active)::int AS extra_seats,
               (SELECT array_agg(c.name ORDER BY c.name) FROM tables c WHERE c.merged_into = t.id AND c.active) AS unidas,
               r.reserved_for, r.customer_name, r.party_size
        FROM tables t
        LEFT JOIN tables p ON p.id = t.merged_into
        LEFT JOIN orders o ON o.table_id = COALESCE(t.merged_into, t.id) AND o.status = 'abierta'
        -- La proxima reserva vigente de la mesa, si cae dentro del aviso de las opciones (o empezo hace poco).
        LEFT JOIN LATERAL (
            SELECT reserved_for, customer_name, party_size FROM reservations
            WHERE table_id = t.id AND status IN ('pendiente', 'confirmada')
              AND reserved_for BETWEEN now() - interval '30 minutes' AND now() + $1::interval
            ORDER BY reserved_for LIMIT 1
        ) r ON true
        WHERE t.active
        ORDER BY t.name
        """,
        timedelta(minutes=opts(request).reserva_aviso_min),
    )
    return [
        {
            "id": r["id"],
            "nombre": r["name"],
            "asientos": r["seats"] + r["extra_seats"],
            "pedido": r["pedido"],
            "unida_a": r["merged_into"] and {"id": r["merged_into"], "nombre": r["parent_name"]},
            "unidas": r["unidas"] or [],
            "reserva": r["reserved_for"] and {
                "hora": r["reserved_for"].astimezone(LOCAL_TZ).strftime("%H:%M"),
                "nombre": r["customer_name"],
                "personas": r["party_size"],
            },
        }
        for r in rows
    ]


@router.post("/tables/{table_id}/merge")
async def merge_table(table_id: int, body: MergeIn, request: Request, user: dict = Depends(STAFF)) -> dict:
    """Une esta mesa a otra: desde ahora comparten la cuenta de la principal (`into`), tambien para el QR."""
    if table_id == body.into:
        raise HTTPException(status_code=400, detail="Elegi otra mesa para unir.")
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            rows = await conn.fetch(
                "SELECT id, merged_into FROM tables WHERE id = ANY($1::bigint[]) AND active ORDER BY id FOR UPDATE",
                [table_id, body.into],
            )
            found = {r["id"]: r for r in rows}
            if len(found) != 2:
                raise HTTPException(status_code=404, detail="Mesa no encontrada.")
            if found[body.into]["merged_into"] is not None:
                raise HTTPException(status_code=409, detail="Esa mesa ya esta unida a otra: uni con la principal.")
            if await conn.fetchval("SELECT 1 FROM tables WHERE merged_into = $1 AND active", table_id):
                raise HTTPException(status_code=409, detail="Esta mesa tiene otras unidas: separalas primero.")
            if await conn.fetchval("SELECT 1 FROM orders WHERE table_id = $1 AND status = 'abierta'", table_id):
                raise HTTPException(status_code=409, detail="La mesa tiene una cuenta abierta: cerrala antes de unirla.")
            await conn.execute("UPDATE tables SET merged_into = $2 WHERE id = $1", table_id, body.into)
    return {"ok": True}


@router.post("/tables/{table_id}/unmerge")
async def unmerge_table(table_id: int, request: Request, user: dict = Depends(STAFF)) -> dict:
    """Separa la mesa de la principal. La cuenta abierta, si hay, queda en la principal."""
    row = await request.app.state.pool.fetchrow(
        "UPDATE tables SET merged_into = NULL WHERE id = $1 AND merged_into IS NOT NULL RETURNING id", table_id
    )
    if row is None:
        raise HTTPException(status_code=409, detail="La mesa no esta unida a otra.")
    return {"ok": True}


@router.post("/tables/{table_id}/open")
async def open_table(table_id: int, request: Request, user: dict = Depends(STAFF)) -> dict:
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            table_id = await services.resolve_table(conn, table_id)
            if table_id is None:
                raise HTTPException(status_code=404, detail="Mesa no encontrada.")
            order_id = await services.get_or_open_order(conn, table_id, "camarero", user["id"])
    return {"pedido": order_id}


@router.post("/tables/{table_id}/orders", status_code=201)
async def take_order(table_id: int, body: OrderIn, request: Request, user: dict = Depends(STAFF)) -> dict:
    """Pedido tomado en la mesa: abre la cuenta si hace falta y va directo a cocina.

    Es idempotente por client_item_id: el dispositivo del camarero puede reenviar
    lo que le quedo en cola sin conexion y no se duplica nada.
    """
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            # Si la mesa esta unida a otra, el pedido va a la cuenta de la principal.
            table_id = await services.resolve_table(conn, table_id)
            if table_id is None:
                raise HTTPException(status_code=404, detail="Mesa no encontrada.")
            order_id = await services.get_or_open_order(conn, table_id, "camarero", user["id"])
            created = await services.add_items(
                conn,
                order_id,
                [item.model_dump() for item in body.items],
                status="pendiente",
                user_id=user["id"],
                opts=opts(request),
            )
    print_kitchen(request.app, created)
    return {"pedido": order_id, "items_nuevos": len(created)}


@router.get("/orders/{order_id}")
async def get_order(order_id: int, request: Request, user: dict = Depends(STAFF)) -> dict:
    pool = request.app.state.pool
    order = await pool.fetchrow(
        """
        SELECT o.id, o.status, o.total_cents, o.payment_method, o.closed_at, t.name AS mesa,
               o.invoice_id, o.invoice_number, o.invoice_cae
        FROM orders o JOIN tables t ON t.id = o.table_id
        WHERE o.id = $1
        """,
        order_id,
    )
    if order is None:
        raise HTTPException(status_code=404, detail="Pedido no encontrado.")
    items = await pool.fetch(
        """
        SELECT oi.id, p.name, oi.quantity, oi.unit_price_cents, oi.notes, oi.diet, oi.status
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
        "total_centavos": order["total_cents"],
        "medio_de_pago": order["payment_method"],
        "cerrada": order["closed_at"].isoformat() if order["closed_at"] else None,
        "factura": billing.saved(order),
        "items": [
            {
                "id": i["id"],
                "nombre": i["name"],
                "cantidad": i["quantity"],
                "precio_centavos": i["unit_price_cents"],
                "notas": i["notes"],
                "dieta": i["diet"],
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
                opts=opts(request),
            )
    return {"items_nuevos": len(created)}


@router.post("/orders/{order_id}/send")
async def send_to_kitchen(order_id: int, request: Request, user: dict = Depends(STAFF)) -> dict:
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        async with conn.transaction():
            await services.require_open_order(conn, order_id)
            sent = await services.send_drafts(conn, order_id, user["id"])
    print_kitchen(request.app, sent)
    return {"enviados": len(sent)}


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


@router.post("/orders/{order_id}/move")
async def move_order(order_id: int, body: MergeIn, request: Request, user: dict = Depends(STAFF)) -> dict:
    """Pasa la cuenta abierta a otra mesa (el cliente se cambio de lugar). La mesa de destino no puede tener cuenta."""
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            target = await services.resolve_table(conn, body.into)
            if target is None:
                raise HTTPException(status_code=404, detail="Mesa no encontrada.")
            current = await conn.fetchval("SELECT table_id FROM orders WHERE id = $1 AND status = 'abierta' FOR UPDATE", order_id)
            if current is None:
                raise HTTPException(status_code=404, detail="La cuenta no existe o ya esta cerrada.")
            if current == target:
                raise HTTPException(status_code=400, detail="La cuenta ya esta en esa mesa.")
            try:
                async with conn.transaction():
                    await conn.execute("UPDATE orders SET table_id = $2 WHERE id = $1", order_id, target)
            except asyncpg.UniqueViolationError:
                raise HTTPException(status_code=409, detail="Esa mesa ya tiene una cuenta abierta.")
    return {"mesa_id": target}


@router.post("/orders/{order_id}/close")
async def close(order_id: int, body: CloseIn, request: Request, user: dict = Depends(STAFF)) -> dict:
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        async with conn.transaction():
            await services.require_open_order(conn, order_id)
            total = await services.close_order(conn, order_id, body.payment_method, opts(request))
    # La cuenta ya quedo cerrada: si la factura falla (JZBill o ARCA caidos) queda pendiente y se reintenta del ticket.
    factura, error = None, None
    if billing.enabled(request.app.state.settings):
        try:
            factura = await billing.invoice_order(request.app, order_id)
        except billing.BillingError as e:
            error = str(e)
    return {"total_centavos": total, "factura": factura, "factura_error": error}


@router.post("/orders/{order_id}/invoice")
async def invoice(order_id: int, request: Request, user: dict = Depends(STAFF)) -> dict:
    """Factura una cuenta cerrada que quedo sin factura. Repetirlo no emite dos: JZBill reconoce la cuenta."""
    if not billing.enabled(request.app.state.settings):
        raise HTTPException(status_code=409, detail="La facturacion no esta configurada.")
    try:
        return {"factura": await billing.invoice_order(request.app, order_id)}
    except billing.BillingError as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.get("/orders/{order_id}/invoice.pdf")
async def invoice_pdf(order_id: int, request: Request, user: dict = Depends(STAFF)) -> Response:
    try:
        pdf = await billing.invoice_pdf(request.app, order_id)
    except billing.BillingError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="factura-{order_id}.pdf"'})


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
