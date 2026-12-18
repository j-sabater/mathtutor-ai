# MEMORY.md — Memoria de Trabajo del Agente CLI

> **Actualiza este archivo al terminar cada tarea** (ver `AGENTS.md` sección "Forma de trabajar y Memoria").

---

## Fase 2.1 — Retirada del flujo v1 (2026-12-18, rama `chore/remove-v1-pipeline`)

### Completado
- [x] Evaluado el PR #1 (`feat/spec2-agent-architecture`): sus 6 commits ya están dentro del PR #2, así que no aporta nada propio. Decisión del arquitecto: borrar el flujo v1 foto → OCR → corrección entero ("si sirve sirve y si no a la basura").
- [x] Borrado: `agent/nodes`, `agent/workflows`, `agent/state.py`, `ErrorClassifier`, `PromptRegistry` y prompts v1, `ingestion/`, rutas y esquemas API v1, adaptadores LLM v1 (`LLMProtocol`, `LLMFactory`, Anthropic/OpenAI/Ollama), `repositories_impl.py`, queries Cypher de intentos/sesiones/patrones/recomendaciones, `core/exceptions.py`, `docker/Dockerfile`, Redis del compose, extras de pyproject (anthropic, ollama, ocr-*, langgraph) y sus tests.
- [x] Conservado y reubicado: `SymPyTool`, seed del currículo (`graph/curriculum_repository.py` con `Neo4jCurriculumRepository`), `Concepto`/`Ejercicio`/`User`, reglas RV-01..04, migraciones, sesión Neo4j, `LatexString`.
- [x] Migración `V2.1.0__retirar_v1` (+ `_DOWN`): quita las constraints `intento_id_unique`, `sesion_id_unique` y los índices `intento_*`, `recommends_prioridad_idx`. No borra datos.
- [x] Specs 01–04 a 2.1.0 (la Parte B v1 de 02 y 04 eliminada; 01 marca lo retirado sin renumerar; 03 deja como Parte B solo el oráculo SymPy). Spec 05: lo "congelado" pasa a "retirado". AGENTS.md, README, `.env.example`, Makefile y la skill `dev-env-wsl` al día.
- [x] `create_app()` solo sirve `/health` y `/api/v2/*` + WS (test `test_solo_se_sirve_la_api_v2`).
- [x] Verificación: `verify.sh` TODO OK (380 passed, 0 skipped: los 118 tests y 4 skips que faltan eran del flujo v1); integración 31 passed (incluye el test nuevo de V2.1.0). Diff total: 111 ficheros, +339 / −14 593 líneas.

### Decisiones
- Spec 01 conserva la numeración: lo retirado queda como "Retirado en 2.1.0" para no romper referencias cruzadas (RN-xx, RV-xx, §x.y).
- RV-04 (`validate_latex_parseable`) se mantiene porque spec 03 §A4 la cita.
- `uv.lock` no se ha regenerado (el entorno usa pip + `.venv`; `uv lock` necesita red). Sigue listando los extras retirados hasta la próxima regeneración.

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
- El lifespan ya no usa `init_neo4j` (singleton de `graph/session.py`): solo lo usan los comandos CLI `check-db` y `seed`/`migrate`.
- El briefing se construye una vez al inicio de cada turno: una propuesta creada durante el turno aparece en el briefing del siguiente.
- Aprobar reaplica el paso RV-07 sobre el nivel real si otra aprobación lo cambió desde que se creó la propuesta (`nivel_a_aplicar`, bloqueo del `User`); los niveles editados se respetan (spec 01 §4.8).
- Modelo de chat por defecto para NVIDIA: `LLM_MODEL_CHAT=qwen/qwen4-35b-a3b` (`llm probe`: tools sí, json_schema no, 32k). Plan B: `nvidia/nemotron-3.5-lightning-30b-a3b` (tools sí). `moonshotai/kimi-k3.1-pro` no sirve para el chat (tools no). `z-ai/glm-5.3-flash` dio 504 (servidor saturado), sin probar. La comparación seria queda para el experimento de spec 04 §A5.
- Revertir una propuesta de patrón da `CONFLICT` mientras exista una `Observacion` que lo referencie, también revertida (regla explícita en spec 01 §4.9; test `test_pattern_revert_conflicts_even_after_observation_reverted`).

### Deuda técnica / pendiente
1. Spec 03 §A1.4 (registro de uso del LLM en SQLite) aplazado a la fase 3.
2. *(Resuelto en la fase 2.1: la configuración v1 ya no existe.)*
3. El cierre del WebSocket con 4404 antes de `accept` lo ven los clientes reales como HTTP 403 (a resolver en la UI de la fase 3).
4. La prueba manual con LM Studio (`mathtutor chat`) no se ha ejecutado (con NVIDIA sí, ver Completado).
5. Las propuestas de un turno fallido se asocian a la siguiente respuesta del asistente.
6. `mathtutor chat` muestra logs de depuración en la consola (`Using selector: EpollSelector`, peticiones httpx, `executing functools.partial(... sqlite3 cursor ...)` de aiosqlite) mezclados con la respuesta: subir esos loggers a WARNING en la CLI.
7. Ejecutar la CLI desde el worktree exige `PYTHONPATH=src python -m mathtutor.cli.commands ...` (el `.venv` compartido apunta al checkout principal; no hay `mathtutor/cli/__main__.py`, y `-m` da un `RuntimeWarning` inofensivo).
8. `make up` necesita Docker Desktop abierto en Windows (integración WSL). *(El atributo `version` obsoleto se quitó en la fase 2.1.)*

### Próximos pasos
1. Fase 3: UI web (spec 05), generación de documentos (A5/A6) y registro de uso del LLM.
2. Ejecutar la prueba manual con LM Studio; completar el flujo `/aprobar` con NVIDIA.
3. *(Hecho: integrada en `docs/spec05-web-ui`, PR #2 abierto contra `master`.)*

---

## Notas técnicas vigentes (heredadas de la fase 1)

- `:PREREQUISITE_OF` va del **prerrequisito al dependiente**: `(LIM-01)-[:PREREQUISITE_OF]->(LIM-02)` (decisión del arquitecto, 2026-12-17). Un test comprueba que las aristas del seed coinciden con `Concepto.prerequisitos_codigos`.
- Dentro de una query `.cypher` los comentarios van con `//`; `--` solo para la cabecera `-- name:`.
- `pasos_solucion` se guarda como lista nativa de Neo4j (el mapper acepta también JSON antiguo).
- `Latex2SymPyTool._preprocess_latex` solo normaliza LaTeX → LaTeX.
- mypy estricto completo: `mypy_path = "src"` + `src/mathtutor/py.typed`; `SymPyExpr: TypeAlias = Any` (SymPy no publica tipos). Cero `# type: ignore` en `src/`.
- `asyncio_mode = "strict"`: los tests async llevan `@pytest.mark.asyncio`.
- `.gitattributes` con `* text=auto eol=lf` (sin él `ruff format --check` falla en Windows).
- Skill `skills/dev-env-wsl/`: el `.venv` vive en WSL; en worktrees usar el `.venv` compartido con `PYTHONPATH=src`; git de WSL no sirve en worktrees (usar Git Bash de Windows).
- `graph/session.py` mantiene un singleton de módulo (P4), solo para la CLI.
- La historia completa de la fase 1 (pipeline v1, ya retirado) está en git: ver `git log` antes de `chore/remove-v1-pipeline`.

---

*Última actualización: 2026-12-18 — Fase 2.1: retirada del flujo v1*
