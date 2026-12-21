/* Your trail: the discoveries you have read, where they might lead, and named trails you can order and share.
   Everything is kept in this browser (localStorage "ce.trail"); nothing is sent anywhere. A shared trail travels
   inside its link (#share=…), so opening one needs no server either. */
(() => {
  const KEY = "ce.trail", LOG_MAX = 400;
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const load = () => { try { return { log: [], trails: [], active: null, ...JSON.parse(localStorage.getItem(KEY) || "{}") }; } catch { return { log: [], trails: [], active: null }; } };
  const save = s => { try { localStorage.setItem(KEY, JSON.stringify(s)); } catch {} };
  const remembering = () => !window.CE || CE.prefs.markRead !== false;
  const toast = m => window.CE ? CE.toast(m) : null;
  const uid = () => "t" + Date.now().toString(36) + Math.random().toString(36).slice(2, 5);
  const b64e = o => btoa(unescape(encodeURIComponent(JSON.stringify(o)))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const b64d = s => JSON.parse(decodeURIComponent(escape(atob(s.replace(/-/g, "+").replace(/_/g, "/")))));
  const shareUrl = t => `${location.origin}/trail/#share=${b64e({ n: t.name, s: t.steps })}`;
  let D = null;
  const data = async () => D || (D = await (await fetch("/trail.json")).json());

  // ── on a discovery: remember the visit, show the trail bar ──
  const dz = document.querySelector(".dossier[data-id]");
  if (dz) {
    const id = dz.dataset.id;
    const st = load();
    if (remembering()) {
      if (!st.log.length || st.log[st.log.length - 1].id !== id) st.log.push({ id, t: new Date().toISOString() });
      st.log = st.log.slice(-LOG_MAX);
      save(st);
    }
    const bar = document.createElement("div");
    bar.className = "trailbar";
    dz.querySelector(".crumbs")?.after(bar);
    const paint = () => {
      const s = load(), t = s.trails.find(x => x.id === s.active);
      if (!t) {
        bar.innerHTML = `<span class="muted">Following a thread?</span> <button class="linkish" data-a="start">Start a trail here</button> <a class="muted" href="/trail/">Your trail →</a>`;
        return;
      }
      const k = t.steps.indexOf(id);
      const nav = (j, label) => j >= 0 && j < t.steps.length ? `<a href="#" data-go="${esc(t.steps[j])}">${label}</a>` : "";
      bar.innerHTML = `<span class="kicker">Trail</span> <a href="/trail/#${esc(t.id)}"><b>${esc(t.name)}</b></a> `
        + (k >= 0 ? `<span class="muted">step ${k + 1} of ${t.steps.length}</span> ${nav(k - 1, "← previous")} ${nav(k + 1, "next →")} <button class="linkish" data-a="remove">Remove</button>`
                  : `<span class="muted">${t.steps.length} step${t.steps.length === 1 ? "" : "s"}</span> <button class="btn sm" data-a="add">Add this discovery</button>`)
        + ` <button class="linkish muted" data-a="end" title="Stop adding to this trail; it stays in Your trail">Set aside</button>`;
    };
    bar.addEventListener("click", async ev => {
      const go = ev.target.closest("[data-go]");
      if (go) { ev.preventDefault(); const d = await data(); const it = d.items[go.dataset.go]; if (it) location.href = it.u; return; }
      const a = ev.target.closest("[data-a]")?.dataset.a;
      if (!a) return;
      const s = load();
      let t = s.trails.find(x => x.id === s.active);
      if (a === "start") {
        const title = (document.querySelector(".dossier h1")?.textContent || "").trim();
        t = { id: uid(), name: `From “${title.slice(0, 48)}${title.length > 48 ? "…" : ""}”`, created: new Date().toISOString(), steps: [id] };
        s.trails.unshift(t); s.active = t.id; toast("Trail started. Add discoveries as you go.");
      } else if (a === "add" && t) { t.steps.push(id); toast(`Added to ${t.name}`); }
      else if (a === "remove" && t) { t.steps = t.steps.filter(x => x !== id); toast("Removed from the trail"); }
      else if (a === "end") { s.active = null; toast("Trail set aside. Find it in Your trail."); }
      save(s); paint();
    });
    paint();
  }

  // ── the trail page ──
  const app = document.getElementById("trailApp");
  if (!app) return;

  function suggest(d, log) {
    const read = new Set(log.map(x => x.id));
    const recent = [...log].reverse().filter((x, i, a) => a.findIndex(y => y.id === x.id) === i).slice(0, 30);
    const score = new Map(), why = new Map();
    const add = (id, v, reason) => {
      if (read.has(id) || !d.items[id]) return;
      score.set(id, (score.get(id) || 0) + v);
      if (!why.has(id) || v > why.get(id)[0]) why.set(id, [v, reason]);
    };
    recent.forEach((x, r) => {
      const it = d.items[x.id];
      if (!it) return;
      const w = Math.pow(0.9, r), from = `<a href="${it.u}">${esc(it.t)}</a>`;
      it.n.forEach(([o, s]) => add(o, w * s, `close in meaning to ${from}`));
      it.l.forEach(([o, rel]) => add(o, w * 0.6, `linked to ${from} (${esc(rel)})`));
      it.x.forEach(([o, s]) => add(o, w * 0.8 * s, `the closest match in ${esc(d.topics[d.items[o].p]?.name || "another topic")} to ${from}`));
      // Read while the embedding model was down, so not yet placed by meaning: the discoveries sharing its rarer words
      // stand in until it is (worked out when the site was built).
      if (!it.n.length) (it.s || []).forEach(([o, s, word]) => add(o, w * s, `shares “${esc(word)}” with ${from} (not yet placed by meaning)`));
    });
    const out = [], per = {};
    for (const [id] of [...score].sort((a, b) => b[1] - a[1])) {
      const p = d.items[id].p;
      if ((per[p] = (per[p] || 0) + 1) > 3) continue;   // keep the list varied
      out.push({ id, why: why.get(id)[1] });
      if (out.length >= 8) break;
    }
    return out;
  }

  const chip = (d, p) => d.topics[p] ? `<a class="chip" style="--c:var(--t${d.topics[p].c})" href="${d.topics[p].url}">${esc(d.topics[p].name)}</a>` : "";
  const day = iso => window.CE ? CE.fmtDate(iso) : iso.slice(0, 10);

  async function render() {
    const d = await data(), s = load(), I = d.items;
    const log = s.log.filter(x => I[x.id]);
    let h = "";

    // A trail someone shared with you.
    const m = location.hash.match(/^#share=([\w-]+)/);
    if (m) {
      try {
        const sh = b64d(m[1]), steps = (sh.s || []).filter(id => I[id]);
        h += `<section class="panel pad shared"><div class="kicker">A trail shared with you</div><h2>${esc(sh.n || "Untitled trail")}</h2>
          <ol class="tsteps">${steps.map(id => `<li><a href="${I[id].u}">${esc(I[id].t)}</a> ${chip(d, I[id].p)}</li>`).join("")}</ol>
          ${steps.length < (sh.s || []).length ? `<p class="muted small">${(sh.s || []).length - steps.length} step(s) are no longer in the library.</p>` : ""}
          <p><button class="btn" data-a="keep">Save to my trails</button> <button class="btn ghost" data-a="dismiss">Dismiss</button></p></section>`;
        app.dataset.share = JSON.stringify({ n: sh.n, s: steps });
      } catch { h += `<p class="callout warn">That shared trail link is damaged and could not be read.</p>`; }
    }

    // Where next.
    const sug = suggest(d, log);
    if (log.length) {
      h += `<section class="block"><h2>Where next</h2><p class="note">Unread discoveries near what you have read lately: close in meaning, linked by the engine, or the nearest match in another territory (for a discovery not yet placed by meaning, those sharing its rarer words). Worked out in this browser from your trail.</p>
        <ul class="plain nexts">${sug.map(x => `<li><a href="${I[x.id].u}"><b>${esc(I[x.id].t)}</b></a> ${chip(d, I[x.id].p)}<div class="small muted">${x.why}</div></li>`).join("") || '<li class="muted">You have read everything near your trail. Try a territory you have not visited.</li>'}</ul></section>`;
    } else {
      const firsts = d.order.map(p => Object.entries(I).filter(([, it]) => it.p === p).sort((a, b) => b[1].d.localeCompare(a[1].d))[0]).filter(Boolean);
      h += `<section class="block"><h2>Start somewhere</h2><p class="note">${remembering() ? "Open any discovery and it appears here, with suggestions for where to go next." : "Remembering what you read is off in Settings, so no trail is kept."} The latest from each territory:</p>
        <ul class="plain nexts">${firsts.map(([id, it]) => `<li><a href="${it.u}"><b>${esc(it.t)}</b></a> ${chip(d, it.p)}</li>`).join("")}</ul></section>`;
    }

    // Territories: where you have been, bridges you could cross, places not yet visited.
    if (log.length) {
      const per = {};
      new Set(log.map(x => x.id)).forEach(id => { const p = I[id].p; per[p] = (per[p] || 0) + 1; });
      const been = d.order.filter(p => per[p]), not = d.order.filter(p => !per[p] && d.topics[p]);
      const pairs = [];
      been.forEach((a, i) => been.slice(i + 1).forEach(b => pairs.push([a, b])));
      h += `<section class="block"><h2>Territories</h2><div class="cols2"><div><p class="note">Where your reading has been.</p><ul class="plain terr">${been.map(p => `<li>${chip(d, p)} <span class="muted small">${per[p]} read</span></li>`).join("")}</ul>
        ${not.length ? `<p class="note">Not yet visited:</p><p class="chips">${not.map(p => chip(d, p)).join("")}</p>` : ""}</div>
        <div><p class="note">Bridges between territories you have read in: what joins them.</p><ul class="plain terr">${pairs.slice(0, 8).map(([a, b]) => `<li><a href="/topics/${a}/${b}/">${esc(d.topics[a].name)} ↔ ${esc(d.topics[b].name)}</a></li>`).join("") || '<li class="muted">Read in two territories to see what joins them.</li>'}</ul></div></div></section>`;
    }

    // Named trails.
    h += `<section class="block"><div class="sechead"><h2>Your trails</h2><span><button class="btn sm" data-a="new">New trail</button>${log.length ? ` <button class="btn ghost sm" data-a="fromlog">Make one from my last 10 reads</button>` : ""}</span></div>
      <p class="note">A trail is an ordered path through discoveries, for an argument, a question or someone else to follow. While a trail is active, each discovery page offers to add itself.</p>`;
    h += s.trails.map(t => `<article class="panel pad trail${t.id === s.active ? " active" : ""}" id="${esc(t.id)}" data-t="${esc(t.id)}">
        <div class="thead"><h3>${esc(t.name)}</h3><span class="muted small">${t.steps.length} step${t.steps.length === 1 ? "" : "s"} · started ${day(t.created)}</span>
        ${t.id === s.active ? '<span class="tag">active</span>' : ""}</div>
        ${t.note ? `<p class="small">${esc(t.note)}</p>` : ""}
        <ol class="tsteps">${t.steps.map((id, k) => I[id] ? `<li><a href="${I[id].u}">${esc(I[id].t)}</a> ${chip(d, I[id].p)}
          <span class="tctl"><button class="iconbtn" data-a="up" data-k="${k}" aria-label="Move up" ${k ? "" : "disabled"}>↑</button><button class="iconbtn" data-a="down" data-k="${k}" aria-label="Move down" ${k < t.steps.length - 1 ? "" : "disabled"}>↓</button><button class="iconbtn" data-a="drop" data-k="${k}" aria-label="Remove">✕</button></span></li>` : "").join("") || '<li class="muted">Empty. Open discoveries and add them.</li>'}</ol>
        <p class="tacts">${t.id === s.active ? '<button class="btn ghost sm" data-a="pause">Set aside</button>' : '<button class="btn sm" data-a="activate">Make active</button>'}
          <button class="btn ghost sm" data-a="share" ${t.steps.length ? "" : "disabled"}>Copy share link</button><button class="btn ghost sm" data-a="rename">Rename</button><button class="btn ghost sm" data-a="note">Note</button><button class="btn ghost sm" data-a="delete">Delete</button></p></article>`).join("")
      || '<p class="muted">No trails yet.</p>';
    h += `</section>`;

    // The path itself.
    if (log.length) {
      const byDay = {};
      [...log].reverse().filter((x, i, a) => a.findIndex(y => y.id === x.id) === i).slice(0, 60).forEach(x => { const k = x.t.slice(0, 10); (byDay[k] = byDay[k] || []).push(x); });
      h += `<section class="block"><h2>Your path</h2><p class="note">The discoveries you have opened, newest first (up to 60).</p>
        ${Object.entries(byDay).map(([k, xs]) => `<h3 class="small muted">${day(k)}</h3><ul class="plain path">${xs.map(x => `<li><a href="${I[x.id].u}">${esc(I[x.id].t)}</a> ${chip(d, I[x.id].p)}</li>`).join("")}</ul>`).join("")}</section>`;
    }
    h += `<section class="block small"><p class="tacts"><button class="btn ghost sm" data-a="toggle">${remembering() ? "Stop remembering what I read" : "Remember what I read"}</button>
      <button class="btn ghost sm" data-a="export">Export my trails</button><label class="btn ghost sm">Import<input type="file" accept="application/json" data-a="import" hidden></label>
      <button class="btn ghost sm" data-a="clear">Clear my path</button></p></section>`;
    app.innerHTML = h;
    if (location.hash.length > 1 && !m) document.getElementById(location.hash.slice(1))?.scrollIntoView();
  }

  app.addEventListener("click", ev => {
    const b = ev.target.closest("[data-a]");
    if (!b || b.tagName === "INPUT") return;
    const a = b.dataset.a, s = load(), tid = b.closest("[data-t]")?.dataset.t, t = s.trails.find(x => x.id === tid), k = +b.dataset.k;
    const swap = (i, j) => { [t.steps[i], t.steps[j]] = [t.steps[j], t.steps[i]]; };
    if (a === "new") { const n = prompt("Name the trail", "A new trail"); if (!n) return; const nt = { id: uid(), name: n.slice(0, 80), created: new Date().toISOString(), steps: [] }; s.trails.unshift(nt); s.active = nt.id; toast("Trail started and active"); }
    else if (a === "fromlog") { const ids = [...new Set([...s.log].reverse().map(x => x.id))].slice(0, 10).reverse(); s.trails.unshift({ id: uid(), name: "My recent reading", created: new Date().toISOString(), steps: ids }); toast("Trail made from your last reads"); }
    else if (a === "keep") { const sh = JSON.parse(app.dataset.share || "{}"); s.trails.unshift({ id: uid(), name: sh.n || "Shared trail", created: new Date().toISOString(), steps: sh.s || [] }); history.replaceState(null, "", "/trail/"); toast("Saved to your trails"); }
    else if (a === "dismiss") { history.replaceState(null, "", "/trail/"); }
    else if (a === "up" && t && k > 0) swap(k, k - 1);
    else if (a === "down" && t && k < t.steps.length - 1) swap(k, k + 1);
    else if (a === "drop" && t) t.steps.splice(k, 1);
    else if (a === "activate" && t) { s.active = t.id; toast(`Discovery pages now offer to join ${t.name}`); }
    else if (a === "pause") s.active = null;
    else if (a === "rename" && t) { const n = prompt("Rename the trail", t.name); if (!n) return; t.name = n.slice(0, 80); }
    else if (a === "note" && t) { const n = prompt("A line about this trail (what it follows, or argues)", t.note || ""); if (n === null) return; t.note = n.slice(0, 300); }
    else if (a === "delete" && t) { if (!confirm(`Delete the trail “${t.name}”?`)) return; s.trails = s.trails.filter(x => x !== t); if (s.active === t.id) s.active = null; }
    else if (a === "share" && t) { window.CE ? CE.copy(shareUrl(t), "Share link copied") : prompt("Share link", shareUrl(t)); return; }
    else if (a === "toggle") { window.CE?.set("markRead", !remembering()); }
    else if (a === "export") { window.CE?.download("discover-trails.json", JSON.stringify(s, null, 2), "application/json"); return; }
    else if (a === "clear") { if (!confirm("Clear the list of discoveries you have opened? Your named trails stay.")) return; s.log = []; }
    else return;
    save(s); render();
  });
  app.addEventListener("change", async ev => {
    if (ev.target.dataset.a !== "import" || !ev.target.files[0]) return;
    try {
      const inc = JSON.parse(await ev.target.files[0].text()), s = load();
      const have = new Set(s.trails.map(t => t.id));
      (inc.trails || []).forEach(t => { if (t && Array.isArray(t.steps) && !have.has(t.id)) s.trails.push({ id: t.id || uid(), name: String(t.name || "Imported trail").slice(0, 80), created: t.created || new Date().toISOString(), steps: t.steps.filter(x => typeof x === "string"), note: t.note }); });
      save(s); render(); toast("Trails imported");
    } catch { toast("That file could not be read"); }
  });
  addEventListener("hashchange", render);
  render();
})();
