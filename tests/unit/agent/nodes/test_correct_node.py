"""Tests unitarios para CorrectNode."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock

import pytest
import sympy as sp
from returns.result import Failure, Success

if TYPE_CHECKING:
    pass

from mathtutor.agent.nodes.correct import CorrectNode
from mathtutor.agent.state import AgentState, OCRResult, PasoMatematico
from mathtutor.agent.tools.protocols import (
    ParseLatexRequest,
    ParseLatexResponse,
    SymPyToolProtocol,
)
from mathtutor.domain.entities import BloqueConcepto, Concepto, Ejercicio, TipoEjercicio
from mathtutor.graph.repositories import EjercicioWithConceptos, TestRelationDTO


@pytest.fixture
def mock_exercise_repo():
    """Mock del repositorio de ejercicios con solución canónica."""
    from datetime import UTC, datetime

    from mathtutor.graph.repositories import EjercicioRepository

    mock = MagicMock(spec=EjercicioRepository)
    ejercicio = Ejercicio(
        id="ej-001",
        enunciado_latex=r"\frac{d}{dx}\sin(x^2)",
        enunciado_texto="Deriva sen(x^2)",
        tipo=TipoEjercicio.DERIVAR_FUNCION,
        dificultad=3,
        tiempo_estimado=5,
        fuente="banco_ejercicios",
        solucion_canonica_latex=r"2x\cos(x^2)",
        pasos_solucion=[r"2x\cos(x^2)"],
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    concepto = Concepto(
        id="concepto-1",
        codigo="DER-03",
        nombre="Regla de la cadena",
        bloque=BloqueConcepto.DERIVADAS,
        nivel=2,
        descripcion="Regla de la cadena para derivadas",
        latex_definicion=r"\frac{d}{dx}f(g(x)) = f'(g(x))g'(x)",
        prerequisitos_codigos=["DER-02"],
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    test_relation = TestRelationDTO(concepto=concepto, peso=1.0, es_principal=True)
    ejercicio_with_conceptos = EjercicioWithConceptos(ejercicio=ejercicio, tests=[test_relation])
    mock.get_ejercicio_with_conceptos = AsyncMock(return_value=Success(ejercicio_with_conceptos))
    return mock


@pytest.fixture
def mock_sympy_tool():
    """Mock de SymPyToolProtocol."""
    mock = MagicMock(spec=SymPyToolProtocol)

    # Mock parse_latex para expresiones válidas
    async def mock_parse(req: ParseLatexRequest):
        latex = req.latex
        # Normalizar: manejar dobles backslashes
        norm = latex.replace("\\\\", "\\")

        # cos(x^2) - paso del alumno (incorrecto, falta 2x)
        if "cos" in norm and "x^2" in norm and "2" not in norm:
            return Success(
                ParseLatexResponse(
                    expr_repr="cos(x**2)",
                    expr_serialized=sp.srepr(sp.cos(sp.Symbol("x") ** 2)),
                    free_symbols=["x"],
                )
            )
        # -2x*cos(x^2) - error de signo
        elif norm.startswith("-") and ("2x" in norm or "2*x" in norm) and "cos" in norm:
            return Success(
                ParseLatexResponse(
                    expr_repr="-2*x*cos(x**2)",
                    expr_serialized=sp.srepr(-2 * sp.Symbol("x") * sp.cos(sp.Symbol("x") ** 2)),
                    free_symbols=["x"],
                )
            )
        # 2x*cos(x^2) - paso canónico correcto (contiene 2x o 2*x y cos)
        elif ("2x" in norm or "2*x" in norm) and "cos" in norm:
            return Success(
                ParseLatexResponse(
                    expr_repr="2*x*cos(x**2)",
                    expr_serialized=sp.srepr(2 * sp.Symbol("x") * sp.cos(sp.Symbol("x") ** 2)),
                    free_symbols=["x"],
                )
            )
        # -2x - error de signo
        elif norm in ("-2*x", "-2x"):
            return Success(
                ParseLatexResponse(
                    expr_repr="-2*x",
                    expr_serialized=sp.srepr(-2 * sp.Symbol("x")),
                    free_symbols=["x"],
                )
            )
        # 2x - derivada simple
        elif norm in ("2*x", "2x"):
            return Success(
                ParseLatexResponse(
                    expr_repr="2*x",
                    expr_serialized=sp.srepr(2 * sp.Symbol("x")),
                    free_symbols=["x"],
                )
            )
        else:
            # Genérico: intentar parsear con sympify
            try:
                expr = sp.sympify(norm)
                return Success(
                    ParseLatexResponse(
                        expr_repr=str(expr),
                        expr_serialized=sp.srepr(expr),
                        free_symbols=[str(s) for s in expr.free_symbols],
                    )
                )
            except Exception:
                # Fallback
                return Success(
                    ParseLatexResponse(
                        expr_repr=norm,
                        expr_serialized=sp.srepr(sp.Symbol("x")),
                        free_symbols=["x"] if "x" in norm else [],
                    )
                )

    mock.parse_latex = AsyncMock(side_effect=mock_parse)
    return mock


@pytest.fixture
def state_with_correct_step():
    """Estado con paso correcto (2x*cos(x^2))."""
    return AgentState(
        request_id="test-1",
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
    )


@pytest.fixture
def state_with_chain_rule_error():
    """Estado con error de regla de la cadena (cos(x^2) en lugar de 2x*cos(x^2))."""
    return AgentState(
        request_id="test-2",
        ejercicio_id="ej-001",
        imagenes=[b"fake"],
        ocr_result=OCRResult(
            latex_raw=r"\cos(x^2)",
            pasos_structurados=[PasoMatematico(numero=1, latex=r"\cos(x^2)")],
            strategy_used="mock",
            confidence=1.0,
            fallback_used=False,
            imagenes_paths=[],
        ),
    )


@pytest.fixture
def state_with_sign_error():
    """Estado con error de signo (-2x*cos(x^2) en lugar de 2x*cos(x^2))."""
    return AgentState(
        request_id="test-3",
        ejercicio_id="ej-001",
        imagenes=[b"fake"],
        ocr_result=OCRResult(
            latex_raw=r"-2x\cos(x^2)",
            pasos_structurados=[PasoMatematico(numero=1, latex=r"-2x\cos(x^2)")],
            strategy_used="mock",
            confidence=1.0,
            fallback_used=False,
            imagenes_paths=[],
        ),
    )


@pytest.fixture
def state_without_ocr():
    """Estado sin resultado OCR."""
    return AgentState(
        request_id="test-4",
        ejercicio_id="ej-001",
        imagenes=[b"fake"],
    )


class TestCorrectNode:
    """Tests para CorrectNode."""

    @pytest.mark.asyncio
    async def test_correct_step_success(
        self, state_with_correct_step, mock_sympy_tool, mock_exercise_repo
    ):
        """Test paso correcto detectado como correcto."""
        node = CorrectNode(sympy_tool=mock_sympy_tool, exercise_repo=mock_exercise_repo)
        result = await node(state_with_correct_step)

        assert result.current_node == "classify_errors"
        assert result.validaciones is not None
        assert len(result.validaciones) == 1
        assert result.validaciones[0].es_correcto is True
        assert result.validaciones[0].tipo_error is None
        assert result.puntuacion_global == 100.0

    @pytest.mark.asyncio
    async def test_correct_step_chain_rule_error(
        self, state_with_chain_rule_error, mock_sympy_tool, mock_exercise_repo
    ):
        """Test error de regla de la cadena detectado."""
        node = CorrectNode(sympy_tool=mock_sympy_tool, exercise_repo=mock_exercise_repo)
        result = await node(state_with_chain_rule_error)

        assert result.current_node == "classify_errors"
        assert result.validaciones is not None
        assert len(result.validaciones) == 1
        assert result.validaciones[0].es_correcto is False
        assert result.validaciones[0].tipo_error in (
            "ERR-CHAIN-RULE",
            "ERR-ALGEBRA-SIMPLIFY",
            "ERR-SIGN-ERROR",
        )
        assert result.puntuacion_global == 0.0

    @pytest.mark.asyncio
    async def test_correct_step_sign_error(
        self, state_with_sign_error, mock_sympy_tool, mock_exercise_repo
    ):
        """Test error de signo detectado."""
        node = CorrectNode(sympy_tool=mock_sympy_tool, exercise_repo=mock_exercise_repo)
        result = await node(state_with_sign_error)

        assert result.current_node == "classify_errors"
        assert result.validaciones is not None
        assert len(result.validaciones) == 1
        assert result.validaciones[0].es_correcto is False
        assert result.validaciones[0].tipo_error == "ERR-SIGN-ERROR"

    @pytest.mark.asyncio
    async def test_correct_no_ocr_result(
        self, state_without_ocr, mock_sympy_tool, mock_exercise_repo
    ):
        """Test falla cuando no hay resultado OCR."""
        node = CorrectNode(sympy_tool=mock_sympy_tool, exercise_repo=mock_exercise_repo)
        result = await node(state_without_ocr)

        assert result.current_node == "correct"
        assert result.error is not None
        assert "No hay pasos OCR" in result.error

    @pytest.mark.asyncio
    async def test_correct_exercise_not_found(self, state_with_correct_step, mock_sympy_tool):
        """Test falla cuando ejercicio no encontrado."""
        from returns.result import Failure

        mock_repo = MagicMock()
        mock_repo.get_ejercicio_with_conceptos = AsyncMock(
            return_value=Failure(Exception("Not found"))
        )

        node = CorrectNode(sympy_tool=mock_sympy_tool, exercise_repo=mock_repo)
        result = await node(state_with_correct_step)

        assert result.current_node == "correct"
        assert result.error is not None
        assert "no encontrado" in result.error

    @pytest.mark.asyncio
    async def test_correct_latex_parse_error(self, mock_exercise_repo):
        """Test manejo de error parseando LaTeX."""

        mock_tool = MagicMock(spec=SymPyToolProtocol)
        mock_tool.parse_latex = AsyncMock(return_value=Failure(Exception("Parse error")))

        state = AgentState(
            request_id="test-5",
            ejercicio_id="ej-001",
            imagenes=[b"fake"],
            ocr_result=OCRResult(
                latex_raw=r"x^2",
                pasos_structurados=[PasoMatematico(numero=1, latex=r"x^2")],
                strategy_used="mock",
                confidence=1.0,
                fallback_used=False,
                imagenes_paths=[],
            ),
        )

        node = CorrectNode(sympy_tool=mock_tool, exercise_repo=mock_exercise_repo)
        result = await node(state)

        assert result.current_node == "classify_errors"
        assert result.validaciones is not None
        assert len(result.validaciones) == 1
        assert result.validaciones[0].es_correcto is False
        assert result.validaciones[0].tipo_error == "ERR-PARSE-LATEX"

    @pytest.mark.asyncio
    async def test_correct_extra_step(self, mock_sympy_tool, mock_exercise_repo):
        """Test paso extra (más pasos del alumno que en solución canónica)."""
        state = AgentState(
            request_id="test-6",
            ejercicio_id="ej-001",
            imagenes=[b"fake"],
            ocr_result=OCRResult(
                latex_raw=r"2x\cos(x^2)\nx^3",
                pasos_structurados=[
                    PasoMatematico(numero=1, latex=r"2x\cos(x^2)"),
                    PasoMatematico(numero=2, latex=r"x^3"),
                ],
                strategy_used="mock",
                confidence=1.0,
                fallback_used=False,
                imagenes_paths=[],
            ),
        )

        node = CorrectNode(sympy_tool=mock_sympy_tool, exercise_repo=mock_exercise_repo)
        result = await node(state)

        assert result.current_node == "classify_errors"
        assert len(result.validaciones) == 2
        # Primer paso correcto
        assert result.validaciones[0].es_correcto is True
        # Segundo paso: extra step
        assert result.validaciones[1].es_correcto is False
        assert result.validaciones[1].tipo_error == "ERR-EXTRA-STEP"

    @pytest.mark.asyncio
    async def test_correct_with_corrected_latex(self, mock_sympy_tool, mock_exercise_repo):
        """Test usa ocr_corrected_latex como referencia para solución canónica."""
        state = AgentState(
            request_id="test-7",
            ejercicio_id="ej-001",
            imagenes=[b"fake"],
            ocr_result=OCRResult(
                latex_raw=r"\cos(x^2)",  # Original incorrecto
                pasos_structurados=[
                    PasoMatematico(numero=1, latex=r"2x\cos(x^2)")
                ],  # Corregido en pasos
                strategy_used="mock",
                confidence=1.0,
                fallback_used=False,
                imagenes_paths=[],
            ),
            ocr_corrected_latex=r"2x\cos(x^2)",  # Corregido por humano
        )

        node = CorrectNode(sympy_tool=mock_sympy_tool, exercise_repo=mock_exercise_repo)
        result = await node(state)

        # Debe usar el LaTeX corregido en pasos
        assert result.current_node == "classify_errors"
        assert result.validaciones[0].es_correcto is True


class TestCorrectNodeScoring:
    """Tests para cálculo de puntuación."""

    @pytest.mark.asyncio
    async def test_score_all_correct(
        self, state_with_correct_step, mock_sympy_tool, mock_exercise_repo
    ):
        """Test puntuación 100% cuando todos los pasos correctos."""
        node = CorrectNode(sympy_tool=mock_sympy_tool, exercise_repo=mock_exercise_repo)
        result = await node(state_with_correct_step)
        assert result.puntuacion_global == 100.0

    @pytest.mark.asyncio
    async def test_score_partial(self, mock_sympy_tool, mock_exercise_repo):
        """Test puntuación parcial."""
        state = AgentState(
            request_id="test-8",
            ejercicio_id="ej-001",
            imagenes=[b"fake"],
            ocr_result=OCRResult(
                latex_raw=r"2x\cos(x^2)\n\cos(x)",
                pasos_structurados=[
                    PasoMatematico(numero=1, latex=r"2x\cos(x^2)"),
                    PasoMatematico(numero=2, latex=r"\cos(x)"),
                ],
                strategy_used="mock",
                confidence=1.0,
                fallback_used=False,
                imagenes_paths=[],
            ),
        )

        node = CorrectNode(sympy_tool=mock_sympy_tool, exercise_repo=mock_exercise_repo)
        result = await node(state)

        # 1 correcto, 1 incorrecto = 50%
        assert result.puntuacion_global == 50.0


class TestCorrectNodeLogging:
    """Tests para logging y streaming."""

    @pytest.mark.asyncio
    async def test_emit_node_start_called(
        self, state_with_correct_step, mock_sympy_tool, mock_exercise_repo
    ):
        node = CorrectNode(sympy_tool=mock_sympy_tool, exercise_repo=mock_exercise_repo)
        calls = []

        def spy(state, message):
            calls.append((state, message))

        node._emit_node_start = spy
        await node(state_with_correct_step)

        assert len(calls) == 1
        assert "SymPy" in calls[0][1]

    @pytest.mark.asyncio
    async def test_emit_progress_per_step(self, mock_sympy_tool, mock_exercise_repo):
        state = AgentState(
            request_id="test-9",
            ejercicio_id="ej-001",
            imagenes=[b"fake"],
            ocr_result=OCRResult(
                latex_raw=r"2x\cos(x^2)\n3x^2",
                pasos_structurados=[
                    PasoMatematico(numero=1, latex=r"2x\cos(x^2)"),
                    PasoMatematico(numero=2, latex=r"3x^2"),
                ],
                strategy_used="mock",
                confidence=1.0,
                fallback_used=False,
                imagenes_paths=[],
            ),
        )

        node = CorrectNode(sympy_tool=mock_sympy_tool, exercise_repo=mock_exercise_repo)
        calls = []

        def spy(state, message, data=None):
            calls.append((state, message, data))

        node._emit_progress = spy
        await node(state)

        # Debe emitir progreso para cada paso
        progress_calls = [c for c in calls if "Validando paso" in c[1]]
        assert len(progress_calls) == 2
        assert progress_calls[0][2]["paso_actual"] == 1
        assert progress_calls[1][2]["paso_actual"] == 2

    @pytest.mark.asyncio
    async def test_emit_node_end_with_score(
        self, state_with_correct_step, mock_sympy_tool, mock_exercise_repo
    ):
        node = CorrectNode(sympy_tool=mock_sympy_tool, exercise_repo=mock_exercise_repo)
        calls = []

        def spy(state, message, data=None):
            calls.append((state, message, data))

        node._emit_node_end = spy
        await node(state_with_correct_step)

        assert len(calls) == 1
        assert "completada" in calls[0][1]
        assert calls[0][2]["puntuacion"] == 100.0
        assert calls[0][2]["pasos_correctos"] == 1
        assert calls[0][2]["total_pasos"] == 1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
