"""Protocolos base para capa agnóstica LLM."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field
from returns.result import Result


class LLMRequest(BaseModel):
    """Request unificado para generación de texto."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    prompt: str
    system_prompt: str | None = None
    temperature: float = 0.0
    max_tokens: int | None = None
    stop_sequences: list[str] = Field(default_factory=list)


class LLMResponse(BaseModel):
    """Response unificado de generación."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    text: str
    usage: dict[str, Any] = Field(default_factory=dict)  # input_tokens, output_tokens, total_tokens
    model: str
    provider: str


class LLMError(BaseModel):
    """Error de proveedor LLM."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    code: str
    message: str
    provider: str
    recoverable: bool


class LLMProtocol(Protocol):
    """Capa base: solo generación de texto (sin tool-calling)."""

    @property
    def provider_name(self) -> str: ...

    @property
    def model_name(self) -> str: ...

    async def generate(self, request: LLMRequest) -> Result[LLMResponse, LLMError]: ...

    # Sin ``async``: las implementaciones son generadores asíncronos (``async def`` +
    # ``yield``), cuyo tipo es ``AsyncIterator[str]`` directamente, no una corrutina.
    def stream(self, request: LLMRequest) -> AsyncIterator[str]: ...


class ToolCallingLLM(LLMProtocol, Protocol):
    """Extensión para proveedores con tool-calling (Claude, GPT-4o, etc.)."""

    class Tool(BaseModel):
        model_config = ConfigDict(extra="forbid", frozen=True)
        name: str
        description: str
        parameters: dict[str, Any]  # JSON Schema

    async def chat_with_tools(
        self,
        messages: list[dict[str, Any]],  # [{"role": "user", "content": "..."}]
        tools: list[Tool],
        tool_choice: Literal["auto", "required", "none"] = "auto",
        response_format: dict[str, Any] | None = None,
    ) -> Result[LLMResponse, LLMError]: ...


# ── v2: protocolo conversacional (spec 03 §A1.5) ───────────────────────────────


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
