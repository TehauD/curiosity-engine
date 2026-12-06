/* Library: the whole corpus as a filterable, sortable research table. State lives in the URL. */
(async () => {
  const D = await (await fetch("/library.json")).json();
  const { esc, $, $$ } = CE;
  const host = $("#lib");
  const STR = ["anecdotal", "preliminary", "moderate", "strong"], NOV = ["incremental", "notable", "significant", "landmark"];
  const tname = Object.fromEntries(D.topics.map(t => [t.id, t.name])), tg = Object.fromEntries(D.topics.map(t => [t.id, t.g]));
  const uniq = k => [...new Set(D.rows.map(r => r[k]).filter(Boolean))].sort();
  const P = new URLSearchParams(location.search);
  const S = {
    q: P.get("q") || "", topic: (P.get("topic") || "").split(",").filter(Boolean), src: P.get("src") || "", ev: P.get("ev") || "", nov: P.get("nov") || "",
    kind: P.get("kind") || "", cl: P.get("cl") || "", from: P.get("from") || "", to: P.get("to") || "",
    sort: P.get("sort") || "add", dir: P.get("dir") || "desc", page: +P.get("page") || 1, view: P.get("view") || "table",
  };
  const opt = (v, l, cur) => `<option value="${esc(v)}"${v === cur ? " selected" : ""}>${esc(l)}</option>`;
  host.innerHTML = `
  <div class="panel pad">
    <div class="toolbar" style="margin-top:0"><input type="search" id="lq" class="grow" placeholder="Filter by title, summary, concept, author, arXiv id…" value="${esc(S.q)}">
      <div class="seg" id="lview"><button data-v="table">Table</button><button data-v="cards">Cards</button></div></div>
    <div class="filters-row" id="ltopics">${D.topics.map(t => `<button class="fchip" data-t="${esc(t.id)}" style="--c:var(--t${t.g % 8})"><i></i>${esc(t.name)}</button>`).join("")}</div>
    <div class="toolbar">
      <select id="lsrc"><option value="">Any source</option>${uniq("src").map(s => opt(s, s, S.src)).join("")}</select>
      <select id="lev"><option value="">Any evidence</option>${[...STR].reverse().map(s => opt(s, s[0].toUpperCase() + s.slice(1) + (s === "anecdotal" ? "" : " or better"), S.ev)).join("")}</select>
      <select id="lnov"><option value="">Any novelty</option>${[...NOV].reverse().map(s => opt(s, s[0].toUpperCase() + s.slice(1) + (s === "incremental" ? "" : " or more"), S.nov)).join("")}</select>
      <select id="lkind"><option value="">Any kind</option>${uniq("k").map(s => opt(s, s, S.kind)).join("")}</select>
      <select id="lcl"><option value="">Any theme</option>${Object.entries(D.clusters).map(([k, v]) => opt(k, v, S.cl)).join("")}</select>
      <label class="small muted">Added <input type="date" id="lfrom" value="${esc(S.from)}"> – <input type="date" id="lto" value="${esc(S.to)}"></label>
      <button class="btn ghost sm" id="lclear">Clear filters</button>
    </div>
  </div>
  <div class="toolbar"><span id="lcount" class="muted small grow"></span><button class="btn ghost sm" id="lcsv">Export CSV</button><button class="btn ghost sm" id="lbib">Export BibTeX</button></div>
  <div id="lout"></div><div class="pager" id="lpager"></div>`;
  ["lfrom", "lto"].forEach(id => Object.assign($("#" + id).style, { padding: ".3rem .5rem", font: ".82rem var(--sans)", color: "var(--ink)", background: "var(--surface)", border: "1px solid var(--line-2)", borderRadius: "8px" }));

  const COLS = [
    { k: "star", l: "", w: "2rem" },
    { k: "t", l: "Discovery", sort: "t" }, { k: "tp", l: "Topic", sort: "tp" }, { k: "src", l: "Source", sort: "src" },
    { k: "pub", l: "Published", sort: "pub" }, { k: "add", l: "Added", sort: "add" },
    { k: "ev", l: "Evidence", sort: "ev", n: 1 }, { k: "nov", l: "Novelty", sort: "nov", n: 1 },
    { k: "l", l: "Links", sort: "l", n: 1 }, { k: "d", l: "Distance", sort: "d", n: 1, tip: "Distance from the rest of the corpus when it arrived" },
    { k: "pr", l: "Centrality", sort: "pr", n: 1, tip: "PageRank in the connection graph" }, { k: "v", l: "Value", sort: "v", n: 1, tip: "Engine's value score after 5 days" },
  ];
  const sv = r => ({ ev: STR.indexOf(r.ev), nov: NOV.indexOf(r.nov) });
  function filtered() {
    const terms = S.q.toLowerCase().match(/"[^"]+"|\S+/g)?.map(t => t.replace(/"/g, "")) || [];
    const hidden = new Set(CE.prefs.hidden || []);
    return D.rows.filter(r => {
      if (S.topic.length ? !S.topic.includes(r.tp) : hidden.has(r.tp)) return false;
      if (S.src && r.src !== S.src) return false;
      if (S.ev && STR.indexOf(r.ev) < STR.indexOf(S.ev)) return false;
      if (S.nov && NOV.indexOf(r.nov) < NOV.indexOf(S.nov)) return false;
      if (S.kind && r.k !== S.kind) return false;
      if (S.cl && r.cl !== S.cl) return false;
      if (S.from && r.add.slice(0, 10) < S.from) return false;
      if (S.to && r.add.slice(0, 10) > S.to) return false;
      if (terms.length) {
        r._h ??= `${r.t} ${r.s} ${r.c.join(" ")} ${r.f.join(" ")} ${r.au.join(" ")} ${r.ax || ""} ${r.doi || ""}`.toLowerCase();
        for (const t of terms) { if (t.startsWith("-") && t.length > 1) { if (r._h.includes(t.slice(1))) return false; } else if (!r._h.includes(t)) return false; }
      }
      return true;
    });
  }
  function sorted(rows) {
    const k = S.sort, m = S.dir === "asc" ? 1 : -1;
    const val = r => k === "ev" || k === "nov" ? sv(r)[k] : k === "tp" ? tname[r.tp] : r[k] ?? -Infinity;
    return rows.slice().sort((a, b) => { const x = val(a), y = val(b); return (typeof x === "string" ? x.localeCompare(y) : x - y) * m; });
  }
  const bars = (i, n = 4) => i < 0 ? "–" : `<span class="badge" style="padding:0 .35rem"><span class="bars">${Array.from({ length: n }, (_, j) => `<i class="${j <= i ? "on" : ""}"></i>`).join("")}</span></span>`;
  const f = (v, d = 2) => v == null ? "–" : (+v).toFixed(d);
  function rowHTML(r) {
    const au = r.au.length ? `${esc(r.au.slice(0, 3).join(", "))}${r.nau > 3 ? " et al." : ""}` : "";
    return `<tr data-topic="${esc(r.tp)}" data-read-id="${r.id}">
      <td><button class="star" data-id="${r.id}" aria-pressed="false">☆</button></td>
      <td style="min-width:18rem"><a class="t" href="${r.u}">${esc(r.t)}</a>${au ? `<div class="xs muted">${au}</div>` : ""}</td>
      <td><span class="chip" style="--c:var(--t${tg[r.tp] % 8})">${esc(tname[r.tp] || r.tp)}</span></td>
      <td class="small">${esc(r.src)}</td>
      <td class="small nowrap">${r.pub ? `<time datetime="${r.pub}">${r.pub}</time>` : "–"}</td>
      <td class="small nowrap"><time datetime="${r.add}">${r.add.slice(0, 10)}</time></td>
      <td class="n" title="${esc(r.ev)}${r.et ? " · " + esc(r.et) : ""}">${bars(STR.indexOf(r.ev))}</td>
      <td class="n" title="${esc(r.nov)}">${bars(NOV.indexOf(r.nov))}</td>
      <td class="n">${r.l}</td><td class="n">${f(r.d)}</td><td class="n">${r.pr == null ? "–" : (r.pr * 1000).toFixed(2)}</td><td class="n">${f(r.v)}</td></tr>`;
  }
  function cardHTML(r) {
    return `<article class="card" data-topic="${esc(r.tp)}" data-read-id="${r.id}"><div class="head"><span class="chip" style="--c:var(--t${tg[r.tp] % 8})">${esc(tname[r.tp] || r.tp)}</span>
      ${r.ev ? `<span class="badge">${bars(STR.indexOf(r.ev)).replace(/^<span class="badge"[^>]*>|<\/span>$/g, "")}${esc(r.ev)}</span>` : ""}<button class="star" data-id="${r.id}" aria-pressed="false">☆</button></div>
      <h3><a href="${r.u}">${esc(r.t)}</a></h3><p>${esc(r.s)}</p><div class="meta"><span>${esc(r.src)}</span>${r.au.length ? `<span>${esc(r.au.slice(0, 2).join(", "))}</span>` : ""}<span><time datetime="${r.add}"></time></span>${r.l ? `<span>${r.l} links</span>` : ""}</div></article>`;
  }
  function syncURL() {
    const p = new URLSearchParams();
    if (S.q) p.set("q", S.q); if (S.topic.length) p.set("topic", S.topic.join(","));
    for (const k of ["src", "ev", "nov", "kind", "cl", "from", "to"]) if (S[k]) p.set(k, S[k]);
    if (S.sort !== "add" || S.dir !== "desc") { p.set("sort", S.sort); p.set("dir", S.dir); }
    if (S.page > 1) p.set("page", S.page); if (S.view !== "table") p.set("view", S.view);
    history.replaceState(null, "", location.pathname + (p.toString() ? "?" + p : ""));
  }
  let current = [];
  function render() {
    current = sorted(filtered());
    const per = +CE.prefs.perPage || 50, pages = Math.max(1, Math.ceil(current.length / per));
    S.page = Math.min(Math.max(1, S.page), pages);
    const slice = current.slice((S.page - 1) * per, S.page * per);
    $("#lcount").textContent = `${current.length.toLocaleString()} of ${D.rows.length.toLocaleString()} discoveries`;
    $$("#ltopics .fchip").forEach(b => b.setAttribute("aria-pressed", S.topic.length ? S.topic.includes(b.dataset.t) : !(CE.prefs.hidden || []).includes(b.dataset.t)));
    $$("#lview button").forEach(b => b.setAttribute("aria-pressed", b.dataset.v === S.view));
    if (S.view === "cards") $("#lout").innerHTML = `<div class="cards grid">${slice.map(cardHTML).join("")}</div>`;
    else $("#lout").innerHTML = `<div class="tw"><table data-managed><thead><tr>${COLS.map(c => `<th class="${c.n ? "n" : ""}" ${c.sort ? `data-k="${c.sort}" data-sort tabindex="0"` : ""} ${c.tip ? `title="${esc(c.tip)}"` : ""} ${S.sort === c.sort ? `aria-sort="${S.dir === "asc" ? "ascending" : "descending"}"` : ""}>${c.l}</th>`).join("")}</tr></thead>
      <tbody>${slice.map(rowHTML).join("") || `<tr><td colspan="${COLS.length}" class="muted" style="padding:1.2rem">No discoveries match these filters.</td></tr>`}</tbody></table></div>`;
    $("#lpager").innerHTML = pages > 1 ? `<button class="btn ghost sm" ${S.page <= 1 ? "disabled" : ""} data-p="${S.page - 1}">← Previous</button><span class="muted">Page ${S.page} of ${pages}</span><button class="btn ghost sm" ${S.page >= pages ? "disabled" : ""} data-p="${S.page + 1}">Next →</button>` : "";
    CE.syncStars($("#lout")); CE.formatDates($("#lout"));
    syncURL();
  }
  let qT;
  $("#lq").addEventListener("input", e => { clearTimeout(qT); qT = setTimeout(() => { S.q = e.target.value.trim(); S.page = 1; render(); }, 120); });
  $("#ltopics").addEventListener("click", e => {
    const b = e.target.closest(".fchip"); if (!b) return;
    const t = b.dataset.t, all = D.topics.map(x => x.id);
    let cur = S.topic.length ? S.topic : all.filter(x => !(CE.prefs.hidden || []).includes(x));
    cur = cur.includes(t) ? cur.filter(x => x !== t) : [...cur, t];
    S.topic = cur.length === all.length ? [] : cur; S.page = 1; render();
  });
  const bind = (id, k) => $("#" + id).addEventListener("change", e => { S[k] = e.target.value; S.page = 1; render(); });
  bind("lsrc", "src"); bind("lev", "ev"); bind("lnov", "nov"); bind("lkind", "kind"); bind("lcl", "cl"); bind("lfrom", "from"); bind("lto", "to");
  $("#lclear").addEventListener("click", () => { Object.assign(S, { q: "", topic: [], src: "", ev: "", nov: "", kind: "", cl: "", from: "", to: "", page: 1 }); $$("#lib select").forEach(s => (s.value = "")); $("#lq").value = ""; $("#lfrom").value = $("#lto").value = ""; render(); });
  $("#lview").addEventListener("click", e => { const b = e.target.closest("button"); if (b) { S.view = b.dataset.v; render(); } });
  $("#lout").addEventListener("click", e => {
    const th = e.target.closest("th[data-k]"); if (!th) return;
    const k = th.dataset.k;
    S.dir = S.sort === k ? (S.dir === "asc" ? "desc" : "asc") : (["t", "tp", "src"].includes(k) ? "asc" : "desc");
    S.sort = k; render();
  });
  $("#lpager").addEventListener("click", e => { const b = e.target.closest("[data-p]"); if (b) { S.page = +b.dataset.p; render(); host.scrollIntoView({ behavior: "smooth" }); } });
  // Exports cover every row matching the filters, not just this page.
  $("#lcsv").addEventListener("click", () => {
    const head = ["id", "title", "topic", "source", "authors", "published", "added", "evidence", "evidence_type", "novelty", "links", "distance", "pagerank", "value", "theme", "arxiv_id", "doi", "url", "summary", "concepts"];
    const q = v => { let t = String(v ?? ""); if (/^[=+\-@\t\r]/.test(t)) t = "'" + t; return `"${t.replace(/"/g, '""')}"`; };  // defuse spreadsheet formulas
    const rows = current.map(r => [r.id, r.t, tname[r.tp], r.src, r.au.join("; "), r.pub, r.add, r.ev, r.et, r.nov, r.l, r.d, r.pr, r.v, D.clusters[r.cl] || "", r.ax, r.doi, location.origin + r.u, r.s, r.c.join("; ")].map(q).join(","));
    CE.download("discover-library.csv", [head.join(","), ...rows].join("\n"), "text/csv");
  });
  $("#lbib").addEventListener("click", () => CE.download("discover-library.bib", current.map(bib).join("\n\n"), "application/x-bibtex"));
  function bib(r) {
    const year = (r.pub || r.add).slice(0, 4), last = (r.au[0] || r.src).split(" ").pop().replace(/[^A-Za-z]/g, "").toLowerCase();
    const key = last + year + (r.t.split(/\s+/)[0] || "").toLowerCase().replace(/[^a-z]/g, "");
    const L = [`@misc{${key},`, `  title = {${r.t}},`];
    if (r.au.length) L.push(`  author = {${r.au.join(" and ")}${r.nau > r.au.length ? " and others" : ""}},`);
    L.push(`  year = {${year}},`);
    if (r.ax) L.push(`  eprint = {${r.ax}},`, "  archivePrefix = {arXiv},");
    if (r.doi) L.push(`  doi = {${r.doi}},`);
    L.push(`  note = {Discover: ${location.origin + r.u}}`, "}");
    return L.join("\n");
  }
  addEventListener("ce:prefs", e => { if (["hidden", "perPage", "dates", "tz", "*"].includes(e.detail.key)) render(); });
  render();
})();
