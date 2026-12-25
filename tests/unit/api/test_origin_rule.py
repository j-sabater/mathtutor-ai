"""``origen_permitido`` (ruling R31): mismo esquema, host y puerto que la petición."""

from __future__ import annotations

import pytest

from mathtutor.api.origin_guard import host_permitido, hosts_permitidos, origen_permitido

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("origin", "esquema", "host", "esperado"),
    [
        ("http://localhost:8000", "http", "localhost:8000", True),
        ("http://LOCALHOST:8000", "http", "localhost:8000", True),
        ("http://127.0.0.1:8000", "ws", "127.0.0.1:8000", True),  # WebSocket desde la UI
        ("https://app.test", "wss", "app.test:443", True),  # puerto por defecto
        ("http://[::1]:8000", "http", "[::1]:8000", True),
        ("http://localhost:8001", "http", "localhost:8000", False),
        ("https://localhost:8000", "http", "localhost:8000", False),
        ("http://127.0.0.1:8000", "http", "localhost:8000", False),
        ("https://evil.example", "http", "localhost:8000", False),
        ("null", "http", "localhost:8000", False),
        ("http://localhost:8000/x", "http", "localhost:8000", False),
        ("http://localhost:99999", "http", "localhost:8000", False),
        ("http://localhost:8000", "http", None, False),
    ],
)
def test_origen_permitido(origin: str, esquema: str, host: str | None, esperado: bool) -> None:
    assert origen_permitido(origin, esquema, host) is esperado


@pytest.mark.parametrize(
    ("host", "extra", "esperado"),
    [
        ("localhost:8000", "", True),
        ("LOCALHOST", "", True),
        ("127.0.0.1:8765", "", True),
        ("[::1]:8000", "", True),
        ("evil.example:8000", "", False),
        ("localhost.evil.example", "", False),
        ("127.0.0.1.nip.io:8000", "", False),
        ("", "", False),
        (None, "", False),
        ("localhost:99999", "", False),
        ("tutor-pc.lan:8000", "tutor-pc.lan, otro", True),
        ("TUTOR-PC.LAN", " Tutor-PC.lan ", True),
        ("testserver", "", False),  # solo con ALLOWED_HOSTS (los tests lo añaden)
    ],
)
def test_host_permitido(host: str | None, extra: str, esperado: bool) -> None:
    assert host_permitido(host, hosts_permitidos(extra)) is esperado
