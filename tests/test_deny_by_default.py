from jztech_core.deny_by_default import assert_all_routes_protected

from app.auth import current_user
from app.config import Settings
from fastapi.testclient import TestClient

from app.main import API_PATHS, BILL_PATHS, PUBLIC_PATHS, create_app
from app.routers import v1


def _app():
    # create_app no abre la base: el lifespan solo corre al arrancar el servidor o el TestClient.
    return create_app(Settings(database_url="postgresql://no-usado/x", secret_key="k" * 40))


def test_every_route_requires_session_or_is_explicitly_public():
    assert_all_routes_protected(_app(), public_paths=PUBLIC_PATHS + API_PATHS + BILL_PATHS, auth_dependency=current_user)


def test_bill_screens_require_a_session():
    # El reenvio a JZBill no exige el CSRF de JZCafe, pero si la sesion: sin ella corta antes de tocar la base.
    client = TestClient(_app())
    assert len(BILL_PATHS) == 2
    for path in ("/facturacion", "/facturacion/", "/facturacion/api/razones-sociales"):
        assert client.get(path, follow_redirects=False).status_code == 401, path
    assert client.get("/facturacion/panel", headers={"accept": "text/html"}, follow_redirects=False).headers["location"] == "/"
    assert client.post("/facturacion/api/auth/login", json={}).status_code == 401


def test_every_api_route_requires_a_key():
    # Sin clave la dependencia corta antes de tocar la base, asi que no hace falta levantarla.
    client = TestClient(_app())
    assert len(API_PATHS) >= 8
    for route in v1.router.routes:
        for method in route.methods:
            r = client.request(method, route.path.replace("{mesa_id}", "1").replace("{pedido_id}", "1").replace("{reserva_id}", "1"))
            assert r.status_code == 401, (method, route.path)
            assert r.headers["www-authenticate"] == "Bearer"
            assert "detail" in r.json()


def test_public_list_does_not_hide_admin_routes():
    app = _app()
    public = set(PUBLIC_PATHS)
    assert not any(p.startswith("/api/admin") for p in public)
    assert not any(p.startswith("/api/staff") for p in public)
    assert not any(p.startswith("/api/kitchen") for p in public)
    assert app is not None
