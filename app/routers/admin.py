"""Panel de administracion: menu, recetas, stock con vencimientos, mesas, usuarios y reportes."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

import io
import secrets

import asyncpg
import segno
from fastapi import APIRouter, Depends, HTTPException, Request
from jztech_core import hash_password
from jztech_core.sessions import revoke_all_sessions_for_user
from pydantic import BaseModel, Field

from app.auth import require_role
from app.domain import local_today, suggested_discount
from app.routers import v1
from app.options import Options, opts, save_options
from app.security import hash_api_key, hash_table_token, image_extension, new_api_key, new_table_token

router = APIRouter(prefix="/api/admin", tags=["admin"])
ADMIN = require_role("admin")
MAX_PHOTO_BYTES = 2 * 1024 * 1024


class UserPatch(BaseModel):
    active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=200)


class TablePatch(BaseModel):
    active: bool | None = None
    name: str | None = Field(default=None, min_length=1, max_length=40)
    seats: int | None = Field(default=None, ge=1, le=99)


class ApiKeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    scope: Literal["lectura", "pedidos", "reservas"]


class QrIn(BaseModel):
    text: str = Field(min_length=1, max_length=300)


# --- Listados para la pantalla de administracion ---


@router.get("/categories")
async def list_categories(request: Request, user: dict = Depends(ADMIN)) -> list[dict]:
    rows = await request.app.state.pool.fetch("SELECT id, name, position FROM categories ORDER BY position, name")
    return [dict(r) for r in rows]


@router.get("/ingredients")
async def list_ingredients(request: Request, user: dict = Depends(ADMIN)) -> list[dict]:
    """Insumos con su stock total y los lotes que todavia tienen algo, en orden FEFO."""
    pool = request.app.state.pool
    ingredients = await pool.fetch("SELECT id, name, unit FROM ingredients ORDER BY name")
    lots = await pool.fetch(
        """
        SELECT id, ingredient_id, quantity, expires_on FROM stock_lots
        WHERE quantity > 0
        ORDER BY expires_on NULLS LAST, received_at, id
        """
    )
    by_ingredient: dict[int, list[dict]] = {}
    for lot in lots:
        by_ingredient.setdefault(lot["ingredient_id"], []).append(
            {
                "id": lot["id"],
                "quantity": float(lot["quantity"]),
                "expires_on": lot["expires_on"].isoformat() if lot["expires_on"] else None,
            }
        )
    return [
        {
            "id": i["id"],
            "name": i["name"],
            "unit": i["unit"],
            "stock": sum(lot["quantity"] for lot in by_ingredient.get(i["id"], [])),
            "lots": by_ingredient.get(i["id"], []),
        }
        for i in ingredients
    ]


@router.get("/products/{product_id}/recipe")
async def get_recipe(product_id: int, request: Request, user: dict = Depends(ADMIN)) -> list[dict]:
    rows = await request.app.state.pool.fetch(
        "SELECT ingredient_id, quantity FROM recipe_items WHERE product_id = $1 ORDER BY ingredient_id",
        product_id,
    )
    return [{"ingredient_id": r["ingredient_id"], "quantity": float(r["quantity"])} for r in rows]


@router.get("/tables")
async def list_tables(request: Request, user: dict = Depends(ADMIN)) -> list[dict]:
    rows = await request.app.state.pool.fetch("SELECT id, name, active, seats FROM tables ORDER BY name")
    return [dict(r) for r in rows]


@router.patch("/tables/{table_id}")
async def update_table(table_id: int, body: TablePatch, request: Request, user: dict = Depends(ADMIN)) -> dict:
    """Nombre, asientos y activa. Una mesa desactivada deja de aparecer, su QR deja de funcionar y se separa de las que tenia unidas."""
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            try:
                row = await conn.fetchrow(
                    """
                    UPDATE tables SET active = COALESCE($2, active), name = COALESCE($3, name), seats = COALESCE($4, seats),
                                      merged_into = CASE WHEN $2 IS FALSE THEN NULL ELSE merged_into END
                    WHERE id = $1 RETURNING id
                    """,
                    table_id,
                    body.active,
                    body.name,
                    body.seats,
                )
            except asyncpg.UniqueViolationError:
                raise HTTPException(status_code=409, detail="Ya existe una mesa con ese nombre.")
            if row is None:
                raise HTTPException(status_code=404, detail="Mesa no encontrada.")
            if body.active is False:
                await conn.execute("UPDATE tables SET merged_into = NULL WHERE merged_into = $1", table_id)
    return {"ok": True}


@router.get("/options")
async def get_options(request: Request, user: dict = Depends(ADMIN)) -> dict:
    return opts(request).model_dump()


@router.put("/options")
async def put_options(body: Options, request: Request, user: dict = Depends(ADMIN)) -> dict:
    """Reemplaza todas las opciones del local. Rigen desde el proximo pedido; lo ya cargado no cambia."""
    await save_options(request.app.state.pool, body)
    request.app.state.options = body
    return body.model_dump()


@router.get("/users")
async def list_users(request: Request, user: dict = Depends(ADMIN)) -> list[dict]:
    rows = await request.app.state.pool.fetch("SELECT id, username, role, active FROM users ORDER BY username")
    return [dict(r) for r in rows]


@router.patch("/users/{user_id}")
async def update_user(user_id: int, body: UserPatch, request: Request, user: dict = Depends(ADMIN)) -> dict:
    """Activar, desactivar o cambiar la clave. Nadie se desactiva a si mismo: siempre queda un administrador."""
    if user_id == user["id"] and body.active is False:
        raise HTTPException(status_code=400, detail="No podes desactivar tu propio usuario.")
    pool = request.app.state.pool
    row = await pool.fetchrow(
        """
        UPDATE users SET
            active        = COALESCE($2, active),
            password_hash = COALESCE($3, password_hash)
        WHERE id = $1
        RETURNING id
        """,
        user_id,
        body.active,
        hash_password(body.password) if body.password else None,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")
    if user_id != user["id"]:
        # Clave nueva o usuario desactivado: sus sesiones abiertas dejan de valer.
        await revoke_all_sessions_for_user(pool, str(user_id))
    return {"ok": True}


@router.put("/products/{product_id}/photo")
async def set_photo(product_id: int, request: Request, user: dict = Depends(ADMIN)) -> dict:
    """El cuerpo del pedido es el archivo. El tipo sale de sus primeros bytes y el nombre lo pone el servidor."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_PHOTO_BYTES:
            raise HTTPException(status_code=413, detail="La foto supera los 2 MB.")
    extension = image_extension(bytes(data[:12]))
    if extension is None:
        raise HTTPException(status_code=400, detail="Solo se aceptan fotos JPG, PNG o WebP.")

    pool = request.app.state.pool
    old = await pool.fetchrow("SELECT photo FROM products WHERE id = $1", product_id)
    if old is None:
        raise HTTPException(status_code=404, detail="Producto no encontrado.")
    directory = request.app.state.settings.photos_dir
    name = secrets.token_hex(16) + extension
    (directory / name).write_bytes(data)
    await pool.execute("UPDATE products SET photo = $2 WHERE id = $1", product_id, name)
    if old["photo"]:
        (directory / old["photo"]).unlink(missing_ok=True)
    return {"foto": f"/fotos/{name}"}


@router.post("/qr")
async def qr(body: QrIn, user: dict = Depends(ADMIN)) -> dict:
    """SVG del QR de un texto (la direccion de la mesa). Va por POST para que el token no quede en ningun log."""
    out = io.BytesIO()
    segno.make(body.text, error="m").save(out, kind="svg", scale=8, border=2, xmldecl=False, svgns=True, nl=False)
    return {"svg": out.getvalue().decode("utf-8")}


class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    position: int = Field(default=0, ge=0, le=999)


class ProductIn(BaseModel):
    category_id: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    price_cents: int = Field(ge=0, le=100_000_000)


class ProductPatch(BaseModel):
    category_id: int | None = Field(default=None, ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    price_cents: int | None = Field(default=None, ge=0, le=100_000_000)
    active: bool | None = None


class RecipeLine(BaseModel):
    ingredient_id: int = Field(ge=1)
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)


class RecipeIn(BaseModel):
    items: list[RecipeLine] = Field(max_length=50)


class IngredientIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    unit: Literal["g", "ml", "unidad"]


class LotIn(BaseModel):
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    expires_on: date | None = None


class WasteIn(BaseModel):
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)


class TableIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    seats: int = Field(default=4, ge=1, le=99)


class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=12, max_length=200)
    role: Literal["admin", "camarero", "cocina"]


@router.get("/products")
async def list_products(request: Request, user: dict = Depends(ADMIN)) -> list[dict]:
    rows = await request.app.state.pool.fetch(
        """
        SELECT p.id, p.name, p.description, p.price_cents, p.active, p.category_id, p.photo, c.name AS categoria
        FROM products p JOIN categories c ON c.id = p.category_id
        ORDER BY c.position, c.name, p.name
        """
    )
    return [dict(r) for r in rows]


@router.post("/categories", status_code=201)
async def create_category(body: CategoryIn, request: Request, user: dict = Depends(ADMIN)) -> dict:
    try:
        row = await request.app.state.pool.fetchrow(
            "INSERT INTO categories (name, position) VALUES ($1, $2) RETURNING id",
            body.name,
            body.position,
        )
    except asyncpg.UniqueViolationError:
        raise HTTPException(status_code=409, detail="La categoria ya existe.")
    return {"id": row["id"]}


@router.post("/products", status_code=201)
async def create_product(body: ProductIn, request: Request, user: dict = Depends(ADMIN)) -> dict:
    try:
        row = await request.app.state.pool.fetchrow(
            """
            INSERT INTO products (category_id, name, description, price_cents)
            VALUES ($1, $2, $3, $4) RETURNING id
            """,
            body.category_id,
            body.name,
            body.description,
            body.price_cents,
        )
    except asyncpg.ForeignKeyViolationError:
        raise HTTPException(status_code=400, detail="La categoria no existe.")
    return {"id": row["id"]}


@router.patch("/products/{product_id}")
async def update_product(product_id: int, body: ProductPatch, request: Request, user: dict = Depends(ADMIN)) -> dict:
    """Cambiar el precio no afecta los pedidos ya tomados: cada item guarda su precio."""
    row = await request.app.state.pool.fetchrow(
        """
        UPDATE products SET
            category_id = COALESCE($2, category_id),
            name        = COALESCE($3, name),
            description = COALESCE($4, description),
            price_cents = COALESCE($5, price_cents),
            active      = COALESCE($6, active)
        WHERE id = $1
        RETURNING id
        """,
        product_id,
        body.category_id,
        body.name,
        body.description,
        body.price_cents,
        body.active,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Producto no encontrado.")
    return {"ok": True}


@router.put("/products/{product_id}/recipe")
async def set_recipe(product_id: int, body: RecipeIn, request: Request, user: dict = Depends(ADMIN)) -> dict:
    pool = request.app.state.pool
    if not await pool.fetchval("SELECT 1 FROM products WHERE id = $1", product_id):
        raise HTTPException(status_code=404, detail="Producto no encontrado.")
    ingredient_ids = [line.ingredient_id for line in body.items]
    if len(set(ingredient_ids)) != len(ingredient_ids):
        raise HTTPException(status_code=400, detail="Un insumo aparece dos veces en la receta.")
    try:
        async with pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("DELETE FROM recipe_items WHERE product_id = $1", product_id)
                for line in body.items:
                    await conn.execute(
                        "INSERT INTO recipe_items (product_id, ingredient_id, quantity) VALUES ($1, $2, $3)",
                        product_id,
                        line.ingredient_id,
                        line.quantity,
                    )
    except asyncpg.ForeignKeyViolationError:
        raise HTTPException(status_code=400, detail="Algun insumo no existe.")
    return {"ok": True, "lineas": len(body.items)}


@router.post("/ingredients", status_code=201)
async def create_ingredient(body: IngredientIn, request: Request, user: dict = Depends(ADMIN)) -> dict:
    try:
        row = await request.app.state.pool.fetchrow(
            "INSERT INTO ingredients (name, unit) VALUES ($1, $2) RETURNING id",
            body.name,
            body.unit,
        )
    except asyncpg.UniqueViolationError:
        raise HTTPException(status_code=409, detail="El insumo ya existe.")
    return {"id": row["id"]}


@router.post("/ingredients/{ingredient_id}/lots", status_code=201)
async def receive_lot(ingredient_id: int, body: LotIn, request: Request, user: dict = Depends(ADMIN)) -> dict:
    """Ingreso de mercaderia: un lote con su vencimiento."""
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        async with conn.transaction():
            if not await conn.fetchval("SELECT 1 FROM ingredients WHERE id = $1", ingredient_id):
                raise HTTPException(status_code=404, detail="Insumo no encontrado.")
            lot = await conn.fetchrow(
                """
                INSERT INTO stock_lots (ingredient_id, quantity, expires_on)
                VALUES ($1, $2, $3) RETURNING id
                """,
                ingredient_id,
                body.quantity,
                body.expires_on,
            )
            await conn.execute(
                """
                INSERT INTO stock_movements (ingredient_id, lot_id, delta, reason, user_id)
                VALUES ($1, $2, $3, 'ingreso', $4)
                """,
                ingredient_id,
                lot["id"],
                body.quantity,
                user["id"],
            )
    return {"lote": lot["id"]}


@router.post("/lots/{lot_id}/waste")
async def waste(lot_id: int, body: WasteIn, request: Request, user: dict = Depends(ADMIN)) -> dict:
    """Merma: se saca del lote lo que se tiro o vencio."""
    pool = request.app.state.pool
    async with pool.acquire() as conn:
        async with conn.transaction():
            lot = await conn.fetchrow(
                "SELECT ingredient_id, quantity FROM stock_lots WHERE id = $1 FOR UPDATE",
                lot_id,
            )
            if lot is None:
                raise HTTPException(status_code=404, detail="Lote no encontrado.")
            if body.quantity > lot["quantity"]:
                raise HTTPException(status_code=400, detail="La merma supera lo que queda en el lote.")
            await conn.execute(
                "UPDATE stock_lots SET quantity = quantity - $1 WHERE id = $2",
                body.quantity,
                lot_id,
            )
            await conn.execute(
                """
                INSERT INTO stock_movements (ingredient_id, lot_id, delta, reason, user_id)
                VALUES ($1, $2, $3, 'merma', $4)
                """,
                lot["ingredient_id"],
                lot_id,
                -body.quantity,
                user["id"],
            )
    return {"ok": True}


@router.post("/tables", status_code=201)
async def create_table(body: TableIn, request: Request, user: dict = Depends(ADMIN)) -> dict:
    """Devuelve el token del QR una sola vez. Despues solo queda su hash."""
    token = new_table_token()
    try:
        row = await request.app.state.pool.fetchrow(
            "INSERT INTO tables (name, token_hash, seats) VALUES ($1, $2, $3) RETURNING id",
            body.name,
            hash_table_token(token),
            body.seats,
        )
    except asyncpg.UniqueViolationError:
        raise HTTPException(status_code=409, detail="Ya existe una mesa con ese nombre.")
    return {"id": row["id"], "nombre": body.name, "token_qr": token}


@router.post("/tables/{table_id}/rotate-token")
async def rotate_table_token(table_id: int, request: Request, user: dict = Depends(ADMIN)) -> dict:
    """Invalida el QR anterior de la mesa (por ejemplo, si una foto se filtro)."""
    token = new_table_token()
    row = await request.app.state.pool.fetchrow(
        "UPDATE tables SET token_hash = $2 WHERE id = $1 RETURNING id",
        table_id,
        hash_table_token(token),
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Mesa no encontrada.")
    return {"id": table_id, "token_qr": token}


@router.post("/users", status_code=201)
async def create_user(body: UserIn, request: Request, user: dict = Depends(ADMIN)) -> dict:
    try:
        row = await request.app.state.pool.fetchrow(
            "INSERT INTO users (username, password_hash, role) VALUES ($1, $2, $3) RETURNING id",
            body.username,
            hash_password(body.password),
            body.role,
        )
    except asyncpg.UniqueViolationError:
        raise HTTPException(status_code=409, detail="El usuario ya existe.")
    return {"id": row["id"]}


@router.get("/reports/top-products")
async def top_products(request: Request, days: int = 30, user: dict = Depends(ADMIN)) -> list[dict]:
    if not 1 <= days <= 365:
        raise HTTPException(status_code=400, detail="days debe estar entre 1 y 365.")
    rows = await request.app.state.pool.fetch(
        """
        SELECT p.name, SUM(oi.quantity)::int AS unidades,
               SUM(oi.quantity * oi.unit_price_cents)::int AS ingresos_centavos
        FROM order_items oi JOIN products p ON p.id = oi.product_id
        WHERE oi.status IN ('pendiente', 'lista', 'entregada')
          AND oi.created_at >= now() - make_interval(days => $1)
        GROUP BY p.id, p.name
        ORDER BY unidades DESC, p.name
        LIMIT 20
        """,
        days,
    )
    return [dict(r) for r in rows]


@router.get("/reports/sales")
async def sales(request: Request, desde: date | None = None, hasta: date | None = None, user: dict = Depends(ADMIN)) -> dict:
    """Ventas entre dos fechas: el mismo calculo que da la API (/api/v1/reportes/ventas)."""
    return await v1.ventas(request, desde, hasta)


@router.get("/reports/expiring")
async def expiring(request: Request, days: int | None = None, user: dict = Depends(ADMIN)) -> list[dict]:
    """Lotes que vencen en los proximos dias (por defecto, los de las opciones), con el descuento sugerido para moverlos."""
    o = opts(request)
    days = o.vencimiento_aviso_dias if days is None else days
    tiers = [(t.dias, t.pct) for t in o.descuentos_vencimiento]
    if not 0 <= days <= 60:
        raise HTTPException(status_code=400, detail="days debe estar entre 0 y 60.")
    today = local_today()
    rows = await request.app.state.pool.fetch(
        """
        SELECT sl.id AS lote, i.name AS insumo, sl.quantity, sl.expires_on
        FROM stock_lots sl JOIN ingredients i ON i.id = sl.ingredient_id
        WHERE sl.quantity > 0
          AND sl.expires_on IS NOT NULL
          AND sl.expires_on <= $1
        ORDER BY sl.expires_on, i.name
        """,
        today + timedelta(days=days),
    )
    return [
        {
            "lote": r["lote"],
            "insumo": r["insumo"],
            "cantidad": float(r["quantity"]),
            "vence": r["expires_on"].isoformat(),
            "descuento_sugerido_pct": suggested_discount(r["expires_on"], today, tiers),
        }
        for r in rows
    ]


@router.get("/api-keys")
async def list_api_keys(request: Request, user: dict = Depends(ADMIN)) -> list[dict]:
    rows = await request.app.state.pool.fetch(
        "SELECT id, name, hint, scope, created_at, last_used_at, revoked_at FROM api_keys ORDER BY revoked_at NULLS FIRST, id"
    )
    return [
        {
            "id": r["id"],
            "nombre": r["name"],
            "pista": r["hint"],
            "alcance": r["scope"],
            "creada": r["created_at"].isoformat(),
            "ultimo_uso": r["last_used_at"].isoformat() if r["last_used_at"] else None,
            "revocada": r["revoked_at"].isoformat() if r["revoked_at"] else None,
        }
        for r in rows
    ]


@router.post("/api-keys", status_code=201)
async def create_api_key(body: ApiKeyIn, request: Request, user: dict = Depends(ADMIN)) -> dict:
    """Devuelve la clave una sola vez. Despues solo queda su hash."""
    key = new_api_key()
    row = await request.app.state.pool.fetchrow(
        "INSERT INTO api_keys (name, key_hash, hint, scope, created_by) VALUES ($1, $2, $3, $4, $5) RETURNING id",
        body.name,
        hash_api_key(key),
        key[:8] + "…",
        body.scope,
        user["id"],
    )
    return {"id": row["id"], "nombre": body.name, "clave": key}


@router.post("/api-keys/{key_id}/revoke")
async def revoke_api_key(key_id: int, request: Request, user: dict = Depends(ADMIN)) -> dict:
    row = await request.app.state.pool.fetchrow(
        "UPDATE api_keys SET revoked_at = now() WHERE id = $1 AND revoked_at IS NULL RETURNING id", key_id
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Clave no encontrada o ya revocada.")
    return {"ok": True}
