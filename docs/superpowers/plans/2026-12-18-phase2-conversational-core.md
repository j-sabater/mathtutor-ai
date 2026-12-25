# Phase 2 — Conversational Core Implementation Plan

> **Status: done** (PR #2, merged 2026-12-18). Kept as history; the boxes were never ticked. Current state: `MEMORY.md` and `specs/`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The tutor can chat with the agent through the API (and a CLI), the agent reads the student's
memory from the graph and creates proposals, and approving/discarding/reverting a proposal changes the
graph atomically. No rich UI, no document generation yet.

**Architecture:** Pure domain rules (RV-07/08/10 + proposal maths) → a `MemoryRepository` over Neo4j
(v2 Cypher files, one transaction per approval/reversion) → a `ProposalService` → agent tools → a
LangGraph `ConversationGraph` (build_context → reason ⇄ tools) driven by an OpenAI-compatible LLM
adapter (NVIDIA API / LM Studio) → a `ConversationService` that runs turns in background tasks and
publishes typed events on an in-process `EventBus` → FastAPI v2 routes + WebSocket.

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, Neo4j 5.26 (async driver), LangGraph +
`AsyncSqliteSaver`, `openai` SDK (with `base_url`), `tiktoken`, Jinja2, `returns`, structlog, pytest,
testcontainers, `respx`.

**Spec:** `specs/01-domain-and-graph-schema.md` (§1.3, §2.1.7–2.1.10, §2.2, §3, §4.7–4.9, §5 RV-07/08/10,
§7 v2 events), `specs/02-agent-architecture-and-workflows.md` Part A (A1–A4, A7),
`specs/03-tools-and-data-contracts.md` Part A (A1, A7, A8, A11, A12),
`specs/04-testing-evals-and-infra.md` Part A (A1–A4), `specs/05-desktop-app-and-chat-ui.md` (§9.2, §11,
§14, §18 phase 2). Read the cited sections of each before its task.

**Out of scope (later phases, do not build):** `generar_documento` and everything in spec 03 §A2–A6,
A9, A10; `buscar_referencias` (phase 6, needs imported references); documents, graph panel, settings
and references endpoints; `config.json`, `keyring`, session token, pywebview; HTML UI.

## Global Constraints

- AGENTS.md is binding: SDD flow (red test first), P1–P8, `ruff check --select=E,F,W,I,UP,B,C4` clean,
  `ruff format`, `mypy --strict src/` clean, no `# type: ignore` without a justification comment.
- Pydantic models: `ConfigDict(extra="forbid", frozen=True)`. Fallible operations return
  `returns.result.Result`; no exceptions for control flow.
- Cypher only in `src/mathtutor/graph/queries/*.cypher` and `graph/repositories*.py`, always `$params`.
- No prompt text in Python: templates under `src/mathtutor/agent/prompts/v2/` (Jinja2, `StrictUndefined`).
- No module-level mutable state; long-lived objects are created in the FastAPI `lifespan` and stored in
  `app.state`.
- The student id is the constant `ALUMNA_ID = "alumna_principal"` (spec 01 §2.2 note).
- Mastery steps (spec 01 RV-07): dificultad −0.05/−0.15/−0.25, progreso +0.05/+0.15/+0.25 for
  leve/moderada/fuerte; `neutra` = 0; clamp to [0, 1].
- Proposal life cycle (RN-08): `pendiente → aprobada | descartada`, `aprobada → revertida`; others rejected.
- Max 8 tool calls per turn (spec 02 A2). Briefing ≤ 1 500 tokens counted with `tiktoken` `o200k_base`.
- LLM defaults (spec 03 A1/A12): NVIDIA `https://integrate.api.nvidia.com/v1`, LM Studio
  `http://localhost:1234/v1`, `llm_rpm=40`, temperature 0.3 chat; 429 → backoff honouring
  `Retry-After`, max 3 retries; tool-argument / JSON validation retries max 2.
- No automated test calls a real LLM (spec 04 A1).
- Commits: Conventional Commits with scope, ending with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## How to run things

Work in a git worktree on branch `feat/v2-conversational-core` created from `docs/spec05-web-ui`.
The `.venv` lives in WSL in the main checkout; run every Python tool through WSL with `PYTHONPATH=src`
(see `skills/dev-env-wsl/instructions.md` §3). Below, `RUN '<cmd>'` means:

```bash
wsl.exe -e bash -lc 'cd "$(wslpath "<worktree path>")" && source "$(wslpath "C:/Users/minis/Documents/Apuntes/mates")/.venv/bin/activate" && PYTHONPATH=src <cmd>'
```

Full check: `wsl.exe -e bash -lc '"$(wslpath "<worktree path>")"/skills/dev-env-wsl/scripts/verify.sh'`
(baseline before this plan: 203 passed, 4 skipped). Git commands run from Windows, not WSL.

## Review Focus

1. **Double approval** (double-click, two tabs): two concurrent `approve` calls on one proposal → exactly
   one succeeds, the other gets 409, mastery changes once. Test in Task 4 (`test_approve_twice_concurrently`).
2. **Revert after a later change on the same concept** → inverse delta applied, the later change is kept
   (not overwritten by the old absolute value). Test in Task 4 (`test_revert_applies_inverse_delta_when_later_change`).
3. **Message while a turn is running** → 409 `CONFLICT`, the running turn is not disturbed. Test in Task 12
   (`test_second_message_during_turn_is_rejected`).
4. **Model calls a proposal tool with an unknown concept, an unknown pattern or a missing initial
   estimate** → no proposal is created, the tool result is an error the model can explain. Test in Task 10
   (`test_proponer_observacion_rejects_missing_estimate_and_unknown_codes`).
5. **NVIDIA unreachable mid-turn** → `turn.failed` with a readable Spanish message, the tutor's message
   stays in history and the next message works. Test in Task 12 (`test_llm_failure_emits_turn_failed_and_keeps_history`).

---

### Task 1: Dependencies and v2 settings

**Files:**
- Modify: `pyproject.toml`, `src/mathtutor/core/config.py`, `src/mathtutor/api/dependencies.py`
  (v1 `build_llm`), `.env.example`
- Create: `src/mathtutor/core/clock.py`
- Test: `tests/unit/core/test_config_v2.py`, `tests/unit/core/test_clock.py`

**Interfaces:**
- Produces: `Settings` v2 fields (below); `Clock` Protocol, `SystemClock`, `FixedClock`.

- [ ] **Step 1: Write the failing tests**

```python
def test_v2_defaults():
    s = Settings(_env_file=None)
    assert s.llm_provider == "nvidia"
    assert s.nvidia_base_url == "https://integrate.api.nvidia.com/v1"
    assert s.lmstudio_base_url == "http://localhost:1234/v1"
    assert s.llm_model_chat is None and s.llm_model_vision is None
    assert s.llm_rpm == 40 and s.llm_temperature_chat == 0.3
    assert s.briefing_variant == "grafo" and s.llm_override is None
    assert s.app_data_dir.name == "MathTutor"

def test_app_env_accepts_test():
    assert Settings(_env_file=None, app_env="test").app_env == "test"

def test_v1_provider_renamed():
    assert Settings(_env_file=None).v1_llm_provider == "anthropic"

def test_fixed_clock_returns_given_instant():
    t = datetime(2026, 12, 18, 10, 0, tzinfo=ZoneInfo("Europe/Madrid"))
    assert FixedClock(t).now() == t
```

- [ ] **Step 2: Run to see them fail** — `RUN 'pytest tests/unit/core -q'` → FAIL (missing fields/module).

- [ ] **Step 3: Implement**
  - `pyproject.toml`: move `openai>=1.58.0`, `tiktoken>=0.8.0` and the `langgraph` extra's packages into
    `dependencies`; add `respx>=0.22.0` to `dev`; keep the empty-able extras for v1 providers.
  - `Settings` (spec 03 §A12): `llm_provider: Literal["nvidia","lmstudio"]="nvidia"`, `nvidia_base_url`,
    `lmstudio_base_url`, `nvidia_api_key: SecretStr = SecretStr("")` (env `NVIDIA_API_KEY`; moves to
    `keyring` in phase 3), `llm_model_chat: str | None`, `llm_model_vision: str | None`, `llm_rpm: int = 40`,
    `llm_temperature_chat: float = 0.3`, `llm_temperature_generation: float = 0.7`,
    `llm_context_tokens: int = 32000`, `briefing_variant`, `llm_override: str | None` (env `MATHTUTOR_LLM`),
    `app_env` with `"test"` added, `app_data_dir: Path` (default `%LOCALAPPDATA%\MathTutor` when
    `LOCALAPPDATA` is set, else `~/.local/share/MathTutor`), `conversation_checkpoint_path: Path | None`
    (None → `app_data_dir / "conversations.sqlite"`).
  - Rename the v1 field `llm_provider` → `v1_llm_provider` (same Literal and default) and update v1
    `build_llm` and its tests to read it.
  - `core/clock.py`: `class Clock(Protocol): def now(self) -> datetime`; `SystemClock` (UTC);
    `FixedClock(instant)` with `advance(seconds: float) -> None` for tests.
  - Install: `RUN 'pip install -e ".[dev]"'`.

- [ ] **Step 4: Run** `RUN 'pytest tests/unit/core -q'` → PASS; then the full check → no regressions.

- [ ] **Step 5: Commit** `chore(deps): v2 settings, clock and LLM/runtime dependencies`

---

### Task 2: Domain v2 — memory models, rules RV-07/08/10, proposal maths, events

**Files:**
- Create: `src/mathtutor/domain/memory.py`, `src/mathtutor/domain/proposals.py`
- Modify: `src/mathtutor/domain/rules.py`, `src/mathtutor/domain/events.py`, `src/mathtutor/domain/__init__.py`
- Test: `tests/unit/domain/test_memory_rules.py`, `tests/unit/domain/test_proposals.py`

**Interfaces:**
- Produces (`domain/memory.py`):
  - `ALUMNA_ID = "alumna_principal"`
  - `TipoPropuesta(StrEnum)`: `observacion`, `estado_curricular`, `patron`;
    `EstadoPropuesta`: `pendiente`, `aprobada`, `descartada`, `revertida`;
    `Direccion`: `dificultad`, `progreso`, `neutra`; `Intensidad`: `leve`, `moderada`, `fuerte`.
  - `CambioPropuesto{concepto_codigo, nivel_anterior: float|None, estimacion_inicial: float|None, nivel_propuesto: float}`
  - `PatronNuevo` exactly as spec 03 §A7 (`codigo` pattern `^ERR-[A-Z0-9-]{3,40}$`, `severidad` 1..3).
  - `Propuesta{id, conversacion_id, tipo, estado, texto_origen, resumen, direccion|None, intensidad|None,
    cambios: list[CambioPropuesto], patrones: list[str], patrones_nuevos: list[PatronNuevo],
    bloque_actual: str|None, editada: bool, created_at, resuelta_at|None}`
  - `Conversacion{id, titulo, estado: Literal["activa","archivada"], created_at, updated_at}`
  - `NivelEditado{concepto_codigo, nivel}`; `EdicionPropuesta{niveles: list[NivelEditado] = [], resumen: str|None = None, patrones: list[str]|None = None}`
  - `CambioAAplicar{cambio_id, concepto_codigo, nivel_nuevo}`; `Reversion{cambio_id, concepto_codigo, nivel_restaurado: float|None}`
    (`None` = delete the `:MASTERY_LEVEL` edge)
  - `ContextoReversion{concepto_codigo, nivel_anterior: float|None, nivel_nuevo: float, nivel_actual: float|None, hubo_cambios_posteriores: bool, estimacion_inicial: float|None}`
  - Read models (also the tool outputs of spec 03 §A8): `NivelConcepto{codigo, nombre, nivel: float|None}`,
    `ObservacionResumen{id, fecha, resumen, direccion, intensidad|None, conceptos: list[str], patrones: list[str]}`,
    `EstadoAlumna{bloque_actual: str|None, conceptos: list[NivelConcepto], pendientes: int, ultimas_observaciones: list[ObservacionResumen]}`,
    `PrerrequisitoNivel{codigo, nombre, nivel|None}`, `DocumentoResumen{id, titulo, tipo, fecha, valoraciones: list[dict[str, Any]]}`,
    `VecindarioConcepto{codigo, nombre, bloque, nivel|None, prerrequisitos: list[PrerrequisitoNivel], observaciones: list[ObservacionResumen], documentos: list[DocumentoResumen], frecuencia_evau: int}`,
    `ConceptoCoincidencia{codigo, nombre, puntuacion: float}`, `PatronResumen{codigo, nombre, descripcion, concepto_codigo, severidad}`,
    `EstadoLinea{bloque_actual: str|None, pendientes: int, ultima_observacion: datetime|None, ultimo_cambio: NivelConcepto|None}`
    (`ultimo_cambio` = concept of the most recent `CambioDominio`, with its current level).
- Produces (`domain/rules.py`): `apply_mastery_step(nivel_actual: float, direccion: Direccion, intensidad: Intensidad | None) -> float`;
  `validate_proposal_transition(actual: EstadoPropuesta, nuevo: EstadoPropuesta) -> Result[None, TransitionError]`;
  `validate_estimacion_inicial(valor: float) -> Result[None, BoundError]`; `TransitionError(DomainRuleError)`.
- Produces (`domain/proposals.py`): `ProposalError{code: Literal["MISSING_ESTIMATE","OUT_OF_BOUNDS","INVALID_EDIT","EMPTY"], message, codigos: list[str]}` and
  - `build_cambios_observacion(conceptos: list[str], niveles: Mapping[str, float | None], estimaciones: Mapping[str, float], direccion: Direccion, intensidad: Intensidad) -> Result[list[CambioPropuesto], ProposalError]`
  - `build_cambios_estado_curricular(conceptos: list[str], niveles: Mapping[str, float | None], estimaciones: Mapping[str, float]) -> Result[list[CambioPropuesto], ProposalError]`
  - `apply_edits(p: Propuesta, e: EdicionPropuesta) -> Result[Propuesta, ProposalError]`
  - `compute_reversion(ctx: ContextoReversion) -> float | None`
  - `rank_conceptos(texto: str, conceptos: Sequence[tuple[str, str, str]], limite: int = 5) -> list[ConceptoCoincidencia]` (tuples = codigo, nombre, descripcion)
- Produces (`domain/events.py`): `PropuestaCreada`, `PropuestaAprobada`, `PropuestaDescartada`, `PropuestaRevertida` with the payload keys of spec 01 §7.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("d,i,expected", [
    ("dificultad", "leve", 0.55), ("dificultad", "moderada", 0.45), ("dificultad", "fuerte", 0.35),
    ("progreso", "leve", 0.65), ("progreso", "moderada", 0.75), ("progreso", "fuerte", 0.85)])
def test_apply_mastery_step(d, i, expected):
    assert apply_mastery_step(0.6, Direccion(d), Intensidad(i)) == pytest.approx(expected)

def test_apply_mastery_step_clamps_and_neutral():
    assert apply_mastery_step(0.1, Direccion.DIFICULTAD, Intensidad.FUERTE) == 0.0
    assert apply_mastery_step(0.9, Direccion.PROGRESO, Intensidad.FUERTE) == 1.0
    assert apply_mastery_step(0.4, Direccion.NEUTRA, None) == 0.4

@pytest.mark.parametrize("a,b,ok", [("pendiente","aprobada",True), ("pendiente","descartada",True),
    ("aprobada","revertida",True), ("aprobada","pendiente",False), ("descartada","aprobada",False),
    ("revertida","aprobada",False), ("pendiente","revertida",False), ("aprobada","aprobada",False)])
def test_validate_proposal_transition(a, b, ok): ...

def test_build_cambios_uses_estimate_when_no_level():
    r = build_cambios_observacion(["DER-03"], {"DER-03": None}, {"DER-03": 0.5},
                                  Direccion.DIFICULTAD, Intensidad.MODERADA).unwrap()
    assert r == [CambioPropuesto(concepto_codigo="DER-03", nivel_anterior=None,
                                 estimacion_inicial=0.5, nivel_propuesto=0.35)]

def test_build_cambios_missing_estimate_lists_codes():
    e = build_cambios_observacion(["DER-03","DER-04"], {"DER-03": None, "DER-04": 0.7}, {},
                                  Direccion.PROGRESO, Intensidad.LEVE).failure()
    assert e.code == "MISSING_ESTIMATE" and e.codigos == ["DER-03"]

def test_estado_curricular_only_sets_unknown_concepts():
    r = build_cambios_estado_curricular(["INT-01","INT-02"], {"INT-01": None, "INT-02": 0.4},
                                        {"INT-01": 0.2}).unwrap()
    assert [c.concepto_codigo for c in r] == ["INT-01"] and r[0].nivel_propuesto == 0.2

def test_apply_edits_sets_exact_level_and_flags_edited(): ...   # nivel 0.5 → nivel_propuesto 0.5, editada=True
def test_apply_edits_rejects_unknown_concept_and_out_of_bounds(): ...  # INVALID_EDIT, OUT_OF_BOUNDS

def test_compute_reversion_restores_previous_when_no_later_change():
    assert compute_reversion(ContextoReversion(concepto_codigo="DER-03", nivel_anterior=0.6,
        nivel_nuevo=0.45, nivel_actual=0.45, hubo_cambios_posteriores=False, estimacion_inicial=None)) == 0.6

def test_compute_reversion_none_when_edge_was_created():   # anterior None, no later change → None

def test_compute_reversion_inverse_delta_when_later_change():
    # 0.6 → 0.45 (this proposal), later +0.15 → 0.60; reverting adds back 0.15 → 0.75
    assert compute_reversion(ContextoReversion(concepto_codigo="DER-03", nivel_anterior=0.6,
        nivel_nuevo=0.45, nivel_actual=0.60, hubo_cambios_posteriores=True,
        estimacion_inicial=None)) == pytest.approx(0.75)

def test_compute_reversion_inverse_delta_uses_estimate_when_edge_was_created():
    # estimate 0.5 → 0.35 by this proposal; later → 0.5; revert → 0.65 (delta 0.15 undone)

def test_rank_conceptos_matches_accentless_and_partial():
    r = rank_conceptos("regla de la cadena", [("DER-03","Regla de la cadena","…"),
                                              ("DER-02","Reglas de derivación","…")])
    assert r[0].codigo == "DER-03"
```

- [ ] **Step 2: Run to see them fail** — `RUN 'pytest tests/unit/domain -q'`.

- [ ] **Step 3: Implement** in the files above. `compute_reversion`: no later change → `nivel_anterior`
  (None stays None); later change → `clamp(nivel_actual − (nivel_nuevo − base), 0, 1)` with
  `base = nivel_anterior if not None else estimacion_inicial if not None else nivel_nuevo`.
  `rank_conceptos`: lowercase, strip accents (`unicodedata` NFKD), tokenise; score = token overlap with
  `nombre` (weight 1.0) and `descripcion` (weight 0.3) over query tokens; drop score 0; sort desc then codigo.
  Floats are rounded to 4 decimals in `apply_mastery_step` to avoid 0.44999….

- [ ] **Step 4: Run** → PASS.

- [ ] **Step 5: Commit** `feat(domain): v2 memory models, RV-07/08/10 and proposal maths`

---

### Task 3: Migration V2.0.0 and v2 Cypher queries

**Files:**
- Create: `scripts/migrations/V2.0.0__copiloto.cypher`, `scripts/migrations/V2.0.0__copiloto_DOWN.cypher`,
  `src/mathtutor/graph/migrations.py`, `src/mathtutor/graph/queries/conversaciones.cypher`,
  `src/mathtutor/graph/queries/propuestas.cypher`, `src/mathtutor/graph/queries/memoria.cypher`
- Modify: `scripts/migrate.py` (import from `graph/migrations.py`), `src/mathtutor/graph/queries/__init__.py`,
  `src/mathtutor/cli/commands.py` (`migrate` command now applies migrations), `tests/integration/conftest.py`
- Test: `tests/contract/graph/test_cypher_params_v2.py`, `tests/integration/graph/test_migration_v2.py`

**Interfaces:**
- Produces: `async def apply_migrations(driver: AsyncDriver, database: str, directory: Path) -> Result[list[str], GraphError]`
  (returns applied versions; idempotent; records applied versions as `(:_Migration {version})`);
  named queries listed in Step 3; fixture `migrated_driver` (= `neo4j_driver` + migrations + seed).

- [ ] **Step 1: Write the failing tests**
  - Contract: every query in the three new files uses only `$params` (reuse the v1 helper in
    `tests/contract/` that scans for string interpolation, spec 04 B§4.2) and every name in Step 3 exists.
  - Integration: after `apply_migrations` twice, `SHOW CONSTRAINTS` contains the 8 v2 names of spec 01 §3;
    seeded `Concepto` nodes have `area = "analisis"`; seed `Ejercicio` nodes have `verificado = true`,
    `fuera_de_alcance_v1 = false`; `map_node_to_concepto` still maps a migrated node (extra props ignored).

- [ ] **Step 2: Run** `RUN 'pytest tests/contract/graph -q'` and `RUN 'pytest -m integration tests/integration/graph/test_migration_v2.py -q'` → FAIL.

- [ ] **Step 3: Implement**
  - Migration = the v2 constraint and index lines of spec 01 §3 (`REQUIRE` syntax) + the default-setting
    statements of spec 01 §10.1. DOWN drops them (properties left in place).
  - Move statement splitting/applying out of `scripts/migrate.py` into `graph/migrations.py`.
  - Named queries (`-- name:` convention):
    - `conversaciones.cypher`: `create_conversacion`, `get_conversacion`, `list_conversaciones`
      (`$incluir_archivadas`, ordered by `updated_at DESC`), `update_conversacion`, `touch_conversacion`.
    - `propuestas.cypher`: `create_propuesta` (also `(:Conversacion)-[:TIENE_PROPUESTA]->`), `get_propuesta`,
      `list_propuestas` (`$estado`, `$conversacion_id`, both nullable), `aprobar_crear_observacion`,
      `aprobar_aplicar_cambio` (one change per call), `aprobar_enlazar_patron`, `aprobar_crear_patron`,
      `aprobar_marcar` (sets `estado`, `resuelta_at`, `editada`, final `cambios_json`/`resumen`/`patrones`;
      returns 0 rows when not `pendiente`), `descartar`, `reversion_contexto`, `revertir_cambio`,
      `revertir_borrar_mastery`, `revertir_marcar`, `revertir_patron_referencias`, `revertir_borrar_patron`.
    - `memoria.cypher`: `vecindario` (spec 01 §4.7 verbatim), `niveles` (`$codigos` → codigo, nivel, existe),
      `estado_alumna`, `bloque_actual` (latest `aprobada` `estado_curricular`), `historial_observaciones`,
      `todos_conceptos_texto`, `buscar_patrones`, `patrones_existentes`, `contar_pendientes`, `estado_linea`.
  - `conftest.py`: new `migrated_driver` fixture; `seeded_repos` keeps working.

- [ ] **Step 4: Run** both commands → PASS.

- [ ] **Step 5: Commit** `feat(graph): V2.0.0 migration and v2 Cypher queries`

---

### Task 4: `MemoryRepository` over Neo4j

**Files:**
- Modify: `src/mathtutor/graph/repositories.py` (Protocol)
- Create: `src/mathtutor/graph/memory_repository.py`
- Test: `tests/integration/graph/test_memory_repository.py`

**Interfaces:**
- Consumes: Task 2 models, Task 3 queries/fixture.
- Produces: `class MemoryRepository(Protocol)` and `Neo4jMemoryRepository(driver: AsyncDriver, database: str)`:
  ```
  create_conversacion(c: Conversacion) -> Result[Conversacion, GraphError]
  get_conversacion(id: str) -> Result[Conversacion, GraphError]                 # NOT_FOUND
  list_conversaciones(incluir_archivadas: bool) -> Result[list[Conversacion], GraphError]
  update_conversacion(id: str, titulo: str | None, estado: str | None, ahora: datetime) -> Result[Conversacion, GraphError]
  touch_conversacion(id: str, ahora: datetime) -> Result[None, GraphError]
  create_propuesta(p: Propuesta) -> Result[Propuesta, GraphError]
  get_propuesta(id: str) -> Result[Propuesta, GraphError]                        # NOT_FOUND
  list_propuestas(estado: EstadoPropuesta | None, conversacion_id: str | None) -> Result[list[Propuesta], GraphError]
  get_niveles(alumna_id: str, codigos: list[str]) -> Result[dict[str, float | None], GraphError]   # NOT_FOUND, context["codigos"]=unknown
  existing_patrones(codigos: list[str]) -> Result[set[str], GraphError]
  approve_propuesta(p: Propuesta, alumna_id: str, observacion_id: str | None, cambios: list[CambioAAplicar], ahora: datetime) -> Result[None, GraphError]   # CONFLICT
  discard_propuesta(id: str, ahora: datetime) -> Result[None, GraphError]       # CONFLICT
  get_reversion_context(propuesta_id: str, alumna_id: str) -> Result[list[ContextoReversion], GraphError]
  revert_propuesta(propuesta_id: str, alumna_id: str, reversiones: list[Reversion], ahora: datetime) -> Result[None, GraphError]  # CONFLICT
  get_estado_alumna(alumna_id: str, max_observaciones: int) -> Result[EstadoAlumna, GraphError]
  get_vecindario(codigo: str, alumna_id: str, max_observaciones: int, max_documentos: int) -> Result[VecindarioConcepto, GraphError]
  get_historial(codigo: str | None, desde: datetime | None, limite: int) -> Result[list[ObservacionResumen], GraphError]
  buscar_conceptos(texto: str, limite: int) -> Result[list[ConceptoCoincidencia], GraphError]
  buscar_patrones(texto: str | None, concepto: str | None, limite: int) -> Result[list[PatronResumen], GraphError]
  get_estado_linea(alumna_id: str) -> Result[EstadoLinea, GraphError]
  ```
  Reads use `driver.execute_query`; `approve_propuesta`, `discard_propuesta` and `revert_propuesta` run all
  their statements inside one `session.execute_write` (via `transaction_executor`, spec 01 §4.8 note).
  `approve_propuesta` order: mark (CONFLICT if 0 rows) → create new patterns → create Observacion (unless
  `tipo == patron`) → apply each change → link patterns. Revert of `tipo == patron`: CONFLICT if any
  Observacion/Documento references one of its patterns, else delete them.

- [ ] **Step 1: Write the failing tests** (all against `migrated_driver`):
  - `test_conversation_crud_and_ordering`
  - `test_create_and_get_propuesta_roundtrip` (JSON fields round-trip, `TIENE_PROPUESTA` edge exists)
  - `test_approve_observacion_applies_levels_and_audit` (DER-03 0.6 → 0.45: `:MASTERY_LEVEL.nivel == 0.45`,
    one `CambioDominio{motivo:"propuesta", nivel_anterior:0.6}`, Observacion `SOBRE` DER-03, `EVIDENCIA_DE` ERR-CHAIN-RULE)
  - `test_approve_without_changes_still_approves` (estado_curricular with empty `cambios`)
  - `test_approve_patron_creates_pattern_only` (no Observacion, new `PatronDeError` exists)
  - `test_approve_twice_concurrently` (`asyncio.gather` of two approvals → one `Success`, one `CONFLICT`; one CambioDominio)
  - `test_discard_then_approve_conflicts`
  - `test_revert_restores_previous_and_deletes_created_edge`
  - `test_revert_applies_inverse_delta_when_later_change` (values of Task 2's test, through the graph)
  - `test_revert_patron_conflicts_when_pattern_in_use`
  - `test_vecindario_matches_spec_shape` (prerequisites of DER-03 with levels; only non-reverted observations)
  - `test_estado_alumna_and_bloque_actual` (bloque from the latest approved estado_curricular)
  - `test_get_niveles_reports_unknown_codes`
  - `test_buscar_conceptos_finds_regla_de_la_cadena`
  - `test_estado_linea_reports_last_change` (after approving DER-03 → 0.45: `ultimo_cambio == DER-03 0.45`, `pendientes == 0`)

- [ ] **Step 2: Run** `RUN 'pytest -m integration tests/integration/graph/test_memory_repository.py -q'` → FAIL.

- [ ] **Step 3: Implement** `Neo4jMemoryRepository` (+ mappers for the new nodes in `graph/mappers.py`).
  `buscar_conceptos` loads `todos_conceptos_texto` and calls `rank_conceptos`.

- [ ] **Step 4: Run** → PASS.

- [ ] **Step 5: Commit** `feat(graph): MemoryRepository for conversations, proposals and memory reads`

---

### Task 5: `ProposalService`

**Files:**
- Create: `src/mathtutor/agent/services/__init__.py`, `src/mathtutor/agent/services/proposals.py`,
  `tests/fakes/__init__.py`, `tests/fakes/memory.py` (`InMemoryMemoryRepository`, dict-backed, same CONFLICT rules)
- Test: `tests/unit/agent/services/test_proposal_service.py`

**Interfaces:**
- Consumes: `MemoryRepository`, Task 2 functions, `Clock`.
- Produces:
  ```
  ServiceError{code: Literal["NOT_FOUND","CONFLICT","INVALID","GRAPH"], message: str, codigos: list[str] = []}
  ProponerObservacionInput{resumen, direccion: Direccion, intensidad: Intensidad, conceptos: list[str] (min 1),
      estimaciones_iniciales: list[NivelEditado] = [], patrones: list[str] = [], patrones_nuevos: list[PatronNuevo] = []}
  ProponerEstadoCurricularInput{resumen, bloque_actual: BloqueConcepto, conceptos_introducidos: list[str], estimaciones_iniciales: list[NivelEditado] = []}
  ProponerPatronInput{patron: PatronNuevo, motivo: str}
  class ProposalService:
      def __init__(self, repo: MemoryRepository, clock: Clock, alumna_id: str = ALUMNA_ID) -> None
      async def proponer_observacion(self, conversacion_id: str, texto_origen: str, entrada: ProponerObservacionInput) -> Result[Propuesta, ServiceError]
      async def proponer_estado_curricular(self, conversacion_id: str, texto_origen: str, entrada: ProponerEstadoCurricularInput) -> Result[Propuesta, ServiceError]
      async def proponer_patron(self, conversacion_id: str, texto_origen: str, entrada: ProponerPatronInput) -> Result[Propuesta, ServiceError]
      async def aprobar(self, propuesta_id: str, edicion: EdicionPropuesta | None) -> Result[PropuestaAprobada, ServiceError]
      async def descartar(self, propuesta_id: str) -> Result[PropuestaDescartada, ServiceError]
      async def revertir(self, propuesta_id: str) -> Result[PropuestaRevertida, ServiceError]
  ```
  These input models are also the tool input contracts of spec 03 §A8 (Task 10 reuses them).

- [ ] **Step 1: Write the failing tests** (with `InMemoryMemoryRepository` + `FixedClock`):
  - `proponer_observacion` → `pendiente` proposal with `nivel_propuesto` from RV-07; unknown concept →
    `INVALID` with `codigos`; unknown pattern → `INVALID`; missing estimate → `INVALID` naming the concept;
    a `patrones_nuevos` code that already exists → `INVALID`.
  - `aprobar` with `EdicionPropuesta(niveles=[DER-03 → 0.5])` → applied level 0.5, `editada=True`.
  - `aprobar` of a non-pending proposal → `CONFLICT`; `revertir` of a `pendiente` one → `CONFLICT`
    (RV-08 checked before touching the repository).
  - `revertir` computes `Reversion`s with `compute_reversion` and passes them to the repository.
  - Each successful command returns the matching v2 event with the spec 01 §7 payload keys.

- [ ] **Step 2–4:** run (`RUN 'pytest tests/unit/agent/services -q'`) → FAIL → implement → PASS.
  Map `GraphError.code`: `NOT_FOUND`→`NOT_FOUND`, `CONFLICT`→`CONFLICT`, else `GRAPH`.

- [ ] **Step 5: Commit** `feat(agent): ProposalService for the proposal life cycle`

---

### Task 6: `AgentLLM` protocol and `OpenAICompatibleLLM`

**Files:**
- Modify: `src/mathtutor/llm/protocol.py` (add v2 types; keep v1 ones)
- Create: `src/mathtutor/llm/openai_compatible.py`, `src/mathtutor/llm/rate_limit.py`
- Test: `tests/unit/llm/test_openai_compatible.py`, `tests/unit/llm/test_rate_limit.py`

**Interfaces:**
- Produces (spec 03 §A1.5): `LLMContentBlock`, `ToolSpec`, `ModelCapabilities{tools, json_schema, vision, context_tokens}`,
  `ToolCall{id, name, input: dict[str, Any]}`, `LLMUsage{input_tokens|None, output_tokens|None}`,
  `LLMMessage{role: Literal["system","user","assistant","tool"], content: str, tool_calls: list[ToolCall] = [], tool_call_id: str | None = None}`,
  `ConversationStreamEvent`, `LLMError` reused with codes `UNAVAILABLE`, `TRUNCATED`, `REFUSED`, `RATE_LIMITED`,
  `INVALID_OUTPUT`, `NOT_CONFIGURED`; `AgentLLM` Protocol with `capabilities`, `stream_turn`, `generate_structured`.
  - Deviation to note: `stream_turn` emits `tool_call` events whose `input` is the **raw parsed JSON**
    (`dict`); validation against each tool's Pydantic model happens in the tools node (Task 11), which owns
    the models. Unparseable JSON → `ToolCall.input == {"__invalid_json__": "<raw>"}`.
- `TokenBucket(rpm: int, monotonic: Callable[[], float], sleep: Callable[[float], Awaitable[None]])` with `async acquire() -> None`.
- `OpenAICompatibleLLM(*, provider: Literal["nvidia","lmstudio"], base_url: str, api_key: str, model: str, rpm: int | None, capabilities: ModelCapabilities, http_client: httpx.AsyncClient | None = None)`.
  `AsyncOpenAI(max_retries=0)`; the adapter does its own retries.

- [ ] **Step 1: Write the failing tests** (`respx` mocking `/chat/completions` with SSE bodies):
  - streamed text → `text_delta` events in order then `message_end` with usage;
  - two streamed tool calls split across chunks by `index` → two `tool_call` events with merged arguments;
  - invalid JSON arguments → `ToolCall.input == {"__invalid_json__": ...}`;
  - `finish_reason="length"` → `error` event `TRUNCATED`; `content_filter` → `REFUSED`;
  - 429 with `Retry-After: 2` then 200 → success, injected `sleep` called with 2; four 429s → `RATE_LIMITED`;
  - connection error ×4 → `UNAVAILABLE` (Spanish message names the provider);
  - `generate_structured` with `json_schema=True` sends `response_format.type == "json_schema"`; with
    `json_schema=False` puts the schema in the system prompt; invalid output twice then valid → success with
    the validation error included in the retry message; three invalid → `INVALID_OUTPUT`;
  - `TokenBucket(40)`: 41st acquire within one fake minute sleeps ≈1.5 s; `rpm=None` never sleeps.

- [ ] **Step 2–4:** run (`RUN 'pytest tests/unit/llm -q'`) → FAIL → implement → PASS.

- [ ] **Step 5: Commit** `feat(llm): OpenAI-compatible adapter for NVIDIA and LM Studio`

---

### Task 7: Capability probe, `AgentLLMFactory`, fake LLM and `mathtutor llm` CLI

**Files:**
- Create: `src/mathtutor/llm/capabilities.py`, `src/mathtutor/llm/agent_factory.py`, `src/mathtutor/llm/fake.py`,
  `tests/fakes/llm.py` (re-exports `FakeAgentLLM`)
- Modify: `src/mathtutor/cli/commands.py`
- Test: `tests/unit/llm/test_capabilities.py`, `tests/unit/llm/test_agent_factory.py`, `tests/unit/llm/test_fake.py`

**Interfaces:**
- `async def probe_capabilities(llm: OpenAICompatibleLLM, context_tokens: int) -> ModelCapabilities` — the three
  probes of spec 03 §A1.2 (the vision probe sends a small committed PNG asset, `llm/assets/probe_7.png`, showing the digit 7, and
  passes if the answer contains "7"; package it as data in `pyproject.toml`).
- `ModelRef{provider, model}`; `class AgentLLMFactory` (spec 03 §A1.5 + §A12):
  `__init__(settings: Settings, http_client: httpx.AsyncClient | None = None)`;
  `for_role(role: Literal["chat","vision"]) -> AgentLLM`; `with_models(*, chat: ModelRef | None = None, vision: ModelRef | None = None) -> AgentLLMFactory`;
  `async def probe(role) -> Result[ModelCapabilities, LLMError]`. Adapters are cached per `(provider, model)`;
  capabilities are probed lazily on first use (guarded by an `asyncio.Lock`) and cached on the factory.
  No model configured → an adapter whose every call yields `LLMError(code="NOT_CONFIGURED", message="Elige un modelo en Ajustes…")`.
  `settings.llm_override = "fake:<path>"` → `FakeAgentLLM.from_script(path)`, allowed only when
  `app_env == "test"` (otherwise `for_role` raises at startup: a configuration bug, not control flow).
- `FakeAgentLLM` exactly as spec 04 §A2.2 (`script_turns`, `script_structured(BaseModel | LLMError)`,
  `fail_with`, `calls`), plus `from_script(path)` reading `{"turns": [...], "structured": [...]}`.
- CLI: `mathtutor llm models` (lists `GET /models` of the configured provider) and
  `mathtutor llm probe [--provider nvidia|lmstudio] [--model ID]` (prints the four capability values).

- [ ] **Step 1: Write the failing tests**: probe results for tool/no-tool, schema/no-schema, vision/no-vision
  responses (`respx`); factory caching, `with_models` does not mutate the original, override refused outside
  `test`, `NOT_CONFIGURED` path; fake emits 5-character `text_delta`s, replays tool calls, records calls.

- [ ] **Step 2–4:** run → FAIL → implement → PASS. Manually: `RUN 'mathtutor llm probe --provider lmstudio'`
  with LM Studio open (not part of the automated suite).

- [ ] **Step 5: Commit** `feat(llm): capability probe, agent LLM factory, fake LLM and llm CLI`

---

### Task 8: v2 prompt templates and `BriefingBuilder`

**Files:**
- Create: `src/mathtutor/agent/prompts/v2/conversation/system.j2`, `.../v2/briefing/v1.j2`,
  `.../v2/briefing/flat_log.j2`, `src/mathtutor/agent/prompts/templates_v2.py`,
  `src/mathtutor/agent/conversation/__init__.py`, `src/mathtutor/agent/conversation/briefing.py`
- Test: `tests/unit/agent/conversation/test_briefing.py`, `tests/unit/agent/conversation/test_system_prompt.py`

**Interfaces:**
- `PromptTemplatesV2(base: Path = <package>/agent/prompts/v2)` with `render(name: str, **ctx) -> str`
  (`StrictUndefined`). Separate from v1 `PromptRegistry` because that registry resolves the highest `v*`
  directory and would pick up v2 files.
- `count_tokens(text: str) -> int` (`tiktoken.get_encoding("o200k_base")`, encoder created once per
  `BriefingBuilder`, not at module level).
- `class BriefingBuilder`: `__init__(memory: MemoryRepository, templates: PromptTemplatesV2, variant: Literal["grafo","log_plano"], alumna_id: str = ALUMNA_ID, max_tokens: int = 1500)`;
  `async def build(self, pendientes: list[Propuesta]) -> Result[str, GraphError]`.
  - `grafo`: `estado_alumna` + `vecindario` of the focus concepts = concepts of `pendientes` ∪ concepts of the
    3 most recent approved observations (max 3 focus concepts); prerequisites with level < 0.7 are marked.
  - `log_plano`: levels list + approved observations newest-first, nothing else.
  - Pending proposals go in their own block headed `Pendiente de aprobación` (both variants).
  - Over budget → re-render with fewer observations, then fewer documents, then fewer focus concepts, until
    ≤ `max_tokens`.
- `system.j2` receives `briefing`, `fecha`, `herramientas_disponibles` and must state (Spanish): the role
  (copilot of the tutor, who is the only user); never calculate or claim mathematical results itself (P1);
  memory changes only through `proponer_*` tools and they are proposals until the tutor approves them;
  search concepts/patterns before proposing and reuse existing patterns; propose an initial estimate when a
  concept has no level; Spanish EvAU notation; document generation is not available yet in this version.

- [ ] **Step 1: Write the failing tests**: big example state (`tests/fixtures/alumna_grande.json`, 30 observations)
  → `count_tokens(briefing) <= 1500` for both variants; a pending proposal's text appears only under the
  pending block; reverted observations never appear; `log_plano` contains no prerequisite section; system prompt
  renders with a briefing and contains the substrings `"propuesta"`, `"SymPy"`, `"no está disponible"`.

- [ ] **Step 2–4:** run → FAIL → implement → PASS.

- [ ] **Step 5: Commit** `feat(agent): v2 prompts and graph/flat-log briefing builder`

---

### Task 9: Conversation events and `EventBus`

**Files:**
- Create: `src/mathtutor/agent/conversation/events.py`
- Test: `tests/unit/agent/conversation/test_event_bus.py`

**Interfaces:**
- `WsEvent` exactly as spec 03 §A11 plus `"llm.unavailable"` in the type Literal.
- `class EventBus`: `subscribe(conversacion_id: str | None) -> AbstractAsyncContextManager[AsyncIterator[WsEvent]]`
  (`None` = all conversations); `publish(event: WsEvent) -> None` (non-blocking; per-subscriber
  `asyncio.Queue(maxsize=1000)`, drops oldest on overflow and logs it); `publish_memory_updated(clock: Clock) -> None`
  (to every subscriber, `conversacion_id="*"`, `turn_id=""`).

- [ ] **Step 1–4:** tests: subscriber only receives its conversation's events plus `memory.updated`; unsubscribing on
  context exit; overflow drops oldest → FAIL → implement → PASS.

- [ ] **Step 5: Commit** `feat(agent): typed conversation events and in-process event bus`

---

### Task 10: Agent tools (spec 03 §A8 subset)

**Files:**
- Create: `src/mathtutor/agent/conversation/tools.py`
- Test: `tests/unit/agent/conversation/test_tools.py`

**Interfaces:**
- `ToolFailure{code: str, message: str}`; `ToolContext{conversacion_id: str, texto_origen: str}`;
  `ToolOutcome{ok: bool, data: dict[str, Any], propuesta_id: str | None}`.
- `@dataclass(frozen=True) class ToolDefinition: name: str; description: str; etiqueta: str; input_model: type[BaseModel]; handler: Callable[[BaseModel, ToolContext], Awaitable[Result[BaseModel, ToolFailure]]]`
- `build_tools(memory: MemoryRepository, proposals: ProposalService, alumna_id: str = ALUMNA_ID) -> list[ToolDefinition]`
  with, in this order: `estado_alumna` (`{}`), `buscar_concepto` (`{texto}`), `vecindario_concepto` (`{codigo}`),
  `historial_observaciones` (`{codigo?, desde?, limite=20}`), `buscar_patrones` (`{texto?, concepto?}`),
  `proponer_observacion`, `proponer_estado_curricular`, `proponer_patron` (inputs from Task 5).
  Spanish `etiqueta`s, e.g. `"Consultando memoria…"`, `"Creando propuesta…"`.
- `to_tool_specs(defs: list[ToolDefinition]) -> list[ToolSpec]` (`input_model.model_json_schema()`; every object
  schema has `additionalProperties: false`; no free-key maps, spec 03 §A8).
- `async def run_tool(defs: Mapping[str, ToolDefinition], call: ToolCall, ctx: ToolContext) -> ToolOutcome` —
  unknown tool / `__invalid_json__` / Pydantic validation error → `ok=False` with a Spanish message listing the
  wrong fields; handler `Failure` → `ok=False` with its message; success → `data = output.model_dump(mode="json")`.

- [ ] **Step 1: Write the failing tests** (fake repository from Task 5):
  - `test_tool_specs_are_strict` (every schema, recursively, has `additionalProperties: false`);
  - `test_proponer_observacion_rejects_missing_estimate_and_unknown_codes` (Review Focus 4: three calls → three
    `ok=False`, repository has zero proposals);
  - `test_proponer_observacion_success_returns_propuesta_id`;
  - `test_invalid_arguments_message_names_fields`;
  - `test_buscar_concepto_returns_max_5`.

- [ ] **Step 2–4:** run → FAIL → implement → PASS.

- [ ] **Step 5: Commit** `feat(agent): conversation tools with strict contracts`

---

### Task 11: `ConversationGraph` and runtime

**Files:**
- Create: `src/mathtutor/agent/conversation/graph.py`, `src/mathtutor/agent/conversation/messages.py`,
  `src/mathtutor/agent/conversation/runtime.py`
- Test: `tests/contract/agent/test_conversation_graph.py`

**Interfaces:**
- `ConversationState` = spec 02 §A2.1 plus `error: str | None` (set by `reason` on `LLMError`, routes to END;
  the service turns it into `turn.failed`) and `turn_id: str`.
- `MAX_TOOL_CALLS_PER_TURN = 8`.
- `def build_conversation_graph(*, llm_factory: AgentLLMFactory, tools: list[ToolDefinition], briefing: BriefingBuilder, memory: MemoryRepository, templates: PromptTemplatesV2, clock: Clock, temperature: float) -> StateGraph`
  - `build_context`: resets `tool_calls_turno`, `error`; loads this conversation's pending proposals
    (`list_propuestas(pendiente, conversacion_id)`), builds the briefing.
  - `reason`: renders `system.j2`, converts messages with `to_llm_messages`, calls
    `llm_factory.for_role("chat").stream_turn(...)` with `tools=[]` once `tool_calls_turno >= 8`; forwards each
    `text_delta` through `langgraph.config.get_stream_writer()` as a `message.delta` payload; returns one
    `AIMessage` (text + `tool_calls`), with `additional_kwargs["created_at"]`.
  - `tools`: for each call emits `tool.started`, `run_tool(...)`, `tool.finished`, and `proposal.created`
    (with the proposal as JSON) when `propuesta_id` is set; appends `ToolMessage(content=json.dumps(data|error))`;
    increments `tool_calls_turno` per call; `texto_origen` = content of the last `HumanMessage`.
  - Edges: START→build_context→reason; reason→tools if the last AIMessage has tool calls and no `error`,
    else END; tools→reason.
- `messages.py`: `to_llm_messages(messages: Sequence[AnyMessage]) -> list[LLMMessage]`.
- `runtime.py`: `ConversationRuntime{graph: CompiledStateGraph, checkpointer}` and
  `open_conversation_runtime(*, checkpoint_path: Path, **graph_deps) -> AbstractAsyncContextManager[ConversationRuntime]`
  (`AsyncSqliteSaver` on its own SQLite file, like v1 `open_agent_runtime`; creates parent dirs).

- [ ] **Step 1: Write the failing tests** (`InMemorySaver`, `FakeAgentLLM`, fake repository):
  - text-only turn → one AIMessage, custom stream yields `message.delta` chunks;
  - turn with `buscar_concepto` then `proponer_observacion` then text → proposal in the repository, events in order
    `tool.started, tool.finished, tool.started, proposal.created, tool.finished, message.delta…`;
  - 9 scripted tool calls → the 9th `reason` call receives `tools == []` (check `fake.calls`);
  - `LLMError(UNAVAILABLE)` → state `error` set, graph ends, the HumanMessage is in the checkpoint;
  - second turn on the same thread sees the first turn's messages (checkpoint persistence) and the briefing lists
    the pending proposal.

- [ ] **Step 2–4:** `RUN 'pytest tests/contract/agent/test_conversation_graph.py -q'` → FAIL → implement → PASS.

- [ ] **Step 5: Commit** `feat(agent): ConversationGraph with tool loop and streaming`

---

### Task 12: `ConversationService`

**Files:**
- Create: `src/mathtutor/agent/conversation/service.py`
- Test: `tests/unit/agent/conversation/test_conversation_service.py`

**Interfaces:**
- `MensajeDTO{id, rol: Literal["tutor","asistente"], texto, created_at: datetime | None, propuestas: list[Propuesta]}`
- `class ConversationService`:
  `__init__(runtime: ConversationRuntime, memory: MemoryRepository, bus: EventBus, clock: Clock)`;
  `async crear(titulo: str | None) -> Result[Conversacion, ServiceError]`;
  `async listar(incluir_archivadas: bool) -> Result[list[Conversacion], ServiceError]`;
  `async editar(id, titulo: str | None, archivada: bool | None) -> Result[Conversacion, ServiceError]`;
  `async enviar(conversacion_id: str, texto: str) -> Result[str, ServiceError]` (returns `turn_id`; NOT_FOUND;
  CONFLICT if a turn of that conversation is running; empty text → INVALID);
  `async historial(conversacion_id) -> Result[list[MensajeDTO], ServiceError]` (from `graph.aget_state`; tool
  messages are not listed, their proposals are attached to the next assistant message);
  `async esperar(conversacion_id) -> None` (await the running turn, for tests/CLI); `async aclose() -> None`.
- Behaviour: `enviar` starts an `asyncio.Task` running `graph.astream(..., stream_mode=["custom","values"])`
  with `thread_id = conversacion_id`; publishes `turn.started`, forwards custom payloads as `WsEvent`s,
  then `turn.finished` or `turn.failed` (`data={"mensaje": …}`; plus `llm.unavailable` with
  `alternativa="lmstudio"` when the provider is NVIDIA and the code is `UNAVAILABLE`/`RATE_LIMITED`);
  `touch_conversacion` at the end. Title: when the conversation has no title, the first message's first 60
  characters cut at a word boundary.

- [ ] **Step 1: Write the failing tests**: `test_second_message_during_turn_is_rejected` (Review Focus 3, fake LLM
  gated by an `asyncio.Event`); `test_llm_failure_emits_turn_failed_and_keeps_history` (Review Focus 5: first turn
  fails, `historial` still shows the tutor message, second turn succeeds); event order on the bus; title from the
  first message; history attaches the proposal to the assistant message.

- [ ] **Step 2–4:** run → FAIL → implement → PASS.

- [ ] **Step 5: Commit** `feat(agent): ConversationService running turns in the background`

---

### Task 13: API v2 (HTTP + WebSocket) and app wiring

**Files:**
- Create: `src/mathtutor/api/schemas/v2/{__init__,conversations,messages,proposals,student}.py`,
  `src/mathtutor/api/routes/v2/{__init__,conversations,proposals,student,ws}.py`
- Modify: `src/mathtutor/api/main.py`, `src/mathtutor/api/dependencies.py`,
  `tests/contract/api/test_correction_flow_api.py` (use `create_app(include_v1=True)`)
- Test: `tests/contract/api/v2/test_conversations_api.py`, `test_proposals_api.py`, `test_ws.py`

**Interfaces:**
- Routes (spec 05 §14.1, phase-2 subset): `GET/POST /api/v2/conversations`, `PATCH /api/v2/conversations/{id}`
  (`{titulo?, archivada?}`), `GET /api/v2/conversations/{id}/messages`, `POST /api/v2/conversations/{id}/messages`
  (`{texto}` → `202 {turn_id}`), `GET /api/v2/proposals?status=pending|approved|discarded|reverted&conversation_id=`,
  `POST /api/v2/proposals/{id}/approve` (optional body = `EdicionPropuesta`), `/discard`, `/revert`,
  `GET /api/v2/student/status` → `EstadoLinea` (Task 2) via `MemoryRepository.get_estado_linea`;
  WebSocket `GET /ws/v2/conversations/{id}` streaming `WsEvent` JSON.
- Status mapping: `NOT_FOUND`→404, `CONFLICT`→409, `INVALID`→422 (body `{code, message, codigos}`), `GRAPH`→503.
  Successful approve/discard/revert publish `memory.updated`.
- `create_app(*, include_v1: bool = False) -> FastAPI`; lifespan: Neo4j driver → `apply_migrations` →
  `Neo4jMemoryRepository`, `AgentLLMFactory`, `PromptTemplatesV2`, `BriefingBuilder(settings.briefing_variant)`,
  `ProposalService`, `EventBus`, `open_conversation_runtime(checkpoint_path=…)`, `ConversationService` — all in
  `app.state`; the v1 agent runtime and v1 routers only when `include_v1`. `app = create_app()` stays.
- Dependencies: `get_conversation_service`, `get_proposal_service`, `get_memory_repository`, `get_event_bus`.

- [ ] **Step 1: Write the failing tests** (`TestClient`, dependencies overridden with fake repository, fake LLM,
  `InMemorySaver`): every route's success and error codes; `extra="forbid"` → 422 on unknown fields; WS client
  receives `turn.started … turn.finished` for a scripted turn and `memory.updated` after an approve; v1 contract
  test passes with `include_v1=True` and v1 routes are absent from `create_app()`.

- [ ] **Step 2–4:** run `RUN 'pytest tests/contract/api -q'` → FAIL → implement → PASS.

- [ ] **Step 5: Commit** `feat(api): v2 conversation, proposal and student endpoints with WebSocket events`

---

### Task 14: `mathtutor chat`, end-to-end integration, docs

**Files:**
- Modify: `src/mathtutor/cli/commands.py`, `AGENTS.md` (§5 commands, §7 `.env.example` block), `.env.example`,
  `MEMORY.md`, `specs/01-domain-and-graph-schema.md` §10.1 and `specs/02-agent-architecture-and-workflows.md` §A8
  (tick what this phase completed)
- Test: `tests/integration/test_conversation_flow_neo4j.py`

**Interfaces:**
- `mathtutor chat [--conversacion ID]`: in-process (same wiring as the lifespan, via a shared
  `build_v2_services(settings) -> AbstractAsyncContextManager[V2Services]` extracted from `api/main.py` in this
  task); streams deltas with `typer.echo(..., nl=False)`; shows created proposals with ids;
  commands `/aprobar <id>`, `/descartar <id>`, `/revertir <id>`, `/pendientes`, `/salir`.

- [ ] **Step 1: Write the failing integration tests** (Neo4j testcontainer + `FakeAgentLLM` + SQLite checkpointer in
  `tmp_path`; spec 04 §A4 items 1, 2 and 7):
  - approve observation proposal → `Observacion`, `CambioDominio`, new level; revert → previous level;
  - approve `patron` proposal → pattern exists; revert while an Observacion uses it → 409;
  - two-turn conversation: the second turn's system prompt (from `fake.calls`) contains the proposal approved after
    the first turn in the approved-memory part, not in the pending block.

- [ ] **Step 2–4:** `RUN 'pytest -m integration tests/integration/test_conversation_flow_neo4j.py -q'` → FAIL →
  implement `chat` + `build_v2_services` → PASS. Then the full check (`verify.sh`) and
  `RUN 'pytest -m integration tests/integration -q'` → all green. Manual smoke with LM Studio:
  `RUN 'mathtutor chat'`, write "mi alumna se ha liado con la regla de la cadena", approve the proposal.

- [ ] **Step 5: Commit** `feat(cli): mathtutor chat` and `docs(infra): phase 2 status in MEMORY.md and AGENTS.md`
  (two commits).
