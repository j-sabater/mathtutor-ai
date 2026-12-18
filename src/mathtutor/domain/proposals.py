"""Aritmética pura de propuestas: construcción de cambios, edición, reversión, ranking."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from returns.result import Failure, Result, Success

from mathtutor.domain.memory import (
    CambioAAplicar,
    CambioAplicado,
    CambioPropuesto,
    ConceptoCoincidencia,
    ContextoReversion,
    Direccion,
    EdicionPropuesta,
    EstadoPropuesta,
    Intensidad,
    Propuesta,
)
from mathtutor.domain.rules import apply_mastery_step


class ProposalError(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    code: Literal["MISSING_ESTIMATE", "OUT_OF_BOUNDS", "INVALID_EDIT", "EMPTY"]
    message: str
    codigos: list[str] = Field(default_factory=list)


def _in_bounds(valor: float) -> bool:
    return 0.0 <= valor <= 1.0


def _clamp(valor: float) -> float:
    return round(min(1.0, max(0.0, valor)), 4)


def _missing_or_oob(
    pendientes: list[str], estimaciones: Mapping[str, float]
) -> ProposalError | None:
    faltan = [c for c in pendientes if c not in estimaciones]
    if faltan:
        return ProposalError(
            code="MISSING_ESTIMATE",
            message="Falta la estimación inicial de conceptos sin dominio",
            codigos=faltan,
        )
    fuera = [c for c in pendientes if not _in_bounds(estimaciones[c])]
    if fuera:
        return ProposalError(
            code="OUT_OF_BOUNDS",
            message="Estimación inicial fuera de [0, 1]",
            codigos=fuera,
        )
    return None


def build_cambios_observacion(
    conceptos: list[str],
    niveles: Mapping[str, float | None],
    estimaciones: Mapping[str, float],
    direccion: Direccion,
    intensidad: Intensidad,
) -> Result[list[CambioPropuesto], ProposalError]:
    """Calcula el nivel propuesto (RV-07) de cada concepto de una observación."""
    conceptos = list(dict.fromkeys(conceptos))
    if not conceptos:
        return Failure(ProposalError(code="EMPTY", message="Sin conceptos"))
    sin_nivel = [c for c in conceptos if niveles.get(c) is None]
    error = _missing_or_oob(sin_nivel, estimaciones)
    if error is not None:
        return Failure(error)
    cambios: list[CambioPropuesto] = []
    for c in conceptos:
        actual = niveles.get(c)
        if actual is None:
            estimacion = estimaciones[c]
            base, anterior, est = estimacion, None, estimacion
        else:
            base, anterior, est = actual, actual, None
        cambios.append(
            CambioPropuesto(
                concepto_codigo=c,
                nivel_anterior=anterior,
                estimacion_inicial=est,
                nivel_propuesto=apply_mastery_step(base, direccion, intensidad),
            )
        )
    return Success(cambios)


def build_cambios_estado_curricular(
    conceptos: list[str],
    niveles: Mapping[str, float | None],
    estimaciones: Mapping[str, float],
) -> Result[list[CambioPropuesto], ProposalError]:
    """Fija solo el nivel de los conceptos aún sin dominio, con la estimación dada."""
    desconocidos = [c for c in dict.fromkeys(conceptos) if niveles.get(c) is None]
    if not desconocidos:
        return Success([])
    error = _missing_or_oob(desconocidos, estimaciones)
    if error is not None:
        return Failure(error)
    return Success(
        [
            CambioPropuesto(
                concepto_codigo=c,
                nivel_anterior=None,
                estimacion_inicial=estimaciones[c],
                nivel_propuesto=estimaciones[c],
            )
            for c in desconocidos
        ]
    )


def apply_edits(p: Propuesta, e: EdicionPropuesta) -> Result[Propuesta, ProposalError]:
    """Aplica la edición del tutor: niveles exactos, resumen y/o patrones."""
    if not e.niveles and e.resumen is None and e.patrones is None:
        return Failure(ProposalError(code="EMPTY", message="Edición vacía"))
    conocidos = {c.concepto_codigo for c in p.cambios}
    desconocidos = [n.concepto_codigo for n in e.niveles if n.concepto_codigo not in conocidos]
    if desconocidos:
        return Failure(
            ProposalError(
                code="INVALID_EDIT",
                message="Concepto no incluido en la propuesta",
                codigos=desconocidos,
            )
        )
    fuera = [n.concepto_codigo for n in e.niveles if not _in_bounds(n.nivel)]
    if fuera:
        return Failure(
            ProposalError(code="OUT_OF_BOUNDS", message="Nivel fuera de [0, 1]", codigos=fuera)
        )
    editados = {n.concepto_codigo: n.nivel for n in e.niveles}
    cambios = [
        c.model_copy(update={"nivel_propuesto": editados[c.concepto_codigo]})
        if c.concepto_codigo in editados
        else c
        for c in p.cambios
    ]
    update: dict[str, object] = {"cambios": cambios, "editada": True}
    if e.resumen is not None:
        update["resumen"] = e.resumen
    if e.patrones is not None:
        update["patrones"] = list(e.patrones)
    return Success(p.model_copy(update=update))


def nivel_a_aplicar(cambio: CambioAAplicar, nivel_actual: float | None) -> float:
    """Nivel a fijar al aprobar, a partir del nivel real en ese momento (spec 01 §4.8).

    Si el nivel real coincide con el previsto al crear la propuesta (o no hay nivel), se aplica
    ``nivel_nuevo``. Si otra aprobación lo movió entretanto, se reaplica el paso RV-07 sobre el
    nivel real para no perder aquella actualización. Sin paso (nivel editado) no se recalcula.
    """
    if cambio.direccion is None or nivel_actual is None or nivel_actual == cambio.nivel_previsto:
        return cambio.nivel_nuevo
    return apply_mastery_step(nivel_actual, cambio.direccion, cambio.intensidad)


def con_niveles_aplicados(p: Propuesta, aplicados: Sequence[CambioAplicado]) -> Propuesta:
    """Copia de ``p`` cuyos cambios reflejan los niveles realmente aplicados."""
    reales = {a.concepto_codigo: a for a in aplicados}
    cambios = [
        c.model_copy(
            update={
                "nivel_anterior": reales[c.concepto_codigo].nivel_anterior,
                "nivel_propuesto": reales[c.concepto_codigo].nivel_nuevo,
            }
        )
        if c.concepto_codigo in reales
        else c
        for c in p.cambios
    ]
    return p.model_copy(update={"cambios": cambios})


def compute_reversion(ctx: ContextoReversion) -> float | None:
    """Nivel a restaurar al revertir; None = borrar la arista :MASTERY_LEVEL."""
    if not ctx.hubo_cambios_posteriores:
        return ctx.nivel_anterior
    if ctx.nivel_anterior is not None:
        base = ctx.nivel_anterior
    elif ctx.estimacion_inicial is not None:
        base = ctx.estimacion_inicial
    else:
        base = ctx.nivel_nuevo
    actual = ctx.nivel_actual if ctx.nivel_actual is not None else ctx.nivel_nuevo
    return _clamp(actual - (ctx.nivel_nuevo - base))


def _tokens(texto: str) -> set[str]:
    sin_acentos = unicodedata.normalize("NFKD", texto.lower())
    limpio = "".join(ch for ch in sin_acentos if not unicodedata.combining(ch))
    return {t for t in re.findall(r"[a-z0-9]+", limpio) if t}


def rank_conceptos(
    texto: str, conceptos: Sequence[tuple[str, str, str]], limite: int = 5
) -> list[ConceptoCoincidencia]:
    """Ranking léxico: solapamiento de tokens con nombre (1.0) y descripción (0.3)."""
    consulta = _tokens(texto)
    resultado: list[ConceptoCoincidencia] = []
    for codigo, nombre, descripcion in conceptos:
        puntuacion = len(consulta & _tokens(nombre)) + 0.3 * len(consulta & _tokens(descripcion))
        if puntuacion > 0:
            resultado.append(
                ConceptoCoincidencia(codigo=codigo, nombre=nombre, puntuacion=round(puntuacion, 4))
            )
    resultado.sort(key=lambda c: (-c.puntuacion, c.codigo))
    return resultado[:limite]


def conceptos_con_pendientes(propuestas: Sequence[Propuesta]) -> set[str]:
    """Códigos de concepto cuyo dominio cambiaría alguna propuesta pendiente (spec 05 §10)."""
    return {
        c.concepto_codigo
        for p in propuestas
        if p.estado == EstadoPropuesta.PENDIENTE
        for c in p.cambios
    }
