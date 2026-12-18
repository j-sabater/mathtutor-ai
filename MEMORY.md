# MEMORY.md — Memoria de Trabajo del Agente CLI

> **Actualiza este archivo al terminar cada tarea** (ver `AGENTS.md` sección "Forma de trabajar y Memoria").

---

## Fase 2 — Núcleo conversacional (2026-12-18, rama `feat/v2-conversational-core`)

### Completado
- [x] Capa LLM v2 (`AgentLLM`, NVIDIA / LM Studio, `FakeAgentLLM`, `mathtutor llm models|probe`).
- [x] Memoria v2 en Neo4j (migración V2.0.0, `Neo4jMemoryRepository`) y `ProposalService` (aprobar / descartar / revertir).
- [x] `ConversationGraph` con checkpointer SQLite, herramientas, briefing (`grafo` / `log_plano`) y `ConversationService` + `EventBus`.
- [x] API v2: conversaciones, propuestas, alumna y WebSocket de eventos.
- [x] `build_v2_services(settings)` en `agent/wiring.py`: lo comparten el lifespan de FastAPI y la CLI (no importa FastAPI). Abre su propio driver Neo4j, migra, abre el runtime y cierra en orden turnos → runtime → driver.
- [x] `mathtutor chat [--conversacion ID]` (`cli/chat.py`): streaming por el `EventBus`, `/aprobar`, `/descartar`, `/revertir`, `/pendientes`, `/salir`.
- [x] Integración conversación → propuesta → aprobar/revertir contra Neo4j testcontainer (`tests/integration/test_conversation_flow_neo4j.py`; spec 04 §A4 escenarios 1, 2 y 7).
- [x] Revisión final de la rama y oleada de correcciones; `verify.sh`: 498 passed, 4 skipped, ruff/format/mypy limpios.
- [x] Prueba manual con proveedor real (NVIDIA, 2026-12-18): `llm probe`, `migrate` (V2.0.0 aplicada) y `chat` contra Neo4j de `make up`. Ante "mi alumna confunde la regla de la cadena en DER-02" el agente consultó la memoria y el currículo, señaló que la cadena es DER-03, y propuso una observación, unas estimaciones y un patrón nuevo, preguntando antes de lanzarlos. Los esquemas estrictos de herramientas los aceptó el proveedor.

### Decisiones
- `build_v2_services` acepta `llm_factory` opcional para que los tests inspeccionen las llamadas del `FakeAgentLLM`.
- El lifespan ya no usa `init_neo4j` (singleton de `graph/session.py`): lo usan los comandos CLI `check-db` y `seed`/`migrate`, y las dependencias v1 lo abren a demanda; con `include_v1` el lifespan llama a `close_neo4j` al cerrar, tras los servicios v2.
- El briefing se construye una vez al inicio de cada turno: una propuesta creada durante el turno aparece en el briefing del siguiente.
- Aprobar reaplica el paso RV-07 sobre el nivel real si otra aprobación lo cambió desde que se creó la propuesta (`nivel_a_aplicar`, bloqueo del `User`); los niveles editados se respetan (spec 01 §4.8).
- Modelo de chat por defecto para NVIDIA: `LLM_MODEL_CHAT=qwen/qwen4-35b-a3b` (`llm probe`: tools sí, json_schema no, 32k). Plan B: `nvidia/nemotron-3.5-lightning-30b-a3b` (tools sí). `moonshotai/kimi-k3.1-pro` no sirve para el chat (tools no). `z-ai/glm-5.3-flash` dio 504 (servidor saturado), sin probar. La comparación seria queda para el experimento de spec 04 §A5.
- Revertir una propuesta de patrón da `CONFLICT` mientras exista una `Observacion` que lo referencie, también revertida (regla explícita en spec 01 §4.9; test `test_pattern_revert_conflicts_even_after_observation_reverted`).

### Deuda técnica / pendiente
1. Spec 03 §A1.4 (registro de uso del LLM en SQLite) aplazado a la fase 3.
2. Los `.env` existentes con `LLM_PROVIDER=anthropic` deben renombrarlo a `V1_LLM_PROVIDER`.
3. El cierre del WebSocket con 4404 antes de `accept` lo ven los clientes reales como HTTP 403 (a resolver en la UI de la fase 3).
4. La prueba manual con LM Studio (`mathtutor chat`) no se ha ejecutado (con NVIDIA sí, ver Completado).
5. Las propuestas de un turno fallido se asocian a la siguiente respuesta del asistente.
6. `mathtutor chat` muestra logs de depuración en la consola (`Using selector: EpollSelector`, peticiones httpx, `executing functools.partial(... sqlite3 cursor ...)` de aiosqlite) mezclados con la respuesta: subir esos loggers a WARNING en la CLI.
7. Ejecutar la CLI desde el worktree exige `PYTHONPATH=src python -m mathtutor.cli.commands ...` (el `.venv` compartido apunta al checkout principal; no hay `mathtutor/cli/__main__.py`, y `-m` da un `RuntimeWarning` inofensivo).
8. `make up` necesita Docker Desktop abierto en Windows (integración WSL); `docker/docker-compose.yml` lleva el atributo `version` obsoleto (aviso).

### Próximos pasos
1. Fase 3: UI web (spec 05), generación de documentos (A5/A6) y registro de uso del LLM.
2. Ejecutar la prueba manual con LM Studio; completar el flujo `/aprobar` con NVIDIA.
3. Decidir la integración de la rama (merge en `docs/spec05-web-ui`, PR o mantener).

---

## 🚀 Versión funcional mínima (2026-12-17, rama `feat/agent-api-wiring`)

### ✅ Completado
- [x] Seed curricular verificado con SymPy: 16 conceptos, 18 prerrequisitos, 10 ejercicios EvAU (`graph/seed.py`, `mathtutor seed`).
- [x] Workflow LangGraph conectado a la API. `lifespan` → `open_agent_runtime` (checkpointer SQLite) → `app.state.agent_runtime`.
  - `POST /api/ingest` arranca el flujo y se para antes de `review_ocr`.
  - `POST /api/intentos/{id}/review` reanuda el flujo.
  - `GET /api/workflows/{id}/status` y `GET /api/intentos/{id}/correction` devuelven el estado real.
  - `trace_id` = `thread_id` = `intento_id`.
- [x] `GET /api/progress/{alumna_id}` real: mastery, prerrequisitos < 0.7, top patrones 30d, racha 7d y siguiente recomendación.
- [x] Nodos sin ramas mock. La puntuación usa la escala 0–10. Sin LLM, la recomendación sale del banco de ejercicios.
- [x] Tests de integración con testcontainers (`tests/integration/`, neo4j:5.26-community; se saltan si no hay Docker). Se ejecutan con `pytest -m integration tests/integration`.

### 🧠 Decisiones
- Repositorios mediante `CypherExecutor` (`from_transaction` / `from_driver`). Nada de singletons en la capa de agente ni en la API.
- `Latex2SymPyTool._preprocess_latex` solo normaliza LaTeX → LaTeX. Antes traducía a sintaxis Python y rompía fracciones, límites e integrales.
- Dentro de una query `.cypher`, los comentarios van con `//`. `--` solo sirve para la cabecera `-- name:`.
- `pasos_solucion` se guarda como lista nativa de Neo4j. El mapper también acepta JSON (datos antiguos).
- `:PREREQUISITE_OF` va del **prerrequisito al dependiente**, `(LIM-01)-[:PREREQUISITE_OF]->(LIM-02)` (decisión del arquitecto, 2026-12-17). Se corrigieron el seed y los ejemplos de las specs 01 y 04. Las aristas del seed coinciden exactamente con `Concepto.prerequisitos_codigos`, y lo comprueba un test.

### 🐞 Deuda / pendiente
- UI: spec 05 pendiente, en la rama `docs/spec05-web-ui`.
- `websocket.py` y `notes.py` siguen siendo mock/TODO.
- `graph/session.py` mantiene un singleton de módulo (P4); lo usan el lifespan y la CLI.
- `GenerateRecommendationNode._verify_solution_with_sympy` casi siempre devuelve True (riesgo P1).
- No se aplica el timeout de SymPy.
- Los 4 tests de interrupt de `ReviewOCRNode` siguen saltados; ya podrían usar `InMemorySaver`.
- Para OCR real hacen falta pix2text (GPU) o claves de Mathpix.
- Duplicados: `OCRResult` y `_structure_steps`. `.env.example` tiene un modelo LLM desactualizado.

### ⏭️ Próximos pasos
1. Spec 05 (UI) en `docs/spec05-web-ui`.
2. Verificación real de soluciones en `GenerateRecommendationNode` y aplicación del timeout de SymPy.

---

## 📋 Estado Actual del Proyecto

### ✅ Completado (Baseline MVP - Spec 01)
- [x] Estructura base del repositorio (carpetas, pyproject.toml, Makefile, Docker)
- [x] **Dominio puro** (`src/mathtutor/domain/`):
  - Entidades: `Concepto`, `Ejercicio`, `Intento`, `PatronDeError`, `User`, `SesionEstudio`
  - Value Objects: `PasoMatematico`, `PatronErrorRef`, `MasterySnapshot`, `LatexString`, `OCRResult`, `StepValidation`, `ErrorClassification`, `GraphUpdateResult`
  - Eventos: `IntentoCreado`, `IntentoCorregido`, `MasteryActualizado`, `PatronErrorDetectado`, `EjercicioRecomendado`, `ApunteGenerado`
  - Reglas: RV-01 a RV-06 (`validate_prerequisite_dag`, `validate_test_weights_sum`, `validate_mastery_bounds`, `validate_latex_parseable`, `validate_ocr_confidence`, `validate_paso_sequencial`)
- [x] **Adaptador Neo4j** (`src/mathtutor/graph/`):
  - `GraphRepository` protocol + DTOs
  - Mappers entidad ↔ nodo
  - Session manager (driver, session, transaction)
  - Queries .cypher separadas por entidad (schema, conceptos, ejercicios, intentos, patrones, mastery, recommendations)
- [x] **Herramientas deterministas** (`src/mathtutor/agent/tools/`):
  - `SymPyToolProtocol` (8 operaciones atómicas)
  - `Latex2SymPyTool` implementation (latex2sympy2 + SymPy)
  - `ErrorClassifierEngine` + `DefaultErrorClassifierEngine` (reglas puras: chain rule, sign error, L'Hôpital, indeterminación, constante integración, simplificación, dominio)
- [x] **Capa LLM agnóstica** (`src/mathtutor/llm/`):
  - `LLMProtocol` + `ToolCallingLLM`
  - Adapters: Anthropic, OpenAI, Ollama
  - `LLMFactory` por config
- [x] **Pipeline OCR** (`src/mathtutor/ingestion/`):
  - `OCRStrategy` protocol
  - `Pix2TextStrategy` (local, GPU)
  - `MathpixStrategy` (fallback API)
  - `OCRPipeline` orquestador híbrido (local → fallback)
- [x] **API REST** (`src/mathtutor/api/`):
  - Schemas v1 (Pydantic frozen, extra=forbid)
  - Routes: ingest, review, correction, progress, notes, agent, websocket
  - Dependencies (DI para repos, LLM, OCR, SymPy, ErrorClassifier)
- [x] **Core & CLI**:
  - Config (Pydantic Settings), Logging (structlog), Exceptions
  - Typer CLI: version, config, check-db, seed, migrate
- [x] **Tests unitarios** (`tests/unit/`):
  - Entidades, reglas, value objects, error classifier
- [x] **Infra**: Docker, docker-compose, seed script, .env.example, README

### ✅ Completado (Spec 02 - Agent Architecture)
- [x] `AgentState` ya definido en `agent/state.py`
- [x] Nodos del grafo LangGraph implementados:
  - `IngestNode` - OCR pipeline + LaTeX structuring + validación RV-04
  - `ReviewOCRNode` - Human-in-the-loop interrupt (approve/correct LaTeX)
  - `CorrectNode` - SymPy validation paso a paso vs `ejercicio.pasos_solucion`
  - `ClassifyErrorsNode` - `DefaultErrorClassifierEngine` (7 reglas puras)
  - `UpdateGraphNode` - Saga pattern con compensación real (delete/unlink rollback)
  - `GenerateRecommendationNode` - Generate-validate-retry loop con LLM + SymPy
- [x] `build_main_graph()` + `build_main_graph_with_deps()` con `AsyncSqliteSaver` + `interrupt_before=["review_ocr"]`
- [x] Saga compensation real: `delete_intento`, `unlink_intento_error`, `unlink_recommendation`
- [x] Generate-validate-retry: LLM genera → SymPy valida (LaTeX parseable + solución correcta) → retry máx 3
- [x] Prompt management: `PromptRegistry` con Jinja2 versionado (`v1.0.0` + symlink `current`)
- [x] 4 plantillas: `generate_exercise.j2`, `explain_error.j2`, `correction_feedback.j2`, `generate_note.j2`

### ✅ Completado (Spec 03 - Tools & Contracts)
- [x] `GraphRepository` implementation real: `Neo4jRepositories` en `repositories_impl.py` (CRUD completo + delete/unlink)
- [x] `SymPyTool` integration completa en `CorrectNode` (comparación paso a paso con solución canónica)
- [x] OCR pipeline integration real en `IngestNode` (mock OCR pipeline con validación LaTeX)

### 🎯 Objetivos de Aprendizaje Actuales
1. **LangGraph**: StateGraph, interrupts, checkpointer, streaming
2. **Neo4j real**: Testcontainers para integration tests, transacciones, rollback
3. **Evals anti-alucinación**: Dataset EvAU, runners, métricas Precision/Recall/Hallucination
4. **Prompt engineering**: Jinja2 templates, versionado, A/B testing

---

## 🎯 Contexto de la Tarea Actual

> **Tarea**: Configurar repositorio GitHub público, crear README narrativo, MEMORY.md, actualizar AGENTS.md con sección de memoria, crear carpeta skills.

> **Spec activa**: Ninguna (setup inicial completado). Próxima: `specs/02-agent-architecture-and-workflows.md`

> **Último commit**: Baseline MVP - Domain module + infrastructure (Spec 01)

---

## 📝 Decisiones Técnicas Clave (para no repetir debates)

| Decisión | Razón | Spec/Regla |
|----------|-------|------------|
| `returns.Result` para operaciones fallibles | Sin exceptions en flujo controlado, tipado explícito | AGENTS.md P3, Spec 03 |
| `LatexString` valida con `sympy.parse_latex` | RV-04: LaTeX debe ser parseable por SymPy | Spec 01 §6 |
| `frozen=True` + `extra='forbid'` en todos los Pydantic | Inmutabilidad, detección temprana de typos | AGENTS.md 3.3, Spec 03 §1 |
| Cypher solo en `graph/queries/*.cypher` | Separación capas, testabilidad, migrabilidad | AGENTS.md P2 |
| `LLMProtocol` + `LLMFactory` | Agnosticismo proveedores, evals, costes | AGENTS.md P3, Spec 03 §4 |
| `structlog` + contextvars | Observabilidad unificada, correlación trazas | AGENTS.md P5 |
| Kahn's algorithm para validar DAG | RV-01: prerrequisitos sin ciclos | Spec 01 §5, `rules.py` |
| EWMA (α=0.3) para Mastery Level | RN-05: recálculo event-driven, suave | Spec 01 §4.4, `mastery.cypher` |
| Strategy Pattern para OCR | Local (GPU) → Fallback (API) configurable | Spec 03 §3.4-3.6 |
| ErrorClassifierEngine puro (sin LLM) | Determinista, 100% testeable, 0 alucinaciones | Spec 02 §3.4, Spec 03 §6 |

---

## 🐛 Issues Conocidos / Deuda Técnica

1. **SymPyTool timeout handling**: `timeout_seconds` configurado pero no enforceado con `asyncio.wait_for`.
2. **OCR local strategy**: `Pix2TextStrategy` requiere modelo descargado y GPU; fallback a CPU no testeado.
3. **LangGraph checkpointer**: `AsyncSqliteSaver` funciona con interrupts, pero cleanup de context manager pendiente.
4. **Testcontainers**: `tests/integration/` vacío. Necesario para `make test-int`.
5. **WebSocket streaming**: Endpoint `WS /api/ws/agent/{trace_id}` no implementado aún.
6. **Resume API**: Endpoint para reanudar tras `review_ocr` interrupt pendiente.

---

## 📚 Referencias Rápidas

| Archivo | Qué Contiene |
|---------|--------------|
| `AGENTS.md` | Reglas de proceso, convenciones, prohibiciones, workflow SDD |
| `specs/01-domain-and-graph-schema.md` | Ontología, grafo, reglas negocio, queries, VOs, eventos |
| `specs/02-agent-architecture-and-workflows.md` | LangGraph, nodos, workflows, compensaciones, streaming |
| `specs/03-tools-and-data-contracts.md` | Pydantic schemas, SymPyTool, LLMProtocol, OCRStrategy |
| `specs/04-testing-evals-and-infra.md` | Testing strategy, evals, Docker, CI/CD |
| `pyproject.toml` | Ruff, MyPy, Pytest, deps, scripts |
| `Makefile` | Comandos: install, up, test, lint, dev, seed, ci |
| `docker/docker-compose.yml` | Neo4j + Redis + API (dev) |
| `scripts/seed_graph.py` | Puebla BD con currículo Matemáticas II |

5. `mappers._parse_datetime` no reconoce `neo4j.time.DateTime` (lo que devuelve el driver para propiedades `datetime()`): devuelve `None` y `_require_datetime` lanza `ValueError`. Hay que convertir con `.to_native()`; afectará a los tests de integración.
6. Dos modelos `OCRResult` (`domain.value_objects` y `agent.state`) con los mismos campos; `IngestNode` convierte entre ellos. Unificar en uno.
7. `_structure_steps` está triplicado (`ingestion/pipeline.py`, `nodes/ingest.py`, `nodes/review_ocr.py`).

### ✅ mypy estricto completo restaurado (2026-12-17)

- `[tool.mypy]` vuelve a `disallow_any_unimported=true`, `no_implicit_reexport=true`, sin `ignore_missing_imports` global ni override `mathtutor.*`. El código de error del config original (`ignore-without-action`) no existe en mypy y lo rechaza; se usa `ignore-without-code`, que era la intención.
- Causa de la mayoría de errores: mypy resolvía `mathtutor` desde el paquete instalado (editable, sin `py.typed`). Arreglo: `mypy_path = "src"` + `src/mathtutor/py.typed` (incluido en `package-data`).
- `SymPyExpr: TypeAlias = Any` en `domain/value_objects.py`: SymPy 1.14 no publica tipos; alias explícito y único en lugar de `sp.Expr`.
- Overrides `ignore_missing_imports` nuevos solo para extras opcionales de terceros: `anthropic`, `openai`, `ollama`, `pix2text`.
- **Repositorios renombrados según spec 03 §5** (`get_concepto_by_codigo`, `get_ejercicio_with_conceptos`, `create_exercise`, `create_patron`, `delete_intento`, `create_sesion`…). Antes, siete protocolos compartían `create`/`get_by_id`/`delete`/`update`/`get_all`/`get_by_codigo` y en `Neo4jRepositories` cada definición pisaba la anterior (p. ej. `repo.create` era el de sesiones). Añadido `get_active_sesion` (faltaba).
- Bugs reales destapados y corregidos: `OCRPipeline` usaba `result.is_success()` (no existe en `returns`) y `strategy=` en vez de `strategy_used=`; `get_ejercicio_with_conceptos` devolvía `TestRelation` en vez de `TestRelationDTO`; `IngestResponse.estado` recibía `EstadoIntento.PENDIENTE` (fuera del `Literal` del contrato); `GenerateRecommendationNode`/`UpdateGraphNode` pasaban strings donde el repo espera enums; `LLMProtocol.stream` declarado como corrutina (spec 03 actualizada).
- Cero `# type: ignore` en `src/`.

---

## 🔄 Próximas Acciones (Prioridad)

1. **Implementar GraphRepositoryImpl** con queries Cypher reales
2. **Crear nodos LangGraph** según Spec 02 §3
3. **Conectar IngestNode → ReviewOCRNode → CorrectNode** con checkpointer
4. **Tests de integración** con Neo4j testcontainer
5. **Primera eval** anti-alucinación con dataset EvAU mínimo

---

*Última actualización: 2026-11-26 — Baseline MVP completado (Spec 01)*
---

## 🐳 Estado Docker / WSL (Sesión Actual)

> **Contexto**: Docker instalado en WSL2, usuario añadido al grupo `docker`, pero **requiere nueva sesión** para aplicar cambios de grupo.

### Próximo paso inmediato al reabrir terminal:
```bash
# 1. Verificar Docker funcionando
docker run --rm hello-world

# 2. Si OK, levantar infra
make up

# 3. Poblar BD
make seed

# 4. Iniciar API dev
make dev
```

### Comandos alternativos si persisten problemas de permisos:
```bash
# Temporal (solo sesión actual)
sudo chmod 666 /var/run/docker.sock

# O usar sudo directamente
sudo docker compose -f docker/docker-compose.yml up -d
```

---

*Última actualización: 2026-11-26 — Baseline MVP completado (Spec 01) | Docker WSL pendiente reinicio sesión*

---

## 🐳 Estado Docker / WSL (Sesión Actual) - RESUELTO ✅

> **Problemas resueltos**: 
> - Neo4j 6.x async API (usar `AsyncGraphDatabase` no `GraphDatabase`)
> - Pydantic v2 `with_info_plain_validator_function` signature change
> - `latex2sympy2.latex2sympy` function vs `Latex2Sympy` class
> - `returns.result` Success/Failure imports
> - Session/Transaction close() await patterns

### Próximo paso inmediato al reabrir terminal:
```bash
# 1. Verificar Docker funcionando
docker run --rm hello-world

# 2. Levantar infra
make up

# 3. Poblar BD (ya seed, pero por si acaso)
make seed

# 4. Iniciar API dev
make dev
```

---

## 📊 Estado Actual Verificado (2026-11-27)

| Componente | Estado |
|------------|--------|
| **API Health** | ✅ `{"status":"ok","version":"0.1.0"}` |
| **Swagger UI** | ✅ http://localhost:8000/docs |
| **Neo4j** | ✅ Conectado, 16 conceptos, 18 prerrequisitos, 1 usuario |
| **Seed Graph** | ✅ Completado sin warnings |
| **CLI** | ✅ `check-db`, `seed`, `config`, `version`, `migrate` |
| **SymPy Tool** | ✅ Parse, Diff, Equals funcionando |
| **Error Classifier** | ✅ Chain rule, Sign error detectados |
| **LangGraph Workflow** | ✅ 6 nodos + AsyncSqliteSaver + interrupt review_ocr |
| **Prompt Registry** | ✅ Jinja2 versionado (v1.0.0 + current symlink) |
| **Saga Compensation** | ✅ delete_intento, unlink_intento_error, unlink_recommendation |
| **LLM Integration** | ✅ GenerateRecommendationNode con LLMProtocol real |

---

## 🎯 Próximos Pasos (Spec 02 Completion & Spec 04)

- [x] **Tests unitarios** (`tests/unit/agent/nodes/`): los 6 nodos con mocks (4 tests de interrupt de `ReviewOCRNode` skip: requieren checkpointer real)
- [x] **Tests de contrato** (`tests/contract/agent/`): transiciones de `AgentState`
- [x] Pase de calidad: `ruff format` + modernización de tipos (`X | None`, `datetime.now(UTC)`), `StepValidation`/`ErrorClassification`/`GraphUpdateResult` movidos de `agent/state.py` a `domain/value_objects.py`
- [x] Verificado 2026-12-17: `ruff check --select=E,F,W,I,UP,B,C4` limpio, `ruff format --check` limpio, `mypy --strict src/` limpio, 118 passed / 4 skipped
1. **WebSocket streaming**: `WS /api/ws/agent/{trace_id}` + `StreamChunk` emission
2. **Resume API**: POST endpoint para reanudar tras `review_ocr` interrupt
3. **Integration tests** (`tests/integration/`): testcontainers Neo4j + LLM mock (+ los 4 tests de interrupt hoy en skip)
4. **Evals anti-alucinación**: Dataset EvAU mínimo + runners Precision/Recall/Hallucination

---

## 📝 Decisiones Técnicas Recientes

| Decisión | Archivo | Razón |
|----------|---------|-------|
| `AsyncGraphDatabase.driver` en lugar de `GraphDatabase.driver` | `session.py` | Neo4j 6.x usa driver async nativo |
| `await session.run()` y `await tx.run()` | `session.py` | Neo4j 6.x coroutines |
| `await session.close()` y `await driver.close()` | `session.py` | Neo4j 6.x async close |
| `latex2sympy2.latex2sympy()` function | `sympy_tool.py` | API cambió de clase a función |
| `with_info_plain_validator_function(cls._validate, serialization=...)` | `value_objects.py` | Pydantic v2 keyword-only args |
| `from returns.result import Success, Failure` | `error_classifier.py` | API correcta de returns |

---

## 🧰 Skill del entorno (2026-12-17)

- Creada `skills/dev-env-wsl/` (registrada en `AGENTS.md` §11.3): el `.venv` es de WSL, cómo lanzar las herramientas, worktrees (`.venv` compartido, `PYTHONPATH=src`, git de WSL no sirve en worktrees) y trampas conocidas.
- `scripts/verify.sh`: ruff check + ruff format --check + mypy --strict + pytest unit/contract, con resumen final. Probado en checkout principal y en worktree.
- `.gitattributes` con `* text=auto eol=lf`: `core.autocrlf=true` dejaba copias de trabajo en CRLF y `ruff format --check` fallaba en ~34 ficheros sin cambios reales.

## 🐛 Deuda Técnica Nueva (2026-12-17)

1. **`asyncio_mode` cambiado de `auto` a `strict`**: los tests async necesitan `@pytest.mark.asyncio` explícito.
2. **Symlink de prompts**: `versions/current` era un directorio con un symlink en bucle (`current/v1.0.0 -> v1.0.0`) que rompía `git diff`/`git add`. Ahora es symlink `current -> v1.0.0` (en Windows con `core.symlinks=false` se materializa como fichero de texto; `PromptRegistry` cae al fallback de versión más alta).
3. `TestRelationDTO` en `graph/repositories.py` provoca `PytestCollectionWarning` al importarse en tests (nombre empieza por `Test`).
4. `import-heading` de isort eliminado de la config de Ruff (claves inválidas); ajustes de lint movidos a `[tool.ruff.lint]`.
5. `mappers._parse_datetime` no reconoce `neo4j.time.DateTime` (lo que devuelve el driver para propiedades `datetime()`): devuelve `None` y `_require_datetime` lanza `ValueError`. Hay que convertir con `.to_native()`; afectará a los tests de integración.
6. Dos modelos `OCRResult` (`domain.value_objects` y `agent.state`) con los mismos campos; `IngestNode` convierte entre ellos. Unificar en uno.
7. `_structure_steps` está triplicado (`ingestion/pipeline.py`, `nodes/ingest.py`, `nodes/review_ocr.py`).

### ✅ mypy estricto completo restaurado (2026-12-17)

- `[tool.mypy]` vuelve a `disallow_any_unimported=true`, `no_implicit_reexport=true`, sin `ignore_missing_imports` global ni override `mathtutor.*`. El código de error del config original (`ignore-without-action`) no existe en mypy y lo rechaza; se usa `ignore-without-code`, que era la intención.
- Causa de la mayoría de errores: mypy resolvía `mathtutor` desde el paquete instalado (editable, sin `py.typed`). Arreglo: `mypy_path = "src"` + `src/mathtutor/py.typed` (incluido en `package-data`).
- `SymPyExpr: TypeAlias = Any` en `domain/value_objects.py`: SymPy 1.14 no publica tipos; alias explícito y único en lugar de `sp.Expr`.
- Overrides `ignore_missing_imports` nuevos solo para extras opcionales de terceros: `anthropic`, `openai`, `ollama`, `pix2text`.
- **Repositorios renombrados según spec 03 §5** (`get_concepto_by_codigo`, `get_ejercicio_with_conceptos`, `create_exercise`, `create_patron`, `delete_intento`, `create_sesion`…). Antes, siete protocolos compartían `create`/`get_by_id`/`delete`/`update`/`get_all`/`get_by_codigo` y en `Neo4jRepositories` cada definición pisaba la anterior (p. ej. `repo.create` era el de sesiones). Añadido `get_active_sesion` (faltaba).
- Bugs reales destapados y corregidos: `OCRPipeline` usaba `result.is_success()` (no existe en `returns`) y `strategy=` en vez de `strategy_used=`; `get_ejercicio_with_conceptos` devolvía `TestRelation` en vez de `TestRelationDTO`; `IngestResponse.estado` recibía `EstadoIntento.PENDIENTE` (fuera del `Literal` del contrato); `GenerateRecommendationNode`/`UpdateGraphNode` pasaban strings donde el repo espera enums; `LLMProtocol.stream` declarado como corrutina (spec 03 actualizada).
- Cero `# type: ignore` en `src/`.

---

## 🔄 Próximas Acciones (Prioridad)

1. Resume API + WebSocket streaming (Spec 02)
2. Integration tests con testcontainers + evals anti-alucinación (Spec 04)

---

*Última actualización: 2026-12-17 — mypy estricto completo restaurado (flags originales, 0 errores)*
