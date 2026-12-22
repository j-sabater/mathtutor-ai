"""Comprobación de ``Origin`` para la API local (ruling R31).

La interfaz web se sirve desde el mismo origen que la API, así que no hace falta CORS. Sin esta
comprobación, cualquier web que el tutor visite podría enviar peticiones de escritura a la API
local (cambiar Ajustes y con ellos la URL a la que va la API key, mover documentos…).

Regla: una petición HTTP que no sea ``GET``/``HEAD``/``OPTIONS``, o un WebSocket, que traiga
``Origin`` distinto del origen de la propia petición (esquema + ``Host``) se rechaza con 403 (el
WebSocket se cierra antes de aceptarlo). Sin ``Origin`` (CLI, scripts, tests) pasa.

Como el "origen propio" sale de ``Host``, que controla el navegador del atacante en un ataque de
*DNS rebinding* (``evil.example`` resuelto a ``127.0.0.1``), antes se exige que el nombre de
``Host`` sea de loopback (``localhost``, ``127.0.0.1``, ``::1``) o esté en ``ALLOWED_HOSTS``
(ruling R33). Esto se aplica a **toda** petición HTTP (también ``GET``) y a todo WebSocket: si no,
400 (el WebSocket se cierra con 1008).
"""

from __future__ import annotations

from typing import Final
from urllib.parse import urlsplit

import structlog
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

logger = structlog.get_logger(__name__)

_METODOS_SEGUROS: Final = frozenset({"GET", "HEAD", "OPTIONS"})
_PUERTOS_POR_DEFECTO: Final = {"http": 80, "https": 443}
_ESQUEMA_HTTP: Final = {"http": "http", "https": "https", "ws": "http", "wss": "https"}
LOOPBACK_HOSTS: Final = frozenset({"localhost", "127.0.0.1", "::1"})


def hosts_permitidos(extra: str) -> frozenset[str]:
    """Loopback + los nombres de ``extra`` (``ALLOWED_HOSTS``, separados por comas)."""
    nombres = (n.strip().strip("[]").lower() for n in extra.split(","))
    return LOOPBACK_HOSTS | {n for n in nombres if n}


def host_permitido(host: str | None, permitidos: frozenset[str]) -> bool:
    """``True`` si el nombre de la cabecera ``Host`` (sin puerto) está en ``permitidos``."""
    if not host:
        return False
    try:
        partes = urlsplit(f"//{host}")
        _ = partes.port  # valida el puerto
    except ValueError:
        return False
    nombre = partes.hostname
    return bool(nombre) and nombre in permitidos


def _cabecera(scope: Scope, nombre: bytes) -> str | None:
    for clave, valor in scope.get("headers", []):
        if clave == nombre:
            return bytes(valor).decode("latin-1")
    return None


def _normalizar(esquema: str, host: str) -> tuple[str, str] | None:
    """``(esquema, host:puerto)`` en minúsculas, con el puerto por defecto explícito."""
    try:
        partes = urlsplit(f"{esquema}://{host}")
        puerto = partes.port
    except ValueError:
        return None
    nombre = partes.hostname
    if not nombre:
        return None
    if ":" in nombre:  # IPv6
        nombre = f"[{nombre}]"
    return esquema, f"{nombre}:{puerto or _PUERTOS_POR_DEFECTO.get(esquema, 0)}"


def origen_permitido(origin: str, esquema: str, host: str | None) -> bool:
    """``True`` si ``origin`` es el origen de la propia petición (``esquema`` + ``Host``)."""
    if host is None:
        return False
    try:
        o = urlsplit(origin)
    except ValueError:
        return False
    if o.scheme not in _PUERTOS_POR_DEFECTO or not o.netloc or o.path not in ("", "/"):
        return False
    propio = _normalizar(_ESQUEMA_HTTP.get(esquema, esquema), host)
    return propio is not None and _normalizar(o.scheme, o.netloc) == propio


class OriginGuardMiddleware:
    """Middleware ASGI que aplica la regla del módulo."""

    def __init__(self, app: ASGIApp, *, extra_hosts: str = "") -> None:
        self._app = app
        self._hosts = hosts_permitidos(extra_hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        tipo = scope["type"]
        if tipo not in ("http", "websocket"):
            await self._app(scope, receive, send)
            return
        host = _cabecera(scope, b"host")
        if not host_permitido(host, self._hosts):
            logger.warning("host_rechazado", tipo=tipo, path=scope.get("path", ""))
            await self._rechazar(scope, receive, send, 400, "INVALID_HOST", "Host no permitido")
            return
        origin = _cabecera(scope, b"origin")
        comprobar = tipo == "websocket" or scope.get("method", "GET") not in _METODOS_SEGUROS
        if origin is None or not comprobar:
            await self._app(scope, receive, send)
            return
        if origen_permitido(origin, scope.get("scheme", "http"), host):
            await self._app(scope, receive, send)
            return
        logger.warning("origin_rechazado", tipo=tipo, path=scope.get("path", ""))
        await self._rechazar(scope, receive, send, 403, "FORBIDDEN_ORIGIN", "Origen no permitido")

    @staticmethod
    async def _rechazar(
        scope: Scope, receive: Receive, send: Send, status: int, code: str, message: str
    ) -> None:
        if scope["type"] == "websocket":
            # Cerrar antes de aceptar: el servidor responde 403 al handshake.
            await receive()  # websocket.connect
            await send({"type": "websocket.close", "code": 1008})
            return
        respuesta = JSONResponse(status_code=status, content={"code": code, "message": message})
        await respuesta(scope, receive, send)
