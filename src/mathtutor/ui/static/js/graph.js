/* Panel del grafo de conocimiento (spec 05 §10).
 *
 * SVG propio, sin dependencias: layout por capas (cada concepto a la derecha de sus
 * prerrequisitos), orden dentro de cada capa por bloque y baricentro, aristas
 * prerrequisito → dependiente. Arrastrar mueve la vista, la rueda hace zoom, ⌂ recentra,
 * el hover muestra el dominio exacto (2 decimales) y el clic abre el detalle del concepto.
 * Solo lectura: el dominio cambia únicamente aprobando propuestas.
 */
(function () {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const NODE_W = 150;
  const NODE_H = 46;
  const COL_GAP = 70;
  const ROW_GAP = 22;
  const MIN_K = 0.25;
  const MAX_K = 3;

  const CFG = window.MATHTUTOR || {};
  const STOPS = CFG.masteryStops || ["#f59e0b", "#0d9488"];

  // ── Color de dominio: interpola entre las paradas OKLCH calculadas en el servidor ──
  function hexToRgb(h) {
    return [1, 3, 5].map(function (i) { return parseInt(h.slice(i, i + 2), 16); });
  }
  function masteryColor(nivel) {
    if (nivel === null || nivel === undefined) return CFG.masteryNone || "#9ca3af";
    const t = Math.min(1, Math.max(0, nivel)) * (STOPS.length - 1);
    const i = Math.min(STOPS.length - 2, Math.floor(t));
    const f = t - i;
    const a = hexToRgb(STOPS[i]);
    const b = hexToRgb(STOPS[i + 1]);
    return "rgb(" + a.map(function (v, k) { return Math.round(v + (b[k] - v) * f); }).join(",") + ")";
  }
  function textColorFor(nivel) {
    const c = masteryColor(nivel);
    const rgb = c.startsWith("#") ? hexToRgb(c) : c.slice(4, -1).split(",").map(Number);
    const lum = (0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]) / 255;
    return lum > 0.6 ? "#1F1A1C" : "#FFFFFF";
  }
  function fmtNivel(n) { return n === null || n === undefined ? "sin datos" : n.toFixed(2); }
  function fmtFecha(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    return d.toLocaleDateString("es-ES", { day: "2-digit", month: "2-digit", year: "numeric" });
  }
  function trunc(s, n) { return s.length > n ? s.slice(0, n - 1) + "…" : s; }
  function svg(tag, attrs) {
    const e = document.createElementNS(SVG_NS, tag);
    Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    return e;
  }

  // ── Layout por capas ──────────────────────────────────────────────────
  function layout(nodos, aristas) {
    const byId = new Map(nodos.map(function (n) { return [n.codigo, n]; }));
    const preds = new Map(nodos.map(function (n) { return [n.codigo, []]; }));
    const succs = new Map(nodos.map(function (n) { return [n.codigo, []]; }));
    aristas.forEach(function (a) {
      if (byId.has(a.origen) && byId.has(a.destino)) {
        succs.get(a.origen).push(a.destino);
        preds.get(a.destino).push(a.origen);
      }
    });
    // Capa = camino más largo desde una raíz (Kahn). Un ciclo (no debería, RN-04) cae a la capa 0.
    const layer = new Map();
    const indeg = new Map(nodos.map(function (n) { return [n.codigo, preds.get(n.codigo).length]; }));
    const queue = nodos.filter(function (n) { return indeg.get(n.codigo) === 0; }).map(function (n) { return n.codigo; });
    queue.forEach(function (c) { layer.set(c, 0); });
    while (queue.length) {
      const c = queue.shift();
      succs.get(c).forEach(function (d) {
        layer.set(d, Math.max(layer.get(d) || 0, layer.get(c) + 1));
        indeg.set(d, indeg.get(d) - 1);
        if (indeg.get(d) === 0) queue.push(d);
      });
    }
    nodos.forEach(function (n) { if (!layer.has(n.codigo)) layer.set(n.codigo, 0); });

    const nLayers = Math.max.apply(null, nodos.map(function (n) { return layer.get(n.codigo); }).concat([0])) + 1;
    const cols = [];
    for (let i = 0; i < nLayers; i++) cols.push([]);
    nodos.slice().sort(function (a, b) {
      return (a.bloque || "").localeCompare(b.bloque || "") || a.codigo.localeCompare(b.codigo);
    }).forEach(function (n) { cols[layer.get(n.codigo)].push(n.codigo); });

    // Dos barridos de baricentro para reducir cruces.
    const pos = new Map();
    function index() { cols.forEach(function (col) { col.forEach(function (c, i) { pos.set(c, i); }); }); }
    index();
    for (let sweep = 0; sweep < 2; sweep++) {
      for (let l = 1; l < nLayers; l++) {
        cols[l].sort(function (a, b) {
          const ba = bary(a), bb = bary(b);
          return ba - bb || a.localeCompare(b);
        });
        index();
      }
    }
    function bary(c) {
      const p = preds.get(c);
      if (!p.length) return pos.get(c);
      return p.reduce(function (s, q) { return s + pos.get(q); }, 0) / p.length;
    }

    const maxRows = Math.max.apply(null, cols.map(function (c) { return c.length; }).concat([1]));
    const totalH = maxRows * (NODE_H + ROW_GAP);
    const coords = new Map();
    cols.forEach(function (col, l) {
      const offset = (totalH - col.length * (NODE_H + ROW_GAP)) / 2;
      col.forEach(function (c, i) {
        coords.set(c, { x: l * (NODE_W + COL_GAP), y: offset + i * (NODE_H + ROW_GAP) });
      });
    });
    return coords;
  }

  // ── Panel ─────────────────────────────────────────────────────────────
  const state = {
    data: null, coords: null, view: { x: 0, y: 0, k: 1 }, selected: null,
    root: null, svgEl: null, gEl: null, drag: null,
  };

  function el(id) { return document.getElementById(id); }

  function applyView() {
    if (!state.gEl) return;
    const v = state.view;
    state.gEl.setAttribute("transform", "translate(" + v.x + "," + v.y + ") scale(" + v.k + ")");
  }

  function fit() {
    if (!state.coords || !state.svgEl) return;
    const box = state.svgEl.getBoundingClientRect();
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    state.coords.forEach(function (p) {
      minX = Math.min(minX, p.x); minY = Math.min(minY, p.y);
      maxX = Math.max(maxX, p.x + NODE_W); maxY = Math.max(maxY, p.y + NODE_H);
    });
    if (!isFinite(minX) || box.width === 0) return;
    const pad = 30;
    const k = Math.min((box.width - 2 * pad) / (maxX - minX), (box.height - 2 * pad) / (maxY - minY), 1.4);
    const kk = Math.max(MIN_K, Math.min(MAX_K, k));
    state.view = {
      k: kk,
      x: (box.width - (maxX - minX) * kk) / 2 - minX * kk,
      y: (box.height - (maxY - minY) * kk) / 2 - minY * kk,
    };
    applyView();
  }

  function tooltipHtml(n) {
    const esc = window.App.escapeHtml;
    return "<b>" + esc(n.nombre) + "</b> (" + esc(n.codigo) + ")<br>" +
      "Dominio: <b>" + fmtNivel(n.nivel) + "</b><br>" +
      "Observaciones: " + n.observaciones + "<br>" +
      "Última: " + fmtFecha(n.ultima_observacion) +
      (n.pendiente ? "<br>⋯ Propuesta pendiente" : "");
  }

  function showTooltip(n, evt) {
    const tip = el("graph-tooltip");
    tip.innerHTML = tooltipHtml(n);
    tip.hidden = false;
    moveTooltip(evt);
  }
  function moveTooltip(evt) {
    const tip = el("graph-tooltip");
    tip.style.left = (evt.clientX + 14) + "px";
    tip.style.top = (evt.clientY + 14) + "px";
  }
  function hideTooltip() { el("graph-tooltip").hidden = true; }

  function draw() {
    const canvas = el("graph-canvas");
    canvas.textContent = "";
    const data = state.data;
    if (!data || !data.nodos.length) {
      canvas.innerHTML = '<div class="empty-state">El currículo está vacío: ejecuta <code>make seed</code>.</div>';
      return;
    }
    const coords = layout(data.nodos, data.aristas);
    state.coords = coords;
    const s = svg("svg", { role: "img", "aria-label": "Grafo de conceptos y dominio" });
    const defs = svg("defs");
    const marker = svg("marker", { id: "arrow", viewBox: "0 0 10 10", refX: "9", refY: "5", markerWidth: "7", markerHeight: "7", orient: "auto-start-reverse" });
    marker.appendChild(svg("path", { d: "M 0 0 L 10 5 L 0 10 z", fill: "#B9B1B1" }));
    defs.appendChild(marker);
    s.appendChild(defs);
    const g = svg("g");
    s.appendChild(g);

    data.aristas.forEach(function (a) {
      const p = coords.get(a.origen), q = coords.get(a.destino);
      if (!p || !q) return;
      const x1 = p.x + NODE_W, y1 = p.y + NODE_H / 2, x2 = q.x - 2, y2 = q.y + NODE_H / 2;
      const mx = (x1 + x2) / 2;
      g.appendChild(svg("path", {
        class: "graph-edge", "marker-end": "url(#arrow)",
        d: "M" + x1 + "," + y1 + " C" + mx + "," + y1 + " " + mx + "," + y2 + " " + x2 + "," + y2,
      }));
    });

    data.nodos.forEach(function (n) {
      const p = coords.get(n.codigo);
      const node = svg("g", {
        class: "graph-node" + (n.pendiente ? " pending" : "") + (state.selected === n.codigo ? " selected" : ""),
        transform: "translate(" + p.x + "," + p.y + ")",
        "data-codigo": n.codigo,
        "data-nivel": n.nivel === null ? "" : String(n.nivel),
        tabindex: "0",
      });
      const rect = svg("rect", { width: NODE_W, height: NODE_H, rx: 10, ry: 10 });
      rect.style.fill = masteryColor(n.nivel);
      node.appendChild(rect);
      const color = textColorFor(n.nivel);
      const t1 = svg("text", { x: 10, y: 19, "font-size": 13, "font-weight": 700, fill: color });
      t1.textContent = n.codigo + "  ·  " + (n.nivel === null ? "—" : n.nivel.toFixed(2));
      const t2 = svg("text", { x: 10, y: 36, "font-size": 11.5, fill: color });
      t2.textContent = trunc(n.nombre, 22);
      node.appendChild(t1);
      node.appendChild(t2);
      node.addEventListener("pointerenter", function (e) { showTooltip(n, e); });
      node.addEventListener("pointermove", moveTooltip);
      node.addEventListener("pointerleave", hideTooltip);
      node.addEventListener("keydown", function (e) { if (e.key === "Enter") selectNode(n.codigo); });
      g.appendChild(node);
    });

    canvas.appendChild(s);
    state.svgEl = s;
    state.gEl = g;
    bindPanZoom(s);
    applyView();
  }

  function bindPanZoom(s) {
    s.addEventListener("pointerdown", function (e) {
      state.drag = { x: e.clientX, y: e.clientY, vx: state.view.x, vy: state.view.y, moved: false, target: e.target };
      s.setPointerCapture(e.pointerId);
    });
    s.addEventListener("pointermove", function (e) {
      const d = state.drag;
      if (!d) return;
      const dx = e.clientX - d.x, dy = e.clientY - d.y;
      if (!d.moved && Math.hypot(dx, dy) < 4) return;
      if (!d.moved) { d.moved = true; el("graph-canvas").classList.add("dragging"); hideTooltip(); }
      state.view.x = d.vx + dx;
      state.view.y = d.vy + dy;
      applyView();
    });
    function end(e) {
      const d = state.drag;
      state.drag = null;
      el("graph-canvas").classList.remove("dragging");
      if (d && !d.moved) {
        const node = d.target.closest && d.target.closest(".graph-node");
        if (node) selectNode(node.getAttribute("data-codigo"));
      }
      if (s.hasPointerCapture(e.pointerId)) s.releasePointerCapture(e.pointerId);
    }
    s.addEventListener("pointerup", end);
    s.addEventListener("pointercancel", end);
    s.addEventListener("wheel", function (e) {
      e.preventDefault();
      const box = s.getBoundingClientRect();
      const px = e.clientX - box.left, py = e.clientY - box.top;
      const v = state.view;
      const k = Math.max(MIN_K, Math.min(MAX_K, v.k * Math.exp(-e.deltaY * 0.0015)));
      v.x = px - (px - v.x) * (k / v.k);
      v.y = py - (py - v.y) * (k / v.k);
      v.k = k;
      applyView();
    }, { passive: false });
  }

  async function selectNode(codigo) {
    state.selected = codigo;
    document.querySelectorAll(".graph-node").forEach(function (n) {
      n.classList.toggle("selected", n.getAttribute("data-codigo") === codigo);
    });
    const panel = el("graph-detail");
    panel.hidden = false;
    panel.textContent = "Cargando…";
    try {
      const d = await window.App.api("GET", "/api/v2/graph/concepts/" + encodeURIComponent(codigo));
      renderDetail(d);
    } catch (err) {
      panel.textContent = "No se pudo cargar el concepto: " + err.message;
    }
  }

  function renderDetail(d) {
    const A = window.App;
    const panel = el("graph-detail");
    panel.textContent = "";
    const close = A.h("button", { class: "icon-btn", type: "button", title: "Cerrar detalle", style: "float:right" }, "✕");
    close.addEventListener("click", function () { panel.hidden = true; state.selected = null; draw(); });
    panel.appendChild(close);
    panel.appendChild(A.h("h3", {}, d.nombre));
    panel.appendChild(A.h("div", { class: "muted" }, d.codigo + " · " + d.bloque));
    panel.appendChild(A.h("p", {}, A.levelChip(d.nivel), " dominio"));
    panel.appendChild(A.h("div", { class: "muted" },
      d.frecuencia_evau ? "Sale en " + d.frecuencia_evau + " ejercicio(s) EvAU importados" : "Sin ejercicios EvAU importados todavía"));

    panel.appendChild(A.h("h4", {}, "Prerrequisitos"));
    if (d.prerrequisitos.length) {
      const ul = A.h("ul");
      d.prerrequisitos.forEach(function (p) {
        ul.appendChild(A.h("li", {}, A.levelChip(p.nivel), " ", p.codigo + " · " + p.nombre));
      });
      panel.appendChild(ul);
    } else {
      panel.appendChild(A.h("div", { class: "muted" }, "Ninguno"));
    }

    panel.appendChild(A.h("h4", {}, "Observaciones"));
    if (d.observaciones.length) {
      const ul = A.h("ul");
      d.observaciones.forEach(function (o) {
        const li = A.h("li");
        li.appendChild(A.h("span", { class: "muted" }, fmtFecha(o.fecha) + " · " + (o.direccion || "") + (o.intensidad ? " " + o.intensidad : "") + " — "));
        const txt = A.h("span");
        window.MathRender.setMathText(txt, o.resumen);
        li.appendChild(txt);
        ul.appendChild(li);
      });
      panel.appendChild(ul);
    } else {
      panel.appendChild(A.h("div", { class: "muted" }, "Sin observaciones aprobadas"));
    }

    panel.appendChild(A.h("h4", {}, "Documentos"));
    if (d.documentos.length) {
      const ul = A.h("ul");
      d.documentos.forEach(function (doc) { ul.appendChild(A.h("li", {}, doc.titulo + " (" + doc.tipo + ")")); });
      panel.appendChild(ul);
    } else {
      panel.appendChild(A.h("div", { class: "muted" }, "Sin documentos generados"));
    }
  }

  async function reload(refit) {
    try {
      state.data = await window.App.api("GET", "/api/v2/graph");
    } catch (err) {
      el("graph-canvas").innerHTML = "";
      el("graph-canvas").appendChild(window.App.h("div", { class: "empty-state" }, "No se pudo cargar el grafo: " + err.message));
      return;
    }
    const hadView = !!state.svgEl;
    draw();
    if (refit || !hadView) requestAnimationFrame(fit);
    if (state.selected && !el("graph-detail").hidden) selectNode(state.selected);
  }

  function isOpen() { return !el("graph-panel").hidden; }
  function open() {
    el("graph-panel").hidden = false;
    state.svgEl = null;
    reload(true);
  }
  function close() { el("graph-panel").hidden = true; hideTooltip(); }

  function init() {
    el("legend-gradient").style.background = "linear-gradient(90deg," + STOPS.join(",") + ")";
    el("graph-toggle").addEventListener("click", function () { isOpen() ? close() : open(); });
    el("graph-close").addEventListener("click", close);
    el("graph-fit").addEventListener("click", fit);
    el("graph-max").addEventListener("click", function () {
      el("graph-panel").classList.toggle("maximized");
      requestAnimationFrame(fit);
    });
    window.addEventListener("resize", function () { if (isOpen()) fit(); });
  }

  window.GraphPanel = {
    init: init, open: open, close: close, reload: reload, isOpen: isOpen,
    masteryColor: masteryColor, layout: layout,
  };
})();
