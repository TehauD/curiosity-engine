// The Mind: a living 3D map of every discovery, concept and question.
(() => {
  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const clip = (s, n) => (s = String(s || "")).length > n ? s.slice(0, n - 1).replace(/\s+\S*$/, "") + "…" : s;
  const nice = d => { try { return new Date(d + "T00:00:00Z").toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }); } catch { return d; } };
  const rgba = (hex, a) => { const h = hex.replace("#", ""), n = parseInt(h.length === 3 ? h.replace(/./g, "$&$&") : h, 16); return `rgba(${n >> 16 & 255},${n >> 8 & 255},${n & 255},${a})`; };
  const P = () => CE.prefs;
  const reduceNow = () => P().motion === "reduce" || (P().motion !== "full" && matchMedia("(prefers-reduced-motion: reduce)").matches);
  let reduce = reduceNow();
  let T = CE.tokens();
  const webgl = () => { try {
    const c = document.createElement("canvas");
    const gl = c.getContext("webgl2") || c.getContext("webgl");
    if (!gl || gl.isContextLost() || !gl.getParameter(gl.VERSION)) return false;
    gl.getExtension("WEBGL_lose_context")?.loseContext(); // release probe
    return true;
  } catch { return false; } };

  // Wren's panel and the key fold to a tab at the edge and open as they were left, kept with the map's lens;
  // on a phone they start folded.
  const PANELS = (() => { try { return JSON.parse(localStorage.getItem("ce:mapLens"))?.panels || {}; } catch { return {}; } })();
  function foldable(panel, tog, key) {
    if (!panel || !tog) return;
    const phone = matchMedia("(max-width: 760px)").matches;
    const fold = (closed, keep) => {
      panel.classList.toggle("closed", closed); tog.setAttribute("aria-expanded", String(!closed));
      if (!keep || phone) return;
      PANELS[key] = closed ? "closed" : "open";
      try { const L = JSON.parse(localStorage.getItem("ce:mapLens")) || {}; L.panels = PANELS; localStorage.setItem("ce:mapLens", JSON.stringify(L)); } catch {}
    };
    fold(phone ? key === "today" : PANELS[key] === "closed");
    tog.addEventListener("click", () => { if (LAY.dragged) return; fold(!panel.classList.contains("closed"), true); LAY.changed(); });
    FOLDS[key] = closed => { fold(closed, true); LAY.changed(); };
    LAY.apply();
  }
  const FOLDS = {};

  // ── layout: a few presets, and panels moved or resized by hand ──
  // A preset places the panels (the key, the feed and the card that opens for a hub, a day or a person); any panel can
  // then be dragged by its title bar and resized from its lower corner. Each is kept against the edges it is nearest,
  // so it stays in place when the window changes size. Choosing a preset, or Reset, puts every panel back. Kept in
  // this browser only; on a phone the panels keep their fixed places.
  const LAYOUT_KEY = "ce:mapLayout";
  const PRESETS = [
    ["standard", "Standard", "Key on the left, discoveries on the right"],
    ["reading", "Reading", "A wider feed for reading; the key folded"],
    ["mirror", "Mirrored", "Discoveries on the left, key and cards on the right"],
    ["map", "Map first", "Both panels folded to tabs, the map in full"],
  ];
  const LAY = (() => {
    let L; try { L = JSON.parse(localStorage.getItem(LAYOUT_KEY)) || {}; } catch { L = {}; }
    if (!PRESETS.some(p => p[0] === L.preset)) L.preset = "standard";
    L.p = L.p && typeof L.p === "object" ? L.p : {};
    const PAN = { today: "#today", key: "#mapLegend", card: "#inspector" };
    const phone = () => matchMedia("(max-width: 760px)").matches;
    const save = () => { try { localStorage.setItem(LAYOUT_KEY, JSON.stringify(L)); } catch {} };
    const hud = () => document.getElementById("hud");
    const TOP = 60, M = 8;   // the header's height, and the least margin kept from the window's edges
    // panels stay above the dock (search, filters and the timeline), so its controls and their own corners stay in reach
    const foot = () => { const d = document.querySelector(".dock"); const r = d && d.getBoundingClientRect(); return r && r.height ? Math.max(M, innerHeight - r.top + M) : M; };
    const place = (el, q) => {
      const st = el.style;
      if (!q || phone()) { for (const k of ["left", "right", "top", "bottom", "width", "height", "maxHeight"]) st[k] = ""; el.classList.remove("moved"); return; }
      const W = innerWidth, H = innerHeight, w = Math.max(200, Math.min(q.w || el.offsetWidth, W - 2 * M));
      const h = q.h ? Math.max(120, Math.min(q.h, H - TOP - M)) : 0;
      const F = foot(), x = Math.max(M, Math.min(q.x, W - w - M)), y = q.ay === "t" ? Math.max(TOP, Math.min(q.y, H - F - 48)) : Math.max(F, Math.min(q.y, H - TOP - 48));
      el.classList.add("moved");
      // never taller than the room between the header and the dock, on the side it is kept against
      const room = q.ay === "t" ? H - y - F : H - TOP - y;
      st.width = w + "px"; st.height = h ? Math.min(h, room) + "px" : ""; st.maxHeight = h ? "none" : room + "px";
      if (q.ax === "r") { st.right = x + "px"; st.left = "auto"; } else { st.left = x + "px"; st.right = "auto"; }
      if (q.ay === "b") { st.bottom = y + "px"; st.top = "auto"; } else { st.top = y + "px"; st.bottom = "auto"; }
    };
    const api = {
      dragged: false,
      get: () => JSON.parse(JSON.stringify(L)),
      apply() {
        const h = hud(); if (!h) return;
        for (const [k] of PRESETS) h.classList.toggle("lay-" + k, L.preset === k);
        for (const [k, q] of Object.entries(PAN)) { const el = document.querySelector(q); if (el) place(el, L.p[k]); }
      },
      changed() { dispatchEvent(new Event("ce:layout")); },
      preset(k, fromUser = true) {
        L.preset = k; L.p = {}; save(); api.apply();
        if (fromUser) {
          const fold = { standard: [false, false], reading: [false, true], mirror: [false, false], map: [true, true] }[k];
          FOLDS.today?.(fold[0]); FOLDS.key?.(fold[1]);
        }
        api.changed(); syncLayoutPop();
      },
      reset() { api.preset("standard"); },
      // where a panel now stands, kept against its nearer edges
      keep(key, el, sized) {
        const r = el.getBoundingClientRect(), W = innerWidth, H = innerHeight, q = L.p[key] || {};
        q.ax = r.left + r.width / 2 > W / 2 ? "r" : "l"; q.x = Math.round(q.ax === "r" ? W - r.right : r.left);
        q.ay = r.top + r.height / 2 > (H + TOP) / 2 ? "b" : "t"; q.y = Math.round(q.ay === "b" ? H - r.bottom : r.top);
        q.w = Math.round(r.width); if (sized) q.h = Math.round(r.height);
        L.p[key] = q; save(); place(el, q); api.changed(); syncLayoutPop();
      },
    };
    // Dragging: from the title bar (the fold button, or the card's top strip), or the lower corner to resize.
    const GRIP = 18;
    const INTERACTIVE = "a,input,select,textarea,label,summary,[contenteditable],.x,[data-fc-close],[role=tab],.ptabs button";
    const mode = (el, key, e) => {
      if (phone() || el.classList.contains("closed")) return null;
      const r = el.getBoundingClientRect();
      if (e.clientX > r.right - GRIP && e.clientY > r.bottom - GRIP) return "size";
      if (e.target.closest(".collapse")?.parentElement === el) return "move";
      if (key === "card" && e.clientY < r.top + 30 && !e.target.closest(INTERACTIVE + ",button")) return "move";
      return null;
    };
    addEventListener("pointerdown", e => {
      if (e.button !== 0) return;
      for (const [key, q] of Object.entries(PAN)) {
        const el = document.querySelector(q); if (!el || el.hidden || !el.contains(e.target)) continue;
        const m = mode(el, key, e); if (!m) return;
        const r0 = el.getBoundingClientRect(), x0 = e.clientX, y0 = e.clientY, F = foot();
        let on = false;
        const move = ev => {
          const dx = ev.clientX - x0, dy = ev.clientY - y0;
          if (!on) { if (Math.hypot(dx, dy) < 5) return; on = true; api.dragged = true; el.classList.add("dragging"); document.body.classList.add("laying"); }
          ev.preventDefault();
          const st = el.style; st.right = st.bottom = "auto"; el.classList.add("moved");
          if (m === "move") {
            st.left = Math.max(M, Math.min(innerWidth - r0.width - M, r0.left + dx)) + "px";
            st.top = Math.max(TOP, Math.min(innerHeight - F - Math.min(r0.height, innerHeight - F - TOP), r0.top + dy)) + "px";
            st.width = r0.width + "px"; st.height = r0.height + "px"; st.maxHeight = "none";
          } else {
            st.left = r0.left + "px"; st.top = r0.top + "px";
            st.width = Math.max(220, Math.min(innerWidth - r0.left - M, r0.width + dx)) + "px";
            st.height = Math.max(140, Math.min(innerHeight - r0.top - F, r0.height + dy)) + "px"; st.maxHeight = "none";
          }
        };
        const up = () => {
          removeEventListener("pointermove", move); removeEventListener("pointerup", up); removeEventListener("pointercancel", up);
          el.classList.remove("dragging"); document.body.classList.remove("laying");
          // the feed and the key keep the height they were dropped with; the card fits what it shows unless resized
          if (on) { api.keep(key, el, key !== "card" || m === "size" || !!(L.p[key] && L.p[key].h)); setTimeout(() => (api.dragged = false), 0); }
        };
        addEventListener("pointermove", move, { passive: false }); addEventListener("pointerup", up); addEventListener("pointercancel", up);
        return;
      }
    }, true);
    addEventListener("pointermove", e => {   // the resize cursor over a panel's lower corner
      if (e.buttons || phone()) return;
      for (const [key, q] of Object.entries(PAN)) {
        const el = document.querySelector(q); if (!el || el.hidden) continue;
        const m = el.contains(e.target) ? mode(el, key, e) : null;
        el.classList.toggle("resize-at", m === "size");
      }
    }, { passive: true });
    let rz = 0; addEventListener("resize", () => { cancelAnimationFrame(rz); rz = requestAnimationFrame(() => api.apply()); });
    return api;
  })();
  // The layout menu, next to Replay: the presets as a choice of one, with a note on dragging and a Reset.
  function syncLayoutPop() {
    const pop = document.getElementById("layoutPop"); if (!pop) return;
    const L = LAY.get(), custom = Object.keys(L.p).length > 0;
    pop.querySelectorAll("[data-lay]").forEach(b => b.setAttribute("aria-checked", String(b.dataset.lay === L.preset)));
    const st = pop.querySelector(".lay-state"); if (st) st.textContent = custom ? "You have moved or resized a panel: choosing a layout, or Reset, puts it back." : "Drag a panel by its title bar to move it; drag its lower right corner to resize it.";
  }
  function layoutMenu() {
    const btn = document.getElementById("layoutBtn"), pop = document.getElementById("layoutPop");
    if (!btn || !pop) return;
    pop.innerHTML = `<div class="lay-h">Layout</div><div role="radiogroup" aria-label="Layout of the panels" class="lay-list">`
      + PRESETS.map(([k, l, d]) => `<button type="button" role="radio" data-lay="${k}" aria-checked="false"><b>${l}</b><small>${d}</small></button>`).join("")
      + `</div><p class="lay-state small"></p><button type="button" class="btn ghost sm" data-lay-reset>Reset layout</button>`;
    const open = on => { pop.hidden = !on; btn.setAttribute("aria-expanded", String(on)); if (on) { syncLayoutPop(); (pop.querySelector('[aria-checked="true"]') || pop.querySelector("[data-lay]")).focus(); } };
    btn.addEventListener("click", () => open(pop.hidden));
    pop.addEventListener("click", e => {
      const b = e.target.closest("[data-lay]"); if (b) { LAY.preset(b.dataset.lay); return; }
      if (e.target.closest("[data-lay-reset]")) { LAY.reset(); btn.focus(); open(false); }
    });
    pop.addEventListener("keydown", e => {
      if (e.key === "Escape") { e.stopPropagation(); open(false); btn.focus(); return; }
      const bs = [...pop.querySelectorAll("[data-lay]")], i = bs.indexOf(document.activeElement);
      if (i >= 0 && /Arrow(Down|Up|Left|Right)/.test(e.key)) { e.preventDefault(); bs[(i + (/Down|Right/.test(e.key) ? 1 : bs.length - 1)) % bs.length].focus(); }
    });
    addEventListener("pointerdown", e => { if (!pop.hidden && !pop.contains(e.target) && !btn.contains(e.target)) open(false); }, true);
    window.CElayout = { get: LAY.get, preset: k => LAY.preset(k), reset: () => LAY.reset() };
  }
  layoutMenu();

  const ITEM_PARTICLES = { contradicts: 4, extends: 2, supports: 1, analogy: 1, applies: 1, context: 0, evidence: 1, concept: 0 };

  // The 3D library (about 1.6 MB) is fetched only after the first paint, so the poster and the map's data come first.
  // On a slow connection or with data saver on, it waits for a tap.
  const poster = $("#poster");
  const slow = (() => { const c = navigator.connection; return !!c && (c.saveData || /2g|3g/.test(c.effectiveType || "")); })();
  const libGo = slow
    ? new Promise(res => { poster?.classList.add("tap"); $("#posterGo")?.addEventListener("click", () => { poster.classList.remove("tap"); res(); }, { once: true }); })
    : new Promise(res => requestAnimationFrame(() => setTimeout(res, 0)));
  let libP = null;
  const libReady = () => libP ||= libGo.then(() => new Promise(res => {
    if (window.MindLib) return res(true);
    const sc = document.createElement("script");
    sc.src = $("#mind").dataset.lib; sc.onload = () => res(!!window.MindLib); sc.onerror = () => res(false);
    document.head.appendChild(sc);
  }));
  libReady();
  // Keyboard and screen-reader use: when something is opened from the keyboard (find, Enter on a list item, the
  // panels' buttons), focus moves to the inspector's heading so it is read out; closing it returns focus.
  let kbd = false, from = null;
  // Touch (see "touch" in the map below): how far a tap may wander and how long it may last, and a fingertip's reach.
  const TAP_SLOP = 10, TAP_MS = 700, DEAD_ON = 8, REACH = 22;
  let touchMode = matchMedia("(pointer: coarse)").matches;
  addEventListener("keydown", () => { kbd = true; }, true);
  addEventListener("pointerdown", () => { kbd = false; }, true);
  const insp = $("#inspector");
  if (insp) new MutationObserver(() => {
    if (!insp.hidden && kbd) {
      const h = insp.querySelector("h2");
      if (h && document.activeElement !== h) { if (!insp.contains(document.activeElement)) from = document.activeElement; h.tabIndex = -1; h.focus({ preventScroll: true }); }
    }
  }).observe(insp, { attributes: true, attributeFilter: ["hidden"], childList: true });

  const posterOff = () => { if (!poster) return; poster.classList.add("gone"); setTimeout(() => poster.remove(), 900); };

  fetch("/mind.json").then(r => r.json()).then(start).catch(e => { console.error(e); message("The map could not load."); });

  function message(text) {
    const m = document.createElement("div");
    m.className = "mind-msg glass";
    m.innerHTML = `<p>${esc(text)}</p><p><a href="/atlas/">Explore every discovery in the 2D Atlas →</a></p><p><a href="/library/">Browse the research library →</a> · <a href="/today/">Today\'s discoveries →</a></p>`;
    document.body.appendChild(m);
  }

  async function start(D) {
    const byId = new Map(D.nodes.map(n => [n.id, n]));
    const adj = new Map(D.nodes.map(n => [n.id, []]));
    for (const l of D.links) {
      adj.get(l.source)?.push({ id: l.target, l, dir: "out" });
      adj.get(l.target)?.push({ id: l.source, l, dir: "in" });
    }
    const topicColor = g => T.topics[(g || 0) % 12];
    const relColor = r => r === "evidence" ? T.rel.evidence : T.rel[D.relations[r]?.fam || "context"];
    const dark = () => T.theme === "dark";
    const hiddenTopics = () => new Set(P().hidden || []);
    const relLabel = r => D.relations[r]?.label || r;
    const relRank = r => { const i = Object.keys(D.relations).indexOf(r); return i < 0 ? 99 : i; };  // written links in a fixed order of kind, never by similarity

    // ── timeline ranks: the order in which the mind grew ──────
    const items = D.nodes.filter(n => n.k === "i").reverse();  // oldest first
    items.forEach((n, i) => (n.rank = i));
    for (const n of D.nodes) {
      if (n.k === "c") {
        const r = adj.get(n.id).map(a => byId.get(a.id)?.rank ?? 0).sort((a, b) => a - b);
        n.rank = r[1] ?? r[0] ?? 0;
      } else if (n.k === "q") {
        const first = items.findIndex(it => it.d >= n.d);
        n.rank = first < 0 ? items.length - 1 : first;
      } else if (n.k !== "i") n.rank = 0;   // the thesis and its pillars
    }

    // The lens: how the map is coloured and arranged, remembered between visits.
    const saved = (() => { try { return JSON.parse(localStorage.getItem("ce:mapLens")) || {}; } catch { return {}; } })();
    const themes = D.themes || [];
    const state = { hidden: hiddenTopics(), sel: null, seq: null, solo: null, hl: new Set(), hlLinks: new Set(), rel: new Set(Object.keys(D.relations)),
      layers: { c: true, q: true, t: saved.t ?? saved.arrange === "theme", k: saved.k ?? true, h: saved.h ?? true }, upto: items.length,
      color: saved.color || "topic", arrange: themes.length ? saved.arrange || "topic" : "topic",
      form: (saved.fv === 2 && saved.form) || "spiral", size: saved.size || "deg", edges: saved.edges || "all", ecol: saved.ecol || "rel",
      flow: saved.flow ?? true, surf: saved.surf ?? true, panels: PANELS };
    const urlForm = new URLSearchParams(location.search).get("form");
    if (["constellation", "torus", "sphere", "spiral", "field", "argument", "earth"].includes(urlForm)) state.form = urlForm;
    // On Earth, questions, bridge concepts and kinship threads start hidden (see setForm); what is kept is the choice
    // made outside it, so a visit to the globe changes nothing elsewhere.
    let earthLayers = null;
    const saveLens = () => { try { localStorage.setItem("ce:mapLens", JSON.stringify({ color: state.color, arrange: state.arrange, t: state.layers.t, k: earthLayers ? earthLayers.k : state.layers.k, h: state.layers.h,
      fv: 2, form: state.form, size: state.size, edges: state.edges, ecol: state.ecol, flow: state.flow, surf: state.surf, fade: state.fade, panels: state.panels })); } catch {} };

    // ── slicers: which discoveries the map shows, by where they came from, what they are and how they stand ──────
    // Each facet keeps a set of chosen values (none chosen means all). Counts are crossfiltered: a facet counts what
    // passes every other filter, so its numbers say what choosing a value would leave. The choice lives in the address
    // bar, so a filtered view can be shared or reloaded; a fresh visit starts with everything.
    const SRC = [["arXiv", "arXiv", "Preprints from arXiv's listings and search"], ["OpenAlex", "OpenAlex", "Scholarly works found through OpenAlex search"],
      ["Semantic Scholar", "Semantic Scholar", "Recommended from the citation graph of work already here"], ["GitHub", "GitHub", "Open-source projects, read from their READMEs"],
      ["Hugging Face", "Hugging Face", "Open models and datasets, read from their cards"], ["Hacker News", "Hacker News", "Discussions on Hacker News"],
      ["Wikipedia", "Wikipedia", "Reference articles from Wikipedia"], ["web", "Web & feeds", "Articles from watched feeds and other sites"]];
    const KIND = [["paper", "Papers"], ["software", "Software"], ["model", "Models"], ["dataset", "Datasets"], ["article", "Articles"], ["discussion", "Discussions"], ["reference", "Reference"], ["other", "Other"]];
    const STAND = [["est", "Established", "Strong design, clear results and published in a peer-reviewed venue"], ["sup", "Supported", "Sound evidence with limits of scope, comparison or replication"],
      ["pre", "Preliminary", "Early results, small samples, or judged from an abstract alone"], ["hyp", "Hypothesis", "A theoretical proposal or model, not yet tested against observation"],
      ["op", "Opinion", "An argument, demonstration or single observation, without systematic evidence"], ["sw", "Software", "A working tool or model; claims about how well it works are not tested here"],
      ["ds", "Dataset", "A collection of data; its quality is not tested here"], ["ret", "Retracted", "Withdrawn by its authors or publisher"]];
    const PUB = [["p", "Published", "In a journal or proceedings, by its OpenAlex record"], ["r", "Preprint", "Public but not yet in a journal or proceedings"],
      ["n", "No scholarly record", "OpenAlex has no record: software, models, datasets, articles and the newest preprints"], ["x", "Retracted", "Withdrawn, by OpenAlex or a Crossref notice"]];
    const VIA = [["q", "Chasing a question", "Found while searching for evidence on one of Wren's open questions"], ["s", "Topic search", "Found by searching a domain's standing queries"],
      ["p", "Following a person", "New work by a researcher or maker whose earlier work here proved valuable"], ["r", "Citation recommendations", "Suggested by Semantic Scholar from papers already here"],
      ["f", "A watched feed", "Arrived on a feed the engine watches"]];
    const KNOWN = new Set(SRC.map(o => o[0])), KINDS = new Set(KIND.map(o => o[0]));
    const FACET = {
      src: { name: "Source", opts: SRC, of: n => KNOWN.has(n.src) ? n.src : "web", q: "source" },
      kd: { name: "Kind", opts: KIND, of: n => KINDS.has(n.kd) ? n.kd : "other", q: "kind" },
      ec: { name: "Standing", opts: STAND, of: n => n.ec || "", q: "standing" },
      ps: { name: "Publication", opts: PUB, of: n => n.ps || "n", q: "pub" },
      fv: { name: "Found by", opts: VIA, of: n => n.fv || "s", q: "via" },
      dom: { name: "Domain", opts: D.topics.map(t => [t.id, t.name]), of: n => n.tp, q: "domain" },
    };
    const FK = Object.keys(FACET);
    const QS = new URLSearchParams(location.search);
    const SL = Object.fromEntries(FK.map(k => [k, new Set((QS.get(FACET[k].q) || "").split(",").filter(v => FACET[k].opts.some(o => o[0] === v)))]));
    SL.fol = QS.get("following") === "1"; SL.conn = QS.get("linked") === "1";
    for (const r of (QS.get("hide-links") || "").split(",")) state.rel.delete(r);
    state.fade = !!saved.fade;
    // People you follow live in this browser only; their discoveries are read from the people index when there are any.
    const FOLK = (() => { try { return Object.keys(JSON.parse(localStorage.getItem("ce.follow") || "{}").people || {}); } catch { return []; } })();
    let FOL = new Set();
    const sliced = () => FK.some(k => SL[k].size) || SL.fol || SL.conn;
    const slicedAtStart = sliced();
    const base = n => n.rank < state.upto && !state.hidden.has(n.tp);
    const passBut = (n, except) => FK.every(k => k === except || !SL[k].size || SL[k].has(FACET[k].of(n))) && (except === "fol" || !SL.fol || FOL.has(n.id));
    // Discoveries in a set that have a shown link to another in the same set.
    const linkedWithin = ids => {
      const out = new Set();
      for (const l of D.links) {
        if (!(l.r in D.relations) || !state.rel.has(l.r)) continue;
        const a = typeof l.source === "object" ? l.source.id : l.source, b = typeof l.target === "object" ? l.target.id : l.target;
        if (ids.has(a) && ids.has(b)) { out.add(a); out.add(b); }
      }
      return out;
    };
    const poolFor = except => { const p = new Set(items.filter(n => base(n) && passBut(n, except)).map(n => n.id)); return SL.conn && except !== "conn" ? linkedWithin(p) : p; };
    let PASS = null;   // the ids that pass, bridges and questions touching them included; null when nothing is sliced
    function recompute() {
      if (!sliced()) { PASS = null; return; }
      const keep = poolFor();
      PASS = new Set(keep);
      for (const n of D.nodes) if ((n.k === "c" || n.k === "q") && (adj.get(n.id) || []).some(a => keep.has(a.id))) PASS.add(n.id);
    }
    const passes = n => !PASS || PASS.has(n.id) || n.k === "t" || n.k === "p";
    recompute();

    // ── the feed: every discovery as a card, newest first and by day ─────────────────────────────────────────────
    // It shows what the map shows: the slicers, the timeline and hidden domains all apply. Scrolling it, or pointing at
    // a card, draws a line from the card to its dot on the map without moving the camera; choosing a card opens it on
    // the map as a click on its dot would; choosing a dot (or stepping with the arrows) brings its card into view.
    // Without the 3D map the cards still list and open the discovery's page.
    function feed() {
      const pane = $('#todayInner [data-pane="latest"]'), svg = $("#peekLine");
      if (!pane) return { render() {}, sel() {}, draw() {}, live() {}, canRead: () => false, read() {}, holds: () => false, peeked: () => null };
      const seenAt = (() => { try { return localStorage.getItem("ce:mapSeen"); } catch { return null; } })();
      const lab = (opts, v) => opts.find(o => o[0] === v)?.[1] || "";
      const topicName = n => D.topics.find(t => t.id === n.tp)?.name || n.tp || "";
      const iso = t => new Date(t).toISOString().slice(0, 10);
      const day0 = iso(Date.now()), day1 = iso(Date.now() - 864e5);
      const yr = day0.slice(0, 4);
      const longDay = d => { try { return new Date(d + "T12:00:00Z").toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", ...(d.slice(0, 4) !== yr ? { year: "numeric" } : {}), timeZone: "UTC" }); } catch { return nice(d); } };
      const dayName = d => (d === day0 ? "Today · " : d === day1 ? "Yesterday · " : "") + longDay(d);
      const STEP = 40;
      let list = [], shown = STEP, key = "", lastDay = "", perDay = new Map(), selId = null, mapOn = false, timer = 0;
      let peekN = null, peekEl = null, hideAt = 0, hovering = false, quietUntil = 0;
      const card = (n, i) => {
        const kd = KINDS.has(n.kd) && n.kd !== "paper" ? lab(KIND, n.kd) : "", st = n.ec ? lab(STAND, n.ec) : "", via = n.fv && n.fv !== "s" ? lab(VIA, n.fv) : "";
        const meta = [esc(n.src || "web"), kd && esc(kd), st && (n.ec === "ret" ? `<span class="st-ret">${esc(st)}</span>` : esc(st)), via && esc(via),
          n.deg ? `${n.deg} link${n.deg === 1 ? "" : "s"}` : ""].filter(Boolean);
        return `<article class="fc${n.id === selId ? " on" : ""}" data-fid="${esc(n.id)}" style="--c:var(--t${(n.g || 0) % 12})" aria-posinset="${i + 1}" aria-setsize="${list.length}">`
          + `<button class="fc-main" type="button" data-fid="${esc(n.id)}" aria-expanded="false"${n.id === selId ? ' aria-current="true"' : ""}>`
          + `<span class="fc-top"><i class="dot" aria-hidden="true"></i>${esc(topicName(n))}${seenAt && n.d > seenAt ? `<b class="fc-new">New</b>` : ""}</span>`
          + `<span class="fc-t">${esc(n.t)}</span>${n.s ? `<span class="fc-s">${esc(clip(n.s, 200))}</span>` : ""}`
          + `<span class="fc-meta">${meta.map(x => `<span>${x}</span>`).join("")}</span></button>`
          + `<a class="fc-go" href="${esc(n.u)}" title="Read the full page" aria-label="Read the page: ${esc(clip(n.t, 70))}">→</a></article>`;
      };
      const chunk = (from, to) => {
        let h = "";
        for (let i = from; i < to; i++) {
          const n = list[i];
          if (n.d !== lastDay) { lastDay = n.d; const c = perDay.get(n.d); h += `<h3 class="feed-day">${esc(dayName(n.d))}<span>${c} ${c === 1 ? "discovery" : "discoveries"}</span></h3>`; }
          h += card(n, i);
        }
        return h;
      };
      const moreBtn = () => shown < list.length ? `<button class="feed-more" type="button">Show ${Math.min(STEP, list.length - shown)} more of ${list.length - shown}</button>` : "";
      function render(force) {
        const pool = items.filter(n => base(n) && passes(n));
        const k = pool.map(n => n.id).join();
        if (k === key && !force) return;
        const changed = k !== key; key = k;
        list = pool.reverse(); perDay = new Map();
        for (const n of list) perDay.set(n.d, (perDay.get(n.d) || 0) + 1);
        if (changed) shown = STEP;
        const at = selId ? list.findIndex(n => n.id === selId) : -1;
        if (at >= shown) shown = at + 10;
        shown = Math.min(shown, list.length);
        const all = items.length, cut = state.upto < all ? items[state.upto - 1] : null, sl = sliced() || state.hidden.size;
        lastDay = "";
        pane.innerHTML = `<p class="feed-sum" role="status"><b>${list.length}</b> of ${all} discoveries${sl ? " · filtered" : ""}${cut ? ` · up to ${esc(nice(cut.d))}` : ""} · newest first</p>`
          + (list.length ? `<div class="feed-list">${chunk(0, shown)}</div>${moreBtn()}`
            : `<p class="feed-none">No discovery matches these filters${cut ? " by this date" : ""}. Clear a filter in the bar below, or move the timeline on.</p>`);
        if (changed) { pane.scrollTop = 0; unpeek(); }
        if (at >= 0) { if (openX) { const n = byId.get(selId), k0 = kbd; kbd = false; read(n, openX, true); kbd = k0; } reveal(selId, false); }
      }
      function more() {
        if (shown >= list.length) return;
        const to = Math.min(list.length, shown + STEP), h = chunk(shown, to); shown = to;
        pane.querySelector(".feed-more")?.remove();
        pane.querySelector(".feed-list").insertAdjacentHTML("beforeend", h);
        pane.insertAdjacentHTML("beforeend", moreBtn());
      }
      const queue = () => { clearTimeout(timer); timer = setTimeout(() => render(), 120); };
      const cardOf = id => pane.querySelector(`.fc[data-fid="${CSS.escape(id)}"]`);
      // Bring a card into view inside the feed, never scrolling the page around it.
      function reveal(id, smooth = true) {
        const c = cardOf(id); if (!c || pane.hidden || $("#today").classList.contains("closed")) return;
        const pr = pane.getBoundingClientRect(), r = c.getBoundingClientRect(), pad = 36;
        if (r.top >= pr.top + pad && r.bottom <= pr.bottom - 4) return;
        quietUntil = performance.now() + 900;
        pane.scrollTo({ top: pane.scrollTop + r.top - pr.top - pad, behavior: smooth && !reduce ? "smooth" : "auto" });
      }
      function sel(n) {
        const id = n && n.k === "i" ? n.id : null;
        if (id === selId) return;
        if (selId) {
          const c = cardOf(selId), inside = c?.contains(document.activeElement);
          c?.classList.remove("on", "open"); c?.querySelector(".fc-body")?.remove();
          const m = c?.querySelector(".fc-main"); m?.removeAttribute("aria-current"); m?.setAttribute("aria-expanded", "false");
          if (inside && !id) m?.focus({ preventScroll: true });
          openX = null;
          if (peekN?.id === selId) unpeek();
        }
        selId = id; if (!id) return;
        const at = list.findIndex(m => m.id === id); if (at < 0) return;
        while (shown <= at) more();
        const c = cardOf(id); if (!c) return;
        c.classList.add("on"); c.querySelector(".fc-main").setAttribute("aria-current", "true");
        reveal(id);
        if (!hovering) peek(id, true);
      }
      // Reading a discovery in place: its card opens under its headline with the full record, fetched once.
      const STAND_WHY = Object.fromEntries(STAND.map(o => [o[0], o[2]])), VIA_WHY = Object.fromEntries(VIA.map(o => [o[0], o[2]]));
      const DEPTH = { "full text": "the full text", abstract: "the abstract only", readme: "its README", card: "its model or dataset card" };
      const recs = new Map();
      const record = id => { if (!recs.has(id)) recs.set(id, fetch(`/api/v1/discoveries/${encodeURIComponent(id)}.json`).then(r => r.ok ? r.json() : null).then(j => j && j.data).catch(() => null)); return recs.get(id); };
      const li = xs => xs.map(x => `<li>${esc(x)}</li>`).join("");
      function reading(n, r) {
        const f = (r && r.findings) || [], lim = (r && r.limitations) || [], ev = (r && r.evidence) || {};
        let h = r && r.research_question ? `<p class="fc-rq"><span class="fc-k">The question</span> ${esc(r.research_question)}</p>` : "";
        h += `<p class="fc-lede">${esc((r && r.summary) || n.s)}</p>`;
        const why = (r && r.why_it_matters) || n.w;
        if (why) h += `<h4 class="fc-k">Why it matters</h4><p class="fc-p">${esc(why)}</p>`;
        if (f.length) h += `<h4 class="fc-k">What it found</h4><ul class="fc-list">${li(f.slice(0, 3))}</ul>${f.length > 3 ? `<p class="fc-more">${f.length - 3} more in the dossier</p>` : ""}`;
        if (lim.length) h += `<h4 class="fc-k">Limits</h4><ul class="fc-list">${li(lim.slice(0, 2))}</ul>`;
        const facts = [
          n.ec && [`Standing · ${lab(STAND, n.ec)}`, STAND_WHY[n.ec]],
          ev.strength && [`Evidence · ${ev.strength}${ev.type ? ` ${ev.type}` : ""}`, ev.rationale ? clip(ev.rationale, 220) : ""],
          r && r.read_depth && ["Read from", DEPTH[r.read_depth] || r.read_depth],
          [`Found by · ${lab(VIA, n.fv || "s")}`, VIA_WHY[n.fv || "s"]],
          [n.src || "web", r && r.published && r.published !== n.d ? `Published ${nice(r.published)}; read here ${nice(n.d)}` : `Read here ${nice(n.d)}`],
        ].filter(Boolean);
        return h + `<dl class="fc-facts">${facts.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v || "")}</dd></div>`).join("")}</dl>`;
      }
      let openX = null, openedAt = 0;
      function read(n, x, again) {
        openX = x;
        sel(n);
        const c = cardOf(n.id); if (!c) return;
        c.querySelector(".fc-body")?.remove();
        c.classList.add("open"); c.querySelector(".fc-main").setAttribute("aria-expanded", "true");
        const body = document.createElement("div");
        body.className = "fc-body"; body.setAttribute("role", "region"); body.setAttribute("aria-label", `About: ${clip(n.t, 80)}`);
        body.innerHTML = `<div class="fc-read" aria-busy="true">${reading(n, null)}</div>`
          + `<div class="fc-acts"><a class="btn" href="${esc(n.u)}">Read the full dossier →</a><button class="linkish" type="button" data-fc-show>Show on the map</button><button class="linkish" type="button" data-fc-close>Close</button></div>`
          + (x.more ? `<div class="fc-more-box">${x.more}</div>` : "") + x.stream;
        c.appendChild(body);
        reveal(n.id);
        openedAt = performance.now();
        // From the keyboard, focus goes to its headline once the key that opened it is done (else Enter would land there and shut it).
        if (kbd && !again) { if (!pane.contains(document.activeElement)) from = document.activeElement; setTimeout(() => { const t = cardOf(n.id)?.querySelector(".fc-main"); if (t && selId === n.id) t.focus({ preventScroll: true }); }, 0); }
        record(n.id).then(r => { if (!r || !body.isConnected) { body.querySelector(".fc-read")?.removeAttribute("aria-busy"); return; } const rd = body.querySelector(".fc-read"); rd.innerHTML = reading(n, r); rd.removeAttribute("aria-busy"); });
      }
      const canRead = n => !!n && n.k === "i" && mapOn && !pane.hidden && !$("#today").classList.contains("closed") && getComputedStyle($("#today")).display !== "none" && list.some(m => m.id === n.id);
      const holds = el => !!el && pane.contains(el) && !!el.closest(".fc.open");
      // The line from a card to its dot.
      function peek(id, hold) {
        const n = byId.get(id), c = cardOf(id); if (!n || !c) return;
        if (peekEl !== c) { peekEl?.classList.remove("peek"); c.classList.add("peek"); }
        peekN = n; peekEl = c; hideAt = hold ? Infinity : performance.now() + 2600;
      }
      function unpeek() { peekEl?.classList.remove("peek"); peekN = peekEl = null; svg?.classList.add("off"); }
      // The card nearest the top of the feed's window is the one in view.
      function topCard() {
        const pr = pane.getBoundingClientRect(), line = pr.top + Math.min(90, pr.height * 0.3);
        for (const c of pane.querySelectorAll(".fc")) { const r = c.getBoundingClientRect(); if (r.bottom > line) return r.top < pr.bottom ? c : null; }
        return null;
      }
      let ticking = false;
      pane.addEventListener("scroll", () => {
        if (pane.scrollTop + pane.clientHeight > pane.scrollHeight - 320) more();
        if (ticking || performance.now() < quietUntil || hovering) return; ticking = true;
        requestAnimationFrame(() => { ticking = false; const c = topCard(); if (c) peek(c.dataset.fid); });
      }, { passive: true });
      pane.addEventListener("pointerover", e => { if (e.pointerType === "touch") return; const c = e.target.closest(".fc"); if (c) { hovering = true; peek(c.dataset.fid, true); } });
      const backToSel = () => { if (selId && cardOf(selId)) peek(selId, true); else if (peekN) hideAt = performance.now() + 1200; };
      pane.addEventListener("pointerleave", () => { hovering = false; backToSel(); });
      pane.addEventListener("focusin", e => { const c = e.target.closest(".fc"); if (c) peek(c.dataset.fid, true); });
      pane.addEventListener("focusout", e => { if (!pane.contains(e.relatedTarget) && !hovering) backToSel(); });
      pane.addEventListener("click", e => {
        if (e.target.closest(".feed-more")) { e.preventDefault(); const k = shown; more(); pane.querySelectorAll(".fc")[k]?.querySelector(".fc-main")?.focus(); return; }
        if (e.target.closest("[data-fc-close]")) { e.preventDefault(); clearFocus(); return; }
        if (e.target.closest("[data-fc-show]")) { e.preventDefault(); const n = byId.get(e.target.closest(".fc")?.dataset.fid); if (n) focus(n); return; }
        const b = e.target.closest(".fc-main"); if (!b) return;
        const n = byId.get(b.dataset.fid); if (!n) return;
        if (!mapOn) { location.href = n.u; return; }
        if (b.getAttribute("aria-expanded") === "true") { if (performance.now() - openedAt > 350) clearFocus(); return; }
        if (!(state.seq && state.seq.ids.includes(n.id))) state.seq = streamSeq();
        focus(n);
      });
      function draw() {
        if (!svg) return;
        if (!peekN || !mapOn || pane.hidden || $("#today").classList.contains("closed") || performance.now() > hideAt) { if (peekN && performance.now() > hideAt) unpeek(); else svg.classList.add("off"); return; }
        const pr = pane.getBoundingClientRect(), r = peekEl.getBoundingClientRect();
        const p = peekN.x !== undefined && nodeVisible(peekN) ? screenOf(peekN) : null;
        // A dot under the feed itself (on a phone the feed covers most of the map) has no line: it would cross the text.
        const fr = $("#today").getBoundingClientRect(), under = p && p[0] > fr.left - 6 && p[0] < fr.right + 6 && p[1] > fr.top - 6 && p[1] < fr.bottom + 6;
        if (!p || under || r.bottom < pr.top || r.top > pr.bottom || p[0] < 0 || p[1] < 0 || p[0] > innerWidth || p[1] > innerHeight) { svg.classList.add("off"); return; }
        const right = r.left > p[0], sx = right ? r.left - 2 : r.right + 2, sy = Math.max(pr.top + 8, Math.min(pr.bottom - 8, r.top + Math.min(r.height / 2, 28)));
        const mx = (sx + p[0]) / 2, [path, ring, pulse] = svg.children;
        path.setAttribute("d", `M${sx.toFixed(1)} ${sy.toFixed(1)}C${mx.toFixed(1)} ${sy.toFixed(1)} ${mx.toFixed(1)} ${p[1].toFixed(1)} ${p[0].toFixed(1)} ${p[1].toFixed(1)}`);
        for (const c of [ring, pulse]) { c.setAttribute("cx", p[0].toFixed(1)); c.setAttribute("cy", p[1].toFixed(1)); }
        svg.classList.toggle("far", behindGlobe(peekN));
        svg.classList.remove("off");
      }
      render(true);
      return { render: queue, now: () => render(), sel, draw, read, canRead, holds, live: () => { mapOn = true; }, peek: id => peek(id), peeked: () => peekN?.id || null };
    }

    // The row of slicers, each opening a menu of its values with counts; a bar of what is active; the address bar.
    let afterSlice = () => {}, openPop = null, lastFocus = null;
    const optLabel = (k, v) => FACET[k].opts.find(o => o[0] === v)?.[1] || v;
    const present = Object.fromEntries(FK.map(k => [k, new Set(items.map(FACET[k].of))]));
    const relOff = () => Object.keys(D.relations).filter(r => !state.rel.has(r));
    const inView = () => items.filter(base).length;
    const nPass = () => PASS ? items.filter(n => PASS.has(n.id)).length : inView();
    const POPS = {
      src: { name: "Source", keys: ["src"], note: "Where Wren found each discovery." },
      kd: { name: "Kind", keys: ["kd"], note: "What each discovery is." },
      st: { name: "Standing", keys: ["ec", "ps"], note: "How far its evidence goes, and its publication record (from OpenAlex)." },
      fv: { name: "Found by", keys: ["fv"], note: "What led Wren to read it." },
      dom: { name: "Domain", keys: ["dom"], note: "The domain each discovery was found in." },
      links: { name: "Links", keys: [] },
      layers: { name: "Layers", keys: [] },
    };
    function setQS(focus) {
      lastFocus = focus || null;
      const q = new URLSearchParams();
      if (focus) q.set("focus", focus);
      for (const k of FK) if (SL[k].size) q.set(FACET[k].q, [...SL[k]].join(","));
      if (SL.fol) q.set("following", "1");
      if (SL.conn) q.set("linked", "1");
      if (relOff().length) q.set("hide-links", relOff().join(","));
      const t = q.toString();
      history.replaceState(null, "", t ? "?" + t : location.pathname);
    }
    function clearSlices(id) {
      const ks = id === "*" ? FK : POPS[id]?.keys || [];
      for (const k of ks) SL[k].clear();
      if (id === "*" || id === "links") { SL.conn = false; state.rel = new Set(Object.keys(D.relations)); }
      if (id === "*") SL.fol = false;
    }
    const countBy = k => { const m = new Map(); for (const id of poolFor(k)) { const v = FACET[k].of(byId.get(id)); m.set(v, (m.get(v) || 0) + 1); } return m; };
    const shownLine = () => { const n = nPass(), t = inView(); return n === t ? `All ${t.toLocaleString()} discoveries in view` : `${n.toLocaleString()} of ${t.toLocaleString()} discoveries in view`; };
    function rowHTML() {
      const btn = (id, val) => `<button type="button" class="sl${val ? " on" : ""}" data-pop="${id}" aria-expanded="${openPop === id}" aria-controls="slicePop">${POPS[id].name}${val ? `<b>${esc(clip(val, 22))}</b>` : ""}<span class="caret" aria-hidden="true">▾</span></button>`;
      const sum = ks => { const vs = ks.flatMap(k => [...SL[k]].map(v => optLabel(k, v))); return vs.length ? vs[0] + (vs.length > 1 ? ` +${vs.length - 1}` : "") : ""; };
      let h = ["src", "kd", "st", "fv", "dom"].filter(id => POPS[id].keys.some(k => present[k].size > 1 || SL[k].size)).map(id => btn(id, sum(POPS[id].keys))).join("");
      if (FOLK.length) h += `<button type="button" class="sl tog${SL.fol ? " on" : ""}" data-fol aria-pressed="${SL.fol}" title="Only discoveries by the researchers and makers you follow">★ Following${FOL.size ? `<b>${[...poolFor("fol")].filter(id => FOL.has(id)).length}</b>` : ""}</button>`;
      return h + btn("links", SL.conn ? "linked only" : relOff().length ? `${relOff().length} hidden` : "") + btn("layers", "");
    }
    function facetHTML(k, head) {
      const n = countBy(k), f = FACET[k];
      const opts = f.opts.filter(o => present[k].has(o[0]) || SL[k].has(o[0]));
      const max = Math.max(1, ...opts.map(o => n.get(o[0]) || 0));
      return `<section class="sp-sec">${head ? `<p class="sp-t">${esc(f.name)}</p>` : ""}<div class="flist" role="group" aria-label="${esc(f.name)}">${opts.map(([v, l, t]) => {
        const c = n.get(v) || 0, g = k === "dom" ? D.topics.findIndex(x => x.id === v) : -1;
        const tip = k === "dom" && state.hidden.has(v) ? "Hidden in Settings: show it there to see it on the map" : t;
        return `<button type="button" class="fl${c ? "" : " zero"}" data-sf="${k}" data-v="${esc(v)}" data-key="${k}:${esc(v)}" aria-pressed="${SL[k].has(v)}"${tip ? ` title="${esc(tip)}"` : ""}>`
          + (g >= 0 ? `<span class="fl-dot" style="--c:${topicColor(g)}"></span>` : "")
          + `<span class="fl-l">${esc(l)}</span><span class="fl-n">${c.toLocaleString()}</span><i style="width:${c ? Math.max(2, Math.round(100 * c / max)) : 0}%"></i></button>`;
      }).join("")}</div></section>`;
    }
    function linksHTML() {
      const pool = poolFor("conn"), cnt = {};
      for (const l of D.links) {
        if (!(l.r in D.relations)) continue;
        if (pool.has(nid(l.source)) && pool.has(nid(l.target))) cnt[l.r] = (cnt[l.r] || 0) + 1;
      }
      const max = Math.max(1, ...Object.values(cnt));
      return `<section class="sp-sec"><p class="sp-t">Kinds of link</p><p class="sp-note">A link is drawn only when two model families agree on it, or a person reviewed it.</p><div class="flist" role="group" aria-label="Kinds of link">`
        + Object.entries(D.relations).map(([r, x]) => { const c = cnt[r] || 0; return `<button type="button" class="fl${c ? "" : " zero"}" data-rel="${r}" data-key="rel:${r}" aria-pressed="${state.rel.has(r)}" title="${esc(x.meaning)}">`
          + `<span class="rk ${x.dash || ""}" style="--r:var(--r-${x.fam})"></span><span class="fl-l">${esc(x.label)}</span><span class="fl-n">${c}</span><i style="width:${c ? Math.max(2, Math.round(100 * c / max)) : 0}%"></i></button>`; }).join("")
        + `</div></section><section class="sp-sec"><p class="sp-t">Discoveries</p><div class="flist" role="group" aria-label="Discoveries and threads">`
        + `<button type="button" class="fl" data-conn data-key="conn" aria-pressed="${SL.conn}" title="Leave out discoveries with no shown link to another one in view"><span class="fl-l">Only those with these links</span><span class="fl-n">${linkedWithin(pool).size}</span></button>`
        + `<button type="button" class="fl" data-kin data-key="kin" aria-pressed="${!!state.layers.k}" title="Faint threads between discoveries close in meaning, where no link is written"><span class="rk dot" style="--r:var(--ink-3)"></span><span class="fl-l">Kinship threads</span></button></div></section>`;
    }
    function layersHTML() {
      const L = [["c", "◇", "Bridge concepts", "Concepts that join discoveries"], ["q", "⬡", "Questions", "Wren's questions, joined to their evidence"],
        ...((D.hubs || []).length ? [["h", "▲", "Emerging hubs", "On the time spiral: ideas, circles and people that keep gathering discoveries"]] : []),
        ...(themes.length ? [["t", "◯", "Themes", "Groups of discoveries that read alike, on the constellation"]] : [])];
      return `<div class="flist" role="group" aria-label="Layers">${L.map(([k, g, l, t]) => `<button type="button" class="fl" data-layer="${k}" data-key="layer:${k}" aria-pressed="${!!state.layers[k]}" title="${esc(t)}"><span class="fl-g${k === "q" ? " q" : ""}" aria-hidden="true">${g}</span><span class="fl-l">${l}</span></button>`).join("")}</div>`;
    }
    function popHTML(id) {
      const S = POPS[id], facet = S.keys.length > 0;
      let h = `<div class="sp-h"><b>${S.name}</b>${S.note ? `<span>${S.note} Tick values to keep only those; with none ticked, all are shown.</span>` : ""}</div>`;
      h += facet ? S.keys.map(k => facetHTML(k, S.keys.length > 1)).join("") : id === "links" ? linksHTML() : layersHTML();
      const any = S.keys.some(k => SL[k].size) || (id === "links" && (SL.conn || relOff().length));
      return h + `<div class="sp-foot"><span>${shownLine()}</span>${any ? `<button type="button" class="linkish" data-sclear="${id}" data-key="clear">Reset</button>` : ""}</div>`;
    }
    function barHTML() {
      const chip = (k, v, label) => `<button type="button" class="fchip on" data-unset="${k}"${v != null ? ` data-v="${esc(v)}"` : ""} aria-label="Remove filter: ${esc(label)}">${esc(label)} <span aria-hidden="true">×</span></button>`;
      const cs = [];
      for (const k of FK) for (const v of SL[k]) cs.push(chip(k, v, optLabel(k, v)));
      if (SL.fol) cs.push(chip("fol", null, "People you follow"));
      if (SL.conn) cs.push(chip("conn", null, "Linked only"));
      for (const r of relOff()) cs.push(chip("rel", r, `No “${relLabel(r)}” links`));
      const n = nPass();
      return `<span class="sb-n"><b>${n.toLocaleString()}</b> of ${inView().toLocaleString()} discoveries</span>${cs.join("")}`
        + (n ? "" : `<span class="sb-none">Nothing matches: remove a filter.</span>`)
        + `<span class="sb-end"><button type="button" class="sb-fade" data-fade aria-pressed="${!!state.fade}" title="Draw what the filters leave out faintly, for context">Show the rest faintly</button>`
        + `<button type="button" class="linkish" data-sclear="*">Clear all</button></span>`;
    }
    // Where focus was, so a re-render can put it back (or on the nearest control, when its button went away).
    function focusMark() {
      const a = document.activeElement;
      if (!a?.closest) return null;
      if (a.closest("#filters")) return { row: a.dataset.pop || ("fol" in a.dataset ? "fol" : null) };
      if (a.closest("#sliceBar")) return { bar: [...$("#sliceBar").querySelectorAll("button")].indexOf(a) };
      return null;
    }
    function focusBack(m) {
      if (!m) return;
      if (m.row) return (m.row === "fol" ? $("#filters [data-fol]") : $(`#filters [data-pop="${m.row}"]`))?.focus();
      const bs = [...$("#sliceBar").querySelectorAll("button")];
      (bs.length && !$("#sliceBar").hidden ? bs[Math.min(m.bar, bs.length - 1)] : $("#filters button"))?.focus();
    }
    function renderSlicers() {
      const row = $("#filters"), bar = $("#sliceBar"); if (!row || !bar) return;
      const m = focusMark();
      row.innerHTML = rowHTML();
      const on = sliced() || relOff().length > 0;
      bar.hidden = !on; bar.innerHTML = on ? barHTML() : "";
      bar.closest(".dock")?.classList.toggle("sliced", on);
      syncPop();
      focusBack(m);
    }
    function syncPop() {
      if (!openPop) return;
      const pop = $("#slicePop"), ak = document.activeElement?.closest?.("#slicePop [data-key]")?.dataset.key, top = pop.scrollTop;
      pop.innerHTML = popHTML(openPop); pop.scrollTop = top;
      if (ak) (pop.querySelector(`[data-key="${CSS.escape(ak)}"]`) || pop.querySelector("button"))?.focus({ preventScroll: true });
      placePop();
    }
    function placePop() {
      const pop = $("#slicePop"), btn = $(`#filters [data-pop="${openPop}"]`), dock = $(".dock"); if (!btn || !dock) return;
      const r = btn.getBoundingClientRect(), d = dock.getBoundingClientRect();
      pop.style.maxHeight = Math.max(180, d.top - 76) + "px";
      pop.style.bottom = Math.round(innerHeight - d.top + 8) + "px";
      pop.style.left = Math.round(Math.max(8, Math.min(r.left, innerWidth - pop.offsetWidth - 8))) + "px";
    }
    function showPop(id) {
      openPop = id;
      const pop = $("#slicePop");
      pop.setAttribute("aria-label", POPS[id].name); pop.hidden = false;
      renderSlicers();
      pop.querySelector("button")?.focus({ preventScroll: true });
    }
    function closePop(back) {
      const id = openPop; if (!id) return;
      openPop = null;
      const pop = $("#slicePop"); pop.hidden = true; pop.innerHTML = "";
      document.querySelectorAll("#filters [data-pop]").forEach(b => b.setAttribute("aria-expanded", "false"));
      if (back) $(`#filters [data-pop="${id}"]`)?.focus();
    }
    // Tab out of the menu's ends goes back to the row it opened from, so the menu reads as part of it.
    $("#slicePop")?.addEventListener("keydown", e => {
      if (e.key !== "Tab" || !openPop) return;
      const bs = [...$("#slicePop").querySelectorAll("button")], btn = $(`#filters [data-pop="${openPop}"]`);
      if (!e.shiftKey && document.activeElement === bs.at(-1)) { e.preventDefault(); const nx = btn?.nextElementSibling; closePop(); (nx ? nx : $("#sliceBar button") || $("#play"))?.focus(); }
      else if (e.shiftKey && document.activeElement === bs[0]) { e.preventDefault(); closePop(true); }
    });
    // Panels beside the dock sit above it, however tall the filters make it.
    if (window.ResizeObserver && $(".dock")) new ResizeObserver(() => $("#hud")?.style.setProperty("--dockH", $(".dock").offsetHeight + "px")).observe($(".dock"));

    // Colour encodings. Ramps use the sequential scale from its third step up, so the faintest marks still read
    // against the map; "most" is always the most prominent step in either theme.
    const STRN = ["anecdotal", "preliminary", "moderate", "strong"];
    const themeColor = i => T.topics[i % 8];
    const t0 = Date.parse(items[0]?.d || 0), t1 = Date.parse(items.at(-1)?.d || 0), span = Math.max(1, t1 - t0);
    const vmax = Math.max(1e-6, ...items.map(n => n.v || 0));
    const nmax = Math.max(1e-6, ...items.map(n => n.nov || 0));
    const ramp = x => T.seq[2 + Math.round(Math.max(0, Math.min(1, x)) * 5)];
    const nodeColor = n => {
      if (n.k !== "i") return topicColor(n.g);
      switch (state.color) {
        case "theme": return n.cl >= 0 ? themeColor(n.cl) : T.ink3;
        case "age": return ramp((Date.parse(n.d) - t0) / span);
        case "value": return ramp((n.v || 0) / vmax);
        case "nov": return n.nov == null ? T.ink3 : ramp(n.nov / nmax);
        case "ev": { const k = STRN.indexOf(n.ev); return k < 0 ? T.ink3 : T.ord[k]; }
        default: return topicColor(n.g);
      }
    };
    // Node size: what makes a discovery stand out.
    const nodeR = n => (state.size === "value" ? 2.2 + 6 * (n.v || 0) / vmax : state.size === "nov" ? 2.2 + 6 * (n.nov || 0) / nmax
      : state.size === "same" ? 3.2 : 2.2 + Math.sqrt(n.deg) * 1.4) * (+P().nodeScale || 1);
    const lensCtx = { themes, themeColor: i => themeColor(i), t0: items[0]?.d, t1: items.at(-1)?.d, STRN };

    renderToday(D);
    const FEED = feed();
    foldable($("#mapLegend"), $("#legendToggle"), "key");
    renderLegend(D, state.color, lensCtx);
    if (!items.length) return message("The mind is still forming. The engine publishes its first discoveries within a few hours.");
    if (!webgl()) return message("The immersive 3D view is unavailable on this device. The 2D Atlas and library still work.");
    if (!(await libReady())) return message("The immersive 3D map could not load. Use the 2D Atlas to explore discoveries.");
    lensCtx.live = true; lensCtx.layers = state.layers;

    const { THREE, ForceGraph3D, SpriteText, UnrealBloomPass } = window.MindLib;
    const el = $("#mind");

    // ── node objects ─────────────────────────────────────────
    const sphereGeo = new THREE.SphereGeometry(1, 24, 16), octGeo = new THREE.OctahedronGeometry(1), icoGeo = new THREE.IcosahedronGeometry(1, 0);
    const glowTex = (() => {
      const c = document.createElement("canvas"); c.width = c.height = 128;
      const g = c.getContext("2d"), grd = g.createRadialGradient(64, 64, 0, 64, 64, 64);
      grd.addColorStop(0, "rgba(255,255,255,1)"); grd.addColorStop(0.25, "rgba(255,255,255,.35)"); grd.addColorStop(1, "rgba(255,255,255,0)");
      g.fillStyle = grd; g.fillRect(0, 0, 128, 128);
      return new THREE.CanvasTexture(c);
    })();
    const latest = items.at(-1).d, freshDays = 1;
    const fresh = n => (Date.parse(latest) - Date.parse(n.d)) / 864e5 < freshDays;
    const hubs = new Set(items.slice().sort((a, b) => b.deg - a.deg).slice(0, Math.min(10, Math.ceil(items.length / 6))).map(n => n.id));

    const makeLabel = (n, text, color, h, off) => {
      const s = new SpriteText(text, h, color);
      s.fontFace = "Inter, 'SF Pro Text', system-ui, sans-serif"; s.fontWeight = "500";
      s.material.depthWrite = false; s.material.opacity = 0.85; s.position.y = off;
      s.__role = n.k === "i" ? "ink" : n.k === "c" ? "concept" : "gold";
      n.__grp.add(s); n.__label = s; return s;
    };
    const glowSprite = (color, scale, opacity) => {
      const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: glowTex, color, transparent: true, opacity, depthWrite: false, blending: THREE.AdditiveBlending }));
      s.scale.setScalar(scale); s.visible = dark(); return s;
    };
    const labelColor = role => role === "ink" ? T.ink : role === "concept" ? T.accent : T.goldMark;
    const showLabel = n => {
      const mode = P().labels;
      if (!passes(n) && n !== state.sel) return false;
      if (n.k === "t" || n.k === "p") return mode !== "none" && (!state.sel || state.hl.has(n.id));
      if (state.sel) return state.hl.has(n.id) && mode !== "none";
      if (mode === "none") return false;
      if (mode === "all") return true;
      return n.k !== "i" || hubs.has(n.id) || fresh(n);
    };

    const pillarColor = n => (n.st === "contested" ? T.rel.tension : n.st === "weak" ? T.ink3 : T.accent);
    const wrap = (t, w, max) => {
      const out = [];
      let line = "";
      for (const word of String(t).split(/\s+/)) {
        if ((line + " " + word).trim().length > w) { out.push(line.trim()); line = word; } else line += " " + word;
      }
      if (line.trim()) out.push(line.trim());
      return out.length > max ? out.slice(0, max).join("\n") + "…" : out.join("\n");
    };
    function makeNode(n) {
      const grp = new THREE.Group(); n.__grp = grp;
      if (n.k === "i") {
        const r = nodeR(n), color = new THREE.Color(nodeColor(n));
        const core = new THREE.Mesh(sphereGeo, new THREE.MeshBasicMaterial({ color, transparent: true }));
        core.scale.setScalar(r);
        n.__glow = glowSprite(color, r * 4.2, 0.22); n.__core = core; n.__r = r; n.__fresh = fresh(n); n.__phase = Math.random() * 6;
        grp.add(n.__glow, core);
        if (showLabel(n)) makeLabel(n, clip(n.t, 42), T.ink, 3.2, r + 4);
      } else if (n.k === "c") {
        const bridge = n.span > 1, s = 1.3 + Math.sqrt(n.n) * 0.7 + (bridge ? 0.9 : 0);
        const core = new THREE.Mesh(octGeo, new THREE.MeshBasicMaterial({ color: bridge ? T.accent : T.ink3, wireframe: true, transparent: true, opacity: 0.8 }));
        core.scale.setScalar(s); n.__core = core; n.__bridge = bridge; grp.add(core);
        if (bridge) makeLabel(n, n.t, T.accent, 3, s + 3.5);
      } else if (n.k === "t") {
        const core = new THREE.Mesh(sphereGeo, new THREE.MeshBasicMaterial({ color: T.accent, transparent: true }));
        core.scale.setScalar(9); n.__core = core; n.__glow = glowSprite(T.accent, 60, 0.3); n.__r = 9;
        const ring = new THREE.Mesh(new THREE.TorusGeometry(14, 0.5, 6, 64), new THREE.MeshBasicMaterial({ color: T.accent, transparent: true, opacity: 0.6 }));
        ring.rotation.x = Math.PI / 2; n.__ring = ring;
        grp.add(n.__glow, core, ring);
        makeLabel(n, n.t, T.ink, 9, 26).__role = "ink";
      } else if (n.k === "p") {
        const core = new THREE.Mesh(octGeo, new THREE.MeshBasicMaterial({ color: pillarColor(n), transparent: true }));
        core.scale.setScalar(5.5); n.__core = core; n.__glow = glowSprite(pillarColor(n), 32, 0.25); n.__r = 5.5;
        grp.add(n.__glow, core);
        makeLabel(n, wrap(n.t, 30, 4), T.ink, 5.2, 22).__role = "ink";
      } else {
        const s = 3 + Math.min(n.ev, 8) * 0.35;
        const core = new THREE.Mesh(icoGeo, new THREE.MeshBasicMaterial({ color: T.goldMark, wireframe: n.st === "open", transparent: true, opacity: 0.95 }));
        core.scale.setScalar(s); n.__core = core; n.__glow = glowSprite(T.goldMark, s * 4, 0.2);
        grp.add(n.__glow, core);
        makeLabel(n, clip(n.t, 48), T.goldMark, 3.2, s + 4);
      }
      if (state.sel || PASS) { dimNode(n); if (n.__label) n.__label.visible = showLabel(n); }
      return grp;
    }

    // ── visibility, colour, motion ───────────────────────────
    const nid = x => (typeof x === "object" ? x.id : x);
    const ARG = state => state.form === "argument";
    const nodeVisible = n => {
      if (n.k === "t" || n.k === "p") return ARG(state);
      if (ARG(state) && (n.k === "c" || n.k === "q")) return false;
      return n.rank < state.upto && (n.k !== "c" || state.layers.c) && (n.k !== "q" || state.layers.q) && !(n.k === "i" && state.hidden.has(n.tp))
        && (state.fade || passes(n) || n === state.sel);
    };
    // Drawn and passing the slicers: what lists, counts, territories and stepping use. With "keep the rest faint"
    // the others are still drawn, faintly, for context.
    const live = n => nodeVisible(n) && (passes(n) || n === state.sel);
    const linkVisible = l => {
      const s = byId.get(nid(l.source)), t = byId.get(nid(l.target));
      if (!s || !t || !nodeVisible(s) || !nodeVisible(t)) return false;
      if (PASS && !(live(s) && live(t))) return false;
      if (l.r === "arg" || l.r === "pillar") return ARG(state);
      if (ARG(state) && (!(l.r in D.relations) || !argIds.has(nid(l.source)) || !argIds.has(nid(l.target)))) return false;   // only its own links, and written relations among its evidence
      if (l.r === "kin") return state.layers.k;
      return !(l.r in D.relations) || state.rel.has(l.r);
    };

    let G;
    try {
      G = ForceGraph3D({ controlType: "orbit" })(el);
    } catch (err) {
      console.warn("3D map renderer could not initialize:", err);
      return message("The immersive map could not initialize. Continue in the 2D Atlas.");
    }
    el.querySelector("canvas")?.addEventListener("webglcontextlost", event => {
      event.preventDefault();
      message("The graphics context was lost. Explore the same discoveries in the 2D Atlas.");
    }, { once: true });
    G
      .backgroundColor(T.mapbg)
      .showNavInfo(false)
      .width(innerWidth).height(innerHeight)
      .graphData({ nodes: D.nodes, links: D.links })
      .nodeThreeObject(makeNode)
      .nodeLabel(n => behindGlobe(n) ? "" : `<div class="tt"><span class="mono">${n.k === "i" ? esc(D.topics[n.g]?.name || "discovery") + (themes[n.cl] ? " · " + esc(clip(themes[n.cl].label, 40)) : "") : n.k === "c" ? "bridge concept" : n.k === "t" ? "working thesis" : n.k === "p" ? "pillar · " + esc(n.st) : "question"}</span><b>${esc(clip(n.t, 90))}</b></div>`)
      .nodeVisibility(nodeVisible)
      .linkVisibility(() => false)   // links are drawn by the map itself (see "links" below), in every form
      .onNodeHover(n => (el.style.cursor = n ? "pointer" : "grab"))
      .onNodeClick((n, e) => e?.pointerType !== "touch" && !behindGlobe(n) && focus(n))
      .onBackgroundClick(e => e?.pointerType !== "touch" && clearFocus())
      .warmupTicks(60)
      .cooldownTicks(260);

    // Forces: discoveries gather in topic territories; concepts and questions float between them.
    G.d3Force("charge").strength(n => (n.k === "i" ? -160 : n.k === "t" || n.k === "p" ? 0 : -45));
    G.d3Force("link").distance(l => (l.r === "concept" ? 34 : l.r === "evidence" ? 50 : l.r === "kin" ? 70 : 60))  // a written link pulls the same whatever the similarity: similarity only proposed the pair
      .strength(l => (l.r === "arg" || l.r === "pillar" ? 0 : l.r === "concept" ? 0.08 : l.r === "evidence" ? 0.15 : l.r === "kin" ? 0.03 : 0.3));
    const NT = Math.max(1, D.topics.length), R = 110 + Math.sqrt(items.length) * 16;
    const centers = D.topics.map((_, i) => { const a = (i / NT) * Math.PI * 2; return { x: Math.cos(a) * R, y: Math.sin(a) * R * 0.6, z: Math.sin(a * 2 + 1) * R * 0.4 }; });
    // Arranged by theme, each theme gets its own territory instead.
    const NK = Math.max(1, themes.length), RK = 150 + Math.sqrt(items.length) * 18;
    const tcenters = themes.map((_, i) => { const a = (i / NK) * Math.PI * 2 + 0.4; return { x: Math.cos(a) * RK, y: Math.sin(a * 2) * RK * 0.35, z: Math.sin(a) * RK * 0.8 }; });
    let fnodes = [];
    const centerOf = n => n.k !== "i" ? null : state.arrange === "theme" ? (n.cl >= 0 ? tcenters[n.cl] : null) : centers[n.g];
    const cluster = alpha => { for (const n of fnodes) { const c = centerOf(n); if (!c) continue; const k = (state.arrange === "theme" ? 0.2 : 0.09) * alpha; n.vx += (c.x - n.x) * k; n.vy += (c.y - n.y) * k; n.vz += (c.z - n.z) * k; } };
    cluster.initialize = ns => (fnodes = ns);
    G.d3Force("cluster", cluster);

    // Phones have 3× screens; drawing at 1.5× is sharp enough and much lighter on the GPU.
    G.renderer().setPixelRatio(Math.min(devicePixelRatio || 1, innerWidth < 700 ? 1.5 : 2));

    // Glow.
    const bloom = new UnrealBloomPass(new THREE.Vector2(innerWidth, innerHeight), 0.75, 0.45, 0.32);
    G.postProcessingComposer().addPass(bloom);
    const setBloom = () => { bloom.enabled = dark() && P().bloom; };
    setBloom();

    // Deep-field stars for depth.
    const starGeo = new THREE.BufferGeometry(), pts = [];
    for (let i = 0; i < 1800; i++) {
      const r = 900 + Math.random() * 900, th = Math.random() * Math.PI * 2, ph = Math.acos(2 * Math.random() - 1);
      pts.push(r * Math.sin(ph) * Math.cos(th), r * Math.sin(ph) * Math.sin(th), r * Math.cos(ph));
    }
    starGeo.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3));
    const stars = new THREE.Points(starGeo, new THREE.PointsMaterial({ color: 0x9fb3d1, size: 1.4, sizeAttenuation: false, transparent: true, opacity: 0.55 }));
    stars.visible = dark(); G.scene().add(stars);

    // Territory labels float above each topic's cluster.
    const tLabels = D.topics.map((t, i) => {
      const s = new SpriteText(t.name.toUpperCase(), 6, topicColor(i));
      s.fontFace = "ui-monospace, 'JetBrains Mono', 'SF Mono', Menlo, monospace"; s.fontWeight = "600";
      s.material.depthWrite = false; s.material.opacity = dark() ? 0.45 : 0.7; s.position.set(centers[i].x, centers[i].y + 30, centers[i].z);
      s.userData.pick = { k: "topic", g: i };
      G.scene().add(s); return s;
    });
    // Themes (clusters of discoveries that read alike, whatever their topic) drawn as soft regions.
    const neb = themes.map((th, i) => {
      const m = new THREE.Mesh(sphereGeo, new THREE.MeshBasicMaterial({ color: T.ink3, transparent: true, opacity: 0.06, depthWrite: false }));
      const lab = new SpriteText(clip(th.label, 44), 4.2, T.ink2);
      lab.fontFace = "Inter, 'SF Pro Text', system-ui, sans-serif"; lab.fontWeight = "600"; lab.material.depthWrite = false;
      m.visible = lab.visible = false; m.renderOrder = -1; G.scene().add(m, lab);
      lab.userData.pick = { k: "theme", i }; m.userData.pick = { k: "region", i };
      return { m, lab, members: items.filter(n => n.cl === i), c: { x: 0, y: 0, z: 0 }, r: 20 };
    });
    const nebColor = i => (state.color === "theme" ? themeColor(i) : T.ink3);
    const placeNebulae = () => neb.forEach((b, i) => {
      const vis = b.members.filter(n => live(n) && n.x !== undefined);
      const show = state.layers.t && state.form === "constellation" && vis.length >= 2 && (!state.sel || state.sel.theme === i);
      b.m.visible = b.lab.visible = show;
      if (!vis.length) return;
      const c = { x: 0, y: 0, z: 0 };
      for (const n of vis) { c.x += n.x / vis.length; c.y += n.y / vis.length; c.z += n.z / vis.length; }
      const d = vis.map(n => Math.hypot(n.x - c.x, n.y - c.y, n.z - c.z)).sort((a, b) => a - b);
      b.c = c; b.r = Math.max(16, Math.min(d[Math.floor(0.75 * (d.length - 1))] + 8, 1.6 * d[Math.floor(d.length / 2)] + 14));
      b.m.position.set(c.x, c.y, c.z); b.m.scale.setScalar(b.r);
      const k = state.arrange === "theme" ? 1 : 0.5;
      b.m.material.opacity = (state.sel && state.sel.theme === i ? (dark() ? 0.1 : 0.12) : dark() ? 0.04 : 0.06) * k;
      b.lab.position.set(c.x, c.y + b.r + 5, c.z); b.lab.visible = show && P().labels !== "none";
    });
    const placeTerritories = () => {
      const acc = D.topics.map(() => [0, 0, 0, 0, -1e9]);
      for (const n of items) { if (!live(n) || n.x === undefined) continue; const a = acc[n.g]; if (!a) continue; a[0] += n.x; a[1] += n.y; a[2] += n.z; a[3]++; a[4] = Math.max(a[4], n.y); }
      acc.forEach((a, i) => {
        const s = tLabels[i], fixed = formLabel(i);
        s.visible = a[3] > 0 && !state.sel && P().labels !== "none" && (state.arrange !== "theme" || state.form !== "constellation") && state.form !== "field" && state.form !== "earth";
        if (fixed) s.position.set(fixed.x, fixed.y, fixed.z); else if (a[3]) s.position.set(a[0] / a[3], a[4] + 16, a[2] / a[3]);
        const h = state.form === "spiral" && LP.H ? Math.max(6, LP.H / 64) : 6; if (s.textHeight !== h) s.textHeight = h;
      });
      placeNebulae();
    };

    // ── camera: slow orbit until the visitor takes the wheel ──
    const controls = G.controls();
    const orbitOn = () => !reduce && !!P().orbit && state.form !== "earth";   // a map keeps north up
    controls.autoRotate = orbitOn(); controls.autoRotateSpeed = 0.35;
    let idle;
    const pauseOrbit = () => { controls.autoRotate = false; clearTimeout(idle); if (orbitOn()) idle = setTimeout(() => !state.sel && (controls.autoRotate = orbitOn()), 30000); };
    el.addEventListener("pointerdown", pauseOrbit);
    el.addEventListener("wheel", pauseOrbit, { passive: true });
    G.cameraPosition({ x: 0, y: R * 0.5, z: R * 3.2 });
    let fitted = false, refit = false;
    const want = new URLSearchParams(location.search).get("focus");
    let lastTick = 0;
    G.onEngineTick(() => (lastTick = performance.now()));
    G.onEngineStop(() => {
      placeTerritories();
      if (refit) { refit = false; if (state.form === "constellation") G.zoomToFit(1200, 60); }
      applyWant();
    });
    // A ?focus= link (from a discovery, question, hub or domain page) opens its card once the map has its shape:
    // in the constellation when the layout settles, in the fixed forms (placed at once) right after the first frame.
    function applyWant() {
      if (fitted) return;
      fitted = true;
      if (want && want.startsWith("hub:")) focusHub(HUBS.findIndex(h => h.id === want));
      else if (want && want.startsWith("theme:")) focusTheme(themes.findIndex(t => "theme:" + t.id === want));
      else if (want && byId.get(want)) focus(byId.get(want));
      else if (want && want.includes(":") && openKey(want)) { /* a domain, day, link or set */ }
      else if (!state.sel && state.form === "constellation") G.zoomToFit(1500, 60);
    }


    // ── forms: other shapes the same map can take ───────────
    // Every form keeps the same nodes, links and colours; only where things sit changes, and each placement
    // encodes something real (domain, theme, time, meaning, how many domains a concept joins).
    const TAU = Math.PI * 2;
    const FORM_NOTE = {
      constellation: "Connections pull related discoveries together; each domain keeps its own territory.",
      torus: "Each domain is a slice of the ring, with time running around its slice. Each theme sits at its own angle around the tube, so a theme shared by several domains shows as a stripe. Links between domains arc through the hole; concepts gather there, nearer the axis the more domains they join.",
      sphere: "Every discovery lies on the surface: domain sets the longitude, time the latitude (oldest at the south). Concepts and questions sit inside, at the average of what they connect, so one that joins distant domains sinks toward the centre.",
      spiral: "Time rises from the first discovery at the bottom to the latest at the top, and each domain winds up its own strand, wider on the days it was busier. The last ten days have the most room: each is a ring of its own, labelled with how many arrived, and a busier day gets a taller band. Earlier days are squeezed into thin rings, grouped by week, with one label each, so the newest research stays readable however long the history grows. The bright disc is the moment you are looking at: drag the timeline or press Replay to watch the map grow. Long links reach back in time; questions ride near the axis, at the average height of their evidence. Outside the strands, emerging hubs rise: ideas, circles and people that keep gathering discoveries, thickening as each one joins.",
      argument: "The working thesis at the top, the pillars it rests on around it, and the discoveries that bear on each pillar: support fans out beyond it (blue), qualifications hang below (grey), challenges press inward (orange). Pulses run from the evidence into the claim. Discoveries not yet tied to the thesis wait, dimmed, on the disc below.",
      field: "Placed by meaning alone: discoveries that read alike sit together, whatever their domain (a 2D map of the text embeddings). Height is when each arrived. Concepts and questions float above what they connect. Near means alike; long distances and directions across the map carry little meaning.",
      earth: "On the globe: each discovery stands on a pin over the place it studied (a lake, a desert, a sea, a dig) or, if it names none, where its authors worked. A solid pin is located (on Wikipedia, or at the institution's coordinates from OpenAlex); a dashed pin is only approximate or country-level. A dotted ring on the ground round an approximate pin shows roughly how far off it may be (wider when only the country is known). Pin height is when it arrived: read it off the dated rings round the globe's edge, where pins stand side-on against them; the accent ring is the moment the timeline points to, and moves with it. Written connections follow great circles, arching higher the farther apart, and fade as they pass round the far side. The busiest places are named on the ground, more of them as you zoom in; choosing one shows what was found there. Drag to turn the globe; choosing a discovery turns it into view. Discoveries with no place yet hang in the ring below the South Pole. Questions, bridge concepts and kinship threads are hidden here (their lines reach everywhere, wherever the work was done); the key brings them back. Counts by country and region are on the World page.",
    };
    // One line to say what a form shows; the full reading is under "How to read it".
    const FORM_SHORT = {
      spiral: "Time rises to the latest at the top; each domain winds up its own strand. The last ten days have the most room; earlier weeks are squeezed below.",
      constellation: "Connections pull related discoveries together; each domain keeps its own territory.",
      torus: "Each domain is a slice of the ring; links between domains arc through the hole.",
      sphere: "Domain sets the longitude and time the latitude; concepts that join distant domains sink toward the centre.",
      field: "Placed by meaning alone: discoveries that read alike sit together, whatever their domain.",
      argument: "The working thesis at the top, the pillars it rests on, and the evidence for and against each.",
      earth: "Each discovery stands over the place it studied or, if it names none, where its authors worked.",
    };
    // How each placement on Earth was found, said wherever it is shown: a reader should never take an estimate for a fix.
    const GEO_HOW = { place: "Located on Wikipedia.", approximate: "Approximate: the reading model's own estimate, inside the country it named; not found on Wikipedia.",
                      country: "Only the country is known; shown at its centre.", inst: "The institution's coordinates, from OpenAlex.",
                      authors: "Only the authors' country is known; shown at its centre." };
    const geoExact = n => n.geo && (n.geo[5] === "place" || n.geo[5] === "inst");
    const h01 = s => { let h = 2166136261; for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619); return ((h >>> 0) % 100003) / 100003; };
    const circMean = as => { let x = 0, y = 0; for (const a of as) { x += Math.cos(a); y += Math.sin(a); } return Math.atan2(y, x); };
    const itemNbrs = n => (adj.get(n.id) || []).filter(a => a.l.r !== "kin").map(a => byId.get(a.id)).filter(m => m && m.k === "i");
    const nRank = Math.max(1, items.length - 1);
    const tfrac = n => Math.max(0, Math.min(1, (n.rank ?? 0) / nRank));
    // Days: the calendar behind the ranks, for the rings on the time spiral and the ribbon under the timeline.
    const DAYS = [];
    for (const n of items) {
      const d = (n.d || "").slice(0, 10); let x = DAYS[DAYS.length - 1];
      if (!x || x.d !== d) DAYS.push(x = { d, from: n.rank, to: n.rank, n: 0, by: {} });
      x.to = n.rank; x.n++; x.by[n.g] = (x.by[n.g] || 0) + 1;
    }
    const dayOf = r => DAYS.find(x => r >= x.from && r <= x.to) || DAYS[DAYS.length - 1];
    // Time on the spiral is stretched: each of the last RECENT days has a band of its own, taller on a busier day, and the
    // older days are squeezed into thin ribbons that together take about two fifths of the height, so the
    // newest research reads clearly however long the history grows. wfrac(rank) is how far up the spiral a rank sits.
    const RECENT = 10;
    const DI = new Int32Array(items.length);
    DAYS.forEach((x, i) => { for (let r = x.from; r <= x.to; r++) DI[r] = i; });
    const WARP = (() => {
      const k = DAYS.length, r0 = Math.max(0, k - RECENT), big = Math.max(1, ...DAYS.map(x => x.n));
      const busy = x => Math.sqrt(x.n / big);
      const rs = DAYS.reduce((t, x, i) => t + (i >= r0 ? 1 + 0.7 * busy(x) : 0), 0);
      const ow = r0 ? Math.min(0.6, (rs * 0.67) / r0) : 0;
      const w = DAYS.map((x, i) => (i >= r0 ? 1 + 0.7 * busy(x) : ow * (0.6 + 0.4 * busy(x))));
      const sum = w.reduce((a, b) => a + b, 0) || 1;
      let at = 0;
      return { r0, bands: w.map(v => { const b = [at / sum, (at + v) / sum]; at += v; return b; }) };
    })();
    const wfrac = r => {
      if (!DAYS.length) return 0;
      const rr = Math.max(0, Math.min(items.length - 1, Math.round(r))), i = DI[rr], x = DAYS[i], b = WARP.bands[i];
      return b[0] + (b[1] - b[0]) * (x.n > 1 ? (rr - x.from + 0.5) / x.n : 0.5);
    };
    // Where a day's band starts, and which day a height falls in (for the strands' width).
    const dayAtF = f => { let lo = 0, hi = DAYS.length - 1; while (lo < hi) { const m = (lo + hi + 1) >> 1; if (WARP.bands[m][0] <= f) lo = m; else hi = m - 1; } return lo; };
    const multiYear = DAYS.length && DAYS[0].d.slice(0, 4) !== DAYS[DAYS.length - 1].d.slice(0, 4);
    const short = d => { try { return new Date(d + "T00:00:00Z").toLocaleDateString(undefined, { day: "numeric", month: "short", ...(multiYear ? { year: "2-digit" } : {}), timeZone: "UTC" }); } catch { return d; } };
    // Domains as sectors: width grows with the number of discoveries, so small domains stay visible.
    const byTopic = D.topics.map(() => []);
    for (const n of items) (byTopic[n.g] || byTopic[0]).push(n);
    const sectors = (() => {
      const w = byTopic.map(a => (a.length ? Math.pow(a.length, 0.6) + 0.6 : 0)), sum = w.reduce((a, b) => a + b, 0) || 1;
      const gap = 0.06, free = TAU - gap * w.filter(Boolean).length;
      let at = 0;
      return w.map(x => { const a0 = at + (x ? gap / 2 : 0), a1 = a0 + (free * x) / sum; at = a1 + (x ? gap / 2 : 0); return { a0, a1, mid: (a0 + a1) / 2 }; });
    })();
    byTopic.forEach(a => a.forEach((n, i) => (n.__sf = (i + 0.5) / a.length)));
    const NTH = themes.length;
    const themeFrac = n => (NTH && n.cl >= 0 ? (n.cl + 0.5) / NTH : h01(n.id));
    let LP = {};   // the current form's dimensions, for guides and labels
    let HUBP = null;   // where the time spiral puts each node, for the hubs that grow beside it

    const LAYOUT = {
      torus() {
        const R = 150 + Math.sqrt(items.length) * 9, r = R * 0.36, P = new Map(), U = new Map();
        LP = { R, r };
        for (const n of items) {
          const s = sectors[n.g] || sectors[0], u = s.a0 + (s.a1 - s.a0) * n.__sf;
          const v = TAU * themeFrac(n) + (h01(n.id + "v") - 0.5) * (TAU / Math.max(NTH, 4)) * 0.55;
          const rho = r * (1 + 0.16 * (n.v || 0) / vmax);
          U.set(n.id, u);
          P.set(n.id, { x: (R + rho * Math.cos(v)) * Math.cos(u), y: rho * Math.sin(v), z: (R + rho * Math.cos(v)) * Math.sin(u) });
        }
        for (const n of D.nodes) {
          if (n.k === "i") continue;
          const its = itemNbrs(n), a = its.length ? circMean(its.map(m => U.get(m.id))) : TAU * h01(n.id);
          if (n.k === "c") {
            const depth = Math.min(1, ((n.span || 1) - 1) / 3), rad = (R - r) * (0.8 - 0.68 * depth);
            P.set(n.id, { x: rad * Math.cos(a), y: (h01(n.id) - 0.5) * r * 0.9, z: rad * Math.sin(a) });
          } else {
            const rad = (R - r) * 0.5;
            P.set(n.id, { x: rad * Math.cos(a), y: r * 1.55 + h01(n.id) * r * 0.4, z: rad * Math.sin(a) });
          }
        }
        return P;
      },
      sphere() {
        const S = 140 + Math.sqrt(items.length) * 10, P = new Map();
        LP = { S };
        for (const n of items) {
          const s = sectors[n.g] || sectors[0], f = 0.1 + 0.8 * (0.7 * themeFrac(n) + 0.3 * h01(n.id + "o"));
          const lon = s.a0 + (s.a1 - s.a0) * f, lat = (-0.4 + 0.8 * tfrac(n)) * Math.PI + (h01(n.id + "a") - 0.5) * 0.06;
          P.set(n.id, { x: S * Math.cos(lat) * Math.cos(lon), y: S * Math.sin(lat), z: S * Math.cos(lat) * Math.sin(lon) });
        }
        // The bulk is read off the boundary: each concept or question sits at the mean of the unit vectors of
        // what it connects. Agreeing directions keep it near the surface; opposing ones cancel toward the centre.
        for (const n of D.nodes) {
          if (n.k === "i") continue;
          const its = itemNbrs(n);
          if (!its.length) { const a = TAU * h01(n.id); P.set(n.id, { x: S * 0.12 * Math.cos(a), y: (h01(n.id + "y") - 0.5) * S * 0.2, z: S * 0.12 * Math.sin(a) }); continue; }
          const m = { x: 0, y: 0, z: 0 };
          for (const it of its) { const p = P.get(it.id); m.x += p.x / S / its.length; m.y += p.y / S / its.length; m.z += p.z / S / its.length; }
          P.set(n.id, { x: m.x * S * 0.94, y: m.y * S * 0.94, z: m.z * S * 0.94 });
        }
        return P;
      },
      spiral() {
        const H = 260 + Math.sqrt(Math.min(items.length, 1600)) * 24, Rc = 110 + Math.sqrt(Math.min(items.length, 1600)) * 5, TW = Math.PI * 1.1, P = new Map(), A = new Map();
        LP = { H, Rc, TW };
        for (const n of items) {
          const s = sectors[n.g] || sectors[0], tf = wfrac(n.rank ?? 0), f = 0.15 + 0.7 * h01(n.id + "f");
          const a = s.a0 + (s.a1 - s.a0) * f + TW * tf, rad = Rc * (0.82 + 0.36 * h01(n.id + "r"));
          A.set(n.id, a);
          P.set(n.id, { x: rad * Math.cos(a), y: -H / 2 + tf * H, z: rad * Math.sin(a) });
        }
        for (const n of D.nodes) {
          if (n.k === "i") continue;
          const its = itemNbrs(n);
          if (n.k === "c" && its.length) {
            const a = circMean(its.map(m => A.get(m.id))), y = its.reduce((t, m) => t + P.get(m.id).y, 0) / its.length, rad = Rc * 0.55 / Math.sqrt(n.span || 1);
            P.set(n.id, { x: rad * Math.cos(a), y, z: rad * Math.sin(a) });
          } else if (n.k === "q" && its.length) {   // a question rises with its evidence, near the axis, not in one knot at the base
            const a = TAU * h01(n.id), rad = Rc * 0.18, y = its.reduce((t, m) => t + P.get(m.id).y, 0) / its.length;
            P.set(n.id, { x: rad * Math.cos(a), y, z: rad * Math.sin(a) });
          } else {
            const a = TAU * h01(n.id), rad = Rc * 0.12;
            P.set(n.id, { x: rad * Math.cos(a), y: -H / 2 + wfrac(n.rank ?? 0) * H, z: rad * Math.sin(a) });
          }
        }
        HUBP = P;
        return P;
      },
      field() {
        const W = 190 + Math.sqrt(items.length) * 14, H = 110 + Math.sqrt(items.length) * 7, P = new Map();
        LP = { W, H };
        // The atlas sits wherever its forces left it, so centre it on its mean and scale both axes by one spread (keeping
        // its shape: distances are what it means). Only the edges are squeezed, radially, so an outlier cannot stretch
        // the map and crowd everything else into a corner.
        const ax = items.map(n => n.a).filter(Boolean), N = Math.max(1, ax.length);
        const mx = ax.reduce((t, a) => t + a[0], 0) / N, my = ax.reduce((t, a) => t + a[1], 0) / N;
        const s = Math.sqrt(ax.reduce((t, a) => t + (a[0] - mx) ** 2 + (a[1] - my) ** 2, 0) / N / 2) || 1;
        const off = items.filter(n => !n.a), offAt = new Map(off.map((n, i) => [n.id, i]));
        for (const n of items) {
          const y = -H / 2 + tfrac(n) * H;
          if (!n.a) {   // not in the atlas yet (it is redrawn each run): a row along the near edge, not a made-up place
            const f = off.length > 1 ? offAt.get(n.id) / (off.length - 1) : 0.5;
            P.set(n.id, { x: (-0.8 + 1.6 * f) * W, y, z: W * 1.08 });
            continue;
          }
          const u = (n.a[0] - mx) / s, v = (n.a[1] - my) / s, r = Math.hypot(u, v) || 1e-9, q = Math.tanh(r / 2.2) / r;
          P.set(n.id, { x: u * q * W, y, z: v * q * W });
        }
        for (const n of D.nodes) {
          if (n.k === "i") continue;
          const its = itemNbrs(n);
          if (!its.length) { P.set(n.id, { x: (h01(n.id) - 0.5) * W, y: H * 0.85, z: (h01(n.id + "z") - 0.5) * W }); continue; }
          const m = its.reduce((t, it) => { const p = P.get(it.id); t.x += p.x / its.length; t.z += p.z / its.length; return t; }, { x: 0, z: 0 });
          P.set(n.id, { x: m.x, y: H / 2 + (n.k === "q" ? H * 0.55 : H * 0.2) + h01(n.id) * H * 0.15, z: m.z });
        }
        return P;
      },
    };

    // Where on Earth, on a globe: each discovery stands on a pin over the place it studied, or else where its authors
    // worked, at a height set by when it arrived (oldest lowest), so work on one place stacks up its own pin. The globe
    // is turned so that the side with most of the work faces the viewer; north stays up.
    const deg = Math.PI / 180;
    const onGlobe = (lon, lat, r) => {   // degrees to the scene, after turning longitude lon0 to face the viewer (+z)
      const l = (lon - LP.lon0 - 90) * deg, f = lat * deg;
      return { x: r * Math.cos(f) * Math.cos(l), y: r * Math.sin(f), z: -r * Math.cos(f) * Math.sin(l) };
    };
    LAYOUT.earth = () => {
      const R = 170 + Math.sqrt(items.length) * 6, A0 = 0.035, A1 = 0.3, P = new Map(), placed = items.filter(n => n.geo);
      let cx = 0, cy = 0, la = 0;
      for (const n of placed) { cx += Math.cos(n.geo[0] * deg); cy += Math.sin(n.geo[0] * deg); la += n.geo[1]; }
      const lon0 = placed.length ? Math.atan2(cy, cx) / deg : 0, lat0 = placed.length ? la / placed.length : 20;
      LP = { R, A0, A1, lon0, lat0, off: new Set() };
      const off = items.filter(n => !n.geo).sort((a, b) => a.g - b.g || a.rank - b.rank), offAt = new Map(off.map((n, i) => [n.id, i]));
      for (const n of items) {
        const tf = tfrac(n);
        if (n.geo) {   // a little scatter, so work from one institution reads as a cluster, not one pin
          const a = TAU * h01(n.id + "e"), j = (n.geo[2] === "a" ? 0.35 : 0.7) * Math.sqrt(h01(n.id + "j"));
          P.set(n.id, onGlobe(n.geo[0] + j * Math.cos(a) / Math.max(0.2, Math.cos(n.geo[1] * deg)), n.geo[1] + j * Math.sin(a), R * (1 + A0 + A1 * tf)));
        } else {       // no place known yet: a ring hanging below the South Pole, in domain order
          const a = TAU * (off.length > 1 ? offAt.get(n.id) / off.length : 0) - Math.PI / 2;
          P.set(n.id, { x: R * 0.56 * Math.cos(a), y: -R * (1.21 - 0.07 * tf), z: R * 0.56 * Math.sin(a) });
          LP.off.add(n.id);
        }
      }
      for (const n of D.nodes) {   // concepts and questions (hidden here unless asked for) float above what they join
        if (n.k === "i") continue;
        const its = itemNbrs(n).filter(m => m.geo), v = { x: 0, y: 0, z: 0 };
        for (const m of its) { const p = P.get(m.id), L = Math.hypot(p.x, p.y, p.z); v.x += p.x / L; v.y += p.y / L; v.z += p.z / L; }
        const L = Math.hypot(v.x, v.y, v.z), r = R * (n.k === "q" ? 1.62 : 1.48);
        if (L > 0.05) P.set(n.id, { x: v.x / L * r, y: v.y / L * r, z: v.z / L * r });
        else { const a = TAU * h01(n.id); P.set(n.id, { x: R * 0.9 * Math.cos(a), y: -R * 1.5, z: R * 0.9 * Math.sin(a) }); LP.off.add(n.id); }
      }
      return P;
    };
    // Whether the globe hides a node from the camera (picking ignores what cannot be seen).
    const _c = new THREE.Vector3();
    function behindGlobe(n) {
      if (state.form !== "earth" || !LP.R || n.x === undefined) return false;
      const C = G.camera().position, dx = n.x - C.x, dy = n.y - C.y, dz = n.z - C.z, L = Math.hypot(dx, dy, dz) || 1;
      const tca = -(C.x * dx + C.y * dy + C.z * dz) / L, d2 = C.lengthSq() - tca * tca, R = LP.R * 0.998;
      if (d2 > R * R) return false;
      const t0 = tca - Math.sqrt(R * R - d2);
      return t0 > 0 && t0 < L - 0.5;
    }
    // Places where work gathers: everything placed within about 1.2 degrees (some 130 km: a city and its neighbours) of a
    // spot counts as one place, seeded at the busiest exact spots first. Each discovery there names a spot: an institution
    // by its city as OpenAlex records it, a site studied by its own name, and one placed only by country by that country,
    // at half weight. A place is called by the name most of its discoveries give; where none has most, by the only country
    // they are all in if no other place is in it, or else as "that city's area". A name two places share gets its country.
    // Only places with two or more discoveries are named; one alone has its own label.
    const gcDeg = (lo1, la1, lo2, la2) => { const f1 = la1 * deg, f2 = la2 * deg; return Math.acos(Math.max(-1, Math.min(1, Math.sin(f1) * Math.sin(f2) + Math.cos(f1) * Math.cos(f2) * Math.cos((lo2 - lo1) * deg)))) / deg; };
    const PLACES = (() => {
      const ORG = /universit|institut|college|academy|cent(er|re)|laborator|school|hospital|museum|council|agency|foundation|research|survey|society|observatory|polytechn|ministry|national|corporation|sezione|section|division|department|campus|\binc\b|\bltd\b|\(/i;
      const parts = g => String(g[3] || "").split(",").map(x => x.trim()).filter(Boolean);
      const nameOf = g => {
        if (g[5] === "country" || g[5] === "authors") return [g[7] || parts(g).pop() || "", 0.5];
        if (g[5] !== "inst") return [parts(g)[0] || "", 1];
        if (g[6]) return [g[6], 1];
        const p = parts(g); return p.length > 1 && !ORG.test(p[p.length - 1]) ? [p[p.length - 1], 1] : ["", 0];
      };
      const at = new Map();
      for (const n of items) if (n.geo) { const k = n.geo[0].toFixed(2) + "," + n.geo[1].toFixed(2); if (!at.has(k)) at.set(k, []); at.get(k).push(n); }
      const out = [];
      for (const ns of [...at.values()].sort((a, b) => geoExact(b[0]) - geoExact(a[0]) || b.length - a.length || a[0].rank - b[0].rank)) {
        const [lo, la] = ns[0].geo, c = out.find(c => gcDeg(c.lo, c.la, lo, la) < 1.2);
        if (c) c.its.push(...ns); else out.push({ lo, la, its: ns.slice(), seed: nameOf(ns[0].geo)[0] });
      }
      const kept = out.filter(c => c.its.length >= 2), inCountry = {};
      for (const c of kept) { c.lands = [...new Set(c.its.map(n => n.geo[7]).filter(Boolean))]; for (const l of c.lands) inCountry[l] = (inCountry[l] || 0) + 1; }
      const named = kept.map(c => {
        const by = {}, city = new Set();
        for (const n of c.its) { const [nm, w] = nameOf(n.geo); if (nm) { by[nm] = (by[nm] || 0) + w; if (n.geo[5] === "inst") city.add(nm); } }
        const rank = Object.entries(by).sort((a, b) => b[1] - a[1] || (b[0] === c.seed) - (a[0] === c.seed) || a[0].length - b[0].length || a[0].localeCompare(b[0])), top = rank[0];
        if (!top) return null;
        const land = c.lands.length === 1 && inCountry[c.lands[0]] === 1 && c.its.every(n => n.geo[7]) ? c.lands[0] : "";
        // an area takes a city's name where there is one: a site's name ("Hadrian's Villa") would not stand for the rest
        c.name = top[1] * 2 > c.its.length ? top[0] : land || `${(rank.find(([nm]) => city.has(nm)) || top)[0]} area`;
        c.how = top[1] * 2 > c.its.length ? "most" : land ? "country" : "area";
        return c;
      }).filter(Boolean);
      const count = {}; for (const c of named) count[c.name] = (count[c.name] || 0) + 1;
      const ids = new Set();
      return named.map(c => {
        let name = c.name;
        if (count[name] > 1 && c.lands.length === 1 && !name.includes(c.lands[0])) name = c.how === "area" ? `${name.replace(/ area$/, "")}, ${c.lands[0]} area` : `${name}, ${c.lands[0]}`;
        let id = name.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "place";
        for (let j = 2; ids.has(id); j++) id = id.replace(/-\d+$/, "") + "-" + j;
        ids.add(id);
        return { lo: c.lo, la: c.la, its: c.its, name, how: c.how, lands: c.lands, id, lab: null };
      });
    })();
    // A link on the globe follows the great circle between its ends, lifted like a flight path: higher the farther apart.
    function globeArc(a, b, lift, P3) {
      const ra = Math.hypot(a.x, a.y, a.z) || 1, rb = Math.hypot(b.x, b.y, b.z) || 1;
      const ax = a.x / ra, ay = a.y / ra, az = a.z / ra, bx = b.x / rb, by = b.y / rb, bz = b.z / rb;
      const th = Math.acos(Math.max(-1, Math.min(1, ax * bx + ay * by + az * bz))), st = Math.sin(th), h = LP.R * lift * (0.25 + th / Math.PI);
      let px = 0, py = 0, pz = 0;   // for ends on opposite sides, any great circle will do: take one through the poles' plane
      if (st < 1e-3) { _c.set(ax, ay, az).cross(up); if (_c.lengthSq() < 1e-6) _c.set(1, 0, 0); _c.normalize(); px = _c.y * az - _c.z * ay; py = _c.z * ax - _c.x * az; pz = _c.x * ay - _c.y * ax; }
      for (let j = 0; j < K; j++) {
        const f = j / (K - 1), r = ra + (rb - ra) * f + h * Math.sin(Math.PI * f);
        let x, y, z;
        if (th < 1e-4) { x = ax; y = ay; z = az; }
        else if (st < 1e-3) { const c = Math.cos(f * th), sn = Math.sin(f * th); x = ax * c + px * sn; y = ay * c + py * sn; z = az * c + pz * sn; }
        else { const u = Math.sin((1 - f) * th) / st, w = Math.sin(f * th) / st; x = u * ax + w * bx; y = u * ay + w * by; z = u * az + w * bz; }
        const L = Math.hypot(x, y, z) || 1;
        P3[j * 3] = x / L * r; P3[j * 3 + 1] = y / L * r; P3[j * 3 + 2] = z / L * r;
      }
    }
    let EARTH = null, earthAsk = null;   // country outlines, fetched the first time the Earth form is shown

    LAYOUT.argument = () => {
      const pills = D.nodes.filter(n => n.k === "p"), m = Math.max(1, pills.length), P = new Map();
      const Rp = 150 + 14 * m, Ht = 150;
      LP = { Rp, Ht };
      P.set("thesis", { x: 0, y: Ht, z: 0 });
      const home = new Map(), groups = new Map(pills.map(p => [p.id, { supports: [], qualifies: [], challenges: [] }]));
      for (const l of G.graphData().links) {
        if (l.r !== "arg") continue;
        const it = nid(l.source), pid = nid(l.target);
        if (home.has(it) || !groups.has(pid)) continue;
        home.set(it, pid); (groups.get(pid)[l.st] || groups.get(pid).qualifies).push(it);
      }
      pills.forEach((p, j) => {
        const a = (j / m) * TAU - Math.PI / 2;
        P.set(p.id, { x: Rp * Math.cos(a), y: 40, z: Rp * Math.sin(a) });
        const g = groups.get(p.id);
        // Support fans out beyond its pillar; qualifications hang below; challenges press inward, toward the thesis's axis.
        const band = (ids, d, y) => ids.forEach((id, i) => {
          const off = (i - (ids.length - 1) / 2) * (34 / d) * 1.6;
          P.set(id, { x: d * Math.cos(a + off), y: y + (h01(id) - 0.5) * 16, z: d * Math.sin(a + off) });
        });
        band(g.supports, Rp + 95, 0); band(g.qualifies, Rp + 70, -70); band(g.challenges, Rp * 0.5, -55);
      });
      // Everything not yet tied to the thesis waits on a faint disc below.
      for (const n of items) {
        if (P.has(n.id)) continue;
        const s = sectors[n.g] || sectors[0], a = s.a0 + (s.a1 - s.a0) * h01(n.id), r = Rp * (1.1 + 0.9 * h01(n.id + "r"));
        P.set(n.id, { x: r * Math.cos(a), y: -200 + (h01(n.id + "y") - 0.5) * 16, z: r * Math.sin(a) });
      }
      for (const n of D.nodes) if (!P.has(n.id)) P.set(n.id, { x: 0, y: -260, z: 0 });
      argIds = new Set(home.keys());
      return P;
    };
    let argIds = new Set();

    // Where each domain's name floats in the fixed forms.
    const formLabel = i => {
      const s = sectors[i]; if (!s || state.form === "constellation") return null;
      if (state.form === "argument") return null;
      if (state.form === "torus") { const rad = LP.R + LP.r + 28; return { x: rad * Math.cos(s.mid), y: 6, z: rad * Math.sin(s.mid) }; }
      if (state.form === "sphere") { const rad = LP.S + 30; return { x: rad * Math.cos(s.mid), y: 0, z: rad * Math.sin(s.mid) }; }
      if (state.form === "spiral") { const a = s.mid + LP.TW, rad = LP.Rc * 1.3; return { x: rad * Math.cos(a), y: LP.H / 2 + 26, z: rad * Math.sin(a) }; }
      return null;
    };

    const setPos = (n, p) => {
      n.x = n.fx = p.x; n.y = n.fy = p.y; n.z = n.fz = p.z;
      const o = n.__threeObj || n.__grp; if (o) o.position.set(p.x, p.y, p.z);
    };
    let anim = null;
    const ease = k => (k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2);
    function stepAnim(now) {
      const k = Math.min(1, (now - anim.t0) / anim.dur), e = ease(k);
      for (const n of D.nodes) {
        const a = anim.from.get(n.id), b = anim.to.get(n.id); if (!a || !b) continue;
        setPos(n, { x: a.x + (b.x - a.x) * e, y: a.y + (b.y - a.y) * e, z: a.z + (b.z - a.z) * e });
      }
      if (k >= 1) { anim = null; settled(); }
    }
    // Each fixed form has a view that reads best: the torus and field from above, the sphere and spiral side-on.
    const VIEW = { torus: 0.8, sphere: 0.3, spiral: 0.12, field: 0.75, argument: 0.45 };   // Earth frames itself (frameView)
    let frameTo = null;
    function frameView(ms) {
      if (!frameTo) return;
      if (state.form === "earth" && LP.R) {   // the whole globe, seen from a little above the latitude most of the work is at
        aimView(); stepView(!ms);
        const elv = Math.max(12, Math.min(38, LP.lat0 * 0.8)) * deg, d = VO.fit = earthFit(VO.fr);
        G.cameraPosition({ x: 0, y: Math.sin(elv) * d, z: Math.cos(elv) * d }, { x: 0, y: 0, z: 0 }, ms);
        return;
      }
      let rb = 1; for (const p of frameTo.values()) rb = Math.max(rb, Math.hypot(p.x, p.y, p.z));
      const asp = G.camera().aspect || 1.6;
      const e = VIEW[state.form] ?? 0.3, d = rb * (state.form === "argument" ? 2.6 : 3.3) * Math.max(1, 0.8 / asp), k = d / Math.hypot(1, e);
      G.cameraPosition({ x: 0, y: e * k, z: k }, { x: 0, y: 0, z: 0 }, ms);
    }
    function settled() { placeTerritories(); layoutLinks(); }

    // ── framing on Earth: the globe in the open space between the panels ──
    // The projection's centre moves to the middle of the space the panels leave (the camera still turns about the globe's
    // centre, so dragging spins the Earth), and the camera stands as far off as the globe, its tallest pins and the ring of
    // unplaced discoveries need to fit there. When a panel folds, the card opens or the window changes, the globe glides
    // to the new space, at the same zoom. Other forms keep the plain centred view.
    const VO = { x: 0, y: 0, tx: 0, ty: 0, set: false, fr: null, fit: 0 };
    function freeRect() {
      const W = el.clientWidth, H = el.clientHeight, er = el.getBoundingClientRect();
      const box = q => {
        const p = document.querySelector(q); if (!p || p.hidden) return null;
        const r = p.getBoundingClientRect();
        return r.width > 4 && r.height > 4 ? { l: r.left - er.left, t: r.top - er.top, r: r.right - er.left, b: r.bottom - er.top, w: r.width, h: r.height } : null;
      };
      let l = 0, t = 0, r = W, b = H;
      for (const q of ["header.top", "#ticker"]) { const x = box(q); if (x && x.t < H * 0.3) t = Math.max(t, x.b); }
      const dock = box(".dock"); if (dock && dock.t > H * 0.5) b = Math.min(b, dock.t);
      // A side panel narrows the space where it stands tall beside the globe (folded to a tab, it does not); a card as
      // wide as the screen, as on a phone, sits under it instead. A card that covers most of a phone leaves a strip above
      // it: the globe keeps its size and centres there, so the discovery turned to face the viewer stays in sight.
      let peek = 0;
      for (const q of ["#today", "#inspector", "#mapLegend"]) {
        const x = box(q); if (!x || x.h < (b - t) * 0.25) continue;
        if (x.w > W * 0.6) { if (x.t > (t + b) / 2) b = Math.min(b, x.t); else if (x.t - t >= 64) peek = peek ? Math.min(peek, x.t) : x.t; continue; }
        if (x.l + x.w / 2 < W / 2) l = Math.max(l, x.r); else r = Math.min(r, x.l);
      }
      const f = r - l < 160 || b - t < 160 ? { l: 0, t: 0, r: W, b: H } : { l, t, r, b };
      return peek && r - l >= 160 ? { l, t, r, b: peek, fit: f } : f;
    }
    // How far off the camera stands for the globe to fill the space f: the silhouette of a sphere of radius E seen from d
    // spans asin(E / d) either side of its centre.
    function earthFit(f = freeRect()) {
      f = f.fit || f;
      const H = el.clientHeight || 1, tf = Math.tan(G.camera().fov * Math.PI / 360);
      const top = LP.R * (1 + LP.A0 + LP.A1) * 1.04, low = LP.off && LP.off.size ? LP.R * 1.38 : top;
      const m = Math.max(10, 0.03 * Math.min(f.r - f.l, f.b - f.t));
      const need = (E, px) => { const T = Math.max(0.02, px * tf / (H / 2)); return E * Math.sqrt(1 + T * T) / T; };
      return Math.max(need(top, (f.r - f.l) / 2 - m), need(Math.max(top, low), (f.b - f.t) / 2 - m));
    }
    // On a middling screen Wren's panel and the key would leave the globe a narrow strip, so on Earth the panel starts
    // folded (its tab stays), unless the visitor has opened or folded it themselves; it opens again on leaving Earth.
    let autoFolded = false;
    function foldForEarth(on) {
      const p = $("#today"), tg = $("#todayToggle");
      if (!p || !tg || PANELS.today || matchMedia("(max-width: 760px)").matches) return;
      if (on && !p.classList.contains("closed")) {
        const L = $("#mapLegend")?.getBoundingClientRect(), Tp = p.getBoundingClientRect();
        if (L && L.width && Math.max(L.left - Tp.right, Tp.left - L.right) < 520) { p.classList.add("closed"); tg.setAttribute("aria-expanded", "false"); autoFolded = true; }
      } else if (!on && autoFolded) { autoFolded = false; if (p.classList.contains("closed")) { p.classList.remove("closed"); tg.setAttribute("aria-expanded", "true"); } }
    }
    function aimView() {
      if (state.form !== "earth") { VO.tx = VO.ty = 0; VO.fr = null; return; }
      const f = VO.fr = freeRect();
      VO.tx = el.clientWidth / 2 - (f.l + f.r) / 2; VO.ty = el.clientHeight / 2 - (f.t + f.b) / 2;
      // The space grew or shrank (a panel folded, the window changed): keep the zoom the visitor chose, relative to the fit.
      if (VO.fit && LP.R && LP.A1 && !anim && !state.sel) {
        const d1 = earthFit(f), k = d1 / VO.fit;
        if (Math.abs(k - 1) > 0.05) { const c = G.camera().position; VO.fit = d1; G.cameraPosition({ x: c.x * k, y: c.y * k, z: c.z * k }, { x: 0, y: 0, z: 0 }, reduce ? 0 : 700); }
      }
    }
    function stepView(snap) {
      if (!VO.set && !VO.tx && !VO.ty && !VO.x && !VO.y) return;
      const k = snap || reduce ? 1 : 0.14;
      VO.x += (VO.tx - VO.x) * k; VO.y += (VO.ty - VO.y) * k;
      if (Math.abs(VO.tx - VO.x) < 0.3) VO.x = VO.tx;
      if (Math.abs(VO.ty - VO.y) < 0.3) VO.y = VO.ty;
      const cam = G.camera(), W = el.clientWidth, H = el.clientHeight, v = cam.view;
      if (VO.x || VO.y) {
        if (!VO.set || !v || v.offsetX !== VO.x || v.offsetY !== VO.y || v.fullWidth !== W || v.fullHeight !== H) cam.setViewOffset(W, H, VO.x, VO.y, W, H);
        VO.set = true;
      } else if (VO.set) { cam.clearViewOffset(); VO.set = false; }
    }
    // A read-only view for the automated page tests: where each form puts things, and the timeline's ranks.
    window.CEmap = { peeked: () => FEED.peeked(), form: () => state.form, setForm: f => setForm(f), items: () => items.map(n => ({ id: n.id, rank: n.rank, x: n.x, y: n.y, z: n.z })),
                     targets: f => { const keep = LP, P = LAYOUT[f](); LP = keep; return items.map(n => P.get(n.id)); },
                     labels: () => { declutterLabels(); return { ...LABSTAT, keys: [...ROT.on.keys()] }; },
                     rotate: () => { ROT.force = true; stillUntil = 0; declutterLabels(); return [...ROT.on.keys()]; },
                     dots: () => D.nodes.filter(m => m.x !== undefined && nodeVisible(m) && !behindGlobe(m)).map(m => [m.id, screenOf(m)]).filter(d => d[1]),
                     // On Earth: the open space the globe is framed in, where its centre and edge fall, and the places named
                     globe: () => { if (state.form !== "earth" || !LP.R) return null; const cam = G.camera(), c = screenOf({ x: 0, y: 0, z: 0 }), rt = new THREE.Vector3().setFromMatrixColumn(cam.matrixWorld, 0).multiplyScalar(LP.R), e = screenOf(rt);
                       return { free: VO.fr, off: [VO.x, VO.y], c, r: c && e ? Math.hypot(e[0] - c[0], e[1] - c[1]) : 0, kin: state.layers.k }; },
                     places: () => PLACES.map(c => ({ id: c.id, name: c.name, n: c.its.length, text: c.lab ? c.lab.text : "", at: c.lab && c.lab.visible && c.lab.material.opacity > 0.3 && c.lab.scale.x > 0.01 ? screenOf(c.lab.position) : null })) };

    // On Earth, questions and bridge concepts start hidden: each has lines to discoveries all over the globe, which bury
    // the geography. So do kinship threads, which join discoveries that read alike wherever they were done: on a map
    // they are a web of great circles that says nothing about place. They come back on leaving, and the key turns them
    // on meanwhile.
    const setLayer = (k, on) => { state.layers[k] = on; syncPop(); if (k === "k") { const c = $("#kinOn"); if (c) c.checked = on; } };
    function setForm(f, first = false) {
      const was = state.form;
      state.form = f; saveLens();
      if (f === "earth" && (first || was !== "earth")) { earthLayers = { c: state.layers.c, q: state.layers.q, k: state.layers.k }; setLayer("c", false); setLayer("q", false); setLayer("k", false); if (!first) refresh(); }
      else if (f !== "earth" && earthLayers) { setLayer("c", earthLayers.c); setLayer("q", earthLayers.q); setLayer("k", earthLayers.k); earthLayers = null; refresh(); }
      farSide.value = f === "earth" ? 1 : 0; foldForEarth(f === "earth"); aimView();
      controls.autoRotate = orbitOn() && !state.sel;
      if (!first) clearFocus();
      G.enableNodeDrag(f === "constellation");
      if (f === "constellation") {
        LP = {}; frameTo = null;
        for (const n of D.nodes) { if (n.k === "t" || n.k === "p") { n.fx = n.fy = n.fz = 0; } else { n.fx = n.fy = n.fz = undefined; } }
        if (!first) { refit = true; G.d3ReheatSimulation(); }
      } else {
        const to = LAYOUT[f]();
        frameTo = f === "argument" ? new Map([...to].filter(([id]) => argIds.has(id) || id === "thesis" || id.startsWith("p:"))) : to; frameView(first ? 0 : 1700);
        if (first || reduce) { for (const n of D.nodes) if (to.has(n.id)) setPos(n, to.get(n.id)); if (!first) settled(); }
        else anim = { t0: performance.now(), dur: 1700, to, from: new Map(D.nodes.map(n => [n.id, { x: n.x || 0, y: n.y || 0, z: n.z || 0 }])) };
      }
      G.nodeVisibility(G.nodeVisibility());
      syncForm(); showGuides(); applyHighlight(); placeNow();
    }

    // ── links: drawn as curves whose route depends on the form ──
    const K = 16;
    const eGeo = new THREE.BufferGeometry();
    const eMat = new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false, blending: dark() ? THREE.AdditiveBlending : THREE.NormalBlending });
    const eLines = new THREE.LineSegments(eGeo, eMat); eLines.frustumCulled = false; eLines.renderOrder = -2; G.scene().add(eLines);
    const pGeo = new THREE.BufferGeometry();
    const pMat = new THREE.PointsMaterial({ map: glowTex, size: 7, vertexColors: true, transparent: true, depthWrite: false, sizeAttenuation: true, blending: dark() ? THREE.AdditiveBlending : THREE.NormalBlending });
    const pPts = new THREE.Points(pGeo, pMat); pPts.frustumCulled = false; G.scene().add(pPts);
    // On Earth a link, or a pulse on it, fades as it passes round to the far side of the globe, so the hemisphere in view
    // reads first and the far side's arcs do not tangle with it over the edge. Elsewhere farSide is 0 and nothing changes.
    const farSide = { value: 0 };
    for (const m of [eMat, pMat]) m.onBeforeCompile = sh => {
      sh.uniforms.uFar = farSide;
      sh.vertexShader = "uniform float uFar;\n" + sh.vertexShader.replace("#include <color_vertex>", `#include <color_vertex>
        #ifdef USE_COLOR_ALPHA
        { vec3 wp = (modelMatrix * vec4(position, 1.0)).xyz; float f = dot(normalize(wp), normalize(cameraPosition - wp));
          vColor.a *= mix(1.0, 0.12 + 0.88 * smoothstep(-0.32, 0.12, f), uFar); }
        #endif`);
    };
    let E = [], pulses = [];
    const ends = l => [byId.get(nid(l.source)), byId.get(nid(l.target))];
    const crossing = l => {
      const [s, t] = ends(l);
      if (l.r === "arg" || l.r === "pillar") return true;
      if (l.r === "concept") return ((s.k === "c" ? s : t).span || 1) > 1;
      if (l.r === "evidence") return true;
      return s.g !== t.g;
    };
    const edgeOK = l => state.edges === "all" || l.r === "evidence" || l.r === "arg" || l.r === "pillar" || state.hlLinks.has(l) || (state.edges === "cross") === crossing(l);
    const endColor = n => (n.k === "i" ? nodeColor(n) : n.k === "c" ? (n.span > 1 ? T.accent : T.ink3) : n.k === "t" ? T.accent : n.k === "p" ? pillarColor(n) : T.goldMark);
    const stanceColor = st => (st === "supports" ? T.rel.agree : st === "challenges" ? T.rel.tension : T.ink3);
    const edgeAlpha = l => {
      const on = state.hlLinks.has(l), d = dark();
      if (state.sel && !on) return d ? 0.03 : 0.045;
      const sp = state.form === "spiral" ? 0.45 : 1;   // on the time spiral the written links carry the picture
      if (l.r === "concept") return on ? 0.7 : (d ? 0.14 : 0.17) * sp;
      if (l.r === "evidence") return on ? 0.95 : 0.45 * (sp < 1 ? (d ? 0.4 : 0.6) : 1);
      if (l.r === "arg") return on ? 1 : l.st === "qualifies" ? 0.5 : 0.75;
      if (l.r === "pillar") return on ? 0.9 : 0.5;
      if (l.r === "kin") return on ? 0.6 : (crossing(l) ? 1.5 : 1) * (d ? 0.11 : 0.12) * (0.4 + (l.w || 0.4)) * sp;
      return on ? 1 : (d ? 0.6 : 0.7) * 0.8;
    };
    const tmpC = new THREE.Color(), tmpD = new THREE.Color();
    function rebuildLinks() {
      E = [];
      for (const l of G.graphData().links) {
        if (!linkVisible(l) || !edgeOK(l)) continue;
        const [s, t] = ends(l); if (!s || !t) continue;
        let c0, c1;
        if (l.r === "arg") { c0 = c1 = stanceColor(l.st); }
        else if (l.r === "pillar") { c0 = endColor(s); c1 = T.accent; }
        else if (state.ecol === "blend" && l.r !== "evidence") { c0 = endColor(s); c1 = endColor(t); }
        else { c0 = c1 = l.r === "concept" ? (dark() ? T.ink2 : T.ink3) : l.r === "kin" ? (dark() ? T.ink2 : T.ink3) : relColor(l.r); }
        E.push({ l, s, t, a: edgeAlpha(l), c0, c1, pts: new Float32Array(K * 3) });
      }
      const pos = new Float32Array(E.length * (K - 1) * 6), col = new Float32Array(E.length * (K - 1) * 8);
      E.forEach((e, i) => {
        tmpC.set(e.c0); tmpD.set(e.c1);
        for (let j = 0; j < K - 1; j++) for (let h = 0; h < 2; h++) {
          const f = (j + h) / (K - 1), o = ((i * (K - 1) + j) * 2 + h) * 4;
          col[o] = tmpC.r + (tmpD.r - tmpC.r) * f; col[o + 1] = tmpC.g + (tmpD.g - tmpC.g) * f; col[o + 2] = tmpC.b + (tmpD.b - tmpC.b) * f;
          col[o + 3] = e.a * (0.75 + 0.25 * Math.sin(Math.PI * f));   // a touch brighter mid-span, like a thread catching light
        }
      });
      eGeo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
      eGeo.setAttribute("color", new THREE.BufferAttribute(col, 4));
      // Pulses run along written relations (from the older discovery to the newer), faster across a contradiction.
      pulses = [];
      if (state.flow && !reduce && P().particles !== false)
        for (const e of E) {
          if (e.l.r === "concept" || e.l.r === "kin" || (state.sel && !state.hlLinks.has(e.l))) continue;
          const k = e.l.r === "contradicts" || e.l.st === "challenges" ? 2 : 1;
          for (let q = 0; q < k; q++) pulses.push({ e, ph: q / k + h01(nid(e.l.source) + nid(e.l.target)), sp: e.l.r === "contradicts" || e.l.st === "challenges" ? 0.42 : e.l.r === "evidence" || e.l.r === "pillar" ? 0.16 : 0.24 });
        }
      const pp = new Float32Array(pulses.length * 3), pc = new Float32Array(pulses.length * 4);
      pulses.forEach((u, i) => { tmpC.set(u.e.c1).lerp(new THREE.Color(0xffffff), dark() ? 0.35 : 0); pc.set([tmpC.r, tmpC.g, tmpC.b, Math.min(1, u.e.a * 1.6 + 0.25)], i * 4); });
      pGeo.setAttribute("position", new THREE.BufferAttribute(pp, 3));
      pGeo.setAttribute("color", new THREE.BufferAttribute(pc, 4));
      pPts.visible = pulses.length > 0;
      layoutLinks();
    }
    const up = new THREE.Vector3(0, 1, 0);
    function ctrlPoint(a, b, e) {
      const m = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, z: (a.z + b.z) / 2 }, r = e.l.r;
      const cross = e.s.k === "i" && e.t.k === "i" && e.s.g !== e.t.g, plain = r === "concept" || r === "evidence";
      switch (state.form) {
        case "torus":
          if (plain) return m;
          return cross ? { x: m.x * 0.1, y: m.y * 0.3, z: m.z * 0.1 } : { x: m.x * 1.1, y: m.y * 1.25, z: m.z * 1.1 };
        case "sphere": {
          if (plain) return m;
          if (cross) return { x: m.x * 0.5, y: m.y * 0.5, z: m.z * 0.5 };   // chords cut deep through the bulk
          const L = Math.hypot(m.x, m.y, m.z) || 1, k = (LP.S * 1.06) / L;  // within a domain: hug the surface
          return { x: m.x * k, y: m.y * k, z: m.z * k };
        }
        case "spiral":
          if (plain) return m;
          if (r === "kin") return cross ? { x: m.x * 0.3, y: m.y, z: m.z * 0.3 } : { x: m.x * 1.15, y: m.y, z: m.z * 1.15 };
          // a written link arcs outward off the strands, the longer the higher, so the few real ones stand apart
          { const L = Math.hypot(m.x, m.z) || 1, out = (LP.Rc * 1.25 + Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z) * 0.35) / L;
            return { x: m.x * out, y: m.y, z: m.z * out }; }
        case "argument":
          return e.l.r === "arg" ? { x: m.x, y: m.y + 18, z: m.z } : m;
        case "field":
          if (plain) return m;
          return { x: m.x, y: m.y + Math.hypot(a.x - b.x, a.z - b.z) * 0.25, z: m.z };   // arcs over the field
        case "earth":
          return m;   // only links to the ring of unplaced discoveries get here: the rest follow great circles (globeArc)
        default: {
          if (r !== "analogy") return m;
          const d = new THREE.Vector3(b.x - a.x, b.y - a.y, b.z - a.z), p = d.clone().cross(up).normalize().multiplyScalar(d.length() * 0.22);
          return { x: m.x + p.x, y: m.y + p.y, z: m.z + p.z };
        }
      }
    }
    function layoutLinks() {
      const attr = eGeo.getAttribute("position"); if (!attr) return;
      const pos = attr.array;
      E.forEach((e, i) => {
        const a = { x: e.s.x || 0, y: e.s.y || 0, z: e.s.z || 0 }, b = { x: e.t.x || 0, y: e.t.y || 0, z: e.t.z || 0 }, P3 = e.pts;
        if (state.form === "earth" && LP.R && !LP.off.has(e.s.id) && !LP.off.has(e.t.id)) {
          const r = e.l.r;
          globeArc(a, b, r === "concept" || r === "evidence" ? 0.02 : r === "kin" ? 0.05 : 0.22, P3);
          for (let j = 0; j < K - 1; j++) { const o = (i * (K - 1) + j) * 6; pos.set(P3.subarray(j * 3, j * 3 + 6), o); }
          return;
        }
        const c = ctrlPoint(a, b, e);
        for (let j = 0; j < K; j++) {
          const f = j / (K - 1), u = 1 - f;
          P3[j * 3] = u * u * a.x + 2 * u * f * c.x + f * f * b.x;
          P3[j * 3 + 1] = u * u * a.y + 2 * u * f * c.y + f * f * b.y;
          P3[j * 3 + 2] = u * u * a.z + 2 * u * f * c.z + f * f * b.z;
        }
        for (let j = 0; j < K - 1; j++) { const o = (i * (K - 1) + j) * 6; pos.set(P3.subarray(j * 3, j * 3 + 6), o); }
      });
      attr.needsUpdate = true;
      eGeo.computeBoundingSphere();
    }
    function movePulses(t) {
      const attr = pGeo.getAttribute("position"); if (!attr) return;
      const pp = attr.array;
      pulses.forEach((u, i) => {
        const f = (t * u.sp + u.ph) % 1, x = f * (K - 1), j = Math.min(K - 2, Math.floor(x)), w = x - j, P3 = u.e.pts;
        for (let d = 0; d < 3; d++) pp[i * 3 + d] = P3[j * 3 + d] + (P3[j * 3 + 3 + d] - P3[j * 3 + d]) * w;
      });
      attr.needsUpdate = true;
    }

    // Anything drawn on the map that can be chosen carries what it stands for (see "picking" below).
    const pickTag = (o, pick) => { o.userData.pick = pick; o.traverse?.(c => (c.userData.pick = pick)); return o; };

    // ── guides: the faint scaffolding of each form ─────────────
    const guides = new THREE.Group(); G.scene().add(guides);
    const ringArc = (rad, a0, a1, color, y = 0) => {
      const m = new THREE.Mesh(new THREE.TorusGeometry(rad, 0.9, 6, 72, a1 - a0), new THREE.MeshBasicMaterial({ color, transparent: true, opacity: dark() ? 0.75 : 0.9 }));
      m.rotation.x = Math.PI / 2; const g = new THREE.Group(); g.rotation.y = -a0; g.position.y = y; g.add(m); return g;
    };
    const faint = () => new THREE.MeshBasicMaterial({ color: T.ink3, wireframe: true, transparent: true, opacity: dark() ? 0.035 : 0.05, depthWrite: false });
    function showGuides() {
      for (const o of guides.children.slice()) { guides.remove(o); o.traverse(x => { x.geometry?.dispose(); x.material?.map?.dispose?.(); x.material?.uniforms?.map?.value?.dispose?.(); x.material?.dispose?.(); }); }
      stems = feet = halos = SHELLS = null; for (const c of PLACES) c.lab = null;
      if (state.form === "constellation" || (!state.surf && state.form !== "earth")) return;   // the globe is content, not a guide
      const live = i => byTopic[i].length > 0;
      if (state.form === "torus") {
        const m = new THREE.Mesh(new THREE.TorusGeometry(LP.R, LP.r, 10, 72), faint()); m.rotation.x = Math.PI / 2; guides.add(m);
        sectors.forEach((s, i) => live(i) && guides.add(pickTag(ringArc(LP.R + LP.r + 8, s.a0, s.a1, topicColor(i)), { k: "topic", g: i })));
      } else if (state.form === "sphere") {
        guides.add(new THREE.Mesh(new THREE.SphereGeometry(LP.S, 24, 12), faint()));
        sectors.forEach((s, i) => live(i) && guides.add(pickTag(ringArc(LP.S + 8, s.a0, s.a1, topicColor(i)), { k: "topic", g: i })));
      } else if (state.form === "spiral") {
        const axis = new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(0, -LP.H / 2, 0), new THREE.Vector3(0, LP.H / 2, 0)]);
        guides.add(new THREE.Line(axis, new THREE.LineBasicMaterial({ color: T.ink3, transparent: true, opacity: 0.35 })));
        sectors.forEach((s, i) => {
          if (!live(i)) return;
          const Q = 160, pts = []; for (let q = 0; q <= Q; q++) { const f = q / Q, a = s.mid + LP.TW * f; pts.push(new THREE.Vector3(LP.Rc * Math.cos(a), -LP.H / 2 + f * LP.H, LP.Rc * Math.sin(a))); }
          guides.add(pickTag(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color: topicColor(i), transparent: true, opacity: dark() ? 0.35 : 0.5 })), { k: "topic", g: i }));
          guides.add(strandTube(i, pts));
        });
        dayRings();
      } else if (state.form === "argument") {
        const ring = new THREE.Mesh(new THREE.TorusGeometry(LP.Rp, 0.5, 6, 96), new THREE.MeshBasicMaterial({ color: T.ink3, transparent: true, opacity: dark() ? 0.3 : 0.4 }));
        ring.rotation.x = Math.PI / 2; ring.position.y = 40; guides.add(ring);
        const disc = new THREE.Mesh(new THREE.RingGeometry(LP.Rp * 1.05, LP.Rp * 2.05, 72, 1), new THREE.MeshBasicMaterial({ color: T.ink3, transparent: true, opacity: dark() ? 0.025 : 0.04, side: THREE.DoubleSide, depthWrite: false }));
        disc.rotation.x = -Math.PI / 2; disc.position.y = -206; guides.add(disc);
      } else if (state.form === "field") {
        const g = new THREE.GridHelper(LP.W * 2.2, 22, T.ink3, T.ink3); g.position.y = -LP.H / 2 - 6;
        g.material.transparent = true; g.material.opacity = dark() ? 0.08 : 0.12; g.material.depthWrite = false; guides.add(g);
        timeTicks(LP.H, 0, { x: -LP.W * 1.12, z: -LP.W * 1.12 }, 1);
      } else if (state.form === "earth") {
        if (!EARTH) {
          earthAsk = earthAsk || fetch("/earth.json").then(r => r.json()).then(j => { EARTH = j; if (state.form === "earth") showGuides(); }).catch(() => (earthAsk = null));
          return;
        }
        drawGlobe();
      }
    }
    // ── the globe ──────────────────────────────────────────────
    // Land and sea are painted once into a texture (longitude across, latitude down), the sea a shade deeper along every
    // coast, as on a printed atlas. The sphere is lit softly from the upper left and shades toward its edge so it reads as
    // round, inside a thin band of air; borders and the graticule are drawn as lines just above it, sharp at any zoom.
    let stems = null, feet = null, halos = null, SHELLS = null;
    const GLOBE = () => dark()
      ? { sea: "#0b1424", land: "#223049", halo: "#15243c", rim: "#4a76bd", rimA: 0.5, lit: [0.74, 0.4], line: 0.3, grat: 0.06, air: "#4f82d6", airA: 0.4 }
      : { sea: "#d3dfeb", land: "#f8f6f1", halo: "#bccde0", rim: "#8aa0bb", rimA: 0.36, lit: [0.88, 0.16], line: 0.38, grat: 0.1, air: "#9ab6d6", airA: 0.36 };
    const MONO = "ui-monospace, 'JetBrains Mono', 'SF Mono', Menlo, monospace";
    let dotTex = null;
    const dotMap = () => {
      if (dotTex) return dotTex;
      const c = document.createElement("canvas"); c.width = c.height = 32; const g = c.getContext("2d");
      g.fillStyle = "#fff"; g.beginPath(); g.arc(16, 16, 13, 0, TAU); g.fill();
      return (dotTex = new THREE.CanvasTexture(c));
    };
    function drawGlobe() {
      const R = LP.R, C = GLOBE(), W = 2048, H = 1024, cv = document.createElement("canvas"), g2 = cv.getContext("2d");
      cv.width = W; cv.height = H;
      const land = () => {
        for (const L of EARTH.lines) {
          g2.beginPath();
          for (let i = 0; i + 1 < L.length; i += 2) g2[i ? "lineTo" : "moveTo"]((L[i] + 180) / 360 * W, (90 - L[i + 1]) / 180 * H);
          g2.closePath(); g2.fill();
        }
      };
      g2.fillStyle = C.sea; g2.fillRect(0, 0, W, H);
      // the coastal shade: the land drawn once casting a soft shadow on the sea, then again over it, so none lies on land
      g2.fillStyle = C.land; g2.shadowColor = C.halo; g2.shadowBlur = 14; land();
      g2.shadowColor = "rgba(0,0,0,0)"; g2.shadowBlur = 0; land();
      // colours are managed like the rest of the scene (decoded from sRGB, encoded for wherever it is drawn: the screen,
      // or the glow pass in dark mode), so the globe matches the page in both themes
      const tex = new THREE.CanvasTexture(cv); tex.anisotropy = 4; tex.colorSpace = THREE.SRGBColorSpace;
      const VS = "varying vec2 vUv; varying vec3 vN; varying vec3 vV; void main() { vUv = uv; vec4 mv = modelViewMatrix * vec4(position, 1.0); vN = normalize(normalMatrix * normal); vV = normalize(-mv.xyz); gl_Position = projectionMatrix * mv; }";
      const sphere = new THREE.Mesh(new THREE.SphereGeometry(R, 96, 64), new THREE.ShaderMaterial({
        uniforms: { map: { value: tex }, rim: { value: new THREE.Color(C.rim) }, rimA: { value: C.rimA }, lit: { value: new THREE.Vector2(C.lit[0], C.lit[1]) } },
        vertexShader: VS,
        // a soft key light from the upper left of the view, then the edge shading
        fragmentShader: "uniform sampler2D map; uniform vec3 rim; uniform float rimA; uniform vec2 lit; varying vec2 vUv; varying vec3 vN; varying vec3 vV;\nvoid main() { vec3 n = normalize(vN); vec3 c = texture2D(map, vUv).rgb * min(1.0, lit.x + lit.y * max(dot(n, normalize(vec3(-0.45, 0.55, 0.7))), 0.0)); float f = pow(1.0 - max(dot(n, normalize(vV)), 0.0), 2.2); gl_FragColor = vec4(mix(c, rim, f * rimA), 1.0);\n#include <colorspace_fragment>\n}",
      }));
      sphere.rotation.y = -(LP.lon0 + 90) * deg; sphere.renderOrder = -1; guides.add(sphere);
      // the air: the inside of a slightly larger sphere, brightest just off the globe's edge and gone by its own
      const air = new THREE.Mesh(new THREE.SphereGeometry(R * 1.05, 72, 48), new THREE.ShaderMaterial({
        uniforms: { c: { value: new THREE.Color(C.air) }, a: { value: C.airA } }, side: THREE.BackSide, transparent: true, depthWrite: false,
        blending: dark() ? THREE.AdditiveBlending : THREE.NormalBlending,
        vertexShader: VS,
        fragmentShader: "uniform vec3 c; uniform float a; varying vec2 vUv; varying vec3 vN; varying vec3 vV;\nvoid main() { float k = smoothstep(0.0, 0.3, -dot(normalize(vN), normalize(vV))); gl_FragColor = vec4(c, a * k * k);\n#include <colorspace_fragment>\n}",
      }));
      air.renderOrder = -1; guides.add(air);
      // borders, with long straight runs bent to follow the surface; the cuts along the date line and the pole are not borders
      const seg = [], lift = R * 1.002, push = (lo, la) => { const p = onGlobe(lo, la, lift); seg.push(p.x, p.y, p.z); };
      for (const L of EARTH.lines) for (let i = 0; i + 3 < L.length; i += 2) {
        const [lo1, la1, lo2, la2] = [L[i], L[i + 1], L[i + 2], L[i + 3]];
        if ((Math.abs(lo1) > 179.5 && Math.abs(lo2) > 179.5) || (la1 < -89 && la2 < -89)) continue;
        const n = Math.max(1, Math.ceil(Math.hypot(lo2 - lo1, la2 - la1) / 2));
        for (let q = 0; q < n; q++) { push(lo1 + (lo2 - lo1) * q / n, la1 + (la2 - la1) * q / n); push(lo1 + (lo2 - lo1) * (q + 1) / n, la1 + (la2 - la1) * (q + 1) / n); }
      }
      const bg = new THREE.BufferGeometry(); bg.setAttribute("position", new THREE.Float32BufferAttribute(seg, 3));
      guides.add(new THREE.LineSegments(bg, new THREE.LineBasicMaterial({ color: T.ink3, transparent: true, opacity: C.line, depthWrite: false })));
      // the graticule: meridians and parallels every 30 degrees, the equator a little stronger
      const gr = [], eq = [], line = (arr, f) => { let prev = null; for (let q = 0; q <= 120; q++) { const p = f(q / 120); if (prev) arr.push(prev.x, prev.y, prev.z, p.x, p.y, p.z); prev = p; } };
      for (let lo = -180; lo < 180; lo += 30) line(gr, t => onGlobe(lo, -80 + 160 * t, R * 1.001));
      for (const la of [-60, -30, 30, 60]) line(gr, t => onGlobe(-180 + 360 * t, la, R * 1.001));
      line(eq, t => onGlobe(-180 + 360 * t, 0, R * 1.001));
      for (const [arr, op] of [[gr, C.grat], [eq, C.grat * 2]]) {
        const gg = new THREE.BufferGeometry(); gg.setAttribute("position", new THREE.Float32BufferAttribute(arr, 3));
        guides.add(new THREE.LineSegments(gg, new THREE.LineBasicMaterial({ color: T.ink3, transparent: true, opacity: op, depthWrite: false })));
      }
      // pins: from the ground under each placed discovery up to it, kept in step with the nodes (see layoutStems);
      // solid where the place is located, dashed where it is only an estimate or a country
      const pin = (dash) => {
        const sg = new THREE.BufferGeometry(); sg.setAttribute("position", new THREE.BufferAttribute(new Float32Array(items.length * 6), 3));
        const m = dash ? new THREE.LineDashedMaterial({ color: T.ink3, dashSize: 2.2, gapSize: 2.2, transparent: true, opacity: dark() ? 0.55 : 0.65, depthWrite: false })
                       : new THREE.LineBasicMaterial({ color: T.ink3, transparent: true, opacity: dark() ? 0.4 : 0.5, depthWrite: false });
        const o = new THREE.LineSegments(sg, m); o.frustumCulled = false; guides.add(o); return o;
      };
      stems = [pin(false), pin(true)];
      // Where a located pin meets the ground, a small dot. An approximate or country-level one gets instead a dotted ring
      // round the place it was put, as wide as the guess may be off (wider for a country), so an estimate never reads as
      // a fix. Both fade with their discovery (the timeline, the filters, a selection elsewhere).
      const fg = new THREE.BufferGeometry(), fc = new Float32Array(items.length * 4), ink = new THREE.Color(T.ink2);
      for (let i = 0; i < items.length; i++) fc.set([ink.r, ink.g, ink.b, 0], i * 4);
      fg.setAttribute("position", new THREE.BufferAttribute(new Float32Array(items.length * 3), 3)); fg.setAttribute("color", new THREE.BufferAttribute(fc, 4));
      feet = new THREE.Points(fg, new THREE.PointsMaterial({ size: 3.4, sizeAttenuation: false, map: dotMap(), vertexColors: true, transparent: true, opacity: dark() ? 0.8 : 0.75, depthWrite: false }));
      feet.frustumCulled = false; guides.add(feet);
      const aprx = items.filter(n => n.geo && !geoExact(n));
      if (aprx.length) {
        const SEG = 18, hp = new Float32Array(aprx.length * SEG * 6), hc = new Float32Array(aprx.length * SEG * 8), c3 = new THREE.Color(T.ink3);
        aprx.forEach((n, i) => {
          const rho = (n.geo[5] === "approximate" ? 2.2 : 4.4) * deg, la = n.geo[1] * deg, lo = n.geo[0];
          const at = j => {   // the point at bearing j/SEG of a full turn, rho away on the sphere
            const b = j / SEG * TAU, f = Math.asin(Math.sin(la) * Math.cos(rho) + Math.cos(la) * Math.sin(rho) * Math.cos(b));
            const l = lo + Math.atan2(Math.sin(b) * Math.sin(rho) * Math.cos(la), Math.cos(rho) - Math.sin(la) * Math.sin(f)) / deg;
            return onGlobe(l, f / deg, R * 1.003);
          };
          for (let j = 0; j < SEG; j++) {   // every other half-step drawn: a dotted ring
            const p = at(j), q = at(j + 0.5), o = (i * SEG + j) * 6;
            hp.set([p.x, p.y, p.z, q.x, q.y, q.z], o);
            for (let h = 0; h < 2; h++) hc.set([c3.r, c3.g, c3.b, 0], (i * SEG + j) * 8 + h * 4);
          }
        });
        const hg = new THREE.BufferGeometry(); hg.setAttribute("position", new THREE.BufferAttribute(hp, 3)); hg.setAttribute("color", new THREE.BufferAttribute(hc, 4));
        const o = new THREE.LineSegments(hg, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false }));
        o.frustumCulled = false; guides.add(o);
        halos = { o, its: aprx, seg: SEG, a: new Float32Array(aprx.length).fill(-1) };
      }
      layoutStems();
      // the ring of discoveries with no place yet, and how many wait there
      const nOff = items.filter(n => !n.geo).length;
      if (nOff) {
        const ring = []; for (let q = 0; q <= 96; q++) { const a = q / 96 * TAU; ring.push(new THREE.Vector3(R * 0.56 * Math.cos(a), -R * 1.175, R * 0.56 * Math.sin(a))); }
        guides.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(ring), new THREE.LineBasicMaterial({ color: T.ink3, transparent: true, opacity: 0.35, depthWrite: false })));
        const s = new SpriteText(`${nOff} not yet placed`, 6, T.ink3); s.material.depthWrite = false; s.position.set(0, -R * 1.175 - 12, R * 0.56 + 4); guides.add(s);
      }
      // the busiest places, named on the ground just south of where their pins stand (see placePlaces)
      PLACES.forEach((c, i) => {
        // a halo in the map's own colour, as an atlas does, and drawn after the pins, so a crowded city keeps its name legible
        const s = new SpriteText("", 3, T.ink2); s.fontFace = "Inter, 'SF Pro Text', system-ui, sans-serif"; s.fontWeight = "600";
        s.strokeWidth = 0.9; s.strokeColor = T.mapbg; s.renderOrder = 5;
        s.material.depthWrite = false; s.material.depthTest = false; s.material.opacity = 0.92; s.visible = false;
        const p = onGlobe(c.lo, c.la - 2.4, R * 1.004); s.position.set(p.x, p.y, p.z); s.__geo = p; c.lab = s;
        guides.add(pickTag(s, { k: "place", i }));
      });
      placePlaces();
      timeShells();
    }
    function layoutStems() {
      const A = stems.map(o => o.geometry.getAttribute("position")), F = feet.geometry.getAttribute("position").array, FC = feet.geometry.getAttribute("color");
      const fade = n => !state.sel || state.hl.has(n.id) ? 1 : 0.22;
      items.forEach((n, i) => {
        const o = i * 6, w = geoExact(n) ? 0 : 1;
        A[1 - w].array.fill(0, o, o + 6);
        const v = A[w].array;
        if (!n.geo || n.x === undefined || !live(n)) { v.fill(0, o, o + 6); FC.array[i * 4 + 3] = 0; return; }
        const L = Math.hypot(n.x, n.y, n.z) || 1, k = LP.R * 1.002 / L;
        v[o] = n.x * k; v[o + 1] = n.y * k; v[o + 2] = n.z * k; v[o + 3] = n.x; v[o + 4] = n.y; v[o + 5] = n.z;
        F[i * 3] = v[o]; F[i * 3 + 1] = v[o + 1]; F[i * 3 + 2] = v[o + 2]; FC.array[i * 4 + 3] = w ? 0 : fade(n);
      });
      A.forEach(a => (a.needsUpdate = true));
      feet.geometry.getAttribute("position").needsUpdate = FC.needsUpdate = true;
      stems[1].computeLineDistances();
      if (halos) {
        const C = halos.o.geometry.getAttribute("color"); let ch = false;
        halos.its.forEach((n, i) => {
          const a = live(n) && n.x !== undefined ? (dark() ? 0.5 : 0.6) * fade(n) : 0;
          if (a === halos.a[i]) return;
          halos.a[i] = a; ch = true;
          for (let j = 0; j < halos.seg * 2; j++) C.array[(i * halos.seg * 2 + j) * 4 + 3] = a;
        });
        if (ch) C.needsUpdate = true;
      }
    }
    // Time on the globe: a pin's height is when its discovery arrived. Faint dated rings round the globe's edge give the
    // scale, where the pins seen side-on stand against them; the accent ring is the moment the timeline points to, and
    // moves as it is dragged or replayed. Each ring follows the outline of the shell at its height as the camera sees it.
    function timeShells() {
      const circ = new Float32Array(129 * 3);
      for (let q = 0; q <= 128; q++) { const a = q / 128 * TAU; circ[q * 3] = Math.cos(a); circ[q * 3 + 1] = Math.sin(a); }
      const ring = (q, color, op, dash, text, pick) => {
        const g = new THREE.Group(), geo = new THREE.BufferGeometry(); geo.setAttribute("position", new THREE.BufferAttribute(circ.slice(), 3));
        const line = new THREE.Line(geo, dash ? new THREE.LineDashedMaterial({ color, transparent: true, opacity: op, dashSize: 0.016, gapSize: 0.026, depthWrite: false })
                                              : new THREE.LineBasicMaterial({ color, transparent: true, opacity: op, depthWrite: false }));
        if (dash) line.computeLineDistances();
        line.frustumCulled = false;
        const lab = new SpriteText(text, 3.3, color); lab.fontFace = MONO; lab.material.depthWrite = false; lab.material.depthTest = false; lab.material.opacity = 0.9;
        g.add(line, pickTag(lab, pick)); guides.add(g);
        return { g, line, lab, q };
      };
      const rings = [0, 0.5, 1].map(q => { const n = items[Math.round(q * nRank)]; return n && ring(q, T.ink3, dark() ? 0.34 : 0.45, true, short(n.d), { k: "day", i: DAYS.indexOf(dayOf(n.rank)) }); }).filter(Boolean);
      const now = ring(1, T.accent, dark() ? 0.6 : 0.5, false, "", { k: "now" }); now.lab.fontWeight = "600";
      SHELLS = { rings, now };
      placeShells();
    }
    const _sv = new THREE.Vector3();
    function placeShells() {
      if (!SHELLS || state.form !== "earth" || !LP.R) return;
      const cam = G.camera().position, d = cam.length() || 1, k1 = Math.max(1, Math.min(items.length, state.upto)), nn = items[k1 - 1], now = SHELLS.now;
      now.q = tfrac(nn);
      const txt = k1 === items.length ? `${short(nn.d)} · now` : short(nn.d);
      if (now.lab.text !== txt) now.lab.text = txt;
      _sv.copy(cam).divideScalar(d);
      for (const s of [...SHELLS.rings, now]) {
        const r = LP.R * (1 + LP.A0 + LP.A1 * s.q), k = Math.min(0.995, r / d), rs = r * Math.sqrt(1 - k * k);
        s.g.position.copy(_sv).multiplyScalar(r * k); s.g.lookAt(cam); s.line.scale.set(rs, rs, 1);
        // dated at the top, each just above its ring (by its drawn height: the labeller may have enlarged it to stay readable)
        const h = (s.lab.__bh || s.lab.scale.y) * Math.max(1, s.lab.__m || 1);
        s.lab.position.set(0, rs + h * 0.62 + 0.8, 0);
        if (s !== now) s.g.visible = Math.abs(s.q - now.q) > 0.08;   // the moment's own ring stands for it
      }
    }
    // Places named on the ground: the busiest in view, more of them the closer the camera, each with how many of its
    // discoveries the timeline and filters leave.
    function placePlaces() {
      if (state.form !== "earth" || !PLACES.length || !PLACES[0].lab) return;
      const d = G.camera().position.length() || 1, z = (VO.fit || d) / d;
      const N = Math.round(Math.max(2, Math.min(30, (el.clientWidth < 700 ? 2.5 : 4.5) * z * z)));
      const cnt = PLACES.map(c => c.its.filter(m => live(m)).length);
      const top = new Set(PLACES.map((c, i) => i).filter(i => cnt[i] >= 2 && !behindGlobe(PLACES[i].lab.__geo)).sort((a, b) => cnt[b] - cnt[a] || a - b).slice(0, N));
      PLACES.forEach((c, i) => {
        const on = top.has(i) && (!state.sel || PLACES[i].its.some(m => state.hl.has(m.id)));
        c.lab.visible = on;
        const txt = `${clip(c.name, 24)} · ${cnt[i]}`; if (on && c.lab.text !== txt) c.lab.text = txt;
      });
    }
    const yAt = r => -LP.H / 2 + wfrac(r) * LP.H;
    // A strand is as wide as its domain was busy that day, so what is prevalent shows at a glance. Drawn faint and
    // behind the dots, and not picked: the thin line along its middle is what a click on the strand finds.
    const STRAND_BIG = Math.max(1, ...DAYS.flatMap(x => Object.values(x.by)));
    function strandTube(g, pts) {
      const Q = pts.length - 1, RS = 8, curve = new THREE.CatmullRomCurve3(pts);
      const geo = new THREE.TubeGeometry(curve, Q, 1, RS, false), pos = geo.attributes.position, rmax = LP.Rc * 0.075, rmin = 0.5;
      const c = new THREE.Vector3(), v = new THREE.Vector3();
      for (let j = 0; j <= Q; j++) {
        const f = j / Q, x = DAYS[dayAtF(f)], k = Math.sqrt((x?.by[g] || 0) / STRAND_BIG), r = x?.by[g] ? rmin + (rmax - rmin) * k : 0.15;
        curve.getPointAt(f, c);
        for (let q = 0; q <= RS; q++) { const o = j * (RS + 1) + q; v.fromBufferAttribute(pos, o).sub(c).multiplyScalar(r).add(c); pos.setXYZ(o, v.x, v.y, v.z); }
      }
      pos.needsUpdate = true; geo.computeBoundingSphere();
      const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: topicColor(g), transparent: true, opacity: dark() ? 0.16 : 0.2, depthWrite: false }));
      m.renderOrder = -3; m.userData.strand = g; return m;
    }
    // Each day is a ring where its band starts. The recent days are each labelled with their count; the older,
    // squeezed days are grouped into weeks, labelled once each, with a faint ribbon across the week.
    const dateSpan = (a, b) => { if (a === b) return short(a);
      try { return new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", ...(multiYear ? { year: "2-digit" } : {}), timeZone: "UTC" })
        .formatRange(new Date(a + "T00:00:00Z"), new Date(b + "T00:00:00Z")).replace(/\s*[–-]\s*/, "–"); } catch { return `${short(a)}–${short(b)}`; } };
    function dayRings() {
      const R = LP.Rc * 1.45, big = Math.max(...DAYS.map(x => x.n), 1), lh = Math.max(4, LP.H / 50);
      const ring = (y, op, pick) => {
        const pts = []; for (let q = 0; q <= 96; q++) { const a = (q / 96) * TAU; pts.push(new THREE.Vector3(R * Math.cos(a), y, R * Math.sin(a))); }
        return pickTag(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color: T.ink3, transparent: true, opacity: op, depthWrite: false })), pick);
      };
      const label = (txt, y, pick, op = 0.85, h = lh) => {
        const s = new SpriteText(txt, h, T.ink2); s.fontFace = "ui-monospace, 'JetBrains Mono', 'SF Mono', Menlo, monospace"; s.material.depthWrite = false; s.material.opacity = op;
        s.position.set(R + LP.H / 9, y + 3, 0); guides.add(pickTag(s, pick)); return s;
      };
      const yb = i => -LP.H / 2 + WARP.bands[i][0] * LP.H;
      DAYS.forEach((x, i) => {
        const old = i < WARP.r0, y = yb(i);
        guides.add(ring(y, old ? (dark() ? 0.06 : 0.09) + 0.1 * (x.n / big) : (dark() ? 0.12 : 0.18) + 0.25 * (x.n / big), { k: "day", i }));
        if (!old) label(`${short(x.d)}  ·  ${x.n}`, y, { k: "day", i });
      });
      // the older weeks: a ribbon from the week's first day to the next week, and one label for the week; a stub of
      // fewer than three days left at the end joins the week before it
      const weeks = []; for (let i0 = 0; i0 < WARP.r0; i0 += 7) weeks.push([i0, Math.min(WARP.r0, i0 + 7)]);
      if (weeks.length > 1 && weeks[weeks.length - 1][1] - weeks[weeks.length - 1][0] < 3) weeks[weeks.length - 2][1] = weeks.pop()[1];
      weeks.forEach(([i0, i1], w) => {
        const y0 = yb(i0), y1 = i1 < DAYS.length ? yb(i1) : LP.H / 2, n = DAYS.slice(i0, i1).reduce((t, x) => t + x.n, 0);
        const band = new THREE.Mesh(new THREE.CylinderGeometry(R, R, Math.max(0.5, y1 - y0), 72, 1, true),
          new THREE.MeshBasicMaterial({ color: T.ink3, transparent: true, opacity: w % 2 ? 0 : dark() ? 0.03 : 0.035, side: THREE.DoubleSide, depthWrite: false }));
        band.position.y = (y0 + y1) / 2; band.renderOrder = -4; guides.add(band);
        guides.add(ring(y0, dark() ? 0.22 : 0.3, { k: "day", i: i0 }));
        label(`${dateSpan(DAYS[i0].d, DAYS[i1 - 1].d)}  ·  ${n}`, y0, { k: "day", i: i0 }, 0.7, lh * 0.85);
      });
    }
    // The present moment on the spiral: a disc at the height the timeline points to, with its date.
    const nowG = new THREE.Group(); G.scene().add(nowG);
    let nowDisc = null, nowEdge = null, nowLab = null;
    function placeNow() {
      const on = state.form === "spiral" && state.surf && LP.H;
      nowG.visible = !!on; if (!on) { drawHubs(); return; }
      const R = LP.Rc * 1.45;
      if (!nowDisc || nowDisc.userData.R !== R) {
        for (const o of nowG.children.slice()) { nowG.remove(o); o.geometry?.dispose(); o.material?.dispose?.(); }
        nowDisc = new THREE.Mesh(new THREE.CircleGeometry(R, 72), new THREE.MeshBasicMaterial({ color: T.accent, transparent: true, opacity: dark() ? 0.07 : 0.06, side: THREE.DoubleSide, depthWrite: false }));
        nowDisc.rotation.x = -Math.PI / 2; nowDisc.userData.R = R;
        nowEdge = new THREE.Mesh(new THREE.TorusGeometry(R, 0.7, 6, 96), new THREE.MeshBasicMaterial({ color: T.accent, transparent: true, opacity: 0.75 }));
        nowEdge.rotation.x = Math.PI / 2;
        nowLab = new SpriteText("", Math.max(6, LP.H / 42), T.accent); nowLab.fontWeight = "600"; nowLab.material.depthWrite = false;
        nowLab.position.set(-(R + LP.H / 8), 6, 0);
        nowG.add(nowDisc, pickTag(nowEdge, { k: "now" }), pickTag(nowLab, { k: "now" }));
      }
      const k = Math.max(1, Math.min(items.length, state.upto)), n = items[k - 1];
      nowG.position.y = yAt(k - 1) + 1.5;
      nowLab.text = k === items.length ? `${short(n.d)} · now` : short(n.d);
      drawHubs();
    }
    // ── emerging hubs: stems beside the spiral that thicken as discoveries gather to an idea, a circle or a person ──
    const HUBS = (D.hubs || []).map(h => ({ ...h, its: h.m.map(id => byId.get(id)).filter(Boolean).sort((a, b) => a.rank - b.rank) })).filter(h => h.its.length >= 2);
    const hubG = new THREE.Group(); G.scene().add(hubG);
    const HUBKIND = { concept: "idea", circle: "circle of researchers", person: "researcher" };
    // Hub labels that the camera has turned into each other slide apart on screen, or fade until there is room.
    const HUBLAB = [], _v = new THREE.Vector3();
    let TBOX = [];
    // Labels a few at a time (the default, "hubs"): the most important and most relevant first (an emerging hub, a
    // domain, the thesis, new arrivals, what a selection lights up), each held long enough to read, then giving its
    // place to the one that has waited longest for its weight, so names never crowd out what can be chosen. Nothing is
    // swapped while the visitor points, drags or zooms, and with reduced motion the set holds still. "All that fit"
    // places every label that has room, as before.
    const ROT = { on: new Map(), seen: new Map(), next: 0, t0: performance.now(), fill: true, sel: undefined, form: undefined, force: false };
    const ROT_HOLD = 14000, MISS_MS = 1500;   // how long a label is shown; how long one that lost its room keeps its turn
    let stillUntil = 0;
    for (const ev of ["pointermove", "pointerdown", "wheel", "touchstart"]) el.addEventListener(ev, () => (stillUntil = performance.now() + 2500), { passive: true });
    const rotating = () => P().labels !== "all" && P().labels !== "none";
    const rotBudget = () => { const W = el.clientWidth; return W >= 1100 ? 6 : W >= 700 ? 5 : 3; };
    // The panels over the map: a label under one cannot be read, so none is placed there, and none runs off the edge.
    const HUD = "header.top, #ticker, #today, #inspector, .dock, #mapLegend, #slicePop";
    let HUDBOX = [], hudAt = 0;
    const hudBoxes = () => {
      if (performance.now() - hudAt < 500) return;   // panels move only when opened, folded or resized
      hudAt = performance.now();
      const er = el.getBoundingClientRect();
      HUDBOX = [...document.querySelectorAll(HUD)].filter(p => !p.hidden).map(p => p.getBoundingClientRect())
        .filter(r => r.width && r.height).map(r => [r.left - er.left, r.top - er.top, r.right - er.left, r.bottom - er.top]);
    };
    const onCanvas = b => b[0] >= 0 && b[1] >= 0 && b[2] <= el.clientWidth && b[3] <= el.clientHeight;
    function declutterHubs(snap) {
      if (!hubG.visible || !HUBLAB.length) return;
      const cam = G.camera(), W = el.clientWidth, H = el.clientHeight, k = H / (2 * Math.tan(cam.fov * Math.PI / 360));
      const box = (L, dy) => {
        _v.set(L.x, L.y + dy, L.z); const d = _v.distanceTo(cam.position); _v.project(cam);
        if (_v.z > 1) return null;
        const px = k / d, w = L.lab.scale.x * px / 2 + 4, h = L.lab.scale.y * px / 2 + 2, cx = (_v.x + 1) * W / 2, cy = (1 - _v.y) * H / 2;
        return [cx - w, cy - h, cx + w, cy + h];
      };
      const hit = (a, b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
      // Drawn at least 11 px tall wherever the camera is, like every other label.
      for (const L of HUBLAB) {
        labelBase(L.lab); _v.set(L.x, L.y, L.z);
        const m = Math.min(3, Math.max(1, 11 / Math.max(1e-6, L.lab.__bh * k / _v.distanceTo(cam.position))));
        if (Math.abs(L.lab.scale.y - L.lab.__bh * m) > 1e-9) { L.lab.scale.set(L.lab.__bw * m, L.lab.__bh * m, 1); L.lab.__m = m; }
      }
      // Domain names come first: a hub's label steps around them.
      const placed = TBOX.concat(HUDBOX);
      const free = b => onCanvas(b) && !placed.some(p => hit(p, b));
      for (const L of HUBLAB) {
        const steps = [L.dy, 0, 1, -1, 2, -2, 3].map((n, i) => i ? n * L.lab.scale.y * 1.3 : n);
        if (rotating() && !ROT.on.has("hub:" + L.i) && !(state.sel && state.sel.hub === L.i)) {
          // Not named just now: whether it could be, clear of the panels and the domains' names, for its turn.
          L.can = steps.some(dy => { const b = box(L, dy); return b && onCanvas(b) && !placed.some((p, j) => j < TBOX.length + HUDBOX.length && hit(p, b)); });
          L.box = null; L.show = false; continue;
        }
        let pick = null, b0 = null;
        for (const dy of steps) { const b = box(L, dy); if (!b) break; if (free(b)) { pick = dy; b0 = b; break; } }
        L.box = b0; if (pick !== null) { L.dy = pick; placed.push(b0); }
        L.show = pick !== null;
        if (rotating()) L.can = L.show || steps.some(dy => { const b = box(L, dy); return b && onCanvas(b) && !placed.some((p, j) => j < TBOX.length + HUDBOX.length && hit(p, b)); });
      }
      for (const L of HUBLAB) {
        L.cur += snap ? L.dy - L.cur : (L.dy - L.cur) * 0.35;
        L.lab.position.y = L.y + L.cur;
        const target = L.show ? L.op : 0;
        L.lab.material.opacity += snap ? target - L.lab.material.opacity : (target - L.lab.material.opacity) * 0.3;
        const lift = L.y + L.cur - L.base;
        if (L.line) {
          const a = L.line.geometry.attributes.position; a.setY(1, L.y + L.cur - L.lh * 0.6); a.needsUpdate = true;
          L.line.visible = L.show && (lift > L.lh * 0.2 || L.far);
        }
      }
    }
    // Every other label: drawn at least LABEL_PX tall on screen, most important first; one that would overlap a label
    // already placed (hub labels and the present moment's date first) is hidden until there is room, and hovering its
    // discovery still names it. A label shown keeps its place unless crowded; a hidden one needs a clear margin to return,
    // so labels do not flicker while the map turns.
    const LABEL_PX = 11, _w = new THREE.Vector3();
    let LABSTAT = null;
    const onScreen = o => { let x = o; for (; x.parent; x = x.parent) if (x.visible === false) return false; return x.isScene === true; };
    const labelPrio = n => n === state.sel ? 1e6 : (state.sel && state.hl.has(n.id) ? 1e4 : 0)
      + ({ t: 950, p: 850, q: 500, c: 400 + (n.n || 0), i: 300 + (n.deg || 0) * 4 + (hubs.has(n.id) ? 60 : 0) }[n.k] ?? 0);
    function declutterLabels() {
      const cam = G.camera(), W = el.clientWidth, H = el.clientHeight, k = H / (2 * Math.tan(cam.fov * Math.PI / 360));
      hudBoxes();
      const placed = HUDBOX.slice(), tbox = [];
      const box = (s, pad) => {
        if (s.__on && behindGlobe(s.__on)) return null;   // on Earth, nothing is named from behind the globe
        s.getWorldPosition(_w); const d = _w.distanceTo(cam.position); _w.project(cam);
        if (_w.z > 1 || _w.x < -1.2 || _w.x > 1.2 || _w.y < -1.2 || _w.y > 1.2) return null;
        const lines = (String(s.text).match(/\n/g) || []).length + 1, px = k / d;
        const need = LABEL_PX * lines / Math.max(1e-6, s.__bh * px);
        if (need > 10) return null;
        const m = Math.max(1, need);
        const w = s.__bw * m * px / 2 + pad, hh = s.__bh * m * px, h = hh / 2 + pad, cx = (_w.x + 1) * W / 2, cy = (1 - _w.y) * H / 2;
        return { m, hh, cx, cy, w, h, at: c => { const y = cy - (0.5 - c) * hh; return [cx - w, y - h, cx + w, y + h]; } };
      };
      // A domain's name may step up or down a line or two to clear another; it stays with its domain's strand.
      const SHIFTS = [0.5, -0.75, 1.75, -2, 3];
      const hit = (a, b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
      // The present moment's date first: always drawn, readable, and kept clear by every other label.
      if (nowLab && onScreen(nowLab)) {
        labelBase(nowLab); const r = box(nowLab, 2);
        if (r) { const bb = r.at(nowLab.center.y); placed.push(bb); tbox.push(bb); if (Math.abs(nowLab.scale.y - nowLab.__bh * r.m) > 1e-9) { nowLab.scale.set(nowLab.__bw * r.m, nowLab.__bh * r.m, 1); nowLab.__m = r.m; } }
      }
      const cand = [];
      tLabels.forEach((s, i) => cand.push({ s, pr: 2000 + (byTopic[i] || []).length, key: "dom:" + i, kind: "dom" }));
      neb.forEach((b, i) => cand.push({ s: b.lab, pr: 700, key: "neb:" + i, kind: "neb" }));
      guides.traverse(o => { if (o.isSprite && typeof o.text === "string") { o.__on = o.__geo; cand.push({ s: o, pr: 1500, kind: "guide" }); } });
      // On Earth a label is drawn over the globe rather than cut by it where it overhangs the edge.
      const earth = state.form === "earth";
      for (const n of D.nodes) if (n.__label) { n.__label.__on = n; n.__label.material.depthTest = !earth; cand.push({ s: n.__label, pr: labelPrio(n), key: "n:" + n.id, kind: "node", n }); }
      const st = { shown: 0, culled: 0, minPx: Infinity, overlaps: 0 }, kept = [];
      // Where a label fits now, if anywhere: a domain's name may step up or down to clear another.
      const fit = e => {
        const s = e.s, r = box(s, s.__culled ? 6 : 1), tries = e.kind === "dom" && e.pr < 1e4 ? [s.center.y, ...SHIFTS] : [0.5];
        if (r) for (const t of tries) { const bb = r.at(t); if (onCanvas(bb) && !placed.some(p => hit(p, bb))) return { r, bb, c: t }; }
        return null;
      };
      const put = (e, f) => {
        placed.push(f.bb); kept.push(f.bb); if (e.kind === "dom") tbox.push(f.bb);
        st.shown++; st.minPx = Math.min(st.minPx, f.bb[3] - f.bb[1] - 2 * (e.s.__culled ? 6 : 1)); e.fit = f;
      };
      const hubBoxes = () => { for (const L of HUBLAB) if (L.show && L.box && hubG.visible) placed.push(L.box); };
      // Drawn at its place and size, or faded out and shrunk to nothing once gone (so it cannot be clicked).
      const fade = reduce ? 1 : 0.4;
      const draw = (e, on) => {
        const s = e.s; if (s.__op0 === undefined) s.__op0 = s.material.opacity;
        const f0 = s.__fade ?? 0, to = on ? 1 : 0, eased = rot && e.key && e.pr < 1e6;   // the dates and a chosen node do not fade
        let f = eased ? f0 + (to - f0) * fade : to; if (Math.abs(to - f) < 0.04) f = to;
        s.__fade = f; s.material.opacity = s.__op0 * f;
        if (on) { const c = e.fit.c, m = e.fit.r.m; if (s.center.y !== c) s.center.set(0.5, c); if (s.__m !== m || Math.abs(s.scale.x - s.__bw * m) > 1e-9) { s.scale.set(s.__bw * m, s.__bh * m, 1); s.__m = m; } s.__culled = false; }
        else if (f === 0) { if (s.__m !== 1e-4) { s.scale.set(s.__bw * 1e-4, s.__bh * 1e-4, 1); s.__m = 1e-4; } s.__culled = true; }
      };
      const rot = rotating();
      for (const e of cand) labelBase(e.s);
      if (!rot) {
        ROT.on.clear(); ROT.fill = true;   // so that choosing "a few at a time" again starts afresh
        cand.sort((a, b) => b.pr - a.pr);
        let hubsIn = false;
        for (const e of cand) {
          // Domain names (priority 2000 and up) are placed before the hubs' labels; everything else after them.
          if (!hubsIn && e.pr < 2000) { hubsIn = true; hubBoxes(); }
          if (!onScreen(e.s)) { e.s.__culled = false; continue; }
          const f = fit(e); if (f) put(e, f); else st.culled++;
          draw(e, !!f);
        }
      } else {
        const now = performance.now(), B = rotBudget(), quiet = now < stillUntil;
        if (ROT.sel !== state.sel || ROT.form !== state.form) { ROT.sel = state.sel; ROT.form = state.form; ROT.fill = true; }
        // What could be named now: on screen, readable, and not pinned. Pinned: the dates up the side, a chosen node, and
        // the domains' names, which are the form's scaffolding (which strand or arc is which), not its content.
        const pool = new Map();
        for (const e of cand) if (e.key && e.kind !== "dom" && e.pr < 1e6 && onScreen(e.s) && box(e.s, 1)) pool.set(e.key, e);
        if (hubG.visible) for (const L of HUBLAB) if (L.can === true || ROT.on.has("hub:" + L.i)) pool.set("hub:" + L.i, { key: "hub:" + L.i, kind: "hub", L, pr: L.pr });
        const drop = k => { ROT.on.delete(k); ROT.seen.set(k, now); };
        for (const k of [...ROT.on.keys()]) if (!pool.has(k)) drop(k);
        const vis = new Set(), miss = (k, ok) => { const o = ROT.on.get(k); if (o) o.miss = ok ? 0 : o.miss || now; };
        const ons = kind => [...ROT.on.entries()].filter(([k]) => pool.get(k).kind === kind).sort((a, b) => a[1].at - b[1].at);
        for (const e of cand) if (e.kind === "dom") { if (!onScreen(e.s)) continue; const f = fit(e); if (f) { put(e, f); vis.add(e.s); } else st.culled++; }
        hubBoxes();
        for (const [k] of ons("hub")) miss(k, pool.get(k).L.show);
        for (const e of cand) if (e.kind === "guide" || e.pr >= 1e6) { if (!onScreen(e.s)) continue; const f = fit(e); if (f) { put(e, f); vis.add(e.s); } else st.culled++; }
        for (const kind of ["neb", "node"]) for (const [k] of ons(kind)) { const e = pool.get(k), f = fit(e); if (f) { put(e, f); vis.add(e.s); } miss(k, !!f); }
        for (const [k, o] of [...ROT.on.entries()]) if (o.miss && now - o.miss > MISS_MS) { drop(k); ROT.fill = true; }   // its place goes to one that fits
        // Swap: the label shown longest gives way once it has been read, unless the visitor is busy with the map.
        if (ROT.force || (!reduce && !quiet && now >= ROT.next && ROT.on.size >= B)) {
          const old = [...ROT.on.entries()].sort((a, b) => a[1].at - b[1].at)[0];
          if (old && (ROT.force || now - old[1].at >= ROT_HOLD)) drop(old[0]);
        }
        const weight = e => e.kind === "hub" ? (e.pr >= 1e3 ? 9 : 4 + Math.min(2.5, e.pr / 4) + (e.pr % 1 ? 1 : 0))
          : e.kind === "neb" ? 2.5 : e.pr >= 1e4 ? 8
          : ({ t: 4, p: 3.5, q: 2.5, c: 2 + Math.min(1, (e.n.n || 0) / 8), i: 1.5 + Math.min(1.5, (e.n.deg || 0) / 4) + (e.n.__fresh ? 1.5 : 0) }[e.n.k] ?? 1);
        const cap = { hub: Math.ceil(B / 2) };
        const count = kind => [...ROT.on.keys()].filter(k => pool.get(k).kind === kind).length;
        let room = ROT.fill || ROT.force || reduce || (!quiet && now >= ROT.next) ? B - ROT.on.size : 0;
        if (!ROT.fill && !reduce) room = Math.min(room, 1);
        const tried = new Set();
        while (room > 0) {
          let best = null, bs = -1;
          for (const [k, e] of pool) {
            if (ROT.on.has(k) || tried.has(k) || (cap[e.kind] && count(e.kind) >= cap[e.kind])) continue;
            const sc = weight(e) * (now - (ROT.seen.get(k) ?? ROT.t0 - 30000));
            if (sc > bs) { bs = sc; best = e; }
          }
          if (!best) break;
          tried.add(best.key);
          if (best.kind !== "hub") { const f = fit(best); if (!f) continue; put(best, f); vis.add(best.s); }
          ROT.on.set(best.key, { at: now, miss: 0 }); room--;
          if (!ROT.fill) ROT.next = now + ROT_HOLD / B;
        }
        ROT.fill = ROT.force = false;
        for (const e of cand) if (e.kind !== "hub") {
          // One hidden with its strand or its form starts from nothing when it returns, rather than flashing its old place.
          if (!onScreen(e.s)) { if (e.s.__op0 !== undefined) { e.s.__fade = 0; e.s.material.opacity = 0; } e.s.__culled = false; continue; }
          if (!vis.has(e.s)) st.culled++; draw(e, vis.has(e.s));
        }
        st.on = ROT.on.size; st.budget = B;
      }
      for (let i = 0; i < kept.length; i++) for (let j = i + 1; j < kept.length; j++) if (hit(kept[i], kept[j])) st.overlaps++;
      LABSTAT = st; TBOX = tbox;
    }
    // A label's own size, as SpriteText last drew it: it redraws, and resets its scale, when its text or height change.
    function labelBase(s) {
      const key = `${s.text}|${s.textHeight}|${s.strokeWidth}|${s.fontWeight}`;
      if (s.__bw && s.__bk === key) return;
      s.__bw = s.scale.x; s.__bh = s.scale.y; s.__bk = key; s.__m = 1;
    }
    const angGap = (a, b) => Math.abs(Math.atan2(Math.sin(a - b), Math.cos(a - b)));
    function drawHubs() {
      for (const o of hubG.children.slice()) { hubG.remove(o); o.traverse(x => { x.geometry?.dispose(); x.material?.dispose?.(); }); }
      const on = state.form === "spiral" && state.layers.h && HUBP && LP.H;
      hubG.visible = !!on; if (!on) return;
      const used = [], labs = []; HUBLAB.length = 0;
      HUBS.forEach((h, i) => {
        const vis = h.its.filter(n => n.rank < state.upto && HUBP.get(n.id) && passes(n));
        h.geo = null;
        if (!vis.length) return;
        const a = circMean(vis.map(n => { const p = HUBP.get(n.id); return Math.atan2(p.z, p.x); }));
        let R = LP.Rc * 1.68;
        while (used.some(u => angGap(u.a, a) < 0.3 && Math.abs(u.R - R) < 12)) R += 16;
        used.push({ a, R });
        const x = R * Math.cos(a), z = R * Math.sin(a), col = topicColor(h.g);
        const lit = !state.sel || state.sel.hub === i, op = lit ? 1 : 0.15;
        const ys = vis.map(n => HUBP.get(n.id).y), top = ys[ys.length - 1] + 4;
        for (let k = 0; k < vis.length; k++) {
          const y0 = ys[k], y1 = k + 1 < vis.length ? ys[k + 1] : top, r = 0.6 + 0.95 * Math.sqrt(k + 1), hgt = Math.max(0.6, y1 - y0);
          const seg = new THREE.Mesh(new THREE.CylinderGeometry(r, r, hgt, 12, 1), new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.82 * op, depthWrite: false }));
          seg.position.set(x, y0 + hgt / 2, z); hubG.add(pickTag(seg, { k: "hub", i }));
          const p = HUBP.get(vis[k].id);
          const spoke = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(p.x, p.y, p.z), new THREE.Vector3(x, y0, z)]),
            new THREE.LineBasicMaterial({ color: col, transparent: true, opacity: (lit && state.sel ? 0.7 : 0.28) * op, depthWrite: false }));
          hubG.add(spoke);
        }
        const rTop = 1.4 + 1.25 * Math.sqrt(vis.length), fresh = h.state !== "steady" && state.upto >= items.length;
        const head = new THREE.Mesh(new THREE.SphereGeometry(rTop, 18, 12), new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.95 * op }));
        head.position.set(x, top, z); hubG.add(pickTag(head, { k: "hub", i }));
        const halo = new THREE.Mesh(new THREE.SphereGeometry(rTop * (fresh ? 2.6 : 1.8), 18, 12), new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: (fresh ? 0.2 : 0.1) * op, depthWrite: false }));
        halo.position.copy(head.position); hubG.add(pickTag(halo, { k: "hub", i }));
        // Labels: lifted past any nearby label already placed, so hubs that all grew lately do not pile up at the top.
        const lh = Math.max(5, LP.H / 62);
        // Lift at most twice, then step outward instead, so a crowd never climbs into the HUD above the spiral.
        const base = top + rTop + lh, hit = (y, f) => labs.some(l => angGap(l.a, a) < 0.75 && Math.abs(l.y - y) < lh * 1.5 && Math.abs(l.f - f) < 0.12);
        let ly = base, lf = 1.08;
        for (let t = 0; t < 12 && hit(ly, lf); t++) { if (t < 2) ly = base + lh * 1.6 * (t + 1); else { ly = base + lh * 1.6 * (t % 3); lf = 1.08 + 0.14 * Math.floor((t + 1) / 3); } }
        labs.push({ a, y: ly, f: lf });
        const lab = new SpriteText(`${fresh ? (h.state === "forming" ? "✦ " : "↗ ") : ""}${clip(h.t, 28)} · ${vis.length}`, lh, lit ? T.ink : T.ink3);
        lab.fontWeight = "600"; lab.material.depthWrite = false; lab.material.opacity = lit ? 1 : 0.3;
        lab.position.set(x * lf, ly, z * lf); hubG.add(pickTag(lab, { k: "hub", i }));
        const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(x, top + rTop, z), new THREE.Vector3(x * lf, ly - lh * 0.6, z * lf)]),
          new THREE.LineBasicMaterial({ color: col, transparent: true, opacity: 0.45 * op, depthWrite: false }));
        line.visible = ly > base + lh * 0.2 || lf > 1.1; hubG.add(line);
        HUBLAB.push({ lab, line, x: x * lf, y: ly, z: z * lf, base, lh, far: lf > 1.1, op: lab.material.opacity, dy: 0, cur: 0, show: true, pr: (lit && state.sel ? 1e3 : 0) + vis.length + (fresh ? 0.5 : 0), i });
        h.geo = { x, z, y0: ys[0], y1: top };
      });
      HUBLAB.sort((a, b) => b.pr - a.pr);
      declutterHubs(true);
    }
    function focusHub(i) {
      const h = HUBS[i]; if (!h) return;
      if (state.form !== "spiral") setForm("spiral");
      if (!state.layers.h) { state.layers.h = true; saveLens(); syncPop(); }
      const ids = new Set(h.its.map(n => n.id));
      state.sel = { hub: i, id: h.id }; state.hl = new Set(ids); state.hlLinks = new Set();
      state.seq = { ids: newest(h.its).map(m => m.id), label: clip(h.t, 40), back: h.id };
      for (const l of G.graphData().links) if (ids.has(nid(l.source)) && ids.has(nid(l.target))) state.hlLinks.add(l);
      applyHighlight();
      inspectHub(i);
      pauseOrbit();
      if (h.geo) {
        const c = { x: h.geo.x * 0.7, y: (h.geo.y0 + h.geo.y1) / 2, z: h.geo.z * 0.7 }, d = Math.max(160, (h.geo.y1 - h.geo.y0) * 1.6 + LP.Rc * 1.4);
        const L = Math.hypot(h.geo.x, h.geo.z) || 1;
        G.cameraPosition({ x: c.x + h.geo.x / L * d, y: c.y + d * 0.25, z: c.z + h.geo.z / L * d }, c, 1400);
      }
      setQS((h.id));
    }
    function inspectHub(i) {
      const h = HUBS[i], box = $("#inspector");
      const st = { forming: "Forming: everything here arrived recently.", growing: `Growing: ${h.recent} of its ${h.n} discoveries arrived recently.`, steady: "Steady: it gathered early and holds." }[h.state];
      let x = `<button class="x" aria-label="Close">×</button><div class="kicker" style="color:${topicColor(h.g)}">Emerging hub · ${HUBKIND[h.kind] || h.kind}</div><h2>${esc(h.t)}</h2>`
        + `<p>${h.n} discoveries since ${nice(h.first)}${h.span > 1 ? `, across ${h.span} territories` : ""}. ${esc(st)}</p>`
        + (h.kind === "circle" && h.who ? `<p class="small">${h.ppl} people, among them ${h.who.map(esc).join(", ")}.</p>` : "")
        + stepBtns(newest(h.its)) + `<div class="kicker">In the order they arrived</div>${h.its.map(n => nodeBtn(n.id)).join("")}`
        + `<p><a class="btn" href="${esc(h.u)}">${h.kind === "concept" ? "All discoveries on this idea" : h.kind === "circle" ? "See the circle" : "Their page"} →</a></p>`;
      box.innerHTML = x; box.hidden = false; box.scrollTop = 0;
    }
    window.CEhubs = {
      labels: () => HUBLAB.map(L => ({ i: L.i, show: L.show })),
      overlaps: () => { const b = HUBLAB.filter(L => L.show && L.box).map(L => L.box); let c = 0; for (let i = 0; i < b.length; i++) for (let j = i + 1; j < b.length; j++) if (b[i][0] < b[j][2] && b[j][0] < b[i][2] && b[i][1] < b[j][3] && b[j][1] < b[i][3]) c++; return c; },
      n: HUBS.length, drawn: () => hubG.children.length, focus: i => focusHub(i), sel: () => state.sel && state.sel.hub };
    function recolorNow() {
      if (!nowDisc) return;
      nowDisc.material.color.set(T.accent); nowDisc.material.opacity = dark() ? 0.07 : 0.06; nowEdge.material.color.set(T.accent); nowLab.color = T.accent;
    }
    // Dates up the height of the scene. With `axis`, they hang off a thin upright line with a tick at each, for forms
    // where they would otherwise float in open space (the field and the Earth).
    function timeTicks(H, off, at = { x: 0, z: 0 }, axis = 0) {
      const mat = () => new THREE.LineBasicMaterial({ color: T.ink3, transparent: true, opacity: dark() ? 0.3 : 0.4, depthWrite: false });
      const y0 = at.y || 0;
      if (axis) guides.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(at.x, y0 - H / 2, at.z), new THREE.Vector3(at.x, y0 + H / 2, at.z)]), mat()));
      for (const q of [0, 0.25, 0.5, 0.75, 1]) {
        const n = items[Math.round(q * nRank)]; if (!n) continue;
        const y = y0 - H / 2 + q * H, s = new SpriteText(nice(n.d), 3.6 * (axis || 1), T.ink3);
        s.fontFace = "ui-monospace, 'JetBrains Mono', 'SF Mono', Menlo, monospace"; s.material.depthWrite = false; s.material.opacity = 0.8;
        if (axis) {
          const t = 3 * axis;
          guides.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(at.x - t, y, at.z), new THREE.Vector3(at.x, y, at.z)]), mat()));
          s.position.set(at.x - t * 1.5 - s.scale.x / 2, y, at.z);
        } else s.position.set(at.x + off, y, at.z);
        guides.add(pickTag(s, { k: "day", i: DAYS.indexOf(dayOf(n.rank)) }));
      }
    }

    // ── form picker ───────────────────────────────────────────
    const formBox = $("#formBy"), note = $("#formNote"), how = $("#formHow"), more = $("#formMore"), extra = $("#formExtra");
    const showExtra = open => { if (!more || !extra) return; extra.classList.toggle("open", open); more.setAttribute("aria-expanded", String(open)); more.textContent = open ? "Fewer shapes" : "More shapes"; };
    more?.addEventListener("click", () => showExtra(more.getAttribute("aria-expanded") !== "true"));
    const crossCount = () => G.graphData().links.filter(l => l.r in D.relations && crossing(l)).length;
    const relCount = () => G.graphData().links.filter(l => l.r in D.relations).length;
    const kinCross = () => G.graphData().links.filter(l => l.r === "kin" && crossing(l)).length;
    function syncForm() {
      formBox?.querySelectorAll("[data-form]").forEach(b => b.setAttribute("aria-checked", String(b.dataset.form === state.form)));
      if (extra?.querySelector(`[data-form="${state.form}"]`)) showExtra(true);
      if (note) note.textContent = FORM_SHORT[state.form];
      if (how) how.textContent = FORM_NOTE[state.form] + (state.form === "torus" ? ` ${crossCount()} of ${relCount()} written connections cross domains; ${kinCross()} faint kinship threads do.` : "")
        + (state.form === "field" && D.atlas ? ` On the latest run it kept ${Math.round(D.atlas.kept * 100)}% of each discovery's ${D.atlas.k} nearest neighbours in meaning as its nearest here (chance: ${Math.round(D.atlas.chance * 100)}%).` : "")
        + " Anything drawn can be chosen: a discovery, a link, a hub, a day, a domain. Then ← → step through what it holds, and R samples one at random.";
      const ab = $("#arrangeBy"); if (ab) ab.disabled = !themes.length || state.form !== "constellation";
      lensCtx.form = state.form; renderLegend(D, state.color, lensCtx);
    }
    formBox?.addEventListener("click", e => { const b = e.target.closest("[data-form]"); if (b && b.dataset.form !== state.form) setForm(b.dataset.form); });
    formBox?.querySelectorAll("[data-form]").forEach(b => b.setAttribute("role", "radio"));
    if (!D.thesis) { formBox?.querySelector('[data-form="argument"]')?.remove(); if (state.form === "argument") state.form = "constellation"; }
    addEventListener("keydown", e => {
      if (/INPUT|SELECT|TEXTAREA/.test(document.activeElement?.tagName) || e.metaKey || e.ctrlKey || e.altKey) return;
      const f = ["spiral", "constellation", "torus", "sphere", "field", "argument", "earth"][+e.key - 1];
      if (f && f !== state.form) setForm(f);
    });
    const bindSel = (id, key, after) => { const el2 = $(id); if (!el2) return; el2.value = state[key]; el2.addEventListener("change", () => { state[key] = el2.value; saveLens(); after(); }); };
    bindSel("#sizeBy", "size", () => { for (const n of items) resize(n); });
    bindSel("#edgesBy", "edges", () => rebuildLinks());
    bindSel("#ecolBy", "ecol", () => rebuildLinks());
    const bindChk = (id, get, set) => { const c = $(id); if (!c) return; c.checked = get(); c.addEventListener("change", () => { set(c.checked); saveLens(); }); };
    bindChk("#flowOn", () => state.flow, v => { state.flow = v; rebuildLinks(); });
    bindChk("#surfOn", () => state.surf, v => { state.surf = v; showGuides(); placeNow(); });
    bindChk("#kinOn", () => state.layers.k, v => { state.layers.k = v; rebuildLinks(); });
    function resize(n) {
      if (!n.__core || n.k !== "i") return;
      n.__r = nodeR(n); n.__core.scale.setScalar(n.__r); n.__glow.scale.setScalar(n.__r * 4.2); if (n.__label) n.__label.position.y = n.__r + 4;
    }
    setForm(state.form, true);
    if (state.form !== "constellation" && want) setTimeout(applyWant, 400);

    // ── focus + inspector ────────────────────────────────────
    // Lit, dimmed by a focus, or faint because the slicers leave it out. A node drawn afresh (when the timeline or
    // a filter brings it back) gets the same treatment as it is made.
    function dimNode(n) {
      if (!n.__core) return;
      const ok = passes(n) || n === state.sel;
      const on = ok && (!state.sel || state.hl.has(n.id)) && !(state.form === "argument" && n.k === "i" && !argIds.has(n.id) && !state.hl.has(n.id));
      n.__core.material.opacity = on ? (n.k === "c" ? 0.8 : 1) : !ok && !state.sel ? 0.13 : state.form === "argument" && !state.sel ? 0.16 : 0.06;
      if (n.__glow) n.__glow.material.opacity = on ? (n.k === "q" ? 0.2 : n.k === "t" ? 0.3 : 0.22) : 0.02;
    }
    function applyHighlight() {
      for (const n of D.nodes) {
        if (!n.__core) continue;
        dimNode(n);
        const vis = showLabel(n);
        if (vis && !n.__label && n.k === "i") makeLabel(n, clip(n.t, 42), T.ink, 3.2, n.__r + 4);
        if (n.__label) n.__label.visible = vis;
      }
      placeTerritories();
      rebuildLinks();
      drawHubs();
    }

    function focus(n, fly = true) {
      if (!n) return;
      // What the arrows step through: the list this discovery was reached from, else the whole stream, newest first.
      if (n.k === "i" && !(state.seq && state.seq.ids.includes(n.id))) state.seq = streamSeq();
      else if (n.k !== "i") {
        const its = (adj.get(n.id) || []).map(a => byId.get(a.id)).filter(m => m && m.k === "i" && live(m)).sort((a, b) => b.rank - a.rank);
        state.seq = its.length ? { ids: its.map(m => m.id), label: clip(n.t, 40), back: n.id } : null;
      }
      state.sel = n; state.hl = new Set([n.id]); state.hlLinks = new Set();
      for (const l of G.graphData().links) {
        const s = nid(l.source), t = nid(l.target);
        if (s === n.id || t === n.id) { state.hlLinks.add(l); state.hl.add(s); state.hl.add(t); }
      }
      applyHighlight();
      inspect(n);
      FEED.sel(n);
      pauseOrbit();
      if (fly && n.x !== undefined && state.form === "earth" && LP.R) faceGlobe(state.hl, n);
      else if (fly && n.x !== undefined && state.form === "constellation") {
        const dist = 170, r = Math.hypot(n.x, n.y, n.z) || 1, k = 1 + dist / r;
        G.cameraPosition({ x: n.x * k, y: n.y * k + 10, z: n.z * k }, { x: n.x, y: n.y, z: n.z }, 1400);
      } else if (fly && n.x !== undefined) {
        // In a fixed form, keep the current angle and frame the node with everything it connects to.
        let c = { x: 0, y: 0, z: 0 }, k = 0;
        for (const id of state.hl) { const m = byId.get(id); if (m?.x === undefined) continue; c.x += m.x; c.y += m.y; c.z += m.z; k++; }
        c = { x: c.x / k, y: c.y / k, z: c.z / k };
        let rad = 30; for (const id of state.hl) { const m = byId.get(id); if (m?.x !== undefined) rad = Math.max(rad, Math.hypot(m.x - c.x, m.y - c.y, m.z - c.z)); }
        const cam = G.camera().position, dx = cam.x - c.x, dy = cam.y - c.y, dz = cam.z - c.z, L = Math.hypot(dx, dy, dz) || 1, d = rad * 2.9 + 60;
        G.cameraPosition({ x: c.x + dx / L * d, y: c.y + dy / L * d, z: c.z + dz / L * d }, c, 1400);
      }
      setQS((n.id));
    }

    // On the globe, turn to face a choice and what it connects (the far side included), keeping the globe's centre as the
    // pivot so dragging still spins the Earth; the closer the things chosen sit together, the nearer the camera comes.
    function faceGlobe(ids, n, ms = 1400) {
      const v = { x: 0, y: 0, z: 0 }; let rad = 0;
      for (const id of ids) { const m = byId.get(id); if (m?.x === undefined || LP.off.has(id)) continue; const L = Math.hypot(m.x, m.y, m.z) || 1; v.x += m.x / L; v.y += m.y / L; v.z += m.z / L; }
      let L = Math.hypot(v.x, v.y, v.z);
      if (L < 0.2) { if (!n || n.x === undefined || LP.off.has(n.id)) return; v.x = n.x; v.y = n.y; v.z = n.z; L = Math.hypot(n.x, n.y, n.z) || 1; }
      const u = { x: v.x / L, y: Math.max(-0.85, Math.min(0.85, v.y / L)), z: v.z / L }, U = Math.hypot(u.x, u.y, u.z) || 1;
      for (const id of ids) { const m = byId.get(id); if (m?.x !== undefined && !LP.off.has(id)) rad = Math.max(rad, Math.acos(Math.max(-1, Math.min(1, (m.x * u.x + m.y * u.y + m.z * u.z) / U / (Math.hypot(m.x, m.y, m.z) || 1))))); }
      const d = (VO.fit || LP.R * 4.7) / 4.7 * (2.8 + Math.min(1.8, rad * 1.4));
      G.cameraPosition({ x: u.x / U * d, y: u.y / U * d, z: u.z / U * d }, { x: 0, y: 0, z: 0 }, ms);
    }

    function focusTheme(i, fly = true) {
      const th = themes[i]; if (!th) return;
      const ids = new Set(neb[i].members.map(n => n.id));
      state.sel = { theme: i, id: "theme:" + th.id }; state.hl = new Set(ids); state.hlLinks = new Set();
      state.seq = { ids: newest(neb[i].members).map(m => m.id), label: clip(th.label, 40), back: "theme:" + th.id };
      for (const l of G.graphData().links) if (ids.has(nid(l.source)) && ids.has(nid(l.target))) state.hlLinks.add(l);
      applyHighlight();
      inspectTheme(i);
      pauseOrbit();
      const b = neb[i];
      if (fly && b.members.some(n => n.x !== undefined)) {
        const c = b.c, r = Math.hypot(c.x, c.y, c.z) || 1, k = 1 + (b.r * 2.6 + 80) / r;
        G.cameraPosition({ x: c.x * k, y: c.y * k + 20, z: c.z * k }, c, 1400);
      }
      setQS(("theme:" + th.id));
    }

    function inspectTheme(i) {
      const th = themes[i], ms = neb[i].members.slice().sort((a, b) => b.deg - a.deg || (b.v || 0) - (a.v || 0));
      const tot = Object.values(th.topics || {}).reduce((a, b) => a + b, 0) || 1;
      const mix = Object.entries(th.topics || {}).sort((a, b) => b[1] - a[1]).map(([id, k]) => {
        const g = D.topics.findIndex(t => t.id === id);
        return `<div class="mixrow"><span><i class="dot" style="--c:${topicColor(g)}"></i>${esc(D.topics[g]?.name || id)}</span><b style="--w:${(100 * k / tot).toFixed(0)}%;--c:${topicColor(g)}"></b><em class="mono">${k}</em></div>`;
      }).join("");
      const internal = state.hlLinks.size;
      const cTags = (th.concepts || []).map(c => { const cn = D.nodes.find(n => n.k === "c" && n.t === c); return cn ? `<button class="tag" data-id="${esc(cn.id)}">${esc(c)}</button>` : `<span class="tag">${esc(c)}</span>`; }).join(" ");
      $("#inspector").innerHTML = `<button class="x" aria-label="Close">×</button>
        <div class="kicker" style="color:${themeColor(i)}">Theme · ${th.size} discoveries</div><h2>${esc(th.label)}</h2>
        <div class="meta mono"><span>${th.new ? `${th.new} new in the latest run` : "no new members lately"}</span><span>${internal} internal connection${internal === 1 ? "" : "s"}</span>${th.cohesion != null ? `<span>cohesion ${(+th.cohesion).toFixed(2)}</span>` : ""}</div>
        <p class="muted">Discoveries grouped by how alike they read, not by topic. A theme that spans topics is where fields meet.</p>
        ${cTags ? `<div class="kicker">Shared concepts</div><div class="tags">${cTags}</div>` : ""}
        <div class="kicker">Drawn from</div><div class="tmix">${mix}</div>
        ${stepBtns(newest(ms))}<div class="kicker">Most connected</div>${ms.slice(0, 8).map(n => nodeBtn(n.id)).join("")}
        <p><a class="btn" href="${esc(th.u)}">Theme page →</a></p>`;
      $("#inspector").hidden = false; $("#inspector").scrollTop = 0;
    }

    function clearFocus() {
      if (!state.sel) return;
      state.sel = null; state.seq = null; state.hl.clear(); state.hlLinks.clear();
      const back = (insp && insp.contains(document.activeElement)) || FEED.holds(document.activeElement) ? from : null;
      applyHighlight(); FEED.sel(null);
      $("#inspector").hidden = true;
      if (back?.isConnected) back.focus({ preventScroll: true });
      from = null;
      setQS();
    }

    const nodeBtn = (id, extra = "") => {
      const m = byId.get(id); if (!m) return "";
      const dot = m.k === "i" ? `<i class="dot" style="--c:${nodeColor(m)}"></i>` : m.k === "c" ? `<i class="glyph">◇</i>` : m.k === "t" ? `<i class="glyph">◉</i>` : m.k === "p" ? `<i class="glyph" style="color:${pillarColor(m)}">◆</i>` : `<i class="glyph q">⬡</i>`;
      return `<button class="nb" data-id="${esc(id)}">${dot}<span>${esc(clip(m.t, 80))}</span>${extra}</button>`;
    };

    function inspect(n) {
      const box = $("#inspector"), nb = adj.get(n.id) || [];
      let h = `<button class="x" aria-label="Close">×</button>` + (n.k === "i" ? streamBar(n) : "");
      // Where things crowd together, list the others drawn under the pointer so each one can still be reached.
      const near = nearOnScreen(n, touchMode ? REACH + 4 : 20).slice(0, 6);
      const alsoHere = near.length ? `<div class="kicker">Also here on the map</div>${near.map(m => nodeBtn(m.id)).join("")}` : "";
      if (n.k === "i") {
        const rels = nb.filter(a => a.l.r in D.relations).sort((a, b) => relRank(a.l.r) - relRank(b.l.r));
        const concepts = nb.filter(a => a.l.r === "concept"), qs = nb.filter(a => a.l.r === "evidence");
        const head = `<div class="kicker" style="color:${topicColor(n.g)}">${esc(D.topics[n.g]?.name || "Discovery")}</div>
          <h2>${esc(n.t)}</h2><div class="meta mono"><span>${esc(n.src)}</span><span>${nice(n.d)}</span><span>${rels.length} synapse${rels.length === 1 ? "" : "s"}</span></div>
          <p>${esc(n.s)}</p>${n.w ? `<p class="why">${esc(n.w)}</p>` : ""}`;
        const top = h; h = "";
        // The people behind it and any rising field it belongs to: each opens its own set on the map.
        const pp = (n.pp || []).filter(k => D.who?.[k]);
        if (pp.length) h += `<div class="kicker">People</div><div class="tags">${pp.map(k => `<button class="tag" data-id="au:${esc(k)}" title="Their discoveries on the map">${esc(D.who[k][0])}${D.who[k][1].length > 1 ? `<b>${D.who[k][1].length}</b>` : ""}</button>`).join(" ")}${n.np > pp.length ? ` <span class="muted small">and ${n.np - pp.length} more</span>` : ""}</div>`;
        if (n.geo) h += `<div class="kicker">On Earth</div><p class="small"><a href="${esc(n.geo[4])}">${esc(n.geo[3])}</a> <span class="muted">${n.geo[2] === "a" ? "the place it studied" : "where its authors worked"}</span><br><span class="muted">${esc(GEO_HOW[n.geo[5]] || "")}</span>${state.form !== "earth" ? ` · <button class="linkish" data-form-go="earth">see it on Earth</button>` : ""}</p>`;
        if ((n.hz || []).length) h += `<div class="kicker">On the horizon</div><div class="tags">${n.hz.map(k => D.rising[k]).filter(Boolean).map(r => `<button class="tag" data-id="rise:${esc(r.key)}" title="A rising field: its share of ${esc(r.field === "all" ? "all published research" : r.field + " papers")} grew ${pctOf(r.g1)} in ${r.year}">↗ ${esc(r.term)} <b>${pctOf(r.g1)}</b></button>`).join(" ")}</div>`;
        // Where discoveries crowd together, list the others under the pointer so each one can still be reached
        // (in the card on the left only: the feed already lists them all).
        const atNear = h.length;
        if (rels.length) h += `<div class="kicker">Synapses</div><ul class="syn">${rels.map(a => `<li style="--r:var(--r-${D.relations[a.l.r]?.fam || "context"})"><span class="rel mono">${esc(relLabel(a.l.r))}</span>${nodeBtn(a.id)}${a.l.n ? `<div class="note">${esc(a.l.n)}</div>` : ""}</li>`).join("")}</ul>`;
        if (qs.length) h += `<div class="kicker">Evidence for</div>${qs.map(a => nodeBtn(a.id)).join("")}`;
        const kin = nb.filter(a => a.l.r === "kin").sort((a, b) => (b.l.w || 0) - (a.l.w || 0));
        if (kin.length) h += `<div class="kicker">Kin by meaning</div>${kin.map(a => nodeBtn(a.id, `<em class="mono sim">${(a.l.w || 0).toFixed(2)}</em>`)).join("")}<p class="muted xs">Close in meaning, with no connection written down${kin.some(a => byId.get(a.id)?.g !== n.g) ? "; a match in another domain may be worth a look" : ""}.</p>`;
        const args = nb.filter(a => a.l.r === "arg");
        if (args.length) h += `<div class="kicker">Bears on the thesis</div><ul class="syn">${args.map(a => `<li style="--r:${stanceColor(a.l.st)}"><span class="rel mono">${esc(a.l.st)}</span>${nodeBtn(a.id)}${a.l.n ? `<div class="note">${esc(a.l.n)}</div>` : ""}</li>`).join("")}</ul>`;
        if (concepts.length) h += `<div class="kicker">Bridges</div><div class="tags">${concepts.map(a => `<button class="tag" data-id="${esc(a.id)}">${esc(byId.get(a.id).t)}</button>`).join(" ")}</div>`;
        // With the feed open, the discovery opens there, in place, as one reads down a page: no second card.
        if (FEED.canRead(n)) { box.hidden = true; box.innerHTML = ""; FEED.read(n, { more: h, stream: streamBar(n), rels: rels.length }); return; }
        h = top + head + h.slice(0, atNear) + alsoHere + h.slice(atNear);
      } else if (n.k === "c") {
        const its = nb.map(a => byId.get(a.id)).filter(Boolean);
        h += `<div class="kicker">Bridge concept</div><h2>${esc(n.t)}</h2>
          <p class="muted">Shared by ${n.n} discoveries${n.span > 1 ? ` across <b>${n.span} topics</b>` : ""}.</p>${state.seq ? stepBtns(state.seq.ids) : ""}${its.map(m => nodeBtn(m.id)).join("")}`;
      } else if (n.k === "t") {
        const pills = nb.filter(a => a.l.r === "pillar");
        h += `<div class="kicker accent">Working thesis${n.ver ? ` · version ${n.ver}` : " · starting statement"}</div><h2>${esc(n.t)}</h2><p>${esc(n.s)}</p>
          ${n.conf != null ? `<div class="meta mono"><span>confidence ${(+n.conf).toFixed(2)}</span></div>` : ""}<div class="kicker">Pillars</div>${pills.map(a => nodeBtn(a.id)).join("")}`;
      } else if (n.k === "p") {
        const ev = nb.filter(a => a.l.r === "arg"), order = ["supports", "qualifies", "challenges"];
        ev.sort((a, b) => order.indexOf(a.l.st) - order.indexOf(b.l.st));
        h += `<div class="kicker" style="color:${pillarColor(n)}">Pillar · ${esc(n.st)}</div><h2>${esc(n.t)}</h2>
          ${ev.length ? `<ul class="syn">${ev.map(a => `<li style="--r:${stanceColor(a.l.st)}"><span class="rel mono">${esc(a.l.st)}</span>${nodeBtn(a.id)}${a.l.n ? `<div class="note">${esc(a.l.n)}</div>` : ""}</li>`).join("")}</ul>` : `<p class="muted">No evidence tied to it yet.</p>`}`;
      } else {
        h += `<div class="kicker gold">${n.st === "open" ? "Open question" : "Explored question"}${n.kind ? " · " + esc(n.kind) : ""}</div><h2>${esc(n.t)}</h2>
          ${n.s ? `<p>${esc(n.s)}</p>` : ""}${n.settles ? `<p><b>What would settle it:</b> ${esc(n.settles)}</p>` : ""}${state.seq ? stepBtns(state.seq.ids) : ""}<div class="kicker">${n.ev} lead${n.ev === 1 ? "" : "s"}</div>${nb.map(a => nodeBtn(a.id)).join("")}`;
      }
      if (n.k !== "i") h += alsoHere;
      h += `<p><a class="btn" href="${esc(n.u)}">${n.k === "i" ? "Open dossier" : n.k === "c" ? "All discoveries" : n.k === "t" || n.k === "p" ? "Read the thesis" : "Read the inquiry"} →</a></p>`;
      box.innerHTML = h; box.hidden = false; box.scrollTop = 0;
    }

    // ── sets: a domain, a day, a link, a strength of evidence, the whole stream ──────────
    // Each opens a card, lights its discoveries on the map and frames them, and becomes the list the arrows and
    // Sample step through, so any part of the map is a way into the stream of research arriving.
    const newest = ns => ns.filter(m => m.k === "i" && live(m)).sort((a, b) => b.rank - a.rank);
    const streamSeq = () => ({ ids: newest(items).map(m => m.id), label: "all discoveries, newest first", back: "set:stream" });
    const linksAmong = ids => { const out = new Set(); for (const l of G.graphData().links) if (ids.has(nid(l.source)) && ids.has(nid(l.target))) out.add(l); return out; };
    G.graphData().links.forEach((l, i) => (l.__i = i));
    function showCard(html) { const box = $("#inspector"); box.innerHTML = `<button class="x" aria-label="Close">×</button>` + html; box.hidden = false; box.scrollTop = 0; }
    function frameIds(ids, ms = 1400) {
      const pts = [...ids].map(id => byId.get(id)).filter(m => m && m.x !== undefined && live(m));
      if (!pts.length) return;
      if (state.form === "earth" && LP.R) return faceGlobe(new Set(pts.map(m => m.id)), null, ms);   // a set on the globe: turn to it
      const c = { x: 0, y: 0, z: 0 };
      for (const m of pts) { c.x += m.x / pts.length; c.y += m.y / pts.length; c.z += m.z / pts.length; }
      const ds = pts.map(m => Math.hypot(m.x - c.x, m.y - c.y, m.z - c.z)).sort((a, b) => a - b);
      const rad = Math.max(30, ds[Math.floor(0.9 * (ds.length - 1))]);
      const cam = G.camera().position, dx = cam.x - c.x, dy = cam.y - c.y, dz = cam.z - c.z, L = Math.hypot(dx, dy, dz) || 1, d = rad * 2.9 + 60;
      G.cameraPosition({ x: c.x + dx / L * d, y: c.y + dy / L * d, z: c.z + dz / L * d }, c, ms);
    }
    // Select a set: light it, frame it, show its card and make it the list to step through.
    function selectSet(key, members, card, opts = {}) {
      const ids = new Set(members.map(m => m.id));
      state.sel = { set: key, id: key }; state.hl = new Set(ids); state.hlLinks = opts.links || linksAmong(ids);
      for (const l of state.hlLinks) { state.hl.add(nid(l.source)); state.hl.add(nid(l.target)); }
      applyHighlight(); pauseOrbit();
      const its = newest(members);
      state.seq = its.length ? { ids: its.map(m => m.id), label: opts.label || key, back: key } : null;
      showCard(card(its));
      if (opts.fly !== false) frameIds(state.hl);
      setQS((key));
    }
    const listOf = (its, n = 12) => its.slice(0, n).map(m => nodeBtn(m.id)).join("") + (its.length > n ? `<p class="muted small">and ${its.length - n} more: step through them with › or Sample.</p>` : "");
    const stepBtns = its => its.length ? `<div class="setacts"><button class="btn sm" data-step="first">Step through ›</button><button class="btn ghost sm" data-sample>⤨ Sample one</button></div>` : `<p class="muted">Nothing here is visible at this point of the timeline or with these filters.</p>`;
    const mixOf = its => {
      const by = {}; for (const m of its) by[m.g] = (by[m.g] || 0) + 1;
      return `<div class="tmix">${Object.entries(by).sort((a, b) => b[1] - a[1]).map(([g, k]) => `<div class="mixrow"><span><i class="dot" style="--c:${topicColor(+g)}"></i>${esc(D.topics[g]?.name || "")}</span><b style="--w:${(100 * k / its.length).toFixed(0)}%;--c:${topicColor(+g)}"></b><em class="mono">${k}</em></div>`).join("")}</div>`;
    };

    function focusTopic(g) {
      const t = D.topics[g]; if (!t) return;
      const all = byTopic[g] || [], dayKey = DAYS.length ? DAYS[DAYS.length - 1].d : "";
      selectSet("topic:" + t.id, all, its => {
        const fresh = its.filter(m => (m.d || "").slice(0, 10) === dayKey).length;
        const out = new Set(); for (const m of all) for (const a of adj.get(m.id) || []) { const o = byId.get(a.id); if (o && o.k === "i" && o.g !== g && a.l.r in D.relations) out.add(a.l); }
        const solo = SL.dom.size === 1 && SL.dom.has(t.id);
        return `<div class="kicker" style="color:${topicColor(g)}">Domain</div><h2>${esc(t.name)}</h2>
          <div class="meta mono"><span>${all.length} discoveries</span><span>${fresh} on the latest day</span><span>${out.size} link${out.size === 1 ? "" : "s"} to other domains</span></div>
          ${t.description ? `<p class="muted">${esc(clip(t.description, 220))}</p>` : ""}
          ${stepBtns(its)}<div class="kicker">Latest arrivals</div>${listOf(its)}
          <p class="setacts"><button class="btn ghost sm" data-solo="${g}" aria-pressed="${solo}">${solo ? "Show every domain" : "Show only this domain"}</button><a class="btn ghost sm" href="${esc(t.u)}">Domain page →</a></p>`;
      }, { label: t.name });
    }
    function focusDay(i) {
      const x = DAYS[i]; if (!x) return;
      const its0 = items.slice(x.from, x.to + 1);
      selectSet("day:" + x.d, its0, its => `<div class="kicker">Arrived on</div><h2>${esc(nice(x.d))}</h2>
          <div class="meta mono"><span>${x.n} discover${x.n === 1 ? "y" : "ies"}</span><span>day ${i + 1} of ${DAYS.length}</span></div>
          ${mixOf(its0)}${stepBtns(its)}<div class="kicker">What arrived</div>${listOf(its, 15)}
          <p class="setacts">${i > 0 ? `<button class="btn ghost sm" data-id="day:${esc(DAYS[i - 1].d)}">‹ Day before</button>` : ""}${i < DAYS.length - 1 ? `<button class="btn ghost sm" data-id="day:${esc(DAYS[i + 1].d)}">Day after ›</button>` : ""}<button class="btn ghost sm" data-upto="${x.to + 1}" title="Move the timeline here: the map as it stood at the end of this day">Show the map as of this day</button></p>`,
        { label: nice(x.d) });
    }
    function focusPlace(i) {
      const c = PLACES[i]; if (!c) return;
      const ex = c.its.filter(geoExact).length, about = c.its.filter(m => m.geo[2] === "a").length;
      selectSet("place:" + c.id, c.its, its => `<div class="kicker">Place on Earth</div><h2>${esc(c.name)}</h2>
          <div class="meta mono"><span>${c.its.length} discoveries</span><span>${about} studied here</span><span>${c.its.length - about} by researchers here</span></div>
          <p class="muted small">Everything placed within about 130 km of here${c.lands.length ? `, in ${esc(c.lands.slice(0, 4).join(", "))}${c.lands.length > 4 ? " and more" : ""}` : ""}. ${ex} located exactly${ex < c.its.length ? `; ${c.its.length - ex} only approximately or by country` : ""}. ${c.how === "most" ? "Named for what most of them name." : c.how === "country" ? "No one city has most of them; it is the only such place in its country." : "No one city has most of them; named for the one most give."}</p>
          ${mixOf(c.its)}${stepBtns(its)}<div class="kicker">Here</div>${listOf(its, 15)}<p><a class="btn ghost sm" href="/world/">Counts by country and region →</a></p>`,
        { label: c.name });
    }
    function focusEdge(l) {
      const s = byId.get(nid(l.source)), t = byId.get(nid(l.target)); if (!s || !t) return;
      if (l.r === "concept") return focus(s.k === "c" ? s : t);
      if (l.r === "evidence") return focus(s.k === "q" ? s : t);
      if (l.r === "pillar" || l.r === "arg") return focus(t.k === "p" ? t : s);
      const rel = D.relations[l.r], kin = l.r === "kin";
      selectSet("edge:" + l.__i, [s, t], () => `<div class="kicker" style="color:${kin ? "var(--ink-3)" : relColor(l.r)}">${kin ? "Kin by meaning" : "Connection · " + esc(relLabel(l.r))}</div>
          <h2>${esc(clip(s.t, 70))} <span class="muted">${kin ? "≈" : "→"}</span> ${esc(clip(t.t, 70))}</h2>
          ${kin ? `<p class="muted">Close in meaning (similarity ${(+(l.w || 0)).toFixed(2)}), with no connection written down${s.g !== t.g ? ": they sit in different domains, which may be worth a look" : ""}.</p>`
                : `${rel?.meaning ? `<p class="muted">${esc(rel.meaning)}</p>` : ""}${l.n ? `<p class="why">${esc(l.n)}</p>` : ""}<p class="small">${l.h ? `✓ Checked by a person, blind${l.m2 ? "; two model families agreed too" : ""}` : `✓ Found independently by two model families${l.r2 ? `; the second read it as “${esc(relLabel(l.r2))}”` : ""}`}.</p>${l.sim != null ? `<div class="meta mono"><span title="How alike the two summaries read. It only chose this pair to be asked about; it is not a measure of the link.">similarity ${(+l.sim).toFixed(2)} · proposed the pair, not a strength</span></div>` : ""}`}
          ${nodeBtn(s.id)}${nodeBtn(t.id)}${stepBtns([s, t])}`, { links: new Set([l]), label: kin ? "this kinship" : "this connection" });
    }
    function focusStrength(st) {
      const its0 = items.filter(m => m.ev === st);
      selectSet("ev:" + st, its0, its => `<div class="kicker">Strength of evidence</div><h2>${esc(st[0].toUpperCase() + st.slice(1))}</h2>
          <div class="meta mono"><span>${its0.length} discoveries</span></div>${mixOf(its0)}${stepBtns(its)}${listOf(its)}`, { label: st + " evidence" });
    }
    function focusPerson(k) {
      const w = D.who?.[k]; if (!w) return false;
      const its0 = w[1].map(id => byId.get(id)).filter(Boolean);
      const fields = (D.rising || []).filter((r, i) => its0.some(m => (m.hz || []).includes(i)));
      const co = {}; for (const m of its0) for (const o of m.pp || []) if (o !== k && D.who[o]) co[o] = (co[o] || 0) + 1;
      selectSet("au:" + k, its0, its => `<div class="kicker">Researcher</div><h2>${esc(w[0])}</h2>
          <div class="meta mono"><span>${its0.length} discover${its0.length === 1 ? "y" : "ies"} on the map</span></div>
          ${mixOf(its0)}${stepBtns(its)}<div class="kicker">Their work here</div>${listOf(its)}
          ${fields.length ? `<div class="kicker">On the horizon</div><div class="tags">${fields.map(r => `<button class="tag" data-id="rise:${esc(r.key)}">↗ ${esc(r.term)}</button>`).join(" ")}</div>` : ""}
          ${Object.keys(co).length ? `<div class="kicker">With</div><div class="tags">${Object.entries(co).sort((a, b) => b[1] - a[1]).slice(0, 8).map(([o]) => `<button class="tag" data-id="au:${esc(o)}">${esc(D.who[o][0])}</button>`).join(" ")}</div>` : ""}
          <p class="setacts"><a class="btn ghost sm" href="/people/${esc(k)}/">Profile →</a></p>`, { label: w[0] });
      return true;
    }
    function focusRise(key) {
      const i = (D.rising || []).findIndex(r => r.key === key), r = D.rising?.[i]; if (!r) return false;
      const its0 = items.filter(m => (m.hz || []).includes(i));
      const ppl = {}; for (const m of its0) for (const o of m.pp || []) if (D.who[o]) ppl[o] = (ppl[o] || 0) + 1;
      selectSet("rise:" + key, its0, its => `<div class="kicker">Rising field · Horizon</div><h2>${esc(r.term)}</h2>
          <div class="meta mono"><span>share of ${esc(r.field || "all")} papers ${pctOf(r.g1)} in ${r.year}</span><span>${(+r.papers).toLocaleString()} papers</span><span>${its0.length} here</span></div>
          <p class="muted">Its share of everything published is growing fast. These are the discoveries here that mention it or read closest to where it was found.</p>
          ${stepBtns(its)}${listOf(its)}
          ${Object.keys(ppl).length ? `<div class="kicker">People behind it</div><div class="tags">${Object.entries(ppl).sort((a, b) => b[1] - a[1]).slice(0, 10).map(([o]) => `<button class="tag" data-id="au:${esc(o)}">${esc(D.who[o][0])}</button>`).join(" ")}</div>` : ""}
          <p class="setacts"><a class="btn ghost sm" href="/horizon/#rise-${esc(key)}">On Horizon →</a></p>`, { label: r.term });
      return true;
    }
    function focusAll(kind) {
      if (kind === "rising") {
        const R = D.rising || [], its0 = items.filter(m => (m.hz || []).length);
        return selectSet("set:rising", its0, its => `<div class="kicker">Horizon</div><h2>${R.length} rising field${R.length === 1 ? "" : "s"}</h2>
            <p class="muted">Ideas from this reading whose share of their own field's papers grew fastest last year. Choose one to see what here belongs to it.</p>
            ${R.map(r => `<button class="nb" data-id="rise:${esc(r.key)}"><i class="glyph">↗</i><span>${esc(r.term)}</span><em class="mono sim">${pctOf(r.g1)}</em></button>`).join("")}
            ${stepBtns(its)}<p class="setacts"><a class="btn ghost sm" href="/horizon/">Horizon →</a></p>`, { label: "rising fields" });
      }
      if (kind === "stream") return selectSet("set:stream", items, its => `<div class="kicker">The stream</div><h2>Everything, newest first</h2>
          <div class="meta mono"><span>${its.length} discoveries in view</span><span>${DAYS.length} days</span></div>
          ${mixOf(its)}${stepBtns(its)}<div class="kicker">Latest arrivals</div>${listOf(its)}`, { label: "all discoveries, newest first", fly: false });
      if (kind === "links") {
        const ls = G.graphData().links.filter(l => l.r in D.relations && linkVisible(l));
        const ends2 = new Set(ls.flatMap(l => [nid(l.source), nid(l.target)]));
        return selectSet("set:links", items.filter(m => ends2.has(m.id)), its => `<div class="kicker">Written connections</div><h2>${ls.length} connection${ls.length === 1 ? "" : "s"} between discoveries</h2>
            <p class="muted">Links one model wrote down after reading both sides and a model of another family, shown the pair blind, also found. Choose one to see why.</p>
            ${ls.sort((a, b) => relRank(a.r) - relRank(b.r)).slice(0, 14).map(l => `<button class="nb" data-id="edge:${l.__i}"><i class="kinline" style="border-top:2px solid ${relColor(l.r)}"></i><span><span class="rel mono">${esc(relLabel(l.r))}</span> ${esc(clip(byId.get(nid(l.source))?.t, 44))} → ${esc(clip(byId.get(nid(l.target))?.t, 44))}</span></button>`).join("")}
            ${stepBtns(its)}`, { links: new Set(ls), label: "connected discoveries" });
      }
      if (kind === "concepts" || kind === "questions") {
        const k = kind === "concepts" ? "c" : "q";
        if (!state.layers[k]) { state.layers[k] = true; syncPop(); refresh(); }
        const ns = D.nodes.filter(n => n.k === k && live(n) && (k === "c" || n.st === "open")).sort((a, b) => (b.n || b.ev || 0) - (a.n || a.ev || 0));
        const its0 = [...new Set(ns.flatMap(n => (adj.get(n.id) || []).map(a => byId.get(a.id)).filter(m => m && m.k === "i")))];
        state.sel = { set: "set:" + kind, id: "set:" + kind }; state.hl = new Set(ns.map(n => n.id)); state.hlLinks = new Set();
        applyHighlight(); pauseOrbit();
        const its = newest(its0);
        state.seq = its.length ? { ids: its.map(m => m.id), label: kind === "concepts" ? "discoveries sharing a concept" : "evidence for open questions", back: "set:" + kind } : null;
        showCard(`<div class="kicker ${k === "q" ? "gold" : ""}">${kind === "concepts" ? "Shared concepts" : "Open questions"}</div><h2>${ns.length} ${kind === "concepts" ? "concepts joining discoveries" : "questions still open"}</h2>
          ${ns.slice(0, 16).map(n => nodeBtn(n.id, `<em class="mono sim">${k === "c" ? n.n : n.ev}</em>`)).join("")}${stepBtns(its)}`);
        frameIds(state.hl);
        setQS(("set:" + kind));
      }
    }

    // Stepping: ‹ › walk the current list, Sample jumps to a random discovery in it (or anywhere, with nothing chosen).
    function streamBar(n) {
      const sq = state.seq, at = sq ? sq.ids.indexOf(n.id) : -1; if (at < 0) return "";
      return `<div class="stream" role="group" aria-label="Step through ${esc(sq.label)}"><button data-step="-1" aria-label="Previous" title="Previous (←)"${at === 0 ? " disabled" : ""}>‹</button>`
        + `<button class="sq" data-id="${esc(sq.back)}" title="Back to the whole list">${at + 1} of ${sq.ids.length} · ${esc(sq.label)}</button>`
        + `<button data-step="1" aria-label="Next" title="Next (→)"${at === sq.ids.length - 1 ? " disabled" : ""}>›</button>`
        + `<button data-sample aria-label="A random one from this list" title="A random one from this list (R)">⤨</button></div>`;
    }
    function step(d) {
      const sq = state.seq; if (!sq || !sq.ids.length) return;
      const cur = state.sel && state.sel.k === "i" ? sq.ids.indexOf(state.sel.id) : -1;
      const k = d === "first" ? 0 : Math.max(0, Math.min(sq.ids.length - 1, cur + d));
      if (k !== cur) focus(byId.get(sq.ids[k]));
    }
    function sample() {
      const sq = state.seq && state.seq.ids.length > 1 ? state.seq : streamSeq();
      if (!sq.ids.length) return;
      if (state.seq !== sq) state.seq = sq;
      const cur = state.sel && state.sel.k === "i" ? state.sel.id : null;
      let id; do id = sq.ids[Math.floor(Math.random() * sq.ids.length)]; while (id === cur && sq.ids.length > 1);
      focus(byId.get(id));
    }
    // Other discoveries drawn within a few pixels of this one: in a dense knot, the ones a click could not reach.
    const _p = new THREE.Vector3();
    const screenOf = o => { _p.set(o.x, o.y, o.z).project(G.camera()); return _p.z > 1 ? null : [(_p.x + 1) * el.clientWidth / 2, (1 - _p.y) * el.clientHeight / 2]; };
    function nearOnScreen(n, px) {
      const a = n.x !== undefined && screenOf(n); if (!a) return [];
      const out = [];
      for (const m of D.nodes) { if (m === n || m.x === undefined || !nodeVisible(m) || behindGlobe(m)) continue; const b = screenOf(m); if (b && Math.hypot(a[0] - b[0], a[1] - b[1]) < px) out.push([Math.hypot(a[0] - b[0], a[1] - b[1]), m]); }
      return out.sort((x, y) => x[0] - y[0]).map(x => x[1]);
    }

    // ── picking: everything drawn besides the nodes ─────────
    const ray = new THREE.Raycaster(), ndc = new THREE.Vector2();
    const RANK = { hub: 0, theme: 1, topic: 1, now: 2, place: 2, edge: 3, day: 4, region: 6 };
    const shown = o => { for (let x = o; x; x = x.parent) if (x.visible === false) return false; return !(o.material && o.material.opacity < 0.05); };
    const segD = (px, py, ax, ay, bx, by) => { const dx = bx - ax, dy = by - ay, L = dx * dx + dy * dy || 1, t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / L)); return Math.hypot(px - ax - t * dx, py - ay - t * dy); };
    function pickEdge(px, py, tol = 4) {
      let best = null, bd = tol;
      for (const e of E) {
        if (e.a < 0.05 || (e.l.r === "kin" && !state.hlLinks.has(e.l))) continue;   // faint kinship threads only once lit
        let prev = null;
        for (let j = 0; j < K; j++) {
          const w = { x: e.pts[j * 3], y: e.pts[j * 3 + 1], z: e.pts[j * 3 + 2] };
          if (behindGlobe(w)) { prev = null; continue; }   // the part of an arc the globe hides cannot be clicked
          const q = screenOf(w);
          if (q && prev) { const d = segD(px, py, prev[0], prev[1], q[0], q[1]); if (d < bd) { bd = d; best = e; } }
          prev = q;
        }
      }
      return best && { k: "edge", l: best.l };
    }
    function pickAt(cx, cy, ranked) {
      const r = el.getBoundingClientRect(), px = cx - r.left, py = cy - r.top;
      ndc.set(px / r.width * 2 - 1, -(py / r.height) * 2 + 1);
      const cam = G.camera(); ray.setFromCamera(ndc, cam); ray.camera = cam;
      const dist = cam.position.distanceTo(controls.target);
      // Rings and strands cross the whole view, so they take a precise aim (3px); empty space still clears a choice.
      ray.params.Line.threshold = 3 * dist * 2 * Math.tan(cam.fov * Math.PI / 360) / r.height;
      const objs = [];
      for (const root of [hubG, guides, nowG]) root.traverse(o => o.userData.pick && !o.isGroup && shown(o) && objs.push(o));
      tLabels.forEach(o => shown(o) && objs.push(o)); neb.forEach(b => { shown(b.lab) && objs.push(b.lab); shown(b.m) && objs.push(b.m); });
      let best = null;
      for (const h of ray.intersectObjects(objs, false)) {
        // Text is aimed at precisely, so any label beats a shape under it (a forming hub's faint halo is wide); among
        // labels the nearest, drawn in front, wins (hits come nearest first); among shapes, the more specific kind.
        const p = h.object.userData.pick, rk = h.object.isSprite ? 0 : 1 + (RANK[p.k] ?? 9);
        if (!best || rk < best.rk) best = { rk, p };
      }
      if (!best || best.rk > 1 + RANK.edge) { const e = pickEdge(px, py); if (e) best = { rk: 1 + RANK.edge, p: e }; }
      return ranked ? best : best && best.p;
    }
    function act(p) {
      if (!p) return false;
      if (p.k === "hub") focusHub(p.i);
      else if (p.k === "topic") focusTopic(p.g);
      else if (p.k === "theme" || p.k === "region") focusTheme(p.i);
      else if (p.k === "day") focusDay(p.i);
      else if (p.k === "place") focusPlace(p.i);
      else if (p.k === "now") focusDay(DAYS.indexOf(dayOf(state.upto - 1)));
      else if (p.k === "edge") focusEdge(p.l);
      return true;
    }
    G.onBackgroundClick(e => { if (e?.pointerType === "touch") return; if (!act(pickAt(e.clientX, e.clientY))) clearFocus(); });
    // On the globe a click can pass through the Earth to a discovery on its far side: that one is hidden, so the click
    // goes to whatever is drawn at that spot instead (a place's name, a ring), as a click on open space would.
    // A place's name is drawn over everything on the globe, so a click on the name goes to the place, not to a dot it covers.
    G.onNodeClick((n, e) => {
      if (e?.pointerType === "touch") return;
      const hit = state.form === "earth" ? pickAt(e.clientX, e.clientY, true) : null;
      if (hit && hit.rk === 0 && hit.p.k === "place") return act(hit.p);
      if (!behindGlobe(n)) return focus(n);
      if (!act(hit ? hit.p : pickAt(e.clientX, e.clientY))) clearFocus();
    });

    // ── touch: a finger is wider than anything drawn ─────────
    // On a phone a tap is not left to the 3D library's exact hit, which any wobble of the finger cancels and any label or
    // line in front of a dot intercepts. A tap is one finger that moves under TAP_SLOP px and lifts within TAP_MS; every
    // other touch turns, pans or zooms the map and selects nothing. A tap goes, in order, to a dot right under the finger,
    // the label it is on, the nearest dot within a fingertip's reach, then a hub, ring or link under it; otherwise it clears
    // the selection. The card lists the other dots within reach ("Also here on the map"), so a crowded spot never hides one.
    const TAP = { id: null, x: 0, y: 0, t: 0, moved: 0, multi: false };
    function nearestDot(px, py) {
      let best = null, bd = Infinity;
      for (const m of D.nodes) {
        if (m.x === undefined || !nodeVisible(m) || behindGlobe(m)) continue;
        const q = screenOf(m); if (!q) continue;
        const d = Math.hypot(q[0] - px, q[1] - py); if (d < bd) { bd = d; best = m; }
      }
      return best && { n: best, d: bd };
    }
    function touchPick(cx, cy) {
      const r = el.getBoundingClientRect(), px = cx - r.left, py = cy - r.top;
      const dot = nearestDot(px, py), shape = pickAt(cx, cy, true);
      if (dot && dot.d <= DEAD_ON) return { node: dot.n, d: dot.d };
      if (shape && shape.rk === 0) return { p: shape.p };          // squarely on a label's text
      if (dot && dot.d <= REACH) return { node: dot.n, d: dot.d };
      return shape ? { p: shape.p } : null;
    }
    // The browser follows a tap with a click at the same spot; by then the card may have opened under the finger, so that
    // one click is swallowed.
    let ghost = null;
    document.addEventListener("click", e => {
      if (ghost && performance.now() - ghost.t < 700 && Math.hypot(e.clientX - ghost.x, e.clientY - ghost.y) < 30) { e.preventDefault(); e.stopPropagation(); }
      ghost = null;
    }, true);
    function touchTap(cx, cy) {
      ghost = { x: cx, y: cy, t: performance.now() };
      const t = touchPick(cx, cy);
      if (window.CEmap && CEmap.lastTap) Object.assign(CEmap.lastTap, t ? (t.node ? { picked: t.node.id, d: Math.round(t.d) } : { picked: t.p.k }) : { picked: null });
      if (t && t.node) focus(t.node);
      else if (!(t && act(t.p))) clearFocus();
    }
    el.addEventListener("pointerdown", e => {
      touchMode = e.pointerType === "touch";
      if (!touchMode) return;
      tip.hidden = true;
      if (TAP.id !== null && performance.now() - TAP.t < 3000) { TAP.multi = true; return; }   // a second finger: a pinch
      Object.assign(TAP, { id: e.pointerId, x: e.clientX, y: e.clientY, t: performance.now(), ts: e.timeStamp, moved: 0, multi: false });
    }, { passive: true, capture: true });
    el.addEventListener("pointermove", e => {
      if (e.pointerId === TAP.id) TAP.moved = Math.max(TAP.moved, Math.hypot(e.clientX - TAP.x, e.clientY - TAP.y));
    }, { passive: true, capture: true });
    // How long the finger was down is read from the touches' own times, not from when this page got round to them, so
    // a busy frame on a slow phone does not turn a quick tap into a long press.
    const touchEnd = e => {
      if (e.pointerType !== "touch" || e.pointerId !== TAP.id) return;
      const ms = e.timeStamp && TAP.ts ? e.timeStamp - TAP.ts : performance.now() - TAP.t;
      const tap = e.type === "pointerup" && !TAP.multi && TAP.moved < TAP_SLOP && ms < TAP_MS;
      TAP.id = null;
      window.CEmap && (CEmap.lastTap = { tap, ms: Math.round(ms), moved: Math.round(TAP.moved), multi: TAP.multi });
      if (tap) touchTap(e.clientX, e.clientY);
    };
    el.addEventListener("pointerup", touchEnd, { passive: true, capture: true });
    el.addEventListener("pointercancel", touchEnd, { passive: true, capture: true });
    // Hover: the same picks get a pointer and a short label, like the nodes do.
    const tip = document.createElement("div"); tip.className = "map-tip"; tip.hidden = true; document.body.appendChild(tip);
    const tipText = p => {
      if (p.k === "hub") { const h = HUBS[p.i]; return h && ["Emerging hub · " + (HUBKIND[h.kind] || h.kind), `${h.t} · ${h.n} discoveries`]; }
      if (p.k === "topic") return ["Domain", `${D.topics[p.g]?.name} · ${(byTopic[p.g] || []).length} discoveries`];
      if (p.k === "theme" || p.k === "region") return ["Theme", themes[p.i]?.label];
      if (p.k === "day") { const x = DAYS[p.i]; return x && ["Day", `${nice(x.d)} · ${x.n} arrived`]; }
      if (p.k === "now") { const x = dayOf(state.upto - 1); return ["The timeline is here", `${nice(x.d)} · choose to see that day`]; }
      if (p.k === "edge") { const l = p.l, a = byId.get(nid(l.source)), b = byId.get(nid(l.target)); return [l.r === "kin" ? "kin by meaning" : l.r in D.relations ? relLabel(l.r) : l.r, `${clip(a?.t, 40)} — ${clip(b?.t, 40)}`]; }
    };
    let overNode = null, hoverAt = 0, hoverRaf = 0;
    G.onNodeHover(n => { if (n && behindGlobe(n)) n = null; overNode = n; el.style.cursor = n ? "pointer" : "grab"; if (n) tip.hidden = true; });
    el.addEventListener("pointermove", e => {
      if (e.buttons || overNode || hoverRaf || performance.now() - hoverAt < 90) return;
      hoverRaf = requestAnimationFrame(() => {
        hoverRaf = 0; hoverAt = performance.now();
        const p = !overNode && pickAt(e.clientX, e.clientY), t = p && tipText(p);
        el.style.cursor = p ? "pointer" : overNode ? "pointer" : "grab";
        if (!t) { tip.hidden = true; return; }
        tip.innerHTML = `<div class="tt"><span class="mono">${esc(t[0])}</span><b>${esc(t[1] || "")}</b></div>`;
        tip.style.left = Math.min(innerWidth - 320, e.clientX + 14) + "px"; tip.style.top = e.clientY + 14 + "px"; tip.hidden = false;
      });
    });
    el.addEventListener("pointerleave", () => (tip.hidden = true));
    // For the browser tests: where a hub, a day or a domain's label sits on screen, and what a click there picks.
    Object.assign(window.CEmap, {
      pickAt, pauseOrbit, sel: () => state.sel && (state.sel.id || null), seq: () => state.seq && { n: state.seq.ids.length, label: state.seq.label },
      at: (k, i) => { const o = [];
        if (k === "now" && i === "edge") {  // a point of the present-moment ring that nothing is drawn over, for when labels cover its date
          if (!nowEdge || !shown(nowEdge)) return null; const r = el.getBoundingClientRect(), R = nowDisc.userData.R; let front = null;
          for (let j = 0; j < 72; j++) {    // from the front, alternately left and right
            const t = Math.PI / 2 + (j % 2 ? 1 : -1) * Math.ceil(j / 2) * Math.PI / 36;
            nowEdge.localToWorld(_p.set(R * Math.cos(t), R * Math.sin(t), 0)); const q = screenOf(_p); if (!q) continue;
            const x = q[0] + r.left, y = q[1] + r.top; front = front || [x, y];
            if (q[0] < 2 || q[1] < 2 || q[0] > r.width - 2 || q[1] > r.height - 2 || document.elementFromPoint(x, y)?.tagName !== "CANVAS") continue;
            if (pickAt(x, y)?.k === "now") return [x, y];
          }
          return front; } for (const root of [hubG, guides, nowG]) root.traverse(x => x.userData.pick && x.userData.pick.k === k && (x.userData.pick.i ?? x.userData.pick.g) === i && !x.isGroup && shown(x) && o.push(x));
        if (k === "topic") shown(tLabels[i]) && !tLabels[i].__culled && o.push(tLabels[i]);
        const x = o.find(y => y.isSprite && !y.__culled && y.material.opacity >= 0.3) || o.find(y => y.isMesh) || o.find(y => y.isLine); if (!x) return null; x.getWorldPosition(_p); const dist = _p.distanceTo(G.camera().position), q = screenOf(_p); if (!q) return null; const r = el.getBoundingClientRect();
        const lift = x.isSprite && x.center && x.center.y !== 0.5 ? (0.5 - x.center.y) * x.scale.y * (el.clientHeight / (2 * Math.tan(G.camera().fov * Math.PI / 360))) / dist : 0;
        const cx = q[0] + r.left, cy = q[1] + r.top - lift;
        // The projected anchor can be outside the actual sprite after decluttering.
        // Return only a point the production picker identifies as this target.
        for (const dy of [0, -4, 4, -8, 8]) for (const dx of [0, -4, 4, -8, 8]) {
          const px = cx + dx, py = cy + dy, hit = pickAt(px, py);
          if (hit && hit.k === k && (hit.i ?? hit.g) === i &&
              document.elementFromPoint(px, py)?.tagName === "CANVAS") return [px, py];
        }
        if (k === "day") {
          for (const line of o.filter(y => y.isLine)) {
            const pos = line.geometry.attributes.position;
            for (let j = 0; j < pos.count; j += 2) {
              line.localToWorld(_p.fromBufferAttribute(pos, j));
              const pt = screenOf(_p); if (!pt) continue;
              const px = pt[0] + r.left, py = pt[1] + r.top, hit = pickAt(px, py);
              if (hit?.k === "day" && hit.i === i &&
                  document.elementFromPoint(px, py)?.tagName === "CANVAS") return [px, py];
            }
          }
        }
        return [cx, cy]; },
    });

    document.addEventListener("click", e => {
      if (e.target.closest("#inspector .x")) { clearFocus(); return; }
      const st = e.target.closest("[data-step]"); if (st) { e.preventDefault(); step(st.dataset.step === "first" ? "first" : +st.dataset.step); return; }
      if (e.target.closest("[data-sample]")) { e.preventDefault(); sample(); return; }
      const fg = e.target.closest("[data-form-go]");   // from a discovery's card: the same discovery, in another form
      if (fg) { e.preventDefault(); const n = state.sel && state.sel.k === "i" ? state.sel : null; setForm(fg.dataset.formGo); if (n) setTimeout(() => focus(n), 1750); return; }
      const so = e.target.closest("[data-solo]");
      if (so) { e.preventDefault(); const g = +so.dataset.solo, id = D.topics[g]?.id; SL.dom = SL.dom.size === 1 && SL.dom.has(id) ? new Set() : new Set([id]); afterSlice(); return; }
      const up = e.target.closest("[data-upto]");
      if (up) { e.preventDefault(); time.value = +up.dataset.upto; scrub(); follow(+up.dataset.upto, 900); return; }
      const ly = e.target.closest("[data-lyr]");
      if (ly) {
        e.preventDefault();
        const k = ly.dataset.lyr, chk = k === "k" ? $("#kinOn") : null;
        if (chk) { chk.checked = !chk.checked; chk.dispatchEvent(new Event("change")); } else toggleLayer(k);
        renderLegend(D, state.color, lensCtx); $(`#legend [data-lyr="${k}"]`)?.focus(); return;
      }
      const b = e.target.closest("[data-id]"); if (!b) return;
      const id = b.dataset.id;
      const ti = id.startsWith("theme:") ? themes.findIndex(t => "theme:" + t.id === id) : -1;
      const hi = id.startsWith("hub:") ? HUBS.findIndex(h => h.id === id) : -1;
      if (hi >= 0) { e.preventDefault(); focusHub(hi); return; }
      if (ti >= 0) { e.preventDefault(); if (!state.layers.t) { state.layers.t = true; syncPop(); } focusTheme(ti); return; }
      if (openKey(id)) { e.preventDefault(); $("#findResults").innerHTML = ""; return; }
      if (byId.get(id)) { e.preventDefault(); focus(byId.get(id)); $("#findResults").innerHTML = ""; }
    });
    // Keys of the form "topic:sound", "day:2026-12-13", "edge:12", "ev:strong", "set:stream", "au:<person>", "rise:<field>": also used in ?focus= links.
    function openKey(id) {
      const [k, v] = [id.slice(0, id.indexOf(":")), id.slice(id.indexOf(":") + 1)];
      if (k === "topic") { const g = D.topics.findIndex(t => t.id === v); if (g < 0) return false; focusTopic(g); return true; }
      if (k === "day") { const i = DAYS.findIndex(x => x.d === v); if (i < 0) return false; focusDay(i); return true; }
      if (k === "place") { const i = PLACES.findIndex(c => c.id === v); if (i < 0) return false; focusPlace(i); return true; }
      if (k === "edge") { const l = G.graphData().links[+v]; if (!l) return false; focusEdge(l); return true; }
      if (k === "ev") { focusStrength(v); return true; }
      if (k === "set") { focusAll(v); return true; }
      if (k === "au") return focusPerson(v);
      if (k === "rise") return focusRise(v);
      return false;
    }
    addEventListener("keydown", e => {
      if (/INPUT|SELECT|TEXTAREA/.test(document.activeElement?.tagName) || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "ArrowRight" && state.sel?.k === "i") { e.preventDefault(); step(1); }
      else if (e.key === "ArrowLeft" && state.sel?.k === "i") { e.preventDefault(); step(-1); }
      else if (e.key === "r" || e.key === "R") { e.preventDefault(); sample(); }
    });
    // The counts along the top open their sets.
    document.querySelectorAll("#ticker [data-id]").forEach(b => (b.disabled = false));

    // ── find ─────────────────────────────────────────────────
    const find = $("#find"), res = $("#findResults");
    find.addEventListener("input", () => {
      const q = find.value.trim().toLowerCase();
      if (!q) { res.innerHTML = ""; return; }
      const hits = D.nodes.filter(n => n.t.toLowerCase().includes(q) || (n.s || "").toLowerCase().includes(q))
        .sort((a, b) => (b.t.toLowerCase().includes(q) - a.t.toLowerCase().includes(q)) || (b.deg || b.n || 0) - (a.deg || a.n || 0)).slice(0, 8);
      // People and rising fields are found too, each opening its set.
      const ppl = Object.entries(D.who || {}).filter(([, w]) => w[0].toLowerCase().includes(q)).sort((a, b) => b[1][1].length - a[1][1].length).slice(0, 4)
        .map(([k, w]) => `<button class="nb" data-id="au:${esc(k)}"><i class="glyph" aria-hidden="true">☺</i><span>${esc(w[0])} <em class="muted">researcher · ${w[1].length}</em></span></button>`);
      const fields = (D.rising || []).filter(r => r.term.toLowerCase().includes(q)).slice(0, 3)
        .map(r => `<button class="nb" data-id="rise:${esc(r.key)}"><i class="glyph" aria-hidden="true">↗</i><span>${esc(r.term)} <em class="muted">rising field</em></span></button>`);
      const all = [...fields, ...hits.map(n => nodeBtn(n.id)), ...ppl];
      res.innerHTML = all.length ? all.join("") : `<div class="muted small">No match yet.</div>`;
    });
    find.addEventListener("keydown", e => { if (e.key === "Enter") res.querySelector("[data-id]")?.click(); });
    addEventListener("keydown", e => {
      if (e.key === "/" && document.activeElement !== find) { e.preventDefault(); find.focus(); }
      if (e.key === "Escape") { const inInsp = insp?.contains(document.activeElement) || FEED.holds(document.activeElement); clearFocus(); if (!inInsp) find.blur(); res.innerHTML = ""; }
    });

    // ── filters + timeline ───────────────────────────────────
    const refresh = () => { G.nodeVisibility(G.nodeVisibility()); rebuildLinks(); placeTerritories(); };
    function toggleLayer(k, on = !state.layers[k]) {
      state.layers[k] = on; saveLens(); refresh(); if (k === "h") drawHubs();
      renderLegend(D, state.color, lensCtx); syncPop();
    }
    // An open card follows the filters: a set, hub or theme opens again on what is left (its counts, its list and
    // what the arrows step through); a chosen discovery keeps its place, stepping through what passes.
    function refreshSel() {
      const k = lastFocus;
      if (!state.sel) return;
      if (state.sel.k) {
        if (state.seq) state.seq = state.seq.back === "set:stream" ? streamSeq() : { ...state.seq, ids: state.seq.ids.filter(id => { const m = byId.get(id); return m && live(m); }) };
        return;
      }
      if (!k) return;
      const hi = k.startsWith("hub:") ? HUBS.findIndex(h => h.id === k) : -1, ti = k.startsWith("theme:") ? themes.findIndex(t => "theme:" + t.id === k) : -1;
      if (hi >= 0) focusHub(hi); else if (ti >= 0) focusTheme(ti); else openKey(k);
    }
    afterSlice = () => {
      recompute();
      G.nodeVisibility(G.nodeVisibility()); applyHighlight(); placeNow(); drawRibbon();
      refreshSel(); renderSlicers(); setQS(lastFocus); FEED.render();
    };
    const onSlice = e => {
      const b = e.target.closest("button"); if (!b) return;
      const d = b.dataset;
      if (d.pop) { e.stopPropagation(); return openPop === d.pop ? closePop() : showPop(d.pop); }
      if (d.sf) { const set = SL[d.sf]; set.has(d.v) ? set.delete(d.v) : set.add(d.v); return afterSlice(); }
      if (d.unset) { if (d.unset === "rel") state.rel.add(d.v); else if (SL[d.unset] instanceof Set) SL[d.unset].delete(d.v); else SL[d.unset] = false; return afterSlice(); }
      if (d.sclear) { clearSlices(d.sclear); return afterSlice(); }
      if ("fol" in d) { SL.fol = !SL.fol; return afterSlice(); }
      if ("conn" in d) { SL.conn = !SL.conn; return afterSlice(); }
      if (d.rel) { state.rel.has(d.rel) ? state.rel.delete(d.rel) : state.rel.add(d.rel); return afterSlice(); }
      if (d.layer) return toggleLayer(d.layer);
      if ("kin" in d) { const c = $("#kinOn"); if (c) { c.checked = !c.checked; c.dispatchEvent(new Event("change")); } return syncPop(); }
      if ("fade" in d) { state.fade = !state.fade; saveLens(); return afterSlice(); }
    };
    for (const id of ["#filters", "#slicePop", "#sliceBar"]) $(id)?.addEventListener("click", onSlice);
    document.addEventListener("pointerdown", e => { if (openPop && !e.target.closest("#slicePop, [data-pop]")) closePop(); });
    document.addEventListener("keydown", e => { if (e.key === "Escape" && openPop) { e.stopPropagation(); closePop(true); } }, true);
    addEventListener("resize", () => openPop && placePop());
    if (FOLK.length) fetch("/people/index.json").then(r => r.ok ? r.json() : {}).then(ix => {
      FOL = new Set(FOLK.flatMap(k => (ix[k]?.i || []).map(x => x[0])));
      if (SL.fol) afterSlice(); else renderSlicers();
    }).catch(() => {});
    renderSlicers();
    // Lens controls.
    const colorBy = $("#colorBy"), arrangeBy = $("#arrangeBy");
    const recolor = () => {
      for (const n of items) if (n.__core) { const c = nodeColor(n); n.__core.material.color.set(c); n.__glow.material.color.set(c); }
      neb.forEach((b, i) => { b.m.material.color.set(nebColor(i)); b.lab.color = state.color === "theme" ? themeColor(i) : T.ink2; });
      renderLegend(D, state.color, lensCtx);
      rebuildLinks();
    };
    // Labels: the same setting as on the Settings page, here where its effect can be seen.
    const labelsBy = $("#labelsBy");
    if (labelsBy) {
      const sync = () => { labelsBy.value = ["all", "none"].includes(P().labels) ? P().labels : "hubs"; };
      sync(); addEventListener("ce:prefs", sync);
      labelsBy.addEventListener("change", () => CE.set("labels", labelsBy.value));
    }
    if (colorBy) {
      colorBy.value = state.color;
      colorBy.addEventListener("change", () => { state.color = colorBy.value; saveLens(); recolor(); });
    }
    if (arrangeBy) {
      arrangeBy.value = state.arrange; arrangeBy.disabled = !themes.length;
      arrangeBy.addEventListener("change", () => {
        state.arrange = arrangeBy.value; clearFocus();
        state.layers.t = state.arrange === "theme"; syncPop(); saveLens();
        placeTerritories(); if (state.form !== "constellation") return setForm("constellation"); refit = true; G.d3ReheatSimulation();
      });
    }
    recolor();
    const time = $("#time"), tl = $("#timeLabel"), play = $("#play"), rib = $("#timeRib");
    time.max = items.length; time.min = 1; time.value = items.length;
    const showTime = () => {
      const k = +time.value, x = dayOf(k - 1);
      tl.textContent = `${nice(items[k - 1].d)} · ${k}/${items.length}`;
      time.setAttribute("aria-valuetext", `${nice(items[k - 1].d)}, discovery ${k} of ${items.length}`);
      time.title = `${nice(x.d)}: ${x.n} discover${x.n === 1 ? "y" : "ies"} arrived`;
    };
    // The ribbon: one sliver per discovery in its domain's colour, oldest left, with a notch where each day begins.
    // What lies past the timeline's position is faded, so scrubbing shows the map's growth as well as moving the disc.
    function drawRibbon() {
      if (!rib) return;
      const dpr = devicePixelRatio || 1, W = rib.clientWidth, H = rib.clientHeight;
      if (!W || !H) return;
      rib.width = Math.round(W * dpr); rib.height = Math.round(H * dpr);
      const c = rib.getContext("2d"); c.setTransform(dpr, 0, 0, dpr, 0, 0); c.clearRect(0, 0, W, H);
      const pad = 8, BH = H - 16, span = W - 2 * pad, w = span / Math.max(1, items.length), k = +time.value, hidden = state.hidden;
      items.forEach((n, i) => {
        c.globalAlpha = i < k ? (hidden.has(D.topics[n.g]?.id) || (PASS && !PASS.has(n.id)) ? 0.25 : 0.95) : 0.18;
        c.fillStyle = topicColor(n.g); c.fillRect(pad + i * w, 2, Math.max(1, w - (w > 3 ? 0.6 : 0)), BH);
      });
      c.globalAlpha = 1;
      c.fillStyle = T.accent; c.fillRect(pad, BH + 3, k * w, 2);
      // A notch and a date where each day begins, skipping dates that would collide.
      c.font = "10px ui-monospace, 'JetBrains Mono', 'SF Mono', Menlo, monospace"; c.textBaseline = "alphabetic";
      let last = -1e9;
      for (const x of DAYS) {
        const px = pad + x.from * w;
        c.fillStyle = T.ink3; if (x.from) c.fillRect(px - 0.75, 0, 1.5, BH + 6);
        const t = short(x.d), tw = c.measureText(t).width;
        if (px - last < tw + 10 || px + tw > W) continue;
        c.fillStyle = x.from <= k - 1 ? T.ink2 : T.ink3; c.fillText(t, px + 3, H - 1); last = px;
      }
    }
    const scrub = () => { state.upto = +time.value; showTime(); recompute(); refresh(); placeNow(); drawRibbon(); if (PASS || openPop) renderSlicers(); FEED.render(); };
    showTime(); requestAnimationFrame(drawRibbon);
    addEventListener("resize", drawRibbon);
    time.addEventListener("input", scrub);
    let timer = null;
    // On the spiral the camera climbs with the replay, so the newest layer is always in view.
    const follow = (k, ms) => {
      if (state.form !== "spiral" || !LP.H) return;
      const cam = G.camera().position, tg = controls.target, y = yAt(k - 1), dy = y - tg.y;
      G.cameraPosition({ x: cam.x, y: cam.y + dy, z: cam.z }, { x: tg.x, y, z: tg.z }, ms);
    };
    const stop = () => { clearInterval(timer); timer = null; play.textContent = "▶ Replay"; };
    play.addEventListener("click", () => {
      if (timer) return stop();
      clearFocus(); controls.autoRotate = orbitOn();
      let k = +time.value >= items.length ? 1 : +time.value; play.textContent = "❚❚ Pause";
      time.value = k; scrub(); follow(k, 700);
      timer = setInterval(() => {
        time.value = k; scrub(); follow(k, 0);
        if (++k > items.length) { stop(); if (state.form === "spiral") frameView(1400); }
      }, Math.max(40, 9000 / items.length));
    });
    // First visit: the map grows from its first discovery to today in a few seconds. Later visits replay only what
    // arrived since. Any touch, scroll or key ends it at once; reduced motion, a shared view or a focus link skip it.
    const params = new URLSearchParams(location.search);
    const seenKey = "ce:mapSeen", seen = (() => { try { return localStorage.getItem(seenKey); } catch { return null; } })();
    try { localStorage.setItem(seenKey, items.at(-1).d); } catch {}
    const k0 = seen == null || params.has("intro") ? 1 : items.findIndex(n => n.d > seen) + 1;
    const introOk = params.has("intro") || (!navigator.webdriver && !reduce && !params.has("focus") && !params.has("form") && !slicedAtStart && state.form === "spiral");
    let introOn = false;
    function intro(from) {
      const n = items.length, dur = Math.min(4200, 1000 + (n - from) * 22);
      const pill = document.createElement("div");
      pill.className = "intro-pill glass"; pill.setAttribute("role", "status");
      pill.textContent = from <= 1 ? `Watch ${n} discoveries arrive · tap to skip` : `✦ ${n - from + 1} new since your last visit`;
      $("#hud").appendChild(pill);
      // On a phone the panels fill the top of the screen: sit just above the dock instead.
      const dock = document.querySelector(".dock");
      if (innerWidth < 700 && dock) { pill.style.top = "auto"; pill.style.bottom = Math.round(innerHeight - dock.getBoundingClientRect().top + 10) + "px"; }
      introOn = true;
      const evs = ["pointerdown", "wheel", "keydown", "touchstart"];
      const end = skip => {
        if (!introOn) return; introOn = false;
        evs.forEach(e => removeEventListener(e, skipper, true));
        time.value = n; scrub(); if (skip) frameView(600);
        pill.classList.add("out"); setTimeout(() => pill.remove(), skip ? 400 : 2400);
      };
      const skipper = () => end(true);
      evs.forEach(e => addEventListener(e, skipper, { capture: true, passive: true }));
      time.value = from; scrub(); frameView(0);   // the whole spiral stays in view while it fills
      let t0 = 0, last = from, lastAt = 0;
      const step = now => {
        if (!introOn) return;
        t0 ||= now;
        const p = Math.min(1, (now - t0) / dur), k = Math.round(from + (n - from) * (1 - Math.pow(1 - p, 3)));
        if (k !== last && now - lastAt > 45) { last = k; lastAt = now; time.value = k; scrub(); }
        if (p < 1) requestAnimationFrame(step); else end(false);
      };
      setTimeout(() => requestAnimationFrame(step), 700);
    }
    if (introOk && k0 >= 1 && k0 <= items.length) { time.value = k0; scrub(); setTimeout(() => intro(k0), 50); }
    requestAnimationFrame(() => requestAnimationFrame(posterOff));

    window.CEintro = { on: () => introOn };
    window.CEtime = { days: () => DAYS.map(x => ({ d: x.d, n: x.n })), upto: () => state.upto,
      // the spiral's ring labels as drawn: text, height in the world, and where they fall on screen
      marks: () => guides.children.filter(o => typeof o.text === "string" && o.userData.pick?.k === "day").map(o => {
        const v = o.getWorldPosition(new THREE.Vector3()).project(G.camera());
        return { t: o.text, shown: o.material.opacity > 0.05 && o.scale.y > 0.01, y: o.position.y, sx: Math.round((v.x + 1) / 2 * innerWidth), sy: Math.round((1 - v.y) / 2 * innerHeight) }; }),
      band: r => wfrac(r), bands: () => WARP.bands, recent: () => DAYS.length - WARP.r0, nowY: () => nowG.visible ? nowG.position.y : null, set: k => { time.value = k; scrub(); } };

    // ── animation: fresh discoveries pulse, questions turn ───
    let frame = 0;
    FEED.live();
    (function tick() {
      const t = performance.now() / 1000;
      FEED.draw();
      for (const n of D.nodes) {
        if (n.__fresh && n.__glow && !reduce && !anim) n.__glow.scale.setScalar(n.__r * 4.2 * (1 + 0.35 * Math.sin(t * 2.4 + n.__phase)));
        if (n.k === "q" && n.__core && !reduce) n.__core.rotation.y += n.st === "open" ? 0.006 : 0.002;
        if (n.k === "c" && n.__core && !reduce) n.__core.rotation.y += 0.003;
      }
      if (anim) stepAnim(performance.now());
      if (anim || (state.form === "constellation" && performance.now() - lastTick < 400)) layoutLinks();
      if (pulses.length) movePulses(t);
      if (stems) layoutStems();
      if (state.form === "earth" || VO.set) { if (frame % 10 === 5) aimView(); stepView(); placeShells(); if (frame % 15 === 7) placePlaces(); }
      if (++frame % 30 === 0) placeTerritories();
      if (frame % 4 === 0) declutterHubs(reduce);
      if (frame % 6 === 3) declutterLabels();
      requestAnimationFrame(tick);
    })();

    // ── preferences: theme, glow, labels, motion, node size, hidden topics ──
    function retheme() {
      T = CE.tokens(); reduce = reduceNow(); state.hidden = hiddenTopics(); FEED.render(); recolorNow(); drawHubs(); requestAnimationFrame(drawRibbon);
      G.backgroundColor(T.mapbg); stars.visible = dark(); setBloom();
      for (const n of D.nodes) {
        if (!n.__core) continue;
        if (n.k === "i") { const c = nodeColor(n); n.__core.material.color.set(c); n.__glow.material.color.set(c); resize(n); }
        else if (n.k === "c") n.__core.material.color.set(n.__bridge ? T.accent : T.ink3);
        else if (n.k === "t") { n.__core.material.color.set(T.accent); n.__glow.material.color.set(T.accent); n.__ring.material.color.set(T.accent); }
        else if (n.k === "p") { n.__core.material.color.set(pillarColor(n)); n.__glow.material.color.set(pillarColor(n)); }
        else { n.__core.material.color.set(T.goldMark); n.__glow.material.color.set(T.goldMark); }
        if (n.__glow) n.__glow.visible = dark();
        if (n.__label) n.__label.color = labelColor(n.__label.__role);
      }
      tLabels.forEach((s, i) => { s.color = topicColor(i); s.__op0 = dark() ? 0.45 : 0.7; s.material.opacity = s.__op0 * (s.__fade ?? 1); });
      controls.autoRotate = orbitOn() && !state.sel;
      eMat.blending = pMat.blending = dark() ? THREE.AdditiveBlending : THREE.NormalBlending; eMat.needsUpdate = pMat.needsUpdate = true;
      applyHighlight(); refresh();
      recolor(); showGuides();
    }
    addEventListener("ce:prefs", retheme);

    addEventListener("resize", () => { G.width(innerWidth).height(innerHeight); bloom.setSize(innerWidth, innerHeight); aimView(); stepView(true); });
    addEventListener("ce:layout", () => { if (state.form === "earth") aimView(); });
  }

  // ── HUD panels (no WebGL needed) ───────────────────────────
  const pctOf = g1 => `${g1 >= 1 ? "+" : "−"}${Math.round(Math.abs(g1 - 1) * 100)}%`;
  const KIND = { rising: "↗", leap: "✧", theme: "◯", bridge: "⇄", tension: "⚡", frontier: "·", question: "⬡", novel: "✦" };
  function renderToday(D) {
    const box = $("#todayInner"), t = D.today, me = D.persona || {}, name = me.name || "";
    const btn = id => {
      const n = D.nodes.find(x => x.id === id); if (!n) return "";
      const c = n.k === "i" ? `var(--t${(n.g || 0) % 12})` : "var(--gold-mark)";
      return `<button class="nb" data-id="${esc(id)}"><i class="dot" style="--c:${c}"></i><span>${esc(clip(n.t, 78))}</span></button>`;
    };
    // Who is speaking: the engine's own voice, with its current state derived from its records.
    let head = `<div class="persona"><span class="avatar" aria-hidden="true">${esc((name || "·")[0])}</span><div>
      <div class="pname">${esc(name || "The engine")}<span class="pstate">${esc(me.state || "")}</span></div>
      ${me.why ? `<div class="pwhy">${esc(me.why)}</div>` : ""}</div></div>`;
    if (me.thought) head += `<blockquote class="pthought">${esc(me.thought)}</blockquote>`;
    // The engine's question for the site's owner, answered through a prefilled GitHub issue.
    // Asked of the site's owner; anyone can read it, and the owner answers from the Conversation page.
    if (me.ask && !me.ask.replied) head += `<div class="askmini"><div class="kicker gold">${esc(name || "The engine")} wonders</div><p>${esc(me.ask.text)}</p>
      <p class="links mono"><a href="/conversation/">Conversation →</a></p></div>`;
    const tabs = [["latest", "Latest"], ["today", name || "Today"], ["hubs", "Hubs"], ["horizon", "Horizon"], ["notice", "Noticed"], ["themes", "Themes"]]
      .filter(([k]) => (k !== "themes" || (D.themes || []).length) && (k !== "hubs" || (D.hubs || []).length) && (k !== "horizon" || (D.rising || []).length));
    const tabsRow = `<div class="ptabs" role="tablist">${tabs.map(([k, l], i) => `<button role="tab" data-tab="${k}" aria-selected="${i === 0}">${esc(l)}</button>`).join("")}</div>`;

    let notice = (D.insights || []).map(x => `<button class="insight" data-id="${esc(x.focus)}"><i class="k-${x.kind}" aria-hidden="true">${KIND[x.kind] || "·"}</i><span>${esc(x.text)}</span></button>`).join("");
    if (me.note) notice += `<div class="kicker">From my last reflection</div><p class="pnote">${esc(me.note)}</p>`;
    if (me.dropped || me.against) notice += `<p class="muted small">Changing my mind: ${[me.dropped ? `${me.dropped} connection${me.dropped === 1 ? "" : "s"} withdrawn on re-reading lately` : "", me.against ? `${me.against} piece${me.against === 1 ? "" : "s"} of evidence against my own questions` : ""].filter(Boolean).join("; ")}.</p>`;
    if (!notice) notice = `<p class="muted">Not enough on the map yet to notice patterns.</p>`;
    const themesPane = (D.themes || []).map((th, i) => `<button class="theme-row" data-id="theme:${esc(th.id)}"><i class="dot" style="--c:var(--t${i % 8})"></i><span><b>${esc(th.label)}</b><small>${th.size} discoveries${th.new ? ` · ${th.new} new` : ""}${Object.keys(th.topics || {}).length > 1 ? ` · ${Object.keys(th.topics).length} topics` : ""}</small></span></button>`).join("")
      + `<p class="muted small">Themes group discoveries by how alike they read, across topics. Choose one to see it on the map.</p>`;

    const HK = { concept: "idea", circle: "circle", person: "researcher" }, HS = { forming: "✦ forming", growing: "↗ growing", steady: "steady" };
    const hubsPane = (D.hubs || []).map(x => `<button class="theme-row hub-row" data-id="${esc(x.id)}"><i class="dot" style="--c:var(--t${(x.g || 0) % 12})"></i><span><b>${esc(x.t)}</b><small>${HK[x.kind] || x.kind} · ${x.n} discoveries${x.recent ? ` · ${x.recent} lately` : ""} · ${HS[x.state] || ""}</small></span></button>`).join("")
      + `<p class="muted small">Hubs are ideas, circles of researchers and people that keep gathering discoveries. On the time spiral each rises beside the strands and thickens as discoveries join it; press Replay to watch them form.</p>`;

    const horizonPane = (D.rising || []).map(r => `<button class="theme-row" data-id="rise:${esc(r.key)}"><i class="glyph" aria-hidden="true">↗</i><span><b>${esc(r.term)}</b><small>${pctOf(r.g1)} as a share of ${esc(r.field || "all")} papers in ${r.year} · ${(D.nodes.filter(n => (n.hz || []).includes(D.rising.indexOf(r)))).length} here</small></span></button>`).join("")
      + `<p class="muted small">Ideas from ${esc(name || "the engine")}'s reading growing fastest within their own field. Choose one to see the discoveries and people behind it. <a href="/horizon/">Horizon →</a></p>`;

    let h = head;
    if (t) {
      const first = (t.narrative || "").split(/\n\s*\n/)[0];
      h += `<div class="kicker">${nice(t.date)}</div><h1>${esc(t.headline || "The day in discovery")}</h1><p class="lede">${esc(clip(first, 360))}</p>
        <div class="kicker">${t.items.length} new discover${t.items.length === 1 ? "y" : "ies"}</div><div class="list">${t.items.slice(0, 10).map(btn).join("")}</div>`;
    } else {
      h += `<div class="kicker">Today</div><h1>The mind is warming up</h1><p class="lede">The first discoveries arrive within a few hours.</p>`;
    }
    if (D.chasing.length) h += `<div class="kicker gold">Chasing</div><div class="list">${D.chasing.map(btn).join("")}</div>`;
    h += `<p class="links mono"><a href="/today/">Full digest →</a>${D.reflection ? ` <a href="${esc(D.reflection.u)}">Latest reflection →</a>` : ""}</p>`;
    box.innerHTML = tabsRow + `<div class="pane feed" data-pane="latest" aria-label="Discoveries, newest first"></div><div class="pane" data-pane="today" hidden>${h}</div><div class="pane" data-pane="notice" hidden>${notice}</div><div class="pane" data-pane="hubs" hidden>${hubsPane}</div><div class="pane" data-pane="horizon" hidden>${horizonPane}</div><div class="pane" data-pane="themes" hidden>${themesPane}</div>`;
    box.querySelector(".ptabs").addEventListener("click", e => {
      const b = e.target.closest("[data-tab]"); if (!b) return;
      box.querySelectorAll("[data-tab]").forEach(x => x.setAttribute("aria-selected", String(x === b)));
      box.querySelectorAll("[data-pane]").forEach(p => (p.hidden = p.dataset.pane !== b.dataset.tab));
    });
    const tog = $("#todayToggle"), panel = $("#today");
    foldable(panel, tog, "today");
  }

  function renderLegend(D, mode = "topic", X = {}) {
    const hid = new Set(CE.prefs.hidden || []);
    const rampBar = (lo, hi) => `<div class="lramp"><b></b><span class="mono"><em>${esc(lo)}</em><em>${esc(hi)}</em></span></div>`;
    let h;
    if (mode === "theme") h = (X.themes || []).map((th, i) => `<button class="lg" data-id="theme:${esc(th.id)}"><i class="dot" style="--c:var(--t${i % 8})"></i>${esc(clip(th.label, 34))}</button>`).join("") + `<span><i class="dot" style="--c:var(--ink-3)"></i>no theme</span>`;
    else if (mode === "age") h = `<span class="lt">Added</span>` + rampBar(nice(X.t0), nice(X.t1));
    else if (mode === "value") h = `<span class="lt">Value to the engine</span>` + rampBar("lower", "higher");
    else if (mode === "nov") h = `<span class="lt">Novelty</span>` + rampBar("familiar", "unlike anything else");
    else if (mode === "ev") h = `<span class="lt">Strength of evidence</span>` + (X.STRN || []).slice().reverse().map((s, j) => X.live
      ? `<button class="lg" data-id="ev:${s}"><i class="dot" style="--c:var(--o${3 - j})"></i>${s}</button>` : `<span><i class="dot" style="--c:var(--o${3 - j})"></i>${s}</span>`).join("");
    // On the live map a domain in the key picks out that domain; without the map it links to the domain's page.
    else h = D.topics.map((t, i) => X.live
      ? `<button class="lg${hid.has(t.id) ? " off" : ""}" data-id="topic:${esc(t.id)}"${hid.has(t.id) ? ' title="Hidden in settings"' : ""}><i class="dot" style="--c:var(--t${i % 12})"></i>${esc(t.name)}</button>`
      : `<a href="${esc(t.u)}"${hid.has(t.id) ? ' class="off" title="Hidden in settings"' : ""}><i class="dot" style="--c:var(--t${i % 12})"></i>${esc(t.name)}</a>`).join("");
    if (X.form === "earth") h = `<span class="lt">On the globe</span><span><i class="pinmark" aria-hidden="true"></i>pin over a located place</span>`
      + `<span><i class="pinmark dash" aria-hidden="true"></i>approximate or country only, ringed</span>`
      + `<span><i class="shellmark" aria-hidden="true"></i>pin height: when it arrived</span>`
      + `<span><i class="kinline arc" aria-hidden="true"></i>arc: a written connection</span>`
      + `<a class="lg" href="/world/">Counts by country and region →</a><span class="lt">Domains</span>` + h;
    if (X.form === "argument") h = `<span class="lt">Evidence on a pillar</span><span><i class="kinline" style="border-top:2px solid var(--r-agree)"></i>supports</span><span><i class="kinline" style="border-top:2px solid var(--r-context)"></i>qualifies</span><span><i class="kinline" style="border-top:2px solid var(--r-tension)"></i>challenges</span><span class="lt">Discoveries</span>` + h;
    // The marks in the key switch their layer on and off, like the filter chips.
    const mark = (k, glyph, label) => X.live && X.layers ? `<button class="lg" data-lyr="${k}" aria-pressed="${!!X.layers[k]}" title="Show or hide ${label}s">${glyph}${label}</button>` : `<span>${glyph}${label}</span>`;
    $("#legend").innerHTML = h + mark("c", `<i class="glyph">◇</i>`, "bridge concept") + mark("q", `<i class="glyph q">⬡</i>`, "question") + mark("k", `<i class="kinline"></i>`, "kinship")
      + (X.form === "spiral" && (D.hubs || []).length ? mark("h", `<i class="glyph">▲</i>`, "emerging hub") : "");
  }
})();
