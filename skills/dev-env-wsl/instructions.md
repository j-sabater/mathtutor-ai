# Skill: dev-env-wsl — Entorno de desarrollo (Windows + WSL)

> Léela antes de ejecutar ruff, mypy, pytest o cualquier `make` en este repo.

## 1. Dónde vive cada cosa

- El repo está en Windows: `C:\Users\minis\Documents\Apuntes\mates`
  (en WSL: `/mnt/c/Users/minis/Documents/Apuntes/mates`).
- El **`.venv` es de Linux** (Python 3.12, `bin/`, `lib64/`): se creó en WSL.
  Ni el Python de Windows ni Git Bash pueden usarlo, y en Windows no hay `uv`.
- Docker y Neo4j (`make up`, `make seed`, `make dev`) también corren en WSL.

**Regla**: toda herramienta Python del proyecto se lanza dentro de WSL.

## 2. Verificación completa (Definition of Done, AGENTS.md §2.3)

Desde Git Bash / PowerShell en Windows:

```bash
wsl.exe -e bash -lc '"$(wslpath "C:\Users\minis\Documents\Apuntes\mates")"/skills/dev-env-wsl/scripts/verify.sh'
```

- Ejecuta: `ruff check --select=E,F,W,I,UP,B,C4`, `ruff format --check`,
  `mypy --strict src/` y `pytest -q tests/unit tests/contract`.
- Sigue aunque un paso falle y al final resume `RESULTADO: TODO OK` o la lista de fallos
  (código de salida 0/1).
- `--fast` omite los tests (solo ruff + mypy).
- Línea base conocida (2026-12-17, commit `498cb3a`): **201 passed, 4 skipped**.
- Integración (Docker en WSL): `pytest -m integration tests/integration` → **4 passed** (~1 min).
  Los 4 skip son los tests de interrupt de `ReviewOCRNode`, que necesitan un checkpointer real.

Para un comando suelto:

```bash
wsl.exe -e bash -lc 'cd "$(wslpath "C:\Users\minis\Documents\Apuntes\mates")" && source .venv/bin/activate && <comando>'
```

## 3. Worktrees (`.claude/worktrees/*`)

- El worktree **no tiene `.venv` propio**: se usa el del checkout principal.
  `verify.sh` lo localiza solo (sube desde `.claude/worktrees/<nombre>` hasta la raíz).
- Dentro de WSL, `git` **no funciona** en un worktree: su fichero `.git` guarda una ruta
  de Windows (`C:/...`). Haz las operaciones git desde Windows (Git Bash / PowerShell).
- El paquete `mathtutor` está instalado en modo editable **apuntando al checkout
  principal**. Sin `PYTHONPATH=src`, pytest y mypy probarían el código de *otra* rama.
  `verify.sh` exporta `PYTHONPATH=<worktree>/src`. Si lanzas comandos a mano, hazlo tú.
- Para mypy, `pyproject.toml` ya fija `mypy_path = 'src'` y el paquete incluye `py.typed`.

## 4. Trampas conocidas

| Síntoma | Causa | Qué hacer |
|---|---|---|
| `git diff`/`git add` fallan con `cannot hash ... prompts/versions/current` | Symlink en bucle (arreglado en `d201c17`) | `versions/current` debe ser symlink a `v1.0.0`; en Windows (`core.symlinks=false`) es un fichero de texto y `PromptRegistry` usa la versión `v*` más alta |
| Cientos de avisos `LF will be replaced by CRLF` | `core.autocrlf=true` en Windows | Son ruido. Para ver cambios reales: `git diff --ignore-cr-at-eol` |
| `ruff format --check` falla en casi todo `src/` sin cambios visibles | Copia de trabajo con CRLF (ruff exige `line-ending = "lf"`) | `.gitattributes` (`* text=auto eol=lf`) lo evita (añadido el 2026-12-17); en un árbol antiguo: `sed -i 's/\r$//'` sobre los ficheros de `git ls-files --eol \| grep w/crlf` |
| Scripts `.sh` fallan con `$'\r': command not found` | CRLF en scripts bash | `.gitattributes` fuerza LF en todo el repo; si no, `sed -i 's/\r$//' fichero.sh` |
| Test async no se ejecuta / se salta | `asyncio_mode = "strict"` | Marca los tests async con `@pytest.mark.asyncio` |
| `PytestCollectionWarning: TestRelationDTO` | El DTO de `graph/repositories.py` empieza por `Test` | Ruido conocido, inofensivo |
| Errores de import de `anthropic`/`openai`/`ollama`/`pix2text` | Proveedores opcionales, no instalados en el venv | Esperado; mypy los ignora vía overrides |

## 5. Al terminar

Si cambias algo de esta skill (rutas, línea base de tests, trampas nuevas), actualízala en el
mismo commit y anótalo en `MEMORY.md`.
