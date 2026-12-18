"""CLI ``mathtutor llm`` (models/probe) sin red real."""

from __future__ import annotations

import pytest
import respx
from httpx import Response
from pydantic import SecretStr
from typer.testing import CliRunner

from mathtutor.cli import commands
from mathtutor.core.config import Settings

NV = "https://nim.test/v1"


@pytest.mark.unit
def test_llm_models_lists_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    s = Settings(_env_file=None).model_copy(
        update={"nvidia_base_url": NV, "nvidia_api_key": SecretStr("k"), "llm_provider": "nvidia"}
    )
    monkeypatch.setattr(commands, "settings", s)
    with respx.mock:
        route = respx.get(f"{NV}/models").mock(
            return_value=Response(200, json={"data": [{"id": "alpha"}, {"id": "beta"}]})
        )
        result = CliRunner().invoke(commands.app, ["llm", "models"])
    assert result.exit_code == 0, result.output
    assert "alpha" in result.output and "beta" in result.output
    assert route.calls.last.request.headers["authorization"] == "Bearer k"


@pytest.mark.unit
def test_llm_probe_requires_a_model(monkeypatch: pytest.MonkeyPatch) -> None:
    s = Settings(_env_file=None).model_copy(update={"llm_model_chat": None})
    monkeypatch.setattr(commands, "settings", s)
    result = CliRunner().invoke(commands.app, ["llm", "probe", "--provider", "lmstudio"])
    assert result.exit_code == 1


@pytest.mark.unit
def test_llm_group_is_registered_and_main_guard_is_last() -> None:
    result = CliRunner().invoke(commands.app, ["llm", "--help"])
    assert result.exit_code == 0
    assert "models" in result.output and "probe" in result.output
    source = open(commands.__file__, encoding="utf-8").read().rstrip()
    assert source.endswith('if __name__ == "__main__":\n    app()')
