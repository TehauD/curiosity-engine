// A small force-directed map of the corpus. No dependencies.
(async () => {
  const data = await (await fetch("/graph.json")).json();
  const cv = document.getElementById("graph"), ctx = cv.getContext("2d"), tip = document.getElementById("tip");
  document.getElementById("legend").innerHTML = data.topics.map(t => `<span style="--c:${t.color}">${t.name}</span>`).join("");
  const css = getComputedStyle(document.documentElement);
  const ink = css.getPropertyValue("--ink").trim(), warn = css.getPropertyValue("--warn").trim(), line = css.getPropertyValue("--line").trim();
  const N = data.nodes.length;
  if (!N) { tip.style.display = "block"; tip.style.left = "1rem"; tip.style.top = "1rem"; tip.textContent = "The map appears once the engine has made its first discoveries."; return; }

  const nodes = data.nodes.map((n, i) => ({ ...n, x: Math.cos(i * 2.4) * Math.sqrt(i) * 30, y: Math.sin(i * 2.4) * Math.sqrt(i) * 30, vx: 0, vy: 0, deg: 0, nb: new Set() }));
  for (const [a, b] of data.edges) { nodes[a].deg++; nodes[b].deg++; nodes[a].nb.add(b); nodes[b].nb.add(a); }
  // Pull each topic towards its own region so clusters read clearly.
  const G = Math.max(1, data.topics.length);
  const home = g => ({ x: Math.cos(2 * Math.PI * g / G) * 220, y: Math.sin(2 * Math.PI * g / G) * 220 });

  let W, H, dpr, view = { x: 0, y: 0, k: 1 };
  const resize = () => { dpr = devicePixelRatio || 1; W = cv.clientWidth; H = cv.clientHeight; cv.width = W * dpr; cv.height = H * dpr; };
  resize(); addEventListener("resize", () => { resize(); draw(); });

  let alpha = 1;
  const step = () => {
    for (let i = 0; i < N; i++) {
      const a = nodes[i];
      for (let j = i + 1; j < N; j++) {
        const b = nodes[j]; let dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy + 0.01;
        if (d2 > 90000) continue;
        const f = 900 / d2; dx *= f; dy *= f; a.vx += dx; a.vy += dy; b.vx -= dx; b.vy -= dy;
      }
      const h = home(a.g); a.vx += (h.x - a.x) * 0.004; a.vy += (h.y - a.y) * 0.004;
    }
    for (const [i, j] of data.edges) {
      const a = nodes[i], b = nodes[j], dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 1, f = (d - 70) * 0.02 / d;
      a.vx += dx * f; a.vy += dy * f; b.vx -= dx * f; b.vy -= dy * f;
    }
    for (const n of nodes) { n.x += n.vx * alpha; n.y += n.vy * alpha; n.vx *= 0.55; n.vy *= 0.55; }
    alpha = Math.max(0.02, alpha * 0.985);
  };

  let hover = -1;
  const toScreen = n => [(n.x * view.k + view.x) + W / 2, (n.y * view.k + view.y) + H / 2];
  const radius = n => 3.5 + Math.sqrt(n.deg) * 2.2;
  function draw() {
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);
    for (const [i, j, rel] of data.edges) {
      const on = hover >= 0 && (i === hover || j === hover);
      const [x1, y1] = toScreen(nodes[i]), [x2, y2] = toScreen(nodes[j]);
      ctx.strokeStyle = rel === "contradicts" ? warn : (on ? ink : line);
      ctx.globalAlpha = hover >= 0 && !on ? 0.25 : 0.9; ctx.lineWidth = on ? 1.6 : 1;
      ctx.setLineDash(rel === "contradicts" ? [4, 3] : []);
      ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
    }
    ctx.setLineDash([]);
    nodes.forEach((n, i) => {
      const [x, y] = toScreen(n), dim = hover >= 0 && i !== hover && !nodes[hover].nb.has(i);
      ctx.globalAlpha = dim ? 0.25 : 1; ctx.fillStyle = data.topics[n.g]?.color || ink;
      ctx.beginPath(); ctx.arc(x, y, radius(n) * Math.sqrt(view.k), 0, 7); ctx.fill();
    });
    ctx.globalAlpha = 1;
  }
  let ticks = 0, touched = false;
  const fit = () => {
    let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
    for (const n of nodes) { x0 = Math.min(x0, n.x); x1 = Math.max(x1, n.x); y0 = Math.min(y0, n.y); y1 = Math.max(y1, n.y); }
    const k = Math.min(3, 0.9 * Math.min(W / (x1 - x0 + 40), H / (y1 - y0 + 40)));
    view = { k, x: -(x0 + x1) / 2 * k, y: -(y0 + y1) / 2 * k };
  };
  const loop = () => { if (ticks++ < 400) { step(); if (!touched) fit(); draw(); requestAnimationFrame(loop); } };
  loop();

  const pick = (mx, my) => {
    let best = -1, bd = 1e9;
    nodes.forEach((n, i) => { const [x, y] = toScreen(n), d = Math.hypot(x - mx, y - my); if (d < bd && d < radius(n) * Math.sqrt(view.k) + 6) { bd = d; best = i; } });
    return best;
  };
  let drag = null, moved = false;
  cv.addEventListener("pointerdown", e => { touched = true; drag = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y }; moved = false; cv.setPointerCapture(e.pointerId); });
  cv.addEventListener("pointermove", e => {
    const r = cv.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
    if (drag) { const dx = e.clientX - drag.x, dy = e.clientY - drag.y; if (Math.abs(dx) + Math.abs(dy) > 3) moved = true; view.x = drag.vx + dx; view.y = drag.vy + dy; draw(); return; }
    const h = pick(mx, my);
    if (h !== hover) { hover = h; draw(); }
    if (h >= 0) { tip.style.display = "block"; tip.textContent = nodes[h].t; tip.style.left = Math.min(mx + 12, W - 270) + "px"; tip.style.top = (my + 12) + "px"; cv.style.cursor = "pointer"; }
    else { tip.style.display = "none"; cv.style.cursor = "grab"; }
  });
  cv.addEventListener("pointerup", e => {
    const r = cv.getBoundingClientRect();
    if (!moved) { const h = pick(e.clientX - r.left, e.clientY - r.top); if (h >= 0) location.href = nodes[h].u; }
    drag = null;
  });
  cv.addEventListener("wheel", e => {
    e.preventDefault(); touched = true;
    const r = cv.getBoundingClientRect(), mx = e.clientX - r.left - W / 2, my = e.clientY - r.top - H / 2;
    const k = Math.min(6, Math.max(0.2, view.k * Math.exp(-e.deltaY * 0.0015)));
    view.x = mx - (mx - view.x) * k / view.k; view.y = my - (my - view.y) * k / view.k; view.k = k; draw();
  }, { passive: false });
})();
