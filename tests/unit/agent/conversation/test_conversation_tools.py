"""Herramientas de la conversación: contratos estrictos y errores (spec 03 §A8)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict
from tests.fakes.memory import InMemoryMemoryRepository

from mathtutor.agent.conversation.tools import (
    ToolContext,
    ToolDefinition,
    build_tools,
    run_tool,
    to_tool_specs,
)
from mathtutor.agent.services.proposals import ProposalService
from mathtutor.core.clock import FixedClock
from mathtutor.domain.memory import Conversacion
from mathtutor.llm.protocol import ToolCall

pytestmark = pytest.mark.unit

CTX = ToolContext(conversacion_id="c1", texto_origen="mensaje del tutor")


def _setup() -> tuple[InMemoryMemoryRepository, dict[str, ToolDefinition]]:
    repo = InMemoryMemoryRepository()
    repo.add_concepto("DER-01", "Derivada en un punto", 0.5)
    repo.add_concepto("DER-02", "Regla de la cadena")
    repo.add_patron("ERR-CADENA-1", "DER-02")
    ahora = datetime(2026, 12, 18, tzinfo=UTC)
    repo.conversaciones["c1"] = Conversacion(
        id="c1", titulo="t", estado="activa", created_at=ahora, updated_at=ahora
    )
    svc = ProposalService(repo, FixedClock(ahora))
    defs = build_tools(repo, svc)
    return repo, {d.name: d for d in defs}


def _call(name: str, **inp: Any) -> ToolCall:
    return ToolCall(id="t1", name=name, input=inp)


def _walk_objects(node: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if "properties" in node or node.get("type") == "object":
            out.append(node)
        for v in node.values():
            out.extend(_walk_objects(v))
    elif isinstance(node, list):
        for v in node:
            out.extend(_walk_objects(v))
    return out


def test_tool_order_and_labels() -> None:
    _, defs = _setup()
    assert list(defs) == [
        "estado_alumna",
        "buscar_concepto",
        "vecindario_concepto",
        "historial_observaciones",
        "buscar_patrones",
        "proponer_observacion",
        "proponer_estado_curricular",
        "proponer_patron",
    ]
    assert defs["estado_alumna"].etiqueta == "Consultando memoria…"
    assert defs["proponer_patron"].etiqueta == "Creando propuesta…"


def test_tool_specs_are_strict() -> None:
    _, defs = _setup()
    specs = to_tool_specs(list(defs.values()))
    assert len(specs) == 8
    for spec in specs:
        objs = _walk_objects(spec.input_schema)
        assert objs
        for o in objs:
            assert o.get("additionalProperties") is False
            assert set(o.get("required", [])) == set(o.get("properties", {}))


class _ConMapa(BaseModel):
    """Modelo cuyo esquema incluye un objeto sin ``properties`` (un ``dict``)."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    mapa: dict[str, int]


async def _sin_uso(inp: Any, ctx: ToolContext) -> Any:  # pragma: no cover - no se ejecuta
    raise AssertionError


def test_objects_without_properties_get_empty_properties_and_required() -> None:
    """Los proveedores estrictos exigen ``properties`` y ``required`` en todo objeto."""
    _, defs = _setup()
    extra = ToolDefinition("con_mapa", "d", "e", _ConMapa, _sin_uso)
    specs = to_tool_specs([*defs.values(), extra])
    for spec in specs:
        for o in _walk_objects(spec.input_schema):
            assert isinstance(o.get("properties"), dict), (spec.name, o)
            assert isinstance(o.get("required"), list), (spec.name, o)
            assert o.get("additionalProperties") is False
    estado = next(s for s in specs if s.name == "estado_alumna").input_schema
    assert (estado["properties"], estado["required"]) == ({}, [])
    mapa = next(s for s in specs if s.name == "con_mapa").input_schema["properties"]["mapa"]
    assert (mapa["properties"], mapa["required"]) == ({}, [])


def test_no_tool_description_says_the_student_approves() -> None:
    """Quien aprueba las propuestas es el tutor, nunca la alumna."""
    _, defs = _setup()
    for d in defs.values():
        texto = d.description.lower()
        assert "alumna debe aprobar" not in texto, d.name
        assert "alumna aprueba" not in texto, d.name
    assert "tutor" in defs["proponer_observacion"].description.lower()


@pytest.mark.asyncio
async def test_proponer_observacion_rejects_missing_estimate_and_unknown_codes() -> None:
    repo, defs = _setup()
    base = {"resumen": "r", "direccion": "dificultad", "intensidad": "leve"}
    sin_estimacion = _call("proponer_observacion", conceptos=["DER-02"], **base)
    concepto_malo = _call("proponer_observacion", conceptos=["XXX-99"], **base)
    patron_malo = _call("proponer_observacion", conceptos=["DER-01"], patrones=["ERR-NOPE"], **base)
    for c in (sin_estimacion, concepto_malo, patron_malo):
        out = await run_tool(defs, c, CTX)
        assert out.ok is False
        assert out.propuesta_id is None
    assert repo.propuestas == {}


@pytest.mark.asyncio
async def test_proponer_observacion_success_returns_propuesta_id() -> None:
    repo, defs = _setup()
    call = _call(
        "proponer_observacion",
        resumen="r",
        direccion="dificultad",
        intensidad="leve",
        conceptos=["DER-02"],
        estimaciones_iniciales=[{"concepto_codigo": "DER-02", "nivel": 0.4}],
        patrones=None,
    )
    out = await run_tool(defs, call, CTX)
    assert out.ok is True
    assert out.propuesta_id is not None
    assert out.data == {"propuesta_id": out.propuesta_id}
    assert repo.propuestas[out.propuesta_id].texto_origen == "mensaje del tutor"
    assert repo.propuestas[out.propuesta_id].conversacion_id == "c1"


@pytest.mark.asyncio
async def test_invalid_arguments_message_names_fields() -> None:
    _, defs = _setup()
    out = await run_tool(defs, _call("proponer_observacion", resumen="r", extra=1), CTX)
    assert out.ok is False
    msg = str(out.data["message"])
    for campo in ("direccion", "intensidad", "conceptos", "extra"):
        assert campo in msg
    bad = await run_tool(
        defs, ToolCall(id="t", name="buscar_concepto", input={"__invalid_json__": "{x"}), CTX
    )
    assert bad.ok is False and "JSON" in str(bad.data["message"])
    unk = await run_tool(defs, _call("no_existe"), CTX)
    assert unk.ok is False and "no_existe" in str(unk.data["message"])


@pytest.mark.asyncio
async def test_buscar_concepto_returns_max_5() -> None:
    repo, defs = _setup()
    for i in range(8):
        repo.add_concepto(f"INT-0{i}", f"Integral tipo {i}")
    out = await run_tool(defs, _call("buscar_concepto", texto="integral"), CTX)
    assert out.ok is True
    assert 1 <= len(out.data["resultados"]) <= 5
