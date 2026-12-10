"""Pruebas de punta a punta contra PostgreSQL real.

Requieren TEST_DATABASE_URL apuntando a una base cuyo nombre contenga 'test'
(el fixture borra el esquema public antes de cada prueba).
"""

import asyncio
import os
import uuid
from datetime import timedelta

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.domain import local_today
from app.main import create_app
from app.security import RateLimiter

DB = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not DB, reason="Requiere TEST_DATABASE_URL")

SETUP_TOKEN = "token-de-configuracion-de-prueba-0123456789"
PASSWORD = "clave-de-prueba-muy-larga-2026"


async def _reset_schema():
    assert "test" in DB, "Por seguridad, TEST_DATABASE_URL debe apuntar a una base de prueba"
    conn = await asyncpg.connect(DB)
    try:
        await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    finally:
        await conn.close()


@pytest.fixture
def app():
    asyncio.run(_reset_schema())
    application = create_app(
        Settings(database_url=DB, secret_key="k" * 40, setup_token=SETUP_TOKEN, cookie_secure=False)
    )
    application.state.login_limiter = RateLimiter(limit=1000, window_seconds=900)
    application.state.order_limiter = RateLimiter(limit=1000, window_seconds=60)
    return application


@pytest.fixture
def admin(app):
    with TestClient(app) as client:
        r = client.post(
            "/api/setup",
            json={"setup_token": SETUP_TOKEN, "username": "admin", "password": PASSWORD},
        )
        assert r.status_code == 201, r.text
        login(client, "admin")
        yield client


def login(client, username):
    r = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return client


def csrf(client):
    return client.get("/api/auth/me").json()["csrf_token"]


def unsafe(client, method, path, **kwargs):
    headers = dict(kwargs.pop("headers", {}))
    headers["X-CSRF-Token"] = csrf(client)
    return client.request(method, path, headers=headers, **kwargs)


def new_user(admin, username, role):
    r = unsafe(admin, "POST", "/api/admin/users", json={"username": username, "password": PASSWORD, "role": role})
    assert r.status_code == 201, r.text


def as_user(client, username):
    """Cambia la sesion del mismo cliente (el pool de la app vive en un solo event loop)."""
    client.cookies.clear()
    return login(client, username)


def lot_qty(lot_id):
    """Cantidad actual de un lote, leida directo de la base (no depende de la sesion del cliente)."""

    async def _read():
        conn = await asyncpg.connect(DB)
        try:
            return float(await conn.fetchval("SELECT quantity FROM stock_lots WHERE id = $1", lot_id))
        finally:
            await conn.close()

    return asyncio.run(_read())


def anonymous(client):
    client.cookies.clear()
    return client


def test_setup_only_once_and_only_with_token(app):
    with TestClient(app) as client:
        assert client.get("/api/setup").json() == {"pendiente": True}
        bad = client.post(
            "/api/setup",
            json={"setup_token": "equivocado-xxxxxxxxxxxxxxxxxxxx", "username": "admin", "password": PASSWORD},
        )
        assert bad.status_code == 403
        ok = client.post(
            "/api/setup",
            json={"setup_token": SETUP_TOKEN, "username": "admin", "password": PASSWORD},
        )
        assert ok.status_code == 201
        again = client.post(
            "/api/setup",
            json={"setup_token": SETUP_TOKEN, "username": "otro", "password": PASSWORD},
        )
        assert again.status_code == 409
        assert client.get("/api/setup").json() == {"pendiente": False}


def test_protected_routes_need_session_and_csrf(admin):
    assert anonymous(admin).get("/api/staff/tables").status_code == 401
    as_user(admin, "admin")

    no_csrf = admin.post("/api/admin/categories", json={"name": "Bebidas"})
    assert no_csrf.status_code == 403

    ok = unsafe(admin, "POST", "/api/admin/categories", json={"name": "Bebidas"})
    assert ok.status_code == 201


def test_role_boundaries(admin):
    new_user(admin, "cocina1", "cocina")
    new_user(admin, "mozo1", "camarero")

    as_user(admin, "cocina1")
    assert admin.get("/api/staff/tables").status_code == 403
    assert admin.get("/api/kitchen/items").status_code == 200

    as_user(admin, "mozo1")
    assert admin.get("/api/kitchen/items").status_code == 403
    assert admin.get("/api/admin/products").status_code == 403
    assert admin.get("/api/staff/tables").status_code == 200


def test_full_cafe_flow_with_fefo_stock(admin):
    # Menu y stock.
    cat = unsafe(admin, "POST", "/api/admin/categories", json={"name": "Cafes", "position": 1}).json()["id"]
    prod = unsafe(
        admin,
        "POST",
        "/api/admin/products",
        json={"category_id": cat, "name": "Cortado", "description": "Cafe con leche", "price_cents": 150000},
    ).json()["id"]
    cafe = unsafe(admin, "POST", "/api/admin/ingredients", json={"name": "Cafe", "unit": "g"}).json()["id"]
    leche = unsafe(admin, "POST", "/api/admin/ingredients", json={"name": "Leche", "unit": "ml"}).json()["id"]
    recipe = unsafe(
        admin,
        "PUT",
        f"/api/admin/products/{prod}/recipe",
        json={"items": [{"ingredient_id": cafe, "quantity": 18}, {"ingredient_id": leche, "quantity": 120}]},
    )
    assert recipe.status_code == 200, recipe.text

    soon = (local_today() + timedelta(days=3)).isoformat()
    later = (local_today() + timedelta(days=90)).isoformat()
    lot_soon = unsafe(
        admin, "POST", f"/api/admin/ingredients/{cafe}/lots", json={"quantity": 500, "expires_on": soon}
    ).json()["lote"]
    lot_later = unsafe(
        admin, "POST", f"/api/admin/ingredients/{cafe}/lots", json={"quantity": 1000, "expires_on": later}
    ).json()["lote"]
    lot_milk = unsafe(admin, "POST", f"/api/admin/ingredients/{leche}/lots", json={"quantity": 200}).json()["lote"]

    # Mesa y QR (el token se muestra una sola vez).
    table = unsafe(admin, "POST", "/api/admin/tables", json={"name": "Mesa 1"}).json()
    token = table["token_qr"]
    table_id = table["id"]

    menu = admin.get(f"/api/public/tables/{token}/menu")
    assert menu.status_code == 200
    names = [p["nombre"] for c in menu.json()["categorias"] for p in c["productos"]]
    assert names == ["Cortado"]
    assert "precio_centavos" in menu.json()["categorias"][0]["productos"][0]

    # Pedido del cliente desde el QR.
    customer = admin  # las rutas publicas ignoran la cookie de sesion
    item_id = str(uuid.uuid4())
    payload = {"items": [{"client_item_id": item_id, "product_id": prod, "quantity": 2}]}
    r = customer.post(f"/api/public/tables/{token}/orders", json=payload)
    assert r.status_code == 201, r.text
    assert r.json()["items_nuevos"] == 1

    # FEFO: 36 g salen del lote que vence primero; 240 ml pasan del stock cargado (faltante registrado).
    expiring = unsafe(admin, "GET", "/api/admin/reports/expiring?days=7").json()
    lot_row = next(x for x in expiring if x["lote"] == lot_soon)
    assert lot_row["cantidad"] == 464
    assert lot_row["descuento_sugerido_pct"] == 25
    assert all(x["lote"] != lot_later for x in expiring)
    assert lot_qty(lot_milk) == 0  # 240 ml pedidos con 200 cargados: el faltante queda registrado, la venta no se frena

    # Reenviar el mismo pedido no descuenta dos veces.
    again = customer.post(f"/api/public/tables/{token}/orders", json=payload)
    assert again.status_code == 201
    assert again.json()["items_nuevos"] == 0
    assert lot_qty(lot_soon) == 464

    # Precio y total siempre del servidor: un precio falso del cliente no tiene efecto.
    forged = customer.post(
        f"/api/public/tables/{token}/orders",
        json={"items": [{"client_item_id": str(uuid.uuid4()), "product_id": prod, "quantity": 1, "precio": 1}]},
    )
    assert forged.status_code == 201
    assert lot_qty(lot_soon) == 446  # 464 - 18

    # Cocina ve las comandas; marcarlas lista exige sesion y CSRF.
    new_user(admin, "cocina1", "cocina")
    new_user(admin, "mozo1", "camarero")
    as_user(admin, "cocina1")

    pending = admin.get("/api/kitchen/items").json()
    assert len(pending) == 2
    first = pending[0]["id"]
    assert anonymous(admin).post(f"/api/kitchen/items/{first}/ready").status_code == 401
    as_user(admin, "cocina1")
    assert admin.post(f"/api/kitchen/items/{first}/ready").status_code == 403
    assert unsafe(admin, "POST", f"/api/kitchen/items/{first}/ready").status_code == 200

    # El camarero abre la mesa: queda la misma cuenta que abrio el cliente.
    as_user(admin, "mozo1")
    waiter = admin
    tables = waiter.get("/api/staff/tables").json()
    assert next(t for t in tables if t["id"] == table_id)["pedido"] is not None
    order_id = unsafe(waiter, "POST", f"/api/staff/tables/{table_id}/open").json()["pedido"]
    assert order_id == next(t for t in tables if t["id"] == table_id)["pedido"]

    # Borrador del camarero: no descuenta stock hasta enviarlo.
    draft = unsafe(waiter, "POST", f"/api/staff/orders/{order_id}/items", json={"product_id": prod, "quantity": 1})
    assert draft.status_code == 201
    assert lot_qty(lot_soon) == 446
    close_now = unsafe(waiter, "POST", f"/api/staff/orders/{order_id}/close", json={"payment_method": "efectivo"})
    assert close_now.status_code == 409, "no se puede cerrar con borradores sin enviar"

    draft_id = next(i["id"] for i in waiter.get(f"/api/staff/orders/{order_id}").json()["items"] if i["estado"] == "borrador")
    sent = unsafe(waiter, "POST", f"/api/staff/orders/{order_id}/send")
    assert sent.json()["enviados"] == 1
    assert lot_qty(lot_soon) == 428  # 446 - 18

    # Cancelar el item enviado devuelve el stock.
    assert unsafe(waiter, "POST", f"/api/staff/items/{draft_id}/cancel").status_code == 200
    assert lot_qty(lot_soon) == 446

    # Entrega: solo despues de lista.
    assert unsafe(waiter, "POST", f"/api/staff/items/{first}/delivered").status_code == 200
    detail = waiter.get(f"/api/staff/orders/{order_id}").json()
    customer_item = next(i for i in detail["items"] if i["id"] == first)
    assert customer_item["estado"] == "entregada"
    second = next(i["id"] for i in detail["items"] if i["estado"] == "pendiente")
    assert unsafe(waiter, "POST", f"/api/staff/items/{second}/delivered").status_code == 409

    # Cierre: total calculado en el servidor (2 + 1 unidades; el borrador anulado no suma).
    closed = unsafe(waiter, "POST", f"/api/staff/orders/{order_id}/close", json={"payment_method": "mercadopago"})
    assert closed.status_code == 200, closed.text
    assert closed.json()["total_centavos"] == 150000 * 3
    assert next(t for t in waiter.get("/api/staff/tables").json() if t["id"] == table_id)["pedido"] is None

    # Reportes: solo cuentan los items que llegaron a cocina.
    as_user(admin, "admin")
    top = unsafe(admin, "GET", "/api/admin/reports/top-products?days=30").json()
    assert top[0]["name"] == "Cortado"
    assert top[0]["unidades"] == 3
    assert top[0]["ingresos_centavos"] == 450000


def test_customer_cannot_use_unknown_product_or_token(admin):
    cat = unsafe(admin, "POST", "/api/admin/categories", json={"name": "Dulces"}).json()["id"]
    unsafe(admin, "POST", "/api/admin/products", json={"category_id": cat, "name": "Alfajor", "price_cents": 1000})
    token = unsafe(admin, "POST", "/api/admin/tables", json={"name": "Mesa 2"}).json()["token_qr"]
    customer = admin

    bad_product = customer.post(
        f"/api/public/tables/{token}/orders",
        json={"items": [{"client_item_id": str(uuid.uuid4()), "product_id": 99999, "quantity": 1}]},
    )
    assert bad_product.status_code == 400

    assert customer.get("/api/public/tables/token-inventado-de-largo-suficiente/menu").status_code == 404


def test_waste_cannot_exceed_lot(admin):
    cat = unsafe(admin, "POST", "/api/admin/categories", json={"name": "Panaderia"}).json()["id"]
    unsafe(admin, "POST", "/api/admin/products", json={"category_id": cat, "name": "Medialuna", "price_cents": 500})
    ing = unsafe(admin, "POST", "/api/admin/ingredients", json={"name": "Harina", "unit": "g"}).json()["id"]
    lot = unsafe(admin, "POST", f"/api/admin/ingredients/{ing}/lots", json={"quantity": 100}).json()["lote"]

    assert unsafe(admin, "POST", f"/api/admin/lots/{lot}/waste", json={"quantity": 30}).status_code == 200
    assert unsafe(admin, "POST", f"/api/admin/lots/{lot}/waste", json={"quantity": 500}).status_code == 400


def test_waiter_order_is_idempotent_and_closed_account_has_ticket_data(admin):
    cat = unsafe(admin, "POST", "/api/admin/categories", json={"name": "Cafeteria"}).json()["id"]
    prod = unsafe(
        admin, "POST", "/api/admin/products", json={"category_id": cat, "name": "Espresso", "price_cents": 900}
    ).json()["id"]
    mesa = unsafe(admin, "POST", "/api/admin/tables", json={"name": "Mesa 1"}).json()["id"]
    new_user(admin, "mozo", "camarero")
    mozo = as_user(admin, "mozo")

    # El mismo pedido reenviado (cola offline del camarero) no duplica items ni abre otra cuenta.
    payload = {"items": [{"client_item_id": str(uuid.uuid4()), "product_id": prod, "quantity": 2, "notes": "corto"}]}
    first = unsafe(mozo, "POST", f"/api/staff/tables/{mesa}/orders", json=payload)
    assert first.status_code == 201 and first.json()["items_nuevos"] == 1
    again = unsafe(mozo, "POST", f"/api/staff/tables/{mesa}/orders", json=payload)
    assert again.json() == {"pedido": first.json()["pedido"], "items_nuevos": 0}
    assert unsafe(mozo, "POST", "/api/staff/tables/9999/orders", json=payload).status_code == 404

    order = first.json()["pedido"]
    assert [i["estado"] for i in mozo.get(f"/api/staff/orders/{order}").json()["items"]] == ["pendiente"]
    assert unsafe(mozo, "POST", f"/api/staff/orders/{order}/close", json={"payment_method": "efectivo"}).status_code == 200
    closed = mozo.get(f"/api/staff/orders/{order}").json()
    assert closed["estado"] == "cerrada" and closed["total_centavos"] == 1800
    assert closed["medio_de_pago"] == "Efectivo" and closed["cerrada"]


def test_admin_listings_users_photo_and_qr(admin):
    cat = unsafe(admin, "POST", "/api/admin/categories", json={"name": "Cafeteria"}).json()["id"]
    prod = unsafe(
        admin, "POST", "/api/admin/products", json={"category_id": cat, "name": "Espresso", "price_cents": 900}
    ).json()["id"]
    ing = unsafe(admin, "POST", "/api/admin/ingredients", json={"name": "Cafe", "unit": "g"}).json()["id"]
    unsafe(admin, "POST", f"/api/admin/ingredients/{ing}/lots", json={"quantity": 250})
    unsafe(admin, "PUT", f"/api/admin/products/{prod}/recipe", json={"items": [{"ingredient_id": ing, "quantity": 18}]})
    mesa = unsafe(admin, "POST", "/api/admin/tables", json={"name": "Mesa 1"}).json()

    assert admin.get("/api/admin/categories").json() == [{"id": cat, "name": "Cafeteria", "position": 0}]
    insumo = admin.get("/api/admin/ingredients").json()[0]
    assert insumo["stock"] == 250 and len(insumo["lots"]) == 1
    assert admin.get(f"/api/admin/products/{prod}/recipe").json() == [{"ingredient_id": ing, "quantity": 18.0}]

    # Mesa desactivada: su QR deja de funcionar.
    assert admin.get("/api/admin/tables").json() == [{"id": mesa["id"], "name": "Mesa 1", "active": True, "seats": 4}]
    assert admin.get(f"/api/public/tables/{mesa['token_qr']}/menu").status_code == 200
    assert unsafe(admin, "PATCH", f"/api/admin/tables/{mesa['id']}", json={"active": False}).status_code == 200
    assert admin.get(f"/api/public/tables/{mesa['token_qr']}/menu").status_code == 404
    unsafe(admin, "PATCH", f"/api/admin/tables/{mesa['id']}", json={"active": True})

    # Foto: se decide por los primeros bytes; lo que no es imagen se rechaza.
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    assert unsafe(admin, "PUT", f"/api/admin/products/{prod}/photo", content=b"<script>alert(1)</script>").status_code == 400
    assert unsafe(admin, "PUT", f"/api/admin/products/{prod}/photo", content=b"\xff\xd8\xff" + b"0" * (2 * 1024 * 1024)).status_code == 413
    foto = unsafe(admin, "PUT", f"/api/admin/products/{prod}/photo", content=png).json()["foto"]
    assert foto.startswith("/fotos/") and foto.endswith(".png")
    assert admin.get(foto).content == png
    assert admin.get(f"/api/public/tables/{mesa['token_qr']}/menu").json()["categorias"][0]["productos"][0]["foto"] == foto
    # Al reemplazarla, la anterior se borra.
    foto2 = unsafe(admin, "PUT", f"/api/admin/products/{prod}/photo", content=png).json()["foto"]
    assert foto2 != foto and admin.get(foto).status_code == 404

    assert unsafe(admin, "POST", "/api/admin/qr", json={"text": "https://cafe.test/m/abc"}).json()["svg"].startswith("<svg")

    # Usuarios: nadie se desactiva a si mismo; desactivar a otro le corta la sesion y el login.
    new_user(admin, "mozo", "camarero")
    usuarios = {u["username"]: u for u in admin.get("/api/admin/users").json()}
    assert usuarios["mozo"]["role"] == "camarero" and "password_hash" not in usuarios["mozo"]
    assert unsafe(admin, "PATCH", f"/api/admin/users/{usuarios['admin']['id']}", json={"active": False}).status_code == 400
    assert unsafe(admin, "PATCH", f"/api/admin/users/{usuarios['mozo']['id']}", json={"active": False}).status_code == 200
    admin.cookies.clear()
    assert admin.post("/api/auth/login", json={"username": "mozo", "password": PASSWORD}).status_code == 401


def test_api_v1_keys_scopes_reads_and_orders(admin):
    cat = unsafe(admin, "POST", "/api/admin/categories", json={"name": "Cafe", "position": 1}).json()["id"]
    prod = unsafe(
        admin, "POST", "/api/admin/products", json={"category_id": cat, "name": "Espresso", "description": "", "price_cents": 2500}
    ).json()["id"]
    mesa = unsafe(admin, "POST", "/api/admin/tables", json={"name": "Mesa 1"}).json()["id"]
    unsafe(admin, "POST", "/api/admin/ingredients", json={"name": "Cafe molido", "unit": "g"})

    def key(scope):
        r = unsafe(admin, "POST", "/api/admin/api-keys", json={"name": "prueba " + scope, "scope": scope})
        assert r.status_code == 201, r.text
        assert r.json()["clave"].startswith("jzc_")
        return {"Authorization": "Bearer " + r.json()["clave"]}

    lectura, pedidos = key("lectura"), key("pedidos")
    listed = admin.get("/api/admin/api-keys").json()
    assert [k["alcance"] for k in listed] == ["lectura", "pedidos"]
    assert all("clave" not in k and k["pista"].startswith("jzc_") for k in listed)

    api = anonymous(admin)  # sin cookie: la API no depende de la sesion
    assert api.get("/api/v1/menu", headers={"Authorization": "Bearer jzc_inventada"}).status_code == 401
    menu = api.get("/api/v1/menu", headers=lectura).json()
    assert menu[0]["nombre"] == "Cafe" and menu[0]["productos"][0]["precio_centavos"] == 2500
    assert api.get("/api/v1/mesas", headers=lectura).json() == [
        {"id": mesa, "nombre": "Mesa 1", "asientos": 4, "unida_a": None, "pedido_abierto": None}]
    assert api.get("/api/v1/stock", headers=lectura).json()[0]["stock"] == 0

    body = {"items": [{"client_item_id": str(uuid.uuid4()), "product_id": prod, "quantity": 2, "notes": "sin azucar"}]}
    assert api.post(f"/api/v1/mesas/{mesa}/pedidos", json=body, headers=lectura).status_code == 403
    assert api.post("/api/v1/mesas/9999/pedidos", json=body, headers=pedidos).status_code == 404
    created = api.post(f"/api/v1/mesas/{mesa}/pedidos", json=body, headers=pedidos)
    assert created.status_code == 201, created.text
    order = created.json()["pedido"]
    assert created.json()["items_nuevos"] == 1
    again = api.post(f"/api/v1/mesas/{mesa}/pedidos", json=body, headers=pedidos).json()
    assert again == {"pedido": order, "items_nuevos": 0}

    detail = api.get(f"/api/v1/pedidos/{order}", headers=lectura).json()
    assert detail["origen"] == "api" and detail["estado"] == "abierta" and detail["total_centavos"] == 5000
    assert detail["items"][0]["estado"] == "pendiente" and detail["items"][0]["notas"] == "sin azucar"
    assert api.get("/api/v1/cocina", headers=lectura).json()[0]["producto"] == "Espresso"
    page = api.get("/api/v1/pedidos?estado=abierta&limit=1", headers=lectura).json()
    assert [p["id"] for p in page["pedidos"]] == [order] and page["siguiente"] == order
    assert api.get(f"/api/v1/pedidos?after={order}", headers=lectura).json() == {"pedidos": [], "siguiente": None}
    assert api.get("/api/v1/pedidos/9999", headers=lectura).status_code == 404

    login(admin, "admin")
    assert unsafe(admin, "POST", f"/api/staff/orders/{order}/close", json={"payment_method": "efectivo"}).status_code == 200
    sales = admin.get("/api/v1/reportes/ventas", headers=lectura).json()
    assert sales["cuentas"] == 1 and sales["total_centavos"] == 5000
    assert sales["por_medio_de_pago"] == [{"medio_de_pago": "Efectivo", "cuentas": 1, "total_centavos": 5000}]
    assert sales["por_dia"] == [{"dia": local_today().isoformat(), "cuentas": 1, "total_centavos": 5000}]
    assert admin.get("/api/admin/reports/sales").json()["total_centavos"] == 5000
    assert sales["por_producto"][0]["unidades"] == 2
    assert admin.get("/api/v1/reportes/ventas?desde=2026-02-01&hasta=2026-01-01", headers=lectura).status_code == 400

    schema = admin.get("/api/v1/openapi.json").json()
    assert "/api/v1/mesas/{mesa_id}/pedidos" in schema["paths"] and "/api/admin/users" not in schema["paths"]

    assert unsafe(admin, "POST", f"/api/admin/api-keys/{listed[0]['id']}/revoke").status_code == 200
    assert admin.get("/api/v1/menu", headers=lectura).status_code == 401
    assert admin.get("/api/v1/menu", headers=pedidos).status_code == 200


def test_kitchen_groups_by_send_and_shows_diet(admin):
    cat = unsafe(admin, "POST", "/api/admin/categories", json={"name": "Cocina"}).json()["id"]
    prod = unsafe(
        admin, "POST", "/api/admin/products", json={"category_id": cat, "name": "Tostado", "price_cents": 900}
    ).json()["id"]
    mesa = unsafe(admin, "POST", "/api/admin/tables", json={"name": "Mesa 1"}).json()["id"]

    def pedir(*items):
        body = {"items": [{"client_item_id": str(uuid.uuid4()), "product_id": prod, "quantity": 1, **i} for i in items]}
        return unsafe(admin, "POST", f"/api/staff/tables/{mesa}/orders", json=body)

    # Una alergia sin decir a que no entra; una restriccion desconocida tampoco.
    assert pedir({"diet": ["alergia"]}).status_code == 400
    assert pedir({"diet": ["vegano"]}).status_code == 400
    assert pedir({"diet": ["sin_tacc"]}, {}).status_code == 201
    assert pedir({"diet": ["alergia"], "notes": "mani"}).status_code == 201

    items = admin.get("/api/kitchen/items").json()
    assert [(i["tanda"], i["dieta"], i["estado"]) for i in items] == [
        (1, ["Sin TACC"], "pendiente"), (1, [], "pendiente"), (2, ["Alergia"], "pendiente")]

    # Un item listo sigue en pantalla mientras su comanda no este completa.
    assert unsafe(admin, "POST", f"/api/kitchen/items/{items[0]['id']}/ready").status_code == 200
    assert [i["estado"] for i in admin.get("/api/kitchen/items").json()] == ["lista", "pendiente", "pendiente"]

    # "Comanda lista" cierra solo ese envio: el otro sigue pendiente.
    assert unsafe(admin, "POST", f"/api/kitchen/items/{items[1]['id']}/ready-all").json() == {"listos": 1}
    assert [(i["tanda"], i["estado"]) for i in admin.get("/api/kitchen/items").json()] == [(2, "pendiente")]

    order = admin.get("/api/staff/tables").json()[0]["pedido"]
    assert [i["dieta"] for i in admin.get(f"/api/staff/orders/{order}").json()["items"]] == [["Sin TACC"], [], ["Alergia"]]


def test_reservations_agenda_table_clash_and_states(admin):
    from datetime import datetime, timedelta

    from app.domain import LOCAL_TZ

    mesa = unsafe(admin, "POST", "/api/admin/tables", json={"name": "Mesa 1"}).json()["id"]
    soon = datetime.now(LOCAL_TZ) + timedelta(hours=1)
    base = {"customer_name": " Ana ", "phone": "+54 11 5555-1234", "party_size": 4,
            "day": soon.date().isoformat(), "at": soon.strftime("%H:%M"), "table_id": mesa}

    assert unsafe(admin, "POST", "/api/staff/reservations", json={**base, "phone": "123"}).status_code == 400
    assert unsafe(admin, "POST", "/api/staff/reservations", json={**base, "day": "2020-01-01"}).status_code == 400
    assert unsafe(admin, "POST", "/api/staff/reservations", json={**base, "table_id": 9999}).status_code == 404
    first = unsafe(admin, "POST", "/api/staff/reservations", json=base)
    assert first.status_code == 201, first.text
    rid = first.json()["id"]

    # La misma mesa dentro del turno no se puede reservar dos veces; sin mesa, si.
    assert unsafe(admin, "POST", "/api/staff/reservations", json=base).status_code == 409
    other = unsafe(admin, "POST", "/api/staff/reservations", json={**base, "table_id": None}).json()["id"]
    assert unsafe(admin, "PATCH", f"/api/staff/reservations/{other}", json={"table_id": mesa}).status_code == 409

    agenda = admin.get(f"/api/staff/reservations?day={base['day']}").json()
    assert agenda["dia"] == base["day"]
    assert [(r["nombre"], r["telefono"], r["hora"], r["mesa"], r["estado"]) for r in agenda["reservas"]] == [
        ("Ana", "+541155551234", base["at"], "Mesa 1", "confirmada"), ("Ana", "+541155551234", base["at"], None, "confirmada")]

    # La pantalla de mesas avisa la reserva que se viene.
    assert admin.get("/api/staff/tables").json()[0]["reserva"] == {"hora": base["at"], "nombre": "Ana", "personas": 4}

    # Cancelada, la mesa queda libre para la otra reserva.
    assert unsafe(admin, "PATCH", f"/api/staff/reservations/{rid}", json={"status": "cancelada"}).status_code == 200
    assert unsafe(admin, "PATCH", f"/api/staff/reservations/{other}", json={"table_id": mesa, "party_size": 2}).status_code == 200
    assert unsafe(admin, "PATCH", f"/api/staff/reservations/{rid}", json={"status": "confirmada"}).status_code == 409
    assert unsafe(admin, "PATCH", f"/api/staff/reservations/{other}", json={"status": "cumplida"}).status_code == 200
    assert admin.get("/api/staff/tables").json()[0]["reserva"] is None
    assert unsafe(admin, "PATCH", "/api/staff/reservations/9999", json={"status": "cumplida"}).status_code == 404

    new_user(admin, "cocinero", "cocina")
    assert as_user(admin, "cocinero").get("/api/staff/reservations").status_code == 403


def test_options_are_editable_and_rule_orders(admin):
    defaults = admin.get("/api/admin/options").json()
    assert defaults["medios_de_pago"][0] == "Efectivo" and {**admin.get("/api/auth/me").json()["config"], "reserva_webhook_url": ""} == {**defaults, "facturacion": False, "facturacion_pantallas": False}

    cat = unsafe(admin, "POST", "/api/admin/categories", json={"name": "Bar"}).json()["id"]
    prod = unsafe(admin, "POST", "/api/admin/products", json={"category_id": cat, "name": "Agua", "price_cents": 100}).json()["id"]
    mesa = unsafe(admin, "POST", "/api/admin/tables", json={"name": "Mesa 1", "seats": 6}).json()["id"]

    def pedir(**item):
        body = {"items": [{"client_item_id": str(uuid.uuid4()), "product_id": prod, "quantity": 1, **item}]}
        return unsafe(admin, "POST", f"/api/staff/tables/{mesa}/orders", json=body)

    nuevas = {**defaults, "nombre_local": "La Esquina", "max_cantidad": 2, "medios_de_pago": ["Efectivo", "Cuenta corriente"],
              "dietas": [{"nombre": "Vegano", "detalle": False}], "cocina_aviso_min": 5, "cocina_demora_min": 10}
    assert unsafe(admin, "PUT", "/api/admin/options", json={**nuevas, "cocina_demora_min": 1}).status_code == 422
    assert unsafe(admin, "PUT", "/api/admin/options", json={**nuevas, "medios_de_pago": ["Efectivo", "efectivo"]}).status_code == 422
    assert unsafe(admin, "PUT", "/api/admin/options", json=nuevas).status_code == 200
    assert admin.get("/api/auth/me").json()["config"]["nombre_local"] == "La Esquina"

    # Las opciones nuevas rigen en el pedido siguiente.
    assert pedir(quantity=3).status_code == 400
    assert pedir(diet=["Sin TACC"]).status_code == 400
    assert pedir(diet=["vegano"], quantity=2).status_code == 201
    order = admin.get("/api/staff/tables").json()[0]["pedido"]
    assert admin.get(f"/api/staff/orders/{order}").json()["items"][0]["dieta"] == ["Vegano"]
    assert unsafe(admin, "POST", f"/api/staff/orders/{order}/close", json={"payment_method": "Tarjeta"}).status_code == 400
    assert unsafe(admin, "POST", f"/api/staff/orders/{order}/close", json={"payment_method": "cuenta corriente"}).status_code == 200
    assert admin.get(f"/api/staff/orders/{order}").json()["medio_de_pago"] == "Cuenta corriente"

    new_user(admin, "mozo2", "camarero")
    assert as_user(admin, "mozo2").get("/api/admin/options").status_code == 403


def test_merged_tables_share_the_account_and_seats(admin):
    cat = unsafe(admin, "POST", "/api/admin/categories", json={"name": "Bar"}).json()["id"]
    prod = unsafe(admin, "POST", "/api/admin/products", json={"category_id": cat, "name": "Agua", "price_cents": 100}).json()["id"]
    a = unsafe(admin, "POST", "/api/admin/tables", json={"name": "Mesa 1", "seats": 4}).json()
    b = unsafe(admin, "POST", "/api/admin/tables", json={"name": "Mesa 2", "seats": 2}).json()
    c = unsafe(admin, "POST", "/api/admin/tables", json={"name": "Mesa 3"}).json()
    item = lambda: {"items": [{"client_item_id": str(uuid.uuid4()), "product_id": prod, "quantity": 1}]}

    assert unsafe(admin, "POST", f"/api/staff/tables/{b['id']}/merge", json={"into": b["id"]}).status_code == 400
    assert unsafe(admin, "POST", f"/api/staff/tables/{b['id']}/merge", json={"into": a["id"]}).status_code == 200
    # No hay cadenas: ni unir a una mesa que ya esta unida, ni unir una que tiene otras.
    assert unsafe(admin, "POST", f"/api/staff/tables/{c['id']}/merge", json={"into": b["id"]}).status_code == 409
    assert unsafe(admin, "POST", f"/api/staff/tables/{a['id']}/merge", json={"into": c["id"]}).status_code == 409

    mesas = {m["nombre"]: m for m in admin.get("/api/staff/tables").json()}
    assert mesas["Mesa 1"]["asientos"] == 6 and mesas["Mesa 1"]["unidas"] == ["Mesa 2"]
    assert mesas["Mesa 2"]["unida_a"] == {"id": a["id"], "nombre": "Mesa 1"}

    # El pedido del camarero en la mesa unida y el del QR de esa mesa caen en la cuenta de la principal.
    pedido = unsafe(admin, "POST", f"/api/staff/tables/{b['id']}/orders", json=item()).json()["pedido"]
    por_qr = anonymous(admin).post(f"/api/public/tables/{b['token_qr']}/orders", json=item())
    assert por_qr.status_code == 201 and por_qr.json()["pedido"] == pedido
    assert admin.get(f"/api/public/tables/{b['token_qr']}/menu").json()["mesa"] == "Mesa 1"
    login(admin, "admin")
    mesas = {m["nombre"]: m["pedido"] for m in admin.get("/api/staff/tables").json()}
    assert mesas == {"Mesa 1": pedido, "Mesa 2": pedido, "Mesa 3": None}

    # Una mesa con cuenta abierta no se une; separada, vuelve a tener la suya.
    assert unsafe(admin, "POST", f"/api/staff/tables/{a['id']}/merge", json={"into": c["id"]}).status_code == 409
    assert unsafe(admin, "POST", f"/api/staff/tables/{b['id']}/unmerge").status_code == 200
    assert unsafe(admin, "POST", f"/api/staff/tables/{b['id']}/unmerge").status_code == 409
    mesas = {m["nombre"]: (m["asientos"], m["pedido"]) for m in admin.get("/api/staff/tables").json()}
    assert mesas["Mesa 1"] == (4, pedido) and mesas["Mesa 2"] == (2, None)

    # Pasar la cuenta a otra mesa: solo a una sin cuenta.
    otro = unsafe(admin, "POST", f"/api/staff/tables/{b['id']}/orders", json=item()).json()["pedido"]
    assert unsafe(admin, "POST", f"/api/staff/orders/{otro}/move", json={"into": a["id"]}).status_code == 409
    assert unsafe(admin, "POST", f"/api/staff/orders/{otro}/move", json={"into": b["id"]}).status_code == 400
    assert unsafe(admin, "POST", f"/api/staff/orders/{otro}/move", json={"into": c["id"]}).json() == {"mesa_id": c["id"]}
    assert {m["nombre"]: m["pedido"] for m in admin.get("/api/staff/tables").json()} == {"Mesa 1": pedido, "Mesa 2": None, "Mesa 3": otro}
    assert unsafe(admin, "POST", f"/api/staff/orders/{otro}/move", json={"into": b["id"]}).status_code == 200

    # Editar asientos y nombre; desactivar una principal suelta a las unidas.
    assert unsafe(admin, "PATCH", f"/api/admin/tables/{c['id']}", json={"seats": 8, "name": "Salon"}).status_code == 200
    unsafe(admin, "POST", f"/api/staff/tables/{b['id']}/merge", json={"into": c["id"]})
    unsafe(admin, "PATCH", f"/api/admin/tables/{c['id']}", json={"active": False})
    assert {m["nombre"]: m["unida_a"] for m in admin.get("/api/staff/tables").json()} == {"Mesa 1": None, "Mesa 2": None}


def test_api_v1_reservations_hold_confirm_and_cancel(admin):
    import asyncio
    from datetime import datetime, timedelta

    from app.domain import LOCAL_TZ

    mesa = unsafe(admin, "POST", "/api/admin/tables", json={"name": "Mesa 1"}).json()["id"]
    claves = {}
    for scope in ("lectura", "reservas"):
        r = unsafe(admin, "POST", "/api/admin/api-keys", json={"name": scope, "scope": scope})
        claves[scope] = {"Authorization": "Bearer " + r.json()["clave"]}
    soon = datetime.now(LOCAL_TZ) + timedelta(hours=1)
    body = {"customer_name": "Ana", "phone": "+54 11 5555 1234", "party_size": 2, "day": soon.date().isoformat(),
            "at": soon.strftime("%H:%M"), "table_id": mesa}
    api = anonymous(admin)

    assert api.post("/api/v1/reservas", json=body, headers=claves["lectura"]).status_code == 403
    nueva = api.post("/api/v1/reservas", json=body, headers=claves["reservas"])
    assert nueva.status_code == 201, nueva.text
    r = nueva.json()
    assert r["estado"] == "pendiente" and r["vence"] and r["mesa"] == "Mesa 1" and r["telefono"] == "+541155551234"
    assert r["cancelar"].startswith("/r/")
    # La pendiente ya ocupa la mesa.
    assert api.post("/api/v1/reservas", json=body, headers=claves["reservas"]).status_code == 409

    ok = api.post(f"/api/v1/reservas/{r['id']}/confirmar", headers=claves["reservas"]).json()
    assert ok["estado"] == "confirmada" and ok["vence"] is None
    listed = api.get(f"/api/v1/reservas?dia={body['day']}&telefono=%2B541155551234", headers=claves["lectura"]).json()
    assert [x["id"] for x in listed] == [r["id"]]
    assert api.get(f"/api/v1/reservas?dia={body['day']}&telefono=1199990000", headers=claves["lectura"]).json() == []
    assert api.post(f"/api/v1/reservas/{r['id']}/cancelar", headers=claves["reservas"]).json()["estado"] == "cancelada"
    assert api.post(f"/api/v1/reservas/{r['id']}/confirmar", headers=claves["reservas"]).status_code == 409
    assert api.post("/api/v1/reservas/9999/cancelar", headers=claves["reservas"]).status_code == 404

    # Una pendiente que nadie confirma a tiempo vence sola y libera la mesa.
    otra = api.post("/api/v1/reservas", json=body, headers=claves["reservas"]).json()

    async def vencer():
        conn = await asyncpg.connect(DB)
        try:
            await conn.execute("UPDATE reservations SET hold_expires_at = now() - interval '1 minute' WHERE id = $1", otra["id"])
        finally:
            await conn.close()

    asyncio.run(vencer())
    assert api.post(f"/api/v1/reservas/{otra['id']}/confirmar", headers=claves["reservas"]).status_code == 409
    assert api.get(f"/api/v1/reservas?dia={body['day']}", headers=claves["lectura"]).json()[-1]["estado"] == "vencida"
    assert api.post("/api/v1/reservas", json={**body, "confirmed": True}, headers=claves["reservas"]).json()["estado"] == "confirmada"


def test_public_booking_slots_hold_cancel_link_and_webhook(admin, monkeypatch):
    import json
    import time as clock

    from app.routers import reservations

    avisos = []
    monkeypatch.setattr(reservations, "_send", lambda url, body: avisos.append((url, json.loads(body))))

    def esperar(n):
        for _ in range(100):
            if len(avisos) >= n:
                break
            clock.sleep(0.02)
        return [a[1]["evento"] for a in avisos]

    day = local_today() + timedelta(days=1)
    body = {"customer_name": "Luz", "phone": "11 5555-0000", "party_size": 2, "day": day.isoformat(), "at": "12:30"}
    api = anonymous(admin)

    # Apagada por defecto.
    assert api.get("/api/public/reservations/info").json()["habilitada"] is False
    assert api.post("/api/public/reservations", json=body).status_code == 404

    login(admin, "admin")
    defaults = admin.get("/api/admin/options").json()
    nuevas = {**defaults, "reserva_online": True, "reserva_max_personas": 6, "reserva_webhook_url": "http://n8n.local/webhook/reservas",
              "reserva_horarios": [{"dia": day.weekday(), "desde": "12:00", "hasta": "13:00"}]}
    assert unsafe(admin, "PUT", "/api/admin/options", json={**nuevas, "reserva_horarios": [{"dia": 0, "desde": "13:00", "hasta": "12:00"}]}).status_code == 422
    assert unsafe(admin, "PUT", "/api/admin/options", json={**nuevas, "reserva_webhook_url": "file:///etc/passwd"}).status_code == 422
    assert unsafe(admin, "PUT", "/api/admin/options", json=nuevas).status_code == 200
    # La direccion del aviso no viaja a las pantallas del personal.
    assert "reserva_webhook_url" not in admin.get("/api/auth/me").json()["config"]

    # El cupo son los asientos de las mesas activas.
    unsafe(admin, "POST", "/api/admin/tables", json={"name": "Mesa 1", "seats": 4})
    api = anonymous(admin)
    assert api.get(f"/api/public/reservations/slots?day={day}").json() == ["12:00", "12:30", "13:00"]
    assert api.get(f"/api/public/reservations/slots?day={day}&personas=5").json() == []
    assert api.get(f"/api/public/reservations/slots?day={day + timedelta(days=1)}").json() == []
    assert api.post("/api/public/reservations", json={**body, "at": "15:00"}).status_code == 409
    assert api.post("/api/public/reservations", json={**body, "party_size": 7}).status_code == 400
    hecha = api.post("/api/public/reservations", json=body)
    assert hecha.status_code == 201, hecha.text
    enlace = hecha.json()["cancelar"]
    assert enlace.startswith("/r/") and hecha.json()["hora"] == "12:30"
    assert api.get(enlace).status_code == 200  # la pagina del enlace
    token = enlace[3:]
    # Con 2 de 4 asientos tomados dentro del turno, ya no entran 3 en ningun horario cercano; 2 si.
    assert api.get(f"/api/public/reservations/slots?day={day}&personas=3").json() == []
    assert len(api.get(f"/api/public/reservations/slots?day={day}&personas=2").json()) == 3
    assert api.post("/api/public/reservations", json={**body, "party_size": 3, "at": "13:00"}).status_code == 409

    vista = api.get(f"/api/public/reservations/by-token/{token}").json()
    assert vista["estado"] == "pendiente" and vista["nombre"] == "Luz" and "telefono" not in vista
    assert api.get("/api/public/reservations/by-token/" + "x" * 32).status_code == 404

    # El personal la ve pendiente y sin mesa, y la confirma.
    login(admin, "admin")
    assert [(x["nombre"], x["dia"]) for x in admin.get("/api/staff/reservations/pending").json()] == [("Luz", day.isoformat())]
    r = admin.get(f"/api/staff/reservations?day={day}").json()["reservas"][0]
    assert (r["estado"], r["mesa_id"], r["telefono"]) == ("pendiente", None, "1155550000")
    assert unsafe(admin, "PATCH", f"/api/staff/reservations/{r['id']}", json={"status": "confirmada"}).status_code == 200

    api = anonymous(admin)
    assert api.post(f"/api/public/reservations/by-token/{token}/cancel").json()["estado"] == "cancelada"
    assert api.post(f"/api/public/reservations/by-token/{token}/cancel").json()["estado"] == "cancelada"

    assert esperar(3) == ["reserva.creada", "reserva.confirmada", "reserva.cancelada"]
    assert avisos[0][0] == "http://n8n.local/webhook/reservas"
    assert avisos[0][1]["origen"] == "web" and avisos[0][1]["cancelar"] == enlace and avisos[0][1]["reserva"]["nombre"] == "Luz"
    assert avisos[2][1]["origen"] == "cliente"


def test_closed_account_is_invoiced_once_and_retried_when_billing_is_down(admin, app, monkeypatch):
    """Con JZBill conectado, cerrar la cuenta pide la factura. Si JZBill no responde la cuenta se cierra igual
    y la factura se reintenta; una vez emitida no se vuelve a pedir."""
    import json
    from dataclasses import replace

    from app import billing

    app.state.settings = replace(app.state.settings, bill_url="http://bill:8000", bill_api_key="jzb_prueba")
    sent, state = [], {"down": True}

    def fake(settings, method, path, body=None):
        if state["down"]:
            raise billing.BillingError("No se pudo conectar con la facturación.")
        if method == "GET":
            return 200, b"%PDF-1.4 prueba"
        sent.append(body)
        invoice = {"id": "0b0e7a52-3c1d-4f6a-9b7e-2f4d5a6b7c8d", "nombre": "Factura C", "punto_venta": 1, "numero": 12, "cae": "70000000000012"}
        return 201, json.dumps(invoice).encode()

    monkeypatch.setattr(billing, "_request", fake)
    assert admin.get("/api/auth/me").json()["config"]["facturacion"] is True
    cat = unsafe(admin, "POST", "/api/admin/categories", json={"name": "Cafeteria"}).json()["id"]
    prod = unsafe(admin, "POST", "/api/admin/products", json={"category_id": cat, "name": "Espresso", "price_cents": 900}).json()["id"]
    mesa = unsafe(admin, "POST", "/api/admin/tables", json={"name": "Mesa 1"}).json()["id"]
    payload = {"items": [{"client_item_id": str(uuid.uuid4()), "product_id": prod, "quantity": 2}]}
    order = unsafe(admin, "POST", f"/api/staff/tables/{mesa}/orders", json=payload).json()["pedido"]
    assert unsafe(admin, "POST", f"/api/staff/orders/{order}/invoice").status_code == 502  # cuenta abierta: no se factura

    closed = unsafe(admin, "POST", f"/api/staff/orders/{order}/close", json={"payment_method": "efectivo"})
    assert closed.status_code == 200 and closed.json()["factura"] is None and "conectar" in closed.json()["factura_error"]
    assert admin.get(f"/api/staff/orders/{order}").json()["estado"] == "cerrada"
    assert unsafe(admin, "POST", f"/api/staff/orders/{order}/invoice").status_code == 502
    assert admin.get(f"/api/staff/orders/{order}/invoice.pdf").status_code == 502

    state["down"] = False
    factura = {"numero": "Factura C 00001-00000012", "cae": "70000000000012"}
    assert unsafe(admin, "POST", f"/api/staff/orders/{order}/invoice").json() == {"factura": factura}
    assert sent[0]["lineas"] == [{"descripcion": "Espresso", "cantidad": "2", "precio_unitario": "9.00"}]
    assert sent[0]["referencia"].startswith(f"cafe-{order}-")
    # Ya facturada: pedirla de nuevo devuelve la guardada, sin volver a JZBill.
    assert unsafe(admin, "POST", f"/api/staff/orders/{order}/invoice").json() == {"factura": factura}
    assert len(sent) == 1 and admin.get(f"/api/staff/orders/{order}").json()["factura"] == factura
    assert admin.get(f"/api/staff/orders/{order}/invoice.pdf").content.startswith(b"%PDF")
