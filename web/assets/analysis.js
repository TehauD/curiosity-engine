/* Analysis dashboard: composition, atlas, concepts, network, similarity, people, frontier, timing. */
(async () => {
  const D = await (await fetch("/analysis.json")).json();
  const { esc, $, $$ } = CE;
  const C = Charts;
  const STR = D.strength;
  const tcol = g => T => T.topics[g % 12];
  const shortWeek = w => w.replace(/^\d{4}-/, "");
  const cap = s => s ? s[0].toUpperCase() + s.slice(1) : s;
  const visible = () => D.topics.filter(t => !(CE.prefs.hidden || []).includes(t.id));

  // ── composition ──
  C.bars("#c-weekly", {
    cats: D.weeks, catFmt: (w, long) => long ? `Week ${w}` : shortWeek(w),
    series: () => visible().map(t => ({ name: t.name, color: tcol(t.g), values: D.weekly.map(r => r[t.g]) })), height: 240,
  });
  C.stack100("#c-ev", { rows: D.ev_topic.filter(r => r[1].some(Boolean)).map(([label, parts]) => ({ label, parts: [...parts].reverse() })),
    keys: [...STR].reverse().map((s, i) => ({ name: cap(s), color: T => T.ord[3 - i] })) });
  C.hbars("#c-etype", { rows: D.etype.map(([k, v]) => ({ label: cap(k), value: v })), valueLabel: "Discoveries" });
  C.hbars("#c-nov", { rows: [...D.nov].reverse().map(([k, v]) => ({ label: cap(k), value: v })), valueLabel: "Discoveries", color: T => T.ord[2] });
  C.hbars("#c-src", { rows: D.sources.map(([k, v]) => ({ label: k, value: v })), valueLabel: "Discoveries" });

  // ── publication & standing (OpenAlex) — every bar opens the matching slice of the Library ──
  const SD = D.standing || {};
  if (SD.n_found) {
    const L = q => "/library/?" + new URLSearchParams(q);
    const ST = [["Published", T => T.good, "published"], ["Preprint", T => T.seq[3], "preprint"], ["Retracted", T => T.bad, "retracted"], ["Not a paper / not indexed", T => T.line2, "none"]];
    C.stack100("#c-st", { rows: SD.status_topic.filter(r => r[2].some(Boolean)).map(([label, , parts]) => ({ label, parts })), keys: ST.map(([name, color]) => ({ name, color })) });
    const rangeQ = (lo, hi) => `${lo || ""}-${hi ?? ""}`;
    C.hbars("#c-cit", { rows: SD.cit_bins.map(([label, lo, hi, n]) => ({ label: `${label} citations`, value: n, href: L({ cit: rangeQ(lo, hi), sort: "cit" }) })), valueLabel: "Papers", labelW: 120 });
    C.hbars("#c-pc", { rows: [...SD.pc_bins].reverse().map(([label, lo, hi, n]) => ({ label, value: n, href: L({ pc: rangeQ(lo, hi), sort: "pc" }) })), valueLabel: "Papers", labelW: 120, color: T => T.ord[2] });
    const OAD = { gold: "OA journal", diamond: "OA journal, no fees", green: "Repository copy", hybrid: "Open in subscription journal", bronze: "Free on publisher site", closed: "Closed", unknown: "Unknown" };
    C.hbars("#c-oa", { rows: SD.oa.map(([k, n]) => ({ label: cap(k), value: n, sub: OAD[k], href: k === "unknown" ? undefined : L({ oa: k }) })), valueLabel: "Papers", labelW: 120 });
    C.hbars("#c-ven", { rows: SD.venues.map(([k, n]) => ({ label: k, value: n, href: L({ ven: k }) })), valueLabel: "Papers", labelW: 190 });
    C.hbars("#c-ins", { rows: SD.institutions.map(([k, n]) => ({ label: k, value: n, href: L({ ins: k }) })), valueLabel: "Papers", labelW: 190 });
    const chipT = id => { const t = D.topics.find(x => x.id === id); return t ? `<span class="chip" style="--c:var(--t${t.g % 12})">${esc(t.name)}</span>` : ""; };
    $("#topCited").innerHTML = SD.top.map(([t, u, tp, c, fw, pc, ven, st]) => `<tr data-topic="${esc(tp)}"><td><a class="t" href="${u}">${esc(t)}</a>${st === "retracted" ? ' <span class="badge st bad">⚠ Retracted</span>' : ""}</td><td>${chipT(tp)}</td>
      <td class="small">${ven ? `<a href="${L({ ven })}">${esc(ven)}</a>` : '<span class="muted">Preprint</span>'}</td><td class="n">${c}</td><td class="n" data-v="${fw ?? -1}">${fw == null ? "–" : fw.toFixed(2)}</td><td class="n" data-v="${pc ?? -1}">${pc == null ? "–" : pc >= 99 ? "Top 1%" : Math.round(pc)}</td></tr>`).join("")
      || `<tr><td colspan="6" class="muted">No citations yet: new preprints take months to be cited.</td></tr>`;
  }

  // ── atlas ──
  const cv = $("#atlasCv"), ctx = cv.getContext("2d");
  let mode = "topic", hiCluster = -1, find = "", view = { k: 1, x: 0, y: 0 }, hover = null, dpr = 1, W = 0, H = 0;
  const sel = $("#atlasCluster");
  D.clusters.forEach((c, i) => sel.insertAdjacentHTML("beforeend", `<option value="${i}">${esc(c.label)} (${c.size})</option>`));
  const xs = D.atlas.map(p => p[0]), ys = D.atlas.map(p => p[1]);
  // Robust bounds (2nd–98th percentile) so one far outlier can't squash the map; outliers are pinned to the edge.
  const qt = (v, q) => { const s = v.slice().sort((a, b) => a - b); return s.length ? s[Math.min(s.length - 1, Math.max(0, Math.round(q * (s.length - 1))))] : 0; };
  const span = v => { let lo = qt(v, .02), hi = qt(v, .98); if (hi - lo < 1e-9) { lo -= 1; hi += 1; } const m = (hi - lo) * .04; return [lo - m, hi + m]; };
  const bx = span(xs), by = span(ys);
  const clamp = (v, [lo, hi]) => Math.max(lo, Math.min(hi, v));
  function fit() { dpr = devicePixelRatio || 1; W = cv.clientWidth; H = cv.clientHeight; cv.width = W * dpr; cv.height = H * dpr; }
  const pad = 30;
  const base = p => { const s = Math.min((W - 2 * pad) / (bx[1] - bx[0]), (H - 2 * pad) / (by[1] - by[0])); return [W / 2 + (clamp(p[0], bx) - (bx[0] + bx[1]) / 2) * s, H / 2 - (clamp(p[1], by) - (by[0] + by[1]) / 2) * s]; };
  const proj = p => { const [x, y] = base(p); return [(x - W / 2) * view.k + W / 2 + view.x, (y - H / 2) * view.k + H / 2 + view.y]; };
  // Shape per topic: secondary encoding so topic identity never rests on colour alone.
  function shape(g, x, y, r) {
    ctx.beginPath();
    switch (g % 6) {
      case 0: ctx.arc(x, y, r, 0, 7); break;
      case 1: ctx.rect(x - r * .85, y - r * .85, r * 1.7, r * 1.7); break;
      case 2: ctx.moveTo(x, y - r * 1.1); ctx.lineTo(x + r, y + r * .75); ctx.lineTo(x - r, y + r * .75); ctx.closePath(); break;
      case 3: ctx.moveTo(x, y - r * 1.15); ctx.lineTo(x + r * 1.05, y); ctx.lineTo(x, y + r * 1.15); ctx.lineTo(x - r * 1.05, y); ctx.closePath(); break;
      case 4: ctx.moveTo(x, y + r * 1.1); ctx.lineTo(x + r, y - r * .75); ctx.lineTo(x - r, y - r * .75); ctx.closePath(); break;
      default: for (let k = 0; k < 6; k++) { const a = Math.PI / 6 + k * Math.PI / 3; k ? ctx.lineTo(x + Math.cos(a) * r, y + Math.sin(a) * r) : ctx.moveTo(x + Math.cos(a) * r, y + Math.sin(a) * r); } ctx.closePath();
    }
  }
  const shapeSVG = (g, c) => {
    const p = { 0: '<circle cx="6" cy="6" r="5"/>', 1: '<rect x="1.5" y="1.5" width="9" height="9"/>', 2: '<path d="M6 .8 11 10H1z"/>', 3: '<path d="M6 .5 11.5 6 6 11.5.5 6z"/>', 4: '<path d="M6 11.2 11 2H1z"/>', 5: '<path d="M6 .8 10.6 3.4v5.2L6 11.2 1.4 8.6V3.4z"/>' }[g % 6];
    return `<svg viewBox="0 0 12 12" style="fill:${c}">${p}</svg>`;
  };
  function color(p, T) {
    if (mode === "ev") return p[6] < 0 ? T.line2 : T.ord[p[6]];
    if (mode === "links") return T.seq[Math.min(7, 2 + Math.round(Math.sqrt(p[8]) * 1.3))];
    return T.topics[p[2] % 12];
  }
  function legend(T) {
    const L = $("#atlasLegend");
    if (mode === "ev") L.innerHTML = STR.map((s, i) => `<span><i style="--c:${T.ord[i]}"></i>${cap(s)}</span>`).join("") + `<span><i style="--c:${T.line2}"></i>Not graded</span>`;
    else if (mode === "links") L.innerHTML = `<span class="ramp">0 links <b></b> many</span>`;
    else L.innerHTML = D.topics.map(t => `<span>${shapeSVG(t.g, T.topics[t.g % 12])}${esc(t.name)}</span>`).join("");
  }
  function draw() {
    const T = CE.tokens(), hidden = new Set((CE.prefs.hidden || []).map(id => D.topics.find(t => t.id === id)?.g));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = T.surface; ctx.fillRect(0, 0, W, H);
    if (!D.atlas.length) { ctx.fillStyle = T.ink3; ctx.font = "14px system-ui"; ctx.fillText("The atlas appears after the first few discoveries are embedded.", 20, 34); return; }
    const r = Math.max(3, Math.min(7, 3.2 * Math.sqrt(view.k) * (D.atlas.length > 600 ? .8 : 1)));
    const fl = find.toLowerCase();
    const dim = p => !!((hiCluster >= 0 && p[5] !== hiCluster) || (fl && !p[3].toLowerCase().includes(fl)));
    for (const pass of [0, 1]) {
      for (const p of D.atlas) {
        if (hidden.has(p[2])) continue;
        const d = dim(p);
        if ((pass === 0) !== d) continue;
        const [x, y] = proj(p);
        if (x < -10 || y < -10 || x > W + 10 || y > H + 10) continue;
        ctx.globalAlpha = d ? 0.14 : 0.92;
        shape(p[2], x, y, r);
        ctx.fillStyle = color(p, T); ctx.fill();
        ctx.lineWidth = 1.2; ctx.strokeStyle = T.surface; ctx.stroke();
      }
    }
    ctx.globalAlpha = 1;
    // Theme labels at their centroids.
    if (D.clusters.length && view.k < 4) {
      ctx.font = "600 11.5px system-ui, sans-serif"; ctx.textAlign = "center";
      const placed = [];
      D.clusters.forEach((c, i) => {
        const pts = D.atlas.filter(p => p[5] === i); if (pts.length < 3) return;
        if (hiCluster >= 0 && hiCluster !== i) return;
        const cx = pts.reduce((a, p) => a + p[0], 0) / pts.length, cy = pts.reduce((a, p) => a + p[1], 0) / pts.length;
        const [x, y] = proj([cx, cy]);
        const t = c.label.length > 28 ? c.label.slice(0, 27) + "…" : c.label;
        const w = ctx.measureText(t).width / 2 + 4, box = [x - w, y - 12, x + w, y + 4];
        if (placed.some(o => box[0] < o[2] && box[2] > o[0] && box[1] < o[3] && box[3] > o[1])) return;
        placed.push(box);
        ctx.lineWidth = 4; ctx.strokeStyle = T.surface; ctx.strokeText(t, x, y);
        ctx.fillStyle = T.ink2; ctx.fillText(t, x, y);
      });
    }
    if (hover) {
      const [x, y] = proj(hover);
      shape(hover[2], x, y, r + 3); ctx.lineWidth = 2; ctx.strokeStyle = T.ink; ctx.stroke();
    }
    legend(T);
  }
  function nearest(ev) {
    const b = cv.getBoundingClientRect(), mx = ev.clientX - b.left, my = ev.clientY - b.top;
    const hidden = new Set((CE.prefs.hidden || []).map(id => D.topics.find(t => t.id === id)?.g));
    let best = null, bd = 144;
    for (const p of D.atlas) { if (hidden.has(p[2])) continue; const [x, y] = proj(p), d = (x - mx) ** 2 + (y - my) ** 2; if (d < bd) { bd = d; best = p; } }
    return best;
  }
  let drag = null;
  cv.addEventListener("pointerdown", e => { drag = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y, moved: false }; cv.setPointerCapture(e.pointerId); cv.style.cursor = "grabbing"; });
  cv.addEventListener("pointermove", e => {
    if (drag) { const dx = e.clientX - drag.x, dy = e.clientY - drag.y; if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true; view.x = drag.vx + dx; view.y = drag.vy + dy; draw(); return; }
    const n = nearest(e); if (n !== hover) { hover = n; draw(); }
    cv.style.cursor = n ? "pointer" : "grab";
    if (n) { const T = CE.tokens(); C.showTip(`<b>${esc(D.topics[n[2]]?.name || "")}${n[5] >= 0 ? " · " + esc(D.clusters[n[5]]?.label || "") : ""}</b><div>${esc(n[3])}</div><div class="r">Evidence<span>${n[6] >= 0 ? cap(STR[n[6]]) : "–"}</span></div><div class="r">Links<span>${n[8]}</span></div>`, e); }
    else C.hideTip();
  });
  cv.addEventListener("pointerup", e => { const d = drag; drag = null; cv.style.cursor = "grab"; if (d && !d.moved) { const n = nearest(e); if (n) location.href = n[4]; } });
  cv.addEventListener("pointerleave", () => { hover = null; C.hideTip(); draw(); });
  function zoom(f, cx = W / 2, cy = H / 2) {
    const k = Math.max(0.6, Math.min(20, view.k * f)), r = k / view.k;
    view.x = cx - W / 2 - (cx - W / 2 - view.x) * r; view.y = cy - H / 2 - (cy - H / 2 - view.y) * r; view.k = k; draw();
  }
  cv.addEventListener("wheel", e => { e.preventDefault(); const b = cv.getBoundingClientRect(); zoom(e.deltaY < 0 ? 1.18 : 1 / 1.18, e.clientX - b.left, e.clientY - b.top); }, { passive: false });
  $("#azIn").onclick = () => zoom(1.4); $("#azOut").onclick = () => zoom(1 / 1.4); $("#azReset").onclick = () => { view = { k: 1, x: 0, y: 0 }; draw(); };
  $("#atlasMode").addEventListener("click", e => { const b = e.target.closest("button"); if (!b) return; mode = b.dataset.v; $$("#atlasMode button").forEach(x => x.setAttribute("aria-pressed", x === b)); draw(); });
  sel.addEventListener("change", () => { hiCluster = +sel.value; draw(); });
  $("#atlasFind").addEventListener("input", e => { find = e.target.value.trim(); draw(); });
  fit(); draw();
  addEventListener("resize", () => { fit(); draw(); });
  addEventListener("ce:prefs", () => requestAnimationFrame(() => { fit(); draw(); }));

  // ── concepts ──
  C.hbars("#c-concepts", { rows: D.concepts.map(([c, n, span]) => ({ label: c, value: n, href: `/concepts/${c.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "")}/`, sub: `${span} topic${span === 1 ? "" : "s"}` })), valueLabel: "Discoveries" });
  const em = $("#c-emerging");
  const renderEmerging = () => {
    const T = CE.tokens();
    em.innerHTML = D.emerging.length ? `<div class="tw" tabindex="0"><table class="sortable"><thead><tr><th data-sort="text">Concept</th><th class="n" data-sort="num">Last 14 d</th><th class="n" data-sort="num">Prior 14 d</th><th class="n" data-sort="num">Growth</th><th>Trend</th></tr></thead><tbody>${D.emerging.map(([c, a, b, g, w]) =>
      `<tr><td><a class="t" href="/concepts/${c.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "")}/">${esc(c)}</a></td><td class="n">${a}</td><td class="n">${b}</td><td class="n" data-v="${g}">×${g}</td><td>${C.spark(w, T.accent, 80, 20)}</td></tr>`).join("")}</tbody></table></div>`
      : `<p class="empty-msg">Needs a few weeks of history.</p>`;
  };
  renderEmerging(); addEventListener("ce:prefs", renderEmerging);
  const slug = c => c.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  C.heatmap("#c-co", { rows: D.co.labels, cols: D.co.labels, values: D.co.m, diag: false, title: "Discoveries with both", rowHref: i => `/concepts/${slug(D.co.labels[i])}/`, colHref: j => `/concepts/${slug(D.co.labels[j])}/` });

  // ── network ──
  C.hbars("#c-rel", { rows: D.rel.map(([k, n, label, fam]) => ({ label, value: n, color: T => T.rel[fam] })), valueLabel: "Connections" });
  C.bars("#c-deg", { cats: D.dhist.map((_, i) => i), series: [{ name: "Discoveries", color: T => T.seq[4], values: D.dhist }], catFmt: (c, long) => long ? `${c} connections` : String(c), height: 200 });
  const tn = D.topics.map(t => t.name);
  C.heatmap("#c-tl", { rows: tn, cols: tn, values: D.topic_links, title: "Connections", rowHref: i => `/topics/${D.topics[i].id}/`, colHref: j => `/topics/${D.topics[j].id}/` });
  C.heatmap("#c-aff", { rows: tn, cols: tn, values: D.affinity, diag: false, relative: true, title: "Centroid cosine similarity (scale spans the observed range)", fmt: v => v == null ? "–" : v.toFixed(2) });
  const chip = id => { const t = D.topics.find(x => x.id === id); return t ? `<span class="chip" style="--c:var(--t${t.g % 12})">${esc(t.name)}</span>` : ""; };
  $("#centralBody").innerHTML = D.central.map(([t, u, tp, pr, bc, dg]) => `<tr data-topic="${esc(tp)}"><td><a class="t" href="${u}">${esc(t)}</a></td><td>${chip(tp)}</td><td class="n" data-v="${pr}">${(pr * 1000).toFixed(2)}</td><td class="n" data-v="${bc}">${bc.toFixed(4)}</td><td class="n">${dg}</td></tr>`).join("")
    || `<tr><td colspan="5" class="muted">No connections yet.</td></tr>`;

  // ── similarity, people, frontier, timing ──
  if (D.sim_pairs.length) C.hist("#c-sim", { series: [{ name: "Random pairs", color: T => T.ink3, bins: D.sim_pairs }, { name: "Linked pairs", color: T => T.accent, bins: D.sim_links }], normalise: true, yLabel: "pairs", xFmt: v => v.toFixed(2) });
  else $("#c-sim").innerHTML = `<p class="empty-msg">Appears after the next engine run.</p>`;
  C.hbars("#c-auth", { rows: D.authors.map(([k, v]) => ({ label: k, value: v })), valueLabel: "Discoveries", labelW: 140 });
  C.hbars("#c-fields", { rows: D.fields.map(([k, v]) => ({ label: k, value: v })), valueLabel: "Discoveries", labelW: 140 });
  C.hbars("#c-tech", { rows: D.techniques.map(([k, v]) => ({ label: k, value: v })), valueLabel: "Discoveries", labelW: 140 });
  C.hbars("#c-cats", { rows: D.categories.map(([k, v]) => ({ label: k, value: v, href: `https://arxiv.org/list/${k}/recent` })), valueLabel: "Papers", labelW: 140 });
  $("#frontierBody").innerHTML = D.outliers.map(([t, u, tp, s]) => `<tr data-topic="${esc(tp)}"><td><a class="t" href="${u}">${esc(t)}</a></td><td>${chip(tp)}</td><td class="n" data-v="${s}">${s.toFixed(3)}</td></tr>`).join("")
    || `<tr><td colspan="3" class="muted">Appears after the next engine run.</td></tr>`;
  C.bars("#c-lag", { cats: D.lag.map((_, i) => i), series: [{ name: "Discoveries", color: T => T.seq[5], values: D.lag }], height: 190,
    catFmt: (i, long) => i === 11 ? (long ? "11+ weeks" : "11+") : long ? `${i}–${i + 1} weeks` : `${i}w` });
})();
