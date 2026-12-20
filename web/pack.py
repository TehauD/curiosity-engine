"""Pack the many small pages of single researchers and concepts into a few bundle files.

A free Cloudflare site holds at most 20,000 files, and each discovery brings about five new researchers and six new
concepts, each with its own page (and a feed and an API record), so the site would pass that limit within weeks.
The build still writes every page exactly as before; this step then moves the pages it was told to pack into bundles
under /_pack/, and web/worker.js answers each one at its usual address with the same body, headers and redirects that
Cloudflare gave the plain file. Nothing about the addresses or the pages changes.

Layout: /_pack/index.json says how many bundles there are, which address prefixes are packed and the header sets
used; /_pack/<n>.json maps an address to [header set, ETag, gzipped body in base64, header set of its redirects].
An address goes to bundle fnv1a(address) & (count - 1), the same hash web/worker.js uses.
Standard library only, like the rest of the build.
"""
import base64
import gzip
import hashlib
import json
import os
import re

PREFIXES = ("/people/", "/concepts/", "/api/v1/people/", "/api/v1/concepts/")
SHARD_BYTES = 512 * 1024  # a bundle the Worker can read well inside the free plan's CPU time per request
MIN_SHARDS = 16
# What Cloudflare's static files send before _headers is applied (checked against the live site).
TYPES = {".html": "text/html", ".json": "application/json", ".xml": "application/xml"}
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


# ── packing ─────────────────────────────────────────────────────
def pack(out, rels, host=""):
    """Move the files `rels` (paths relative to `out`) into bundles under out/_pack/. Returns (files packed, bundles)."""
    hp = os.path.join(out, "_headers")
    rules = parse_headers(open(hp, encoding="utf-8").read() if os.path.exists(hp) else "", host)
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
        ext = os.path.splitext(rel)[1]
        h = hset(headers_for(rules, a, [("Content-Type", TYPES.get(ext, "application/octet-stream")), ("Cache-Control", CACHE)]))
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
    for rel in set(rels):
        os.remove(os.path.join(out, rel))
        d = os.path.dirname(os.path.join(out, rel))
        while d != out and os.path.isdir(d) and not os.listdir(d):
            os.rmdir(d)
            d = os.path.dirname(d)
    return len(entries), n


def entries(out):
    """Every packed address with its record, read back from the bundles."""
    m = json.load(open(os.path.join(out, "_pack", "index.json"), encoding="utf-8"))
    for i in range(m["n"]):
        yield from json.load(open(os.path.join(out, "_pack", f"{i}.json"), encoding="utf-8")).items()


def body(entry):
    return gzip.decompress(base64.b64decode(entry[2]))


def unpack(out):
    """Write the packed files back where the build first wrote them (for tests and local browsing)."""
    n = 0
    for a, e in entries(out):
        rel = (a + "index.html" if a.endswith("/") else a).lstrip("/")
        path = os.path.join(out, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(body(e))
        n += 1
    return n


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 3 and sys.argv[1] == "--unpack":
        print(f"unpacked {unpack(sys.argv[2])} files into {sys.argv[2]}")
    else:
        sys.exit("usage: python3 web/pack.py --unpack <site dir>")
