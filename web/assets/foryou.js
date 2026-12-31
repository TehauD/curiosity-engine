/* For you: one page for one visitor, put together in this browser from what was chosen here: the domains kept, the
   people and investigations followed, what was saved and opened. Nothing is sent anywhere. The site ships the newest
   arrivals (/for-you.json); "since your last visit" is when this page was last opened in this browser
   (localStorage "ce.foryou"), held fixed for the rest of the visit so that reading here does not empty the page. */
(() => {
  const app = document.getElementById("fyApp");
  if (!app || !window.CE) return;
  const KEY = "ce.foryou", SS = "ce.foryou.since", DAY = 864e5;
  const esc = CE.esc;
  const get = (k, d) => { try { const v = JSON.parse(localStorage.getItem(k) || "null"); return v && typeof v === "object" ? { ...d, ...v } : { ...d }; } catch { return { ...d }; } };
  const put = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} };
  const ts = s => { const n = Date.parse(s || ""); return isNaN(n) ? 0 : n; };
  const nOf = (n, one, many) => `${n} ${n === 1 ? one : many || one + "s"}`;
  const time = (iso, f = "date") => iso ? `<time datetime="${esc(iso)}" data-f="${f}">${esc(iso.slice(0, 10))}</time>` : "";

  // The visit's baseline: the last time this page was opened here (none on a first visit).
  const mine = get(KEY, {});
  let since = null;
  try { since = sessionStorage.getItem(SS); } catch {}
  if (since === null) {
    since = mine.seen || "";
    try { sessionStorage.setItem(SS, since); } catch {}
    mine.seen = new Date().toISOString();
    put(KEY, mine);
  }
  const first = !since;
  // People followed when the page opened: suggestions keep showing those followed here, as "Following ✓".
  const follow0 = new Set(Object.keys((window.CEfollow ? CEfollow.load() : get("ce.follow", { people: {} })).people || {}));
  // Likewise the investigations followed when the page opened.
  const inv0 = new Set(Object.keys(get("ce.inv", {})));
  let D = null, BY = {}, TR = null, trLoading = false, setupOpen = null, ORDER = null;

  const tcolor = t => `var(--t${(t?.g || 0) % 12})`;
  const chip = t => t ? `<a class="chip" style="--c:${tcolor(t)}" href="${esc(t.u)}">${esc(t.name)}</a>` : "";
  const title = id => BY[id] || (TR && TR.items[id] ? { t: TR.items[id].t, u: TR.items[id].u, tp: TR.items[id].p } : null);

  function card(it, T, read) {
    return `<article class="card${read ? " read" : ""}" data-topic="${esc(it.tp)}" data-read-id="${esc(it.id)}">`
      + `<div class="head">${chip(T[it.tp])}${read || first ? "" : '<span class="pill new">new</span>'}`
      + `<button class="star" data-id="${esc(it.id)}" data-k="s:${esc(it.id)}" aria-pressed="false" aria-label="Save">☆</button></div>`
      + `<h3><a href="${esc(it.u)}">${esc(it.t)}</a></h3>${it.w ? `<p>${esc(it.w)}</p>` : ""}`
      + `<div class="meta"><span>${esc(it.src)}</span>${it.ec ? `<span>${esc(it.ec)}</span>` : ""}<span>${time(it.a, "datetime")}</span>`
      + `<a href="/?focus=${encodeURIComponent(it.id)}">On the map</a></div></article>`;
  }

  function render() {
    if (!D) return;
    const P = CE.prefs, hidden = new Set(P.hidden || []);
    const T = Object.fromEntries(D.topics.map(t => [t.id, t]));
    const kept = D.topics.filter(t => !hidden.has(t.id)), keptIds = new Set(kept.map(t => t.id));
    const fol = (window.CEfollow ? CEfollow.load() : get("ce.follow", { people: {} })).people || {};
    const folKeys = Object.keys(fol);
    const inv = get("ce.inv", {});
    const saved = CE.saved(), read = CE.readMap();
    const trail = get("ce.trail", { log: [], trails: [], active: null });
    const newest = ts(D.items[0]?.a), oldest = ts(D.items.at(-1)?.a);
    // A first visit counts the week before the newest arrival as new.
    const base = first ? newest - 7 * DAY : ts(since);
    const isNew = it => ts(it.a) > base;
    const mineItems = D.items.filter(it => keptIds.has(it.tp));
    const fresh = mineItems.filter(isNew);
    const unread = fresh.filter(it => !read[it.id]);
    const shown = [...unread, ...fresh.filter(it => read[it.id])].slice(0, 8);
    const opened = fresh.length - unread.length;

    // People you follow: their discoveries among the newest arrivals.
    const byPeople = folKeys.length ? D.items.filter(it => (it.pk || []).some(k => fol[k])) : [];
    const pplNew = byPeople.filter(isNew);
    // Investigations you follow: moved when the version or the evidence count went up since you last looked.
    const invRows = Object.entries(inv).filter(([id]) => D.inv[id]).map(([id, was]) => {
      const now = D.inv[id], dn = now.n - (+was.n || 0), moved = now.v > (+was.v || 0) || dn > 0;
      const t0 = ts(was.seen || was.at);
      const ev = D.items.filter(it => (it.q || []).includes(id) && ts(it.a) > t0);
      return { id, now, dn, moved, ev };
    }).sort((a, b) => b.moved - a.moved || b.dn - a.dn);
    const moved = invRows.filter(r => r.moved).length;
    const savedIds = Object.entries(saved).sort((a, b) => ts(b[1]) - ts(a[1])).map(([id]) => id);
    const lastOpened = [...new Set([...(trail.log || [])].reverse().map(e => e.id))].slice(0, 5);
    const trails = (trail.trails || []).filter(t => t && t.steps);

    // Titles for saved or opened discoveries older than the newest arrivals come from the trail index, once.
    if (!TR && !trLoading && [...savedIds.slice(0, 5), ...lastOpened].some(id => !BY[id])) {
      trLoading = true;
      fetch("/trail.json").then(r => r.json()).then(j => { TR = j; render(); }).catch(() => {});
    }

    // ── Make it yours ──
    // Investigations to suggest: open ones in the domains kept and not followed when the page opened, the most evidence first.
    const picks = Object.entries(D.inv).filter(([id, x]) => !inv0.has(id) && (!x.tp || keptIds.has(x.tp)))
      .sort((a, b) => (b[1].n - a[1].n) || ts(b[1].at) - ts(a[1].at)).slice(0, 3);
    const pickList = list => `<ul class="plain fysug fyq">${list.map(([id, x]) => `<li><button type="button" class="btn sm fyinv" data-k="i:${esc(id)}" data-inv="${esc(id)}" aria-pressed="false">Follow</button>`
      + `<span class="fywho"><a href="${esc(x.u)}">${esc(x.t)}</a><span class="xs muted">${T[x.tp] ? esc(T[x.tp].name) + " · " : ""}${x.st ? esc(x.st) + " · " : ""}${nOf(x.n || 0, "piece")} of evidence</span></span></li>`).join("")}</ul>`;
    const homeName = { map: "starts on the map", today: "starts on Today", foryou: "starts here" }[P.home] || "starts on the map";
    const blank = first && !folKeys.length && !savedIds.length && !invRows.length && !hidden.size;
    const open = setupOpen ?? (location.hash === "#fy-setup" || (blank && !mine.setup));
    const sug = [], seenSug = new Set();
    for (let r = 0; r < 6 && sug.length < 6; r++) for (const t of kept) {
      const p = (D.suggest[t.id] || [])[r];
      if (p && !seenSug.has(p[0]) && !follow0.has(p[0]) && sug.length < 6) { seenSug.add(p[0]); sug.push([p, t]); }
    }
    const sugList = list => `<ul class="plain fysug">${list.map(([p, t]) => `<li><button type="button" class="btn sm follow" data-k="f:${esc(p[0])}" data-follow="${esc(p[0])}" data-name="${esc(p[1])}" data-url="${esc(p[2])}">Follow</button>`
      + `<span class="fywho"><a href="${esc(p[2])}">${esc(p[1])}</a><span class="xs muted">${p[4] ? esc(p[4]) + " · " : ""}${nOf(p[3], "discovery", "discoveries")} in ${esc(t.name)}</span></span></li>`).join("")}</ul>`;
    const setup = `<details class="panel pad fysetup" id="fy-setup"${open ? " open" : ""}>`
      + `<summary><b>Make it yours</b> <span class="small muted">· ${kept.length} of ${D.topics.length} domains · following ${nOf(folKeys.length, "person", "people")}${invRows.length ? ` and ${nOf(invRows.length, "investigation")}` : ""} · ${homeName}</span></summary>`
      + `<div class="fysteps">`
      + `<div class="fystep" role="group" aria-labelledby="fyS1"><p class="fyst" id="fyS1"><span class="fyn">1</span> Domains to keep</p>`
      + `<p class="small muted">Hidden domains leave every list, card and the map. Settings has the same switches.</p>`
      + `<div class="chips">${D.topics.map(t => `<button type="button" class="fchip" data-dom="${esc(t.id)}" data-k="d:${esc(t.id)}" aria-pressed="${!hidden.has(t.id)}" style="--c:${tcolor(t)}"><i></i>${esc(t.name)}</button>`).join("")}</div></div>`
      + `<div class="fystep" role="group" aria-labelledby="fyS2"><p class="fyst" id="fyS2"><span class="fyn">2</span> People to follow</p>`
      + `<p class="small muted">The most active in the domains you keep. What they publish next is marked here.</p>`
      + (sug.length ? sugList(sug) : `<p class="small">${kept.length ? "You follow everyone suggested." : "Keep a domain to see suggestions."}</p>`)
      + `<p class="small"><a href="/people/">Everyone →</a></p></div>`
      + (Object.keys(D.inv).length ? `<div class="fystep" role="group" aria-labelledby="fyS4"><p class="fyst" id="fyS4"><span class="fyn">3</span> Investigations to follow</p>`
        + `<p class="small muted">Open questions Wren is pursuing, with the evidence weighed for and against each answer. One is marked here when it moves.</p>`
        + (picks.length ? pickList(picks) : `<p class="small">${kept.length ? "You follow every open investigation in your domains." : "Keep a domain to see suggestions."}</p>`)
        + `<p class="small"><a href="/investigations/">All investigations →</a></p></div>` : "")
      + `<div class="fystep" role="group" aria-labelledby="fyS3"><p class="fyst" id="fyS3"><span class="fyn">${Object.keys(D.inv).length ? 4 : 3}</span> Start page</p>`
      + `<p class="small muted">What opens when you come back to the home page.</p>`
      + `<div class="seg" role="group" aria-labelledby="fyS3" data-pref="home">${[["map", "3D map"], ["today", "Front page"], ["foryou", "For you"]].map(([v, l]) => `<button type="button" data-v="${v}" data-k="h:${v}" aria-pressed="${(P.home || "map") === v}">${l}</button>`).join("")}</div>`
      + `<p class="small muted">Export it all from <a href="/settings/#prefsExport">Settings</a> to take For you to another browser.</p></div>`
      + `</div><p class="fydone"><button type="button" class="btn sm" data-a="done" data-k="done">Done</button></p></details>`;

    // ── the visit line and the summary tiles ──
    const tile = (href, k, b, s) => `<a class="tile" href="${href}"><span class="k">${k}</span><b>${b}</b><span>${s}</span></a>`;
    const head = `<div class="fyhead"><p class="small">${first ? "Your first visit here: this shows the week’s arrivals in the domains you keep."
        : `Since your last visit, ${time(since, "datetime")}.`}</p>`
      + (first ? "" : `<button type="button" class="btn ghost sm" data-a="seen" data-k="seen">Mark all as seen</button>`) + `</div>`
      + `<div class="tiles fytiles">`
      + tile("#fy-new", first ? "This week in your domains" : "New in your domains", fresh.length, unread.length < fresh.length ? `${unread.length} not opened` : nOf(kept.length, "domain"))
      + tile("#fy-people", "From people you follow", folKeys.length ? pplNew.length : "–", folKeys.length ? `following ${folKeys.length}` : "follow someone")
      + tile("#fy-q", "Investigations moved", invRows.length ? moved : "–", invRows.length ? `of ${invRows.length} followed` : "follow one")
      + tile("#fy-left", "Saved", savedIds.length, trails.length ? nOf(trails.length, "trail") : "for later") + `</div>`;

    // ── New in your domains ──
    let sNew = `<section class="block" id="fy-new" aria-labelledby="fyH1"><div class="sechead"><h2 id="fyH1">${first ? "This week in your domains" : "New in your domains"}</h2>`
      + `<span class="small"><a href="/">See them on the map →</a></span></div>`;
    if (!kept.length) sNew += `<p class="muted">You have hidden every domain. Keep some in <a href="#fy-setup" data-a="setup">Make it yours</a>.</p>`;
    else if (!fresh.length) sNew += `<p class="muted">Nothing new in your domains since your last visit. <a href="/today/">The front page</a> leads with the latest, and <a href="/explore/">Explore</a> has ways in.</p>`;
    else {
      if (!first && base < oldest) sNew += `<p class="small muted">You have been away a while: these are from the newest ${D.items.length} arrivals. The <a href="/library/">Library</a> has every one.</p>`;
      if (opened) sNew += `<p class="small muted">You have already opened ${opened} of these ${fresh.length}; they come last.</p>`;
      sNew += `<div class="cards grid">${shown.map(it => card(it, T, !!read[it.id])).join("")}</div>`;
      if (fresh.length > shown.length) sNew += `<p class="small">${fresh.length - shown.length} more: <a href="/today/">Front page</a> · <a href="/library/">Library</a></p>`;
    }
    sNew += `</section>`;

    // ── From people you follow ──
    const pplRow = it => `<li>${isNew(it) && !read[it.id] ? '<span class="pill new">new</span> ' : ""}<a href="${esc(it.u)}">${esc(it.t)}</a> `
      + `<span class="xs muted">· ${it.pk.filter(k => fol[k]).map(k => `<a href="/?focus=${encodeURIComponent("au:" + k)}" title="On the map">${esc(fol[k].n || k)}</a>`).join(", ")} · ${time(it.a)}</span></li>`;
    let sPpl = `<section class="panel pad fysec" id="fy-people" aria-labelledby="fyH2"><div class="sechead"><h2 id="fyH2">From people you follow</h2>`
      + (folKeys.length ? `<span class="small"><a href="/?following=1">On the map →</a></span>` : "") + `</div>`;
    const few = !follow0.size && !open ? sug.slice(0, 3) : [];
    if (!folKeys.length) {
      sPpl += `<p class="small muted">You are not following anyone yet. Follow researchers and makers, and their new work is marked here and on the map.</p>`
        + (few.length ? sugList(few) : "") + `<p class="small"><a href="/people/">People →</a></p>`;
    } else if (pplNew.length) {
      sPpl += `<ul class="plain fylist">${pplNew.slice(0, 8).map(pplRow).join("")}</ul>`
        + (pplNew.length > 8 ? `<p class="small">${pplNew.length - 8} more on <a href="/people/following/">Following</a></p>` : "")
        + `<p class="small"><a href="/people/following/">Following ${folKeys.length} →</a></p>`;
    } else {
      sPpl += `<p class="small muted">Nothing new from them since your last visit.${byPeople.length ? " Their most recent here:" : ""}</p>`
        + (byPeople.length ? `<ul class="plain fylist">${byPeople.slice(0, 3).map(pplRow).join("")}</ul>` : "")
        + `<p class="small"><a href="/people/following/">Following ${folKeys.length} →</a> · <span class="muted">check their latest papers and projects there</span></p>`;
    }
    if (folKeys.length && few.length) sPpl += `<h3>People to follow</h3>${sugList(few)}`;
    sPpl += `</section>`;

    // ── Investigations you follow ──
    let sQ = `<section class="panel pad fysec" id="fy-q" aria-labelledby="fyH3"><div class="sechead"><h2 id="fyH3">Investigations you follow</h2></div>`;
    const fewQ = !inv0.size && !open ? picks.slice(0, 3) : [];
    if (!invRows.length) sQ += `<p class="small muted">You follow no investigation yet. Follow one, and when new evidence reaches it, it is marked here.</p>`
      + (fewQ.length ? pickList(fewQ) : "") + `<p class="small"><a href="/investigations/">Investigations →</a></p>`;
    else sQ += `<ul class="plain fylist">${invRows.map(r => `<li><a href="${esc(r.now.u)}">${esc(r.now.t)}</a> `
        + (r.moved ? `<span class="tag">moved: ${r.dn > 0 ? `${nOf(r.dn, "new piece", "new pieces")} of evidence` : "reframed"}</span>` : `<span class="xs muted">no change since you looked</span>`)
        + (r.moved && r.ev.length ? `<p class="xs muted fysubh">Discoveries on it since you looked</p><ul class="plain fysub">${r.ev.slice(0, 3).map(it => `<li><a href="${esc(it.u)}">${esc(it.t)}</a> <span class="xs muted">${time(it.a)}</span></li>`).join("")}</ul>` : "")
        + `</li>`).join("")}</ul><p class="small"><a href="/investigations/">All investigations →</a></p>`;
    if (invRows.length && fewQ.length) sQ += `<h3>Investigations to follow</h3>${pickList(fewQ)}`;
    sQ += `</section>`;

    // ── Where you left off ──
    const idRow = (id, extra = "") => { const x = title(id); return x ? `<li><a href="${esc(x.u)}">${esc(x.t)}</a>${extra}</li>` : ""; };
    let sLeft = `<section class="panel pad fysec" id="fy-left" aria-labelledby="fyH4"><div class="sechead"><h2 id="fyH4">Where you left off</h2></div>`;
    const lo = lastOpened.map(id => idRow(id)).join(""), sv = savedIds.slice(0, 5).map(id => idRow(id, ` <span class="xs muted">saved ${time(saved[id])}</span>`)).join("");
    if (lo) sLeft += `<h3>Last opened</h3><ul class="plain fylist">${lo}</ul>`;
    if (savedIds.length) sLeft += `<h3>Saved</h3>${sv ? `<ul class="plain fylist">${sv}</ul>` : `<p class="small muted">Loading titles…</p>`}<p class="small"><a href="/saved/">All saved (${savedIds.length}) →</a></p>`;
    if (trails.length) sLeft += `<h3>Your trails</h3><ul class="plain fylist">${trails.slice(0, 5).map(t => `<li><a href="/trail/#${esc(t.id)}">${esc(t.name)}</a> <span class="xs muted">${nOf(t.steps.length, "step")}${t.id === trail.active ? " · adding" : ""}</span></li>`).join("")}</ul>`;
    if (!lo && !savedIds.length && !trails.length)
      sLeft += `<p class="small muted">Nothing yet. Star ☆ a discovery to save it; what you open and the trails you start appear here.</p>`
        + (P.markRead === false ? `<p class="small muted">“Remember what I read” is off in <a href="/settings/">Settings</a>, so opened discoveries are not kept.</p>` : "");
    sLeft += `</section>`;

    // Keep focus on the control that was used, across the re-render.
    const fk = document.activeElement && app.contains(document.activeElement) ? document.activeElement.closest("[data-k]")?.dataset.k : null;
    const has = { ppl: folKeys.length > 0, q: invRows.length > 0, left: !!(lo || savedIds.length || trails.length) };
    ORDER = ORDER || Object.keys(has).filter(k => has[k]);
    const sec = { ppl: sPpl, q: sQ, left: sLeft }, grid = ks => ks.length ? `<div class="fygrid">${ks.map(k => sec[k]).join("")}</div>` : "";
    app.innerHTML = setup + head + grid(ORDER) + sNew + grid(Object.keys(sec).filter(k => !ORDER.includes(k)));
    CE.formatDates(app);
    CE.syncStars(app);
    window.CEfollow?.paint(app);
    const mineInv = get("ce.inv", {});
    app.querySelectorAll(".fyinv[data-inv]").forEach(b => { const on = !!mineInv[b.dataset.inv]; b.setAttribute("aria-pressed", on); b.classList.toggle("ghost", on); b.textContent = on ? "Following ✓" : "Follow"; });
    if (fk) app.querySelector(`[data-k="${CSS.escape(fk)}"]`)?.focus();
  }

  const later = () => setTimeout(render, 0);
  app.addEventListener("click", e => {
    const a = e.target.closest("[data-a]")?.dataset.a;
    if (a === "seen") {
      since = new Date().toISOString();
      try { sessionStorage.setItem(SS, since); } catch {}
      put(KEY, { ...get(KEY, {}), seen: since });
      CE.toast("Marked as seen. New arrivals will show here.");
      render();
    } else if (a === "done") {
      put(KEY, { ...get(KEY, {}), setup: true });
      setupOpen = false;
      render();
      app.querySelector("#fy-setup summary")?.focus();
    } else if (a === "setup") {
      e.preventDefault();
      setupOpen = true;
      render();
      app.querySelector("#fy-setup summary")?.focus();
    }
    const iv = e.target.closest(".fyinv[data-inv]");
    if (iv) {
      const s = get("ce.inv", {}), id = iv.dataset.inv, x = D.inv[id];
      if (s[id]) { delete s[id]; CE.toast("Stopped following"); }
      else if (x) { s[id] = { v: x.v, n: x.n, at: new Date().toISOString() }; CE.toast("Following: it is marked here and on Investigations when it moves"); }
      put("ce.inv", s);
      render();
    }
    const dom = e.target.closest(".fchip[data-dom]");
    if (dom) {
      const h = new Set(CE.prefs.hidden || []), id = dom.dataset.dom;
      h.has(id) ? h.delete(id) : h.add(id);
      CE.set("hidden", [...h]);   // ce:prefs re-renders
    }
    if (e.target.closest(".follow[data-follow], .star[data-id]")) later();
  });
  app.addEventListener("toggle", e => { if (e.target.id === "fy-setup") setupOpen = e.target.open; }, true);
  addEventListener("ce:prefs", e => { if (["hidden", "home", "markRead", "*"].includes(e.detail.key)) render(); });
  addEventListener("storage", e => { if (!e.key || /^ce\.(follow|inv|trail|saved|read|prefs)$/.test(e.key)) render(); });

  fetch("/for-you.json").then(r => { if (!r.ok) throw 0; return r.json(); }).then(j => {
    D = j;
    D.items.sort((a, b) => ts(b.a) - ts(a.a));
    BY = Object.fromEntries(D.items.map(it => [it.id, it]));
    render();
  }).catch(() => {
    app.innerHTML = `<p class="muted">For you could not be loaded just now. <a href="/today/">The front page</a> lists what arrived.</p>`;
  });
})();
