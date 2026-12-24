# Fase 4 — Documentos y PDF · Plan de implementación

> **Estado: ejecutado** (PR #8, abierto). Se conserva como historia; las casillas no se marcaron. Estado actual: `MEMORY.md` y `specs/`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objetivo:** el tutor pide en el chat "hazme 5 ejercicios de regla de la cadena" (o apuntes, o un
ejemplo resuelto) y recibe una tarjeta con uno o dos PDFs A4 generados, con cada resultado matemático
verificado por SymPy. Los PDFs se guardan en la carpeta que el tutor elige, aparecen en la pestaña
Archivo y se abren en un visor PDF con pantalla completa para proyectar.

**Arquitectura:** un paquete nuevo `src/mathtutor/documents/`:
- modelos A3: lo que devuelve el LLM;
- verificación A4: SymPy decide;
- anti-copia A9;
- plantillas LaTeX A5 y `TectonicCompiler`;
- `DocumentStore` A6: archivos en disco.

Encima va el subflujo `DocumentGeneration` (spec 02 §A5): plan → verify → anticopy → render → compile →
store. Lo lanza la herramienta del agente `generar_documento`. El grafo guarda nodos `Documento` y
`Valoracion` a través del `MemoryRepository`. La API v2 expone `/documents` y la UI añade la tarjeta de
documento, el Archivo y el visor (PDF.js).

**Tech stack:** Python 3.12, Pydantic v2, SymPy + latex2sympy2 (ya en uso), Jinja2 (delimitadores
LaTeX), Tectonic (binario externo), Neo4j, FastAPI, PDF.js (vendorizado como KaTeX), pytest, respx.

**Spec:** leer las secciones citadas antes de cada tarea.
- `specs/05-desktop-app-and-chat-ui.md`: §8.3, §8.4, §9.3–9.7, §12.4, §13, §14.
- `specs/03-tools-and-data-contracts.md`: §A2 (notación), §A3, §A3.1, §A4, §A5, §A6, §A8 (`generar_documento`), §A9, §A12.
- `specs/02-agent-architecture-and-workflows.md`: §A3, §A5.
- `specs/01-domain-and-graph-schema.md`: RN-10, RN-13, §2.1.11, §2.1.12, relaciones v2, RV-04, RV-09, eventos `DocumentoGenerado` / `DocumentoValorado`.
- `specs/04-testing-evals-and-infra.md`: Tectonic real en integración.

**Fuera de alcance (no construir):**
- importación de referencias (fase 6); la herramienta `buscar_referencias` y el import de los PDFs de
  `reference/evau-madrid/`;
- diálogo nativo de carpeta y `choose-folder` (fase 7: en el navegador la ruta se escribe a mano);
- empaquetado de Tectonic en el instalador (fase 7).

## Global Constraints

- **AGENTS.md es vinculante:**
  - flujo SDD (test rojo primero) y P1–P8;
  - `ruff check . --select=E,F,W,I,UP,B,C4` limpio, `ruff format`, `mypy --strict src/` limpio;
  - commits Conventional con scope (`domain`, `graph`, `agent`, `api`, `infra`, `deps`, `docs`) y trailer
    `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Modelos y errores:** Pydantic `ConfigDict(extra="forbid", frozen=True)`; las operaciones que pueden
  fallar devuelven `returns.result.Result`.
- **P1 (el LLM nunca calcula):** el LLM propone y SymPy decide. Ningún resultado entra en un PDF sin
  verificar (RN-10). La prosa se marca como *texto explicativo no verificado*.
- **P2 y P7:** Cypher solo en `graph/queries/*.cypher`. Los prompts de generación son plantillas Jinja2
  en `src/mathtutor/agent/prompts/v2/documentos/`. Las plantillas LaTeX van en
  `src/mathtutor/documents/templates/v1/`, con delimitadores `\VAR{}` / `\BLOCK{}` y `StrictUndefined`.
- **Formato del PDF:**
  - siempre A4 vertical, 12 pt, márgenes 2,5 cm;
  - `babel` español, `amsmath`, `amssymb`, `icomma`;
  - cabecera con título y fecha, sin nombres de personas.
- **Reglas de contenido (spec 03 §A3.1):**
  - serie de 5 ejercicios por defecto, con reparto 1 fácil (dificultad 1–2), 1 medio (3) y 3 difíciles (4–5);
  - para N ≠ 5: `fácil = max(1, round(0.2·N))`, `medio = max(1, round(0.2·N))`, `difícil = N − fácil − medio`;
  - apuntes: 2 ejemplos resueltos y ≥ 3 de práctica;
  - el PDF de enunciados no lleva ni dificultad, ni "por qué", ni soluciones.
- **Reintentos:**
  - un ejercicio que falla la verificación o la anti-copia se regenera como máximo 3 veces; después se
    descarta y la tarjeta lo dice;
  - la compilación se reintenta como máximo 2 veces, pasando el log del error;
  - el timeout de SymPy es `sympy_timeout_seconds` y se aplica de verdad.
- **Archivos:**
  - nombres con RV-09 (`AAAA-MM-DD Título[ - variante].pdf`, ≤ 120 caracteres, sin `<>:"/\|?*` ni
    nombres reservados); las colisiones se resuelven con ` (2)`, ` (3)`…;
  - en el grafo, la ruta relativa y el SHA-256 (RN-13);
  - el `.tex` va a `app_data_dir/tex/{documento_id}/`.
- **Saga:** si `store` falla después de escribir archivos, se borran los archivos escritos.
- **Tests:** ningún test de `make test` llama a un LLM real ni a Tectonic real. Tectonic real solo en
  `tests/integration` (se salta con un motivo claro si el binario no está).

## Review Focus

1. **Inyección LaTeX desde el LLM:** un fragmento `$…$` o un enunciado con `\input{…}`, `\include`,
   `\write18`, `\openout`, `\catcode`, `\def` o `\csname` no debe llegar al `.tex`. El texto se escapa, y
   los fragmentos matemáticos pasan RV-04 y una lista de comandos prohibidos. El test va en la Tarea 4.
2. **Sin carpeta de documentos** (o carpeta no escribible): `generar_documento` falla en seguida, sin
   gastar llamadas al LLM, con el mensaje "Elige una carpeta de documentos en Ajustes" (§13). El test va
   en la Tarea 8.
3. **Tectonic no instalado o colgado:** el error se ve en la tarjeta, sin excepción ni turno colgado.
   `compile` respeta `timeout_s`. Los tests van en la Tarea 5.
4. **SymPy que no termina** (integral o límite patológico): el ejercicio se descarta por timeout y no
   bloquea el turno. El test va en la Tarea 2.
5. **Título con caracteres raros o duplicado el mismo día** (`Límite: ¿x→0?`): se genera un nombre válido
   en Windows y `(2)` en el segundo. Los tests van en las Tareas 1 y 6.

---

### Task 1: Modelos del documento intermedio y RV-09

**Archivos:**
- Crear: `src/mathtutor/documents/__init__.py` y `src/mathtutor/documents/models.py`.
- Modificar: `src/mathtutor/domain/rules.py` (RV-09).
- Tests: `tests/unit/documents/test_models.py` y `tests/unit/test_domain_rules.py`.

**Interfaces:**
- **Produce:**
  - modelos A3 tal cual la spec: `PasoSolucion`, `Afirmacion`, `EjercicioGenerado`, `ErrorTipico`,
    `SerieEjercicios`, `Apuntes`, `EjemploResuelto`;
  - `TipoDocumento = Literal["serie_ejercicios", "apuntes", "ejemplo_resuelto"]`;
  - `reparto_dificultad(n: int) -> tuple[int, int, int] | None` (`None` si n ≤ 2);
  - `validar_reparto(serie: SerieEjercicios, n: int) -> Result[None, str]` (orden de fácil a difícil y
    reparto de A3.1);
  - `safe_document_filename(fecha: date, titulo: str, variante: str | None) -> str` en `domain/rules.py`.

- [ ] Escribir los tests:
  - `test_reparto_5_es_1_1_3`
  - `test_reparto_8` (`(2, 2, 4)`)
  - `test_reparto_2_lo_decide_el_encargo` (`None`)
  - `test_serie_desordenada_no_valida`
  - `test_apuntes_exige_2_ejemplos_y_3_practica` (ValidationError)
  - `test_filename_quita_reservados_y_caracteres` (`"CON"`, `"a<b>:c"`, título de 200 caracteres → ≤ 120, sin punto ni espacio final)
  - `test_filename_con_variante` (`"2026-12-18 Regla de la cadena - enunciados.pdf"`)
- [ ] Comprobar que fallan.
- [ ] Implementar lo mínimo.
- [ ] Comprobar que pasan; ruff y mypy.
- [ ] Commit `feat(domain): document intermediate models and RV-09 filenames`.

### Task 2: Verificación de cálculo (límite, derivada, integral, integral definida)

**Archivos:**
- Crear: `src/mathtutor/documents/verification.py`.
- Tests: `tests/unit/documents/test_verification_calculo.py`, con el `Latex2SymPyTool` real porque SymPy
  es el oráculo.

**Interfaces:**
- **Consume:** `SymPyToolProtocol` (`agent/tools/protocols.py`: `diff`, `integrate`, `limit`, `equals`,
  `parse_latex`, `solve`).
- **Produce:**
  - `CheckResult` y `VerificacionEjercicio` tal cual spec 03 §A4;
  - `async verificar_ejercicio(ej: EjercicioGenerado, sympy: SymPyToolProtocol, referencias: list[Ejercicio]) -> VerificacionEjercicio`.

  En esta tarea `referencias` se ignora: lo usa la Tarea 3.

- [ ] Escribir los tests, uno por fila de la tabla A4 para los cuatro tipos de cálculo:
  - `test_limite_correcto_verifica`
  - `test_limite_solucion_erronea_falla_solucion`
  - `test_paso_de_limite_incoherente_marca_paso_indice`
  - `test_derivada_cadena_correcta`
  - `test_integral_no_elemental_no_bien_planteada` (resultado con `erf`)
  - `test_integral_definida_barrow`
  - `test_timeout_sympy_descarta_sin_colgar` (Review Focus 4: un `SymPyToolProtocol` falso que duerme más que el timeout → `ok=False`, detalle "timeout")
- [ ] Comprobar que fallan.
- [ ] Implementar con `≡` = `equals` de la herramienta (que ya aplica el timeout). Comprobar "primitiva
  elemental" buscando en el resultado `erf`, `Si`, `Ci`, `li`, `Ei`, `gamma`, `fresnel`, `polylog`.
- [ ] Comprobar que pasan.
- [ ] Commit `feat(agent): SymPy verification for limits, derivatives and integrals`.

### Task 3: Verificación de optimización, estudio de función, errores típicos y anti-copia

**Archivos:**
- Modificar: `src/mathtutor/documents/verification.py`.
- Crear: `src/mathtutor/documents/anticopy.py`.
- Tests: `tests/unit/documents/test_verification_estudio.py` y `tests/unit/documents/test_anticopy.py`.

**Interfaces:**
- **Produce:**
  - `async verificar_error_tipico(e: ErrorTipico, sympy) -> list[CheckResult]`: el ejemplo debe ser
    incorrecto y la corrección, correcta;
  - `async es_copia(generado: EjercicioGenerado, referencia: Ejercicio, sympy) -> CheckResult`, con
    `nombre="anticopia"` y las 3 reglas de spec 03 §A9;
  - `verificar_ejercicio` añade el check `anticopia` contra cada referencia.

- [ ] Escribir los tests:
  - `test_optimizacion_extremo_correcto`
  - `test_optimizacion_sin_planteamiento_se_descarta`
  - `test_estudio_asintota_vertical_correcta`
  - `test_estudio_afirmacion_falsa_falla`
  - `test_error_tipico_que_en_realidad_es_correcto_falla`
  - `test_copia_equivalente_simbolica`
  - `test_copia_solo_cambian_constantes` (`x^2+3x` vs `x^2+5x`)
  - `test_copia_enunciado_parecido_08`
  - `test_no_copia_distinto`
  - `test_sin_referencias_anticopia_ok`
- [ ] Comprobar que fallan.
- [ ] Implementar. Para la regla 2: `srepr` con los `Integer`, `Rational` y `Float` sustituidos por un
  comodín. Para la regla 3: `difflib.SequenceMatcher`.
- [ ] Comprobar que pasan.
- [ ] Commit `feat(agent): verification for optimisation, function study, typical errors and anti-copy`.

### Task 4: Plantillas LaTeX y render seguro

**Archivos:**
- Crear:
  - `src/mathtutor/documents/templates/v1/`: `_base.tex.j2`, `serie_enunciados.tex.j2`,
    `serie_soluciones.tex.j2`, `apuntes.tex.j2`, `ejemplo.tex.j2`;
  - `src/mathtutor/documents/render.py`.
- Tests: `tests/unit/documents/test_render.py`.

**Interfaces:**
- **Produce:**
  - `PLANTILLA_VERSION = "v1"`;
  - `escape_latex(texto: str) -> str`;
  - `fragmento_matematico_seguro(latex: str) -> Result[str, str]`: RV-04 más la lista de comandos
    prohibidos de Review Focus 1;
  - `texto_con_formulas(texto: str) -> Result[str, str]`: escapa la prosa y valida cada `$…$`;
  - `render_documento(doc: SerieEjercicios | Apuntes | EjemploResuelto, verificaciones: list[VerificacionEjercicio], fecha: date) -> Result[dict[str, str], str]`,
    que devuelve un `.tex` por variante: `{"enunciados", "soluciones"}` o `{"unico"}`.

- [ ] Escribir los tests:
  - `test_enunciados_sin_soluciones_ni_por_que_ni_dificultad`
  - `test_soluciones_con_por_que_y_dificultad`
  - `test_prosa_marcada_no_verificada`
  - `test_error_tipico_marcado_con_cruz`
  - `test_a4_babel_icomma_en_preambulo`
  - `test_inyeccion_input_rechazada` (Review Focus 1: `$\input{/etc/passwd}$`, `\write18` en la prosa → la prosa se escapa y la fórmula se rechaza)
  - `test_caracteres_especiales_escapados` (`% & # _ { } ~ ^ \`)
- [ ] Comprobar que fallan.
- [ ] Implementar con un `jinja2.Environment` con delimitadores LaTeX y `StrictUndefined`.
- [ ] Comprobar que pasan.
- [ ] Commit `feat(agent): versioned LaTeX templates with safe rendering`.

### Task 5: Compilador Tectonic

**Archivos:**
- Crear:
  - `src/mathtutor/documents/compiler.py`;
  - `tests/fakes/compiler.py` (`FakeLatexCompiler` que devuelve un PDF mínimo válido o un error guionizado).
- Modificar:
  - `src/mathtutor/core/config.py`: `tectonic_binary: Path | None = None` (si es `None`, se busca en `PATH`) y `documents_root: Path | None = None`;
  - `src/mathtutor/core/user_config.py`: `documents_root` en `UserConfig`.
- Tests: `tests/unit/documents/test_compiler.py` (con `asyncio.create_subprocess_exec` falso) y
  `tests/integration/test_tectonic.py` (real, se salta si no hay binario).

**Interfaces:**
- **Produce:** `CompiledPdf`, `CompileError{code: "NOT_INSTALLED"|"TIMEOUT"|"LATEX", log: str}`,
  `LatexCompilerProtocol` y `TectonicCompiler(binary: Path | None, cache_dir: Path)` con
  `async compile(tex, *, timeout_s=60.0)`.
  - Ejecuta Tectonic sin shell-escape, en un directorio temporal.
  - Cuenta las páginas con `pypdf`, que hay que añadir como dependencia (`pypdf>=4`); pedir permiso
    antes de instalarla.

- [ ] Escribir los tests:
  - `test_binario_ausente_not_installed`
  - `test_timeout_mata_proceso` (Review Focus 3)
  - `test_error_latex_devuelve_log`
  - `test_compila_documento_real` (integración: una plantilla de la Tarea 4 → PDF A4 de 1 página)
- [ ] Comprobar que fallan.
- [ ] Implementar.
- [ ] Instalar Tectonic en la WSL de desarrollo (**pedir permiso al usuario antes de descargar**) y
  documentarlo en AGENTS.md §5 y en la skill `dev-env-wsl`.
- [ ] Comprobar que pasan, con la integración.
- [ ] Commit `feat(infra): Tectonic compiler with timeout and clear errors`.

### Task 6: Almacén de documentos en disco

**Archivos:**
- Crear: `src/mathtutor/documents/store.py`.
- Tests: `tests/unit/documents/test_store.py` (con `tmp_path`).

**Interfaces:**
- **Produce:** `StoredFile`, `StoreError{code: "NO_ROOT"|"NOT_WRITABLE"|"IO"}` y
  `FileDocumentStore(root: Path | None, tex_dir: Path)`, que implementa `DocumentStore` de spec 03 §A6.
  Añade:
  - `save_tex(documento_id, tex: dict[str, str])`;
  - `remove(files: list[StoredFile])` para la saga.
- Subcarpetas por tipo: `serie_ejercicios` → `Ejercicios`, `apuntes` → `Apuntes`,
  `ejemplo_resuelto` → `Ejemplos`.

- [ ] Escribir los tests:
  - `test_guarda_en_subcarpeta_con_sha256`
  - `test_colision_mismo_dia_sufijo_2` (Review Focus 5)
  - `test_sin_raiz_no_root`
  - `test_check_no_encontrado_y_modificado`
  - `test_move_root_mueve_y_cuenta`
  - `test_remove_borra_lo_escrito`
- [ ] Comprobar que fallan.
- [ ] Implementar.
- [ ] Comprobar que pasan.
- [ ] Commit `feat(agent): document store with relative paths and SHA-256`.

### Task 7: Persistencia en el grafo (Documento, Valoracion)

**Archivos:**
- Crear: `src/mathtutor/graph/queries/v2/documento_*.cypher` y `valoracion_create.cypher`.
- Modificar:
  - `src/mathtutor/domain/memory.py`: `Documento` y `Valoracion` según spec 01 §2.1.11–12;
  - `src/mathtutor/graph/repositories.py` (Protocol);
  - `src/mathtutor/graph/memory_repository.py`;
  - `src/mathtutor/graph/mappers.py`;
  - `tests/fakes/` (el repositorio de memoria falso).
- Tests: `tests/contract/graph/test_documento_queries.py` (parámetros `$`) y
  `tests/integration/graph/test_documentos_neo4j.py`.

**Interfaces:**
- **Produce** en `MemoryRepository`:
  - `create_documento(d: Documento, conversacion_id: str, conceptos: list[str], patrones: list[str], version_de: str | None) -> Result[Documento, GraphError]`:
    crea `:GENERO`, `:TRABAJA`, `:ABORDA`, `:CONTIENE` (los ejercicios con `fuente="generado"`,
    `verificado=true`) y `:VERSION_DE`;
  - `get_documento(id) -> Result[DocumentoDetalle, GraphError]`, con valoraciones, conversación de
    origen, conceptos y patrones;
  - `list_documentos(tipo: str | None, texto: str | None, limite: int) -> Result[list[DocumentoResumen], GraphError]`;
  - `create_valoracion(v: Valoracion, documento_id: str) -> Result[Valoracion, GraphError]`;
  - `get_referencias(codigo: str, n: int) -> Result[list[Ejercicio], GraphError]`: ejercicios que no
    son `generado` del concepto. Devuelve una lista vacía hasta la fase 6; ya lo usa la anti-copia.
- `get_vecindario` ya lee los documentos: comprobar que ahora aparecen.

- [ ] Escribir los tests de contrato y de integración: crear, leer, listar por tipo y por texto,
  valorar, versión nueva enlazada, y un documento visible en el vecindario del concepto.
- [ ] Comprobar que fallan.
- [ ] Implementar.
- [ ] Comprobar que pasan, con la integración.
- [ ] Commit `feat(graph): persist documents, ratings and versions`.

### Task 8: Subflujo DocumentGeneration

**Archivos:**
- Crear:
  - `src/mathtutor/documents/generation.py`;
  - `src/mathtutor/agent/prompts/v2/documentos/`: `serie.j2`, `apuntes.j2`, `ejemplo.j2`,
    `regenerar_ejercicio.j2`, `corregir_latex.j2`.
- Tests: `tests/unit/documents/test_generation.py`, con `FakeAgentLLM.script_structured`,
  `FakeLatexCompiler`, el repositorio falso y `FileDocumentStore(tmp_path)`.

**Interfaces:**
- **Consume:** `AgentLLMFactory.for_role("chat").generate_structured(...)` (ver la firma en
  `llm/openai_compatible.py`); las Tareas 1–7; el briefing (`agent/conversation/briefing.py`).
- **Produce:**
  - `Encargo{tipo, encargo, conceptos, patrones, n_ejercicios: int | None, version_de: str | None}`;
  - `ResultadoGeneracion{documento: Documento, verificados: int, descartados: list[str]}`;
  - `DocumentGeneration(llm_factory, sympy, compiler, store, memory, clock, prompts)` con
    `async run(encargo, conversacion_id, on_progress: Callable[[str], Awaitable[None]]) -> Result[ResultadoGeneracion, GenerationError]`.
    - `GenerationError.code`: `NO_FOLDER`, `LLM`, `ALL_DISCARDED`, `COMPILE`, `STORE`, `GRAPH`.
    - `on_progress` recibe textos como "Verificando ejercicio 3/5…" y "Compilando PDF…".

- [ ] Escribir los tests:
  - `test_serie_feliz_dos_pdfs_y_nodo` (5 verificados, 2 archivos, nodo con `verificacion_json`)
  - `test_sin_carpeta_falla_antes_del_llm` (Review Focus 2: el LLM falso registra 0 llamadas)
  - `test_ejercicio_falla_3_veces_se_descarta_y_se_informa`
  - `test_reparto_incorrecto_pide_correccion_y_cuenta_reintento`
  - `test_compile_falla_reintenta_con_log_max_2`
  - `test_store_ok_grafo_falla_borra_archivos` (saga)
  - `test_progreso_emitido`
  - `test_regenerar_crea_version_2`
- [ ] Comprobar que fallan.
- [ ] Implementar.
- [ ] Comprobar que pasan.
- [ ] Commit `feat(agent): verified document generation subflow`.

### Task 9: Herramienta `generar_documento`, eventos y cableado

**Archivos:**
- Modificar:
  - `src/mathtutor/agent/conversation/tools.py`: herramienta con el input de spec 03 §A8;
  - `src/mathtutor/agent/conversation/events.py` / `service.py`: `tool.progress` y `document.created`
    con `DocumentoResumen` y archivos;
  - `src/mathtutor/agent/wiring.py`: construye `TectonicCompiler`, `FileDocumentStore` y
    `DocumentGeneration` desde `Settings`;
  - `src/mathtutor/agent/prompts/v2/conversation/`: el system prompt menciona cuándo generar.
- Tests:
  - `tests/unit/agent/conversation/test_tools_documento.py`;
  - `tests/contract/api/v2/test_ws_document_events.py`: un turno guionizado que llama a
    `generar_documento` emite `tool.progress` y `document.created`.

**Interfaces:**
- **Produce:** la salida de la herramienta, `{documento_id, resumen, verificados, descartados}`, y el
  payload del evento `document.created`: `{documento_id, titulo, tipo, archivos: [{variante, paginas}], verificados, total, descartados, por_que}`.

- [ ] Escribir los tests.
- [ ] Comprobar que fallan.
- [ ] Implementar.
- [ ] Comprobar que pasan.
- [ ] Commit `feat(agent): generar_documento tool with progress and document events`.

### Task 10: API de documentos y carpeta en Ajustes

**Archivos:**
- Crear: `src/mathtutor/api/routes/v2/documents.py` y `src/mathtutor/api/schemas/v2/documents.py`.
- Modificar:
  - `api/main.py` (router);
  - `api/routes/v2/settings.py` y `schemas/v2/settings.py`: `documents_root` en `AjustesIn` y
    `AjustesOut`; al guardar se valida que la carpeta existe y es escribible (422 si no), y se pregunta
    mover o dejar con `mover_documentos: bool`.
- Tests: `tests/contract/api/v2/test_documents_api.py` y `test_settings_api.py`.

**Interfaces:**
- **Produce** los endpoints de spec 05 §14.1:
  - `GET /api/v2/documents?tipo=&q=`;
  - `GET /{id}`: detalle con estado de cada archivo (`ok|no_encontrado|modificado`);
  - `GET /{id}/files/{variante}`: `FileResponse` `application/pdf`, solo si `check` es ok; 404 si no;
  - `POST /{id}/rating`: `{positiva, motivo?, comentario?}` con el `motivo` de spec 01 §2.1.12;
  - `POST /{id}/regenerate`: 202 con el `turn_id`; la nueva versión llega por WebSocket;
  - `POST /{id}/reveal`: `explorer.exe /select,<ruta Windows>` vía `wslpath -w` en WSL y `explorer` en
    Windows; 501 en otros sistemas.

- [ ] Escribir los tests:
  - listar y filtrar;
  - servir el PDF;
  - archivo borrado → `no_encontrado` y 404 en `/files`;
  - path traversal en `variante` → 422;
  - valorar y que la valoración aparezca en el detalle;
  - carpeta inexistente → 422.
- [ ] Comprobar que fallan.
- [ ] Implementar.
- [ ] Comprobar que pasan.
- [ ] Commit `feat(api): documents endpoints and documents folder setting`.

### Task 11: UI — tarjeta de documento, Archivo y visor PDF

**Archivos:**
- Crear:
  - `src/mathtutor/ui/static/js/documents.js`;
  - `src/mathtutor/ui/static/vendor/pdfjs/` (versionado, como KaTeX);
  - una entrada en `scripts/vendor_ui_assets.py`.
- Modificar: `ui/static/js/app.js`, `ui/static/css/app.css` y `ui/templates/index.html`.
- Tests: `tests/contract/ui/test_ui_routes.py`: se sirven `pdf.min.mjs` y el worker, y el index los
  referencia. Prueba manual en el navegador con el servidor de demo, con el compilador falso o real.

**Interfaces:**
- **Consume:** el evento `document.created` y los endpoints de la Tarea 10.
- **Tarjeta (spec 05 §9.3):**
  - título, "✓ N/M verificados", "por qué";
  - botones Abrir enunciados / Abrir soluciones / Mostrar en carpeta;
  - 👍/👎 con motivo;
  - "uno descartado: …" si los hay (§13).
- **Archivo (§8.3):**
  - árbol Ejercicios / Apuntes / Ejemplos por fecha, con búsqueda;
  - una serie es un elemento con dos PDFs;
  - "no encontrado" con "Quitar del archivo" (solo oculta en la UI de momento; anotarlo como deuda si
    hace falta un endpoint).
- **Visor (§9.7):** zoom, página anterior/siguiente, buscar, y pantalla completa con fondo oscuro,
  ajuste a alto y flechas.
- **Ajustes:** campo "Carpeta de documentos" con un texto de ayuda sobre la ruta Windows (`C:\…`) y su
  equivalente en WSL.

- [ ] Descargar PDF.js (**pedir permiso al usuario, indicando versión, origen y tamaño**).
- [ ] Escribir los tests de rutas.
- [ ] Implementar la UI.
- [ ] Probarla en el navegador a 1366×800: generar → tarjeta → abrir → pantalla completa → valorar →
  Archivo; consola sin errores.
- [ ] Commit `feat(api): document card, archive tab and PDF viewer in the web UI`.

### Task 12: Cierre

- [ ] `verify.sh` completo y la integración (Neo4j + Tectonic) en verde.
- [ ] Specs:
  - marcar las casillas de spec 02 §A5 y spec 03 (A3–A6, A9);
  - spec 05 §18: fase 4 ✅;
  - anotar las decisiones tomadas en las tareas (p. ej. "Quitar del archivo" solo en la UI, la búsqueda
    de Tectonic en `PATH`).
- [ ] Actualizar MEMORY.md (fase 4: completado, decisiones, deuda, próximos pasos), el README
  (documentos en el Quick Start) y AGENTS.md §3.2 (`documents/`).
- [ ] PR contra `master`; no fusionar sin que lo pida el usuario.
