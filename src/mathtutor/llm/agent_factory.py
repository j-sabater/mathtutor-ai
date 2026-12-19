"""Factoría de ``AgentLLM`` por rol (spec 03 §A1.5 y §A12)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict
from returns.result import Failure, Result, Success

from mathtutor.core.config import Settings
from mathtutor.llm.capabilities import probe_capabilities_result
from mathtutor.llm.fake import FakeAgentLLM
from mathtutor.llm.openai_compatible import OpenAICompatibleLLM
from mathtutor.llm.protocol import (
    AgentLLM,
    ConversationStreamEvent,
    LLMContentBlock,
    LLMError,
    LLMMessage,
    ModelCapabilities,
    ToolSpec,
)

Role = Literal["chat", "vision"]
# Aún no hay pantalla de Ajustes: el mensaje nombra también la variable de entorno del rol.
_NOT_CONFIGURED_MESSAGE = (
    "Elige un modelo en Ajustes (o define {var}) para poder usar el asistente."
)
_MODEL_ENV_VAR: dict[Role, str] = {"chat": "LLM_MODEL_CHAT", "vision": "LLM_MODEL_VISION"}


class ModelRef(BaseModel):
    """Proveedor y modelo fijados explícitamente (evals, CLI)."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    provider: Literal["nvidia", "lmstudio"]
    model: str


def _not_configured(provider: str, role: Role) -> LLMError:
    return LLMError(
        code="NOT_CONFIGURED",
        message=_NOT_CONFIGURED_MESSAGE.format(var=_MODEL_ENV_VAR[role]),
        provider=provider,
        recoverable=False,
    )


class _NotConfiguredLLM:
    """Adaptador de un rol sin modelo: todas las llamadas devuelven ``NOT_CONFIGURED``."""

    def __init__(self, provider: str, role: Role, context_tokens: int) -> None:
        self._provider = provider
        self._role: Role = role
        self._capabilities = ModelCapabilities(
            tools=False, json_schema=False, vision=False, context_tokens=context_tokens
        )

    @property
    def capabilities(self) -> ModelCapabilities:
        return self._capabilities

    async def stream_turn(
        self,
        *,
        system: str,
        messages: list[LLMMessage],
        tools: list[ToolSpec],
        temperature: float,
        max_tokens: int | None = None,
    ) -> AsyncIterator[ConversationStreamEvent]:
        yield ConversationStreamEvent(
            type="error", error=_not_configured(self._provider, self._role)
        )

    async def generate_structured(
        self,
        *,
        system: str,
        content: list[LLMContentBlock],
        schema: type[BaseModel],
        temperature: float,
        max_tokens: int | None = None,
    ) -> Result[BaseModel, LLMError]:
        return Failure(_not_configured(self._provider, self._role))


class AgentLLMFactory:
    """Entrega el ``AgentLLM`` de cada rol según ajustes; cachea adaptadores y capacidades."""

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.AsyncClient | None = None,
        *,
        _overrides: dict[Role, ModelRef] | None = None,
        _adapters: dict[tuple[str, str], OpenAICompatibleLLM] | None = None,
        _capabilities: dict[tuple[str, str], ModelCapabilities] | None = None,
        _fake: dict[str, FakeAgentLLM] | None = None,
    ) -> None:
        self._settings = settings
        self._http = http_client
        self._owns_http = False  # solo se cierra en ``aclose`` el cliente creado aquí
        self._overrides: dict[Role, ModelRef] = dict(_overrides or {})
        self._adapters = _adapters if _adapters is not None else {}
        self._caps = _capabilities if _capabilities is not None else {}
        self._fake = _fake if _fake is not None else {}
        self._lock = asyncio.Lock()

    # ── API pública ────────────────────────────────────────────────────────
    def for_role(self, role: Role) -> AgentLLM:
        """Devuelve el ``AgentLLM`` del rol.

        Antes del primer ``probe`` las capacidades son provisionales: los llamadores deben
        hacer ``await factory.probe(role)`` antes de fiarse de ``capabilities``.
        """
        fake = self._override_fake()
        if fake is not None:
            return fake
        ref = self._ref(role)
        if ref is None:
            return _NotConfiguredLLM(
                self._settings.llm_provider, role, self._settings.llm_context_tokens
            )
        return self._adapter(ref, role)

    def with_models(
        self, *, chat: ModelRef | None = None, vision: ModelRef | None = None
    ) -> AgentLLMFactory:
        overrides = dict(self._overrides)
        if chat is not None:
            overrides["chat"] = chat
        if vision is not None:
            overrides["vision"] = vision
        return AgentLLMFactory(
            self._settings,
            self._client(),
            _overrides=overrides,
            _adapters=self._adapters,
            _capabilities=self._caps,
            _fake=self._fake,
        )

    async def probe(self, role: Role) -> Result[ModelCapabilities, LLMError]:
        """Sondea el modelo del rol y aplica las capacidades al adaptador (A1.2).

        Hay que esperarlo antes de fiarse de ``for_role(role).capabilities``. El resultado
        se cachea tras el primer éxito; un ``Failure`` se devuelve y nunca se cachea.
        """
        fake = self._override_fake()
        if fake is not None:
            return Success(fake.capabilities)
        ref = self._ref(role)
        if ref is None:
            return Failure(_not_configured(self._settings.llm_provider, role))
        key = (ref.provider, ref.model)
        async with self._lock:
            cached = self._caps.get(key)
            if cached is not None:
                return Success(cached)
            adapter = self._adapter(ref, role)
            result = await probe_capabilities_result(adapter, self._settings.llm_context_tokens)
            if isinstance(result, Success):
                self._caps[key] = result.unwrap()
                adapter.set_capabilities(result.unwrap())
            return result

    async def reconfigure(self, settings: Settings) -> None:
        """Aplica ajustes nuevos (spec 05 §8.4) sin reiniciar la app.

        Descarta los adaptadores y capacidades cacheados: el siguiente turno usa el proveedor,
        la key y los modelos nuevos. El cliente HTTP se conserva.
        """
        async with self._lock:
            self._settings = settings
            self._adapters.clear()
            self._caps.clear()

    @property
    def settings(self) -> Settings:
        """Ajustes vigentes de la factoría."""
        return self._settings

    async def aclose(self) -> None:
        """Cierra el cliente HTTP si lo creó esta factoría; uno inyectado queda abierto.

        Las copias de ``with_models`` comparten el cliente sin poseerlo.
        """
        if self._owns_http and self._http is not None:
            await self._http.aclose()
            self._http = None
            self._owns_http = False

    # ── internos ───────────────────────────────────────────────────────────
    def _override_fake(self) -> FakeAgentLLM | None:
        override = self._settings.llm_override
        if not override:
            return None
        if self._settings.app_env != "test":
            raise RuntimeError(
                "MATHTUTOR_LLM solo se admite con APP_ENV=test; "
                f"APP_ENV actual: {self._settings.app_env}."
            )
        if not override.startswith("fake:"):
            raise RuntimeError(f"MATHTUTOR_LLM no válido (esperado 'fake:<ruta>'): {override}")
        if override not in self._fake:
            self._fake[override] = FakeAgentLLM.from_script(Path(override[len("fake:") :]))
        return self._fake[override]

    def _ref(self, role: Role) -> ModelRef | None:
        if role in self._overrides:
            return self._overrides[role]
        model = self._settings.llm_model_chat if role == "chat" else self._settings.llm_model_vision
        if not model:
            return None
        return ModelRef(provider=self._settings.llm_provider, model=model)

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient()
            self._owns_http = True
        return self._http

    def _adapter(self, ref: ModelRef, role: Role) -> OpenAICompatibleLLM:
        key = (ref.provider, ref.model)
        adapter = self._adapters.get(key)
        if adapter is None:
            s = self._settings
            nvidia = ref.provider == "nvidia"
            caps = self._caps.get(key) or ModelCapabilities(
                tools=True,
                json_schema=True,
                vision=role == "vision",
                context_tokens=s.llm_context_tokens,
            )
            adapter = OpenAICompatibleLLM(
                provider=ref.provider,
                base_url=s.nvidia_base_url if nvidia else s.lmstudio_base_url,
                api_key=s.nvidia_api_key.get_secret_value() if nvidia else "",
                model=ref.model,
                rpm=s.llm_rpm if nvidia else None,
                capabilities=caps,
                http_client=self._client(),
            )
            self._adapters[key] = adapter
        return adapter
