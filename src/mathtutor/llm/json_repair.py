"""Arregla fallos de formato habituales en el JSON que escriben los modelos (R40).

Solo corrige la escritura, nunca el contenido: después se valida con Pydantic y SymPy comprueba
las matemáticas.
"""

from __future__ import annotations

import json
import re
from typing import Any, Final, TypeVar

from pydantic import BaseModel, ValidationError

M = TypeVar("M", bound=BaseModel)

#: Comandos LaTeX que empiezan como un escape JSON válido (``\f``, ``\t``, ``\b``, ``\r``, ``\n``).
#: Faltan a propósito ``\ne`` y ``\nu``: pueden ser un salto de línea seguido de "e" o "u".
_COMANDOS: Final = "frac|forall|tan|to|text|times|theta|beta|bar|binom|right|rightarrow|rho|neq"
#: Un escape completo (se conserva) o una barra suelta que hay que duplicar.
_ESCAPES: Final = re.compile(
    rf'(?:\\(?=(?:{_COMANDOS})(?![a-zA-Z])))|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{{4}})|\\'
)


def _escapar(m: re.Match[str]) -> str:
    return r"\\" if m.group() == "\\" else m.group()


def reparar_json(texto: str) -> str:
    """Escapa las barras de LaTeX sueltas; si aun así no es JSON, devuelve ``texto`` tal cual."""
    reparado = _ESCAPES.sub(_escapar, texto)
    try:
        json.loads(reparado)
    except json.JSONDecodeError:
        return texto
    return reparado


def _quitar(datos: Any, ruta: tuple[int | str, ...]) -> None:
    for parte in ruta[:-1]:
        datos = datos[parte]
    del datos[ruta[-1]]


def _primero(texto: str) -> str:
    """El primer objeto si ``texto`` es una lista JSON de objetos; si no, ``texto``."""
    try:
        datos = json.loads(texto)
    except json.JSONDecodeError:
        return texto
    if isinstance(datos, list) and datos and isinstance(datos[0], dict):
        return json.dumps(datos[0])
    return texto


def validar_json(texto: str, schema: type[M]) -> M:
    """Valida ``texto`` con ``schema`` tras repararlo, sin los campos que el modelo añadió de más
    (``$defs`` copiado del esquema, ``referencia_id`` en la raíz…). Si devuelve una lista de
    objetos donde se pide uno, vale el primero.

    Raises:
        ValidationError: si falla algo más que la escritura o los campos sobrantes.
    """
    reparado = _primero(reparar_json(texto))
    try:
        return schema.model_validate_json(reparado)
    except ValidationError as exc:
        sobrantes = [e["loc"] for e in exc.errors() if e["type"] == "extra_forbidden"]
        if not sobrantes:
            raise
        datos = json.loads(reparado)
        try:
            for ruta in sobrantes:
                _quitar(datos, ruta)
        except (KeyError, IndexError, TypeError):  # ruta con etiquetas de unión: no es literal
            raise exc from None
        return schema.model_validate_json(json.dumps(datos))
