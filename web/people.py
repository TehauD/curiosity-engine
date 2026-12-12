"""The people behind the discoveries: who wrote the work the engine read, where they work, who they work with.

Built only from public scholarly metadata: each paper's authorships (via OpenAlex: names, ORCID, affiliations as
printed on the paper) and OpenAlex's public author profiles. People are told apart by OpenAlex id, never by name;
authors of sources OpenAlex does not index keep the name the source gives. No contact details, photos or anything
else are collected, and each page says where its facts come from and where to correct them."""
import json
import os
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from html import escape as E


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-") or "x"


def cc(code):
    """A country code, shown as a name in the browser (people.js) and as the code without it."""
    return f' <span class="cc" data-cc="{E(code)}">{E(code)}</span>' if code else ""


def org(a):
    """An institution's name, linked to its ROR record when it has one."""
    return f'<a href="{E(a["ror"])}" rel="external noopener">{E(a["name"])}</a>' if a.get("ror") else E(a["name"])


def nkey(name):
    return re.sub(r"[^a-z]", "", (name or "").lower())


class People:
    def __init__(self, site):
        self.S = site
        path = os.path.join(site.data, "people.json")
        try:
            self.prof = json.load(open(path, encoding="utf-8"))
        except (OSError, ValueError):
            self.prof = {}
        self.build_model()

    # ── model ──
    def build_model(self):
        S = self.S
        P, inst = {}, {}
        self.by_item = {}
        named = defaultdict(set)   # normalised name -> OpenAlex keys, to fold name-only authors into a known person

        def person(key, name):
            return P.setdefault(key, {"key": key, "name": name, "items": [], "topics": Counter(), "aff": {}, "co": Counter(),
                                      "orcid": None, "openalex": key if key[:1] == "A" else None, "corr": 0})
        rows = []
        for it in S.by_date:   # newest first, so the first name and affiliation seen are the latest
            auth = (it.get("authority") or {}).get("authors") or []
            if auth:
                ppl = [(a.get("openalex") or f"n-{slug(a['name'])}", a) for a in auth]
                for k, a in ppl:
                    if k[:1] == "A":
                        named[nkey(a["name"])].add(k)
            else:
                ppl = [(f"n-{slug(n)}", {"name": n}) for n in (it.get("biblio") or {}).get("authors") or [] if n]
            rows.append((it, ppl))
        for it, ppl in rows:
            keys = []
            for k, a in ppl:
                if k.startswith("n-"):
                    hit = named.get(nkey(a["name"]))
                    if hit and len(hit) == 1:
                        k = next(iter(hit))
                p = person(k, a["name"])
                if it["id"] not in p["items"]:
                    p["items"].append(it["id"])
                    p["topics"][it["topic"]] += 1
                p["orcid"] = p["orcid"] or a.get("orcid")
                p["corr"] += 1 if a.get("corresponding") else 0
                for i in a.get("institutions") or []:
                    ik = i.get("openalex") or "n-" + slug(i["name"])
                    p["aff"].setdefault(ik, {**i, "date": it["date"]})
                    I = inst.setdefault(ik, {"key": ik, "name": i["name"], "ror": i.get("ror"), "country": i.get("country"), "people": set(), "items": set()})
                    I["people"].add(k)
                    I["items"].add(it["id"])
                keys.append(k)
            for k in keys:
                for o in keys:
                    if o != k:
                        P[k]["co"][o] += 1
            self.by_item[it["id"]] = keys
        for k, p in P.items():
            pr = self.prof.get(k) or {}
            if pr.get("missing"):
                pr = {}
            p["profile"] = pr
            p["orcid"] = p["orcid"] or pr.get("orcid")
            p["first"] = min(S.items[i]["date"] for i in p["items"])
            p["last"] = max(S.items[i]["date"] for i in p["items"])
        # Readable, stable-enough URLs: the name, with the OpenAlex id added only when two people share a name.
        base = Counter(slug(p["name"]) for p in P.values())
        for p in P.values():
            b = slug(p["name"])
            p["slug"] = b if base[b] == 1 else f"{b}-{p['key'].lower()}"
            p["url"] = f"/people/{p['slug']}/"
        self.P, self.inst = P, inst
        self.countries = Counter()
        for p in P.values():
            cs = {a.get("country") for a in p["aff"].values() if a.get("country")}
            for c in cs:
                self.countries[c] += 1

    # ── small pieces used elsewhere ──
    def byline(self, it, limit=8):
        keys = self.by_item.get(it["id"]) or []
        if not keys:
            return ""
        link = lambda k: f'<a class="who" href="{self.P[k]["url"]}">{E(self.P[k]["name"])}</a>'
        if len(keys) <= limit:
            return '<p class="byline">' + ", ".join(link(k) for k in keys) + "</p>"
        return ('<div class="byline"><span>' + ", ".join(link(k) for k in keys[:limit]) + f'</span> <details class="moreppl"><summary>and {len(keys) - limit} more</summary>'
                + ", ".join(link(k) for k in keys[limit:]) + "</details></div>")

    def short(self, it, n=3):
        keys = self.by_item.get(it["id"]) or []
        s = ", ".join(f'<a href="{self.P[k]["url"]}">{E(self.P[k]["name"])}</a>' for k in keys[:n])
        return s + (" et al." if len(keys) > n else "")

    def affiliation(self, p):
        a = next(iter(p["aff"].values()), None) or next(iter((p["profile"].get("institutions") or [])), None)
        if not a:
            return ""
        return E(a["name"]) + cc(a.get("country"))

    def card(self, p, why=""):
        S = self.S
        n, t = len(p["items"]), len(p["topics"])
        chips = " ".join(S.chip(x) for x, _ in p["topics"].most_common(4))
        return (f'<article class="pcard"><h3><a href="{p["url"]}">{E(p["name"])}</a>{self.orcid_badge(p)}</h3>'
                f'<p class="small muted">{self.affiliation(p) or "&nbsp;"}</p>'
                f'<p class="small">{n} discover{"ies" if n != 1 else "y"} here · {t} territor{"ies" if t != 1 else "y"}{(" · " + E(why)) if why else ""}</p><p class="chips">{chips}</p></article>')

    @staticmethod
    def orcid_badge(p):
        return (f' <a class="orcid" href="{E(p["orcid"])}" rel="external noopener" title="ORCID iD: {E(p["orcid"].rsplit("/", 1)[-1])}">iD</a>' if p.get("orcid") else "")

    def topic_people(self, tid, n=14):
        ps = sorted((p for p in self.P.values() if p["topics"].get(tid)), key=lambda p: (-p["topics"][tid], -len(p["topics"]), p["name"]))[:n]
        return " ".join(f'<a class="tag" href="{p["url"]}">{E(p["name"])}<b>{p["topics"][tid]}</b></a>' for p in ps)

    # ── pages ──
    def pages(self):
        S = self.S
        for p in self.P.values():
            self.person_page(p)
        self.index_page()

    def person_page(self, p):
        S = self.S
        its = [S.items[i] for i in p["items"]]
        pr = p["profile"]
        co = [(self.P[k], c) for k, c in p["co"].most_common(24) if k in self.P]
        concepts = Counter(c for it in its for c in it.get("concepts") or [])
        affs = list(p["aff"].values())
        facts = []
        if affs:
            facts.append(("On their papers here", "<br>".join(org(a) + cc(a.get("country")) for a in affs[:5])))
        if pr.get("institutions"):
            facts.append(("Latest affiliation (OpenAlex)", "; ".join(E(i["name"]) for i in pr["institutions"][:3])))
        if pr.get("works") is not None:
            facts.append(("In the wider record", f'{pr["works"]:,} works, cited {pr.get("cited_by") or 0:,} times (OpenAlex counts)'))
        if pr.get("topics"):
            facts.append(("Works mostly on", ", ".join(E(t) for t, _ in pr["topics"][:4])))
        if p["corr"]:
            facts.append(("Corresponding author", f'on {p["corr"]} of these'))
        facts.append(("First seen here", S_tm(p["first"])))
        links = []
        if p.get("openalex"):
            links.append(f'<a class="btn ghost sm" href="https://openalex.org/{p["openalex"]}" rel="external noopener">All their work (OpenAlex) ↗</a>')
        if p.get("orcid"):
            links.append(f'<a class="btn ghost sm" href="{E(p["orcid"])}" rel="external noopener">ORCID profile ↗</a>')
        links.append(f'<a class="btn ghost sm" href="https://arxiv.org/search/?searchtype=author&amp;query={E(p["name"].replace(" ", "+"))}" rel="external noopener">Search arXiv ↗</a>')
        n = len(its)
        body = (f'<div class="pagehead"><div class="crumbs"><a href="/people/">People</a></div><div class="kicker">Researcher</div>'
                f'<h1>{E(p["name"])}{self.orcid_badge(p)}</h1>'
                f'<p class="lede">{"Wrote" if n == 1 else "Wrote or co-wrote"} {n} discover{"ies" if n != 1 else "y"} the engine has read, in {" ".join(S.chip(t) for t, _ in p["topics"].most_common())}.</p>'
                f'<p class="actions">{"".join(links)}</p></div>'
                f'<div class="split"><article>'
                f'<section class="block"><h2>Their work here</h2><div class="cards grid">{"".join(S.card(it) for it in its)}</div></section>'
                + (f'<section class="block"><h2>Who they work with</h2><p class="note">Co-authors on the discoveries here. The number is how many they share.</p><p class="tags">'
                   + " ".join(f'<a class="tag" href="{o["url"]}">{E(o["name"])}<b>{c}</b></a>' for o, c in co) + "</p></section>" if co else "")
                + (f'<section class="block"><h2>Ideas across their work here</h2><p class="tags">'
                   + " ".join(f'<a class="tag" href="/concepts/{slug(c)}/">{E(c)}{f"<b>{k}</b>" if k > 1 else ""}</a>' for c, k in concepts.most_common(20)) + "</p></section>" if concepts else "")
                + f'</article><aside><div class="panel pad"><dl class="facts stack">{"".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in facts)}</dl></div>'
                f'<p class="small muted pnote">This page exists because {E(p["name"])} is an author of work the engine read. It shows only public scholarly metadata, from the papers '
                f'and <a href="https://openalex.org" rel="external">OpenAlex</a>; nothing else is collected. Something wrong, or two people merged into one? Author records are corrected at '
                f'<a href="https://help.openalex.org/hc/en-us/articles/24397762024087" rel="external">OpenAlex</a>, and changes appear here within a few weeks.</p></aside></div>')
        S.page(f"people/{p['slug']}/index.html", p["name"], body, active="/people/", desc=f"{p['name']}: research read by the Discover engine.",
               scripts='<script src="/assets/pages.js" defer></script>')

    def index_page(self):
        S = self.S
        P = list(self.P.values())
        if not P:
            S.page("people/index.html", "People", '<div class="pagehead"><h1>People</h1><p class="lede">No authors yet.</p></div>', active="/people/")
            return
        week = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d")
        across = sorted((p for p in P if len(p["topics"]) >= 2), key=lambda p: (-len(p["topics"]), -len(p["items"]), p["name"]))[:12]
        shown = {p["key"] for p in across}
        returning = sorted((p for p in P if len(p["items"]) >= 2 and p["key"] not in shown), key=lambda p: (-len(p["items"]), p["name"]))[:12]
        new = sorted((p for p in P if p["first"] >= week), key=lambda p: (p["first"], p["name"]), reverse=True)
        newest_items = []
        for p in new:
            it = S.items[p["items"][-1]]
            if it["id"] not in [x[0]["id"] for x in newest_items]:
                newest_items.append((it, [q for q in new if it["id"] in q["items"]]))
        new_html = "".join(f'<li><a class="t" href="{S.url(it)}">{E(it["title"])}</a> {S.chip(it["topic"])}<div class="small">'
                           + ", ".join(f'<a href="{q["url"]}">{E(q["name"])}</a>' for q in qs[:10]) + (f" and {len(qs) - 10} more" if len(qs) > 10 else "")
                           + "</div></li>" for it, qs in newest_items[:12])
        inst = sorted(self.inst.values(), key=lambda i: (-len(i["people"]), -len(i["items"]), i["name"]))
        irows = "".join(f'<tr><td>{org(i)}</td><td>{cc(i.get("country"))}</td><td class="n">{len(i["people"])}</td><td class="n">{len(i["items"])}</td></tr>' for i in inst[:25])
        cmax = max(self.countries.values(), default=1)
        crow = "".join(f'<li>{cc(c)}<span class="cbar"><i style="width:{n / cmax * 100:.0f}%"></i></span><span class="n">{n}</span></li>'
                       for c, n in self.countries.most_common(24))
        rows = "".join(f'<tr{" data-x" if k >= 60 else ""} data-q="{E((p["name"] + " " + " ".join(a["name"] for a in p["aff"].values())).lower())}"><td data-v="{E(p["name"])}"><a class="t" href="{p["url"]}">{E(p["name"])}</a>{self.orcid_badge(p)}</td>'
                       f'<td class="small">{self.affiliation(p)}</td><td class="n">{len(p["items"])}</td><td class="n" data-v="{len(p["topics"])}">{" ".join(S.chip(t) for t, _ in p["topics"].most_common(3))}</td>'
                       f'<td class="nowrap" data-v="{p["first"]}">{S_tm(p["first"])}</td></tr>'
                       for k, p in enumerate(sorted(P, key=lambda p: (-len(p["items"]), -len(p["topics"]), p["name"]))))
        orc = sum(1 for p in P if p.get("orcid"))
        body = f"""<div class="pagehead"><div class="kicker">The people behind the work</div><h1>People</h1>
<p class="lede">Every discovery here began as someone's research. These are the {len(P):,} people who wrote the work the engine has read, from {len(self.inst):,} institutions in {len(self.countries)} countries.</p>
<div class="stats"><span><b>{len(P):,}</b> researchers</span><span><b>{orc:,}</b> with an ORCID iD</span><span><b>{len(self.inst):,}</b> institutions</span><span><b>{len(self.countries)}</b> countries</span></div>
<p class="note">Names and affiliations are as printed on each paper, via <a href="https://openalex.org" rel="external">OpenAlex</a>. People are told apart by their OpenAlex identity, not by name. Nothing beyond public scholarly metadata is collected.</p></div>
{f'<section class="block"><h2>Across territories</h2><p class="note">People whose work here spans more than one territory: the ones already building the bridges the engine looks for.</p><div class="pcards">{"".join(self.card(p) for p in across)}</div></section>' if across else ""}
{f'<section class="block"><h2>Returning voices</h2><p class="note">Authors the engine has read more than once.</p><div class="pcards">{"".join(self.card(p) for p in returning)}</div></section>' if returning else ""}
{f'<section class="block"><h2>New this week</h2><p class="note">People whose work the engine read for the first time in the last seven days.</p><ul class="plain newppl">{new_html}</ul></section>' if new_html else ""}
<section class="block"><h2>Where they work</h2><div class="cols2"><div><div class="tw"><table class="sortable"><thead><tr><th data-sort="text">Institution</th><th>Country</th><th class="n" data-sort="num">People</th><th class="n" data-sort="num">Discoveries</th></tr></thead><tbody>{irows}</tbody></table></div></div>
<div><h3>Countries</h3><p class="note">Researchers per country of their affiliation on the papers here.</p><ul class="plain cbars">{crow}</ul></div></div></section>
<section class="block" id="everyone"><div class="sechead"><h2>Everyone</h2><input type="search" id="pfind" placeholder="Filter by name or institution…" aria-label="Filter people"></div>
<div class="tw"><table class="sortable" id="ptable"><thead><tr><th data-sort="text">Name</th><th>Affiliation</th><th class="n" data-sort="num">Here</th><th data-sort="num">Territories</th><th data-sort="text">First seen</th></tr></thead><tbody>{rows}</tbody></table></div>
{f'<p class="center"><button class="btn ghost sm" id="pall">Show all {len(P):,}</button></p>' if len(P) > 60 else ""}</section>"""
        S.page("people/index.html", "People", body, active="/people/", desc="The researchers behind the work the Discover engine reads: who they are, where they work, who they work with.",
               scripts='<script src="/assets/pages.js" defer></script>')

    # ── for the search index and the open graph ──
    def search_entries(self):
        return [{"k": "person", "t": p["name"], "s": f'{len(p["items"])} discover{"ies" if len(p["items"]) != 1 else "y"} · ' + ", ".join(a["name"] for a in list(p["aff"].values())[:2]),
                 "u": p["url"]} for p in self.P.values()]


def S_tm(d):
    try:
        return datetime.strptime(d[:10], "%Y-%m-%d").strftime("%-d %b %Y")
    except (ValueError, TypeError):
        return d or ""
