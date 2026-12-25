"""Ventana de respaldo de ``continuidad_cubre`` (fix round 4, R7).

Cuando la continuidad en toda la recta es indecidible (singularidades periódicas) se
comprueba en una ventana; esa ventana debe incluir los saltos no periódicos de la
candidata, o ``-\\ln|\\cos x| + \\arctan(1/(x-20))`` pasaría por primitiva de ``\\tan x``.
"""

from __future__ import annotations

import pytest
import sympy as sp

from mathtutor.agent.tools.sympy_ops import (
    VENTANA_CONTINUIDAD,
    _ventana,
    continuidad_cubre,
)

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


def test_arctan_de_inverso_de_logaritmo_salta_en_el_intervalo() -> None:
    # arctan(1/ln(x+2)) salta en x = -1 (ln(x+2) = 0), dentro de [-3/2, 0]; el integrando
    # -1/((x+2)(ln²(x+2)+1)) es continuo ahí. La sustitución ln u → 1/u no debe aplicarse
    # dentro de la composición (fix round 5).
    candidata = sp.atan(1 / sp.log(_X + 2))
    integrando = -1 / ((_X + 2) * (sp.log(_X + 2) ** 2 + 1))

    cubre = continuidad_cubre(
        sp.srepr(candidata),
        sp.srepr(integrando),
        "x",
        sp.srepr(sp.Rational(-3, 2)),
        sp.srepr(sp.Integer(0)),
    )

    assert cubre is False
