"""Ventana de respaldo de ``continuidad_cubre`` (fix round 4, R7).

Cuando la continuidad en toda la recta es indecidible (singularidades periódicas) se
comprueba en una ventana; esa ventana debe incluir los saltos no periódicos de la
candidata, o ``-\\ln|\\cos x| + \\arctan(1/(x-20))`` pasaría por primitiva de ``\\tan x``.
"""

from __future__ import annotations

import pytest
import sympy as sp

from mathtutor.agent.tools.sympy_ops import VENTANA_CONTINUIDAD, _ventana

pytestmark = [pytest.mark.unit]

_X = sp.Symbol("x", real=True)


def test_ventana_sin_saltos_no_periodicos_es_la_base() -> None:
    ventana = _ventana(-sp.log(sp.Abs(sp.cos(_X))) + sp.log(1 + sp.cos(_X)), _X)

    assert ventana == sp.Interval(-VENTANA_CONTINUIDAD, VENTANA_CONTINUIDAD)


@pytest.mark.parametrize(
    ("candidata", "salto"),
    [
        (-sp.log(sp.Abs(sp.cos(_X))) + sp.atan(1 / (_X - 20)), 20),  # término aparte
        (sp.tan(_X) + sp.atan(1 / (_X - 20)) * sp.sin(_X) ** 2, 20),  # en un producto
        (sp.tan(_X) + sp.Abs(_X + 30) / (_X + 30), -30),
        (sp.sin(1 / (_X - 40)), 40),  # en el argumento de la periódica
    ],
)
def test_ventana_incluye_saltos_no_periodicos(candidata: sp.Expr, salto: int) -> None:
    ventana = _ventana(candidata, _X)

    assert sp.Interval(salto - 1, salto + 1).is_subset(ventana)
    assert sp.Interval(-VENTANA_CONTINUIDAD, VENTANA_CONTINUIDAD).is_subset(ventana)


def test_ventana_con_discontinuidades_no_acotadas_no_decide() -> None:
    with pytest.raises(ValueError, match="no acotadas"):
        _ventana(sp.tan(_X) + sp.log(_X), _X)
