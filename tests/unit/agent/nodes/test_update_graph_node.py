"""Tests unitarios para UpdateGraphNode."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock

import pytest
from returns.result import Failure, Success

if TYPE_CHECKING:
    from mathtutor.graph.repositories import GraphRepository, PatronErrorRepository

from mathtutor.agent.nodes.update_graph import UpdateGraphNode
from mathtutor.agent.state import (
    AgentState,
    ErrorClassification,
    GraphUpdateResult,
    OCRResult,
    PasoMatematico,
    StepValidation,
)
from mathtutor.graph.repositories import GraphRepository, PatronErrorRepository


@pytest.fixture
def mock_graph_repo():
    """Mock del repositorio de grafo."""
    mock = MagicMock(spec=GraphRepository)
    mock.create_intento = AsyncMock(return_value=Success("intento-123"))
    mock.link_intento_error = AsyncMock(return_value=Success(None))
    mock.update_mastery_ewma = AsyncMock(return_value=Success(0.75))
    # generate_recommendations returns list of objects with .id attribute
    mock_ejercicio = MagicMock()
    mock_ejercicio.id = "ej-gen-001"
    mock.generate_recommendations = AsyncMock(return_value=Success([mock_ejercicio]))
    mock.get_student_profile = AsyncMock(
        return_value=Success(
            MagicMock(
                alumna_id="alumna_principal",
                mastery={"DER-03": 0.6},
                errores_recientes=[],
                racha_aciertos=0,
                prerequisitos_faltantes={},
            )
        )
    )
    # get_ejercicio_with_conceptos - needed for _update_mastery
    mock_concepto = MagicMock()
    mock_concepto.codigo = "DER-03"
    mock_concepto.nombre = "Derivadas"
    mock_concepto.bloque = "CALCULO"
    mock_test = MagicMock()
    mock_test.concepto = mock_concepto
    mock.get_ejercicio_with_conceptos = AsyncMock(
        return_value=Success(MagicMock(tests=[mock_test]))
    )
    # Métodos de compensación (Saga)
    mock.delete_intento = AsyncMock(return_value=Success(None))
    mock.unlink_intento_error = AsyncMock(return_value=Success(None))
    mock.unlink_recommendation = AsyncMock(return_value=Success(None))
    return mock


@pytest.fixture
def mock_error_repo():
    """Mock del repositorio de patrones de error."""
    mock = MagicMock(spec=PatronErrorRepository)
    mock.unlink_intento_error = AsyncMock(return_value=Success(None))
    return mock


@pytest.fixture
def state_with_errors_and_validaciones():
    """Estado con errores y validaciones para persistir."""
    validaciones = [
        StepValidation(
            paso_numero=1,
            latex_original=r"\cos(x^2)",
            latex_normalizado=r"cos(x**2)",
            expresion_sympy="cos(x**2)",
            es_correcto=False,
            tipo_error="ERR-CHAIN-RULE",
            mensaje_feedback="Falta regla de la cadena",
        ),
        StepValidation(
            paso_numero=2,
            latex_original=r"2x\cos(x^2)",
            latex_normalizado=r"2*x*cos(x**2)",
            expresion_sympy="2*x*cos(x**2)",
            es_correcto=True,
            tipo_error=None,
            mensaje_feedback="Correcto",
        ),
    ]
    errores = [
        ErrorClassification(
            patron_codigo="ERR-CHAIN-RULE", paso=1, confianza=0.95, es_nueva_instancia=True
        ),
    ]
    return AgentState(
        request_id="test-1",
        ejercicio_id="ej-001",
        imagenes=[b"fake"],
        ocr_result=OCRResult(
            latex_raw=r"\cos(x^2)\n2x\cos(x^2)",
            pasos_structurados=[
                PasoMatematico(numero=1, latex=r"\cos(x^2)"),
                PasoMatematico(numero=2, latex=r"2x\cos(x^2)"),
            ],
            strategy_used="mock",
            confidence=1.0,
            fallback_used=False,
            imagenes_paths=[],
        ),
        validaciones=validaciones,
        errores_clasificados=errores,
        puntuacion_global=50.0,
        alumna_id="alumna_principal",
        trace_id="trace-123",
    )


@pytest.fixture
def state_no_errors():
    """Estado sin errores (todos correctos)."""
    validaciones = [
        StepValidation(
            paso_numero=1,
            latex_original=r"2x\cos(x^2)",
            latex_normalizado=r"2*x*cos(x**2)",
            expresion_sympy="2*x*cos(x**2)",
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
        errores_clasificados=[],
        puntuacion_global=100.0,
        alumna_id="alumna_principal",
        trace_id="trace-456",
    )


class TestUpdateGraphNode:
    """Tests para UpdateGraphNode."""

    @pytest.mark.asyncio
    async def test_update_graph_success_with_errors(
        self, state_with_errors_and_validaciones, mock_graph_repo, mock_error_repo
    ):
        """Test actualización exitosa del grafo con errores."""
        node = UpdateGraphNode(graph_repo=mock_graph_repo, error_repo=mock_error_repo)
        result = await node(state_with_errors_and_validaciones)

        assert result.current_node == "generate_recommendation"
        assert result.graph_update is not None
        assert isinstance(result.graph_update, GraphUpdateResult)
        assert result.graph_update.mastery_actualizado is not None
        assert "DER-03" in result.graph_update.mastery_actualizado
        assert len(result.graph_update.errores_persistidos) == 1
        assert result.graph_update.errores_persistidos[0].patron_codigo == "ERR-CHAIN-RULE"
        assert result.graph_update.recomendaciones_creadas == ["ej-gen-001"]
        # ejercicio_recomendado_id is set by GenerateRecommendationNode, not here

        # Verificar llamadas al repo
        mock_graph_repo.create_intento.assert_called_once()
        mock_graph_repo.link_intento_error.assert_called_once()
        mock_graph_repo.update_mastery_ewma.assert_called_once()
        mock_graph_repo.generate_recommendations.assert_called_once()

    @pytest.mark.asyncio
    async def test_update_graph_success_no_errors(
        self, state_no_errors, mock_graph_repo, mock_error_repo
    ):
        """Test actualización exitosa sin errores."""
        node = UpdateGraphNode(graph_repo=mock_graph_repo, error_repo=mock_error_repo)
        result = await node(state_no_errors)

        assert result.current_node == "generate_recommendation"
        assert result.graph_update is not None
        assert len(result.graph_update.errores_persistidos) == 0
        assert result.graph_update.recomendaciones_creadas == ["ej-gen-001"]

        # No debe llamar a link_intento_error
        mock_graph_repo.link_intento_error.assert_not_called()

    @pytest.mark.asyncio
    async def test_update_graph_create_intento_fails(
        self, state_with_errors_and_validaciones, mock_error_repo
    ):
        """Test compensación cuando create_intento falla."""
        mock_graph_repo = MagicMock()
        mock_graph_repo.create_intento = AsyncMock(return_value=Failure(Exception("DB error")))
        # No debe llamar a métodos de compensación si falla en el primer paso
        mock_graph_repo.delete_intento = AsyncMock(return_value=Success(None))

        node = UpdateGraphNode(graph_repo=mock_graph_repo, error_repo=mock_error_repo)
        result = await node(state_with_errors_and_validaciones)

        assert result.current_node == "update_graph"
        assert result.error is not None
        assert (
            "persistiendo intento" in result.error.lower()
            or "creando intento" in result.error.lower()
        )
        # No debe llamar a delete_intento porque no se creó nada
        mock_graph_repo.delete_intento.assert_not_called()

    @pytest.mark.asyncio
    async def test_update_graph_link_error_fails_compensates(
        self, state_with_errors_and_validaciones, mock_error_repo
    ):
        """Test compensación Saga cuando link_intento_error falla."""
        mock_graph_repo = MagicMock()
        mock_graph_repo.create_intento = AsyncMock(return_value=Success("intento-123"))
        mock_graph_repo.link_intento_error = AsyncMock(
            return_value=Failure(Exception("Link error"))
        )
        mock_graph_repo.delete_intento = AsyncMock(return_value=Success(None))
        mock_graph_repo.update_mastery_ewma = AsyncMock(return_value=Success(0.75))
        mock_graph_repo.generate_recommendations = AsyncMock(return_value=Success(["ej-gen-001"]))
        mock_graph_repo.get_student_profile = AsyncMock(
            return_value=Success(
                MagicMock(
                    alumna_id="alumna_principal",
                    mastery={},
                    errores_recientes=[],
                    racha_aciertos=0,
                    prerequisitos_faltantes={},
                )
            )
        )

        node = UpdateGraphNode(graph_repo=mock_graph_repo, error_repo=mock_error_repo)
        result = await node(state_with_errors_and_validaciones)

        assert result.current_node == "update_graph"
        assert result.error is not None
        # Debe hacer rollback: delete_intento
        mock_graph_repo.delete_intento.assert_called_once_with("intento-123")

    @pytest.mark.asyncio
    async def test_update_graph_mastery_fails_compensates(
        self, state_with_errors_and_validaciones, mock_error_repo
    ):
        """Test compensación cuando update_mastery_ewma falla."""
        mock_graph_repo = MagicMock()
        mock_graph_repo.create_intento = AsyncMock(return_value=Success("intento-123"))
        mock_graph_repo.link_intento_error = AsyncMock(return_value=Success(None))
        mock_graph_repo.update_mastery_ewma = AsyncMock(
            return_value=Failure(Exception("Mastery error"))
        )
        mock_graph_repo.delete_intento = AsyncMock(return_value=Success(None))
        # unlink_intento_error is on error_repo, not graph_repo
        mock_error_repo.unlink_intento_error = AsyncMock(return_value=Success(None))

        node = UpdateGraphNode(graph_repo=mock_graph_repo, error_repo=mock_error_repo)
        result = await node(state_with_errors_and_validaciones)

        assert result.current_node == "update_graph"
        assert result.error is not None
        # Debe hacer rollback: delete_intento y unlink_intento_error
        mock_graph_repo.delete_intento.assert_called_once_with("intento-123")
        mock_error_repo.unlink_intento_error.assert_called_once()

    @pytest.mark.asyncio
    async def test_update_graph_recommendation_fails_compensates(
        self, state_with_errors_and_validaciones, mock_error_repo
    ):
        """Test compensación cuando generate_recommendations falla."""
        mock_graph_repo = MagicMock()
        mock_graph_repo.create_intento = AsyncMock(return_value=Success("intento-123"))
        mock_graph_repo.link_intento_error = AsyncMock(return_value=Success(None))
        mock_graph_repo.update_mastery_ewma = AsyncMock(return_value=Success(0.75))
        mock_graph_repo.generate_recommendations = AsyncMock(
            return_value=Failure(Exception("Rec error"))
        )
        mock_graph_repo.delete_intento = AsyncMock(return_value=Success(None))
        mock_graph_repo.unlink_recommendation = AsyncMock(return_value=Success(None))
        mock_graph_repo.get_student_profile = AsyncMock(
            return_value=Success(
                MagicMock(
                    alumna_id="alumna_principal",
                    mastery={},
                    errores_recientes=[],
                    racha_aciertos=0,
                    prerequisitos_faltantes={},
                )
            )
        )
        # unlink_intento_error is on error_repo, not graph_repo
        mock_error_repo.unlink_intento_error = AsyncMock(return_value=Success(None))

        node = UpdateGraphNode(graph_repo=mock_graph_repo, error_repo=mock_error_repo)
        result = await node(state_with_errors_and_validaciones)

        assert result.current_node == "update_graph"
        assert result.error is not None
        # Debe hacer rollback completo
        mock_graph_repo.delete_intento.assert_called_once_with("intento-123")
        mock_error_repo.unlink_intento_error.assert_called_once()

    @pytest.mark.asyncio
    async def test_update_graph_no_validaciones(self, mock_graph_repo, mock_error_repo):
        """Test falla cuando no hay validaciones ni ocr_result."""
        state = AgentState(
            request_id="test-3",
            ejercicio_id="ej-001",
            imagenes=[b"fake"],
            alumna_id="alumna_principal",
        )

        node = UpdateGraphNode(graph_repo=mock_graph_repo, error_repo=mock_error_repo)
        result = await node(state)

        assert result.current_node == "update_graph"
        assert result.error is not None
        # El error real es por ocr_result None, pero el test verifica que falla
        assert "none" in result.error.lower() or "validaciones" in result.error.lower()


class TestUpdateGraphNodeLogging:
    """Tests para logging y streaming."""

    @pytest.mark.asyncio
    async def test_emit_node_start_called(
        self, state_with_errors_and_validaciones, mock_graph_repo, mock_error_repo
    ):
        node = UpdateGraphNode(graph_repo=mock_graph_repo, error_repo=mock_error_repo)
        calls = []

        def spy(state, message):
            calls.append((state, message))

        node._emit_node_start = spy
        await node(state_with_errors_and_validaciones)

        assert len(calls) == 1
        assert "grafo de conocimiento" in calls[0][1].lower() or "Saga" in calls[0][1]

    @pytest.mark.asyncio
    async def test_emit_progress_steps(
        self, state_with_errors_and_validaciones, mock_graph_repo, mock_error_repo
    ):
        node = UpdateGraphNode(graph_repo=mock_graph_repo, error_repo=mock_error_repo)
        calls = []

        def spy(state, message, data=None):
            calls.append((state, message, data))

        node._emit_progress = spy
        await node(state_with_errors_and_validaciones)

        messages = [c[1] for c in calls]
        assert any("Persistiendo intento" in m for m in messages)
        assert any("Registrando errores" in m for m in messages)
        assert any("Actualizando niveles" in m for m in messages)
        assert any("Generando recomendación" in m for m in messages)

    @pytest.mark.asyncio
    async def test_emit_node_end_with_result(
        self, state_with_errors_and_validaciones, mock_graph_repo, mock_error_repo
    ):
        node = UpdateGraphNode(graph_repo=mock_graph_repo, error_repo=mock_error_repo)
        calls = []

        def spy(state, message, data=None):
            calls.append((state, message, data))

        node._emit_node_end = spy
        await node(state_with_errors_and_validaciones)

        assert len(calls) == 1
        assert "correctamente" in calls[0][1] or "completado" in calls[0][1]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
