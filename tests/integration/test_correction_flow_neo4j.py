"""Flujo completo contra Neo4j real: seed → ingest → review → correction → progress.

Lo único sustituido es el OCR (imagen → LaTeX), que necesitaría GPU o una API externa.
El grafo LangGraph, SymPy, el checkpointer SQLite y los repositorios son los reales.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from neo4j import AsyncDriver
from returns.result import Success
from tests.integration.conftest import seed

from mathtutor.agent.workflows.main_graph import open_agent_runtime
from mathtutor.api.dependencies import get_agent_runtime, get_image_fetcher
from mathtutor.api.main import create_app
from mathtutor.domain.value_objects import LatexString, OCRResult, PasoMatematico
from mathtutor.graph.repositories_impl import Neo4jRepositories
from mathtutor.graph.seed import CONCEPTOS, EJERCICIOS

pytestmark = pytest.mark.integration


class FakeOCR:
    """Devuelve el LaTeX que el test decide, una línea por paso."""

    def __init__(self) -> None:
        self.latex = ""

    async def process(self, images: list[bytes], context: dict[str, Any]) -> OCRResult:
        lines = [ln for ln in self.latex.splitlines() if ln.strip()]
        return OCRResult(
            latex_raw=LatexString(self.latex),
            pasos_structurados=[
                PasoMatematico(numero=i, latex=LatexString(ln)) for i, ln in enumerate(lines, 1)
            ],
            strategy_used="fake",
            confidence=0.95,
            fallback_used=False,
        )


async def _count(driver: AsyncDriver, query: str, **params: Any) -> int:
    records, _, _ = await driver.execute_query(query, params)
    return int(records[0]["n"])


@pytest_asyncio.fixture
async def api(
    seeded_repos: Neo4jRepositories, tmp_path: Path
) -> AsyncIterator[tuple[httpx.AsyncClient, FakeOCR]]:
    ocr = FakeOCR()
    async with open_agent_runtime(
        repos=seeded_repos,
        ocr_pipeline=ocr,  # type: ignore[arg-type]  # doble de OCRPipeline (mismo método)
        checkpoint_path=str(tmp_path / "checkpoints.db"),
        sympy_timeout_seconds=10.0,
        llm=None,
    ) as runtime:

        async def fetch(urls: Sequence[str]) -> list[bytes]:
            return [b"img" for _ in urls]

        app = create_app(include_v1=True)
        app.dependency_overrides[get_agent_runtime] = lambda: runtime
        app.dependency_overrides[get_image_fetcher] = lambda: fetch
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client, ocr


async def _ingest(client: httpx.AsyncClient, ejercicio_id: str) -> str:
    resp = await client.post(
        "/api/ingest",
        json={"ejercicio_id": ejercicio_id, "imagenes": ["https://example.test/a.png"]},
    )
    assert resp.status_code == 201, resp.text
    trace_id: str = resp.json()["trace_id"]
    return trace_id


@pytest.mark.asyncio
async def test_seed_is_idempotent(neo4j_driver: AsyncDriver) -> None:
    await seed(neo4j_driver)
    await seed(neo4j_driver)

    assert await _count(neo4j_driver, "MATCH (c:Concepto) RETURN count(c) AS n") == len(CONCEPTOS)
    assert await _count(neo4j_driver, "MATCH (e:Ejercicio) RETURN count(e) AS n") == len(EJERCICIOS)
    tests_esperados = sum(len(s.tests) for s in EJERCICIOS)
    assert (
        await _count(neo4j_driver, "MATCH (:Ejercicio)-[t:TESTS]->() RETURN count(t) AS n")
        == tests_esperados
    )
    assert await _count(neo4j_driver, "MATCH (u:User) RETURN count(u) AS n") == 1


@pytest.mark.asyncio
async def test_prerequisite_edges_point_from_prerequisite_to_dependent(
    seeded_repos: Neo4jRepositories,
) -> None:
    """Spec 01: ``(LIM-01)-[:PREREQUISITE_OF]->(LIM-02)``; lo leen las queries con ``<-[*]-``."""
    lim02 = await seeded_repos.get_concepto_with_prereqs("LIM-02")
    assert isinstance(lim02, Success), lim02
    assert [c.codigo for c in lim02.unwrap().prerequisitos] == ["LIM-01"]

    der01 = await seeded_repos.get_concepto_with_prereqs("DER-01")
    assert isinstance(der01, Success), der01
    assert [c.codigo for c in der01.unwrap().prerequisitos] == ["LIM-01"]
    # Transitivo: DER-04 ← DER-03 ← DER-02 ← DER-01
    assert {"DER-02", "DER-03", "DER-04"} <= {c.codigo for c in der01.unwrap().dependientes}


@pytest.mark.asyncio
async def test_full_correction_flow_against_neo4j(
    api: tuple[httpx.AsyncClient, FakeOCR],
    seeded_repos: Neo4jRepositories,
    neo4j_driver: AsyncDriver,
) -> None:
    client, ocr = api
    # EJ-DER-005: d/dx ln(x)/x. Paso 1 correcto, paso 2 con el signo cambiado.
    ocr.latex = "\\frac{\\frac{1}{x}\\cdot x - \\ln(x)}{x^2}\n\\frac{1+\\ln(x)}{x^2}"

    trace_id = await _ingest(client, "EJ-DER-005")
    status = (await client.get(f"/api/workflows/{trace_id}/status")).json()
    assert status["status"] == "interrupted"

    review = await client.post(f"/api/intentos/{trace_id}/review", json={"action": "approve"})
    assert review.status_code == 200, review.text
    status = (await client.get(f"/api/workflows/{trace_id}/status")).json()
    assert status["status"] == "completed", status

    # ── Resultado de la corrección ─────────────────────────────────────
    resp = await client.get(f"/api/intentos/{trace_id}/correction")
    assert resp.status_code == 200, resp.text
    result = resp.json()
    assert [p["es_correcto"] for p in result["pasos_feedback"]] == [True, False]
    assert result["puntuacion"] == 5.0
    assert {m["concepto_codigo"] for m in result["mastery_actualizado"]} == {"DER-02", "DER-03"}
    # Sin LLM: recomienda un ejercicio del banco que no ha intentado
    assert result["ejercicio_recomendado_id"] in {s.ejercicio.id for s in EJERCICIOS}
    assert result["ejercicio_recomendado_id"] != "EJ-DER-005"

    # ── Persistencia en Neo4j ──────────────────────────────────────────
    intento = await seeded_repos.get_intento_by_id(trace_id)
    assert isinstance(intento, Success), intento
    assert intento.unwrap().puntuacion == 5.0
    assert (
        await _count(
            neo4j_driver,
            "MATCH (:Ejercicio {id: 'EJ-DER-005'})-[:HAS_ATTEMPT]->(i:Intento {id: $id})"
            "-[:MADE_BY]->(:User {id: 'alumna_principal'}) RETURN count(i) AS n",
            id=trace_id,
        )
        == 1
    )
    assert (
        await _count(
            neo4j_driver,
            "MATCH (:User {id: 'alumna_principal'})-[m:MASTERY_LEVEL]->(:Concepto) "
            "RETURN count(m) AS n",
        )
        == 2
    )

    # ── Dashboard de progreso ──────────────────────────────────────────
    resp = await client.get("/api/progress/alumna_principal")
    assert resp.status_code == 200, resp.text
    progress = resp.json()
    por_codigo = {c["codigo"]: c for c in progress["conceptos"]}
    assert por_codigo["DER-02"]["intentos_totales"] == 1
    assert 0.0 < por_codigo["DER-02"]["mastery"] < 1.0
    assert progress["racha_actual"] == 0  # 5.0 < 7.0
    assert progress["siguiente_recomendacion"] is not None
    assert progress["siguiente_recomendacion"]["ejercicio_id"] != "EJ-DER-005"


@pytest.mark.asyncio
async def test_perfect_attempt_counts_for_streak(api: tuple[httpx.AsyncClient, FakeOCR]) -> None:
    client, ocr = api
    ocr.latex = "3x^2 - 6x + 2"

    trace_id = await _ingest(client, "EJ-DER-001")
    await client.post(f"/api/intentos/{trace_id}/review", json={"action": "approve"})

    result = (await client.get(f"/api/intentos/{trace_id}/correction")).json()
    assert result["puntuacion"] == 10.0
    progress = (await client.get("/api/progress/alumna_principal")).json()
    assert progress["racha_actual"] == 1


@pytest.mark.asyncio
async def test_unknown_exercise_fails_at_ingest(api: tuple[httpx.AsyncClient, FakeOCR]) -> None:
    client, ocr = api
    ocr.latex = "x"

    resp = await client.post(
        "/api/ingest",
        json={"ejercicio_id": "EJ-NOPE", "imagenes": ["https://example.test/a.png"]},
    )

    assert resp.status_code == 422
