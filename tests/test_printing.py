"""Comanda de cocina: armado del ticket y envio por TCP a una impresora falsa."""

import asyncio
from datetime import datetime

import pytest

from app.config import load_settings
from app.printing import build_ticket, send_to_printer


def test_ticket_tiene_mesa_items_notas_y_corte():
    ticket = build_ticket("Mesa 3", [(2, "Café con leche", "sin azúcar", []), (1, "Medialuna", "", ["Sin TACC"])], datetime(2026, 12, 9, 14, 5))
    assert ticket.startswith(b"\x1b@")
    assert b"Mesa 3" in ticket and b"09/12 14:05" in ticket
    assert "2 x Café con leche".encode("cp850") in ticket
    assert "   >> sin azúcar".encode("cp850") in ticket
    assert b"1 x Medialuna\n!! SIN TACC !!" in ticket
    assert ticket.endswith(b"\x1dV\x00")


def test_envio_por_tcp_y_error_si_no_hay_impresora():
    async def run():
        recibido = bytearray()
        llego = asyncio.Event()

        async def impresora(reader, writer):
            recibido.extend(await reader.read())
            writer.close()
            llego.set()

        server = await asyncio.start_server(impresora, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server:
            await send_to_printer(f"127.0.0.1:{port}", b"comanda")
            await asyncio.wait_for(llego.wait(), 2)
        assert bytes(recibido) == b"comanda"
        # Con el servidor cerrado, el puerto ya no atiende: tiene que fallar rapido, no colgarse.
        with pytest.raises(OSError):
            await send_to_printer(f"127.0.0.1:{port}", b"x", timeout=1)

    asyncio.run(run())


def test_kitchen_printer_mal_escrita_no_arranca():
    base = {"DATABASE_URL": "postgresql://x/y", "SECRET_KEY": "k" * 40}
    assert load_settings({**base, "KITCHEN_PRINTER": "192.168.0.50:9100"}).kitchen_printer == "192.168.0.50:9100"
    assert load_settings(base).kitchen_printer == ""
    with pytest.raises(RuntimeError):
        load_settings({**base, "KITCHEN_PRINTER": "192.168.0.50"})


def test_restriccion_de_toda_la_comanda_va_una_vez_arriba():
    ticket = build_ticket(
        "Mesa 1", [(1, "Tostado", "", ["Sin TACC"]), (1, "Jugo", "", ["Sin TACC", "Sin azúcar"])], datetime(2026, 12, 9, 14, 5))
    assert ticket.count(b"SIN TACC") == 1 and b"!! TODO: SIN TACC !!" in ticket
    assert "1 x Jugo\n!! SIN AZÚCAR !!".encode("cp850") in ticket
