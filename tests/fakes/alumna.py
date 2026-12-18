"""Carga el estado de ejemplo ``tests/fixtures/alumna_grande.json`` en el repositorio falso."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from mathtutor.domain.memory import ObservacionResumen
from tests.fakes.memory import InMemoryMemoryRepository

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "alumna_grande.json"
AHORA = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def cargar_alumna_grande() -> InMemoryMemoryRepository:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    repo = InMemoryMemoryRepository()
    repo.bloque_actual = data["bloque_actual"]
    for c in data["conceptos"]:
        repo.add_concepto(c["codigo"], c["nombre"], c["nivel"])
        for q in c["prerrequisitos"]:
            repo.add_prerrequisito(c["codigo"], q)
    for p in data["patrones"]:
        repo.add_patron(p["codigo"], p["concepto_codigo"], p["severidad"])
    for o in data["observaciones"]:
        repo.add_observacion(
            ObservacionResumen(
                id=o["id"],
                fecha=AHORA - timedelta(days=o["dias_atras"]),
                resumen=o["resumen"],
                direccion=o["direccion"],
                intensidad=o["intensidad"],
                conceptos=o["conceptos"],
                patrones=o["patrones"],
            )
        )
    return repo
