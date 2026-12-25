# Skill: dev-env-wsl — Entorno de desarrollo (Windows + WSL)

> Léela antes de ejecutar ruff, mypy, pytest o cualquier `make` en este repo.

## 1. Dónde vive cada cosa

- El repo está en Windows: `C:\Users\minis\Documents\Apuntes\mates`
  (en WSL: `/mnt/c/Users/minis/Documents/Apuntes/mates`).
- El **`.venv` es de Linux** (Python 3.12, `bin/`, `lib64/`): se creó en WSL.
  Ni el Python de Windows ni Git Bash pueden usarlo, y en Windows no hay `uv`.
- `make up`, `make seed` y `make dev` también se lanzan en WSL. Docker es Docker Desktop de Windows
  (integración WSL): tiene que estar abierto.
- Tectonic (PDF) vive en `~/.local/bin` de WSL; los ajustes y la API key, en
  `~/.local/share/MathTutor` (`config.json`, `secrets.json`), no en el repo.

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
- Línea base: ver el último recuento en `MEMORY.md` (cambia con cada fase).
- Integración (Docker en WSL): `pytest -m integration tests/integration` (~1–2 min).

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
| Cientos de avisos `LF will be replaced by CRLF` | `core.autocrlf=true` en Windows | Son ruido. Para ver cambios reales: `git diff --ignore-cr-at-eol` |
| `ruff format --check` falla en casi todo `src/` sin cambios visibles | Copia de trabajo con CRLF (ruff exige `line-ending = "lf"`) | `.gitattributes` (`* text=auto eol=lf`) lo evita (añadido el 2026-12-17); en un árbol antiguo: `sed -i 's/\r$//'` sobre los ficheros de `git ls-files --eol \| grep w/crlf` |
| Scripts `.sh` fallan con `$'\r': command not found` | CRLF en scripts bash | `.gitattributes` fuerza LF en todo el repo; si no, `sed -i 's/\r$//' fichero.sh` |
| Test async no se ejecuta / se salta | `asyncio_mode = "strict"` | Marca los tests async con `@pytest.mark.asyncio` |
| Test de integración `test_tectonic.py` se salta | Tectonic no está en el `PATH` de WSL | Instala el release musl (x86_64-unknown-linux-musl) de github.com/tectonic-typesetting/tectonic en `~/.local/bin`; la 1ª compilación descarga paquetes (~90 s) a `~/.cache/mathtutor-tectonic` |
| La app sale con `Application startup failed` | Neo4j no responde (Docker Desktop cerrado) | Abre Docker Desktop, `make up` y vuelve a arrancar |
| `uvicorn` tarda 1–2 min en responder y no escribe nada | Los imports desde `/mnt/c` son lentos | Espera a `Application startup complete` antes de darlo por colgado |
| Un script propio que usa SymPy se cae o se relanza solo | El proceso de trabajo usa `forkserver` | Pon el código bajo `if __name__ == "__main__":` |

## 5. Arrancar la app o la demo

```bash
# App real (Neo4j + proveedor LLM de Ajustes): http://localhost:8000/
wsl.exe -e bash -lc 'cd "$(wslpath "C:\Users\minis\Documents\Apuntes\mates")" && source .venv/bin/activate && make dev'
# Demo de la interfaz, sin Neo4j ni LLM (respuestas guionizadas: siempre la misma serie)
wsl.exe -e bash -lc 'cd "$(wslpath "C:\Users\minis\Documents\Apuntes\mates")" && source .venv/bin/activate && PYTHONPATH=src:. python -m tests.fakes.demo_ui --tectonic'
```

## 6. Al terminar

Si cambias algo de esta skill (rutas, línea base de tests, trampas nuevas), actualízala en el
mismo commit y anótalo en `MEMORY.md`.
