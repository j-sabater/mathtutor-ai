"""Bucle interactivo de ``mathtutor chat`` (spec 05 §18: núcleo conversacional vía CLI).

Usa los mismos servicios que la API (``build_v2_services``): se suscribe al ``EventBus`` de la
conversación para pintar el texto en streaming y llama a ``ProposalService`` para resolver
propuestas. No importa FastAPI y nunca imprime configuración ni claves.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable

import typer
from returns.result import Failure

from mathtutor.agent.conversation.events import WsEvent
from mathtutor.agent.services.proposals import ServiceError
from mathtutor.agent.wiring import V2Services
from mathtutor.domain.memory import EstadoPropuesta, Propuesta

ReadLine = Callable[[], Awaitable[str | None]]

AYUDA = "Comandos: /aprobar <id>  /descartar <id>  /revertir <id>  /pendientes  /salir"
# Tras terminar el turno sus eventos finales ya están encolados: el plazo solo acota la espera
# del último ``anext`` cuando la cola está vacía.
_PLAZO_DRENAJE_S = 0.05


def _error(e: ServiceError) -> None:
    typer.echo(f"[{e.code}] {e.message}")


def _linea_propuesta(p: Propuesta) -> str:
    cambios = ", ".join(f"{c.concepto_codigo}->{c.nivel_propuesto:.2f}" for c in p.cambios)
    return f"  {p.id} [{p.tipo.value}] {p.resumen}" + (f" ({cambios})" if cambios else "")


async def _pendientes(services: V2Services, conversacion_id: str) -> None:
    res = await services.memory.list_propuestas(EstadoPropuesta.PENDIENTE, conversacion_id)
    if isinstance(res, Failure):
        typer.echo(f"[{res.failure().code}] {res.failure().message}")
        return
    lista = res.unwrap()
    if not lista:
        typer.echo("Sin propuestas pendientes.")
    for p in lista:
        typer.echo(_linea_propuesta(p))


async def _resolver(services: V2Services, comando: str, propuesta_id: str) -> None:
    error: ServiceError | None = None
    if comando == "/aprobar":
        aprobada = await services.proposals.aprobar(propuesta_id, None)
        error = aprobada.failure() if isinstance(aprobada, Failure) else None
        hecho = "aprobada"
    elif comando == "/descartar":
        descartada = await services.proposals.descartar(propuesta_id)
        error = descartada.failure() if isinstance(descartada, Failure) else None
        hecho = "descartada"
    else:
        revertida = await services.proposals.revertir(propuesta_id)
        error = revertida.failure() if isinstance(revertida, Failure) else None
        hecho = "revertida"
    if error is not None:
        _error(error)
        return
    services.bus.publish_memory_updated(services.clock)
    typer.echo(f"Propuesta {propuesta_id} {hecho}.")


async def _encolados(eventos: AsyncIterator[WsEvent]) -> AsyncIterator[WsEvent]:
    """Eventos ya encolados en la suscripción, sin esperar a otros nuevos."""
    while True:
        try:
            yield await asyncio.wait_for(anext(eventos), _PLAZO_DRENAJE_S)
        except (TimeoutError, StopAsyncIteration):
            return


async def _turno(services: V2Services, conversacion_id: str, texto: str) -> None:
    creadas: list[str] = []
    async with services.bus.subscribe(conversacion_id) as eventos:
        enviado = await services.conversations.enviar(conversacion_id, texto)
        if isinstance(enviado, Failure):
            _error(enviado.failure())
            return
        async for ev in eventos:
            if ev.type == "message.delta":
                typer.echo(str(ev.data.get("texto", "")), nl=False)
            elif ev.type == "proposal.created":
                creadas.append(str(ev.data["propuesta"]["id"]))
            elif ev.type == "turn.finished":
                break
            elif ev.type == "turn.failed":
                typer.echo(f"\n[{ev.data.get('codigo', 'ERROR')}] {ev.data.get('mensaje', '')}")
                # ``llm.unavailable`` se publica justo después de ``turn.failed``, al final del
                # mismo turno: se espera a que el turno acabe y se leen los eventos ya encolados.
                await services.conversations.esperar(conversacion_id)
                async for extra in _encolados(eventos):
                    if extra.type == "llm.unavailable":
                        typer.echo(str(extra.data.get("mensaje", "")))
                break
    typer.echo("")
    for pid in creadas:
        typer.echo(f"Propuesta pendiente {pid} (usa /aprobar {pid} o /descartar {pid})")


async def run_chat(services: V2Services, conversacion_id: str | None, read_line: ReadLine) -> int:
    """Ejecuta el chat hasta ``/salir`` o fin de entrada; devuelve el código de salida."""
    if conversacion_id is None:
        creada = await services.conversations.crear(None)
        if isinstance(creada, Failure):
            _error(creada.failure())
            return 1
        conversacion_id = creada.unwrap().id
    else:
        existe = await services.memory.get_conversacion(conversacion_id)
        if isinstance(existe, Failure):
            typer.echo(f"[{existe.failure().code}] {existe.failure().message}")
            return 1
    typer.echo(f"Conversación {conversacion_id}. {AYUDA}")
    while True:
        linea = await read_line()
        if linea is None:
            return 0
        texto = linea.strip()
        if not texto:
            continue
        orden, _, resto = texto.partition(" ")
        if orden == "/salir":
            return 0
        if orden == "/pendientes":
            await _pendientes(services, conversacion_id)
        elif orden in ("/aprobar", "/descartar", "/revertir"):
            if not resto.strip():
                typer.echo(f"Uso: {orden} <id>")
            else:
                await _resolver(services, orden, resto.strip())
        else:
            await _turno(services, conversacion_id, texto)
