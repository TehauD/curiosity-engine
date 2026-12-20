/* A local server for a built site that answers the way Cloudflare does: a request is served from the files when one
   matches (folders at their trailing slash, as with html_handling "auto-trailing-slash"); anything else goes to the
   site's own Worker (web/worker.js), which serves the packed pages and records and joins the split downloads. So the
   browser tests run against the real Worker code.
     const { start, pages, exists } = require("./serve.js");   const srv = await start(site, port); … srv.close();
   To browse a build locally:  node tests/serve.js <site dir> [port]
   And as a check of the packed pages and split downloads:  node tests/serve.js --check <site dir>
     every packed page answers 200 with its stored body and headers, 304 for its ETag, 307 to its trailing slash;
     every split download answers 200 with its parts joined, its length, headers and ETag, 304 and HEAD;
     and a missing page is a 404. */
const http = require("http");
const fs = require("fs");
const path = require("path");
const zlib = require("zlib");
const { pathToFileURL } = require("url");

const TYPES = { html: "text/html", js: "text/javascript", css: "text/css", json: "application/json", xml: "application/xml", png: "image/png",
  svg: "image/svg+xml", txt: "text/plain", csv: "text/csv", md: "text/markdown", webmanifest: "application/manifest+json",
  jsonld: "application/ld+json", graphml: "application/xml", bib: "text/plain", woff2: "font/woff2", ico: "image/x-icon" };
const WORKER = path.join(__dirname, "..", "web", "worker.js");

function inside(site, rel) {
  const f = path.normalize(path.join(site, rel));
  return f.startsWith(site + path.sep) || f === site ? f : null;
}
const isFile = f => { try { return fs.statSync(f).isFile(); } catch { return false; } };

/** Cloudflare's static files: a WHATWG Response, 404 when nothing matches. */
function assets(site) {
  return async request => {
    const u = new URL(request.url);
    let p;
    try { p = decodeURIComponent(u.pathname); } catch { return new Response(null, { status: 400 }); }
    const f = inside(site, p);
    const send = file => new Response(request.method === "HEAD" ? null : fs.readFileSync(file),
      { status: 200, headers: { "Content-Type": TYPES[path.extname(file).slice(1)] || "application/octet-stream", "Content-Length": String(fs.statSync(file).size) } });
    const moved = to => new Response(null, { status: 307, headers: { Location: to + u.search } });
    if (f) {
      if (p.endsWith("/") && isFile(path.join(f, "index.html"))) return send(path.join(f, "index.html"));
      if (p.endsWith("/index.html") && isFile(f)) return moved(u.pathname.slice(0, -"index.html".length));
      if (!p.endsWith("/") && isFile(f)) return send(f);
      if (!p.endsWith("/") && isFile(path.join(f, "index.html"))) return moved(u.pathname + "/");
    }
    return new Response(null, { status: 404 });
  };
}

async function handler(site) {
  const worker = (await import(pathToFileURL(WORKER).href)).default;
  const files = assets(site), env = { ASSETS: { fetch: r => files(r instanceof Request ? r : new Request(r)) } };
  const ctx = { waitUntil: p => p.catch(() => {}) };
  return async request => {
    const r = await files(request);
    return r.status !== 404 ? r : worker.fetch(request, env, ctx);
  };
}

async function start(site, port) {
  site = path.resolve(site);
  const handle = await handler(site);
  const srv = http.createServer(async (req, res) => {
    try {
      const headers = new Headers();
      for (const [k, v] of Object.entries(req.headers)) if (typeof v === "string") headers.set(k, v);
      const r = await handle(new Request(`http://127.0.0.1:${port}${req.url}`, { method: req.method, headers }));
      const out = {};
      r.headers.forEach((v, k) => { out[k] = v; });
      res.writeHead(r.status, out);
      res.end(r.body ? Buffer.from(await r.arrayBuffer()) : undefined);
    } catch (e) {
      res.writeHead(500, { "Content-Type": "text/plain" });
      res.end(String(e && e.stack || e));
    }
  });
  await new Promise(ok => srv.listen(port, "127.0.0.1", ok));
  return srv;
}

/** The packed records: [[address, record]], read from the bundles (none for a build made with --no-pack). */
const seen = new Map();
function packed(site) {
  site = path.resolve(site);
  if (seen.has(site)) return seen.get(site);
  const idx = path.join(site, "_pack", "index.json"), out = [];
  if (fs.existsSync(idx)) {
    const m = JSON.parse(fs.readFileSync(idx, "utf8"));
    for (let i = 0; i < m.n; i++) out.push(...Object.entries(JSON.parse(fs.readFileSync(path.join(site, "_pack", `${i}.json`), "utf8"))));
  }
  seen.set(site, out);
  return out;
}

/** The split downloads: { address: { size, etag, headers, parts } } (none when no file was large enough). */
function split(site) {
  const idx = path.join(path.resolve(site), "_parts", "index.json");
  return fs.existsSync(idx) ? JSON.parse(fs.readFileSync(idx, "utf8")).files : {};
}

/** The detail pages built under /<dir>/ (their folder names), whether plain files or packed, sorted. */
function pages(site, dir) {
  const names = new Set();
  const d = path.join(site, dir);
  if (fs.existsSync(d)) for (const n of fs.readdirSync(d)) if (isFile(path.join(d, n, "index.html"))) names.add(n);
  for (const [a] of packed(site)) { const m = a.match(new RegExp(`^/${dir}/([^/]+)/$`)); if (m) names.add(m[1]); }
  return [...names].sort();
}

/** Whether a page address exists in the build, as a file or packed. */
function exists(site, u) {
  return isFile(path.join(site, u, "index.html")) || packed(site).some(([a]) => a === u);
}

async function check(site) {
  site = path.resolve(site);
  const handle = await handler(site), fails = [], all = packed(site);
  const get = (u, h = {}, method = "GET") => handle(new Request("http://127.0.0.1" + u, { method, headers: h }));
  if (!all.length) fails.push("no packed pages in " + site);
  const m = JSON.parse(fs.readFileSync(path.join(site, "_pack", "index.json"), "utf8"));
  for (const [a, e] of all) {
    const r = await get(a), body = Buffer.from(await r.arrayBuffer());
    if (r.status !== 200) { fails.push(`${a}: HTTP ${r.status}`); continue; }
    if (!body.equals(zlib.gunzipSync(Buffer.from(e[2], "base64")))) fails.push(`${a}: body differs from the stored page`);
    for (const [k, v] of m.headers[e[0]]) if (r.headers.get(k) !== v) fails.push(`${a}: ${k} is ${r.headers.get(k)}, not ${v}`);
    if (r.headers.get("etag") !== `"${e[1]}"`) fails.push(`${a}: no ETag`);
  }
  const page = all.find(([a]) => a.startsWith("/people/") && a.endsWith("/")), [pa, pe] = page || [];
  if (page) {
    const r304 = await get(pa, { "If-None-Match": `"${pe[1]}"` });
    if (r304.status !== 304) fails.push(`${pa}: ${r304.status} for its own ETag, not 304`);
    const head = await get(pa, {}, "HEAD");
    if (head.status !== 200 || (await head.arrayBuffer()).byteLength) fails.push(`${pa}: HEAD gave ${head.status} with a body`);
    for (const ask of [pa.slice(0, -1) + "?x=1", pa + "index.html?x=1"]) {
      const r = await get(ask);
      if (r.status !== 307 || r.headers.get("location") !== pa + "?x=1") fails.push(`${ask}: ${r.status} → ${r.headers.get("location")}, not 307 → ${pa}?x=1`);
      if (r.headers.get("content-security-policy") !== m.headers[pe[3]].find(([k]) => k === "Content-Security-Policy")?.[1]) fails.push(`${ask}: redirect lacks the security headers`);
    }
  }
  const big = split(site);
  for (const [a, f] of Object.entries(big)) {
    const r = await get(a), body = Buffer.from(await r.arrayBuffer());
    const want = Buffer.concat(f.parts.map(([p]) => fs.readFileSync(path.join(site, p))));
    if (r.status !== 200) { fails.push(`${a}: HTTP ${r.status}`); continue; }
    if (want.length !== f.size || !body.equals(want)) fails.push(`${a}: ${body.length} bytes joined, not its ${f.size} bytes in order`);
    if (r.headers.get("content-length") !== String(f.size)) fails.push(`${a}: Content-Length ${r.headers.get("content-length")}`);
    for (const [k, v] of f.headers) if (r.headers.get(k) !== v) fails.push(`${a}: ${k} is ${r.headers.get(k)}, not ${v}`);
    if (r.headers.get("etag") !== `"${f.etag}"`) fails.push(`${a}: no ETag`);
    if ((await get(a, { "If-None-Match": `W/"${f.etag}"` })).status !== 304) fails.push(`${a}: not 304 for its own ETag`);
    const head = await get(a, {}, "HEAD");
    if (head.status !== 200 || (await head.arrayBuffer()).byteLength) fails.push(`${a}: HEAD gave ${head.status} with a body`);
    if ((await get(a + "/")).status !== 404) fails.push(`${a}/: not a 404`);
  }
  for (const miss of ["/people/no-such-person-xyz/", "/concepts/no-such-concept-xyz/", "/api/v1/people/A0.json", "/api/v1/discoveries/000000000000.json",
                      "/data/items/000000000000.json", "/data/no-such-download.json", "/no-such-page/"]) {
    const r = await get(miss);
    if (r.status !== 404) fails.push(`${miss}: ${r.status}, not 404`);
  }
  if ((await get("/people/")).status !== 200) fails.push("/people/ (a plain file) did not answer");
  for (const f of fails.slice(0, 30)) console.log("FAIL", f);
  console.log(fails.length ? `${fails.length} problems` : `ok: ${all.length} packed pages answer as stored; ${Object.keys(big).length} split downloads answer whole`);
  return fails.length === 0;
}

module.exports = { start, pages, exists, packed, split };

if (require.main === module) {
  if (process.argv[2] === "--check" && process.argv[3]) check(process.argv[3]).then(ok => process.exit(ok ? 0 : 1));
  else if (process.argv[2] && fs.existsSync(process.argv[2])) {
    const port = Number(process.argv[3]) || 8000;
    start(process.argv[2], port).then(() => console.log(`serving ${path.resolve(process.argv[2])} at http://127.0.0.1:${port}/`));
  } else { console.log("usage: node tests/serve.js <site dir> [port]  |  node tests/serve.js --check <site dir>"); process.exit(2); }
}
