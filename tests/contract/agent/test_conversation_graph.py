"""``ConversationGraph``: bucle de herramientas, streaming y checkpoint (spec 02 A2, A7)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph
from returns.result import Failure, Result
from tests.fakes.llm import FakeAgentLLM, ScriptedTurn
from tests.fakes.memory import InMemoryMemoryRepository

from mathtutor.agent.conversation.briefing import BriefingBuilder
from mathtutor.agent.conversation.graph import (
    MAX_TOOL_CALLS_PER_TURN,
    build_conversation_graph,
)
from mathtutor.agent.conversation.messages import to_llm_messages
from mathtutor.agent.conversation.runtime import open_conversation_runtime
from mathtutor.agent.conversation.tools import ToolContext, ToolDefinition, build_tools
from mathtutor.agent.prompts.templates_v2 import PromptTemplatesV2
from mathtutor.agent.services.proposals import ProposalService
from mathtutor.core.clock import FixedClock
from mathtutor.core.config import Settings
from mathtutor.domain.memory import Conversacion
from mathtutor.graph.repositories import GraphError
from mathtutor.llm.agent_factory import AgentLLMFactory
from mathtutor.llm.protocol import LLMError, ModelCapabilities, ToolCall

pytestmark = pytest.mark.contract

AHORA = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
CID = "c1"
OVERRIDE = "fake:test"


@dataclass
class _Env:
    repo: InMemoryMemoryRepository
    fake: FakeAgentLLM
    deps: dict[str, Any]


def _env(capabilities: ModelCapabilities | None = None) -> _Env:
    repo = InMemoryMemoryRepository()
    repo.add_concepto("DER-01", "Derivada en un punto", 0.5)
    repo.add_concepto("DER-02", "Regla de la cadena")
    repo.conversaciones[CID] = Conversacion(
        id=CID, titulo="t", estado="activa", created_at=AHORA, updated_at=AHORA
    )
    clock = FixedClock(AHORA)
    fake = FakeAgentLLM(capabilities)
    settings = Settings(_env_file=None).model_copy(
        update={"app_env": "test", "llm_override": OVERRIDE}
    )
    factory = AgentLLMFactory(settings, _fake={OVERRIDE: fake})
    templates = PromptTemplatesV2()
    deps: dict[str, Any] = {
        "llm_factory": factory,
        "tools": build_tools(repo, ProposalService(repo, clock)),
        "briefing": BriefingBuilder(repo, templates, "grafo"),
        "memory": repo,
        "templates": templates,
        "clock": clock,
        "temperature": 0.3,
    }
    return _Env(repo, fake, deps)


def _compile(env: _Env) -> CompiledStateGraph[Any, Any, Any, Any]:
    return build_conversation_graph(**env.deps).compile(checkpointer=InMemorySaver())


def _config(thread: str = CID) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread}}


def _input(texto: str, turn_id: str = "t1") -> dict[str, Any]:
    return {"conversacion_id": CID, "turn_id": turn_id, "messages": [HumanMessage(content=texto)]}


async def _run(
    graph: CompiledStateGraph[Any, Any, Any, Any], texto: str, turn_id: str = "t1"
) -> list[dict[str, Any]]:
    return [
        chunk
        async for chunk in graph.astream(_input(texto, turn_id), _config(), stream_mode="custom")
    ]


def _call(name: str, call_id: str = "k1", **inp: Any) -> ToolCall:
    return ToolCall(id=call_id, name=name, input=inp)


_PROPONER = {
    "resumen": "Olvida derivar la función interna",
    "direccion": "dificultad",
    "intensidad": "leve",
    "conceptos": ["DER-02"],
    "estimaciones_iniciales": [{"concepto_codigo": "DER-02", "nivel": 0.4}],
    "patrones": None,
}


@pytest.mark.asyncio
async def test_text_only_turn_streams_deltas_and_stores_one_ai_message() -> None:
    env = _env()
    env.fake.script_turns(ScriptedTurn(text="Hola, ¿en qué te ayudo hoy?"))
    graph = _compile(env)

    chunks = await _run(graph, "Hola")

    assert chunks and all(c["type"] == "message.delta" for c in chunks)
    assert "".join(c["data"]["texto"] for c in chunks) == "Hola, ¿en qué te ayudo hoy?"
    state = (await graph.aget_state(_config())).values
    msgs = state["messages"]
    assert [type(m) for m in msgs] == [HumanMessage, AIMessage]
    assert msgs[1].content == "Hola, ¿en qué te ayudo hoy?"
    assert msgs[1].additional_kwargs["created_at"] == AHORA.isoformat()
    assert state["error"] is None and state["error_code"] is None and state["turn_id"] == "t1"
    llm_call = env.fake.calls[0]
    assert llm_call.temperature == 0.3
    assert [t.name for t in llm_call.tools][0] == "estado_alumna"
    assert "`proponer_observacion`" in llm_call.system and "2026-12-18" in llm_call.system


@pytest.mark.asyncio
async def test_tool_loop_creates_proposal_and_emits_events_in_order() -> None:
    env = _env()
    env.fake.script_turns(
        ScriptedTurn(tool_calls=[_call("buscar_concepto", "k1", texto="cadena")]),
        ScriptedTurn(tool_calls=[_call("proponer_observacion", "k2", **_PROPONER)]),
        ScriptedTurn(text="He propuesto una observación pendiente de tu aprobación."),
    )
    graph = _compile(env)

    chunks = await _run(graph, "Ha tenido problemas con la regla de la cadena")

    tipos = [c["type"] for c in chunks]
    assert tipos[:5] == [
        "tool.started",
        "tool.finished",
        "tool.started",
        "proposal.created",
        "tool.finished",
    ]
    assert set(tipos[5:]) == {"message.delta"}
    assert chunks[0]["data"] == {
        "nombre": "buscar_concepto",
        "etiqueta": "Consultando memoria…",
        "tool_call_id": "k1",
    }
    assert chunks[1]["data"]["ok"] is True
    [propuesta] = env.repo.propuestas.values()
    assert propuesta.conversacion_id == CID
    assert propuesta.texto_origen == "Ha tenido problemas con la regla de la cadena"
    assert chunks[3]["data"]["propuesta"]["id"] == propuesta.id
    assert chunks[3]["data"]["propuesta"]["estado"] == "pendiente"

    state = (await graph.aget_state(_config())).values
    tipos_msg = [type(m) for m in state["messages"]]
    assert tipos_msg == [HumanMessage, AIMessage, ToolMessage, AIMessage, ToolMessage, AIMessage]
    tool_msg = state["messages"][4]
    assert tool_msg.tool_call_id == "k2"
    assert json.loads(tool_msg.content) == {"propuesta_id": propuesta.id}
    assert state["tool_calls_turno"] == 2
    assert state["propuestas_pendientes"] == [propuesta.id]
    # El modelo recibe el resultado de la herramienta en la llamada siguiente.
    segunda = to_llm_messages(state["messages"][:3])
    assert env.fake.calls[1].messages == tuple(segunda)


@pytest.mark.asyncio
async def test_ninth_reason_call_gets_no_tools() -> None:
    env = _env()
    env.fake.script_turns(
        *(
            ScriptedTurn(tool_calls=[_call("estado_alumna", f"k{i}")])
            for i in range(MAX_TOOL_CALLS_PER_TURN + 1)
        ),
    )
    graph = _compile(env)

    await _run(graph, "Analiza a la alumna")

    assert MAX_TOOL_CALLS_PER_TURN == 8
    assert len(env.fake.calls) == 9
    assert all(c.tools for c in env.fake.calls[:8])
    assert env.fake.calls[8].tools == ()
    state = (await graph.aget_state(_config())).values
    assert state["tool_calls_turno"] == 8
    # Las llamadas pedidas sin herramientas ofrecidas se descartan: el turno termina.
    last = state["messages"][-1]
    assert isinstance(last, AIMessage) and not last.tool_calls


@pytest.mark.asyncio
async def test_llm_error_sets_error_and_keeps_human_message() -> None:
    env = _env()
    env.fake.fail_with(
        LLMError(code="UNAVAILABLE", message="NVIDIA no responde.", provider="f", recoverable=True)
    )
    graph = _compile(env)

    chunks = await _run(graph, "Hola")

    assert chunks == []
    state = (await graph.aget_state(_config())).values
    assert state["error"] == "NVIDIA no responde."
    assert state["error_code"] == "UNAVAILABLE"
    assert [type(m) for m in state["messages"]] == [HumanMessage]
    assert state["messages"][0].content == "Hola"


class _BrokenBriefing:
    async def build(self, pendientes: list[Any]) -> Result[str, GraphError]:
        return Failure(GraphError(code="UNAVAILABLE", message="Neo4j caído", operation="x"))


@pytest.mark.asyncio
async def test_briefing_failure_renders_template_fallback() -> None:
    env = _env()
    env.deps["briefing"] = _BrokenBriefing()
    env.fake.script_turns(ScriptedTurn(text="Vale."))
    graph = _compile(env)

    await _run(graph, "Hola")

    system = env.fake.calls[0].system
    assert "No se ha podido cargar la memoria de la alumna" in system
    state = (await graph.aget_state(_config())).values
    assert state["briefing"] is None and state["error"] is None


@pytest.mark.asyncio
async def test_failed_probe_sets_error_code() -> None:
    env = _env()
    sin_modelo = Settings(_env_file=None).model_copy(
        update={"app_env": "test", "llm_override": None, "llm_model_chat": None}
    )
    env.deps["llm_factory"] = AgentLLMFactory(sin_modelo)
    graph = _compile(env)

    await _run(graph, "Hola")

    state = (await graph.aget_state(_config())).values
    assert state["error_code"] == "NOT_CONFIGURED"
    assert state["error"]
    assert [type(m) for m in state["messages"]] == [HumanMessage]


@pytest.mark.asyncio
async def test_second_turn_sees_history_and_pending_proposal() -> None:
    env = _env()
    env.fake.script_turns(
        ScriptedTurn(tool_calls=[_call("proponer_observacion", "k1", **_PROPONER)]),
        ScriptedTurn(text="Propuesta creada."),
        ScriptedTurn(text="Seguimos."),
    )
    graph = _compile(env)
    await _run(graph, "Primer mensaje", "t1")

    await _run(graph, "Segundo mensaje", "t2")

    ultima = env.fake.calls[-1]
    contenidos = [m.content for m in ultima.messages]
    assert contenidos[0] == "Primer mensaje"
    assert contenidos[-1] == "Segundo mensaje"
    assert "Pendiente de aprobación" in ultima.system
    assert "Olvida derivar la función interna" in ultima.system
    state = (await graph.aget_state(_config())).values
    assert state["turn_id"] == "t2" and state["tool_calls_turno"] == 0


@pytest.mark.asyncio
async def test_model_without_tool_support_is_called_without_tools() -> None:
    env = _env(ModelCapabilities(tools=False, json_schema=False, vision=False, context_tokens=8000))
    env.fake.script_turns(ScriptedTurn(text="Sin herramientas."))
    graph = _compile(env)

    await _run(graph, "Hola")

    assert env.fake.calls[0].tools == ()
    assert "(ninguna)" in env.fake.calls[0].system


@pytest.mark.asyncio
async def test_tool_exception_becomes_failed_tool_result() -> None:
    env = _env()

    async def _explota(_: Any, __: ToolContext) -> Result[Any, Any]:
        raise RuntimeError("boom")

    rota = ToolDefinition("rota", "Herramienta rota.", "Probando…", ToolContext, _explota)
    env.deps["tools"] = [rota]
    env.fake.script_turns(
        ScriptedTurn(tool_calls=[_call("rota", "k1", conversacion_id="x", texto_origen="y")]),
        ScriptedTurn(text="La herramienta falló."),
    )
    graph = _compile(env)

    chunks = await _run(graph, "Hola")

    assert [c["type"] for c in chunks][:2] == ["tool.started", "tool.finished"]
    assert chunks[1]["data"]["ok"] is False
    state = (await graph.aget_state(_config())).values
    data = json.loads(state["messages"][2].content)
    assert data["code"] == "INTERNAL_ERROR"
    assert state["error"] is None


@pytest.mark.asyncio
async def test_runtime_persists_conversation_in_sqlite(tmp_path: Path) -> None:
    env = _env()
    env.fake.script_turns(ScriptedTurn(text="Uno."), ScriptedTurn(text="Dos."))
    path = tmp_path / "nested" / "conversations.sqlite"

    async with open_conversation_runtime(checkpoint_path=path, **env.deps) as rt:
        await rt.graph.ainvoke(_input("Primero"), _config())
    assert path.exists()

    async with open_conversation_runtime(checkpoint_path=path, **env.deps) as rt:
        await rt.graph.ainvoke(_input("Segundo", "t2"), _config())
        state = (await rt.graph.aget_state(_config())).values
    assert [m.content for m in state["messages"]] == ["Primero", "Uno.", "Segundo", "Dos."]
    assert state["messages"][1].additional_kwargs["created_at"] == AHORA.isoformat()
