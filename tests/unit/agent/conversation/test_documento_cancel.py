"""Cancelar el turno cancela la generación de documentos y no deja archivos (Fase 4 Task 9)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel
from returns.result import Result, Success
from tests.fakes.compiler import FakeLatexCompiler
from tests.fakes.llm import FakeAgentLLM, ScriptedTurn
from tests.fakes.memory import InMemoryMemoryRepository

from mathtutor.agent.conversation.briefing import BriefingBuilder
from mathtutor.agent.conversation.events import EventBus, WsEvent
from mathtutor.agent.conversation.graph import build_conversation_graph
from mathtutor.agent.conversation.runtime import ConversationRuntime
from mathtutor.agent.conversation.service import ConversationService
from mathtutor.agent.conversation.tools import build_tools
from mathtutor.agent.prompts.templates_v2 import PromptTemplatesV2
from mathtutor.agent.services.proposals import ProposalService
from mathtutor.agent.tools.sympy_tool import Latex2SymPyTool
from mathtutor.core.clock import FixedClock
from mathtutor.core.config import Settings
from mathtutor.documents.generation import DocumentGeneration
from mathtutor.documents.store import FileDocumentStore
from mathtutor.llm.agent_factory import AgentLLMFactory
from mathtutor.llm.protocol import LLMContentBlock, LLMError, ToolCall

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

AHORA = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
OVERRIDE = "fake:test"
ARGS: dict[str, Any] = {
    "tipo": "serie_ejercicios",
    "encargo": "5 ejercicios de regla de la cadena",
    "conceptos": ["DER-02"],
    "patrones": [],
    "n_ejercicios": None,
}


class _LLMLento(FakeAgentLLM):
    """La generación estructurada (el plan del documento) no termina nunca."""

    def __init__(self) -> None:
        super().__init__()
        self.empezo = asyncio.Event()
        self.cancelado = False

    async def generate_structured(
        self,
        *,
        system: str,
        content: list[LLMContentBlock],
        schema: type[BaseModel],
        temperature: float,
        max_tokens: int | None = None,
    ) -> Result[BaseModel, LLMError]:
        self.empezo.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelado = True
            raise
        raise AssertionError("inalcanzable")


async def test_cancelling_turn_cancels_generation_and_leaves_no_files(tmp_path: Path) -> None:
    llm = _LLMLento()
    repo = InMemoryMemoryRepository()
    repo.add_concepto("DER-02", "Regla de la cadena")
    clock = FixedClock(AHORA)
    settings = Settings(_env_file=None).model_copy(
        update={"app_env": "test", "llm_override": OVERRIDE}
    )
    factory = AgentLLMFactory(settings, _fake={OVERRIDE: llm})
    templates = PromptTemplatesV2()
    docs, tex = tmp_path / "docs", tmp_path / "tex"
    docs.mkdir()
    sympy = Latex2SymPyTool(timeout_seconds=5.0)
    try:
        generation = DocumentGeneration(
            factory,
            sympy,
            FakeLatexCompiler(),
            FileDocumentStore(docs, tex),
            repo,
            clock,
            templates,
        )
        saver = InMemorySaver()
        graph = build_conversation_graph(
            llm_factory=factory,
            tools=build_tools(repo, ProposalService(repo, clock), documents=generation),
            briefing=BriefingBuilder(repo, templates, "grafo"),
            memory=repo,
            templates=templates,
            clock=clock,
            temperature=0.3,
        ).compile(checkpointer=saver)
        bus = EventBus()
        service = ConversationService(
            ConversationRuntime(graph=graph, checkpointer=saver),
            repo,
            bus,
            clock,
            proveedor="lmstudio",
        )
        llm.script_turns(
            ScriptedTurn(tool_calls=[ToolCall(id="t1", name="generar_documento", input=ARGS)])
        )
        conv = (await service.crear("t")).unwrap()
        eventos: list[WsEvent] = []
        async with bus.subscribe(conv.id) as it:
            assert isinstance(await service.enviar(conv.id, "hazme una serie"), Success)
            await asyncio.wait_for(llm.empezo.wait(), 30)
            await service.aclose()  # camino normal de cancelación de turnos
            while True:
                try:
                    eventos.append(await asyncio.wait_for(anext(it), 0.05))
                except TimeoutError:
                    break
    finally:
        sympy.runner.close()

    assert llm.cancelado, "la cancelación no llegó a la generación"
    assert service._turnos == {}  # noqa: SLF001 - el turno terminó y se liberó
    tipos = [e.type for e in eventos]
    assert "tool.started" in tipos
    assert "document.created" not in tipos and "turn.finished" not in tipos
    assert not [p for p in docs.rglob("*") if p.is_file()]
    assert not tex.exists() or not [p for p in tex.rglob("*") if p.is_file()]
