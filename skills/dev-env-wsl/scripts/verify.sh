#!/usr/bin/env bash
# Verificación completa (AGENTS.md §2.3): ruff check, ruff format --check,
# mypy --strict src/ y pytest de tests/unit + tests/contract.
#
# Ejecutar DENTRO de WSL. Funciona tanto en el checkout principal como en un
# worktree (.claude/worktrees/*): localiza el .venv y fuerza PYTHONPATH=src
# para que se importe el código de ESTE árbol y no el paquete instalado.
#
# Uso:  verify.sh [--fast]     (--fast: solo ruff + mypy, sin tests)
# Var:  MATHTUTOR_VENV=/ruta/al/.venv  para forzar un venv concreto.
set -uo pipefail

# Raíz = tres niveles por encima de este script (skills/dev-env-wsl/scripts/).
# No usamos git: en WSL el .git de un worktree apunta a una ruta de Windows.
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$repo_root" || exit 2

# 1) venv: explícito > el de este árbol > el del checkout principal (worktrees)
venv="${MATHTUTOR_VENV:-}"
if [[ -z "$venv" ]]; then
  if [[ -f "$repo_root/.venv/bin/activate" ]]; then
    venv="$repo_root/.venv"
  elif [[ "$repo_root" == */.claude/worktrees/* ]]; then
    venv="${repo_root%%/.claude/worktrees/*}/.venv"
  fi
fi
if [[ ! -f "$venv/bin/activate" ]]; then
  echo "ERROR: no encuentro el venv en '$venv'. Define MATHTUTOR_VENV." >&2
  exit 2
fi
# shellcheck disable=SC1091
source "$venv/bin/activate"
export PYTHONPATH="$repo_root/src${PYTHONPATH:+:$PYTHONPATH}"

echo "repo:   $repo_root"
echo "venv:   $venv"
echo "python: $(python --version 2>&1)"

failed=()
run() {
  local name="$1"; shift
  echo
  echo "=== $name: $*"
  if "$@"; then echo "--- $name OK"; else echo "--- $name FALLÓ"; failed+=("$name"); fi
}

run ruff-check  ruff check . --select=E,F,W,I,UP,B,C4
run ruff-format ruff format --check .
run mypy        mypy --strict src/
if [[ "${1:-}" != "--fast" ]]; then
  run pytest    pytest -q -p no:logging tests/unit tests/contract
fi

echo
if ((${#failed[@]})); then
  echo "RESULTADO: FALLÓ -> ${failed[*]}"
  exit 1
fi
echo "RESULTADO: TODO OK"
