"""Configuracion desde variables de entorno. Falla al arrancar si falta algo critico."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from ipaddress import IPv4Network, IPv6Network
from pathlib import Path
from typing import Mapping, Union

from jztech_core import parse_networks

_Network = Union[IPv4Network, IPv6Network]


@dataclass(frozen=True)
class Settings:
    database_url: str
    secret_key: str
    setup_token: str = ""
    trusted_proxies: list[_Network] = field(default_factory=list)
    cookie_secure: bool = True
    photos_dir: Path = Path("data/fotos")
    kitchen_printer: str = ""  # host:puerto de la impresora de cocina; vacio = no se imprime
    # Facturacion con JZBill (app/billing.py): direccion de JZBill y clave jzb_ creada en sus Integraciones.
    bill_url: str = ""
    bill_api_key: str = ""


def _as_bool(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env

    database_url = env.get("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("Falta DATABASE_URL.")

    secret_key = env.get("SECRET_KEY", "").strip()
    if len(secret_key) < 32:
        raise RuntimeError("SECRET_KEY debe tener al menos 32 caracteres.")

    kitchen_printer = env.get("KITCHEN_PRINTER", "").strip()
    if kitchen_printer and not kitchen_printer.rpartition(":")[2].isdigit():
        raise RuntimeError("KITCHEN_PRINTER debe ser host:puerto, por ejemplo 192.168.0.50:9100.")

    bill_url = env.get("BILL_URL", "").strip().rstrip("/")
    if bill_url and not bill_url.startswith(("http://", "https://")):
        raise RuntimeError("BILL_URL debe empezar con http:// o https://, por ejemplo http://bill:8000.")

    return Settings(
        bill_url=bill_url,
        bill_api_key=env.get("BILL_API_KEY", "").strip(),
        kitchen_printer=kitchen_printer,
        database_url=database_url,
        secret_key=secret_key,
        setup_token=env.get("SETUP_TOKEN", "").strip(),
        trusted_proxies=parse_networks(env.get("TRUSTED_PROXIES", "127.0.0.1/32,::1/128")),
        cookie_secure=_as_bool(env.get("COOKIE_SECURE", "1")),
        photos_dir=Path(env.get("PHOTOS_DIR", "").strip() or "data/fotos"),
    )
