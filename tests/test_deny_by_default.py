from jztech_core.deny_by_default import assert_all_routes_protected

from app.auth import current_user
from app.config import Settings
from app.main import PUBLIC_PATHS, create_app


def _app():
    # create_app no abre la base: el lifespan solo corre al arrancar el servidor o el TestClient.
    return create_app(Settings(database_url="postgresql://no-usado/x", secret_key="k" * 40))


def test_every_route_requires_session_or_is_explicitly_public():
    assert_all_routes_protected(_app(), public_paths=PUBLIC_PATHS, auth_dependency=current_user)


def test_public_list_does_not_hide_admin_routes():
    app = _app()
    public = set(PUBLIC_PATHS)
    assert not any(p.startswith("/api/admin") for p in public)
    assert not any(p.startswith("/api/staff") for p in public)
    assert not any(p.startswith("/api/kitchen") for p in public)
    assert app is not None
