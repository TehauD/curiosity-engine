/* Browser checks of a built site: every main page loads without script errors, and the map's forms really spread
   discoveries out (the kind of bug that flattened the sphere and time forms). Usage: node tests/pages.js <site dir> */
const { chromium } = require("playwright");
const serve = require("./serve.js");
const path = require("path");

const site = path.resolve(process.argv[2] || "public");
const PORT = 8800 + Math.floor(Math.random() * 100);
const base = `http://127.0.0.1:${PORT}`;
const fails = [];
const fail = m => { fails.push(m); console.log("FAIL", m); };
const PAGES = ["/", "/api/", "/people/", "/people/network/", "/people/following/", "/today/", "/thesis/", "/ingenuity/", "/library/", "/questions/", "/uncharted/", "/horizon/", "/world/",
  "/conversation/", "/analysis/", "/topics/", "/observatory/", "/simulate/", "/methods/", "/evidence/", "/review/", "/investigations/", "/explore/", "/for-you/", "/atlas/"];
// One of each kind of detail page too (a discovery, a researcher, a topic), picked from the build.
const fs = require("fs");
for (const dir of ["d", "people", "topics"]) {
  const sub = serve.pages(site, dir).find(n => !["network", "following"].includes(n));
  if (sub) PAGES.push(`/${dir}/${sub}/`); else fail(`no ${dir}/ detail page was built`);
}

(async () => {
  const srv = await serve.start(site, PORT);  // files first, then the site's Worker, as on Cloudflare
  const b = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  try {
    for (const theme of ["light", "dark"]) {
      const ctx = await b.newContext({ viewport: { width: 1280, height: 860 } });
      await ctx.addInitScript(t => localStorage.setItem("ce.prefs", JSON.stringify({ theme: t })), theme);
      const p = await ctx.newPage();
      let errs = [];
      p.on("pageerror", e => errs.push(e.message));
      p.on("console", m => m.type() === "error" && !/favicon|Failed to load resource/.test(m.text()) && errs.push(m.text()));
      for (const u of PAGES) {
        errs = [];
        const r = await p.goto(base + u, { waitUntil: "load" });
        if (!r || r.status() !== 200) fail(`${theme} ${u}: HTTP ${r && r.status()}`);
        await p.waitForTimeout(u === "/" ? 4000 : 600);
        if (u === "/people/network/") await p.waitForFunction(() => window.CEnet && CEnet.settled, null, { timeout: 75000 }).catch(() => fail(`${theme} ${u}: the layout did not settle`));   // a slow runner draws far fewer frames
        if (errs.length) fail(`${theme} ${u}: ${errs.slice(0, 3).join(" | ")}`);
      }
      await ctx.close();
    }

    // Responsive layout: no page scrolls sideways on the narrowest phones, a common phone or a small tablet, and the
    // header stays one row.
    for (const w of [320, 375, 768]) {
      const ctx = await b.newContext({ viewport: { width: w, height: 760 } });
      await ctx.addInitScript(() => localStorage.setItem("ce:mapSeen", "1"));
      const rp = await ctx.newPage();
      for (const u of PAGES) {
        await rp.goto(base + u, { waitUntil: "load" }); await rp.waitForTimeout(u === "/" ? 1200 : 300);
        const r = await rp.evaluate(() => ({ sw: document.documentElement.scrollWidth, vw: document.documentElement.clientWidth,
          hdr: document.querySelector("header.top")?.getBoundingClientRect().height || 0 }));
        if (r.sw > r.vw + 1) fail(`${w}px ${u}: the page scrolls sideways (${r.sw}px wide)`);
        if (r.hdr > 72) fail(`${w}px ${u}: the header wraps (${Math.round(r.hdr)}px tall)`);
      }
      await ctx.close();
    }

    // The map: every form must place discoveries apart, and the timeline must order them.
    const p = await (await b.newContext({ viewport: { width: 1280, height: 860 } })).newPage();
    await p.goto(base + "/");
    await p.waitForFunction(() => window.CEmap, null, { timeout: 20000 });
    // Time is the default form on a first visit, with a day for every ring and a "now" disc that follows the timeline.
    if ((await p.evaluate(() => CEmap.form())) !== "spiral") fail(`map: opened in ${await p.evaluate(() => CEmap.form())}, not the time spiral`);
    await p.waitForFunction(() => window.CEtime, null, { timeout: 10000 }).catch(() => fail("map: no timeline"));
    const t = await p.evaluate(() => { const top = CEtime.nowY(), n = CEmap.items().length; CEtime.set(1); const bottom = CEtime.nowY(); CEtime.set(n);
      return { top, bottom, days: CEtime.days().length, upto: CEtime.upto(), n, rib: document.getElementById("timeRib").width }; });
    if (!(t.top > t.bottom)) fail(`map: the now disc does not rise with time (${t.bottom} → ${t.top})`);
    if (t.days < 1 || t.upto !== t.n) fail(`map: timeline days ${t.days}, upto ${t.upto}/${t.n}`);
    if (!t.rib) fail("map: the timeline ribbon was not drawn");
    // Stretched time: height only ever rises with rank; each of the recent days has more room than an older one, the older
    // days together stay within about two fifths of the spiral, and every recent day and every older week is labelled.
    const st = await p.evaluate(() => { const n = CEmap.items().length, B = CEtime.bands(), k = CEtime.recent(), old = B.length - k;
      let mono = true; for (let r = 1; r < n; r++) if (CEtime.band(r) < CEtime.band(r - 1) - 1e-9) mono = false;
      const h = B.map(b => b[1] - b[0]), m = CEtime.marks();
      return { mono, k, old, minRecent: Math.min(...h.slice(old)), maxOld: old ? Math.max(...h.slice(0, old)) : 0, oldShare: old ? B[old][0] : 0,
        dayLabels: m.filter(x => !/–/.test(x.t)).length, weekLabels: m.filter(x => /–/.test(x.t)).length, top: B[B.length - 1][1] }; });
    if (!st.mono) fail("map: the time spiral's height does not rise with time");
    if (st.old && !(st.minRecent > st.maxOld)) fail(`map: a recent day has no more room than an older one ${JSON.stringify(st)}`);
    if (st.old && !(st.oldShare <= 0.45)) fail(`map: the older days take ${Math.round(st.oldShare * 100)}% of the spiral`);
    if (Math.abs(st.top - 1) > 1e-9 || st.dayLabels < st.k || (st.old >= 7 && st.weekLabels < Math.floor(st.old / 7))) fail(`map: spiral labels ${JSON.stringify(st)}`);
    // Emerging hubs: drawn on the spiral, fewer early in the timeline, and one can be focused from the panel.
    await p.waitForFunction(() => !window.CEhubs || !CEhubs.n || CEhubs.labels().some(l => l.show), null, { timeout: 15000 }).catch(() => {});
    const hb = await p.evaluate(() => { if (!window.CEhubs || !CEhubs.n) return null; const full = CEhubs.drawn(), overlaps = CEhubs.overlaps(), shown = CEhubs.labels().filter(l => l.show).length; CEtime.set(2); const early = CEhubs.drawn();
      CEtime.set(CEmap.items().length); CEhubs.focus(0); return { full, early, sel: CEhubs.sel(), overlaps, shown }; });
    if (hb && !(hb.full > 0 && hb.early < hb.full && hb.sel === 0 && hb.overlaps === 0 && hb.shown > 0)) fail(`map: hubs ${JSON.stringify(hb)}`);
    // Layout: a preset moves the panels, a panel dragged by its title bar stays where it was dropped (and after a
    // reload), it is not folded by the drag, and Reset puts everything back.
    {
      const rect = q => p.evaluate(q => { const r = document.querySelector(q).getBoundingClientRect(); return { l: r.left, t: r.top, w: r.width, h: r.height }; }, q);
      await p.evaluate(() => document.querySelector("#inspector:not([hidden]) .x")?.click());   // an open card hides the key
      const f0 = await rect("#today");
      await p.click("#layoutBtn"); await p.click('[data-lay="mirror"]');
      const fm = await rect("#today"), km = await rect("#mapLegend");
      if (!(fm.l < 100 && km.l > 900)) fail(`map: the mirrored layout did not swap the panels (${JSON.stringify({ fm, km })})`);
      await p.click('[data-lay="standard"]'); await p.keyboard.press("Escape");
      if (!(await p.evaluate(() => document.getElementById("layoutPop").hidden))) fail("map: Escape did not close the layout menu");
      const tg = await rect("#todayToggle");
      await p.mouse.move(tg.l + 30, tg.t + tg.h / 2); await p.mouse.down(); await p.mouse.move(tg.l - 170, tg.t + 40, { steps: 6 }); await p.mouse.up();
      const fd = await rect("#today"), shut = await p.evaluate(() => document.getElementById("today").classList.contains("closed"));
      if (!(Math.abs(fd.l - (f0.l - 200)) < 12) || shut) fail(`map: dragging the feed ${JSON.stringify({ f0, fd, shut })}`);
      await p.reload(); await p.waitForFunction(() => window.CEmap, null, { timeout: 20000 });
      const fr = await rect("#today");
      if (Math.abs(fr.l - fd.l) > 2 || Math.abs(fr.t - fd.t) > 2) fail(`map: a moved panel was not kept (${JSON.stringify({ fd, fr })})`);
      await p.click("#layoutBtn"); await p.click("[data-lay-reset]");
      const fz = await rect("#today"), lay = await p.evaluate(() => CElayout.get());
      if (Math.abs(fz.l - f0.l) > 2 || Object.keys(lay.p).length || lay.preset !== "standard") fail(`map: Reset left ${JSON.stringify({ fz, lay })}`);
    }
    // Labels a few at a time: no more than the budget, none overlapping, and a swap names something else.
    await p.keyboard.press("Escape"); await p.waitForTimeout(300);
    const lb = await p.evaluate(() => { const a = CEmap.labels(), b = CEmap.rotate(), c = CEmap.labels(); return { a, b, c }; });
    if (!(lb.a.on <= lb.a.budget && lb.a.on > 0 && lb.a.overlaps === 0 && lb.c.overlaps === 0)) fail(`map: labels ${JSON.stringify(lb.a)}`);
    if (lb.a.on === lb.a.budget && lb.a.keys.join() === lb.b.join()) fail(`map: a swap left the same labels (${lb.b.join(", ")})`);
    const ranks = await p.evaluate(() => CEmap.items().map(n => n.rank));
    const n = ranks.length;
    if (n < 2) fail(`map: only ${n} discoveries`);
    if (new Set(ranks).size !== n) fail(`map: timeline ranks are not distinct (${new Set(ranks).size} of ${n})`);
    const spread = a => { const m = a.reduce((s, v) => s + v, 0) / a.length; return Math.sqrt(a.reduce((s, v) => s + (v - m) ** 2, 0) / a.length); };
    for (const f of ["torus", "sphere", "spiral", "field", "argument", "earth"]) {
      const P = await p.evaluate(f => CEmap.targets(f), f);
      if (P.some(q => !q || ![q.x, q.y, q.z].every(Number.isFinite))) { fail(`map ${f}: a discovery has no position`); continue; }
      const sx = spread(P.map(q => q.x)), sy = spread(P.map(q => q.y)), sz = spread(P.map(q => q.z));
      const big = Math.max(sx, sy, sz);
      // Time sets the height in the sphere and spiral: their vertical spread must be real, not a flat layer.
      // On Earth, discoveries spread east to west and north to south, not along one line.
      if (f === "earth" && Math.min(sx, sz) < big * 0.15) fail(`map earth: not spread over the map (sd x ${sx.toFixed(1)}, z ${sz.toFixed(1)})`);
      if (["sphere", "spiral"].includes(f) && sy < big * 0.25) fail(`map ${f}: flat in height (sd y ${sy.toFixed(1)} vs ${big.toFixed(1)})`);
      if (big < 1) fail(`map ${f}: everything in one place`);
    }

    // Accessibility: the map is a labelled picture, with the same content as text first in the page; a discovery
    // opened from the keyboard opens in the feed and moves focus to its headline (or to the card's heading).
    const a11y = await p.evaluate(() => ({ role: document.getElementById("mind").getAttribute("role"), h1: document.querySelector("#mapText h1")?.textContent || "",
      links: document.querySelectorAll("#mapText ol a").length }));
    if (a11y.role !== "img" || !a11y.h1 || a11y.links < 1) fail(`map: text alternative ${JSON.stringify(a11y)}`);
    await p.focus("#find"); await p.keyboard.type(await p.evaluate(() => CEmap.items().length ? document.querySelector("#mapText ol a").textContent.slice(0, 12) : ""));
    await p.keyboard.press("Enter"); await p.waitForTimeout(400);
    const focused = await p.evaluate(() => { const a = document.activeElement;
      return a?.closest("#inspector") ? a.tagName : a?.matches(".fc.open .fc-main") ? "FEED" : a?.id || a?.tagName; });
    if (focused !== "H2" && focused !== "FEED") fail(`map: keyboard selection left focus on ${focused}, not the opened discovery`);
    await p.keyboard.press("Escape"); await p.waitForTimeout(200);
    const back = await p.evaluate(() => document.activeElement?.id || document.activeElement?.tagName);
    if (back !== "find") fail(`map: closing the discovery left focus on ${back}, not the search box`);

    // The home page shows its poster before any script, and the first-visit intro grows the map to today.
    if (!(await p.evaluate(() => !document.getElementById("poster")))) fail("map: the poster did not hand over to the 3D map");

    // Everything drawn on the map can be chosen: a hub, a day's label, a domain's label and the "now" disc each open
    // their card when clicked where they are drawn; the key, the counts and Sample open theirs too.
    const pick = async (k, i, quiet) => {
      await p.goto(base + "/"); await p.waitForFunction(() => window.CEmap && CEmap.at, null, { timeout: 20000 }); await p.waitForTimeout(1500);
      await p.evaluate(() => CEmap.pauseOrbit());
      await p.waitForTimeout(700); // let camera damping settle before projecting a click
      let at = await p.evaluate(([k, i]) => CEmap.at(k, i), [k, i]);
      // A domain's name is shown in turn with the other labels, so it may not be on screen just now.
      if (!at) return quiet || k === "topic" ? null : fail(`map: no ${k} drawn on screen to click`);
      // Under Wren's panel, fold the panel away as a visitor would and look again; under any other panel it cannot be
      // clicked there, and the panels' own lists reach it instead.
      if (await p.evaluate(([x, y]) => !!document.elementFromPoint(x, y)?.closest("#today"), at)) {
        await p.click("#todayToggle"); await p.waitForTimeout(400);
        at = await p.evaluate(([k, i]) => CEmap.at(k, i), [k, i]);
        if (!at) return null;
      }
      if (!(await p.evaluate(([x, y]) => document.elementFromPoint(x, y)?.tagName === "CANVAS", at))) return null;
      const hit = await p.evaluate(([x, y]) => { const h = CEmap.pickAt(x, y); return h ? { k: h.k, i: h.i, g: h.g } : null; }, at);
      await p.mouse.move(at[0], at[1]); await p.waitForTimeout(300);   // the hover state is updated per frame
      await p.mouse.click(at[0], at[1]);
      await p.waitForFunction(() => CEmap.sel() != null, null, { timeout: 3000 }).catch(() => {});
      await p.waitForTimeout(300);
      if (k === "day") console.log("day pointer diagnostic:", JSON.stringify({ i, at, hit, selected: await p.evaluate(() => CEmap.sel()) }));
      return p.evaluate(() => [CEmap.sel(), !document.getElementById("inspector").hidden]);
    };
    let clicked = 0;
    for (const [k, i, want] of [["hub", 0, "hub:"], ["day", 0, "day:"], ["topic", 0, "topic:"], ["now", undefined, "day:"]]) {
      let r = await pick(k, i);
      // A discovery drawn in front of a domain's or a hub's label rightly takes the click; each run's new data moves
      // them, so try the other labels of that kind before calling it a failure.
      for (let j = 1; (k === "topic" || k === "hub") && j < 11 && !(r && String(r[0]).startsWith(want)); j++) { const r2 = await pick(k, j, true); if (r2) r = r2; }
      // Likewise a hub's label can sit over the date of the present moment: the ring itself is then the place to click.
      if (k === "now" && !(r && String(r[0]).startsWith(want))) { const r2 = await pick(k, "edge", true); if (r2) r = r2; }
      if (r) clicked++;
      if (r && !(String(r[0]).startsWith(want) && r[1])) fail(`map: clicking a ${k} selected ${r[0]} (card shown: ${r[1]})`);
    }
    if (clicked < 3) fail(`map: only ${clicked} of 4 drawn parts could be clicked where they are drawn`);
    await p.keyboard.press("Escape");
    await p.click('#legend [data-id^="topic:"]'); await p.waitForTimeout(300);
    if (!String(await p.evaluate(() => CEmap.sel())).startsWith("topic:")) fail("map: a domain in the key does not pick it out");
    await p.click('#inspector [data-step="first"]'); await p.waitForTimeout(300);
    const s1 = await p.evaluate(() => document.querySelector("#inspector:not([hidden]) .stream .sq, #today .fc.open .stream .sq")?.textContent || "");
    await p.keyboard.press("ArrowRight"); await p.waitForTimeout(300);
    const s2 = await p.evaluate(() => document.querySelector("#inspector:not([hidden]) .stream .sq, #today .fc.open .stream .sq")?.textContent || "");
    if (!/^1 of \d+/.test(s1) || !/^2 of \d+/.test(s2)) fail(`map: stepping through a domain went "${s1}" → "${s2}"`);
    await p.keyboard.press("Escape");
    for (const id of ["set:stream", "set:links", "set:concepts", "set:questions", ...(await p.$('#ticker [data-id="set:rising"]') ? ["set:rising"] : [])]) {
      await p.click(`#ticker [data-id="${id}"]`); await p.waitForTimeout(300);
      if ((await p.evaluate(() => CEmap.sel())) !== id) fail(`map: the count ${id} does not open its set`);
    }
    await p.keyboard.press("Escape");
    await p.click(".timeline [data-sample]"); await p.waitForTimeout(300);
    if (!(await p.evaluate(() => CEmap.seq() && document.querySelector("#inspector:not([hidden]) .stream, #today .fc.open .stream")))) fail("map: Sample did not open a discovery to step from");
    // The slicers: choosing a value narrows the map to its count, the stream steps through only those, and Clear all undoes it.
    await p.keyboard.press("Escape");
    const slicer = await p.evaluate(() => ["src", "fv", "st", "kd", "dom"].find(k => document.querySelector(`#filters [data-pop="${k}"]`)));
    if (!slicer) fail("map: no slicers in the filter row");
    else {
      await p.click(`#filters [data-pop="${slicer}"]`); await p.waitForTimeout(200);
      const want = await p.evaluate(() => {
        const bs = [...document.querySelectorAll("#slicePop [data-sf]")].map(b => [b, +b.querySelector(".fl-n").textContent.replace(/\D/g, "")]).filter(x => x[1] > 0).sort((a, c) => a[1] - c[1]);
        if (!bs.length) return null; bs[0][0].click(); return bs[0][1];
      });
      await p.waitForTimeout(400);
      const got = await p.evaluate(() => ({ q: location.search, n: +(document.querySelector("#sliceBar .sb-n b")?.textContent || "0").replace(/\D/g, ""), pop: !document.querySelector("#slicePop").hidden }));
      if (!want || got.n !== want || !/[?&](source|via|standing|pub|kind|domain)=/.test(got.q) || !got.pop) fail(`map: a slicer did not narrow the map (wanted ${want}, got ${JSON.stringify(got)})`);
      await p.keyboard.press("Escape");
      if (!(await p.evaluate(() => document.querySelector("#slicePop").hidden && document.activeElement?.dataset.pop))) fail("map: Escape did not close a slicer's menu and return to its button");
      await p.click('#ticker [data-id="set:stream"]'); await p.waitForTimeout(300);
      if ((await p.evaluate(() => CEmap.seq()?.n)) !== want) fail(`map: with a slicer on, the stream does not step through only what passes (${await p.evaluate(() => CEmap.seq()?.n)} of ${want})`);
      // The feed of discoveries shows what the slicers leave, newest first.
      const fd = await p.evaluate(() => ({ n: +(document.querySelector("#today .feed-sum b")?.textContent || "-1") }));
      if (fd.n !== want) fail(`map feed: with a slicer on, the feed lists ${fd.n}, not the ${want} that pass`);
      await p.click('#sliceBar [data-sclear="*"]'); await p.waitForTimeout(300);
      if (!(await p.evaluate(() => document.querySelector("#sliceBar").hidden && !/[?&](source|via|standing|pub|kind|domain)=/.test(location.search)))) fail("map: Clear all left a filter on");
      await p.keyboard.press("Escape");
    }
    // The feed: every discovery, newest first and by day. Pointing at a card draws a line to its dot and chooses
    // nothing; choosing a card opens it on the map; stepping with the arrows keeps the chosen card in the feed's view.
    {
      await p.waitForTimeout(300);
      const f0 = await p.evaluate(() => { const its = CEmap.items(), cards = [...document.querySelectorAll("#today .fc")];
        return { n: +document.querySelector("#today .feed-sum b").textContent, all: its.length, ids: cards.slice(0, 5).map(c => c.dataset.fid), newest: its.slice().sort((a, b) => b.rank - a.rank).slice(0, 5).map(x => x.id) }; });
      if (f0.n !== f0.all || JSON.stringify(f0.ids) !== JSON.stringify(f0.newest)) fail(`map feed: not every discovery newest first (${JSON.stringify(f0)})`);
      await p.goto(base + "/"); await p.waitForFunction(() => window.CEmap && CEmap.at, null, { timeout: 20000 }); await p.waitForTimeout(1500);
      await p.hover("#today .fc:nth-of-type(2)"); await p.waitForTimeout(400);
      // The line is drawn only while the dot is on screen (an earlier step may have flown the camera in close).
      const pk = await p.evaluate(id => { const d = CEmap.dots().find(x => x[0] === id)?.[1];
        return { on: !document.getElementById("peekLine").classList.contains("off"), id: CEmap.peeked(), sel: CEmap.sel(),
          onScreen: !!d && d[0] >= 0 && d[1] >= 0 && d[0] <= innerWidth && d[1] <= innerHeight && !(r => d[0] > r.left - 6 && d[0] < r.right + 6 && d[1] > r.top - 6 && d[1] < r.bottom + 6)(document.getElementById("today").getBoundingClientRect()) }; }, f0.ids[1]);
      if ((pk.onScreen && !pk.on) || pk.id !== f0.ids[1] || pk.sel) fail(`map feed: pointing at a card did not draw its line, or chose it (${JSON.stringify(pk)})`);
      await p.click(`#today .fc-main[data-fid="${f0.ids[2]}"]`); await p.waitForTimeout(600);
      await p.waitForFunction(() => !document.querySelector("#today .fc.open .fc-read[aria-busy]"), null, { timeout: 8000 }).catch(() => {});
      const f1 = await p.evaluate(() => { const o = document.querySelector("#today .fc.open");
        return { sel: CEmap.sel(), left: !document.getElementById("inspector").hidden, on: document.querySelector("#today .fc.on")?.dataset.fid, open: o?.dataset.fid,
          exp: o?.querySelector(".fc-main").getAttribute("aria-expanded"), dossier: !!o?.querySelector('.fc-acts a[href^="/"]'), full: !!o?.querySelector(".fc-rq, .fc-list, .fc-facts dd") }; });
      if (f1.sel !== f0.ids[2] || f1.left || f1.on !== f0.ids[2] || f1.open !== f0.ids[2] || f1.exp !== "true" || !f1.dossier || !f1.full)
        fail(`map feed: choosing a card did not open it in place with its record (${JSON.stringify(f1)})`);
      // Its headline closes it again; then it opens once more for the steps below.
      await p.click(`#today .fc-main[data-fid="${f0.ids[2]}"]`); await p.waitForTimeout(300);
      if (await p.evaluate(() => document.querySelector("#today .fc.open") || CEmap.sel())) fail("map feed: the open card's headline did not close it");
      await p.click(`#today .fc-main[data-fid="${f0.ids[2]}"]`); await p.waitForTimeout(400);
      await p.mouse.move(700, 450);
      for (let k = 0; k < 8; k++) { await p.keyboard.press("ArrowRight"); await p.waitForTimeout(120); }
      await p.waitForTimeout(900);
      await p.waitForFunction(() => { const c = document.querySelector("#today .fc.on"), pn = document.querySelector('#today [data-pane="latest"]').getBoundingClientRect();
        const h = c?.querySelector(".fc-main").getBoundingClientRect(); return !!h && h.top >= pn.top - 1 && h.bottom <= pn.bottom + 1; }, null, { timeout: 6000 }).catch(() => {});
      const f2 = await p.evaluate(() => { const c = document.querySelector("#today .fc.on"), pn = document.querySelector('#today [data-pane="latest"]').getBoundingClientRect(), r = c?.getBoundingClientRect();
        // An open card can be taller than the feed: its headline must be in view.
        const h = c?.querySelector(".fc-main").getBoundingClientRect();
        return { sel: CEmap.sel(), on: c?.dataset.fid, seen: !!h && h.top >= pn.top - 1 && h.bottom <= pn.bottom + 1 }; });
      if (f2.sel !== f2.on || !f2.seen) fail(`map feed: stepping did not keep the chosen card in view (${JSON.stringify(f2)})`);
      await p.keyboard.press("Escape");
      if (await p.evaluate(() => document.querySelector("#today .fc.on, #today .fc.open"))) fail("map feed: closing the card left one marked or open in the feed");
      // With the feed folded away, a discovery opens in the card on the left as before.
      await p.click("#todayToggle"); await p.waitForTimeout(300);
      await p.click('#ticker [data-id="set:stream"]'); await p.waitForTimeout(300); await p.click('#inspector [data-step="first"]'); await p.waitForTimeout(400);
      const f3 = await p.evaluate(() => ({ sel: CEmap.sel(), left: !document.getElementById("inspector").hidden && !!document.querySelector("#inspector h2") }));
      if (!f3.sel || String(f3.sel).includes(":") || !f3.left) fail(`map feed: with the feed folded, a discovery did not open on the left (${JSON.stringify(f3)})`);
      await p.keyboard.press("Escape"); await p.click("#todayToggle"); await p.waitForTimeout(300);
    }
    // A discovery's card names its people, and each opens their work as a set on the map.
    const withPeople = await p.evaluate(async () => (await (await fetch("/mind.json")).json()).nodes.find(n => n.k === "i" && (n.pp || []).length)?.id);
    if (withPeople) {
      await p.goto(base + "/?focus=" + withPeople); await p.waitForFunction(id => window.CEmap && CEmap.sel && CEmap.sel() === id, withPeople, { timeout: 20000 });
      await p.click('#inspector:not([hidden]) [data-id^="au:"], #today .fc.open [data-id^="au:"]'); await p.waitForTimeout(300);
      if (!String(await p.evaluate(() => CEmap.sel())).startsWith("au:")) fail("map: a person on a discovery's card does not open their work");
    }
    // Links from other pages open their card on the map, in the default form too: a discovery, a domain, a person (People) and a rising field (Horizon).
    const fromPages = await p.evaluate(async () => {
      const get = async u => new DOMParser().parseFromString(await (await fetch(u)).text(), "text/html");
      const hz = (await get("/horizon/")).querySelector('a[href^="/?focus=rise:"]')?.getAttribute("href");
      const ppl = [...(await get("/people/")).querySelectorAll("#ptable a.t")].slice(0, 15).map(a => a.getAttribute("href"));
      let au = null;
      for (const u of ppl) { au = (await get(u)).querySelector('a[href^="/?focus=au:"]')?.getAttribute("href"); if (au) break; }
      return [hz, au].filter(Boolean).map(h => decodeURIComponent(h.slice(h.indexOf("=") + 1)));
    });
    if (fromPages.length < 2) fail(`map: Horizon or People pages carry no link onto the map (${fromPages})`);
    for (const f of [await p.evaluate(() => CEmap.items().at(-1).id), "topic:" + (await p.evaluate(() => document.querySelector('#legend [data-id^="topic:"]')?.dataset.id.slice(6) || "x")), ...fromPages]) {
      await p.goto(base + "/?focus=" + encodeURIComponent(f)); await p.waitForFunction(() => window.CEmap && CEmap.sel, null, { timeout: 20000 });
      await p.waitForFunction(f => CEmap.sel() === f, f, { timeout: 8000 }).catch(() => fail(`map: ?focus=${f} did not open its card`));
    }

    await p.goto(base + "/?intro=1");
    await p.waitForFunction(() => window.CEintro && CEintro.on(), null, { timeout: 20000 }).catch(() => fail("map: the intro did not start"));
    const early = await p.evaluate(() => CEtime.upto());
    await p.waitForFunction(() => !CEintro.on(), null, { timeout: 15000 }).catch(() => fail("map: the intro did not finish"));
    const fin = await p.evaluate(() => [CEtime.upto(), CEmap.items().length]);
    if (!(early < fin[1] && fin[0] === fin[1])) fail(`map: intro went ${early} → ${fin[0]} of ${fin[1]}`);

    // Earth: the whole globe sits centred in the space the panels leave it; the key stays whole on screen; kinship rests
    // while on Earth and comes back after; a place named on the ground opens what was found there.
    {
      const e = await (await b.newContext({ viewport: { width: 1280, height: 860 } })).newPage();
      await e.goto(base + "/");
      await e.waitForFunction(() => window.CEmap && CEmap.form() === "spiral", null, { timeout: 20000 });
      const kin0 = await e.evaluate(() => document.querySelector("#kinOn")?.checked);
      await e.click('[data-form="earth"]');
      // The globe glides into place a fraction of the way each frame: under a second in a browser drawing on a graphics
      // card, but a CI runner draws in software at a few frames a second and once took more than 10s (21 Dec 2026).
      const rested = await e.waitForFunction(() => { const g = CEmap.globe(), f = g && g.free; return f && g.c && Math.hypot(g.c[0] - (f.l + f.r) / 2, g.c[1] - (f.t + f.b) / 2) < 3; }, null, { timeout: 40000 }).then(() => true, () => false);
      await e.waitForTimeout(500);
      const g = await e.evaluate(() => CEmap.globe());
      if (!g || !g.c || !g.free) fail(`map earth: no globe (${JSON.stringify(g)})`);
      else {
        const f = g.free, mid = [(f.l + f.r) / 2, (f.t + f.b) / 2];
        if (!(g.r > 100 && Math.hypot(g.c[0] - mid[0], g.c[1] - mid[1]) < 4)) fail(`map earth: globe (radius ${g.r}) not centred in the open space (${g.c} vs ${mid})${rested ? "" : "; still moving after 40s"}`);
        if (!(g.c[0] - g.r >= f.l - 1 && g.c[0] + g.r <= f.r + 1 && g.c[1] - g.r >= f.t - 1 && g.c[1] + g.r <= f.b + 1)) fail(`map earth: the globe runs out of the open space (${JSON.stringify(g)})`);
        if (g.kin !== false) fail("map earth: kinship threads drawn on the globe");
      }
      const key = await e.evaluate(() => { const k = document.getElementById("mapLegend"), r = k.getBoundingClientRect();
        return { r: [r.left, r.top, r.right, r.bottom], top: document.getElementById("ticker").getBoundingClientRect().bottom, dock: document.querySelector(".dock").getBoundingClientRect().top, W: innerWidth, sw: k.scrollWidth, cw: k.clientWidth }; });
      if (!(key.r[0] >= 0 && key.r[2] <= key.W && key.r[1] >= key.top - 1 && key.r[3] <= key.dock + 1 && key.sw <= key.cw)) fail(`map earth: the key is cut off or overlaps (${JSON.stringify(key)})`);
      const pl = [];
      for (const c of await e.evaluate(() => CEmap.places())) if (c.at && await e.evaluate(([x, y]) => document.elementFromPoint(x, y)?.tagName === "CANVAS", c.at)) pl.push(c);
      if (!pl.length) fail("map earth: no place named on the globe");
      else {
        await e.mouse.click(pl[0].at[0], pl[0].at[1]); await e.waitForTimeout(800);
        const r = await e.evaluate(() => [CEmap.sel(), !document.getElementById("inspector").hidden]);
        if (!(String(r[0]).startsWith("place:") && r[1])) fail(`map earth: clicking "${pl[0].text}" selected ${r[0]}`);
        await e.keyboard.press("Escape");
      }
      await e.click('[data-form="spiral"]'); await e.waitForTimeout(800);
      const back = await e.evaluate(() => [CEmap.globe(), document.querySelector("#kinOn")?.checked]);
      if (back[0] !== null || back[1] !== kin0) fail(`map earth: leaving Earth left ${JSON.stringify(back)} (kinship was ${kin0})`);
      await e.context().close();
    }

    // The World page: both layers draw, a country opens what was done there, the domain filter narrows the dots,
    // and a link to a place opens it.
    await p.goto(base + "/world/");
    await p.locator('.wseg label', { hasText: "Where it was done" }).click();
    if ((await p.evaluate(() => document.querySelector(".world").dataset.layer)) !== "done") fail("world: the layer switch did nothing");
    const shaded = await p.evaluate(() => document.querySelectorAll('.wmap .lands path[class^="c"]:not(.c0)').length);
    if (shaded < 3) fail(`world: only ${shaded} countries shaded by where work was done`);
    const a2 = await p.evaluate(() => document.querySelector('.wmap .lands path[tabindex]:not(.c0)')?.dataset.a2);
    if (a2) {
      await p.locator(`.wmap .lands path[data-a2="${a2}"]`).first().click({ force: true });
      if (!(await p.locator(".wpanel h2").count())) fail(`world: clicking ${a2} opened nothing`);
      if (!new URL(p.url()).searchParams.get("c")) fail("world: the selected country is not kept in the address");
    } else fail("world: no country can be selected");
    const place = await p.evaluate(() => Object.keys(JSON.parse(document.getElementById("wdata").textContent).places)[0]);
    if (place) {
      await p.goto(base + "/world/?place=" + encodeURIComponent(place));
      if ((await p.evaluate(() => document.querySelector(".world").dataset.layer)) !== "studied" || !(await p.locator(".wpanel h2").count())) fail("world: ?place= did not open the place");
      const before = await p.evaluate(() => [...document.querySelectorAll(".pdots circle")].filter(c => c.style.display !== "none").length);
      const k = await p.evaluate(() => document.querySelectorAll(".wfilter [data-k]")[1]?.dataset.k);
      if (k) {
        await p.click(`.wfilter [data-k="${k}"]`);
        const after = await p.evaluate(() => [...document.querySelectorAll(".pdots circle")].filter(c => c.style.display !== "none").length);
        if (after > before) fail(`world: filtering to one domain showed more places (${before} → ${after})`);
        if ((await p.getAttribute(`.wfilter [data-k="${k}"]`, "aria-pressed")) !== "true") fail("world: a domain chip does not say it is pressed");
      }
    }  // (none until the engine has named some: the site's own data may not have them yet)

    // The front page: an edition line, the pulse's four figures, a lead story that leads to its dossier, stories under it
    // from other desks, every desk with a section, and a Latest rail newest first that matches the library.
    {
      await p.goto(base + "/today/");
      const fp = await p.evaluate(async () => {
        const q = s => document.querySelector(s), qa = s => [...document.querySelectorAll(s)];
        const lead = q(".fp-lead h2 a")?.getAttribute("href") || "";
        const secs = qa(".fp-sec .fp-desk").map(e => e.textContent), leadDesk = q(".fp-lead .fp-desk")?.textContent;
        const anchors = qa(".fp-desks a").map(a => a.getAttribute("href"));
        const latest = qa(".fp-latest time").map(t => t.getAttribute("datetime"));
        const corpus = (await (await fetch("/mind.json")).json()).nodes.filter(n => n.k === "i").length;
        return { edition: /Edition \d+/.test(q(".fp-line")?.textContent || ""), tiles: qa(".fp-tile").length, big: +(q(".fp-big")?.textContent || "0").replace(/\D/g, ""), corpus,
          lead, secs, leadDesk, deskOk: anchors.length > 0 && anchors.every(h => document.getElementById(decodeURIComponent(h.slice(1)))),
          sorted: latest.length >= 8 && latest.every((d, i) => !i || latest[i - 1] >= d), stack: qa(".fp-stack i").length,
          how: !!q(".fp-how") && /rule/.test(q(".fp-how").textContent), over: document.documentElement.scrollWidth > innerWidth };
      });
      if (!fp.edition || fp.tiles < 3 || fp.big !== fp.corpus) fail(`front page: masthead or pulse wrong (${JSON.stringify(fp)})`);
      if (!/^\/d\//.test(fp.lead)) fail(`front page: the lead does not lead to a dossier (${fp.lead})`);
      // No desk has a second story before every desk in the pool has one, so the four under the lead are not all from its desk.
      if (fp.secs.length < 2 || fp.secs.every(x => x === fp.leadDesk)) fail(`front page: the stories under the lead are all from one desk (${fp.secs})`);
      if (!fp.deskOk || !fp.sorted || fp.stack < 2 || !fp.how || fp.over) fail(`front page: desks, Latest, standing or layout wrong (${JSON.stringify(fp)})`);
      const r = await p.request.get(base + fp.lead); if (r.status() !== 200) fail(`front page: the lead's dossier answered ${r.status()}`);
    }

    // The Ingenuity page's timeline and filter.
    await p.goto(base + "/ingenuity/");
    const dots = await p.locator(".itl .lm").count(), cards = await p.locator(".cap").count();
    if (dots < 10 || cards < 5) fail(`ingenuity: ${dots} landmarks, ${cards} cards`);
    await p.click(".fchip.trait");
    if (!(await p.locator(".cap.dim").count())) fail("ingenuity: the trait filter dims nothing");
    if ((await p.locator(".lsrc .psrc").count()) < 20) fail("ingenuity: fewer than 20 landmarks link a primary source");

    // Topics: a relationship graph that answers selection, and maturity on every territory.
    await p.goto(base + "/topics/");
    const tn = await p.locator("svg.tg .tn").count(), te = await p.locator("svg.tg .te").count();
    if (tn < 5 || te < 1) fail(`topics: graph has ${tn} topics and ${te} ties`);
    await p.locator("svg.tg .tn").first().click();
    if (!(await p.locator(".tgpanel h3").count())) fail("topics: selecting a topic shows nothing");
    await p.evaluate(() => CEtopics.showEdge(0));
    if (!(await p.locator(".tgpanel .tag, .tgpanel li").count())) fail("topics: selecting a tie shows no bridges");
    if ((await p.locator(".tcard .mat").count()) !== tn) fail("topics: a territory has no maturity label");

    // Comparing two territories leads to the page of what joins them.
    await p.goto(base + "/topics/");
    const ids = await p.$$eval("#bpa option", o => o.map(x => x.value));
    await p.selectOption("#bpa", ids[ids.length - 1]);
    await p.selectOption("#bpb", ids[0]);
    await Promise.all([p.waitForNavigation(), p.click(".bpick button")]);
    if (!p.url().endsWith(`/topics/${ids[0]}/${ids[ids.length - 1]}/`)) fail(`topics: the comparison went to ${p.url()}`);
    for (const h of ["Bridging concepts", "Written links", "Close, but not yet linked"])
      if (!(await p.locator(`h2:text-is("${h}")`).count())) fail(`bridge page: no "${h}" section`);

    // For you: a first visit offers Make it yours over the week's arrivals; a domain hidden there applies at once and
    // keeps focus; a suggested person can be followed; For you can be the start page; a returning visitor sees what
    // is new since their last visit, their own sections first; and Settings' export carries the follows to import.
    {
      const fctx = await b.newContext({ viewport: { width: 1280, height: 860 }, acceptDownloads: true });
      const fp = await fctx.newPage();
      const ferrs = []; fp.on("pageerror", e => ferrs.push(e.message));
      const ready = () => fp.waitForSelector("#fyApp .fytiles", { timeout: 15000 }).catch(() => fail("for you: the page did not render"));
      await fp.goto(base + "/for-you/"); await ready();
      const f1 = await fp.evaluate(() => ({ open: !!document.querySelector("#fy-setup")?.open, cards: document.querySelectorAll("#fy-new .card").length,
        doms: document.querySelectorAll("#fy-setup .fchip[data-dom]").length, sug: document.querySelectorAll("#fy-setup .follow[data-follow]").length }));
      if (!f1.open || !f1.cards || f1.doms < 3 || !f1.sug) fail(`for you: a first visit lacks Make it yours or the arrivals (${JSON.stringify(f1)})`);
      const dom = await fp.evaluate(() => document.querySelector("#fy-new .card")?.dataset.topic);
      await fp.click(`#fy-setup .fchip[data-dom="${dom}"]`);
      const f2 = await fp.evaluate(d => ({ hidden: (JSON.parse(localStorage.getItem("ce.prefs") || "{}").hidden || []).includes(d), left: document.querySelectorAll(`#fy-new .card[data-topic="${d}"]`).length,
        chip: !!document.querySelector(`.fchip[data-dom="${d}"]`)?.offsetParent, focus: document.activeElement?.dataset.dom }), dom);
      if (!f2.hidden || f2.left || !f2.chip || f2.focus !== dom) fail(`for you: hiding a domain did not apply at once or lost focus (${JSON.stringify(f2)})`);
      await fp.click(`#fy-setup .fchip[data-dom="${dom}"]`);
      const who = await fp.getAttribute("#fy-setup .follow[data-follow]", "data-follow");
      await fp.click(`#fy-setup .follow[data-follow="${who}"]`); await fp.waitForTimeout(100);
      if (!(await fp.evaluate(k => !!(JSON.parse(localStorage.getItem("ce.follow") || "{}").people || {})[k], who))) fail("for you: following a suggested person was not kept");
      const qid = await fp.getAttribute("#fy-setup .fyinv[data-inv]", "data-inv").catch(() => null);
      if (qid) {
        await fp.click(`#fy-setup .fyinv[data-inv="${qid}"]`);
        const f2b = await fp.evaluate(q => ({ kept: !!JSON.parse(localStorage.getItem("ce.inv") || "{}")[q], btn: document.querySelector(`#fy-setup .fyinv[data-inv="${q}"]`)?.textContent,
          focus: document.activeElement?.dataset.inv, listed: [...document.querySelectorAll("#fy-q a")].some(a => a.getAttribute("href") === `/investigations/${q}/`) }), qid);
        if (!f2b.kept || !/Following/.test(f2b.btn || "") || f2b.focus !== qid || !f2b.listed) fail(`for you: following a suggested investigation did not take (${JSON.stringify(f2b)})`);
      } else if (await fp.evaluate(async () => Object.keys((await (await fetch("/for-you.json")).json()).inv).length)) fail("for you: no investigation is suggested to follow");
      await fp.click('#fy-setup .seg[data-pref="home"] button[data-v="foryou"]');
      await fp.goto(base + "/"); await fp.waitForURL("**/for-you/", { timeout: 6000 }).catch(() => fail(`for you: as the start page, the home page went to ${fp.url()}`));
      // A returning visitor, last here two days before the newest arrival, following someone with work here.
      const D = await fp.evaluate(async () => (await fetch("/for-you.json")).json());
      const withPk = D.items.find(i => (i.pk || []).length), newest = Date.parse(D.items.map(i => i.a).sort().at(-1));
      await fp.evaluate(([k, seen]) => { localStorage.setItem("ce.follow", JSON.stringify({ people: { [k]: { n: "Someone", u: "/people/", since: seen } } })); localStorage.setItem("ce.foryou", JSON.stringify({ seen, setup: true })); sessionStorage.clear(); },
        [withPk.pk[0], new Date(newest - 2 * 864e5).toISOString()]);
      await fp.goto(base + "/for-you/"); await ready();
      const f3 = await fp.evaluate(() => ({ open: !!document.querySelector("#fy-setup")?.open, since: !!document.querySelector('.fyhead time[datetime]'), first: document.querySelector("#fyApp > .fygrid")?.firstElementChild?.id,
        before: !!(document.querySelector("#fy-people")?.compareDocumentPosition(document.querySelector("#fy-new")) & Node.DOCUMENT_POSITION_FOLLOWING), cards: document.querySelectorAll("#fy-new .card").length }));
      if (f3.open || !f3.since || f3.first !== "fy-people" || !f3.before) fail(`for you: a returning visit is not laid out as expected (${JSON.stringify(f3)})`);
      await fp.click('[data-a="seen"]');
      if (await fp.locator("#fy-new .card").count()) fail("for you: Mark all as seen left new discoveries listed");
      // Export from Settings carries the follows; importing the file restores them.
      await fp.goto(base + "/settings/");
      const [dl] = await Promise.all([fp.waitForEvent("download"), fp.click("#prefsExport")]);
      const file = await dl.path(), ex = JSON.parse(fs.readFileSync(file, "utf8"));
      if (!ex.follow?.people?.[withPk.pk[0]] || !ex.prefs || ex.prefs.home !== "foryou") fail(`for you: the export lacks the follows or the start page (${Object.keys(ex)})`);
      await fp.evaluate(() => localStorage.removeItem("ce.follow"));
      await fp.setInputFiles("#prefsImport", file); await fp.waitForTimeout(300);
      if (!(await fp.evaluate(k => !!(JSON.parse(localStorage.getItem("ce.follow") || "{}").people || {})[k], withPk.pk[0]))) fail("for you: importing the export did not restore the follows");
      if (ferrs.length) fail(`for you: ${ferrs.slice(0, 3).join(" | ")}`);
      await fctx.close();
    }

    // A discovery's page leads with its provenance.
    await p.goto(base + "/library/");
    const href = await p.locator('a[href^="/d/"]').first().getAttribute("href");
    await p.goto(base + href);
    for (const k of ["Evidence class", "Primary source", "Numbers checked"])
      if (!(await p.locator(`.provcard dt:text-is("${k}")`).count())) fail(`discovery ${href}: provenance card lacks ${k}`);

    // Your trail: a visit is remembered, a trail can be started from a discovery, and it can be shared and saved back.
    p.on("dialog", d => d.accept());
    await p.click('.trailbar [data-a="start"]');
    if (!(await p.locator(".trailbar >> text=step 1 of 1").count())) fail("trail: starting a trail on a discovery did not show step 1 of 1");
    await p.goto(base + "/trail/");
    await p.waitForSelector("#trailApp .nexts li", { timeout: 8000 }).catch(() => fail("trail: no suggestions after a visit"));
    if ((await p.locator("#trailApp .nexts li a[href^='/d/']").count()) < 3) fail("trail: fewer than 3 suggestions of where next");
    if ((await p.locator("#trailApp .trail").count()) !== 1) fail("trail: the started trail is not listed");
    const sharedUrl = await p.evaluate(() => {
      const s = JSON.parse(localStorage.getItem("ce.trail")), t = s.trails[0];
      return "/trail/#share=" + btoa(unescape(encodeURIComponent(JSON.stringify({ n: "Test share", s: t.steps })))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    });
    await p.goto(base + sharedUrl);
    await p.waitForSelector("#trailApp .shared", { timeout: 8000 }).catch(() => fail("trail: a share link did not show the shared trail"));
    await p.click('#trailApp [data-a="keep"]').catch(() => {});
    if ((await p.locator("#trailApp .trail").count()) !== 2) fail("trail: saving a shared trail did not add it");

    // People: a discovery's byline leads to its authors, and the full list filters.
    await p.goto(base + "/people/");
    const shown = await p.locator("#ptable tbody tr:not([hidden])").count();
    const first = (await p.locator("#ptable tbody tr td a.t").first().textContent()).trim();
    await p.fill("#pfind", first.toLowerCase());
    const hits = await p.locator("#ptable tbody tr:not([hidden])").count();
    if (!(hits >= 1 && hits < shown)) fail(`people: filtering for ${first} left ${hits} of ${shown}`);
    await p.goto(base + href);
    if (await p.locator(".byline a.who").count()) {
      await Promise.all([p.waitForNavigation(), p.locator(".byline a.who").first().click()]);
      if (!/\/people\//.test(p.url()) || !(await p.locator("h2:text-is('Their work here')").count())) fail(`people: byline link went to ${p.url()}`);
    }

    // The People page lists its best-connected people instead of drawing the network twice; the network is drawn on its own page.
    await p.goto(base + "/people/");
    const pc = await p.evaluate(() => ({ best: document.querySelectorAll(".bestconn li a.t").length, canvas: document.querySelectorAll("canvas").length }));
    if (pc.canvas || (pc.best && pc.best > 10)) fail(`people: the page draws a network or lists too many (${JSON.stringify(pc)})`);

    // Concepts: the most frequent 100 show; the filter and "Show all" reach the rest.
    await p.goto(base + "/concepts/");
    const vis = () => p.evaluate(() => [...document.querySelectorAll("#ctable tbody tr")].filter(r => !r.hidden).length);
    const ctot = await p.evaluate(() => document.querySelectorAll("#ctable tbody tr").length);
    const c0 = await vis();
    if (c0 !== Math.min(100, ctot)) fail(`concepts: ${c0} of ${ctot} shown at first`);
    if (ctot > 100) {
      const deep = await p.evaluate(() => document.querySelectorAll("#ctable tbody tr")[document.querySelectorAll("#ctable tbody tr").length - 1].cells[0].textContent.trim());
      await p.fill("#cfilter", deep);
      if (!(await p.evaluate(t => [...document.querySelectorAll("#ctable tbody tr")].some(r => !r.hidden && r.cells[0].textContent.trim() === t), deep))) fail(`concepts: the filter did not reach "${deep}"`);
      await p.fill("#cfilter", ""); await p.click("#call");
      if ((await vis()) !== ctot) fail("concepts: Show all did not show every concept");
    }

    // A page's method is one click away: Horizon and Uncharted fold it, Questions folds its totals, Runs holds the backlog.
    for (const u of ["/horizon/", "/uncharted/", "/questions/"]) {
      await p.goto(base + u);
      const d = await p.evaluate(() => { const x = document.querySelector("details.howc"); return x ? { open: x.open, words: x.textContent.split(/\s+/).length } : null; });
      if (!d || d.open || d.words < 20) fail(`${u}: the folded method is missing or open (${JSON.stringify(d)})`);
    }
    await p.goto(base + "/observatory/");
    if (await p.locator("h2:text-is('Research recovery & replication')").count()) fail("observatory: the backlog block is still here");
    await p.goto(base + "/runs/");
    if (!(await p.locator("h2:text-is('Research recovery & replication')").count())) fail("runs: the backlog block is missing");

    // Runs: four figures up front, the newest 20 runs, and "Show more" adds the next ones.
    await p.goto(base + "/runs/");
    await p.waitForSelector("#runTiles .tile", { timeout: 8000 }).catch(() => {});
    const rr = await p.evaluate(() => ({ tiles: document.querySelectorAll("#runTiles .tile").length, more: document.querySelectorAll(".runmore .tile").length,
      runs: document.querySelectorAll("#runList details.run").length, btn: !!document.querySelector("[data-runmore]") }));
    if (rr.tiles !== 4 || rr.more < 1 || rr.runs < 1 || rr.runs > 20 || (rr.btn && rr.runs !== 20)) fail(`runs: tiles or list wrong (${JSON.stringify(rr)})`);
    if (rr.btn) {
      await p.click("[data-runmore]");
      const r2 = await p.evaluate(() => document.querySelectorAll("#runList details.run").length);
      if (!(r2 > rr.runs && r2 <= 40)) fail(`runs: Show more went from ${rr.runs} to ${r2}`);
    }
    await p.goto(base + "/analysis/");
    const aTiles = await p.locator("#overview .tile").count();
    if (aTiles !== 3) fail(`analysis: ${aTiles} overview tiles, expected 3`);
    // Investigations read in sentence case; People shows at most two topic pills per person.
    await p.goto(base + "/investigations/");
    if (await p.locator(".invcard .kicker").count()) fail("investigations: a card's status is still set in capitals");
    await p.goto(base + "/people/");
    const pills = await p.evaluate(() => Math.max(0, ...[...document.querySelectorAll(".pcard, #ptable tbody tr")].map(e => e.querySelectorAll(".chip").length)));
    if (pills > 2) fail(`people: a person shows ${pills} topic pills`);
    const folk = await p.evaluate(() => [...document.querySelectorAll("#ptable a.t")].slice(0, 2).map(a => a.getAttribute("href")));
    // One label above a title: a breadcrumb or a kicker, never both stacked.
    const twin = [];
    for (const u of ["/people/network/", "/people/following/", "/clusters/k0/", ...folk]) {
      await p.goto(base + u);
      if (await p.evaluate(() => !!document.querySelector(".pagehead .crumbs + .kicker"))) twin.push(u);
    }
    if (twin.length) fail(`double kicker on ${twin.join(", ")}`);
    // A discovery's headline stands alone: the source's own title and note fold into "From the source".
    await p.goto(base + href);
    const dh = await p.evaluate(() => { const sum = document.querySelector(".dossier .summary"), head = [...document.querySelectorAll(".dossier > *")];
      const before = head.slice(0, head.indexOf(sum)).map(e => e.textContent).join(" ");
      return { orig: /Original title:/.test(before), fold: !!document.querySelector("#abstract details, section#abstract details") || !document.getElementById("abstract") }; });
    if (dh.orig || !dh.fold) fail(`dossier: the source's own title still stands under the headline (${JSON.stringify(dh)})`);

    // The people network lays itself out, focuses a person, and following someone shows them on the Following page.
    await p.goto(base + "/people/network/");
    await p.waitForFunction(() => window.CEnet, null, { timeout: 20000 }).catch(async () => fail(`network: the layout never finished (${await p.evaluate(() => window.CEnetStage + " · hidden " + document.hidden + " · " + document.readyState).catch(e => e.message)})`));
    const net = await p.evaluate(() => window.CEnet && [CEnet.n, CEnet.e]);
    if (!net || !(net[0] > 0 && net[1] > 0)) fail(`network: ${JSON.stringify(net)}`);
    const fid = await p.evaluate(async () => (await (await fetch("/people/network.json")).json()).nodes[0][6]);
    await p.evaluate(id => CEnet.focus(id), fid);
    if (!(await p.evaluate(() => CEnet.lit())) || (await p.locator("#nside:not([hidden]) .follow").count()) !== 1) fail("network: focusing a person showed no panel");
    await p.click("#nside .follow");
    await p.goto(base + "/people/following/");
    await p.waitForSelector("#followApp .fcard", { timeout: 8000 }).catch(() => fail("following: a followed person is not listed"));
    await p.click("#followApp .follow");
    if (await p.locator("#followApp .fcard").count()) fail("following: unfollowing left the card");

    // The API page's explorer fetches the catalogue, and a discovery's JSON-LD is valid JSON.
    await p.goto(base + "/api/");
    await p.waitForFunction(() => /"endpoints"/.test(document.getElementById("apiOut").textContent), null, { timeout: 8000 })
      .catch(() => fail("api: the explorer did not show the catalogue"));
    await p.selectOption("#apiPath", "graph.json");
    await p.waitForFunction(() => /"predicates"|"nodes"/.test(document.getElementById("apiOut").textContent), null, { timeout: 8000 })
      .catch(() => fail("api: the explorer did not fetch the graph"));
    await p.goto(base + href);
    const ld = await p.evaluate(() => { try { return JSON.parse(document.querySelector('script[type="application/ld+json"]').textContent)["@type"]; } catch (e) { return String(e); } });
    if (!Array.isArray(ld)) fail(`discovery JSON-LD did not parse: ${ld}`);

    // The explorer: a start opens a place with a graph, a step from it lengthens the path, back shortens it,
    // search finds a place, and the path's discoveries save as a trail.
    await p.goto(base + "/explore/");
    await p.waitForSelector(".exstart", { timeout: 8000 }).catch(() => fail("explore: no places to start"));
    await p.click(".exstart >> nth=0");
    await p.waitForSelector(".exfocus h2", { timeout: 4000 }).catch(() => fail("explore: a start did not open"));
    if (!await p.locator(".ex-graph .ex-n").count()) fail("explore: the graph drew nothing around the start");
    const step = p.locator(".exgroup a[href^='#e=d']").first();
    if (await step.count()) {
      await step.click();
      await p.waitForFunction(() => document.querySelectorAll(".expath li").length === 2, null, { timeout: 4000 }).catch(() => fail("explore: a step did not join the path"));
      await p.goBack();
      await p.waitForFunction(() => document.querySelectorAll(".expath li").length === 1, null, { timeout: 4000 }).catch(() => fail("explore: back did not shorten the path"));
      await p.goForward();
      await p.waitForSelector(".expath [data-a=save]:not([disabled])", { timeout: 4000 });
      await p.click(".expath [data-a=save]");
      const saved = await p.evaluate(() => JSON.parse(localStorage.getItem("ce.trail") || "{}").trails?.[0]?.steps?.length || 0);
      if (!saved) fail("explore: saving the path made no trail");
    } else fail("explore: the first start leads to no discovery");
    const word = (await p.locator(".exfocus h2").innerText()).split(/\s+/).find(w => w.length > 4) || "the";
    await p.fill("#exQ", word.toLowerCase());
    await p.waitForSelector("#exHits li", { timeout: 3000 }).catch(() => fail(`explore: search for "${word}" found nothing`));
    await p.keyboard.press("Enter");
    await p.waitForFunction(w => document.querySelector(".exfocus h2")?.textContent.toLowerCase().includes(w), word.toLowerCase(), { timeout: 3000 })
      .catch(() => fail("explore: choosing a search hit did not open it"));

    // The Atlas: every placed discovery drawn without the 3D library; a lasso picks a region, the table follows it,
    // and the Library opens on exactly that pick.
    await p.goto(base + "/atlas/");
    await p.waitForFunction(() => window.CEatlas, null, { timeout: 10000 }).catch(() => fail("atlas: did not start"));
    const at = await p.evaluate(async () => ({ n: (await (await fetch("/atlas.json")).json()).pts.length, shown: CEatlas.shown(), labels: CEatlas.labels(),
      three: !!window.THREE || [...document.scripts].some(s => /mind-vendor/.test(s.src)) }));
    if (!at.n || at.shown !== at.n) fail(`atlas: ${at.shown} of ${at.n} discoveries shown`);
    if (at.n && !at.labels) fail("atlas: no labels drawn");
    // Labels a few at a time: never more than the budget, and a swap names something else.
    const ar = await p.evaluate(() => { const a = CEatlas.named(), b = CEatlas.rotate(); return { a, b, n: CEatlas.labels() }; });
    if (ar.n > 5) fail(`atlas: ${ar.n} labels at once`);
    if (ar.a.length >= 5 && ar.a.join() === ar.b.join()) fail("atlas: a swap left the same labels");
    if (at.three) fail("atlas: loaded the 3D library");
    const box = await p.evaluate(() => { const r = document.getElementById("atOv").getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; });
    await p.click('#atMode [data-v="lasso"]');
    await p.mouse.move(box[0] + box[2] * .02, box[1] + box[3] * .02); await p.mouse.down();
    for (const [fx, fy] of [[.98, .02], [.98, .98], [.02, .98], [.02, .02]]) await p.mouse.move(box[0] + box[2] * fx, box[1] + box[3] * fy, { steps: 5 });
    await p.mouse.up(); await p.waitForTimeout(300);
    const pk = await p.evaluate(() => ({ picked: CEatlas.picked(), rows: document.querySelectorAll("#atTable tbody tr").length, href: document.getElementById("atLib").getAttribute("href") }));
    if (at.n && (!pk.picked || pk.rows !== pk.picked)) fail(`atlas: the lasso picked ${pk.picked}, the table lists ${pk.rows}`);
    if (pk.picked) {
      await p.goto(base + pk.href);
      await p.waitForSelector("#lactive [data-clear=ids]", { timeout: 8000 }).catch(() => fail("atlas: the Library did not take the pick"));
    }
    // Touch on a phone: a tap that wobbles a few pixels still picks the dot it was aimed at (or one within a fingertip of
    // it, which the card lists), the browser's click after it never lands on the card that opened, and a one-finger drag
    // turns the map without choosing anything.
    {
      const { devices } = require("playwright");
      const tctx = await b.newContext({ ...devices["iPhone 13"] });
      await tctx.addInitScript(() => localStorage.setItem("ce:mapSeen", "1"));
      const tp = await tctx.newPage();
      await tp.goto(base + "/"); await tp.waitForFunction(() => window.CEmap && CEmap.dots, null, { timeout: 20000 }); await tp.waitForTimeout(2500);
      const cdp = await tctx.newCDPSession(tp);
      // Each touch carries its own time, as a real finger's does, so a slow test machine does not stretch a tap.
      let clock = Date.now() / 1000;
      const touch = (type, x, y, dt = 0.03) => cdp.send("Input.dispatchTouchEvent", { type, timestamp: (clock += dt), touchPoints: type === "touchEnd" ? [] : [{ x, y }] });
      const aim = () => tp.evaluate(() => {
        const hud = [...document.querySelectorAll("header.top, #ticker, #today, #inspector, .dock, #mapLegend")].filter(e => !e.hidden).map(e => e.getBoundingClientRect());
        const ok = (x, y) => x > 24 && y > 24 && x < innerWidth - 24 && y < innerHeight - 24 && !hud.some(r => x > r.left - 8 && x < r.right + 8 && y > r.top - 8 && y < r.bottom + 8);
        const ds = CEmap.dots().filter(d => ok(d[1][0], d[1][1]));
        return ds.length ? { d: ds[Math.floor(ds.length / 2)], all: ds } : null;
      });
      const closeCard = () => tp.evaluate(() => { const i = document.getElementById("inspector"); if (i && !i.hidden) i.querySelector(".x")?.click(); document.querySelector("#today .fc.open [data-fc-close]")?.click(); });
      let good = 0, tried = 0;
      for (let k = 0; k < 4; k++) {
        await closeCard(); await tp.waitForTimeout(1500);
        const a = await aim(); if (!a) break;
        const [id, [x, y]] = a.d; tried++;
        clock = Date.now() / 1000; await touch("touchStart", x + 3, y - 2); await tp.waitForTimeout(30); await touch("touchMove", x + 5, y - 1); await tp.waitForTimeout(30); await touch("touchEnd");
        await tp.waitForTimeout(400);
        const got = await tp.evaluate(() => CEmap.sel()), last = await tp.evaluate(() => CEmap.lastTap || {});
        const near = a.all.filter(d => Math.hypot(d[1][0] - x, d[1][1] - y) <= 12).map(d => d[0]);
        // The camera may still be easing between aiming and tapping: a dot within 12 px of the finger when it lifted counts.
        if (got === id || near.includes(got) || (got && last.picked === got && last.d <= 12)) good++;
        else fail(`touch: a tap aimed at ${id} picked ${got} (${JSON.stringify(await tp.evaluate(() => CEmap.lastTap || null))})`);
      }
      if (!tried) fail("touch: no dot on screen to tap");
      await closeCard(); await tp.waitForTimeout(1500);
      const a = await aim();
      if (a) {
        const [, [x, y]] = a.d;
        clock = Date.now() / 1000; await touch("touchStart", x, y);
        for (let k = 1; k <= 6; k++) { await touch("touchMove", x + 10 * k, y + 3 * k, 0.016); await tp.waitForTimeout(16); }
        await touch("touchEnd"); await tp.waitForTimeout(400);
        const got = await tp.evaluate(() => CEmap.sel());
        if (got) fail(`touch: a one-finger drag picked ${got}`);
      }
      console.log(`touch: ${good}/${tried} wobbly taps picked the dot aimed at`);
      await tctx.close();
    }
  } finally {
    await b.close();
    srv.close();
  }
  console.log(fails.length ? `${fails.length} problem(s)` : "pages: all checks passed");
  process.exit(fails.length ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
