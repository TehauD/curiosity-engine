/* Blind review of link pairs (/review/). Choices are kept in this browser (localStorage "ce.review") until sent; sending
   opens a prefilled issue on the repository, one line per pair, which the engine reads only when the site's owner
   opened it. What the models said about a pair is revealed only after a choice is made, so it cannot sway it. */
(() => {
  const el = document.getElementById("review-data");
  if (!el) return;
  const D = JSON.parse(el.textContent);
  const KEY = "ce.review";
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const load = () => { try { return JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch { return {}; } };
  const save = o => { try { localStorage.setItem(KEY, JSON.stringify(o)); } catch {} };
  const pk = p => `${p.a.id}|${p.b.id}`;
  const list = document.getElementById("revList"), count = document.getElementById("revCount"), send = document.getElementById("revSend");
  if (!D.pairs.length) return;
  const opts = [...D.kinds.map(k => ({ k: k.k, l: k.l, m: k.m })), { k: "none", l: "no real link", m: "only a shared topic, word or method" }];
  const side = (x, tag) => `<div class="revside"><div class="xs muted">${tag} · ${esc(x.tp)}</div><b>${esc(x.t)}</b><p class="small">${esc(x.s)}</p>`
    + (x.u ? `<a class="xs" href="${esc(x.u)}" rel="external nofollow noopener" target="_blank">source ↗</a>` : "") + `</div>`;
  const draw = () => {
    const st = load();
    list.innerHTML = D.pairs.map((p, i) => {
      const got = st[pk(p)];
      return `<li class="revpair${got ? " done" : ""}" data-i="${i}"><div class="revsides">${side(p.a, "First")}${side(p.b, "Second")}</div>`
        + `<div class="revask small">How does the first bear on the second?</div><div class="revopts" role="group" aria-label="Your reading of pair ${i + 1}">`
        + opts.map(o => `<button class="btn ghost sm" data-k="${o.k}" aria-pressed="${got === o.k}" title="${esc(o.m)}">${esc(o.l)}</button>`).join("")
        + `</div>${got ? `<p class="xs muted revsaid">${esc(p.said)}</p>` : ""}</li>`;
    }).join("");
    const n = D.pairs.filter(p => st[pk(p)]).length;
    count.textContent = `${n} of ${D.pairs.length} chosen`;
    send.disabled = !n;
  };
  list.addEventListener("click", e => {
    const b = e.target.closest("button[data-k]");
    if (!b) return;
    const p = D.pairs[+b.closest(".revpair").dataset.i], st = load();
    st[pk(p)] = st[pk(p)] === b.dataset.k ? undefined : b.dataset.k;
    save(st);
    draw();
  });
  send.addEventListener("click", () => {
    const st = load();
    const lines = D.pairs.filter(p => st[pk(p)]).map(p => `${p.a.id} | ${p.b.id} : ${st[pk(p)]}`);
    if (!lines.length || !D.issue) return;
    const u = new URL(D.issue);
    u.searchParams.set("body", "<!-- One line per pair: first | second : your reading. Reviewed blind on the site's review page. -->\n\n" + lines.join("\n") + "\n");
    window.open(u.toString(), "_blank", "noopener");
  });
  document.getElementById("revClear").addEventListener("click", () => { save({}); draw(); });
  draw();
})();
