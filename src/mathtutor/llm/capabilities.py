"""Sondas de capacidades de un modelo (spec 03 §A1.2).

Tres peticiones baratas: herramientas, ``json_schema`` y visión. Usan el adaptador
recibido, así que respetan su limitador de ritmo.
"""

from __future__ import annotations

import base64
import json
from importlib import resources
from typing import Any

from returns.result import Failure, Result, Success

from mathtutor.llm.openai_compatible import OpenAICompatibleLLM
from mathtutor.llm.protocol import LLMError, ModelCapabilities

# Errores que indican que el proveedor no respondió, no que el modelo carezca de la capacidad.
_FATAL_CODES = frozenset({"UNAVAILABLE", "NOT_CONFIGURED", "RATE_LIMITED"})

_PROBE_TOOL = {
    "type": "function",
    "function": {
        "name": "get_number",
        "description": "Devuelve un número.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    },
}
_PROBE_SCHEMA = {
    "type": "object",
    "properties": {"value": {"type": "integer"}},
    "required": ["value"],
    "additionalProperties": False,
}


def _probe_image_base64() -> str:
    data = resources.files("mathtutor.llm").joinpath("assets/probe_7.png").read_bytes()
    return base64.b64encode(data).decode("ascii")


def _message(response: Any) -> Any | None:
    choices = getattr(response, "choices", None)
    if not choices:
        return None
    return choices[0].message


def _tools_ok(response: Any) -> bool:
    message = _message(response)
    calls = getattr(message, "tool_calls", None) if message is not None else None
    if not calls:
        return False
    raw = calls[0].function.arguments
    if not raw or not raw.strip():
        return True
    try:
        return isinstance(json.loads(raw), dict)
    except json.JSONDecodeError:
        return False


def _schema_ok(response: Any) -> bool:
    message = _message(response)
    content = getattr(message, "content", None) if message is not None else None
    if not content:
        return False
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        return False
    return isinstance(parsed, dict) and isinstance(parsed.get("value"), int)


def _vision_ok(response: Any) -> bool:
    message = _message(response)
    content = getattr(message, "content", None) if message is not None else None
    return isinstance(content, str) and "7" in content


async def probe_capabilities_result(
    llm: OpenAICompatibleLLM, context_tokens: int
) -> Result[ModelCapabilities, LLMError]:
    """Ejecuta las tres sondas; falla solo si el proveedor no responde."""
    probes: list[tuple[dict[str, Any], Any]] = [
        (
            {
                "messages": [{"role": "user", "content": "Llama a la herramienta get_number."}],
                "tools": [_PROBE_TOOL],
                "tool_choice": "auto",
                "max_tokens": 64,
            },
            _tools_ok,
        ),
        (
            {
                "messages": [{"role": "user", "content": "Devuelve value=3 en JSON."}],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "probe", "schema": _PROBE_SCHEMA, "strict": True},
                },
                "max_tokens": 64,
            },
            _schema_ok,
        ),
        (
            {
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "¿Qué dígito aparece? Responde solo con él."},
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": f"data:image/png;base64,{_probe_image_base64()}"
                                },
                            },
                        ],
                    }
                ],
                "max_tokens": 16,
            },
            _vision_ok,
        ),
    ]
    results: list[bool] = []
    for kwargs, check in probes:
        response = await llm.probe_request(temperature=0.0, **kwargs)
        if isinstance(response, Failure):
            error = response.failure()
            if error.code in _FATAL_CODES:
                return Failure(error)
            results.append(False)
        else:
            results.append(bool(check(response.unwrap())))
    return Success(
        ModelCapabilities(
            tools=results[0],
            json_schema=results[1],
            vision=results[2],
            context_tokens=context_tokens,
        )
    )


async def probe_capabilities(llm: OpenAICompatibleLLM, context_tokens: int) -> ModelCapabilities:
    """Como ``probe_capabilities_result``, pero un proveedor caído da todo ``False``."""
    result = await probe_capabilities_result(llm, context_tokens)
    return result.value_or(
        ModelCapabilities(
            tools=False, json_schema=False, vision=False, context_tokens=context_tokens
        )
    )
