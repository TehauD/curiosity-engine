/* Evidence explorer (/evidence/): filter the claims table by trace state, evidence class, peer review, topic and text.
   Filters stay in the address bar (?trace=missing&topic=…) so a view can be shared. */
(() => {
  const table = document.getElementById("evtable");
  if (!table) return;
  const ctl = [...document.querySelectorAll(".evtools [data-f]")], count = document.getElementById("evCount");
  const rows = [...table.tBodies[0].rows];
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
    const u = new URLSearchParams();
    ctl.forEach(c => { if (c.value.trim()) u.set(c.dataset.f, c.value.trim()); });
    history.replaceState(null, "", u.toString() ? `?${u}` : location.pathname);
  };
  ctl.forEach(c => c.addEventListener(c.tagName === "INPUT" ? "input" : "change", apply));
  apply();
})();
