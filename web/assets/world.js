// World page: switch layers, filter by domain, and open what was done in (or is about) a country, institution or place.
(function () {
  var el = document.getElementById("wdata"), root = document.querySelector(".world");
  if (!el || !root) return;
  var D = JSON.parse(el.textContent), svg = root.querySelector("svg"), panel = root.querySelector(".wpanel"), tip = root.querySelector(".wtip");
  var T = {}; D.topics.forEach(function (t) { T[t[0]] = t; });
  var on = new Set();   // domains shown; empty = all
  var esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); };
  var keep = function (i) { return !on.size || on.has(D.items[i][2]); };
  var sel = function (xs) { return (xs || []).filter(keep); };
  var step = function (n) { return D.breaks.filter(function (b) { return n >= b; }).length; };
  var layer = function () { return root.dataset.layer; };
  var count = function (n, one, many) { return n + " " + (n === 1 ? one : many); };

  function paint() {
    svg.querySelectorAll("[data-a2]").forEach(function (p) {
      var a2 = p.dataset.a2, n = sel(D.done[a2]).length, s = sel(D.studied[a2]).length;
      p.setAttribute("class", (p.tagName === "circle" ? "tiny " : "") + "c" + step(n) + (s ? " s" : ""));
      if (p.hasAttribute("tabindex")) {
        p.setAttribute("aria-label", (D.names[a2] || a2) + ": " + count(n, "discovery", "discoveries") + " done there, " + s + " about it");
      }
    });
    svg.querySelectorAll("[data-i]").forEach(function (c) {
      var r = D.inst[c.dataset.i], n = sel(r[3]).length;
      c.style.display = n ? "" : "none";
      c.setAttribute("tabindex", n && layer() === "done" ? "0" : "-1");
    });
    svg.querySelectorAll("[data-p]").forEach(function (c) {
      var r = D.places[c.dataset.p], xs = sel(r[4]);
      c.style.display = xs.length ? "" : "none";
      c.setAttribute("tabindex", xs.length && layer() === "studied" ? "0" : "-1");
      if (xs.length) {
        var cnt = {}, best = null;
        xs.forEach(function (i) { var k = D.items[i][2]; cnt[k] = (cnt[k] || 0) + 1; if (!best || cnt[k] > cnt[best]) best = k; });
        c.style.setProperty("--c", T[best] ? T[best][2] : "var(--t8)");
      }
    });
  }

  function items(xs, max) {
    xs = sel(xs); max = max || 12;
    if (!xs.length) return '<p class="small muted">None in the domains shown.</p>';
    return '<ul class="plain wlist">' + xs.slice(0, max).map(function (i) {
      var it = D.items[i], t = T[it[2]];
      return '<li><i class="dot" style="background:' + (t ? t[2] : "var(--t8)") + '" title="' + esc(t ? t[1] : "") + '"></i><a href="' + esc(it[1]) + '">' + esc(it[0]) + "</a></li>";
    }).join("") + "</ul>" + (xs.length > max ? '<p class="small muted">and ' + (xs.length - max) + " more</p>" : "");
  }
  var btn = function (kind, id, label) { return '<button type="button" class="linkish" data-open="' + kind + ":" + esc(id) + '">' + esc(label) + "</button>"; };

  function show(kind, id, push) {
    var h = "";
    svg.querySelectorAll(".sel").forEach(function (x) { x.classList.remove("sel"); });
    if (kind === "c") {
      var a2 = id, name = D.names[a2] || a2, done = sel(D.done[a2]), about = sel(D.studied[a2]);
      var inst = Object.keys(D.inst).filter(function (k) { return D.inst[k][2] === a2 && sel(D.inst[k][3]).length; })
        .sort(function (a, b) { return sel(D.inst[b][3]).length - sel(D.inst[a][3]).length; });
      var pls = Object.keys(D.places).filter(function (k) { return D.places[k][1] === a2 && sel(D.places[k][4]).length; });
      h = '<div class="kicker">Country</div><h2>' + esc(name) + "</h2>"
        + "<h3>Done here <span class=\"muted\">" + done.length + "</span></h3>" + (done.length ? '<p class="small muted">Discoveries with an author based in ' + esc(name) + ".</p>" + items(D.done[a2]) : '<p class="small muted">No author based here' + (on.size ? " in the domains shown" : "") + ".</p>")
        + (inst.length ? '<h3>Institutions <span class="muted">' + inst.length + "</span></h3><ul class=\"plain small\">" + inst.slice(0, 10).map(function (k) { return "<li>" + btn("i", k, D.inst[k][0]) + ' <span class="muted">' + sel(D.inst[k][3]).length + "</span></li>"; }).join("") + "</ul>" + (inst.length > 10 ? '<p class="small muted">and ' + (inst.length - 10) + " more</p>" : "") : "")
        + "<h3>About places here <span class=\"muted\">" + about.length + "</span></h3>" + (pls.length ? '<ul class="plain small">' + pls.map(function (k) { return "<li>" + btn("p", k, D.places[k][0]) + ' <span class="muted">' + sel(D.places[k][4]).length + "</span></li>"; }).join("") + "</ul>" + items(D.studied[a2]) : '<p class="small muted">None yet.</p>');
      svg.querySelectorAll('[data-a2="' + a2 + '"]').forEach(function (x) { x.classList.add("sel"); });
    } else if (kind === "i") {
      var r = D.inst[id]; if (!r) return;
      h = '<div class="kicker">Institution</div><h2>' + esc(r[0]) + "</h2><p class=\"small\">" + esc(r[1] || "") + (r[2] && D.names[r[2]] ? (r[1] ? ", " : "") + btn("c", r[2], D.names[r[2]]) : "") + "</p>"
        + "<h3>Done here <span class=\"muted\">" + sel(r[3]).length + "</span></h3>" + items(r[3]);
      var ci = svg.querySelector('[data-i="' + id + '"]'); if (ci) ci.classList.add("sel");
    } else if (kind === "p") {
      var p = D.places[id]; if (!p) return;
      var how = p[3] ? '<a href="' + esc(p[3]) + '" rel="external nofollow noopener">Located on Wikipedia</a>' : (p[2] === "approximate" ? "Located by the reading model's estimate" : "Only its country is known");
      var from = {}; sel(p[4]).forEach(function (i) { (D.from[i] || []).forEach(function (c) { from[c] = (from[c] || 0) + 1; }); });
      var fk = Object.keys(from).sort(function (a, b) { return from[b] - from[a]; });
      h = '<div class="kicker">Place</div><h2>' + esc(p[0]) + "</h2><p class=\"small\">" + (p[1] && D.names[p[1]] ? btn("c", p[1], D.names[p[1]]) + " · " : "") + how + "</p>"
        + "<h3>Discoveries about it <span class=\"muted\">" + sel(p[4]).length + "</span></h3>" + items(p[4])
        + (fk.length ? '<p class="small"><span class="muted">Studied by authors based in</span> ' + fk.map(function (c) { return btn("c", c, D.names[c] || c); }).join(", ")
          + (p[1] && !from[p[1]] ? ' <span class="muted">(none in ' + esc(D.names[p[1]] || p[1]) + ")</span>" : "") + "</p>" : "");
      var cp = svg.querySelector('[data-p="' + id + '"]'); if (cp) cp.classList.add("sel");
    }
    panel.innerHTML = h;
    if (push !== false && innerWidth <= 900 && panel.getBoundingClientRect().top > innerHeight - 80) {
      panel.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
    }
    if (push !== false) {
      var u = new URL(location.href); ["c", "inst", "place"].forEach(function (k) { u.searchParams.delete(k); });
      u.searchParams.set({ c: "c", i: "inst", p: "place" }[kind], id); history.replaceState(null, "", u);
    }
  }

  // ── events ──
  root.addEventListener("click", function (e) {
    var o = e.target.closest("[data-open]");
    if (o) { var kv = o.dataset.open.split(":"); show(kv[0], kv.slice(1).join(":")); return; }
    var t = e.target.closest("[data-p],[data-i],[data-a2]");
    if (!t || !svg.contains(t)) return;
    if (t.dataset.p) show("p", t.dataset.p); else if (t.dataset.i) show("i", t.dataset.i); else show("c", t.dataset.a2);
  });
  svg.addEventListener("keydown", function (e) {
    if ((e.key === "Enter" || e.key === " ") && e.target.matches("[data-p],[data-i],[data-a2]")) { e.preventDefault(); e.target.dispatchEvent(new MouseEvent("click", { bubbles: true })); }
  });
  function tipFor(t) {
    if (t.dataset.p) { var p = D.places[t.dataset.p]; return esc(p[0]) + " · " + count(sel(p[4]).length, "discovery", "discoveries"); }
    if (t.dataset.i) { var r = D.inst[t.dataset.i]; return esc(r[0]) + " · " + sel(r[3]).length + " done"; }
    var a2 = t.dataset.a2; if (!D.names[a2]) return "";
    return esc(D.names[a2]) + " · " + (layer() === "done" ? sel(D.done[a2]).length + " done there" : sel(D.studied[a2]).length + " about it");
  }
  svg.addEventListener("pointermove", function (e) {
    var t = e.target.closest("[data-p],[data-i],[data-a2]"), s = t && tipFor(t);
    if (!s) { tip.hidden = true; return; }
    var b = root.querySelector(".wfig").getBoundingClientRect();
    tip.innerHTML = s; tip.hidden = false;
    var x = e.clientX - b.left + 12, y = e.clientY - b.top + 12;
    if (x + tip.offsetWidth > b.width) x = e.clientX - b.left - tip.offsetWidth - 12;
    tip.style.left = x + "px"; tip.style.top = y + "px";
  });
  svg.addEventListener("pointerleave", function () { tip.hidden = true; });
  document.querySelectorAll('input[name="wlayer"]').forEach(function (r) {
    r.addEventListener("change", function () { if (r.checked) { root.dataset.layer = r.value; paint(); } });
  });
  document.querySelectorAll(".wfilter [data-k]").forEach(function (b) {
    b.addEventListener("click", function () {
      var k = b.dataset.k;
      if (!k) on.clear(); else if (on.has(k)) on.delete(k); else on.add(k);
      document.querySelectorAll(".wfilter [data-k]").forEach(function (x) {
        var a = x.dataset.k ? on.has(x.dataset.k) : !on.size;
        x.classList.toggle("on", a); x.setAttribute("aria-pressed", a ? "true" : "false");
      });
      paint();
      var cur = svg.querySelector(".sel");
      if (cur) cur.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
  });

  paint();
  var sc = root.querySelector(".wscroll");
  if (sc && sc.scrollWidth > sc.clientWidth) sc.scrollLeft = (sc.scrollWidth - sc.clientWidth) / 2;
  var q = new URLSearchParams(location.search);
  if (q.get("place") && D.places[q.get("place")]) {
    root.dataset.layer = "studied"; var rs = document.querySelector('input[name="wlayer"][value="studied"]'); if (rs) rs.checked = true; paint();
    show("p", q.get("place"), false);
  } else if (q.get("inst") && D.inst[q.get("inst")]) {
    root.dataset.layer = "done"; var rd = document.querySelector('input[name="wlayer"][value="done"]'); if (rd) rd.checked = true; paint();
    show("i", q.get("inst"), false);
  } else if (q.get("c") && D.names[q.get("c")]) show("c", q.get("c"), false);
})();
