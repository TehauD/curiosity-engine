/* Advanced search: phrases in quotes, -exclusions, filters by kind, topic and evidence. */
(async () => {
  const { esc, $ } = CE;
  const idx = await (await fetch("/search.json")).json();
  idx.forEach(x => (x._h = `${x.t} ${x.s || ""} ${(x.c || []).join(" ")} ${(x.a || []).join(" ")}`.toLowerCase()));
  const STR = ["anecdotal", "preliminary", "moderate", "strong"];
  const q = $("#q"), out = $("#results"), P = new URLSearchParams(location.search);
  q.value = P.get("q") || "";
  const parse = s => (s.toLowerCase().match(/-?"[^"]+"|\S+/g) || []).map(t => ({ neg: t.startsWith("-") && t.length > 1, t: t.replace(/^-/, "").replace(/"/g, "") })).filter(x => x.t);
  const hl = (text, terms) => {
    const ts = terms.filter(x => !x.neg && x.t.length > 1).map(({ t }) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    if (!ts.length) return esc(text);
    return String(text ?? "").split(new RegExp(`(${ts.join("|")})`, "ig")).map((p, i) => i % 2 ? `<mark>${esc(p)}</mark>` : esc(p)).join("");
  };
  function run() {
    const terms = parse(q.value), kind = $("#qt").value, tp = $("#qtp").value, ev = $("#qev").value;
    const p = new URLSearchParams(); if (q.value) p.set("q", q.value); history.replaceState(null, "", location.pathname + (p.toString() ? "?" + p : ""));
    if (!terms.length && !tp && !ev) { out.innerHTML = ""; $("#qn").textContent = ""; return; }
    const hidden = new Set(CE.prefs.hidden || []);
    const res = idx.map(x => {
      if (kind && x.k !== kind) return null;
      if ((tp || ev) && x.k !== "discovery") return null;
      if (tp && x.tp !== tp) return null;
      if (!tp && x.tp && hidden.has(x.tp)) return null;
      if (ev && STR.indexOf(x.ev) < STR.indexOf(ev)) return null;
      let s = 0;
      for (const { neg, t } of terms) {
        const has = x._h.includes(t);
        if (neg ? has : !has) return null;
        if (!neg) s += (x.t.toLowerCase().includes(t) ? 3 : 1) + ((x.c || []).includes(t) ? 2 : 0);
      }
      return [s + (x.k === "discovery" ? 0 : 0.5), x];
    }).filter(Boolean).sort((a, b) => b[0] - a[0]).slice(0, 200);
    $("#qn").textContent = `${res.length}${res.length === 200 ? "+" : ""} result${res.length === 1 ? "" : "s"}`;
    out.innerHTML = res.length ? `<ul class="rows">${res.map(([, x]) => `<li><span class="side" style="min-width:5.5rem">${esc(x.k)}</span><span class="grow"><a href="${x.u}"><b>${hl(x.t, terms)}</b></a>
      ${x.s ? `<div class="small muted">${hl(x.s.slice(0, 240), terms)}</div>` : ""}${x.a?.length ? `<div class="xs muted">${esc(x.a.slice(0, 4).join(", "))}</div>` : ""}</span>${x.d ? `<span class="side"><time datetime="${x.d}"></time></span>` : ""}</li>`).join("")}</ul>`
      : `<p class="muted">Nothing matches. Try fewer words or another spelling.</p>`;
    CE.formatDates(out);
  }
  let t; q.addEventListener("input", () => { clearTimeout(t); t = setTimeout(run, 100); });
  ["qt", "qtp", "qev"].forEach(id => $("#" + id).addEventListener("change", run));
  run();
})();
