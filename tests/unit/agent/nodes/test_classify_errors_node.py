"""Tests unitarios para ClassifyErrorsNode."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
import sympy as sp
from returns.result import Failure, Success

if TYPE_CHECKING:
    from mathtutor.graph.repositories import EjercicioRepository

from mathtutor.agent.nodes.classify_errors import ClassifyErrorsNode
from mathtutor.agent.state import (
    AgentState,
    OCRResult,
    PasoMatematico,
    StepValidation,
)
from mathtutor.agent.tools.error_classifier import DefaultErrorClassifierEngine
from mathtutor.graph.repositories import EjercicioRepository


@pytest.fixture
def mock_exercise_repo():
    """Mock del repositorio de ejercicios."""
    mock = MagicMock(spec=EjercicioRepository)
    return mock


@pytest.fixture
def mock_error_classifier():
    """Mock del clasificador de errores."""
    mock = MagicMock(spec=DefaultErrorClassifierEngine)
    return mock


@pytest.fixture
def state_with_incorrect_steps():
    """Estado con pasos incorrectos para clasificar."""
    validaciones = [
        StepValidation(
            paso_numero=1,
            latex_original=r"\cos(x^2)",
            latex_normalizado=r"cos(x**2)",
            expresion_sympy=sp.srepr(sp.cos(sp.Symbol("x") ** 2)),
            es_correcto=False,
            tipo_error=None,
            mensaje_feedback="",
        ),
        StepValidation(
            paso_numero=2,
            latex_original=r"-2x",
            latex_normalizado=r"-2*x",
            expresion_sympy=sp.srepr(-2 * sp.Symbol("x")),
            es_correcto=False,
            tipo_error=None,
            mensaje_feedback="",
        ),
        StepValidation(
            paso_numero=3,
            latex_original=r"x^2",
            latex_normalizado=r"x**2",
            expresion_sympy=sp.srepr(sp.Symbol("x") ** 2),
            es_correcto=True,
            tipo_error=None,
            mensaje_feedback="Correcto",
        ),
    ]
    return AgentState(
        request_id="test-1",
        ejercicio_id="ej-001",
        imagenes=[b"fake"],
        ocr_result=OCRResult(
            latex_raw=r"\cos(x^2)\n-2x\nx^2",
            pasos_structurados=[
                PasoMatematico(numero=1, latex=r"\cos(x^2)"),
                PasoMatematico(numero=2, latex=r"-2x"),
                PasoMatematico(numero=3, latex=r"x^2"),
            ],
            strategy_used="mock",
            confidence=1.0,
            fallback_used=False,
            imagenes_paths=[],
        ),
        ocr_corrected_latex=r"2x\cos(x^2)\n2x\nx^2",  # Expresión esperada
        validaciones=validaciones,
        alumna_id="alumna_principal",
    )


@pytest.fixture
def state_no_errors():
    """Estado sin errores (todos los pasos correctos)."""
    validaciones = [
        StepValidation(
            paso_numero=1,
            latex_original=r"2x\cos(x^2)",
            latex_normalizado=r"2*x*cos(x**2)",
            expresion_sympy=sp.srepr(2 * sp.Symbol("x") * sp.cos(sp.Symbol("x") ** 2)),
            es_correcto=True,
            tipo_error=None,
            mensaje_feedback="Correcto",
        ),
    ]
    return AgentState(
        request_id="test-2",
        ejercicio_id="ej-001",
        imagenes=[b"fake"],
        ocr_result=OCRResult(
            latex_raw=r"2x\cos(x^2)",
            pasos_structurados=[PasoMatematico(numero=1, latex=r"2x\cos(x^2)")],
            strategy_used="mock",
            confidence=1.0,
            fallback_used=False,
            imagenes_paths=[],
        ),
        validaciones=validaciones,
        alumna_id="alumna_principal",
    )


@pytest.fixture
def state_without_validaciones():
    """Estado sin validaciones."""
    return AgentState(
        request_id="test-3",
        ejercicio_id="ej-001",
        imagenes=[b"fake"],
        alumna_id="alumna_principal",
    )


class TestClassifyErrorsNode:
    """Tests para ClassifyErrorsNode."""

    @pytest.mark.asyncio
    async def test_classify_errors_success(
        self, state_with_incorrect_steps, mock_error_classifier, mock_exercise_repo
    ):
        """Test clasificación exitosa de errores."""
        # Configurar mocks para devolver clasificaciones específicas
        from mathtutor.domain.value_objects import ErrorClassification

        def mock_classify(validation, expected):
            if validation.paso_numero == 1:
                return Success(
                    ErrorClassification(
                        patron_codigo="ERR-CHAIN-RULE",
                        paso=1,
                        confianza=0.95,
                        es_nueva_instancia=True,
                    )
                )
            elif validation.paso_numero == 2:
                return Success(
                    ErrorClassification(
                        patron_codigo="ERR-SIGN-ERROR",
                        paso=2,
                        confianza=0.9,
                        es_nueva_instancia=True,
                    )
                )
            return Failure(Exception("No error"))

        mock_error_classifier.classify = mock_classify

        node = ClassifyErrorsNode(
            error_classifier=mock_error_classifier, exercise_repo=mock_exercise_repo
        )
        result = await node(state_with_incorrect_steps)

        assert result.current_node == "update_graph"
        assert result.errores_clasificados is not None
        assert len(result.errores_clasificados) == 2  # Solo pasos incorrectos

        # Verificar códigos de error
        codigos = [e.patron_codigo for e in result.errores_clasificados]
        assert "ERR-CHAIN-RULE" in codigos
        assert "ERR-SIGN-ERROR" in codigos

    @pytest.mark.asyncio
    async def test_classify_no_errors(
        self, state_no_errors, mock_error_classifier, mock_exercise_repo
    ):
        """Test cuando no hay errores que clasificar."""
        node = ClassifyErrorsNode(
            error_classifier=mock_error_classifier, exercise_repo=mock_exercise_repo
        )
        result = await node(state_no_errors)

        assert result.current_node == "update_graph"
        assert result.errores_clasificados == []
        # No debe llamar al clasificador
        mock_error_classifier.classify.assert_not_called()

    @pytest.mark.asyncio
    async def test_classify_no_validaciones(
        self, state_without_validaciones, mock_error_classifier, mock_exercise_repo
    ):
        """Test cuando no hay validaciones previas."""
        node = ClassifyErrorsNode(
            error_classifier=mock_error_classifier, exercise_repo=mock_exercise_repo
        )
        result = await node(state_without_validaciones)

        assert result.current_node == "update_graph"
        assert result.errores_clasificados == []

    @pytest.mark.asyncio
    async def test_classify_error_classifier_failure(
        self, state_with_incorrect_steps, mock_error_classifier, mock_exercise_repo
    ):
        """Test cuando clasificador falla - usa fallback ERR-UNCATEGORIZED."""
        mock_error_classifier.classify = lambda v, e: Failure(Exception("Classifier error"))

        node = ClassifyErrorsNode(
            error_classifier=mock_error_classifier, exercise_repo=mock_exercise_repo
        )
        result = await node(state_with_incorrect_steps)

        assert result.current_node == "update_graph"
        # Debe manejar el error y usar fallback ERR-UNCATEGORIZED
        assert len(result.errores_clasificados) == 2
        assert all(e.patron_codigo == "ERR-UNCATEGORIZED" for e in result.errores_clasificados)
        assert all(e.confianza == 0.5 for e in result.errores_clasificados)

    @pytest.mark.asyncio
    async def test_classify_multiple_errors_same_pattern(
        self, mock_error_classifier, mock_exercise_repo
    ):
        """Test múltiples pasos con mismo patrón de error."""
        validaciones = [
            StepValidation(
                paso_numero=1,
                latex_original=r"\cos(x^2)",
                latex_normalizado=r"cos(x**2)",
                expresion_sympy=sp.srepr(sp.cos(sp.Symbol("x") ** 2)),
                es_correcto=False,
                tipo_error=None,
                mensaje_feedback="",
            ),
            StepValidation(
                paso_numero=2,
                latex_original=r"\cos(x^3)",
                latex_normalizado=r"cos(x**3)",
                expresion_sympy=sp.srepr(sp.cos(sp.Symbol("x") ** 3)),
                es_correcto=False,
                tipo_error=None,
                mensaje_feedback="",
            ),
        ]

        state = AgentState(
            request_id="test-4",
            ejercicio_id="ej-001",
            imagenes=[b"fake"],
            ocr_result=OCRResult(
                latex_raw=r"\cos(x^2)\n\cos(x^3)",
                pasos_structurados=[
                    PasoMatematico(numero=1, latex=r"\cos(x^2)"),
                    PasoMatematico(numero=2, latex=r"\cos(x^3)"),
                ],
                strategy_used="mock",
                confidence=1.0,
                fallback_used=False,
                imagenes_paths=[],
            ),
            ocr_corrected_latex=r"2x\cos(x^2)\n3x^2\cos(x^3)",
            validaciones=validaciones,
            alumna_id="alumna_principal",
        )

        from mathtutor.domain.value_objects import ErrorClassification

        def mock_classify(validation, expected):
            return Success(
                ErrorClassification(
                    patron_codigo="ERR-CHAIN-RULE",
                    paso=validation.paso_numero,
                    confianza=0.95,
                    es_nueva_instancia=(validation.paso_numero == 1),
                )
            )

        mock_error_classifier.classify = mock_classify

        node = ClassifyErrorsNode(
            error_classifier=mock_error_classifier, exercise_repo=mock_exercise_repo
        )
        result = await node(state)

        assert result.current_node == "update_graph"
        assert len(result.errores_clasificados) == 2
        # Solo el primero es nueva instancia
        assert result.errores_clasificados[0].es_nueva_instancia is True
        assert result.errores_clasificados[1].es_nueva_instancia is False


class TestClassifyErrorsNodeLogging:
    """Tests para logging y streaming."""

    @pytest.mark.asyncio
    async def test_emit_node_start_called(
        self, state_with_incorrect_steps, mock_error_classifier, mock_exercise_repo
    ):
        node = ClassifyErrorsNode(
            error_classifier=mock_error_classifier, exercise_repo=mock_exercise_repo
        )
        calls = []

        def spy(state, message):
            calls.append((state, message))

        node._emit_node_start = spy
        await node(state_with_incorrect_steps)

        assert len(calls) == 1
        assert "Clasificando errores" in calls[0][1]

    @pytest.mark.asyncio
    async def test_emit_progress_per_error(
        self, state_with_incorrect_steps, mock_error_classifier, mock_exercise_repo
    ):
        from mathtutor.domain.value_objects import ErrorClassification

        def mock_classify(validation, expected):
            return Success(
                ErrorClassification(
                    patron_codigo="ERR-TEST",
                    paso=validation.paso_numero,
                    confianza=0.9,
                    es_nueva_instancia=True,
                )
            )

        mock_error_classifier.classify = mock_classify

        node = ClassifyErrorsNode(
            error_classifier=mock_error_classifier, exercise_repo=mock_exercise_repo
        )
        calls = []

        def spy(state, message, data=None):
            calls.append((state, message, data))

        node._emit_progress = spy
        await node(state_with_incorrect_steps)

        # Debe emitir progreso para cada error clasificado
        progress_calls = [c for c in calls if "Clasificando error" in c[1]]
        assert len(progress_calls) == 2
        assert progress_calls[0][2]["paso"] == 1
        assert progress_calls[1][2]["paso"] == 2

    @pytest.mark.asyncio
    async def test_emit_node_end_with_count(
        self, state_with_incorrect_steps, mock_error_classifier, mock_exercise_repo
    ):
        from mathtutor.domain.value_objects import ErrorClassification

        def mock_classify(validation, expected):
            return Success(
                ErrorClassification(
                    patron_codigo="ERR-TEST",
                    paso=validation.paso_numero,
                    confianza=0.9,
                    es_nueva_instancia=True,
                )
            )

        mock_error_classifier.classify = mock_classify

        node = ClassifyErrorsNode(
            error_classifier=mock_error_classifier, exercise_repo=mock_exercise_repo
        )
        calls = []

        def spy(state, message, data=None):
            calls.append((state, message, data))

        node._emit_node_end = spy
        await node(state_with_incorrect_steps)

        assert len(calls) == 1
        assert "completada" in calls[0][1]
        assert calls[0][2]["errores_detectados"] == 2


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
