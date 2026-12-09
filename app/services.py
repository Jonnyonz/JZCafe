"""Operaciones sobre la base que tocan varias tablas a la vez (stock, pedidos, cuentas).

Cada funcion recibe una conexion ya dentro de una transaccion: quien llama decide
el limite de la transaccion. Asi, un pedido y su descuento de stock se confirman
o se revierten juntos.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any, Iterable, Sequence

from fastapi import HTTPException

from app.domain import Lot, allocate_fefo

PAYMENT_METHODS = ("efectivo", "tarjeta", "mercadopago", "transferencia")
CONSUMING_REASONS = ("venta", "sin_stock_registrado")


async def get_or_open_order(conn: Any, table_id: int, source: str, user_id: int | None) -> int:
    """Devuelve la cuenta abierta de la mesa; si no hay, la abre.

    El indice unico parcial garantiza una sola cuenta abierta por mesa aunque
    dos dispositivos pidan a la vez.
    """
    row = await conn.fetchrow(
        "SELECT id FROM orders WHERE table_id = $1 AND status = 'abierta'",
        table_id,
    )
    if row is None:
        row = await conn.fetchrow(
            """
            INSERT INTO orders (table_id, status, source, opened_by)
            VALUES ($1, 'abierta', $2, $3)
            ON CONFLICT (table_id) WHERE status = 'abierta' DO NOTHING
            RETURNING id
            """,
            table_id,
            source,
            user_id,
        )
    if row is None:
        row = await conn.fetchrow(
            "SELECT id FROM orders WHERE table_id = $1 AND status = 'abierta'",
            table_id,
        )
    return row["id"]


async def require_open_order(conn: Any, order_id: int) -> None:
    row = await conn.fetchrow("SELECT status FROM orders WHERE id = $1 FOR UPDATE", order_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Pedido no encontrado.")
    if row["status"] != "abierta":
        raise HTTPException(status_code=409, detail="La cuenta ya esta cerrada.")


async def consume_for_item(conn: Any, item_id: int, product_id: int, quantity: int, user_id: int | None) -> None:
    """Descuenta los insumos de la receta del producto, en orden FEFO.

    Si un insumo no alcanza, la venta no se frena: el faltante se registra como
    'sin_stock_registrado' para corregirlo en el inventario.
    """
    recipe = await conn.fetch(
        "SELECT ingredient_id, quantity FROM recipe_items WHERE product_id = $1",
        product_id,
    )
    for item in recipe:
        needed: Decimal = item["quantity"] * quantity
        rows = await conn.fetch(
            """
            SELECT id, quantity, expires_on, received_at
            FROM stock_lots
            WHERE ingredient_id = $1 AND quantity > 0
            FOR UPDATE
            """,
            item["ingredient_id"],
        )
        lots = [
            Lot(id=r["id"], quantity=r["quantity"], expires_on=r["expires_on"], received_at=r["received_at"])
            for r in rows
        ]
        allocations, shortfall = allocate_fefo(lots, needed)
        for lot_id, take in allocations:
            await conn.execute("UPDATE stock_lots SET quantity = quantity - $1 WHERE id = $2", take, lot_id)
            await conn.execute(
                """
                INSERT INTO stock_movements (ingredient_id, lot_id, delta, reason, order_item_id, user_id)
                VALUES ($1, $2, $3, 'venta', $4, $5)
                """,
                item["ingredient_id"],
                lot_id,
                -take,
                item_id,
                user_id,
            )
        if shortfall > 0:
            await conn.execute(
                """
                INSERT INTO stock_movements (ingredient_id, lot_id, delta, reason, order_item_id, user_id)
                VALUES ($1, NULL, $2, 'sin_stock_registrado', $3, $4)
                """,
                item["ingredient_id"],
                -shortfall,
                item_id,
                user_id,
            )


async def revert_item_stock(conn: Any, item_id: int, user_id: int | None) -> None:
    """Devuelve al stock lo descontado por un item anulado."""
    moves = await conn.fetch(
        """
        SELECT ingredient_id, lot_id, delta FROM stock_movements
        WHERE order_item_id = $1 AND reason = ANY($2::text[])
        """,
        item_id,
        list(CONSUMING_REASONS),
    )
    for move in moves:
        await conn.execute(
            """
            INSERT INTO stock_movements (ingredient_id, lot_id, delta, reason, order_item_id, user_id)
            VALUES ($1, $2, $3, 'anulacion_venta', $4, $5)
            """,
            move["ingredient_id"],
            move["lot_id"],
            -move["delta"],
            item_id,
            user_id,
        )
        if move["lot_id"] is not None:
            await conn.execute(
                "UPDATE stock_lots SET quantity = quantity + $1 WHERE id = $2",
                -move["delta"],
                move["lot_id"],
            )


async def add_items(
    conn: Any,
    order_id: int,
    items: Iterable[dict[str, Any]],
    *,
    status: str,
    user_id: int | None,
) -> list[int]:
    """Agrega items a la cuenta. status='pendiente' los manda a cocina y descuenta stock.

    Un client_item_id ya existente se ignora: reenviar el mismo pedido no duplica nada.
    """
    created: list[int] = []
    for item in items:
        product = await conn.fetchrow(
            "SELECT id, price_cents FROM products WHERE id = $1 AND active",
            item["product_id"],
        )
        if product is None:
            raise HTTPException(status_code=400, detail="Producto no disponible.")

        diet = sorted(set(item.get("diet") or []))
        notes = item.get("notes", "")
        if "alergia" in diet and not notes.strip():
            raise HTTPException(status_code=400, detail="Indica a que es la alergia en la aclaracion.")

        client_item_id = item.get("client_item_id") or uuid.uuid4()
        row = await conn.fetchrow(
            """
            INSERT INTO order_items
                (client_item_id, order_id, product_id, quantity, unit_price_cents, notes, status, sent_at, diet)
            VALUES ($1, $2, $3, $4, $5, $6, $7,
                    CASE WHEN $7 = 'borrador' THEN NULL ELSE now() END, $8::text[])
            ON CONFLICT (client_item_id) DO NOTHING
            RETURNING id
            """,
            client_item_id,
            order_id,
            product["id"],
            item["quantity"],
            product["price_cents"],
            notes,
            status,
            diet,
        )
        if row is None:
            continue
        created.append(row["id"])
        if status == "pendiente":
            await consume_for_item(conn, row["id"], product["id"], item["quantity"], user_id)
    return created


async def send_drafts(conn: Any, order_id: int, user_id: int | None) -> list[int]:
    """Manda a cocina todos los borradores de la cuenta. Devuelve los ids de los items enviados."""
    drafts: Sequence[Any] = await conn.fetch(
        """
        SELECT id, product_id, quantity FROM order_items
        WHERE order_id = $1 AND status = 'borrador'
        ORDER BY id
        FOR UPDATE
        """,
        order_id,
    )
    for draft in drafts:
        await conn.execute(
            "UPDATE order_items SET status = 'pendiente', sent_at = now() WHERE id = $1",
            draft["id"],
        )
        await consume_for_item(conn, draft["id"], draft["product_id"], draft["quantity"], user_id)
    return [draft["id"] for draft in drafts]


async def close_order(conn: Any, order_id: int, payment_method: str) -> int:
    """Cierra la cuenta con el total calculado en el servidor. Devuelve el total en centavos."""
    if payment_method not in PAYMENT_METHODS:
        raise HTTPException(status_code=400, detail="Medio de pago no valido.")
    drafts = await conn.fetchval(
        "SELECT count(*) FROM order_items WHERE order_id = $1 AND status = 'borrador'",
        order_id,
    )
    if drafts:
        raise HTTPException(status_code=409, detail="Hay items sin enviar a cocina.")
    total = await conn.fetchval(
        """
        SELECT COALESCE(SUM(quantity * unit_price_cents), 0)::int
        FROM order_items WHERE order_id = $1 AND status <> 'anulada'
        """,
        order_id,
    )
    updated = await conn.fetchrow(
        """
        UPDATE orders
        SET status = 'cerrada', closed_at = now(), payment_method = $2, total_cents = $3
        WHERE id = $1 AND status = 'abierta'
        RETURNING id
        """,
        order_id,
        payment_method,
        total,
    )
    if updated is None:
        raise HTTPException(status_code=409, detail="La cuenta ya esta cerrada.")
    return total
