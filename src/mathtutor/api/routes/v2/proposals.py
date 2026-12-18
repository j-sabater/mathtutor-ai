"""Rutas de propuestas (spec 05 §14.1): listar, aprobar, descartar y revertir."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends
from returns.result import Failure

from mathtutor.agent.conversation.events import EventBus
from mathtutor.agent.services.proposals import ProposalService, ServiceError
from mathtutor.api.dependencies import (
    get_clock,
    get_event_bus,
    get_memory_repository,
    get_proposal_service,
)
from mathtutor.api.routes.v2.errors import ApiError
from mathtutor.api.schemas.v2.proposals import ESTADO_POR_FILTRO, EstadoPropuestaFiltro
from mathtutor.core.clock import Clock
from mathtutor.domain.memory import EdicionPropuesta, Propuesta
from mathtutor.graph.repositories import GraphError, MemoryRepository

router = APIRouter(prefix="/api/v2/proposals", tags=["v2-proposals"])

Service = Annotated[ProposalService, Depends(get_proposal_service)]
Bus = Annotated[EventBus, Depends(get_event_bus)]
Reloj = Annotated[Clock, Depends(get_clock)]


def _graph_to_api(e: GraphError) -> ApiError:
    code: Literal["NOT_FOUND", "CONFLICT", "GRAPH"]
    if e.code == "NOT_FOUND":
        code = "NOT_FOUND"
    elif e.code == "CONFLICT":
        code = "CONFLICT"
    else:
        code = "GRAPH"
    return ApiError(ServiceError(code=code, message=e.message))


@router.get("")
async def listar_propuestas(
    repo: Annotated[MemoryRepository, Depends(get_memory_repository)],
    status: EstadoPropuestaFiltro | None = None,
    conversation_id: str | None = None,
) -> list[Propuesta]:
    """Lista propuestas, filtradas por estado y/o conversación."""
    estado = None if status is None else ESTADO_POR_FILTRO[status]
    res = await repo.list_propuestas(estado, conversation_id)
    if isinstance(res, Failure):
        raise _graph_to_api(res.failure())
    return res.unwrap()


@router.post("/{propuesta_id}/approve")
async def aprobar(
    propuesta_id: str,
    service: Service,
    bus: Bus,
    clock: Reloj,
    edicion: Annotated[EdicionPropuesta | None, Body()] = None,
) -> dict[str, Any]:
    """Aprueba la propuesta (con edición opcional) y notifica ``memory.updated``."""
    res = await service.aprobar(propuesta_id, edicion)
    if isinstance(res, Failure):
        raise ApiError(res.failure())
    bus.publish_memory_updated(clock)
    return res.unwrap().payload


@router.post("/{propuesta_id}/discard")
async def descartar(propuesta_id: str, service: Service, bus: Bus, clock: Reloj) -> dict[str, Any]:
    """Descarta la propuesta pendiente y notifica ``memory.updated``."""
    res = await service.descartar(propuesta_id)
    if isinstance(res, Failure):
        raise ApiError(res.failure())
    bus.publish_memory_updated(clock)
    return res.unwrap().payload


@router.post("/{propuesta_id}/revert")
async def revertir(propuesta_id: str, service: Service, bus: Bus, clock: Reloj) -> dict[str, Any]:
    """Revierte la propuesta aprobada y notifica ``memory.updated``."""
    res = await service.revertir(propuesta_id)
    if isinstance(res, Failure):
        raise ApiError(res.failure())
    bus.publish_memory_updated(clock)
    return res.unwrap().payload
