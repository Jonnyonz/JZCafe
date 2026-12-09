"""La interfaz es estatica y publica: no debe abrir la base ni saltearse el CSP."""

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_paginas_se_sirven_sin_sesion_y_con_csp():
    # Sin `with`: el lifespan no corre, asi que esto prueba que las paginas no tocan la base.
    client = TestClient(create_app(Settings(database_url="postgresql://no-usado/x", secret_key="k" * 40)))
    for ruta in ("/", "/camarero.html", "/cocina.html", "/reservas.html", "/reservar.html", "/admin.html", "/ticket.html", "/m/un-token-cualquiera-de-mesa"):
        r = client.get(ruta)
        assert r.status_code == 200, ruta
        assert "text/html" in r.headers["content-type"], ruta
        assert r.headers["cache-control"] in ("no-cache", "no-store"), ruta
        assert "default-src 'self'" in r.headers["content-security-policy"], ruta
        # La politica prohibe lo inline: ninguna pagina puede depender de eso.
        assert "<style" not in r.text and "style=" not in r.text and "onclick=" not in r.text, ruta


def test_scripts_se_revalidan():
    client = TestClient(create_app(Settings(database_url="postgresql://no-usado/x", secret_key="k" * 40)))
    assert client.get("/tema.js").status_code == 200
    r = client.get("/index.js")
    assert r.headers["cache-control"] == "no-cache"
    assert client.get("/index.js", headers={"If-None-Match": r.headers["etag"]}).status_code == 304
