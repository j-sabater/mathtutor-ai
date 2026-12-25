# AGENTS.md — Instrucciones Maestras para Agente CLI (Spec-Driven Development)

> **Single Source of Truth** para la implementación del sistema **MathTutor-AI**.
> Este documento gobierna *cómo* el agente de código (Claude Code / Codex CLI) debe trabajar.
> Las especificaciones técnicas detalladas residen en `specs/*.md` y son **ley vinculante**.

---

## 1. Identidad del Proyecto

| Atributo | Valor |
|----------|-------|
| **Nombre** | `mathtutor-ai` |
| **Dominio** | Tutoría matemática Bachillerato/EvAU (Matemáticas II: Cálculo) |
| **Arquitectura** | Sistema agéntico híbrido (LLM + herramientas deterministas SymPy) con memoria en Knowledge Graph (Neo4j) |
| **Interfaces** | API REST + WebSocket (FastAPI) + Web UI (Jinja2 + JS sin build ni frameworks) + CLI (administración y chat). App de escritorio: fase 7 |
| **Stack Principal** | Python 3.11+, FastAPI, Neo4j 5.x (Docker), SymPy, Pydantic v2, LangGraph, Tectonic (PDF), Pytest, Ruff, MyPy |

---

## 2. Reglas de Spec-Driven Development (SDD) — **Obligatorias**

### 2.1 Flujo de Trabajo Canónico
```
LEER specs/ → ESCRIBIR tests (rojos) → IMPLEMENTAR (mínimo para pasar) → REFACTORIZAR → VERIFICAR specs/ → COMMIT
```
**Nunca** implementes funcionalidad sin que exista una especificación en `specs/` y un test que la valide.

### 2.2 Jerarquía de Autoridad
1. `AGENTS.md` (este archivo) — Reglas de proceso, convenciones, prohibiciones.
2. `specs/01-domain-and-graph-schema.md` — Ontología, reglas de negocio, contratos de datos del grafo.
3. `specs/02-agent-architecture-and-workflows.md` — Máquinas de estado, flujos de agentes, transiciones.
4. `specs/03-tools-and-data-contracts.md` — Esquemas Pydantic, firmas de herramientas, capa LLM agnóstica.
5. `specs/04-testing-evals-and-infra.md` — Estrategia de testing, evals, Docker, CI/CD.
6. `specs/05-desktop-app-and-chat-ui.md` — Producto, interfaz de chat, documentos y app de escritorio.

> **Regla de consistencia**: Si detectas contradicción entre specs, **detente** y pregunta. No improvises.

### 2.3 Definición de "Done" para una Espec
- [ ] Tests unitarios (`tests/unit/`) pasan (`pytest -xvs`).
- [ ] Tests de contrato (`tests/contract/`) validan esquemas Pydantic y respuestas HTTP.
- [ ] Evals relevantes (`evals/`) ejecutan sin regresión en métricas clave *(cuando existan: spec 04 §A5, sin implementar)*.
- [ ] `ruff check . --select=E,F,W,I,UP,B,C4` limpio (cero warnings).
- [ ] `mypy --strict src/` limpio (cero errores).
- [ ] Documentación actualizada (docstrings Google-style + `specs/` si cambió contrato).

---

## 3. Convenciones de Código (Python 3.11+)

### 3.1 Estilo y Linting
- **Formatter/Linter**: `ruff` (config en `pyproject.toml`). Ejecutar `ruff check --fix && ruff format` antes de commit.
- **Type Checking**: `mypy --strict` en `src/`. **Prohibido** `# type: ignore` sin justificación en comentario.
- **Imports**: `isort` profile `black` (gestionado por Ruff). Agrupación: stdlib → third-party → local.
- **Naming**: `snake_case` (vars/funcs), `PascalCase` (clases), `UPPER_SNAKE` (constantes), `_leading_underscore` (privado interno).

### 3.2 Arquitectura de Carpetas (Enforced)
```
mathtutor-ai/
├── AGENTS.md                    # Este archivo
├── MEMORY.md                    # Memoria de trabajo (§11)
├── specs/                       # Especificaciones (SOLO .md, sin código): 01–05
├── src/
│   └── mathtutor/
│       ├── domain/              # Entidades, memoria v2, eventos y reglas puras
│       │   ├── entities.py      # Concepto, Ejercicio, User
│       │   ├── memory.py        # Conversacion, Propuesta, CambioDominio…
│       │   ├── proposals.py     # Matemática de propuestas (RV-07…)
│       │   ├── value_objects.py
│       │   ├── events.py
│       │   └── rules.py
│       ├── graph/               # Adaptador Neo4j
│       │   ├── repositories.py  # MemoryRepository (Protocol) + GraphError
│       │   ├── memory_repository.py
│       │   ├── curriculum_repository.py   # escrituras del seed
│       │   ├── mappers.py
│       │   ├── migrations.py
│       │   ├── seed.py
│       │   ├── queries/*.cypher
│       │   └── session.py
│       ├── documents/           # Generación verificada de PDFs (fase 4; spec 03 §A3–A6, A9)
│       │   ├── models.py        # Modelos A3 (lo que devuelve el LLM)
│       │   ├── verification.py  # Verificación A4 (SymPy decide) + oracle.py, notation.py
│       │   ├── solver.py        # SymPy escribe la solución de integrales definidas, áreas y volúmenes
│       │   ├── enunciado.py     # El enunciado y lo que se resuelve son el mismo problema
│       │   ├── anticopy.py      # Anti-copia A9
│       │   ├── latex_safe.py    # Tokenizador con lista blanca de LaTeX (R15)
│       │   ├── render.py        # Plantillas Jinja2 LaTeX (templates/v1/)
│       │   ├── compiler.py      # TectonicCompiler + filtro de seguridad (R17–R20)
│       │   ├── store.py         # DocumentStore A6 (archivos en disco, saga)
│       │   └── generation.py    # Subflujo DocumentGeneration (spec 02 §A5)
│       ├── agent/               # Agente conversacional
│       │   ├── conversation/    # ConversationGraph, servicio, herramientas, briefing, eventos
│       │   ├── services/        # ProposalService
│       │   ├── prompts/         # Plantillas Jinja2 versionadas (P7)
│       │   ├── tools/           # SymPyTool (oráculo): sympy_ops (cálculo) y sympy_runner (proceso aparte)
│       │   └── wiring.py        # build_v2_services
│       ├── llm/                 # AgentLLM + OpenAICompatibleLLM (NVIDIA / LM Studio) + fake
│       │   ├── json_repair.py   # Arregla el JSON que escriben los modelos
│       │   └── catalog.py       # GET /models del proveedor (Ajustes)
│       ├── api/                 # FastAPI: routes/v2 (incl. graph, settings), schemas/v2, dependencies,
│       │                        #   origin_guard (Origin y Host)
│       ├── ui/                  # Interfaz web (spec 05): routes.py, render.py (Markdown+LaTeX),
│       │                        #   colors.py (escala OKLCH), templates/, static/ (JS/CSS sin build,
│       │                        #   vendor/ con KaTeX y PDF.js)
│       ├── core/                # Config, logging, reloj
│       │   └── user_config.py   # config.json + SecretStore (keyring / secrets.json en WSL)
│       └── cli/                 # Comandos administrativos y chat (Typer)
├── tests/
│   ├── unit/                    # Tests unitarios puros
│   ├── contract/                # Tests de contrato (Pydantic, HTTP/WS, Cypher)
│   ├── integration/             # Tests con Neo4j real (testcontainers)
│   ├── fakes/                   # Dobles compartidos (LLM, repositorio de memoria, API, compilador y
│   │                            #   almacén de documentos) y demo_ui.py (UI de documentos sin Neo4j ni LLM)
│   └── fixtures/
├── reference/evau-madrid/       # Exámenes oficiales EvAU/PAU (PDF) e índice; entrada de la fase 6
├── docs/superpowers/plans/      # Planes de implementación (históricos)
├── skills/                      # Skills del agente (§11.3)
├── docker/                      # Solo desarrollo: Neo4j (docker-compose.yml) y Neo4j de test
├── scripts/                     # Seed, migraciones Cypher
└── pyproject.toml
```

### 3.3 Patrones Obligatorios
| Patrón | Uso Requerido |
|--------|---------------|
| **Repository Pattern** | Todo acceso a Neo4j vía el Protocol `MemoryRepository` (`graph/repositories.py`), implementado en `graph/memory_repository.py`; el seed usa `Neo4jCurriculumRepository`. |
| **Dependency Injection** | `FastAPI Depends` + `Protocol` para LLM y Graph. Sin instanciación directa en lógica de negocio. |
| **Result/Either Monad** | `returns.Result` o `dataclass Result[T, E]` para operaciones fallibles (LLM, SymPy, Neo4j). **No exceptions** para flujo controlado. |
| **Pydantic v2** | Todos los contratos de entrada/salida (API, Tools, Events, Graph DTOs) son `BaseModel` con `model_config = ConfigDict(extra='forbid', frozen=True)`. |
| **Structured Logging** | `structlog` + `logging` stdlib. Contexto: `request_id`, `user_id`, `session_id`, `agent_trace_id`. |
| **Async First** | `async def` por defecto en I/O (Neo4j, HTTP, LLM). Sync solo para CPU-bound (SymPy) → `run_in_executor`. |

---

## 4. Prohibiciones Estrictas (Hard Constraints)

| # | Prohibición | Razón |
|---|-------------|-------|
| **P1** | **LLM calculando matemáticas directamente**. Toda operación simbólica/numerica **debe** delegar a herramienta `SymPyTool` validada. | Cero alucinaciones matemáticas. |
| **P2** | **Cypher raw en lógica de negocio**. Solo en `graph/queries/*.cypher` y los repositorios de `graph/`. | Separación de capas, testabilidad, migrabilidad. |
| **P3** | **Acoplamiento a proveedor LLM concreto** (ej. `import openai` en `agent/`). Usar `AgentLLM` + `AgentLLMFactory`. | Agnosticismo, evaluación de modelos, costes. |
| **P4** | **Estado mutable global** (singletons, `global` vars, módulos con estado). | Concurrencia, tests deterministas, debugging. |
| **P5** | **`print()` / `logging.basicConfig`** en código de librería. Usar `structlog.get_logger(__name__)`. | Observabilidad unificada, correlación de trazas. |
| **P6** | **Tests que modifican BD compartida**. Cada test integra su propio `neo4j` (testcontainers) o usa mocks de repositorio. | Aislamiento, paralelismo, CI fiable. |
| **P7** | **Hardcodear prompts** en nodos de agente. Prompts en `agent/prompts/` como plantillas Jinja2, versionadas. | Prompt engineering trazable, A/B testing, evals. |
| **P8** | **Ignorar `mypy --strict`**. Si un error de tipos es "demasiado estricto", refactoriza el código, no lo silencies. | Corrección estática, refactoring seguro. |

---

## 5. Comandos de Desarrollo (Makefile / Just / Taskfile)

> Ejecuta desde la raíz del repo. **Documenta cualquier comando nuevo aquí.**

```bash
# ── Setup ──────────────────────────────────────────────────────────────
make install           # pip install -e ".[dev]"
make up                # docker compose up -d (Neo4j; necesita Docker Desktop abierto en Windows)
make down              # docker compose down (para Neo4j; conserva los datos)
make reset-db          # docker compose down -v (¡BORRA los datos de Neo4j, memoria de la alumna incluida!)

# ── Calidad de Código ──────────────────────────────────────────────────
make lint              # ruff check . --select=E,F,W,I,UP,B,C4
make format            # ruff format .
make typecheck         # mypy --strict src/
make check             # lint + typecheck + tests unit y contract

# ── Tests ──────────────────────────────────────────────────────────────
make test              # pytest -xvs tests/unit tests/contract
make test-int          # pytest -xvs tests/integration (requiere Neo4j testcontainer)
make test-e2e          # PENDIENTE: tests/e2e está vacío (Playwright sin instalar, spec 04 §A6)
make test-all          # test + test-int + test-e2e (falla mientras no haya E2E)

# ── Desarrollo ─────────────────────────────────────────────────────────
make dev               # uvicorn mathtutor.api.main:app --reload --port 8000
make cli               # python -m mathtutor.cli.commands --help
mathtutor chat [--conversacion ID]   # chat interactivo con el tutor IA (/aprobar, /descartar, /revertir, /pendientes, /salir)
mathtutor llm models   # lista modelos del proveedor LLM_PROVIDER (GET /models)
mathtutor llm probe [--provider P] [--model M]   # sondea tools, json_schema, visión, contexto
mathtutor migrate [VERSION]   # aplica migraciones Cypher versionadas
make seed              # migrate + python scripts/seed_graph.py (currículo base)
python scripts/vendor_ui_assets.py  # empaqueta KaTeX y PDF.js para la UI (opcional; necesita red)
PYTHONPATH=src:. python -m tests.fakes.demo_ui [--tectonic] [--sin-carpeta] [--fallo-compilacion]  # demo de la UI de documentos sin Neo4j ni LLM (WSL)
# Tectonic (PDF, fase 4; WSL): descargar el release x86_64-unknown-linux-musl de github.com/tectonic-typesetting/tectonic y dejar `tectonic` en ~/.local/bin (el primer compile descarga paquetes, ~90 s)

# ── CI Local (simula GitHub Actions) ───────────────────────────────────
make ci                # lint + typecheck + tests unit/contract

# ── Verificación desde Windows (el .venv vive en WSL) ─────────────────
# wsl.exe -e bash -lc '"$(wslpath "<ruta del repo>")"/skills/dev-env-wsl/scripts/verify.sh [--fast]'
```

---

## 6. Flujo de Trabajo del Agente CLI (Tu Día a Día)

### 6.1 Inicio de Sesión
```bash
# 1. Levantar infra
make up

# 2. Verificar estado
make check

# 3. Leer la spec objetivo (ej. specs/02-agent-architecture-and-workflows.md)
# 4. Identificar el siguiente test rojo a implementar
```

### 6.2 Ciclo de Implementación (Por Spec)
```mermaid
flowchart TD
    A[Leer spec relevante] --> B{¿Test existe?}
    B -- No --> C[Escribir test unitario/contract en tests/]
    B -- Sí --> D[Ejecutar test → ROJO]
    C --> D
    D --> E[Implementar MÍNIMO en src/ para pasar]
    E --> F{Test VERDE?}
    F -- No --> E
    F -- Sí --> G[Refactorizar manteniendo VERDE]
    G --> H[ruff + mypy + test suite completo]
    H --> I{Todo pasa?}
    I -- No --> G
    I -- Sí --> J[Commit atómico: feat/chore/fix + scope]
```

### 6.3 Commits (Conventional Commits + Scope)
```
feat(agent): add derivative correction node with SymPy validation
fix(graph): handle null prerequisite in cypher query
test(domain): add value object tests for LatexExpression
test(eval): extend dataset with chain rule error patterns
docs(specs): update 03-tools-contracts with document verification schema
chore(deps): upgrade sympy to 1.13
```
**Scope obligatorio**: `domain`, `graph`, `agent`, `llm`, `api`, `cli`, `eval`, `infra`, `deps`.

### 6.4 Antes de Push / PR
```bash
make ci   # Debe pasar completo. Si falla, no haces push.
```

---

## 7. Configuración de Entorno (.env.example)

```bash
# ── Neo4j ──────────────────────────────────────────────────────────────
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=mathtutor-dev
NEO4J_DATABASE=neo4j

# ── LLM (conversación del tutor) ───────────────────────────────────────
# Proveedor activo: "nvidia" | "lmstudio"
LLM_PROVIDER=nvidia
NVIDIA_API_KEY=
LLM_MODEL_CHAT=
LLM_MODEL_VISION=
# MATHTUTOR_LLM=fake:<ruta.json>   # SOLO tests (exige APP_ENV=test): LLM guionizado

# ── App ────────────────────────────────────────────────────────────────
APP_ENV=development
APP_HOST=0.0.0.0
APP_PORT=8000
LOG_LEVEL=DEBUG
# ALLOWED_HOSTS=                        # Host extra admitidos (comas) además de localhost/127.0.0.1/::1 (R33)

# ── Documentos / PDF (Tectonic) ────────────────────────────────────────
# COMPILE_TIMEOUT_SECONDS=60             # compilación con la caché de Tectonic caliente
# COMPILE_TIMEOUT_FIRST_RUN_SECONDS=300  # caché vacía: la primera compilación descarga paquetes
```

---

## 8. Métricas de Calidad Objetivo (Definition of Ready para Release)

| Métrica | Target | Medición |
|---------|--------|----------|
| Cobertura unit + contract | **≥ 90%** | `pytest --cov=mathtutor --cov-fail-under=90` |
| Cobertura integration | **≥ 70%** | `pytest --cov=mathtutor --cov-fail-under=70 tests/integration` |
| Tasa alucinación matemática | **0%** | Todo resultado de un documento verificado por SymPy (RN-10) |
| Calidad de generación y elección de modelo | spec 04 §A5.5 | Evals manuales `make eval-v2` (spec 04 §A5; sin implementar) |
| Arranque en frío de la app de escritorio | **< 15s** | Smoke test del instalador (spec 04 §A7; fase 7) |

---

## 9. Referencias Rápidas a Specs (Índice)

| Spec | Qué Responde | Cuándo Consultar |
|------|--------------|------------------|
| `specs/01-domain-and-graph-schema.md` | Entidades, nodos, relaciones, propiedades, constraints, queries clave, reglas de negocio | Modelado de datos, migraciones, repositorios, validaciones de dominio |
| `specs/02-agent-architecture-and-workflows.md` | State machines, nodos de agente, transiciones, eventos, compensation, human-in-the-loop | Orquestación, nuevos flujos, debugging de ejecuciones |
| `specs/03-tools-and-data-contracts.md` | Esquemas Pydantic (API, Tools, Events), SymPyTool spec, `AgentLLM` | Contratos de entrada/salida, nueva herramienta, cambio de proveedor LLM, verificación y plantillas de documentos |
| `specs/04-testing-evals-and-infra.md` | Estructura tests, fixtures, testcontainers, dataset evals, Docker, CI/CD | Añadir tests, configurar eval, despliegue, performance |
| `specs/05-desktop-app-and-chat-ui.md` | Casos de uso, pantallas, tarjetas, visor, panel del grafo, seguridad local, fases de entrega | Interfaz, API v2, alcance y orden de las fases |

---

## 10. Contacto / Escalation

- **Arquitecto (Tú)**: Decisiones de trade-off, aprobaciones de spec change, revisión de PRs complejos.
- **Agente CLI (Yo)**: Implementación fiel a specs, detección temprana de inconsistencias, propuesta de refactors.
- **Regla de oro**: **Si la spec no lo cubre, no se implementa. Se discute, se documenta en spec, luego se implementa.**

---

## 11. Forma de trabajar y Memoria

> **Obligatorio**: Lee estos archivos **antes de tocar código** en cada sesión.

### 11.1 Archivos de Referencia Obligatoria
| Archivo | Propósito | Cuándo Leer |
|---------|-----------|-------------|
| `docs/constitution.md` | Principios constitucionales del proyecto (si existe) | Inicio de sesión |
| `MEMORY.md` | Memoria de trabajo: estado actual, decisiones, deuda técnica, próximos pasos | **Siempre** al inicio |
| `specs/NNN-*/` | Spec activa (ej. `specs/02-agent-architecture-and-workflows.md`) | Antes de implementar |

### 11.2 Reglas de Memoria
- **Cambios pequeños y enfocados**: Una tarea = un commit atómico.
- **Al terminar una tarea**: Actualiza `MEMORY.md` con:
  - Qué se completó (checklist)
  - Decisiones técnicas nuevas
  - Issues/deuda técnica descubierta
  - Próximos pasos priorizados
- **No confíes en la memoria del modelo**: `MEMORY.md` es la fuente de verdad persistente.

### 11.3 Skills (Extensiones del Agente)
- Carpeta: `skills/` (una subcarpeta por skill)
- Estructura mínima por skill:
  ```
  skills/
  └── mi-skill/
      ├── skill.yaml        # Metadatos: name, description, triggers
      ├── instructions.md   # Instrucciones específicas
      └── scripts/          # Opcional: helpers
  ```
- Para usar una skill: `skill <skill-id>` o se auto-carga si match en `triggers`.
- Skills instaladas:
  - `dev-env-wsl`: cómo ejecutar ruff/mypy/pytest/make desde Windows (el `.venv` vive en WSL), worktrees y trampas conocidas. Verificación completa: `skills/dev-env-wsl/scripts/verify.sh` (dentro de WSL).

---

*Última actualización: 2026-12-24 — Fase 4 (documentos y PDF) hecha, en el PR #8*
