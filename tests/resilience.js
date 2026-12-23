/* Browser resilience checks: fail WebGL deliberately, and require a useful Atlas fallback. */
const { chromium } = require("playwright");
const serve = require("./serve.js");
const path = require("path");

const site = path.resolve(process.argv[2] || "public");
const port = 9030 + Math.floor(Math.random() * 100);
(async () => {
  const server = await serve.start(site, port);
  const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  try {
    const context = await browser.newContext();
    await context.addInitScript(() => {
      const original = HTMLCanvasElement.prototype.getContext;
      HTMLCanvasElement.prototype.getContext = function (type, ...args) {
        if (/^webgl|experimental-webgl$/i.test(type)) return null;
        return original.call(this, type, ...args);
      };
      localStorage.setItem("ce:mapSeen", "1");
    });
    const page = await context.newPage(), errors = [];
    page.on("pageerror", e => errors.push(e.message));
    await page.goto(`http://127.0.0.1:${port}/`, { waitUntil: "load" });
    const fallback = page.locator('.mind-msg a[href="/atlas/"]');
    await fallback.waitFor({ timeout: 15000 });
    const msg = await page.locator(".mind-msg").innerText();
    if (!/2D Atlas/i.test(msg)) throw Error("3D map fallback does not explain the 2D alternative");
    await fallback.click();
    await page.waitForURL("**/atlas/");
    await page.locator("#atGL").waitFor({ timeout: 15000 });
    const ready = await page.evaluate(() => {
      const canvas = document.querySelector("#atGL");
      return !!(canvas && canvas.getContext("2d"));
    });
    if (!ready) throw Error("Atlas 2D canvas was unavailable when WebGL was disabled");
    if (errors.length) throw Error("Browser errors: " + errors.slice(0, 3).join(" | "));
    console.log("resilience: WebGL-disabled visitor can navigate to Canvas 2D Atlas");
    await context.close();
  } finally {
    await browser.close();
    server.close();
  }
})().catch(e => { console.error(e); process.exit(1); });
