"""Logica de negocio pura de JZCafe: sin base de datos ni HTTP.

Todo lo que decide precios, descuentos de stock y ofertas vive aca, asi se prueba
sin levantar nada (ver tests/test_domain.py).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
import os
from typing import Iterable, Sequence
from zoneinfo import ZoneInfo

# Techos que no se pueden pasar por configuracion; el limite de cada local esta en las opciones (app/options.py).
MAX_QTY_PER_ITEM = 99
MAX_ITEMS_PER_REQUEST = 50
# Hora del local (variable TIMEZONE); el servidor puede estar en UTC.
LOCAL_TZ = ZoneInfo(os.environ.get("TIMEZONE", "").strip() or "America/Argentina/Buenos_Aires")


def local_today() -> date:
    return datetime.now(LOCAL_TZ).date()


@dataclass(frozen=True)
class Lot:
    id: int
    quantity: Decimal
    expires_on: date | None
    received_at: datetime


def fefo_key(lot: Lot) -> tuple:
    """Primero vence primero sale; sin vencimiento al final; desempate por llegada."""
    return (lot.expires_on is None, lot.expires_on or date.max, lot.received_at, lot.id)


def allocate_fefo(lots: Iterable[Lot], needed: Decimal) -> tuple[list[tuple[int, Decimal]], Decimal]:
    """Reparte la cantidad necesaria entre los lotes en orden FEFO.

    Devuelve (asignaciones, faltante). El faltante no es un error: en un local, la
    venta no se frena por falta de stock cargado; se registra aparte para corregir.
    """
    needed = Decimal(needed)
    if needed <= 0:
        raise ValueError("La cantidad a descontar debe ser positiva.")
    remaining = needed
    allocations: list[tuple[int, Decimal]] = []
    for lot in sorted(lots, key=fefo_key):
        if remaining <= 0:
            break
        if lot.quantity <= 0:
            continue
        take = min(lot.quantity, remaining)
        allocations.append((lot.id, take))
        remaining -= take
    return allocations, remaining


def line_total_cents(unit_price_cents: int, quantity: int) -> int:
    if unit_price_cents < 0:
        raise ValueError("El precio no puede ser negativo.")
    if not 1 <= quantity <= MAX_QTY_PER_ITEM:
        raise ValueError(f"La cantidad debe estar entre 1 y {MAX_QTY_PER_ITEM}.")
    return unit_price_cents * quantity


def suggested_discount(expires_on: date | None, today: date, tiers: Sequence[tuple[int, int]]) -> int:
    """Descuento sugerido (%) para un lote que esta por vencer.

    tiers: pares (dias que faltan, descuento). Vale el del primer escalon que alcanza, del mas
    urgente al menos urgente; un lote ya vencido cuenta como 0 dias. El administrador decide si
    lo aplica: el sistema solo lo sugiere.
    """
    if expires_on is None:
        return 0
    days_left = max((expires_on - today).days, 0)
    return next((pct for days, pct in sorted(tiers) if days_left <= days), 0)
