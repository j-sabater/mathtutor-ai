"""``mathtutor chat``: el bucle muestra el aviso ``llm.unavailable`` tras ``turn.failed``."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from tests.fakes.memory import InMemoryMemoryRepository

from mathtutor.agent.conversation.briefing import BriefingBuilder
from mathtutor.agent.conversation.events import EventBus
from mathtutor.agent.conversation.graph import build_conversation_graph
from mathtutor.agent.conversation.runtime import ConversationRuntime
from mathtutor.agent.conversation.service import NVIDIA_NO_DISPONIBLE, ConversationService
from mathtutor.agent.conversation.tools import build_tools
from mathtutor.agent.prompts.templates_v2 import PromptTemplatesV2
from mathtutor.agent.services.proposals import ProposalService
from mathtutor.agent.wiring import V2Services
from mathtutor.cli.chat import run_chat
from mathtutor.core.clock import FixedClock
from mathtutor.core.config import Settings
from mathtutor.llm.agent_factory import AgentLLMFactory
from mathtutor.llm.fake import FakeAgentLLM
from mathtutor.llm.protocol import LLMError

pytestmark = pytest.mark.unit

AHORA = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
OVERRIDE = "fake:test"


def _services(fake: FakeAgentLLM, proveedor: str) -> V2Services:
    repo = InMemoryMemoryRepository()
    repo.add_concepto("DER-01", "Derivada en un punto", 0.5)
    clock = FixedClock(AHORA)
    settings = Settings(_env_file=None).model_copy(
        update={"app_env": "test", "llm_override": OVERRIDE}
    )
    templates = PromptTemplatesV2()
    saver = InMemorySaver()
    proposals = ProposalService(repo, clock)
    factory = AgentLLMFactory(settings, _fake={OVERRIDE: fake})
    graph = build_conversation_graph(
        llm_factory=factory,
        tools=build_tools(repo, proposals),
        briefing=BriefingBuilder(repo, templates, "grafo"),
        memory=repo,
        templates=templates,
        clock=clock,
        temperature=0.3,
    ).compile(checkpointer=saver)
    bus = EventBus()
    service = ConversationService(
        ConversationRuntime(graph=graph, checkpointer=saver), repo, bus, clock, proveedor=proveedor
    )
    # El chat solo usa memory/proposals/bus/clock/conversations: sin driver real.
    return V2Services(
        driver=cast(Any, None),
        clock=clock,
        memory=cast(Any, repo),
        proposals=proposals,
        bus=bus,
        conversations=service,
        settings=settings,
        llm_factory=factory,
        documents=cast(Any, None),
        generation=cast(Any, None),
    )


def _lector(*lineas: str) -> Any:
    pendientes = list(lineas)

    async def leer() -> str | None:
        return pendientes.pop(0) if pendientes else None

    return leer


def _caido() -> LLMError:
    return LLMError(
        code="UNAVAILABLE", message="NVIDIA no responde.", provider="f", recoverable=True
    )


@pytest.mark.asyncio
async def test_chat_prints_llm_unavailable_hint_after_turn_failed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = FakeAgentLLM()
    fake.fail_with(_caido())
    services = _services(fake, "nvidia")

    assert await run_chat(services, None, _lector("Hola", "/salir")) == 0

    salida = capsys.readouterr().out
    assert "[UNAVAILABLE]" in salida
    assert NVIDIA_NO_DISPONIBLE in salida
    assert salida.index("[UNAVAILABLE]") < salida.index(NVIDIA_NO_DISPONIBLE)


@pytest.mark.asyncio
async def test_chat_failure_without_alternative_has_no_hint(
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = FakeAgentLLM()
    fake.fail_with(_caido())
    services = _services(fake, "lmstudio")

    assert await run_chat(services, None, _lector("Hola", "/salir")) == 0

    salida = capsys.readouterr().out
    assert "[UNAVAILABLE]" in salida
    assert NVIDIA_NO_DISPONIBLE not in salida
