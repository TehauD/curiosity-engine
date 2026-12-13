/* Observatory → the learned search policy: off-policy evaluation, rewards, exploration, beliefs about queries. */
(async () => {
  if (!document.getElementById("pol-tiles")) return;
  const V = await (await fetch("/policy.json")).json();
  const { esc, $ } = CE;
  const C = Charts;
  const topics = [...new Set(V.arms.map(a => a.topic))];
  const tIdx = Object.fromEntries((await (await fetch("/observatory.json")).json()).topics?.map((t, i) => [t.id, i]) || topics.map((t, i) => [t, i]));
  const f = (v, d = 2) => v == null ? "–" : (+v).toFixed(d);
  const S = V.series || [], ope = V.ope?.policies || {};

  // ── tiles ──
  const last = S.slice(-5), avg = k => last.length ? last.reduce((a, s) => a + (s[k] || 0), 0) / last.length : null;
  const ranked = Object.entries(ope).filter(([k]) => !k.startsWith("Logged")).sort((a, b) => (b[1].value ?? -1) - (a[1].value ?? -1));
  const cal = V.proxy_cal || {};
  $("#pol-tiles").innerHTML = [
    ["Decisions logged", (V.n_events || 0).toLocaleString(), `${V.arms.filter(a => a.status !== "retired").length} live queries`],
    ["Exploring", avg("explore") == null ? "–" : `${Math.round(avg("explore") * 100)}%`, "of recent choices weren't the favourite"],
    ["Model error", f(avg("err")), "mean |expected − reward|, last 5 runs"],
    ["Best strategy so far", ranked.length ? ranked[0][0].replace(/ \(.*\)/, "") : "–", ranked.length ? `est. ${f(ranked[0][1].value, 3)} per decision` : `needs 10 decisions (${V.ope?.n ?? 0})`],
    ["Early-estimate quality", cal.r == null ? "–" : `r = ${f(cal.r)}`, cal.n ? `proxy vs settled value, ${cal.n} mature` : "needs mature discoveries"],
  ].map(([k, b, s]) => `<div class="tile"><div class="k">${k}</div><b style="font-size:${String(b).length > 10 ? "1.05rem" : "1.7rem"}">${esc(b)}</b><span>${esc(s)}</span></div>`).join("");

  // ── interval chart (point estimate with a range per row) ──
  function intervals(target, { rows: rowsIn, fmt = v => f(v, 3), label = "Value", markers = false }) {
    return C.mount(target, (host, T) => {
      const rows = typeof rowsIn === "function" ? rowsIn() : rowsIn;
      if (!rows.length) { host.innerHTML = `<p class="empty-msg">Not enough decisions yet.</p>`; return; }
      const W = Math.max(320, host.clientWidth || 600), rh = 24, lw = Math.min(230, W * 0.42), H = rows.length * rh + 26;
      const lo = Math.min(...rows.map(r => r.lo ?? r.v)), hi = Math.max(...rows.map(r => r.hi ?? r.v));
      const pad = (hi - lo) * 0.08 || 0.05, x0 = lo - pad, x1 = hi + pad, iw = W - lw - 16;
      const X = v => lw + ((v - x0) / (x1 - x0)) * iw;
      const svg = C.el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": label }, host);
      [0, .25, .5, .75, 1].forEach(t => { const v = x0 + t * (x1 - x0), x = X(v); C.el("line", { x1: x, x2: x, y1: 0, y2: H - 20, stroke: T.grid }, svg); C.el("text", { x, y: H - 6, "text-anchor": "middle", class: "ax" }, svg).textContent = fmt(v); });
      rows.forEach((r, i) => {
        const y = i * rh + 12, c = r.color ? r.color(T) : T.accent;
        C.el("text", { x: lw - 8, y: y + 4, "text-anchor": "end", class: "lab", opacity: r.dim ? .5 : 1 }, svg).textContent = (markers ? (r.origin === "proposed" ? "◆ " : r.origin === "learned" ? "● " : "○ ") : "") + (r.label.length > 34 ? r.label.slice(0, 33) + "…" : r.label);
        if (r.lo != null) C.el("line", { x1: X(r.lo), x2: X(r.hi), y1: y, y2: y, stroke: c, "stroke-width": 3, "stroke-linecap": "round", opacity: r.dim ? .3 : .45 }, svg);
        C.el("circle", { cx: X(r.v), cy: y, r: 5, fill: c, stroke: T.surface, "stroke-width": 2, opacity: r.dim ? .45 : 1 }, svg);
        const hit = C.el("rect", { x: 0, y: y - rh / 2, width: W, height: rh, fill: "transparent" }, svg);
        hit.addEventListener("mousemove", ev => C.showTip(`<b>${esc(r.label)}</b><div class="r">${esc(label)}<span>${fmt(r.v)}</span></div>${r.lo != null ? `<div class="r">Range<span>${fmt(r.lo)} – ${fmt(r.hi)}</span></div>` : ""}${r.sub ? `<div class="small">${esc(r.sub)}</div>` : ""}`, ev));
        hit.addEventListener("mouseleave", C.hideTip);
      });
      C.tableView(host, ["", label, "Low", "High"], rows.map(r => [r.label, fmt(r.v), r.lo == null ? "" : fmt(r.lo), r.hi == null ? "" : fmt(r.hi)]));
    });
  }

  intervals("#p-ope", { label: "Estimated reward", rows: Object.entries(ope).map(([k, p], i) => ({ label: k, v: p.value, lo: p.lo, hi: p.hi,
    color: T => k.startsWith("Logged") ? T.ink3 : T.topics[i % 11], sub: `effective sample size ${p.ess}` })).filter(r => r.v != null) });

  if (S.length >= 2) {
    const x = S.map(s => s.at), xf = (d, long) => long ? CE.fmtDate(d, "datetime") : CE.fmtDate(d, "datetime").replace(/ \d{4} ·/, "");
    C.lines("#p-reward", { x, xFmt: xf, endLabels: false, yFmt: v => v.toFixed(2), series: [
      { name: "Extrinsic", color: T => T.accent, values: S.map(s => s.R_ext) },
      { name: "Intrinsic", color: T => T.topics[1], values: S.map(s => s.R_int * V.beta_int), dash: "dash" },
      { name: "Error", color: T => T.ink3, values: S.map(s => s.err), dash: "dot" }] });
    C.lines("#p-explore", { x, xFmt: xf, endLabels: false, yMax: 1, yFmt: v => `${Math.round(v * 100)}%`, series: [
      { name: "Not the favourite", color: T => T.accent, values: S.map(s => s.explore) },
      { name: "Spread (entropy)", color: T => T.topics[2], values: S.map(s => s.entropy), dash: "dash" }] });
  } else ["#p-reward", "#p-explore"].forEach(id => ($(id).innerHTML = `<p class="empty-msg">Needs two runs with decisions.</p>`));
  const lp = Object.entries(V.lp || {});
  if (lp.some(([, v]) => v > 0)) C.hbars("#p-lp", { rows: lp.sort((a, b) => b[1] - a[1]).map(([t, v]) => ({ label: t, value: v, color: T => T.topics[(tIdx[t] ?? 0) % 11] })), fmt: v => v.toFixed(3), valueLabel: "Error reduction", labelW: 110 });
  else $("#p-lp").innerHTML = `<p class="empty-msg">Needs about 8 rewarded decisions per topic.</p>`;

  // ── beliefs about queries, per topic ──
  const sel = $("#p-topic");
  sel.innerHTML = topics.map(t => `<option value="${esc(t)}">${esc(t)}</option>`).join("");
  const armRows = () => {
    const t = sel.value, showR = $("#p-retired").checked;
    return V.arms.filter(a => a.topic === t && (showR || a.status !== "retired")).sort((a, b) => b.mean - a.mean)
      .map(a => ({ label: a.query, v: a.mean, lo: a.mean - 2 * a.sd, hi: a.mean + 2 * a.sd, origin: a.origin, dim: a.status === "retired",
        color: T => T.topics[(tIdx[a.topic] ?? 0) % 11], sub: `${a.pulls} searches · region density ${a.density} · ${a.status}` }));
  };
  const drawArms = intervals("#p-arms", { rows: armRows, label: "Expected reward", markers: true });
  sel.addEventListener("change", drawArms); $("#p-retired").addEventListener("change", drawArms);

  // ── coefficients and recent decisions ──
  const co = V.coef || {};
  const coefRows = [["Region already explored (density)", co.density, "negative = prefers fresh territory"], ["Times tried", co.tried, "negative = diminishing returns from repetition"],
    ...Object.entries(co.origins || {}).map(([k, v]) => [`Origin: ${k}`, v, ""]), ...Object.entries(co.topics || {}).map(([k, v]) => [`Topic: ${k}`, v, ""])];
  $("#p-coef").innerHTML = `<div class="tw" tabindex="0"><table><thead><tr><th>Feature</th><th class="n">Weight</th><th></th></tr></thead><tbody>${coefRows.map(([k, v, n]) =>
    `<tr><td>${esc(k)}</td><td class="n" style="color:${v > 0 ? "var(--good)" : v < 0 ? "var(--bad)" : "inherit"}">${v > 0 ? "+" : ""}${f(v, 3)}</td><td class="small muted">${esc(n)}</td></tr>`).join("")}</tbody></table></div>`;
  const q = Object.fromEntries(V.arms.map(a => [a.key, a.query]));
  $("#p-recent").innerHTML = (V.recent || []).slice().reverse().map(e => `<tr><td class="nowrap small"><time datetime="${esc(e.at)}" data-f="datetime"></time></td><td>${esc(e.topic)}</td><td>${esc(q[e.arm] || e.arm.split("|")[1])}</td>
    <td class="n" data-v="${e.p}">${Math.round(e.p * 100)}%</td><td class="n" data-v="${e.mu}">${f(e.mu)}</td><td class="n" data-v="${e.R ?? -1}">${e.R == null ? "pending" : f(e.R)}${e.settled != null && e.settled < 1 && e.n_items ? ` <span class="xs muted" title="Discoveries mature over days; until then the reward is partly an early estimate">${Math.round(e.settled * 100)}% settled</span>` : ""}</td>
    <td class="small">${e.kind === "exploit" ? "exploit slot" : e.explored ? "exploring" : "favourite"}</td></tr>`).join("") || `<tr><td colspan="7" class="muted">No decisions yet.</td></tr>`;
  CE.formatDates($("#p-recent"));
})();
