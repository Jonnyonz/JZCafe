"""Utilidades de seguridad propias de JZCafe (lo generico vive en jztech-core)."""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections import defaultdict, deque


def new_table_token() -> str:
    """Token aleatorio para el QR de una mesa. Se muestra una sola vez."""
    return secrets.token_urlsafe(24)


def hash_table_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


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
