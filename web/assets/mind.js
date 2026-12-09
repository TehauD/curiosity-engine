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
  const webgl = () => { try { const c = document.createElement("canvas"); return !!(c.getContext("webgl2") || c.getContext("webgl")); } catch { return false; } };

  const ITEM_PARTICLES = { contradicts: 4, extends: 2, supports: 1, analogy: 1, applies: 1, context: 0, evidence: 1, concept: 0 };

  fetch("/mind.json").then(r => r.json()).then(start).catch(e => { console.error(e); message("The map could not load."); });

  function message(text) {
    const m = document.createElement("div");
    m.className = "mind-msg glass";
    m.innerHTML = `<p>${text}</p><p><a href="/today/">Read today's discoveries →</a></p>`;
    document.body.appendChild(m);
  }

  function start(D) {
    const byId = new Map(D.nodes.map(n => [n.id, n]));
    const adj = new Map(D.nodes.map(n => [n.id, []]));
    for (const l of D.links) {
      adj.get(l.source)?.push({ id: l.target, l, dir: "out" });
      adj.get(l.target)?.push({ id: l.source, l, dir: "in" });
    }
    const topicColor = g => T.topics[(g || 0) % 9];
    const relColor = r => r === "evidence" ? T.rel.evidence : T.rel[D.relations[r]?.fam || "context"];
    const dark = () => T.theme === "dark";
    const hiddenTopics = () => new Set(P().hidden || []);
    const relLabel = r => D.relations[r]?.label || r;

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
      }
    }

    // The lens: how the map is coloured and arranged, remembered between visits.
    const saved = (() => { try { return JSON.parse(localStorage.getItem("ce:mapLens")) || {}; } catch { return {}; } })();
    const themes = D.themes || [];
    const state = { hidden: hiddenTopics(), sel: null, hl: new Set(), hlLinks: new Set(), rel: new Set(Object.keys(D.relations)),
      layers: { c: true, q: true, t: saved.t ?? saved.arrange === "theme" }, upto: items.length,
      color: saved.color || "topic", arrange: themes.length ? saved.arrange || "topic" : "topic" };
    const saveLens = () => { try { localStorage.setItem("ce:mapLens", JSON.stringify({ color: state.color, arrange: state.arrange, t: state.layers.t })); } catch {} };

    // Colour encodings. Ramps use the sequential scale from its third step up, so the faintest marks still read
    // against the map; "most" is always the most prominent step in either theme.
    const STRN = ["anecdotal", "preliminary", "moderate", "strong"];
    const themeColor = i => T.topics[i % 8];
    const t0 = Date.parse(items[0]?.d || 0), t1 = Date.parse(items.at(-1)?.d || 0), span = Math.max(1, t1 - t0);
    const vmax = Math.max(1e-6, ...items.map(n => n.v || 0));
    const ramp = x => T.seq[2 + Math.round(Math.max(0, Math.min(1, x)) * 5)];
    const nodeColor = n => {
      if (n.k !== "i") return topicColor(n.g);
      switch (state.color) {
        case "theme": return n.cl >= 0 ? themeColor(n.cl) : T.ink3;
        case "age": return ramp((Date.parse(n.d) - t0) / span);
        case "value": return ramp((n.v || 0) / vmax);
        case "ev": { const k = STRN.indexOf(n.ev); return k < 0 ? T.ink3 : T.ord[k]; }
        default: return topicColor(n.g);
      }
    };
    const lensCtx = { themes, themeColor: i => themeColor(i), t0: items[0]?.d, t1: items.at(-1)?.d, STRN };

    renderToday(D);
    renderLegend(D, state.color, lensCtx);
    renderFilters(D, state);
    if (!items.length) return message("The mind is still forming. The engine publishes its first discoveries within a few hours.");
    if (!webgl() || !window.MindLib) return message("Your browser can't draw the 3D map.");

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
      if (state.sel) return state.hl.has(n.id) && mode !== "none";
      if (mode === "none") return false;
      if (mode === "all") return true;
      return n.k !== "i" || hubs.has(n.id);
    };

    function makeNode(n) {
      const grp = new THREE.Group(); n.__grp = grp;
      if (n.k === "i") {
        const r = (2.2 + Math.sqrt(n.deg) * 1.4) * (+P().nodeScale || 1), color = new THREE.Color(nodeColor(n));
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
      } else {
        const s = 3 + Math.min(n.ev, 8) * 0.35;
        const core = new THREE.Mesh(icoGeo, new THREE.MeshBasicMaterial({ color: T.goldMark, wireframe: n.st === "open", transparent: true, opacity: 0.95 }));
        core.scale.setScalar(s); n.__core = core; n.__glow = glowSprite(T.goldMark, s * 4, 0.2);
        grp.add(n.__glow, core);
        makeLabel(n, clip(n.t, 48), T.goldMark, 3.2, s + 4);
      }
      return grp;
    }

    // ── visibility, colour, motion ───────────────────────────
    const nid = x => (typeof x === "object" ? x.id : x);
    const nodeVisible = n => n.rank < state.upto && (n.k !== "c" || state.layers.c) && (n.k !== "q" || state.layers.q) && !(n.k === "i" && state.hidden.has(n.tp));
    const linkVisible = l => {
      const s = byId.get(nid(l.source)), t = byId.get(nid(l.target));
      if (!s || !t || !nodeVisible(s) || !nodeVisible(t)) return false;
      return !(l.r in D.relations) || state.rel.has(l.r);
    };
    const isRel = l => l.r in D.relations;
    const linkColor = l => {
      const on = state.hlLinks.has(l);
      const d = dark();
      if (state.sel && !on) return rgba(T.ink3, d ? 0.05 : 0.08);
      if (l.r === "concept") return rgba(d ? T.ink2 : T.ink3, on ? 0.6 : d ? 0.1 : 0.14);
      if (l.r === "evidence") return rgba(T.rel.evidence, on ? 0.9 : 0.4);
      return rgba(relColor(l.r), on ? 1 : d ? 0.55 : 0.7);
    };
    const particles = l => (reduce || !P().particles ? 0 : (state.sel && !state.hlLinks.has(l) ? 0 : ITEM_PARTICLES[l.r] ?? 0));

    const G = ForceGraph3D({ controlType: "orbit" })(el)
      .backgroundColor(T.mapbg)
      .showNavInfo(false)
      .width(innerWidth).height(innerHeight)
      .graphData({ nodes: D.nodes, links: D.links })
      .nodeThreeObject(makeNode)
      .nodeLabel(n => `<div class="tt"><span class="mono">${n.k === "i" ? esc(D.topics[n.g]?.name || "discovery") + (themes[n.cl] ? " · " + esc(clip(themes[n.cl].label, 40)) : "") : n.k === "c" ? "bridge concept" : "question"}</span><b>${esc(clip(n.t, 90))}</b></div>`)
      .nodeVisibility(nodeVisible)
      .linkVisibility(linkVisible)
      .linkColor(linkColor)
      .linkWidth(l => (isRel(l) ? (state.hlLinks.has(l) ? 1.8 : 0.45 + (l.w || 0.4) * 0.8) : state.hlLinks.has(l) ? 0.5 : 0))
      .linkCurvature(l => (l.r === "analogy" ? 0.35 : 0))
      .linkDirectionalParticles(particles)
      .linkDirectionalParticleSpeed(l => (l.r === "contradicts" ? 0.013 : 0.005))
      .linkDirectionalParticleWidth(l => (state.hlLinks.has(l) ? 2.4 : 1.4))
      .linkDirectionalParticleColor(l => relColor(l.r))
      .onNodeHover(n => (el.style.cursor = n ? "pointer" : "grab"))
      .onNodeClick(n => focus(n))
      .onBackgroundClick(() => clearFocus())
      .warmupTicks(60)
      .cooldownTicks(260);

    // Forces: discoveries gather in topic territories; concepts and questions float between them.
    G.d3Force("charge").strength(n => (n.k === "i" ? -160 : -45));
    G.d3Force("link").distance(l => (l.r === "concept" ? 34 : l.r === "evidence" ? 50 : 45 + (1 - (l.w || 0.5)) * 60))
      .strength(l => (l.r === "concept" ? 0.08 : l.r === "evidence" ? 0.15 : 0.3));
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
      G.scene().add(s); return s;
    });
    // Themes (clusters of discoveries that read alike, whatever their topic) drawn as soft regions.
    const neb = themes.map((th, i) => {
      const m = new THREE.Mesh(sphereGeo, new THREE.MeshBasicMaterial({ color: T.ink3, transparent: true, opacity: 0.06, depthWrite: false }));
      const lab = new SpriteText(clip(th.label, 44), 4.2, T.ink2);
      lab.fontFace = "Inter, 'SF Pro Text', system-ui, sans-serif"; lab.fontWeight = "600"; lab.material.depthWrite = false;
      m.visible = lab.visible = false; m.renderOrder = -1; G.scene().add(m, lab);
      return { m, lab, members: items.filter(n => n.cl === i), c: { x: 0, y: 0, z: 0 }, r: 20 };
    });
    const nebColor = i => (state.color === "theme" ? themeColor(i) : T.ink3);
    const placeNebulae = () => neb.forEach((b, i) => {
      const vis = b.members.filter(n => nodeVisible(n) && n.x !== undefined);
      const show = state.layers.t && vis.length >= 2 && (!state.sel || state.sel.theme === i);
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
      for (const n of items) { if (!nodeVisible(n) || n.x === undefined) continue; const a = acc[n.g]; if (!a) continue; a[0] += n.x; a[1] += n.y; a[2] += n.z; a[3]++; a[4] = Math.max(a[4], n.y); }
      acc.forEach((a, i) => { const s = tLabels[i]; s.visible = a[3] > 0 && !state.sel && P().labels !== "none" && state.arrange !== "theme"; if (a[3]) s.position.set(a[0] / a[3], a[4] + 16, a[2] / a[3]); });
      placeNebulae();
    };

    // ── camera: slow orbit until the visitor takes the wheel ──
    const controls = G.controls();
    const orbitOn = () => !reduce && !!P().orbit;
    controls.autoRotate = orbitOn(); controls.autoRotateSpeed = 0.35;
    let idle;
    const pauseOrbit = () => { controls.autoRotate = false; clearTimeout(idle); if (orbitOn()) idle = setTimeout(() => !state.sel && (controls.autoRotate = orbitOn()), 30000); };
    el.addEventListener("pointerdown", pauseOrbit);
    el.addEventListener("wheel", pauseOrbit, { passive: true });
    G.cameraPosition({ x: 0, y: R * 0.5, z: R * 3.2 });
    let fitted = false, refit = false;
    const want = new URLSearchParams(location.search).get("focus");
    G.onEngineStop(() => {
      placeTerritories();
      if (refit) { refit = false; G.zoomToFit(1200, 60); }
      if (fitted) return;
      fitted = true;
      if (want && want.startsWith("theme:")) focusTheme(themes.findIndex(t => "theme:" + t.id === want));
      else if (want && byId.get(want)) focus(byId.get(want));
      else if (!state.sel) G.zoomToFit(1500, 60);
    });

    // ── focus + inspector ────────────────────────────────────
    function applyHighlight() {
      for (const n of D.nodes) {
        if (!n.__core) continue;
        const on = !state.sel || state.hl.has(n.id);
        n.__core.material.opacity = on ? (n.k === "c" ? 0.8 : 1) : 0.06;
        if (n.__glow) n.__glow.material.opacity = on ? (n.k === "q" ? 0.2 : 0.22) : 0.02;
        const vis = showLabel(n);
        if (vis && !n.__label && n.k === "i") makeLabel(n, clip(n.t, 42), T.ink, 3.2, n.__r + 4);
        if (n.__label) n.__label.visible = vis;
      }
      placeTerritories();
      G.linkColor(G.linkColor()).linkWidth(G.linkWidth()).linkDirectionalParticles(G.linkDirectionalParticles()).linkDirectionalParticleWidth(G.linkDirectionalParticleWidth());
    }

    function focus(n, fly = true) {
      if (!n) return;
      state.sel = n; state.hl = new Set([n.id]); state.hlLinks = new Set();
      for (const l of G.graphData().links) {
        const s = nid(l.source), t = nid(l.target);
        if (s === n.id || t === n.id) { state.hlLinks.add(l); state.hl.add(s); state.hl.add(t); }
      }
      applyHighlight();
      inspect(n);
      pauseOrbit();
      if (fly && n.x !== undefined) {
        const dist = 170, r = Math.hypot(n.x, n.y, n.z) || 1, k = 1 + dist / r;
        G.cameraPosition({ x: n.x * k, y: n.y * k + 10, z: n.z * k }, { x: n.x, y: n.y, z: n.z }, 1400);
      }
      history.replaceState(null, "", "?focus=" + encodeURIComponent(n.id));
    }

    function focusTheme(i, fly = true) {
      const th = themes[i]; if (!th) return;
      const ids = new Set(neb[i].members.map(n => n.id));
      state.sel = { theme: i, id: "theme:" + th.id }; state.hl = new Set(ids); state.hlLinks = new Set();
      for (const l of G.graphData().links) if (ids.has(nid(l.source)) && ids.has(nid(l.target))) state.hlLinks.add(l);
      applyHighlight();
      inspectTheme(i);
      pauseOrbit();
      const b = neb[i];
      if (fly && b.members.some(n => n.x !== undefined)) {
        const c = b.c, r = Math.hypot(c.x, c.y, c.z) || 1, k = 1 + (b.r * 2.6 + 80) / r;
        G.cameraPosition({ x: c.x * k, y: c.y * k + 20, z: c.z * k }, c, 1400);
      }
      history.replaceState(null, "", "?focus=" + encodeURIComponent("theme:" + th.id));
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
        <div class="kicker">Most connected</div>${ms.slice(0, 8).map(n => nodeBtn(n.id)).join("")}
        <p><a class="btn" href="${esc(th.u)}">Theme page →</a></p>`;
      $("#inspector").hidden = false; $("#inspector").scrollTop = 0;
    }

    function clearFocus() {
      if (!state.sel) return;
      state.sel = null; state.hl.clear(); state.hlLinks.clear();
      applyHighlight();
      $("#inspector").hidden = true;
      history.replaceState(null, "", location.pathname);
    }

    const nodeBtn = (id, extra = "") => {
      const m = byId.get(id); if (!m) return "";
      const dot = m.k === "i" ? `<i class="dot" style="--c:${nodeColor(m)}"></i>` : m.k === "c" ? `<i class="glyph">◇</i>` : `<i class="glyph q">⬡</i>`;
      return `<button class="nb" data-id="${esc(id)}">${dot}<span>${esc(clip(m.t, 80))}</span>${extra}</button>`;
    };

    function inspect(n) {
      const box = $("#inspector"), nb = adj.get(n.id) || [];
      let h = `<button class="x" aria-label="Close">×</button>`;
      if (n.k === "i") {
        const rels = nb.filter(a => a.l.r in D.relations).sort((a, b) => (b.l.w || 0) - (a.l.w || 0));
        const concepts = nb.filter(a => a.l.r === "concept"), qs = nb.filter(a => a.l.r === "evidence");
        h += `<div class="kicker" style="color:${topicColor(n.g)}">${esc(D.topics[n.g]?.name || "Discovery")}</div>
          <h2>${esc(n.t)}</h2><div class="meta mono"><span>${esc(n.src)}</span><span>${nice(n.d)}</span><span>${rels.length} synapse${rels.length === 1 ? "" : "s"}</span></div>
          <p>${esc(n.s)}</p>${n.w ? `<p class="why">${esc(n.w)}</p>` : ""}`;
        if (rels.length) h += `<div class="kicker">Synapses</div><ul class="syn">${rels.map(a => `<li style="--r:var(--r-${D.relations[a.l.r]?.fam || "context"})"><span class="rel mono">${esc(relLabel(a.l.r))}</span>${nodeBtn(a.id)}${a.l.n ? `<div class="note">${esc(a.l.n)}</div>` : ""}</li>`).join("")}</ul>`;
        if (qs.length) h += `<div class="kicker">Evidence for</div>${qs.map(a => nodeBtn(a.id)).join("")}`;
        if (concepts.length) h += `<div class="kicker">Bridges</div><div class="tags">${concepts.map(a => `<button class="tag" data-id="${esc(a.id)}">${esc(byId.get(a.id).t)}</button>`).join(" ")}</div>`;
      } else if (n.k === "c") {
        const its = nb.map(a => byId.get(a.id)).filter(Boolean);
        h += `<div class="kicker">Bridge concept</div><h2>${esc(n.t)}</h2>
          <p class="muted">Shared by ${n.n} discoveries${n.span > 1 ? ` across <b>${n.span} topics</b>` : ""}.</p>${its.map(m => nodeBtn(m.id)).join("")}`;
      } else {
        h += `<div class="kicker gold">${n.st === "open" ? "Open question" : "Explored question"}${n.kind ? " · " + esc(n.kind) : ""}</div><h2>${esc(n.t)}</h2>
          ${n.s ? `<p>${esc(n.s)}</p>` : ""}${n.settles ? `<p><b>What would settle it:</b> ${esc(n.settles)}</p>` : ""}<div class="kicker">${n.ev} lead${n.ev === 1 ? "" : "s"}</div>${nb.map(a => nodeBtn(a.id)).join("")}`;
      }
      h += `<p><a class="btn" href="${esc(n.u)}">${n.k === "i" ? "Open dossier" : n.k === "c" ? "All discoveries" : "Read the inquiry"} →</a></p>`;
      box.innerHTML = h; box.hidden = false; box.scrollTop = 0;
    }

    document.addEventListener("click", e => {
      const b = e.target.closest("[data-id]");
      const ti = b && b.dataset.id.startsWith("theme:") ? themes.findIndex(t => "theme:" + t.id === b.dataset.id) : -1;
      if (ti >= 0) { e.preventDefault(); if (!state.layers.t) { state.layers.t = true; $('#filters [data-layer="t"]')?.setAttribute("aria-pressed", "true"); } focusTheme(ti); }
      else if (b && byId.get(b.dataset.id)) { e.preventDefault(); focus(byId.get(b.dataset.id)); $("#findResults").innerHTML = ""; }
      if (e.target.closest("#inspector .x")) clearFocus();
    });

    // ── find ─────────────────────────────────────────────────
    const find = $("#find"), res = $("#findResults");
    find.addEventListener("input", () => {
      const q = find.value.trim().toLowerCase();
      if (!q) { res.innerHTML = ""; return; }
      const hits = D.nodes.filter(n => n.t.toLowerCase().includes(q) || (n.s || "").toLowerCase().includes(q))
        .sort((a, b) => (b.t.toLowerCase().includes(q) - a.t.toLowerCase().includes(q)) || (b.deg || b.n || 0) - (a.deg || a.n || 0)).slice(0, 8);
      res.innerHTML = hits.length ? hits.map(n => nodeBtn(n.id)).join("") : `<div class="muted small">No match yet.</div>`;
    });
    find.addEventListener("keydown", e => { if (e.key === "Enter") res.querySelector("[data-id]")?.click(); });
    addEventListener("keydown", e => {
      if (e.key === "/" && document.activeElement !== find) { e.preventDefault(); find.focus(); }
      if (e.key === "Escape") { clearFocus(); find.blur(); res.innerHTML = ""; }
    });

    // ── filters + timeline ───────────────────────────────────
    const refresh = () => { G.nodeVisibility(G.nodeVisibility()).linkVisibility(G.linkVisibility()); placeTerritories(); };
    $("#filters").addEventListener("click", e => {
      const b = e.target.closest("button"); if (!b) return;
      const on = b.getAttribute("aria-pressed") !== "true";
      b.setAttribute("aria-pressed", on);
      if (b.dataset.rel) on ? state.rel.add(b.dataset.rel) : state.rel.delete(b.dataset.rel);
      if (b.dataset.layer) { state.layers[b.dataset.layer] = on; saveLens(); }
      refresh();
    });
    // Lens controls.
    const colorBy = $("#colorBy"), arrangeBy = $("#arrangeBy");
    const recolor = () => {
      for (const n of items) if (n.__core) { const c = nodeColor(n); n.__core.material.color.set(c); n.__glow.material.color.set(c); }
      neb.forEach((b, i) => { b.m.material.color.set(nebColor(i)); b.lab.color = state.color === "theme" ? themeColor(i) : T.ink2; });
      renderLegend(D, state.color, lensCtx);
    };
    if (colorBy) {
      colorBy.value = state.color;
      colorBy.addEventListener("change", () => { state.color = colorBy.value; saveLens(); recolor(); });
    }
    if (arrangeBy) {
      arrangeBy.value = state.arrange; arrangeBy.disabled = !themes.length;
      arrangeBy.addEventListener("change", () => {
        state.arrange = arrangeBy.value; clearFocus();
        state.layers.t = state.arrange === "theme"; $('#filters [data-layer="t"]')?.setAttribute("aria-pressed", String(state.layers.t)); saveLens();
        placeTerritories(); refit = true; G.d3ReheatSimulation();
      });
    }
    recolor();
    const time = $("#time"), tl = $("#timeLabel"), play = $("#play");
    time.max = items.length; time.min = 1; time.value = items.length;
    const showTime = () => { const k = +time.value; tl.textContent = `${nice(items[k - 1].d)} · ${k}/${items.length}`; };
    showTime();
    time.addEventListener("input", () => { state.upto = +time.value; showTime(); refresh(); });
    let timer = null;
    play.addEventListener("click", () => {
      if (timer) { clearInterval(timer); timer = null; play.textContent = "▶ replay"; return; }
      clearFocus(); controls.autoRotate = orbitOn();
      let k = 1; play.textContent = "❚❚ pause";
      timer = setInterval(() => {
        time.value = k; state.upto = k; showTime(); refresh();
        if (++k > items.length) { clearInterval(timer); timer = null; play.textContent = "▶ replay"; }
      }, Math.max(40, 9000 / items.length));
    });

    // ── animation: fresh discoveries pulse, questions turn ───
    let frame = 0;
    (function tick() {
      const t = performance.now() / 1000;
      for (const n of D.nodes) {
        if (n.__fresh && n.__glow && !reduce) n.__glow.scale.setScalar(n.__r * 4.2 * (1 + 0.35 * Math.sin(t * 2.4 + n.__phase)));
        if (n.k === "q" && n.__core && !reduce) n.__core.rotation.y += n.st === "open" ? 0.006 : 0.002;
        if (n.k === "c" && n.__core && !reduce) n.__core.rotation.y += 0.003;
      }
      if (++frame % 30 === 0) placeTerritories();
      requestAnimationFrame(tick);
    })();

    // ── preferences: theme, glow, labels, motion, node size, hidden topics ──
    function retheme() {
      T = CE.tokens(); reduce = reduceNow(); state.hidden = hiddenTopics();
      G.backgroundColor(T.mapbg); stars.visible = dark(); setBloom();
      const k = +P().nodeScale || 1;
      for (const n of D.nodes) {
        if (!n.__core) continue;
        if (n.k === "i") { const c = nodeColor(n); n.__core.material.color.set(c); n.__glow.material.color.set(c); n.__r = (2.2 + Math.sqrt(n.deg) * 1.4) * k; n.__core.scale.setScalar(n.__r); n.__glow.scale.setScalar(n.__r * 4.2); if (n.__label) n.__label.position.y = n.__r + 4; }
        else if (n.k === "c") n.__core.material.color.set(n.__bridge ? T.accent : T.ink3);
        else { n.__core.material.color.set(T.goldMark); n.__glow.material.color.set(T.goldMark); }
        if (n.__glow) n.__glow.visible = dark();
        if (n.__label) n.__label.color = labelColor(n.__label.__role);
      }
      tLabels.forEach((s, i) => { s.color = topicColor(i); s.material.opacity = dark() ? 0.45 : 0.7; });
      controls.autoRotate = orbitOn() && !state.sel;
      applyHighlight(); refresh();
      recolor();
    }
    addEventListener("ce:prefs", retheme);

    addEventListener("resize", () => { G.width(innerWidth).height(innerHeight); bloom.setSize(innerWidth, innerHeight); });
  }

  // ── HUD panels (no WebGL needed) ───────────────────────────
  const KIND = { rising: "↗", leap: "✧", theme: "◯", bridge: "⇄", tension: "⚡", frontier: "·", question: "⬡", novel: "✦" };
  function renderToday(D) {
    const box = $("#todayInner"), t = D.today, me = D.persona || {}, name = me.name || "";
    const btn = id => {
      const n = D.nodes.find(x => x.id === id); if (!n) return "";
      const c = n.k === "i" ? `var(--t${(n.g || 0) % 9})` : "var(--gold-mark)";
      return `<button class="nb" data-id="${esc(id)}"><i class="dot" style="--c:${c}"></i><span>${esc(clip(n.t, 78))}</span></button>`;
    };
    // Who is speaking: the engine's own voice, with its current state derived from its records.
    let head = `<div class="persona"><span class="avatar" aria-hidden="true">${esc((name || "·")[0])}</span><div>
      <div class="pname">${esc(name || "The engine")}<span class="pstate">${esc(me.state || "")}</span></div>
      ${me.why ? `<div class="pwhy">${esc(me.why)}</div>` : ""}</div></div>`;
    if (me.thought) head += `<blockquote class="pthought">${esc(me.thought)}</blockquote>`;
    // The engine's question for the site's owner, answered through a prefilled GitHub issue.
    if (me.ask && !me.ask.replied) head += `<div class="askmini"><div class="kicker gold">${esc(name || "The engine")} asks you</div><p>${esc(me.ask.text)}</p>
      <p class="links mono">${me.ask.answer ? `<a href="${esc(me.ask.answer)}" target="_blank" rel="noopener">Answer →</a> ` : ""}<a href="/conversation/">Conversation →</a></p></div>`;
    const tabs = [["today", "Today"], ["notice", "What I notice"], ["themes", "Themes"]].filter(([k]) => k !== "themes" || (D.themes || []).length);
    head += `<div class="ptabs" role="tablist">${tabs.map(([k, l], i) => `<button role="tab" data-tab="${k}" aria-selected="${i === 0}">${l}</button>`).join("")}</div>`;

    let notice = (D.insights || []).map(x => `<button class="insight" data-id="${esc(x.focus)}"><i class="k-${x.kind}" aria-hidden="true">${KIND[x.kind] || "·"}</i><span>${esc(x.text)}</span></button>`).join("");
    if (me.note) notice += `<div class="kicker">From my last reflection</div><p class="pnote">${esc(me.note)}</p>`;
    if (me.dropped || me.against) notice += `<p class="muted small">Changing my mind: ${[me.dropped ? `${me.dropped} connection${me.dropped === 1 ? "" : "s"} withdrawn on re-reading lately` : "", me.against ? `${me.against} piece${me.against === 1 ? "" : "s"} of evidence against my own questions` : ""].filter(Boolean).join("; ")}.</p>`;
    if (!notice) notice = `<p class="muted">Not enough on the map yet to notice patterns.</p>`;
    const themesPane = (D.themes || []).map((th, i) => `<button class="theme-row" data-id="theme:${esc(th.id)}"><i class="dot" style="--c:var(--t${i % 8})"></i><span><b>${esc(th.label)}</b><small>${th.size} discoveries${th.new ? ` · ${th.new} new` : ""}${Object.keys(th.topics || {}).length > 1 ? ` · ${Object.keys(th.topics).length} topics` : ""}</small></span></button>`).join("")
      + `<p class="muted small">Themes group discoveries by how alike they read, across topics. Choose one to see it on the map.</p>`;

    let h = "";
    if (t) {
      const first = (t.narrative || "").split(/\n\s*\n/)[0];
      h += `<div class="kicker">${nice(t.date)}</div><h1>${esc(t.headline || "The day in discovery")}</h1><p class="lede">${esc(clip(first, 360))}</p>
        <div class="kicker">${t.items.length} new discover${t.items.length === 1 ? "y" : "ies"}</div><div class="list">${t.items.slice(0, 10).map(btn).join("")}</div>`;
    } else {
      h += `<div class="kicker">Today</div><h1>The mind is warming up</h1><p class="lede">The first discoveries arrive within a few hours.</p>`;
    }
    if (D.chasing.length) h += `<div class="kicker gold">Chasing</div><div class="list">${D.chasing.map(btn).join("")}</div>`;
    h += `<p class="links mono"><a href="/today/">Full digest →</a>${D.reflection ? ` <a href="${esc(D.reflection.u)}">Latest reflection →</a>` : ""}</p>`;
    box.innerHTML = head + `<div class="pane" data-pane="today">${h}</div><div class="pane" data-pane="notice" hidden>${notice}</div><div class="pane" data-pane="themes" hidden>${themesPane}</div>`;
    box.querySelector(".ptabs").addEventListener("click", e => {
      const b = e.target.closest("[data-tab]"); if (!b) return;
      box.querySelectorAll("[data-tab]").forEach(x => x.setAttribute("aria-selected", String(x === b)));
      box.querySelectorAll("[data-pane]").forEach(p => (p.hidden = p.dataset.pane !== b.dataset.tab));
    });
    const tog = $("#todayToggle"), panel = $("#today");
    if (name) tog.textContent = `${name} ▾`;
    if (matchMedia("(max-width: 760px)").matches) { panel.classList.add("closed"); tog.setAttribute("aria-expanded", "false"); }
    tog.addEventListener("click", () => { const c = panel.classList.toggle("closed"); tog.setAttribute("aria-expanded", String(!c)); });
  }

  function renderLegend(D, mode = "topic", X = {}) {
    const hid = new Set(CE.prefs.hidden || []);
    const rampBar = (lo, hi) => `<div class="lramp"><b></b><span class="mono"><em>${esc(lo)}</em><em>${esc(hi)}</em></span></div>`;
    let h;
    if (mode === "theme") h = (X.themes || []).map((th, i) => `<button class="lg" data-id="theme:${esc(th.id)}"><i class="dot" style="--c:var(--t${i % 8})"></i>${esc(clip(th.label, 34))}</button>`).join("") + `<span><i class="dot" style="--c:var(--ink-3)"></i>no theme</span>`;
    else if (mode === "age") h = `<span class="lt">Added</span>` + rampBar(nice(X.t0), nice(X.t1));
    else if (mode === "value") h = `<span class="lt">Value to the engine</span>` + rampBar("lower", "higher");
    else if (mode === "ev") h = `<span class="lt">Strength of evidence</span>` + (X.STRN || []).slice().reverse().map((s, j) => `<span><i class="dot" style="--c:var(--o${3 - j})"></i>${s}</span>`).join("");
    else h = D.topics.map((t, i) => `<a href="${esc(t.u)}"${hid.has(t.id) ? ' class="off" title="Hidden in settings"' : ""}><i class="dot" style="--c:var(--t${i % 9})"></i>${esc(t.name)}</a>`).join("");
    $("#legend").innerHTML = h + `<span><i class="glyph">◇</i>bridge concept</span><span><i class="glyph q">⬡</i>question</span>`;
  }

  function renderFilters(D, st = {}) {
    $("#filters").innerHTML = Object.entries(D.relations).map(([k, r]) =>
      `<button data-rel="${k}" aria-pressed="true" title="${esc(r.meaning)}" style="--r:var(--r-${r.fam})"><i${r.dash ? ` class="${r.dash}"` : ""}></i>${esc(r.label)}</button>`).join("")
      + `<button data-layer="c" aria-pressed="true" class="layer">◇ bridges</button><button data-layer="q" aria-pressed="true" class="layer gold">⬡ questions</button>`
      + ((D.themes || []).length ? `<button data-layer="t" aria-pressed="${st.layers ? !!st.layers.t : false}" class="layer" title="Show themes: groups of discoveries that read alike">◯ themes</button>` : "");
  }
})();
