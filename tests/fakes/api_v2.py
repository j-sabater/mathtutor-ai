"""App FastAPI v2 con dobles (repositorio en memoria, LLM guionizado, ``InMemorySaver``)."""

from __future__ import annotations

import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from anyio.from_thread import BlockingPortal
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from mathtutor.agent.conversation.briefing import BriefingBuilder
from mathtutor.agent.conversation.events import EventBus
from mathtutor.agent.conversation.graph import build_conversation_graph
from mathtutor.agent.conversation.runtime import ConversationRuntime
from mathtutor.agent.conversation.service import ConversationService
from mathtutor.agent.conversation.tools import DocumentGenerator, build_tools
from mathtutor.agent.prompts.templates_v2 import PromptTemplatesV2
from mathtutor.agent.services.proposals import ProposalService
from mathtutor.api.main import create_app
from mathtutor.core.clock import FixedClock
from mathtutor.core.config import Settings
from mathtutor.core.user_config import SECRETS_FILE, FileSecretStore
from mathtutor.documents.store import DocumentStoreSaga, FileDocumentStore
from mathtutor.llm.agent_factory import AgentLLMFactory
from tests.fakes.llm import FakeAgentLLM
from tests.fakes.memory import InMemoryMemoryRepository

AHORA = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
OVERRIDE = "fake:test"


def portal(client: TestClient) -> BlockingPortal:
    """Portal del ``TestClient`` (solo existe dentro de ``with client``)."""
    assert client.portal is not None, "usa el TestClient dentro de 'with client:'"
    return client.portal


@dataclass
class V2Env:
    """Servicios reales sobre dobles; ``app.state`` ya está poblado."""

    app: FastAPI
    repo: InMemoryMemoryRepository
    llm: FakeAgentLLM
    bus: EventBus
    clock: FixedClock
    proposals: ProposalService
    service: ConversationService
    settings: Settings
    store: DocumentStoreSaga


@asynccontextmanager
async def _sin_lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield


def build_v2_env(
    *,
    llm: FakeAgentLLM | None = None,
    documents: DocumentGenerator | None = None,
    store: DocumentStoreSaga | None = None,
) -> V2Env:
    """Construye la app con el lifespan sustituido (sin Neo4j) y ``app.state`` poblado.

    ``store``: almacén de documentos compartido por la API y Ajustes; por defecto uno real sin
    carpeta elegida (``.tex`` en la carpeta temporal de datos).
    """
    repo = InMemoryMemoryRepository()
    repo.add_concepto("DER-01", "Derivada en un punto", 0.5)
    repo.add_concepto("DER-02", "Regla de la cadena")
    clock = FixedClock(AHORA)
    llm = llm or FakeAgentLLM()
    settings = Settings(_env_file=None).model_copy(
        update={
            "app_env": "test",
            "llm_override": OVERRIDE,
            # Nunca la carpeta real del usuario: config.json y secrets.json van a un temporal.
            "app_data_dir": Path(tempfile.mkdtemp(prefix="mathtutor-test-")),
        }
    )
    templates = PromptTemplatesV2()
    proposals = ProposalService(repo, clock)
    saver = InMemorySaver()
    factory = AgentLLMFactory(settings, _fake={OVERRIDE: llm})
    graph = build_conversation_graph(
        llm_factory=factory,
        tools=build_tools(repo, proposals, documents=documents),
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
        proveedor="nvidia",
        documents=documents,
    )
    store = store or FileDocumentStore(None, settings.app_data_dir / "tex")
    app = create_app(extra_hosts="testserver")  # Host del TestClient (R33)
    app.router.lifespan_context = _sin_lifespan
    app.state.clock = clock
    app.state.memory_repository = repo
    app.state.proposal_service = proposals
    app.state.event_bus = bus
    app.state.conversation_service = service
    app.state.settings = settings
    app.state.llm_factory = factory
    app.state.secret_store = FileSecretStore(settings.app_data_dir / SECRETS_FILE)
    app.state.document_store = store
    return V2Env(app, repo, llm, bus, clock, proposals, service, settings, store)
