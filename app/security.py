"""Utilidades de seguridad propias de JZCafe (lo generico vive en jztech-core)."""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections import defaultdict, deque

API_KEY_PREFIX = "jzc_"


def new_api_key() -> str:
    return API_KEY_PREFIX + secrets.token_urlsafe(32)


def hash_api_key(key: str) -> str:
    # SHA-256 sin sal alcanza: la clave es aleatoria de 256 bits, no una contrasena elegida por alguien.
    return hashlib.sha256(key.encode()).hexdigest()


def new_table_token() -> str:
    """Token aleatorio para el QR de una mesa. Se muestra una sola vez."""
    return secrets.token_urlsafe(24)


def hash_table_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def image_extension(head: bytes) -> str | None:
    """Extension segun los primeros bytes del archivo. None si no es JPG, PNG ni WebP.

    No se confia en el nombre ni en el Content-Type que manda el navegador.
    """
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    return None


class RateLimiter:
    """Ventana deslizante en memoria. Pensado para un solo proceso (el VPS de la Suite).

    Si en el futuro hay varios procesos, este limite es por proceso y hay que
    moverlo a la base o al proxy.
    """

    def __init__(self, limit: int, window_seconds: float) -> None:
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str) -> bool:
        """True si la accion esta permitida; False si se excedio el limite."""
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] > self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            return True
