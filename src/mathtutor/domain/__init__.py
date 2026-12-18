"""Dominio puro: entidades, memoria v2, eventos y reglas de negocio."""

from mathtutor.domain.entities import Concepto, Ejercicio, User
from mathtutor.domain.events import (
    DomainEvent,
    PropuestaAprobada,
    PropuestaCreada,
    PropuestaDescartada,
    PropuestaRevertida,
)
from mathtutor.domain.rules import (
    BoundError,
    CycleError,
    ParseError,
    TransitionError,
    WeightError,
    apply_mastery_step,
    validate_estimacion_inicial,
    validate_latex_parseable,
    validate_mastery_bounds,
    validate_prerequisite_dag,
    validate_proposal_transition,
    validate_test_weights_sum,
)
from mathtutor.domain.value_objects import LatexString

__all__ = [
    # Entidades
    "Concepto",
    "Ejercicio",
    "User",
    # Value Objects
    "LatexString",
    # Eventos
    "DomainEvent",
    "PropuestaCreada",
    "PropuestaAprobada",
    "PropuestaDescartada",
    "PropuestaRevertida",
    # Reglas y Errores
    "validate_prerequisite_dag",
    "validate_test_weights_sum",
    "validate_mastery_bounds",
    "validate_latex_parseable",
    "CycleError",
    "WeightError",
    "BoundError",
    "ParseError",
    "TransitionError",
    "apply_mastery_step",
    "validate_proposal_transition",
    "validate_estimacion_inicial",
]
