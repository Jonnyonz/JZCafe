"""API para integraciones: bot de WhatsApp, tableros y otros sistemas de la Suite.

Sin sesion ni CSRF: cada llamada lleva `Authorization: Bearer jzc_...`. De la clave solo se guarda
el hash. Alcances: 'lectura' (solo consultas) y 'pedidos' (ademas crea pedidos).
Los errores salen como {"detail": "..."}; los importes, en centavos.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from app import services
from app.domain import LOCAL_TZ, MAX_ITEMS_PER_REQUEST, MAX_QTY_PER_ITEM, local_today
from app.options import opts
from app.printing import print_kitchen
from app.routers import reservations as res
from app.security import API_KEY_PREFIX, hash_api_key

bearer = HTTPBearer(auto_error=False, scheme_name="ClaveDeAPI", description="Clave generada en Administración, pestaña API.")


async def api_key(request: Request, cred: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict:
    """Valida la clave Bearer. Toda ruta de /api/v1 pasa por aca."""
    row = None
    if cred and cred.credentials.startswith(API_KEY_PREFIX) and len(cred.credentials) <= 100:
        row = await request.app.state.pool.fetchrow(
            "UPDATE api_keys SET last_used_at = now() WHERE key_hash = $1 AND revoked_at IS NULL RETURNING id, scope",
            hash_api_key(cred.credentials),
        )
    if row is None:
        raise HTTPException(status_code=401, detail="Clave de API invalida.", headers={"WWW-Authenticate": "Bearer"})
    if not request.app.state.api_limiter.hit(str(row["id"])):
        raise HTTPException(status_code=429, detail="Demasiadas llamadas. Espera un momento.")
    return dict(row)


async def can_order(key: dict = Depends(api_key)) -> dict:
    if key["scope"] != "pedidos":
        raise HTTPException(status_code=403, detail="Esta clave no puede crear pedidos.")
    return key


async def can_reserve(key: dict = Depends(api_key)) -> dict:
    if key["scope"] != "reservas":
        raise HTTPException(status_code=403, detail="Esta clave no puede manejar reservas.")
    return key


router = APIRouter(prefix="/api/v1", tags=["api"], dependencies=[Depends(api_key)])


class Producto(BaseModel):
    id: int
    nombre: str
    descripcion: str
    precio_centavos: int
    foto: str | None = Field(description="Ruta de la foto en este servidor, o null.")


class Categoria(BaseModel):
    id: int
    nombre: str
    productos: list[Producto]


class Mesa(BaseModel):
    id: int
    nombre: str
    asientos: int
    unida_a: int | None = Field(description="Id de la mesa principal si esta unida a otra: comparten la cuenta.")
    pedido_abierto: int | None = Field(description="Id de la cuenta abierta de la mesa, o null si esta libre.")


EstadoItem = Literal["borrador", "pendiente", "lista", "entregada", "anulada"]


class Item(BaseModel):
    id: int
    producto_id: int
    nombre: str
    cantidad: int
    precio_centavos: int
    notas: str
    dieta: list[str]
    estado: EstadoItem


class Pedido(BaseModel):
    id: int
    mesa_id: int
    mesa: str
    estado: Literal["abierta", "cerrada"]
    origen: Literal["qr", "camarero", "api"]
    abierto: datetime
    cerrado: datetime | None
    medio_de_pago: str | None
    total_centavos: int = Field(description="Sin los items anulados. En una cuenta abierta es el total hasta ahora.")


class PedidoDetalle(Pedido):
    items: list[Item]


class Pedidos(BaseModel):
    pedidos: list[Pedido]
    siguiente: int | None = Field(description="Pasar como `after` para la pagina siguiente; null si no hay mas.")


class ItemNuevo(BaseModel):
    client_item_id: UUID = Field(description="UUID generado por quien llama. Reenviar el mismo no duplica el item.")
    product_id: int = Field(ge=1)
    quantity: int = Field(ge=1, le=MAX_QTY_PER_ITEM)
    notes: str = Field(default="", max_length=200)
    diet: list[Annotated[str, Field(min_length=1, max_length=30)]] = Field(
        default_factory=list, max_length=12,
        description="Restricciones alimentarias del item, por nombre (las del local estan en Administración, Configuración). "
        "Las que piden detalle exigen `notes`.")


class PedidoNuevo(BaseModel):
    items: list[ItemNuevo] = Field(min_length=1, max_length=MAX_ITEMS_PER_REQUEST)


class PedidoCreado(BaseModel):
    pedido: int
    items_nuevos: int = Field(description="0 si todos los items ya habian entrado antes (reenvio).")


class Comanda(BaseModel):
    id: int
    pedido: int
    mesa: str
    producto: str
    cantidad: int
    notas: str
    dieta: list[str]
    enviado: datetime


class Reserva(BaseModel):
    id: int
    nombre: str
    telefono: str
    personas: int
    cuando: datetime
    mesa_id: int | None
    mesa: str | None
    estado: Literal["pendiente", "confirmada", "cancelada", "cumplida", "no_show", "vencida"]
    notas: str
    vence: datetime | None = Field(description="Solo en una reserva pendiente: hasta cuando se la puede confirmar.")


class ReservaCreada(Reserva):
    cancelar: str = Field(description="Ruta del enlace para que el cliente cancele (anteponer el dominio). No se vuelve a mostrar.")


class ReservaNueva(res.ReservationIn):
    confirmed: bool = Field(
        default=False,
        description="false: queda pendiente y vence sola si no se confirma a tiempo. true: nace confirmada.")


class Insumo(BaseModel):
    id: int
    nombre: str
    unidad: str
    stock: float
    proximo_vencimiento: date | None


class VentaPorMedio(BaseModel):
    medio_de_pago: str
    cuentas: int
    total_centavos: int


class VentaPorProducto(BaseModel):
    producto_id: int
    nombre: str
    unidades: int
    total_centavos: int


class VentaPorDia(BaseModel):
    dia: date
    cuentas: int
    total_centavos: int


class Ventas(BaseModel):
    desde: date
    hasta: date
    cuentas: int
    total_centavos: int
    por_dia: list[VentaPorDia]
    por_medio_de_pago: list[VentaPorMedio]
    por_producto: list[VentaPorProducto]


# Total de la cuenta: el que quedo fijado al cerrar o, si sigue abierta, la suma de lo no anulado.
_ORDER_SQL = """
    SELECT o.id, o.table_id AS mesa_id, t.name AS mesa, o.status AS estado, o.source AS origen,
           o.opened_at AS abierto, o.closed_at AS cerrado, o.payment_method AS medio_de_pago,
           COALESCE(o.total_cents, (
               SELECT COALESCE(SUM(quantity * unit_price_cents), 0) FROM order_items
               WHERE order_id = o.id AND status <> 'anulada'
           ))::int AS total_centavos
    FROM orders o JOIN tables t ON t.id = o.table_id
"""


@router.get("/menu", response_model=list[Categoria])
async def menu(request: Request) -> list[dict]:
    """Productos visibles, agrupados por categoria en el orden del menu."""
    rows = await request.app.state.pool.fetch(
        """
        SELECT c.id AS cat_id, c.name AS cat_name, p.id, p.name, p.description, p.price_cents, p.photo
        FROM products p JOIN categories c ON c.id = p.category_id
        WHERE p.active
        ORDER BY c.position, c.name, p.name
        """
    )
    categorias: dict[int, dict] = {}
    for r in rows:
        bucket = categorias.setdefault(r["cat_id"], {"id": r["cat_id"], "nombre": r["cat_name"], "productos": []})
        bucket["productos"].append(
            {
                "id": r["id"],
                "nombre": r["name"],
                "descripcion": r["description"],
                "precio_centavos": r["price_cents"],
                "foto": f"/fotos/{r['photo']}" if r["photo"] else None,
            }
        )
    return list(categorias.values())


@router.get("/mesas", response_model=list[Mesa])
async def mesas(request: Request) -> list[dict]:
    """Mesas activas y, si tienen, su cuenta abierta."""
    rows = await request.app.state.pool.fetch(
        """
        SELECT t.id, t.name AS nombre, t.seats AS asientos, t.merged_into AS unida_a, o.id AS pedido_abierto
        FROM tables t LEFT JOIN orders o ON o.table_id = COALESCE(t.merged_into, t.id) AND o.status = 'abierta'
        WHERE t.active
        ORDER BY t.name
        """
    )
    return [dict(r) for r in rows]


@router.get("/pedidos", response_model=Pedidos)
async def pedidos(
    request: Request,
    estado: Literal["abierta", "cerrada"] | None = None,
    mesa: int | None = Query(default=None, ge=1, description="Id de la mesa."),
    after: int = Query(default=0, ge=0, description="Devuelve los pedidos con id mayor a este."),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict:
    """Cuentas, de la mas vieja a la mas nueva, paginadas por id."""
    rows = await request.app.state.pool.fetch(
        _ORDER_SQL
        + """
        WHERE o.id > $1 AND ($2::text IS NULL OR o.status = $2) AND ($3::bigint IS NULL OR o.table_id = $3)
        ORDER BY o.id LIMIT $4
        """,
        after,
        estado,
        mesa,
        limit,
    )
    return {"pedidos": [dict(r) for r in rows], "siguiente": rows[-1]["id"] if len(rows) == limit else None}


@router.get("/pedidos/{pedido_id}", response_model=PedidoDetalle)
async def pedido(pedido_id: int, request: Request) -> dict:
    pool = request.app.state.pool
    order = await pool.fetchrow(_ORDER_SQL + " WHERE o.id = $1", pedido_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Pedido no encontrado.")
    items = await pool.fetch(
        """
        SELECT oi.id, oi.product_id AS producto_id, p.name AS nombre, oi.quantity AS cantidad,
               oi.unit_price_cents AS precio_centavos, oi.notes AS notas, oi.diet AS dieta, oi.status AS estado
        FROM order_items oi JOIN products p ON p.id = oi.product_id
        WHERE oi.order_id = $1
        ORDER BY oi.id
        """,
        pedido_id,
    )
    return {**dict(order), "items": [dict(i) for i in items]}


@router.post("/mesas/{mesa_id}/pedidos", response_model=PedidoCreado, status_code=201)
async def crear_pedido(mesa_id: int, body: PedidoNuevo, request: Request, key: dict = Depends(can_order)) -> dict:
    """Manda items a cocina en la cuenta abierta de la mesa (la abre si no hay). Requiere una clave con alcance 'pedidos'.

    El precio lo fija el servidor. Es idempotente por `client_item_id`: ante un corte, reenviar lo mismo.
    """
    app = request.app
    async with app.state.pool.acquire() as conn:
        async with conn.transaction():
            mesa_id = await services.resolve_table(conn, mesa_id)
            if mesa_id is None:
                raise HTTPException(status_code=404, detail="Mesa no encontrada.")
            order_id = await services.get_or_open_order(conn, mesa_id, "api", None)
            created = await services.add_items(
                conn, order_id, [item.model_dump() for item in body.items], status="pendiente", user_id=None, opts=opts(request)
            )
    print_kitchen(app, created)
    return {"pedido": order_id, "items_nuevos": len(created)}


@router.get("/cocina", response_model=list[Comanda])
async def cocina(request: Request) -> list[dict]:
    """Items que cocina todavia no marco como listos, del mas viejo al mas nuevo."""
    rows = await request.app.state.pool.fetch(
        """
        SELECT oi.id, o.id AS pedido, t.name AS mesa, p.name AS producto, oi.quantity AS cantidad,
               oi.notes AS notas, oi.diet AS dieta, oi.sent_at AS enviado
        FROM order_items oi
        JOIN orders o ON o.id = oi.order_id
        JOIN tables t ON t.id = o.table_id
        JOIN products p ON p.id = oi.product_id
        WHERE oi.status = 'pendiente'
        ORDER BY oi.sent_at, oi.id
        """
    )
    return [dict(r) for r in rows]


@router.get("/reservas", response_model=list[Reserva])
async def reservas(
    request: Request,
    dia: date | None = Query(default=None, description="Por defecto, hoy (hora del local)."),
    telefono: str | None = Query(default=None, max_length=30, description="Solo las de este telefono."),
) -> list[dict]:
    """Reservas de un dia, en orden de horario. Las pendientes que vencieron figuran como `vencida`."""
    phone = res.clean_phone(telefono) if telefono else None
    return await res.list_reservations(request.app.state.pool, dia or local_today(), phone)


@router.post("/reservas", response_model=ReservaCreada, status_code=201)
async def crear_reserva(body: ReservaNueva, request: Request, key: dict = Depends(can_reserve)) -> dict:
    """Crea una reserva. Requiere una clave con alcance 'reservas'.

    `day` y `at` van en hora del local. Sin `table_id` queda sin mesa y la asigna el personal.
    Con mesa, responde 409 si esa mesa ya tiene otra reserva dentro del turno.
    """
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            created, cancel_path = await res.create_reservation(conn, opts(request), body, confirmed=body.confirmed)
    res.notify(request.app, "creada", created, source="api", cancel_path=cancel_path)
    return {**created, "cancelar": cancel_path}


async def _set_status(request: Request, reserva_id: int, status: str, allowed: tuple[str, ...]) -> dict:
    async with request.app.state.pool.acquire() as conn:
        async with conn.transaction():
            await res.expire_holds(conn)
            current = await conn.fetchval("SELECT status FROM reservations WHERE id = $1 FOR UPDATE", reserva_id)
            if current is None:
                raise HTTPException(status_code=404, detail="Reserva no encontrada.")
            if current not in allowed:
                raise HTTPException(status_code=409, detail=f"La reserva esta {current.replace('_', ' ')}.")
            changed, before = await res.change_reservation(conn, opts(request), reserva_id, res.ReservationPatch(status=status))
    res.notify_change(request.app, changed, before, source="api")
    return changed


@router.post("/reservas/{reserva_id}/confirmar", response_model=Reserva)
async def confirmar_reserva(reserva_id: int, request: Request, key: dict = Depends(can_reserve)) -> dict:
    """Confirma una reserva pendiente. Si ya vencio responde 409: hay que crearla de nuevo."""
    return await _set_status(request, reserva_id, "confirmada", ("pendiente", "confirmada"))


@router.post("/reservas/{reserva_id}/cancelar", response_model=Reserva)
async def cancelar_reserva(reserva_id: int, request: Request, key: dict = Depends(can_reserve)) -> dict:
    """Cancela una reserva pendiente o confirmada."""
    return await _set_status(request, reserva_id, "cancelada", ("pendiente", "confirmada", "cancelada"))


@router.get("/stock", response_model=list[Insumo])
async def stock(request: Request) -> list[dict]:
    """Stock total de cada insumo y la fecha del lote que vence primero."""
    rows = await request.app.state.pool.fetch(
        """
        SELECT i.id, i.name AS nombre, i.unit AS unidad, COALESCE(SUM(sl.quantity), 0)::float AS stock,
               MIN(sl.expires_on) AS proximo_vencimiento
        FROM ingredients i LEFT JOIN stock_lots sl ON sl.ingredient_id = i.id AND sl.quantity > 0
        GROUP BY i.id
        ORDER BY i.name
        """
    )
    return [dict(r) for r in rows]


@router.get("/reportes/ventas", response_model=Ventas)
async def ventas(
    request: Request,
    desde: date | None = Query(default=None, description="Por defecto, hoy."),
    hasta: date | None = Query(default=None, description="Por defecto, igual a `desde`."),
) -> dict:
    """Cuentas cerradas entre dos fechas (hora argentina, ambas incluidas; hasta 366 dias)."""
    desde = desde or local_today()
    hasta = hasta or desde
    if hasta < desde or (hasta - desde).days > 366:
        raise HTTPException(status_code=400, detail="Rango de fechas invalido (hasta 366 dias).")
    pool = request.app.state.pool
    cerradas = "o.status = 'cerrada' AND (o.closed_at AT TIME ZONE $3)::date BETWEEN $1 AND $2"
    args = (desde, hasta, LOCAL_TZ.key)
    medios = await pool.fetch(
        f"""
        SELECT o.payment_method AS medio_de_pago, COUNT(*)::int AS cuentas, SUM(o.total_cents)::int AS total_centavos
        FROM orders o WHERE {cerradas}
        GROUP BY o.payment_method ORDER BY total_centavos DESC, medio_de_pago
        """,
        *args,
    )
    dias = await pool.fetch(
        f"""
        SELECT (o.closed_at AT TIME ZONE $3)::date AS dia, COUNT(*)::int AS cuentas, SUM(o.total_cents)::int AS total_centavos
        FROM orders o WHERE {cerradas}
        GROUP BY 1 ORDER BY 1
        """,
        *args,
    )
    productos = await pool.fetch(
        f"""
        SELECT p.id AS producto_id, p.name AS nombre, SUM(oi.quantity)::int AS unidades,
               SUM(oi.quantity * oi.unit_price_cents)::int AS total_centavos
        FROM order_items oi JOIN orders o ON o.id = oi.order_id JOIN products p ON p.id = oi.product_id
        WHERE {cerradas} AND oi.status NOT IN ('anulada', 'borrador')
        GROUP BY p.id ORDER BY unidades DESC, nombre
        """,
        *args,
    )
    return {
        "desde": desde,
        "hasta": hasta,
        "cuentas": sum(m["cuentas"] for m in medios),
        "total_centavos": sum(m["total_centavos"] for m in medios),
        "por_dia": [dict(d) for d in dias],
        "por_medio_de_pago": [dict(m) for m in medios],
        "por_producto": [dict(p) for p in productos],
    }
