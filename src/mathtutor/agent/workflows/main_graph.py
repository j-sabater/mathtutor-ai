"""Builder del grafo principal LangGraph (CorrectionWorkflow, Spec 02 §2.2 y §4.1).

Sin estado de módulo (AGENTS.md P4): el grafo compilado y su checkpointer viven en un
:class:`AgentRuntime` que abre el ``lifespan`` de la API (o el test) con
:func:`open_agent_runtime` y se inyecta con ``Depends``.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiosqlite
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, StateGraph
from langgraph.graph.state import CompiledStateGraph

from mathtutor.agent.nodes import (
    ClassifyErrorsNode,
    CorrectNode,
    GenerateRecommendationNode,
    IngestNode,
    ReviewOCRNode,
    UpdateGraphNode,
)
from mathtutor.agent.state import AgentState
from mathtutor.agent.tools.error_classifier import ErrorClassifierEngine, create_error_classifier
from mathtutor.agent.tools.protocols import SymPyToolProtocol
from mathtutor.agent.tools.sympy_tool import Latex2SymPyTool
from mathtutor.graph.repositories_impl import Neo4jRepositories
from mathtutor.ingestion.pipeline import OCRPipeline
from mathtutor.llm.protocol import LLMProtocol

CompiledAgentGraph = CompiledStateGraph[AgentState, Any, Any, Any]

#: Único punto de pausa human-in-the-loop del flujo principal.
INTERRUPT_BEFORE = ["review_ocr"]

_LINEAR_FLOW: list[tuple[str, str]] = [
    ("ingest", "review_ocr"),
    ("review_ocr", "correct"),
    ("correct", "classify_errors"),
    ("classify_errors", "update_graph"),
    ("update_graph", "generate_recommendation"),
]


def _continue_unless_error(next_node: str) -> Callable[[AgentState], str]:
    """Arista condicional: si el nodo dejó ``error`` en el estado, el flujo termina.

    Evita, p. ej., persistir en el grafo una corrección cuyo ``CorrectNode`` falló.
    """

    def _route(state: AgentState) -> str:
        return END if state.error else next_node

    return _route


def build_main_graph(
    *,
    repos: Neo4jRepositories,
    ocr_pipeline: OCRPipeline,
    sympy_tool: SymPyToolProtocol,
    error_classifier: ErrorClassifierEngine | None = None,
    llm: LLMProtocol | None = None,
) -> StateGraph[AgentState]:
    """Construye el workflow principal de corrección.

    Ingest → ReviewOCR (interrupt) → Correct → ClassifyErrors → UpdateGraph →
    GenerateRecommendation. Tras cada nodo, un ``error`` en el estado lleva a ``END``.

    ``llm`` es opcional: sin proveedor configurado, ``GenerateRecommendationNode``
    recomienda ejercicios existentes del grafo en lugar de generarlos.
    """
    workflow = StateGraph(AgentState)

    workflow.add_node("ingest", IngestNode(ocr_pipeline=ocr_pipeline, exercise_repo=repos))
    workflow.add_node("review_ocr", ReviewOCRNode())
    workflow.add_node("correct", CorrectNode(sympy_tool=sympy_tool, exercise_repo=repos))
    workflow.add_node(
        "classify_errors",
        ClassifyErrorsNode(
            error_classifier=error_classifier or create_error_classifier(),
            exercise_repo=repos,
        ),
    )
    workflow.add_node("update_graph", UpdateGraphNode(graph_repo=repos, error_repo=repos))
    workflow.add_node(
        "generate_recommendation",
        GenerateRecommendationNode(llm=llm, sympy_tool=sympy_tool, graph_repo=repos),
    )

    workflow.set_entry_point("ingest")
    for source, target in _LINEAR_FLOW:
        workflow.add_conditional_edges(source, _continue_unless_error(target), [target, END])
    workflow.add_edge("generate_recommendation", END)

    return workflow


#: Tipos propios que el checkpointer puede reconstruir desde msgpack. Sin esta
#: allowlist, LangGraph no rehidrata los modelos Pydantic del estado al reanudar.
_CHECKPOINT_TYPES: list[tuple[str, str]] = [
    ("mathtutor.agent.state", "AgentState"),
    ("mathtutor.agent.state", "OCRResult"),
    ("mathtutor.agent.state", "StreamChunk"),
    ("mathtutor.domain.value_objects", "ErrorClassification"),
    ("mathtutor.domain.value_objects", "GraphUpdateResult"),
    ("mathtutor.domain.value_objects", "LatexString"),
    ("mathtutor.domain.value_objects", "PasoMatematico"),
    ("mathtutor.domain.value_objects", "StepValidation"),
]


def make_checkpoint_serde() -> JsonPlusSerializer:
    """Serializador del checkpointer con allowlist explícita de tipos del estado."""
    return JsonPlusSerializer(allowed_msgpack_modules=()).with_msgpack_allowlist(_CHECKPOINT_TYPES)


def compile_main_graph(
    workflow: StateGraph[AgentState], checkpointer: BaseCheckpointSaver[Any]
) -> CompiledAgentGraph:
    """Compila con checkpointer e ``interrupt_before=["review_ocr"]``."""
    return workflow.compile(checkpointer=checkpointer, interrupt_before=INTERRUPT_BEFORE)


@dataclass(frozen=True)
class AgentRuntime:
    """Dependencias de larga vida del agente: grafo compilado + repositorios."""

    graph: CompiledAgentGraph
    repos: Neo4jRepositories


def _sqlite_path(conn_string: str) -> str:
    """Acepta ``sqlite:///ruta`` o una ruta directa."""
    match = re.match(r"sqlite:///(.+)", conn_string)
    return match.group(1) if match else conn_string


@asynccontextmanager
async def open_agent_runtime(
    *,
    repos: Neo4jRepositories,
    ocr_pipeline: OCRPipeline,
    checkpoint_path: str,
    sympy_timeout_seconds: float,
    llm: LLMProtocol | None = None,
) -> AsyncIterator[AgentRuntime]:
    """Abre el checkpointer SQLite y compila el grafo; lo cierra al salir."""
    db_path = _sqlite_path(checkpoint_path)
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(db_path) as conn:
        checkpointer = AsyncSqliteSaver(conn, serde=make_checkpoint_serde())
        workflow = build_main_graph(
            repos=repos,
            ocr_pipeline=ocr_pipeline,
            sympy_tool=Latex2SymPyTool(timeout_seconds=sympy_timeout_seconds),
            llm=llm,
        )
        yield AgentRuntime(graph=compile_main_graph(workflow, checkpointer), repos=repos)
