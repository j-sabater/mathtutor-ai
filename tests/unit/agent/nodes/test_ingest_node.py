"""Tests unitarios para IngestNode."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock

import pytest
from returns.result import Failure, Success

if TYPE_CHECKING:
    pass

from mathtutor.agent.nodes.ingest import IngestNode
from mathtutor.agent.state import AgentState, OCRResult, PasoMatematico
from mathtutor.domain.entities import BloqueConcepto, Concepto, Ejercicio, TipoEjercicio
from mathtutor.graph.repositories import EjercicioWithConceptos, TestRelationDTO
from mathtutor.ingestion.pipeline import OCRPipeline


@pytest.fixture
def mock_exercise_repo():
    """Mock del repositorio de ejercicios."""
    from datetime import UTC, datetime

    from mathtutor.graph.repositories import EjercicioRepository

    mock = MagicMock(spec=EjercicioRepository)
    ejercicio = Ejercicio(
        id="ej-001",
        enunciado_latex=r"\lim_{x \to 0} \frac{\sin x}{x}",
        enunciado_texto="Límite de sen(x)/x",
        tipo=TipoEjercicio.CALCULO_LIMITE,
        dificultad=2,
        tiempo_estimado=10,
        fuente="banco_ejercicios",
        solucion_canonica_latex="1",
        pasos_solucion=["1"],
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    concepto = Concepto(
        id="concepto-1",
        codigo="LIM-01",
        nombre="Límite en un punto",
        bloque=BloqueConcepto.LIMITES,
        nivel=1,
        descripcion="Definición formal",
        latex_definicion=r"\lim_{x \to a} f(x) = L",
        prerequisitos_codigos=[],
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    test_relation = TestRelationDTO(concepto=concepto, peso=1.0, es_principal=True)
    ejercicio_with_conceptos = EjercicioWithConceptos(ejercicio=ejercicio, tests=[test_relation])
    mock.get_ejercicio_with_conceptos = AsyncMock(return_value=Success(ejercicio_with_conceptos))
    return mock


@pytest.fixture
def mock_ocr_pipeline():
    """Mock del pipeline OCR."""
    mock = MagicMock(spec=OCRPipeline)
    mock.process = AsyncMock(
        return_value=OCRResult(
            latex_raw=r"x^2 + 2x + 1",
            pasos_structurados=[PasoMatematico(numero=1, latex=r"x^2 + 2x + 1")],
            strategy_used="mock",
            confidence=1.0,
            fallback_used=False,
            imagenes_paths=[],
        )
    )
    return mock


@pytest.fixture
def initial_state():
    """Estado inicial para el nodo."""
    return AgentState(
        request_id="test-1",
        ejercicio_id="ej-001",
        imagenes=[b"fake-image-data"],
    )


class TestIngestNode:
    """Tests para IngestNode."""

    @pytest.mark.asyncio
    async def test_ingest_success_with_pipeline(
        self, initial_state, mock_ocr_pipeline, mock_exercise_repo
    ):
        """Test ingesta exitosa con pipeline OCR."""
        node = IngestNode(ocr_pipeline=mock_ocr_pipeline, exercise_repo=mock_exercise_repo)
        result = await node(initial_state)

        assert result.current_node == "review_ocr"
        assert result.ocr_result is not None
        assert result.ocr_result.latex_raw == r"x^2 + 2x + 1"
        assert len(result.ocr_result.pasos_structurados) == 1
        assert result.ocr_result.strategy_used == "mock"
        assert result.error is None

    @pytest.mark.asyncio
    async def test_ingest_pipeline_failure_sets_error(self, initial_state, mock_exercise_repo):
        """Si todas las estrategias OCR fallan, el nodo deja ``error`` (sin OCR simulado)."""
        from mathtutor.ingestion.pipeline import OCRPipelineError

        pipeline = MagicMock()
        pipeline.process = AsyncMock(side_effect=OCRPipelineError("sin estrategias"))
        node = IngestNode(ocr_pipeline=pipeline, exercise_repo=mock_exercise_repo)
        result = await node(initial_state)

        assert result.ocr_result is None
        assert result.error is not None
        assert "sin estrategias" in result.error

    @pytest.mark.asyncio
    async def test_ingest_exercise_not_found(self, initial_state, mock_ocr_pipeline):
        """Test ingesta cuando ejercicio no existe."""

        mock_repo = MagicMock()
        mock_repo.get_ejercicio_with_conceptos = AsyncMock(
            return_value=Failure(Exception("Not found"))
        )

        node = IngestNode(ocr_pipeline=mock_ocr_pipeline, exercise_repo=mock_repo)
        result = await node(initial_state)

        assert result.current_node == "ingest"
        assert result.error is not None
        assert "no encontrado" in result.error

    @pytest.mark.asyncio
    async def test_ingest_latex_not_parseable(self, initial_state, mock_exercise_repo):
        """Test ingesta falla con LaTeX no parseable."""
        mock_pipeline = MagicMock(spec=OCRPipeline)
        mock_pipeline.process = AsyncMock(
            return_value=OCRResult(
                latex_raw="invalid{latex",
                pasos_structurados=[],  # Empty to avoid validation error
                strategy_used="mock",
                confidence=1.0,
                fallback_used=False,
                imagenes_paths=[],
            )
        )

        node = IngestNode(ocr_pipeline=mock_pipeline, exercise_repo=mock_exercise_repo)
        result = await node(initial_state)

        assert result.current_node == "ingest"
        assert result.error is not None
        assert "no parseable" in result.error

    @pytest.mark.asyncio
    async def test_ingest_structures_steps_from_raw_latex(self, initial_state, mock_exercise_repo):
        """Test que estructura pasos desde LaTeX bruto cuando pipeline no devuelve pasos."""
        mock_pipeline = MagicMock(spec=OCRPipeline)
        mock_pipeline.process = AsyncMock(
            return_value=OCRResult(
                latex_raw=r"x^2 + 2x + 1",
                pasos_structurados=[],  # Sin pasos estructurados
                strategy_used="mock",
                confidence=1.0,
                fallback_used=False,
                imagenes_paths=[],
            )
        )

        node = IngestNode(ocr_pipeline=mock_pipeline, exercise_repo=mock_exercise_repo)
        result = await node(initial_state)

        assert result.current_node == "review_ocr"
        assert result.ocr_result.pasos_structurados is not None
        assert len(result.ocr_result.pasos_structurados) >= 1

    @pytest.mark.asyncio
    async def test_ingest_empty_steps_fallback(self, initial_state, mock_exercise_repo):
        """Test fallback cuando LaTeX bruto vacío."""
        mock_pipeline = MagicMock(spec=OCRPipeline)
        mock_pipeline.process = AsyncMock(
            return_value=OCRResult(
                latex_raw="",
                pasos_structurados=[],
                strategy_used="mock",
                confidence=1.0,
                fallback_used=False,
                imagenes_paths=[],
            )
        )

        node = IngestNode(ocr_pipeline=mock_pipeline, exercise_repo=mock_exercise_repo)
        result = await node(initial_state)

        # Debería fallar validación LaTeX
        assert result.current_node == "ingest"
        assert result.error is not None


class TestIngestNodeLogging:
    """Tests para verificar logging y streaming en IngestNode."""

    @pytest.mark.asyncio
    async def test_emit_node_start_called(
        self, initial_state, mock_ocr_pipeline, mock_exercise_repo
    ):
        """Test que emite evento node_start."""
        node = IngestNode(ocr_pipeline=mock_ocr_pipeline, exercise_repo=mock_exercise_repo)
        calls = []

        def spy(state, message):
            calls.append((state, message))

        node._emit_node_start = spy
        await node(initial_state)

        assert len(calls) == 1
        assert "OCR híbrido" in calls[0][1]

    @pytest.mark.asyncio
    async def test_emit_progress_called(self, initial_state, mock_ocr_pipeline, mock_exercise_repo):
        """Test que emite progreso durante OCR."""
        node = IngestNode(ocr_pipeline=mock_ocr_pipeline, exercise_repo=mock_exercise_repo)
        calls = []

        def spy(state, message, data=None):
            calls.append((state, message, data))

        node._emit_progress = spy
        await node(initial_state)

        assert len(calls) >= 1
        assert any("OCR" in call[1] for call in calls)

    @pytest.mark.asyncio
    async def test_emit_node_end_called(self, initial_state, mock_ocr_pipeline, mock_exercise_repo):
        """Test que emite node_end al finalizar."""
        node = IngestNode(ocr_pipeline=mock_ocr_pipeline, exercise_repo=mock_exercise_repo)
        calls = []

        def spy(state, message, data=None):
            calls.append((state, message, data))

        node._emit_node_end = spy
        await node(initial_state)

        assert len(calls) == 1
        assert "completado" in calls[0][1]
        assert calls[0][2]["strategy"] == "mock"
        assert calls[0][2]["confidence"] == 1.0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
