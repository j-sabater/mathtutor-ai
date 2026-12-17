"""Contrato HTTP del flujo de corrección: ingest → status → review → correction.

Usa el grafo LangGraph real (nodos reales, SymPy real, checkpointer en memoria) con
Neo4j y OCR sustituidos por dobles. La versión contra Neo4j real está en
``tests/integration/``.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from returns.result import Failure, Success

from mathtutor.agent.tools.sympy_tool import Latex2SymPyTool
from mathtutor.agent.workflows.main_graph import (
    AgentRuntime,
    build_main_graph,
    compile_main_graph,
    make_checkpoint_serde,
)
from mathtutor.api.dependencies import get_agent_runtime, get_image_fetcher
from mathtutor.api.main import create_app
from mathtutor.domain.value_objects import LatexString, OCRResult, PasoMatematico
from mathtutor.graph.repositories import (
    EjercicioWithConceptos,
    GraphError,
    StudentProfile,
    TestRelationDTO,
)
from mathtutor.graph.seed import CONCEPTOS, EJERCICIOS

pytestmark = pytest.mark.contract

EJ = next(s for s in EJERCICIOS if s.ejercicio.id == "EJ-DER-001").ejercicio  # 3x^2 - 6x + 2
DER_02 = next(c for c in CONCEPTOS if c.codigo == "DER-02")


def _ocr(latex: str, confidence: float = 0.95) -> OCRResult:
    lines = [ln for ln in latex.splitlines() if ln.strip()]
    return OCRResult(
        latex_raw=LatexString(latex),
        pasos_structurados=[
            PasoMatematico(numero=i, latex=LatexString(ln)) for i, ln in enumerate(lines, 1)
        ],
        strategy_used="fake",
        confidence=confidence,
        fallback_used=False,
    )


def _repos() -> MagicMock:
    repos = MagicMock()
    repos.get_ejercicio_with_conceptos = AsyncMock(
        return_value=Success(
            EjercicioWithConceptos(
                ejercicio=EJ,
                tests=[TestRelationDTO(concepto=DER_02, peso=1.0, es_principal=True)],
            )
        )
    )

    async def create_intento(**kwargs: Any) -> Success[str]:
        return Success(kwargs["intento_id"])

    repos.create_intento = AsyncMock(side_effect=create_intento)
    repos.get_patron_by_codigo = AsyncMock(
        return_value=Failure(GraphError(code="NOT_FOUND", message="x", operation="read"))
    )
    repos.create_patron = AsyncMock(return_value=Success(None))
    repos.link_intento_error = AsyncMock(return_value=Success(None))
    repos.update_mastery_ewma = AsyncMock(return_value=Success(0.3))
    repos.generate_recommendations = AsyncMock(return_value=Success([]))
    repos.get_student_profile = AsyncMock(
        return_value=Success(
            StudentProfile(
                alumna_id="alumna_principal",
                mastery={"DER-02": 0.3},
                errores_recientes=[],
                racha_aciertos=0,
                prerequisitos_faltantes={},
            )
        )
    )
    repos.get_mastery_records = AsyncMock(return_value=Success([]))
    return repos


class _World:
    """App con dobles inyectados y acceso a ellos desde el test."""

    def __init__(self) -> None:
        self.repos = _repos()
        self.ocr = MagicMock()
        self.ocr.process = AsyncMock(return_value=_ocr("3x^2 - 6x + 2"))
        workflow = build_main_graph(
            repos=self.repos,
            ocr_pipeline=self.ocr,
            sympy_tool=Latex2SymPyTool(timeout_seconds=10.0),
            llm=None,
        )
        graph = compile_main_graph(workflow, InMemorySaver(serde=make_checkpoint_serde()))
        runtime = AgentRuntime(graph=graph, repos=self.repos)

        async def fetch(urls: Sequence[str]) -> list[bytes]:
            return [b"img" for _ in urls]

        app = create_app()
        app.dependency_overrides[get_agent_runtime] = lambda: runtime
        app.dependency_overrides[get_image_fetcher] = lambda: fetch
        self.client = TestClient(app)  # sin ``with``: no ejecuta el lifespan (Neo4j)

    def ingest(self, ejercicio_id: str = EJ.id) -> Any:
        return self.client.post(
            "/api/ingest",
            json={"ejercicio_id": ejercicio_id, "imagenes": ["https://example.test/a.png"]},
        )


@pytest.fixture
def world() -> Iterator[_World]:
    yield _World()


def test_ingest_pauses_for_review(world: _World) -> None:
    resp = world.ingest()

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["estado"] == "pendiente_revision"
    assert body["intento_id"] == body["trace_id"]
    assert body["latex_extraido"] == "3x^2 - 6x + 2"
    assert body["pasos_detectados"] == 1
    assert body["requiere_revision"] is False

    status = world.client.get(f"/api/workflows/{body['trace_id']}/status").json()
    assert status["status"] == "interrupted"
    assert status["current_node"] == "review_ocr"


def test_low_confidence_marks_error_ocr(world: _World) -> None:
    world.ocr.process.return_value = _ocr("3x^2 - 6x + 2", confidence=0.4)

    body = world.ingest().json()

    assert body["estado"] == "error_ocr"
    assert body["requiere_revision"] is True


def test_ingest_unknown_exercise_is_422(world: _World) -> None:
    world.repos.get_ejercicio_with_conceptos.return_value = Failure(
        GraphError(code="NOT_FOUND", message="no existe", operation="read")
    )

    resp = world.ingest("EJ-NOPE")

    assert resp.status_code == 422
    assert "EJ-NOPE" in resp.json()["detail"]


def test_correction_before_review_is_409(world: _World) -> None:
    trace_id = world.ingest().json()["trace_id"]

    assert world.client.get(f"/api/intentos/{trace_id}/correction").status_code == 409


def test_approve_runs_correction_and_persists_intento(world: _World) -> None:
    trace_id = world.ingest().json()["trace_id"]

    review = world.client.post(f"/api/intentos/{trace_id}/review", json={"action": "approve"})

    assert review.status_code == 200, review.text
    assert review.json()["status"] == "accepted"
    status = world.client.get(f"/api/workflows/{trace_id}/status").json()
    assert status["status"] == "completed", status

    result = world.client.get(f"/api/intentos/{trace_id}/correction")
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["intento_id"] == trace_id
    assert body["puntuacion"] == 10.0
    assert [p["es_correcto"] for p in body["pasos_feedback"]] == [True]
    assert body["errores_detectados"] == []

    # El Intento se persiste con id == trace_id para poder enlazarlo desde la API
    assert world.repos.create_intento.await_args.kwargs["intento_id"] == trace_id


def test_correct_with_wrong_step_reports_error(world: _World) -> None:
    trace_id = world.ingest().json()["trace_id"]

    world.client.post(
        f"/api/intentos/{trace_id}/review",
        json={"action": "correct", "corrected_latex": "3x^2 + 6x + 2"},
    )
    body = world.client.get(f"/api/intentos/{trace_id}/correction").json()

    assert body["puntuacion"] == 0.0
    assert body["pasos_feedback"][0]["es_correcto"] is False
    assert body["pasos_feedback"][0]["latex_original"] == "3x^2 + 6x + 2"


def test_invalid_corrected_latex_keeps_workflow_paused(world: _World) -> None:
    trace_id = world.ingest().json()["trace_id"]

    resp = world.client.post(
        f"/api/intentos/{trace_id}/review",
        json={"action": "correct", "corrected_latex": r"\frac{3x^2"},
    )

    assert resp.status_code == 200
    assert resp.json()["status"] == "correction_invalid"
    status = world.client.get(f"/api/workflows/{trace_id}/status").json()
    assert status["status"] == "interrupted"


def test_review_unknown_trace_is_404(world: _World) -> None:
    resp = world.client.post("/api/intentos/nope/review", json={"action": "approve"})

    assert resp.status_code == 404


def test_review_twice_is_409(world: _World) -> None:
    trace_id = world.ingest().json()["trace_id"]
    world.client.post(f"/api/intentos/{trace_id}/review", json={"action": "approve"})

    again = world.client.post(f"/api/intentos/{trace_id}/review", json={"action": "approve"})

    assert again.status_code == 409


def test_status_unknown_trace_is_404(world: _World) -> None:
    assert world.client.get("/api/workflows/nope/status").status_code == 404
