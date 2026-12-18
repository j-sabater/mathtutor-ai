"""Esquemas HTTP del panel del grafo (spec 05 §10, §14.1)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from mathtutor.domain.memory import GrafoConocimiento, NodoGrafo, VecindarioConcepto


class AristaOut(BaseModel):
    """Arista ``:PREREQUISITE_OF``: del prerrequisito (``origen``) al dependiente (``destino``)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    origen: str
    destino: str


class GrafoOut(BaseModel):
    """Respuesta de ``GET /api/v2/graph``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    nodos: list[NodoGrafo] = Field(default_factory=list)
    aristas: list[AristaOut] = Field(default_factory=list)

    @classmethod
    def from_grafo(cls, grafo: GrafoConocimiento) -> GrafoOut:
        """Aplana ``dependientes`` en aristas (solo hacia conceptos presentes)."""
        codigos = {n.codigo for n in grafo.nodos}
        aristas = [
            AristaOut(origen=n.codigo, destino=d)
            for n in grafo.nodos
            for d in n.dependientes
            if d in codigos
        ]
        return cls(nodos=grafo.nodos, aristas=aristas)


__all__ = ["AristaOut", "GrafoOut", "VecindarioConcepto"]
