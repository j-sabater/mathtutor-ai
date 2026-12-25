"""Arreglo del JSON que devuelven los modelos sin ``json_schema`` (spec 03 §A1.3, R40)."""

from __future__ import annotations

import json

import pytest
from pydantic import BaseModel, ValidationError

from mathtutor.llm.json_repair import reparar_json, validar_json


@pytest.mark.parametrize(
    ("crudo", "esperado"),
    [
        (r'{"a": "$\int_{0}^{1} x\,dx$"}', r"$\int_{0}^{1} x\,dx$"),
        (r'{"a": "$\frac{1}{2}$ y $\tan x$"}', r"$\frac{1}{2}$ y $\tan x$"),
        (r'{"a": "$x \to 0$, $\left(x\right)$"}', r"$x \to 0$, $\left(x\right)$"),
    ],
)
def test_escapa_las_barras_de_latex_sueltas(crudo: str, esperado: str) -> None:
    assert json.loads(reparar_json(crudo)) == {"a": esperado}


@pytest.mark.parametrize(
    "texto",
    [
        r'{"a": "\\int x\\,dx", "b": "\\frac{1}{2}", "c": "\\\\ fin"}',
        r'{"a": "línea\nnueva\tcon \"comillas\" y \u00e1"}',
    ],
)
def test_no_toca_lo_que_ya_es_json_correcto(texto: str) -> None:
    assert json.loads(reparar_json(texto)) == json.loads(texto)


@pytest.mark.parametrize("texto", ["no es json", "[1, 2]", ""])
def test_devuelve_igual_lo_que_no_sabe_arreglar(texto: str) -> None:
    assert reparar_json(texto) == texto


class _Dato(BaseModel):
    a: int


def test_una_lista_en_lugar_de_un_objeto_vale_por_su_primer_elemento() -> None:
    assert validar_json('[{"a": 1}, {"a": 2}]', _Dato) == _Dato(a=1)


@pytest.mark.parametrize("texto", ["[]", "[1]", '[{"b": 1}]'])
def test_una_lista_sin_un_objeto_valido_se_rechaza(texto: str) -> None:
    with pytest.raises(ValidationError):
        validar_json(texto, _Dato)
