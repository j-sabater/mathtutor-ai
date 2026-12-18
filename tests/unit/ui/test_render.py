"""Render de mensajes: Markdown → HTML seguro con las fórmulas protegidas (spec 05 §9.1)."""

from __future__ import annotations

import pytest

from mathtutor.ui.render import render_markdown

pytestmark = pytest.mark.unit


def test_markdown_basico() -> None:
    html = render_markdown("**Hola** y *adiós*\n\n- uno\n- dos")
    assert "<strong>Hola</strong>" in html
    assert "<em>adiós</em>" in html
    assert "<li>uno</li>" in html


def test_html_crudo_se_escapa() -> None:
    html = render_markdown('<script>alert(1)</script> <img src=x onerror="y">')
    assert "<script>" not in html
    assert "<img" not in html
    assert "&lt;script&gt;" in html


def test_enlace_javascript_no_se_genera() -> None:
    html = render_markdown("[clic](javascript:alert(1))")
    assert 'href="javascript' not in html


def test_formula_en_linea_queda_intacta_y_escapada() -> None:
    html = render_markdown(r"La derivada es $f'(x) = 2x \cdot e^{x^2}$ y ya, con a_b_c.")
    assert '<span class="math" data-display="0">' in html
    assert r"f'(x) = 2x \cdot e^{x^2}" in html.replace("&#x27;", "'")
    # El guion bajo de la fórmula no se convierte en cursiva.
    assert "<em>" not in html


def test_formula_en_bloque_con_dolares_y_corchetes() -> None:
    html = render_markdown("Mira:\n\n$$\\int_0^1 x^2\\,dx = \\frac{1}{3}$$\n\nY \\[a<b\\]")
    assert html.count('data-display="1"') == 2
    assert r"\frac{1}{3}" in html
    assert "a&lt;b" in html  # el < dentro de la fórmula se escapa


def test_parentesis_inline_y_dolar_escapado() -> None:
    html = render_markdown(r"Cuesta \$5 y \(x^2\) es una parábola")
    assert html.count('class="math"') == 1
    assert "$5" in html


def test_formula_dentro_de_codigo_no_se_toca() -> None:
    html = render_markdown("Escribe `$x$` literalmente")
    assert "<code>$x$</code>" in html
    assert 'class="math"' not in html
