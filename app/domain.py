"""Logica de negocio pura de JZCafe: sin base de datos ni HTTP.

Todo lo que decide precios, descuentos de stock y ofertas vive aca, asi se prueba
sin levantar nada (ver tests/test_domain.py).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Iterable, Literal
from zoneinfo import ZoneInfo

MAX_QTY_PER_ITEM = 20
MAX_ITEMS_PER_REQUEST = 20
# Restricciones alimentarias que se pueden marcar en un item (la misma lista esta en la migracion 005).
Diet = Literal["sin_tacc", "sin_azucar", "alergia"]
DIET_LABELS = {"sin_tacc": "SIN TACC", "sin_azucar": "SIN AZUCAR", "alergia": "ALERGIA"}
# El local opera en hora argentina; el servidor puede estar en UTC.
LOCAL_TZ = ZoneInfo("America/Argentina/Buenos_Aires")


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


def suggested_discount(expires_on: date | None, today: date) -> int:
    """Descuento sugerido (%) para un lote que esta por vencer.

    Valores por defecto, pensados para revisar con el cliente. El administrador
    decide si los aplica; el sistema solo los sugiere.
    """
    if expires_on is None:
        return 0
    days_left = (expires_on - today).days
    if days_left <= 0:
        return 50
    if days_left <= 1:
        return 40
    if days_left <= 3:
        return 25
    if days_left <= 7:
        return 10
    return 0
