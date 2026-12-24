# MEMORY.md — Memoria de Trabajo del Agente CLI

> **Actualiza este archivo al terminar cada tarea** (ver `AGENTS.md` sección "Forma de trabajar y Memoria").

---

## Estado actual (2026-12-25)

- **Rama**: `feat/fase4-documentos`, PR #8 abierto contra `master`. No se fusiona hasta que el tutor pruebe la app. PRs #1–#7 fusionados.
- **Fases** (spec 05 §18): 1–5 hechas; 6 (importar EvAU), 7 (escritorio) y 8 (experimento) pendientes.
- **Tests**: 1138 unit + contract, ruff y mypy limpios. Integración: 50 passed (Neo4j y Tectonic reales). Todo el 2026-12-25.
- **App real**: arranca con NVIDIA y `nvidia/nemotron-3.5-lightning-30b-a3b` ("Probar": herramientas sí, `json_schema` no, visión no).
- **Prueba real**: la petición de 13 ejercicios sale con NVIDIA en un solo documento, 13/13 verificados en unos 2 min (tres ejecuciones, 2026-12-24 y 25), y "Regenerar" crea la versión 2 con los mismos bloques, también 13/13. Falta que el tutor lo pruebe.

---

## Material de referencia EvAU/PAU Madrid (2026-12-18, PR #7 fusionado)

- [x] `reference/evau-madrid/`: 45 PDFs oficiales de Matemáticas II (2017 → modelo 2027), versionados en git. Fuentes (UCM, UPM y UC3M) y huecos en `reference/evau-madrid/index.md`. Es la entrada en bruto de la fase 6 (importar EvAU, spec 05); aquí no hay código de importación.
- Cada PDF contiene el enunciado y las soluciones/criterios oficiales en el mismo fichero. Nombre: `AAAA-{modelo|ordinaria|extraordinaria}[-coincidencias].pdf` (AAAA = año del examen).
- Hay un cambio de formato: 2017–2024 EvAU (LOMCE) y 2025+ PAU (LOMLOE). pypdf extrae el texto, pero estropea tildes y fórmulas, así que la importación necesitará OCR o retranscripción a LaTeX.
- Hueco: 2010–2016 sin copia oficial (solo webs de terceros, no descargado).

## Fase 4 — Documentos y PDF (2026-12-22, rama `feat/fase4-documentos`)

> Trabajo autónomo (el arquitecto no estaba): las dudas las resolvió el controlador con rulings R1–R34 (R35 y R36 salieron de la prueba del tutor; resumidos abajo; el registro completo es local y no está en el repo). Revisar las decisiones de abajo.

### Completado
- [x] Paquete `src/mathtutor/documents/`: modelos A3, verificación A4 (SymPy en proceso aparte con timeout real), anti-copia A9, plantillas LaTeX v1 + `TectonicCompiler`, `DocumentStore` A6.
- [x] Subflujo `DocumentGeneration` (spec 02 §A5): plan → verify → anticopy → render → compile → store, con saga de borrado.
- [x] Herramienta `generar_documento`, eventos `tool.progress` / `document.created`, nodos `Documento` y `Valoracion` en el grafo (`create_documento`, `get_documento`, `list_documentos`, `create_valoracion`, `get_referencias`).
- [x] API v2 `/documents` (lista con filtros, detalle, PDF, valoración, regenerar, abrir en el explorador) y carpeta de documentos en Ajustes (mover los documentos de la app).
- [x] UI: tarjeta de documento, pestaña Archivo, visor PDF.js con pantalla completa, restauración de tarjetas al reabrir una conversación, demo sin Neo4j ni LLM (`tests/fakes/demo_ui.py`).
- [x] Specs 01, 02, 03 y 05 puestas al día con los rulings; README y AGENTS.md sincronizados.
- [x] Revisión final de la rama y ola de correcciones: timeout de la primera compilación (I-1), códigos de conceptos/patrones validados antes del LLM (I-2), raíz explícita en la saga de guardado (I-3), "Procedimiento" marcado como no verificado (I-4), sin CORS y con comprobación de `Origin` (R31), R28a/b, burbuja de "Regenerar" para el tutor (M-5), `killpg` ausente en Windows (M-3) y specs alineadas con el código (M-6).

### Decisiones
- **R8**: convexa = `f''>0` (∪), cóncava = `f''<0` (∩) (convención LOMLOE/EvAU de Madrid). Si el tutor usa la contraria, un cambio de una línea en `sympy_ops._INTERVALOS`.
- **R15 (sustituye R13)**: todo fragmento matemático, en cualquier campo, pasa por un tokenizador con lista blanca de secuencias de control y entornos (tope 2000 caracteres, llaves 50); el render no llama a latex2sympy. **R16**: el render mapea `\sin`→`sen`, `\tan`→`tg`, arcos y coma decimal.
- **R17–R20** (compilador): filtro de primitivas de ficheros y de construcción de nombres de control, y **lista blanca de preámbulos** (el preámbulo de las plantillas es constante; el v1 se deriva de `_base.tex.j2`). Tectonic se invoca con `-X compile --untrusted`, se busca en `PATH` y se mata el árbol entero al vencer el timeout o cancelar.
- **R21**: los nombres finales se reclaman con `O_CREAT|O_EXCL` (sin `os.link`, que falla en exFAT/SMB); colisión → ` (2)`, ` (3)`…
- **R24**: `MAX_INTENTOS = 4` (inicial + 3 regeneraciones); compilación: 2 reintentos con el log.
- **R25/R26**: cambiar la carpeta con "Mover" mueve solo los PDFs de la app (lista por documento del grafo, no barrido de la carpeta), actualiza `raiz_documentos` por id y deshace exactamente eso si el grafo falla; un archivo ausente en disco se omite.
- **R27**: `GET /api/v2/documents?conversation_id=` y los elementos de la lista llevan `verificacion`; la UI restaura las tarjetas al reabrir.
- **R22/R23**: `INTEGRAL_DEFINIDA` en el dominio; `get_referencias` devuelve el banco del seed para la anti-copia. **R9**: la regla 3 de la anti-copia compara solo la prosa (≥ 8 palabras, umbral 0.8).
- Dependencias/binarios: **PDF.js 6.5.438** versionado en `ui/static/vendor/pdfjs` (SHA-512 comprobado); **Tectonic 0.17.0** (musl) en `~/.local/bin` de WSL, caché de paquetes calentada; **pypdf** añadida (tests de PDF).
- "Quitar del archivo" solo oculta el documento en la UI (`localStorage`).
- **R28** (cosméticas): (a) el PDF de enunciados muestra la fórmula `objetivo` solo si el enunciado no trae `$…$` (soluciones sin cambios; afecta también a "Para practicar" de los apuntes, que usa la misma macro); (b) la tarjeta resume cada descarte en una línea para el tutor ("Ejercicio 3/5: SymPy no confirmó la solución") y pliega el detalle de SymPy en un `<details>` (solo `textContent`).
- **R30**: timeout de compilación 300 s mientras la caché de Tectonic (`app_data_dir/tectonic-cache`) falta o está vacía y 60 s después; `COMPILE_TIMEOUT_FIRST_RUN_SECONDS` / `COMPILE_TIMEOUT_SECONDS`.
- **R31**: sin `CORSMiddleware` (la UI es del mismo origen). `api/origin_guard.py` rechaza con 403 las peticiones que no son `GET`/`HEAD`/`OPTIONS` y los WebSocket con un `Origin` presente y ajeno (esquema + `Host`); sin `Origin` (CLI, tests) pasan. El token de sesión de spec 05 §6.2 sigue para la fase 7.
- **R33** (DNS rebinding): el mismo middleware exige en todo HTTP (también `GET`) y WebSocket un `Host` de loopback (`localhost`, `127.0.0.1`, `::1`, cualquier puerto) o de `ALLOWED_HOSTS` (comas, vacío por defecto); si no, 400 `INVALID_HOST` / cierre 1008. Se extendió `origin_guard` en vez de usar `TrustedHostMiddleware` (que parte el puerto con `split(":")`, rompe `[::1]`, y en WebSocket responde con HTTP). La app de test añade `testserver` (`create_app(extra_hosts=…)`).
- **R34**: `APP_HOST` sigue en `0.0.0.0` (acceso WSL→Windows); deuda para la fase 7 junto al token de sesión.
- **R35** (prueba del tutor en la demo): la solución dice qué resuelve: `(f)' = f'` en derivadas, `objetivo = solución` en integrales y límites; el PDF de soluciones tampoco repite la fórmula si el enunciado la trae.
- **R36**: tipos `area_recinto` (objetivo `A`) y `volumen_revolucion` (objetivo `V`, giro alrededor del eje X). `planteamiento_latex` = `[f, g]` o `[f, g, [a, b]]` (el eje es `0`); SymPy calcula cortes, parte en los ceros del integrando y suma valores absolutos (`sympy_ops.recinto`). El volumen exige que el recinto no cruce el eje. Volúmenes etiquetados con `INT-04` (no hay concepto propio en el seed). Sin giro alrededor del eje Y (fuera del temario habitual).
- **R32**: la sección "Procedimiento" de los apuntes lleva siempre la nota "Fórmulas generales y texto no verificados por SymPy" (no se verifican reglas generales); el preámbulo no cambia (R20).
- **I-2**: `generar_documento` comprueba los códigos de conceptos y patrones (`existing_conceptos` / `existing_patrones`) antes de llamar al LLM; si falta alguno devuelve `INVALID` nombrándolos.
- **I-3**: la saga pasa la raíz capturada al empezar a `save(…, raiz=)` y `remove(…, raiz=)`. Si el tutor cambia la carpeta durante una generación, el documento queda en la carpeta de partida (como con "Dejarlos") y la compensación nunca borra en la nueva. Se eligió la raíz explícita y no un cerrojo: es más simple, y `move_root` solo mueve documentos que ya están en el grafo.

### Prueba real de los 13 ejercicios (2026-12-24)
Petición del tutor (5 integrales definidas, 5 áreas con enunciado, 3 volúmenes) contra NVIDIA, con un Neo4j temporal. Lo que falló y cómo quedó (spec 03 §A1.3, §A3.1):
- **R37**: el modelo razonaba sin fin (más de 14 min en la primera llamada) → salida estructurada sin razonamiento en NVIDIA y espera máxima de 300 s sin reintento.
- **R38**: el orden de fácil a difícil lo pone la app; las series por bloques se ordenan dentro de cada bloque y, con más de 5 ejercicios, cada nivel puede desviarse en 1.
- **R39/R40**: `"None"` en campos opcionales, barras de LaTeX sin escapar, campos de más y listas en lugar de un objeto se arreglan antes de validar (`llm/json_repair.py`).
- **R41**: en integrales definidas, áreas y volúmenes la solución y los pasos los escribe SymPy (`documents/solver.py`); el modelo se equivocaba en las cuentas.
- **R42**: el enunciado y lo que se resuelve tienen que ser el mismo problema (`documents/enunciado.py`): curvas, intervalo, eje de giro y condiciones añadidas («por encima del eje»). Antes, un PDF podía llevar una solución correcta de otro problema. El intervalo y la integral se leen también en prosa («entre `$0$` y `$3$`»): rechazarlos descartaba casi toda una serie correcta. De 183 ejercicios reales acepta 148; los rechazos se revisaron a mano.
- **R43**: `generar_documento` admite `bloques` y pide cada uno por separado; en una sola llamada el modelo entregaba 11 o 9 de 13. Sin repetidos dentro del documento.
- **Regenerar**: el encargo original (texto, número y bloques) se guarda con el documento (`Documento.encargo_json`) y se repite tal cual.

### Deuda técnica / pendiente
1. **Verificación SymPy** (T2/T3): la regla de indeterminación es incondicional (rechaza `lim 1/x` en ∞); integrales impropias siempre rechazadas; pasos de límites comprobados solo por valor; pasos numéricos "aparecen en algún sitio"; monotonía degenerada `{0}` aceptada; falsos rechazos seguros (`ln(x²)=2ln x`, estudios trigonométricos, bordes de `√x`, huecos, `n` como `lim(f−mx)`); sustitución lineal de logaritmos puede ocultar huecos evitables (nunca saltos ni valores erróneos); el signo fusionado en K marca `x/(x²−1)` frente a `x/(x²+1)` como copia (reintento); valores exactos justo por encima de 30 dígitos rechazados; `_cota_log10` sobrerrechaza exponentes con constantes pequeñas; `\int … 1 dx` mal parseado (falso rechazo); la comprobación de continuidad cuesta 2,5–4 s por candidato periódico (poco margen sobre 10 s); todo punto de entrada necesita el guard `__main__` (forkserver); arranque en Windows (spawn) sin probar; antlr4 emite avisos de deprecación en pytest.
2. **Render/compilador** (T4/T5): `\\*[…]` evita el tope de longitud y la coma decimal; `\hline` fuera de `array` solo falla al compilar; sustitutos sueltos/Cn/Co pasan el chequeo de prosa (error de codificación al escribir el `.tex`); la normalización del preámbulo trata NBSP como espacio; `\RequirePackageWithOptions`/`\LoadClass` pasan el filtro del cuerpo (fallan al compilar).
3. **Almacén** (T6/T10): el rollback de `move_root` deja carpetas destino vacías; un corte a mitad de escritura deja un PDF truncado (`check` → `modificado`); la raíz con otra grafía (mayúsculas/separadores de Windows) no se mueve con "Mover"; una ruta corrupta que escapa aborta todo el movimiento con 409 sin nombrar el documento; si falla guardar `config.json` el rollback es de mejor esfuerzo; "revelar" mata el proceso sin esperarlo.
4. **Generación** (T8/T9): `get_referencias` solo captura `ValueError` (una fila con dificultad/tiempo nulos lanza `TypeError` y rompe toda la generación: capturar `TypeError`/`KeyError`); el reemplazo debe coincidir exactamente con la dificultad planificada (más estricto que A3.1); `generation.py` ronda las 1260 líneas y `verification.py`, las 1150 (separar la normalización y los recintos); `.tex` obsoleto si falla el render en la última ronda; `_limpiar_log` distingue mayúsculas y no cubre rutas 8.3 de Windows; sin `compile.log` si no se guardó el `.tex`; coincidencia por subcadena en el código de error de compilación y un fallo inesperado del compilador se muestra como "Tectonic no está instalado" (M-4: añadir `compile_code` a `GenerationError`); un `NOT_FOUND`/`CONFLICT` de `create_documento` llega al modelo como texto genérico (M-8, menos probable tras I-2); runner SymPy sin cerrar en `build_document_generation`; en Windows nativo solo se mata el proceso hijo de Tectonic, no el árbol (fase 7: `taskkill /T` o Job Object).
5. **Regenerar** (T10/T11): repite el encargo guardado con el documento (`encargo_json`); los creados antes del 2026-12-25 no lo tienen y se aproximan con el título y el total; la tarjeta de regeneración no entra en el checkpoint; la v2 no lleva insignia de versión y se lista aparte (no agrupada bajo la v1).
6. **UI** (T11): el Archivo pide el detalle de cada elemento para el estado del archivo (añadirlo a la lista); `documents.js` ronda 930 líneas; sin trampa de foco en la pantalla completa CSS de respaldo; el MIME de `.mjs` depende de `mimetypes` (el registro de Windows puede cambiarlo: registrarlo explícitamente en la fase 7); una tarjeta restaurada queda mal colocada si falló la respuesta final del LLM tras el documento; la restauración usa `limit 100` y no muestra `por_que`; "Quitar del archivo" solo en `localStorage`.
7. **Pendientes de producto**: `uv.lock` sin regenerar (lista extras retirados); Playwright/E2E sin instalar; un solo modelo por proveedor (rol chat y visión); `APP_HOST=0.0.0.0` por defecto expone la API sin autenticación a la red local (frenada por R33 salvo `ALLOWED_HOSTS`; R34: decidir en la fase 7 con el token de sesión).

8. **Specs sin implementar** fuera de las fases 6–8: registro de consumo del LLM (spec 03 §A1.4), capacidades guardadas en `config.json` (§A1.2), CI (spec 04 §A8).
9. **PDF de soluciones** (visto en la prueba real): "texto explicativo no verificado" se repite en cada paso, aunque en integrales, áreas y volúmenes esos textos los escribe la app; con bloques, el "por qué" junta el de cada uno y sale largo. Si un bloque no cumple el reparto de dificultad en 4 intentos, falla el documento entero.

### Próximos pasos (en el orden del arquitecto)
1. **Usar la app** con el proveedor real para encontrar fallos (áreas y volúmenes, series, apuntes y ejemplos; probar Tectonic, la carpeta de documentos y la valoración).
   La primera generación real con `make dev` usa la caché fría de `app_data_dir/tectonic-cache` (R30): comprobar que termina en < 300 s.
2. **Fase 7** — app de escritorio: pywebview, supervisor de Neo4j, empaquetado con Tectonic, diálogo nativo de carpeta, token de sesión.
3. **Deuda técnica**: tests E2E con Playwright, regenerar `uv.lock`, un modelo por proveedor, y la lista de arriba.
4. **Fase 8** — experimento grafo vs log plano (spec 04 §A5). La fase 6 (importar EvAU) sigue pendiente.

---

## Fase 3.1 — Ajustes editables (2026-12-19, rama `feat/settings-editable`)

### Completado
- [x] Ajustes funcionales desde la UI: proveedor (NVIDIA / LM Studio), URLs, API key, modelo de conversación y de visión (con "Cargar modelos del proveedor"), "Probar" por rol. Se aplican en caliente: `AgentLLMFactory.reconfigure`, `ConversationService.set_proveedor` y `app.state.settings`.
- [x] `core/user_config.py`: `config.json` (sin secretos) + `SecretStore` (`KeyringSecretStore` / `FileSecretStore`). `effective_settings` se aplica al arrancar la API y `mathtutor chat`. Dependencia nueva: `keyring>=25`.
- [x] API: `PUT /api/v2/settings`, `POST /api/v2/settings/llm/models`, `POST /api/v2/settings/llm/test?role=chat|vision`; `llm/catalog.py` (`list_models`).
- [x] UI: estáticos con `?v=<mtime>` (el navegador ya no sirve JS viejo tras actualizar); el WebSocket deja de reconectar si la conversación ya no existe (antes reintentaba para siempre).
- [x] Tests: `tests/unit/core/test_user_config.py`, contrato de ajustes ampliado. `verify.sh` TODO OK (415 passed), integración 32 passed. Probado en el navegador con el servidor de demo.

### Decisiones
- Opción A del arquitecto: `keyring` en Windows; en WSL (backend `fail`) la key va a `secrets.json` con permisos 600 en la carpeta de datos. Anotado en spec 05 §8.4.
- `nvidia_api_key` en `PUT`: ausente = no tocar, `""` = borrar. Un modelo vacío deja ese rol sin configurar (aunque `.env` tenga uno).
- El catálogo de modelos acepta la key escrita aún sin guardar, para poder elegir modelo antes de guardar.
- `test_env`: `build_v2_env` usa una carpeta de datos temporal; los tests nunca escriben en la carpeta real.

### Próximos pasos
1. Probar con NVIDIA real cuando sus servidores respondan (catálogo y "Probar" con key válida).
2. Fase 4 (spec 05 §18): documentos, Tectonic, archivo y visor PDF.
3. README, AGENTS.md y specs 03/04/05 sincronizados con el estado real el 2026-12-20.

### Incidente
- Al quitar los worktrees de las fases 2 / 2.1 / spec05 se perdió el `.env` (estaba en uno de ellos): `git worktree remove` borra los archivos ignorados sin avisar. **Antes de quitar un worktree, mirar también `git status --ignored`.** Con los ajustes editables la key ya no depende de `.env`.

---

## Fase 3 — MVP de la interfaz web (2026-12-18, rama `feat/ui-mvp`)

> Trabajo autónomo (el arquitecto no estaba). **Todas las decisiones no cubiertas por spec 05 están en "Decisiones tomadas sin consultar"**: revisarlas.

### Completado
- [x] `master` tras fusionar los PR #2 y #3 (`b0b41a5`), verificado en una copia limpia: `verify.sh` TODO OK (380 passed) e integración 31 passed.
- [x] Alcance: spec 05 fase 3 (chat con streaming, tarjetas de propuesta y ajustes) + fase 5 (panel del grafo). Se sirve en `http://localhost:8000/` con `make dev`.
- [x] Backend: `GET /api/v2/graph` (nodos con dominio, número de observaciones, última fecha, `pendiente`, y aristas prerrequisito → dependiente; query `memoria/grafo_panel`, spec 01 §4.10 sin APOC) y `GET /api/v2/graph/concepts/{codigo}` (detalle = `get_vecindario`). `GET /api/v2/settings` (sin secretos) y `POST /api/v2/settings/llm/test` (`factory.probe`). `GET /` (Jinja2) y `POST /ui/render` (Markdown → HTML seguro con las fórmulas protegidas). Estáticos en `/static`.
- [x] `mathtutor/ui/`: `render.py` (markdown-it-py, `html=False`), `colors.py` (escala de dominio en OKLCH), `routes.py`, `templates/index.html`, `static/css/app.css`, `static/js/{app,graph,math}.js`.
- [x] UI: tres columnas (Conversaciones|Archivo · chat · visor plegado), barra lateral redimensionable, crear/renombrar/archivar conversaciones, línea de estado, historial, streaming por WS con indicadores de herramientas, tarjetas Aprobar / Editar (nivel final exacto, resumen, patrones) / Descartar / Revertir que se refrescan con `memory.updated`, error con "Reintentar", aviso `llm.unavailable`, chat desactivado si no hay modelo, modal de Ajustes con "Probar".
- [x] Panel del grafo: SVG propio con layout por capas; color por dominio, contorno discontinuo si hay propuesta pendiente, tooltip (nombre, dominio a 2 decimales, observaciones, última fecha), arrastrar/rueda/⌂, ⤢ maximizar, ✕ cerrar, clic → detalle (prerrequisitos, observaciones, documentos, frecuencia EvAU); se refresca en vivo.
- [x] Probado en el navegador con un servidor de demo (alumna `alumna_grande.json` + LLM guionizado): enviar → streaming → propuesta → aprobar → grafo actualizado; editar con 0.55; historial al recargar; ajustes y probar; sin errores en consola.
- [x] Tests nuevos: `tests/unit/ui/` (render, colores), `tests/contract/ui/test_ui_routes.py`, `tests/contract/api/v2/test_graph_api.py`, `test_settings_api.py`, `test_get_grafo_panel` (integración).

### Decisiones tomadas sin consultar
1. **Sin librerías de terceros en el navegador.** KaTeX, HTMX, Alpine y Cytoscape no están en la máquina y descargar exige permiso: JS sin build ni dependencias (spec 05 §20 deja los componentes al implementador).
2. **KaTeX versionado en el repo** (decidido con el arquitecto el 2026-12-19): `scripts/vendor_ui_assets.py` lo baja del registro npm (0.16.22, comprueba el SHA-512) a `static/vendor/katex/` con su `LICENSE` (MIT). Solo fuentes `.woff2` (600 KB en total). La página lo detecta sola; sin él las fórmulas se ven como código LaTeX resaltado (el respaldo de spec 05 §9.1).
3. **Grafo con SVG propio** en lugar de Cytoscape: layout por capas (Kahn + baricentro), sin animaciones.
4. **Markdown en el servidor** (markdown-it-py sin HTML crudo) en lugar de nh3, que no está instalado. Durante el streaming se muestra texto plano y al terminar se sustituye por el render.
5. ~~Ajustes de solo lectura~~ → editables desde la fase 3.1. La API key nunca se devuelve.
6. **Token de sesión (§6.2) aplazado** a la fase de escritorio. Ojo: `app_host` por defecto es `0.0.0.0`; para usarla solo en local, `APP_HOST=127.0.0.1`.
7. `pendiente` se calcula en Python a partir de las propuestas pendientes (sin APOC).
8. Colores OKLCH calculados en Python y enviados al cliente como 20 paradas; el cliente interpola en RGB entre paradas contiguas.
9. "Reintentar" reenvía el mismo texto: el mensaje del tutor puede quedar duplicado en el historial.
10. `llm.unavailable` muestra un aviso con la alternativa LM Studio (desde la fase 3.1 el proveedor se cambia en Ajustes).
11. Detalle del concepto: 10 observaciones y 10 documentos como máximo.
12. ~~Pestaña Archivo y visor vacíos~~ → hechos en la fase 4.
13. Se abre la primera conversación activa al arrancar; si no hay, la primera frase enviada crea una.
14. El tooltip del grafo dice "sin datos" para dominio nulo, y el nodo se pinta gris.

### Deuda técnica / pendiente
1. Fase 4 (documentos, PDF, visor, archivo), fase 6 (importar EvAU) y fase 7 (escritorio: pywebview, keyring, token, ajustes editables) sin empezar.
2. Sin tests E2E del navegador (Playwright no instalado); la UI se ha probado a mano.
3. El camino de error ("Reintentar", `turn.failed`) solo está cubierto por los tests del backend, no se ha visto en el navegador.
4. El título automático de la conversación conserva el LaTeX crudo del primer mensaje (`Ha derivado $\si…`).

### Próximos pasos
1. Revisar las decisiones de arriba y probar con NVIDIA real.
2. Fase 4: generación de documentos y visor PDF.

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
- `sympy_ops.preprocess_latex` solo normaliza LaTeX → LaTeX.
- mypy estricto completo: `mypy_path = "src"` + `src/mathtutor/py.typed`; `SymPyExpr: TypeAlias = Any` (SymPy no publica tipos). Cero `# type: ignore` en `src/`.
- `asyncio_mode = "strict"`: los tests async llevan `@pytest.mark.asyncio`.
- `.gitattributes` con `* text=auto eol=lf` (sin él `ruff format --check` falla en Windows).
- Skill `skills/dev-env-wsl/`: el `.venv` vive en WSL; en worktrees usar el `.venv` compartido con `PYTHONPATH=src`; git de WSL no sirve en worktrees (usar Git Bash de Windows).
- `graph/session.py` mantiene un singleton de módulo (P4), solo para la CLI.
- La historia completa de la fase 1 (pipeline v1, ya retirado) está en git: ver `git log` antes de `chore/remove-v1-pipeline`.

---

*Última actualización: 2026-12-23 — documentación sincronizada con el código*
