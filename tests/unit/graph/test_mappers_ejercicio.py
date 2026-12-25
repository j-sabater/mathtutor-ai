"""``map_record_to_ejercicio`` no vuelve a leer el LaTeX con latex2sympy2 (R12)."""

from __future__ import annotations

import subprocess
import sys
import textwrap
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mathtutor.domain.entities import FuenteEjercicio, TipoEjercicio
from mathtutor.domain.value_objects import LatexString
from mathtutor.graph.mappers import map_record_to_ejercicio

AHORA = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)

_FILA = {
    "id": "e1",
    "enunciado_latex": r"\sin(x^{2})",
    "enunciado_texto": "Deriva.",
    "tipo": "derivar_funcion",
    "dificultad": 3,
    "tiempo_estimado": 12,
    "fuente": "generado",
    "metadata_json": "{}",
    "solucion_canonica_latex": r"2x\cos(x^{2})",
    "pasos_solucion": [r"2x\cos(x^{2})"],
    "created_at": AHORA,
    "updated_at": AHORA,
}


@pytest.mark.unit
def test_lee_ejercicio_sin_validar_latex(monkeypatch: pytest.MonkeyPatch) -> None:
    import latex2sympy2

    llamadas: list[str] = []
    monkeypatch.setattr(latex2sympy2, "latex2sympy", llamadas.append)

    ej = map_record_to_ejercicio(dict(_FILA))

    assert ej.enunciado_latex == r"\sin(x^{2})" and isinstance(ej.enunciado_latex, LatexString)
    assert ej.solucion_canonica_latex == r"2x\cos(x^{2})"
    assert ej.tipo is TipoEjercicio.DERIVAR_FUNCION
    assert ej.fuente is FuenteEjercicio.GENERADO
    assert ej.pasos_solucion == [r"2x\cos(x^{2})"]
    assert ej.created_at == AHORA
    assert llamadas == []


@pytest.mark.unit
def test_tipo_invalido_sigue_fallando() -> None:
    with pytest.raises(ValueError):
        map_record_to_ejercicio({**_FILA, "tipo": "otro"})


@pytest.mark.unit
def test_leer_ejercicio_no_importa_latex2sympy() -> None:
    # Proceso limpio: mapear la fila no carga latex2sympy2 ni sympy.
    codigo = textwrap.dedent(
        """
        import sys
        from datetime import UTC, datetime
        from mathtutor.graph.mappers import map_record_to_ejercicio
        t = datetime(2026, 12, 21, tzinfo=UTC)
        map_record_to_ejercicio({
            "id": "e1", "enunciado_latex": "x^{2}", "enunciado_texto": "D.",
            "tipo": "derivar_funcion", "dificultad": 1, "tiempo_estimado": 5,
            "fuente": "generado", "created_at": t, "updated_at": t,
        })
        cargados = [m for m in ("latex2sympy2", "sympy") if m in sys.modules]
        print(",".join(cargados))
        """
    )
    src = Path(__file__).parents[3] / "src"
    r = subprocess.run(
        [sys.executable, "-c", codigo],
        capture_output=True,
        text=True,
        env={"PYTHONPATH": str(src)},
        timeout=120,
        check=True,
    )
    assert r.stdout.strip() == "", r.stdout
