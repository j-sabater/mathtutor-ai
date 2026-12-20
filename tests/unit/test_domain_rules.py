"""Tests unitarios para reglas de dominio (RV-01 a RV-04)."""

from __future__ import annotations

import sympy as sp
from returns.result import Failure, Success

from mathtutor.domain.entities import BloqueConcepto, Concepto
from mathtutor.domain.rules import (
    CycleError,
    ParseError,
    WeightError,
    validate_latex_parseable,
    validate_mastery_bounds,
    validate_prerequisite_dag,
    validate_test_weights_sum,
)


class TestValidatePrerequisiteDAG:
    """Tests para RV-01: Validar DAG de prerrequisitos."""

    def test_valid_dag_no_cycles(self):
        conceptos = [
            Concepto(
                codigo="LIM-01",
                nombre="Límite",
                bloque=BloqueConcepto.LIMITES,
                nivel=1,
                descripcion="",
                latex_definicion="x",
                prerequisitos_codigos=[],
            ),
            Concepto(
                codigo="LIM-02",
                nombre="Límites laterales",
                bloque=BloqueConcepto.LIMITES,
                nivel=1,
                descripcion="",
                latex_definicion="x",
                prerequisitos_codigos=["LIM-01"],
            ),
            Concepto(
                codigo="LIM-03",
                nombre="L'Hôpital",
                bloque=BloqueConcepto.LIMITES,
                nivel=2,
                descripcion="",
                latex_definicion="x",
                prerequisitos_codigos=["LIM-01", "DER-01"],
            ),
        ]
        result = validate_prerequisite_dag(conceptos)
        assert isinstance(result, Success)

    def test_cycle_detected(self):
        # Crear ciclo: LIM-01 -> LIM-02 -> LIM-03 -> LIM-01
        conceptos = [
            Concepto(
                codigo="LIM-01",
                nombre="A",
                bloque=BloqueConcepto.LIMITES,
                nivel=1,
                descripcion="",
                latex_definicion="x",
                prerequisitos_codigos=["LIM-03"],
            ),
            Concepto(
                codigo="LIM-02",
                nombre="B",
                bloque=BloqueConcepto.LIMITES,
                nivel=1,
                descripcion="",
                latex_definicion="x",
                prerequisitos_codigos=["LIM-01"],
            ),
            Concepto(
                codigo="LIM-03",
                nombre="C",
                bloque=BloqueConcepto.LIMITES,
                nivel=1,
                descripcion="",
                latex_definicion="x",
                prerequisitos_codigos=["LIM-02"],
            ),
        ]
        result = validate_prerequisite_dag(conceptos)
        assert isinstance(result, Failure)
        assert isinstance(result.failure(), CycleError)


class TestValidateTestWeightsSum:
    """Tests para RV-02: Suma de pesos = 1.0."""

    def test_valid_weights_sum(self):
        tests = [("LIM-01", 0.6, True), ("LIM-02", 0.4, False)]
        result = validate_test_weights_sum("ej-1", tests)
        assert isinstance(result, Success)

    def test_invalid_weights_sum(self):
        tests = [("LIM-01", 0.5, True), ("LIM-02", 0.3, False)]  # Suma = 0.8
        result = validate_test_weights_sum("ej-1", tests)
        assert isinstance(result, Failure)
        assert isinstance(result.failure(), WeightError)

    def test_weights_tolerance(self):
        # 1.0 ± 0.001
        tests = [("LIM-01", 0.333, False), ("LIM-02", 0.333, False), ("LIM-03", 0.334, True)]
        result = validate_test_weights_sum("ej-1", tests)
        assert isinstance(result, Success)


class TestValidateMasteryBounds:
    """Tests para RV-03: Mastery en [0.0, 1.0]."""

    def test_valid_bounds(self):
        assert isinstance(validate_mastery_bounds(0.0), Success)
        assert isinstance(validate_mastery_bounds(0.5), Success)
        assert isinstance(validate_mastery_bounds(1.0), Success)

    def test_invalid_bounds(self):
        assert isinstance(validate_mastery_bounds(-0.1), Failure)
        assert isinstance(validate_mastery_bounds(1.1), Failure)
        assert isinstance(validate_mastery_bounds(-1.0), Failure)


class TestValidateLatexParseable:
    """Tests para RV-04: LaTeX parseable por SymPy."""

    def test_valid_latex(self):
        result = validate_latex_parseable(r"\frac{d}{dx}x^2")
        assert isinstance(result, Success)
        assert isinstance(result.unwrap(), sp.Expr)

    def test_invalid_latex(self):
        result = validate_latex_parseable("invalid{latex")
        assert isinstance(result, Failure)
        assert isinstance(result.failure(), ParseError)


class TestSafeDocumentFilename:
    """Tests para RV-09: nombres de archivo válidos en Windows."""

    def test_filename_quita_reservados_y_caracteres(self):
        from datetime import date

        from mathtutor.domain.rules import safe_document_filename

        f = date(2026, 12, 18)
        assert safe_document_filename(f, "CON", None).upper() != "CON.PDF"
        assert "CON." not in safe_document_filename(f, "CON", None)[11:]
        nombre = safe_document_filename(f, "Límite: ¿x→0?", None)
        assert not any(c in nombre for c in '<>:"/\\|?*')
        assert "a<b>:c" not in safe_document_filename(f, "a<b>:c", None)
        largo = safe_document_filename(f, "x" * 200, None)
        assert len(largo) <= 120
        assert largo.endswith(".pdf")
        assert not largo[:-4].endswith((" ", "."))

    def test_filename_con_variante(self):
        from datetime import date

        from mathtutor.domain.rules import safe_document_filename

        assert (
            safe_document_filename(date(2026, 12, 18), "Regla de la cadena", "enunciados")
            == "2026-12-18 Regla de la cadena - enunciados.pdf"
        )

    def test_filename_titulo_vacio(self):
        from datetime import date

        from mathtutor.domain.rules import safe_document_filename

        assert safe_document_filename(date(2026, 1, 2), "???", None) == "2026-01-02 Documento.pdf"
