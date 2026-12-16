"""Where research was done and where it was about: the world map, a projection, country lookup and geocoding.

Country shapes are Natural Earth's 1:110m admin-0 countries (public domain, naturalearthdata.com), projected once with
the Equal Earth projection (areas stay true, so no region looks more studied than it is because it is drawn bigger)
and stored in engine/world.json. Countries too small for 1:110m (Singapore, Malta, Hong Kong ...) are kept as a point
from the 1:50m set, so research from them still has a place on the map.

To regenerate (not needed for a normal build):
    curl -LO https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_110m_admin_0_countries.geojson
    curl -LO https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_admin_0_countries.geojson
    python -m engine.geo ne_110m_admin_0_countries.geojson ne_50m_admin_0_countries.geojson

Places a discovery is about are named by the reading model and found on Wikipedia (its article's coordinates); a
found point must fall in the country the name gives, or it is placed at that country instead. Institutions come
with coordinates from OpenAlex.
"""
import json
import math
import os
import re
import sys
import time
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = WORLD = os.path.join(HERE, "world.json")

# Equal Earth (Šavrič, Patterson and Jenny 2018).
A1, A2, A3, A4 = 1.340264, -0.081106, 0.000893, 0.003796
M = math.sqrt(3) / 2
W = 1000.0
_XMAX = math.pi / (M * A1)                        # x at lon 180, lat 0 (the widest point)
_YMAX = (lambda t: t * (A1 + A2 * t * t + t ** 6 * (A3 + A4 * t * t)))(math.asin(M))
S = W / (2 * _XMAX)
H = round(2 * _YMAX * S, 1)


def project(lon, lat):
    """Longitude and latitude in degrees to x, y in the map's viewBox (0..W, 0..H; north up)."""
    lam, phi = math.radians(max(-180, min(180, lon))), math.radians(max(-90, min(90, lat)))
    t = math.asin(M * math.sin(phi))
    t2, t6 = t * t, t ** 6
    x = lam * math.cos(t) / (M * (A1 + 3 * A2 * t2 + t6 * (7 * A3 + 9 * A4 * t2)))
    y = t * (A1 + A2 * t2 + t6 * (A3 + A4 * t2))
    return round(W / 2 + x * S, 1), round(H / 2 - y * S, 1)


def _names(p):
    return sorted({p[k] for k in ("NAME", "NAME_LONG", "ADMIN", "FORMAL_EN", "NAME_EN") if p.get(k)} - {p["NAME"]})


def _code(p):
    a2 = p.get("ISO_A2_EH") or p.get("ISO_A2")
    return a2 if a2 and a2 != "-99" else None


def _simplify(pts, tol=0.35):
    """Douglas-Peucker in map units (a third of a pixel at full width): drops points nobody could see. A closed ring
    starts and ends on one point, so it is split at the point farthest from its start and each half done alone."""
    if len(pts) < 4:
        return pts
    if pts[0] == pts[-1]:
        k = max(range(1, len(pts) - 1), key=lambda m: math.hypot(pts[m][0] - pts[0][0], pts[m][1] - pts[0][1]))
        return _simplify(pts[: k + 1], tol) + _simplify(pts[k:], tol)[1:]
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        (x1, y1), (x2, y2) = pts[i], pts[j]
        dx, dy = x2 - x1, y2 - y1
        n = math.hypot(dx, dy) or 1e-9
        k, best = -1, tol
        for m in range(i + 1, j):
            d = abs(dy * (pts[m][0] - x1) - dx * (pts[m][1] - y1)) / n
            if d > best:
                k, best = m, d
        if k > 0:
            keep[k] = True
            stack += [(i, k), (k, j)]
    return [q for q, f in zip(pts, keep) if f]


def _path(geom):
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    out = []
    for poly in polys:
        for ring in poly:
            pts, last = [], None
            for lon, lat in ring:
                q = project(lon, lat)
                if q != last:
                    pts.append(q)
                    last = q
            if pts[0] != pts[-1]:
                pts.append(pts[0])
            pts = _simplify(pts)[:-1]   # the closing point is implied by z
            if len(pts) < 3:
                continue
            # absolute start, then relative steps: about half the bytes of absolute coordinates
            d = f"M{pts[0][0]:g} {pts[0][1]:g}"
            px, py = pts[0]
            for x, y in pts[1:]:
                d += f"l{round(x - px, 1):g} {round(y - py, 1):g}"
                px, py = x, y
            out.append(d + "z")
    return "".join(out)


def build(ne110, ne50):
    shapes = json.load(open(ne110))["features"]
    fine = json.load(open(ne50))["features"]
    countries, have = [], set()
    for f in shapes:
        p = f["properties"]
        a2 = _code(p)
        lx, ly = project(p["LABEL_X"], p["LABEL_Y"])
        countries.append({"a2": a2, "name": p["NAME"], "names": _names(p), "cont": p["CONTINENT"], "sub": p["SUBREGION"], "x": lx, "y": ly, "d": _path(f["geometry"])})
        have.add(a2)
    points = []
    for f in fine:
        p = f["properties"]
        a2 = _code(p)
        if a2 and a2 not in have:
            lx, ly = project(p["LABEL_X"], p["LABEL_Y"])
            points.append({"a2": a2, "name": p["NAME"], "names": _names(p), "cont": p["CONTINENT"], "sub": p["SUBREGION"], "x": lx, "y": ly})
            have.add(a2)
    # the outline of the whole projection, for the sea
    edge = [project(-180, lat) for lat in range(-90, 91, 5)] + [project(180, lat) for lat in range(90, -91, -5)]
    sea = "M" + "L".join(f"{x:g} {y:g}" for x, y in edge) + "z"
    graticule = []
    for lat in range(-60, 61, 30):
        pts = [project(lon, lat) for lon in range(-180, 181, 10)]
        graticule.append("M" + "L".join(f"{x:g} {y:g}" for x, y in pts))
    for lon in range(-150, 151, 30):
        pts = [project(lon, lat) for lat in range(-90, 91, 10)]
        graticule.append("M" + "L".join(f"{x:g} {y:g}" for x, y in pts))
    return {"source": "Natural Earth 1:110m and 1:50m admin-0 countries (public domain), Equal Earth projection",
            "w": W, "h": H, "sea": sea, "graticule": "".join(graticule), "countries": countries, "points": points}


# ── at run time ─────────────────────────────────────────────
_W = {}
ALIASES = {"usa": "US", "u.s.": "US", "u.s.a.": "US", "united states": "US", "america": "US", "uk": "GB", "u.k.": "GB",
           "britain": "GB", "great britain": "GB", "england": "GB", "scotland": "GB", "wales": "GB", "northern ireland": "GB",
           "russia": "RU", "south korea": "KR", "korea": "KR", "north korea": "KP", "czech republic": "CZ", "czechia": "CZ",
           "ivory coast": "CI", "cote d'ivoire": "CI", "dr congo": "CD", "drc": "CD", "democratic republic of the congo": "CD",
           "republic of the congo": "CG", "iran": "IR", "syria": "SY", "laos": "LA", "vietnam": "VN", "viet nam": "VN",
           "turkey": "TR", "turkiye": "TR", "eswatini": "SZ", "swaziland": "SZ", "burma": "MM", "myanmar": "MM",
           "east timor": "TL", "timor-leste": "TL", "macedonia": "MK", "north macedonia": "MK", "bosnia": "BA",
           "hong kong": "HK", "taiwan": "TW", "palestine": "PS", "holland": "NL", "the netherlands": "NL", "antarctica": "AQ"}
# Not places a study is about: a model asked for places sometimes offers these.
VAGUE = {"earth", "the earth", "world", "the world", "global", "worldwide", "globe", "planet earth", "laboratory", "lab", "online",
         "internet", "space", "outer space", "the moon", "moon", "mars", "the sun", "sun", "milky way", "universe", "the universe", "n/a", "none"}


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s.strip().lower().replace("’", "'"))


def world():
    if "w" not in _W:
        w = json.load(open(WORLD))
        names = dict(ALIASES)
        for c in w["countries"] + w["points"]:
            if c.get("a2"):
                for n in [c["name"]] + c.get("names", []):
                    names.setdefault(_norm(n), c["a2"])
        rings = []
        for c in w["countries"]:
            for part in re.findall(r"M[^Mz]*z?", c["d"]):
                nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", part)]
                pts = [(nums[0], nums[1])]
                for k in range(2, len(nums) - 1, 2):
                    pts.append((pts[-1][0] + nums[k], pts[-1][1] + nums[k + 1]))
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                rings.append((c["a2"], (min(xs), min(ys), max(xs), max(ys)), pts))
        _W.update(w=w, names=names, rings=rings, by={c["a2"]: c for c in w["countries"] + w["points"] if c.get("a2")})
    return _W["w"]


def country(a2):
    world()
    return _W["by"].get(a2)


def is_country(name):
    """Whether a place's name is a whole country ("Kenya", "the Netherlands")."""
    world()
    return _norm(name) in _W["names"]


def country_named(text):
    """The ISO code of a country named in a place's name ("Lake Turkana, Kenya" → KE), last part first, or None.
    A part that names two countries ("Iraq/Turkey", "Iraq and Turkey") gives the first."""
    world()
    for part in reversed([p for p in re.split(r"[,;()]", str(text)) if p.strip()]):
        for p in [part, *re.split(r"\s*(?:/|&|\band\b)\s*", part)]:
            if _norm(p) in _W["names"]:
                return _W["names"][_norm(p)]
    return None


def country_at(x, y):
    """The country whose outline holds this map point (even-odd rule over its rings), or None at sea."""
    world()
    hits = {}
    for a2, (x0, y0, x1, y1), pts in _W["rings"]:
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            continue
        inside, j = False, len(pts) - 1
        for i in range(len(pts)):
            (xi, yi), (xj, yj) = pts[i], pts[j]
            if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                inside = not inside
            j = i
        if inside:
            hits[a2] = not hits.get(a2, False)
    return next((a2 for a2, v in hits.items() if v), None)


def near(a2, x, y, tol=1.5):
    """Whether a map point lies within tol map units (about 40 km each at the equator) of a country's outline, or of
    its point for a country kept as a point: outlines at this scale are coarse, so a place by a border or on a coast
    can fall just outside its own country."""
    world()
    c = _W["by"].get(a2)
    if not c:
        return False
    if "d" not in c:
        return math.hypot(c["x"] - x, c["y"] - y) <= tol * 3
    for code, (x0, y0, x1, y1), pts in _W["rings"]:
        if code != a2 or not (x0 - tol <= x <= x1 + tol and y0 - tol <= y <= y1 + tol):
            continue
        for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
            dx, dy = bx - ax, by - ay
            t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / ((dx * dx + dy * dy) or 1e-9)))
            if math.hypot(ax + t * dx - x, ay + t * dy - y) <= tol:
                return True
    return False


def clean_places(xs, n=4):
    """A model's list of places, kept to specific places on Earth (at most n): [{"name", "lat"?, "lon"?}], the
    coordinates being the model's own rough guess, used only if the name cannot be looked up."""
    out = []
    for x in xs if isinstance(xs, list) else []:
        d = x if isinstance(x, dict) else {"name": x}
        s = re.sub(r"\s+", " ", str(d.get("name") or "")).strip(" .;")
        if not (2 < len(s) <= 80) or _norm(s) in VAGUE or any(o["name"].lower() == s.lower() for o in out):
            continue
        rec = {"name": s}
        try:
            lat, lon = float(d["lat"]), float(d["lon"])
            if -90 <= lat <= 90 and -180 <= lon <= 180 and (lat, lon) != (0, 0):
                rec.update(lat=round(lat, 2), lon=round(lon, 2))
        except (KeyError, TypeError, ValueError):
            pass
        out.append(rec)
    return out[:n]


def from_guess(name, lat, lon, today=""):
    """A model's rough coordinates for a place, kept only if they fall in (or just by) the country its name gives."""
    named = country_named(name)
    if not named or lat is None or lon is None:
        return None
    x, y = project(lon, lat)
    if country_at(x, y) != named and not near(named, x, y):
        return None
    return {"name": name, "checked": today, "lat": lat, "lon": lon, "a2": named, "precision": "approximate"}


WIKI = "https://en.wikipedia.org/w/api.php"
_BASE = {"action": "query", "format": "json", "formatversion": 2, "prop": "coordinates|pageprops", "ppprop": "disambiguation",
         "redirects": 1, "coprimary": "primary", "colimit": "max", "maxlag": 5}


def _hit(pg):
    c = (pg.get("coordinates") or [None])[0]
    if pg.get("missing") or pg.get("invalid") or "disambiguation" in (pg.get("pageprops") or {}) or not c or c.get("globe", "earth") != "earth":
        return None
    return {"lat": round(float(c["lat"]), 4), "lon": round(float(c["lon"]), 4), "title": pg["title"]}


def _titles(qs, http_get):
    """Wikipedia articles for exact titles, 50 to a request: {asked title: hit or None}."""
    out = {}
    for k in range(0, len(qs), 50):
        chunk = qs[k : k + 50]
        q = http_get(WIKI, params={**_BASE, "titles": "|".join(chunk)}, timeout=30).json().get("query") or {}
        step = {}
        for kind in ("normalized", "redirects"):
            for m in q.get(kind) or []:
                step[m["from"]] = m["to"]
        pages = {pg["title"]: pg for pg in q.get("pages") or []}
        for t in chunk:
            seen, cur = set(), t
            while cur in step and cur not in seen:
                seen.add(cur)
                cur = step[cur]
            out[t] = _hit(pages.get(cur) or {})
    return out


def _search(q, http_get):
    pages = (http_get(WIKI, params={**_BASE, "generator": "search", "gsrsearch": q, "gsrlimit": 1, "gsrnamespace": 0}, timeout=30)
             .json().get("query") or {}).get("pages") or []
    return _hit(pages[0]) if pages else None


def _accept(hit, named):
    """A found point and its country, or None when it lies outside the country the name gives (a different place of
    the same name), allowing for coarse borders and coasts."""
    x, y = project(hit["lon"], hit["lat"])
    a2 = country_at(x, y)
    if named and a2 != named:
        if not near(named, x, y):
            return None
        a2 = named
    return a2


def locate(names, http_get=None, today="", searches=12, pause=1.0):
    """Where named places are: {name: {"name", "lat", "lon", "a2", "precision": "place" | "country", "title", "url",
    "checked"}}. A name is tried as a Wikipedia title, then the part before its first comma as a title, then (for at
    most `searches` names) as a search; what is not found is placed at the country it names, or kept with no
    coordinates (and asked again after a while). Offline (no http_get), only named countries are placed. A failed
    request leaves its names out, so they are tried next time."""
    world()
    names = list(dict.fromkeys(n for n in names if n))
    out, named = {}, {n: country_named(n) for n in names}
    found = {}
    if http_get:
        ask = [n for n in names if _norm(n) not in _W["names"]]
        try:
            short = {n: n.split(",")[0].strip() for n in ask if "," in n}
            res = _titles(list(dict.fromkeys(ask + list(short.values()))), http_get)
            for n in ask:
                for q in (n, short.get(n)):
                    h = res.get(q) if q else None
                    a2 = _accept(h, named[n]) if h else None
                    if h and (a2 or not named[n]):
                        found[n] = {**h, "a2": a2}
                        break
            for n in [n for n in ask if n not in found][:searches]:
                time.sleep(pause)
                h = _search(n, http_get)
                a2 = _accept(h, named[n]) if h else None
                if h and (a2 or not named[n]):
                    found[n] = {**h, "a2": a2}
        except Exception:  # noqa: BLE001 — what was not reached is tried again next run
            names = [n for n in names if n in found or _norm(n) in _W["names"]]
    for n in names:
        rec = {"name": n, "checked": today}
        if n in found:
            h = found[n]
            out[n] = {**rec, **h, "precision": "place", "url": "https://en.wikipedia.org/wiki/" + h["title"].replace(" ", "_")}
        elif named[n] and country(named[n]):
            c = country(named[n])
            lon, lat = unproject(c["x"], c["y"])
            out[n] = {**rec, "lat": lat, "lon": lon, "a2": named[n], "precision": "country"}
        else:
            out[n] = rec
    return out


def unproject(x, y):
    """The inverse of project(), by Newton's method on the latitude (for country label points stored projected)."""
    yy = (H / 2 - y) / S
    t = yy / A1
    for _ in range(12):
        t2, t6 = t * t, t ** 6
        f = t * (A1 + A2 * t2 + t6 * (A3 + A4 * t2)) - yy
        fp = A1 + 3 * A2 * t2 + t6 * (7 * A3 + 9 * A4 * t2)
        t -= f / fp
    t2, t6 = t * t, t ** 6
    lam = (x - W / 2) / S * M * (A1 + 3 * A2 * t2 + t6 * (7 * A3 + 9 * A4 * t2)) / math.cos(t)
    return round(math.degrees(lam), 4), round(math.degrees(math.asin(math.sin(t) / M)), 4)


def institutions(ids, http_get):
    """Coordinates, city and country of OpenAlex institutions, 50 to a request: {short id: {...}}."""
    ids = sorted({str(i).rsplit("/", 1)[-1] for i in ids if i})
    out = {}
    for k in range(0, len(ids), 50):
        r = http_get("https://api.openalex.org/institutions", params={"filter": "openalex:" + "|".join(ids[k : k + 50]),
                     "select": "id,display_name,geo,country_code,type", "per_page": 50}, timeout=30)
        for i in r.json().get("results") or []:
            g = i.get("geo") or {}
            out[str(i["id"]).rsplit("/", 1)[-1]] = {"name": i.get("display_name"), "city": g.get("city"), "a2": i.get("country_code") or g.get("country_code"),
                                                     "lat": g.get("latitude"), "lon": g.get("longitude"), "type": i.get("type")}
    return out


if __name__ == "__main__":
    data = build(sys.argv[1], sys.argv[2])
    with open(OUT, "w") as f:
        json.dump(data, f, separators=(",", ":"), ensure_ascii=False)
    print(f"wrote {OUT}: {len(data['countries'])} countries, {len(data['points'])} small ones as points, {os.path.getsize(OUT) // 1024} KB")
