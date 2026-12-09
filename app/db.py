"""Pool de PostgreSQL y migraciones al arrancar."""

from __future__ import annotations

from pathlib import Path

import asyncpg
from jztech_core import apply_migrations

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


async def create_pool(database_url: str) -> asyncpg.Pool:
    return await asyncpg.create_pool(
        database_url,
        min_size=1,
        max_size=5,
        command_timeout=10,
    )


async def migrate(pool: asyncpg.Pool) -> list[int]:
    return await apply_migrations(pool, MIGRATIONS_DIR)
