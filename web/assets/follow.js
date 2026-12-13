/* Following researchers. The list lives in this browser only (localStorage "ce.follow"). The Following page shows
   what the engine has read from them and what is new since you last looked; on request it asks OpenAlex, straight
   from your browser, for their newest papers anywhere (only the researchers' public OpenAlex ids are sent). */
(() => {
  const KEY = "ce.follow";
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const load = () => { try { return { people: {}, ...JSON.parse(localStorage.getItem(KEY) || "{}") }; } catch { return { people: {} }; } };
  const save = s => { try { localStorage.setItem(KEY, JSON.stringify(s)); } catch {} };
  const toast = m => window.CE?.toast ? CE.toast(m) : null;
  const day = s => { try { return new Date(s).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }); } catch { return s; } };
  let IDX = null;
  const index = async () => IDX || (IDX = await (await fetch("/people/index.json")).json());

  function paint(root = document) {
    const s = load();
    root.querySelectorAll(".follow[data-follow]").forEach(b => {
      const on = !!s.people[b.dataset.follow];
      b.setAttribute("aria-pressed", on);
      b.classList.toggle("ghost", on);
      b.textContent = on ? "Following ✓" : "Follow";
    });
  }
  document.addEventListener("click", e => {
    const b = e.target.closest(".follow[data-follow]");
    if (!b) return;
    const s = load(), k = b.dataset.follow;
    if (s.people[k]) { delete s.people[k]; toast(`Stopped following ${b.dataset.name}`); }
    else { s.people[k] = { n: b.dataset.name, u: b.dataset.url, since: new Date().toISOString(), seen: new Date().toISOString() }; toast(`Following ${b.dataset.name}. See them in People → Following.`); }
    save(s); paint(); app && render();
  });
  window.CEfollow = { paint, load };
  paint();

  const fresh = (p, its) => its.filter(i => i[3] > (p.seen || p.since));

  // ── people index: what is new from the people you follow ──
  const teaser = document.getElementById("followNew");
  if (teaser) (async () => {
    const s = load(), ks = Object.keys(s.people);
    if (!ks.length) return;
    const ix = await index();
    const news = ks.flatMap(k => ix[k] ? fresh(s.people[k], ix[k].i).map(i => [ix[k], i]) : []);
    teaser.innerHTML = `<section class="block panel pad"><div class="sechead"><h2>From people you follow</h2><a class="small" href="/people/following/">Following ${ks.length} →</a></div>`
      + (news.length ? `<ul class="plain">${news.slice(0, 6).map(([p, i]) => `<li><span class="pill new">new</span> <a class="t" href="${esc(i[2])}">${esc(i[1])}</a> <span class="small muted">· ${esc(p.n)}</span></li>`).join("")}</ul>`
                     : `<p class="small muted">Nothing new here since you last looked.</p>`) + "</section>";
  })();

  // ── the Following page ──
  const app = document.getElementById("followApp");
  let latest = null;
  async function render() {
    if (!app) return;
    const s = load(), ks = Object.keys(s.people);
    if (!ks.length) {
      app.innerHTML = `<div class="panel pad"><p>You are not following anyone yet.</p><p class="small muted">Open any researcher from <a href="/people/">People</a> or <a href="/people/network/">the network</a> and choose <b>Follow</b>. New discoveries of theirs will be marked here, and you can check their latest papers anywhere.</p></div>`;
      return;
    }
    const ix = await index();
    const oa = ks.filter(k => k[0] === "A");
    const rows = ks.map(k => {
      const p = s.people[k], d = ix[k];
      if (!d) return `<article class="panel pad fcard"><h3>${esc(p.n)}</h3><p class="small muted">No longer in the library.</p><button class="btn ghost sm follow" data-follow="${esc(k)}" data-name="${esc(p.n)}" data-url="${esc(p.u)}">Following ✓</button></article>`;
      const nw = new Set(fresh(p, d.i).map(i => i[0]));
      return `<article class="panel pad fcard"><div class="sechead"><h3><a href="${esc(d.u)}">${esc(d.n)}</a>${nw.size ? ` <span class="pill new">${nw.size} new</span>` : ""}</h3>`
        + `<button class="btn ghost sm follow" data-follow="${esc(k)}" data-name="${esc(d.n)}" data-url="${esc(d.u)}">Following ✓</button></div>`
        + `<p class="small muted">${esc(d.a || "")} · following since ${day(p.since)}</p><ul class="plain">`
        + [...d.i].sort((a, b) => b[3] < a[3] ? -1 : 1).map(i => `<li>${nw.has(i[0]) ? '<span class="pill new">new</span> ' : ""}<a href="${esc(i[2])}">${esc(i[1])}</a> <span class="xs muted">${day(i[3])}</span></li>`).join("")
        + `</ul>${latest && latest[k] ? `<h4>Latest anywhere</h4><ul class="plain">${latest[k].map(w => `<li><a href="${esc(w.u)}" rel="external noopener">${esc(w.t)}</a> <span class="xs muted">${day(w.d)}${w.v ? " · " + esc(w.v) : ""}</span></li>`).join("") || '<li class="small muted">Nothing in the last 90 days.</li>'}</ul>` : ""}</article>`;
    }).join("");
    app.innerHTML = `<div class="toolbar"><button class="btn sm" id="fLatest"${oa.length ? "" : " disabled"}>Check their latest papers</button> <button class="btn ghost sm" id="fSeen">Mark all as seen</button> <button class="btn ghost sm" id="fOpml" title="One file with every researcher's feed: import it into any feed reader">Feeds for a reader (OPML)</button></div>`
      + `<p class="small muted">“Check their latest papers” asks <a href="https://openalex.org" rel="external">OpenAlex</a> from your browser for work published in the last 90 days. Only the researchers’ public OpenAlex ids are sent.</p>`
      + `<div class="fgrid">${rows}</div>`;
    paint(app);
  }
  app?.addEventListener("click", async e => {
    if (e.target.id === "fOpml") {
      const ppl = Object.values(load().people).filter(p => /^\/people\/[^/]+\/$/.test(p.u || ""));
      const x = t => String(t ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
      const body = ppl.map(p => `<outline type="rss" text="${x(p.n)}" title="${x(p.n)}" xmlUrl="${x(location.origin + p.u + "feed.xml")}" htmlUrl="${x(location.origin + p.u)}"/>`).join("\n    ");
      CE.download("discover-following.opml", `<?xml version="1.0" encoding="UTF-8"?>\n<opml version="2.0">\n  <head><title>Following on Discover</title></head>\n  <body>\n    ${body}\n  </body>\n</opml>\n`, "text/x-opml");
      toast(`${ppl.length} feed${ppl.length === 1 ? "" : "s"} saved: import the file into your feed reader`);
    } else if (e.target.id === "fSeen") {
      const s = load(); Object.values(s.people).forEach(p => p.seen = new Date().toISOString()); save(s); render(); toast("All marked as seen");
    } else if (e.target.id === "fLatest") {
      const ids = Object.keys(load().people).filter(k => k[0] === "A");
      e.target.disabled = true; e.target.textContent = "Asking OpenAlex…";
      try {
        const since = new Date(Date.now() - 90 * 864e5).toISOString().slice(0, 10);
        latest = {};
        for (let i = 0; i < ids.length; i += 50) {
          const chunk = ids.slice(i, i + 50);
          const u = `https://api.openalex.org/works?filter=authorships.author.id:${chunk.join("|")},from_publication_date:${since}&sort=publication_date:desc&per_page=100&select=id,doi,title,publication_date,authorships,primary_location`;
          const r = await (await fetch(u)).json();
          for (const w of r.results || []) {
            for (const a of w.authorships || []) {
              const k = (a.author?.id || "").split("/").pop();
              if (chunk.includes(k)) (latest[k] ||= []).length < 6 && latest[k].push({ t: w.title, d: w.publication_date, u: /^https?:\/\//i.test(w.doi || w.id || "") ? (w.doi || w.id) : "https://openalex.org/", v: w.primary_location?.source?.display_name });
            }
          }
        }
        ids.forEach(k => latest[k] ||= []);
        render();
      } catch { e.target.disabled = false; e.target.textContent = "Check their latest papers"; toast("OpenAlex could not be reached. Try again later."); }
    }
  });
  render();
})();
