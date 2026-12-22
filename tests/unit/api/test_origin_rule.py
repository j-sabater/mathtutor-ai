"""``origen_permitido`` (ruling R31): mismo esquema, host y puerto que la petición."""

from __future__ import annotations

import pytest

from mathtutor.api.origin_guard import origen_permitido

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
