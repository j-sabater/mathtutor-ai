"""BriefingBuilder: presupuesto de tokens, solo memoria aprobada, variantes (spec 02 A4, 05 §11)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from returns.result import Success
from tests.fakes.alumna import AHORA, cargar_alumna_grande
from tests.fakes.memory import InMemoryMemoryRepository

from mathtutor.agent.conversation.briefing import BriefingBuilder, count_tokens
from mathtutor.agent.prompts.templates_v2 import PromptTemplatesV2
from mathtutor.domain.memory import (
    CambioAAplicar,
    CambioPropuesto,
    Conversacion,
    DocumentoResumen,
    EstadoPropuesta,
    Propuesta,
    TipoPropuesta,
)

pytestmark = pytest.mark.unit

TEXTO_PENDIENTE = "ZZ-PENDIENTE-UNICO derivó mal una raíz cuadrada"


def _propuesta(id: str = "p-pend", codigo: str = "DER-04") -> Propuesta:
    return Propuesta(
        id=id,
        conversacion_id="c1",
        tipo=TipoPropuesta.OBSERVACION,
        estado=EstadoPropuesta.PENDIENTE,
        texto_origen="origen",
        resumen=TEXTO_PENDIENTE,
        cambios=[
            CambioPropuesto(concepto_codigo=codigo, estimacion_inicial=0.4, nivel_propuesto=0.4)
        ],
        created_at=AHORA,
    )


def _builder(repo: InMemoryMemoryRepository, variant: Any, **kw: Any) -> BriefingBuilder:
    return BriefingBuilder(repo, PromptTemplatesV2(), variant=variant, **kw)


@pytest.mark.asyncio
@pytest.mark.parametrize("variant", ["grafo", "log_plano"])
async def test_big_state_fits_budget(variant: str) -> None:
    repo = cargar_alumna_grande()
    res = await _builder(repo, variant).build([_propuesta()])
    assert isinstance(res, Success)
    texto = res.unwrap()
    assert count_tokens(texto) <= 1500
    assert "Pendiente de aprobación" in texto


@pytest.mark.asyncio
@pytest.mark.parametrize("variant", ["grafo", "log_plano"])
async def test_tiny_budget_still_respected_by_degrading(variant: str) -> None:
    repo = cargar_alumna_grande()
    res = await _builder(repo, variant, max_tokens=700).build([_propuesta()])
    assert isinstance(res, Success)
    assert count_tokens(res.unwrap()) <= 700


@pytest.mark.asyncio
@pytest.mark.parametrize("variant", ["grafo", "log_plano"])
async def test_pending_text_only_under_pending_block(variant: str) -> None:
    repo = cargar_alumna_grande()
    texto = (await _builder(repo, variant).build([_propuesta()])).unwrap()
    cabecera = texto.index("Pendiente de aprobación")
    assert TEXTO_PENDIENTE in texto
    assert texto.index(TEXTO_PENDIENTE) > cabecera
    assert TEXTO_PENDIENTE not in texto[:cabecera]


@pytest.mark.asyncio
@pytest.mark.parametrize("variant", ["grafo", "log_plano"])
async def test_no_pending_block_without_pendientes(variant: str) -> None:
    repo = cargar_alumna_grande()
    texto = (await _builder(repo, variant).build([])).unwrap()
    assert "Pendiente de aprobación" not in texto


@pytest.mark.asyncio
@pytest.mark.parametrize("variant", ["grafo", "log_plano"])
async def test_reverted_observations_never_appear(variant: str) -> None:
    repo = cargar_alumna_grande()
    repo.add_concepto("DER-04", "Derivación implícita")
    await repo.create_conversacion(
        Conversacion(id="c1", titulo="t", estado="activa", created_at=AHORA, updated_at=AHORA)
    )
    p = _propuesta("p-rev", "DER-04").model_copy(update={"resumen": "REVERTIDA-XYZ observación"})
    await repo.create_propuesta(p)
    ap = await repo.approve_propuesta(
        p,
        "alumna_principal",
        "obs-rev",
        [CambioAAplicar(cambio_id="x", concepto_codigo="DER-04", nivel_nuevo=0.5)],
        datetime.now(UTC),
    )
    assert isinstance(ap, Success)
    antes = (await _builder(repo, variant).build([])).unwrap()
    assert "REVERTIDA-XYZ" in antes
    assert isinstance(
        await repo.revert_propuesta("p-rev", "alumna_principal", datetime.now(UTC)), Success
    )
    despues = (await _builder(repo, variant).build([])).unwrap()
    assert "REVERTIDA-XYZ" not in despues


@pytest.mark.asyncio
async def test_log_plano_has_no_prerequisite_section() -> None:
    repo = cargar_alumna_grande()
    texto = (await _builder(repo, "log_plano").build([_propuesta()])).unwrap()
    assert "Prerrequisitos" not in texto
    # Observaciones más recientes primero.
    assert texto.index("Interpreta gráficamente") < texto.index("Explica la derivada como límite")


@pytest.mark.asyncio
async def test_grafo_marks_weak_prerequisites() -> None:
    repo = cargar_alumna_grande()
    # Foco DER-06 (pendiente): prerrequisitos DER-02 (0.8, fuerte) y CON-02 (0.4, débil).
    texto = (await _builder(repo, "grafo").build([_propuesta("p", "DER-06")])).unwrap()
    assert "Prerrequisitos" in texto
    lineas = texto.splitlines()
    assert any("CON-02" in ln and "0.4" in ln and "débil" in ln for ln in lineas)
    assert not any("DER-02" in ln and "débil" in ln for ln in lineas)


@pytest.mark.asyncio
async def test_grafo_focus_includes_recent_observation_concepts_max_three() -> None:
    repo = cargar_alumna_grande()
    texto = (await _builder(repo, "grafo").build([_propuesta("p", "DER-06")])).unwrap()
    focos = [ln for ln in texto.splitlines() if ln.startswith("### ")]
    assert 1 <= len(focos) <= 3
    assert any("DER-06" in f for f in focos)


@pytest.mark.asyncio
async def test_grafo_documents_are_listed_and_dropped_under_pressure() -> None:
    repo = cargar_alumna_grande()
    repo.add_documento(
        "LIM-01",
        DocumentoResumen(
            id="d1", titulo="DOC-TITULO-UNICO", tipo="ejercicios", fecha=AHORA, valoraciones=[]
        ),
    )
    holgado = (await _builder(repo, "grafo").build([])).unwrap()
    assert "DOC-TITULO-UNICO" in holgado
    ajustado = (await _builder(repo, "grafo", max_tokens=450).build([])).unwrap()
    assert "DOC-TITULO-UNICO" not in ajustado
    assert count_tokens(ajustado) <= 450


@pytest.mark.asyncio
async def test_unknown_pending_concept_is_skipped_as_focus() -> None:
    repo = cargar_alumna_grande()
    res = await _builder(repo, "grafo").build([_propuesta("p", "XXX-99")])
    assert isinstance(res, Success)
    texto = res.unwrap()
    assert "### XXX-99" not in texto
    assert TEXTO_PENDIENTE in texto


@pytest.mark.asyncio
@pytest.mark.parametrize("variant", ["grafo", "log_plano"])
async def test_many_pending_are_capped_to_fit_budget(variant: str) -> None:
    repo = cargar_alumna_grande()
    largo = "detalle " * 30
    pend = [
        _propuesta(f"p{i}").model_copy(
            update={"resumen": f"{largo}{i}", "created_at": AHORA + timedelta(minutes=i)}
        )
        for i in range(60)
    ]
    texto = (await _builder(repo, variant).build(pend)).unwrap()
    assert count_tokens(texto) <= 1500
    assert "propuestas pendientes más" in texto
    assert f"{largo}59" in texto  # las más recientes se conservan


@pytest.mark.asyncio
async def test_empty_memory_renders() -> None:
    res = await _builder(InMemoryMemoryRepository(), "grafo").build([])
    assert isinstance(res, Success)
