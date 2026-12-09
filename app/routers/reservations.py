"""Reservas: agenda que carga y maneja el personal (camarero y administrador).

Primera etapa: la reserva la anota el personal (por telefono, WhatsApp o en el local) y nace
confirmada. El modelo ya contempla la confirmacion por WhatsApp y el enlace de cancelacion
(migracion 003), que todavia no tienen rutas.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import date, datetime, time, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth import require_role
from app.domain import LOCAL_TZ, local_today

router = APIRouter(prefix="/api/staff/reservations", tags=["reservas"])
STAFF = require_role("camarero", "admin")

ACTIVE = ("pendiente", "confirmada")
# Cuanto ocupa una mesa cada reserva: dos reservas de la misma mesa no pueden estar mas cerca que esto.
# ponytail: valor fijo; pasarlo a configuracion si un local necesita otro turno.
TURN = timedelta(minutes=90)
PHONE = re.compile(r"^\+?[0-9]{8,15}$")


class ReservationIn(BaseModel):
    customer_name: str = Field(min_length=1, max_length=120)
    phone: str = Field(max_length=30)
    party_size: int = Field(ge=1, le=50)
    day: date
    at: time
    table_id: int | None = Field(default=None, ge=1)
    notes: str = Field(default="", max_length=300)


class ReservationPatch(BaseModel):
    customer_name: str | None = Field(default=None, min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=30)
    party_size: int | None = Field(default=None, ge=1, le=50)
    day: date | None = None
    at: time | None = None
    table_id: int | None = Field(default=None, ge=1)
    notes: str | None = Field(default=None, max_length=300)
    status: Literal["confirmada", "cancelada", "cumplida", "no_show"] | None = None


def _phone(value: str) -> str:
    """Deja solo el + y los digitos; el personal lo escribe con espacios y guiones."""
    clean = re.sub(r"[\s\-().]", "", value)
    if not PHONE.match(clean):
        raise HTTPException(status_code=400, detail="El telefono debe tener entre 8 y 15 digitos.")
    return clean


def _name(value: str) -> str:
    clean = value.strip()
    if not clean:
        raise HTTPException(status_code=400, detail="Falta el nombre.")
    return clean


async def _check_table(conn: Any, table_id: int, when: datetime, exclude_id: int | None) -> None:
    """La mesa existe y no tiene otra reserva vigente dentro del turno. Bloquea la mesa: dos altas a la vez no se pisan."""
    if await conn.fetchval("SELECT 1 FROM tables WHERE id = $1 AND active FOR UPDATE", table_id) is None:
        raise HTTPException(status_code=404, detail="Mesa no encontrada.")
    clash = await conn.fetchval(
        """
        SELECT reserved_for FROM reservations
        WHERE table_id = $1 AND status = ANY($2::text[]) AND id IS DISTINCT FROM $3
          AND reserved_for > $4::timestamptz - $5::interval AND reserved_for < $4::timestamptz + $5::interval
        ORDER BY reserved_for LIMIT 1
        """,
        table_id,
        list(ACTIVE),
        exclude_id,
        when,
        TURN,
    )
    if clash is not None:
        at = clash.astimezone(LOCAL_TZ).strftime("%H:%M")
        raise HTTPException(status_code=409, detail=f"Esa mesa ya tiene una reserva a las {at}.")


@router.get("")
async def agenda(request: Request, day: date | None = None, user: dict = Depends(STAFF)) -> dict:
    """Reservas de un dia (por defecto hoy, hora del local), en orden de horario."""
    day = day or local_today()
    start = datetime.combine(day, time.min, LOCAL_TZ)
    rows = await request.app.state.pool.fetch(
        """
        SELECT r.id, r.customer_name, r.phone, r.party_size, r.reserved_for, r.table_id, t.name AS mesa,
               r.status, r.notes
        FROM reservations r LEFT JOIN tables t ON t.id = r.table_id
        WHERE r.reserved_for >= $1 AND r.reserved_for < $2
        ORDER BY r.reserved_for, r.id
        """,
        start,
        start + timedelta(days=1),
    )
    return {
        "dia": day.isoformat(),
        "reservas": [
            {
                "id": r["id"],
                "nombre": r["customer_name"],
                "telefono": r["phone"],
                "personas": r["party_size"],
                "hora": r["reserved_for"].astimezone(LOCAL_TZ).strftime("%H:%M"),
                "mesa_id": r["table_id"],
                "mesa": r["mesa"],
                "estado": r["status"],
                "notas": r["notes"],
            }
            for r in rows
        ],
    }


@router.post("", status_code=201)
async def create(body: ReservationIn, request: Request, user: dict = Depends(STAFF)) -> dict:
    if body.day < local_today():
        raise HTTPException(status_code=400, detail="Esa fecha ya paso.")
    when = datetime.combine(body.day, body.at, LOCAL_TZ)
    name, phone = _name(body.customer_name), _phone(body.phone)
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            if body.table_id is not None:
                await _check_table(conn, body.table_id, when, None)
            new_id = await conn.fetchval(
                """
                INSERT INTO reservations
                    (customer_name, phone, party_size, reserved_for, table_id, status, hold_expires_at,
                     cancel_token_hash, notes)
                VALUES ($1, $2, $3, $4, $5, 'confirmada', $4, $6, $7)
                RETURNING id
                """,
                name,
                phone,
                body.party_size,
                when,
                body.table_id,
                # Todavia no hay enlace de cancelacion: el token se descarta y queda solo un hash unico.
                hashlib.sha256(secrets.token_bytes(32)).hexdigest(),
                body.notes.strip(),
            )
    return {"id": new_id}


@router.patch("/{reservation_id}")
async def update(reservation_id: int, body: ReservationPatch, request: Request, user: dict = Depends(STAFF)) -> dict:
    """Cambia datos, mesa o estado. Mandar table_id en null saca la mesa asignada."""
    sent = body.model_fields_set
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow("SELECT * FROM reservations WHERE id = $1 FOR UPDATE", reservation_id)
            if row is None:
                raise HTTPException(status_code=404, detail="Reserva no encontrada.")
            local = row["reserved_for"].astimezone(LOCAL_TZ)
            when = datetime.combine(body.day or local.date(), body.at or local.timetz().replace(tzinfo=None), LOCAL_TZ)
            table_id = body.table_id if "table_id" in sent else row["table_id"]
            status = body.status or row["status"]
            if table_id is not None and status in ACTIVE:
                await _check_table(conn, table_id, when, reservation_id)
            await conn.execute(
                """
                UPDATE reservations
                SET customer_name = $2, phone = $3, party_size = $4, reserved_for = $5, table_id = $6,
                    notes = $7, status = $8
                WHERE id = $1
                """,
                reservation_id,
                _name(body.customer_name) if body.customer_name is not None else row["customer_name"],
                _phone(body.phone) if body.phone is not None else row["phone"],
                body.party_size or row["party_size"],
                when,
                table_id,
                body.notes.strip() if body.notes is not None else row["notes"],
                status,
            )
    return {"ok": True}
