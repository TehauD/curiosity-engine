/* The site's Worker. Cloudflare serves every file of the build directly; only a request that matches no file
   reaches this code.

   A free Cloudflare site holds at most 20,000 files, and at most 25 MiB in any one file (see web/pack.py). So the
   build packs the many small pages and records of researchers, concepts and discoveries into bundles under /_pack/,
   and stores each large download (corpus.json, the graph exports) as parts under /_parts/. This Worker answers each
   at its usual address: the same body, the same headers from _headers, the same ETag behaviour and the same
   redirects to the trailing slash that the plain file used to get. Any other miss goes back to the static files, so
   a missing page is the same 404 as before. */

const MAX_BUNDLES = 24; // bundles kept in memory per instance (each well under 1 MB)
const PACKED = /^\/(people|concepts|data\/items|api\/v1\/(people|concepts|discoveries))\//; // pack.py's PREFIXES
const SPLIT = /^\/(data|api)\//; // pack.py's SPLIT_UNDER
let manifest = null, partsIndex = null;
const bundles = new Map();

function fnv1a(s) {
  let h = 0x811c9dc5;
  for (const b of new TextEncoder().encode(s)) h = Math.imul(h ^ b, 0x01000193) >>> 0;
  return h >>> 0;
}

async function readJSON(env, base, path, optional = false) {
  const r = await env.ASSETS.fetch(new URL(path, base));
  if (optional && r.status === 404) return null; // a build made with --no-pack has no bundles: its pages are plain files
  if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
  return r.json();
}

function cached(map, key, load) {
  let p = map.get(key);
  if (!p) {
    p = load().catch(e => { map.delete(key); throw e; });
    map.set(key, p);
    if (map.size > MAX_BUNDLES) map.delete(map.keys().next().value);
  }
  return p;
}

async function find(env, base, key) {
  if (!manifest) manifest = readJSON(env, base, "/_pack/index.json", true).catch(e => { manifest = null; throw e; });
  const m = await manifest;
  if (!m || !m.prefixes.some(p => key.startsWith(p))) return null;
  const i = fnv1a(key) & (m.n - 1);
  const b = await cached(bundles, i, () => readJSON(env, base, `/_pack/${i}.json`));
  return b[key] ? { m, e: b[key] } : null;
}

async function gunzip(b64) {
  const bin = atob(b64), bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new Response(new Response(bytes).body.pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
}

function headers(m, set) {
  const h = new Headers();
  for (const [k, v] of m.headers[set] || []) h.set(k, v);
  return h;
}

/** The response for a request that matched no file, or null when it is not a packed page. */
export async function servePacked(request, env) {
  if (request.method !== "GET" && request.method !== "HEAD") return null;
  const url = new URL(request.url);
  let path;
  try { path = decodeURIComponent(url.pathname); } catch { return null; }
  if (!PACKED.test(path)) return null;
  // The address itself; then the two ways a page is also asked for, which redirect to it as Cloudflare does.
  let hit = await find(env, url, path), redirect = false;
  if (!hit && path.endsWith("/index.html")) { hit = await find(env, url, path.slice(0, -"index.html".length)); redirect = true; }
  else if (!hit && !path.endsWith("/")) { hit = await find(env, url, path + "/"); redirect = true; }
  if (!hit || (redirect && hit.e[3] < 0)) return null;
  const { m, e } = hit;
  if (redirect) {
    const h = headers(m, e[3]);
    const raw = url.pathname, to = raw.endsWith("/index.html") ? raw.slice(0, -"index.html".length) : raw + "/";
    h.set("Location", to + url.search);
    return new Response(null, { status: 307, headers: h });
  }
  const h = headers(m, e[0]), early = answered(request, h, e[1]);
  return early || new Response(await gunzip(e[2]), { status: 200, headers: h });
}

/** With the ETag set: a 304 when the client has this version, the headers alone for HEAD, else null. */
function answered(request, h, md5) {
  const etag = `"${md5}"`;
  h.set("ETag", etag);
  const inm = request.headers.get("If-None-Match");
  if (inm && inm.split(",").some(t => t.trim().replace(/^W\//, "") === etag)) return new Response(null, { status: 304, headers: h });
  if (request.method === "HEAD") return new Response(null, { status: 200, headers: h });
  return null;
}

async function part(env, base, [p, size]) {
  const r = await env.ASSETS.fetch(new URL(p, base));
  const len = r.headers.get("Content-Length");
  if (!r.ok || !r.body || (len !== null && Number(len) !== size)) throw new Error(`${p}: HTTP ${r.status}, ${len} bytes, not ${size}`);
  return r;
}

/** A large download stored as parts: streamed back as one file, in order, without holding it in memory. */
export async function serveSplit(request, env, ctx) {
  if (request.method !== "GET" && request.method !== "HEAD") return null;
  const url = new URL(request.url);
  let path;
  try { path = decodeURIComponent(url.pathname); } catch { return null; }
  if (!SPLIT.test(path)) return null;
  if (!partsIndex) partsIndex = readJSON(env, url, "/_parts/index.json", true).catch(e => { partsIndex = null; throw e; });
  const idx = await partsIndex, f = idx && idx.files[path];
  if (!f) return null;
  const h = new Headers(f.headers), early = answered(request, h, f.etag);
  if (early) return early;
  const first = await part(env, url, f.parts[0]); // a store that cannot answer is a 503 now, not a cut-off download
  let stream;
  if (typeof FixedLengthStream === "function") stream = new FixedLengthStream(f.size); // Cloudflare: sends Content-Length
  else { stream = new TransformStream(); h.set("Content-Length", String(f.size)); }
  const { readable, writable } = stream;
  const done = (async () => {
    let r = first;
    for (let i = 1; ; i++) {
      await r.body.pipeTo(writable, { preventClose: true });
      if (i >= f.parts.length) break;
      r = await part(env, url, f.parts[i]);
    }
    await writable.close();
  })().catch(err => {
    console.error(`${path} failed mid-stream:`, err && err.stack || err);
    return writable.abort(err).catch(() => {});
  });
  if (ctx && ctx.waitUntil) ctx.waitUntil(done);
  return new Response(readable, { status: 200, headers: h });
}

export default {
  async fetch(request, env, ctx) {
    try {
      const r = (await servePacked(request, env)) || (await serveSplit(request, env, ctx));
      if (r) return r;
    } catch (err) {
      console.error("packed or split file failed:", err && err.stack || err);
      return new Response("This page is briefly unavailable. Please try again in a minute.",
        { status: 503, headers: { "Content-Type": "text/plain; charset=utf-8", "Retry-After": "60", "Cache-Control": "no-store" } });
    }
    return env.ASSETS.fetch(request);
  },
};
