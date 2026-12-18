"""Tests de la configuración v2 (spec 03 §A12)."""

from __future__ import annotations

import pytest

from mathtutor.core.config import Settings


@pytest.mark.unit
def test_v2_defaults() -> None:
    s = Settings(_env_file=None)
    assert s.llm_provider == "nvidia"
    assert s.nvidia_base_url == "https://integrate.api.nvidia.com/v1"
    assert s.lmstudio_base_url == "http://localhost:1234/v1"
    assert s.llm_model_chat is None and s.llm_model_vision is None
    assert s.llm_rpm == 40 and s.llm_temperature_chat == 0.3
    assert s.briefing_variant == "grafo" and s.llm_override is None
    assert s.app_data_dir.name == "MathTutor"


@pytest.mark.unit
def test_app_env_accepts_test() -> None:
    assert Settings(_env_file=None, app_env="test").app_env == "test"


@pytest.mark.unit
def test_v1_provider_renamed() -> None:
    assert Settings(_env_file=None).v1_llm_provider == "anthropic"
