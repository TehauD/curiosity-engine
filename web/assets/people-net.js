/* How the people connect: a force-laid network of researchers (people/network.json).
   Barnes–Hut repulsion, springs along ties, a little gravity. Pan, zoom, hover, click to focus a person and their ties;
   #p=<id> focuses a person, #circle-<n> lights up a circle. */
(() => {
  const cv = document.getElementById("pnet");
  if (!cv) return;
  const ctx = cv.getContext("2d");
  const tip = document.getElementById("ntip"), side = document.getElementById("nside"), find = document.getElementById("nfind");
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches || document.documentElement.dataset.motion === "reduce";
  let D, N = [], E = [], adj = [], mask = 31, focus = -1, circle = -1, hover = -1;
  let touched = false, W = 0, H = 0, dpr = 1, view = { x: 0, y: 0, k: 1 }, alpha = 1, ticks = 0;

  function fit() {
    const r = cv.parentElement.getBoundingClientRect();
    dpr = Math.min(2, devicePixelRatio || 1);
    W = r.width; H = Math.max(420, Math.min(760, innerHeight * 0.72));
    cv.style.height = H + "px";
    cv.width = W * dpr; cv.height = H * dpr;
  }

  // ── layout ──
  function init() {
    const nc = D.circles.length, golden = Math.PI * (3 - Math.sqrt(5));
    const centre = c => { const r = 60 * Math.sqrt(c + 1); return [r * Math.cos(c * golden), r * Math.sin(c * golden)]; };
    let seed = 7;
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    N = D.nodes.map((n, i) => {
      const [cx, cy] = n[4] >= 0 ? centre(n[4]) : centre(nc + (i % 40) * 3);
      return { i, name: n[0], url: n[1], g: n[2], d: n[3], c: n[4], aff: n[5], id: n[6], reach: n[7], x: cx + (rnd() - .5) * 30, y: cy + (rnd() - .5) * 30, vx: 0, vy: 0, r: 2.2 + Math.sqrt(n[3]) * 2 };
    });
    E = D.edges.map(e => ({ s: e[0], t: e[1], w: e[2], k: e[3] }));
    adj = N.map(() => []);
    E.forEach((e, j) => { adj[e.s].push(j); adj[e.t].push(j); });
  }

  function quad(nodes) {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const n of nodes) { x0 = Math.min(x0, n.x); y0 = Math.min(y0, n.y); x1 = Math.max(x1, n.x); y1 = Math.max(y1, n.y); }
    const size = Math.max(x1 - x0, y1 - y0) + 1;
    const root = { x: x0, y: y0, s: size, m: 0, cx: 0, cy: 0, kids: null, n: null };
    const insert = (q, n, depth) => {
      q.cx = (q.cx * q.m + n.x) / (q.m + 1); q.cy = (q.cy * q.m + n.y) / (q.m + 1); q.m++;
      if (!q.kids && !q.n) { q.n = n; return; }
      if (depth > 18) return;
      if (!q.kids) {
        const h = q.s / 2;
        q.kids = [0, 1, 2, 3].map(k => ({ x: q.x + (k & 1) * h, y: q.y + (k >> 1) * h, s: h, m: 0, cx: 0, cy: 0, kids: null, n: null }));
        const o = q.n; q.n = null;
        put(q, o, depth);
      }
      put(q, n, depth);
    };
    const put = (q, n, depth) => {
      const h = q.s / 2, k = (n.x >= q.x + h ? 1 : 0) + (n.y >= q.y + h ? 2 : 0);
      insert(q.kids[k], n, depth + 1);
    };
    for (const n of nodes) insert(root, n, 0);
    return root;
  }

  function tick() {
    const rep = 260, theta2 = 0.81;
    const root = quad(N);
    for (const n of N) {
      const st = [root];
      while (st.length) {
        const q = st.pop();
        if (!q.m || q.n === n) continue;
        const dx = q.cx - n.x, dy = q.cy - n.y, d2 = dx * dx + dy * dy + 0.01;
        if (!q.kids || (q.s * q.s) / d2 < theta2) {
          const f = rep * q.m / d2 * alpha;
          n.vx -= dx * f / Math.sqrt(d2); n.vy -= dy * f / Math.sqrt(d2);
        } else st.push(...q.kids);
      }
    }
    for (const e of E) {
      const a = N[e.s], b = N[e.t];
      const dx = b.x - a.x, dy = b.y - a.y, d = Math.sqrt(dx * dx + dy * dy) || 1;
      const len = e.k & 1 ? 18 : 46, k = (e.k & 1 ? 0.06 : 0.025) * Math.min(2, e.w) * alpha;
      const f = (d - len) * k / d;
      a.vx += dx * f; a.vy += dy * f; b.vx -= dx * f; b.vy -= dy * f;
    }
    for (const n of N) {
      n.vx -= n.x * 0.004 * alpha; n.vy -= n.y * 0.004 * alpha;
      n.vx *= 0.6; n.vy *= 0.6;
      n.x += Math.max(-20, Math.min(20, n.vx)); n.y += Math.max(-20, Math.min(20, n.vy));
    }
    alpha = Math.max(0.02, alpha * 0.985);
    ticks++;
  }

  function frame() {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const n of N) { x0 = Math.min(x0, n.x); y0 = Math.min(y0, n.y); x1 = Math.max(x1, n.x); y1 = Math.max(y1, n.y); }
    const k = Math.min(W / (x1 - x0 + 60), H / (y1 - y0 + 60));
    view = { k, x: W / 2 - k * (x0 + x1) / 2, y: H / 2 - k * (y0 + y1) / 2 };
  }

  // ── drawing ──
  const P = n => [n.x * view.k + view.x, n.y * view.k + view.y];
  function lit() {
    if (focus >= 0) { const s = new Set([focus]); adj[focus].forEach(j => { if (E[j].k & mask) { s.add(E[j].s); s.add(E[j].t); } }); return s; }
    if (circle >= 0) return new Set(N.filter(n => n.c === circle).map(n => n.i));
    return null;
  }
  function draw() {
    const topics = D.topics.map((_, g) => css(`--t${g % 12}`));
    const ink = css("--ink"), ink3 = css("--ink-3"), line2 = css("--line-2"), accent = css("--accent"), bg = css("--surface");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    const L = lit();
    const on = i => !L || L.has(i);
    ctx.lineCap = "round";
    // Batched: one path per (kind, strength band), and one per (territory, lit) for the dots, so a frame stays cheap
    // even on a software-rendered canvas.
    const bands = new Map();
    for (const e of E) {
      if (!(e.k & mask)) continue;
      if (L && !(on(e.s) && on(e.t))) continue;
      if (focus >= 0 && e.s !== focus && e.t !== focus) continue;
      const co = e.k & 1, w = Math.min(3, Math.round(e.w * 2)), key = co * 10 + w;
      let b = bands.get(key);
      if (!b) bands.set(key, b = { co, w, path: new Path2D() });
      const [ax, ay] = P(N[e.s]), [bx, by] = P(N[e.t]);
      b.path.moveTo(ax, ay); b.path.lineTo(bx, by);
    }
    for (const b of bands.values()) {
      const wt = b.w / 2;
      ctx.strokeStyle = b.co ? line2 : accent;
      ctx.globalAlpha = (L ? 0.85 : b.co ? 0.55 : 0.22) * Math.min(1, 0.4 + wt / 2);
      ctx.lineWidth = b.co ? 1 : Math.min(2.5, 0.6 + wt * 0.6);
      ctx.stroke(b.path);
    }
    ctx.globalAlpha = 1;
    const zr = Math.max(0.7, Math.min(2.2, Math.sqrt(view.k)));
    const dots = new Map();
    for (const n of N) {
      const [x, y] = P(n);
      if (x < -20 || y < -20 || x > W + 20 || y > H + 20) continue;
      const key = n.g * 2 + (on(n.i) ? 1 : 0);
      let d = dots.get(key);
      if (!d) dots.set(key, d = { g: n.g, lit: on(n.i), path: new Path2D() });
      d.path.moveTo(x + n.r * zr, y); d.path.arc(x, y, n.r * zr, 0, 7);
    }
    ctx.lineWidth = 1.5; ctx.strokeStyle = bg;
    for (const d of [...dots.values()].sort((a, b) => a.lit - b.lit)) {
      ctx.globalAlpha = d.lit ? 1 : 0.13;
      ctx.fillStyle = topics[d.g] || ink3;
      ctx.fill(d.path); ctx.stroke(d.path);
    }
    ctx.globalAlpha = 1;
    for (const i of [focus, hover]) {
      if (i < 0) continue;
      const n = N[i], [x, y] = P(n);
      ctx.lineWidth = 2; ctx.strokeStyle = ink; ctx.beginPath(); ctx.arc(x, y, n.r * zr + 3, 0, 7); ctx.stroke();
    }
    ctx.globalAlpha = 1;
    // Names: the focused neighbourhood, or the most-read people, more as you zoom in.
    const fs = 11;
    ctx.font = `600 ${fs}px Inter, system-ui, sans-serif`;
    ctx.textBaseline = "middle";
    const minD = L ? 0 : view.k > 2.2 ? 1 : 2;
    const placed = [];
    const cand = N.filter(n => (L ? L.has(n.i) : n.d >= minD)).sort((a, b) => (b.i === focus) - (a.i === focus) || b.d - a.d || b.reach - a.reach);
    for (const n of cand.slice(0, L ? 60 : 80)) {
      const [x, y] = P(n), tx = x + n.r * zr + 4, w = ctx.measureText(n.name).width;
      if (tx < 0 || tx + w > W || y < 8 || y > H - 8) continue;
      if (placed.some(b => tx < b[0] + b[2] && tx + w > b[0] && Math.abs(y - b[1]) < fs + 2)) continue;
      placed.push([tx, y, w]);
      ctx.lineWidth = 3; ctx.strokeStyle = bg; ctx.strokeText(n.name, tx, y);
      ctx.fillStyle = ink; ctx.fillText(n.name, tx, y);
    }
  }

  // ── focus panel ──
  const KL = { 1: "co-author", 2: "linked work", 4: "close in meaning", 8: "shared idea", 16: "same institution" };
  function showSide(i) {
    if (i < 0) { side.hidden = true; return; }
    const n = N[i];
    const ties = adj[i].map(j => E[j]).filter(e => e.k & mask).sort((a, b) => b.w - a.w);
    const kinds = k => Object.entries(KL).filter(([b]) => k & b).map(([, l]) => l).join(", ");
    const c = n.c >= 0 ? D.circles[n.c] : null;
    side.innerHTML = `<button class="linkish close" aria-label="Close">×</button><h3><a href="${esc(n.url)}">${esc(n.name)}</a></h3>`
      + `<p class="small muted">${esc(n.aff || "")}</p><p class="small">${n.d} discover${n.d === 1 ? "y" : "ies"} here${n.reach >= 2 ? ` · bridges ${n.reach} circles` : ""}</p>`
      + (c ? `<p class="small">Circle: <a href="#circle-${n.c}">${esc(c.name)}</a></p>` : "")
      + `<p><button class="btn sm follow" data-follow="${esc(n.id)}" data-name="${esc(n.name)}" data-url="${esc(n.url)}" aria-pressed="false">Follow</button> <a class="btn ghost sm" href="${esc(n.url)}">Open →</a></p>`
      + (ties.length ? `<h4>${ties.length} tie${ties.length === 1 ? "" : "s"}</h4><ul class="plain">` + ties.slice(0, 18).map(e => {
        const o = N[e.s === i ? e.t : e.s];
        return `<li><a href="#p=${esc(o.id)}" data-i="${o.i}">${esc(o.name)}</a> <span class="xs muted">${kinds(e.k)}</span></li>`;
      }).join("") + "</ul>" : "");
    side.hidden = false;
    window.CEfollow?.paint(side);
  }
  function setFocus(i, center) {
    if (center) touched = true;
    focus = i; circle = -1; showSide(i);
    if (i >= 0 && center) {
      const n = N[i]; view.k = Math.max(view.k, 1.6); view.x = W / 2 - n.x * view.k; view.y = H / 2 - n.y * view.k;
    }
    draw();
  }
  function setCircle(c) {
    touched = true;
    circle = c; focus = -1; showSide(-1);
    const ms = N.filter(n => n.c === c);
    if (ms.length) {
      // Frame the bulk of the circle (10th to 90th percentile), so one far-flung member does not shrink the view.
      const q = (a, f) => a[Math.min(a.length - 1, Math.floor(f * a.length))];
      const xs = ms.map(n => n.x).sort((a, b) => a - b), ys = ms.map(n => n.y).sort((a, b) => a - b);
      const x0 = q(xs, .1), x1 = q(xs, .9), y0 = q(ys, .1), y1 = q(ys, .9);
      const k = Math.min(3, W / (x1 - x0 + 200), H / (y1 - y0 + 200));
      view = { k, x: W / 2 - k * (x0 + x1) / 2, y: H / 2 - k * (y0 + y1) / 2 };
    }
    draw();
    document.querySelectorAll(".circle.on").forEach(x => x.classList.remove("on"));
    document.getElementById(`circle-${c}`)?.classList.add("on");
  }

  function hit(mx, my) {
    let best = -1, bd = 1e9;
    const zr = Math.max(0.7, Math.min(2.2, Math.sqrt(view.k)));
    for (const n of N) {
      const [x, y] = P(n), d = (x - mx) ** 2 + (y - my) ** 2, r = n.r * zr + 5;
      if (d < r * r && d < bd) { bd = d; best = n.i; }
    }
    return best;
  }

  function route() {
    const h = decodeURIComponent(location.hash.slice(1));
    if (h.startsWith("p=")) { const n = N.find(n => n.id === h.slice(2)); if (n) { setFocus(n.i, true); cv.scrollIntoView({ block: "center" }); } }
    else if (h.startsWith("circle-")) { setCircle(+h.slice(7)); cv.scrollIntoView({ block: "center" }); }
  }

  // ── events ──
  let drag = null;
  cv.addEventListener("pointerdown", e => { touched = true; drag = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y, moved: false }; cv.setPointerCapture(e.pointerId); });
  cv.addEventListener("pointermove", e => {
    const r = cv.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
    if (drag) {
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
      view.x = drag.vx + dx; view.y = drag.vy + dy; draw(); return;
    }
    const h = hit(mx, my);
    if (h !== hover) {
      hover = h; draw();
      if (h >= 0) {
        const n = N[h];
        tip.innerHTML = `<b>${esc(n.name)}</b><br><span class="muted">${esc(n.aff || "")}</span><br>${n.d} discover${n.d === 1 ? "y" : "ies"} · ${esc(D.topics[n.g] || "")}`;
        tip.hidden = false;
      } else tip.hidden = true;
    }
    if (hover >= 0) { tip.style.left = Math.min(W - 220, mx + 14) + "px"; tip.style.top = my + 14 + "px"; }
    cv.style.cursor = hover >= 0 ? "pointer" : "grab";
  });
  cv.addEventListener("pointerup", e => {
    const d = drag; drag = null;
    if (d && !d.moved) {
      const r = cv.getBoundingClientRect(), h = hit(e.clientX - r.left, e.clientY - r.top);
      history.replaceState(null, "", h >= 0 ? `#p=${encodeURIComponent(N[h].id)}` : location.pathname);
      setFocus(h, false);
    }
  });
  cv.addEventListener("pointerleave", () => { hover = -1; tip.hidden = true; draw(); });
  cv.addEventListener("wheel", e => {
    e.preventDefault(); touched = true;
    const r = cv.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
    const f = Math.exp(-e.deltaY * 0.0015), k = Math.max(0.2, Math.min(12, view.k * f));
    view.x = mx - (mx - view.x) * k / view.k; view.y = my - (my - view.y) * k / view.k; view.k = k; draw();
  }, { passive: false });
  side.addEventListener("click", e => {
    if (e.target.closest(".close")) { history.replaceState(null, "", location.pathname); setFocus(-1); return; }
    const a = e.target.closest("[data-i]");
    if (a) { e.preventDefault(); const n = N[+a.dataset.i]; history.replaceState(null, "", `#p=${encodeURIComponent(n.id)}`); setFocus(n.i, true); }
  });
  document.querySelectorAll("[data-kind]").forEach(b => b.addEventListener("change", () => {
    mask = [...document.querySelectorAll("[data-kind]")].reduce((m, x) => m | (x.checked ? +x.dataset.kind : 0), 0);
    if (focus >= 0) showSide(focus);
    draw();
  }));
  document.querySelectorAll("[data-circle]").forEach(a => a.addEventListener("click", e => {
    e.preventDefault(); history.replaceState(null, "", `#circle-${a.dataset.circle}`);
    setCircle(+a.dataset.circle); cv.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "center" });
  }));
  find?.addEventListener("change", () => {
    const q = find.value.trim().toLowerCase(), n = N.find(n => n.name.toLowerCase() === q) || N.find(n => n.name.toLowerCase().includes(q));
    if (n) { history.replaceState(null, "", `#p=${encodeURIComponent(n.id)}`); setFocus(n.i, true); }
  });
  addEventListener("hashchange", route);
  addEventListener("resize", () => { fit(); frame(); draw(); });
  addEventListener("ce:prefs", () => requestAnimationFrame(draw));

  (async () => {
    window.CEnetStage = "fetch";
    D = await (await fetch("/people/network.json")).json();
    window.CEnetStage = "init";
    fit(); init();
    document.getElementById("nnames").innerHTML = D.nodes.slice(0, 1500).map(n => `<option value="${esc(n[0])}">`).join("");
    const api = () => (window.CEnet = { n: N.length, e: E.length, ticks, settled: ticks >= 260, focus: id => { const n = N.find(x => x.id === id); if (n) setFocus(n.i, true); return focus; }, lit: () => (lit() || new Set()).size });
    api();
    const done = () => { if (!touched) frame(); draw(); api(); window.CEnet.settled = true; route(); };
    if (reduce) { for (let i = 0; i < 260; i++) tick(); done(); return; }
    for (let i = 0; i < 12; i++) tick();
    frame(); draw();
    // Settle within a time budget: about 12 ms of work a frame, and done after 260 steps or four seconds, whichever comes first.
    const t0 = performance.now();
    let lastDraw = 0, cost = 0, gone = false;
    addEventListener("pagehide", () => (gone = true));
    const step = () => {
      const f0 = performance.now();
      do tick(); while (performance.now() - f0 < 12 && ticks < 260);
      window.CEnetStage = `ticks ${ticks}, hidden ${document.hidden}`;
      if (gone) return;
      if (!touched) frame();
      // Animate the settling only where drawing is cheap; on slow machines draw once, at the end.
      if (cost < 30 && performance.now() - lastDraw > 120) { const d0 = performance.now(); draw(); lastDraw = performance.now(); cost = lastDraw - d0; }
      if (ticks < 260 && performance.now() - t0 < 4000) next(step); else done();
    };
    // Animation frames pause in background tabs; fall back to timers there so the layout still finishes.
    const next = f => (document.hidden ? setTimeout(f, 0) : requestAnimationFrame(f));
    next(step);
  })();
})();
