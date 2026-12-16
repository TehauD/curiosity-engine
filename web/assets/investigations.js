/* Following investigations. The list lives in this browser only (localStorage "ce.inv"): for each followed question,
   the version and evidence count last seen. The Investigations page lists them and marks those that moved since. */
(() => {
  const KEY = "ce.inv";
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const load = () => { try { return JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch { return {}; } };
  const save = s => { try { localStorage.setItem(KEY, JSON.stringify(s)); } catch {} };
  const toast = m => window.CE?.toast ? CE.toast(m) : null;
  const IDX = (() => { try { return JSON.parse(document.getElementById("inv-index")?.textContent || "null"); } catch { return null; } })();
  // On an investigation: the follow button, and mark what is current as seen.
  const btn = document.querySelector("[data-follow-inv]");
  if (btn) {
    const id = btn.dataset.followInv;
    const paint = () => { const on = !!load()[id]; btn.setAttribute("aria-pressed", on); btn.textContent = on ? "Following ✓" : "Follow"; };
    btn.addEventListener("click", () => {
      const s = load();
      if (s[id]) { delete s[id]; toast("Stopped following"); }
      else { s[id] = { v: +btn.dataset.v || 0, n: +btn.dataset.n || 0, at: new Date().toISOString() }; toast("Following: it is listed on Investigations, marked when it moves"); }
      save(s); paint();
    });
    const s = load();
    if (s[id]) { s[id] = { ...s[id], v: +btn.dataset.v || 0, n: +btn.dataset.n || 0, seen: new Date().toISOString() }; save(s); }
    paint();
  }
  // On the index: the investigations followed here, those that moved first.
  const box = document.getElementById("invFollowing"), list = document.getElementById("invFollowList");
  if (box && list && IDX) {
    const s = load();
    const rows = Object.entries(s).filter(([id]) => IDX[id]).map(([id, was]) => {
      const now = IDX[id], moved = now.v > (was.v || 0) || now.n > (was.n || 0);
      return { id, now, was, moved };
    }).sort((a, b) => b.moved - a.moved);
    if (rows.length) {
      box.hidden = false;
      list.innerHTML = rows.map(r => `<li><a href="${esc(r.now.u)}">${esc(r.now.t)}</a> `
        + (r.moved ? `<span class="tag">moved: ${r.now.n - (r.was.n || 0) > 0 ? `${r.now.n - (r.was.n || 0)} new piece${r.now.n - (r.was.n || 0) === 1 ? "" : "s"} of evidence` : "reframed"}</span>` : `<span class="xs muted">no change since you looked</span>`)
        + `</li>`).join("");
    }
  }
})();
