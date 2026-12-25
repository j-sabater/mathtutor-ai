"""Cableado de ``DocumentGeneration`` desde ``Settings`` (Fase 4 Task 9)."""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.fakes.llm import FakeAgentLLM
from tests.fakes.memory import InMemoryMemoryRepository

from mathtutor.agent.prompts.templates_v2 import PromptTemplatesV2
from mathtutor.agent.wiring import build_document_generation, resolve_documents_root
from mathtutor.core.clock import SystemClock
from mathtutor.core.config import Settings
from mathtutor.core.user_config import UserConfig, effective_settings, save_user_config
from mathtutor.documents.compiler import TectonicCompiler
from mathtutor.documents.store import FileDocumentStore
from mathtutor.llm.agent_factory import AgentLLMFactory

pytestmark = pytest.mark.unit

OVERRIDE = "fake:test"


def _settings(tmp_path: Path, **over: object) -> Settings:
    return Settings(_env_file=None).model_copy(
        update={
            "app_env": "test",
            "llm_override": OVERRIDE,
            "app_data_dir": tmp_path / "data",
            **over,
        }
    )


def test_no_folder_configured(tmp_path: Path) -> None:
    assert resolve_documents_root(_settings(tmp_path)) is None


def test_env_default_is_used_without_user_config(tmp_path: Path) -> None:
    env = tmp_path / "env-docs"
    assert resolve_documents_root(_settings(tmp_path, documents_root=env)) == env


def test_user_config_overrides_env(tmp_path: Path) -> None:
    s = _settings(tmp_path, documents_root=tmp_path / "env-docs")
    elegida = tmp_path / "elegida"
    assert (
        save_user_config(s.app_data_dir, UserConfig(documents_root=str(elegida))).unwrap() is None
    )
    assert resolve_documents_root(s) == elegida
    # También con los ajustes efectivos (``documents_root`` llega como ``str``).
    assert resolve_documents_root(effective_settings(s)) == elegida


def test_blank_user_config_falls_back_to_env(tmp_path: Path) -> None:
    s = _settings(tmp_path, documents_root=tmp_path / "env-docs")
    save_user_config(s.app_data_dir, UserConfig(documents_root="  "))
    assert resolve_documents_root(s) == tmp_path / "env-docs"


def test_builds_real_components_under_app_data_dir(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    s = _settings(tmp_path, documents_root=docs, tectonic_binary=tmp_path / "tectonic.exe")
    gen = build_document_generation(
        s,
        llm_factory=AgentLLMFactory(s, _fake={OVERRIDE: FakeAgentLLM()}),
        memory=InMemoryMemoryRepository(),
        clock=SystemClock(),
        templates=PromptTemplatesV2(),
    )
    store = gen._store  # noqa: SLF001 - se comprueba el cableado, no hay API pública
    assert isinstance(store, FileDocumentStore)
    assert store.root() == docs
    assert store._tex_dir == s.app_data_dir / "tex"  # noqa: SLF001
    assert isinstance(gen._compiler, TectonicCompiler)  # noqa: SLF001
    assert gen._compiler._cache_dir == s.app_data_dir / "tectonic-cache"  # noqa: SLF001
    assert gen._compiler._binary == tmp_path / "tectonic.exe"  # noqa: SLF001
    assert gen._sympy_timeout == s.sympy_timeout_seconds  # noqa: SLF001
    assert gen._temperature == s.llm_temperature_generation  # noqa: SLF001
    gen._resolver_runner()[0].close()  # noqa: SLF001
    # Nada se crea al construir: ni en la carpeta de documentos ni en datos.
    assert not docs.exists()


def test_generation_shares_the_given_store(tmp_path: Path) -> None:
    """La API y ``generar_documento`` usan el mismo almacén: cambiar la carpeta es en caliente."""
    s = _settings(tmp_path)
    store = FileDocumentStore(None, tmp_path / "tex")
    gen = build_document_generation(
        s,
        llm_factory=AgentLLMFactory(s, _fake={OVERRIDE: FakeAgentLLM()}),
        memory=InMemoryMemoryRepository(),
        clock=SystemClock(),
        templates=PromptTemplatesV2(),
        store=store,
    )
    assert gen._store is store  # noqa: SLF001
    gen._resolver_runner()[0].close()  # noqa: SLF001


def test_compile_timeouts_from_settings(tmp_path: Path) -> None:
    s = _settings(tmp_path, compile_timeout_seconds=45.0, compile_timeout_first_run_seconds=400.0)
    gen = build_document_generation(
        s,
        llm_factory=AgentLLMFactory(s, _fake={OVERRIDE: FakeAgentLLM()}),
        memory=InMemoryMemoryRepository(),
        clock=SystemClock(),
        templates=PromptTemplatesV2(),
    )
    assert gen._compile_timeout == 45.0  # noqa: SLF001
    assert isinstance(gen._compiler, TectonicCompiler)  # noqa: SLF001
    assert gen._compiler._first_run_timeout == 400.0  # noqa: SLF001


def test_compile_timeout_defaults_r30() -> None:
    s = Settings(_env_file=None)
    assert s.compile_timeout_seconds == 60.0
    assert s.compile_timeout_first_run_seconds == 300.0
