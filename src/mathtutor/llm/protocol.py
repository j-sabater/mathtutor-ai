"""Protocolo agnóstico de proveedor LLM (spec 03 §A1.5)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field
from returns.result import Result


class LLMError(BaseModel):
    """Error de proveedor LLM."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    code: str
    message: str
    provider: str
    recoverable: bool


class LLMContentBlock(BaseModel):
    """Bloque de contenido de entrada: texto o imagen en base64."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    type: Literal["text", "image"]
    text: str | None = None
    media_type: str | None = None
    data_base64: str | None = None


class ToolSpec(BaseModel):
    """Descripción de una herramienta expuesta al modelo."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str
    description: str
    input_schema: dict[str, Any]


class ModelCapabilities(BaseModel):
    """Resultado del chequeo de capacidades de un modelo (A1.2)."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    tools: bool
    json_schema: bool
    vision: bool
    context_tokens: int


class ToolCall(BaseModel):
    """Llamada a herramienta; ``input`` es el JSON parseado sin validar.

    Si los argumentos no son JSON válido, ``input == {"__invalid_json__": "<raw>"}``.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    name: str
    input: dict[str, Any]


class LLMUsage(BaseModel):
    """Tokens consumidos (``None`` si el proveedor no los informa)."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    input_tokens: int | None = None
    output_tokens: int | None = None


class LLMMessage(BaseModel):
    """Mensaje de la conversación enviado al modelo."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_call_id: str | None = None


class ConversationStreamEvent(BaseModel):
    """Evento emitido por ``stream_turn``."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    type: Literal["text_delta", "tool_call", "message_end", "error"]
    text: str | None = None
    tool_call: ToolCall | None = None
    usage: LLMUsage | None = None
    error: LLMError | None = None


class AgentLLM(Protocol):
    """Conector LLM del agente (NVIDIA / LM Studio)."""

    @property
    def capabilities(self) -> ModelCapabilities: ...

    def stream_turn(
        self,
        *,
        system: str,
        messages: list[LLMMessage],
        tools: list[ToolSpec],
        temperature: float,
        max_tokens: int | None = None,
    ) -> AsyncIterator[ConversationStreamEvent]: ...

    async def generate_structured(
        self,
        *,
        system: str,
        content: list[LLMContentBlock],
        schema: type[BaseModel],
        temperature: float,
        max_tokens: int | None = None,
    ) -> Result[BaseModel, LLMError]: ...
