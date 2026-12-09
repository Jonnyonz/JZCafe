"""Pantalla de cocina: ve las comandas pendientes y las marca como listas."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from app.auth import require_role

router = APIRouter(prefix="/api/kitchen", tags=["cocina"])
KITCHEN = require_role("cocina", "admin")


@router.get("/items")
async def pending_items(request: Request, user: dict = Depends(KITCHEN)) -> list[dict]:
    """Items de las comandas que todavia tienen algo pendiente, de la mas vieja a la mas nueva.

    Una comanda es un envio: los items de una misma cuenta con el mismo sent_at (now() es fijo dentro
    de la transaccion que los manda). Los items ya listos de una comanda incompleta siguen viniendo,
    para que la tarjeta se vea entera hasta que salga todo.
    """
    rows = await request.app.state.pool.fetch(
        """
        WITH enviados AS (
            SELECT oi.id, oi.order_id, oi.product_id, oi.quantity, oi.notes, oi.diet, oi.status, oi.sent_at,
                   dense_rank() OVER (PARTITION BY oi.order_id ORDER BY oi.sent_at) AS tanda,
                   bool_or(oi.status = 'pendiente') OVER (PARTITION BY oi.order_id, oi.sent_at) AS incompleta
            FROM order_items oi
            WHERE oi.sent_at IS NOT NULL
              AND oi.order_id IN (SELECT order_id FROM order_items WHERE status = 'pendiente')
        )
        SELECT e.id, e.order_id, e.tanda, t.name AS mesa, p.name AS producto, e.quantity, e.notes, e.diet,
               e.status, e.sent_at
        FROM enviados e
        JOIN orders o ON o.id = e.order_id
        JOIN tables t ON t.id = o.table_id
        JOIN products p ON p.id = e.product_id
        WHERE e.incompleta AND e.status <> 'anulada'
        ORDER BY e.sent_at, e.id
        """
    )
    return [
        {
            "id": r["id"],
            "pedido": r["order_id"],
            "tanda": r["tanda"],
            "mesa": r["mesa"],
            "producto": r["producto"],
            "cantidad": r["quantity"],
            "notas": r["notes"],
            "dieta": r["diet"],
            "estado": r["status"],
            "enviado": r["sent_at"].isoformat(),
        }
        for r in rows
    ]


@router.post("/items/{item_id}/ready-all")
async def mark_comanda_ready(item_id: int, request: Request, user: dict = Depends(KITCHEN)) -> dict:
    """Marca como listo todo lo pendiente de la comanda (el envio) a la que pertenece el item."""
    done = await request.app.state.pool.fetch(
        """
        UPDATE order_items SET status = 'lista', ready_at = now()
        WHERE status = 'pendiente'
          AND (order_id, sent_at) = (SELECT order_id, sent_at FROM order_items WHERE id = $1)
        RETURNING id
        """,
        item_id,
    )
    return {"listos": len(done)}


@router.post("/items/{item_id}/ready")
async def mark_ready(item_id: int, request: Request, user: dict = Depends(KITCHEN)) -> dict:
    updated = await request.app.state.pool.fetchrow(
        """
        UPDATE order_items SET status = 'lista', ready_at = now()
        WHERE id = $1 AND status = 'pendiente'
        RETURNING id
        """,
        item_id,
    )
    if updated is None:
        raise HTTPException(status_code=409, detail="El item no esta pendiente en cocina.")
    return {"ok": True}
