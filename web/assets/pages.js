/* Small page scripts: topic & concept charts, sparklines, concept filter, saved list. */
(() => {
  const { esc, $, $$ } = CE;
  const json = id => { const el = document.getElementById(id); return el ? JSON.parse(el.textContent) : null; };
  const wk = (w, long) => long ? `Week ${w}` : w.replace(/^\d{4}-/, "");
  const cap = s => s ? s[0].toUpperCase() + s.slice(1) : s;

  // Sparklines: <div data-spark="1,2,3" style="--c:...">
  function sparks() {
    const T = CE.tokens();
    $$("[data-spark]").forEach(el => {
      const v = el.dataset.spark.split(",").map(Number);
      const c = getComputedStyle(el).getPropertyValue("--c").trim() || T.accent;
      el.innerHTML = window.Charts ? Charts.spark(v, c, el.tagName === "TD" ? 90 : 220, el.tagName === "TD" ? 20 : 28) : "";
    });
  }
  sparks(); addEventListener("ce:prefs", sparks);

  const td = json("tdata");
  if (td && window.Charts) {
    Charts.bars("#tw", { cats: td.weeks, catFmt: wk, series: [{ name: "Discoveries", color: T => T.topics[td.g % 12], values: td.counts }], height: 200 });
    Charts.hbars("#tev", { rows: ["strong", "moderate", "preliminary", "anecdotal"].map((s, i) => ({ label: cap(s), value: td.ev[3 - i], color: T => T.ord[3 - i] })), valueLabel: "Discoveries" });
    Charts.hbars("#tcc", { rows: td.concepts.slice(0, 12).map(([c, n]) => ({ label: c, value: n, href: `/concepts/${c.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "")}/` })), valueLabel: "Discoveries" });
    Charts.hbars("#tsrc", { rows: td.sources.map(([c, n]) => ({ label: c, value: n })), valueLabel: "Discoveries" });
  }
  const cd = json("cdata");
  if (cd && window.Charts) Charts.bars("#cw", { cats: cd.weeks, catFmt: wk, series: [{ name: "Discoveries", color: T => T.accent, values: cd.counts }], height: 180 });

  const cf = $("#cfilter");
  if (cf) {   // the 100 most frequent concepts show until a filter, a sort or "Show all" reaches the rest
    const crows = $$("#ctable tbody tr"), call = document.getElementById("call");
    let full = false;
    const show = () => { const q = cf.value.trim().toLowerCase();
      crows.forEach(r => (r.hidden = q ? !r.cells[0].textContent.toLowerCase().includes(q) : !full && r.hasAttribute("data-x")));
      if (call) call.hidden = full || !!q; };
    cf.addEventListener("input", show);
    call?.addEventListener("click", () => { full = true; show(); });
    document.querySelector("#ctable thead")?.addEventListener("click", () => { full = true; show(); });
    show();
  }

  // Saved page
  const sl = $("#savedList");
  if (sl) {
    let rows = [], tops = {};
    const render = () => {
      const s = CE.saved(), ids = Object.keys(s).sort((a, b) => s[b].localeCompare(s[a]));
      const by = Object.fromEntries(rows.map(r => [r.id, r]));
      const list = ids.map(i => by[i]).filter(Boolean);
      sl.innerHTML = list.length ? list.map(r => `<article class="card" data-read-id="${r.id}"><div class="head"><span class="chip" style="--c:var(--t${(tops[r.tp]?.g || 0) % 12})">${esc(tops[r.tp]?.name || r.tp)}</span>
        <span class="xs muted">saved <time datetime="${s[r.id]}"></time></span><button class="star" data-id="${r.id}" aria-pressed="true">★</button></div>
        <h3><a href="${r.u}">${esc(r.t)}</a></h3><p>${esc(r.s)}</p><div class="meta"><span>${esc(r.src)}</span>${r.au.length ? `<span>${esc(r.au.slice(0, 2).join(", "))}</span>` : ""}</div></article>`).join("")
        : `<p class="muted">Nothing saved yet. Use the ☆ on any discovery to keep it here.</p>`;
      CE.formatDates(sl); CE.syncStars(sl);
      return list;
    };
    fetch("/library.json").then(r => r.json()).then(D => {
      rows = D.rows; tops = Object.fromEntries(D.topics.map(t => [t.id, t]));
      render();
      document.addEventListener("click", e => { if (e.target.closest(".star")) setTimeout(render, 0); });
      $("#savedCsv").onclick = () => {
        const q = v => { let t = String(v ?? ""); if (/^[=+\-@\t\r]/.test(t)) t = "'" + t; return `"${t.replace(/"/g, '""')}"`; };  // defuse spreadsheet formulas
        CE.download("discover-saved.csv", ["title,topic,source,authors,published,url,summary", ...render().map(r => [r.t, tops[r.tp]?.name, r.src, r.au.join("; "), r.pub, location.origin + r.u, r.s].map(q).join(","))].join("\n"), "text/csv");
      };
      $("#savedBib").onclick = () => CE.download("discover-saved.bib", render().map(r => {
        const y = (r.pub || r.add).slice(0, 4), k = ((r.au[0] || r.src).split(" ").pop() + y).replace(/[^A-Za-z0-9]/g, "").toLowerCase();
        return [`@misc{${k},`, `  title = {${r.t}},`, r.au.length ? `  author = {${r.au.join(" and ")}},` : "", `  year = {${y}},`, r.ax ? `  eprint = {${r.ax}},\n  archivePrefix = {arXiv},` : "", r.doi ? `  doi = {${r.doi}},` : "", `  note = {Discover: ${location.origin + r.u}}`, "}"].filter(Boolean).join("\n");
      }).join("\n\n"), "application/x-bibtex");
    });
  }
})();

/* People: country codes shown as names in the reader's language, and the filter on the full list. */
(() => {
  let dn = null;
  try { dn = new Intl.DisplayNames([navigator.language || "en"], { type: "region" }); } catch {}
  if (dn) document.querySelectorAll(".cc[data-cc]").forEach(s => { try { const n = dn.of(s.dataset.cc); if (n) { s.textContent = n; s.title = s.dataset.cc; } } catch {} });
  const f = document.getElementById("pfind"), rows = document.querySelectorAll("#ptable tbody tr"), all = document.getElementById("pall");
  if (!f) return;
  let full = false;   // the first 60 people show until a filter or "Show all" reaches the rest
  const show = () => {
    const q = f.value.trim().toLowerCase();
    rows.forEach(r => { r.hidden = q ? !r.dataset.q.includes(q) : !full && r.hasAttribute("data-x"); });
    if (all) all.hidden = full || !!q;
  };
  f.addEventListener("input", show);
  all?.addEventListener("click", () => { full = true; show(); });
  document.querySelector("#ptable thead")?.addEventListener("click", () => { full = true; show(); });   // a sort reaches everyone
  show();
})();
