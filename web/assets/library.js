/* Library: the whole corpus as a filterable, sortable research table. State lives in the URL.
   Slicers are crossfiltered: each facet counts the rows that match every other filter, so you can see
   what selecting it would leave. Histograms can be brushed (drag across bars) to filter by a range. */
(async () => {
  const D = await (await fetch("/library.json")).json();
  const { esc, $, $$ } = CE;
  const host = $("#lib");
  const STR = ["anecdotal", "preliminary", "moderate", "strong"], NOV = ["incremental", "notable", "significant", "landmark"];
  const tname = Object.fromEntries(D.topics.map(t => [t.id, t.name])), tg = Object.fromEntries(D.topics.map(t => [t.id, t.g]));
  const count = (rows, key) => { const m = new Map(); for (const r of rows) for (const v of [].concat(key(r) ?? [])) if (v) m.set(v, (m.get(v) || 0) + 1); return [...m].sort((a, b) => b[1] - a[1] || String(a[0]).localeCompare(b[0])); };
  const uniq = k => [...new Set(D.rows.map(r => r[k]).filter(Boolean))].sort((a, b) => String(a).localeCompare(b));
  const cap = s => s ? s[0].toUpperCase() + s.slice(1) : s;
  const hasAuth = D.rows.some(r => r.st);

  // ── standing vocabularies ──
  const STATUS = [["published", "Published"], ["preprint", "Preprint"], ["retracted", "Retracted"], ["none", "Not indexed"]];
  const stOf = r => r.st || "none";
  const OPEN = ["diamond", "gold", "hybrid", "green", "bronze"];
  const yearOf = r => r.yr || (r.pub ? +r.pub.slice(0, 4) : null);
  // Histogram bins: [lo, hi) with hi null for open-ended.
  const CIT_BINS = [[0, 1, "0"], [1, 5, "1–4"], [5, 10, "5–9"], [10, 25, "10–24"], [25, 50, "25–49"], [50, 100, "50–99"], [100, null, "100+"]];
  const PC_BINS = [[0, 50, "<50"], [50, 75, "50–75"], [75, 90, "75–90"], [90, 99, "90–99"], [99, null, "Top 1%"]];
  const years = D.rows.map(yearOf).filter(Boolean), yMax = years.length ? Math.max(...years) : new Date().getFullYear(), yMin = years.length ? Math.min(...years) : yMax;
  const yLo = Math.max(yMin, yMax - 9);
  const YEAR_BINS = [...(yMin < yLo ? [[0, yLo, `≤${yLo - 1}`]] : []), ...Array.from({ length: yMax - yLo + 1 }, (_, i) => [yLo + i, yLo + i + 1, String(yLo + i)])];
  const shortYear = b => b[2].length === 4 ? "’" + b[2].slice(2) : b[2];

  // ── state ──
  const P = new URLSearchParams(location.search);
  const range = s => { const m = /^(-?[\d.]*)-([\d.]*)$/.exec(s || ""); return m && (m[1] || m[2]) ? { lo: m[1] === "" ? null : +m[1], hi: m[2] === "" ? null : +m[2] } : null; };
  const list = s => (s || "").split(",").filter(Boolean);
  const S = {
    q: P.get("q") || "", topic: list(P.get("topic")), src: P.get("src") || "", ev: P.get("ev") || "", nov: P.get("nov") || "",
    kind: P.get("kind") || "", cl: P.get("cl") || "", from: P.get("from") || "", to: P.get("to") || "",
    st: list(P.get("st")), cit: range(P.get("cit")), pc: range(P.get("pc")), y: range(P.get("y")), fw: P.get("fw") || "",
    ven: P.get("ven") || "", oa: list(P.get("oa")), fld: P.get("fld") || "", ins: P.get("ins") || "",
    sort: P.get("sort") || "add", dir: P.get("dir") || "desc", page: +P.get("page") || 1, view: P.get("view") || "table",
    cols: P.get("cols") || (hasAuth ? "standing" : "engine"),
    ids: list(P.get("ids")),   // a set picked elsewhere (the Atlas's lasso), kept until cleared
  };
  let idSet = new Set(S.ids);
  const RESET = { ids: [], q: "", topic: [], src: "", ev: "", nov: "", kind: "", cl: "", from: "", to: "", st: [], cit: null, pc: null, y: null, fw: "", ven: "", oa: [], fld: "", ins: "" };
  const inR = (v, rg) => v != null && (rg.lo == null || v >= rg.lo) && (rg.hi == null || v < rg.hi);
  const rStr = rg => rg ? `${rg.lo ?? ""}-${rg.hi ?? ""}` : "";

  const opt = (v, l, cur) => `<option value="${esc(v)}"${String(v) === String(cur) ? " selected" : ""}>${esc(l)}</option>`;
  const ctl = "padding:.3rem .5rem;font:.82rem var(--sans);color:var(--ink);background:var(--surface);border:1px solid var(--line-2);border-radius:8px";
  host.innerHTML = `
  <div class="panel pad">
    <div class="toolbar" style="margin-top:0"><input type="search" id="lq" class="grow" placeholder="Filter by title, summary, concept, author, venue, institution, arXiv id…" value="${esc(S.q)}">
      <div class="seg" id="lview" aria-label="Layout"><button data-v="table">Table</button><button data-v="cards">Cards</button></div></div>
    <div class="filters-row" id="ltopics">${D.topics.map(t => `<button class="fchip" data-t="${esc(t.id)}" style="--c:var(--t${t.g % 12})"><i></i>${esc(t.name)}</button>`).join("")}</div>
    <div class="toolbar">
      <select id="lsrc" aria-label="Source"><option value="">Any source</option>${uniq("src").map(s => opt(s, s, S.src)).join("")}</select>
      <select id="lev" aria-label="Evidence"><option value="">Any evidence</option>${[...STR].reverse().map(s => opt(s, cap(s) + (s === "anecdotal" ? "" : " or better"), S.ev)).join("")}</select>
      <select id="lnov" aria-label="Novelty"><option value="">Any novelty</option>${[...NOV].reverse().map(s => opt(s, cap(s) + (s === "incremental" ? "" : " or more"), S.nov)).join("")}</select>
      <select id="lkind" aria-label="Kind"><option value="">Any kind</option>${uniq("k").map(s => opt(s, s, S.kind)).join("")}</select>
      <select id="lcl" aria-label="Theme"><option value="">Any theme</option>${Object.entries(D.clusters).map(([k, v]) => opt(k, v, S.cl)).join("")}</select>
      <label class="small muted">Added <input type="date" id="lfrom" value="${esc(S.from)}" style="${ctl}"> – <input type="date" id="lto" value="${esc(S.to)}" style="${ctl}"></label>
    </div>
    ${hasAuth ? `<details class="slicers" id="lslice"${P.toString().match(/(^|&)(st|cit|pc|y|fw|ven|oa|fld|ins)=/) || (!sessionStorage.getItem("ce.slice.closed") && matchMedia("(min-width: 760px)").matches) ? " open" : ""}>
      <summary><span>Publication & standing</span><span class="xs muted">From OpenAlex. Click to select, drag across a histogram to pick a range; counts reflect your other filters.</span></summary>
      <div class="facets">
        <section class="facet" data-f="st"><h4>Status</h4><div class="flist" id="f-st"></div></section>
        <section class="facet" data-f="y"><h4>Publication year</h4><div class="fhist" id="f-y"></div></section>
        <section class="facet" data-f="cit"><h4>Citations</h4><div class="fhist" id="f-cit"></div></section>
        <section class="facet" data-f="pc"><h4>Citation percentile <abbr title="Field- and year-normalised: 90 means more cited than 90% of comparable works">?</abbr></h4><div class="fhist" id="f-pc"></div></section>
        <section class="facet" data-f="oa"><h4>Open access</h4><div class="flist" id="f-oa"></div></section>
        <section class="facet" data-f="ven"><h4>Venues</h4><div class="flist" id="f-ven"></div></section>
        <section class="facet" data-f="ins"><h4>Institutions</h4><div class="flist" id="f-ins"></div></section>
        <section class="facet" data-f="fld"><h4>Field</h4><div class="flist" id="f-fld"></div></section>
      </div>
      <div class="toolbar">
        <select id="lven" aria-label="Venue" style="max-width:16rem"><option value="">Any venue</option>${uniq("ven").map(s => opt(s, s, S.ven)).join("")}</select>
        <input type="search" id="lins" list="linsl" placeholder="Institution…" value="${esc(S.ins)}" aria-label="Institution" style="${ctl};min-width:13rem">
        <datalist id="linsl">${count(D.rows, r => r.ins).map(([k]) => `<option value="${esc(k)}"></option>`).join("")}</datalist>
        <select id="lfw" aria-label="Field-weighted citation impact"><option value="">Any impact (FWCI)</option>${[["1", "At or above world average (≥1)"], ["2", "Twice average or more (≥2)"], ["5", "Five times or more (≥5)"]].map(([v, l]) => opt(v, l, S.fw)).join("")}</select>
        <select id="lpcq" aria-label="Percentile shortcut"><option value="">Any percentile</option>${[["99-", "Top 1%"], ["90-", "Top 10%"], ["75-", "Top 25%"], ["50-", "Top half"]].map(([v, l]) => opt(v, l, rStr(S.pc))).join("")}</select>
      </div>
    </details>` : ""}
  </div>
  <div class="active-filters" id="lactive" aria-live="polite"></div>
  <div class="toolbar"><span id="lcount" class="muted small grow"></span>
    ${hasAuth ? `<div class="seg" id="lcols" aria-label="Columns"><button data-v="standing">Standing</button><button data-v="engine">Engine signals</button></div>` : ""}
    <button class="btn ghost sm" id="lcsv">Export CSV</button><button class="btn ghost sm" id="lbib">Export BibTeX</button></div>
  <div id="lout"></div><div class="pager" id="lpager"></div>`;
  $("#lslice")?.addEventListener("toggle", e => e.target.open ? sessionStorage.removeItem("ce.slice.closed") : sessionStorage.setItem("ce.slice.closed", "1"));

  // ── filtering ──
  // Each predicate is named for the facet it belongs to, so a facet can count rows with every filter but its own.
  const PRED = {
    ids: r => !S.ids.length || idSet.has(r.id),
    topic: r => S.topic.length ? S.topic.includes(r.tp) : !(CE.prefs.hidden || []).includes(r.tp),
    src: r => !S.src || r.src === S.src,
    ev: r => !S.ev || STR.indexOf(r.ev) >= STR.indexOf(S.ev),
    nov: r => !S.nov || NOV.indexOf(r.nov) >= NOV.indexOf(S.nov),
    kind: r => !S.kind || r.k === S.kind,
    cl: r => !S.cl || r.cl === S.cl,
    add: r => (!S.from || r.add.slice(0, 10) >= S.from) && (!S.to || r.add.slice(0, 10) <= S.to),
    st: r => !S.st.length || S.st.includes(stOf(r)),
    cit: r => !S.cit || (r.st && inR(r.cit, S.cit)),
    pc: r => !S.pc || inR(r.pc, S.pc),
    y: r => !S.y || inR(yearOf(r), S.y),
    fw: r => !S.fw || (r.fw != null && r.fw >= +S.fw),
    ven: r => !S.ven || r.ven === S.ven,
    oa: r => !S.oa.length || (r.st && S.oa.some(o => o === "open" ? OPEN.includes(r.oa) : r.oa === o)),
    fld: r => !S.fld || r.fld === S.fld,
    ins: r => !S.ins || (r.ins || []).some(i => i.toLowerCase().includes(S.ins.toLowerCase())),
    q: r => {
      if (!terms.length) return true;
      r._h ??= `${r.t} ${r.s} ${r.c.join(" ")} ${r.f.join(" ")} ${r.au.join(" ")} ${r.ax || ""} ${r.doi || ""} ${r.ven || ""} ${(r.ins || []).join(" ")} ${r.fld || ""}`.toLowerCase();
      for (const t of terms) { if (t.startsWith("-") && t.length > 1) { if (r._h.includes(t.slice(1))) return false; } else if (!r._h.includes(t)) return false; }
      return true;
    },
  };
  let terms = [];
  const filtered = except => {
    terms = S.q.toLowerCase().match(/"[^"]+"|\S+/g)?.map(t => t.replace(/"/g, "")) || [];
    const ps = Object.entries(PRED).filter(([k]) => k !== except).map(([, f]) => f);
    return D.rows.filter(r => ps.every(f => f(r)));
  };

  // ── sorting ──
  const ST_RANK = { retracted: 0, none: 1, preprint: 2, published: 3 };
  function sorted(rows) {
    const k = S.sort, m = S.dir === "asc" ? 1 : -1;
    const val = r => k === "ev" ? STR.indexOf(r.ev) : k === "nov" ? NOV.indexOf(r.nov) : k === "tp" ? tname[r.tp] : k === "st" ? ST_RANK[stOf(r)]
      : k === "ven" ? (r.ven || "￿") : r[k] ?? -Infinity;
    return rows.slice().sort((a, b) => { const x = val(a), y = val(b); return (typeof x === "string" ? x.localeCompare(y) : x - y) * m; });
  }

  // ── table ──
  const bars = (i, n = 4) => i < 0 ? "–" : `<span class="badge" style="padding:0 .35rem"><span class="bars">${Array.from({ length: n }, (_, j) => `<i class="${j <= i ? "on" : ""}"></i>`).join("")}</span></span>`;
  const f = (v, d = 2) => v == null ? "–" : (+v).toFixed(d);
  const stBadge = (r, long) => r.st === "published" ? `<span class="badge st pub" title="Published${r.ven ? " in " + esc(r.ven) : ""}">Published</span>`
    : r.st === "retracted" ? `<span class="badge st bad" title="Flagged as retracted">⚠ Retracted</span>`
      : r.st === "preprint" ? `<span class="badge st pre" title="Not yet found in a journal or conference">Preprint</span>` : long ? `<span class="xs muted" title="No OpenAlex record (not a paper, or too new)">–</span>` : "";
  const pcCell = r => r.pc == null ? "–" : `<span title="More cited than ${r.pc}% of comparable works">${r.pc >= 99 ? "<b>Top 1%</b>" : r.pc >= 90 ? "<b>" + Math.round(r.pc) + "</b>" : Math.round(r.pc)}</span>`;
  const BASE = [
    { k: "star", l: "", c: () => "" },
    { k: "t", l: "Discovery", sort: "t" }, { k: "tp", l: "Topic", sort: "tp" }, { k: "src", l: "Source", sort: "src" },
    { k: "pub", l: "Published", sort: "pub" }, { k: "add", l: "Added", sort: "add" },
    { k: "ev", l: "Evidence", sort: "ev", n: 1 }, { k: "nov", l: "Novelty", sort: "nov", n: 1 },
  ];
  const ENGINE = [
    { k: "l", l: "Links", sort: "l", n: 1, c: r => r.l }, { k: "d", l: "Distance", sort: "d", n: 1, tip: "Distance from the rest of the corpus when it arrived", c: r => f(r.d) },
    { k: "pr", l: "Centrality", sort: "pr", n: 1, tip: "PageRank in the connection graph", c: r => r.pr == null ? "–" : (r.pr * 1000).toFixed(2) },
    { k: "v", l: "Value", sort: "v", n: 1, tip: "Engine's value score after 5 days", c: r => f(r.v) },
  ];
  const STANDING = [
    { k: "st", l: "Status", sort: "st", c: r => stBadge(r, true) },
    { k: "ven", l: "Venue", sort: "ven", c: r => r.ven ? `<span class="small">${esc(r.ven.length > 34 ? r.ven.slice(0, 33) + "…" : r.ven)}</span>` : "–", tip: "Journal or conference (OpenAlex)" },
    { k: "cit", l: "Citations", sort: "cit", n: 1, c: r => r.st ? r.cit : "–", tip: "Times cited (OpenAlex)" },
    { k: "fw", l: "FWCI", sort: "fw", n: 1, c: r => r.fw == null ? "–" : `<span${r.fw >= 1 ? ' style="font-weight:600"' : ""}>${f(r.fw)}</span>`, tip: "Field-weighted citation impact: 1 is the world average for similar works" },
    { k: "pc", l: "Percentile", sort: "pc", n: 1, c: pcCell, tip: "Citation percentile among works of the same field, type and year" },
  ];
  const cols = () => [...BASE, ...(S.cols === "standing" && hasAuth ? STANDING : ENGINE)];
  function rowHTML(r, C) {
    const au = r.au.length ? `${esc(r.au.slice(0, 3).join(", "))}${r.nau > 3 ? " et al." : ""}` : "";
    const base = `<td><button class="star" data-id="${r.id}" aria-pressed="false">☆</button></td>
      <td style="min-width:18rem"><a class="t" href="${r.u}">${esc(r.t)}</a>${au ? `<div class="xs muted">${au}</div>` : ""}${S.cols !== "standing" && r.st && r.st !== "preprint" ? " " + stBadge(r) : ""}</td>
      <td><span class="chip" style="--c:var(--t${tg[r.tp] % 12})">${esc(tname[r.tp] || r.tp)}</span></td>
      <td class="small">${esc(r.src)}</td>
      <td class="small nowrap">${r.pub ? `<time datetime="${r.pub}">${r.pub}</time>` : "–"}</td>
      <td class="small nowrap"><time datetime="${r.add}">${r.add.slice(0, 10)}</time></td>
      <td class="n" title="${esc(r.ev)}${r.et ? " · " + esc(r.et) : ""}">${bars(STR.indexOf(r.ev))}</td>
      <td class="n" title="${esc(r.nov)}">${bars(NOV.indexOf(r.nov))}</td>`;
    return `<tr data-topic="${esc(r.tp)}" data-read-id="${r.id}">${base}${C.slice(BASE.length).map(c => `<td class="${c.n ? "n" : ""}">${c.c(r)}</td>`).join("")}</tr>`;
  }
  function cardHTML(r) {
    const stand = r.st ? `<span>${r.cit} citation${r.cit === 1 ? "" : "s"}${r.pc != null && r.pc >= 90 ? ` · top ${Math.max(1, Math.round(100 - r.pc))}%` : ""}</span>${r.ven ? `<span>${esc(r.ven)}</span>` : ""}` : "";
    return `<article class="card" data-topic="${esc(r.tp)}" data-read-id="${r.id}"><div class="head"><span class="chip" style="--c:var(--t${tg[r.tp] % 12})">${esc(tname[r.tp] || r.tp)}</span>
      ${stBadge(r)}${r.ev ? `<span class="badge">${bars(STR.indexOf(r.ev)).replace(/^<span class="badge"[^>]*>|<\/span>$/g, "")}${esc(r.ev)}</span>` : ""}<button class="star" data-id="${r.id}" aria-pressed="false">☆</button></div>
      <h3><a href="${r.u}">${esc(r.t)}</a></h3><p>${esc(r.s)}</p><div class="meta"><span>${esc(r.src)}</span>${r.au.length ? `<span>${esc(r.au.slice(0, 2).join(", "))}</span>` : ""}${stand}<span><time datetime="${r.add}"></time></span>${r.l ? `<span>${r.l} links</span>` : ""}</div></article>`;
  }

  // ── facets ──
  const pct = (n, tot) => tot ? Math.max(n ? 2 : 0, Math.round((n / tot) * 100)) : 0;
  function listFacet(id, entries, isOn, key, { limit = 8, label = k => k, title } = {}) {
    const el = $("#" + id); if (!el) return;
    const max = Math.max(1, ...entries.map(e => e[1]));
    const shown = entries.filter(e => e[1] || isOn(e[0])).slice(0, limit);
    el.innerHTML = shown.length ? shown.map(([k, n]) => `<button class="fl" data-f="${key}" data-v="${esc(k)}" aria-pressed="${isOn(k)}" title="${esc(title ? title(k) : label(k))}">
      <span class="fl-l">${esc(label(k))}</span><span class="fl-n">${n.toLocaleString()}</span><i style="width:${pct(n, max)}%"></i></button>`).join("")
      : `<p class="xs muted">Nothing here with the current filters.</p>`;
  }
  function histFacet(id, key, bins, rows, valueOf, fmt) {
    const el = $("#" + id); if (!el) return;
    const n = bins.map(() => 0);
    let missing = 0;
    for (const r of rows) { const v = valueOf(r); if (v == null) { missing++; continue; } const i = bins.findIndex(b => v >= b[0] && (b[1] == null || v < b[1])); if (i >= 0) n[i]++; }
    const max = Math.max(1, ...n), sel = S[key];
    const on = b => sel && b[0] >= (sel.lo ?? -Infinity) && (sel.hi == null ? true : b[1] != null && b[1] <= sel.hi);
    el.innerHTML = `<div class="fh-bars" data-f="${key}">${bins.map((b, i) => `<button class="fb" data-i="${i}" aria-pressed="${!!on(b)}" title="${esc(fmt ? fmt(b) : b[2])}: ${n[i].toLocaleString()}">
      <span class="fb-col"><i style="height:${pct(n[i], max)}%"></i></span><span class="fb-l" aria-hidden="true">${esc(key === "y" ? shortYear(b) : b[2])}</span><span class="sr">${esc(fmt ? fmt(b) : b[2])}: ${n[i]}</span></button>`).join("")}</div>
      <div class="xs muted fh-foot">${sel ? `<button class="linkish" data-clear="${key}">Clear range</button>` : "Drag across bars to pick a range"}${missing ? ` · ${missing.toLocaleString()} without data` : ""}</div>`;
  }
  function renderFacets() {
    if (!hasAuth) return;
    const ctx = k => filtered(k);
    const stR = ctx("st"), stC = Object.fromEntries(count(stR, stOf));
    listFacet("f-st", STATUS.map(([k]) => [k, stC[k] || 0]), k => S.st.includes(k), "st", { label: k => STATUS.find(s => s[0] === k)[1] });
    histFacet("f-y", "y", YEAR_BINS, ctx("y").filter(r => r.st), yearOf);
    histFacet("f-cit", "cit", CIT_BINS, ctx("cit").filter(r => r.st), r => r.cit, b => `${b[2]} citations`);
    histFacet("f-pc", "pc", PC_BINS, ctx("pc").filter(r => r.st), r => r.pc, b => b[1] == null ? "Top 1%" : `Percentile ${b[2]}`);
    const oaR = ctx("oa").filter(r => r.st), oaC = count(oaR, r => r.oa || "unknown"), openN = oaR.filter(r => OPEN.includes(r.oa)).length;
    listFacet("f-oa", [["open", openN], ...oaC], k => S.oa.includes(k), "oa", { label: k => k === "open" ? "Open (any route)" : cap(k),
      title: k => ({ open: "Free to read by any route", gold: "Published open access in an OA journal", diamond: "OA journal with no author fees", green: "Free copy in a repository (e.g. arXiv)", hybrid: "Open article in a subscription journal", bronze: "Free to read on the publisher site, no open licence", closed: "No free copy found" })[k] || k });
    listFacet("f-ven", count(ctx("ven"), r => r.ven), k => S.ven === k, "ven", { limit: 7 });
    listFacet("f-ins", count(ctx("ins"), r => r.ins), k => !!S.ins && k.toLowerCase() === S.ins.toLowerCase(), "ins", { limit: 7 });
    listFacet("f-fld", count(ctx("fld"), r => r.fld), k => S.fld === k, "fld", { limit: 6 });
    $("#lven").value = S.ven; $("#lfw").value = S.fw; $("#lpcq").value = [...$("#lpcq").options].some(o => o.value === rStr(S.pc)) ? rStr(S.pc) : "";
    if (document.activeElement !== $("#lins")) $("#lins").value = S.ins;
  }

  // Removable chips for every active filter.
  function renderActive() {
    const a = [];
    const add = (key, label, val) => a.push(`<button class="fchip on" data-clear="${key}"${val != null ? ` data-v="${esc(val)}"` : ""} aria-label="Remove filter: ${esc(label)}">${esc(label)} <span aria-hidden="true">×</span></button>`);
    if (S.ids.length) add("ids", `${S.ids.length.toLocaleString()} picked on the Atlas`);
    if (S.q) add("q", `“${S.q}”`);
    S.topic.forEach(t => add("topic", tname[t] || t, t));
    if (S.src) add("src", S.src); if (S.ev) add("ev", `Evidence ≥ ${S.ev}`); if (S.nov) add("nov", `Novelty ≥ ${S.nov}`);
    if (S.kind) add("kind", S.kind); if (S.cl) add("cl", D.clusters[S.cl] || S.cl);
    if (S.from || S.to) add("add", `Added ${S.from || "…"} – ${S.to || "…"}`);
    S.st.forEach(s => add("st", STATUS.find(x => x[0] === s)?.[1] || s, s));
    const rl = (rg, unit, top) => rg.hi == null ? `${unit} ≥ ${rg.lo}` : rg.lo == null || rg.lo <= 0 ? `${unit} < ${rg.hi}` : !top && rg.hi - 1 === rg.lo ? `${unit} ${rg.lo}` : `${unit} ${rg.lo}–${top ? rg.hi : rg.hi - 1}`;
    if (S.y) add("y", rl(S.y, "Year"));
    if (S.cit) add("cit", rl(S.cit, "Citations"));
    if (S.pc) add("pc", S.pc.lo >= 99 && S.pc.hi == null ? "Top 1%" : S.pc.hi == null ? `Top ${100 - S.pc.lo}%` : rl(S.pc, "Percentile", true));
    if (S.fw) add("fw", `FWCI ≥ ${S.fw}`);
    if (S.ven) add("ven", S.ven); if (S.fld) add("fld", S.fld); if (S.ins) add("ins", `Institution: ${S.ins}`);
    S.oa.forEach(o => add("oa", o === "open" ? "Open access" : `OA: ${o}`, o));
    $("#lactive").innerHTML = a.length ? `${a.join("")}<button class="btn ghost sm" data-clear="*">Clear all</button>` : "";
  }

  function syncURL() {
    const p = new URLSearchParams();
    if (S.ids.length) p.set("ids", S.ids.join(","));
    if (S.q) p.set("q", S.q); if (S.topic.length) p.set("topic", S.topic.join(","));
    for (const k of ["src", "ev", "nov", "kind", "cl", "from", "to", "fw", "ven", "fld", "ins"]) if (S[k]) p.set(k, S[k]);
    for (const k of ["st", "oa"]) if (S[k].length) p.set(k, S[k].join(","));
    for (const k of ["cit", "pc", "y"]) if (S[k]) p.set(k, rStr(S[k]));
    if (S.sort !== "add" || S.dir !== "desc") { p.set("sort", S.sort); p.set("dir", S.dir); }
    if (S.page > 1) p.set("page", S.page); if (S.view !== "table") p.set("view", S.view);
    if (S.cols !== (hasAuth ? "standing" : "engine")) p.set("cols", S.cols);
    history.replaceState(null, "", location.pathname + (p.toString() ? "?" + p : ""));
  }

  let current = [];
  function render() {
    current = sorted(filtered());
    const per = +CE.prefs.perPage || 50, pages = Math.max(1, Math.ceil(current.length / per));
    S.page = Math.min(Math.max(1, S.page), pages);
    const slice = current.slice((S.page - 1) * per, S.page * per);
    const cited = current.filter(r => r.st), pub = cited.filter(r => r.st === "published").length;
    $("#lcount").innerHTML = `<b>${current.length.toLocaleString()}</b> of ${D.rows.length.toLocaleString()} discoveries` +
      (hasAuth && cited.length ? ` · ${pub} published, ${cited.length - pub} preprint · ${cited.reduce((a, r) => a + (r.cit || 0), 0).toLocaleString()} citations` : "");
    $$("#ltopics .fchip").forEach(b => b.setAttribute("aria-pressed", S.topic.length ? S.topic.includes(b.dataset.t) : !(CE.prefs.hidden || []).includes(b.dataset.t)));
    $$("#lview button").forEach(b => b.setAttribute("aria-pressed", b.dataset.v === S.view));
    $$("#lcols button").forEach(b => b.setAttribute("aria-pressed", b.dataset.v === S.cols));
    $("#lcols") && ($("#lcols").hidden = S.view !== "table");
    const C = cols();
    if (S.view === "cards") $("#lout").innerHTML = `<div class="cards grid">${slice.map(cardHTML).join("")}</div>${slice.length ? "" : `<p class="muted">No discoveries match these filters.</p>`}`;
    else $("#lout").innerHTML = `<div class="tw" tabindex="0"><table data-managed><thead><tr>${C.map(c => `<th class="${c.n ? "n" : ""}" ${c.sort ? `data-k="${c.sort}" data-sort tabindex="0"` : ""} ${c.tip ? `title="${esc(c.tip)}"` : ""} ${S.sort === c.sort ? `aria-sort="${S.dir === "asc" ? "ascending" : "descending"}"` : ""}>${c.l}</th>`).join("")}</tr></thead>
      <tbody>${slice.map(r => rowHTML(r, C)).join("") || `<tr><td colspan="${C.length}" class="muted" style="padding:1.2rem">No discoveries match these filters.</td></tr>`}</tbody></table></div>`;
    $("#lpager").innerHTML = pages > 1 ? `<button class="btn ghost sm" ${S.page <= 1 ? "disabled" : ""} data-p="${S.page - 1}">← Previous</button><span class="muted">Page ${S.page} of ${pages}</span><button class="btn ghost sm" ${S.page >= pages ? "disabled" : ""} data-p="${S.page + 1}">Next →</button>` : "";
    CE.syncStars($("#lout")); CE.formatDates($("#lout"));
    renderFacets(); renderActive(); syncURL();
  }
  const go = () => { S.page = 1; render(); };

  // ── events ──
  let qT;
  $("#lq").addEventListener("input", e => { clearTimeout(qT); qT = setTimeout(() => { S.q = e.target.value.trim(); go(); }, 120); });
  $("#ltopics").addEventListener("click", e => {
    const b = e.target.closest(".fchip"); if (!b) return;
    const t = b.dataset.t, all = D.topics.map(x => x.id);
    let cur = S.topic.length ? S.topic : all.filter(x => !(CE.prefs.hidden || []).includes(x));
    cur = cur.includes(t) ? cur.filter(x => x !== t) : [...cur, t];
    S.topic = cur.length === all.length ? [] : cur; go();
  });
  const bind = (id, k, ev = "change") => $("#" + id)?.addEventListener(ev, e => { S[k] = e.target.value.trim(); go(); });
  bind("lsrc", "src"); bind("lev", "ev"); bind("lnov", "nov"); bind("lkind", "kind"); bind("lcl", "cl"); bind("lfrom", "from"); bind("lto", "to");
  bind("lven", "ven"); bind("lfw", "fw"); bind("lins", "ins");
  $("#lpcq")?.addEventListener("change", e => { S.pc = range(e.target.value); go(); });
  $("#lview").addEventListener("click", e => { const b = e.target.closest("button"); if (b) { S.view = b.dataset.v; render(); } });
  $("#lcols")?.addEventListener("click", e => { const b = e.target.closest("button"); if (!b) return; S.cols = b.dataset.v; if (!cols().some(c => c.sort === S.sort)) { S.sort = "add"; S.dir = "desc"; } render(); });

  function clear(key, v) {
    if (key === "*") { Object.assign(S, structuredClone(RESET)); $$("#lib select").forEach(s => (s.value = "")); $("#lq").value = ""; $("#lfrom").value = $("#lto").value = ""; }
    else if (key === "add") { S.from = S.to = ""; $("#lfrom").value = $("#lto").value = ""; }
    else if (Array.isArray(S[key])) S[key] = v != null ? S[key].filter(x => x !== v) : [];
    else { S[key] = RESET[key]; const ctlId = { q: "lq", src: "lsrc", ev: "lev", nov: "lnov", kind: "lkind", cl: "lcl" }[key]; if (ctlId) $("#" + ctlId).value = ""; }
    idSet = new Set(S.ids);
    go();
  }
  host.addEventListener("click", e => {
    const c = e.target.closest("[data-clear]"); if (c) { clear(c.dataset.clear, c.dataset.v); return; }
    const fl = e.target.closest(".fl"); if (!fl) return;
    const k = fl.dataset.f, v = fl.dataset.v;
    if (Array.isArray(S[k])) S[k] = S[k].includes(v) ? S[k].filter(x => x !== v) : [...S[k], v];
    else S[k] = (S[k] || "").toLowerCase() === v.toLowerCase() ? "" : v;
    go();
  });

  // Brushing: press on a bar, drag across neighbours, release to filter to that span. A plain click selects one bar
  // (or clears it if it was the whole selection). Keyboard: Enter/Space selects; Shift extends from the last bar.
  const BINS = { y: YEAR_BINS, cit: CIT_BINS, pc: PC_BINS };
  let brush = null, anchor = {};
  const setRange = (key, a, b) => {
    const [i, j] = [Math.min(a, b), Math.max(a, b)], bins = BINS[key];
    const lo = bins[i][0], hi = bins[j][1];
    const cur = S[key];
    S[key] = cur && i === j && cur.lo === (lo || null) && cur.hi === hi ? null : { lo: lo || null, hi };
    if (S[key] && S[key].lo == null && S[key].hi == null) S[key] = null;
    anchor[key] = a; go();
  };
  const preview = (box, a, b) => $$(".fb", box).forEach(x => x.classList.toggle("brushing", +x.dataset.i >= Math.min(a, b) && +x.dataset.i <= Math.max(a, b)));
  host.addEventListener("pointerdown", e => {
    const fb = e.target.closest(".fb"); if (!fb || e.button) return;
    const box = fb.parentElement; e.preventDefault();
    brush = { key: box.dataset.f, box, a: +fb.dataset.i, b: +fb.dataset.i, id: e.pointerId };
    box.setPointerCapture(e.pointerId); preview(box, brush.a, brush.b);
  });
  host.addEventListener("pointermove", e => {
    if (!brush || e.pointerId !== brush.id) return;
    const fb = document.elementFromPoint(e.clientX, e.clientY)?.closest(".fb");
    if (fb && fb.parentElement === brush.box && +fb.dataset.i !== brush.b) { brush.b = +fb.dataset.i; preview(brush.box, brush.a, brush.b); }
  });
  const endBrush = e => { if (!brush || e.pointerId !== brush.id) return; const b = brush; brush = null; if (e.type === "pointerup") setRange(b.key, b.a, b.b); else preview(b.box, -1, -1); };
  host.addEventListener("pointerup", endBrush); host.addEventListener("pointercancel", endBrush);
  host.addEventListener("click", e => {  // keyboard activation only (pointer clicks are handled by the brush)
    const fb = e.target.closest(".fb"); if (!fb || e.detail) return;
    const key = fb.parentElement.dataset.f, i = +fb.dataset.i;
    setRange(key, e.shiftKey && anchor[key] != null ? anchor[key] : i, i);
  });

  $("#lout").addEventListener("click", e => {
    const th = e.target.closest("th[data-k]"); if (!th) return;
    const k = th.dataset.k;
    S.dir = S.sort === k ? (S.dir === "asc" ? "desc" : "asc") : (["t", "tp", "src", "ven"].includes(k) ? "asc" : "desc");
    S.sort = k; render();
  });
  $("#lout").addEventListener("keydown", e => { if ((e.key === "Enter" || e.key === " ") && e.target.matches("th[data-k]")) { e.preventDefault(); e.target.click(); } });
  $("#lpager").addEventListener("click", e => { const b = e.target.closest("[data-p]"); if (b) { S.page = +b.dataset.p; render(); host.scrollIntoView({ behavior: "smooth" }); } });

  // ── exports: every row matching the filters, not just this page ──
  $("#lcsv").addEventListener("click", () => {
    const head = ["id", "title", "topic", "source", "authors", "published", "added", "evidence", "evidence_type", "novelty", "links", "distance", "pagerank", "value", "theme",
      "status", "venue", "publication_year", "cited_by", "fwci", "citation_percentile", "open_access", "field", "institutions", "openalex", "arxiv_id", "doi", "url", "summary", "concepts"];
    const q = v => { let t = String(v ?? ""); if (/^[=+\-@\t\r]/.test(t)) t = "'" + t; return `"${t.replace(/"/g, '""')}"`; };  // defuse spreadsheet formulas
    const rows = current.map(r => [r.id, r.t, tname[r.tp], r.src, r.au.join("; "), r.pub, r.add, r.ev, r.et, r.nov, r.l, r.d, r.pr, r.v, D.clusters[r.cl] || "",
      r.st, r.ven, r.yr, r.st ? r.cit : "", r.fw, r.pc, r.oa, r.fld, (r.ins || []).join("; "), r.oal, r.ax, r.doi, location.origin + r.u, r.s, r.c.join("; ")].map(q).join(","));
    CE.download("discover-library.csv", [head.join(","), ...rows].join("\n"), "text/csv");
  });
  $("#lbib").addEventListener("click", () => CE.download("discover-library.bib", current.map(bib).join("\n\n"), "application/x-bibtex"));
  const bt = s => String(s).replace(/[{}\\]/g, "");
  function bib(r) {
    const year = r.yr || (r.pub || r.add).slice(0, 4), last = (r.au[0] || r.src).split(" ").pop().replace(/[^A-Za-z]/g, "").toLowerCase();
    const key = last + year + (r.t.split(/\s+/)[0] || "").toLowerCase().replace(/[^a-z]/g, "");
    const pubd = r.st === "published" && r.ven, conf = r.vt === "conference";
    const L = [`@${pubd ? (conf ? "inproceedings" : "article") : "misc"}{${key},`, `  title = {${bt(r.t)}},`];
    if (r.au.length) L.push(`  author = {${bt(r.au.join(" and "))}${r.nau > r.au.length ? " and others" : ""}},`);
    if (pubd) L.push(`  ${conf ? "booktitle" : "journal"} = {${bt(r.ven)}},`);
    L.push(`  year = {${year}},`);
    if (r.ax) L.push(`  eprint = {${r.ax}},`, "  archivePrefix = {arXiv},");
    if (r.doi) L.push(`  doi = {${bt(r.doi)}},`);
    L.push(`  note = {${r.st === "retracted" ? "RETRACTED. " : ""}Discover: ${location.origin + r.u}}`, "}");
    return L.join("\n");
  }
  addEventListener("ce:prefs", e => { if (["hidden", "perPage", "dates", "tz", "*"].includes(e.detail.key)) render(); });
  render();
})();
