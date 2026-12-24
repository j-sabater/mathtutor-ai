"""Adaptador único para APIs compatibles con OpenAI (NVIDIA y LM Studio), spec 03 §A1."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from types import MappingProxyType
from typing import Any, Final, Literal, cast

import httpx
import structlog
from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    RateLimitError,
)
from pydantic import BaseModel, ValidationError
from returns.result import Failure, Result, Success

from mathtutor.llm.json_repair import validar_json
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
from mathtutor.llm.rate_limit import TokenBucket

_log = structlog.get_logger(__name__)

_MAX_RATE_RETRIES = 3
_MAX_VALIDATION_RETRIES = 2
#: Espera máxima de una salida estructurada (13 ejercicios tardan ~100 s en NVIDIA).
STRUCTURED_TIMEOUT_SECONDS: Final = 300.0
#: Apaga el razonamiento en las plantillas de chat que lo admiten (R37).
_SIN_RAZONAR: Final = {"chat_template_kwargs": {"enable_thinking": False}}
_PROVIDER_LABEL = MappingProxyType({"nvidia": "NVIDIA", "lmstudio": "LM Studio"})


class _CallFailed(Exception):
    """Transporta un ``LLMError`` desde el helper de reintentos hasta la frontera pública."""

    def __init__(self, error: LLMError) -> None:
        super().__init__(error.message)
        self.error = error


def _al_conectar(exc: APITimeoutError) -> bool:
    """El tiempo se agotó al abrir la conexión, no esperando la respuesta."""
    return type(exc.__cause__).__name__ in ("ConnectTimeout", "PoolTimeout")


class OpenAICompatibleLLM:
    """Implementa ``AgentLLM`` sobre ``/v1/chat/completions`` (A1.3)."""

    def __init__(
        self,
        *,
        provider: Literal["nvidia", "lmstudio"],
        base_url: str,
        api_key: str,
        model: str,
        rpm: int | None,
        capabilities: ModelCapabilities,
        http_client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._provider = provider
        self._label = _PROVIDER_LABEL[provider]
        self._model = model
        self._has_key = bool(api_key) or provider == "lmstudio"
        self._capabilities = capabilities
        self._sin_razonar = provider == "nvidia"
        self._sleep = sleep
        self._bucket = TokenBucket(rpm, monotonic, sleep)
        self._client = AsyncOpenAI(
            base_url=base_url,
            api_key=api_key or "lm-studio",
            max_retries=0,
            # openai tipa su propio cliente HTTP (httpx2); httpx.AsyncClient es compatible en
            # ejecución y permite a los tests interceptar con respx.
            http_client=cast(Any, http_client),
        )

    @property
    def capabilities(self) -> ModelCapabilities:
        return self._capabilities

    def set_capabilities(self, capabilities: ModelCapabilities) -> None:
        """Sustituye las capacidades tras una sonda (A1.2)."""
        self._capabilities = capabilities

    async def probe_request(self, **kwargs: Any) -> Result[Any, LLMError]:
        """Petición no streaming para las sondas; comparte limitador y reintentos."""
        try:
            return Success(await self._call(**kwargs))
        except _CallFailed as failed:
            return Failure(failed.error)

    # ── errores ────────────────────────────────────────────────────────────
    def _err(self, code: str, message: str, recoverable: bool) -> LLMError:
        return LLMError(
            code=code, message=message, provider=self._provider, recoverable=recoverable
        )

    def _unavailable(self) -> LLMError:
        return self._err(
            "UNAVAILABLE",
            f"No se pudo conectar con {self._label}. Comprueba la conexión o cambia de proveedor.",
            True,
        )

    # ── llamada con reintentos ─────────────────────────────────────────────
    async def _call(self, **kwargs: Any) -> Any:
        """Ejecuta ``chat.completions.create`` con limitador, backoff y 429/red reintentados."""
        if not self._has_key:
            raise _CallFailed(
                self._err("NOT_CONFIGURED", f"Falta la clave de API de {self._label}.", False)
            )
        for attempt in range(_MAX_RATE_RETRIES + 1):
            await self._bucket.acquire()
            try:
                return await self._client.chat.completions.create(model=self._model, **kwargs)
            except RateLimitError as exc:
                if attempt == _MAX_RATE_RETRIES:
                    raise _CallFailed(
                        self._err(
                            "RATE_LIMITED",
                            f"{self._label} limitó las peticiones; inténtalo en un momento.",
                            True,
                        )
                    ) from None
                await self._sleep(self._retry_delay(exc, attempt))
            except APIConnectionError as exc:
                if isinstance(exc, APITimeoutError) and not _al_conectar(exc):
                    # Reintentar una respuesta lenta solo multiplica la espera.
                    raise _CallFailed(
                        self._err(
                            "UNAVAILABLE",
                            f"{self._label} tardó demasiado en responder; inténtalo de nuevo.",
                            True,
                        )
                    ) from None
                if attempt == _MAX_RATE_RETRIES:
                    raise _CallFailed(self._unavailable()) from None
                await self._sleep(float(2**attempt))
            except APIStatusError as exc:
                if exc.status_code in (401, 403):
                    raise _CallFailed(
                        self._err(
                            "NOT_CONFIGURED",
                            f"{self._label} rechazó las credenciales; revisa la clave de API.",
                            False,
                        )
                    ) from None
                if exc.status_code in (400, 404, 422):
                    raise _CallFailed(
                        self._err(
                            "INVALID_REQUEST",
                            f"{self._label} rechazó la petición: puede que el modelo no admita "
                            "herramientas o que su identificador sea incorrecto.",
                            False,
                        )
                    ) from None
                if attempt == _MAX_RATE_RETRIES or exc.status_code < 500:
                    raise _CallFailed(self._unavailable()) from None
                await self._sleep(float(2**attempt))
            except APIError:
                raise _CallFailed(self._unavailable()) from None
        raise _CallFailed(self._unavailable())  # pragma: no cover

    @staticmethod
    def _retry_delay(exc: RateLimitError, attempt: int) -> float:
        header = exc.response.headers.get("retry-after")
        if header:
            try:
                return float(header)
            except ValueError:
                pass
        return float(2**attempt)

    # ── conversión de mensajes ─────────────────────────────────────────────
    @staticmethod
    def _wire_message(msg: LLMMessage) -> dict[str, Any]:
        out: dict[str, Any] = {"role": msg.role, "content": msg.content}
        if msg.tool_calls:
            out["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.name,
                        "arguments": str(tc.input["__invalid_json__"])
                        if "__invalid_json__" in tc.input
                        else json.dumps(tc.input),
                    },
                }
                for tc in msg.tool_calls
            ]
        if msg.tool_call_id is not None:
            out["tool_call_id"] = msg.tool_call_id
        return out

    @staticmethod
    def _wire_tools(tools: list[ToolSpec]) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.input_schema,
                },
            }
            for t in tools
        ]

    # ── conversación en streaming ──────────────────────────────────────────
    async def stream_turn(
        self,
        *,
        system: str,
        messages: list[LLMMessage],
        tools: list[ToolSpec],
        temperature: float,
        max_tokens: int | None = None,
    ) -> AsyncIterator[ConversationStreamEvent]:
        wire: list[dict[str, Any]] = [{"role": "system", "content": system}]
        wire.extend(self._wire_message(m) for m in messages)
        kwargs: dict[str, Any] = {
            "messages": wire,
            "temperature": temperature,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        if tools:
            kwargs["tools"] = self._wire_tools(tools)
            kwargs["tool_choice"] = "auto"
        try:
            stream = await self._call(**kwargs)
        except _CallFailed as failed:
            yield ConversationStreamEvent(type="error", error=failed.error)
            return

        acc: dict[int, dict[str, str]] = {}
        finish: str | None = None
        usage: LLMUsage | None = None
        try:
            async for chunk in stream:
                if chunk.usage is not None:
                    usage = LLMUsage(
                        input_tokens=chunk.usage.prompt_tokens,
                        output_tokens=chunk.usage.completion_tokens,
                    )
                for choice in chunk.choices:
                    delta = choice.delta
                    if delta.content:
                        yield ConversationStreamEvent(type="text_delta", text=delta.content)
                    for tc in delta.tool_calls or []:
                        slot = acc.setdefault(tc.index, {"id": "", "name": "", "args": ""})
                        if tc.id:
                            slot["id"] = tc.id
                        if tc.function is not None:
                            if tc.function.name:
                                slot["name"] += tc.function.name
                            if tc.function.arguments:
                                slot["args"] += tc.function.arguments
                    if choice.finish_reason:
                        finish = choice.finish_reason
        except (APIError, httpx.HTTPError):
            yield ConversationStreamEvent(type="error", error=self._unavailable())
            return

        if finish == "length":
            yield ConversationStreamEvent(
                type="error",
                error=self._err(
                    "TRUNCATED", "La respuesta del modelo se cortó por longitud.", True
                ),
            )
            return
        if finish == "content_filter":
            yield ConversationStreamEvent(
                type="error",
                error=self._err(
                    "REFUSED", "El modelo rechazó la petición por su filtro de contenido.", False
                ),
            )
            return
        for index in sorted(acc):
            slot = acc[index]
            yield ConversationStreamEvent(
                type="tool_call",
                tool_call=ToolCall(
                    id=slot["id"] or f"call_{index}",
                    name=slot["name"],
                    input=self._parse_args(slot["args"]),
                ),
            )
        yield ConversationStreamEvent(type="message_end", usage=usage or LLMUsage())

    @staticmethod
    def _parse_args(raw: str) -> dict[str, Any]:
        if not raw.strip():
            return {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {"__invalid_json__": raw}
        if not isinstance(parsed, dict):
            return {"__invalid_json__": raw}
        return parsed

    # ── salida estructurada ────────────────────────────────────────────────
    @staticmethod
    def _wire_content(blocks: list[LLMContentBlock]) -> list[dict[str, Any]]:
        parts: list[dict[str, Any]] = []
        for b in blocks:
            if b.type == "text":
                parts.append({"type": "text", "text": b.text or ""})
            else:
                url = f"data:{b.media_type or 'image/png'};base64,{b.data_base64 or ''}"
                parts.append({"type": "image_url", "image_url": {"url": url}})
        return parts

    async def _call_structured(self, **kwargs: Any) -> Any:
        """``_call`` sin razonamiento (R37); si el modelo no admite el interruptor, sin él."""
        kwargs["timeout"] = STRUCTURED_TIMEOUT_SECONDS
        if self._sin_razonar:
            try:
                return await self._call(extra_body=_SIN_RAZONAR, **kwargs)
            except _CallFailed as failed:
                if failed.error.code != "INVALID_REQUEST":
                    raise
            resp = await self._call(**kwargs)
            self._sin_razonar = False
            return resp
        return await self._call(**kwargs)

    async def generate_structured(
        self,
        *,
        system: str,
        content: list[LLMContentBlock],
        schema: type[BaseModel],
        temperature: float,
        max_tokens: int | None = None,
    ) -> Result[BaseModel, LLMError]:
        json_schema = schema.model_json_schema()
        kwargs: dict[str, Any] = {"temperature": temperature}
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        sys_text = system
        if self._capabilities.json_schema:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": schema.__name__, "schema": json_schema, "strict": True},
            }
        else:
            sys_text = (
                f"{system}\n\nResponde únicamente con un objeto JSON válido que cumpla este "
                f"esquema JSON (devuelve solo los datos, no repitas el esquema):\n"
                f"{json.dumps(json_schema)}"
            )
        wire: list[dict[str, Any]] = [
            {"role": "system", "content": sys_text},
            {"role": "user", "content": self._wire_content(content)},
        ]
        last_error = ""
        for attempt in range(_MAX_VALIDATION_RETRIES + 1):
            try:
                resp = await self._call_structured(messages=wire, **kwargs)
            except _CallFailed as failed:
                return Failure(failed.error)
            if not resp.choices:
                return Failure(
                    self._err("INVALID_OUTPUT", "El modelo devolvió una respuesta vacía.", True)
                )
            choice = resp.choices[0]
            if choice.finish_reason == "content_filter":
                return Failure(self._err("REFUSED", "El modelo rechazó la petición.", False))
            if choice.finish_reason == "length":
                return Failure(self._err("TRUNCATED", "La respuesta se cortó por longitud.", True))
            text = choice.message.content or ""
            try:
                return Success(validar_json(text, schema))
            except ValidationError as exc:
                last_error = str(exc)
                _log.warning("llm.structured_invalid", provider=self._provider, attempt=attempt)
                wire.append({"role": "assistant", "content": text})
                wire.append(
                    {
                        "role": "user",
                        "content": "La salida no cumple el esquema. Corrige el JSON. "
                        f"Error de validación: {last_error}",
                    }
                )
        return Failure(
            self._err(
                "INVALID_OUTPUT",
                f"El modelo no produjo una salida válida tras reintentos: {last_error}",
                True,
            )
        )
