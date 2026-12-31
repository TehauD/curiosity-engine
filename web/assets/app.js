/* Discover · shared client: preferences, theme, palette, saved items, tables, citations. */
(() => {
  const KEY = "ce.prefs", SAVED = "ce.saved", READ = "ce.read";
  const DEFAULTS = {
    theme: "light", size: "m", width: "normal", font: "sans", density: "comfortable", contrast: false, motion: "system",
    dates: "absolute", tz: "local", home: "map", hidden: [], newtab: false, markRead: true,
    bloom: true, particles: true, labels: "hubs", orbit: true, nodeScale: 1, perPage: 50,
  };
  const load = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } };
  const store = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} };
  const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const root = document.documentElement;
  let prefs = { ...DEFAULTS, ...load(KEY, {}) };
  const mq = matchMedia("(prefers-color-scheme: dark)");

  function resolvedTheme() { return prefs.theme === "system" ? (mq.matches ? "dark" : "light") : prefs.theme; }
  function apply() {
    root.dataset.theme = resolvedTheme();
    root.dataset.size = prefs.size; root.dataset.width = prefs.width; root.dataset.font = prefs.font; root.dataset.density = prefs.density;
    prefs.contrast ? (root.dataset.contrast = "high") : delete root.dataset.contrast;
    prefs.motion === "system" ? delete root.dataset.motion : (root.dataset.motion = prefs.motion);
    let st = $("#ce-hidden");
    if (!st) { st = document.createElement("style"); st.id = "ce-hidden"; document.head.appendChild(st); }
    st.textContent = (prefs.hidden || []).map(t => `[data-topic="${CSS.escape(t)}"]:not(.keep)`).join(",") + (prefs.hidden?.length ? "{display:none!important}" : "");
    $$("meta[name=theme-color]").forEach(m => m.content = getComputedStyle(root).getPropertyValue("--bg").trim() || "#f6f7f9");
    const tb = $("#themeBtn");
    if (tb) tb.innerHTML = resolvedTheme() === "dark" ? ICON.sun : ICON.moon, tb.title = `Switch to ${resolvedTheme() === "dark" ? "light" : "dark"} theme (t)`;
  }
  function set(k, v) {
    prefs = { ...prefs, [k]: v };
    store(KEY, prefs);
    apply();
    formatDates();
    syncControls();
    dispatchEvent(new CustomEvent("ce:prefs", { detail: { key: k, prefs } }));
  }
  mq.addEventListener?.("change", () => { if (prefs.theme === "system") { apply(); dispatchEvent(new CustomEvent("ce:prefs", { detail: { key: "theme", prefs } })); } });

  // Colours are tokens in CSS; charts read them here so they follow the theme.
  function tokens() {
    const cs = getComputedStyle(root), v = n => cs.getPropertyValue(n).trim();
    return {
      theme: resolvedTheme(), bg: v("--bg"), surface: v("--surface"), surface2: v("--surface-2"), ink: v("--ink"), ink2: v("--ink-2"), ink3: v("--ink-3"),
      line: v("--line"), line2: v("--line-2"), grid: v("--grid"), axis: v("--axis"), accent: v("--accent"), gold: v("--gold"), goldMark: v("--gold-mark"),
      good: v("--good"), bad: v("--bad"), mapbg: v("--map-bg"),
      topics: [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11].map(i => v(`--t${i}`)),
      seq: [0, 1, 2, 3, 4, 5, 6, 7, 8].map(i => v(`--q${i}`)),
      ord: [0, 1, 2, 3].map(i => v(`--o${i}`)),
      rel: { agree: v("--r-agree"), tension: v("--r-tension"), cross: v("--r-cross"), context: v("--r-context"), evidence: v("--r-evidence") },
    };
  }
  // Relation vocabulary → family colour + line style (secondary encoding).
  const REL = {
    extends: { fam: "agree", dash: "", label: "extends" }, supports: { fam: "agree", dash: "dot", label: "supports" },
    contradicts: { fam: "tension", dash: "dash", label: "in tension" }, applies: { fam: "cross", dash: "", label: "applies" },
    analogy: { fam: "cross", dash: "dot", label: "analogy" }, context: { fam: "context", dash: "", label: "context" },
  };
  const relColor = (r, T = tokens()) => T.rel[REL[r]?.fam || "context"];

  // Dialog close buttons and the settings form (no inline handlers, so the CSP can forbid them).
  document.addEventListener("click", e => { const b = e.target.closest("dialog [data-close]"); if (b) b.closest("dialog").close(); });
  document.addEventListener("submit", e => { if (e.target.matches("form.settings")) e.preventDefault(); });

  // ── icons ──
  const ICON = {
    moon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>',
    sun: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>',
  };

  // ── dates ──
  const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  function fmtDate(iso, kind = "date") {
    if (!iso) return "";
    const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(iso);
    const d = new Date(dateOnly ? iso + "T12:00:00Z" : iso);
    if (isNaN(d)) return iso;
    if (prefs.dates === "relative") {
      const s = (Date.now() - d) / 1000, a = Math.abs(s);
      const r = a < 90 ? "just now" : a < 5400 ? `${Math.round(a / 60)} min` : a < 129600 ? `${Math.round(a / 3600)} h` : a < 5184000 ? `${Math.round(a / 86400)} days` : null;
      if (r) return r === "just now" ? r : s >= 0 ? `${r} ago` : `in ${r}`;
    }
    const utc = prefs.tz === "utc" || dateOnly;
    const g = k => utc ? d[`getUTC${k}`]() : d[`get${k}`]();
    let out = `${g("Date")} ${MON[g("Month")]} ${g("FullYear")}`;
    if (kind === "datetime" && !dateOnly) out += ` · ${String(g("Hours")).padStart(2, "0")}:${String(g("Minutes")).padStart(2, "0")}${utc ? " UTC" : ""}`;
    return out;
  }
  function formatDates(r = document) { $$("time[datetime]", r).forEach(t => { t.textContent = fmtDate(t.getAttribute("datetime"), t.dataset.f || "date"); }); }

  // ── schedule: when is the next run? ──
  // The schedule comes from the workflow's cron (UTC). Typical start delay and duration come from past runs.
  const two = n => String(n).padStart(2, "0");
  function clock(d) {
    const utc = prefs.tz === "utc", g = k => utc ? d[`getUTC${k}`]() : d[`get${k}`]();
    const day = x => utc ? x.toISOString().slice(0, 10) : x.toDateString();
    const now = new Date(), tom = new Date(now.getTime() + 864e5);
    const pre = day(d) === day(now) ? "" : day(d) === day(tom) ? "tomorrow " : `${g("Date")} ${MON[g("Month")]} `;
    return `${pre}${two(g("Hours"))}:${two(g("Minutes"))}${utc ? " UTC" : ""}`;
  }
  function span(ms) {
    const m = Math.max(0, Math.round(ms / 6e4));
    return m < 1 ? "under a minute" : m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}`;
  }
  function schedule() {
    let S;
    try { S = JSON.parse(document.getElementById("sched")?.textContent || "null"); } catch { S = null; }
    if (!S) return null;
    const now = new Date(), last = S.last ? new Date(S.last) : null;
    const delay = (S.delay ?? 10) * 6e4, dur = (S.secs ?? 1800) * 1e3, deploy = 4 * 6e4;
    if (!S.sched?.hours) return { S, now, last, delay, dur, deploy };
    const slots = [], base = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate(), now.getUTCHours());
    for (let h = -30; h <= 50; h++) {
      const t = base + h * 36e5;
      if (S.sched.hours.includes(new Date(t).getUTCHours())) for (const m of S.sched.minutes) slots.push(new Date(t + m * 6e4));
    }
    slots.sort((a, b) => a - b);
    const next = slots.find(s => s > now), prev = slots.filter(s => s <= now).pop();
    // The site only changes when a run commits, so a passed slot newer than the last recorded run is either running or late.
    const pending = prev && (!last || last < prev) ? prev : null;
    const running = !!pending && now - pending < delay + dur + deploy + 40 * 6e4;
    const isFull = d => !S.sched.full || S.sched.full.includes(d.getUTCHours());
    return { S, now, last, delay, dur, deploy, slots, next, prev, pending, running, overdue: !!pending && !running, isFull,
      start: next && new Date(+next + delay), appear: next && new Date(+next + delay + dur + deploy) };
  }
  function nextRunText(x = schedule()) {
    if (!x?.next) return "";
    if (x.running) return `run in progress (scheduled ${clock(x.pending)})`;
    const kind = x.S.sched.full ? (x.isFull(x.next) ? "full " : "light ") : "";
    return `next ${kind}run ≈ ${clock(x.start)}, in ${span(x.start - x.now)}`;
  }
  function paintNextRun() {
    const x = schedule(), t = nextRunText(x);
    $$("[data-nextrun]").forEach(el => { el.innerHTML = t ? `<a href="/runs/#next">${esc(t)}</a>` : ""; el.classList.toggle("live", !!x?.running); });
  }

  // ── saved & read ──
  const saved = () => load(SAVED, {}), readMap = () => load(READ, {});
  function toggleSave(id) {
    const s = saved();
    s[id] ? delete s[id] : (s[id] = new Date().toISOString());
    store(SAVED, s);
    syncStars();
    toast(s[id] ? "Saved to your reading list" : "Removed from saved");
  }
  function syncStars(r = document) {
    const s = saved(), rd = readMap();
    $$(".star[data-id]", r).forEach(b => { const on = !!s[b.dataset.id]; b.setAttribute("aria-pressed", on); b.textContent = on ? "★" : "☆"; b.title = on ? "Saved · click to remove" : "Save for later"; });
    $$("[data-read-id]", r).forEach(el => el.classList.toggle("read", !!rd[el.dataset.readId]));
    const c = $("#savedCount"); if (c) c.textContent = Object.keys(s).length || "";
  }
  document.addEventListener("click", e => {
    const b = e.target.closest(".star[data-id]");
    if (b) { e.preventDefault(); toggleSave(b.dataset.id); }
  });

  // ── toast ──
  let toastT;
  function toast(msg) {
    let t = $("#toast");
    if (!t) { t = document.createElement("div"); t.id = "toast"; t.className = "toast"; t.setAttribute("role", "status"); document.body.appendChild(t); }
    t.textContent = msg; t.hidden = false;
    clearTimeout(toastT); toastT = setTimeout(() => (t.hidden = true), 2200);
  }
  async function copy(text, what = "Copied") {
    try { await navigator.clipboard.writeText(text); toast(what); }
    catch { const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove(); toast(what); }
  }
  function download(name, text, type = "text/plain") {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type })); a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }

  // ── quick settings popover & generic controls ──
  const SEGS = {
    theme: [["light", "Light"], ["dark", "Dark"], ["system", "Auto"]],
    size: [["s", "S"], ["m", "M"], ["l", "L"], ["xl", "XL"]],
    width: [["normal", "Normal"], ["wide", "Wide"]],
    density: [["comfortable", "Comfortable"], ["compact", "Compact"]],
  };
  const seg = (k, opts) => `<div class="seg" role="group" data-pref="${k}">${opts.map(([v, l]) => `<button type="button" data-v="${v}">${l}</button>`).join("")}</div>`;
  function buildPop() {
    const pop = $("#prefsPop");
    if (!pop) return;
    pop.innerHTML = `<h4>Display</h4>
      <div class="row"><span>Theme</span>${seg("theme", SEGS.theme)}</div>
      <div class="row"><span>Text size</span>${seg("size", SEGS.size)}</div>
      <div class="row"><span>Width</span>${seg("width", SEGS.width)}</div>
      <div class="row"><span>Density</span>${seg("density", SEGS.density)}</div>
      <div class="row"><label class="switch"><input type="checkbox" data-pref="contrast"> High contrast</label></div>
      <p style="margin:.8rem 0 0"><a href="/settings/">All settings →</a></p>`;
  }
  function syncControls(r = document) {
    $$("[data-pref]", r).forEach(el => {
      const k = el.dataset.pref, v = prefs[k];
      if (el.classList.contains("seg")) $$("button", el).forEach(b => b.setAttribute("aria-pressed", String(b.dataset.v) === String(v)));
      else if (el.type === "checkbox" && el.dataset.topic) el.checked = !(prefs.hidden || []).includes(el.dataset.topic);
      else if (el.type === "checkbox") el.checked = !!v;
      else if (el.tagName === "SELECT" || el.type === "range") el.value = v;
    });
  }
  document.addEventListener("click", e => {
    const b = e.target.closest(".seg[data-pref] button");
    if (b) {
      const k = b.closest(".seg").dataset.pref, raw = b.dataset.v;
      set(k, raw === "true" ? true : raw === "false" ? false : isNaN(+raw) || raw === "" ? raw : +raw);
    }
  });
  document.addEventListener("change", e => {
    const el = e.target.closest("[data-pref]");
    if (!el || el.classList.contains("seg")) return;
    const k = el.dataset.pref;
    if (el.dataset.topic) {
      const h = new Set(prefs.hidden || []);
      el.checked ? h.delete(el.dataset.topic) : h.add(el.dataset.topic);
      set("hidden", [...h]);
    } else if (el.type === "checkbox") set(k, el.checked);
    else if (el.type === "range") set(k, +el.value);
    else set(k, isNaN(+el.value) || el.value === "" ? el.value : +el.value);
  });

  // ── command palette ──
  let IDX = null, sel = 0, hits = [];
  async function index() {
    if (IDX) return IDX;
    const r = await fetch("/search.json"); IDX = await r.json();
    IDX.forEach(x => (x._h = `${x.t} ${x.s || ""} ${(x.c || []).join(" ")} ${(x.a || []).join(" ")}`.toLowerCase()));
    return IDX;
  }
  function score(x, terms) {
    let s = 0;
    for (const t of terms) {
      if (!x._h.includes(t)) return 0;
      s += x.t.toLowerCase().includes(t) ? 3 : 1;
      if ((x.c || []).some(c => c === t)) s += 2;
    }
    return s + (x.k === "page" ? 1 : 0);
  }
  function hl(text, terms) {
    const ts = terms.filter(t => t.length > 1).map(t => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    if (!ts.length) return esc(text);
    return String(text ?? "").split(new RegExp(`(${ts.join("|")})`, "ig")).map((p, i) => i % 2 ? `<mark>${esc(p)}</mark>` : esc(p)).join("");
  }
  function searchIdx(q, n = 30) {
    const terms = q.toLowerCase().split(/\s+/).filter(Boolean);
    if (!terms.length) return IDX.filter(x => x.k === "page").slice(0, n);
    return IDX.map(x => [score(x, terms), x]).filter(a => a[0]).sort((a, b) => b[0] - a[0]).slice(0, n).map(a => a[1]);
  }
  function renderPalette() {
    const q = $("#palQ").value, terms = q.toLowerCase().split(/\s+/).filter(Boolean);
    hits = searchIdx(q, 30);
    sel = Math.min(sel, Math.max(0, hits.length - 1));
    $("#palList").innerHTML = hits.map((x, i) => `<li><a href="${x.u}" class="${i === sel ? "sel" : ""}"><span class="k">${esc(x.k)}</span>${hl(x.t, terms)}${x.s ? `<span class="s">${hl(x.s.slice(0, 160), terms)}</span>` : ""}</a></li>`).join("")
      || `<li class="muted" style="padding:.8rem">No matches. <a href="/search/?q=${encodeURIComponent(q)}">Full search →</a></li>`;
  }
  async function openPalette() {
    let bg = $("#palette");
    if (!bg) {
      bg = document.createElement("div"); bg.id = "palette"; bg.className = "palette-bg";
      bg.innerHTML = `<div class="palette" role="dialog" aria-label="Search"><input id="palQ" type="search" placeholder="Search discoveries, concepts, questions, pages…" autocomplete="off"><ul id="palList"></ul>
        <div class="foot"><span><kbd>↑</kbd><kbd>↓</kbd> move</span><span><kbd>↵</kbd> open</span><span><kbd>esc</kbd> close</span><a href="/search/" style="margin-left:auto">Advanced search</a></div></div>`;
      document.body.appendChild(bg);
      bg.addEventListener("click", e => { if (e.target === bg) closePalette(); });
      $("#palQ").addEventListener("input", () => { sel = 0; renderPalette(); });
      $("#palQ").addEventListener("keydown", e => {
        if (e.key === "ArrowDown") { sel = Math.min(sel + 1, hits.length - 1); renderPalette(); e.preventDefault(); }
        else if (e.key === "ArrowUp") { sel = Math.max(sel - 1, 0); renderPalette(); e.preventDefault(); }
        else if (e.key === "Enter" && hits[sel]) location.href = hits[sel].u;
        else if (e.key === "Escape") closePalette();
      });
    }
    bg.hidden = false; $("#palQ").value = ""; $("#palQ").focus();
    await index(); renderPalette();
  }
  function closePalette() { const bg = $("#palette"); if (bg) bg.hidden = true; }

  // ── sortable tables ──
  function sortTable(th) {
    const table = th.closest("table"), i = [...th.parentNode.children].indexOf(th), tb = table.tBodies[0];
    const dir = th.getAttribute("aria-sort") === "descending" ? "ascending" : "descending";
    $$("th", table).forEach(h => h.removeAttribute("aria-sort"));
    th.setAttribute("aria-sort", dir);
    const num = th.dataset.sort === "num", val = td => td?.dataset.v ?? td?.textContent.trim() ?? "";
    const rows = [...tb.rows].sort((a, b) => {
      let x = val(a.cells[i]), y = val(b.cells[i]);
      if (num) { x = parseFloat(x); y = parseFloat(y); x = isNaN(x) ? -Infinity : x; y = isNaN(y) ? -Infinity : y; return dir === "ascending" ? x - y : y - x; }
      return dir === "ascending" ? x.localeCompare(y) : y.localeCompare(x);
    });
    rows.forEach(r => tb.appendChild(r));
    if (table.dataset.pager !== undefined) pager(table);
  }
  document.addEventListener("click", e => { const th = e.target.closest("th[data-sort]"); if (th && !th.closest("[data-managed]")) sortTable(th); });
  // ── long lists: the first entries, then more on request ──
  // A table or list with data-pager shows its first entries (data-pager="N", else the rows-per-page setting) and a
  // button for more. Entries a filter hides (the hidden attribute) are not counted; a link to an entry further down
  // opens the list to it.
  const PG = new WeakMap();
  function pager(box, reset) {
    const per = +box.dataset.pager || +prefs.perPage || 50;
    const items = box.tBodies ? [...box.tBodies[0].rows] : [...box.children];
    let st = PG.get(box);
    if (!st) {
      st = { shown: per, foot: document.createElement("div") }; PG.set(box, st);
      st.foot.className = "pgfoot"; (box.closest(".tw") || box).after(st.foot);
      st.foot.addEventListener("click", e => {
        const b = e.target.closest("button[data-pg]"); if (!b) return;
        const first = items.filter(r => !r.hidden)[st.shown];
        st.shown = b.dataset.pg === "all" ? Infinity : st.shown + per; pager(box);
        first?.querySelector("a, button, summary")?.focus({ preventScroll: true });
      });
    }
    if (reset) st.shown = per;
    const live = items.filter(r => !r.hidden), n = Math.min(st.shown, live.length), left = live.length - n;
    live.forEach((r, i) => r.classList.toggle("pg-off", i >= st.shown));
    for (const r of items) if (r.hidden) r.classList.remove("pg-off");
    st.foot.hidden = left <= 0;
    if (left > 0) st.foot.innerHTML = `<span class="small muted">Showing ${n.toLocaleString()} of ${live.length.toLocaleString()}</span>`
      + `<button class="btn ghost sm" type="button" data-pg="more">Show ${Math.min(per, left).toLocaleString()} more</button><button class="btn ghost sm" type="button" data-pg="all">Show all ${live.length.toLocaleString()}</button>`;
  }
  function pagerReveal() {
    const t = location.hash.length > 1 && document.getElementById(decodeURIComponent(location.hash.slice(1)));
    const off = t && t.closest(".pg-off"), box = off && off.closest("[data-pager]");
    if (!box) return;
    PG.get(box).shown = Infinity; pager(box); t.scrollIntoView();
  }
  addEventListener("hashchange", pagerReveal);

  function tableCSV(table) {
    return [...table.rows].map(r => [...r.cells].map(c => `"${(c.dataset.v ?? c.textContent).trim().replace(/"/g, '""')}"`).join(",")).join("\n");
  }
  document.addEventListener("click", e => {
    const b = e.target.closest("[data-csv]");
    if (b) { const t = document.getElementById(b.dataset.csv); if (t) download(`${b.dataset.csv}.csv`, tableCSV(t), "text/csv"); }
  });

  // ── citations ──
  document.addEventListener("click", e => {
    const b = e.target.closest("[data-cite-open]");
    if (!b) return;
    const data = JSON.parse($("#cite-data")?.textContent || "{}");
    let d = $("#citeDlg");
    if (!d) {
      d = document.createElement("dialog"); d.id = "citeDlg"; d.className = "modal";
      document.body.appendChild(d);
    }
    const fmts = Object.keys(data);
    d.innerHTML = `<h3 style="margin-top:0">Cite this discovery</h3><p class="small muted">Cite the original source; this page is a machine-written note about it.</p>
      <div class="seg" id="citeSeg">${fmts.map((f, i) => `<button type="button" data-f="${f}" aria-pressed="${i === 0}">${f}</button>`).join("")}</div>
      <pre id="citeTxt">${esc(data[fmts[0]])}</pre><div class="actions"><button class="btn" id="citeCopy">Copy</button><button class="btn ghost" id="citeClose">Close</button></div>`;
    d.showModal();
    let cur = fmts[0];
    $("#citeSeg", d).addEventListener("click", ev => { const x = ev.target.closest("button"); if (!x) return; cur = x.dataset.f; $$("#citeSeg button", d).forEach(y => y.setAttribute("aria-pressed", y === x)); $("#citeTxt", d).textContent = data[cur]; });
    $("#citeCopy", d).onclick = () => copy(data[cur], `${cur} copied`);
    $("#citeClose", d).onclick = () => d.close();
  });
  document.addEventListener("click", e => { const b = e.target.closest("[data-copy]"); if (b) copy(b.dataset.copy, b.dataset.copyMsg || "Copied"); });

  // ── shortcuts ──
  let gPending = 0;
  const GO = { m: "/", t: "/today/", l: "/library/", a: "/analysis/", q: "/questions/", r: "/reflections/", o: "/observatory/", s: "/saved/", p: "/topics/", h: "/methods/" };
  function help() {
    let d = $("#keysDlg");
    if (!d) {
      d = document.createElement("dialog"); d.id = "keysDlg"; d.className = "modal";
      d.innerHTML = `<h3 style="margin-top:0">Keyboard shortcuts</h3><table><tbody>
        <tr><td><kbd>⌘</kbd> <kbd>K</kbd> or <kbd>/</kbd></td><td>Search everything</td></tr>
        <tr><td><kbd>t</kbd></td><td>Toggle light / dark</td></tr>
        <tr><td><kbd>g</kbd> then <kbd>m</kbd> <kbd>t</kbd> <kbd>l</kbd> <kbd>a</kbd> <kbd>p</kbd> <kbd>q</kbd> <kbd>r</kbd> <kbd>o</kbd> <kbd>h</kbd> <kbd>s</kbd></td><td>Go to Map, Today, Library, Analysis, Topics, Questions, Reflections, Observatory, Methods, Saved</td></tr>
        <tr><td><kbd>s</kbd></td><td>Save or unsave this discovery</td></tr>
        <tr><td><kbd>?</kbd></td><td>This help</td></tr></tbody></table>
        <div class="actions"><button class="btn ghost" data-close>Close</button></div>`;
      document.body.appendChild(d);
    }
    d.showModal();
  }
  document.addEventListener("keydown", e => {
    const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName) || document.activeElement?.isContentEditable;
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openPalette(); return; }
    if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
    if (gPending && GO[e.key]) { location.href = GO[e.key]; gPending = 0; return; }
    if (e.key === "g") { gPending = 1; setTimeout(() => (gPending = 0), 1200); return; }
    if (e.key === "/" && !document.body.classList.contains("mind")) { e.preventDefault(); openPalette(); }
    else if (e.key === "t") set("theme", resolvedTheme() === "dark" ? "light" : "dark");
    else if (e.key === "?") help();
    else if (e.key === "s") { const b = $(".dossier .star[data-id]"); if (b) toggleSave(b.dataset.id); }
  });

  // ── header wiring ──
  function wire() {
    buildPop();
    $("#themeBtn")?.addEventListener("click", () => set("theme", resolvedTheme() === "dark" ? "light" : "dark"));
    const pb = $("#prefsBtn"), pop = $("#prefsPop");
    pb?.addEventListener("click", e => { e.stopPropagation(); pop.hidden = !pop.hidden; pb.setAttribute("aria-expanded", !pop.hidden); });
    document.addEventListener("click", e => { if (pop && !pop.hidden && !e.target.closest("#prefsPop") && !e.target.closest("#prefsBtn")) { pop.hidden = true; pb.setAttribute("aria-expanded", "false"); } });
    $$("[data-palette]").forEach(b => b.addEventListener("click", openPalette));
    $("#menuBtn")?.addEventListener("click", () => $(".top").classList.toggle("open"));
    if (prefs.newtab) $$('a[rel~="external"]').forEach(a => (a.target = "_blank"));
    // Visiting a dossier marks it read.
    const dz = $(".dossier[data-id]");
    if (dz && prefs.markRead) { const r = readMap(); r[dz.dataset.id] = 1; store(READ, r); }
    apply(); formatDates(); syncStars(); syncControls();
    paintNextRun(); setInterval(paintNextRun, 30e3);
    addEventListener("ce:prefs", e => { if (["tz", "*"].includes(e.detail.key)) paintNextRun(); });
    // Settings page actions
    // The export carries everything personal kept here, so For you comes back whole on another browser:
    // settings, saved, the people and investigations followed, and trails. Older files (settings and saved only) still import.
    const MINE = { follow: "ce.follow", investigations: "ce.inv", trail: "ce.trail" };
    const isObj = v => v && typeof v === "object" && !Array.isArray(v);
    $("#prefsExport")?.addEventListener("click", () => download("discover-settings.json", JSON.stringify({ prefs, saved: saved(),
      ...Object.fromEntries(Object.entries(MINE).map(([k, key]) => [k, load(key, null)]).filter(([, v]) => isObj(v))) }, null, 2), "application/json"));
    $("#prefsImport")?.addEventListener("change", async e => {
      try { const d = JSON.parse(await e.target.files[0].text()); if (d.prefs && typeof d.prefs === "object") { const ok = Object.fromEntries(Object.entries(d.prefs).filter(([k, v]) => Object.hasOwn(DEFAULTS, k) && typeof v === typeof DEFAULTS[k])); prefs = { ...DEFAULTS, ...ok }; store(KEY, prefs); } if (d.saved && typeof d.saved === "object" && !Array.isArray(d.saved)) store(SAVED, d.saved);
        if (isObj(d.follow) && isObj(d.follow.people)) store(MINE.follow, d.follow);
        if (isObj(d.investigations)) store(MINE.investigations, d.investigations);
        if (isObj(d.trail) && (!d.trail.log || Array.isArray(d.trail.log)) && (!d.trail.trails || Array.isArray(d.trail.trails))) store(MINE.trail, d.trail);
        apply(); syncControls(); syncStars(); toast("Settings imported"); }
      catch { toast("That file could not be read"); }
    });
    $("#prefsReset")?.addEventListener("click", () => { if (confirm("Reset all display settings to defaults?")) { prefs = { ...DEFAULTS }; store(KEY, prefs); apply(); syncControls(); formatDates(); toast("Settings reset"); dispatchEvent(new CustomEvent("ce:prefs", { detail: { key: "*", prefs } })); } });
    $("#clearSaved")?.addEventListener("click", () => { if (confirm("Remove every saved discovery?")) { store(SAVED, {}); syncStars(); toast("Saved list cleared"); } });
    $("#clearRead")?.addEventListener("click", () => { store(READ, {}); syncStars(); toast("Reading history cleared"); });
    // The map's panels: back to the standard layout, with nothing moved, resized or folded.
    $("#layoutReset")?.addEventListener("click", () => {
      try { localStorage.removeItem("ce:mapLayout"); const L = JSON.parse(localStorage.getItem("ce:mapLens") || "null"); if (L) { delete L.panels; localStorage.setItem("ce:mapLens", JSON.stringify(L)); } } catch {}
      toast("Map layout reset");
    });
  }
  document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", wire) : wire();
  const pagers = () => { $$("[data-pager]").forEach(b => pager(b)); pagerReveal(); };
  document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", pagers) : pagers();

  window.CE = { get prefs() { return prefs; }, set, pager, schedule, clock, span, nextRunText, tokens, REL, relColor, esc, fmtDate, formatDates, saved, readMap, syncStars, toast, copy, download, openPalette, $, $$ };
})();

// The header's menus: one open at a time; a click elsewhere or Escape closes it, and Escape returns focus to its name.
document.addEventListener("click", (e) => { for (const d of document.querySelectorAll(".navmore[open]")) if (!d.contains(e.target)) d.open = false; });
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  for (const d of document.querySelectorAll(".navmore[open]")) { const inside = d.contains(document.activeElement); d.open = false; if (inside) d.querySelector("summary").focus(); }
});
document.addEventListener("toggle", (e) => {
  if (e.target.matches?.(".navmore") && e.target.open) for (const d of document.querySelectorAll(".navmore[open]")) if (d !== e.target) d.open = false;
}, true);
