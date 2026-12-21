"""Keep the built site inside the free Cloudflare plan's two file limits, without changing a single address.

At most 20,000 files. Each discovery brings about five new researchers and six new concepts, each with its own page
(and a feed and an API record), plus its own API record and raw JSON, so the site would pass that limit within
months. pack() moves those many small files into a few bundles under /_pack/.

At most 25 MiB a file. The full downloads (corpus.json, the graph exports) grow with every discovery and would pass
that within months. split() stores each large download as parts under /_parts/.

The build still writes every file exactly as before; these steps then move them, and web/worker.js answers each at
its usual address with the same body, headers and redirects that Cloudflare gave the plain file.

Layout: /_pack/index.json says how many bundles there are, which address prefixes are packed and the header sets
used; /_pack/<n>.json maps an address to [header set, ETag, gzipped body in base64, header set of its redirects].
An address goes to bundle fnv1a(address) & (count - 1), the same hash web/worker.js uses. /_parts/index.json maps
each split address to its size, ETag, headers and parts, in order.
Standard library only, like the rest of the build.
"""
import base64
import gzip
import hashlib
import json
import os
import re

PREFIXES = ("/people/", "/concepts/", "/api/v1/people/", "/api/v1/concepts/", "/api/v1/discoveries/", "/data/items/")
SHARD_BYTES = 512 * 1024  # a bundle the Worker can read well inside the free plan's CPU time per request
MIN_SHARDS = 16
# What Cloudflare's static files send before _headers is applied (checked against the live site; None: no
# Content-Type at all).
TYPES = {".html": "text/html", ".json": "application/json", ".xml": "application/xml", ".csv": "text/csv",
         ".jsonld": "application/ld+json", ".bib": None, ".graphml": None}
# Splitting: downloads under these folders past SPLIT_OVER are stored as parts of at most PART_BYTES (at least two, so
# the Worker's joining is in use long before any file nears the limit). LIMIT is Cloudflare's, per file.
SPLIT_UNDER = ("/data/", "/api/")
SPLIT_OVER = 2 * 1024 * 1024
PART_BYTES = 8 * 1024 * 1024
LIMIT = 25 * 1024 * 1024
CACHE = "public, max-age=0, must-revalidate"


def fnv1a(s):
    h = 0x811C9DC5
    for b in s.encode("utf-8"):
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


def address(rel):
    """The address a file is served at: a page by its folder, with the trailing slash; anything else as it is."""
    a = "/" + rel.replace(os.sep, "/")
    return a[: -len("index.html")] if a.endswith("/index.html") else a


# ── _headers, read the way Cloudflare reads it ─────────────────
def parse_headers(text, host=""):
    """Rules from a _headers file: [(regex, [(name, value)], [removed names])]. A rule for another host is left out;
    a rule for this host keeps only its path."""
    rules, cur = [], None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[0].isspace():
            pat = line.strip()
            m = re.match(r"https?://([^/]+)(/.*)?$", pat)
            if m:
                if m.group(1) != host:
                    cur = None
                    continue
                pat = m.group(2) or "/"
            rx = "".join(".*" if p == "*" else "[^/]+" if p.startswith(":") else re.escape(p)
                         for p in re.split(r"(\*|:[A-Za-z0-9_]+)", pat) if p)
            cur = (re.compile("^" + rx + "$"), [], [])
            rules.append(cur)
        elif cur is not None:
            s = line.strip()
            if s.startswith("!"):
                cur[2].append(s[1:].strip().lower())
            elif ":" in s:
                k, v = s.split(":", 1)
                cur[1].append((k.strip(), v.strip()))
    return rules


def headers_for(rules, path, base):
    """The headers a response for `path` gets: the base ones, then every matching rule in order. A header named twice
    is joined with a comma, except Content-Type, which a rule replaces."""
    out = {k.lower(): [k, v] for k, v in base}
    for rx, sets, drops in rules:
        if not rx.match(path):
            continue
        for k, v in sets:
            lk = k.lower()
            if lk in out and lk != "content-type" and v != out[lk][1]:
                out[lk][1] = f"{out[lk][1]}, {v}"
            else:
                out[lk] = [k, v]
        for d in drops:
            out.pop(d, None)
    return [[k, v] for k, v in out.values()]


def base_headers(rel):
    t = TYPES.get(os.path.splitext(rel)[1], "application/octet-stream")
    return ([("Content-Type", t)] if t else []) + [("Cache-Control", CACHE)]


def site_rules(out, host):
    hp = os.path.join(out, "_headers")
    return parse_headers(open(hp, encoding="utf-8").read() if os.path.exists(hp) else "", host)


def remove(out, rels):
    """Delete moved files, then each folder they leave empty (each folder looked at once, deepest first: a folder of
    thousands of records is listed once, not once per record)."""
    dirs = set()
    for rel in rels:
        os.remove(os.path.join(out, rel))
        dirs.add(os.path.dirname(os.path.join(out, rel)))
    for d in sorted(dirs, key=lambda d: d.count(os.sep), reverse=True):
        while d != out and os.path.isdir(d) and not os.listdir(d):
            os.rmdir(d)
            d = os.path.dirname(d)


# ── packing ─────────────────────────────────────────────────────
def pack(out, rels, host=""):
    """Move the files `rels` (paths relative to `out`) into bundles under out/_pack/. Returns (files packed, bundles)."""
    rules = site_rules(out, host)
    sets, index = [], {}

    def hset(h):
        k = json.dumps(h, sort_keys=True)
        if k not in index:
            index[k] = len(sets)
            sets.append(h)
        return index[k]

    entries, total = {}, 0
    for rel in sorted(set(rels)):
        path = os.path.join(out, rel)
        a = address(rel)
        if not any(a.startswith(p) and len(a) > len(p) for p in PREFIXES):
            raise ValueError(f"{a} is not a page under a packed prefix")
        body = open(path, "rb").read()
        h = hset(headers_for(rules, a, base_headers(rel)))
        # A page's redirects (to its trailing slash) carry only the rules for the address asked for, as on the live site.
        r = hset(headers_for(rules, a.rstrip("/"), [])) if a.endswith("/") else -1
        z = base64.b64encode(gzip.compress(body, 9, mtime=0)).decode("ascii")
        entries[a] = [h, hashlib.md5(body).hexdigest(), z, r]
        total += len(z) + len(a) + 48
    n = MIN_SHARDS
    while n * SHARD_BYTES < total:
        n *= 2
    shards = [{} for _ in range(n)]
    for a, e in entries.items():
        shards[fnv1a(a) & (n - 1)][a] = e
    pdir = os.path.join(out, "_pack")
    os.makedirs(pdir, exist_ok=True)
    for i, s in enumerate(shards):
        with open(os.path.join(pdir, f"{i}.json"), "w", encoding="utf-8") as f:
            json.dump(s, f, separators=(",", ":"), sort_keys=True)
    with open(os.path.join(pdir, "index.json"), "w", encoding="utf-8") as f:
        json.dump({"v": 1, "n": n, "count": len(entries), "prefixes": list(PREFIXES), "headers": sets}, f, separators=(",", ":"))
    remove(out, set(rels))
    return len(entries), n


# ── splitting ───────────────────────────────────────────────────
def split(out, host="", over=SPLIT_OVER, part=PART_BYTES):
    """Store each download under SPLIT_UNDER larger than `over` as parts under out/_parts/, in order, and remove it.
    Returns [(address, size, parts)]. A file type whose headers are not known is left alone (check() then names it if
    it ever passes the limit)."""
    rules, files, done = site_rules(out, host), {}, []
    for root, dirs, names in os.walk(out):
        dirs[:] = sorted(d for d in dirs if not d.startswith("_"))
        for name in sorted(names):
            rel = os.path.relpath(os.path.join(root, name), out)
            a = address(rel)
            size = os.path.getsize(os.path.join(out, rel))
            if size <= over or not a.startswith(SPLIT_UNDER) or os.path.splitext(rel)[1] not in TYPES or a.endswith("/"):
                continue
            body = open(os.path.join(out, rel), "rb").read()
            k = max(2, -(-size // part))
            step = -(-size // k)
            parts = []
            for i in range(k):
                p = f"/_parts{a}.{i}.part"
                dest = os.path.join(out, p.lstrip("/"))
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "wb") as f:
                    f.write(body[i * step:(i + 1) * step])
                parts.append([p, len(body[i * step:(i + 1) * step])])
            files[a] = {"size": size, "etag": hashlib.md5(body).hexdigest(), "headers": headers_for(rules, a, base_headers(rel)), "parts": parts}
            done.append((a, size, k, rel))
    remove(out, [rel for *_, rel in done])
    done = [(a, size, k) for a, size, k, _ in done]
    if files:
        with open(os.path.join(out, "_parts", "index.json"), "w", encoding="utf-8") as f:
            json.dump({"v": 1, "files": files}, f, separators=(",", ":"), sort_keys=True)
    return done


def joined(out, a):
    """A split download's bytes, put back together from its parts."""
    m = json.load(open(os.path.join(out, "_parts", "index.json"), encoding="utf-8"))["files"][a]
    return b"".join(open(os.path.join(out, p.lstrip("/")), "rb").read() for p, _ in m["parts"])


def check(out, limit=LIMIT):
    """Files Cloudflare would refuse (over its per-file limit), largest first: [(path, bytes)]."""
    big = []
    for root, _, names in os.walk(out):
        for name in names:
            f = os.path.join(root, name)
            if os.path.getsize(f) > limit:
                big.append((os.path.relpath(f, out), os.path.getsize(f)))
    return sorted(big, key=lambda x: -x[1])


def entries(out):
    """Every packed address with its record, read back from the bundles."""
    m = json.load(open(os.path.join(out, "_pack", "index.json"), encoding="utf-8"))
    for i in range(m["n"]):
        yield from json.load(open(os.path.join(out, "_pack", f"{i}.json"), encoding="utf-8")).items()


def body(entry):
    return gzip.decompress(base64.b64decode(entry[2]))


def unpack(out):
    """Write the packed and split files back where the build first wrote them (for tests and local browsing)."""
    n = 0
    put = []
    if os.path.exists(os.path.join(out, "_pack", "index.json")):
        put += [(a, body(e)) for a, e in entries(out)]
    if os.path.exists(os.path.join(out, "_parts", "index.json")):
        put += [(a, joined(out, a)) for a in json.load(open(os.path.join(out, "_parts", "index.json"), encoding="utf-8"))["files"]]
    for a, data in put:
        rel = (a + "index.html" if a.endswith("/") else a).lstrip("/")
        path = os.path.join(out, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        n += 1
    return n


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 3 and sys.argv[1] == "--unpack":
        print(f"unpacked {unpack(sys.argv[2])} files into {sys.argv[2]}")
    else:
        sys.exit("usage: python3 web/pack.py --unpack <site dir>")
