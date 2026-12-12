/* Ingenuity page: hover the timeline's landmarks; filter rows and cards by what each capability took. */
(() => {
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  document.querySelectorAll(".itl .lm").forEach(c => {
    c.addEventListener("mousemove", ev => window.Charts && Charts.showTip(`<b>${esc(c.dataset.d)}</b><div><strong>${esc(c.dataset.t)}</strong></div><div class="small" style="max-width:280px">${esc(c.dataset.l)}</div>${c.dataset.s ? `<div class="small muted">Source: ${esc(c.dataset.s)}</div>` : ""}`, ev));
    c.addEventListener("mouseleave", () => window.Charts && Charts.hideTip());
  });
  const chips = [...document.querySelectorAll(".fchip.trait")], clear = document.querySelector(".trait-clear");
  let on = null;
  const apply = () => {
    chips.forEach(b => b.classList.toggle("on", b.dataset.trait === on));
    document.querySelectorAll(".itl .row, .cap").forEach(el => el.classList.toggle("dim", !!on && !el.dataset.traits.split(" ").includes(on)));
    if (clear) clear.hidden = !on;
  };
  chips.forEach(b => b.addEventListener("click", () => { on = on === b.dataset.trait ? null : b.dataset.trait; apply(); }));
  clear?.addEventListener("click", () => { on = null; apply(); });
})();
