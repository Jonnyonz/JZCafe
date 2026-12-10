"""Facturacion: JZCafe le pide la factura de cada cuenta cerrada a JZBill (su API /api/v1).

JZBill es un modulo aparte (otro contenedor del mismo compose, o una instalacion propia): tiene los certificados
de ARCA, numera y guarda los comprobantes. JZCafe solo manda las lineas de la cuenta y guarda el numero y el CAE.
Se activa con BILL_URL y BILL_API_KEY; sin eso JZCafe funciona igual, sin facturar.

Cada cuenta viaja con una referencia propia: reintentar (corte de red, ARCA caido) nunca emite dos facturas.
Si JZBill no responde, la cuenta queda cerrada igual y la factura queda pendiente: se reintenta desde el ticket.
"""

from __future__ import annotations

import asyncio
import json
import logging
import urllib.error
import urllib.request
from typing import Any

from app.config import Settings

log = logging.getLogger("jzcafe.billing")

MAX_BODY = 8 * 1024 * 1024  # un PDF de comprobante pesa unos pocos KB
# ARCA puede tardar: JZBill espera su respuesta antes de contestar.
TIMEOUT = 60


class BillingError(Exception):
    """Mensaje ya apto para mostrar al personal."""


def enabled(settings: Settings) -> bool:
    return bool(settings.bill_url and settings.bill_api_key)


class _SinRedirigir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # una redireccion de JZBill se le devuelve al navegador tal cual (bill_proxy)


_opener = urllib.request.build_opener(_SinRedirigir)


def raw(settings: Settings, method: str, path: str, data: bytes | None, headers: dict) -> tuple[int, Any, bytes]:
    """Un pedido a JZBill tal cual: (codigo, cabeceras, cuerpo). Bloquea: llamar con asyncio.to_thread."""
    request = urllib.request.Request(settings.bill_url + path, data=data, method=method, headers=headers)
    try:
        with _opener.open(request, timeout=TIMEOUT) as response:
            return response.status, response.headers, response.read(MAX_BODY)
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read(MAX_BODY)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        log.warning("JZBill no responde (%s): %s", method, type(e).__name__)
        raise BillingError("No se pudo conectar con la facturación.")


def _request(settings: Settings, method: str, path: str, body: dict | None = None) -> tuple[int, bytes]:
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Authorization": f"Bearer {settings.bill_api_key}", "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    status, _, raw_body = raw(settings, method, "/api/v1" + path, data, headers)
    return status, raw_body


def _detail(raw: bytes) -> str:
    try:
        detail = json.loads(raw).get("detail")
    except (ValueError, AttributeError):
        return ""
    return detail[:300] if isinstance(detail, str) else ""


async def call(settings: Settings, method: str, path: str, body: dict | None = None) -> Any:
    status, raw = await asyncio.to_thread(_request, settings, method, path, body)
    if status == 401:
        raise BillingError("JZBill rechazó la clave de JZCafe: revisá BILL_API_KEY.")
    if status not in (200, 201):
        raise BillingError(_detail(raw) or f"La facturación respondió con un error ({status}).")
    return json.loads(raw)


def _money(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def saved(row: Any) -> dict | None:
    """La factura guardada en la cuenta (fila de orders), o None."""
    if row["invoice_id"] is None:
        return None
    return {"numero": row["invoice_number"], "cae": row["invoice_cae"]}


async def invoice_order(app: Any, order_id: int) -> dict | None:
    """Factura una cuenta cerrada y guarda numero y CAE. Devuelve la factura, o None si no hay nada que facturar
    (total cero). Si ya estaba facturada devuelve la guardada. Levanta BillingError si JZBill no pudo."""
    pool, settings = app.state.pool, app.state.settings
    order = await pool.fetchrow(
        "SELECT id, status, total_cents, opened_at, invoice_id, invoice_number, invoice_cae FROM orders WHERE id = $1",
        order_id,
    )
    if order is None or order["status"] != "cerrada":
        raise BillingError("La cuenta todavía está abierta.")
    if order["invoice_id"] is not None or not order["total_cents"]:
        return saved(order)
    items = await pool.fetch(
        """
        SELECT p.name, oi.quantity, oi.unit_price_cents
        FROM order_items oi JOIN products p ON p.id = oi.product_id
        WHERE oi.order_id = $1 AND oi.status <> 'anulada' AND oi.unit_price_cents > 0
        ORDER BY oi.id
        """,
        order_id,
    )
    invoice = await call(
        settings,
        "POST",
        "/comprobantes",
        {
            # Con la hora de apertura: una base de JZCafe nueva no choca con las facturas de la anterior.
            "referencia": f"cafe-{order_id}-{int(order['opened_at'].timestamp())}",
            "lineas": [
                {"descripcion": i["name"], "cantidad": str(i["quantity"]), "precio_unitario": _money(i["unit_price_cents"])}
                for i in items
            ],
        },
    )
    number = f"{invoice['nombre']} {invoice['punto_venta']:05d}-{invoice['numero']:08d}"
    await pool.execute(
        "UPDATE orders SET invoice_id = $2, invoice_number = $3, invoice_cae = $4 WHERE id = $1 AND invoice_id IS NULL",
        order_id,
        invoice["id"],
        number,
        invoice["cae"],
    )
    return {"numero": number, "cae": invoice["cae"]}


async def invoice_pdf(app: Any, order_id: int) -> bytes:
    invoice_id = await app.state.pool.fetchval("SELECT invoice_id FROM orders WHERE id = $1", order_id)
    if invoice_id is None:
        raise BillingError("Esa cuenta no tiene factura.")
    status, raw = await asyncio.to_thread(_request, app.state.settings, "GET", f"/comprobantes/{invoice_id}/pdf")
    if status != 200:
        raise BillingError(_detail(raw) or "No se pudo traer la factura.")
    return raw
