"""The World page: where the research the engine keeps was done (its authors' institutions and countries, from OpenAlex)
and which places on Earth it is about (named by the reading model, located on Wikipedia), drawn on one map.

Standard library only, like the rest of the site build: the map's shapes and projection come from engine/geo.py."""
import json
import os
import re
import sys
from collections import Counter, defaultdict
from html import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from engine import geo  # noqa: E402

E = lambda s: escape(str(s), quote=True)
BREAKS = [1, 2, 4, 10, 25]          # discoveries per country: the five steps of the "done" shading
OCEAN = "Oceans and seas"
CONTS = ["Africa", "Asia", "Europe", "North America", "South America", "Oceania", "Antarctica", OCEAN]
HOW = {"place": "Wikipedia", "approximate": "the reading model's estimate, inside the named country", "country": "country only"}


def key(s):
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-") or "x"


def step(n):
    return sum(n >= b for b in BREAKS)


def jdump(obj):
    # as the main build does: JSON embedded in a page can never close its <script> block or open a comment
    return (json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


class World:
    def __init__(self, S):
        self.S = S
        try:
            with open(os.path.join(S.data, "geo.json"), encoding="utf-8") as f:
                G = json.load(f) or {}
        except (OSError, ValueError):
            G = {}
        self.updated = G.get("updated")
        self.w = geo.world()
        self.by = {c["a2"]: c for c in self.w["countries"] + self.w["points"] if c.get("a2")}
        GI, GP = G.get("institutions") or {}, G.get("places") or {}
        self.done = defaultdict(list)          # country -> discoveries with an author based there
        self.item_done = {}                    # discovery -> countries its authors were based in
        self.inst = {}                         # OpenAlex institution id -> where it is and what was done there
        self.places = {}                       # place key -> where it is and what is about it
        self.item_places = defaultdict(list)   # discovery -> place keys
        self.asked = 0                         # discoveries whose places have been asked for
        self.named = defaultdict(list)         # (discovery, place key) -> the names the reading model gave it
        for it in S.by_date:
            iid, a = it["id"], it.get("authority") or {}
            cs = list(dict.fromkeys(c for c in a.get("countries") or [] if c in self.by))
            self.item_done[iid] = cs
            for c in cs:
                self.done[c].append(iid)
            for au in a.get("authors") or []:
                for i in au.get("institutions") or []:
                    k = str(i.get("openalex") or "").rsplit("/", 1)[-1]
                    g = GI.get(k) or {}
                    if not k or g.get("lat") is None or g.get("lon") is None:
                        continue
                    r = self.inst.setdefault(k, {"id": k, "name": g.get("name") or i.get("name") or k, "city": g.get("city"),
                                                 "a2": g.get("a2") or i.get("country"), "xy": geo.project(g["lon"], g["lat"]),
                                                 "ll": [g["lon"], g["lat"]], "items": []})
                    if iid not in r["items"]:
                        r["items"].append(iid)
            if "places" in it:
                self.asked += 1
            for p in it.get("places") or []:
                g = GP.get(p.get("name")) or {}
                if g.get("lat") is None or g.get("lon") is None:
                    continue
                # names that Wikipedia resolves to one article are one place
                name = g["title"] if g.get("precision") == "place" and g.get("title") else p["name"]
                k = key(name if g.get("precision") == "place" else p["name"])
                r = self.places.setdefault(k, {"key": k, "name": name, "a2": g.get("a2"), "xy": geo.project(g["lon"], g["lat"]), "ll": [g["lon"], g["lat"]],
                                               "prec": g.get("precision") or "place", "url": g.get("url") if g.get("precision") == "place" else None,
                                               "asked": [], "items": []})
                if p["name"] not in r["asked"]:
                    r["asked"].append(p["name"])
                self.named[(iid, k)].append(p["name"])
                if iid not in r["items"]:
                    r["items"].append(iid)
                    self.item_places[iid].append(k)
        self.studied = defaultdict(list)       # country -> discoveries about a place in it
        for p in self.places.values():
            for i in p["items"]:
                if p["a2"] and i not in self.studied[p["a2"]]:
                    self.studied[p["a2"]].append(i)

    # ── helpers ────────────────────────────────────────────────
    def cname(self, a2):
        return (self.by.get(a2) or {}).get("name") or a2 or OCEAN

    def cont(self, a2):
        c = (self.by.get(a2) or {}).get("cont")
        return OCEAN if not c or c.startswith("Seven seas") else c

    def pname(self, p):
        """A place with its country, unless its name already says it."""
        n = p["name"]
        if p["a2"] and p["prec"] != "country" and geo.country_named(n) != p["a2"]:
            n += ", " + self.cname(p["a2"])
        return n

    def link_c(self, a2):
        return f'<a href="/world/?c={E(a2)}">{E(self.cname(a2))}</a>'

    def link_p(self, k):
        return f'<a href="/world/?place={E(k)}">{E(self.pname(self.places[k]))}</a>'

    def node_geo(self, iid):
        """Where the main map's globe puts a discovery, and on what grounds: [longitude, latitude, "a" (the place it
        studied) or "d" (where its authors worked), what is there, its link on the World page, how it was located].
        The last is "place" (found on Wikipedia), "approximate" (the reading model's estimate, inside the country it
        named), "country" (only the country is known), "inst" (the institution's own coordinates, from OpenAlex) or
        "authors" (only the authors' country is known); then the institution's city as OpenAlex gives it ("" for the
        others) and the country's name ("" when unknown), which the globe names its busiest places by; None when
        nothing is known."""
        for k in self.item_places.get(iid) or []:
            p = self.places[k]
            return [*p["ll"], "a", self.pname(p), f"/world/?place={k}", p["prec"], "", self.cname(p["a2"]) if p["a2"] else ""]
        a = (self.S.items[iid].get("authority") or {})
        for au in a.get("authors") or []:
            for i in au.get("institutions") or []:
                r = self.inst.get(str(i.get("openalex") or "").rsplit("/", 1)[-1])
                if r:
                    return [*r["ll"], "d", r["name"] + (f", {r['city']}" if r.get("city") and r["city"] not in r["name"] else ""),
                            f"/world/?inst={r['id']}", "inst", r.get("city") or "", self.cname(r["a2"]) if r.get("a2") else ""]
        for a2 in self.item_done.get(iid) or []:   # institutions not located yet: the authors' first country
            c = self.by[a2]
            return [*geo.unproject(c["x"], c["y"]), "d", c["name"], f"/world/?c={a2}", "authors", "", c["name"]]
        return None

    COLS = ["id", "title", "role", "place", "named_as", "country", "lat", "lon", "basis", "source"]
    BASIS = {"place": "Wikipedia article", "approximate": "the reading model's estimate, inside the country it named",
             "country": "country only (its centre)", "inst": "the institution's coordinates in OpenAlex"}

    def rows(self):
        """The Data page's places.csv: one row for each place a discovery studied and each institution its authors
        worked at, with the grounds for the coordinates, so a reader can audit any point on the globe or World page."""
        out = []
        for it in self.S.by_date:
            iid = it["id"]
            for k in self.item_places.get(iid) or []:
                p = self.places[k]
                out.append([iid, it["title"], "studied", self.pname(p), "; ".join(dict.fromkeys(self.named[(iid, k)])), p["a2"] or "",
                            p["ll"][1], p["ll"][0], self.BASIS.get(p["prec"], p["prec"]), p.get("url") or ""])
            seen = set()
            for au in (it.get("authority") or {}).get("authors") or []:
                for i in au.get("institutions") or []:
                    r = self.inst.get(str(i.get("openalex") or "").rsplit("/", 1)[-1])
                    if r and r["id"] not in seen:
                        seen.add(r["id"])
                        out.append([iid, it["title"], "authors' institution", r["name"] + (f", {r['city']}" if r.get("city") and r["city"] not in r["name"] else ""),
                                    "", r["a2"] or "", r["ll"][1], r["ll"][0], self.BASIS["inst"], f"https://openalex.org/{r['id']}"])
        return out

    def earth(self):
        """Country outlines for the main map's globe, as longitude, latitude pairs, simplified for a 3D scene and loaded
        only when the Earth form is opened. Simplified in the World page's projection, then turned back into degrees."""
        geo.world()
        lines = []
        for _, _, pts in geo._W["rings"]:
            q = geo._simplify(pts + pts[:1], 0.6)
            if len(q) >= 3:
                lines.append([round(v, 1) for xy in q for v in geo.unproject(*xy)])   # a tenth of a degree is finer than the outlines
        return {"lines": lines}

    def facts(self, it):
        """The "Where" line of a discovery's provenance card, or "" when nothing is known."""
        done, about = self.item_done.get(it["id"]) or [], self.item_places.get(it["id"]) or []
        out = []
        if done:
            out.append("Done in " + ", ".join(self.link_c(c) for c in done[:4]) + (f" and {len(done) - 4} more" if len(done) > 4 else ""))
        if about:
            out.append("About " + "; ".join(self.link_p(k) for k in about))
        return " · ".join(out)

    def local(self, ids):
        """Of these discoveries about places, how many had an author based in a country they studied."""
        n = k = 0
        for i in ids:
            cs = {self.places[p]["a2"] for p in self.item_places.get(i) or [] if self.places[p]["a2"]}
            if cs and self.item_done.get(i):
                n += 1
                k += bool(cs & set(self.item_done[i]))
        return k, n

    # ── the page ───────────────────────────────────────────────
    def svg(self):
        w, S = self.w, self.S
        lands = []
        for c in w["countries"]:
            a2, n = c.get("a2"), len(self.done.get(c.get("a2"), []))
            attrs = f' data-a2="{E(a2)}"' if a2 else ""
            if a2 and (n or self.studied.get(a2)):
                attrs += f' tabindex="0" role="button" aria-label="{E(c["name"])}"'
            lands.append(f'<path class="c{step(n)}" d="{c["d"]}"{attrs}/>')
        tiny = "".join(f'<circle class="tiny c{step(len(self.done.get(c["a2"], [])))}" cx="{c["x"]}" cy="{c["y"]}" r="2.6" data-a2="{E(c["a2"])}" '
                       f'tabindex="0" role="button" aria-label="{E(c["name"])}"/>'
                       for c in w["points"] if c.get("a2") and (self.done.get(c["a2"]) or self.studied.get(c["a2"])))
        # institutions: bigger where more discoveries were done; smallest drawn last so none hides under another
        # (reached from the keyboard through each country's list of institutions, not one tab stop each)
        inst = "".join(f'<circle cx="{r["xy"][0]:g}" cy="{r["xy"][1]:g}" r="{min(9, 2.6 + 1.3 * (len(r["items"]) - 1) ** .5):.1f}" data-i="{E(r["id"])}"/>'
                       for r in sorted(self.inst.values(), key=lambda r: -len(r["items"])))
        def pdot(p):
            k = Counter(S.items[i]["topic"] for i in p["items"]).most_common(1)[0][0]
            r = min(10, 3.4 + 1.6 * (len(p["items"]) - 1) ** .5)
            return (f'<circle class="{p["prec"]}" cx="{p["xy"][0]}" cy="{p["xy"][1]}" r="{r:.1f}" data-p="{E(p["key"])}" style="--c:{S.tvar(k)}" '
                    f'tabindex="-1" role="button" aria-label="{E(self.pname(p))}"/>')
        places = "".join(pdot(p) for p in sorted(self.places.values(), key=lambda p: -len(p["items"])))
        return (f'<svg class="wmap" viewBox="0 0 {w["w"]:g} {w["h"]:g}" aria-label="World map: where the research was done and what it is about" role="group">'
                f'<path class="sea" d="{w["sea"]}"/><path class="grat" d="{w["graticule"]}"/><g class="lands">{"".join(lands)}</g>'
                f'<g class="tinies">{tiny}</g><g class="idots" data-layer="done">{inst}</g><g class="pdots" data-layer="studied">{places}</g></svg>')

    def data(self):
        S = self.S
        ids = [it["id"] for it in S.by_date if self.item_done.get(it["id"]) or self.item_places.get(it["id"])]
        ix = {i: n for n, i in enumerate(ids)}
        return {
            "topics": [[t["id"], t["name"], S.tvar(t["id"])] for t in S.topics],
            "items": [[S.items[i]["title"], S.url(S.items[i]), S.items[i]["topic"]] for i in ids],
            "names": {a2: self.cname(a2) for a2 in set(self.done) | set(self.studied) | {r["a2"] for r in self.inst.values() if r["a2"] in self.by}},
            "done": {a2: [ix[i] for i in v] for a2, v in self.done.items()},
            "studied": {a2: [ix[i] for i in v] for a2, v in self.studied.items()},
            "inst": {k: [r["name"], r["city"], r["a2"], [ix[i] for i in r["items"]]] for k, r in self.inst.items()},
            "places": {k: [self.pname(p), p["a2"], p["prec"], p["url"], [ix[i] for i in p["items"]]] for k, p in self.places.items()},
            "from": {ix[i]: self.item_done[i] for i in ids if self.item_done.get(i) and self.item_places.get(i)},
            "breaks": BREAKS,
        }

    def insights(self):
        S, out = self.S, []
        with_c = [i for i, cs in self.item_done.items() if cs]
        if with_c:
            top = sorted(self.done.items(), key=lambda kv: -len(kv[1]))[:3]
            share = ", ".join(f'{self.link_c(a2)} {len(v) / len(with_c):.0%}' for a2, v in top)
            out.append(f'<li>Authors of {len(with_c)} of the {len(S.items)} discoveries are placed, in {len(self.done)} countries. '
                       f'Most often: {share} (a discovery counts once for each country among its authors).</li>')
            by_c = Counter()
            for i in with_c:
                for c in {self.cont(a2) for a2 in self.item_done[i]}:
                    by_c[c] += 1
            low = [c for c in CONTS[:6] if by_c[c] / len(with_c) < .05]
            if low:
                out.append(f'<li>Few come from {", ".join(low[:-1]) + (" or " if len(low) > 1 else "") + low[-1]}: under 5% of placed discoveries each, '
                           'which says as much about the sources read (mostly English-language, arXiv-heavy) as about where research happens.</li>')
        if self.places:
            about = {i for p in self.places.values() for i in p["items"]}
            out.append(f'<li>{len(about)} of the {self.asked} discoveries read for places so far are about {len(self.places)} places on Earth, in {len(self.studied)} countries'
                       + (f' and {sum(1 for p in self.places.values() if not p["a2"])} at sea' if any(not p["a2"] for p in self.places.values()) else "") + ".</li>")
            k, n = self.local(about)
            if n >= 5:
                out.append(f'<li>{k} of the {n} ({k / n:.0%}) with both known had an author based in a country they studied; the rest were studied from elsewhere.</li>')
            away = sorted((a2 for a2 in self.studied if a2 not in self.done), key=lambda a2: -len(self.studied[a2]))
            if away:
                out.append('<li>Studied here but with no author based there: ' + ", ".join(self.link_c(a2) for a2 in away[:8])
                           + (f" and {len(away) - 8} more" if len(away) > 8 else "") + ".</li>")
        return "<ul class='winsights'>" + "".join(out) + "</ul>" if out else ""

    def regions(self):
        rows = []
        for c in CONTS:
            done = {i for a2, v in self.done.items() if self.cont(a2) == c for i in v}
            about = {i for p in self.places.values() if self.cont(p["a2"]) == c for i in p["items"]}
            pl = sum(1 for p in self.places.values() if self.cont(p["a2"]) == c)
            if not (done or about):
                continue
            k, n = self.local(about) if c != OCEAN else (0, 0)
            rows.append(f'<tr><th scope="row">{E(c)}</th><td class="n">{len(done) or "—"}</td><td class="n">{pl or "—"}</td><td class="n">{len(about) or "—"}</td>'
                        f'<td class="n">{f"{k} of {n}" if n else "—"}</td></tr>')
        return ('<div class="tw" tabindex="0"><table><caption class="sr">Discoveries by region</caption><thead><tr><th>Region</th>'
                '<th class="n">Done there</th><th class="n">Places studied</th><th class="n">Discoveries about them</th><th class="n">With a local author</th>'
                '</tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>")

    def tables(self):
        S = self.S
        cs = sorted(set(self.done) | set(self.studied), key=lambda a2: (-len(self.done.get(a2, [])), -len(self.studied.get(a2, [])), self.cname(a2)))
        ninst = Counter(r["a2"] for r in self.inst.values())
        crow = lambda a2: (f'<tr><th scope="row">{self.link_c(a2)}</th><td>{E(self.cont(a2))}</td><td class="n">{len(self.done.get(a2, [])) or "—"}</td>'
                           f'<td class="n">{ninst[a2] or "—"}</td><td class="n">{len(self.studied.get(a2, [])) or "—"}</td></tr>')
        out = (f'<details class="wtable" id="countries"><summary>Countries as a table ({len(cs)})</summary><div class="tw" tabindex="0"><table>'
               '<thead><tr><th>Country</th><th>Region</th><th class="n">Discoveries done there</th><th class="n">Institutions</th><th class="n">Discoveries about it</th></tr></thead><tbody>'
               + "".join(crow(a2) for a2 in cs) + "</tbody></table></div></details>")
        if self.places:
            def prow(p):
                its = [S.items[i] for i in p["items"]]
                how = (f'<a href="{E(p["url"])}" rel="external nofollow noopener">Wikipedia</a>' if p["url"] else E(HOW.get(p["prec"], p["prec"])))
                links = "; ".join(f'<a href="{S.url(it)}">{E(it["title"][:70])}</a>' for it in its[:3]) + (f" and {len(its) - 3} more" if len(its) > 3 else "")
                return (f'<tr><th scope="row">{self.link_p(p["key"])}</th><td>{self.link_c(p["a2"]) if p["a2"] else E(OCEAN)}</td>'
                        f'<td>{links}</td><td>{how}</td></tr>')
            ps = sorted(self.places.values(), key=lambda p: (-len(p["items"]), self.pname(p)))
            out += (f'<details class="wtable" id="places"><summary>Places as a table ({len(ps)})</summary><div class="tw" tabindex="0"><table>'
                    '<thead><tr><th>Place</th><th>Country</th><th>Discoveries</th><th>Located by</th></tr></thead><tbody>'
                    + "".join(prow(p) for p in ps) + "</tbody></table></div></details>")
        return out

    def page(self):
        S = self.S
        name = S.persona_name()
        n_pl = len(self.places)
        layer = "studied" if n_pl >= 8 else "done"
        present = [t for t in S.topics if any(S.items[i]["topic"] == t["id"] for v in (self.done, self.studied) for ids in v.values() for i in ids)]
        chips = ('<div class="wfilter chips" role="group" aria-label="Show domains"><button type="button" class="chip on" data-k="" aria-pressed="true">All domains</button>'
                 + "".join(f'<button type="button" class="chip" data-k="{E(t["id"])}" aria-pressed="false" style="--c:{S.tvar(t["id"])}">{E(t["name"])}</button>'
                           for t in present) + "</div>")
        seg = ('<div class="wseg" role="radiogroup" aria-label="Layer">'
               + "".join(f'<label><input type="radio" name="wlayer" value="{v}"{" checked" if v == layer else ""}> {l}</label>'
                         for v, l in (("studied", "Where it was about"), ("done", "Where it was done"))) + "</div>")
        lbl = lambda i: f"{BREAKS[i]}+" if i == len(BREAKS) - 1 else (f"{BREAKS[i]}" if BREAKS[i + 1] - BREAKS[i] == 1 else f"{BREAKS[i]}–{BREAKS[i + 1] - 1}")
        legend = ('<div class="wlegend" data-layer="done"><span class="muted">Discoveries with an author based there</span>'
                  + "".join(f'<span><i class="sw c{i + 1}"></i>{lbl(i)}</span>' for i in range(len(BREAKS)))
                  + '<span><i class="idot"></i>Institution (bigger: more discoveries)</span></div>'
                  '<div class="wlegend" data-layer="studied"><span class="muted">Places the work is about, coloured by domain</span>'
                  '<span><i class="pdot"></i>Located place</span><span><i class="pdot ring"></i>Only the country is known</span>'
                  '<span class="muted">bigger: more discoveries</span></div>')
        empty = ("" if n_pl else f'<p class="small muted wnote" data-layer="studied">No places yet: {name} has just started naming where each discovery\'s research took place. '
                 f'Older discoveries are asked a few dozen at a time, so this layer fills in over the next day or so ({self.asked} of {len(S.items)} asked so far).</p>')
        ins = self.insights()
        body = (f'<div class="pagehead"><div class="kicker">Geography</div><h1>World</h1>'
                f'<p class="lede">Where the research {E(name)} keeps was done, and the places on Earth it is about (the lakes, deserts, '
                'cities, seas and excavations behind each finding), counted by country and region. Read together, the two show whose ground is studied and from where.</p>'
                '<p><a class="btn ghost wmapgo" href="/?form=earth">Each discovery in place, on the map →</a></p></div>'
                + f'<div class="wtools">{seg}{chips}</div>'
                '<a class="sr" href="#standout">Skip the map</a>'
                f'<div class="world" data-layer="{layer}"><figure class="wfig"><div class="wscroll">{self.svg()}</div><div class="wtip" hidden></div>{legend}{empty}</figure>'
                '<aside class="wpanel panel pad" aria-live="polite"><p class="muted small">Select a country, institution or place to see what was done there and what is about it.</p></aside></div>'
                + (f'<h2 id="standout">What stands out</h2>{ins}' if ins else '<span id="standout"></span>')
                + '<h2>By region</h2><p class="small muted">A discovery counts once in each region its authors were based in, and once in each region it studied. '
                '“With a local author”: of the discoveries about a region\'s places, those with an author based in the same country as a place studied.</p>'
                + self.regions() + self.tables()
                + '<h2>How this map is made</h2><ul class="small">'
                '<li><b>Where it was done</b> is each paper\'s author affiliations as OpenAlex records them at publication, located by OpenAlex. '
                'It is where the authors worked, not necessarily where the work happened.</li>'
                f'<li><b>Where it was about</b> is named by the reading model from the paper\'s text, then looked up on Wikipedia. A found point must fall in the country the '
                'name gives (or just over its border), otherwise it is a different place of the same name and is not used. Places Wikipedia has no article for '
                'use the model\'s own estimate if it falls in the named country, or else only the country, drawn as a ring. The model can miss a place or name one too '
                'broadly; each discovery lists its places, so check against the paper.</li>'
                '<li>Shapes are Natural Earth\'s 1:110m countries (public domain) in the Equal Earth projection, which keeps areas true so no region looks bigger than it is. '
                'Borders are drawn as Natural Earth draws them and imply no view on disputed territory.</li>'
                '<li>The sources read are mostly English-language and arXiv-heavy, so some regions are under-represented here compared with the research done there.</li>'
                f'</ul><p class="small"><a href="/methods/#world">More in Methods</a>{f" · places last updated {E(self.updated)}" if self.updated else ""}</p>')
        S.page("world/index.html", "World", f'<div class="wrap wide-map">{body}</div>',
               desc="Where the research was done and the places on Earth it is about, on one map.", active="/world/",
               scripts=f'<script type="application/json" id="wdata">{jdump(self.data())}</script><script src="/assets/world.js" defer></script>')
