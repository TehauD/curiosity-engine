// Fitness versus truth: a small evolutionary game in the spirit of Hoffman's interface theory of perception.
// Two strategies see the same world with the same number of colours. "Truth" colours each patch by how much
// resource it holds (equal-width bins of quantity); "Interface" colours it by how much it pays (equal-width bins of
// payoff). Each picks the patch whose colour looks best; both are paid the real payoff. Replicator dynamics decide
// which type spreads.
(() => {
  const $ = s => document.querySelector(s);
  if (!$("#cv-world")) return;
  const T = () => CE.tokens();
  const S = { shape: 0.7, peak: 0.5, cats: 3, k: 3 };
  const SIG = 0.15;

  // ── the world ─────────────────────────────────────────────
  const raw = r => (1 - S.shape) * r + S.shape * Math.exp(-(((r - S.peak) / SIG) ** 2));
  let fmax = 1;
  const norm = () => { fmax = 1e-9; for (let i = 0; i <= 400; i++) fmax = Math.max(fmax, raw(i / 400)); };
  const pay = r => raw(r) / fmax;                                              // 0..1
  const bin = (x, n) => Math.min(n - 1, Math.floor(x * n));
  const seeTruth = r => bin(r, S.cats);
  const seeFit = r => bin(pay(r), S.cats);
  const pick = (rs, see) => {                                                    // highest-looking patch, ties at random
    let best = -1, opts = [];
    rs.forEach((r, i) => { const c = see(r); if (c > best) { best = c; opts = [i]; } else if (c === best) opts.push(i); });
    return opts[Math.floor(Math.random() * opts.length)];
  };
  const meanPay = (n = 1500) => {
    let t = 0, f = 0;
    for (let j = 0; j < n; j++) {
      const rs = Array.from({ length: S.k }, Math.random);
      t += pay(rs[pick(rs, seeTruth)]); f += pay(rs[pick(rs, seeFit)]);
    }
    return { t: t / n, f: f / n };
  };

  // ── canvas helpers ────────────────────────────────────────
  function canvas(id) {
    const c = $(id), dpr = window.devicePixelRatio || 1, w = c.clientWidth, h = +c.getAttribute("height");
    c.width = w * dpr; c.height = h * dpr; c.style.height = h + "px";
    const g = c.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.font = "12px Inter, system-ui, sans-serif"; g.textBaseline = "middle";
    return { c, g, w, h };
  }
  const hex = h => { h = h.replace("#", ""); if (h.length === 3) h = h.replace(/./g, "$&$&"); const n = parseInt(h, 16); return [n >> 16 & 255, n >> 8 & 255, n & 255]; };
  const mix = (a, b, t) => { const A = hex(a), B = hex(b); return `rgb(${A.map((v, i) => Math.round(v + (B[i] - v) * t)).join(",")})`; };
  const ramp = (i, n) => { const q = T().seq; return q[2 + Math.round((i / Math.max(1, n - 1)) * 5)]; };
  const tip = (() => { const d = document.createElement("div"); d.className = "tt simtip"; d.hidden = true; document.body.appendChild(d); return d; })();
  const showTip = (e, html) => { tip.innerHTML = html; tip.hidden = false; tip.style.left = e.clientX + 14 + "px"; tip.style.top = e.clientY + 14 + "px"; };

  // ── the world chart: payoff curve and the two perception strips ──
  function drawWorld() {
    const { g, w, h } = canvas("#cv-world"), t = T();
    const L = 96, R = w - 12, top = 10, ch = 120, sy = top + ch + 26, sh = 22;
    const X = r => L + r * (R - L), Y = v => top + ch - v * ch;
    g.strokeStyle = t.grid; g.lineWidth = 1;
    for (const v of [0, 0.5, 1]) { g.beginPath(); g.moveTo(L, Y(v)); g.lineTo(R, Y(v)); g.stroke(); }
    g.fillStyle = t.ink3; g.textAlign = "right";
    g.fillText("payoff", L - 10, Y(0.5)); g.fillText("high", L - 10, Y(1)); g.fillText("none", L - 10, Y(0));
    g.textAlign = "center"; g.fillText("amount of resource in a patch →", (L + R) / 2, h - 8);
    g.strokeStyle = t.ink; g.lineWidth = 2; g.beginPath();
    for (let i = 0; i <= 200; i++) { const r = i / 200; i ? g.lineTo(X(r), Y(pay(r))) : g.moveTo(X(r), Y(pay(r))); }
    g.stroke();
    const strip = (y, see, label) => {
      for (let i = 0; i < 200; i++) { const r = (i + 0.5) / 200; g.fillStyle = ramp(see(r), S.cats); g.fillRect(X(i / 200), y, (R - L) / 200 + 0.6, sh); }
      g.fillStyle = t.ink2; g.textAlign = "right"; g.fillText(label, L - 10, y + sh / 2);
    };
    strip(sy, seeTruth, "truth sees"); strip(sy + sh + 8, seeFit, "interface sees");
    if (lastEnc) {   // mark the patches of the last encounter
      lastEnc.rs.forEach((r, i) => {
        g.fillStyle = i === lastEnc.ti || i === lastEnc.fi ? t.ink : t.ink3;
        g.beginPath(); g.arc(X(r), Y(pay(r)), i === lastEnc.ti || i === lastEnc.fi ? 5 : 3.5, 0, 7); g.fill();
      });
    }
  }

  // ── one encounter, shown tile by tile ──────────────────────
  let lastEnc = null;
  function encounter() {
    const rs = Array.from({ length: S.k }, Math.random), ti = pick(rs, seeTruth), fi = pick(rs, seeFit);
    lastEnc = { rs, ti, fi };
    const sw = (c) => `<i class="sw" style="background:${ramp(c, S.cats)}"></i>`;
    $("#encounter").innerHTML = `<div class="tiles">${rs.map((r, i) => `<div class="tile${i === ti ? " pt" : ""}${i === fi ? " pf" : ""}">
        <div class="amt"><b>${Math.round(r * 100)}</b><span>units</span></div><div class="worth">worth ${pay(r).toFixed(2)}</div>
        <div class="seen"><span>truth ${sw(seeTruth(r))}</span><span>interface ${sw(seeFit(r))}</span></div>
        <div class="who">${i === ti ? '<em class="et">truth picks</em>' : ""}${i === fi ? '<em class="ef">interface picks</em>' : ""}</div></div>`).join("")}</div>
      <p class="small">Truth-seer gets <b>${pay(rs[ti]).toFixed(2)}</b>; interface gets <b>${pay(rs[fi]).toFixed(2)}</b>.${seeTruth(rs[ti]) === seeTruth(rs[fi]) && ti !== fi ? " Both colours looked equal to the truth-seer, so it guessed." : ""}</p>`;
    drawWorld();
  }

  // ── evolution: replicator dynamics ─────────────────────────
  let hist = [], timer = null;
  const reset = () => { hist = [{ t: 0.5, f: 0.5, pt: 0, pf: 0 }]; stop(); drawPop(); verdict(); };
  function generation() {
    const last = hist.at(-1), m = meanPay(500), w = 3;                          // selection strength
    const ft = 1 + w * m.t, ff = 1 + w * m.f, avg = last.t * ft + last.f * ff;
    hist.push({ t: (last.t * ft) / avg, f: (last.f * ff) / avg, pt: m.t, pf: m.f });
    if (hist.length > 160 || hist.at(-1).f > 0.999 || hist.at(-1).t > 0.999) stop();
    drawPop(); verdict();
  }
  const stop = () => { clearInterval(timer); timer = null; $("#run").textContent = "▶ Evolve"; };
  function drawPop(hover) {
    const { g, w, h } = canvas("#cv-pop"), t = T(), L = 40, R = w - 92, top = 10, bot = h - 26;
    const N = 160, X = i => L + (i / N) * (R - L), Y = v => bot - v * (bot - top);
    g.strokeStyle = t.grid; g.lineWidth = 1;
    for (const v of [0, 0.5, 1]) { g.beginPath(); g.moveTo(L, Y(v)); g.lineTo(R, Y(v)); g.stroke(); }
    g.fillStyle = t.ink3; g.textAlign = "right"; for (const v of [0, 0.5, 1]) g.fillText(`${v * 100}%`, L - 6, Y(v));
    g.textAlign = "center"; g.fillText("generations →", (L + R) / 2, h - 8);
    const line = (key, col) => { g.strokeStyle = col; g.lineWidth = 2; g.beginPath(); hist.forEach((p, i) => (i ? g.lineTo(X(i), Y(p[key])) : g.moveTo(X(i), Y(p[key])))); g.stroke(); };
    line("t", t.rel.agree); line("f", t.rel.tension);
    const end = hist.at(-1), lab = (txt, v, col) => { g.fillStyle = col; g.textAlign = "left"; g.fillText(txt, X(hist.length - 1) + 8, Y(v)); };
    const yt = end.t, yf = end.f, apart = Math.abs(yt - yf) * (bot - top) < 16;
    lab(`truth ${Math.round(end.t * 100)}%`, apart ? Math.max(yt, yf) + 0.06 : yt, t.rel.agree);
    lab(`interface ${Math.round(end.f * 100)}%`, apart ? Math.min(yt, yf) - 0.06 : yf, t.rel.tension);
    if (hover != null && hist[hover]) {
      g.strokeStyle = t.ink3; g.beginPath(); g.moveTo(X(hover), top); g.lineTo(X(hover), bot); g.stroke();
      for (const [k, c] of [["t", t.rel.agree], ["f", t.rel.tension]]) { g.fillStyle = t.surface; g.strokeStyle = c; g.lineWidth = 2; g.beginPath(); g.arc(X(hover), Y(hist[hover][k]), 4, 0, 7); g.fill(); g.stroke(); }
    }
  }
  $("#cv-pop").addEventListener("mousemove", e => {
    const r = e.target.getBoundingClientRect(), L = 40, R = r.width - 92, i = Math.round(((e.clientX - r.left - L) / (R - L)) * 160);
    if (i < 0 || i >= hist.length) { tip.hidden = true; return drawPop(); }
    drawPop(i);
    const p = hist[i];
    showTip(e, `<span>generation ${i}</span><b>truth ${(p.t * 100).toFixed(0)}% · interface ${(p.f * 100).toFixed(0)}%</b>${i ? `<br>mean payoff: truth ${p.pt.toFixed(2)}, interface ${p.pf.toFixed(2)}` : ""}`);
  });
  $("#cv-pop").addEventListener("mouseleave", () => { tip.hidden = true; drawPop(); });

  function verdict() {
    const m = meanPay(3000), d = m.f - m.t, end = hist.at(-1);
    const who = Math.abs(d) < 0.01 ? "In this world they do about equally well: seeing the amount is as good as seeing the payoff."
      : d > 0 ? `Here the interface finds ${((m.f / Math.max(1e-9, m.t) - 1) * 100).toFixed(0)}% more food than the truth-seer.`
        : `Here the truth-seer finds ${((m.t / Math.max(1e-9, m.f) - 1) * 100).toFixed(0)}% more food than the interface.`;
    const state = hist.length > 1 ? ` After ${hist.length - 1} generations the interface is ${Math.round(end.f * 100)}% of the population.` : "";
    $("#verdict").textContent = who + state;
  }

  // ── the sweep: who wins across worlds ──────────────────────
  let sweep = null;
  function computeSweep() {
    const keep = { ...S }, cols = 11, rows = 7, out = [];
    norm.saved = fmax;
    for (let y = 0; y < rows; y++) for (let x = 0; x < cols; x++) {
      S.shape = x / (cols - 1); S.cats = y + 2; norm();
      const m = meanPay(900);
      out.push({ x, y, shape: S.shape, cats: S.cats, t: m.t, f: m.f, d: m.f - m.t });
    }
    Object.assign(S, keep); norm();
    sweep = { cols, rows, cells: out };
  }
  function drawSweep(hover) {
    if (!sweep) computeSweep();
    const { g, w, h } = canvas("#cv-sweep"), t = T(), L = 84, R = w - 150, top = 8, bot = h - 40;
    const cw = (R - L) / sweep.cols, rh = (bot - top) / sweep.rows, mx = 0.25;
    for (const c of sweep.cells) {
      const v = Math.max(-1, Math.min(1, c.d / mx));
      g.fillStyle = v >= 0 ? mix(t.surface2, t.rel.tension, v) : mix(t.surface2, t.rel.agree, -v);
      g.fillRect(L + c.x * cw + 1, bot - (c.y + 1) * rh + 1, cw - 2, rh - 2);
    }
    const cx = Math.round(S.shape * (sweep.cols - 1)), cy = S.cats - 2;
    g.strokeStyle = t.ink; g.lineWidth = 2; g.strokeRect(L + cx * cw + 1, bot - (cy + 1) * rh + 1, cw - 2, rh - 2);
    if (hover) { g.strokeStyle = t.ink2; g.lineWidth = 1; g.strokeRect(L + hover.x * cw + 0.5, bot - (hover.y + 1) * rh + 0.5, cw - 1, rh - 1); }
    g.fillStyle = t.ink3; g.textAlign = "right";
    for (let y = 0; y < sweep.rows; y++) g.fillText(`${y + 2} colours`, L - 8, bot - (y + 0.5) * rh);
    g.textAlign = "left"; g.fillText("more is better", L, bot + 14); g.textAlign = "right"; g.fillText("sweet spot", R, bot + 14);
    g.textAlign = "center"; g.fillText("shape of what the creature needs →", (L + R) / 2, bot + 30);
    // legend: a small diverging bar with its ends named
    const lx = R + 24, lw = 18, lh = bot - top;
    for (let i = 0; i < 40; i++) { const v = 1 - (i / 39) * 2; g.fillStyle = v >= 0 ? mix(t.surface2, t.rel.tension, v) : mix(t.surface2, t.rel.agree, -v); g.fillRect(lx, top + (i / 40) * lh, lw, lh / 40 + 1); }
    g.fillStyle = t.ink2; g.textAlign = "left";
    g.fillText("interface wins", lx + lw + 8, top + 8); g.fillText("tie", lx + lw + 8, top + lh / 2); g.fillText("truth wins", lx + lw + 8, bot - 8);
  }
  const sweepCell = e => {
    const r = e.target.getBoundingClientRect(), L = 84, R = r.width - 150, top = 8, bot = +e.target.getAttribute("height") - 40;
    const x = Math.floor(((e.clientX - r.left - L) / (R - L)) * sweep.cols), y = Math.floor((bot - (e.clientY - r.top)) / ((bot - top) / sweep.rows));
    return sweep.cells.find(c => c.x === x && c.y === y);
  };
  $("#cv-sweep").addEventListener("mousemove", e => {
    const c = sweep && sweepCell(e); if (!c) { tip.hidden = true; return drawSweep(); }
    drawSweep(c);
    showTip(e, `<span>${c.cats} colours · need shape ${c.shape.toFixed(1)}</span><b>${Math.abs(c.d) < 0.01 ? "about equal" : c.d > 0 ? "interface wins" : "truth wins"}</b><br>mean payoff: truth ${c.t.toFixed(2)}, interface ${c.f.toFixed(2)}<br><small>click to try this world</small>`);
  });
  $("#cv-sweep").addEventListener("mouseleave", () => { tip.hidden = true; drawSweep(); });
  $("#cv-sweep").addEventListener("click", e => {
    const c = sweep && sweepCell(e); if (!c) return;
    $("#shape").value = c.shape; $("#cats").value = c.cats; read(); reset(); encounter(); drawSweep();
  });

  // ── controls ──────────────────────────────────────────────
  const outs = { shape: v => (v < 0.15 ? "more is better" : v > 0.85 ? "sweet spot" : "mixed"), peak: v => `${Math.round(v * 100)} units`, cats: v => v, k: v => v };
  function read() {
    for (const k of Object.keys(S)) { S[k] = +$("#" + k).value; $("#o-" + k).textContent = outs[k](S[k]); }
    norm();
  }
  for (const k of Object.keys(S)) $("#" + k).addEventListener("input", () => {
    read(); if (k === "peak" || k === "k") sweep = null;
    reset(); encounter(); drawSweep();
  });
  $("#run").addEventListener("click", () => {
    if (timer) return stop();
    if (hist.length > 160 || hist.at(-1).f > 0.999 || hist.at(-1).t > 0.999) reset();
    $("#run").textContent = "❚❚ Pause";
    timer = setInterval(generation, matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 60);
  });
  $("#reset").addEventListener("click", () => { reset(); encounter(); });
  $("#step").addEventListener("click", encounter);
  const redraw = () => { drawWorld(); drawPop(); drawSweep(); };
  addEventListener("resize", redraw);
  addEventListener("ce:prefs", redraw);

  read(); reset(); encounter(); drawSweep();
})();
