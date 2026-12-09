"""Pantalla de cocina: ve las comandas pendientes y las marca como listas."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from app.auth import require_role

router = APIRouter(prefix="/api/kitchen", tags=["cocina"])
KITCHEN = require_role("cocina", "admin")


@router.get("/items")
async def pending_items(request: Request, user: dict = Depends(KITCHEN)) -> list[dict]:
    rows = await request.app.state.pool.fetch(
        """
        SELECT oi.id, t.name AS mesa, p.name AS producto, oi.quantity, oi.notes, oi.sent_at
        FROM order_items oi
        JOIN orders o ON o.id = oi.order_id
        JOIN tables t ON t.id = o.table_id
        JOIN products p ON p.id = oi.product_id
        WHERE oi.status = 'pendiente'
        ORDER BY oi.sent_at, oi.id
        """
    )
    return [
        {
            "id": r["id"],
            "mesa": r["mesa"],
            "producto": r["producto"],
            "cantidad": r["quantity"],
            "notas": r["notes"],
            "enviado": r["sent_at"].isoformat() if r["sent_at"] else None,
        }
        for r in rows
    ]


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
