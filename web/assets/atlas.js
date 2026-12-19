/* Atlas (/atlas/): every discovery on a flat map of meaning. A small WebGL point renderer (Canvas 2D where WebGL is
   missing) draws the points; a second canvas above it draws density contours, labels and the lasso. Labels refine as
   you zoom: themes, then shared concepts, then titles, each placed only where it does not cover another. What is shown
   (filters) and what is picked (lasso or click) drive the timeline, the counts and the table, and the pick opens in
   the Library. State lives in the address bar, so a view can be shared. */
(async () => {
  const wrap = document.getElementById("atWrap");
  if (!wrap) return;
  const D = await (await fetch("/atlas.json")).json();
  const { esc, $, $$ } = CE;
  const cv = $("#atGL"), ov = $("#atOv"), oc = ov.getContext("2d"), tip = $("#atTip");
  const P = D.pts.map(([id, x, y, g, cl, d, t, u, src, kd, ev], i) => ({ i, id, x, y, g, cl, d, t, u, src, kd, ev, lt: t.toLowerCase() }));
  const byId = new Map(P.map(p => [p.id, p]));
  const tname = D.topics.map(t => t.name);
  const DAYS = [...new Set(P.map(p => p.d))].sort();
  const dayIx = new Map(DAYS.map((d, i) => [d, i]));

  // ── state, from and to the address bar ──
  const Q = new URLSearchParams(location.search), list = k => (Q.get(k) || "").split(",").filter(Boolean);
  const S = { dom: new Set(list("dom").map(Number).filter(n => tname[n] != null)), src: new Set(list("src")), from: Q.get("from") || "", to: Q.get("to") || "",
              q: Q.get("q") || "", color: Q.get("color") || "topic", pick: new Set(list("pick").filter(id => byId.has(id))), mode: "pan", density: Q.get("density") !== "0" };
  const syncURL = () => {
    const u = new URLSearchParams();
    if (S.dom.size) u.set("dom", [...S.dom].join(",")); if (S.src.size) u.set("src", [...S.src].join(","));
    if (S.from) u.set("from", S.from); if (S.to) u.set("to", S.to); if (S.q) u.set("q", S.q);
    if (S.color !== "topic") u.set("color", S.color); if (!S.density) u.set("density", "0"); if (S.pick.size) u.set("pick", [...S.pick].join(","));
    history.replaceState(null, "", location.pathname + (u.toString() ? "?" + u : ""));
  };
  const hiddenDom = new Set((CE.prefs.hidden || []).map(id => D.topics.findIndex(t => t.id === id)));
  const pass = (p, except) => (except === "dom" || (S.dom.size ? S.dom.has(p.g) : !hiddenDom.has(p.g))) && (except === "src" || !S.src.size || S.src.has(p.src))
    && (except === "time" || ((!S.from || p.d >= S.from) && (!S.to || p.d <= S.to))) && (!S.q || p.lt.includes(S.q.toLowerCase()));
  let shown = P, picked = [];
  const focusSet = () => S.pick.size ? picked : shown;

  // ── colours: the site's tokens, read again when the theme changes ──
  let T = CE.tokens();
  const probe = document.createElement("canvas").getContext("2d");
  const rgb = c => { probe.fillStyle = "#000"; probe.fillStyle = c; const s = probe.fillStyle;
    if (s[0] === "#") return [1, 3, 5].map(i => parseInt(s.slice(i, i + 2), 16) / 255);
    const m = s.match(/[\d.]+/g) || [0, 0, 0]; return m.slice(0, 3).map(v => +v / 255); };
  const ageRank = p => dayIx.get(p.d) / Math.max(1, DAYS.length - 1);
  const colorOf = p => S.color === "theme" ? (p.cl < 0 ? T.ink3 : T.topics[p.cl % 8]) : S.color === "age" ? T.seq[Math.round(ageRank(p) * (T.seq.length - 1))]
    : S.color === "ev" ? (p.ev < 0 ? T.ink3 : T.ord[p.ev]) : T.topics[p.g % 12];

  // ── view: data space to screen ──
  const xs = P.map(p => p.x), ys = P.map(p => p.y);
  const X0 = Math.min(...xs), X1 = Math.max(...xs), Y0 = Math.min(...ys), Y1 = Math.max(...ys);
  const V = { cx: (X0 + X1) / 2, cy: (Y0 + Y1) / 2, k: 1 };
  let W = 0, H = 0, dpr = 1, base = 1;
  const fit = () => { base = Math.min(W / ((X1 - X0) * 1.1 || 1), H / ((Y1 - Y0) * 1.12 || 1)); };
  const sx = x => (x - V.cx) * V.k * base + W / 2, sy = y => H / 2 - (y - V.cy) * V.k * base;
  const dx = X => (X - W / 2) / (V.k * base) + V.cx, dy = Y => V.cy - (Y - H / 2) / (V.k * base);
  const radius = () => Math.min(9, 3.2 + 1.6 * Math.sqrt(V.k));

  // ── points: WebGL, or Canvas 2D where it is missing ──
  const gl = cv.getContext("webgl", { antialias: true, premultipliedAlpha: true }) || null;
  let prog, buf, nDraw = 0, loc = {};
  if (gl) {
    const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); return s; };
    prog = gl.createProgram();
    gl.attachShader(prog, sh(gl.VERTEX_SHADER, `attribute vec2 a_p; attribute vec4 a_c; attribute float a_s; uniform vec2 u_k; uniform vec2 u_o; uniform float u_d;
      varying vec4 v_c; void main() { gl_Position = vec4(a_p * u_k + u_o, 0.0, 1.0); gl_PointSize = a_s * u_d; v_c = a_c; }`));
    // A round mark with a soft edge and a ring in the page's colour, so overlapping points stay apart.
    gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, `precision mediump float; varying vec4 v_c; uniform vec3 u_r;
      void main() { float r = length(gl_PointCoord * 2.0 - 1.0); float a = v_c.a * (1.0 - smoothstep(0.84, 1.0, r));
        vec3 c = mix(v_c.rgb, u_r, smoothstep(0.62, 0.76, r)); gl_FragColor = vec4(c * a, a); }`));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) prog = null;
    else {
      gl.useProgram(prog); buf = gl.createBuffer();
      for (const n of ["a_p", "a_c", "a_s"]) loc[n] = gl.getAttribLocation(prog, n);
      for (const n of ["u_k", "u_o", "u_d", "u_r"]) loc[n] = gl.getUniformLocation(prog, n);
      gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    }
  }
  const useGL = !!(gl && prog);
  const c2 = useGL ? null : cv.getContext("2d");
  let order = [];   // what to draw, faint first, so picked and shown points sit on top
  function stage() {
    const live = new Set(shown.map(p => p.i)), sel = S.pick.size ? new Set(picked.map(p => p.i)) : null;
    const st = p => !live.has(p.i) ? 0 : sel && !sel.has(p.i) ? 1 : 2;
    order = P.map(p => [p, st(p)]).sort((a, b) => a[1] - b[1]);
    if (!useGL) return;
    const data = new Float32Array(order.length * 7), r = radius();
    order.forEach(([p, s], j) => {
      const [cr, cg, cb] = rgb(colorOf(p)), o = j * 7;
      data.set([p.x, p.y, cr, cg, cb, s === 2 ? 0.95 : s === 1 ? 0.28 : 0.07, (s === 2 && sel ? r + 2 : r) * 2], o);
    });
    gl.bindBuffer(gl.ARRAY_BUFFER, buf); gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW); nDraw = order.length;
  }
  function drawPoints() {
    if (useGL) {
      gl.viewport(0, 0, cv.width, cv.height); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
      const kx = V.k * base * 2 / W, ky = V.k * base * 2 / H;
      gl.uniform2f(loc.u_k, kx, ky); gl.uniform2f(loc.u_o, -V.cx * kx, -V.cy * ky); gl.uniform1f(loc.u_d, dpr);
      gl.uniform3fv(loc.u_r, rgb(T.surface || T.bg));
      gl.bindBuffer(gl.ARRAY_BUFFER, buf);
      gl.enableVertexAttribArray(loc.a_p); gl.vertexAttribPointer(loc.a_p, 2, gl.FLOAT, false, 28, 0);
      gl.enableVertexAttribArray(loc.a_c); gl.vertexAttribPointer(loc.a_c, 4, gl.FLOAT, false, 28, 8);
      gl.enableVertexAttribArray(loc.a_s); gl.vertexAttribPointer(loc.a_s, 1, gl.FLOAT, false, 28, 24);
      gl.drawArrays(gl.POINTS, 0, nDraw);
      return;
    }
    c2.setTransform(dpr, 0, 0, dpr, 0, 0); c2.clearRect(0, 0, W, H);
    const r = radius(), sel = S.pick.size;
    for (const [p, s] of order) {
      c2.globalAlpha = s === 2 ? 0.95 : s === 1 ? 0.28 : 0.07;
      c2.beginPath(); c2.arc(sx(p.x), sy(p.y), s === 2 && sel ? r + 1 : r, 0, Math.PI * 2);
      c2.fillStyle = colorOf(p); c2.fill(); c2.lineWidth = 1.5; c2.strokeStyle = T.surface || T.bg; c2.stroke();
    }
    c2.globalAlpha = 1;
  }

  // ── density contours: a kernel density of what is shown, traced by marching squares ──
  let contours = [];
  function density() {
    contours = [];
    const pts = shown;
    if (!S.density || pts.length < 8) return;
    const G = 72, gw = G, gh = Math.max(24, Math.round(G * (Y1 - Y0) / (X1 - X0 || 1)));
    const px = (X1 - X0) * 0.08, py = (Y1 - Y0) * 0.08, ax = X0 - px, ay = Y0 - py, cw = (X1 - X0 + 2 * px) / (gw - 1), ch = (Y1 - Y0 + 2 * py) / (gh - 1);
    const sd = a => { const m = a.reduce((s, v) => s + v, 0) / a.length; return Math.sqrt(a.reduce((s, v) => s + (v - m) ** 2, 0) / a.length); };
    const h = 0.55 * Math.max(1e-3, (sd(pts.map(p => p.x)) + sd(pts.map(p => p.y))) / 2) * Math.pow(pts.length, -1 / 6);
    const F = new Float32Array(gw * gh), R = Math.ceil(3 * h / Math.min(cw, ch));
    for (const p of pts) {
      const gx = Math.round((p.x - ax) / cw), gy = Math.round((p.y - ay) / ch);
      for (let j = Math.max(0, gy - R); j <= Math.min(gh - 1, gy + R); j++)
        for (let i = Math.max(0, gx - R); i <= Math.min(gw - 1, gx + R); i++) {
          const ddx = ax + i * cw - p.x, ddy = ay + j * ch - p.y;
          F[j * gw + i] += Math.exp(-(ddx * ddx + ddy * ddy) / (2 * h * h));
        }
    }
    let mx = 0; for (const v of F) mx = Math.max(mx, v);
    if (!mx) return;
    for (const lv of [0.12, 0.25, 0.42, 0.62, 0.82].map(f => f * mx)) {
      const seg = [];
      const at = (i, j) => F[j * gw + i], lerp = (a, b) => (lv - a) / (b - a || 1e-9);
      for (let j = 0; j < gh - 1; j++) for (let i = 0; i < gw - 1; i++) {
        const a = at(i, j), b = at(i + 1, j), c = at(i + 1, j + 1), d = at(i, j + 1);
        const idx = (a > lv ? 8 : 0) | (b > lv ? 4 : 0) | (c > lv ? 2 : 0) | (d > lv ? 1 : 0);
        if (idx === 0 || idx === 15) continue;
        const x0 = ax + i * cw, y0 = ay + j * ch;
        const T_ = [x0 + cw * lerp(a, b), y0], Rr = [x0 + cw, y0 + ch * lerp(b, c)], B = [x0 + cw * lerp(d, c), y0 + ch], L = [x0, y0 + ch * lerp(a, d)];
        const E = { 1: [[L, B]], 2: [[B, Rr]], 3: [[L, Rr]], 4: [[T_, Rr]], 5: [[L, T_], [B, Rr]], 6: [[T_, B]], 7: [[L, T_]], 8: [[L, T_]], 9: [[T_, B]],
                    10: [[T_, Rr], [L, B]], 11: [[T_, Rr]], 12: [[L, Rr]], 13: [[B, Rr]], 14: [[L, B]] }[idx];
        for (const e of E) seg.push(e);
      }
      contours.push(seg);
    }
  }

  // ── labels: themes, then concepts, then titles, as the view closes in; a few at a time ──
  // Only a handful are named at once, the most important first (the picked, large themes, widely shared concepts, recent
  // titles). Each stays long enough to read, then gives way to the one that has waited longest for its weight, so names
  // never cover what can be chosen. Zooming or panning re-chooses at once; nothing is swapped while the pointer is busy
  // on the map, and with reduced motion the set holds still.
  const fontOf = (w, px) => `${w} ${px}px Inter, system-ui, sans-serif`;
  const ROT = { on: new Map(), seen: new Map(), t0: performance.now(), alpha: new Map(), fading: [], ease: false, pickKey: "" };
  const ROT_HOLD = 14000;
  let stillUntil = 0;
  const reduceMotion = () => CE.prefs.motion === "reduce" || (CE.prefs.motion !== "full" && matchMedia("(prefers-reduced-motion: reduce)").matches);
  const budget = () => (W >= 900 ? 5 : W >= 600 ? 4 : 3);
  const clipT = t => (t.length > 48 ? t.slice(0, 46).replace(/\s+\S*$/, "") + "…" : t);
  function labels(avoid) {
    const out = [], k = V.k, sel = S.pick.size ? picked : null, now = performance.now(), B = budget();
    const add = (key, text, x, y, px, w, ink, pri, wt) => out.push({ key, text, x, y, px, w, ink, pri, wt });
    if (k < 2.2) for (const th of D.themes) add("t:" + th.label, th.label, th.at[0], th.at[1], 13, 650, T.ink, 1000 + th.n, 3 + Math.min(2, th.n / 40));
    if (k >= 1.6 && k < 6) for (const [name, n, x, y] of D.concepts) add("c:" + name, name, x, y, 12, 550, T.accent, 500 + n * 4, 2 + Math.min(2, n / 6));
    if (k >= 4.5) for (const p of shown) add("p:" + p.id, clipT(p.t), p.x, p.y, 11, 500, T.ink2, 100, 1 + dayIx.get(p.d) / DAYS.length);
    if (sel && sel.length <= 14) for (const p of sel) add("s:" + p.id, clipT(p.t), p.x, p.y, 11, 600, T.ink, 5000, 6);
    const pk = sel ? sel.length + ":" + (sel[0]?.id || "") : "";
    if (pk !== ROT.pickKey) { ROT.pickKey = pk; ROT.on.clear(); }   // a new pick is named first
    const hit = (a, b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3], keep = [], placed = [];
    const fits = (L, also) => {
      oc.font = fontOf(L.w, L.px);
      const w = oc.measureText(L.text).width, X = sx(L.x), Y = sy(L.y) - (L.pri >= 5000 || L.pri < 500 ? radius() + 7 : 0);
      const b = [X - w / 2 - 3, Y - L.px / 2 - 3, X + w / 2 + 3, Y + L.px / 2 + 3];
      if (b[0] < 2 || b[2] > W - 2 || b[1] < 2 || b[3] > H - 2 || placed.some(p => hit(p, b)) || also.some(p => hit(p, b))) return null;
      return { b, X, Y };
    };
    const byKey = new Map(out.map(L => [L.key, L])), drop = key => { ROT.on.delete(key); ROT.seen.set(key, now); };
    // Those already named keep their place while they fit (a pointer resting near one does not push it away)...
    for (const [key] of [...ROT.on].sort((a, b) => a[1] - b[1])) {
      const L = byKey.get(key), f = L && fits(L, []);
      if (f) { placed.push(f.b); keep.push([L, f.X, f.Y]); } else drop(key);
    }
    // ...and free places go to the most deserving, clear of the point under the pointer.
    if (ROT.on.size < B) {
      const score = L => L.wt * (now - (ROT.seen.get(L.key) ?? ROT.t0 - 30000));
      for (const L of out.filter(L => !ROT.on.has(L.key)).sort((a, b) => score(b) - score(a))) {
        if (ROT.on.size >= B) break;
        const f = fits(L, avoid); if (!f) continue;
        placed.push(f.b); keep.push([L, f.X, f.Y]); ROT.on.set(L.key, now);
        ROT.alpha.set(L.key, ROT.ease && !reduceMotion() ? 0 : 1);
      }
    }
    ROT.ease = false;
    return keep;
  }
  // A swap while the map is left alone: the label named longest gives way, fading out as the next fades in.
  function rotate(force) {
    if (!force && (reduceMotion() || document.hidden || performance.now() < stillUntil || drag || lasso)) return;
    const r = wrap.getBoundingClientRect(); if (!force && (r.bottom < 0 || r.top > innerHeight)) return;
    const now = performance.now(), old = [...ROT.on].sort((a, b) => a[1] - b[1])[0];
    if (!old || ROT.on.size < budget() || (!force && (now - old[1] < ROT_HOLD || now - (ROT.last || 0) < ROT_HOLD / budget()))) return;
    ROT.last = now;
    const L = LAB.find(x => x[0].key === old[0]);
    ROT.on.delete(old[0]); ROT.seen.set(old[0], now);
    if (L && !reduceMotion()) ROT.fading.push({ L: L[0], X: L[1], Y: L[2], a: 1, v: `${V.k},${V.cx},${V.cy}` });
    ROT.ease = true; draw(); fadeLoop();
  }
  let fadeRaf = 0;
  function fadeLoop() {
    if (fadeRaf) return;
    const step = () => {
      fadeRaf = 0; let busy = false;
      for (const f of ROT.fading) { f.a -= 0.12; busy ||= f.a > 0; }
      ROT.fading = ROT.fading.filter(f => f.a > 0);
      for (const [k, a] of ROT.alpha) if (a < 1) { ROT.alpha.set(k, Math.min(1, a + 0.12)); busy = true; }
      drawOverlay();
      if (busy) fadeRaf = requestAnimationFrame(step);
    };
    fadeRaf = requestAnimationFrame(step);
  }
  setInterval(() => rotate(false), 1000);

  // ── overlay: contours, labels, hover and the lasso ──
  let hover = null, lasso = null, LAB = [];
  function drawOverlay() {
    oc.setTransform(dpr, 0, 0, dpr, 0, 0); oc.clearRect(0, 0, W, H);
    if (contours.length) {
      oc.lineWidth = 1; oc.strokeStyle = T.ink3;
      contours.forEach((seg, n) => {
        oc.globalAlpha = 0.18 + n * 0.08; oc.beginPath();
        for (const [a, b] of seg) { oc.moveTo(sx(a[0]), sy(a[1])); oc.lineTo(sx(b[0]), sy(b[1])); }
        oc.stroke();
      });
      oc.globalAlpha = 1;
    }
    const avoid = hover ? [[sx(hover.x) - 10, sy(hover.y) - 10, sx(hover.x) + 10, sy(hover.y) + 10]] : [];
    LAB = labels(avoid);
    oc.textAlign = "center"; oc.textBaseline = "middle"; oc.lineJoin = "round";
    const text = (L, X, Y, a) => {
      oc.globalAlpha = a; oc.font = fontOf(L.w, L.px); oc.lineWidth = 3.5; oc.strokeStyle = T.mapbg || T.bg; oc.strokeText(L.text, X, Y);
      oc.fillStyle = L.ink; oc.fillText(L.text, X, Y);
    };
    for (const f of ROT.fading) if (f.v === `${V.k},${V.cx},${V.cy}`) text(f.L, f.X, f.Y, Math.max(0, f.a));
    for (const [L, X, Y] of LAB) text(L, X, Y, ROT.alpha.get(L.key) ?? 1);
    oc.globalAlpha = 1;
    if (hover) { oc.beginPath(); oc.arc(sx(hover.x), sy(hover.y), radius() + 3.5, 0, Math.PI * 2); oc.lineWidth = 2; oc.strokeStyle = T.ink; oc.stroke(); }
    if (lasso && lasso.length > 1) {
      oc.beginPath(); oc.moveTo(lasso[0][0], lasso[0][1]); for (const [x, y] of lasso) oc.lineTo(x, y); oc.closePath();
      oc.fillStyle = T.accent; oc.globalAlpha = 0.08; oc.fill(); oc.globalAlpha = 1;
      oc.setLineDash([5, 4]); oc.lineWidth = 1.5; oc.strokeStyle = T.accent; oc.stroke(); oc.setLineDash([]);
    }
  }
  let queued = false;
  const draw = () => { if (queued) return; queued = true; requestAnimationFrame(() => { queued = false; drawPoints(); drawOverlay(); }); };

  function size() {
    const r = wrap.getBoundingClientRect(); dpr = Math.min(2, devicePixelRatio || 1);
    W = Math.max(1, Math.round(r.width)); H = Math.max(1, Math.round(r.height));
    for (const c of [cv, ov]) { c.width = W * dpr; c.height = H * dpr; c.style.width = W + "px"; c.style.height = H + "px"; }
    fit(); stage(); draw();
  }

  // ── linked views ──
  const dfmt = d => { try { return new Date(d + "T00:00:00Z").toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" }); } catch { return d; } };
  function timeline() {
    const svg = $("#atTime"), w = svg.clientWidth || 320, h = 96, n = DAYS.length, gap = 2, bw = Math.max(2, (w - gap * (n - 1)) / n);
    const base = new Map(), sel = new Map();
    for (const p of P) if (pass(p, "time")) base.set(p.d, (base.get(p.d) || 0) + 1);
    for (const p of focusSet()) sel.set(p.d, (sel.get(p.d) || 0) + 1);
    const mx = Math.max(1, ...base.values()), y = v => h - 16 - (h - 22) * v / mx;
    const bar = (x, v, cls) => { const top = y(v), r = Math.min(4, bw / 2, h - 16 - top); return v ? `<path class="${cls}" d="M${x},${h - 16}V${top + r}q0,-${r} ${r},-${r}h${bw - 2 * r}q${r},0 ${r},${r}V${h - 16}Z"/>` : ""; };
    svg.setAttribute("viewBox", `0 0 ${w} ${h}`); svg.setAttribute("height", h);
    const inR = d => (!S.from || d >= S.from) && (!S.to || d <= S.to);
    svg.innerHTML = DAYS.map((d, i) => { const x = i * (bw + gap), b = base.get(d) || 0, s = inR(d) ? sel.get(d) || 0 : 0;
      return `<g data-d="${d}"><title>${esc(dfmt(d))}: ${b} shown${S.pick.size ? `, ${sel.get(d) || 0} picked` : ""}</title><rect class="hit" x="${x}" y="0" width="${bw + gap}" height="${h}"/>`
        + bar(x, b, inR(d) ? "tb" : "tb off") + bar(x, s, "ts") + `</g>`; }).join("")
      + (n ? `<text x="0" y="${h - 3}" class="tl">${esc(dfmt(DAYS[0]))}</text><text x="${w}" y="${h - 3}" class="tl" text-anchor="end">${esc(dfmt(DAYS[n - 1]))}</text>` : "");
    $("#atTimeNote").innerHTML = S.from || S.to ? `Kept: ${esc(dfmt(S.from || DAYS[0]))} – ${esc(dfmt(S.to || DAYS[n - 1]))} · <button class="linkish" type="button" id="atTimeAll">all days</button>` : "Drag across days to keep only those.";
  }
  function facet(box, key, vals, label, cnt) {
    const counts = new Map();
    const base = P.filter(p => pass(p, key) && (!S.pick.size || S.pick.has(p.id)));
    for (const p of base) counts.set(cnt(p), (counts.get(cnt(p)) || 0) + 1);
    const mx = Math.max(1, ...counts.values()), on = key === "dom" ? S.dom : S.src;
    box.innerHTML = vals.map(v => { const c = counts.get(v) || 0;
      return `<button type="button" data-k="${key}" data-v="${esc(v)}" aria-pressed="${on.has(v)}"${c || on.has(v) ? "" : " disabled"}>`
        + `${key === "dom" ? `<i class="dot" style="--c:var(--t${v % 12})"></i>` : ""}<span>${esc(label(v))}</span><b>${c}</b><em style="--w:${(100 * c / mx).toFixed(1)}%"></em></button>`; }).join("");
  }
  const SRCS = [...new Set(P.map(p => p.src))].sort((a, b) => P.filter(p => p.src === b).length - P.filter(p => p.src === a).length);
  function table() {
    const t = $("#atTable"), rows = focusSet().slice().sort((a, b) => b.d.localeCompare(a.d) || b.i - a.i);
    t.tBodies[0].innerHTML = rows.map(p => `<tr data-id="${p.id}"><td><a href="${esc(p.u)}">${esc(p.t)}</a></td><td><i class="dot" style="--c:var(--t${p.g % 12})"></i> ${esc(tname[p.g])}</td>`
      + `<td>${esc(p.src)}</td><td data-v="${p.d}">${esc(dfmt(p.d))}</td></tr>`).join("");
    t.querySelectorAll("th").forEach(h => h.removeAttribute("aria-sort"));
    CE.pager(t, true);
  }
  function legend() {
    const L = $("#atLegend");
    const ramp = (lo, hi, cs) => `<span class="lt">${lo}</span><span class="lramp" style="background:linear-gradient(90deg,${cs.join(",")})"></span><span class="lt">${hi}</span>`;
    L.innerHTML = S.color === "age" ? ramp(esc(dfmt(DAYS[0] || "")), esc(dfmt(DAYS.at(-1) || "")), T.seq)
      : S.color === "ev" ? [...D.strength].reverse().map((s, j) => `<span><i class="dot" style="--c:var(--o${3 - j})"></i>${esc(s)}</span>`).join("") + `<span><i class="dot" style="--c:var(--ink-3)"></i>not rated</span>`
      : S.color === "theme" ? D.themes.map((th, i) => `<span><i class="dot" style="--c:var(--t${i % 8})"></i>${esc(th.label)}</span>`).join("")
      : D.topics.map(t => `<span><i class="dot" style="--c:var(--t${t.g % 12})"></i>${esc(t.name)}</span>`).join("");
  }
  function sel() {
    const n = focusSet().length, lib = $("#atLib"), ids = focusSet().map(p => p.id);
    const filtered = shown.length !== P.length;
    $("#atCount").textContent = `${shown.length.toLocaleString()} of ${P.length.toLocaleString()} shown`;
    $("#atSelInfo").innerHTML = S.pick.size ? `<b>${n.toLocaleString()}</b> picked` : filtered ? `<b>${n.toLocaleString()}</b> shown` : `All <b>${n.toLocaleString()}</b>`;
    $("#atClear").hidden = !S.pick.size;
    lib.href = S.pick.size || filtered ? `/library/?ids=${ids.join(",")}` : "/library/";
    lib.textContent = S.pick.size || filtered ? `Open ${n.toLocaleString()} in the Library` : "Open in the Library";
  }
  function update(redensity = true) {
    shown = P.filter(p => pass(p));
    const live = new Set(shown.map(p => p.id));
    for (const id of [...S.pick]) if (!live.has(id)) S.pick.delete(id);
    picked = shown.filter(p => S.pick.has(p.id));
    if (redensity) density();
    stage(); draw(); timeline();
    facet($("#atDom"), "dom", D.topics.map(t => t.g), g => tname[g], p => p.g);
    facet($("#atSrc"), "src", SRCS, s => s, p => p.src);
    table(); sel(); legend(); syncURL();
  }

  // ── interaction: move, zoom, hover, pick, lasso ──
  const local = e => { const r = ov.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  const nearest = (X, Y, max = 12) => { let best = null, bd = max * max; for (const p of shown) { const d = (sx(p.x) - X) ** 2 + (sy(p.y) - Y) ** 2; if (d < bd) { bd = d; best = p; } } return best; };
  const zoomAt = (X, Y, f) => { const x = dx(X), y = dy(Y); V.k = Math.max(0.6, Math.min(40, V.k * f)); V.cx = x - (X - W / 2) / (V.k * base); V.cy = y + (Y - H / 2) / (V.k * base); stage(); draw(); };
  ov.addEventListener("wheel", e => { e.preventDefault(); const [X, Y] = local(e); zoomAt(X, Y, Math.exp(-e.deltaY * (e.deltaMode ? 0.05 : 0.0018))); }, { passive: false });
  const ptrs = new Map(); let drag = null, moved = false, pinch = 0;
  for (const ev of ["pointermove", "pointerdown", "wheel", "keydown"]) (ev === "keydown" ? wrap : ov).addEventListener(ev, () => (stillUntil = performance.now() + 2500), { passive: true });
  ov.addEventListener("pointerdown", e => {
    ov.setPointerCapture(e.pointerId); ptrs.set(e.pointerId, local(e)); moved = false;
    if (ptrs.size === 2) { const [a, b] = [...ptrs.values()]; pinch = Math.hypot(a[0] - b[0], a[1] - b[1]); lasso = null; drag = null; return; }
    const [X, Y] = local(e);
    drag = { X, Y, cx: V.cx, cy: V.cy, lasso: S.mode === "lasso" || e.shiftKey && e.altKey };
    if (drag.lasso) lasso = [[X, Y]];
  });
  ov.addEventListener("pointermove", e => {
    const [X, Y] = local(e);
    if (ptrs.has(e.pointerId)) ptrs.set(e.pointerId, [X, Y]);
    if (ptrs.size === 2 && pinch) { const [a, b] = [...ptrs.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]); zoomAt((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, d / pinch); pinch = d; moved = true; return; }
    if (drag) {
      if (Math.hypot(X - drag.X, Y - drag.Y) > 3) moved = true;
      if (drag.lasso) { lasso.push([X, Y]); draw(); }
      else if (moved) { V.cx = drag.cx - (X - drag.X) / (V.k * base); V.cy = drag.cy + (Y - drag.Y) / (V.k * base); draw(); }
      return;
    }
    const h = nearest(X, Y);
    if (h !== hover) { hover = h; draw(); }
    ov.style.cursor = h ? "pointer" : S.mode === "lasso" ? "crosshair" : "grab";
    if (h) {
      tip.hidden = false; tip.innerHTML = `<span>${esc(tname[h.g])} · ${esc(dfmt(h.d))}</span>${esc(h.t)}`;
      const r = wrap.getBoundingClientRect(), tw = tip.offsetWidth;
      tip.style.left = Math.min(r.width - tw - 8, X + 14) + "px"; tip.style.top = Math.max(8, Y - 12 - tip.offsetHeight) + "px";
    } else tip.hidden = true;
  });
  const inPoly = (x, y, poly) => { let c = false; for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j]; if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) c = !c; } return c; };
  function pickPoly(poly, add) {
    const got = shown.filter(p => inPoly(sx(p.x), sy(p.y), poly));
    if (!add) S.pick.clear();
    for (const p of got) S.pick.add(p.id);
    update(false);
    return got.length;
  }
  ov.addEventListener("pointerup", e => {
    ptrs.delete(e.pointerId); if (ptrs.size < 2) pinch = 0;
    const d = drag; drag = null;
    if (!d) return;
    if (d.lasso && lasso && lasso.length > 2 && moved) { pickPoly(lasso, e.shiftKey); lasso = null; draw(); return; }
    lasso = null;
    if (moved) { draw(); return; }
    const [X, Y] = local(e), h = nearest(X, Y);
    if (h) { if (e.shiftKey || e.metaKey || e.ctrlKey) S.pick.has(h.id) ? S.pick.delete(h.id) : S.pick.add(h.id); else if (S.pick.size === 1 && S.pick.has(h.id)) S.pick.clear(); else { S.pick.clear(); S.pick.add(h.id); } }
    else S.pick.clear();
    update(false);
  });
  ov.addEventListener("pointerleave", () => { if (!drag) { hover = null; tip.hidden = true; draw(); } });
  ov.addEventListener("dblclick", e => { const [X, Y] = local(e), h = nearest(X, Y); if (h) location.href = h.u; });
  cv.tabIndex = 0;
  cv.addEventListener("keydown", e => {
    const step = 60 / (V.k * base);
    const k = { ArrowLeft: () => V.cx -= step, ArrowRight: () => V.cx += step, ArrowUp: () => V.cy += step, ArrowDown: () => V.cy -= step,
                "+": () => zoomAt(W / 2, H / 2, 1.4), "=": () => zoomAt(W / 2, H / 2, 1.4), "-": () => zoomAt(W / 2, H / 2, 1 / 1.4), "0": reset,
                Escape: () => { S.pick.clear(); update(false); }, l: () => setMode(S.mode === "lasso" ? "pan" : "lasso") }[e.key];
    if (k) { e.preventDefault(); k(); draw(); }
  });
  function reset() { V.cx = (X0 + X1) / 2; V.cy = (Y0 + Y1) / 2; V.k = 1; stage(); draw(); }
  function setMode(m) { S.mode = m; $$("#atMode button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.v === m))); ov.style.cursor = m === "lasso" ? "crosshair" : "grab"; }
  $("#atMode").addEventListener("click", e => { const b = e.target.closest("button"); if (b) setMode(b.dataset.v); });
  $("#atIn").addEventListener("click", () => zoomAt(W / 2, H / 2, 1.5));
  $("#atOut").addEventListener("click", () => zoomAt(W / 2, H / 2, 1 / 1.5));
  $("#atReset").addEventListener("click", reset);
  const color = $("#atColor"); color.value = S.color;
  color.addEventListener("change", () => { S.color = color.value; stage(); draw(); legend(); syncURL(); });
  const dens = $("#atDensity"); dens.checked = S.density;
  dens.addEventListener("change", () => { S.density = dens.checked; density(); draw(); syncURL(); });
  const find = $("#atFind"); find.value = S.q;
  let ft; find.addEventListener("input", () => { clearTimeout(ft); ft = setTimeout(() => { S.q = find.value.trim(); update(); }, 160); });
  $("#atClear").addEventListener("click", () => { S.pick.clear(); update(false); });
  document.querySelector(".atlinked").addEventListener("click", e => {
    const b = e.target.closest("[data-k]");
    if (b) { const set = b.dataset.k === "dom" ? S.dom : S.src, v = b.dataset.k === "dom" ? +b.dataset.v : b.dataset.v; set.has(v) ? set.delete(v) : set.add(v); update(); return; }
    if (e.target.closest("#atTimeAll")) { S.from = S.to = ""; update(); }
  });
  // Brushing the timeline: drag across days to keep them; a click on one day keeps that day, again to let it go.
  const svg = $("#atTime"); let brush = null;
  const dayAt = e => { const g = document.elementFromPoint(e.clientX, e.clientY)?.closest("[data-d]"); return g?.dataset.d; };
  svg.addEventListener("pointerdown", e => { const d = dayAt(e); if (!d) return; svg.setPointerCapture(e.pointerId); brush = { a: d, b: d }; });
  svg.addEventListener("pointermove", e => { if (!brush) return; const r = svg.getBoundingClientRect(), i = Math.max(0, Math.min(DAYS.length - 1, Math.floor((e.clientX - r.left) / r.width * DAYS.length)));
    brush.b = DAYS[i]; const [lo, hi] = [brush.a, brush.b].sort(); svg.querySelectorAll("[data-d]").forEach(g => g.classList.toggle("brush", g.dataset.d >= lo && g.dataset.d <= hi)); });
  svg.addEventListener("pointerup", () => { if (!brush) return; const [lo, hi] = [brush.a, brush.b].sort(); brush = null;
    if (lo === hi && S.from === lo && S.to === hi) S.from = S.to = ""; else { S.from = lo; S.to = hi; } update(); });
  addEventListener("ce:prefs", () => { T = CE.tokens(); stage(); draw(); legend(); });
  new ResizeObserver(size).observe(wrap);
  size(); update();

  // A read-only hook for the automated page tests.
  window.CEatlas = { gl: useGL, shown: () => shown.length, picked: () => S.pick.size, labels: () => LAB.length, named: () => [...ROT.on.keys()], rotate: () => { rotate(true); return [...ROT.on.keys()]; }, contours: () => contours.reduce((s, c) => s + c.length, 0),
    screen: id => { const p = byId.get(id); const r = ov.getBoundingClientRect(); return p && [r.left + sx(p.x), r.top + sy(p.y)]; },
    lasso: poly => pickPoly(poly, false), zoom: f => zoomAt(W / 2, H / 2, f), view: () => ({ ...V }) };
})();
