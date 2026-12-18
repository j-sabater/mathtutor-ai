"""``ConversationService``: turnos en segundo plano, eventos e historial (spec 02, 05 §14)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from returns.result import Failure, Success
from tests.fakes.llm import FakeAgentLLM, ScriptedTurn
from tests.fakes.memory import InMemoryMemoryRepository

from mathtutor.agent.conversation.briefing import BriefingBuilder
from mathtutor.agent.conversation.events import EventBus, WsEvent
from mathtutor.agent.conversation.graph import MAX_TOOL_CALLS_PER_TURN, build_conversation_graph
from mathtutor.agent.conversation.runtime import ConversationRuntime
from mathtutor.agent.conversation.service import (
    RESPUESTA_VACIA,
    ConversationService,
    titulo_desde_mensaje,
)
from mathtutor.agent.conversation.tools import build_tools
from mathtutor.agent.prompts.templates_v2 import PromptTemplatesV2
from mathtutor.agent.services.proposals import ProposalService
from mathtutor.core.clock import FixedClock
from mathtutor.core.config import Settings
from mathtutor.domain.memory import Conversacion
from mathtutor.llm.agent_factory import AgentLLMFactory
from mathtutor.llm.protocol import (
    ConversationStreamEvent,
    LLMError,
    LLMMessage,
    ToolCall,
    ToolSpec,
)

pytestmark = pytest.mark.unit

AHORA = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
OVERRIDE = "fake:test"

_PROPONER = {
    "resumen": "Olvida derivar la función interna",
    "direccion": "dificultad",
    "intensidad": "leve",
    "conceptos": ["DER-02"],
    "estimaciones_iniciales": [{"concepto_codigo": "DER-02", "nivel": 0.4}],
}


class GatedFakeLLM(FakeAgentLLM):
    """``FakeAgentLLM`` que no responde hasta que se abre ``gate``."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()
        self.started = asyncio.Event()

    async def stream_turn(
        self,
        *,
        system: str,
        messages: list[LLMMessage],
        tools: list[ToolSpec],
        temperature: float,
        max_tokens: int | None = None,
    ) -> AsyncIterator[ConversationStreamEvent]:
        self.started.set()
        await self.gate.wait()
        async for ev in super().stream_turn(
            system=system,
            messages=messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
        ):
            yield ev


@dataclass
class _Env:
    repo: InMemoryMemoryRepository
    fake: FakeAgentLLM
    bus: EventBus
    clock: FixedClock
    service: ConversationService
    runtime: ConversationRuntime


def _env(fake: FakeAgentLLM | None = None, proveedor: str = "nvidia") -> _Env:
    repo = InMemoryMemoryRepository()
    repo.add_concepto("DER-01", "Derivada en un punto", 0.5)
    repo.add_concepto("DER-02", "Regla de la cadena")
    clock = FixedClock(AHORA)
    llm = fake or FakeAgentLLM()
    settings = Settings(_env_file=None).model_copy(
        update={"app_env": "test", "llm_override": OVERRIDE}
    )
    factory = AgentLLMFactory(settings, _fake={OVERRIDE: llm})
    templates = PromptTemplatesV2()
    saver = InMemorySaver()
    graph = build_conversation_graph(
        llm_factory=factory,
        tools=build_tools(repo, ProposalService(repo, clock)),
        briefing=BriefingBuilder(repo, templates, "grafo"),
        memory=repo,
        templates=templates,
        clock=clock,
        temperature=0.3,
    ).compile(checkpointer=saver)
    runtime = ConversationRuntime(graph=graph, checkpointer=saver)
    bus = EventBus()
    service = ConversationService(runtime, repo, bus, clock, proveedor=proveedor)
    return _Env(repo, llm, bus, clock, service, runtime)


async def _nueva(env: _Env, titulo: str | None = None) -> Conversacion:
    res = await env.service.crear(titulo)
    assert isinstance(res, Success)
    return res.unwrap()


async def _turno(env: _Env, cid: str, texto: str) -> tuple[str, list[WsEvent]]:
    """Envía ``texto``, espera el turno y devuelve el ``turn_id`` y los eventos recibidos."""
    eventos: list[WsEvent] = []
    async with env.bus.subscribe(cid) as it:
        res = await env.service.enviar(cid, texto)
        assert isinstance(res, Success), res
        await env.service.esperar(cid)
        while True:
            try:
                ev = await asyncio.wait_for(anext(it), 0.05)
            except TimeoutError:
                break
            eventos.append(ev)
    return res.unwrap(), eventos


def _call(name: str, call_id: str, **inp: Any) -> ToolCall:
    return ToolCall(id=call_id, name=name, input=inp)


def _unavailable(code: str = "UNAVAILABLE") -> LLMError:
    return LLMError(code=code, message="NVIDIA no responde.", provider="f", recoverable=True)


# ── Conversaciones ─────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_crear_listar_y_editar_conversaciones() -> None:
    env = _env()
    sin_titulo = await _nueva(env)
    con_titulo = await _nueva(env, "Derivadas")

    assert sin_titulo.titulo == "" and sin_titulo.estado == "activa"
    assert sin_titulo.created_at == AHORA and sin_titulo.id != con_titulo.id
    editada = await env.service.editar(con_titulo.id, titulo="Límites", archivada=True)
    assert editada.unwrap().titulo == "Límites" and editada.unwrap().estado == "archivada"
    activas = (await env.service.listar(incluir_archivadas=False)).unwrap()
    todas = (await env.service.listar(incluir_archivadas=True)).unwrap()
    assert [c.id for c in activas] == [sin_titulo.id]
    assert {c.id for c in todas} == {sin_titulo.id, con_titulo.id}
    reactivada = await env.service.editar(con_titulo.id, titulo=None, archivada=False)
    assert reactivada.unwrap().estado == "activa"


@pytest.mark.asyncio
async def test_editar_errores() -> None:
    env = _env()
    conv = await _nueva(env, "x")

    no_existe = await env.service.editar("nope", titulo="a", archivada=None)
    vacio = await env.service.editar(conv.id, titulo="   ", archivada=None)

    assert isinstance(no_existe, Failure) and no_existe.failure().code == "NOT_FOUND"
    assert isinstance(vacio, Failure) and vacio.failure().code == "INVALID"


# ── Envío ──────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_enviar_rechaza_texto_vacio_y_conversacion_inexistente() -> None:
    env = _env()
    conv = await _nueva(env)

    vacio = await env.service.enviar(conv.id, "  \n ")
    no_existe = await env.service.enviar("nope", "Hola")

    assert isinstance(vacio, Failure) and vacio.failure().code == "INVALID"
    assert isinstance(no_existe, Failure) and no_existe.failure().code == "NOT_FOUND"
    assert env.fake.calls == []


@pytest.mark.asyncio
async def test_successful_turn_event_order_on_bus() -> None:
    env = _env()
    env.fake.script_turns(
        ScriptedTurn(tool_calls=[_call("proponer_observacion", "k1", **_PROPONER)]),
        ScriptedTurn(text="He creado una propuesta."),
    )
    conv = await _nueva(env, "t")
    env.clock.advance(60)

    turn_id, eventos = await _turno(env, conv.id, "Le cuesta la regla de la cadena")

    tipos = [e.type for e in eventos]
    assert tipos[:4] == ["turn.started", "tool.started", "proposal.created", "tool.finished"]
    assert set(tipos[4:-1]) == {"message.delta"}
    assert tipos[-1] == "turn.finished"
    assert all(e.conversacion_id == conv.id and e.turn_id == turn_id for e in eventos)
    assert "".join(e.data["texto"] for e in eventos if e.type == "message.delta") == (
        "He creado una propuesta."
    )
    assert eventos[-1].data["texto"] == "He creado una propuesta."
    assert eventos[-1].data["mensaje_id"]
    # touch_conversacion al terminar.
    assert env.repo.conversaciones[conv.id].updated_at == env.clock.now()


@pytest.mark.asyncio
async def test_second_message_during_turn_is_rejected() -> None:
    fake = GatedFakeLLM()
    env = _env(fake)
    fake.script_turns(ScriptedTurn(text="Primera."), ScriptedTurn(text="Segunda."))
    conv = await _nueva(env, "t")
    otra = await _nueva(env, "otra")

    primero = await env.service.enviar(conv.id, "Uno")
    await asyncio.wait_for(fake.started.wait(), 1)
    segundo = await env.service.enviar(conv.id, "Dos")
    # Otra conversación no queda bloqueada.
    paralelo = await env.service.enviar(otra.id, "Paralelo")

    assert isinstance(primero, Success)
    assert isinstance(segundo, Failure) and segundo.failure().code == "CONFLICT"
    assert isinstance(paralelo, Success)
    fake.gate.set()
    await env.service.esperar(conv.id)
    await env.service.esperar(otra.id)
    tercero = await env.service.enviar(conv.id, "Tres")
    assert isinstance(tercero, Success)
    await env.service.esperar(conv.id)
    textos = [m.texto for m in (await env.service.historial(conv.id)).unwrap()]
    assert "Dos" not in textos and textos[0] == "Uno" and textos[2] == "Tres"


@pytest.mark.asyncio
async def test_concurrent_enviar_calls_only_one_wins() -> None:
    fake = GatedFakeLLM()
    env = _env(fake)
    fake.script_turns(ScriptedTurn(text="Hola."))
    conv = await _nueva(env, "t")

    resultados = await asyncio.gather(*(env.service.enviar(conv.id, f"m{i}") for i in range(5)))

    assert sum(isinstance(r, Success) for r in resultados) == 1
    assert all(r.failure().code == "CONFLICT" for r in resultados if isinstance(r, Failure))
    fake.gate.set()
    await env.service.esperar(conv.id)


@pytest.mark.asyncio
async def test_llm_failure_emits_turn_failed_and_keeps_history() -> None:
    env = _env()
    env.fake.fail_with(_unavailable())
    env.fake.script_turns(ScriptedTurn(text="Ahora sí."))
    conv = await _nueva(env, "t")

    turn_id, eventos = await _turno(env, conv.id, "Hola")

    assert [e.type for e in eventos] == ["turn.started", "turn.failed", "llm.unavailable"]
    fallo = eventos[1]
    assert fallo.turn_id == turn_id
    assert fallo.data["mensaje"] == "NVIDIA no responde."
    assert fallo.data["codigo"] == "UNAVAILABLE"
    assert fallo.data["descartar_parcial"] is True
    assert eventos[2].data["proveedor"] == "nvidia"
    assert eventos[2].data["alternativa"] == "lmstudio"
    assert eventos[2].data["motivo"] == "UNAVAILABLE"
    assert eventos[2].data["mensaje"]
    historial = (await env.service.historial(conv.id)).unwrap()
    assert [(m.rol, m.texto) for m in historial] == [("tutor", "Hola")]

    _, eventos2 = await _turno(env, conv.id, "¿Sigues ahí?")

    assert eventos2[-1].type == "turn.finished"
    historial = (await env.service.historial(conv.id)).unwrap()
    assert [(m.rol, m.texto) for m in historial] == [
        ("tutor", "Hola"),
        ("tutor", "¿Sigues ahí?"),
        ("asistente", "Ahora sí."),
    ]


@pytest.mark.asyncio
async def test_rate_limited_nvidia_emits_llm_unavailable() -> None:
    env = _env()
    env.fake.fail_with(_unavailable("RATE_LIMITED"))
    conv = await _nueva(env, "t")

    _, eventos = await _turno(env, conv.id, "Hola")

    assert [e.type for e in eventos][-1] == "llm.unavailable"


@pytest.mark.asyncio
async def test_lmstudio_failure_has_no_llm_unavailable() -> None:
    env = _env(proveedor="lmstudio")
    env.fake.fail_with(_unavailable())
    conv = await _nueva(env, "t")

    _, eventos = await _turno(env, conv.id, "Hola")

    assert [e.type for e in eventos] == ["turn.started", "turn.failed"]


@pytest.mark.asyncio
async def test_other_nvidia_error_has_no_llm_unavailable() -> None:
    env = _env()
    env.fake.fail_with(_unavailable("AUTH"))
    conv = await _nueva(env, "t")

    _, eventos = await _turno(env, conv.id, "Hola")

    assert [e.type for e in eventos] == ["turn.started", "turn.failed"]


@pytest.mark.asyncio
async def test_empty_final_answer_after_tool_limit_fails_turn() -> None:
    env = _env()
    env.fake.script_turns(
        *(
            ScriptedTurn(tool_calls=[_call("estado_alumna", f"k{i}")])
            for i in range(MAX_TOOL_CALLS_PER_TURN + 1)
        ),
    )
    conv = await _nueva(env, "t")

    _, eventos = await _turno(env, conv.id, "Analiza")

    assert eventos[-1].type == "turn.failed"
    assert eventos[-1].data["mensaje"] == RESPUESTA_VACIA
    assert eventos[-1].data["descartar_parcial"] is True
    historial = (await env.service.historial(conv.id)).unwrap()
    assert [m.rol for m in historial] == ["tutor"]


@pytest.mark.asyncio
async def test_empty_answer_is_not_sent_to_model_on_next_turn() -> None:
    env = _env()
    env.fake.script_turns(ScriptedTurn(text=""), ScriptedTurn(text="Ahora sí."))
    conv = await _nueva(env, "t")

    _, eventos = await _turno(env, conv.id, "Hola")
    _, eventos2 = await _turno(env, conv.id, "Otra vez")

    assert eventos[-1].data["codigo"] == "EMPTY_ANSWER"
    assert eventos2[-1].type == "turn.finished"
    enviados = env.fake.calls[-1].messages
    assert [(m.role, m.content) for m in enviados] == [("user", "Hola"), ("user", "Otra vez")]


@pytest.mark.asyncio
async def test_turn_after_interrupted_tool_call_succeeds() -> None:
    """Un turno cortado tras ``reason`` deja un ``tool_call`` sin resultado en el checkpoint."""
    env = _env()
    env.fake.script_turns(ScriptedTurn(text="Sigo aquí."))
    conv = await _nueva(env, "t")
    cortado = AIMessage(content="", tool_calls=[{"name": "estado_alumna", "args": {}, "id": "k1"}])
    config: Any = {"configurable": {"thread_id": conv.id}}
    await env.runtime.graph.aupdate_state(
        config, {"messages": [HumanMessage(content="Hola"), cortado]}, as_node="reason"
    )

    _, eventos = await _turno(env, conv.id, "¿Sigues?")

    assert eventos[-1].type == "turn.finished"
    enviados = env.fake.calls[-1].messages
    assert [(m.role, m.tool_call_id) for m in enviados] == [
        ("user", None),
        ("assistant", None),
        ("tool", "k1"),
        ("user", None),
    ]
    assert "INTERRUPTED" in enviados[2].content


@pytest.mark.asyncio
async def test_unexpected_exception_in_turn_publishes_turn_failed() -> None:
    env = _env()
    conv = await _nueva(env, "t")
    original = env.repo.list_propuestas

    async def _boom(*_: Any, **__: Any) -> Any:
        raise RuntimeError("boom")

    env.repo.list_propuestas = _boom  # type: ignore[method-assign]  # fallo inesperado del repo

    _, eventos = await _turno(env, conv.id, "Hola")

    assert [e.type for e in eventos] == ["turn.started", "turn.failed"]
    assert eventos[1].data["codigo"] == "INTERNAL_ERROR"
    assert eventos[1].data["descartar_parcial"] is True
    # El turno se libera: se puede volver a enviar.
    env.repo.list_propuestas = original  # type: ignore[method-assign]
    env.fake.script_turns(ScriptedTurn(text="Ok."))
    _, eventos2 = await _turno(env, conv.id, "Otra")
    assert eventos2[-1].type == "turn.finished"


# ── Título ─────────────────────────────────────────────────────────────────
def test_titulo_desde_mensaje_corta_en_frontera_de_palabra() -> None:
    corto = "¿Cómo va con las derivadas?"
    largo = (
        "Hoy hemos trabajado la regla de la cadena con funciones trigonométricas compuestas y"
        " logaritmos"
    )

    assert titulo_desde_mensaje(corto) == corto
    titulo = titulo_desde_mensaje(largo)
    assert len(titulo) <= 60 and largo.startswith(titulo)
    assert largo[len(titulo)] == " "
    assert titulo == "Hoy hemos trabajado la regla de la cadena con funciones"
    assert titulo_desde_mensaje("a" * 80) == "a" * 60
    assert titulo_desde_mensaje("  Hola\n\nqué   tal ") == "Hola qué tal"


@pytest.mark.asyncio
async def test_title_from_first_message() -> None:
    env = _env()
    env.fake.script_turns(ScriptedTurn(text="Vale."), ScriptedTurn(text="Bien."))
    conv = await _nueva(env)
    texto = "Hoy hemos trabajado la regla de la cadena con funciones trigonométricas compuestas"

    await _turno(env, conv.id, texto)
    await _turno(env, conv.id, "Segundo mensaje distinto")

    assert env.repo.conversaciones[conv.id].titulo == (
        "Hoy hemos trabajado la regla de la cadena con funciones"
    )


@pytest.mark.asyncio
async def test_existing_title_is_kept() -> None:
    env = _env()
    env.fake.script_turns(ScriptedTurn(text="Vale."))
    conv = await _nueva(env, "Mi título")

    await _turno(env, conv.id, "Otro texto")

    assert env.repo.conversaciones[conv.id].titulo == "Mi título"


# ── Historial ──────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_history_attaches_proposal_to_assistant_message() -> None:
    env = _env()
    env.fake.script_turns(
        ScriptedTurn(tool_calls=[_call("buscar_concepto", "k1", texto="cadena")]),
        ScriptedTurn(tool_calls=[_call("proponer_observacion", "k2", **_PROPONER)]),
        ScriptedTurn(text="Propuesta lista."),
        ScriptedTurn(text="De nada."),
    )
    conv = await _nueva(env, "t")

    await _turno(env, conv.id, "Le cuesta la cadena")
    await _turno(env, conv.id, "Gracias")

    historial = (await env.service.historial(conv.id)).unwrap()
    assert [(m.rol, m.texto) for m in historial] == [
        ("tutor", "Le cuesta la cadena"),
        ("asistente", "Propuesta lista."),
        ("tutor", "Gracias"),
        ("asistente", "De nada."),
    ]
    [propuesta] = env.repo.propuestas.values()
    assert [p.id for p in historial[1].propuestas] == [propuesta.id]
    assert historial[0].propuestas == [] and historial[3].propuestas == []
    assert historial[1].created_at == AHORA and historial[0].created_at == AHORA
    assert len({m.id for m in historial}) == 4


@pytest.mark.asyncio
async def test_historial_vacio_y_no_encontrado() -> None:
    env = _env()
    conv = await _nueva(env, "t")

    vacio = await env.service.historial(conv.id)
    no_existe = await env.service.historial("nope")

    assert vacio.unwrap() == []
    assert isinstance(no_existe, Failure) and no_existe.failure().code == "NOT_FOUND"


# ── Cierre ─────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_aclose_cancels_running_turns() -> None:
    fake = GatedFakeLLM()
    env = _env(fake)
    conv = await _nueva(env, "t")
    await env.service.enviar(conv.id, "Uno")
    await asyncio.wait_for(fake.started.wait(), 1)

    await env.service.aclose()

    # Sin turno en curso: esperar retorna enseguida y se puede volver a enviar.
    await asyncio.wait_for(env.service.esperar(conv.id), 1)
    fake.gate.set()
    fake.script_turns(ScriptedTurn(text="Hola."))
    assert isinstance(await env.service.enviar(conv.id, "Dos"), Success)
    await env.service.esperar(conv.id)
