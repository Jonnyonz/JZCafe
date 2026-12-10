"""Reservas: agenda que maneja el personal (camarero y administrador).

Las funciones de este modulo tambien las usa la API de integraciones (app/routers/v1.py), que es
por donde entra una reserva pedida por WhatsApp: nace 'pendiente', con un plazo para confirmarla.
Las que carga el personal nacen confirmadas.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import secrets
import urllib.request
from datetime import date, datetime, time, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth import require_role
from app.domain import LOCAL_TZ, local_today
from app.options import Options, opts

router = APIRouter(prefix="/api/staff/reservations", tags=["reservas"])
STAFF = require_role("camarero", "admin")

ACTIVE = ("pendiente", "confirmada")
log = logging.getLogger("jzcafe.reservas")


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def slots(o: Options, day: date) -> list[str]:
    """Horas ('HH:MM') que la pagina publica ofrece para ese dia: las de los horarios del local que todavia no pasaron."""
    now = datetime.now(LOCAL_TZ)
    out = set()
    for f in o.reserva_horarios:
        if f.dia != day.weekday():
            continue
        at = datetime.combine(day, time.fromisoformat(f.desde), LOCAL_TZ)
        last = datetime.combine(day, time.fromisoformat(f.hasta), LOCAL_TZ)
        while at <= last:
            if at > now:
                out.add(at.strftime("%H:%M"))
            at += timedelta(minutes=o.reserva_intervalo_min)
    return sorted(out)


async def free_slots(conn: Any, o: Options, day: date, party: int) -> list[str]:
    """Los turnos del dia donde todavia entran `party` personas: las reservas vigentes dentro del turno no superan el cupo."""
    hours = slots(o, day)
    if not hours:
        return []
    await expire_holds(conn)
    cap = o.reserva_cupo_personas or await conn.fetchval("SELECT COALESCE(SUM(seats), 0) FROM tables WHERE active")
    turn = timedelta(minutes=o.reserva_turno_min)
    start = datetime.combine(day, time.min, LOCAL_TZ)
    taken = await conn.fetch(
        "SELECT reserved_for, party_size FROM reservations WHERE status = ANY($1::text[]) AND reserved_for > $2 AND reserved_for < $3",
        list(ACTIVE),
        start - turn,
        start + timedelta(days=1) + turn,
    )
    out = []
    for hhmm in hours:
        at = datetime.combine(day, time.fromisoformat(hhmm), LOCAL_TZ)
        busy = sum(t["party_size"] for t in taken if abs(t["reserved_for"] - at) < turn)
        if busy + party <= cap:
            out.append(hhmm)
    return out


def _send(url: str, body: bytes) -> None:
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(request, timeout=5).close()
    except Exception:
        # El aviso es un extra: si el otro sistema no responde, la reserva ya quedo guardada igual.
        log.warning("No se pudo enviar el aviso de reserva.", exc_info=True)


def notify(app: Any, event: str, reserva: dict, *, source: str, cancel_path: str | None = None) -> None:
    """Avisa a la direccion de las opciones (si hay) sin frenar la respuesta. event: creada, confirmada o cancelada."""
    url = app.state.options.reserva_webhook_url
    if not url:
        return
    payload = {"evento": "reserva." + event, "origen": source, "reserva": reserva, "cancelar": cancel_path}
    body = json.dumps(payload, default=lambda v: v.isoformat()).encode()
    asyncio.get_running_loop().run_in_executor(None, _send, url, body)
PHONE = re.compile(r"^\+?[0-9]{8,15}$")

SELECT = """
    SELECT r.id, r.customer_name, r.phone, r.party_size, r.reserved_for, r.table_id, t.name AS mesa,
           r.status, r.notes, r.hold_expires_at
    FROM reservations r LEFT JOIN tables t ON t.id = r.table_id
"""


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


def clean_phone(value: str) -> str:
    """Deja solo el + y los digitos; se suele escribir con espacios y guiones."""
    clean = re.sub(r"[\s\-().]", "", value)
    if not PHONE.match(clean):
        raise HTTPException(status_code=400, detail="El telefono debe tener entre 8 y 15 digitos.")
    return clean


def _name(value: str) -> str:
    clean = value.strip()
    if not clean:
        raise HTTPException(status_code=400, detail="Falta el nombre.")
    return clean


def as_dict(r: Any) -> dict:
    return {
        "id": r["id"],
        "nombre": r["customer_name"],
        "telefono": r["phone"],
        "personas": r["party_size"],
        "cuando": r["reserved_for"],
        "dia": r["reserved_for"].astimezone(LOCAL_TZ).date().isoformat(),
        "hora": r["reserved_for"].astimezone(LOCAL_TZ).strftime("%H:%M"),
        "mesa_id": r["table_id"],
        "mesa": r["mesa"],
        "estado": r["status"],
        "notas": r["notes"],
        # Solo una reserva sin confirmar tiene plazo.
        "vence": r["hold_expires_at"] if r["status"] == "pendiente" else None,
    }


async def expire_holds(conn: Any) -> None:
    """Una reserva pendiente que nadie confirmo a tiempo deja de ocupar lugar. Se aplica al consultar: no hay tarea de fondo."""
    await conn.execute("UPDATE reservations SET status = 'vencida' WHERE status = 'pendiente' AND hold_expires_at < now()")


async def _check_table(conn: Any, o: Options, table_id: int, when: datetime, exclude_id: int | None) -> None:
    """La mesa existe y no tiene otra reserva vigente dentro del turno. Bloquea la mesa: dos altas a la vez no se pisan."""
    table = await conn.fetchrow("SELECT merged_into FROM tables WHERE id = $1 AND active FOR UPDATE", table_id)
    if table is None:
        raise HTTPException(status_code=404, detail="Mesa no encontrada.")
    if table["merged_into"] is not None:
        raise HTTPException(status_code=409, detail="Esa mesa esta unida a otra: reserva la principal.")
    await expire_holds(conn)
    turn = timedelta(minutes=o.reserva_turno_min)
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
        turn,
    )
    if clash is not None:
        at = clash.astimezone(LOCAL_TZ).strftime("%H:%M")
        raise HTTPException(status_code=409, detail=f"Esa mesa ya tiene una reserva a las {at}.")


async def list_reservations(pool: Any, day: date, phone: str | None = None) -> list[dict]:
    start = datetime.combine(day, time.min, LOCAL_TZ)
    async with pool.acquire() as conn:
        await expire_holds(conn)
        rows = await conn.fetch(
            SELECT + " WHERE r.reserved_for >= $1 AND r.reserved_for < $2 AND ($3::text IS NULL OR r.phone = $3)"
            " ORDER BY r.reserved_for, r.id",
            start,
            start + timedelta(days=1),
            phone,
        )
    return [as_dict(r) for r in rows]


async def create_reservation(conn: Any, o: Options, body: ReservationIn, *, confirmed: bool) -> tuple[dict, str]:
    """Dentro de una transaccion. Sin confirmar, queda 'pendiente' hasta que venza el plazo de las opciones.

    Devuelve la reserva y la ruta de su enlace de cancelacion (/r/<token>): el token no se guarda, solo su hash.
    """
    token = secrets.token_urlsafe(24)
    if body.day < local_today():
        raise HTTPException(status_code=400, detail="Esa fecha ya paso.")
    when = datetime.combine(body.day, body.at, LOCAL_TZ)
    name, phone = _name(body.customer_name), clean_phone(body.phone)
    if body.table_id is not None:
        await _check_table(conn, o, body.table_id, when, None)
    new_id = await conn.fetchval(
        """
        INSERT INTO reservations
            (customer_name, phone, party_size, reserved_for, table_id, status, hold_expires_at, cancel_token_hash, notes)
        VALUES ($1, $2, $3, $4, $5, $6, CASE WHEN $6 = 'pendiente' THEN now() + $7::interval ELSE $4 END, $8, $9)
        RETURNING id
        """,
        name,
        phone,
        body.party_size,
        when,
        body.table_id,
        "confirmada" if confirmed else "pendiente",
        timedelta(minutes=o.reserva_espera_min),
        token_hash(token),
        body.notes.strip(),
    )
    return as_dict(await conn.fetchrow(SELECT + " WHERE r.id = $1", new_id)), "/r/" + token


async def change_reservation(conn: Any, o: Options, reservation_id: int, body: ReservationPatch) -> tuple[dict, str]:
    """Dentro de una transaccion. Cambia datos, mesa o estado; table_id en null saca la mesa asignada.

    Devuelve la reserva y el estado que tenia antes.
    """
    sent = body.model_fields_set
    await expire_holds(conn)
    row = await conn.fetchrow("SELECT * FROM reservations WHERE id = $1 FOR UPDATE", reservation_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Reserva no encontrada.")
    local = row["reserved_for"].astimezone(LOCAL_TZ)
    when = datetime.combine(body.day or local.date(), body.at or local.timetz().replace(tzinfo=None), LOCAL_TZ)
    table_id = body.table_id if "table_id" in sent else row["table_id"]
    status = body.status or row["status"]
    if table_id is not None and status in ACTIVE:
        await _check_table(conn, o, table_id, when, reservation_id)
    await conn.execute(
        """
        UPDATE reservations
        SET customer_name = $2, phone = $3, party_size = $4, reserved_for = $5, table_id = $6, notes = $7, status = $8
        WHERE id = $1
        """,
        reservation_id,
        _name(body.customer_name) if body.customer_name is not None else row["customer_name"],
        clean_phone(body.phone) if body.phone is not None else row["phone"],
        body.party_size or row["party_size"],
        when,
        table_id,
        body.notes.strip() if body.notes is not None else row["notes"],
        status,
    )
    return as_dict(await conn.fetchrow(SELECT + " WHERE r.id = $1", reservation_id)), row["status"]


def notify_change(app: Any, reserva: dict, before: str, *, source: str) -> None:
    """Avisa solo si la reserva paso a confirmada o a cancelada."""
    if reserva["estado"] != before and reserva["estado"] in ("confirmada", "cancelada"):
        notify(app, reserva["estado"], reserva, source=source)


@router.get("/pending")
async def pending(request: Request, user: dict = Depends(STAFF)) -> list[dict]:
    """Reservas sin confirmar de cualquier dia, la mas proxima primero: son las que alguien tiene que mirar."""
    async with request.app.state.pool.acquire() as conn:
        await expire_holds(conn)
        rows = await conn.fetch(SELECT + " WHERE r.status = 'pendiente' ORDER BY r.reserved_for, r.id")
    return [as_dict(x) for x in rows]


@router.get("")
async def agenda(request: Request, day: date | None = None, user: dict = Depends(STAFF)) -> dict:
    """Reservas de un dia (por defecto hoy, hora del local), en orden de horario."""
    day = day or local_today()
    return {"dia": day.isoformat(), "reservas": await list_reservations(request.app.state.pool, day)}


@router.post("", status_code=201)
async def create(body: ReservationIn, request: Request, user: dict = Depends(STAFF)) -> dict:
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            created, cancel_path = await create_reservation(conn, opts(request), body, confirmed=True)
    notify(request.app, "creada", created, source="personal", cancel_path=cancel_path)
    return {"id": created["id"]}


@router.patch("/{reservation_id}")
async def update(reservation_id: int, body: ReservationPatch, request: Request, user: dict = Depends(STAFF)) -> dict:
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            changed, before = await change_reservation(conn, opts(request), reservation_id, body)
    notify_change(request.app, changed, before, source="personal")
    return {"ok": True}
