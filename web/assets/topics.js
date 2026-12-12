/* Topics page: select a topic or a tie to see what bridges them. Works by mouse, touch and keyboard. */
(() => {
  const pick = document.querySelector(".bpick");
  pick?.addEventListener("submit", ev => {
    ev.preventDefault();
    const order = pick.dataset.order.split(" "), a = pick.querySelector("#bpa").value, b = pick.querySelector("#bpb").value;
    if (a === b) { pick.querySelector("#bpb").focus(); return; }
    const [x, y] = [a, b].sort((p, q) => order.indexOf(p) - order.indexOf(q));
    location.href = `/topics/${x}/${y}/`;
  });
})();
(() => {
  const src = document.getElementById("tgdata"), panel = document.querySelector(".tgpanel"), svg = document.querySelector("svg.tg");
  if (!src || !panel || !svg) return;
  const D = JSON.parse(src.textContent), T = D.topics, Es = D.edges;
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const chip = t => `<a class="chip" style="--c:${T[t].c}" href="${T[t].url}">${esc(T[t].name)}</a>`;
  const mat = t => `<span class="mat ${T[t].key}" title="${esc(T[t].meaning)}">${esc(T[t].label)}</span>`;
  const concepts = e => e.concepts.length ? `<p class="tags">${e.concepts.map(c => `<a class="tag" href="${c[2]}">${esc(c[0])}<b>${c[1]}</b></a>`).join(" ")}</p>` : `<p class="muted small">No shared concepts yet.</p>`;
  const links = e => e.links.length ? `<ul class="plain small">${e.links.map(l => `<li><a href="${l.au}">${esc(l.a)}</a> <span class="muted">${esc(l.rel)}</span> <a href="${l.bu}">${esc(l.b)}</a></li>`).join("")}</ul>` : "";
  const nodes = [...svg.querySelectorAll(".tn")], paths = [...svg.querySelectorAll(".te")];
  const reveal = () => { if (innerWidth < 980) panel.scrollIntoView({ block: "nearest", behavior: "smooth" }); };
  const focus = (keepT, keepE) => {
    if (keepT != null || keepE != null) reveal();
    svg.classList.toggle("sel", keepT != null || keepE != null);
    nodes.forEach(n => n.classList.toggle("on", n.dataset.t === keepT || (keepE != null && [Es[keepE].a, Es[keepE].b].includes(n.dataset.t))));
    paths.forEach(p => { const e = Es[+p.dataset.e]; p.classList.toggle("on", keepE != null ? +p.dataset.e === keepE : keepT != null && (e.a === keepT || e.b === keepT)); });
  };
  function showTopic(t) {
    const mine = Es.filter(e => e.a === t || e.b === t).slice(0, 5);
    focus(t, null);
    panel.innerHTML = `<div class="kicker">Topic</div><h3><a href="${T[t].url}">${esc(T[t].name)}</a></h3><p>${mat(t)} <span class="muted small">${esc(T[t].meaning)}</span></p>
      <p class="small">${T[t].n} discoveries · ${T[t].cross} cross-topic links · ${T[t].q} open questions</p>
      ${mine.length ? `<div class="kicker" style="margin-top:.8rem">Strongest ties</div>` + mine.map((e, i) => { const o = e.a === t ? e.b : e.a;
        return `<div class="tie"><button class="linkish" data-e="${Es.indexOf(e)}">${esc(T[o].name)}</button> <span class="muted small">${e.nc} concept${e.nc === 1 ? "" : "s"} · ${e.nl} link${e.nl === 1 ? "" : "s"}</span>
          <div class="small muted">${e.concepts.slice(0, 3).map(c => esc(c[0])).join(" · ")}</div></div>`; }).join("") : `<p class="muted small">No ties to other topics yet.</p>`}
      <p><a href="${T[t].url}">Open ${esc(T[t].name)} →</a> <span class="muted small">· its bridges to every other topic are listed there</span></p>`;
    panel.querySelectorAll("[data-e]").forEach(b => b.addEventListener("click", () => showEdge(+b.dataset.e)));
  }
  function showEdge(i) {
    const e = Es[i];
    focus(null, i);
    panel.innerHTML = `<div class="kicker">Tie</div><p>${chip(e.a)} ↔ ${chip(e.b)}</p>
      <div class="kicker" style="margin-top:.6rem">Bridging concepts · ${e.nc}</div>${concepts(e)}
      ${e.nl ? `<div class="kicker" style="margin-top:.6rem">Written links · ${e.nl}</div>${links(e)}` : `<p class="muted small">No written links between them yet; the tie is shared concepts only.</p>`}
      <p><a class="btn sm" href="${e.url}">Explore this bridge →</a></p>`;
  }
  nodes.forEach(n => {
    n.addEventListener("click", () => showTopic(n.dataset.t));
    n.addEventListener("keydown", ev => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); showTopic(n.dataset.t); } });
  });
  svg.querySelectorAll(".hit").forEach(h => {
    h.addEventListener("click", () => showEdge(+h.dataset.e));
    h.addEventListener("mousemove", ev => { const e = Es[+h.dataset.e]; window.Charts && Charts.showTip(`<b>${esc(T[e.a].name)} ↔ ${esc(T[e.b].name)}</b><div class="r">Shared concepts<span>${e.nc}</span></div><div class="r">Written links<span>${e.nl}</span></div>`, ev); });
    h.addEventListener("mouseleave", () => window.Charts && Charts.hideTip());
  });
  svg.addEventListener("click", ev => { if (ev.target === svg) { focus(null, null); } });
  window.CEtopics = { showTopic, showEdge, edges: () => Es.length };
})();
