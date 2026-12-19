/* Evidence explorer (/evidence/): filter the claims table by trace state, evidence class, peer review, topic and text.
   Filters stay in the address bar (?trace=missing&topic=…) so a view can be shared. */
(() => {
  const table = document.getElementById("evtable");
  if (!table) return;
  const ctl = [...document.querySelectorAll(".evtools [data-f]")], count = document.getElementById("evCount");
  const rows = [...table.tBodies[0].rows];
  // The summary bar: each part filters the table to that trace state.
  document.getElementById("evBar")?.addEventListener("click", e => {
    const a = e.target.closest("[data-trace]"); if (!a) return; e.preventDefault();
    const sel = ctl.find(c => c.dataset.f === "trace"); if (!sel) return;
    sel.value = sel.value === a.dataset.trace ? "" : a.dataset.trace; apply();
    table.scrollIntoView({ behavior: "smooth", block: "start" });
  });
  const q = new URLSearchParams(location.search);
  ctl.forEach(c => { if (q.has(c.dataset.f)) c.value = q.get(c.dataset.f); });
  const apply = () => {
    const f = Object.fromEntries(ctl.map(c => [c.dataset.f, c.value.trim().toLowerCase()]));
    let n = 0;
    for (const r of rows) {
      const ok = (!f.trace || r.dataset.trace === f.trace) && (!f.class || r.dataset.class === f.class) && (!f.peer || r.dataset.peer.toLowerCase() === f.peer)
        && (!f.topic || r.dataset.topic === f.topic) && (!f.q || r.textContent.toLowerCase().includes(f.q));
      r.hidden = !ok;
      n += ok;
    }
    count.textContent = `${n.toLocaleString()} of ${rows.length.toLocaleString()} claims`;
    document.querySelectorAll("#evBar [data-trace]").forEach(a => a.setAttribute("aria-pressed", String(f.trace === a.dataset.trace)));
    CE.pager(table, true);
    const u = new URLSearchParams();
    ctl.forEach(c => { if (c.value.trim()) u.set(c.dataset.f, c.value.trim()); });
    history.replaceState(null, "", u.toString() ? `?${u}` : location.pathname);
  };
  ctl.forEach(c => c.addEventListener(c.tagName === "INPUT" ? "input" : "change", apply));
  apply();
})();
