"""Briefing de la memoria aprobada para el prompt de sistema (spec 02 A4, spec 05 §11, RN-09).

El briefing solo lee memoria aprobada (``MemoryRepository``); las propuestas pendientes se
renderizan en un bloque aparte. Si supera el presupuesto de tokens se degrada en este orden:
menos observaciones, menos documentos, menos conceptos foco.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import structlog
import tiktoken
from returns.result import Failure, Result, Success

from mathtutor.agent.prompts.templates_v2 import PromptTemplatesV2
from mathtutor.domain.memory import (
    ALUMNA_ID,
    EstadoAlumna,
    ObservacionResumen,
    Propuesta,
    VecindarioConcepto,
)
from mathtutor.graph.repositories import GraphError, MemoryRepository

logger = structlog.get_logger(__name__)

Variante = Literal["grafo", "log_plano"]

_PLANTILLAS: dict[str, str] = {"grafo": "briefing/v1.j2", "log_plano": "briefing/flat_log.j2"}
_MAX_OBS = 10
_MAX_DOCS = 3
_MAX_FOCOS = 3
_OBS_RECIENTES_FOCO = 3
_PASOS_OBS = (_MAX_OBS, 6, 3, 1, 0)
_PASOS_DOCS = (2, 1, 0)
_PASOS_FOCOS = (2, 1, 0)
_PASOS_PENDIENTES = (5, 3, 1, 0)  # último recurso: solo las N más recientes


def count_tokens(text: str, encoder: tiktoken.Encoding | None = None) -> int:
    """Tokens de ``text`` con ``o200k_base`` (contador de referencia, spec 05 §11)."""
    enc = encoder if encoder is not None else tiktoken.get_encoding("o200k_base")
    return len(enc.encode(text))


@dataclass(frozen=True)
class _Presupuesto:
    observaciones: int
    documentos: int
    focos: int
    pendientes: int | None = None  # None = todas


def _pasos(variant: Variante) -> list[_Presupuesto]:
    if variant == "log_plano":
        pasos = [_Presupuesto(o, 0, 0) for o in _PASOS_OBS]
        return pasos + [_Presupuesto(0, 0, 0, n) for n in _PASOS_PENDIENTES]
    pasos = [_Presupuesto(o, _MAX_DOCS, _MAX_FOCOS) for o in _PASOS_OBS]
    pasos += [_Presupuesto(0, d, _MAX_FOCOS) for d in _PASOS_DOCS]
    pasos += [_Presupuesto(0, 0, f) for f in _PASOS_FOCOS]
    return pasos + [_Presupuesto(0, 0, 0, n) for n in _PASOS_PENDIENTES]


class BriefingBuilder:
    """Construye el briefing (variante ``grafo`` o ``log_plano``) dentro de ``max_tokens``."""

    def __init__(
        self,
        memory: MemoryRepository,
        templates: PromptTemplatesV2,
        variant: Variante,
        alumna_id: str = ALUMNA_ID,
        max_tokens: int = 1500,
    ) -> None:
        self._memory = memory
        self._templates = templates
        self._variant: Variante = variant
        self._alumna_id = alumna_id
        self._max_tokens = max_tokens
        self._encoder = tiktoken.get_encoding("o200k_base")

    async def build(self, pendientes: list[Propuesta]) -> Result[str, GraphError]:
        """Renderiza el briefing; ``Failure`` si falla alguna lectura del grafo.

        Último recurso: se recorta el bloque de pendientes a las N más recientes más una línea
        "y K propuestas pendientes más". Si ni así cabe (la lista de niveles por sí sola excede
        el presupuesto), se devuelve ese último render y se registra un aviso.
        """
        estado_res = await self._memory.get_estado_alumna(self._alumna_id, _MAX_OBS)
        if isinstance(estado_res, Failure):
            return Failure(estado_res.failure())
        estado = estado_res.unwrap()

        focos: list[VecindarioConcepto] = []
        observaciones = list(estado.ultimas_observaciones)
        if self._variant == "grafo":
            focos_res = await self._leer_focos(estado, pendientes)
            if isinstance(focos_res, Failure):
                return Failure(focos_res.failure())
            focos = focos_res.unwrap()
        else:
            hist = await self._memory.get_historial(None, None, _MAX_OBS)
            if isinstance(hist, Failure):
                return Failure(hist.failure())
            observaciones = hist.unwrap()

        texto = ""
        for paso in _pasos(self._variant):
            texto = self._render(estado, observaciones, focos, pendientes, paso)
            if count_tokens(texto, self._encoder) <= self._max_tokens:
                return Success(texto)
        logger.warning("briefing_over_budget", max_tokens=self._max_tokens)
        return Success(texto)

    async def _leer_focos(
        self, estado: EstadoAlumna, pendientes: list[Propuesta]
    ) -> Result[list[VecindarioConcepto], GraphError]:
        codigos: list[str] = []
        candidatos = [c.concepto_codigo for p in pendientes for c in p.cambios]
        for o in estado.ultimas_observaciones[:_OBS_RECIENTES_FOCO]:
            candidatos.extend(o.conceptos)
        for c in candidatos:
            if c not in codigos:
                codigos.append(c)
        focos: list[VecindarioConcepto] = []
        for codigo in codigos[:_MAX_FOCOS]:
            res = await self._memory.get_vecindario(codigo, self._alumna_id, _MAX_OBS, _MAX_DOCS)
            if isinstance(res, Failure):
                err = res.failure()
                if err.code == "NOT_FOUND":
                    logger.warning("briefing_focus_skipped", codigo=codigo, error=err.message)
                    continue
                return Failure(err)
            focos.append(res.unwrap())
        return Success(focos)

    def _render(
        self,
        estado: EstadoAlumna,
        observaciones: list[ObservacionResumen],
        focos: list[VecindarioConcepto],
        pendientes: list[Propuesta],
        paso: _Presupuesto,
    ) -> str:
        obs = observaciones[: paso.observaciones]
        ordenadas = sorted(pendientes, key=lambda p: p.created_at, reverse=True)
        mostradas = ordenadas if paso.pendientes is None else ordenadas[: paso.pendientes]
        ctx: dict[str, Any] = {
            "bloque_actual": estado.bloque_actual,
            "conceptos": estado.conceptos,
            "observaciones": obs,
            "pendientes": mostradas,
            "pendientes_omitidas": len(pendientes) - len(mostradas),
        }
        if self._variant == "grafo":
            vistas = {o.id for o in obs}
            ctx["focos"] = [
                f.model_copy(
                    update={
                        "observaciones": [o for o in f.observaciones if o.id not in vistas][
                            : min(paso.observaciones, _OBS_RECIENTES_FOCO)
                        ],
                        "documentos": f.documentos[: paso.documentos],
                    }
                )
                for f in focos[: paso.focos]
            ]
        return self._templates.render(_PLANTILLAS[self._variant], **ctx).strip() + "\n"
