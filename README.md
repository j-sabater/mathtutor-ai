# MathTutor-AI

> **Sistema agéntico de tutoría matemática para Bachillerato/EvAU (Matemáticas II: Cálculo)**

---

## Por qué este proyecto

Este proyecto nace de dos motores:

### 1. Mi hambre por aprender y hacer cosas nuevas
- **Spec-Driven Development (SDD)**: Descubrí esta metodología y me enamoró la idea de que *la especificación es la ley*. No se escribe código sin que exista una spec y un test que la valide. Es disciplina pura aplicada a ingeniería de software.
- **Knowledge Graphs con Neo4j**: Siempre quise trabajar con grafos de conocimiento reales, no solo teóricos. Modelar el currículo matemático como un DAG de prerrequisitos, guardar el nivel de dominio de la alumna y los patrones de error recurrentes — todo eso vive naturalmente en un grafo.
- **Arquitectura híbrida LLM + Determinista**: La regla de oro **P1** ("LLM nunca calcula matemáticas") me parece brillante. SymPy es el oráculo, el LLM orquesta. Cero alucinaciones matemáticas por diseño.

### 2. Mi necesidad real como profesor particular de matemáticas
- **Corregir ejercicios a mano consume horas** que podrían dedicarse a explicar, motivar, adaptar.
- **Detectar patrones de error** (regla de la cadena, signos, indeterminaciones) es repetitivo y propenso a fatiga.
- **Generar ejercicios adaptados** a los huecos de cada alumna requiere conocer su historial, sus prerrequisitos fallados, su racha de aciertos.
- **Crear apuntes personalizados** con ejemplos contrarios y práctica guiada es el "santo grial" de la tutoría 1-a-1.

**MathTutor-AI es mi copiloto**: una app de chat (hoy en el navegador; la versión de escritorio llega en la fase 7) donde le cuento lo que he visto en clase ("mi alumna confunde la regla de la cadena"). El copiloto mantiene la memoria de la alumna en un grafo de conocimiento, me propone cambios que yo apruebo, y genera ejercicios (parecidos a los de la EvAU, nunca copiados), apuntes y PDFs verificados con SymPy.

---

## Estado (2026-12-23)

| Fase (spec 05 §18) | Estado |
|---|---|
| 1–3. Specs, núcleo conversacional, interfaz web y Ajustes | ✅ en `master` |
| 4. Documentos y PDF verificados con SymPy | ✅ hecha, en revisión ([PR #8](https://github.com/j-sabater/mathtutor-ai/pull/8)) |
| 5. Panel del grafo de conocimiento | ✅ en `master` |
| 6. Importar exámenes EvAU como referencia | ⏳ pendiente (los 45 PDFs ya están en `reference/evau-madrid/`) |
| 7. App de escritorio para Windows | ⏳ pendiente |
| 8. Experimento: grafo vs log plano | ⏳ pendiente |

El detalle, las decisiones y la deuda técnica están en [`MEMORY.md`](MEMORY.md).

**Tipos de ejercicio que genera y verifica**: límites, derivadas, integrales indefinidas y definidas,
área de un recinto, volumen de revolución (eje X), optimización y estudio de funciones.

---

## Arquitectura (Single Source of Truth: `specs/`)

| Spec | Qué Gobierna |
|------|--------------|
| [`specs/01-domain-and-graph-schema.md`](specs/01-domain-and-graph-schema.md) | Ontología, nodos/relaciones Neo4j, constraints, reglas de negocio invariantes |
| [`specs/02-agent-architecture-and-workflows.md`](specs/02-agent-architecture-and-workflows.md) | Agente conversacional LangGraph, herramientas, briefing, subflujos de generación e importación |
| [`specs/03-tools-and-data-contracts.md`](specs/03-tools-and-data-contracts.md) | Pydantic schemas, proveedor LLM (`AgentLLM`), notación española, verificación con SymPy |
| [`specs/04-testing-evals-and-infra.md`](specs/04-testing-evals-and-infra.md) | Testing, evals con modelos reales, empaquetado de escritorio, CI |
| [`specs/05-desktop-app-and-chat-ui.md`](specs/05-desktop-app-and-chat-ui.md) | App de escritorio (Windows) e interfaz de chat |

**Regla de oro**: *Si la spec no lo cubre, no se implementa. Se discute, se documenta en spec, luego se implementa.*

---

## Stack Técnico

- **Python 3.11+**, FastAPI, Neo4j 5.x (Docker), SymPy, Pydantic v2
- **LLM agnóstico y gratuito**: NVIDIA API (principal) o LM Studio local (respaldo), con un único adaptador compatible con OpenAI (`AgentLLM`)
- **LangGraph**: agente conversacional con herramientas y checkpointer SQLite
- **Documentos**: plantillas LaTeX (Jinja2) compiladas con Tectonic; visor PDF.js y fórmulas con KaTeX, servidos en local
- **Testing**: Pytest (unit/contract/integration), testcontainers para Neo4j; E2E con Playwright pendiente
- **Calidad**: Ruff (lint/format), MyPy strict
- **Evals** (pendientes, spec 04 §A5): comparación de modelos y calidad de generación con modelos reales

---

## Quick Start

```bash
# 1. Instalar dependencias
make install

# 2. Levantar Neo4j (Docker Desktop abierto en Windows)
make up

# 3. Esquema y currículo base de Matemáticas II
make seed

# 4. Arrancar la app y abrir http://localhost:8000/ en el navegador
make dev

# 5. En ⚙ Ajustes: proveedor (NVIDIA / LM Studio), API key, "Cargar modelos",
#    elegir el modelo de conversación, Guardar y "Probar conversación"

#    El modelo de conversación tiene que admitir herramientas (lo dice "Probar").

# 6. Documentos (series de ejercicios, apuntes, ejemplos resueltos en PDF):
#    - instalar Tectonic (compilador LaTeX) y dejar `tectonic` en el PATH;
#      WSL/Linux: release x86_64-unknown-linux-musl de github.com/tectonic-typesetting/tectonic
#      en ~/.local/bin (el primer compile descarga paquetes, ~90 s)
#    - en ⚙ Ajustes: elegir la "Carpeta de documentos" (sin ella el tutor
#      avisa de que hay que elegir una carpeta antes de generar)
#    - en el chat: "hazme 5 ejercicios de regla de la cadena" -> tarjeta con los PDFs
#      (cada resultado verificado por SymPy); pestaña Archivo y visor PDF
```

> En WSL activa antes el entorno: `source .venv/bin/activate`. Alternativa en terminal:
> `mathtutor llm probe` y `mathtutor chat` (leen los mismos ajustes; `.env` es opcional).
>
> Si la app no arranca, comprueba que Docker Desktop está abierto: sin Neo4j el arranque falla.
> `make down` **borra los datos** de Neo4j (la memoria de la alumna); para solo parar la base de
> datos: `docker compose -f docker/docker-compose.yml stop`.
>
> Para ver la interfaz sin Neo4j ni LLM: `PYTHONPATH=src:. python -m tests.fakes.demo_ui`. Sus
> respuestas están guionizadas: siempre devuelve la misma serie, pidas lo que pidas.

**Interfaz web** (spec 05, fases 3 y 5): chat con streaming y fórmulas (KaTeX), tarjetas de
propuesta (Aprobar / Editar / Descartar / Revertir), tarjetas de documento con pestaña Archivo y visor PDF (fase 4), línea de estado de la alumna, panel del grafo
de conocimiento (⬡) y Ajustes editables (⚙). La app de escritorio (pywebview) llega en la fase 7.

**API v2:**
- `GET|POST /api/v2/conversations`, `PATCH /api/v2/conversations/{id}`, `GET /api/v2/conversations/{id}/messages` y `POST /api/v2/conversations/{id}/messages` — conversación con el copiloto
- `GET /api/v2/proposals` y `POST /api/v2/proposals/{id}/approve|discard|revert` — propuestas del agente
- `GET /api/v2/student/status` — estado de la alumna
- `GET /api/v2/documents` (`?conversation_id=`, `?q=`, `?tipo=`), `GET /api/v2/documents/{id}`, `GET /api/v2/documents/{id}/files/{variante}`, `POST …/rating|regenerate|reveal` — documentos y PDF
- `GET /api/v2/graph` y `GET /api/v2/graph/concepts/{codigo}` — grafo de conocimiento y detalle
- `GET|PUT /api/v2/settings`, `POST /api/v2/settings/llm/models|test` — ajustes del LLM
- `WS /ws/v2/conversations/{conversation_id}` — eventos en tiempo real (texto, herramientas, propuestas)
- `GET /health` — estado del servicio
- `GET /` (interfaz) y `POST /ui/render` (Markdown + LaTeX seguro)

---

## Estructura del Proyecto

```
mathtutor-ai/
├── AGENTS.md                    # Instrucciones maestras para agente CLI (SDD workflow)
├── MEMORY.md                    # Memoria de trabajo del agente (actualizada tras cada tarea)
├── specs/                       # Especificaciones vinculantes (SOLO .md)
│   ├── 01-domain-and-graph-schema.md
│   ├── 02-agent-architecture-and-workflows.md
│   ├── 03-tools-and-data-contracts.md
│   ├── 04-testing-evals-and-infra.md
│   └── 05-desktop-app-and-chat-ui.md
├── src/mathtutor/
│   ├── domain/                  # Entidades, memoria v2, reglas, eventos (PURA, sin I/O)
│   ├── graph/                   # Adaptador Neo4j (repos, mappers, queries .cypher, migraciones)
│   ├── agent/                   # Agente conversacional LangGraph, propuestas, SymPyTool
│   ├── documents/               # Generación verificada de PDFs: modelos, SymPy, anti-copia, LaTeX, Tectonic
│   ├── llm/                     # AgentLLM + adaptador NVIDIA / LM Studio
│   ├── api/                     # FastAPI v2 (HTTP + WebSocket)
│   ├── ui/                      # Interfaz web: plantilla, JS/CSS sin build, KaTeX y PDF.js empaquetados
│   ├── core/                    # Config, ajustes de usuario (config.json + keyring), logging, reloj
│   └── cli/                     # Comandos Typer (chat, llm, seed, migrate, check-db)
├── tests/                       # Unit, Contract, Integration (+ dobles en tests/fakes)
├── reference/evau-madrid/       # 45 exámenes oficiales EvAU/PAU de Madrid (2017–2027) e índice
├── docs/superpowers/plans/      # Planes de implementación de las fases 2 y 4 (históricos)
├── docker/                      # Neo4j de desarrollo y de test
├── scripts/                     # seed_graph.py, migraciones Cypher, vendor_ui_assets.py (KaTeX, PDF.js)
├── skills/                      # Skills para el agente CLI (dev-env-wsl)
├── pyproject.toml               # Config Ruff, MyPy, Pytest, deps
├── Makefile                     # Comandos: install, up, test, lint, dev, seed, ci
└── .env.example                 # Variables opcionales (el LLM se configura en Ajustes)
```

---

## Flujo de Trabajo SDD (Mi día a día)

```bash
# Inicio de sesión
make up          # Infra
make check       # Lint + typecheck + tests unitarios

# Ciclo por Spec
1. LEER spec relevante (specs/01–05)
2. ¿Test existe? → No: ESCRIBIR test rojo (tests/unit|contract)
3. EJECUTAR test → ROJO
4. IMPLEMENTAR MÍNIMO en src/ para pasar
5. REFACTORIZAR manteniendo VERDE
6. make check (lint + typecheck + test suite completo)
7. COMMIT atómico: feat/chore/fix + scope (domain, graph, agent, llm, api, cli, eval, infra, deps)
```

**Definición de Done por Spec**:
- ✅ Tests unitarios + contract pasan (`pytest -xvs`)
- ✅ Evals relevantes sin regresión
- ✅ `ruff check . --select=E,F,W,I,UP,B,C4` limpio
- ✅ `mypy --strict src/` limpio (cero `# type: ignore` sin justificación)
- ✅ Docstrings Google-style + `specs/` actualizada si cambió contrato

---

## Lo que estoy aprendiendo (y practicando)

| Habilidad | Aplicación en este proyecto |
|-----------|----------------------------|
| **Spec-Driven Development** | Especs como contrato único, tests antes que código, commits atómicos |
| **Domain-Driven Design** | Entidades puras, Value Objects, Repositories, Domain Events |
| **Graph Data Modeling** | Neo4j: nodos, relaciones, constraints, índices, queries canónicas, DAG validation |
| **Hybrid AI Architecture** | LLM orquesta (planifica, explica), SymPy valida (cálculo, equivalencia) |
| **LangGraph Workflows** | Agente con herramientas, checkpointer (SQLite), propuestas aprobadas por el tutor, streaming |
| **Dependency Injection** | FastAPI Depends + Protocols para LLM, Graph, SymPy |
| **Property-based Testing** | Reglas de dominio puras (RV-01..RV-10) 100% testeables |
| **Eval-Driven Development** | Comparación de modelos y revisión a ciegas del material generado |
| **Observability** | Logging estructurado con structlog |

---

## Métricas de Calidad Objetivo

| Métrica | Target | Medición |
|---------|--------|----------|
| Cobertura unit + contract | **≥ 90%** | `pytest --cov=mathtutor --cov-fail-under=90` |
| Cobertura integration | **≥ 70%** | `pytest --cov=mathtutor --cov-fail-under=70 tests/integration` |
| Tasa alucinación matemática | **0%** | Todo resultado de un documento verificado por SymPy |
| Arranque en frío de la app | **< 15s** | Smoke test del instalador de Windows |

---

## Contribuir

Este es un proyecto de aprendizaje personal, pero si quieres explorar:

1. Lee `AGENTS.md` y `MEMORY.md` (cómo trabaja el agente CLI)
2. Revisa las `specs/` (son la ley)
3. `make check` debe pasar antes de cualquier PR
4. Commits: **Conventional Commits + scope** (`feat(agent): ...`, `fix(graph): ...`)

---

## Licencia

Proyecto educativo personal. Código abierto para aprendizaje y referencia.

---

> *"La mejor forma de aprender es construyendo algo que necesitas de verdad."*
>
> — Un profesor de matemáticas que quiere recuperar sus noches.
