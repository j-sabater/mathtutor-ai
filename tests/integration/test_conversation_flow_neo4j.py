"""Flujo conversacional completo contra Neo4j real (spec 04 §A4 escenarios 1, 2 y 7).

Pasa por ``build_v2_services`` (el cableado real del lifespan y de la CLI) con ``FakeAgentLLM``
guionizado y un checkpoint SQLite en ``tmp_path``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from neo4j import AsyncDriver
from returns.result import Failure, Success

from mathtutor.agent.services.proposals import ProponerObservacionInput
from mathtutor.agent.wiring import V2Services, build_v2_services
from mathtutor.cli.chat import run_chat
from mathtutor.core.config import Settings
from mathtutor.domain.memory import ALUMNA_ID, EstadoPropuesta
from mathtutor.llm.agent_factory import AgentLLMFactory
from mathtutor.llm.fake import FakeAgentLLM, ScriptedTurn
from mathtutor.llm.protocol import ToolCall

pytestmark = pytest.mark.integration

OVERRIDE = "fake:test"
PASSWORD = "test-password"

OBSERVACION = {
    "resumen": "Olvida derivar la función interna",
    "direccion": "dificultad",
    "intensidad": "leve",
    "conceptos": ["DER-02"],
    "estimaciones_iniciales": [{"concepto_codigo": "DER-02", "nivel": 0.4}],
}
PATRON = {
    "patron": {
        "codigo": "ERR-CADENA-INTERNA",
        "nombre": "Olvida la derivada interna",
        "descripcion": "Deriva solo la función externa",
        "concepto_codigo": "DER-02",
        "severidad": 2,
    },
    "motivo": "Patrón recurrente en la regla de la cadena",
}


def _settings(neo4j_url: str, tmp_path: Path, **extra: Any) -> Settings:
    return Settings(_env_file=None).model_copy(
        update={
            "app_env": "test",
            "neo4j_uri": neo4j_url,
            "neo4j_user": "neo4j",
            "neo4j_password": PASSWORD,
            "neo4j_database": "neo4j",
            "conversation_checkpoint_path": tmp_path / "conv.sqlite",
            **extra,
        }
    )


def _script(tmp_path: Path, turns: list[dict[str, Any]]) -> str:
    path = tmp_path / "script.json"
    path.write_text(json.dumps({"turns": turns}), encoding="utf-8")
    return f"fake:{path}"


def _llamada(nombre: str, entrada: dict[str, Any]) -> dict[str, Any]:
    return {"tool_calls": [{"id": f"call-{nombre}", "name": nombre, "input": entrada}]}


async def _turno(services: V2Services, conversacion_id: str, texto: str) -> tuple[list[str], str]:
    """Envía ``texto`` y devuelve (ids de propuestas creadas, texto streameado)."""
    creadas: list[str] = []
    texto_stream = ""
    async with services.bus.subscribe(conversacion_id) as eventos:
        enviado = await services.conversations.enviar(conversacion_id, texto)
        assert isinstance(enviado, Success), enviado
        async for ev in eventos:
            if ev.type == "proposal.created":
                creadas.append(ev.data["propuesta"]["id"])
            elif ev.type == "message.delta":
                texto_stream += ev.data["texto"]
            elif ev.type == "turn.finished":
                break
            elif ev.type == "turn.failed":
                pytest.fail(f"turno fallido: {ev.data}")
    return creadas, texto_stream


async def _nueva(services: V2Services) -> str:
    res = await services.conversations.crear("Prueba")
    assert isinstance(res, Success), res
    return res.unwrap().id


async def _count(driver: AsyncDriver, query: str, **params: Any) -> int:
    records, _, _ = await driver.execute_query(query, params)
    return int(records[0]["n"])


@pytest_asyncio.fixture
async def aislado(migrated_driver: AsyncDriver) -> AsyncDriver:
    return migrated_driver


@pytest.mark.asyncio
async def test_approve_observation_then_revert_restores_level(
    aislado: AsyncDriver, neo4j_url: str, tmp_path: Path
) -> None:
    turns = [_llamada("proponer_observacion", OBSERVACION), {"text": "Propuesta creada."}]
    settings = _settings(neo4j_url, tmp_path, llm_override=_script(tmp_path, turns))

    async with build_v2_services(settings) as services:
        cid = await _nueva(services)
        antes = (await services.memory.get_niveles(ALUMNA_ID, ["DER-02"])).unwrap()["DER-02"]

        creadas, texto = await _turno(services, cid, "Mi alumna olvida la derivada interna")
        assert texto == "Propuesta creada." and len(creadas) == 1
        pid = creadas[0]
        esperado = (await services.memory.get_propuesta(pid)).unwrap().cambios[0].nivel_propuesto
        assert esperado != antes

        aprobada = await services.proposals.aprobar(pid, None)
        assert isinstance(aprobada, Success), aprobada
        nivel = (await services.memory.get_niveles(ALUMNA_ID, ["DER-02"])).unwrap()["DER-02"]
        assert nivel == esperado
        assert await _count(aislado, "MATCH (o:Observacion) RETURN count(o) AS n") == 1
        assert await _count(aislado, "MATCH (c:CambioDominio) RETURN count(c) AS n") >= 1

        revertida = await services.proposals.revertir(pid)
        assert isinstance(revertida, Success), revertida
        assert (await services.memory.get_niveles(ALUMNA_ID, ["DER-02"])).unwrap()[
            "DER-02"
        ] == antes
        propuesta = (await services.memory.get_propuesta(pid)).unwrap()
        assert propuesta.estado == EstadoPropuesta.REVERTIDA


@pytest.mark.asyncio
async def test_revert_pattern_proposal_conflicts_while_observation_uses_it(
    aislado: AsyncDriver, neo4j_url: str, tmp_path: Path
) -> None:
    turns = [_llamada("proponer_patron", PATRON), {"text": "Patrón propuesto."}]
    settings = _settings(neo4j_url, tmp_path, llm_override=_script(tmp_path, turns))

    async with build_v2_services(settings) as services:
        cid = await _nueva(services)
        creadas, _ = await _turno(services, cid, "Hay un patrón nuevo")
        patron_id = creadas[0]
        assert isinstance(await services.proposals.aprobar(patron_id, None), Success)
        existe = "MATCH (p:PatronDeError {codigo: 'ERR-CADENA-INTERNA'}) RETURN count(p) AS n"
        assert await _count(aislado, existe) == 1

        obs = await services.proposals.proponer_observacion(
            cid,
            "texto",
            ProponerObservacionInput.model_validate(
                {**OBSERVACION, "patrones": ["ERR-CADENA-INTERNA"]}
            ),
        )
        assert isinstance(obs, Success), obs
        assert isinstance(await services.proposals.aprobar(obs.unwrap().id, None), Success)

        conflicto = await services.proposals.revertir(patron_id)

        assert isinstance(conflicto, Failure) and conflicto.failure().code == "CONFLICT"
        assert await _count(aislado, existe) == 1


@pytest.mark.asyncio
async def test_pattern_revert_conflicts_even_after_observation_reverted(
    aislado: AsyncDriver, neo4j_url: str, tmp_path: Path
) -> None:
    turns = [_llamada("proponer_patron", PATRON), {"text": "Patrón propuesto."}]
    settings = _settings(neo4j_url, tmp_path, llm_override=_script(tmp_path, turns))

    async with build_v2_services(settings) as services:
        cid = await _nueva(services)
        creadas, _ = await _turno(services, cid, "Hay un patrón nuevo")
        patron_id = creadas[0]
        assert isinstance(await services.proposals.aprobar(patron_id, None), Success)
        obs = await services.proposals.proponer_observacion(
            cid,
            "texto",
            ProponerObservacionInput.model_validate(
                {**OBSERVACION, "patrones": ["ERR-CADENA-INTERNA"]}
            ),
        )
        assert isinstance(obs, Success), obs
        assert isinstance(await services.proposals.aprobar(obs.unwrap().id, None), Success)
        assert isinstance(await services.proposals.revertir(obs.unwrap().id), Success)

        conflicto = await services.proposals.revertir(patron_id)

        assert isinstance(conflicto, Failure) and conflicto.failure().code == "CONFLICT"
        existe = "MATCH (p:PatronDeError {codigo: 'ERR-CADENA-INTERNA'}) RETURN count(p) AS n"
        assert await _count(aislado, existe) == 1


@pytest.mark.asyncio
async def test_second_turn_briefing_has_approved_proposal_not_in_pending_block(
    aislado: AsyncDriver, neo4j_url: str, tmp_path: Path
) -> None:
    fake = FakeAgentLLM()
    fake.script_turns(
        ScriptedTurn(
            tool_calls=[ToolCall(id="k1", name="proponer_observacion", input=OBSERVACION)]
        ),
        ScriptedTurn(text="Propuesta creada."),
        ScriptedTurn(text="Entendido."),
    )
    settings = _settings(neo4j_url, tmp_path, llm_override=OVERRIDE)
    factory = AgentLLMFactory(settings, _fake={OVERRIDE: fake})

    async with build_v2_services(settings, llm_factory=factory) as services:
        cid = await _nueva(services)
        creadas, _ = await _turno(services, cid, "Mi alumna olvida la derivada interna")
        await services.conversations.esperar(cid)
        assert isinstance(await services.proposals.aprobar(creadas[0], None), Success)
        await _turno(services, cid, "Sigamos")

    segundo = fake.calls[-1].system
    assert "## Pendiente de aprobación" not in segundo
    assert OBSERVACION["resumen"] in segundo
    assert "DER-02" in segundo


@pytest.mark.asyncio
async def test_chat_loop_streams_lists_and_approves(
    aislado: AsyncDriver,
    neo4j_url: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    turns = [_llamada("proponer_observacion", OBSERVACION), {"text": "Propuesta creada."}]
    settings = _settings(neo4j_url, tmp_path, llm_override=_script(tmp_path, turns))
    capturado: dict[str, str] = {}

    async with build_v2_services(settings) as services:
        entradas: Iterator[str] = iter(["Mi alumna olvida la derivada interna", "/pendientes"])

        async def leer() -> str | None:
            siguiente = next(entradas, None)
            if siguiente is None:
                # Tras /pendientes: aprobar la propuesta pendiente y salir.
                if "pid" not in capturado:
                    pendientes = (
                        await services.memory.list_propuestas(EstadoPropuesta.PENDIENTE, None)
                    ).unwrap()
                    capturado["pid"] = pendientes[0].id
                    capturado["nivel"] = str(pendientes[0].cambios[0].nivel_propuesto)
                    return f"/aprobar {capturado['pid']}"
                return "/salir"
            return siguiente

        assert await run_chat(services, None, leer) == 0
        niveles = (await services.memory.get_niveles(ALUMNA_ID, ["DER-02"])).unwrap()

    salida = capsys.readouterr().out
    assert "Propuesta creada." in salida
    assert f"Propuesta pendiente {capturado['pid']}" in salida
    assert f"Propuesta {capturado['pid']} aprobada." in salida
    assert niveles["DER-02"] == float(capturado["nivel"])
