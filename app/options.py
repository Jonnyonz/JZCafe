"""Opciones del local: lo que cambia segun como trabaja cada lugar.

Los valores por defecto estan en `Options`; lo que el administrador cambia se guarda en la tabla
`settings` (una fila por opcion). La app las lee al arrancar y las deja en `app.state.options`.
"""

from __future__ import annotations

import json
import logging
import unicodedata
from typing import Annotated, Any, Iterable

from fastapi import Request
from pydantic import BaseModel, Field, ValidationError, model_validator

log = logging.getLogger("jzcafe.options")

Nombre = Annotated[str, Field(min_length=1, max_length=30)]


class DietOption(BaseModel):
    nombre: Nombre
    # Si es true, el item tiene que llevar una aclaracion (por ejemplo, a que es la alergia).
    detalle: bool = False


class DiscountTier(BaseModel):
    dias: int = Field(ge=0, le=365)
    pct: int = Field(ge=0, le=100)


class Franja(BaseModel):
    """Horario en que se toman reservas por la pagina publica. `hasta` es el ultimo turno que se ofrece."""

    dia: int = Field(ge=0, le=6, description="0 = lunes ... 6 = domingo")
    desde: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    hasta: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")

    @model_validator(mode="after")
    def _orden(self) -> "Franja":
        if self.hasta < self.desde:
            raise ValueError("En un horario de reservas, 'hasta' no puede ser anterior a 'desde'.")
        return self


class Options(BaseModel):
    nombre_local: str = Field(default="JZCafe", min_length=1, max_length=60)
    moneda: str = Field(default="ARS", pattern=r"^[A-Z]{3}$")
    # Cocina: minutos de espera desde los que la comanda se pone ambar y roja.
    cocina_aviso_min: int = Field(default=8, ge=1, le=240)
    cocina_demora_min: int = Field(default=15, ge=1, le=240)
    # Reservas: cuanto ocupa una mesa cada reserva, con cuanta anticipacion se avisa en Mesas y
    # cuanto espera una reserva sin confirmar antes de vencer.
    reserva_turno_min: int = Field(default=90, ge=15, le=600)
    reserva_aviso_min: int = Field(default=180, ge=0, le=1440)
    reserva_espera_min: int = Field(default=30, ge=5, le=1440)
    # Reserva por la pagina publica (/reservar.html): apagada hasta que el local cargue sus horarios.
    reserva_online: bool = False
    reserva_horarios: list[Franja] = Field(default=[], max_length=28)
    reserva_intervalo_min: int = Field(default=30, ge=5, le=240)
    reserva_max_personas: int = Field(default=8, ge=1, le=50)
    reserva_dias_adelante: int = Field(default=30, ge=0, le=365)
    # Personas que la pagina publica acepta a la vez (reservas vigentes dentro del turno). 0 = los asientos de las mesas activas.
    reserva_cupo_personas: int = Field(default=0, ge=0, le=2000)
    # Direccion (por ejemplo, un webhook de n8n) que recibe un aviso cuando una reserva se crea, confirma o cancela.
    reserva_webhook_url: str = Field(default="", max_length=300, pattern=r"^(https?://\S+)?$")
    # Pedidos: unidades por producto y productos distintos por envio.
    max_cantidad: int = Field(default=20, ge=1, le=99)
    max_lineas: int = Field(default=20, ge=1, le=50)
    # Stock: con cuantos dias de anticipacion se avisa un vencimiento y que descuento se sugiere.
    vencimiento_aviso_dias: int = Field(default=7, ge=0, le=60)
    descuentos_vencimiento: list[DiscountTier] = Field(
        default=[DiscountTier(dias=0, pct=50), DiscountTier(dias=1, pct=40), DiscountTier(dias=3, pct=25), DiscountTier(dias=7, pct=10)],
        max_length=10,
    )
    dietas: list[DietOption] = Field(
        default=[DietOption(nombre="Sin TACC"), DietOption(nombre="Sin azúcar"), DietOption(nombre="Alergia", detalle=True)],
        max_length=12,
    )
    medios_de_pago: list[Nombre] = Field(
        default=["Efectivo", "Tarjeta", "Mercado Pago", "Transferencia"], min_length=1, max_length=12
    )

    @model_validator(mode="after")
    def _coherente(self) -> "Options":
        if self.cocina_demora_min < self.cocina_aviso_min:
            raise ValueError("En cocina, la demora no puede ser menor que el aviso.")
        for nombres, que in ((self.medios_de_pago, "medios de pago"), ([d.nombre for d in self.dietas], "restricciones")):
            if len({norm(n) for n in nombres}) != len(nombres):
                raise ValueError(f"Hay {que} repetidos.")
        return self


def norm(value: str) -> str:
    """Compara nombres sin importar mayusculas, acentos, espacios ni guiones ('sin_tacc' = 'Sin TACC')."""
    plain = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return "".join(c for c in plain.lower() if c.isalnum())


def canonical(value: str, choices: Iterable[str]) -> str | None:
    """El nombre tal como esta en las opciones, o None si no es ninguno."""
    wanted = norm(value)
    return next((c for c in choices if norm(c) == wanted), None)


# Lo que no viaja a las pantallas del personal: solo lo ve y lo edita el administrador.
PRIVATE = {"reserva_webhook_url"}


def opts(request: Request) -> Options:
    return request.app.state.options


async def load_options(pool: Any) -> Options:
    rows = await pool.fetch("SELECT key, value FROM settings")
    stored = {r["key"]: json.loads(r["value"]) for r in rows if r["key"] in Options.model_fields}
    try:
        return Options(**stored)
    except ValidationError:
        # Una opcion guardada que ya no valida no puede dejar el local sin sistema.
        log.warning("Opciones guardadas invalidas: se usan los valores por defecto.", exc_info=True)
        return Options()


async def save_options(pool: Any, options: Options) -> None:
    async with pool.acquire() as conn:
        async with conn.transaction():
            for key, value in options.model_dump().items():
                await conn.execute(
                    "INSERT INTO settings (key, value) VALUES ($1, $2::jsonb) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                    key,
                    json.dumps(value),
                )
