// Observatory: learning curves, attention, calibration, saturation, integration, growth + time-lapse.
(async () => {
  const D = await (await fetch("/observatory.json")).json();
  const NS = "http://www.w3.org/2000/svg";
  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const short = d => { if (/^\d{4}-W\d+$/.test(d)) return d.slice(5); const t = new Date(d + "T00:00:00Z"); return isNaN(t) ? d : t.toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" }); };
  const pct = v => (v == null ? "—" : Math.round(v * 100) + "%");
  const f2 = v => (v == null ? "—" : v.toFixed(2));
  let S1, S2, INK, MUTED, GRID, SURF, AXIS, T;
  const TC = k => T.topics[k % 11];
  const setTheme = () => { T = CE.tokens(); S1 = T.topics[0]; S2 = T.topics[1]; INK = T.ink; MUTED = T.ink3; GRID = T.grid; SURF = T.surface; AXIS = T.axis; };
  setTheme();

  const svg = (tag, attrs = {}, parent) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); parent && parent.appendChild(e); return e; };
  const tip = Object.assign(document.createElement("div"), { className: "obs-tip" }); document.body.appendChild(tip);
  const showTip = (html, ev) => { tip.innerHTML = html; tip.style.display = "block"; const w = tip.offsetWidth; tip.style.left = Math.min(ev.clientX + 14, innerWidth - w - 8) + "px"; tip.style.top = ev.clientY + 14 + "px"; };
  const hideTip = () => (tip.style.display = "none");
  const empty = (el, text) => (el.innerHTML = `<p class="muted small empty">${text}</p>`);
  const table = (el, head, rows) => {
    const d = document.createElement("details"); d.className = "datatable";
    d.innerHTML = `<summary>Show data as table</summary><div class="tw" tabindex="0"><table><thead><tr>${head.map(h => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map(r => `<tr>${r.map(c => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
    el.appendChild(d);
  };
  const legend = (el, items) => { const l = document.createElement("div"); l.className = "chart-legend mono"; l.innerHTML = items.map(i => `<span><i style="--c:${i.color}" class="${i.dash ? "dash" : ""}"></i>${esc(i.name)}</span>`).join(""); el.appendChild(l); };

  // ── line chart: one y-scale, crosshair + tooltip, legend + direct labels ──
  function lineChart(el, { x, series, yMin = 0, yMax, yFmt = v => v, ref, height = 240, labels = true }) {
    const W = Math.max(320, el.clientWidth || 640), H = height, m = { l: 44, r: labels ? 96 : 16, t: 12, b: 26 };
    const vals = series.flatMap(s => s.values).filter(v => v != null);
    if (!vals.length) return false;
    yMax = yMax ?? (Math.max(...vals) * 1.08 || 1);
    if (!(yMax > yMin)) yMax = yMin + 1;
    const X = i => m.l + (x.length < 2 ? (W - m.l - m.r) / 2 : (i / (x.length - 1)) * (W - m.l - m.r)), Y = v => m.t + (1 - (v - yMin) / (yMax - yMin)) * (H - m.t - m.b);
    const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart-svg", role: "img",
      "aria-label": (el.closest("section, .small-panel, .panel")?.querySelector("h2, h3, h4")?.textContent || "Chart").trim() + ": " + series.map(s => s.name).join(", ") });
    for (let k = 0; k <= 4; k++) { const v = yMin + (k / 4) * (yMax - yMin), y = Y(v);
      svg("line", { x1: m.l, x2: W - m.r, y1: y, y2: y, stroke: GRID }, root);
      svg("text", { x: m.l - 8, y: y + 4, "text-anchor": "end", class: "ax" }, root).textContent = yFmt(v); }
    const ticks = Math.min(6, x.length);
    for (let k = 0; k < ticks; k++) { const i = Math.round((k / Math.max(1, ticks - 1)) * (x.length - 1));
      svg("text", { x: X(i), y: H - 6, "text-anchor": "middle", class: "ax" }, root).textContent = short(x[i]); }
    if (ref) { svg("line", { x1: m.l, x2: W - m.r, y1: Y(ref.y), y2: Y(ref.y), stroke: MUTED, "stroke-dasharray": "4 4", "stroke-width": 1 }, root);
      svg("text", { x: m.l + 6, y: Y(ref.y) - 6, class: "ax" }, root).textContent = ref.label; }
    for (const s of series) {
      let d = "", pen = false;
      s.values.forEach((v, i) => { if (v == null) { pen = false; return; } d += (pen ? "L" : "M") + X(i).toFixed(1) + "," + Y(v).toFixed(1); pen = true; });
      svg("path", { d, fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round", "stroke-dasharray": s.dash ? "5 4" : "" }, root);
      const li = s.values.map((v, i) => [v, i]).filter(p => p[0] != null).at(-1);
      if (li) {
        svg("circle", { cx: X(li[1]), cy: Y(li[0]), r: 4, fill: s.color, stroke: SURF, "stroke-width": 2 }, root);
        if (labels) svg("text", { x: X(li[1]) + 8, y: Y(li[0]) + 4, class: "dl" }, root).textContent = s.name;
      }
    }
    const cross = svg("line", { y1: m.t, y2: H - m.b, stroke: AXIS, visibility: "hidden" }, root);
    const dots = series.map(s => svg("circle", { r: 4, fill: s.color, stroke: SURF, "stroke-width": 2, visibility: "hidden" }, root));
    const hit = svg("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b, fill: "transparent" }, root);
    hit.addEventListener("mousemove", ev => {
      const r = root.getBoundingClientRect(), px = ((ev.clientX - r.left) / r.width) * W;
      const i = Math.max(0, Math.min(x.length - 1, Math.round(((px - m.l) / (W - m.l - m.r)) * (x.length - 1))));
      cross.setAttribute("x1", X(i)); cross.setAttribute("x2", X(i)); cross.setAttribute("visibility", "visible");
      series.forEach((s, k) => { const v = s.values[i]; dots[k].setAttribute("visibility", v == null ? "hidden" : "visible"); if (v != null) { dots[k].setAttribute("cx", X(i)); dots[k].setAttribute("cy", Y(v)); } });
      showTip(`<b>${short(x[i])}</b>${series.map(s => `<div><i style="--c:${s.color}"></i>${esc(s.name)} <span>${yFmt(s.values[i] ?? null)}</span></div>`).join("")}`, ev);
    });
    hit.addEventListener("mouseleave", () => { hideTip(); cross.setAttribute("visibility", "hidden"); dots.forEach(d => d.setAttribute("visibility", "hidden")); });
    el.appendChild(root);
    if (series.length > 1) legend(el, series);
    return true;
  }

  // ── small multiples: shared y-scale so panels compare honestly ──
  function smalls(el, x, panels, { yMin = 0, yMax, yFmt }) {
    const all = panels.flatMap(p => p.values).filter(v => v != null);
    if (!all.length) return false;
    yMax = yMax ?? Math.max(...all) * 1.08;
    if (!(yMax > yMin)) yMax = yMin + 1;
    for (const p of panels) {
      const box = document.createElement("div"); box.className = "small-panel";
      box.innerHTML = `<div class="sp-title"><i style="--c:${p.color}"></i>${esc(p.name)} <b class="mono">${yFmt(p.values.filter(v => v != null).at(-1) ?? null)}</b></div>`;
      el.appendChild(box);
      const inner = document.createElement("div"); box.appendChild(inner);
      lineChart(inner, { x, series: [{ name: p.name, color: p.color, values: p.values }], yMin, yMax, yFmt, height: 140, labels: false });
    }
    return true;
  }

  const S = D.series, days = D.days;
  // Funnel per run (shared chart kit; redraws itself on theme change).
  if (D.runs?.length > 1) Charts.lines("#c-funnel", { x: D.runs.map(r => r.at), xFmt: (v, long) => CE.fmtDate(v, long ? "datetime" : "date"),
    series: [{ name: "Candidates", color: T => T.topics[0], values: D.runs.map(r => r.cand ?? null) }, { name: "Passed triage", color: T => T.topics[1], values: D.runs.map(r => r.pass ?? null), dash: "dash" },
             { name: "Added", color: T => T.topics[2], values: D.runs.map(r => r.add ?? null), dash: "dot" }], height: 220 });
  else empty($("#c-funnel"), "Appears after a few runs.");
  function renderCharts() {
  setTheme();
  ["#c-taste", "#c-attention", "#c-integ", "#c-growth", "#arms", "#c-calib", "#preds", "#c-sat"].forEach(sel => { const el = $(sel); if (el) el.innerHTML = ""; });
  if (!days.length) {
    document.querySelectorAll(".chart").forEach(c => empty(c, "Fills in once the engine has run for a day or two."));
  } else {
    // Taste vs triage
    const ct = $("#c-taste");
    if (!lineChart(ct, { x: days, series: [{ name: "Learned taste", color: S1, values: S.taste_auc }, { name: "LLM triage", color: S2, values: S.triage_auc, dash: true }], yMin: 0.2, yMax: 1, yFmt: f2, ref: { y: 0.5, label: "chance (coin flip)" } }))
      empty(ct, "The learned filter needs about 30 discoveries old enough to judge (5 days) before it can be scored.");
    else table(ct, ["Day", "Learned taste AUC", "LLM triage AUC"], days.map((d, i) => [d, f2(S.taste_auc[i]), f2(S.triage_auc[i])]));

    // Attention: 100% stacked bars of search slots by topic
    const ca = $("#c-attention"), W = Math.max(320, ca.clientWidth || 640), H = 220, m = { l: 44, r: 12, t: 10, b: 26 };
    const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart-svg" });
    const bw = (W - m.l - m.r) / days.length, Y = v => m.t + (1 - v) * (H - m.t - m.b);
    for (const v of [0, 0.5, 1]) { svg("line", { x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v), stroke: GRID }, root); svg("text", { x: m.l - 8, y: Y(v) + 4, "text-anchor": "end", class: "ax" }, root).textContent = pct(v); }
    D.slots.forEach((row, i) => {
      const tot = row.reduce((a, b) => a + b, 0) || 1; let acc = 0;
      const g = svg("g", {}, root);
      row.forEach((n, k) => { if (!n) return; const h = (n / tot) * (H - m.t - m.b);
        svg("rect", { x: m.l + i * bw + 1, y: Y(acc + n / tot), width: Math.max(1, bw - 2), height: Math.max(0, h - 2), fill: TC(k), rx: Math.min(2, bw / 4) }, g); acc += n / tot; });
      const hit = svg("rect", { x: m.l + i * bw, y: m.t, width: bw, height: H - m.t - m.b, fill: "transparent" }, root);
      hit.addEventListener("mousemove", ev => showTip(`<b>${short(days[i])}</b>${row.map((n, k) => n ? `<div><i style="--c:${TC(k)}"></i>${esc(D.topics[k].name)} <span>${n} search${n === 1 ? "" : "es"}</span></div>` : "").join("")}`, ev));
      hit.addEventListener("mouseleave", hideTip);
    });
    const ticks = Math.min(6, days.length);
    for (let k = 0; k < ticks; k++) { const i = Math.round((k / Math.max(1, ticks - 1)) * (days.length - 1)); svg("text", { x: m.l + (i + 0.5) * bw, y: H - 6, "text-anchor": "middle", class: "ax" }, root).textContent = short(days[i]); }
    ca.appendChild(root); legend(ca, D.topics.map((t, k) => ({ name: t.name, color: TC(k) })));
    table(ca, ["Day", ...D.topics.map(t => t.name)], days.map((d, i) => [d, ...D.slots[i]]));

    // Integration
    const ci = $("#c-integ");
    lineChart(ci, { x: days, series: [{ name: "Cross-topic links", color: S1, values: S.cross_share }, { name: "Largest web", color: S2, values: S.giant_share }], yMin: 0, yMax: 1, yFmt: pct });
    table(ci, ["Day", "Cross-topic share", "Largest connected share"], days.map((d, i) => [d, pct(S.cross_share[i]), pct(S.giant_share[i])]));

    // Growth (small multiples, each its own magnitude → separate scales, labelled per panel)
    const cg = $("#c-growth");
    for (const [name, key] of [["Discoveries", "items"], ["Connections", "links"], ["Questions explored", "answered"]]) {
      const wrap = document.createElement("div"); cg.appendChild(wrap);
      smalls(wrap, days, [{ name, color: S1, values: S[key] }], { yFmt: v => (v == null ? "—" : Math.round(v).toLocaleString()) });
    }
  }

  // Arms table
  const arms = D.arms, ab = $("#arms");
  if (arms.length) {
    const maxV = Math.max(...arms.map(a => a.value || 0), 0.01);
    const row = a => `<tr><td><i class="dot" style="--c:${TC(a.g)}"></i>${esc(a.topic)}</td><td>${esc(a.q)} ${a.origin === "learned" ? '<span class="badge">invented</span>' : ""}</td>
      <td class="mono">${a.pulls}</td><td><span class="vbar"><i style="width:${((a.value || 0) / maxV) * 100}%"></i></span><span class="mono">${f2(a.value)}</span></td><td class="mono ${a.status}">${a.status === "resting" ? "◌ resting" : "● active"}</td></tr>`;
    ab.innerHTML = `<div class="tw" tabindex="0"><table class="arms"><thead><tr><th>Topic</th><th>Query</th><th>Searches</th><th>Value per search</th><th>Status</th></tr></thead>
      <tbody>${arms.slice(0, 12).map(row).join("")}</tbody></table></div>${arms.length > 12 ? `<details class="datatable"><summary>All ${arms.length} queries</summary><div class="tw" tabindex="0"><table class="arms"><tbody>${arms.slice(12).map(row).join("")}</tbody></table></div></details>` : ""}`;
  }

  // Calibration: reliability diagram
  const cc = $("#c-calib");
  if (D.calibration.length) {
    const W = Math.min(420, Math.max(300, cc.clientWidth || 420)), H = W, m = 40;
    const P = v => m + v * (W - 2 * m), Q = v => H - m - v * (H - 2 * m);
    const root = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart-svg square" });
    for (const v of [0, 0.5, 1]) { svg("line", { x1: P(0), x2: P(1), y1: Q(v), y2: Q(v), stroke: GRID }, root); svg("text", { x: m - 8, y: Q(v) + 4, "text-anchor": "end", class: "ax" }, root).textContent = pct(v); svg("text", { x: P(v), y: H - m + 18, "text-anchor": "middle", class: "ax" }, root).textContent = pct(v); }
    svg("line", { x1: P(0), y1: Q(0), x2: P(1), y2: Q(1), stroke: MUTED, "stroke-dasharray": "4 4" }, root);
    svg("text", { x: P(0.62), y: Q(0.7), class: "ax", transform: `rotate(-45 ${P(0.62)} ${Q(0.7)})` }, root).textContent = "perfectly calibrated";
    svg("text", { x: W / 2, y: H - 4, "text-anchor": "middle", class: "ax" }, root).textContent = "stated confidence";
    svg("text", { x: 12, y: H / 2, "text-anchor": "middle", class: "ax", transform: `rotate(-90 12 ${H / 2})` }, root).textContent = "came true";
    for (const b of D.calibration) {
      const c = svg("circle", { cx: P(b.conf), cy: Q(b.hit), r: 5 + Math.sqrt(b.n) * 2, fill: S1, "fill-opacity": 0.85, stroke: SURF, "stroke-width": 2 }, root);
      c.addEventListener("mousemove", ev => showTip(`<b>${pct(b.lo)}–${pct(b.lo + 0.2)} confidence</b><div>${b.n} prediction${b.n === 1 ? "" : "s"}</div><div>said ${pct(b.conf)} · came true ${pct(b.hit)}</div>`, ev));
      c.addEventListener("mouseleave", hideTip);
    }
    cc.appendChild(root);
    table(cc, ["Confidence band", "Mean confidence", "Came true", "Predictions"], D.calibration.map(b => [`${pct(b.lo)}–${pct(b.lo + 0.2)}`, pct(b.conf), pct(b.hit), b.n]));
  } else empty(cc, "Predictions are made at each reflection and graded once they come due (1–6 weeks).");
  const icon = { hit: "✓ came true", miss: "✗ didn't", unclear: "? unclear", pending: "◌ pending" };
  $("#preds").innerHTML = D.predictions.length ? `<ul class="preds">${D.predictions.slice(0, 12).map(p => `<li class="${p.status}"><span class="mono st">${icon[p.status] || p.status}</span><span class="mono cf">${pct(p.confidence)}</span><span>${esc(p.claim)}${p.status === "pending" ? `<span class="muted small"> · due ${short(p.due.slice(0, 10))}</span>` : ""}${p.reason ? `<span class="muted small"> · ${esc(p.reason)}</span>` : ""}</span></li>`).join("")}</ul>` : "";

  // Saturation small multiples (shared scale)
  const cs = $("#c-sat");
  if (!D.weeks.length || !smalls(cs, D.weeks.map(w => w), D.saturation.map(t => ({ name: t.topic, color: TC(t.g), values: t.values })), { yMin: 0, yFmt: f2 }))
    empty(cs, "Needs a week of discoveries.");
  }
  renderCharts();
  let rT;
  addEventListener("ce:prefs", e => { if (["theme", "contrast", "*"].includes(e.detail.key)) { renderCharts(); buildSprites?.(); drawTL?.(); } });
  addEventListener("resize", () => { clearTimeout(rT); rT = setTimeout(renderCharts, 150); });
  var buildSprites, drawTL;

  // ── time-lapse on the semantic atlas ─────────────────────────
  const TL = D.timelapse, cv = $("#tl");
  if (!TL.nodes.length) { cv.parentElement.innerHTML = `<p class="muted small empty">The time-lapse appears after the first few runs.</p>`; return; }
  const ctx = cv.getContext("2d"), tlTip = $("#tltip");
  let sprites = [];
  buildSprites = () => {
    $("#tlLegend").innerHTML = D.topics.map((t, k) => `<span><i class="dot" style="--c:${TC(k)}"></i>${esc(t.name)}</span>`).join("");
    const dark = T.theme === "dark";
    sprites = D.topics.map((t, k) => { const col = TC(k), c = document.createElement("canvas"); c.width = c.height = 64; const g = c.getContext("2d");
      if (dark) { const r = g.createRadialGradient(32, 32, 0, 32, 32, 32); r.addColorStop(0, col); r.addColorStop(0.18, col + "cc"); r.addColorStop(0.45, col + "33"); r.addColorStop(1, col + "00"); g.fillStyle = r; g.fillRect(0, 0, 64, 64); }
      else { g.beginPath(); g.arc(32, 32, 22, 0, 7); g.fillStyle = col; g.fill(); g.lineWidth = 7; g.strokeStyle = T.surface; g.stroke(); }
      return c; });
  };
  buildSprites();
  const xs = TL.nodes.map(n => n[0]), ys = TL.nodes.map(n => n[1]);
  // Robust bounds (2nd–98th percentile); far outliers are pinned to the edge instead of squashing the map.
  const qt = (v, q) => { const s = v.slice().sort((a, b) => a - b); return s.length ? s[Math.round(q * (s.length - 1))] : 0; };
  const span = v => { const lo = qt(v, .02), hi = qt(v, .98), m = (hi - lo) * .04 || 1; return [lo - m, hi + m]; };
  const bx = span(xs), by = span(ys);
  for (const n of TL.nodes) { n[0] = Math.max(bx[0], Math.min(bx[1], n[0])); n[1] = Math.max(by[0], Math.min(by[1], n[1])); }
  let Wc, Hc, dpr, sx, sy;
  const fit = () => { dpr = devicePixelRatio || 1; Wc = cv.clientWidth; Hc = cv.clientHeight; cv.width = Wc * dpr; cv.height = Hc * dpr;
    const pad = 28, k = Math.min((Wc - 2 * pad) / (bx[1] - bx[0] || 1), (Hc - 2 * pad) / (by[1] - by[0] || 1));
    sx = x => Wc / 2 + (x - (bx[0] + bx[1]) / 2) * k; sy = y => Hc / 2 + (y - (by[0] + by[1]) / 2) * k; };
  const lastDay = TL.days.length - 1;
  let t = lastDay + 1;
  const time = $("#tlTime"); time.max = lastDay; time.value = lastDay;
  function draw() {
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, Wc, Hc);
    let nl = 0, nn = 0;
    ctx.lineWidth = 0.6;
    for (const [a, b, r] of TL.links) {
      const A = TL.nodes[a], B = TL.nodes[b], born = Math.max(A[3], B[3]);
      if (born > t) continue; nl++;
      const fresh = t - born < 1.5;
      ctx.strokeStyle = T.rel[D.relations[r].fam]; ctx.globalAlpha = fresh ? 0.6 : (T.theme === "dark" ? 0.12 : 0.22);
      ctx.beginPath(); ctx.moveTo(sx(A[0]), sy(A[1])); ctx.lineTo(sx(B[0]), sy(B[1])); ctx.stroke();
    }
    for (const n of TL.nodes) {
      if (n[3] > t) continue; nn++;
      const age = t - n[3], s = age < 1.5 ? 26 - age * 8 : 11;
      ctx.globalAlpha = age < 1.5 ? 1 : 0.8;
      ctx.drawImage(sprites[n[2]] || sprites[0], sx(n[0]) - s / 2, sy(n[1]) - s / 2, s, s);
    }
    ctx.globalAlpha = 1;
    const di = Math.min(lastDay, Math.max(0, Math.floor(t)));
    $("#tlDate").textContent = short(TL.days[di]) + (TL.days.length > 1 ? `  ·  day ${di + 1} of ${TL.days.length}` : "");
    $("#tlCount").textContent = `${nn.toLocaleString()} discoveries  ·  ${nl.toLocaleString()} connections`;
  }
  fit(); draw(); drawTL = draw;
  addEventListener("resize", () => { fit(); draw(); });
  time.addEventListener("input", () => { stop(); t = +time.value + 1; draw(); });
  let raf = null, startAt = 0;
  const dur = Math.min(30000, Math.max(6000, TL.days.length * 600));
  const stop = () => { if (raf) cancelAnimationFrame(raf); raf = null; $("#tlPlay").textContent = "▶ Play"; };
  $("#tlPlay").addEventListener("click", () => {
    if (raf) return stop();
    $("#tlPlay").textContent = "❚❚ Pause"; startAt = performance.now() - (t >= lastDay + 1 ? 0 : (t / (lastDay + 1)) * dur);
    const step = now => { t = ((now - startAt) / dur) * (lastDay + 1); time.value = Math.min(lastDay, Math.floor(t)); draw();
      if (t < lastDay + 1) raf = requestAnimationFrame(step); else { t = lastDay + 1; draw(); stop(); } };
    raf = requestAnimationFrame(step);
  });
  const near = ev => { const r = cv.getBoundingClientRect(), mx = ev.clientX - r.left, my = ev.clientY - r.top; let best = null, bd = 64;
    for (const n of TL.nodes) { if (n[3] > t) continue; const d = (sx(n[0]) - mx) ** 2 + (sy(n[1]) - my) ** 2; if (d < bd) { bd = d; best = n; } } return [best, mx, my]; };
  cv.addEventListener("mousemove", ev => { const [n, mx, my] = near(ev); cv.style.cursor = n ? "pointer" : "default";
    if (n) { tlTip.style.display = "block"; tlTip.textContent = n[4]; tlTip.style.left = Math.min(mx + 12, Wc - 240) + "px"; tlTip.style.top = my + 12 + "px"; } else tlTip.style.display = "none"; });
  cv.addEventListener("mouseleave", () => (tlTip.style.display = "none"));
  cv.addEventListener("click", ev => { const [n] = near(ev); if (n) location.href = n[5]; });
})();
