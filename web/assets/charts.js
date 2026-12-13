/* Discover · small SVG chart kit. Colours come from theme tokens (CE.tokens()),
   so every chart redraws when the theme changes. Each chart has hover tooltips
   and an optional table view. */
(() => {
  const NS = "http://www.w3.org/2000/svg";
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const registry = [];
  let tip;
  function el(tag, attrs = {}, parent) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) if (attrs[k] != null) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  function showTip(html, ev) {
    if (!tip) { tip = document.createElement("div"); tip.className = "tip"; document.body.appendChild(tip); }
    tip.innerHTML = html; tip.style.display = "block";
    const w = tip.offsetWidth, h = tip.offsetHeight;
    let x = ev.clientX + 14, y = ev.clientY + 14;
    if (x + w > innerWidth - 8) x = ev.clientX - w - 14;
    if (y + h > innerHeight - 8) y = ev.clientY - h - 14;
    tip.style.left = x + "px"; tip.style.top = y + "px";
  }
  // Every chart is named for screen readers by its section heading; a chart whose marks are links is a group of
  // links, not a picture (a picture cannot hold controls).
  const chartName = host => (host.getAttribute?.("aria-label") || host.closest("section, figure, .panel, .card, .small-panel")?.querySelector("h2, h3, h4, figcaption")?.textContent || "Chart").trim();
  const hideTip = () => tip && (tip.style.display = "none");
  const fmtN = v => v == null || isNaN(v) ? "–" : Math.abs(v) >= 1000 ? v.toLocaleString() : Number.isInteger(v) ? String(v) : v.toFixed(Math.abs(v) < 1 ? 2 : 1);
  const niceMax = v => { if (!v || v <= 0) return 1; const p = Math.pow(10, Math.floor(Math.log10(v))), f = v / p; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p; };
  const ticks = (max, n = 4) => Array.from({ length: n + 1 }, (_, i) => (max * i) / n);
  // Bar with 4px rounded data end; baseline end square.
  function barPath(x, y, w, h, horizontal, r = 4) {
    if (w <= 0 || h <= 0) return "";
    if (horizontal) { r = Math.min(r, w, h / 2); return `M${x},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h - r}Q${x + w},${y + h} ${x + w - r},${y + h}H${x}Z`; }
    r = Math.min(r, h, w / 2);
    return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
  }
  function tableView(host, head, rows, id) {
    const d = document.createElement("details"); d.className = "data";
    d.innerHTML = `<summary>Table view</summary><div class="tw" tabindex="0"><table class="sortable" ${id ? `id="${id}"` : ""}><thead><tr>${head.map((h, i) => `<th ${i ? 'class="n" data-sort="num"' : 'data-sort="text"'}>${esc(h)}</th>`).join("")}</tr></thead>
      <tbody>${rows.map(r => `<tr>${r.map((c, i) => `<td ${i ? 'class="n"' : ""}>${typeof c === "number" ? fmtN(c) : esc(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
    host.appendChild(d);
  }
  function legend(host, items) {
    const L = document.createElement("div"); L.className = "legend";
    L.innerHTML = items.map(i => `<span><i class="${i.line ? "line " + (i.dash || "") : ""}" style="--c:${i.color}"></i>${esc(i.name)}</span>`).join("");
    host.appendChild(L);
  }
  function mount(target, draw) {
    const host = typeof target === "string" ? document.querySelector(target) : target;
    if (!host) return;
    const run = () => { host.innerHTML = ""; try { draw(host, CE.tokens()); } catch (e) { console.error(e); host.innerHTML = `<p class="empty-msg">Chart unavailable.</p>`; } };
    registry.push(run); run();
    return run;
  }
  let rT;
  addEventListener("resize", () => { clearTimeout(rT); rT = setTimeout(() => registry.forEach(f => f()), 150); });
  addEventListener("ce:prefs", e => { if (["theme", "contrast", "size", "width", "hidden", "*"].includes(e.detail.key)) requestAnimationFrame(() => registry.forEach(f => f())); });

  /* Vertical bars, optionally stacked. series: [{name, color, values}] aligned to cats. */
  function bars(target, { cats, series: seriesIn, height = 220, yFmt = fmtN, catFmt = c => c, legendOn = true, table = true, unit = "" }) {
    return mount(target, (host, T) => {
      const series = typeof seriesIn === "function" ? seriesIn() : seriesIn;
      if (!cats.length) { host.innerHTML = `<p class="empty-msg">Not enough data yet.</p>`; return; }
      if (legendOn && series.length > 1) legend(host, series.map(s => ({ name: s.name, color: s.color(T) })));
      const W = Math.max(300, host.clientWidth || 640), H = height, m = { l: 40, r: 8, t: 10, b: 28 };
      const tot = cats.map((_, i) => series.reduce((a, s) => a + (s.values[i] || 0), 0));
      const max = niceMax(Math.max(...tot)), iw = W - m.l - m.r, ih = H - m.t - m.b, bw = iw / cats.length, gap = Math.min(6, bw * 0.25);
      const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": series.map(s => s.name).join(", ") }, host);
      ticks(max).forEach(v => { const y = m.t + ih - (v / max) * ih; el("line", { x1: m.l, x2: W - m.r, y1: y, y2: y, stroke: v ? T.grid : T.axis }, svg); el("text", { x: m.l - 6, y: y + 3.5, "text-anchor": "end", class: "ax" }, svg).textContent = yFmt(v); });
      const step = Math.ceil(cats.length / Math.floor(iw / 56));
      cats.forEach((c, i) => {
        const x = m.l + i * bw + gap / 2;
        let y0 = m.t + ih;
        series.forEach((s, k) => {
          const v = s.values[i] || 0; if (!v) return;
          const h = (v / max) * ih, top = k === series.length - 1 || series.slice(k + 1).every(q => !q.values[i]);
          el("path", { d: top ? barPath(x, y0 - h, bw - gap, h - (k ? 0 : 0)) : `M${x},${y0}V${y0 - h + 1}H${x + bw - gap}V${y0}Z`, fill: s.color(T) }, svg);
          y0 -= h + (top ? 0 : 0);
          if (!top) el("line", { x1: x, x2: x + bw - gap, y1: y0 + 1, y2: y0 + 1, stroke: T.surface, "stroke-width": 2 }, svg);
        });
        if (i % step === 0) el("text", { x: x + (bw - gap) / 2, y: H - 8, "text-anchor": "middle", class: "ax" }, svg).textContent = catFmt(c);
        const hit = el("rect", { x: m.l + i * bw, y: m.t, width: bw, height: ih, fill: "transparent" }, svg);
        hit.addEventListener("mousemove", ev => showTip(`<b>${esc(catFmt(c, true))}</b>${series.map(s => s.values[i] ? `<div class="r"><i style="--c:${s.color(T)}"></i>${esc(s.name)}<span>${yFmt(s.values[i])}${unit}</span></div>` : "").join("")}${series.length > 1 ? `<div class="r">Total<span>${yFmt(tot[i])}${unit}</span></div>` : ""}`, ev));
        hit.addEventListener("mouseleave", hideTip);
      });
      if (table) tableView(host, ["", ...series.map(s => s.name)], cats.map((c, i) => [catFmt(c, true), ...series.map(s => s.values[i] || 0)]));
    });
  }

  /* Horizontal bars with labels. rows: [{label, value, href, color?, sub?}] */
  function hbars(target, { rows, fmt = fmtN, color = T => T.seq[4], max: fixedMax, labelW = 170, table = true, valueLabel = "Value" }) {
    return mount(target, (host, T) => {
      if (!rows.length) { host.innerHTML = `<p class="empty-msg">Not enough data yet.</p>`; return; }
      const W = Math.max(300, host.clientWidth || 600), rh = 24, H = rows.length * rh + 6, lw = Math.min(labelW, W * 0.42), vw = 52;
      const max = fixedMax || Math.max(...rows.map(r => r.value)) || 1;
      const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: rows.some(r => r.href) ? "group" : "img", "aria-label": chartName(host) }, host);
      rows.forEach((r, i) => {
        const y = i * rh + 3, w = Math.max(0, (r.value / max) * (W - lw - vw - 12));
        const a = r.href ? el("a", { href: r.href }, svg) : svg;
        const t = el("text", { x: lw - 8, y: y + 14, "text-anchor": "end", class: "lab" }, a);
        t.textContent = r.label.length > 30 ? r.label.slice(0, 29) + "…" : r.label;
        el("rect", { x: lw, y: y + 3, width: W - lw - vw - 12, height: rh - 9, fill: T.surface2, rx: 3 }, svg);
        if (w > 0) el("path", { d: barPath(lw, y + 3, w, rh - 9, true), fill: r.color ? r.color(T) : color(T) }, svg);
        el("text", { x: lw + w + 6, y: y + 14, class: "dl2" }, svg).textContent = fmt(r.value);
        const hit = el("rect", { x: 0, y, width: W, height: rh, fill: "transparent" }, a);
        hit.addEventListener("mousemove", ev => showTip(`<b>${esc(r.label)}</b><div class="r">${esc(valueLabel)}<span>${fmt(r.value)}</span></div>${r.sub ? `<div class="small">${esc(r.sub)}</div>` : ""}`, ev));
        hit.addEventListener("mouseleave", hideTip);
      });
      if (table) tableView(host, ["", valueLabel], rows.map(r => [r.label, r.value]));
    });
  }

  /* 100% stacked horizontal bars. rows: [{label, parts: [value per key]}], keys: [{name, color}] */
  function stack100(target, { rows, keys, table = true }) {
    return mount(target, (host, T) => {
      if (!rows.length) { host.innerHTML = `<p class="empty-msg">Not enough data yet.</p>`; return; }
      legend(host, keys.map(k => ({ name: k.name, color: k.color(T) })));
      const W = Math.max(300, host.clientWidth || 600), rh = 26, H = rows.length * rh + 4, lw = Math.min(170, W * 0.36), iw = W - lw - 44;
      const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: rows.some(r => r.href) ? "group" : "img", "aria-label": chartName(host) }, host);
      rows.forEach((r, i) => {
        const y = i * rh + 3, tot = r.parts.reduce((a, b) => a + b, 0) || 1;
        el("text", { x: lw - 8, y: y + 14, "text-anchor": "end", class: "lab" }, svg).textContent = r.label.length > 26 ? r.label.slice(0, 25) + "…" : r.label;
        let x = lw;
        r.parts.forEach((v, k) => {
          if (!v) return;
          const w = (v / tot) * iw;
          el("rect", { x: x + (x > lw ? 1 : 0), y: y + 3, width: Math.max(0, w - (x > lw ? 1 : 0)), height: rh - 10, fill: keys[k].color(T), rx: 2 }, svg);
          x += w;
        });
        el("text", { x: W - 4, y: y + 14, "text-anchor": "end", class: "dl2" }, svg).textContent = `n=${tot}`;
        const hit = el("rect", { x: 0, y, width: W, height: rh, fill: "transparent" }, svg);
        hit.addEventListener("mousemove", ev => showTip(`<b>${esc(r.label)}</b>${keys.map((k, j) => r.parts[j] ? `<div class="r"><i style="--c:${k.color(T)}"></i>${esc(k.name)}<span>${r.parts[j]} · ${Math.round((r.parts[j] / tot) * 100)}%</span></div>` : "").join("")}`, ev));
        hit.addEventListener("mouseleave", hideTip);
      });
      if (table) tableView(host, ["", ...keys.map(k => k.name)], rows.map(r => [r.label, ...r.parts]));
    });
  }

  /* Heatmap matrix with a sequential ramp. values[r][c]. */
  function heatmap(target, { rows, cols, values, fmt = fmtN, rowHref, colHref, diag = true, cell = 0, title = "", relative = false }) {
    return mount(target, (host, T) => {
      if (!rows.length) { host.innerHTML = `<p class="empty-msg">Not enough data yet.</p>`; return; }
      const W0 = Math.max(300, host.clientWidth || 600), lw = Math.min(150, W0 * 0.3), th = 110;
      const cs = cell || Math.max(14, Math.min(34, Math.floor((W0 - lw - 10) / cols.length)));
      const W = lw + cs * cols.length + 10, H = th + cs * rows.length + 4;
      const flat = values.flat().filter((v, i) => v != null && (diag || Math.floor(i / cols.length) !== i % cols.length));
      const max = Math.max(...flat, 1e-9), min = relative && flat.length ? Math.min(...flat) : Math.min(0, ...flat);
      const ramp = T.seq.slice(1);
      const colr = v => ramp[Math.min(ramp.length - 1, Math.floor(((v - min) / (max - min || 1)) * (ramp.length - 0.001)))];
      const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: rowHref || colHref ? "group" : "img", "aria-label": title, style: `max-width:${W}px` }, host);
      cols.forEach((c, j) => {
        const a = colHref ? el("a", { href: colHref(j) }, svg) : svg;
        el("text", { x: 0, y: 0, transform: `translate(${lw + j * cs + cs / 2 + 3},${th - 6}) rotate(-55)`, class: "ax" }, a).textContent = c.length > 18 ? c.slice(0, 17) + "…" : c;
      });
      rows.forEach((r, i) => {
        const a = rowHref ? el("a", { href: rowHref(i) }, svg) : svg;
        el("text", { x: lw - 6, y: th + i * cs + cs / 2 + 3.5, "text-anchor": "end", class: "ax" }, a).textContent = r.length > 22 ? r.slice(0, 21) + "…" : r;
        cols.forEach((c, j) => {
          const v = values[i][j], off = !diag && rows === cols && i === j;
          const rect = el("rect", { x: lw + j * cs + 1, y: th + i * cs + 1, width: cs - 2, height: cs - 2, rx: 3, fill: off || v == null ? T.surface2 : v ? colr(v) : T.surface2 }, svg);
          if (!off && v != null) {
            rect.addEventListener("mousemove", ev => showTip(`<b>${esc(r)} × ${esc(c)}</b><div class="r">${esc(title || "Value")}<span>${fmt(v)}</span></div>`, ev));
            rect.addEventListener("mouseleave", hideTip);
          }
        });
      });
      const lg = document.createElement("div"); lg.className = "legend";
      lg.innerHTML = `<span class="ramp">${fmt(min)} <b></b> ${fmt(max)}</span>${title ? `<span>${esc(title)}</span>` : ""}`;
      host.appendChild(lg);
      tableView(host, ["", ...cols], rows.map((r, i) => [r, ...values[i].map(v => v ?? "")]));
    });
  }

  /* Histogram small multiples sharing one x-axis. series: [{name, color, bins}] with bins over [x0, x1]. */
  function hist(target, { series, x0 = 0, x1 = 1, xFmt = v => v.toFixed(1), height = 150, normalise = false, yLabel = "count" }) {
    return mount(target, (host, T) => {
      const wrap = document.createElement("div"); wrap.className = "smalls"; host.appendChild(wrap);
      series.forEach(s => {
        const p = document.createElement("div"); p.className = "small-panel"; wrap.appendChild(p);
        const tot = s.bins.reduce((a, b) => a + b, 0);
        p.innerHTML = `<div class="sp-title"><i style="--c:${s.color(T)}"></i>${esc(s.name)}<b>n=${tot.toLocaleString()}</b></div>`;
        const vals = normalise ? s.bins.map(b => (tot ? b / tot : 0)) : s.bins;
        const W = Math.max(220, p.clientWidth || 300), H = height, m = { l: 34, r: 6, t: 8, b: 22 }, iw = W - m.l - m.r, ih = H - m.t - m.b;
        const max = niceMax(Math.max(...vals)), bw = iw / vals.length;
        const svg = el("svg", { viewBox: `0 0 ${W} ${H}` }, p);
        ticks(max, 3).forEach(v => { const y = m.t + ih - (v / max) * ih; el("line", { x1: m.l, x2: W - m.r, y1: y, y2: y, stroke: v ? T.grid : T.axis }, svg); el("text", { x: m.l - 5, y: y + 3.5, "text-anchor": "end", class: "ax" }, svg).textContent = normalise ? Math.round(v * 100) + "%" : fmtN(v); });
        vals.forEach((v, i) => {
          const h = (v / max) * ih;
          if (h > 0) el("path", { d: barPath(m.l + i * bw + 1, m.t + ih - h, bw - 2, h), fill: s.color(T) }, svg);
          const lo = x0 + ((x1 - x0) * i) / vals.length, hi = x0 + ((x1 - x0) * (i + 1)) / vals.length;
          const hit = el("rect", { x: m.l + i * bw, y: m.t, width: bw, height: ih, fill: "transparent" }, svg);
          hit.addEventListener("mousemove", ev => showTip(`<b>${xFmt(lo)}–${xFmt(hi)}</b><div class="r">${esc(yLabel)}<span>${s.bins[i]}${normalise ? ` · ${Math.round(v * 100)}%` : ""}</span></div>`, ev));
          hit.addEventListener("mouseleave", hideTip);
        });
        [0, 0.5, 1].forEach(f => el("text", { x: m.l + f * iw, y: H - 6, "text-anchor": f === 0 ? "start" : f === 1 ? "end" : "middle", class: "ax" }, svg).textContent = xFmt(x0 + f * (x1 - x0)));
      });
      tableView(host, ["bin", ...series.map(s => s.name)], series[0].bins.map((_, i) => [`${xFmt(x0 + ((x1 - x0) * i) / series[0].bins.length)}–${xFmt(x0 + ((x1 - x0) * (i + 1)) / series[0].bins.length)}`, ...series.map(s => s.bins[i])]));
    });
  }

  /* Lines over a shared x. series: [{name, color, values, dash?}] */
  function lines(target, { x, series, height = 220, yFmt = fmtN, xFmt = v => v, yMax, yMin = 0, table = true, endLabels = true }) {
    return mount(target, (host, T) => {
      if (x.length < 2) { host.innerHTML = `<p class="empty-msg">Needs at least two points in time.</p>`; return; }
      if (series.length > 1) legend(host, series.map(s => ({ name: s.name, color: s.color(T), line: true, dash: s.dash })));
      const W = Math.max(300, host.clientWidth || 640), H = height, m = { l: 40, r: endLabels && series.length <= 4 ? 90 : 12, t: 10, b: 26 }, iw = W - m.l - m.r, ih = H - m.t - m.b;
      const all = series.flatMap(s => s.values).filter(v => v != null);
      const max = yMax ?? niceMax(Math.max(...all, 1e-9));
      const X = i => m.l + (i / (x.length - 1)) * iw, Y = v => m.t + ih - ((v - yMin) / (max - yMin)) * ih;
      const svg = el("svg", { viewBox: `0 0 ${W} ${H}` }, host);
      ticks(max - yMin).forEach(t => { const v = yMin + t, y = Y(v); el("line", { x1: m.l, x2: m.l + iw, y1: y, y2: y, stroke: t ? T.grid : T.axis }, svg); el("text", { x: m.l - 6, y: y + 3.5, "text-anchor": "end", class: "ax" }, svg).textContent = yFmt(v); });
      const step = Math.ceil(x.length / Math.max(1, Math.floor(iw / 95)));
      let prevLbl = null;
      x.forEach((d, i) => { const last = i === x.length - 1, lbl = xFmt(d);
        if (!((i % step === 0 && (last || x.length - 1 - i >= step * 0.7)) || last) || lbl === prevLbl) return; prevLbl = lbl;
        el("text", { x: X(i), y: H - 7, "text-anchor": i === 0 ? "start" : i === x.length - 1 ? "end" : "middle", class: "ax" }, svg).textContent = lbl; });
      series.forEach(s => {
        const pts = s.values.map((v, i) => v == null ? null : [X(i), Y(v)]);
        let d = "", pen = false;
        pts.forEach(p => { if (!p) { pen = false; return; } d += (pen ? "L" : "M") + p[0].toFixed(1) + "," + p[1].toFixed(1); pen = true; });
        el("path", { d, fill: "none", stroke: s.color(T), "stroke-width": 2, "stroke-linejoin": "round", "stroke-dasharray": s.dash === "dash" ? "6 4" : s.dash === "dot" ? "1.5 3" : null, "stroke-linecap": "round" }, svg);
        const last = pts.filter(Boolean).pop();
        if (last && endLabels && series.length <= 4) el("text", { x: last[0] + 6, y: last[1] + 4, class: "dl" }, svg).textContent = s.name.length > 13 ? s.name.slice(0, 12) + "…" : s.name;
      });
      const cross = el("line", { y1: m.t, y2: m.t + ih, stroke: T.axis, visibility: "hidden" }, svg);
      const dots = series.map(s => el("circle", { r: 4, fill: s.color(T), stroke: T.surface, "stroke-width": 2, visibility: "hidden" }, svg));
      const hit = el("rect", { x: m.l, y: m.t, width: iw, height: ih, fill: "transparent" }, svg);
      hit.addEventListener("mousemove", ev => {
        const r = svg.getBoundingClientRect(), px = ((ev.clientX - r.left) / r.width) * W, i = Math.max(0, Math.min(x.length - 1, Math.round(((px - m.l) / iw) * (x.length - 1))));
        cross.setAttribute("x1", X(i)); cross.setAttribute("x2", X(i)); cross.setAttribute("visibility", "visible");
        series.forEach((s, k) => { const v = s.values[i]; dots[k].setAttribute("visibility", v == null ? "hidden" : "visible"); if (v != null) { dots[k].setAttribute("cx", X(i)); dots[k].setAttribute("cy", Y(v)); } });
        showTip(`<b>${esc(xFmt(x[i], true))}</b>${series.map(s => `<div class="r"><i style="--c:${s.color(T)}"></i>${esc(s.name)}<span>${s.values[i] == null ? "–" : yFmt(s.values[i])}</span></div>`).join("")}`, ev);
      });
      hit.addEventListener("mouseleave", () => { hideTip(); cross.setAttribute("visibility", "hidden"); dots.forEach(d => d.setAttribute("visibility", "hidden")); });
      if (table) tableView(host, ["", ...series.map(s => s.name)], x.map((d, i) => [xFmt(d, true), ...series.map(s => s.values[i] ?? "")]));
    });
  }

  /* Inline sparkline SVG string (for tables and tiles). */
  function spark(values, color, w = 90, h = 22) {
    if (!values || values.length < 2) return "";
    const max = Math.max(...values, 1e-9), min = Math.min(...values, 0);
    const pts = values.map((v, i) => `${((i / (values.length - 1)) * (w - 2) + 1).toFixed(1)},${(h - 2 - ((v - min) / (max - min || 1)) * (h - 4)).toFixed(1)}`).join(" ");
    return `<svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="${color}" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round"/></svg>`;
  }

  window.Charts = { el, bars, hbars, stack100, heatmap, hist, lines, spark, legend, tableView, showTip, hideTip, mount, fmtN, esc, barPath };
})();
