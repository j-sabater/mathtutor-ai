"""Value Objects de dominio (Pydantic v2, frozen=True)."""

from __future__ import annotations

from typing import Any, TypeAlias

# SymPy (1.14) no publica stubs ni marcador ``py.typed``: con ``disallow_any_unimported``
# cada anotación ``sp.Expr`` se degrada a un ``Any`` implícito y mypy la rechaza.
# Este alias hace explícito ese ``Any`` en un único punto del dominio; el resto del
# código anota expresiones simbólicas con ``SymPyExpr``. Si SymPy llega a publicar
# tipos, basta con cambiar el alias a ``sympy.Expr``.
SymPyExpr: TypeAlias = Any


class LatexString(str):
    """LaTeX string que valida parseabilidad con SymPy."""

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema: Any, handler: Any) -> Any:
        return handler(core_schema)

    @classmethod
    def __get_pydantic_core_schema__(cls, source_type: Any, handler: Any) -> Any:
        from pydantic_core import core_schema

        return core_schema.with_info_plain_validator_function(
            cls._validate,
            serialization=core_schema.to_string_ser_schema(),
        )

    @classmethod
    def _validate(cls, value: str, _info: Any) -> str:
        """Valida que el LaTeX sea parseable por SymPy."""
        try:
            import latex2sympy2 as l2s

            l2s.latex2sympy(value)
        except Exception as e:
            raise ValueError(f"LaTeX no parseable por SymPy: {e}") from e
        return value
