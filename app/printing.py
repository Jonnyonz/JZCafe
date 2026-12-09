"""Comanda de cocina en impresora termica por red (ESC/POS por TCP, normalmente puerto 9100).

Es opcional (KITCHEN_PRINTER=host:puerto). La pantalla de cocina muestra siempre lo mismo:
si la impresora esta apagada o sin papel, el pedido no se pierde, solo no sale el papel.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any, Sequence

from app.domain import DIET_LABELS, LOCAL_TZ

log = logging.getLogger("jzcafe.printing")

_INIT = b"\x1b@\x1bt\x02"  # reinicia y elige la pagina de codigos PC850 (acentos y enie)
_BIG = b"\x1d!\x11"
_NORMAL = b"\x1d!\x00"
_CUT = b"\n\n\n\n\x1dV\x00"


def _text(value: str) -> bytes:
    return value.encode("cp850", errors="replace")


def build_ticket(mesa: str, items: Sequence[tuple[int, str, str, Sequence[str]]], now: datetime) -> bytes:
    """items: (cantidad, producto, notas, restricciones)."""
    out = bytearray(_INIT + _BIG + _text(mesa) + b"\n" + _NORMAL)
    out += _text(now.strftime("%d/%m %H:%M")) + b"\n" + b"-" * 32 + b"\n"
    # Lo que comparte toda la comanda va una vez arriba; en cada renglon, solo lo propio del item.
    shared = [d for d in DIET_LABELS if len(items) > 1 and all(d in diet for *_, diet in items)]
    for d in shared:
        out += _BIG + _text(f"!! TODO: {DIET_LABELS[d]} !!") + b"\n" + _NORMAL
    for quantity, product, notes, diet in items:
        out += _BIG + _text(f"{quantity} x {product}") + b"\n"
        for d in (d for d in diet if d not in shared):
            out += _text(f"!! {DIET_LABELS[d]} !!") + b"\n"
        out += _NORMAL
        if notes:
            out += _text(f"   >> {notes}") + b"\n"
    return bytes(out + _CUT)


async def send_to_printer(target: str, data: bytes, timeout: float = 3.0) -> None:
    host, _, port = target.rpartition(":")
    _, writer = await asyncio.wait_for(asyncio.open_connection(host, int(port)), timeout)
    try:
        writer.write(data)
        await asyncio.wait_for(writer.drain(), timeout)
    finally:
        writer.close()


async def _print_items(app: Any, item_ids: list[int]) -> None:
    try:
        rows = await app.state.pool.fetch(
            """
            SELECT t.name AS mesa, p.name AS producto, oi.quantity, oi.notes, oi.diet
            FROM order_items oi
            JOIN orders o ON o.id = oi.order_id
            JOIN tables t ON t.id = o.table_id
            JOIN products p ON p.id = oi.product_id
            WHERE oi.id = ANY($1::bigint[])
            ORDER BY oi.id
            """,
            item_ids,
        )
        if rows:
            ticket = build_ticket(
                rows[0]["mesa"],
                [(r["quantity"], r["producto"], r["notes"], r["diet"]) for r in rows],
                datetime.now(LOCAL_TZ),
            )
            await send_to_printer(app.state.settings.kitchen_printer, ticket)
    except Exception:  # la impresora nunca tiene que voltear un pedido ya confirmado
        log.warning("No se pudo imprimir la comanda (items %s).", item_ids, exc_info=True)


def print_kitchen(app: Any, item_ids: list[int]) -> None:
    """Manda la comanda en segundo plano, despues de confirmar la transaccion. No bloquea al que pide."""
    if not item_ids or not app.state.settings.kitchen_printer:
        return
    task = asyncio.create_task(_print_items(app, item_ids))
    # asyncio solo guarda referencias debiles a las tareas: sin esto se podria perder a mitad de camino.
    app.state.print_tasks.add(task)
    task.add_done_callback(app.state.print_tasks.discard)
