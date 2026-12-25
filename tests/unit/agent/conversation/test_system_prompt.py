"""Plantilla ``conversation/system.j2`` (spec 02 A2, P1, P7)."""

from __future__ import annotations

import pytest
from jinja2.exceptions import UndefinedError

from mathtutor.agent.prompts.templates_v2 import PromptTemplatesV2

pytestmark = pytest.mark.unit

HERRAMIENTAS = ["estado_alumna", "vecindario_concepto", "proponer_observacion"]


def _render(**over: object) -> str:
    ctx: dict[str, object] = {
        "briefing": "BRIEFING-DE-PRUEBA",
        "fecha": "2026-12-18",
        "herramientas_disponibles": HERRAMIENTAS,
    }
    ctx.update(over)
    return PromptTemplatesV2().render("conversation/system.j2", **ctx)


def test_system_prompt_renders_with_briefing_and_rules() -> None:
    texto = _render()
    assert "BRIEFING-DE-PRUEBA" in texto
    assert "2026-12-18" in texto
    for esperado in ("propuesta", "SymPy", "no está disponible", "proponer_", "sen", "arctg"):
        assert esperado in texto
    for h in HERRAMIENTAS:
        assert h in texto


def test_system_prompt_renders_fallback_without_briefing() -> None:
    for vacio in (None, ""):
        texto = _render(briefing=vacio)
        assert "No se ha podido cargar la memoria de la alumna" in texto
    assert "No se ha podido cargar" not in _render()


def test_system_prompt_requires_all_variables() -> None:
    with pytest.raises(UndefinedError):
        PromptTemplatesV2().render("conversation/system.j2", briefing="x")


def test_render_accepts_name_without_extension_and_rejects_unknown() -> None:
    t = PromptTemplatesV2()
    assert t.render("conversation/system", briefing="b", fecha="f", herramientas_disponibles=[])
    with pytest.raises(FileNotFoundError):
        t.render("conversation/nope.j2")


def test_system_prompt_explains_when_to_generate_documents() -> None:
    con = _render(herramientas_disponibles=[*HERRAMIENTAS, "generar_documento"])
    assert "usa `generar_documento`" in con
    assert "Ajustes" in con
    assert "no está disponible todavía" not in con
    sin = _render()
    assert "no está disponible todavía" in sin
    assert "usa `generar_documento`" not in sin
