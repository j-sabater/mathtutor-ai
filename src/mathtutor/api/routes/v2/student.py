"""Estado de la alumna (spec 05 §14.1)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from returns.result import Failure

from mathtutor.agent.services.proposals import ServiceError
from mathtutor.api.dependencies import get_memory_repository
from mathtutor.api.routes.v2.errors import ApiError
from mathtutor.domain.memory import ALUMNA_ID, EstadoLinea
from mathtutor.graph.repositories import MemoryRepository

router = APIRouter(prefix="/api/v2/student", tags=["v2-student"])


@router.get("/status")
async def estado_alumna(
    repo: Annotated[MemoryRepository, Depends(get_memory_repository)],
) -> EstadoLinea:
    """Estado de la línea de la alumna (bloque actual, pendientes, última observación)."""
    res = await repo.get_estado_linea(ALUMNA_ID)
    if isinstance(res, Failure):
        raise ApiError(ServiceError(code="GRAPH", message=res.failure().message))
    return res.unwrap()
