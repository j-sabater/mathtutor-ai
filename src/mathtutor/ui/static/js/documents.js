/* MathTutor — documentos: tarjeta del chat, Archivo y visor PDF (spec 05 §8.3, §9.3, §9.7, §13).
 *
 * JS sin build. Usa window.App (api, h, toast, errorBox, openSettings, openConversation) y
 * window.MathRender. Los títulos, el "por qué" y los motivos los escribe el LLM: se pintan con
 * textContent o MathRender.setMathText, nunca con innerHTML.
 *
 * PDF.js es un módulo ES vendorizado (nunca CDN): se carga con import() desde la URL que el
 * servidor pone en #viewer[data-pdfjs]. Si no carga, el PDF se abre en otra pestaña.
 */
(function () {
  "use strict";

  const TIPOS = [
    { tipo: "serie_ejercicios", grupo: "Ejercicios", etiqueta: "Serie de ejercicios" },
    { tipo: "apuntes", grupo: "Apuntes", etiqueta: "Apuntes" },
    { tipo: "ejemplo_resuelto", grupo: "Ejemplos", etiqueta: "Ejemplo resuelto" },
  ];
  const VARIANTE = { enunciados: "Enunciados", soluciones: "Soluciones", unico: "PDF" };
  const MOTIVOS = [
    ["muy_facil", "muy fácil"],
    ["muy_dificil", "muy difícil"],
    ["no_es_su_problema", "no es su problema"],
    ["error", "error"],
    ["poco_estilo_evau", "poco estilo EvAU"],
    ["otro", "otro…"],
  ];
  /** Texto para el tutor en la tarjeta de error: el ``mensaje`` del evento es el que ve el
   *  modelo (p. ej. "Dile al tutor que…"), así que estos códigos llevan su propia redacción. */
  const TEXTO_ERROR = {
    NO_FOLDER: "No hay carpeta de documentos: elígela en Ajustes y vuelve a pedir el documento.",
    LLM: "El modelo no pudo producir el documento. Puedes volver a pedirlo.",
    INVALID: "El modelo pidió conceptos o patrones que no existen; no se ha generado nada. Puedes volver a pedirlo.",
  };
  const OCULTOS_KEY = "mathtutor.archivoOcultos";
  const VIEWER_W_KEY = "mathtutor.viewerW";
  const MIN_SCALE = 0.25;
  const MAX_SCALE = 5;

  // ── Utilidades ────────────────────────────────────────────────────────
  function A() { return window.App; }
  function h() { return A().h.apply(null, arguments); }
  function $(sel, root) { return (root || document).querySelector(sel); }
  function toast(msg, isError) { A().toast(msg, isError); }
  function api(method, url, body) { return A().api(method, url, body); }
  function mathText(el, text) { window.MathRender.setMathText(el, text || ""); return el; }

  function docUrl(id) { return "/api/v2/documents/" + encodeURIComponent(id); }
  function fileUrl(id, variante) { return docUrl(id) + "/files/" + encodeURIComponent(variante); }
  function etiquetaTipo(tipo) {
    const t = TIPOS.find(function (x) { return x.tipo === tipo; });
    return t ? t.etiqueta : "Documento";
  }
  function paginas(n) { return n + (n === 1 ? " pág" : " págs"); }
  /** "Ejercicio 3: 7*x no equivale…" → "Ejercicio 3: SymPy no confirmó la solución" (R28b). */
  function resumenDescarte(motivo) {
    const texto = String(motivo || "");
    const i = texto.indexOf(":");
    const etiqueta = (i > 0 ? texto.slice(0, i) : "").trim().slice(0, 60);
    if (!etiqueta) return "Un elemento: SymPy no lo confirmó";
    return etiqueta + (/^ejercicio\b/i.test(etiqueta) ? ": SymPy no confirmó la solución" : ": SymPy no lo confirmó");
  }

  /** Aviso de descartes: una línea corta por elemento y el detalle de SymPy plegado (texto). */
  function descartesCard(desc) {
    const titulo = desc.length === 1 ? "⚠ Uno descartado" : "⚠ " + desc.length + " descartados";
    const lista = h("ul", { class: "doc-discarded-list" });
    desc.forEach(function (m) { lista.appendChild(h("li", {}, resumenDescarte(m))); });
    const detalle = h("pre", {});
    detalle.textContent = desc.join("\n");
    return h("div", { class: "doc-discarded" }, titulo, lista,
      h("details", { class: "doc-log" }, h("summary", {}, "Ver el detalle de SymPy"), detalle));
  }

  function nombreArchivo(a) { return (VARIANTE[a.variante] || a.variante) + " (" + paginas(a.paginas) + ")"; }
  function textoAbrir(variante) {
    return variante === "unico" ? "Abrir PDF" : "Abrir " + (VARIANTE[variante] || variante).toLowerCase();
  }
  function fechaLarga(iso) {
    return new Date(iso).toLocaleDateString("es-ES", { day: "2-digit", month: "2-digit", year: "numeric" });
  }
  function diaLocal(iso) {
    const d = new Date(iso);
    return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
  }

  // ── Acciones comunes ──────────────────────────────────────────────────
  async function reveal(id, variante) {
    try {
      await api("POST", docUrl(id) + "/reveal" + (variante ? "?variante=" + encodeURIComponent(variante) : ""));
      toast("Abriendo la carpeta en el explorador de Windows…");
    } catch (err) {
      if (err.status === 501) toast("“Mostrar en carpeta” solo funciona con la app en Windows. Puedes abrir el PDF en el visor.");
      else if (err.status === 404) toast("No se encuentra el archivo: se movió, se borró o se modificó fuera de la app.", true);
      else toast("No se pudo abrir la carpeta: " + err.message, true);
    }
  }

  /** 👍 / 👎 con motivo (spec 01 §2.1.12). ``onSaved`` se llama tras guardar. */
  function ratingWidget(id, onSaved) {
    const box = h("div", { class: "rating" });
    function pintar() {
      box.textContent = "";
      const up = h("button", { class: "btn btn-small rate-btn", type: "button", title: "Útil", "aria-label": "Útil" }, "👍");
      const down = h("button", {
        class: "btn btn-small rate-btn", type: "button", title: "No útil: elige el motivo",
        "aria-label": "No útil: elige el motivo", "aria-expanded": "false",
      }, "👎 ▾");
      const menu = h("div", { class: "rating-menu", role: "group", "aria-label": "Motivo" });
      menu.hidden = true;
      let motivo = null;
      const chips = MOTIVOS.map(function (m) {
        const b = h("button", { class: "chip-btn", type: "button", "aria-pressed": "false" }, m[1]);
        b.addEventListener("click", function () {
          motivo = m[0];
          chips.forEach(function (c) { c.setAttribute("aria-pressed", c === b ? "true" : "false"); });
        });
        return b;
      });
      const comentario = h("input", { type: "text", maxlength: "2000", placeholder: "Comentario (opcional)", "aria-label": "Comentario" });
      const enviar = h("button", { class: "btn btn-primary btn-small", type: "button" }, "Enviar");
      menu.append(h("div", { class: "chips" }, ...chips), h("div", { class: "row" }, comentario, enviar));
      down.addEventListener("click", function () {
        menu.hidden = !menu.hidden;
        down.setAttribute("aria-expanded", menu.hidden ? "false" : "true");
        if (!menu.hidden) chips[0].focus();
      });
      up.addEventListener("click", function () { guardar(true, null, null); });
      enviar.addEventListener("click", function () {
        if (!motivo) { toast("Elige un motivo para el 👎.", true); return; }
        guardar(false, motivo, comentario.value.trim() || null);
      });
      box.append(h("span", { class: "muted" }, "¿Útil?"), up, down, menu);
    }
    async function guardar(positiva, motivo, comentario) {
      box.querySelectorAll("button, input").forEach(function (b) { b.disabled = true; });
      const body = { positiva: positiva };
      if (motivo) body.motivo = motivo;
      if (comentario) body.comentario = comentario;
      try {
        await api("POST", docUrl(id) + "/rating", body);
      } catch (err) {
        toast("No se pudo guardar la valoración: " + err.message, true);
        box.querySelectorAll("button, input").forEach(function (b) { b.disabled = false; });
        return;
      }
      box.textContent = "";
      const m = MOTIVOS.find(function (x) { return x[0] === motivo; });
      const otra = h("button", { class: "btn btn-small", type: "button" }, "Valorar otra vez");
      otra.addEventListener("click", pintar);
      box.append(h("span", { class: "rating-done" }, "✓ Valoración guardada " + (positiva ? "👍" : "👎" + (m ? " · " + m[1].replace("…", "") : ""))), otra);
      toast("Valoración guardada: el tutor IA la tendrá en cuenta");
      if (onSaved) onSaved();
    }
    pintar();
    return box;
  }

  // ── Tarjeta de documento (spec 05 §9.3) ───────────────────────────────
  function card(d) {
    const archivos = d.archivos || [];
    const doc = { id: d.documento_id, titulo: d.titulo, archivos: archivos };
    const el = h("div", { class: "card doc-card", dataset: { documentoId: d.documento_id } });

    const titulo = mathText(h("span", { class: "card-title" }), d.titulo || "Documento");
    const conCuenta = typeof d.verificados === "number" && typeof d.total === "number";
    const sub = d.tipo === "serie_ejercicios" && conCuenta
      ? d.verificados + (d.verificados === 1 ? " ejercicio" : " ejercicios")
      : etiquetaTipo(d.tipo);
    el.appendChild(h("div", { class: "card-head" },
      h("span", { class: "doc-head" }, h("span", { "aria-hidden": "true" }, "📄"), titulo, h("span", { class: "muted" }, "· " + sub)),
      conCuenta
        ? h("span", { class: "badge verified", title: "Cada resultado matemático está comprobado con SymPy" },
          "✓ " + d.verificados + "/" + d.total + " verificados")
        : null));

    el.appendChild(h("div", { class: "doc-files muted" }, archivos.map(nombreArchivo).join(" · ")));
    if (d.por_que) el.appendChild(mathText(h("div", { class: "doc-why" }), d.por_que));
    const desc = d.descartados || [];
    if (desc.length) el.appendChild(descartesCard(desc));

    const actions = h("div", { class: "card-actions" });
    archivos.forEach(function (a, i) {
      const b = h("button", { class: "btn btn-small" + (i === 0 ? " btn-primary" : ""), type: "button" }, textoAbrir(a.variante));
      b.addEventListener("click", function () { Viewer.open(doc, a.variante); });
      actions.appendChild(b);
    });
    const carpeta = h("button", { class: "btn btn-small", type: "button" }, "Mostrar en carpeta");
    carpeta.addEventListener("click", function () { reveal(doc.id, archivos.length ? archivos[0].variante : null); });
    actions.appendChild(carpeta);
    el.appendChild(actions);
    el.appendChild(ratingWidget(doc.id));  // memory.updated refresca el Archivo
    return el;
  }

  /** Tarjeta restaurada desde ``GET /api/v2/documents?conversation_id=`` (spec 05 §8.2).
   *  El "por qué" no se guarda en el grafo: la tarjeta restaurada no lo lleva. */
  function cardFromListado(d) {
    const v = d.verificacion;
    return card({
      documento_id: d.id,
      titulo: d.titulo,
      tipo: d.tipo,
      archivos: d.archivos || [],
      verificados: v ? v.verificados : undefined,
      total: v ? v.total : undefined,
      descartados: v ? (v.descartados || []).map(function (x) { return x.motivo; }) : [],
      por_que: "",
    });
  }

  /** Error de ``generar_documento`` (spec 05 §13): mensaje, log plegable y ``.tex``. */
  function errorCard(err) {
    err = err || {};
    const el = h("div", { class: "card doc-error", role: "alert" });
    el.appendChild(h("div", { class: "card-head" },
      h("span", { class: "card-title" }, h("span", { class: "icon", "aria-hidden": "true" }, "⚠ "), "No se pudo generar el documento"),
      err.codigo ? h("span", { class: "code" }, err.codigo) : null));
    el.appendChild(h("div", {}, TEXTO_ERROR[err.codigo] || err.mensaje || "La generación ha fallado."));
    if (err.codigo === "NO_FOLDER") {
      const b = h("button", { class: "btn btn-small", type: "button" }, "Elegir carpeta en Ajustes");
      b.addEventListener("click", function () { A().openSettings("documentos"); });
      el.appendChild(h("div", { class: "card-actions" }, b));
    }
    if (err.log) {
      el.appendChild(h("details", { class: "doc-log" },
        h("summary", {}, "Ver el log de compilación"), h("pre", {}, err.log)));
    }
    if (err.tex_id) {
      const s = A().settings();
      const dir = s && s.app_data_dir;
      const sep = dir && dir.indexOf("\\") >= 0 ? "\\" : "/";
      const ruta = dir ? dir + sep + "tex" + sep + err.tex_id : "tex/" + err.tex_id;
      el.appendChild(h("div", { class: "muted small" }, "El .tex está en ", h("code", {}, ruta)));
    }
    return el;
  }

  // ── Archivo (spec 05 §8.3) ────────────────────────────────────────────
  const Archive = {
    loaded: false,
    q: "",
    seq: 0,
    items: [],
    detalles: new Map(),  // id → detalle (estado de los archivos, conversación de origen)
    timer: null,

    init: function () {
      const input = $("#archive-search");
      const self = this;
      input.addEventListener("input", function () {
        clearTimeout(self.timer);
        self.timer = setTimeout(function () { self.q = input.value.trim(); self.reload(); }, 250);
      });
    },

    /** Al mostrar la pestaña: recarga y vuelve a comprobar los archivos en disco. */
    show: function () {
      this.detalles.clear();
      this.reload();
    },

    ocultos: function () {
      try { return new Set(JSON.parse(localStorage.getItem(OCULTOS_KEY) || "[]")); } catch (_e) { return new Set(); }
    },

    ocultar: function (id) {
      const s = this.ocultos();
      s.add(id);
      try { localStorage.setItem(OCULTOS_KEY, JSON.stringify(Array.from(s))); } catch (_e) { /* sin almacenamiento */ }
      this.render();
    },

    reload: async function () {
      const seq = ++this.seq;
      const tree = $("#archive-tree");
      if (!this.loaded) {
        tree.textContent = "";
        tree.appendChild(h("div", { class: "muted", style: "padding:8px 4px" }, "Cargando el archivo…"));
      }
      let lista;
      try {
        lista = await api("GET", "/api/v2/documents" + (this.q ? "?q=" + encodeURIComponent(this.q) : ""));
      } catch (err) {
        if (seq !== this.seq) return;
        tree.textContent = "";
        tree.appendChild(A().errorBox("No se pudo cargar el archivo: " + err.message, null, this.reload.bind(this)));
        return;
      }
      if (seq !== this.seq) return;
      this.loaded = true;
      this.items = lista;
      this.render();
      this.comprobar(lista);
    },

    render: function () {
      const tree = $("#archive-tree");
      tree.textContent = "";
      const ocultos = this.ocultos();
      const visibles = this.items.filter(function (d) { return !ocultos.has(d.id); });
      if (!visibles.length) {
        tree.appendChild(this.q
          ? h("div", { class: "empty-state" }, h("p", { class: "muted" }, "Nada coincide con «" + this.q + "»."))
          : h("div", { class: "empty-state" },
            h("div", { class: "empty-icon", "aria-hidden": "true" }, "📄"),
            h("p", {}, h("strong", {}, "Aún no hay documentos.")),
            h("p", { class: "muted" }, "Pide en el chat una serie de ejercicios, unos apuntes o un ejemplo resuelto: los PDFs aparecerán aquí.")));
        return;
      }
      const self = this;
      TIPOS.forEach(function (t) {
        const docs = visibles.filter(function (d) { return d.tipo === t.tipo; });
        if (!docs.length) return;
        const group = h("details", { class: "archive-group", open: true },
          h("summary", {}, t.grupo, h("span", { class: "count" }, String(docs.length))));
        let dia = null;
        let ul = null;
        docs.forEach(function (d) {
          const k = diaLocal(d.fecha);
          if (k !== dia) {
            dia = k;
            group.appendChild(h("div", { class: "archive-date" }, fechaLarga(d.fecha)));
            ul = h("ul", { class: "archive-list" });
            group.appendChild(ul);
          }
          ul.appendChild(self.item(d));
        });
        tree.appendChild(group);
      });
      this.detalles.forEach(function (det, id) { self.marcar(id, det); });
    },

    item: function (d) {
      const self = this;
      const archivos = d.archivos || [];
      const doc = { id: d.id, titulo: d.titulo, archivos: archivos };
      const li = h("li", { class: "archive-item", dataset: { id: d.id } });

      const abrir = h("button", { class: "archive-open", type: "button", title: "Abrir en el visor" });
      mathText(abrir, d.titulo);
      abrir.addEventListener("click", function () { if (archivos.length) Viewer.open(doc, archivos[0].variante); });
      const head = h("div", { class: "archive-row" }, abrir);
      if (d.version > 1) head.appendChild(h("span", { class: "badge", title: "Versión regenerada" }, "v" + d.version));
      li.appendChild(head);

      const meta = [];
      if ((d.conceptos || []).length) meta.push(d.conceptos.map(function (c) { return c.nombre || c.codigo; }).join(" · "));
      const val = d.valoraciones || [];
      const up = val.filter(function (v) { return v.positiva; }).length;
      if (val.length) meta.push("👍 " + up + " · 👎 " + (val.length - up));
      if (meta.length) li.appendChild(h("div", { class: "archive-meta muted" }, meta.join("  ·  ")));

      if (archivos.length > 1) {
        const files = h("div", { class: "archive-files" });
        archivos.forEach(function (a) {
          const b = h("button", { class: "file-chip", type: "button", title: "Abrir " + VARIANTE[a.variante] + " en el visor" }, "📄 " + nombreArchivo(a));
          b.addEventListener("click", function () { Viewer.open(doc, a.variante); });
          files.appendChild(b);
        });
        li.appendChild(files);
      }
      li.appendChild(h("div", { class: "archive-status", hidden: true }));

      const acciones = h("div", { class: "archive-actions" });
      function accion(icono, titulo, fn) {
        const b = h("button", { class: "icon-btn", type: "button", title: titulo, "aria-label": titulo }, icono);
        b.addEventListener("click", fn);
        acciones.appendChild(b);
        return b;
      }
      const rating = h("div", { class: "archive-rating" });
      rating.hidden = true;
      accion("📂", "Mostrar en la carpeta", function () { reveal(d.id, archivos.length ? archivos[0].variante : null); });
      const valorar = accion("👍", "Valorar", function () {
        if (!rating.firstChild) rating.appendChild(ratingWidget(d.id));
        rating.hidden = !rating.hidden;
        valorar.setAttribute("aria-expanded", rating.hidden ? "false" : "true");
      });
      valorar.setAttribute("aria-expanded", "false");
      accion("💬", "Ver la conversación de origen", function () { self.verConversacion(d); });
      accion("↻", "Regenerar (crea una versión nueva)", function () { self.regenerar(d); });
      li.appendChild(acciones);
      li.appendChild(rating);
      return li;
    },

    detalle: async function (id) {
      if (this.detalles.has(id)) return this.detalles.get(id);
      const det = await api("GET", docUrl(id));
      this.detalles.set(id, det);
      return det;
    },

    /** Comprueba en segundo plano que los PDFs siguen en disco (pocas peticiones a la vez). */
    comprobar: async function (lista) {
      const self = this;
      const pendientes = lista.filter(function (d) { return !self.detalles.has(d.id); });
      async function trabajador() {
        while (pendientes.length) {
          const d = pendientes.shift();
          try {
            const det = await self.detalle(d.id);
            self.marcar(d.id, det);
          } catch (_e) { /* el elemento se queda sin marca */ }
        }
      }
      await Promise.all([trabajador(), trabajador(), trabajador(), trabajador()]);
    },

    marcar: function (id, det) {
      const li = document.querySelector('.archive-item[data-id="' + CSS.escape(id) + '"]');
      if (!li) return;
      const status = $(".archive-status", li);
      const malos = (det.archivos || []).filter(function (a) { return a.estado !== "ok"; });
      li.classList.toggle("missing", malos.length > 0);
      status.textContent = "";
      status.hidden = !malos.length;
      if (!malos.length) return;
      const modificado = malos.every(function (a) { return a.estado === "modificado"; });
      const buscar = h("button", { class: "btn btn-small", type: "button" }, "Volver a buscar");
      const quitar = h("button", { class: "btn btn-small", type: "button", title: "Solo lo oculta en esta lista" }, "Quitar del archivo");
      const self = this;
      buscar.addEventListener("click", async function () {
        self.detalles.delete(id);
        buscar.disabled = true;
        try {
          const nuevo = await self.detalle(id);
          self.marcar(id, nuevo);
          if (!(nuevo.archivos || []).some(function (a) { return a.estado !== "ok"; })) toast("Archivo encontrado de nuevo");
          else toast("Sigue sin aparecer en la carpeta de documentos.", true);
        } catch (err) {
          buscar.disabled = false;
          toast(err.message, true);
        }
      });
      quitar.addEventListener("click", function () { self.ocultar(id); toast("Quitado del archivo (el documento sigue en la memoria)"); });
      status.append(h("span", { class: "tag-missing" }, "⚠ " + (modificado ? "modificado fuera de la app" : "no encontrado")), buscar, quitar);
    },

    verConversacion: async function (d) {
      let det;
      try { det = await this.detalle(d.id); } catch (err) { toast(err.message, true); return; }
      if (!det.conversacion_id) { toast("Este documento no tiene conversación de origen.", true); return; }
      await A().openConversation(det.conversacion_id);
    },

    regenerar: async function (d) {
      let det;
      try { det = await this.detalle(d.id); } catch (err) { toast(err.message, true); return; }
      if (!confirm("¿Regenerar «" + d.titulo + "»? Se crea una versión nueva; la actual no se borra.")) return;
      // Los eventos de la versión nueva llegan por el WebSocket de la conversación de origen.
      if (det.conversacion_id) await A().openConversation(det.conversacion_id);
      try {
        await api("POST", docUrl(d.id) + "/regenerate");
        toast("Generando una versión nueva: aparecerá en la conversación de origen.");
      } catch (err) {
        toast("No se pudo regenerar: " + err.message, true);
      }
    },
  };

  // ── Visor PDF (spec 05 §9.7) ──────────────────────────────────────────
  const Viewer = {
    root: null,
    ui: null,
    lib: null,
    libPromise: null,
    doc: null,
    variante: null,
    pdf: null,
    page: 1,
    pages: 0,
    zoom: "fit-width",   // "fit-width" | "fit-page" | número
    zoomAntes: null,
    scale: 1,
    fs: false,
    pseudoFs: false,
    seq: 0,
    renderSeq: 0,
    renderTask: null,
    textos: null,
    busqueda: { q: "", matches: [], idx: -1 },

    init: function () {
      this.root = $("#viewer");
      const self = this;
      document.addEventListener("fullscreenchange", function () {
        const on = document.fullscreenElement === self.root;
        if (on !== self.fs) self.setFs(on);
      });
      document.addEventListener("keydown", function (e) { self.onKey(e); });
      this.initResizer();
    },

    loadLib: function () {
      const url = this.root.dataset.pdfjs;
      const worker = this.root.dataset.pdfjsWorker;
      if (!url || !worker) return Promise.reject(new Error("PDF.js no está instalado"));
      const self = this;
      if (!this.libPromise) {
        this.libPromise = import(url).then(function (lib) {
          lib.GlobalWorkerOptions.workerSrc = worker;
          self.lib = lib;
          return lib;
        });
        this.libPromise.catch(function () { self.libPromise = null; });
      }
      return this.libPromise;
    },

    /** Abre ``doc`` (``{id, titulo, archivos}``) por la ``variante`` indicada. */
    open: async function (doc, variante) {
      const url = fileUrl(doc.id, variante);
      const seq = ++this.seq;
      let lib;
      try {
        lib = await this.loadLib();
      } catch (_e) {
        this.fallback(doc, variante, url);
        return;
      }
      if (seq !== this.seq) return;
      this.doc = doc;
      this.variante = variante;
      this.build();
      this.mostrarMensaje("Cargando el PDF…");
      if (this.pdf) { this.pdf.destroy(); this.pdf = null; }
      this.textos = null;
      this.busqueda = { q: "", matches: [], idx: -1 };
      this.ui.search.value = "";
      this.ui.count.textContent = "";
      try {
        const pdf = await lib.getDocument({ url: url, isEvalSupported: false }).promise;
        if (seq !== this.seq) { pdf.destroy(); return; }
        this.pdf = pdf;
        this.pages = pdf.numPages;
        this.page = 1;
        await this.render();
        this.root.focus({ preventScroll: true });
      } catch (err) {
        if (seq !== this.seq) return;
        const status = err && err.status;
        this.mostrarMensaje(status === 404
          ? "No se encuentra el PDF: se movió, se borró o se modificó fuera de la app."
          : "No se pudo abrir el PDF: " + ((err && err.message) || "error desconocido"), url);
      }
    },

    /** Sin PDF.js: el PDF se abre en otra pestaña (y queda un enlace en el panel). */
    fallback: function (doc, variante, url) {
      // Con "noopener", window.open devuelve null aunque abra la pestaña: no se puede saber si
      // el navegador la bloqueó, así que el texto vale para los dos casos.
      window.open(url, "_blank", "noopener");
      this.doc = doc;
      this.variante = variante;
      this.build();
      this.mostrarMensaje("El visor no está disponible: el PDF se abre en otra pestaña. Si no se ha abierto, usa este enlace.", url);
    },

    build: function () {
      const root = this.root;
      root.classList.remove("collapsed");
      $("#resizer-viewer").hidden = false;
      if (!this.ui) this.crearUi();
      const ui = this.ui;
      mathText(ui.title, this.doc.titulo || "Documento");
      ui.variants.textContent = "";
      const self = this;
      const archivos = this.doc.archivos || [];
      if (archivos.length > 1) {
        archivos.forEach(function (a) {
          const b = h("button", { class: "seg" + (a.variante === self.variante ? " active" : ""), type: "button", "aria-pressed": a.variante === self.variante ? "true" : "false" }, VARIANTE[a.variante] || a.variante);
          b.addEventListener("click", function () { if (a.variante !== self.variante) self.open(self.doc, a.variante); });
          ui.variants.appendChild(b);
        });
      }
      ui.tab.href = fileUrl(this.doc.id, this.variante);
    },

    crearUi: function () {
      const self = this;
      const root = this.root;
      root.textContent = "";
      function boton(texto, titulo, fn) {
        const b = h("button", { class: "icon-btn", type: "button", title: titulo, "aria-label": titulo }, texto);
        b.addEventListener("click", fn);
        return b;
      }
      const title = h("span", { class: "viewer-title" });
      const variants = h("div", { class: "viewer-variants", role: "group", "aria-label": "Archivo" });
      const close = boton("✕", "Cerrar el visor", function () { self.close(); });
      const prev = boton("◀", "Página anterior", function () { self.go(self.page - 1); });
      const next = boton("▶", "Página siguiente", function () { self.go(self.page + 1); });
      const pageInput = h("input", { class: "page-input", type: "number", min: "1", value: "1", "aria-label": "Página" });
      pageInput.addEventListener("change", function () { self.go(parseInt(pageInput.value, 10) || 1); });
      const total = h("span", { class: "muted" }, "/ 0");
      const zoomOut = boton("−", "Alejar", function () { self.setZoom(self.scale / 1.2); });
      const zoomLabel = h("span", { class: "zoom-label", "aria-live": "polite" }, "100%");
      const zoomIn = boton("+", "Acercar", function () { self.setZoom(self.scale * 1.2); });
      const fit = boton("↔", "Ajustar al ancho", function () { self.setZoom("fit-width"); });
      const search = h("input", { class: "viewer-search", type: "search", placeholder: "Buscar…", "aria-label": "Buscar en el PDF", spellcheck: "false" });
      const count = h("span", { class: "search-count muted", "aria-live": "polite" });
      const up = boton("↑", "Resultado anterior", function () { self.siguiente(-1); });
      const down = boton("↓", "Resultado siguiente", function () { self.siguiente(1); });
      let t = null;
      search.addEventListener("input", function () {
        clearTimeout(t);
        t = setTimeout(function () { self.buscar(search.value); }, 300);
      });
      search.addEventListener("keydown", function (e) {
        if (e.key !== "Enter") return;
        e.preventDefault();
        clearTimeout(t);
        if (search.value.trim() !== self.busqueda.q) self.buscar(search.value);
        else self.siguiente(e.shiftKey ? -1 : 1);
      });
      const tab = h("a", { class: "icon-btn", target: "_blank", rel: "noopener", title: "Abrir en otra pestaña", "aria-label": "Abrir en otra pestaña" }, "⤓");
      const fs = boton("⛶", "Pantalla completa (F11)", function () { self.toggleFs(); });
      const body = h("div", { class: "viewer-body" });
      body.addEventListener("click", function (e) {
        if (!self.fs || !self.pdf || e.target.closest("button, a, input")) return;
        const r = body.getBoundingClientRect();
        self.go(self.page + (e.clientX < r.left + r.width / 2 ? -1 : 1));
      });
      root.append(
        h("header", { class: "viewer-head" }, title, variants, close),
        h("div", { class: "viewer-toolbar" },
          h("span", { class: "group" }, prev, pageInput, total, next),
          h("span", { class: "group" }, zoomOut, zoomLabel, zoomIn, fit),
          h("span", { class: "group search-group" }, search, count, up, down),
          h("span", { class: "spacer" }),
          tab, fs),
        body);
      this.ui = { title: title, variants: variants, pageInput: pageInput, total: total, zoomLabel: zoomLabel, search: search, count: count, tab: tab, fsBtn: fs, body: body, prev: prev, next: next };
      if (window.ResizeObserver) {
        let rt = null;
        new ResizeObserver(function () {
          if (typeof self.zoom === "number" || !self.pdf) return;
          clearTimeout(rt);
          rt = setTimeout(function () { self.render(); }, 120);
        }).observe(body);
      }
    },

    mostrarMensaje: function (texto, url) {
      const body = this.ui.body;
      body.textContent = "";
      const box = h("div", { class: "viewer-msg" }, h("p", {}, texto));
      if (url) box.appendChild(h("a", { class: "btn btn-small", href: url, target: "_blank", rel: "noopener" }, "Abrir el PDF en otra pestaña"));
      body.appendChild(box);
    },

    close: function () {
      if (this.fs) this.exitFs();
      this.seq++;
      if (this.pdf) { this.pdf.destroy(); this.pdf = null; }
      this.doc = null;
      this.root.classList.add("collapsed");
      $("#resizer-viewer").hidden = true;
    },

    go: function (n) {
      if (!this.pdf) return;
      n = Math.max(1, Math.min(this.pages, n));
      if (n === this.page) { this.ui.pageInput.value = String(n); return; }
      this.page = n;
      this.render();
    },

    setZoom: function (z) {
      if (typeof z === "number") z = Math.max(MIN_SCALE, Math.min(MAX_SCALE, z));
      this.zoom = z;
      this.render();
    },

    render: async function () {
      if (!this.pdf) return;
      const seq = ++this.renderSeq;
      const n = this.page;
      const page = await this.pdf.getPage(n);
      if (seq !== this.renderSeq) return;
      const ui = this.ui;
      const base = page.getViewport({ scale: 1 });
      const pad = this.fs ? 0 : 24;
      const w = Math.max(100, ui.body.clientWidth - pad);
      const hgt = Math.max(100, ui.body.clientHeight - pad);
      let scale = this.zoom;
      if (this.zoom === "fit-width") scale = w / base.width;
      else if (this.zoom === "fit-page") scale = Math.min(w / base.width, hgt / base.height);
      scale = Math.max(MIN_SCALE, Math.min(MAX_SCALE, scale));
      this.scale = scale;
      const vp = page.getViewport({ scale: scale });
      const ratio = window.devicePixelRatio || 1;
      // Un canvas nuevo por render: PDF.js no admite dos render() sobre el mismo canvas.
      const canvas = h("canvas", { class: "pdf-page", "aria-label": "Página " + n + " de " + this.pages });
      canvas.width = Math.floor(vp.width * ratio);
      canvas.height = Math.floor(vp.height * ratio);
      canvas.style.width = Math.floor(vp.width) + "px";
      canvas.style.height = Math.floor(vp.height) + "px";
      if (this.renderTask) { try { this.renderTask.cancel(); } catch (_e) { /* ya terminó */ } }
      const task = page.render({ canvas: canvas, viewport: vp, transform: ratio !== 1 ? [ratio, 0, 0, ratio, 0, 0] : null });
      this.renderTask = task;
      try {
        await task.promise;
      } catch (err) {
        if (err && err.name === "RenderingCancelledException") return;
        if (seq === this.renderSeq) this.mostrarMensaje("No se pudo dibujar la página: " + err.message, ui.tab.href);
        return;
      }
      if (seq !== this.renderSeq) return;
      const layer = h("div", { class: "hl-layer" });
      const wrap = h("div", { class: "page-wrap" }, canvas, layer);
      wrap.style.width = canvas.style.width;
      wrap.style.height = canvas.style.height;
      ui.body.textContent = "";
      ui.body.appendChild(wrap);
      ui.pageInput.value = String(n);
      ui.pageInput.max = String(this.pages);
      ui.total.textContent = "/ " + this.pages;
      ui.prev.disabled = n <= 1;
      ui.next.disabled = n >= this.pages;
      ui.zoomLabel.textContent = Math.round(scale * 100) + "%";
      this.resaltar(vp, layer);
    },

    // ── Búsqueda de texto ──
    norm: function (s) { return s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase(); },

    cargarTextos: async function () {
      if (this.textos) return this.textos;
      const pdf = this.pdf;
      const out = [];
      for (let i = 1; i <= pdf.numPages; i++) {
        const p = await pdf.getPage(i);
        const tc = await p.getTextContent();
        out.push(tc.items.filter(function (it) { return typeof it.str === "string" && it.str; }));
      }
      if (pdf === this.pdf) this.textos = out;
      return out;
    },

    buscar: async function (texto) {
      const q = this.norm((texto || "").trim());
      this.busqueda = { q: (texto || "").trim(), matches: [], idx: -1 };
      if (!q || !this.pdf) { this.ui.count.textContent = ""; this.render(); return; }
      this.ui.count.textContent = "Buscando…";
      const textos = await this.cargarTextos();
      const matches = [];
      const self = this;
      textos.forEach(function (items, p) {
        items.forEach(function (it, j) {
          const s = self.norm(it.str);
          let k = s.indexOf(q);
          while (k >= 0) {
            matches.push({ page: p + 1, item: j, start: k, len: q.length, n: s.length });
            k = s.indexOf(q, k + q.length);
          }
        });
      });
      if (this.busqueda.q !== (texto || "").trim()) return;  // llegó otra búsqueda
      this.busqueda.matches = matches;
      if (!matches.length) { this.ui.count.textContent = "Sin resultados"; this.render(); return; }
      const desde = matches.findIndex(function (m) { return m.page >= self.page; });
      this.irA(desde >= 0 ? desde : 0);
    },

    siguiente: function (delta) {
      const m = this.busqueda.matches;
      if (!m.length) return;
      this.irA((this.busqueda.idx + delta + m.length) % m.length);
    },

    irA: function (idx) {
      this.busqueda.idx = idx;
      const m = this.busqueda.matches[idx];
      this.ui.count.textContent = (idx + 1) + "/" + this.busqueda.matches.length;
      this.page = m.page;
      this.render();
    },

    resaltar: function (vp, layer) {
      const b = this.busqueda;
      if (!b.matches.length || !this.textos) return;
      const items = this.textos[this.page - 1] || [];
      const self = this;
      let actual = null;
      b.matches.forEach(function (m, i) {
        if (m.page !== self.page) return;
        const it = items[m.item];
        if (!it) return;
        const tr = it.transform;
        const alto = it.height || Math.hypot(tr[2], tr[3]);
        const x0 = tr[4] + it.width * (m.start / m.n);
        const x1 = tr[4] + it.width * ((m.start + m.len) / m.n);
        // PDF.js 6 solo tiene convertToViewportPoint (convertToViewportRectangle ya no existe).
        const p0 = vp.convertToViewportPoint(x0, tr[5] - alto * 0.2);
        const p1 = vp.convertToViewportPoint(x1, tr[5] + alto * 0.9);
        const r = [p0[0], p0[1], p1[0], p1[1]];
        const box = h("div", { class: "hl" + (i === b.idx ? " current" : "") });
        box.style.left = Math.min(r[0], r[2]) + "px";
        box.style.top = Math.min(r[1], r[3]) + "px";
        box.style.width = Math.max(4, Math.abs(r[2] - r[0])) + "px";
        box.style.height = Math.max(4, Math.abs(r[3] - r[1])) + "px";
        layer.appendChild(box);
        if (i === b.idx) actual = box;
      });
      if (actual && !this.fs) actual.scrollIntoView({ block: "center", inline: "nearest" });
    },

    // ── Pantalla completa: fondo oscuro, ajuste a alto, flechas y clic ──
    toggleFs: function () { if (this.fs) this.exitFs(); else this.enterFs(); },

    enterFs: async function () {
      if (!this.pdf) return;
      if (this.root.requestFullscreen) {
        // Algunos contenedores (vistas incrustadas) ni entran ni rechazan: se espera 1 s como mucho.
        const espera = new Promise(function (resolve) { setTimeout(resolve, 1000); });
        try { await Promise.race([this.root.requestFullscreen(), espera]); } catch (_e) { /* sin API */ }
        if (document.fullscreenElement === this.root || this.fs) return;
      }
      // Sin API de pantalla completa: modo propio (capa fija a toda la ventana; Esc sale).
      this.pseudoFs = true;
      this.setFs(true);
    },

    exitFs: function () {
      if (document.fullscreenElement === this.root) {
        document.exitFullscreen();
      } else if (this.pseudoFs) {
        this.pseudoFs = false;
        this.setFs(false);
      }
    },

    setFs: function (on) {
      this.fs = on;
      this.root.classList.toggle("fullscreen", on);
      if (this.ui) {
        this.ui.fsBtn.setAttribute("aria-pressed", on ? "true" : "false");
        this.ui.fsBtn.title = on ? "Salir de pantalla completa (Esc)" : "Pantalla completa (F11)";
      }
      if (on) { this.zoomAntes = this.zoom; this.zoom = "fit-page"; this.root.focus({ preventScroll: true }); }
      else { this.pseudoFs = false; this.zoom = this.zoomAntes || "fit-width"; }
      this.render();
    },

    /** Escape en el modo propio (la API de pantalla completa ya gestiona Esc). */
    handleEscape: function () {
      if (this.pseudoFs) { this.exitFs(); return true; }
      return false;
    },

    onKey: function (e) {
      if (!this.pdf) return;
      if (e.key === "F11") {
        e.preventDefault();
        this.toggleFs();
        return;
      }
      const enVisor = this.fs || (document.activeElement && this.root.contains(document.activeElement));
      if (!enVisor) return;
      const t = e.target;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA")) return;
      const nav = {
        ArrowRight: 1, ArrowDown: 1, PageDown: 1, " ": 1,
        ArrowLeft: -1, ArrowUp: -1, PageUp: -1,
      };
      if (this.fs && nav[e.key] !== undefined) {
        e.preventDefault();
        this.go(this.page + nav[e.key]);
      } else if (!this.fs && (e.key === "ArrowRight" || e.key === "ArrowLeft" || e.key === "PageDown" || e.key === "PageUp")) {
        e.preventDefault();
        this.go(this.page + (e.key === "ArrowRight" || e.key === "PageDown" ? 1 : -1));
      } else if (e.key === "Home") {
        e.preventDefault();
        this.go(1);
      } else if (e.key === "End") {
        e.preventDefault();
        this.go(this.pages);
      } else if (e.key === "+" || e.key === "=") {
        e.preventDefault();
        this.setZoom(this.scale * 1.2);
      } else if (e.key === "-") {
        e.preventDefault();
        this.setZoom(this.scale / 1.2);
      }
    },

    initResizer: function () {
      const r = $("#resizer-viewer");
      const layout = $("#layout");
      let startX = 0, startW = 0;
      r.addEventListener("pointerdown", function (e) {
        startX = e.clientX;
        startW = $("#viewer").getBoundingClientRect().width;
        r.classList.add("dragging");
        r.setPointerCapture(e.pointerId);
      });
      r.addEventListener("pointermove", function (e) {
        if (!r.classList.contains("dragging")) return;
        const w = Math.max(320, Math.min(window.innerWidth * 0.6, startW - (e.clientX - startX)));
        layout.style.setProperty("--viewer-w", Math.round(w) + "px");
      });
      r.addEventListener("pointerup", function (e) {
        r.classList.remove("dragging");
        r.releasePointerCapture(e.pointerId);
        try { localStorage.setItem(VIEWER_W_KEY, layout.style.getPropertyValue("--viewer-w")); } catch (_e) { /* sin almacenamiento */ }
      });
      try {
        const saved = localStorage.getItem(VIEWER_W_KEY);
        if (saved) layout.style.setProperty("--viewer-w", saved);
      } catch (_e) { /* sin almacenamiento */ }
    },
  };

  window.Documents = {
    init: function () { Archive.init(); Viewer.init(); },
    card: card,
    cardFromListado: cardFromListado,
    errorCard: errorCard,
    showArchive: function () { Archive.show(); },
    reloadArchive: function () { if (Archive.loaded) Archive.reload(); },
    handleEscape: function () { return Viewer.handleEscape(); },
    open: function (doc, variante) { return Viewer.open(doc, variante); },
  };
})();
