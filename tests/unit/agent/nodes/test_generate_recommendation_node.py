"""Tests unitarios para GenerateRecommendationNode."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock

import pytest
from returns.result import Failure, Success

if TYPE_CHECKING:
    from mathtutor.graph.repositories import GraphRepository
    from mathtutor.llm.protocol import LLMProtocol

from mathtutor.agent.nodes.generate_recommendation import GenerateRecommendationNode
from mathtutor.agent.state import (
    AgentState,
    ErrorClassification,
    GraphUpdateResult,
    OCRResult,
    PasoMatematico,
    StepValidation,
)
from mathtutor.agent.tools.protocols import (
    ParseLatexRequest,
    ParseLatexResponse,
    SymPyToolProtocol,
)
from mathtutor.domain.entities import BloqueConcepto, Concepto
from mathtutor.graph.repositories import GraphRepository
from mathtutor.llm.protocol import LLMProtocol, LLMResponse

_INVALID_EXERCISE_JSON = (
    '{"enunciado_latex": "invalid{latex", "enunciado_texto": "test", '
    '"solucion_canonica_latex": "x", "pasos_solucion": ["x"], "metadata": {}}'
)
_VALID_EXERCISE_JSON = (
    '{"enunciado_latex": "x^2", "enunciado_texto": "x^2", '
    '"solucion_canonica_latex": "2x", "pasos_solucion": ["2x"], "metadata": {}}'
)


@pytest.fixture
def mock_graph_repo():
    """Mock del repositorio de grafo."""
    from types import SimpleNamespace

    mock = MagicMock(spec=GraphRepository)
    mock.create_exercise = AsyncMock(return_value=Success("ejercicio-gen-123"))

    # Create a proper profile object with model_dump method
    profile_obj = SimpleNamespace(
        alumna_id="alumna_principal",
        mastery={"DER-03": 0.4, "LIM-01": 0.8},
        errores_recientes=["ERR-CHAIN-RULE"],
        racha_aciertos=0,
        prerequisitos_faltantes={},
        patrones_recurrentes=[],
        intentos_recientes=[],
    )
    profile_obj.model_dump = lambda: {
        "alumna_id": "alumna_principal",
        "mastery": {"DER-03": 0.4, "LIM-01": 0.8},
        "errores_recientes": ["ERR-CHAIN-RULE"],
        "racha_aciertos": 0,
        "prerequisitos_faltantes": {},
        "patrones_recurrentes": [],
        "intentos_recientes": [],
    }

    mock.get_student_profile = AsyncMock(return_value=Success(profile_obj))
    mock.get_concepto_by_codigo = AsyncMock(
        return_value=Success(
            Concepto(
                codigo="DER-03",
                nombre="Regla de la cadena",
                bloque=BloqueConcepto.DERIVADAS,
                nivel=2,
                descripcion="Derivada de función compuesta",
                latex_definicion=r"(f \circ g)'",
            )
        )
    )
    return mock


# GenerateRecommendationNode no usa exercise_repo


@pytest.fixture
def mock_llm():
    """Mock del LLM."""
    mock = MagicMock(spec=LLMProtocol)

    # Respuesta JSON válida para generación de ejercicio
    valid_response = {
        "enunciado_latex": r"\frac{d}{dx}\cos(x^3)",
        "enunciado_texto": "Deriva cos(x^3)",
        "solucion_canonica_latex": r"-3x^2\sin(x^3)",
        "pasos_solucion": [r"-3x^2\sin(x^3)"],
        "metadata": {"tags": ["chain_rule", "trigonometric"], "dificultad": 3},
    }
    import json

    mock.generate = AsyncMock(
        return_value=Success(
            LLMResponse(
                text=json.dumps(valid_response),
                usage={"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
                model="test-model",
                provider="test",
            )
        )
    )
    return mock


@pytest.fixture
def mock_sympy_tool():
    """Mock de SymPyToolProtocol para validación."""
    mock = MagicMock(spec=SymPyToolProtocol)

    async def mock_parse(req: ParseLatexRequest):
        return Success(
            ParseLatexResponse(
                expr_repr=req.latex,
                expr_serialized=(
                    "Mul(Integer(-3), Pow(Symbol('x'), Integer(2)), "
                    "Sin(Pow(Symbol('x'), Integer(3))))"
                ),
                free_symbols=["x"],
            )
        )

    async def mock_equals(req):
        from mathtutor.agent.tools.protocols import EqualsResponse

        return Success(
            EqualsResponse(
                are_equal=True,
                confidence=1.0,
                method_used="symbolic",
                difference_simplified="0",
            )
        )

    mock.parse_latex = AsyncMock(side_effect=mock_parse)
    mock.equals = AsyncMock(side_effect=mock_equals)
    return mock


@pytest.fixture
def state_with_graph_update():
    """Estado con actualización de grafo completada."""
    return AgentState(
        request_id="test-1",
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
        validaciones=[
            StepValidation(
                paso_numero=1,
                latex_original=r"\cos(x^2)",
                latex_normalizado=r"cos(x**2)",
                expresion_sympy="cos(x**2)",
                es_correcto=False,
                tipo_error="ERR-CHAIN-RULE",
                mensaje_feedback="Falta regla de la cadena",
            ),
        ],
        errores_clasificados=[
            ErrorClassification(
                patron_codigo="ERR-CHAIN-RULE", paso=1, confianza=0.95, es_nueva_instancia=True
            ),
        ],
        puntuacion_global=0.0,
        alumna_id="alumna_principal",
        trace_id="trace-123",
        graph_update=GraphUpdateResult(
            mastery_actualizado={"DER-03": 0.3, "LIM-01": 0.8},
            errores_persistidos=[],
            recomendaciones_creadas=[],
        ),
    )


class TestGenerateRecommendationNode:
    """Tests para GenerateRecommendationNode."""

    @pytest.mark.asyncio
    async def test_generate_recommendation_success(
        self, state_with_graph_update, mock_graph_repo, mock_llm, mock_sympy_tool
    ):
        """Test generación exitosa de recomendación."""
        node = GenerateRecommendationNode(
            graph_repo=mock_graph_repo,
            llm=mock_llm,
            sympy_tool=mock_sympy_tool,
        )
        result = await node(state_with_graph_update)

        assert result.current_node == "done"
        assert result.ejercicio_recomendado_id == "ejercicio-gen-123"
        assert result.error is None

        # Verificar que LLM fue llamado
        mock_llm.generate.assert_called_once()
        # Verificar que ejercicio se persistió
        mock_graph_repo.create_exercise.assert_called_once()

    @pytest.mark.asyncio
    async def test_generate_recommendation_retry_on_invalid(
        self, state_with_graph_update, mock_graph_repo, mock_sympy_tool
    ):
        """Test retry cuando LLM genera ejercicio inválido (hasta 3 intentos)."""
        mock_llm = MagicMock(spec=LLMProtocol)

        # Primer intento: JSON inválido
        # Segundo intento: ejercicio inválido (SymPy falla)
        # Tercer intento: válido
        call_count = 0

        async def mock_generate(prompt):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return Success(
                    LLMResponse(
                        text="invalid json",
                        usage={"input_tokens": 10, "output_tokens": 10, "total_tokens": 20},
                        model="test",
                        provider="test",
                    )
                )
            elif call_count == 2:
                # Ejercicio que SymPy rechaza
                return Success(
                    LLMResponse(
                        text=_INVALID_EXERCISE_JSON,
                        usage={"input_tokens": 10, "output_tokens": 10, "total_tokens": 20},
                        model="test",
                        provider="test",
                    )
                )
            else:
                return Success(
                    LLMResponse(
                        text=_VALID_EXERCISE_JSON,
                        usage={"input_tokens": 10, "output_tokens": 10, "total_tokens": 20},
                        model="test",
                        provider="test",
                    )
                )

        mock_llm.generate = mock_generate

        node = GenerateRecommendationNode(
            graph_repo=mock_graph_repo,
            llm=mock_llm,
            sympy_tool=mock_sympy_tool,
        )
        result = await node(state_with_graph_update)

        assert result.current_node == "done"
        assert result.ejercicio_recomendado_id == "ejercicio-gen-123"
        assert call_count == 3  # 3 intentos

    @pytest.mark.asyncio
    async def test_generate_recommendation_max_retries_exceeded(
        self, state_with_graph_update, mock_graph_repo, mock_sympy_tool
    ):
        """Test falla después de 3 intentos fallidos."""
        mock_llm = MagicMock(spec=LLMProtocol)
        mock_llm.generate = AsyncMock(
            return_value=Success(
                LLMResponse(
                    text="invalid json",
                    usage={"input_tokens": 10, "output_tokens": 10, "total_tokens": 20},
                    model="test",
                    provider="test",
                )
            )
        )

        node = GenerateRecommendationNode(
            graph_repo=mock_graph_repo,
            llm=mock_llm,
            sympy_tool=mock_sympy_tool,
        )
        result = await node(state_with_graph_update)

        assert result.current_node == "generate_recommendation"
        assert result.error is not None
        assert "máximo" in result.error.lower() or "reintentos" in result.error.lower()
        assert mock_llm.generate.call_count == 3

    @pytest.mark.asyncio
    async def test_generate_recommendation_llm_failure(
        self, state_with_graph_update, mock_graph_repo, mock_sympy_tool
    ):
        """Test falla cuando LLM falla - retorna error genérico tras max retries."""
        mock_llm = MagicMock(spec=LLMProtocol)
        mock_llm.generate = AsyncMock(return_value=Failure(Exception("LLM error")))

        node = GenerateRecommendationNode(
            graph_repo=mock_graph_repo,
            llm=mock_llm,
            sympy_tool=mock_sympy_tool,
        )
        result = await node(state_with_graph_update)

        assert result.current_node == "generate_recommendation"
        assert result.error is not None
        # Tras 3 fallos, el error es genérico
        assert (
            "máximo" in result.error.lower()
            or "reintentos" in result.error.lower()
            or "válido" in result.error.lower()
        )

    @pytest.mark.asyncio
    async def test_generate_recommendation_persist_failure(
        self, state_with_graph_update, mock_sympy_tool
    ):
        """Test falla al persistir ejercicio generado."""
        from types import SimpleNamespace

        mock_graph_repo = MagicMock()
        profile_obj = SimpleNamespace(
            alumna_id="alumna_principal",
            mastery={},
            errores_recientes=[],
            racha_aciertos=0,
            prerequisitos_faltantes={},
            patrones_recurrentes=[],
            intentos_recientes=[],
        )
        profile_obj.model_dump = lambda: {
            "alumna_id": "alumna_principal",
            "mastery": {},
            "errores_recientes": [],
            "racha_aciertos": 0,
            "prerequisitos_faltantes": {},
            "patrones_recurrentes": [],
            "intentos_recientes": [],
        }
        mock_graph_repo.get_student_profile = AsyncMock(return_value=Success(profile_obj))
        mock_graph_repo.get_concepto_by_codigo = AsyncMock(
            return_value=Success(
                Concepto(
                    codigo="LIM-01",
                    nombre="Límite en un punto",
                    bloque=BloqueConcepto.LIMITES,
                    nivel=1,
                    descripcion="Definición formal de límite",
                    latex_definicion=r"\lim_{x \to a} f(x)",
                )
            )
        )
        mock_graph_repo.create_exercise = AsyncMock(
            return_value=Failure(Exception("Persist error"))
        )

        mock_llm = MagicMock(spec=LLMProtocol)
        import json

        valid_response = {
            "enunciado_latex": r"\frac{d}{dx}\cos(x^3)",
            "enunciado_texto": "Deriva cos(x^3)",
            "solucion_canonica_latex": r"-3x^2\sin(x^3)",
            "pasos_solucion": [r"-3x^2\sin(x^3)"],
            "metadata": {"tags": ["chain_rule", "trigonometric"], "dificultad": 3},
        }
        mock_llm.generate = AsyncMock(
            return_value=Success(
                LLMResponse(
                    text=json.dumps(valid_response),
                    usage={"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
                    model="test-model",
                    provider="test",
                )
            )
        )

        node = GenerateRecommendationNode(
            graph_repo=mock_graph_repo,
            llm=mock_llm,
            sympy_tool=mock_sympy_tool,
        )
        result = await node(state_with_graph_update)

        assert result.current_node == "generate_recommendation"
        assert result.error is not None
        assert "persist" in result.error.lower()

    @pytest.mark.asyncio
    async def test_generate_recommendation_uses_student_profile(
        self, state_with_graph_update, mock_graph_repo, mock_llm, mock_sympy_tool
    ):
        """Test que usa perfil de alumna para generar recomendación personalizada."""
        node = GenerateRecommendationNode(
            graph_repo=mock_graph_repo,
            llm=mock_llm,
            sympy_tool=mock_sympy_tool,
        )
        await node(state_with_graph_update)

        # Verificar que se consultó perfil (2 llamadas: _get_student_profile
        # y _generate_exercise_with_llm)
        assert mock_graph_repo.get_student_profile.call_count == 2
        mock_graph_repo.get_student_profile.assert_called_with("alumna_principal")

        # Verificar que el prompt incluye info del perfil
        call_args = mock_llm.generate.call_args
        # call_args is a tuple of (args, kwargs), args[0] is LLMRequest
        if call_args and call_args[0]:
            request = call_args[0][0]
            prompt = request.prompt if hasattr(request, "prompt") else str(request)
        else:
            prompt = ""
        assert "DER-03" in prompt or "chain_rule" in prompt.lower() or "0.4" in prompt

    @pytest.mark.asyncio
    async def test_generate_recommendation_updates_retry_count(
        self, state_with_graph_update, mock_graph_repo, mock_sympy_tool
    ):
        """Test que incrementa retry_count cuando validación falla (no cuando LLM falla)."""
        mock_llm = MagicMock(spec=LLMProtocol)

        call_count = 0

        async def mock_generate(prompt):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                # Primera llamada: LLM genera JSON válido pero validación falla
                return Success(
                    LLMResponse(
                        text=_INVALID_EXERCISE_JSON,
                        usage={},
                        model="test",
                        provider="test",
                    )
                )
            else:
                # Segunda llamada: válido
                return Success(
                    LLMResponse(
                        text=_VALID_EXERCISE_JSON,
                        usage={},
                        model="test",
                        provider="test",
                    )
                )

        mock_llm.generate = mock_generate

        node = GenerateRecommendationNode(
            graph_repo=mock_graph_repo,
            llm=mock_llm,
            sympy_tool=mock_sympy_tool,
        )
        initial_retry = state_with_graph_update.retry_count
        result = await node(state_with_graph_update)

        # retry_count se incrementa cuando validación falla (1 vez en este caso)
        assert result.retry_count == initial_retry + 1


class TestGenerateRecommendationNodeLogging:
    """Tests para logging y streaming."""

    @pytest.mark.asyncio
    async def test_emit_node_start_called(
        self, state_with_graph_update, mock_graph_repo, mock_llm, mock_sympy_tool
    ):
        node = GenerateRecommendationNode(
            graph_repo=mock_graph_repo,
            llm=mock_llm,
            sympy_tool=mock_sympy_tool,
        )
        calls = []

        def spy(state, message):
            calls.append((state, message))

        node._emit_node_start = spy
        await node(state_with_graph_update)

        assert len(calls) == 1
        assert "Generando recomendación" in calls[0][1]

    @pytest.mark.asyncio
    async def test_emit_progress_retry_info(
        self, state_with_graph_update, mock_graph_repo, mock_sympy_tool
    ):
        mock_llm = MagicMock(spec=LLMProtocol)

        call_count = 0

        async def mock_generate(prompt):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return Success(
                    LLMResponse(
                        text="invalid json",
                        usage={},
                        model="test",
                        provider="test",
                    )
                )
            return Success(
                LLMResponse(
                    text=_VALID_EXERCISE_JSON,
                    usage={},
                    model="test",
                    provider="test",
                )
            )

        mock_llm.generate = mock_generate

        node = GenerateRecommendationNode(
            graph_repo=mock_graph_repo,
            llm=mock_llm,
            sympy_tool=mock_sympy_tool,
        )
        calls = []

        def spy(state, message, data=None):
            calls.append((state, message, data))

        node._emit_progress = spy
        await node(state_with_graph_update)

        progress_calls = [c for c in calls if "Generando ejercicio" in c[1]]
        assert len(progress_calls) == 2  # 2 intentos
        assert progress_calls[0][2]["intento"] == 1
        assert progress_calls[1][2]["intento"] == 2


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


class TestGenerateRecommendationWithoutLLM:
    """Sin proveedor LLM se recomienda del banco de ejercicios (sin inventar nada)."""

    @pytest.mark.asyncio
    async def test_uses_exercise_chosen_by_update_graph(
        self, state_with_graph_update, mock_graph_repo, mock_sympy_tool
    ):
        state = state_with_graph_update.model_copy(
            update={
                "graph_update": state_with_graph_update.graph_update.model_copy(
                    update={"recomendaciones_creadas": ["EJ-DER-003", "EJ-DER-004"]}
                )
            }
        )
        node = GenerateRecommendationNode(
            graph_repo=mock_graph_repo, sympy_tool=mock_sympy_tool, llm=None
        )

        result = await node(state)

        assert result.error is None
        assert result.current_node == "done"
        assert result.ejercicio_recomendado_id == "EJ-DER-003"
        mock_graph_repo.create_exercise.assert_not_called()

    @pytest.mark.asyncio
    async def test_no_recommendation_when_bank_is_empty(
        self, state_with_graph_update, mock_graph_repo, mock_sympy_tool
    ):
        state = state_with_graph_update.model_copy(
            update={
                "graph_update": state_with_graph_update.graph_update.model_copy(
                    update={"recomendaciones_creadas": []}
                )
            }
        )
        node = GenerateRecommendationNode(
            graph_repo=mock_graph_repo, sympy_tool=mock_sympy_tool, llm=None
        )

        result = await node(state)

        assert result.error is None
        assert result.ejercicio_recomendado_id is None
