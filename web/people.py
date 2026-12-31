"""The people behind the discoveries: who wrote the work the engine read, where they work, who they work with.

Makers are people here too: a GitHub project's owner and top contributors (keys g-<login>) and the account or
organisation behind a Hugging Face model or dataset (h-<name>), told apart by login, with only public profile counts. Researchers are built only from public
scholarly metadata: each paper's authorships (via OpenAlex: names, ORCID, affiliations as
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


HOSTS = {"github": ("GitHub", "https://github.com/"), "huggingface": ("Hugging Face", "https://huggingface.co/")}


def project_id(it):
    """'gh:owner/name' or 'hf:owner/name' for a GitHub project or Hugging Face model or dataset, else None."""
    b = it.get("biblio") or {}
    return f'gh:{b["github"]}' if b.get("github") else f'hf:{b["hf"]}' if b.get("hf") else None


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
        self.corr = {}
        named = defaultdict(set)   # normalised name -> OpenAlex keys, to fold name-only authors into a known person

        def person(key, name, a=None):
            return P.setdefault(key, {"key": key, "name": name, "items": [], "topics": Counter(), "aff": {}, "co": Counter(),
                                      "orcid": None, "openalex": key if key[:1] == "A" else None, "corr": 0,
                                      "handle": (a or {}).get("login") if key[:2] in ("g-", "h-") else None,
                                      "host": {"g-": "github", "h-": "huggingface"}.get(key[:2]),
                                      "gtype": (a or {}).get("type"), "projects": []})
        rows = []
        for it in S.by_date:   # newest first, so the first name and affiliation seen are the latest
            auth = (it.get("authority") or {}).get("authors") or []
            makers = (it.get("biblio") or {}).get("makers") or []
            if makers:
                ppl = []
                for m in makers:
                    k = ("h-" if m.get("host") == "huggingface" else "g-") + m["login"].lower()
                    pr = self.prof.get(k) or {}
                    ppl.append((k, {"name": pr.get("name") or m["login"], "login": pr.get("login") or m["login"],
                                    "type": pr.get("type") or m.get("type"), "owner": m.get("role") == "owner"}))
            elif auth:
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
                p = person(k, a["name"], a)
                proj = project_id(it)
                if proj and proj not in p["projects"]:
                    p["projects"].append(proj)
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
            self.corr[it["id"]] = {k for k, (_, a) in zip(keys, ppl) if a.get("corresponding")}
        for k, p in P.items():
            pr = self.prof.get(k) or {}
            if pr.get("missing"):
                pr = {}
            p["profile"] = pr
            p["orcid"] = p["orcid"] or pr.get("orcid")
            if p["handle"] and pr.get("type"):
                p["gtype"] = pr["type"]
            p["first"] = min(S.items[i]["date"] for i in p["items"])
            p["last"] = max(S.items[i]["date"] for i in p["items"])
        # Readable, stable-enough URLs: the name, with the OpenAlex id added only when two people share a name.
        base = Counter(slug(p["name"]) for p in P.values())
        base.update({"network": 2, "following": 2, "index-json": 2})   # never collide with the pages beside them
        for p in P.values():
            b = slug(p["name"])
            p["slug"] = b if base[b] == 1 else f"{b}-{p['key'].lower()}"
            p["url"] = f"/people/{p['slug']}/"
        self.P, self.inst = P, inst
        self.network()
        self.countries = Counter()
        for p in P.values():
            cs = {a.get("country") for a in p["aff"].values() if a.get("country")}
            for c in cs:
                self.countries[c] += 1


    # ── the network: how the people connect through their work ──
    KINDS = {"coauthor": 1, "linked": 2, "near": 4, "idea": 8, "colleague": 16}
    TEAM = 12          # above this many authors, only the lead, senior and corresponding authors carry ties beyond the paper
    NEAR = 0.45        # embedding cosine at which two papers count as near in meaning
    KEEP = 8           # ties beyond co-authorship kept per person (strongest first)

    def anchors(self, iid):
        keys = self.by_item.get(iid) or []
        if len(keys) <= self.TEAM:
            return keys
        return list(dict.fromkeys([keys[0], keys[-1], *sorted(self.corr.get(iid) or ())]))

    def network(self):
        """Ties between people, each with its reasons: co-authors (the same paper), linked work (the engine wrote a
        relation between their papers), near in meaning (their papers are embedding neighbours), shared ideas (a
        specific concept both papers use) and colleagues (the same institution on papers here). Then circles
        (communities, by weighted label propagation) and brokers (people whose ties reach several circles)."""
        S, P = self.S, self.P
        T = defaultdict(lambda: {"w": 0.0, "k": 0, "why": []})

        def tie(a, b, kind, w, why):
            if a == b or a not in P or b not in P:
                return
            t = T[(a, b) if a < b else (b, a)]
            t["w"] += w
            t["k"] |= self.KINDS[kind]
            if len(t["why"]) < 6:
                t["why"].append((kind, *why))

        for iid, keys in self.by_item.items():
            if len(keys) <= self.TEAM:
                for i, a in enumerate(keys):
                    for b in keys[i + 1:]:
                        tie(a, b, "coauthor", 1.0, (iid,))
            else:
                for b in keys[1:]:
                    tie(keys[0], b, "coauthor", 1.0, (iid,))
        for it in S.items.values():
            for l in it.get("links") or []:
                if not l.get("back") and l["id"] in S.items:
                    for a in self.anchors(it["id"]):
                        for b in self.anchors(l["id"]):
                            tie(a, b, "linked", 0.8, (it["id"], l["id"], l.get("relation")))
            for j, sim in ((S.A.get("neighbours") or {}).get(it["id"]) or [])[:3]:
                if sim >= self.NEAR and j in S.items and it["id"] < j:
                    for a in self.anchors(it["id"]):
                        for b in self.anchors(j):
                            tie(a, b, "near", round(sim - 0.25, 3), (it["id"], j, round(sim, 2)))
        for c, its in S.concepts.items():
            ids = sorted({x["id"] for x in its})
            if 2 <= len(ids) <= 6:
                for i, x in enumerate(ids):
                    for y in ids[i + 1:]:
                        for a in self.anchors(x):
                            for b in self.anchors(y):
                                tie(a, b, "idea", 0.25, (x, y, c))
        for ik, I in self.inst.items():
            ppl = sorted(I["people"])
            if 2 <= len(ppl) <= 20:
                for i, a in enumerate(ppl):
                    for b in ppl[i + 1:]:
                        if not set(P[a]["items"]) & set(P[b]["items"]):
                            tie(a, b, "colleague", 0.3, (ik,))
        # Keep it legible: co-authorship always; other ties only among each person's strongest few.
        best = defaultdict(list)
        for pair, t in T.items():
            if t["k"] != 1:
                for x in pair:
                    best[x].append((t["w"], pair))
        keep = set()
        for x, lst in best.items():
            keep.update(pair for _, pair in sorted(lst, reverse=True)[:self.KEEP])
        self.ties = {pair: t for pair, t in T.items() if t["k"] & 1 or pair in keep}
        self.adj = defaultdict(dict)
        for (a, b), t in self.ties.items():
            self.adj[a][b] = t
            self.adj[b][a] = t
        self.circles()

    def circles(self):
        P, adj = self.P, self.adj
        lab = {k: k for k in P}
        order = sorted(P)
        for _ in range(25):
            moved = 0
            for k in order:
                if not adj[k]:
                    continue
                score = Counter()
                for o, t in adj[k].items():
                    score[lab[o]] += t["w"]
                top = max(score.values())
                choice = min(l for l, v in score.items() if v >= top - 1e-9)
                if choice != lab[k] and score[lab[k]] < top - 1e-9:
                    lab[k] = choice
                    moved += 1
            if not moved:
                break
        groups = defaultdict(list)
        for k, l in lab.items():
            groups[l].append(k)
        S = self.S
        out = []
        for members in groups.values():
            items = sorted({i for k in members for i in P[k]["items"]})
            if len(items) < 2:
                continue
            conc = Counter(c for i in items for c in set(S.items[i].get("concepts") or []))
            shared = [c for c, n in conc.most_common() if n >= 2][:4] or [c for c, _ in conc.most_common(3)]
            topics = Counter(S.items[i]["topic"] for i in items)
            insts = Counter(a["name"] for k in members for a in P[k]["aff"].values())
            lead = sorted(members, key=lambda k: (-sum(t["w"] for t in adj[k].values()), P[k]["name"]))
            out.append({"members": members, "items": items, "concepts": shared, "topics": topics, "insts": insts, "lead": lead})
        out.sort(key=lambda c: (-len(c["items"]), -len(c["members"]), c["lead"][0]))
        self.circ = out
        self.circle_of = {}
        for n, c in enumerate(out):
            c["n"] = n
            for k in c["members"]:
                self.circle_of[k] = n
        # Brokers: people whose ties reach more than one circle, or more than one territory, through work beyond their own papers.
        for k, p in P.items():
            reach, tops = set(), set()
            for o, t in adj[k].items():
                if t["k"] == 1:
                    continue
                if o in self.circle_of:
                    reach.add(self.circle_of[o])
                tops.update(P[o]["topics"])
            reach.discard(self.circle_of.get(k))
            p["reach"], p["reach_topics"] = len(reach), len(tops | set(p["topics"]))
        self.brokers = sorted((p for p in P.values() if p["reach"] >= 2 or p["reach_topics"] >= 3),
                              key=lambda p: (-p["reach"], -p["reach_topics"], -len(p["items"]), p["name"]))

    def circle_name(self, c):
        return " · ".join(c["concepts"][:2]) or self.P[c["lead"][0]]["name"] + "’s circle"

    def why(self, kind, *a):
        S, P = self.S, self.P
        it = lambda i: f'<a href="{S.url(S.items[i])}">{E(S.items[i]["title"])}</a>'
        if kind == "coauthor":
            return f"co-wrote {it(a[0])}"
        if kind == "linked":
            return f"{it(a[0])} {E((a[2] or 'relates').replace('_', ' '))} {it(a[1])}"
        if kind == "near":
            return f"{it(a[0])} and {it(a[1])} are close in meaning ({a[2]:.2f})"
        if kind == "idea":
            return f'both build on <a href="/concepts/{slug(a[2])}/">{E(a[2])}</a>'
        if kind == "colleague":
            I = self.inst.get(a[0])
            return f"both at {org(I) if I else 'the same institution'}"
        return ""

    def network_data(self):
        S, P = self.S, self.P
        topics = [t["id"] for t in S.topics]
        keys = sorted(P, key=lambda k: (-len(P[k]["items"]), P[k]["name"]))
        idx = {k: i for i, k in enumerate(keys)}
        nodes = [[P[k]["name"], P[k]["url"], topics.index(P[k]["topics"].most_common(1)[0][0]) if P[k]["topics"] and P[k]["topics"].most_common(1)[0][0] in topics else 0,
                  len(P[k]["items"]), self.circle_of.get(k, -1), (next(iter(P[k]["aff"].values()), {}) or {}).get("name", ""), k, P[k]["reach"]] for k in keys]
        edges = [[idx[a], idx[b], round(t["w"], 2), t["k"]] for (a, b), t in self.ties.items()]
        circles = [{"name": self.circle_name(c), "n": len(c["members"]), "items": len(c["items"]),
                    "topics": [topics.index(t) for t, _ in c["topics"].most_common() if t in topics]} for c in self.circ]
        return {"fields": ["name", "url", "topic", "discoveries", "circle", "affiliation", "id", "reach"], "nodes": nodes,
                "edge_fields": ["source", "target", "weight", "kinds"], "kinds": self.KINDS, "edges": edges, "circles": circles,
                "topics": [t["name"] for t in S.topics]}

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

    @staticmethod
    def maker_line(p):
        return f'{"Organisation" if p.get("gtype") == "Organization" else "Maker"} on {HOSTS[p["host"]][0]} · @{p["handle"]}'

    def affiliation(self, p):
        if p.get("handle"):
            return E(self.maker_line(p))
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
        self.network_page()
        self.following_page()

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
        if p.get("handle"):
            facts = self.maker_facts(p, its)
        facts.append(("First seen here", S_tm(p["first"])))
        rising = [r for r in S.rising() if p in r["who"] or any(i in r["ids"] for i in p["items"])]
        if rising:
            facts.append(("On the horizon", ", ".join(f'<a href="/horizon/#rise-{r["key"]}">{E(r["term"])}</a>' for r in rising[:4])))
        links = []
        if self.on_map(p):
            links.append(f'<a class="btn ghost sm" href="/?focus=au:{p["slug"]}">On the map</a>')
        if p.get("openalex"):
            links.append(f'<a class="btn ghost sm" href="https://openalex.org/{p["openalex"]}" rel="external noopener">All their work (OpenAlex) ↗</a>')
        if p.get("orcid"):
            links.append(f'<a class="btn ghost sm" href="{E(p["orcid"])}" rel="external noopener">ORCID profile ↗</a>')
        links.append(f'<a class="btn ghost sm" href="{p["url"]}feed.xml" title="New discoveries of theirs, in any feed reader">Feed</a>')
        if p.get("host") == "github":
            links.append(f'<a class="btn ghost sm" href="https://github.com/{E(p["handle"])}?tab=repositories" rel="external noopener">All their projects (GitHub) ↗</a>')
        elif p.get("host") == "huggingface":
            links.append(f'<a class="btn ghost sm" href="https://huggingface.co/{E(p["handle"])}" rel="external noopener">All their models and datasets (Hugging Face) ↗</a>')
        else:
            links.append(f'<a class="btn ghost sm" href="https://arxiv.org/search/?searchtype=author&amp;query={E(p["name"].replace(" ", "+"))}" rel="external noopener">Search arXiv ↗</a>')
        n = len(its)
        maker = bool(p.get("handle"))
        kicker = (("Organisation" if p.get("gtype") == "Organization" else "Maker") + f' on {HOSTS[p["host"]][0]}') if maker else "Researcher"
        did = (f'Behind {n} project{"s" if n != 1 else ""}' if maker else ("Wrote" if n == 1 else "Wrote or co-wrote") + f' {n} discover{"ies" if n != 1 else "y"}')
        note = (f'This page exists because {E(p["name"])} is behind {"a software project" if p.get("host") == "github" else "a model or dataset"} the engine read. '
                f'It shows only public {HOSTS[p["host"]][0]} metadata (login, display name, public counts) and what the engine wrote about their work; nothing else is collected. '
                f'Names and counts come from <a href="{HOSTS[p["host"]][1]}{E(p["handle"])}" rel="external">their public profile</a> and are refreshed every few weeks.'
                if maker else
                f'This page exists because {E(p["name"])} is an author of work the engine read. It shows only public scholarly metadata, from the papers '
                f'and <a href="https://openalex.org" rel="external">OpenAlex</a>; nothing else is collected. Something wrong, or two people merged into one? Author records are corrected at '
                f'<a href="https://help.openalex.org/hc/en-us/articles/24397762024087" rel="external">OpenAlex</a>, and changes appear here within a few weeks.')
        circle = self.person_circle(p)
        body = (f'<div class="pagehead"><div class="crumbs"><a href="/people/">People</a></div><div class="kicker">{kicker}</div>'
                f'<h1>{E(p["name"])}{self.orcid_badge(p)}</h1>'
                f'<p class="lede">{did} the engine has read, in {" ".join(S.chip(t) for t, _ in p["topics"].most_common())}.</p>'
                f'<p class="actions"><button class="btn sm follow" data-follow="{E(p["key"])}" data-name="{E(p["name"])}" data-url="{p["url"]}" aria-pressed="false">Follow</button>{"".join(links)}</p></div>'
                f'<div class="split"><article>'
                f'<section class="block"><h2>Their work here</h2><div class="cards grid">{"".join(S.card(it) for it in its)}</div></section>'
                + circle
                + (f'<section class="block"><h2>Who they work with</h2><p class="note">{"Others behind the same projects here" if maker else "Co-authors on the discoveries here"}. The number is how many they share.</p><p class="tags">'
                   + " ".join(f'<a class="tag" href="{o["url"]}">{E(o["name"])}<b>{c}</b></a>' for o, c in co) + "</p></section>" if co else "")
                + (f'<section class="block"><h2>Ideas across their work here</h2><p class="tags">'
                   + " ".join(f'<a class="tag" href="/concepts/{slug(c)}/">{E(c)}{f"<b>{k}</b>" if k > 1 else ""}</a>' for c, k in concepts.most_common(20)) + "</p></section>" if concepts else "")
                + f'</article><aside><div class="panel pad"><dl class="facts stack">{"".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in facts)}</dl></div>'
                f'<p class="small muted pnote">{note}</p></aside></div>')
        self.person_feed(p, its)
        S.page(f"people/{p['slug']}/index.html", p["name"], body, active="/people/", pack=True,
               desc=f"{p['name']}: {'projects' if maker else 'research'} read by the Discover engine.",
               head=f'<link rel="alternate" type="application/atom+xml" href="{p["url"]}feed.xml" title="{E(p["name"])} on {E(S.site["title"])}">',
               scripts='<script src="/assets/pages.js" defer></script><script src="/assets/follow.js" defer></script>')


    def maker_facts(self, p, its):
        """Facts for a maker: their identity and public counts on GitHub or Hugging Face, and their part in the work here."""
        pr, S = p["profile"], self.S
        host, url = HOSTS[p["host"]]
        facts = [(f"On {host}", f'<a href="{url}{E(p["handle"])}" rel="external noopener">@{E(p["handle"])}</a>'
                  + (' <span class="muted">(an organisation)</span>' if p.get("gtype") == "Organization" else ""))]
        counts = [f'{pr[k]:,} {label}' for k, label in (("repos", "public projects"), ("models", "models"), ("datasets", "datasets"), ("followers", "followers"))
                  if pr.get(k) is not None and (k != "repos" or p["host"] == "github") and (k not in ("models", "datasets") or p["host"] == "huggingface")]
        if counts:
            facts.append(("In the wider record", " · ".join(counts) + f" ({host} counts)"))
        if pr.get("since"):
            facts.append((f"On {host} since", S_tm(pr["since"])))
        label = lambda it: E((it.get("biblio") or {}).get("github") or (it.get("biblio") or {}).get("hf") or it["title"])
        own = [it for it in its if str((it.get("biblio") or {}).get("owner", "")).lower() == p["handle"].lower()]
        if own:
            facts.append(("Owns", ", ".join(f'<a href="{S.url(it)}">{label(it)}</a>' for it in own[:4])))
        rest = [it for it in its if it not in own]
        if rest:
            facts.append(("Contributes to", ", ".join(f'<a href="{S.url(it)}">{label(it)}</a>' for it in rest[:4])))
        return facts

    def person_circle(self, p):
        """Ties beyond their own papers, each with its reason, and the circle they belong to."""
        k = p["key"]
        ties = sorted(((o, t) for o, t in self.adj[k].items() if t["k"] != 1), key=lambda x: -x[1]["w"])
        c = self.circ[self.circle_of[k]] if k in self.circle_of else None
        if not ties and not c:
            return ""
        # Group people by the reason they connect, so one pair of papers is explained once.
        groups = {}
        for o, t in ties[:16]:
            w = next((w for w in t["why"] if w[0] != "coauthor"), None)
            if w:
                groups.setdefault(self.why(*w), []).append(o)
        rows = "".join(f'<li><div class="small">{why[:1].upper() + why[1:] if why[:1] != "<" else why}</div>'
                       + ", ".join(f'<a class="t" href="{self.P[o]["url"]}">{E(self.P[o]["name"])}</a>' for o in os_) + "</li>"
                       for why, os_ in list(groups.items())[:8])
        circ = ""
        if c:
            others = [x for x in c["lead"] if x != k][:8]
            circ = (f'<p>Part of the circle <a href="/people/network/#circle-{c["n"]}"><b>{E(self.circle_name(c))}</b></a>: {len(c["members"])} people across '
                    f'{len(c["items"])} discoveries in {" ".join(self.S.chip(t) for t, _ in c["topics"].most_common(3))}. With '
                    + ", ".join(f'<a href="{self.P[x]["url"]}">{E(self.P[x]["name"])}</a>' for x in others) + (" and others" if len(c["members"]) > 9 else "") + ".</p>")
        broker = (f'<p class="note">A bridge: their work here reaches {p["reach"]} other circles.</p>' if p["reach"] >= 2 else "")
        return (f'<section class="block"><div class="sechead"><h2>Their circle</h2><a class="small" href="/people/network/#p={E(k)}">See them in the network →</a></div>{circ}{broker}'
                + (f'<p class="note">Connected through the work itself, beyond co-authorship: papers the engine linked, papers close in meaning, specific ideas they share, '
                   f'or the same institution.</p><ul class="plain ties">{rows}</ul>' if rows else "") + "</section>")

    def net_block(self, more=""):
        """The interactive network: find a person, toggle kinds of tie, pan and zoom, click for a person's ties.
        Shown on the People page and the network page (people-net.js, data in people/network.json)."""
        kinds = [("coauthor", "Co-authors", "the same paper"), ("linked", "Linked work", "the engine wrote a relation between their papers"),
                 ("near", "Close in meaning", "their papers are embedding neighbours"), ("idea", "Shared idea", "a specific concept in both papers"),
                 ("colleague", "Same institution", "on papers here")]
        ctl = "".join(f'<label class="kchk"><input type="checkbox" data-kind="{self.KINDS[k]}" checked> <i class="kl k-{k}"></i>{E(l)}</label>' for k, l, _ in kinds)
        return f"""<section class="block netblock"><div class="netbar"><input type="search" id="nfind" placeholder="Find a person…" aria-label="Find a person in the network" list="nnames"><datalist id="nnames"></datalist>
<div class="kchks" role="group" aria-label="Kinds of tie">{ctl}</div></div>
<div class="netwrap"><canvas id="pnet" role="img" aria-label="Network of researchers. The circles and the people list on this site give the same information as text."></canvas><div class="nettip" id="ntip" hidden></div>
<aside class="netside" id="nside" hidden></aside></div>
<p class="note">Colour is each person's main territory; size is how many discoveries here they wrote. Grey lines join co-authors; blue lines are every other kind of tie. Scroll or pinch to zoom, drag to pan, click a person to see their ties. Very large teams are joined to the rest only through their lead, senior and corresponding authors.{more}</p></section>"""

    def network_page(self):
        S = self.S
        S.write("people/network.json", json.dumps(self.network_data(), ensure_ascii=False, separators=(",", ":")))
        circ = "".join(
            f'<article class="pcard circle" id="circle-{c["n"]}"><h3><a href="#circle-{c["n"]}" data-circle="{c["n"]}">{E(self.circle_name(c))}</a></h3>'
            f'<p class="small muted">{len(c["members"])} people · {len(c["items"])} discoveries · {len(c["insts"])} institutions</p>'
            f'<p class="chips">{" ".join(S.chip(t) for t, _ in c["topics"].most_common(3))}</p>'
            f'<p class="small">' + ", ".join(f'<a href="{self.P[x]["url"]}">{E(self.P[x]["name"])}</a>' for x in c["lead"][:6]) + ("…" if len(c["members"]) > 6 else "") + "</p></article>"
            for c in self.circ[:24])
        brokers = "".join(self.card(p, f"reaches {p['reach']} circles" if p["reach"] >= 2 else f"ties into {p['reach_topics']} territories") for p in self.brokers[:12])
        trows = "".join(f'<tr><td><a href="{self.P[a]["url"]}">{E(self.P[a]["name"])}</a></td><td><a href="{self.P[b]["url"]}">{E(self.P[b]["name"])}</a></td>'
                        f'<td class="small">{"; ".join(dict.fromkeys(self.why(*w) for w in t["why"][:2]))}</td><td class="n">{t["w"]:.1f}</td></tr>'
                        for (a, b), t in sorted(((pr, t) for pr, t in self.ties.items() if t["k"] != 1), key=lambda x: -x[1]["w"])[:60])
        n_cross = sum(1 for t in self.ties.values() if t["k"] != 1)
        body = f"""<div class="pagehead"><div class="crumbs"><a href="/people/">People</a></div><div class="kicker">The invisible colleges</div><h1>How the people connect</h1>
<p class="lede">Research is a conversation between people who have often never met. Each dot is a researcher; each line, a reason their work belongs together. Groups that form are circles: people working, knowingly or not, on the same questions.</p>
<div class="stats"><span><b>{len(self.P):,}</b> people</span><span><b>{n_cross:,}</b> ties beyond co-authorship</span><span><b>{len(self.circ)}</b> circles</span><span><b>{sum(1 for p in self.P.values() if p["reach"] >= 2)}</b> bridges between circles</span></div></div>
{self.net_block()}
<section class="block"><h2>Circles</h2><p class="note">Communities found in the ties (weighted label propagation), named by the ideas their discoveries share. Select one to light it up above.</p><div class="pcards">{circ}</div></section>
{f'<section class="block"><h2>Bridges</h2><p class="note">People whose work connects circles or territories that otherwise stay apart: where new combinations are most likely to come from.</p><div class="pcards">{brokers}</div></section>' if brokers else ""}
<section class="block"><details><summary>The strongest ties as a table</summary><div class="tw" tabindex="0"><table class="sortable"><thead><tr><th>Person</th><th>Person</th><th>Why</th><th class="n" data-sort="num">Strength</th></tr></thead><tbody>{trows}</tbody></table></div></details>
<p class="small muted">The same network as data: <a href="/people/network.json">network.json</a>, and every tie with its reasons in the <a href="/api/">open graph</a>.</p></section>"""
        S.page("people/network/index.html", "How the people connect", body, active="/people/", desc="The network of researchers behind the discoveries: circles, bridges and the reasons they connect.",
               scripts='<script src="/assets/pages.js" defer></script><script src="/assets/people-net.js" defer></script><script src="/assets/follow.js" defer></script>')

    def person_feed(self, p, its):
        """An Atom feed per researcher: their discoveries here, newest first, so anyone can follow them in a feed reader."""
        S, base = self.S, self.S.site.get("url", "").rstrip("/")
        its = sorted(its, key=lambda it: it.get("added") or it["date"], reverse=True)
        when = lambda it: it.get("added") or it["date"] + "T00:00:00Z"
        entries = "".join(
            f'<entry><title>{E(it["title"])}</title><link href="{E(base + S.url(it))}"/><id>{E(base + S.url(it))}</id><updated>{E(when(it))}</updated>'
            + "".join(f"<author><name>{E(a)}</name></author>" for a in ((it.get("biblio") or {}).get("authors") or [])[:6])
            + f'<category term="{E(it["topic"])}"/><summary>{E(it.get("summary", ""))}</summary></entry>' for it in its[:50])
        S.write(f"people/{p['slug']}/feed.xml",
                f'<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom"><title>{E(p["name"])} on {E(S.site["title"])}</title>'
                f'<subtitle>New discoveries by {E(p["name"])} read by the Discover engine.</subtitle>'
                f'<link href="{E(base + p["url"])}"/><link rel="self" href="{E(base + p["url"])}feed.xml"/><id>{E(base + p["url"])}</id>'
                f'<updated>{E(when(its[0]) if its else "1970-01-01T00:00:00Z")}</updated>{entries}</feed>', pack=True)

    def following_page(self):
        S = self.S
        idx = {p["key"]: {"n": p["name"], "u": p["url"], "oa": p.get("openalex"), "a": self.affiliation_text(p),
                          **({{"github": "gh", "huggingface": "hu"}[p["host"]]: p["handle"], "r": [x[3:] for x in p["projects"] if x.startswith("gh:")][:12]} if p.get("handle") else {}),
                          "i": [[i, S.items[i]["title"], S.url(S.items[i]), S.items[i].get("added") or S.items[i]["date"], S.items[i]["topic"]] for i in p["items"]]}
               for p in self.P.values()}
        S.write("people/index.json", json.dumps(idx, ensure_ascii=False, separators=(",", ":")))
        body = ('<div class="pagehead"><div class="crumbs"><a href="/people/">People</a></div><div class="kicker">Yours alone</div><h1>Following</h1>'
                '<p class="lede">Researchers and makers you follow: what the engine has read from them, what is new since you last looked, and, when you ask, their latest papers or projects anywhere. '
                'Your list is kept in this browser only.</p></div>'
                '<div id="followApp"><noscript><p class="muted">Following needs JavaScript.</p></noscript><p class="muted">Loading…</p></div>')
        S.page("people/following/index.html", "Following", body, active="/people/", scripts='<script src="/assets/follow.js" defer></script>')

    def affiliation_text(self, p):
        if p.get("handle"):
            return self.maker_line(p)
        a = next(iter(p["aff"].values()), None) or next(iter((p["profile"].get("institutions") or [])), None)
        return a["name"] if a else ""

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
        nmk = sum(1 for p in P if p.get("handle"))
        body = f"""<div class="pagehead"><div class="kicker">The people behind the work</div><h1>People</h1>
<p class="lede">Every discovery here began as someone's research or someone's project. These are the {len(P) - nmk:,} people who wrote the work the engine has read, from {len(self.inst):,} institutions in {len(self.countries)} countries{f", and the {nmk:,} makers behind the software, models and datasets it read" if nmk else ""}.</p>
<div class="stats"><span><b>{len(P) - nmk:,}</b> researchers</span>{f"<span><b>{nmk:,}</b> makers on GitHub and Hugging Face</span>" if nmk else ""}<span><b>{orc:,}</b> with an ORCID iD</span><span><b>{len(self.inst):,}</b> institutions</span><span><b>{len(self.countries)}</b> countries</span></div>
{S.lenses("/people/")}</div>
{self.connected_block()}
<p class="actions"><a class="btn ghost sm" href="/people/following/">Following</a></p>
<p class="note">Names and affiliations are as printed on each paper, via <a href="https://openalex.org" rel="external">OpenAlex</a>. People are told apart by their OpenAlex identity, not by name. Makers are told apart by their GitHub or Hugging Face login, with only their public counts there. Nothing beyond public scholarly, GitHub and Hugging Face metadata is collected.</p>
<div id="followNew"></div>
{self.circle_teaser()}
{self.rising_block()}
{f'<section class="block"><h2>Across territories</h2><p class="note">People whose work here spans more than one territory: the ones already building the bridges the engine looks for.</p><div class="pcards">{"".join(self.card(p) for p in across)}</div></section>' if across else ""}
{f'<section class="block"><h2>Returning voices</h2><p class="note">Authors the engine has read more than once.</p><div class="pcards">{"".join(self.card(p) for p in returning)}</div></section>' if returning else ""}
{f'<section class="block"><h2>New this week</h2><p class="note">People whose work the engine read for the first time in the last seven days.</p><ul class="plain newppl">{new_html}</ul></section>' if new_html else ""}
<section class="block"><h2>Where they work</h2><div class="cols2"><div><div class="tw" tabindex="0"><table class="sortable"><thead><tr><th data-sort="text">Institution</th><th>Country</th><th class="n" data-sort="num">People</th><th class="n" data-sort="num">Discoveries</th></tr></thead><tbody>{irows}</tbody></table></div></div>
<div><h3>Countries</h3><p class="note">Researchers per country of their affiliation on the papers here.</p><ul class="plain cbars">{crow}</ul></div></div></section>
<section class="block" id="everyone"><div class="sechead"><h2>Everyone</h2><input type="search" id="pfind" placeholder="Filter by name or institution…" aria-label="Filter people"></div>
<div class="tw" tabindex="0"><table class="sortable" id="ptable"><thead><tr><th data-sort="text">Name</th><th>Affiliation</th><th class="n" data-sort="num">Here</th><th data-sort="num">Territories</th><th data-sort="text">First seen</th></tr></thead><tbody>{rows}</tbody></table></div>
{f'<p class="center"><button class="btn ghost sm" id="pall">Show all {len(P):,}</button></p>' if len(P) > 60 else ""}</section>"""
        S.page("people/index.html", "People", body, active="/people/", desc="The researchers behind the work the Discover engine reads: who they are, where they work, who they work with.",
               scripts='<script src="/assets/pages.js" defer></script><script src="/assets/follow.js" defer></script>')

    def rising_block(self):
        """The people behind the fields Horizon sees rising: where the people and the horizon meet."""
        R = [r for r in self.S.rising() if r["who"]]
        if not R:
            return ""
        li = "".join(f'<li><a class="t" href="/horizon/#rise-{r["key"]}">{E(r["term"])}</a> <span class="muted small">{r["m"]["g1"] - 1:+.0%} in {r["m"]["year"]}</span>'
                     f'<div class="small">' + ", ".join(f'<a href="{p["url"]}">{E(p["name"])}</a>' for p in r["who"][:6]) + "</div></li>" for r in R[:8])
        return ('<section class="block"><h2>Behind rising fields</h2><p class="note">People whose work here touches a field that <a href="/horizon/">Horizon</a> '
                f'sees growing fastest within their own field.</p><ul class="plain newppl">{li}</ul></section>')

    def on_map(self, p):
        """Whether any of their discoveries is drawn on the map with them named on it (the map names lead, senior and corresponding authors of large teams)."""
        if not hasattr(self, "_drawn"):
            self._drawn = {it["id"] for it in self.S.by_date[:900]}
        drawn = self._drawn
        return any(i in drawn and p["key"] in self.anchors(i) for i in p["items"])

    def connected_block(self):
        """The best-connected people, as a short list. The network itself is drawn once, on its own page."""
        if not (self.circ or self.ties):
            return ""
        # Ties beyond co-authorship: a long author list on one paper makes many co-authors, not a bridge between fields.
        far = lambda k: sum(1 for t in self.adj[k].values() if t["k"] != 1)
        top = sorted((k for k in self.adj if k in self.P and far(k)), key=lambda k: (-far(k), -len(self.P[k]["items"]), self.P[k]["name"]))[:10]
        li = "".join(f'<li><a class="t" href="{self.P[k]["url"]}">{E(self.P[k]["name"])}</a> <span class="small muted">{far(k)} ties · '
                     f'{len(self.P[k]["items"])} discover{"ies" if len(self.P[k]["items"]) != 1 else "y"} · '
                     f'<a href="/people/network/#p={E(k)}">in the network</a></span></li>' for k in top)
        return (f'<section class="block"><div class="sechead"><h2>Best connected</h2><a class="small" href="/people/network/">The whole network: circles, bridges and every tie →</a></div>'
                f'<p class="note">The people whose work links most often to the work of others: through linked papers, shared ideas, close meaning and shared institutions, not co-authorship alone.</p>'
                f'<ol class="plain bestconn">{li}</ol></section>' if li else "")

    def circle_teaser(self):
        if not self.circ:
            return ""
        cs = "".join(f'<li id="circle-{c["n"]}" class="circle"><a href="/people/network/#circle-{c["n"]}" data-circle="{c["n"]}"><b>{E(self.circle_name(c))}</b></a> <span class="small muted">{len(c["members"])} people · {len(c["items"])} discoveries</span> '
                     f'{" ".join(self.S.chip(t) for t, _ in c["topics"].most_common(2))}</li>' for c in self.circ[:8])
        return (f'<section class="block"><div class="sechead"><h2>Circles forming</h2><a class="small" href="/people/network/">The whole network →</a></div>'
                f'<p class="note">Groups of people whose work keeps meeting, through co-authorship, linked papers, shared ideas and close meaning. Select one to see it in the network.</p><ul class="plain circles">{cs}</ul></section>')

    # ── for the search index and the open graph ──
    def search_entries(self):
        return [{"k": "person", "t": p["name"], "s": f'{len(p["items"])} discover{"ies" if len(p["items"]) != 1 else "y"} · '
                 + (self.maker_line(p) if p.get("handle") else ", ".join(a["name"] for a in list(p["aff"].values())[:2])),
                 "u": p["url"]} for p in self.P.values()]


def S_tm(d):
    try:
        return datetime.strptime(d[:10], "%Y-%m-%d").strftime("%-d %b %Y")
    except (ValueError, TypeError):
        return d or ""
