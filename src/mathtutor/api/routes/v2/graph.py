"""Panel del grafo de conocimiento (spec 05 §10, §14.1): solo lectura."""

from __future__ import annotations

from typing import Annotated, Final

from fastapi import APIRouter, Depends
from returns.result import Failure

from mathtutor.agent.services.proposals import ServiceError
from mathtutor.api.dependencies import get_memory_repository
from mathtutor.api.routes.v2.errors import ApiError
from mathtutor.api.schemas.v2.graph import GrafoOut
from mathtutor.domain.memory import ALUMNA_ID, VecindarioConcepto
from mathtutor.graph.repositories import GraphError, MemoryRepository

router = APIRouter(prefix="/api/v2/graph", tags=["v2-graph"])

Repo = Annotated[MemoryRepository, Depends(get_memory_repository)]

#: Observaciones y documentos que muestra el detalle de un concepto al hacer clic.
MAX_OBSERVACIONES_DETALLE: Final = 10
MAX_DOCUMENTOS_DETALLE: Final = 10


def _api_error(e: GraphError) -> ApiError:
    codigos = [str(c) for c in e.context.get("codigos", [])]
    if e.code == "NOT_FOUND":
        return ApiError(ServiceError(code="NOT_FOUND", message=e.message, codigos=codigos))
    return ApiError(ServiceError(code="GRAPH", message=e.message, codigos=codigos))


@router.get("")
async def grafo(repo: Repo) -> GrafoOut:
    """Nodos (concepto, bloque, dominio, nº obs., última obs., pendiente) y aristas."""
    res = await repo.get_grafo(ALUMNA_ID)
    if isinstance(res, Failure):
        raise _api_error(res.failure())
    return GrafoOut.from_grafo(res.unwrap())


@router.get("/concepts/{codigo}")
async def detalle_concepto(codigo: str, repo: Repo) -> VecindarioConcepto:
    """Observaciones, documentos, prerrequisitos y frecuencia EvAU de un concepto."""
    res = await repo.get_vecindario(
        codigo, ALUMNA_ID, MAX_OBSERVACIONES_DETALLE, MAX_DOCUMENTOS_DETALLE
    )
    if isinstance(res, Failure):
        raise _api_error(res.failure())
    return res.unwrap()
