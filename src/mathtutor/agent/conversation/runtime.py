"""Runtime del ``ConversationGraph``: grafo compilado + checkpointer SQLite (spec 02 A1).

Sin estado de módulo (P4): el ``lifespan`` de la API (o el test) abre el runtime con
:func:`open_conversation_runtime` y lo inyecta. Una conversación = un hilo: el ``thread_id``
del checkpointer es ``Conversacion.id``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiosqlite
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import StateGraph
from langgraph.graph.state import CompiledStateGraph

from mathtutor.agent.conversation.briefing import BriefingBuilder
from mathtutor.agent.conversation.graph import ConversationState, build_conversation_graph
from mathtutor.agent.conversation.tools import ToolDefinition
from mathtutor.agent.prompts.templates_v2 import PromptTemplatesV2
from mathtutor.core.clock import Clock
from mathtutor.graph.repositories import MemoryRepository
from mathtutor.llm.agent_factory import AgentLLMFactory

CompiledConversationGraph = CompiledStateGraph[ConversationState, Any, Any, Any]


@dataclass(frozen=True)
class ConversationRuntime:
    """Grafo conversacional compilado y su checkpointer (vida = la del contexto)."""

    graph: CompiledConversationGraph
    checkpointer: BaseCheckpointSaver[Any]


def open_conversation_runtime(
    *,
    checkpoint_path: Path,
    llm_factory: AgentLLMFactory,
    tools: list[ToolDefinition],
    briefing: BriefingBuilder,
    memory: MemoryRepository,
    templates: PromptTemplatesV2,
    clock: Clock,
    temperature: float,
) -> AbstractAsyncContextManager[ConversationRuntime]:
    """Abre ``AsyncSqliteSaver`` sobre su propio fichero (crea carpetas) y compila el grafo."""
    return _open(
        checkpoint_path,
        build_conversation_graph(
            llm_factory=llm_factory,
            tools=tools,
            briefing=briefing,
            memory=memory,
            templates=templates,
            clock=clock,
            temperature=temperature,
        ),
    )


@asynccontextmanager
async def _open(
    path: Path, workflow: StateGraph[ConversationState]
) -> AsyncIterator[ConversationRuntime]:
    path.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(str(path)) as conn:
        checkpointer = AsyncSqliteSaver(conn)
        yield ConversationRuntime(
            graph=workflow.compile(checkpointer=checkpointer), checkpointer=checkpointer
        )
