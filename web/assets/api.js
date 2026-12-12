/* The API page's explorer: fetch an endpoint and show the start of its JSON. */
(() => {
  const sel = document.getElementById("apiPath"), out = document.getElementById("apiOut"), open = document.getElementById("apiOpen");
  if (!sel) return;
  const MAX = 6000;
  async function go() {
    const url = `/api/v1/${sel.value}`;
    open.href = url;
    out.textContent = "Fetching…";
    try {
      const r = await fetch(url);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const text = await r.text(), kb = (text.length / 1024).toFixed(0);
      let shown = text;
      if (/\.json(ld)?$/.test(sel.value)) shown = JSON.stringify(JSON.parse(text), null, 2);
      out.textContent = (shown.length > MAX ? shown.slice(0, MAX) + `\n… (${kb} KB in all; open raw for the rest)` : shown);
    } catch (e) { out.textContent = `Could not fetch ${url}: ${e.message}`; }
  }
  document.getElementById("apiGo").addEventListener("click", go);
  sel.addEventListener("change", go);
  go();
})();
