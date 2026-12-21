/* MathTutor — interfaz del copiloto (spec 05 §8, §9).
 *
 * JS sin build ni dependencias. Consume la API v2 (§14.1) y el WebSocket de eventos (§14.2).
 * El historial persistido es la fuente de verdad: el texto en streaming se sustituye por el
 * render del servidor al terminar el turno, y un turno fallido descarta el texto parcial.
 */
(function () {
  "use strict";

  const CFG = window.MATHTUTOR || {};

  const TITULO_TIPO = {
    observacion: "Propuesta de observación",
    estado_curricular: "Cambio de estado curricular",
    patron: "Nuevo patrón de error",
  };
  const ETIQUETA_ESTADO = {
    pendiente: "Pendiente",
    aprobada: "Aprobada",
    descartada: "Descartada",
    revertida: "Revertida",
  };

  const S = {
    convs: [],
    current: null,
    showArchived: false,
    ws: null,
    wsReady: null,
    wsConvId: null,
    wsRetry: 0,
    turn: null,       // { id, wrap, body, activity, cards, text, tools: Map }
    busy: false,
    lastSent: "",
    names: {},        // codigo → nombre del concepto
    settings: null,
  };

  // ── Utilidades ────────────────────────────────────────────────────────
  function $(sel, root) { return (root || document).querySelector(sel); }

  function h(tag, attrs) {
    const e = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      const v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === "dataset") Object.assign(e.dataset, v);
      else e.setAttribute(k, v === true ? "" : v);
    });
    for (let i = 2; i < arguments.length; i++) {
      const c = arguments[i];
      if (c === null || c === undefined || c === false) continue;
      e.appendChild(typeof c === "string" || typeof c === "number" ? document.createTextNode(String(c)) : c);
    }
    return e;
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  async function api(method, url, body) {
    const opts = { method: method, headers: {} };
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    let resp;
    try {
      resp = await fetch(url, opts);
    } catch (_e) {
      const err = new Error("No hay conexión con el servidor de MathTutor.");
      err.status = 0;
      throw err;
    }
    const text = await resp.text();
    let data = null;
    if (text) {
      try { data = JSON.parse(text); } catch (_e) { data = text; }
    }
    if (!resp.ok) {
      const detail = data && data.detail;
      const msg = (data && (data.message || (typeof detail === "string" ? detail : detail && JSON.stringify(detail)))) || "Error HTTP " + resp.status;
      const err = new Error(msg);
      err.status = resp.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  let toastTimer = null;
  function toast(msg, isError) {
    const t = $("#toast");
    t.textContent = (isError ? "⚠ " : "") + msg;
    t.classList.toggle("error", !!isError);
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.hidden = true; }, isError ? 6000 : 3000);
  }

  function fmtNivel(n) { return n === null || n === undefined ? "sin datos" : Number(n).toFixed(2); }
  function fmtFechaCorta(iso) {
    if (!iso) return "";
    return new Date(iso).toLocaleDateString("es-ES", { day: "2-digit", month: "2-digit" });
  }
  function levelChip(nivel) {
    const dot = h("i");
    dot.style.background = window.GraphPanel.masteryColor(nivel);
    return h("span", { class: "level" }, dot, fmtNivel(nivel));
  }
  function nombre(codigo) { return S.names[codigo] || codigo; }

  async function renderHtml(textos) {
    if (!textos.length) return [];
    const res = await api("POST", "/ui/render", { textos: textos });
    return res.html;
  }

  function scrollToBottom(force) {
    const m = $("#messages");
    const near = m.scrollHeight - m.scrollTop - m.clientHeight < 160;
    if (force || near) m.scrollTop = m.scrollHeight;
  }

  // ── Conversaciones ────────────────────────────────────────────────────
  async function loadConversations() {
    try {
      S.convs = await api("GET", "/api/v2/conversations?incluir_archivadas=" + S.showArchived);
    } catch (err) {
      toast("No se pudieron cargar las conversaciones: " + err.message, true);
      S.convs = [];
    }
    renderConvList();
  }

  function renderConvList() {
    const ul = $("#conv-list");
    ul.textContent = "";
    if (!S.convs.length) {
      ul.appendChild(h("li", { class: "muted", style: "padding:8px 4px;font-size:14px" }, "Todavía no hay conversaciones."));
      return;
    }
    S.convs.forEach(function (c) {
      const archived = c.estado === "archivada";
      const li = h("li", {
        class: "conv-item" + (c.id === S.current ? " active" : "") + (archived ? " archived" : ""),
        dataset: { id: c.id }, tabindex: "0", title: c.titulo || "Sin título",
      });
      const title = h("span", { class: "conv-title" }, c.titulo || "Nueva conversación");
      const rename = h("button", { class: "icon-btn", type: "button", title: "Renombrar" }, "✎");
      const arch = h("button", { class: "icon-btn", type: "button", title: archived ? "Desarchivar" : "Archivar" }, archived ? "↺" : "🗄");
      li.appendChild(h("span", { class: "dot" }));
      li.appendChild(title);
      li.appendChild(h("span", { class: "conv-date" }, fmtFechaCorta(c.updated_at)));
      li.appendChild(h("span", { class: "conv-actions" }, rename, arch));
      li.addEventListener("click", function (e) {
        if (e.target.closest("button") || e.target.closest("input")) return;
        selectConversation(c.id);
      });
      li.addEventListener("keydown", function (e) { if (e.key === "Enter" && e.target === li) selectConversation(c.id); });
      rename.addEventListener("click", function () { startRename(li, c); });
      arch.addEventListener("click", function () { toggleArchive(c); });
      ul.appendChild(li);
    });
  }

  function startRename(li, c) {
    const title = $(".conv-title", li);
    const input = h("input", { class: "rename", type: "text", value: c.titulo || "", "aria-label": "Nuevo título" });
    title.replaceWith(input);
    input.focus();
    input.select();
    let done = false;
    async function commit(save) {
      if (done) return;
      done = true;
      const nuevo = input.value.trim();
      if (save && nuevo && nuevo !== c.titulo) {
        try {
          await api("PATCH", "/api/v2/conversations/" + c.id, { titulo: nuevo });
        } catch (err) { toast("No se pudo renombrar: " + err.message, true); }
      }
      loadConversations();
    }
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter") commit(true);
      if (e.key === "Escape") commit(false);
    });
    input.addEventListener("blur", function () { commit(true); });
  }

  async function toggleArchive(c) {
    const archivar = c.estado !== "archivada";
    try {
      await api("PATCH", "/api/v2/conversations/" + c.id, { archivada: archivar });
      toast(archivar ? "Conversación archivada" : "Conversación recuperada");
      if (archivar && c.id === S.current && !S.showArchived) {
        S.current = null;
        disconnectWs();
        showEmptyChat();
      }
      loadConversations();
    } catch (err) { toast("No se pudo archivar: " + err.message, true); }
  }

  async function newConversation() {
    try {
      const c = await api("POST", "/api/v2/conversations", { titulo: null });
      await loadConversations();
      await selectConversation(c.id);
      $("#input").focus();
      return c.id;
    } catch (err) {
      toast("No se pudo crear la conversación: " + err.message, true);
      return null;
    }
  }

  function showEmptyChat() {
    const m = $("#messages");
    m.textContent = "";
    const empty = h("div", { class: "empty-state", id: "chat-empty" },
      h("div", { class: "empty-icon" }, "💬"),
      h("p", {}, h("strong", {}, "Empieza una conversación")),
      h("p", { class: "muted" }, "Cuéntame qué has visto en clase (“le cuesta la regla de la cadena…”) y te propondré cómo actualizar su memoria. Nada cambia sin tu aprobación."));
    m.appendChild(empty);
    renderConvList();
  }

  async function selectConversation(id) {
    if (S.current === id && S.ws) return;
    S.current = id;
    S.turn = null;
    setBusy(false);
    renderConvList();
    const m = $("#messages");
    m.textContent = "";
    m.appendChild(h("div", { class: "muted", style: "margin:auto" }, "Cargando conversación…"));
    connectWs(id);
    try {
      const msgs = await api("GET", "/api/v2/conversations/" + id + "/messages");
      if (S.current !== id) return;
      await renderHistory(msgs, id);
    } catch (err) {
      m.textContent = "";
      m.appendChild(errorBox("No se pudo cargar el historial: " + err.message, null, function () { selectConversation(id); S.ws = S.ws; }));
    }
    refreshStatus();
  }

  async function renderHistory(msgs, id) {
    const m = $("#messages");
    // Documentos de la conversación, en paralelo con el render del historial (spec 05 §8.2).
    const docsPromise = id
      ? api("GET", "/api/v2/documents?conversation_id=" + encodeURIComponent(id)).catch(function () { return []; })
      : Promise.resolve([]);
    m.textContent = "";
    if (!msgs.length) {
      m.appendChild(h("div", { class: "empty-state" },
        h("p", {}, h("strong", {}, "Conversación nueva")),
        h("p", { class: "muted" }, "Escribe una observación de la clase o pregunta por el estado de la alumna.")));
      return;
    }
    const asist = msgs.filter(function (x) { return x.rol === "asistente"; });
    let htmls = [];
    try { htmls = await renderHtml(asist.map(function (x) { return x.texto; })); } catch (_e) { htmls = []; }
    let j = 0;
    const burbujas = [];  // { fecha, cards } de cada respuesta del tutor IA, en orden
    msgs.forEach(function (x) {
      if (x.rol === "tutor") {
        m.appendChild(tutorBubble(x.texto));
      } else {
        const b = assistantBubble();
        const html = htmls[j++];
        if (html !== undefined) setBodyHtml(b.body, html);
        else window.MathRender.setMathText(b.body, x.texto);
        (x.propuestas || []).forEach(function (p) { b.cards.appendChild(proposalCard(p)); });
        m.appendChild(b.wrap);
        burbujas.push({ fecha: x.created_at ? Date.parse(x.created_at) : NaN, cards: b.cards });
      }
    });
    const docs = await docsPromise;
    if (S.current === id) restoreDocumentCards(docs, burbujas);
    scrollToBottom(true);
  }

  /** Tarjetas de documento al reabrir: cada una en la primera respuesta guardada después de
   *  crearse el documento (el mensaje del turno se guarda al terminarlo); si no hay fechas,
   *  al final de la conversación. */
  function restoreDocumentCards(docs, burbujas) {
    if (!docs || !docs.length || !burbujas.length) return;
    docs.slice().reverse().forEach(function (d) {  // la API da los más recientes primero
      const t = Date.parse(d.fecha);
      const destino = burbujas.find(function (b) { return !isNaN(b.fecha) && !isNaN(t) && b.fecha >= t; })
        || burbujas[burbujas.length - 1];
      destino.cards.appendChild(window.Documents.cardFromListado(d));
    });
  }

  // ── Burbujas ──────────────────────────────────────────────────────────
  function tutorBubble(texto) {
    const body = h("div", { class: "msg-body" });
    window.MathRender.setMathText(body, texto);
    return h("div", { class: "msg msg-tutor" }, h("div", { class: "msg-role" }, "Tú"), body);
  }

  function assistantBubble() {
    const activity = h("ul", { class: "activity" });
    const body = h("div", { class: "msg-body" });
    const cards = h("div", { class: "cards" });
    const wrap = h("div", { class: "msg msg-asistente" },
      h("div", { class: "msg-role" }, "Tutor IA"), activity, body, cards);
    return { wrap: wrap, body: body, activity: activity, cards: cards };
  }

  function setBodyHtml(body, html) {
    body.classList.remove("streaming");
    body.innerHTML = html; // HTML saneado en el servidor (markdown-it sin HTML crudo)
    window.MathRender.renderMath(body);
  }

  function errorBox(mensaje, codigo, onRetry) {
    const box = h("div", { class: "msg-error", role: "alert" },
      h("span", { class: "icon" }, "⚠"), h("span", {}, mensaje));
    if (codigo) box.appendChild(h("span", { class: "code" }, codigo));
    if (onRetry) {
      const b = h("button", { class: "btn btn-small", type: "button" }, "Reintentar");
      b.addEventListener("click", function () { box.remove(); onRetry(); });
      box.appendChild(b);
    }
    return box;
  }

  // ── Envío y turno ─────────────────────────────────────────────────────
  function setBusy(busy) {
    S.busy = busy;
    const ready = !!(S.settings ? S.settings.llm_configurado : CFG.llmConfigurado);
    $("#send").disabled = busy || !ready;
    $("#input").disabled = !ready;
  }

  async function send(texto) {
    texto = (texto || "").trim();
    if (!texto || S.busy) return;
    let id = S.current;
    if (!id) {
      id = await newConversation();
      if (!id) return;
    }
    try { await S.wsReady; } catch (_e) { /* se reintenta igual: el historial manda */ }
    S.lastSent = texto;
    const empty = $("#messages .empty-state");
    if (empty) empty.remove();
    $("#messages").appendChild(tutorBubble(texto));
    scrollToBottom(true);
    setBusy(true);
    startTurn(null);
    try {
      const r = await api("POST", "/api/v2/conversations/" + id + "/messages", { texto: texto });
      if (S.turn && !S.turn.id) S.turn.id = r.turn_id;
    } catch (err) {
      failTurn({ mensaje: err.status === 409 ? "Ya hay una respuesta en curso en esta conversación." : err.message, codigo: err.data && err.data.code, descartar_parcial: true }, err.status !== 409);
    }
  }

  function startTurn(turnId) {
    if (S.turn && (S.turn.id === turnId || !S.turn.id)) {
      S.turn.id = S.turn.id || turnId;
      return S.turn;
    }
    const b = assistantBubble();
    b.body.classList.add("streaming");
    b.body.appendChild(h("span", { class: "thinking" }, "Pensando…"));
    $("#messages").appendChild(b.wrap);
    S.turn = { id: turnId, wrap: b.wrap, body: b.body, activity: b.activity, cards: b.cards, text: "", tools: new Map() };
    scrollToBottom(true);
    return S.turn;
  }

  function ensureTurn(turnId) {
    if (!S.turn || (S.turn.id && turnId && S.turn.id !== turnId)) startTurn(turnId);
    if (!S.turn.id && turnId) S.turn.id = turnId;
    return S.turn;
  }

  function appendDelta(t, texto) {
    const thinking = $(".thinking", t.body);
    if (thinking) thinking.remove();
    t.text += texto;
    t.body.textContent = t.text;
    scrollToBottom(false);
  }

  async function finishTurn(t, data) {
    const texto = data.texto || t.text;
    try {
      const html = await renderHtml([texto]);
      setBodyHtml(t.body, html[0]);
    } catch (_e) {
      t.body.classList.remove("streaming");
      window.MathRender.setMathText(t.body, texto);
    }
    if (S.turn === t) S.turn = null;
    setBusy(false);
    scrollToBottom(false);
    refreshStatus();
    loadConversations();
  }

  function failTurn(data, retryable) {
    const t = S.turn || startTurn(null);
    if (data.descartar_parcial) {
      t.text = "";
      t.body.textContent = "";
    }
    t.body.classList.remove("streaming");
    if (!t.body.textContent.trim()) t.body.hidden = true;
    const texto = S.lastSent;
    t.wrap.appendChild(errorBox(data.mensaje || "La respuesta ha fallado.", data.codigo,
      retryable === false ? null : function () { t.wrap.remove(); send(texto); }));
    if (S.turn === t) S.turn = null;
    setBusy(false);
    scrollToBottom(true);
  }

  // ── WebSocket de eventos (spec 05 §14.2) ──────────────────────────────
  function disconnectWs() {
    if (S.ws) {
      S.ws.onclose = null;
      S.ws.close();
    }
    S.ws = null;
    S.wsConvId = null;
  }

  function connectWs(id) {
    disconnectWs();
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(proto + "//" + location.host + "/ws/v2/conversations/" + encodeURIComponent(id));
    S.ws = ws;
    S.wsConvId = id;
    S.wsReady = new Promise(function (resolve, reject) {
      ws.onopen = function () { S.wsRetry = 0; resolve(); };
      ws.onerror = function () { reject(new Error("ws")); };
    });
    S.wsReady.catch(function () { /* evita rechazo sin manejar */ });
    ws.onmessage = function (e) {
      let ev;
      try { ev = JSON.parse(e.data); } catch (_e) { return; }
      handleEvent(ev);
    };
    ws.onclose = function () {
      if (S.ws !== ws || S.current !== id) return;
      // Reconexión con espera creciente (el servidor puede estar reiniciándose).
      const wait = Math.min(10000, 500 * Math.pow(2, S.wsRetry++));
      setTimeout(async function () {
        if (S.current !== id || S.ws !== ws) return;
        // El navegador no ve el código 4404 (cierre antes de aceptar): si la conversación ya
        // no existe, se deja de reconectar en lugar de reintentar para siempre.
        try {
          await api("GET", "/api/v2/conversations/" + encodeURIComponent(id) + "/messages");
        } catch (err) {
          if (err.status === 404) {
            S.current = null;
            S.ws = null;
            toast("Esa conversación ya no existe.", true);
            showEmptyChat();
            loadConversations();
            return;
          }
        }
        if (S.current === id && S.ws === ws) connectWs(id);
      }, wait);
    };
  }

  function handleEvent(ev) {
    if (ev.type === "memory.updated") {
      refreshStatus();
      refreshCards();
      window.Documents.reloadArchive();
      if (window.GraphPanel.isOpen()) window.GraphPanel.reload(false);
      return;
    }
    if (ev.conversacion_id !== S.current) return;
    const d = ev.data || {};
    switch (ev.type) {
      case "turn.started":
        setBusy(true);
        ensureTurn(ev.turn_id);
        break;
      case "message.delta":
        appendDelta(ensureTurn(ev.turn_id), d.texto || "");
        break;
      case "tool.started": {
        const t = ensureTurn(ev.turn_id);
        const li = h("li", {}, (d.etiqueta || d.nombre || "Herramienta") + "…");
        t.tools.set(d.tool_call_id || d.nombre, li);
        t.activity.appendChild(li);
        scrollToBottom(false);
        break;
      }
      case "tool.progress": {
        const t = ensureTurn(ev.turn_id);
        const li = t.tools.get(d.tool_call_id || d.nombre);
        // ``texto``: "Verificando ejercicio 3/5…", "Compilando PDF…" (generar_documento).
        if (li && (d.texto || d.etiqueta)) li.textContent = d.texto || d.etiqueta + "…";
        break;
      }
      case "tool.finished": {
        const t = ensureTurn(ev.turn_id);
        const li = t.tools.get(d.tool_call_id || d.nombre);
        if (li) {
          li.textContent = (d.etiqueta || d.nombre || "").replace(/(…|\.\.\.)$/, "");
          li.classList.add(d.ok === false ? "failed" : "done");
        }
        if (d.ok === false && d.error && d.nombre === "generar_documento") {
          t.cards.appendChild(window.Documents.errorCard(d.error));
          scrollToBottom(false);
        }
        break;
      }
      case "document.created": {
        const t = ensureTurn(ev.turn_id);
        t.cards.appendChild(window.Documents.card(d));
        scrollToBottom(false);
        window.Documents.reloadArchive();
        break;
      }
      case "proposal.created": {
        const t = ensureTurn(ev.turn_id);
        if (d.propuesta) {
          t.cards.appendChild(proposalCard(d.propuesta));
          scrollToBottom(false);
          refreshStatus();
          // El contorno discontinuo de "pendiente" aparece sin esperar a memory.updated.
          if (window.GraphPanel.isOpen()) window.GraphPanel.reload(false);
        }
        break;
      }
      case "turn.finished":
        finishTurn(ensureTurn(ev.turn_id), d);
        break;
      case "turn.failed":
        failTurn(d, true);
        break;
      case "llm.unavailable":
        showLlmBanner(d);
        break;
      default:
        break;
    }
  }

  function showLlmBanner(d) {
    const b = $("#llm-banner");
    b.textContent = "";
    b.appendChild(document.createTextNode((d.mensaje || "El proveedor de IA no está disponible.") + " "));
    if (d.alternativa === "lmstudio") {
      b.appendChild(document.createTextNode("Puedes cambiar a LM Studio en Ajustes. "));
      const aj = h("button", { class: "btn btn-small", type: "button" }, "Abrir Ajustes");
      aj.addEventListener("click", openSettings);
      b.appendChild(aj);
      b.appendChild(document.createTextNode(" "));
    }
    const x = h("button", { class: "btn btn-small", type: "button" }, "Entendido");
    x.addEventListener("click", function () { b.hidden = true; });
    b.appendChild(x);
    b.hidden = false;
  }

  // ── Tarjetas de propuesta (spec 05 §9.2) ──────────────────────────────
  function proposalCard(p) {
    const card = h("div", { class: "card estado-" + p.estado, dataset: { propuestaId: p.id } });
    fillCard(card, p);
    return card;
  }

  function fillCard(card, p) {
    card.textContent = "";
    card.className = "card estado-" + p.estado;
    card.dataset.estado = p.estado;
    const etiqueta = p.editada && p.estado === "aprobada" ? "Editada y aprobada" : (ETIQUETA_ESTADO[p.estado] || p.estado);
    card.appendChild(h("div", { class: "card-head" },
      h("span", { class: "card-title" }, TITULO_TIPO[p.tipo] || "Propuesta"),
      h("span", { class: "badge " + p.estado }, etiqueta)));

    const resumen = h("div", { class: "card-resumen" });
    window.MathRender.setMathText(resumen, p.resumen || "");
    card.appendChild(resumen);

    const rows = h("div", { class: "card-rows" });
    if (p.direccion) {
      rows.appendChild(h("div", { class: "card-row" }, h("span", { class: "label" }, "Tipo"),
        (p.direccion === "dificultad" ? "Dificultad" : "Progreso") + (p.intensidad ? " · " + p.intensidad : "")));
    }
    (p.cambios || []).forEach(function (c) {
      const antes = c.nivel_anterior !== null && c.nivel_anterior !== undefined ? c.nivel_anterior : c.estimacion_inicial;
      const row = h("div", { class: "card-row" }, h("span", { class: "label" }, "Dominio"),
        h("span", {}, nombre(c.concepto_codigo) + " (" + c.concepto_codigo + ")"),
        levelChip(antes), h("span", { class: "arrow" }, "→"), levelChip(c.nivel_propuesto));
      if ((c.nivel_anterior === null || c.nivel_anterior === undefined) && c.estimacion_inicial !== null && c.estimacion_inicial !== undefined) {
        row.appendChild(h("span", { class: "muted" }, "(sin datos: estimación inicial)"));
      }
      rows.appendChild(row);
    });
    (p.patrones || []).forEach(function (code) {
      rows.appendChild(h("div", { class: "card-row" }, h("span", { class: "label" }, "Patrón"), code));
    });
    (p.patrones_nuevos || []).forEach(function (pn) {
      const row = h("div", { class: "card-row" }, h("span", { class: "label" }, "Patrón nuevo"),
        h("b", {}, pn.codigo), " " + pn.nombre + " · " + nombre(pn.concepto_codigo) + " · severidad " + pn.severidad);
      rows.appendChild(row);
      if (pn.descripcion) {
        const desc = h("div", { class: "card-row muted" });
        window.MathRender.setMathText(desc, pn.descripcion);
        rows.appendChild(desc);
      }
    });
    if (p.bloque_actual) {
      rows.appendChild(h("div", { class: "card-row" }, h("span", { class: "label" }, "Bloque"), "Bloque actual → " + p.bloque_actual));
    }
    card.appendChild(rows);
    if (p.texto_origen) {
      const o = p.texto_origen.length > 180 ? p.texto_origen.slice(0, 179) + "…" : p.texto_origen;
      card.appendChild(h("div", { class: "card-origin" }, "Origen: “" + o + "”"));
    }

    const actions = h("div", { class: "card-actions" });
    if (p.estado === "pendiente") {
      const ok = h("button", { class: "btn btn-primary btn-small", type: "button" }, "Aprobar");
      const ed = h("button", { class: "btn btn-small", type: "button" }, "Editar");
      const no = h("button", { class: "btn btn-small", type: "button" }, "Descartar");
      ok.addEventListener("click", function () { act(card, p, "approve"); });
      ed.addEventListener("click", function () { editCard(card, p); });
      no.addEventListener("click", function () { act(card, p, "discard"); });
      actions.append(ok, ed, no);
    } else if (p.estado === "aprobada") {
      const rv = h("button", { class: "btn btn-small", type: "button", title: "Deshace los cambios con un registro inverso" }, "Revertir");
      rv.addEventListener("click", function () {
        if (confirm("¿Revertir esta propuesta? Se restaurarán los niveles anteriores (queda registrado).")) act(card, p, "revert");
      });
      actions.appendChild(rv);
    }
    if (actions.childNodes.length) card.appendChild(actions);
  }

  function editCard(card, p) {
    if ($(".card-edit", card)) return;
    const form = h("div", { class: "card-edit" });
    const inputs = [];
    (p.cambios || []).forEach(function (c) {
      const inp = h("input", { type: "number", min: "0", max: "1", step: "0.01", value: String(c.nivel_propuesto) });
      inputs.push({ codigo: c.concepto_codigo, input: inp });
      form.appendChild(h("label", {}, "Nivel final de " + nombre(c.concepto_codigo) + " (" + c.concepto_codigo + ")", inp));
    });
    const resumen = h("textarea", { rows: "2" });
    resumen.value = p.resumen || "";
    form.appendChild(h("label", {}, "Resumen", resumen));
    let patrones = null;
    if (p.tipo === "observacion") {
      patrones = h("input", { type: "text", value: (p.patrones || []).join(", "), placeholder: "ERR-…, ERR-…" });
      form.appendChild(h("label", {}, "Patrones", patrones));
    }
    const save = h("button", { class: "btn btn-primary btn-small", type: "button" }, "Aprobar con cambios");
    const cancel = h("button", { class: "btn btn-small", type: "button" }, "Cancelar");
    form.appendChild(h("div", { class: "card-actions" }, save, cancel));
    cancel.addEventListener("click", function () { form.remove(); });
    save.addEventListener("click", function () {
      const niveles = [];
      for (const it of inputs) {
        const v = parseFloat(it.input.value);
        if (isNaN(v) || v < 0 || v > 1) { toast("Cada nivel debe estar entre 0 y 1.", true); it.input.focus(); return; }
        niveles.push({ concepto_codigo: it.codigo, nivel: Math.round(v * 100) / 100 });
      }
      const edicion = { niveles: niveles };
      const r = resumen.value.trim();
      if (r && r !== p.resumen) edicion.resumen = r;
      if (patrones) {
        const lista = patrones.value.split(",").map(function (s) { return s.trim(); }).filter(Boolean);
        if (lista.join(",") !== (p.patrones || []).join(",")) edicion.patrones = lista;
      }
      act(card, p, "approve", edicion);
    });
    card.appendChild(form);
    form.scrollIntoView({ block: "nearest" });
    const first = inputs.length ? inputs[0].input : resumen;
    first.focus({ preventScroll: true });
  }

  async function act(card, p, accion, edicion) {
    card.querySelectorAll("button").forEach(function (b) { b.disabled = true; });
    try {
      await api("POST", "/api/v2/proposals/" + p.id + "/" + accion, edicion);
      toast({ approve: "Propuesta aprobada: memoria actualizada", discard: "Propuesta descartada", revert: "Propuesta revertida" }[accion]);
    } catch (err) {
      toast(err.message, true);
    }
    await refreshCards();
  }

  async function refreshCards() {
    if (!S.current) return;
    const cards = document.querySelectorAll(".card[data-propuesta-id]");
    if (!cards.length) return;
    let lista;
    try {
      lista = await api("GET", "/api/v2/proposals?conversation_id=" + encodeURIComponent(S.current));
    } catch (_e) { return; }
    const porId = new Map(lista.map(function (p) { return [p.id, p]; }));
    cards.forEach(function (card) {
      const p = porId.get(card.dataset.propuestaId);
      if (p) fillCard(card, p);
    });
  }

  // ── Línea de estado (spec 05 §8.2) ────────────────────────────────────
  async function refreshStatus() {
    const box = $("#status-line");
    let st;
    try {
      st = await api("GET", "/api/v2/student/status");
    } catch (err) {
      box.textContent = "⚠ No se pudo leer la memoria de la alumna: " + err.message;
      return;
    }
    box.textContent = "";
    const parts = [];
    parts.push(st.ultima_observacion
      ? h("span", {}, "Última observación ", h("b", {}, fmtFechaCorta(st.ultima_observacion)))
      : h("span", {}, "Sin observaciones todavía"));
    parts.push(h("span", {}, h("b", {}, String(st.pendientes)), st.pendientes === 1 ? " propuesta pendiente" : " propuestas pendientes"));
    if (st.ultimo_cambio) {
      parts.push(h("span", { class: "chip" }, "Último cambio: " + st.ultimo_cambio.codigo + " en ", levelChip(st.ultimo_cambio.nivel)));
    }
    if (st.bloque_actual) parts.push(h("span", {}, "Bloque actual: ", h("b", {}, st.bloque_actual)));
    parts.forEach(function (p, i) {
      if (i) box.appendChild(h("span", { class: "sep" }, "·"));
      box.appendChild(p);
    });
  }

  // ── Ajustes (spec 05 §8.4): proveedor, key, modelos y prueba ────────────────────
  async function loadSettings() {
    try {
      S.settings = await api("GET", "/api/v2/settings");
    } catch (_e) {
      S.settings = null;
    }
    applyLlmState();
  }

  function applyLlmState() {
    const ready = S.settings ? S.settings.llm_configurado : !!CFG.llmConfigurado;
    let note = $("#composer-note");
    if (!ready) {
      if (!note) {
        note = h("div", { id: "composer-note", class: "composer-note" },
          "⚠ No hay modelo de IA configurado: el chat está desactivado. ");
        const b = h("button", { class: "btn btn-small", type: "button" }, "Abrir Ajustes");
        b.addEventListener("click", openSettings);
        note.appendChild(b);
        $("#composer").before(note);
      }
    } else if (note) {
      note.remove();
    }
    setBusy(S.busy);
  }

  function openSettings(seccion) {
    $("#settings-modal").hidden = false;
    renderSettings();
    if (seccion === "documentos") {
      const f = $("#documents-root");
      if (f) { f.scrollIntoView({ block: "center" }); f.focus(); }
    }
  }

  /** Abre una conversación y espera a su WebSocket (regenerar desde el Archivo). */
  async function openConversation(id) {
    await selectConversation(id);
    try { await S.wsReady; } catch (_e) { /* el historial manda */ }
  }
  function closeSettings() { $("#settings-modal").hidden = true; }

  function renderSettings() {
    const body = $("#settings-body");
    body.textContent = "";
    const s = S.settings;
    if (!s) {
      body.appendChild(errorBox("No se pudieron leer los ajustes.", null, function () { loadSettings().then(renderSettings); }));
      return;
    }

    // ── Proveedor ──
    function radio(value, label, sub) {
      const input = h("input", { type: "radio", name: "llm_provider", value: value });
      input.checked = s.llm_provider === value;
      return h("label", { class: "provider-option" }, input, h("span", {}, h("b", {}, label), h("small", { class: "muted" }, sub)));
    }
    const providers = h("div", { class: "provider-options" },
      radio("nvidia", "NVIDIA", "API gratuita en la nube (build.nvidia.com)"),
      radio("lmstudio", "LM Studio", "modelo local, funciona sin internet"));

    // ── NVIDIA ──
    const nvUrl = h("input", { type: "url", value: s.nvidia_base_url, spellcheck: "false" });
    const nvKey = h("input", {
      type: "password", autocomplete: "off", spellcheck: "false",
      placeholder: s.nvidia_api_key_configurada ? "•••••••• guardada · escribe para cambiarla" : "nvapi-…",
    });
    let borrarKey = false;
    const borrar = h("button", { class: "btn btn-small", type: "button" }, "Borrar key");
    borrar.hidden = !s.nvidia_api_key_configurada;
    borrar.addEventListener("click", function () {
      borrarKey = !borrarKey;
      borrar.textContent = borrarKey ? "Se borrará al guardar · deshacer" : "Borrar key";
      nvKey.disabled = borrarKey;
    });
    const almacen = s.almacen_secretos === "keyring"
      ? "Se guarda cifrada en el Administrador de credenciales de Windows."
      : "En desarrollo (WSL) se guarda en secrets.json, solo legible por tu usuario, dentro de la carpeta de datos.";
    const nvBox = h("fieldset", { class: "settings-fieldset" }, h("legend", {}, "NVIDIA"),
      field("URL", nvUrl),
      field("API key", h("div", { class: "row" }, nvKey, borrar), almacen));

    // ── LM Studio ──
    const lmUrl = h("input", { type: "url", value: s.lmstudio_base_url, spellcheck: "false" });
    const lmBox = h("fieldset", { class: "settings-fieldset" }, h("legend", {}, "LM Studio"),
      field("URL", lmUrl, "LM Studio → Developer → Start server."));

    // ── Modelos ──
    const lista = h("datalist", { id: "model-list" });
    const chat = h("input", { type: "text", list: "model-list", value: s.llm_model_chat || "", placeholder: "elige o escribe un modelo", spellcheck: "false" });
    const vision = h("input", { type: "text", list: "model-list", value: s.llm_model_vision || "", placeholder: "opcional (lectura de fotos)", spellcheck: "false" });
    const cargar = h("button", { class: "btn btn-small", type: "button" }, "Cargar modelos del proveedor");
    const modelosMsg = h("span", { class: "muted" });
    const modelBox = h("fieldset", { class: "settings-fieldset" }, h("legend", {}, "Modelos"),
      field("Conversación", chat, "Necesita herramientas (tools) para consultar la memoria y proponer cambios."),
      field("Visión", vision),
      h("div", { class: "row" }, cargar, modelosMsg), lista);

    function provider() {
      const r = body.querySelector('input[name="llm_provider"]:checked');
      return r ? r.value : s.llm_provider;
    }
    function syncProvider() {
      const nv = provider() === "nvidia";
      nvBox.hidden = !nv;
      lmBox.hidden = nv;
    }
    providers.addEventListener("change", function () { syncProvider(); lista.textContent = ""; modelosMsg.textContent = ""; });
    syncProvider();

    cargar.addEventListener("click", async function () {
      cargar.disabled = true;
      modelosMsg.textContent = "Consultando…";
      const nv = provider() === "nvidia";
      const req = { llm_provider: provider(), base_url: nv ? nvUrl.value : lmUrl.value };
      if (nv && nvKey.value.trim()) req.nvidia_api_key = nvKey.value.trim();
      try {
        const r = await api("POST", "/api/v2/settings/llm/models", req);
        lista.textContent = "";
        if (r.error) {
          modelosMsg.textContent = "⚠ " + r.error.message;
        } else {
          r.modelos.forEach(function (m) { lista.appendChild(h("option", { value: m })); });
          modelosMsg.textContent = r.modelos.length + " modelos: haz clic en un campo de modelo para elegir.";
        }
      } catch (err) {
        modelosMsg.textContent = "⚠ " + err.message;
      }
      cargar.disabled = false;
    });

    // ── Documentos (spec 05 §8.4, §9.6): ruta escrita a mano (el diálogo nativo es de la fase 7) ──
    const enWsl = (s.app_data_dir || "").charAt(0) === "/";
    const carpeta = h("input", {
      id: "documents-root", type: "text", value: s.documents_root || "", spellcheck: "false",
      placeholder: enWsl ? "/mnt/c/Users/…/Documents/MathTutor" : "C:\\Users\\…\\Documents\\MathTutor",
      "aria-describedby": "documents-root-help documents-root-error",
    });
    const carpetaWsl = h("small", { class: "muted" });
    const carpetaErr = h("small", { id: "documents-root-error", class: "field-error", role: "alert" });
    carpetaErr.hidden = true;
    const carpetaAyuda = h("small", { id: "documents-root-help", class: "muted" },
      "Ruta completa de una carpeta que ya exista. En Windows se escribe así: ",
      h("code", {}, "C:\\Users\\tu-usuario\\Documents\\MathTutor"),
      ". Si la app corre en WSL, la misma carpeta es ",
      h("code", {}, "/mnt/c/Users/tu-usuario/Documents/MathTutor"),
      " (la unidad C: está en /mnt/c y las barras van al revés).");
    /** En WSL, una ruta de Windows (``C:\…``) se guarda como su equivalente ``/mnt/c/…``. */
    function rutaCarpeta() {
      const v = carpeta.value.trim();
      const m = /^([A-Za-z]):[\\/](.*)$/.exec(v);
      if (enWsl && m) return "/mnt/" + m[1].toLowerCase() + "/" + m[2].replace(/\\/g, "/").replace(/\/+$/, "");
      return v;
    }
    function syncCarpeta() {
      const r = rutaCarpeta();
      carpetaWsl.textContent = r !== carpeta.value.trim() ? "Se guardará como " + r : "";
      carpetaErr.hidden = true;
    }
    carpeta.addEventListener("input", syncCarpeta);
    const docsBox = h("fieldset", { class: "settings-fieldset" }, h("legend", {}, "Documentos"),
      h("label", { class: "settings-field" }, h("span", { class: "settings-label" }, "Carpeta de documentos"),
        carpeta, carpetaWsl, carpetaErr, carpetaAyuda));
    const moverBox = h("div", { class: "move-choice", role: "group", "aria-label": "Documentos existentes" });
    moverBox.hidden = true;

    // ── Guardar ──
    const guardar = h("button", { class: "btn btn-primary", type: "button" }, "Guardar");
    const guardarMsg = h("span", { class: "muted" });
    /** Si la carpeta cambia y ya había una: "¿Mover los documentos existentes o dejarlos?" */
    function preguntarMover() {
      return new Promise(function (resolve) {
        moverBox.textContent = "";
        const mover = h("button", { class: "btn btn-primary btn-small", type: "button" }, "Mover los documentos existentes");
        const dejar = h("button", { class: "btn btn-small", type: "button" }, "Dejarlos donde están");
        const cancelar = h("button", { class: "btn btn-small", type: "button" }, "Cancelar");
        function fin(v) { moverBox.hidden = true; resolve(v); }
        mover.addEventListener("click", function () { fin(true); });
        dejar.addEventListener("click", function () { fin(false); });
        cancelar.addEventListener("click", function () { fin(null); });
        moverBox.append(h("p", {}, h("strong", {}, "¿Mover los documentos existentes o dejarlos?")),
          h("p", { class: "muted" }, "Si los dejas, el Archivo los sigue mostrando desde la carpeta anterior."),
          h("div", { class: "row" }, mover, dejar, cancelar));
        moverBox.hidden = false;
        mover.focus();
      });
    }

    guardar.addEventListener("click", async function () {
      const ruta = rutaCarpeta();
      const cambiaCarpeta = ruta !== (s.documents_root || "");
      let mover = false;
      if (cambiaCarpeta && ruta && s.documents_root) {
        guardar.disabled = true;
        mover = await preguntarMover();
        if (mover === null) { guardar.disabled = false; return; }
      }
      guardar.disabled = true;
      guardarMsg.textContent = mover ? "Moviendo documentos y guardando…" : "Guardando…";
      const payload = {
        llm_provider: provider(),
        nvidia_base_url: nvUrl.value.trim(),
        lmstudio_base_url: lmUrl.value.trim(),
        llm_model_chat: chat.value.trim() || null,
        llm_model_vision: vision.value.trim() || null,
      };
      if (borrarKey) payload.nvidia_api_key = "";
      else if (nvKey.value.trim()) payload.nvidia_api_key = nvKey.value.trim();
      if (cambiaCarpeta) {
        payload.documents_root = ruta;
        payload.mover_documentos = mover;
      }
      try {
        S.settings = await api("PUT", "/api/v2/settings", payload);
        applyLlmState();
        $("#llm-banner").hidden = true;
        toast("Ajustes guardados: se aplican desde el próximo mensaje");
        if (cambiaCarpeta) window.Documents.reloadArchive();
        renderSettings();
      } catch (err) {
        guardarMsg.textContent = "";
        guardar.disabled = false;
        // 422: la carpeta no existe o no admite escritura; 409: no se pudieron mover los PDFs.
        if (cambiaCarpeta && (err.status === 422 || err.status === 409) && typeof (err.data && err.data.detail) === "string") {
          carpetaErr.textContent = "⚠ " + err.message;
          carpetaErr.hidden = false;
          carpeta.focus();
          return;
        }
        toast("No se pudieron guardar los ajustes: " + err.message, true);
      }
    });

    // ── Probar (modelos guardados) ──
    const out = h("div", { class: "probe-result" });
    function probeButton(role, label) {
      const b = h("button", { class: "btn btn-small", type: "button" }, label);
      b.addEventListener("click", function () { probe(role, b); });
      return b;
    }
    async function probe(role, b) {
      b.disabled = true;
      out.textContent = "Probando… (puede tardar unos segundos)";
      try {
        const r = await api("POST", "/api/v2/settings/llm/test?role=" + role);
        out.textContent = "";
        if (r.ok) {
          const c = r.capacidades;
          out.append(h("div", {}, "✓ Conectado con ", h("b", {}, r.model || "(modelo de test)")),
            h("div", { style: "margin-top:6px" },
              h("span", { class: "cap " + (c.tools ? "yes" : "no") }, "herramientas"),
              h("span", { class: "cap " + (c.json_schema ? "yes" : "no") }, "JSON estructurado"),
              h("span", { class: "cap " + (c.vision ? "yes" : "no") }, "visión"),
              h("span", { class: "muted" }, "contexto " + c.context_tokens + " tokens")),
            h("div", { class: "muted", style: "margin-top:6px" }, role === "vision"
              ? (c.vision ? "Puede leer imágenes." : "Este modelo no acepta imágenes.")
              : (c.tools ? "El chat con propuestas funciona con este modelo."
                : "Sin herramientas el agente no puede consultar la memoria ni proponer cambios: elige otro modelo.")));
        } else {
          out.appendChild(errorBox(r.error ? r.error.message : "La prueba ha fallado.", r.error && r.error.code));
        }
      } catch (err) {
        out.textContent = "";
        out.appendChild(errorBox(err.message));
      }
      b.disabled = false;
    }
    const acciones = h("div", { class: "settings-actions" }, guardar, guardarMsg,
      h("span", { class: "spacer" }),
      probeButton("chat", "Probar conversación"), probeButton("vision", "Probar visión"));

    // ── Información ──
    const info = h("dl", { class: "settings-grid settings-info" });
    [
      ["Datos de la app", s.app_data_dir],
      ["Versión", s.version],
    ].forEach(function (r) { info.append(h("dt", {}, r[0]), h("dd", {}, r[1])); });

    body.append(
      h("h3", { class: "settings-h" }, "Proveedor de IA"), providers, nvBox, lmBox, modelBox, docsBox, moverBox,
      acciones, h("div", { class: "muted small" }, "“Probar” comprueba los modelos guardados."), out,
      h("h3", { class: "settings-h" }, "Información"), info);
  }

  function field(label, control, help) {
    return h("label", { class: "settings-field" }, h("span", { class: "settings-label" }, label), control,
      help ? h("small", { class: "muted" }, help) : null);
  }

  // ── Columnas redimensionables y pestañas ──────────────────────────────
  function initResizer() {
    const r = $("#resizer-sidebar");
    const layout = $("#layout");
    let startX = 0, startW = 0;
    r.addEventListener("pointerdown", function (e) {
      startX = e.clientX;
      startW = $("#sidebar").getBoundingClientRect().width;
      r.classList.add("dragging");
      r.setPointerCapture(e.pointerId);
    });
    r.addEventListener("pointermove", function (e) {
      if (!r.classList.contains("dragging")) return;
      const w = Math.max(200, Math.min(480, startW + e.clientX - startX));
      layout.style.setProperty("--sidebar-w", w + "px");
    });
    r.addEventListener("pointerup", function (e) {
      r.classList.remove("dragging");
      r.releasePointerCapture(e.pointerId);
      try { localStorage.setItem("mathtutor.sidebarW", layout.style.getPropertyValue("--sidebar-w")); } catch (_e) { /* sin almacenamiento */ }
    });
    try {
      const saved = localStorage.getItem("mathtutor.sidebarW");
      if (saved) layout.style.setProperty("--sidebar-w", saved);
    } catch (_e) { /* sin almacenamiento */ }
  }

  function initTabs() {
    document.querySelectorAll(".tab").forEach(function (tab) {
      tab.addEventListener("click", function () {
        document.querySelectorAll(".tab").forEach(function (t) { t.classList.toggle("active", t === tab); });
        $("#tab-conversaciones").hidden = tab.dataset.tab !== "conversaciones";
        $("#tab-archivo").hidden = tab.dataset.tab !== "archivo";
        if (tab.dataset.tab === "archivo") window.Documents.showArchive();
      });
    });
  }

  async function loadConceptNames() {
    try {
      const g = await api("GET", "/api/v2/graph");
      g.nodos.forEach(function (n) { S.names[n.codigo] = n.nombre; });
    } catch (_e) { /* los códigos se muestran tal cual */ }
  }

  // ── Arranque ──────────────────────────────────────────────────────────
  async function init() {
    window.GraphPanel.init();
    window.Documents.init();
    initTabs();
    initResizer();
    const input = $("#input");
    $("#composer").addEventListener("submit", function (e) {
      e.preventDefault();
      const t = input.value;
      if (!t.trim() || S.busy) return;
      input.value = "";
      autosize();
      send(t);
    });
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        $("#composer").requestSubmit();
      }
    });
    function autosize() {
      input.style.height = "auto";
      input.style.height = Math.min(220, input.scrollHeight + 2) + "px";
    }
    input.addEventListener("input", autosize);
    $("#new-conv").addEventListener("click", newConversation);
    $("#show-archived").addEventListener("change", function (e) { S.showArchived = e.target.checked; loadConversations(); });
    $("#settings-open").addEventListener("click", openSettings);
    $("#settings-close").addEventListener("click", closeSettings);
    $("#settings-modal").addEventListener("click", function (e) { if (e.target.id === "settings-modal") closeSettings(); });
    document.addEventListener("keydown", function (e) {
      if (e.key !== "Escape") return;
      if (window.Documents.handleEscape()) return;
      if (!$("#settings-modal").hidden) closeSettings();
      else if (window.GraphPanel.isOpen()) window.GraphPanel.close();
    });

    await Promise.all([loadSettings(), loadConceptNames(), loadConversations()]);
    refreshStatus();
    const first = S.convs.find(function (c) { return c.estado === "activa"; });
    if (first) selectConversation(first.id);
    else showEmptyChat();
    setBusy(false);
  }

  window.App = {
    api: api, h: h, escapeHtml: escapeHtml, levelChip: levelChip, toast: toast, errorBox: errorBox,
    openSettings: openSettings, openConversation: openConversation,
    settings: function () { return S.settings; },
  };
  document.addEventListener("DOMContentLoaded", init);
})();
