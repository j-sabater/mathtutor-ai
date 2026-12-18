"""Re-exporta el fake del LLM del agente (vive en ``mathtutor.llm.fake``, ruling R3)."""

from __future__ import annotations

from mathtutor.llm.fake import FakeAgentLLM, RecordedCall, ScriptedTurn

__all__ = ["FakeAgentLLM", "RecordedCall", "ScriptedTurn"]
