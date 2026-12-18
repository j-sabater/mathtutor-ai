"""``FakeAgentLLM``: doble de ``AgentLLM`` guionizado (spec 04 §A2.2).

Sustituye al protocolo (por encima de los reintentos del adaptador) y emite
``ConversationStreamEvent`` igual que el adaptador real: ``text_delta`` de 5 caracteres,
luego ``tool_call`` y ``message_end``.
"""

from __future__ import annotations

import json
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from returns.result import Failure, Result, Success

from mathtutor.llm.protocol import (
    ConversationStreamEvent,
    LLMContentBlock,
    LLMError,
    LLMMessage,
    LLMUsage,
    ModelCapabilities,
    ToolCall,
    ToolSpec,
)

_CHUNK = 5
_PROVIDER = "fake"


class ScriptedTurn(BaseModel):
    """Una respuesta de ``stream_turn``."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)


@dataclass(frozen=True)
class RecordedCall:
    """Llamada recibida por el fake, para aserciones."""

    kind: Literal["stream_turn", "generate_structured"]
    system: str
    temperature: float
    max_tokens: int | None
    messages: tuple[LLMMessage, ...] = ()
    tools: tuple[ToolSpec, ...] = ()
    content: tuple[LLMContentBlock, ...] = ()
    schema: type[BaseModel] | None = None


# Entrada de guion estructurada: modelo ya construido, error, o dict crudo (de un fichero JSON,
# se valida contra el esquema pedido en el momento de la llamada).
_StructuredItem = BaseModel | LLMError | dict[str, Any]


def _exhausted(what: str) -> LLMError:
    return LLMError(
        code="INVALID_REQUEST",
        message=f"FakeAgentLLM: guion agotado ({what}).",
        provider=_PROVIDER,
        recoverable=False,
    )


class FakeAgentLLM:
    """Implementa ``AgentLLM`` con respuestas guionizadas."""

    def __init__(self, capabilities: ModelCapabilities | None = None) -> None:
        self._capabilities = capabilities or ModelCapabilities(
            tools=True, json_schema=True, vision=True, context_tokens=32000
        )
        self._turns: deque[ScriptedTurn] = deque()
        self._structured: deque[_StructuredItem] = deque()
        self._failures: deque[LLMError] = deque()
        self.calls: list[RecordedCall] = []

    @property
    def capabilities(self) -> ModelCapabilities:
        return self._capabilities

    # ── guion ──────────────────────────────────────────────────────────────
    def script_turns(self, *turns: ScriptedTurn) -> None:
        self._turns.extend(turns)

    def script_structured(self, *outputs: BaseModel | LLMError) -> None:
        self._structured.extend(outputs)

    def fail_with(self, error: LLMError, times: int = 1) -> None:
        """Las próximas ``times`` llamadas (de cualquier tipo) fallan con ``error``."""
        self._failures.extend([error] * times)

    @classmethod
    def from_script(cls, path: Path | str) -> FakeAgentLLM:
        """Carga ``{"turns": [...], "structured": [...]}`` (error: ``{"error": {...}}``)."""
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        fake = cls()
        fake.script_turns(*(ScriptedTurn.model_validate(t) for t in data.get("turns", [])))
        for item in data.get("structured", []):
            if isinstance(item, dict) and set(item) == {"error"}:
                fake._structured.append(LLMError.model_validate(item["error"]))
            else:
                fake._structured.append(item)
        return fake

    # ── AgentLLM ───────────────────────────────────────────────────────────
    async def stream_turn(
        self,
        *,
        system: str,
        messages: list[LLMMessage],
        tools: list[ToolSpec],
        temperature: float,
        max_tokens: int | None = None,
    ) -> AsyncIterator[ConversationStreamEvent]:
        self.calls.append(
            RecordedCall(
                kind="stream_turn",
                system=system,
                temperature=temperature,
                max_tokens=max_tokens,
                messages=tuple(messages),
                tools=tuple(tools),
            )
        )
        if self._failures:
            yield ConversationStreamEvent(type="error", error=self._failures.popleft())
            return
        if not self._turns:
            yield ConversationStreamEvent(type="error", error=_exhausted("turnos"))
            return
        turn = self._turns.popleft()
        for start in range(0, len(turn.text), _CHUNK):
            yield ConversationStreamEvent(type="text_delta", text=turn.text[start : start + _CHUNK])
        for call in turn.tool_calls:
            yield ConversationStreamEvent(type="tool_call", tool_call=call)
        yield ConversationStreamEvent(type="message_end", usage=LLMUsage())

    async def generate_structured(
        self,
        *,
        system: str,
        content: list[LLMContentBlock],
        schema: type[BaseModel],
        temperature: float,
        max_tokens: int | None = None,
    ) -> Result[BaseModel, LLMError]:
        self.calls.append(
            RecordedCall(
                kind="generate_structured",
                system=system,
                temperature=temperature,
                max_tokens=max_tokens,
                content=tuple(content),
                schema=schema,
            )
        )
        if self._failures:
            return Failure(self._failures.popleft())
        if not self._structured:
            return Failure(_exhausted("salidas estructuradas"))
        item = self._structured.popleft()
        if isinstance(item, LLMError):
            return Failure(item)
        try:
            if isinstance(item, dict):
                return Success(schema.model_validate(item))
            if isinstance(item, schema):
                return Success(item)
            return Success(schema.model_validate(item.model_dump()))
        except ValidationError as exc:
            return Failure(
                LLMError(
                    code="INVALID_OUTPUT",
                    message=f"FakeAgentLLM: la salida guionizada no cumple el esquema: {exc}",
                    provider=_PROVIDER,
                    recoverable=False,
                )
            )
