/* Explore: start from any concept, technique, field, question, territory or discovery and walk the connections.
   The place you are is in the address (#e=kind:key), so back and forward work and a place can be shared. The path you
   walked is kept for this visit (sessionStorage "ce.explore"); its discoveries can be saved as a trail ("ce.trail").
   Nothing is sent anywhere. */
(() => {
  const app = document.getElementById("explore");
  if (!app) return;
  const PKEY = "ce.explore", TKEY = "ce.trail";
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const toast = m => window.CE?.toast ? CE.toast(m) : null;
  const clip = (s, n) => (s = String(s || "")).length > n ? s.slice(0, n - 1).trimEnd() + "…" : s;
  const KIND = { d: "Discovery", c: "Concept", k: "Technique", f: "Field", q: "Question", t: "Territory" };
  const REL = { extends: "extends", supports: "supports", contradicts: "in tension with", applies: "applies", analogy: "an analogy to", context: "context for" };
  let D, TERM = new Map(), TI = new Map(), ENT = [];

  const loadPath = () => { try { return JSON.parse(sessionStorage.getItem(PKEY) || "[]"); } catch { return []; } };
  const savePath = p => { try { sessionStorage.setItem(PKEY, JSON.stringify(p.slice(-40))); } catch {} };
  const href = e => "#e=" + encodeURIComponent(e);
  const current = () => { const m = location.hash.match(/^#e=(.+)$/); return m ? decodeURIComponent(m[1]) : null; };

  // ── the data, indexed ──
  function index(d) {
    D = d;
    d.terms.forEach(([kind, name], i) => { TI.set(`${kind}:${name}`, i); TERM.set(i, []); });
    for (const [id, it] of Object.entries(d.items)) for (const i of [...it.c, ...it.k, ...it.f]) TERM.get(i).push(id);
    ENT = [
      ...Object.entries(d.items).map(([id, it]) => ({ e: `d:${id}`, l: it.t, k: "d" })),
      ...d.terms.map(([kind, name], i) => ({ e: `${kind}:${name}`, l: name, k: kind, n: TERM.get(i).length })),
      ...Object.entries(d.questions).map(([id, q]) => ({ e: `q:${id}`, l: q.t, k: "q" })),
      ...Object.entries(d.topics).map(([id, t]) => ({ e: `t:${id}`, l: t.n, k: "t" })),
    ];
  }
  const tcol = p => `var(--t${D.topics[p]?.c ?? 8})`;
  const tname = p => D.topics[p]?.n || p;
  const kindOf = e => e.slice(0, 1), keyOf = e => e.slice(2);
  const exists = e => {
    const k = kindOf(e), key = keyOf(e);
    return k === "d" ? !!D.items[key] : k === "q" ? !!D.questions[key] : k === "t" ? !!D.topics[key] : TI.has(e);
  };
  const label = e => {
    const k = kindOf(e), key = keyOf(e);
    return k === "d" ? D.items[key].t : k === "q" ? D.questions[key].t : k === "t" ? tname(key) : key;
  };
  const termItems = e => TERM.get(TI.get(e)) || [];
  // The territory an entity belongs to: a discovery's or question's own, a term's most common.
  function home(e) {
    const k = kindOf(e), key = keyOf(e);
    if (k === "d") return D.items[key].p;
    if (k === "t") return key;
    if (k === "q") return D.questions[key].p || most(D.questions[key].e.map(i => D.items[i]?.p));
    return most(termItems(e).map(i => D.items[i].p));
  }
  function most(xs) {
    const n = new Map();
    xs.filter(Boolean).forEach(x => n.set(x, (n.get(x) || 0) + 1));
    return [...n].sort((a, b) => b[1] - a[1])[0]?.[0] || null;
  }
  const byDate = ids => [...new Set(ids)].filter(i => D.items[i]).sort((a, b) => (D.items[b].d || "").localeCompare(D.items[a].d || ""));

  // ── what is next to an entity: groups for the list, nodes for the graph ──
  function around(e) {
    const k = kindOf(e), key = keyOf(e), G = [];
    const disc = (id, why, edge) => ({ e: `d:${id}`, why, edge });
    if (k === "d") {
      const it = D.items[key];
      G.push({ h: "Confirmed links", note: "Relationships two model families agreed on, or a person confirmed.",
               rows: it.l.filter(([o]) => D.items[o]).map(([o, r]) => disc(o, REL[r] || r, "link")) });
      const shared = [...it.c, ...it.k, ...it.f].map(i => ({ i, n: TERM.get(i).length - 1 })).filter(x => x.n > 0).sort((a, b) => b.n - a.n);
      G.push({ h: "Ideas it shares", note: "Concepts, techniques and fields this discovery names that other discoveries name too.",
               rows: shared.map(({ i, n }) => ({ e: `${D.terms[i][0]}:${D.terms[i][1]}`, why: `${n} other discover${n === 1 ? "y" : "ies"}`, edge: "share" })) });
      G.push({ h: "Questions it bears on", rows: it.q.filter(q => D.questions[q]).map(q => ({ e: `q:${q}`, why: D.questions[q].s, edge: "share" })) });
      G.push({ h: "Closest in other territories", note: "Nearest by meaning in each other territory: a place to look, not a claim that a link exists.",
               rows: it.x.filter(o => D.items[o]).map(o => disc(o, "close in meaning", "near")) });
      G.push({ h: "Close in meaning", rows: it.n.filter(o => D.items[o] && !it.x.includes(o)).map(o => disc(o, "close in meaning", "near")) });
    } else if (k === "q") {
      const q = D.questions[key];
      G.push({ h: "Evidence", note: "Discoveries weighed against this question.", rows: byDate(q.e).map(i => disc(i, "evidence", "link")) });
      G.push({ h: "Sparked by", rows: byDate(q.b.filter(i => !q.e.includes(i))).map(i => disc(i, "sparked it", "share")) });
      const n = new Map();
      [...q.e, ...q.b].forEach(i => { const it = D.items[i]; if (it) [...it.c, ...it.k, ...it.f].forEach(t => n.set(t, (n.get(t) || 0) + 1)); });
      G.push({ h: "Ideas across its evidence", rows: [...n].filter(([, c]) => c > 1).sort((a, b) => b[1] - a[1]).slice(0, 10)
               .map(([i, c]) => ({ e: `${D.terms[i][0]}:${D.terms[i][1]}`, why: `in ${c} pieces of evidence`, edge: "share" })) });
    } else if (k === "t") {
      const ids = byDate(Object.keys(D.items).filter(i => D.items[i].p === key));
      const span = new Map();
      ids.forEach(i => { const it = D.items[i]; [...it.c, ...it.k, ...it.f].forEach(t => span.set(t, 1)); });
      const bridges = [...span.keys()].map(t => ({ t, o: new Set(TERM.get(t).map(i => D.items[i].p).filter(p => p !== key)).size }))
        .filter(x => x.o > 0).sort((a, b) => b.o - a.o || TERM.get(b.t).length - TERM.get(a.t).length).slice(0, 12);
      G.push({ h: "Ideas that lead out", note: "Terms named here and in other territories: the ways across.",
               rows: bridges.map(({ t, o }) => ({ e: `${D.terms[t][0]}:${D.terms[t][1]}`, why: `also in ${o} other territor${o === 1 ? "y" : "ies"}`, edge: "share" })) });
      G.push({ h: "Questions here", rows: Object.entries(D.questions).filter(([, q]) => q.p === key).slice(0, 8).map(([id, q]) => ({ e: `q:${id}`, why: q.s, edge: "share" })) });
      G.push({ h: "Latest discoveries", rows: ids.slice(0, 10).map(i => disc(i, D.items[i].d, "share")) });
    } else {
      const ids = byDate(termItems(e));
      const co = new Map();
      ids.forEach(i => { const it = D.items[i]; [...it.c, ...it.k, ...it.f].forEach(t => { if (t !== TI.get(e)) co.set(t, (co.get(t) || 0) + 1); }); });
      G.push({ h: "Discoveries that name it", rows: ids.map(i => disc(i, tname(D.items[i].p), "share")) });
      G.push({ h: "Often named with", rows: [...co].filter(([, c]) => c > 1).sort((a, b) => b[1] - a[1]).slice(0, 10)
               .map(([i, c]) => ({ e: `${D.terms[i][0]}:${D.terms[i][1]}`, why: `together ${c} times`, edge: "share" })) });
      const qs = new Set();
      ids.forEach(i => D.items[i].q.forEach(q => D.questions[q] && qs.add(q)));
      G.push({ h: "Questions it touches", rows: [...qs].slice(0, 8).map(q => ({ e: `q:${q}`, why: D.questions[q].s, edge: "share" })) });
    }
    return G.filter(g => g.rows.length);
  }

  // ── the radial graph: the focus in the middle, what is next to it on a ring ──
  const SHAPE = {
    d: (x, y, r) => `<circle cx="${x}" cy="${y}" r="${r}"/>`,
    c: (x, y, r) => `<path d="M${x} ${y - r * 1.25}L${x + r * 1.25} ${y}L${x} ${y + r * 1.25}L${x - r * 1.25} ${y}Z"/>`,
    k: (x, y, r) => `<rect x="${x - r}" y="${y - r}" width="${2 * r}" height="${2 * r}" rx="2"/>`,
    f: (x, y, r) => `<path d="M${x} ${y - r * 1.3}L${x + r * 1.2} ${y + r * .85}L${x - r * 1.2} ${y + r * .85}Z"/>`,
    q: (x, y, r) => { const p = [...Array(6)].map((_, i) => { const a = Math.PI / 6 + i * Math.PI / 3; return `${(x + r * 1.15 * Math.cos(a)).toFixed(1)} ${(y + r * 1.15 * Math.sin(a)).toFixed(1)}`; }); return `<path d="M${p.join("L")}Z"/>`; },
    t: (x, y, r) => `<circle cx="${x}" cy="${y}" r="${r * 1.3}"/>`,
  };
  const fillOf = e => kindOf(e) === "d" ? tcol(D.items[keyOf(e)].p) : kindOf(e) === "t" ? tcol(keyOf(e)) : "var(--surface)";
  function graph(e, groups, start) {
    const seen = new Set([e]), nodes = [];
    for (const g of groups) for (const r of g.rows) if (!seen.has(r.e) && nodes.length < 16) { seen.add(r.e); nodes.push(r); }
    if (!nodes.length) return "";
    // Narrow screens get a tighter drawing with shorter labels, so the text stays legible when it is scaled down.
    const narrow = app.clientWidth < 620, W = narrow ? 470 : 720, H = narrow ? 430 : 400, cx = W / 2, cy = H / 2;
    const R = Math.min(narrow ? 125 : 150, 70 + nodes.length * 7), L = narrow ? 15 : 26;
    const beyond = n => kindOf(n.e) === "d" && start && D.items[keyOf(n.e)].p !== start;
    const pts = nodes.map((n, i) => { const a = -Math.PI / 2 + i * 2 * Math.PI / nodes.length; return { ...n, a, x: cx + R * Math.cos(a), y: cy + R * Math.sin(a) }; });
    const line = p => `<line class="ex-e ex-${p.edge}" x1="${cx}" y1="${cy}" x2="${p.x.toFixed(1)}" y2="${p.y.toFixed(1)}"/>`;
    const node = p => {
      const k = kindOf(p.e), c = Math.cos(p.a), anchor = Math.abs(c) < .1 ? "middle" : c > 0 ? "start" : "end";
      const lx = p.x + (anchor === "middle" ? 0 : (c > 0 ? 13 : -13)), ly = p.y + (anchor === "middle" ? (Math.sin(p.a) > 0 ? 24 : -15) : 4);
      return `<a href="${href(p.e)}" tabindex="-1" class="ex-n ex-k${k}${beyond(p) ? " ex-out" : ""}"><title>${esc(KIND[k])}: ${esc(label(p.e))}${p.why ? ` (${esc(p.why)})` : ""}</title>`
        + (beyond(p) ? `<circle class="ex-ring" cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="11"/>` : "")
        + `<g style="fill:${fillOf(p.e)}">${SHAPE[k](+p.x.toFixed(1), +p.y.toFixed(1), 6.5)}</g>`
        + `<text x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" text-anchor="${anchor}">${esc(clip(label(p.e), L))}</text></a>`;
    };
    const k = kindOf(e);
    return `<svg class="ex-graph" viewBox="0 0 ${W} ${H}" aria-hidden="true" focusable="false">`
      + pts.map(line).join("") + pts.map(node).join("")
      + `<g class="ex-focus" style="fill:${fillOf(e)}">${SHAPE[k](cx, cy, 11)}</g>`
      + `<text class="ex-flabel" x="${cx}" y="${cy + 30}" text-anchor="middle">${esc(clip(label(e), narrow ? 22 : 34))}</text></svg>`;
  }
  const LEGEND = `<ul class="exlegend xs muted" aria-label="Key to the graph">`
    + `<li><svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.5" style="fill:var(--t0)"/></svg>Discovery, coloured by territory</li>`
    + ["c", "k", "f", "q"].map(k => `<li><svg viewBox="0 0 16 16" aria-hidden="true"><g class="ex-hollow">${SHAPE[k](8, 8, 5)}</g></svg>${KIND[k]}</li>`).join("")
    + `<li><svg viewBox="0 0 16 16" aria-hidden="true"><circle class="ex-ring" cx="8" cy="8" r="6.5"/><circle cx="8" cy="8" r="3.5" style="fill:var(--t8)"/></svg>Outside where you started</li>`
    + `<li><svg viewBox="0 0 22 16" aria-hidden="true"><line class="ex-e ex-link" x1="1" y1="8" x2="21" y2="8"/></svg>Confirmed link or evidence</li>`
    + `<li><svg viewBox="0 0 22 16" aria-hidden="true"><line class="ex-e ex-share" x1="1" y1="8" x2="21" y2="8"/></svg>Names, shares or bears on</li>`
    + `<li><svg viewBox="0 0 22 16" aria-hidden="true"><line class="ex-e ex-near" x1="1" y1="8" x2="21" y2="8"/></svg>Close in meaning only</li></ul>`;

  // ── the page ──
  function head(e) {
    const k = kindOf(e), key = keyOf(e);
    if (k === "d") {
      const it = D.items[key];
      return `<div class="kicker">Discovery · <a class="chip" style="--c:${tcol(it.p)}" href="${href("t:" + it.p)}">${esc(tname(it.p))}</a></div>`
        + `<h2>${esc(it.t)}</h2>${it.s ? `<p class="muted">${esc(it.s)}</p>` : ""}<p><a href="${esc(it.u)}">Read the discovery →</a></p>`;
    }
    if (k === "q") {
      const q = D.questions[key];
      return `<div class="kicker">Question · ${esc(q.s)}</div><h2>${esc(q.t)}</h2>`
        + `<p><a href="${esc(q.u)}">${q.u.startsWith("/investigations/") ? "Open the investigation →" : "On the Questions page →"}</a></p>`;
    }
    if (k === "t") {
      const n = Object.values(D.items).filter(it => it.p === key).length;
      return `<div class="kicker">Territory</div><h2><span class="exdot" style="background:${tcol(key)}"></span>${esc(tname(key))}</h2>`
        + `<p class="muted">${n} discover${n === 1 ? "y" : "ies"}. <a href="/topics/${encodeURIComponent(key)}/">The territory's page →</a></p>`;
    }
    const ids = termItems(e), tops = new Set(ids.map(i => D.items[i].p)), slug = D.terms[TI.get(e)][2];
    return `<div class="kicker">${KIND[k]}</div><h2>${esc(key)}</h2>`
      + `<p class="muted">Named by ${ids.length} discover${ids.length === 1 ? "y" : "ies"} in ${tops.size} territor${tops.size === 1 ? "y" : "ies"}.`
      + (slug ? ` <a href="/concepts/${esc(slug)}/">The concept's page →</a>` : "") + `</p>`;
  }
  function list(groups, start) {
    return groups.map(g => {
      const rows = g.rows.map(r => {
        const k = kindOf(r.e), out = k === "d" && start && D.items[keyOf(r.e)].p !== start;
        const dot = k === "d" ? `<span class="exdot" style="background:${tcol(D.items[keyOf(r.e)].p)}" title="${esc(tname(D.items[keyOf(r.e)].p))}"></span>` : `<span class="exkind">${KIND[k]}</span>`;
        return `<li${out ? ' class="out"' : ""}>${dot}<span><a href="${href(r.e)}">${esc(clip(label(r.e), 110))}</a>`
          + (r.why ? ` <span class="xs muted">${esc(r.why)}</span>` : "") + (out ? ` <span class="tag beyond">beyond ${esc(tname(start))}</span>` : "") + `</span></li>`;
      }).join("");
      return `<section class="exgroup"><h3>${esc(g.h)} <span class="muted">${g.rows.length}</span></h3>${g.note ? `<p class="xs muted">${esc(g.note)}</p>` : ""}<ul class="plain">${rows}</ul></section>`;
    }).join("");
  }
  function pathBar(path) {
    if (!path.length) return "";
    const start = home(path[0]);
    const ds = path.filter(e => kindOf(e) === "d");
    const tops = new Set(path.map(e => kindOf(e) === "d" ? D.items[keyOf(e)].p : kindOf(e) === "t" ? keyOf(e) : null).filter(Boolean));
    const out = ds.filter(e => D.items[keyOf(e)].p !== start).length;
    return `<nav class="expath" aria-label="Your path"><span class="kicker">Your path</span><ol>`
      + path.map((e, i) => `<li>${i === path.length - 1 ? `<b aria-current="location">${esc(clip(label(e), 40))}</b>` : `<a href="${href(e)}">${esc(clip(label(e), 40))}</a>`}</li>`).join("")
      + `</ol><p class="xs muted">${path.length} step${path.length === 1 ? "" : "s"}`
      + (tops.size ? `, through ${tops.size} territor${tops.size === 1 ? "y" : "ies"}` : "")
      + (start && ds.length ? `; ${out} of ${ds.length} discover${ds.length === 1 ? "y" : "ies"} outside ${esc(tname(start))}, where you started` : "")
      + (start && !ds.length ? `; you started in ${esc(tname(start))}` : "") + `.</p>`
      + `<p class="exacts"><button class="btn sm" data-a="save"${ds.length ? "" : " disabled"}>Save its discoveries as a trail</button> `
      + `<button class="linkish" data-a="new">Somewhere new</button> <button class="linkish muted" data-a="clear">Clear the path</button></p></nav>`;
  }
  function render() {
    let e = current(), path = loadPath().filter(exists);
    if (e && !exists(e)) e = null;
    if (e) {
      const at = path.lastIndexOf(e);
      path = at >= 0 ? path.slice(0, at + 1) : [...path, e];
      savePath(path);
    }
    if (!e) {
      app.innerHTML = (path.length ? pathBar(path) : "")
        + `<p class="muted">Pick a place to start above, search for anything, or <button class="linkish" data-a="new">go somewhere at random</button>.</p>`;
      return;
    }
    const start = home(path[0]), groups = around(e);
    app.innerHTML = pathBar(path) + `<div class="exgrid"><div class="exfocus">${head(e)}${list(groups, start)}`
      + (groups.length ? "" : `<p class="muted">Nothing is connected to this yet.</p>`) + `</div>`
      + `<figure class="exfig">${graph(e, groups, start)}<figcaption>${LEGEND}</figcaption></figure></div>`;
    document.title = `${label(e)} · Explore`;
  }

  // ── search ──
  const qbox = document.getElementById("exQ"), hits = document.getElementById("exHits");
  let sel = -1, found = [];
  function search(s) {
    s = s.trim().toLowerCase();
    if (s.length < 2) return [];
    const score = x => { const l = x.l.toLowerCase(), i = l.indexOf(s); return i < 0 ? -1 : (i === 0 ? 3 : /\W/.test(l[i - 1]) ? 2 : 1) + (x.k === "d" ? 0 : .5) + Math.min(x.n || 0, 20) / 40; };
    return ENT.map(x => [score(x), x]).filter(([v]) => v >= 0).sort((a, b) => b[0] - a[0]).slice(0, 10).map(([, x]) => x);
  }
  function showHits() {
    hits.hidden = !found.length;
    qbox.setAttribute("aria-expanded", String(!!found.length));
    hits.innerHTML = found.map((x, i) => `<li role="option" id="exh${i}" aria-selected="${i === sel}" data-e="${esc(x.e)}"><span class="exkind">${KIND[x.k]}</span>${esc(clip(x.l, 90))}`
      + (x.n ? ` <span class="xs muted">${x.n}</span>` : "") + `</li>`).join("");
    sel >= 0 ? qbox.setAttribute("aria-activedescendant", `exh${sel}`) : qbox.removeAttribute("aria-activedescendant");
  }
  const go = e => { location.hash = href(e).slice(1); found = []; sel = -1; showHits(); qbox.value = ""; app.scrollIntoView({ block: "start", behavior: "smooth" }); };

  function somewhereNew() {
    const been = new Set(loadPath().map(e => kindOf(e) === "d" ? D.items[keyOf(e)]?.p : kindOf(e) === "t" ? keyOf(e) : null));
    const pool = Object.keys(D.items).filter(i => !been.has(D.items[i].p));
    const ids = pool.length ? pool : Object.keys(D.items);
    if (ids.length) go(`d:${ids[Math.floor(Math.random() * ids.length)]}`);
  }
  function saveTrail() {
    const ds = [...new Set(loadPath().filter(e => kindOf(e) === "d").map(keyOf))];
    if (!ds.length) return;
    let s;
    try { s = { log: [], trails: [], active: null, ...JSON.parse(localStorage.getItem(TKEY) || "{}") }; } catch { s = { log: [], trails: [], active: null }; }
    const first = label(loadPath()[0]);
    const t = { id: "t" + Date.now().toString(36) + Math.random().toString(36).slice(2, 5), name: `Explored from “${clip(first, 48)}”`, created: new Date().toISOString(), steps: ds };
    s.trails.unshift(t); s.active = t.id;
    try { localStorage.setItem(TKEY, JSON.stringify(s)); toast(`Saved as a trail of ${ds.length}. Find it in Your trail.`); } catch { toast("This browser would not save it"); }
  }

  function starts() {
    const box = document.getElementById("exStarts");
    if (!box || !D.starts?.length) return;
    box.innerHTML = `<h2 class="kicker">Places to start</h2><ul class="plain exstartlist">` + D.starts.filter(s => exists(s.e)).map(s =>
      `<li><a class="exstart" href="${href(s.e)}"><span class="kicker">${esc(s.k)}</span><b>${esc(clip(s.t, 90))}</b><span class="xs muted">${esc(s.why)}</span></a></li>`).join("") + `</ul>`;
  }

  app.addEventListener("click", ev => {
    const a = ev.target.closest("[data-a]")?.dataset.a;
    if (!a) return;
    if (a === "save") saveTrail();
    else if (a === "new") somewhereNew();
    else if (a === "clear") { savePath([]); history.replaceState(null, "", location.pathname); render(); }
  });
  qbox?.addEventListener("input", () => { found = search(qbox.value); sel = found.length ? 0 : -1; showHits(); });
  qbox?.addEventListener("keydown", ev => {
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") { if (!found.length) return; ev.preventDefault(); sel = (sel + (ev.key === "ArrowDown" ? 1 : -1) + found.length) % found.length; showHits(); }
    else if (ev.key === "Enter" && sel >= 0) { ev.preventDefault(); go(found[sel].e); }
    else if (ev.key === "Escape") { found = []; sel = -1; showHits(); }
  });
  hits?.addEventListener("mousedown", ev => { const li = ev.target.closest("[data-e]"); if (li) { ev.preventDefault(); go(li.dataset.e); } });
  qbox?.addEventListener("blur", () => setTimeout(() => { found = []; showHits(); }, 120));
  addEventListener("hashchange", render);

  fetch("/explore.json").then(r => r.json()).then(d => { index(d); starts(); render(); })
    .catch(() => { app.innerHTML = `<p class="muted">The explorer's data could not be loaded.</p>`; });
})();
