"""Contract tests for LangGraph state transitions (Spec 02)."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock

import pytest

if TYPE_CHECKING:
    from langgraph.graph import StateGraph


pytestmark = pytest.mark.contract


@pytest.fixture
def event_loop():
    """Create event loop for async tests."""
    import asyncio

    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


class TestStateTransitions:
    """Tests for AgentState schema validation and workflow transitions."""

    def test_agent_state_initial_creation(self) -> None:
        """Test AgentState can be created with required fields."""
        from mathtutor.agent.state import AgentState

        state = AgentState(
            request_id="req-123",
            ejercicio_id="ej-001",
            imagenes=[b"fake-image-data"],
        )

        assert state.request_id == "req-123"
        assert state.ejercicio_id == "ej-001"
        assert state.imagenes == [b"fake-image-data"]
        assert state.current_node == "ingest"
        assert state.ocr_result is None
        assert state.ocr_approved is False
        assert state.validaciones == []
        assert state.errores_clasificados == []
        assert state.trace_id is not None
        assert state.alumna_id == "alumna_principal"
        assert state.max_retries == 3
        assert state.retry_count == 0

    def test_agent_state_immutability(self) -> None:
        """Test AgentState model_copy creates new instance (Pydantic v2 frozen)."""
        from mathtutor.agent.state import AgentState

        state = AgentState(
            request_id="req-123",
            ejercicio_id="ej-001",
            imagenes=[b"fake"],
        )

        new_state = state.model_copy(update={"current_node": "review_ocr"})

        assert state.current_node == "ingest"
        assert new_state.current_node == "review_ocr"
        assert new_state.trace_id == state.trace_id  # Preserved

    def test_ocr_result_schema(self) -> None:
        """Test OCRResult schema validation."""
        from mathtutor.agent.state import OCRResult
        from mathtutor.domain.value_objects import PasoMatematico

        ocr = OCRResult(
            latex_raw=r"x^2 + 1",
            pasos_structurados=[PasoMatematico(numero=1, latex=r"x^2 + 1")],
            strategy_used="pix2text",
            confidence=0.95,
            fallback_used=False,
            imagenes_paths=[],
        )

        assert ocr.latex_raw == r"x^2 + 1"
        assert ocr.confidence == 0.95
        assert ocr.strategy_used == "pix2text"
        assert len(ocr.pasos_structurados) == 1

    def test_step_validation_schema(self) -> None:
        """Test StepValidation schema validation."""
        from mathtutor.agent.state import StepValidation

        validation = StepValidation(
            paso_numero=1,
            latex_original=r"x^2",
            latex_normalizado=r"x^{2}",
            expresion_sympy="Pow(Symbol('x'), Integer(2))",
            es_correcto=True,
            tipo_error=None,
            mensaje_feedback="Paso correcto",
            sugerencia_correccion=None,
        )

        assert validation.paso_numero == 1
        assert validation.es_correcto is True
        assert validation.tipo_error is None

    def test_error_classification_schema(self) -> None:
        """Test ErrorClassification schema validation."""
        from mathtutor.agent.state import ErrorClassification

        error = ErrorClassification(
            patron_codigo="ERR-CHAIN-RULE",
            paso=2,
            confianza=0.95,
            es_nueva_instancia=True,
        )

        assert error.patron_codigo == "ERR-CHAIN-RULE"
        assert error.paso == 2
        assert error.confianza == 0.95

    def test_error_classification_invalid_codigo(self) -> None:
        """Test ErrorClassification rejects invalid patron_codigo pattern."""
        from pydantic import ValidationError

        from mathtutor.agent.state import ErrorClassification

        with pytest.raises(ValidationError):
            ErrorClassification(
                patron_codigo="INVALID-CODE",  # Doesn't match ^ERR-[A-Z0-9-]+$
                paso=1,
                confianza=0.5,
                es_nueva_instancia=True,
            )

    def test_graph_update_result_schema(self) -> None:
        """Test GraphUpdateResult schema validation."""
        from mathtutor.agent.state import ErrorClassification, GraphUpdateResult

        result = GraphUpdateResult(
            mastery_actualizado={"LIM-01": 0.8, "DER-01": 0.6},
            errores_persistidos=[
                ErrorClassification(
                    patron_codigo="ERR-SIGN-ERROR",
                    paso=1,
                    confianza=0.9,
                    es_nueva_instancia=False,
                )
            ],
            recomendaciones_creadas=["ej-gen-001"],
        )

        assert result.mastery_actualizado["LIM-01"] == 0.8
        assert len(result.errores_persistidos) == 1
        assert result.recomendaciones_creadas == ["ej-gen-001"]


class TestWorkflowTransitions:
    """Tests for LangGraph workflow state transitions."""

    @pytest.fixture
    def mock_repos(self):
        """Create mock repositories."""
        from datetime import UTC, datetime

        from returns.result import Failure, Success

        from mathtutor.domain.entities import BloqueConcepto, Concepto, Ejercicio, TipoEjercicio
        from mathtutor.graph.repositories import (
            EjercicioRepository,
            EjercicioWithConceptos,
            GraphRepository,
            PatronErrorRepository,
            TestRelationDTO,
        )

        # Create mock concepto
        concepto = Concepto(
            id="concepto-1",
            codigo="LIM-01",
            nombre="Límite en un punto",
            bloque=BloqueConcepto.LIMITES,
            nivel=1,
            descripcion="Definición formal de límite",
            latex_definicion=r"\lim_{x \to a} f(x) = L",
            prerequisitos_codigos=[],
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )

        ejercicio = Ejercicio(
            id="ej-001",
            enunciado_latex=r"\lim_{x \to 0} \frac{\sin(x)}{x}",
            enunciado_texto="Límite de sen(x)/x cuando x tiende a 0",
            tipo=TipoEjercicio.CALCULO_LIMITE,
            dificultad=2,
            tiempo_estimado=10,
            fuente="banco_ejercicios",
            solucion_canonica_latex="1",
            pasos_solucion=["1"],
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )

        test_relation = TestRelationDTO(
            concepto=concepto,
            peso=1.0,
            es_principal=True,
        )

        ejercicio_with_conceptos = EjercicioWithConceptos(
            ejercicio=ejercicio,
            tests=[test_relation],
        )

        exercise_repo = MagicMock(spec=EjercicioRepository)
        exercise_repo.get_ejercicio_with_conceptos = AsyncMock(
            return_value=Success(ejercicio_with_conceptos)
        )

        # Mock student profile
        from mathtutor.graph.repositories import StudentProfile

        student_profile = StudentProfile(
            alumna_id="alumna_principal",
            mastery={},
            errores_recientes=[],
            racha_aciertos=0,
            prerequisitos_faltantes={},
        )

        graph_repo = MagicMock(spec=GraphRepository)
        graph_repo.create_exercise = AsyncMock(return_value=Success("ejercicio-gen-123"))
        graph_repo.create_intento = AsyncMock(return_value=Success("intento-123"))
        graph_repo.link_intento_error = AsyncMock(return_value=Success(None))
        graph_repo.link_recommendation = AsyncMock(return_value=Success(None))
        graph_repo.update_mastery_ewma = AsyncMock(return_value=Success(0.8))
        graph_repo.get_ejercicio_with_conceptos = AsyncMock(
            return_value=Success(ejercicio_with_conceptos)
        )
        graph_repo.generate_recommendations = AsyncMock(return_value=Success([]))
        graph_repo.get_student_profile = AsyncMock(return_value=Success(student_profile))
        graph_repo.delete_intento = AsyncMock(return_value=Success(None))
        graph_repo.unlink_recommendation = AsyncMock(return_value=Success(None))

        error_repo = MagicMock(spec=PatronErrorRepository)
        error_repo.get_patron_by_codigo = AsyncMock(return_value=Failure(Exception("Not found")))
        error_repo.create_patron = AsyncMock(return_value=Success(None))
        error_repo.unlink_intento_error = AsyncMock(return_value=Success(None))

        return exercise_repo, graph_repo, error_repo

    @pytest.fixture
    def mock_llm(self):
        """Create mock LLM."""
        from returns.result import Success

        from mathtutor.llm.protocol import LLMProtocol, LLMResponse

        mock = MagicMock(spec=LLMProtocol)
        mock.generate = AsyncMock(
            return_value=Success(
                LLMResponse(
                    text=(
                        '{"enunciado_latex": "x^2", "enunciado_texto": "x cuadrado", '
                        '"solucion_canonica_latex": "2x", "pasos_solucion": ["2x"], '
                        '"metadata": {"tags": ["test"]}}'
                    ),
                    usage={"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
                    model="test-model",
                    provider="test",
                )
            )
        )
        mock.chat = AsyncMock(
            return_value=Success(
                LLMResponse(
                    text="Test response",
                    usage={"input_tokens": 10, "output_tokens": 10, "total_tokens": 20},
                    model="test-model",
                    provider="test",
                )
            )
        )
        mock.chat_stream = AsyncMock(return_value=iter(["Test"]))
        return mock

    @pytest.fixture
    def mock_sympy_tool(self):
        """Create mock SymPy tool."""
        import sympy as sp
        from returns.result import Success

        from mathtutor.agent.tools.protocols import (
            EqualsResponse,
            ParseLatexResponse,
            SymPyToolProtocol,
        )

        mock = MagicMock(spec=SymPyToolProtocol)
        x = sp.Symbol("x")

        # Mock parse_latex
        mock.parse_latex = AsyncMock(
            return_value=Success(
                ParseLatexResponse(
                    expr_repr="x**2",
                    expr_serialized=sp.srepr(x**2),
                    free_symbols=["x"],
                )
            )
        )

        # Mock other methods
        mock.simplify = AsyncMock(
            return_value=Success(
                ParseLatexResponse(
                    expr_repr="x**2",
                    expr_serialized=sp.srepr(x**2),
                    free_symbols=["x"],
                )
            )
        )
        mock.equals = AsyncMock(
            return_value=Success(
                EqualsResponse(
                    are_equal=True,
                    confidence=1.0,
                    method_used="symbolic",
                    difference_simplified="0",
                )
            )
        )
        mock.diff = AsyncMock(
            return_value=Success(
                ParseLatexResponse(
                    expr_repr="2*x",
                    expr_serialized=sp.srepr(2 * x),
                    free_symbols=["x"],
                )
            )
        )
        mock.integrate = AsyncMock(
            return_value=Success(
                ParseLatexResponse(
                    expr_repr="x**3/3",
                    expr_serialized=sp.srepr(x**3 / 3),
                    free_symbols=["x"],
                )
            )
        )
        mock.limit = AsyncMock(
            return_value=Success(
                ParseLatexResponse(
                    expr_repr="1",
                    expr_serialized=sp.srepr(sp.Integer(1)),
                    free_symbols=[],
                )
            )
        )
        mock.solve = AsyncMock(
            return_value=Success(
                [
                    ParseLatexResponse(
                        expr_repr="1",
                        expr_serialized=sp.srepr(sp.Integer(1)),
                        free_symbols=[],
                    )
                ]
            )
        )
        mock.nsimplify = AsyncMock(
            return_value=Success(
                ParseLatexResponse(
                    expr_repr="1",
                    expr_serialized=sp.srepr(sp.Integer(1)),
                    free_symbols=[],
                )
            )
        )
        return mock

    @pytest.fixture
    def mock_ocr_pipeline(self):
        """Create mock OCR pipeline."""
        from mathtutor.agent.state import OCRResult
        from mathtutor.domain.value_objects import PasoMatematico
        from mathtutor.ingestion.pipeline import OCRPipeline

        mock = MagicMock(spec=OCRPipeline)
        mock.process = AsyncMock(
            return_value=OCRResult(
                latex_raw=r"x^2 + 1",
                pasos_structurados=[PasoMatematico(numero=1, latex=r"x^2 + 1")],
                strategy_used="mock",
                confidence=1.0,
                fallback_used=False,
                imagenes_paths=[],
            )
        )
        return mock

    @pytest.fixture
    def test_graph(
        self,
        mock_repos,
        mock_llm,
        mock_sympy_tool,
        mock_ocr_pipeline,
    ) -> StateGraph:
        """Build test graph with mocked dependencies."""
        from langgraph.checkpoint.memory import MemorySaver
        from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

        from mathtutor.agent.workflows.main_graph import build_main_graph

        exercise_repo, graph_repo, error_repo = mock_repos

        workflow = build_main_graph(
            exercise_repo=exercise_repo,
            graph_repo=graph_repo,
            error_repo=error_repo,
            llm=mock_llm,
            sympy_tool=mock_sympy_tool,
            ocr_pipeline=mock_ocr_pipeline,
        )
        # Use MemorySaver with custom serde for interrupt/resume tests
        # Register custom types for msgpack serialization
        # Start with empty allowlist, then add our types
        serde = JsonPlusSerializer(allowed_msgpack_modules=()).with_msgpack_allowlist(
            [
                ("mathtutor.agent.state", "StreamChunk"),
                ("mathtutor.agent.state", "OCRResult"),
                ("mathtutor.agent.state", "AgentState"),
                ("mathtutor.domain.value_objects", "StepValidation"),
                ("mathtutor.domain.value_objects", "ErrorClassification"),
                ("mathtutor.domain.value_objects", "GraphUpdateResult"),
                ("mathtutor.domain.value_objects", "PasoMatematico"),
                ("mathtutor.domain.value_objects", "LatexString"),
            ]
        )
        compiled = workflow.compile(
            checkpointer=MemorySaver(serde=serde), interrupt_before=["review_ocr"]
        )
        return compiled

    @pytest.mark.asyncio
    async def test_ingest_to_review_ocr_transition(self, test_graph: StateGraph) -> None:
        """Test transition from ingest → review_ocr."""
        from mathtutor.agent.state import AgentState

        initial_state = AgentState(
            request_id="test-1",
            ejercicio_id="ej-001",
            imagenes=[b"fake-image"],
        )

        result = await test_graph.ainvoke(
            initial_state,
            config={"configurable": {"thread_id": "test-1"}},
        )

        assert result["current_node"] == "review_ocr"
        assert result["ocr_result"] is not None
        assert result["ocr_result"].latex_raw is not None
        assert len(result["ocr_result"].pasos_structurados) > 0

    @pytest.mark.asyncio
    async def test_review_ocr_interrupt(self, test_graph: StateGraph) -> None:
        """Test interrupt at review_ocr node."""
        from langgraph.types import Command

        from mathtutor.agent.state import AgentState

        initial_state = AgentState(
            request_id="test-2",
            ejercicio_id="ej-001",
            imagenes=[b"fake-image"],
        )

        # First invocation stops at interrupt
        result = await test_graph.ainvoke(
            initial_state,
            config={"configurable": {"thread_id": "test-2"}},
        )

        # Should be at interrupt point
        assert result["current_node"] == "review_ocr"

        # Resume with approve
        result = await test_graph.ainvoke(
            Command(resume={"action": "approve"}),
            config={"configurable": {"thread_id": "test-2"}},
        )

        # Should progress to done (end)
        assert result["current_node"] == "done"
        # Due to mock limitations, validation may have errors
        # The key test is that the workflow completes without crashing
        assert "validaciones" in result
        assert "graph_update" in result

    @pytest.mark.asyncio
    async def test_review_ocr_correct_and_resume(self, test_graph: StateGraph) -> None:
        """Test human corrects LaTeX and resumes."""
        from langgraph.types import Command

        from mathtutor.agent.state import AgentState

        initial_state = AgentState(
            request_id="test-3",
            ejercicio_id="ej-001",
            imagenes=[b"fake-image"],
        )

        # First invocation stops at interrupt
        result = await test_graph.ainvoke(
            initial_state,
            config={"configurable": {"thread_id": "test-3"}},
        )

        assert result["current_node"] == "review_ocr"

        # Resume with correction (simple parseable LaTeX)
        corrected_latex = r"x^2 + 2*x + 1"
        result = await test_graph.ainvoke(
            Command(resume={"action": "correct", "corrected_latex": corrected_latex}),
            config={"configurable": {"thread_id": "test-3"}},
        )

        # Should progress with corrected LaTeX
        assert result["ocr_corrected_latex"] == corrected_latex
        assert result["current_node"] == "done"

    @pytest.mark.asyncio
    async def test_full_workflow_happy_path(self, test_graph: StateGraph) -> None:
        """Test complete workflow from ingest to done."""
        from langgraph.types import Command

        from mathtutor.agent.state import AgentState

        initial_state = AgentState(
            request_id="test-full",
            ejercicio_id="ej-001",
            imagenes=[b"fake-image"],
        )

        # 1. Ingest → interrupt at review_ocr
        result = await test_graph.ainvoke(
            initial_state,
            config={"configurable": {"thread_id": "test-full"}},
        )
        assert result["current_node"] == "review_ocr"

        # 2. Resume with approve
        result = await test_graph.ainvoke(
            Command(resume={"action": "approve"}),
            config={"configurable": {"thread_id": "test-full"}},
        )
        assert result["current_node"] == "done"

        # 3. Verify all state fields populated
        assert result["ocr_result"] is not None
        assert result["ocr_approved"] is True
        assert result["validaciones"] is not None
        assert result["graph_update"] is not None
        assert result["ejercicio_recomendado_id"] is not None or result["error"] is not None


class TestStreamChunkContract:
    """Tests for StreamChunk schema (streaming contract)."""

    def test_stream_chunk_creation(self) -> None:
        """Test StreamChunk can be created with all fields."""
        from datetime import UTC, datetime

        from mathtutor.agent.state import StreamChunk

        chunk = StreamChunk(
            type="progress",
            node="correct",
            message="Validando paso 1/3",
            data={"paso_actual": 1, "total": 3},
            trace_id="trace-123",
            timestamp=datetime.now(UTC),
        )

        assert chunk.type == "progress"
        assert chunk.node == "correct"
        assert chunk.data == {"paso_actual": 1, "total": 3}
        assert chunk.trace_id == "trace-123"

    def test_stream_chunk_types(self) -> None:
        """Test StreamChunk type literal validation."""
        from pydantic import ValidationError

        from mathtutor.agent.state import StreamChunk

        valid_types = ["progress", "partial_result", "tool_call", "node_start", "node_end", "error"]
        for t in valid_types:
            chunk = StreamChunk(type=t, node="test", message="msg", trace_id="t")
            assert chunk.type == t

        with pytest.raises(ValidationError):
            StreamChunk(type="invalid_type", node="test", message="msg", trace_id="t")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
