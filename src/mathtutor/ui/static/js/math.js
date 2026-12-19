/* Fórmulas LaTeX en el cliente (spec 05 §9.1).
 *
 * El HTML del chat llega del servidor con las fórmulas en <span class="math" data-display>.
 * Si KaTeX está empaquetado se pinta con throwOnError:false (una fórmula inválida se ve como
 * código, nunca rompe el mensaje); si no, se muestra el LaTeX como código resaltado.
 * setMathText() hace lo mismo con texto plano (tarjetas, mensajes del tutor).
 */
(function () {
  "use strict";

  // Mismos delimitadores y orden que mathtutor.ui.render (servidor).
  const FORMULA = /\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]|\\\(([\s\S]+?)\\\)|(?<![\\$])\$(?![\s$])([^$\n]+?)(?<![\s\\])\$(?!\d)/g;

  function renderOne(el) {
    const tex = el.textContent;
    const display = el.dataset.display === "1";
    if (window.katex) {
      try {
        window.katex.render(tex, el, { displayMode: display, throwOnError: false, strict: "ignore" });
        el.title = tex;
        return;
      } catch (_e) {
        /* cae al modo texto */
      }
    }
    el.textContent = tex;
    el.classList.add("math-fallback");
    el.title = "Fórmula sin renderizar (KaTeX no está instalado)";
  }

  function renderMath(root) {
    root.querySelectorAll(".math:not([data-rendered])").forEach(function (el) {
      el.dataset.rendered = "1";
      renderOne(el);
    });
  }

  function setMathText(el, text) {
    el.textContent = "";
    let last = 0;
    FORMULA.lastIndex = 0;
    let m;
    while ((m = FORMULA.exec(text)) !== null) {
      if (m.index > last) el.appendChild(document.createTextNode(text.slice(last, m.index)));
      const span = document.createElement("span");
      span.className = "math";
      const display = m[1] !== undefined || m[2] !== undefined;
      span.dataset.display = display ? "1" : "0";
      span.textContent = (m[1] || m[2] || m[3] || m[4] || "").trim();
      el.appendChild(span);
      last = m.index + m[0].length;
    }
    if (last < text.length) el.appendChild(document.createTextNode(text.slice(last)));
    renderMath(el);
  }

  window.MathRender = { renderMath: renderMath, setMathText: setMathText };
})();
