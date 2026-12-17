"""Motor de clasificación de errores determinista (reglas puras, sin LLM)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

import sympy as sp
from pydantic import BaseModel, ConfigDict
from returns.result import Failure, Result, Success

from mathtutor.domain.value_objects import ErrorClassification, StepValidation, SymPyExpr


class ClassificationError(BaseModel):
    """Error en clasificación de errores."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    code: str
    message: str


class ErrorClassifierEngine(Protocol):
    """Motor de reglas puro para clasificar errores matemáticos."""

    def classify(
        self, validation: StepValidation, expected_expr: SymPyExpr
    ) -> Result[ErrorClassification, ClassificationError]: ...

    def register_rule(
        self,
        condition: Callable[[StepValidation, SymPyExpr], bool],
        patron_codigo: str,
        priority: int = 0,
    ) -> None: ...

    def get_all_patterns(self) -> list[str]: ...


# ── Default Rule Engine Implementation ──────────────────────────────────


class DefaultErrorClassifierEngine:
    """Implementación por defecto con reglas hardcodeadas para MVP."""

    def __init__(self) -> None:
        self._rules: list[tuple[int, Callable[[StepValidation, SymPyExpr], bool], str]] = []
        self._register_default_rules()

    def _register_default_rules(self) -> None:
        # Prioridad alta = se evalúa primero
        self.register_rule(_detect_missing_chain_rule, "ERR-CHAIN-RULE", priority=10)
        self.register_rule(_detect_sign_error, "ERR-SIGN-ERROR", priority=9)
        self.register_rule(_detect_lhopital_misuse, "ERR-LHOPITAL-MISUSE", priority=8)
        self.register_rule(_detect_limit_indeterminate_not_resolved, "ERR-LIM-INDET", priority=7)
        self.register_rule(_detect_integral_constant_missing, "ERR-INT-CONSTANT", priority=6)
        self.register_rule(
            _detect_algebraic_simplification_error, "ERR-ALGEBRA-SIMPLIFY", priority=5
        )
        self.register_rule(_detect_domain_error, "ERR-DOMAIN-VIOLATION", priority=4)
        # Fallback genérico (prioridad más baja)
        self.register_rule(lambda v, e: True, "ERR-UNCATEGORIZED", priority=0)

    def register_rule(
        self,
        condition: Callable[[StepValidation, SymPyExpr], bool],
        patron_codigo: str,
        priority: int = 0,
    ) -> None:
        self._rules.append((priority, condition, patron_codigo))
        # Ordenar por prioridad descendente
        self._rules.sort(key=lambda x: -x[0])

    def classify(
        self, validation: StepValidation, expected_expr: SymPyExpr
    ) -> Result[ErrorClassification, ClassificationError]:
        if validation.es_correcto:
            return Failure(
                ClassificationError(
                    code="NOT_AN_ERROR",
                    message="No se puede clasificar un paso correcto como error",
                )
            )

        try:
            for _, condition, patron_codigo in self._rules:
                if condition(validation, expected_expr):
                    confianza = 0.95 if patron_codigo != "ERR-UNCATEGORIZED" else 0.5
                    return Success(
                        ErrorClassification(
                            patron_codigo=patron_codigo,
                            paso=validation.paso_numero,
                            confianza=confianza,
                            es_nueva_instancia=False,  # Se resuelve en UpdateGraphNode
                        )
                    )
            # Nunca llega aquí por fallback
            return Failure(
                ClassificationError(
                    code="CLASSIFICATION_FAILED", message="No se pudo clasificar el error"
                )
            )
        except Exception as e:
            return Failure(
                ClassificationError(
                    code="CLASSIFICATION_EXCEPTION", message=f"Error en motor de clasificación: {e}"
                )
            )

    def get_all_patterns(self) -> list[str]:
        return [patron for _, _, patron in self._rules]


# ── Rule Functions (Pure, Testable) ────────────────────────────────────


def _detect_missing_chain_rule(validation: StepValidation, expected: SymPyExpr) -> bool:
    """Detecta si la derivada omite multiplicar por derivada interna (regla de la cadena)."""
    try:
        expr = sp.sympify(validation.expresion_sympy)

        # La regla de la cadena se aplica a funciones compuestas f(g(x))
        # Si expected es una derivada, debería tener la forma f'(g(x)) * g'(x)
        # El error típico es tener solo f'(g(x)) sin g'(x)

        # Heurística: expected es un producto (Mul) con múltiples factores
        # y expr es uno de los factores (faltando el otro factor = derivada interna)
        if not isinstance(expected, sp.Mul):
            return False

        # expected es un producto, verificar si expr es un subconjunto de sus factores
        expected_factors = set(expected.args) if isinstance(expected, sp.Mul) else {expected}
        actual_factors = set(expr.args) if isinstance(expr, sp.Mul) else {expr}

        # Si expr está contenido en expected (es un factor) pero expected tiene más factores
        return actual_factors.issubset(expected_factors) and len(expected_factors) > len(
            actual_factors
        )
    except Exception:
        return False


def _detect_sign_error(validation: StepValidation, expected: SymPyExpr) -> bool:
    """Detecta error de signo (expresión correcta pero signo opuesto)."""
    try:
        expr = sp.sympify(validation.expresion_sympy)
        return bool(sp.simplify(expr + expected) == 0)
    except Exception:
        return False


def _detect_lhopital_misuse(validation: StepValidation, expected: SymPyExpr) -> bool:
    """Detecta mal uso de L'Hôpital (derivar sin indeterminación 0/0 o ∞/∞)."""
    latex = validation.latex_original.lower()
    return "l'hopital" in latex or "lhopital" in latex or "l'hôpital" in latex


def _detect_limit_indeterminate_not_resolved(
    validation: StepValidation, expected: SymPyExpr
) -> bool:
    """Detecta indeterminación 0/0 o ∞/∞ sin resolver."""
    latex = validation.latex_original
    # Busca patrones de límite con fracción que se evalúa a 0/0 o ∞/∞
    # Formatos: "0/0", "∞/∞", "oo/oo", "\frac{0}{0}", "\frac{\infty}{\infty}"
    has_indeterminate = (
        "0/0" in latex
        or "∞/∞" in latex
        or "oo/oo" in latex
        or r"\frac{0}{0}" in latex
        or r"\frac{\infty}{\infty}" in latex
        or r"\frac{oo}{oo}" in latex
    )
    return "lim" in latex.lower() and has_indeterminate


def _detect_integral_constant_missing(validation: StepValidation, expected: SymPyExpr) -> bool:
    """Detecta constante de integración faltante (+ C)."""
    expr = sp.sympify(validation.expresion_sympy)
    # Integral indefinida: expected tiene + C (símbolo) o constante numérica que expr no tiene
    if isinstance(expected, sp.Add):
        # Verificar si expected tiene un término que es constante de integración
        # (símbolo 'C' o 'c', o constante numérica)
        def is_integration_constant(arg: SymPyExpr) -> bool:
            return arg.free_symbols == set() or (
                isinstance(arg, sp.Symbol) and arg.name in ("C", "c")
            )

        has_constant = any(is_integration_constant(arg) for arg in expected.args)

        if isinstance(expr, sp.Add):
            expr_has_constant = any(is_integration_constant(arg) for arg in expr.args)
        else:
            expr_has_constant = is_integration_constant(expr)

        return has_constant and not expr_has_constant
    return False


def _detect_algebraic_simplification_error(validation: StepValidation, expected: SymPyExpr) -> bool:
    """Detecta error de simplificación algebraica (factorización, expansión)."""
    try:
        expr = sp.sympify(validation.expresion_sympy)
        # Equivalentes simbólicamente pero forma diferente
        return sp.simplify(expr - expected) == 0 and str(expr) != str(expected)
    except Exception:
        return False


def _detect_domain_error(validation: StepValidation, expected: SymPyExpr) -> bool:
    """Detecta violación de dominio (raíz de negativo, log de ≤0, división por 0)."""
    latex = validation.latex_original.lower()
    domain_keywords = ["sqrt(-", "log(0", "log(-", "ln(0", "ln(-", "/0", "div(0"]
    return any(kw in latex for kw in domain_keywords)


# Factory function
def create_error_classifier() -> DefaultErrorClassifierEngine:
    return DefaultErrorClassifierEngine()
