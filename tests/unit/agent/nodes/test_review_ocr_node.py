"""Tests unitarios para ReviewOCRNode."""

from __future__ import annotations

import pytest
from langgraph.types import Command

from mathtutor.agent.nodes.review_ocr import ReviewOCRNode
from mathtutor.agent.state import AgentState, OCRResult, PasoMatematico


@pytest.fixture
def state_with_ocr():
    """Estado con resultado OCR para revisar."""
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
        alumna_id="alumna_principal",
    )


@pytest.fixture
def state_without_ocr():
    """Estado sin resultado OCR."""
    return AgentState(
        request_id="test-2",
        ejercicio_id="ej-001",
        imagenes=[b"fake"],
        alumna_id="alumna_principal",
    )


class TestReviewOCRNode:
    """Tests para ReviewOCRNode."""

    def test_review_node_initialization(self):
        """Test inicialización del nodo."""
        node = ReviewOCRNode()
        assert node.node_name == "review_ocr"

    @pytest.mark.asyncio
    async def test_review_no_ocr_result(self, state_without_ocr):
        """Test falla cuando no hay resultado OCR."""
        node = ReviewOCRNode()
        result = await node(state_without_ocr)

        # ReviewOCRNode returns Command, not AgentState
        assert isinstance(result, Command)
        assert result.update.get("current_node") == "review_ocr"
        assert result.update.get("error") is not None
        assert "OCR" in result.update["error"]


class TestReviewOCRNodeInterruptBehavior:
    """Tests de interrupt (requieren checkpointer real; se omiten en unit tests)."""

    @pytest.mark.skip(reason="Requiere checkpointer LangGraph real")
    @pytest.mark.asyncio
    async def test_interrupt_emits_progress(self, state_with_ocr):
        """Test que emite progreso esperando revisión."""
        pass

    @pytest.mark.skip(reason="Requiere checkpointer LangGraph real")
    @pytest.mark.asyncio
    async def test_review_approve_transition(self, state_with_ocr):
        """Test transición tras approve."""
        pass

    @pytest.mark.skip(reason="Requiere checkpointer LangGraph real")
    @pytest.mark.asyncio
    async def test_review_correct_transition(self, state_with_ocr):
        """Test transición tras corrección humana."""
        pass

    @pytest.mark.skip(reason="Requiere checkpointer LangGraph real")
    @pytest.mark.asyncio
    async def test_review_without_approval_waits(self, state_with_ocr):
        """Test que sin aprobación no avanza."""
        pass


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
