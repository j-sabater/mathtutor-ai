"""Dominio puro: entidades, value objects, eventos y reglas de negocio."""

from mathtutor.domain.entities import (
    Concepto,
    Ejercicio,
    Intento,
    PatronDeError,
    SesionEstudio,
    User,
)
from mathtutor.domain.events import (
    ApunteGenerado,
    DomainEvent,
    EjercicioRecomendado,
    IntentoCorregido,
    IntentoCreado,
    MasteryActualizado,
    PatronErrorDetectado,
)
from mathtutor.domain.rules import (
    BoundError,
    ConfidenceError,
    CycleError,
    ParseError,
    SequenceError,
    WeightError,
    validate_latex_parseable,
    validate_mastery_bounds,
    validate_ocr_confidence,
    validate_paso_sequencial,
    validate_prerequisite_dag,
    validate_test_weights_sum,
)
from mathtutor.domain.value_objects import (
    LatexString,
    MasterySnapshot,
    PasoMatematico,
    PatronErrorRef,
)

__all__ = [
    # Entidades
    "Concepto",
    "Ejercicio",
    "Intento",
    "PatronDeError",
    "User",
    "SesionEstudio",
    # Value Objects
    "PasoMatematico",
    "PatronErrorRef",
    "MasterySnapshot",
    "LatexString",
    # Eventos
    "DomainEvent",
    "IntentoCreado",
    "IntentoCorregido",
    "MasteryActualizado",
    "PatronErrorDetectado",
    "EjercicioRecomendado",
    "ApunteGenerado",
    # Reglas y Errores
    "validate_prerequisite_dag",
    "validate_test_weights_sum",
    "validate_mastery_bounds",
    "validate_latex_parseable",
    "validate_ocr_confidence",
    "validate_paso_sequencial",
    "CycleError",
    "WeightError",
    "BoundError",
    "ParseError",
    "ConfidenceError",
    "SequenceError",
]
