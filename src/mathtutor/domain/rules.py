"""Reglas de validación de dominio (funciones puras, sin I/O)."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from returns.result import Failure, Result, Success

from mathtutor.domain.entities import Concepto
from mathtutor.domain.memory import Direccion, EstadoPropuesta, Intensidad
from mathtutor.domain.value_objects import SymPyExpr

# ── Error Types ──────────────────────────────────────────────────────────


class DomainRuleError(BaseModel):
    """Error base para reglas de dominio."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    code: str
    message: str
    context: dict[str, Any] = Field(default_factory=dict)


class CycleError(DomainRuleError):
    code: str = "CYCLE_DETECTED"
    message: str = "Ciclo detectado en grafo de prerrequisitos"


class WeightError(DomainRuleError):
    code: str = "WEIGHT_SUM_INVALID"
    message: str = "Suma de pesos :TESTS debe ser 1.0"


class BoundError(DomainRuleError):
    code: str = "BOUND_VIOLATION"
    message: str = "Valor fuera de rango permitido"


class ParseError(DomainRuleError):
    code: str = "LATEX_PARSE_ERROR"
    message: str = "LaTeX no parseable por SymPy"


class TransitionError(DomainRuleError):
    code: str = "INVALID_TRANSITION"
    message: str = "Transición de estado de propuesta no permitida"


# ── Rule Functions ───────────────────────────────────────────────────────


def validate_prerequisite_dag(conceptos: list[Concepto]) -> Result[None, CycleError]:
    """
    RV-01: Verifica que :PREREQUISITE_OF no introduce ciclos (Kahn's algorithm).
    """
    # Construir grafo de adyacencia
    codigo_to_idx = {c.codigo: i for i, c in enumerate(conceptos)}
    n = len(conceptos)
    adj: list[list[int]] = [[] for _ in range(n)]
    indegree = [0] * n

    for concepto in conceptos:
        u = codigo_to_idx[concepto.codigo]
        for prereq_codigo in concepto.prerequisitos_codigos:
            if prereq_codigo in codigo_to_idx:
                v = codigo_to_idx[prereq_codigo]
                adj[v].append(u)  # prereq -> concepto
                indegree[u] += 1

    # Kahn's algorithm
    queue = [i for i in range(n) if indegree[i] == 0]
    visited = 0

    while queue:
        u = queue.pop(0)
        visited += 1
        for v in adj[u]:
            indegree[v] -= 1
            if indegree[v] == 0:
                queue.append(v)

    if visited != n:
        # Encontrar ciclo para contexto
        return Failure(CycleError(context={"conceptos_count": n, "visited": visited}))

    return Success(None)


def validate_test_weights_sum(
    ejercicio_id: str,
    tests: list[tuple[str, float, bool]],  # (concepto_codigo, peso, es_principal)
) -> Result[None, WeightError]:
    """
    RV-02: Suma de pesos en :TESTS salientes = 1.0 ± 0.001.
    """
    total = sum(peso for _, peso, _ in tests)
    if abs(total - 1.0) > 0.001:
        return Failure(
            WeightError(context={"ejercicio_id": ejercicio_id, "suma_pesos": total, "tests": tests})
        )
    return Success(None)


def validate_mastery_bounds(nivel: float) -> Result[None, BoundError]:
    """
    RV-03: MasteryLevel.nivel siempre en [0.0, 1.0].
    """
    if not 0.0 <= nivel <= 1.0:
        return Failure(BoundError(context={"nivel": nivel, "min": 0.0, "max": 1.0}))
    return Success(None)


def validate_latex_parseable(latex: str) -> Result[SymPyExpr, ParseError]:
    """
    RV-04: latex2sympy2.latex2sympy(latex) no lanza excepción.
    """
    try:
        import latex2sympy2 as l2s

        expr = l2s.latex2sympy(latex)
        return Success(expr)
    except Exception as e:
        return Failure(ParseError(context={"latex": latex, "error": str(e)}))


# ── Reglas v2 (memoria conversacional) ───────────────────────────────────

_PASOS_MASTERY: dict[Intensidad, float] = {
    Intensidad.LEVE: 0.05,
    Intensidad.MODERADA: 0.15,
    Intensidad.FUERTE: 0.25,
}

_TRANSICIONES: dict[EstadoPropuesta, frozenset[EstadoPropuesta]] = {
    EstadoPropuesta.PENDIENTE: frozenset({EstadoPropuesta.APROBADA, EstadoPropuesta.DESCARTADA}),
    EstadoPropuesta.APROBADA: frozenset({EstadoPropuesta.REVERTIDA}),
    EstadoPropuesta.DESCARTADA: frozenset(),
    EstadoPropuesta.REVERTIDA: frozenset(),
}


def apply_mastery_step(
    nivel_actual: float, direccion: Direccion, intensidad: Intensidad | None
) -> float:
    """
    RV-07: paso de dominio -/+0.05/0.15/0.25 (leve/moderada/fuerte), acotado a [0, 1].

    La dirección neutra (o sin intensidad) no modifica el nivel.
    """
    if direccion is Direccion.NEUTRA or intensidad is None:
        return nivel_actual
    paso = _PASOS_MASTERY[intensidad]
    signo = -1.0 if direccion is Direccion.DIFICULTAD else 1.0
    return round(min(1.0, max(0.0, nivel_actual + signo * paso)), 4)


def validate_proposal_transition(
    actual: EstadoPropuesta, nuevo: EstadoPropuesta
) -> Result[None, TransitionError]:
    """RV-08 (RN-08): pendiente→aprobada|descartada; aprobada→revertida."""
    if nuevo not in _TRANSICIONES[actual]:
        return Failure(TransitionError(context={"actual": actual.value, "nuevo": nuevo.value}))
    return Success(None)


def validate_estimacion_inicial(valor: float) -> Result[None, BoundError]:
    """RV-10: estimación inicial en [0.0, 1.0] (igual que RV-03)."""
    if not 0.0 <= valor <= 1.0:
        return Failure(BoundError(context={"estimacion_inicial": valor, "min": 0.0, "max": 1.0}))
    return Success(None)


# ── RV-09: nombres de archivo de documentos ─────────────────────────────

_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)
_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_MAX_FILENAME_LEN = 120


def _clean_part(text: str) -> str:
    text = _INVALID_FILENAME_CHARS.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip(" .")


def safe_document_filename(fecha: date, titulo: str, variante: str | None) -> str:
    """RV-09: ``AAAA-MM-DD Título[ - variante].pdf`` válido en Windows (≤ 120 car.)."""
    titulo_limpio = _clean_part(titulo) or "Documento"
    if titulo_limpio.split(".")[0].upper() in _RESERVED_NAMES:
        titulo_limpio += "_"
    sufijo = ""
    if variante:
        variante_limpia = _clean_part(variante)
        if variante_limpia:
            sufijo = f" - {variante_limpia}"
    prefijo = f"{fecha.isoformat()} "
    disponible = _MAX_FILENAME_LEN - len(prefijo) - len(".pdf") - len(sufijo)
    cuerpo = titulo_limpio[: max(disponible, 1)].rstrip(" .")
    return f"{prefijo}{cuerpo}{sufijo}.pdf"
