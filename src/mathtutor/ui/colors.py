"""Escala de color del dominio (spec 05 §7.1): gris sin datos, ámbar (0) → teal (1) en OKLCH.

La interpolación en OKLCH conserva el croma (el punto medio no sale gris). El cliente recibe
``mastery_stops`` ya calculadas e interpola entre las dos más cercanas.
"""

from __future__ import annotations

import math
from typing import Final

MASTERY_NONE: Final = "#9ca3af"
MASTERY_LOW: Final = "#F59E0B"
MASTERY_HIGH: Final = "#0D9488"

Oklch = tuple[float, float, float]


def _to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _from_linear(c: float) -> float:
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def _hex_to_oklch(color: str) -> Oklch:
    r, g, b = (_to_linear(int(color[i : i + 2], 16) / 255) for i in (1, 3, 5))
    lms = (
        0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b,
        0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b,
        0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b,
    )
    l_, m_, s_ = (math.copysign(abs(v) ** (1 / 3), v) for v in lms)
    lab_l = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    lab_a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    lab_b = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return lab_l, math.hypot(lab_a, lab_b), math.degrees(math.atan2(lab_b, lab_a)) % 360


def _oklch_to_hex(lch: Oklch) -> str:
    lab_l, croma, hue = lch
    a = croma * math.cos(math.radians(hue))
    b = croma * math.sin(math.radians(hue))
    l_ = (lab_l + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (lab_l - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (lab_l - 0.0894841775 * a - 1.2914855480 * b) ** 3
    rgb = (
        4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
        -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
        -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_,
    )
    canales = (round(min(1.0, max(0.0, _from_linear(c))) * 255) for c in rgb)
    return "#" + "".join(f"{c:02x}" for c in canales)


def mastery_color(nivel: float | None) -> str:
    """Color ``#rrggbb`` del dominio ``nivel`` (acotado a [0, 1]); ``None`` → gris."""
    if nivel is None:
        return MASTERY_NONE
    t = min(1.0, max(0.0, nivel))
    if t == 0.0:
        return MASTERY_LOW.lower()
    if t == 1.0:
        return MASTERY_HIGH.lower()
    l0, c0, h0 = _hex_to_oklch(MASTERY_LOW)
    l1, c1, h1 = _hex_to_oklch(MASTERY_HIGH)
    dh = ((h1 - h0 + 180) % 360) - 180  # camino corto en el círculo de tono
    return _oklch_to_hex((l0 + (l1 - l0) * t, c0 + (c1 - c0) * t, (h0 + dh * t) % 360))


def mastery_stops(pasos: int = 20) -> list[str]:
    """``pasos + 1`` colores equiespaciados de 0 a 1 para interpolar en el cliente."""
    return [mastery_color(i / pasos) for i in range(pasos + 1)]
