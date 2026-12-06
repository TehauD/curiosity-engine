(async () => {
  const q = document.getElementById("q"), out = document.getElementById("results");
  const idx = await (await fetch("/search.json")).json();
  const esc = s => s.replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const run = () => {
    const terms = q.value.toLowerCase().split(/\s+/).filter(Boolean);
    if (!terms.length) { out.innerHTML = `<p class="muted">${idx.length} discoveries indexed.</p>`; return; }
    const hits = idx.map(d => {
      const hay = [d.t, d.s, d.c.join(" "), d.p].join(" ").toLowerCase();
      let s = 0;
      for (const t of terms) { if (!hay.includes(t)) return null; s += d.t.toLowerCase().includes(t) ? 3 : 1; s += d.c.some(c => c.includes(t)) ? 2 : 0; }
      return [s, d];
    }).filter(Boolean).sort((a, b) => b[0] - a[0]).slice(0, 50);
    out.innerHTML = hits.length ? hits.map(([, d]) =>
      `<article class="card"><div class="meta">${esc(d.p)}</div><h3><a href="${d.u}">${esc(d.t)}</a></h3><p>${esc(d.s)}</p></article>`).join("")
      : `<p class="muted">Nothing yet. The engine may find it soon.</p>`;
  };
  q.addEventListener("input", run);
  const pre = new URLSearchParams(location.search).get("q");
  if (pre) q.value = pre;
  run();
})();
