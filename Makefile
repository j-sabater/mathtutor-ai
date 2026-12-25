# Makefile para MathTutor-AI
# Ejecutar desde la raíz del repo

.PHONY: help install up down reset-db lint format typecheck check test test-int test-e2e test-all migrate seed dev cli ci clean

# Default target
help:
	@echo "MathTutor-AI - Comandos disponibles:"
	@echo ""
	@echo "Setup:"
	@echo "  make install     - Instala dependencias (pip install -e .[dev])"
	@echo "  make up          - Levanta Neo4j de desarrollo (docker compose; Docker Desktop abierto)"
	@echo "  make down        - Para Neo4j (conserva los datos)"
	@echo "  make reset-db    - Para Neo4j y BORRA sus datos (memoria de la alumna incluida)"
	@echo ""
	@echo "Calidad de Código:"
	@echo "  make lint        - Ruff check (E,F,W,I,UP,B,C4)"
	@echo "  make format      - Ruff format + auto-fix"
	@echo "  make typecheck   - MyPy strict en src/"
	@echo "  make check       - lint + typecheck + tests unit (rápido)"
	@echo ""
	@echo "Tests:"
	@echo "  make test        - Tests unitarios + contract (pytest -xvs)"
	@echo "  make test-int    - Tests integración (requiere Neo4j testcontainer)"
	@echo "  make test-e2e    - Tests end-to-end (requiere API arriba)"
	@echo "  make test-all    - test + test-int + test-e2e"
	@echo ""
	@echo "Base de Datos / Migraciones:"
	@echo "  make migrate     - Aplica migraciones Cypher versionadas"
	@echo "  make seed        - Puebla BD con currículo base (post-migración)"
	@echo ""
	@echo "Desarrollo:"
	@echo "  make dev         - Uvicorn con reload (puerto 8000)"
	@echo "  make cli         - CLI administrativa (Typer)"
	@echo ""
	@echo "CI Local (simula GitHub Actions):"
	@echo "  make ci          - lint + typecheck + tests unit/contract"
	@echo ""
	@echo "Limpieza:"
	@echo "  make clean       - Limpia caches y artefactos"

# ── Setup ──────────────────────────────────────────────────────────────

install:
	pip install --upgrade pip
	pip install -e ".[dev]"

up:
	docker compose -f docker/docker-compose.yml up -d

down:
	docker compose -f docker/docker-compose.yml down

reset-db:
	docker compose -f docker/docker-compose.yml down -v

# ── Calidad de Código ──────────────────────────────────────────────────

lint:
	ruff check . --select=E,F,W,I,UP,B,C4

format:
	ruff check . --select=E,F,W,I,UP,B,C4 --fix
	ruff format .

typecheck:
	mypy --strict src/

check: lint typecheck test

# ── Tests ──────────────────────────────────────────────────────────────

test:
	pytest -xvs tests/unit tests/contract

test-int:
	pytest -xvs tests/integration

test-e2e:
	pytest -xvs tests/e2e

test-all: test test-int test-e2e

# ── Base de Datos / Migraciones ────────────────────────────────────────

migrate:
	python scripts/migrate.py

seed: migrate
	python scripts/seed_graph.py

# ── Desarrollo ─────────────────────────────────────────────────────────

dev:
	uvicorn mathtutor.api.main:app --reload --port 8000

cli:
	python -m mathtutor.cli.commands --help

# ── CI Local ───────────────────────────────────────────────────────────

ci: check

# ── Limpieza ───────────────────────────────────────────────────────────

clean:
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".mypy_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".ruff_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
	rm -rf dist build *.egg-info .coverage htmlcov 2>/dev/null || true
