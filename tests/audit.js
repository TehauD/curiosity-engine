/* Accessibility and quality audits of a built site, run in CI next to tests/pages.js.
   1. axe-core on every main page, a researcher page and a discovery page, in light and dark themes: any serious or
      critical violation fails the run (minor and moderate ones are listed, not failed).
   2. Lighthouse (mobile) on a few key pages: accessibility, best practices and SEO must stay at or above the floors
      below. Performance is reported but not enforced: shared CI machines are too noisy for a stable number.
   Usage: node tests/audit.js <site dir>   (needs playwright, axe-core and lighthouse from npm) */
const { chromium } = require("playwright");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");

const site = path.resolve(process.argv[2] || "public");
const PORT = 8700 + Math.floor(Math.random() * 100);
const base = `http://127.0.0.1:${PORT}`;
const first = dir => fs.readdirSync(path.join(site, dir)).filter(f => fs.statSync(path.join(site, dir, f)).isDirectory() && fs.existsSync(path.join(site, dir, f, "index.html")))
  .filter(f => !["network", "following"].includes(f)).sort()[0];
const PAGES = ["/", "/today/", "/thesis/", "/ingenuity/", "/library/", "/people/", "/people/network/", "/people/following/", "/questions/",
  "/uncharted/", "/horizon/", "/world/", "/conversation/", "/analysis/", "/topics/", "/observatory/", "/simulate/", "/methods/", "/api/", "/legal/", "/settings/", "/evidence/", "/review/", "/investigations/", "/explore/", "/for-you/", "/atlas/",
  `/people/${first("people")}/`, `/d/${first("d")}/`].filter(u => fs.existsSync(path.join(site, u, "index.html")));
const LH = ["/", "/today/", "/library/", `/d/${first("d")}/`];
const FLOOR = { accessibility: 0.95, "best-practices": 0.9, seo: 0.9 };
const fails = [];
const fail = m => { fails.push(m); console.log("FAIL", m); };
const summary = [];

(async () => {
  const srv = spawn("python3", ["-m", "http.server", String(PORT), "--bind", "127.0.0.1"], { cwd: site, stdio: "ignore" });
  await new Promise(r => setTimeout(r, 1200));
  const axeSrc = fs.readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
  const b = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  try {
    // ── axe-core ───────────────────────────────────────────────
    summary.push("### Accessibility (axe-core)", "", "| Page | Theme | Serious or critical | Minor or moderate |", "|---|---|---|---|");
    for (const theme of ["light", "dark"]) {
      const ctx = await b.newContext({ viewport: { width: 1280, height: 860 }, reducedMotion: "reduce" });
      await ctx.addInitScript(t => { localStorage.setItem("ce.prefs", JSON.stringify({ theme: t })); localStorage.setItem("ce:mapSeen", "1"); }, theme);
      const p = await ctx.newPage();
      for (const u of PAGES) {
        await p.goto(base + u, { waitUntil: "load" });
        await p.waitForTimeout(u === "/" ? 2500 : 600);
        if (u === "/explore/") {                       // audit an opened place, its graph and lists, not the empty page
          await p.click(".exstart >> nth=1").catch(() => fail("axe /explore/: no place to start"));
          await p.waitForTimeout(400);
        }
        await p.addScriptTag({ content: axeSrc });
        const v = await p.evaluate(async () => (await axe.run(document, { resultTypes: ["violations"],
          runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"] } }))
          .violations.map(x => ({ id: x.id, impact: x.impact, help: x.help, n: x.nodes.length, at: x.nodes.slice(0, 3).map(n => n.target.join(" ")) })));
        const bad = v.filter(x => x.impact === "serious" || x.impact === "critical"), soft = v.filter(x => !bad.includes(x));
        for (const x of bad) fail(`axe ${u} (${theme}): ${x.id} [${x.impact}] ${x.help} — ${x.n} element(s), e.g. ${x.at.join(" | ")}`);
        for (const x of soft) console.log(`  note ${u} (${theme}): ${x.id} [${x.impact}] ${x.help} — ${x.n}`);
        summary.push(`| ${u} | ${theme} | ${bad.map(x => x.id).join(", ") || "none"} | ${soft.map(x => x.id).join(", ") || "none"} |`);
      }
      await ctx.close();
    }
  } finally { await b.close(); }

  // ── Lighthouse ───────────────────────────────────────────────
  const { default: lighthouse } = await import("lighthouse");
  const chrome = await chromium.launch({ args: ["--remote-debugging-port=9333", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  summary.push("", "### Lighthouse (mobile)", "", "| Page | Performance | Accessibility | Best practices | SEO |", "|---|---|---|---|---|");
  try {
    for (const u of LH) {
      const r = await lighthouse(base + u, { port: 9333, output: "json", logLevel: "error", onlyCategories: ["performance", "accessibility", "best-practices", "seo"] },
        { extends: "lighthouse:default", settings: { formFactor: "mobile", throttlingMethod: "simulate" } });
      const c = r.lhr.categories, pct = k => Math.round((c[k]?.score ?? 0) * 100);
      console.log(`lighthouse ${u}: perf ${pct("performance")} a11y ${pct("accessibility")} bp ${pct("best-practices")} seo ${pct("seo")}`);
      summary.push(`| ${u} | ${pct("performance")} | ${pct("accessibility")} | ${pct("best-practices")} | ${pct("seo")} |`);
      for (const [k, floor] of Object.entries(FLOOR)) {
        if ((c[k]?.score ?? 0) < floor) {
          const lost = Object.values(r.lhr.audits).filter(a => a.score !== null && a.score < 1 && c[k].auditRefs.some(ref => ref.id === a.id && ref.weight > 0)).map(a => a.id);
          fail(`lighthouse ${u}: ${k} ${pct(k)} is below ${floor * 100} (${lost.join(", ")})`);
        }
      }
    }
  } finally { await chrome.close(); srv.kill(); }

  if (process.env.GITHUB_STEP_SUMMARY) fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, summary.join("\n") + "\n");
  console.log(fails.length ? `audit: ${fails.length} problem(s)` : "audit: all checks passed");
  process.exit(fails.length ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
