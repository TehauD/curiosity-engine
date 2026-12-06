#!/usr/bin/env python3
"""Static site generator for the public corpus. Standard library only, so
Cloudflare Pages can run it with no installs:  python3 web/build.py
"""
import argparse
import glob
import html
import json
import math
import os
import re
import shutil
from collections import Counter, defaultdict
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
E = html.escape

# Relationship vocabulary: label, colour, one-line meaning (shared with the map).
RELATIONS = {
    "extends":     ("extends",    "#3ee6ff", "builds on an earlier idea"),
    "supports":    ("supports",   "#4ade80", "independent evidence for the same idea"),
    "contradicts": ("in tension", "#ff4d6d", "the two pull against each other"),
    "analogy":     ("analogy",    "#b48cff", "the same pattern in a different field"),
    "applies":     ("applies",    "#ffb347", "puts one idea to work on the other"),
    "context":     ("context",    "#7d8aa3", "background that helps explain it"),
}
# Categorical topic hues, validated for the dark surface (dataviz validator: CVD, contrast, lightness band).
PALETTE = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"]


def rj(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "x"


def nice_date(d):
    try:
        return datetime.strptime(d[:10], "%Y-%m-%d").strftime("%-d %b %Y")
    except ValueError:
        return d


def clip(s, n):
    s = (s or "").strip()
    return s if len(s) <= n else s[: n - 1].rsplit(" ", 1)[0] + "…"


class Site:
    def __init__(self, data, out):
        self.data, self.out = data, out
        meta = rj(os.path.join(data, "meta.json"), {}) or {}
        self.site = meta.get("site", {"title": "Discover", "tagline": "", "url": ""})
        self.topics = meta.get("topics", [])
        self.tmap = {t["id"]: t for t in self.topics}
        self.tcolor = {t["id"]: PALETTE[i % len(PALETTE)] for i, t in enumerate(self.topics)}
        self.items = {}
        for p in glob.glob(os.path.join(data, "items", "*.json")):
            it = rj(p)
            it.pop("vec", None)
            self.items[it["id"]] = it
        self.by_date = sorted(self.items.values(), key=lambda it: it["added"], reverse=True)
        self.questions = rj(os.path.join(data, "questions.json"), []) or []
        self.qmap = {q["id"]: q for q in self.questions}
        self.state = rj(os.path.join(data, "state.json"), {}) or {}
        self.digests = sorted((rj(p) for p in glob.glob(os.path.join(data, "digests", "*.json"))),
                              key=lambda d: d["date"], reverse=True)
        self.reflections = sorted((rj(p) for p in glob.glob(os.path.join(data, "reflections", "*.json"))),
                                  key=lambda r: r["date"], reverse=True)
        self.concepts = defaultdict(list)
        for it in self.by_date:
            for c in it.get("concepts", []):
                self.concepts[c].append(it)

    # ── helpers ────────────────────────────────────────────────
    def write(self, rel, content):
        path = os.path.join(self.out, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)

    def url(self, it):
        return f"/d/{it['slug']}/"

    def chip(self, topic_id):
        t = self.tmap.get(topic_id)
        if not t:
            return ""
        return f'<a class="chip" style="--c:{self.tcolor[topic_id]}" href="/topics/{E(topic_id)}/">{E(t["name"])}</a>'

    def cite(self, text):
        def rep(m):
            out = []
            for iid in re.split(r"\s*,\s*", m.group(1)):
                it = self.items.get(iid)
                out.append(f'<a class="cite" href="{self.url(it)}" title="{E(it["title"])}">↗</a>' if it else "")
            return "".join(out)
        return re.sub(r"\[((?:[0-9a-f]{12})(?:\s*,\s*[0-9a-f]{12})*)\]", rep, text)

    def paras(self, text):
        blocks = [b.strip() for b in re.split(r"\n\s*\n", text or "") if b.strip()]
        return "".join(f"<p>{self.cite(E(b)).replace(chr(10), '<br>')}</p>" for b in blocks)

    def card(self, it, show_topic=True):
        n = len(it.get("links", []))
        conn = f'<span class="conn">◆ {n} link{"s" if n != 1 else ""}</span>' if n else ""
        return (f'<article class="card" style="--c:{self.tcolor.get(it["topic"], "#7d8aa3")}">{self.chip(it["topic"]) if show_topic else ""}'
                f'<h3><a href="{self.url(it)}">{E(it["title"])}</a></h3>'
                f'<p>{E(it["summary"])}</p>'
                f'<div class="meta"><span>{E(it["source"])}</span><span>{nice_date(it["date"])}</span>{conn}</div></article>')

    def page(self, rel, title, body, desc="", active="", body_class="", head=""):
        nav = [("/", "Mind"), ("/today/", "Today"), ("/days/", "Archive"), ("/topics/", "Topics"), ("/questions/", "Questions"),
               ("/reflections/", "Reflections"), ("/observatory/", "Observatory"), ("/search/", "Search"), ("/about/", "About")]
        links = "".join(f'<a href="{h}"{" class=on" if h == active else ""}>{n}</a>' for h, n in nav)
        full = E(f"{title} · {self.site['title']}" if title else f"{self.site['title']} · a living map of discovery")
        d = E(desc or self.site.get("tagline", ""))
        footer = "" if body_class == "mind" else (
            f'<footer><p>{E(self.site.get("tagline", ""))}</p><p>Summaries are machine-written from public sources; '
            f'follow the source links for the originals. <a href="/feed.xml">Feed</a></p></footer>')
        self.write(rel, f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#05070f">
<title>{full}</title><meta name="description" content="{d}">
<meta property="og:title" content="{full}"><meta property="og:description" content="{d}">
<link rel="stylesheet" href="/assets/style.css"><link rel="alternate" type="application/atom+xml" href="/feed.xml" title="{E(self.site['title'])}">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><circle cx='50' cy='50' r='44' fill='%2305070f'/><circle cx='50' cy='50' r='22' fill='%233ee6ff'/></svg>">
{head}</head><body class="{body_class}"><header class="top"><a class="brand" href="/"><span class="dot"></span>{E(self.site['title'])}</a><nav>{links}</nav></header>
<main>{body}</main>{footer}
</body></html>""")

    # ── build ──────────────────────────────────────────────────
    def build(self):
        if os.path.exists(self.out):
            shutil.rmtree(self.out)
        os.makedirs(self.out)
        shutil.copytree(os.path.join(ROOT, "web", "assets"), os.path.join(self.out, "assets"))
        self.mind()
        self.today()
        self.days()
        for it in self.items.values():
            self.item_page(it)
        self.topic_pages()
        self.concept_pages()
        self.question_page()
        self.reflection_pages()
        self.observatory()
        self.search()
        self.about()
        self.feed()
        self.write("graph/index.html", '<!doctype html><meta http-equiv="refresh" content="0;url=/"><link rel="canonical" href="/">')
        self.page("404.html", "Not found", "<h1>Lost in the corpus</h1><p>That page doesn't exist. <a href='/'>Back to the mind</a>.</p>")
        print(f"built {len(self.items)} items, {len(self.digests)} days, {len(self.questions)} questions → {self.out}")

    def counts(self):
        return {
            "nodes": len(self.items),
            "links": sum(1 for it in self.items.values() for l in it.get("links", []) if not l.get("back")),
            "concepts": sum(1 for v in self.concepts.values() if len(v) >= 2),
            "open": sum(1 for q in self.questions if q["status"] == "open"),
            "explored": sum(1 for q in self.questions if q["status"] in ("answered", "explored")),
            "last": (self.state.get("last_run") or {}).get("at", ""),
        }

    # ── the mind: home page ────────────────────────────────────
    def mind_data(self):
        items = self.by_date[:900]
        keep = {it["id"] for it in items}
        topics = [t["id"] for t in self.topics]
        nodes, links = [], []
        for it in items:
            deg = sum(1 for l in it.get("links", []) if l["id"] in keep)
            nodes.append({"id": it["id"], "k": "i", "t": it["title"], "g": topics.index(it["topic"]) if it["topic"] in topics else 0,
                          "d": it["date"], "deg": deg, "s": clip(it["summary"], 320), "w": clip(it.get("why_it_matters", ""), 220),
                          "src": it["source"], "u": self.url(it)})
            for l in it.get("links", []):
                if not l.get("back") and l["id"] in keep:
                    # older → newer, so signals flow forward in time
                    links.append({"source": l["id"], "target": it["id"], "r": l["relation"], "w": l.get("score", 0.5), "n": l.get("note", "")})
        # Concepts shared by 2+ discoveries become bridge nodes.
        for c, its in self.concepts.items():
            its = [it for it in its if it["id"] in keep]
            if len(its) < 2:
                continue
            cid = "c:" + slug(c)
            span = len({it["topic"] for it in its})
            nodes.append({"id": cid, "k": "c", "t": c, "n": len(its), "span": span,
                          "d": sorted(it["date"] for it in its)[1], "u": f"/concepts/{slug(c)}/"})
            links += [{"source": it["id"], "target": cid, "r": "concept"} for it in its]
        # Questions the engine is chasing, fed by their evidence.
        for q in self.questions:
            if q["status"] not in ("open", "answered", "explored"):
                continue
            nodes.append({"id": q["id"], "k": "q", "t": q["text"], "st": q["status"], "d": q["created"][:10],
                          "ev": len(q["evidence"]), "u": f"/questions/#{q['id']}",
                          "s": clip((q.get("answer") or {}).get("text", "") or q.get("why", ""), 320)})
            links += [{"source": i, "target": q["id"], "r": "evidence"} for i in q["evidence"] if i in keep]
        today = self.digests[0] if self.digests else None
        return {
            "topics": [{"name": t["name"], "color": self.tcolor[t["id"]], "u": f"/topics/{t['id']}/"} for t in self.topics],
            "relations": {k: {"label": v[0], "color": v[1], "meaning": v[2]} for k, v in RELATIONS.items()},
            "nodes": nodes, "links": links, "stats": self.counts(),
            "today": {"date": today["date"], "headline": today.get("headline", ""), "narrative": today.get("narrative", ""),
                      "items": [i for i in today["items"] if i in keep][::-1]} if today else None,
            "chasing": [q["id"] for q in self.questions if q["status"] == "open"][:6],
            "reflection": {"title": self.reflections[0]["title"], "u": f"/reflections/{self.reflections[0]['date']}/"} if self.reflections else None,
        }

    def mind(self):
        self.write("mind.json", json.dumps(self.mind_data(), ensure_ascii=False, separators=(",", ":")))
        s = self.counts()
        body = f"""
<div id="mind" aria-label="Interactive 3D map of every discovery and how they connect"></div>
<div class="hud" id="hud">
  <div class="ticker mono" id="ticker">
    <span><b>{s['nodes']}</b> discoveries</span><span><b>{s['links']}</b> synapses</span>
    <span><b>{s['concepts']}</b> bridges</span><span><b>{s['open']}</b> open questions</span>
    {f'<span class="live"><i></i>last cycle {nice_date(s["last"])} · {s["last"][11:16]} UTC</span>' if s['last'] else ''}
  </div>
  <section class="panel left glass" id="today"><button class="collapse mono" id="todayToggle" aria-expanded="true">TODAY ▾</button><div class="inner" id="todayInner"></div></section>
  <section class="panel right glass" id="inspector" hidden></section>
  <div class="dock glass">
    <div class="search-wrap"><input id="find" class="mono" type="search" placeholder="Find in the mind…  ( / )" autocomplete="off"><div id="findResults" class="find-results"></div></div>
    <div class="filters" id="filters"></div>
    <div class="timeline"><button id="play" class="mono" title="Replay how the mind grew">▶ replay</button><input id="time" type="range" min="0" max="0" value="0" aria-label="Timeline"><span id="timeLabel" class="mono"></span></div>
  </div>
  <div class="legend glass mono" id="legend"></div>
</div>
<noscript><p class="nojs">The map needs JavaScript. <a href="/today/">Read today's discoveries</a>.</p></noscript>
<script src="/assets/vendor/mind-vendor.js" defer></script><script src="/assets/mind.js" defer></script>"""
        self.page("index.html", "", body, active="/", body_class="mind")

    # ── reading pages ──────────────────────────────────────────
    def stats_line(self):
        s = self.counts()
        return (f'<div class="stats mono"><span><b>{s["nodes"]}</b> discoveries</span><span><b>{s["links"]}</b> synapses</span>'
                f'<span><b>{s["concepts"]}</b> bridges</span><span><b>{s["open"]}</b> open questions</span><span><b>{s["explored"]}</b> explored</span></div>')

    def digest_head(self, d, h="h1"):
        return (f'<section class="digest"><div class="kicker">{nice_date(d["date"])}</div>'
                f'<{h}>{E(d.get("headline") or "The day in discovery")}</{h}>'
                f'<div class="lede">{self.paras(d.get("narrative", ""))}</div></section>')

    def digest_block(self, d):
        items = [self.items[i] for i in d["items"] if i in self.items][::-1]
        return self.digest_head(d) + f'<div class="cards">{"".join(self.card(it) for it in items)}</div>'

    def today(self):
        if self.digests:
            body = self.stats_line() + self.digest_block(self.digests[0]) + '<p class="center"><a class="btn" href="/">Explore the mind →</a></p>'
        else:
            body = '<section class="digest"><h1>Warming up</h1><p>The engine hasn\'t published its first discoveries yet. Check back in a few hours.</p></section>'
        self.page("today/index.html", "Today", body, active="/today/")

    def days(self):
        rows = "".join(f'<li><a href="/days/{d["date"]}/"><span class="mono">{nice_date(d["date"])}</span> {E(d.get("headline", ""))}</a> '
                       f'<span class="muted">{len(d["items"])} finds</span></li>' for d in self.digests)
        self.page("days/index.html", "Archive", f'<div class="kicker">Archive</div><h1>Every day so far</h1><ul class="days">{rows or "<li>Nothing yet.</li>"}</ul>', active="/days/")
        for i, d in enumerate(self.digests):
            nav = '<nav class="pager">'
            if i + 1 < len(self.digests):
                nav += f'<a href="/days/{self.digests[i + 1]["date"]}/">← {nice_date(self.digests[i + 1]["date"])}</a>'
            if i > 0:
                nav += f'<a href="/days/{self.digests[i - 1]["date"]}/">{nice_date(self.digests[i - 1]["date"])} →</a>'
            self.page(f"days/{d['date']}/index.html", d.get("headline") or d["date"], self.digest_block(d) + nav + "</nav>",
                      desc=(d.get("narrative") or "")[:200], active="/days/")

    def constellation(self, it):
        """A static SVG of one discovery's neighbourhood: relations, questions and concepts."""
        W, H, cx, cy = 720, 340, 360, 170
        sat = []
        for l in sorted(it.get("links", []), key=lambda l: -l.get("score", 0))[:8]:
            o = self.items.get(l["id"])
            if o:
                sat.append(("i", o, l["relation"]))
        for qid in it.get("answers", [])[:2]:
            if qid in self.qmap:
                sat.append(("q", self.qmap[qid], "evidence"))
        if len(sat) < 3:
            for c in it.get("concepts", [])[: 6 - len(sat)]:
                sat.append(("c", c, "concept"))
        if not sat:
            return ""
        col = self.tcolor.get(it["topic"], "#3ee6ff")
        parts = [f'<svg class="constellation" viewBox="0 0 {W} {H}" role="img" aria-label="Connections of this discovery">',
                 '<defs><radialGradient id="glow"><stop offset="0" stop-color="#fff" stop-opacity=".9"/>'
                 '<stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient></defs>']
        n = len(sat)
        nodes_svg = []
        for k, (kind, obj, rel) in enumerate(sat):
            a = -math.pi / 2 + 2 * math.pi * k / n + (0.3 if n % 2 == 0 else 0)
            x, y = cx + math.cos(a) * 270, cy + math.sin(a) * 125
            if kind == "i":
                c = RELATIONS.get(rel, RELATIONS["context"])[1]
                label, href, tc = clip(obj["title"], 34), self.url(obj), self.tcolor.get(obj["topic"], "#fff")
                dash = ' stroke-dasharray="5 4"' if rel == "contradicts" else ""
                mx, my = (cx + x) / 2, (cy + y) / 2
                if rel == "analogy":  # analogies arc - a leap between fields
                    qx, qy = mx + (y - cy) * 0.35, my - (x - cx) * 0.35
                    parts.append(f'<path d="M{cx},{cy} Q{qx:.0f},{qy:.0f} {x:.0f},{y:.0f}" stroke="{c}" fill="none" stroke-width="1.6" opacity=".85"/>')
                    mx, my = (cx + 2 * qx + x) / 4, (cy + 2 * qy + y) / 4
                else:
                    parts.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.0f}" y2="{y:.0f}" stroke="{c}" stroke-width="1.6" opacity=".85"{dash}/>')
                parts.append(f'<text x="{mx:.0f}" y="{my - 5:.0f}" class="rl" fill="{c}" text-anchor="middle">{E(RELATIONS.get(rel, ("", ""))[0])}</text>')
                nodes_svg.append(f'<a href="{href}"><circle cx="{x:.0f}" cy="{y:.0f}" r="14" fill="url(#glow)" opacity=".25"/>'
                                 f'<circle cx="{x:.0f}" cy="{y:.0f}" r="6" fill="{tc}"/>'
                                 f'<text x="{x:.0f}" y="{y + (22 if y >= cy else -14):.0f}" text-anchor="middle" class="nl">{E(label)}</text></a>')
            elif kind == "q":
                parts.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.0f}" y2="{y:.0f}" stroke="#ffd166" stroke-width="1.2" stroke-dasharray="2 5" opacity=".9"/>')
                nodes_svg.append(f'<a href="/questions/#{obj["id"]}"><path d="M{x:.0f},{y - 9:.0f} L{x + 9:.0f},{y:.0f} L{x:.0f},{y + 9:.0f} L{x - 9:.0f},{y:.0f}Z" fill="none" stroke="#ffd166" stroke-width="1.5"/>'
                                 f'<text x="{x:.0f}" y="{y + (24 if y >= cy else -16):.0f}" text-anchor="middle" class="nl q">{E(clip(obj["text"], 38))}</text></a>')
            else:
                parts.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.0f}" y2="{y:.0f}" stroke="#8aa0c0" stroke-width="1" opacity=".35"/>')
                nodes_svg.append(f'<a href="/concepts/{slug(obj)}/"><path d="M{x:.0f},{y - 7:.0f} L{x + 6:.0f},{y:.0f} L{x:.0f},{y + 7:.0f} L{x - 6:.0f},{y:.0f}Z" fill="none" stroke="#cfe3ff" stroke-width="1.2"/>'
                                 f'<text x="{x:.0f}" y="{y + (22 if y >= cy else -14):.0f}" text-anchor="middle" class="nl c">{E(obj)}</text></a>')
        parts += nodes_svg
        parts.append(f'<circle cx="{cx}" cy="{cy}" r="34" fill="{col}" opacity=".12"/><circle cx="{cx}" cy="{cy}" r="20" fill="url(#glow)" opacity=".5"/>'
                     f'<circle cx="{cx}" cy="{cy}" r="11" fill="{col}"/></svg>')
        return "".join(parts)

    def item_page(self, it):
        col = self.tcolor.get(it["topic"], "#3ee6ff")
        conns = ""
        for l in sorted(it.get("links", []), key=lambda l: -l.get("score", 0)):
            o = self.items.get(l["id"])
            if o:
                label, c, meaning = RELATIONS.get(l["relation"], RELATIONS["context"])
                conns += (f'<li style="--r:{c}"><span class="rel mono" title="{E(meaning)}">{E(label)}</span><div><a href="{self.url(o)}">{E(o["title"])}</a>'
                          f'<div class="note">{E(l["note"])}</div></div></li>')
        claims = "".join(f"<li>{E(c)}</li>" for c in it.get("key_claims", []))
        concepts = " ".join(f'<a class="tag" href="/concepts/{slug(c)}/">{E(c)}</a>' for c in it.get("concepts", []))
        qs = "".join(f"<li>{E(q)}</li>" for q in it.get("questions", []))
        chasing = "".join(f'<li><a href="/questions/#{qid}">{E(self.qmap[qid]["text"])}</a></li>' for qid in it.get("answers", []) if qid in self.qmap)
        via = it.get("found_via") or {}
        via_txt = ""
        if via.get("question") in self.qmap:
            via_txt = f'Found while chasing: <a href="/questions/#{via["question"]}">{E(self.qmap[via["question"]]["text"])}</a>'
        elif via.get("query"):
            via_txt = f'Found by searching “{E(via["query"])}”'
        disc = f' <a class="btn ghost" href="{E(it["discussion"])}" rel="nofollow noopener">Discussion</a>' if it.get("discussion") else ""
        body = f"""<article class="item" style="--c:{col}">{self.chip(it['topic'])}
<h1>{E(it['title'])}</h1>
<div class="meta mono"><span>{E(it['source'])}</span>{'<span>published ' + E(it['published']) + '</span>' if it.get('published') else ''}<span>added {nice_date(it['date'])}</span></div>
<p class="summary">{E(it['summary'])}</p>
{f'<p class="why"><b>Why it matters</b> {E(it["why_it_matters"])}</p>' if it.get('why_it_matters') else ''}
<p class="actions"><a class="btn" href="{E(it['url'])}" rel="nofollow noopener">Read the source ↗</a>{disc} <a class="btn ghost" href="/?focus={it['id']}">View in the mind ◎</a></p>
{f'<h2>Constellation</h2><div class="figure glass">{self.constellation(it)}</div>' if self.constellation(it) else ''}
{f'<h2>Connections</h2><ul class="conns">{conns}</ul>' if conns else ''}
{f'<h2>Key claims</h2><ul class="claims">{claims}</ul>' if claims else ''}
{f'<h2>Open questions it raises</h2><ul>{qs}</ul>' if qs else ''}
{f'<h2>Evidence for</h2><ul>{chasing}</ul>' if chasing else ''}
{f'<h2>Concepts</h2><p class="tags">{concepts}</p>' if concepts else ''}
<p class="muted small">{via_txt}</p></article>"""
        self.page(f"d/{it['slug']}/index.html", it["title"], body, desc=it["summary"][:200])

    def topic_pages(self):
        rows = ""
        for t in self.topics:
            its = [it for it in self.by_date if it["topic"] == t["id"]]
            cc = Counter(c for it in its for c in it.get("concepts", [])).most_common(14)
            tags = " ".join(f'<a class="tag" href="/concepts/{slug(c)}/">{E(c)}</a>' for c, _ in cc)
            rows += (f'<article class="card topic" style="--c:{self.tcolor[t["id"]]}"><h3><a href="/topics/{t["id"]}/">{E(t["name"])}</a></h3>'
                     f'<p>{E(t["description"])}</p><div class="meta mono"><span>{len(its)} discoveries</span></div></article>')
            self.page(f"topics/{t['id']}/index.html", t["name"],
                      f'<div class="kicker" style="color:{self.tcolor[t["id"]]}">Topic</div><h1>{E(t["name"])}</h1><p class="tagline">{E(t["description"])}</p>'
                      f'<p class="tags">{tags}</p><div class="cards">{"".join(self.card(it, False) for it in its) or "<p>Nothing yet.</p>"}</div>',
                      desc=t["description"], active="/topics/")
        top = sorted(self.concepts.items(), key=lambda kv: -len(kv[1]))
        cloud = " ".join(f'<a class="tag" href="/concepts/{slug(c)}/">{E(c)} <span>{len(v)}</span></a>' for c, v in top if len(v) >= 2)
        self.page("topics/index.html", "Topics", f'<div class="kicker">Territories</div><h1>Topics</h1><div class="cards grid">{rows}</div>'
                  f'<h2 class="section">Bridges: concepts shared across discoveries</h2><p class="tags">{cloud or "<span class=muted>Bridges appear once two discoveries share a concept.</span>"}</p>',
                  active="/topics/")

    def concept_pages(self):
        for c, its in self.concepts.items():
            spans = sorted({it["topic"] for it in its})
            bridge = f'<p class="muted">Bridges {len(spans)} topics: {" ".join(self.chip(t) for t in spans)}</p>' if len(spans) > 1 else ""
            self.page(f"concepts/{slug(c)}/index.html", c, f'<div class="kicker">Concept</div><h1>{E(c)}</h1>{bridge}'
                      f'<div class="cards">{"".join(self.card(it) for it in its)}</div>', active="/topics/")

    def question_page(self):
        def block(q):
            ev = [self.items[i] for i in q.get("evidence", []) if i in self.items]
            evh = "".join(f'<li><a href="{self.url(it)}">{E(it["title"])}</a></li>' for it in ev[-8:])
            ans = ""
            if q.get("answer"):
                a = q["answer"]
                ans = (f'<div class="answer"><div class="kicker">{"Answer" if q["status"] == "answered" else "What we know so far"} · '
                       f'confidence {E(a.get("confidence", "?"))} · {nice_date(a.get("date", ""))}</div>{self.paras(a.get("text", ""))}</div>')
            why = f'<p class="muted">{E(q.get("why") or "")}</p>' if q.get("why") else ""
            meter = "".join('<i class="on"></i>' if k < len(ev) else "<i></i>" for k in range(max(3, min(len(ev), 10))))
            return (f'<article class="question glass" id="{q["id"]}"><div class="evm mono" title="{len(ev)} pieces of evidence">{meter}</div>'
                    f'<h3>{E(q["text"])}</h3>{why}{ans}'
                    f'{f"<details><summary>{len(ev)} leads</summary><ul>{evh}</ul></details>" if ev else ""}'
                    f'<a class="small" href="/?focus={q["id"]}">View in the mind ◎</a></article>')
        groups = [("Chasing now", "open"), ("Explored", "answered"), ("Partially explored", "explored"), ("Resting", "dormant")]
        body = ('<div class="kicker">Inquiry</div><h1>Questions</h1><p class="tagline">The engine turns what it reads into questions, then goes looking for answers. '
                'When enough evidence accumulates, it writes up what it found.</p>')
        for title, st in groups:
            qs = [q for q in self.questions if q["status"] == st]
            if qs:
                body += f'<h2 class="section">{title}</h2>' + "".join(block(q) for q in reversed(qs))
        if not self.questions:
            body += "<p>No questions yet: they appear after the first reflection.</p>"
        self.page("questions/index.html", "Questions", body, active="/questions/")

    def reflection_pages(self):
        rows = "".join(f'<li><a href="/reflections/{r["date"]}/"><span class="mono">{nice_date(r["date"])}</span> {E(r["title"])}</a></li>' for r in self.reflections)
        self.page("reflections/index.html", "Reflections",
                  '<div class="kicker">Synthesis</div><h1>Reflections</h1><p class="tagline">Every few days the engine steps back, looks across everything it has read, '
                  'and writes about the patterns, tensions and gaps it sees.</p>' + f'<ul class="days">{rows or "<li>None yet.</li>"}</ul>',
                  active="/reflections/")
        for r in self.reflections:
            themes = ""
            for t in r.get("themes", []):
                its = "".join(f'<li><a href="{self.url(self.items[i])}">{E(self.items[i]["title"])}</a></li>' for i in t["item_ids"] if i in self.items)
                themes += f'<h3>{E(t["name"])}</h3><ul>{its}</ul>'
            qs = "".join(f'<li><a href="/questions/#{q}">{E(self.qmap[q]["text"])}</a></li>' for q in r.get("questions", []) if q in self.qmap)
            self.page(f"reflections/{r['date']}/index.html", r["title"],
                      f'<article class="essay"><div class="kicker">Reflection · {nice_date(r["date"])}</div><h1>{E(r["title"])}</h1>'
                      f'{self.paras(r.get("essay", ""))}{f"<h2>Themes</h2>{themes}" if themes else ""}'
                      f'{f"<h2>New questions</h2><ul>{qs}</ul>" if qs else ""}'
                      f'<p class="muted small">Written by {E(r.get("model", ""))} over {r.get("items_considered", "?")} recent discoveries.</p></article>',
                      active="/reflections/")

    # ── observatory: is it learning? ───────────────────────────
    def observatory_data(self):
        L = os.path.join(self.data, "learn")
        hist = rj(os.path.join(L, "history.json"), []) or []
        bandit = rj(os.path.join(L, "bandit.json"), {}) or {}
        preds = rj(os.path.join(L, "predictions.json"), []) or []
        atlas = (rj(os.path.join(L, "atlas.json"), {}) or {}).get("pos", {})
        topics = [t["id"] for t in self.topics]
        tidx = {t: i for i, t in enumerate(topics)}

        # One point per day: the day's last snapshot, plus that day's search slots per topic.
        daily, slots = {}, defaultdict(lambda: [0] * len(topics))
        for h in hist:
            d = h["at"][:10]
            daily[d] = h
            for t, n in (h.get("slots") or {}).items():
                if t in tidx:
                    slots[d][tidx[t]] += n
        days = sorted(daily)
        series = {k: [daily[d].get(k) for d in days] for k in
                  ("items", "links", "answered", "open", "cross_share", "giant_share", "taste_auc", "triage_auc", "mean_value", "brier")}

        # Novelty per topic per week = saturation.
        weeks = defaultdict(lambda: defaultdict(list))
        for it in self.items.values():
            if it.get("novelty") is not None and it["topic"] in tidx:
                wk = datetime.strptime(it["date"], "%Y-%m-%d").strftime("%G-W%V")
                weeks[it["topic"]][wk].append(it["novelty"])
        allw = sorted({w for t in weeks.values() for w in t})
        saturation = [{"topic": t["name"], "color": self.tcolor[t["id"]],
                       "values": [round(sum(weeks[t["id"]][w]) / len(weeks[t["id"]][w]), 3) if weeks[t["id"]].get(w) else None for w in allw]}
                      for t in self.topics]

        # Calibration buckets.
        graded = [p for p in preds if p["status"] in ("hit", "miss")]
        buckets = []
        for lo in (0, 0.2, 0.4, 0.6, 0.8):
            b = [p for p in graded if lo <= p["confidence"] < lo + 0.2 or (lo == 0.8 and p["confidence"] == 1)]
            if b:
                buckets.append({"conf": round(sum(p["confidence"] for p in b) / len(b), 3),
                                "hit": round(sum(p["status"] == "hit" for p in b) / len(b), 3), "n": len(b), "lo": lo})
        brier = round(sum((p["confidence"] - (p["status"] == "hit")) ** 2 for p in graded) / len(graded), 3) if graded else None

        arms = [{"topic": self.tmap[a["topic"]]["name"], "g": tidx[a["topic"]], "q": a["query"], "origin": a["origin"],
                 "pulls": a["pulls"], "value": a.get("value"), "status": a["status"], "earned": a.get("earned", 0)}
                for a in (bandit.get("arms") or {}).values() if a["topic"] in tidx and a["status"] != "orphaned"]
        arms.sort(key=lambda a: (-(a["value"] or 0), -a["pulls"]))

        # Time-lapse frames come from the atlas (position = meaning) and each item's day.
        dayidx = {d: i for i, d in enumerate(sorted({it["date"] for it in self.items.values()}))}
        tl_days = sorted(dayidx)
        tl_nodes, keep = [], {}
        for it in sorted(self.items.values(), key=lambda it: it["added"]):
            if it["id"] in atlas:
                keep[it["id"]] = len(tl_nodes)
                tl_nodes.append([atlas[it["id"]][0], atlas[it["id"]][1], tidx.get(it["topic"], 0), dayidx[it["date"]], it["title"], self.url(it)])
        rels = list(RELATIONS)
        tl_links = [[keep[l["id"]], keep[it["id"]], rels.index(l["relation"]) if l["relation"] in rels else len(rels) - 1]
                    for it in self.items.values() for l in it.get("links", [])
                    if not l.get("back") and it["id"] in keep and l["id"] in keep]
        return {
            "topics": [{"name": t["name"], "color": self.tcolor[t["id"]]} for t in self.topics],
            "relations": [{"label": RELATIONS[r][0], "color": RELATIONS[r][1]} for r in rels],
            "days": days, "series": series,
            "slots": [slots[d] for d in days],
            "weeks": allw, "saturation": saturation,
            "calibration": buckets, "brier": brier,
            "predictions": sorted(preds, key=lambda p: p["made"], reverse=True)[:40],
            "arms": arms,
            "timelapse": {"days": tl_days, "nodes": tl_nodes, "links": tl_links},
        }

    def observatory(self):
        d = self.observatory_data()
        self.write("observatory.json", json.dumps(d, ensure_ascii=False, separators=(",", ":")))
        s = d["series"]
        last = lambda k: next((v for v in reversed(s.get(k) or []) if v is not None), None)
        learned = sum(1 for a in d["arms"] if a["origin"] == "learned")
        graded = [p for p in d["predictions"] if p["status"] in ("hit", "miss")]
        hits = sum(p["status"] == "hit" for p in graded)
        tauc, triauc = last("taste_auc"), last("triage_auc")
        fmt = lambda v: f"{v:.2f}" if isinstance(v, (int, float)) else "—"
        tiles = (f'<div class="tile"><div class="kicker">Discoveries</div><b>{len(self.items)}</b><span>in {len(d["timelapse"]["days"])} days</span></div>'
                 f'<div class="tile"><div class="kicker">Learned taste</div><b>{fmt(tauc)}</b><span>AUC · LLM triage {fmt(triauc)}</span></div>'
                 f'<div class="tile"><div class="kicker">Queries invented</div><b>{learned}</b><span>of {len(d["arms"])} it searches with</span></div>'
                 f'<div class="tile"><div class="kicker">Predictions</div><b>{hits}/{len(graded)}</b><span>came true · Brier {fmt(d["brier"])}</span></div>')
        body = f"""<div class="kicker">Observatory</div><h1>Watching the engine learn</h1>
<p class="tagline">The language models are frozen; what learns is the engine's judgment: where it looks, what it keeps, and what it expects. These charts show whether that judgment is improving.</p>
<div class="tiles">{tiles}</div>

<section class="obs" id="timelapse-sec"><h2>Time-lapse</h2>
<p class="muted">Every discovery placed by meaning: similar ideas sit close together. Press play to watch the map fill in, day by day, as the engine explores. Lines are the connections it found.</p>
<div class="tl glass"><canvas id="tl"></canvas><div id="tltip" class="tip-sm"></div>
<div class="tl-hud mono"><span id="tlDate"></span><span id="tlCount"></span></div></div>
<div class="tl-controls"><button id="tlPlay" class="mono">▶ play</button><input id="tlTime" type="range" min="0" max="0" value="0" aria-label="Day"><span class="legend-inline" id="tlLegend"></span></div></section>

<section class="obs"><h2>Is its taste improving?</h2>
<p class="muted">A small model learns, from the engine's own history, which candidates turn out to matter (gain links, bridge topics, feed questions, add something new). Scored on discoveries it hasn't seen (AUC: 0.5 is a coin flip, 1.0 is perfect), against the LLM's triage scores on the same items. Once it beats chance, it is blended into what the engine keeps.</p>
<div class="chart" id="c-taste"></div></section>

<section class="obs"><h2>Where it chooses to look</h2>
<p class="muted">Each search query is an arm of a bandit. Queries whose discoveries prove valuable get searched more; weak ones rest; reflections invent new ones. Bars show the share of each day's searches per topic.</p>
<div class="chart" id="c-attention"></div><div id="arms"></div></section>

<section class="obs"><h2>Does it know what it knows?</h2>
<p class="muted">Reflections make dated predictions with a stated confidence; later runs grade them. A calibrated engine's 70% predictions come true about 70% of the time, so dots sit near the diagonal. Lower Brier score is better (0.25 = always saying 50%).</p>
<div class="chart" id="c-calib"></div><div id="preds"></div></section>

<section class="obs"><h2>Saturation</h2>
<p class="muted">Average novelty of each week's discoveries per topic (how far each sits from everything already known). A falling line means the territory is getting mapped; a jump means something genuinely new arrived.</p>
<div class="chart smalls" id="c-sat"></div></section>

<section class="obs"><h2>Integration</h2>
<p class="muted">Is the knowledge joining up? Share of connections that cross topics, and share of discoveries in the largest connected web.</p>
<div class="chart" id="c-integ"></div></section>

<section class="obs"><h2>Growth</h2><div class="chart smalls" id="c-growth"></div></section>
<script src="/assets/observatory.js" defer></script>"""
        self.page("observatory/index.html", "Observatory", body, active="/observatory/")

    def search(self):
        idx = [{"t": it["title"], "s": it["summary"], "c": it.get("concepts", []), "u": self.url(it),
                "p": self.tmap.get(it["topic"], {}).get("name", "")} for it in self.by_date]
        self.write("search.json", json.dumps(idx, ensure_ascii=False))
        self.page("search/index.html", "Search",
                  '<div class="kicker">Query</div><h1>Search the corpus</h1><input id="q" class="search mono" type="search" placeholder="Try a concept, e.g. phase transitions" autofocus>'
                  '<div id="results" class="cards"></div><script src="/assets/search.js"></script>', active="/search/")

    def about(self):
        m = self.state.get("models", {})
        models = "".join(f'<li><span class="mono">{E(r)}</span> {E(n)}</li>' for r, n in m.items())
        hist = self.state.get("history", [])[-30:]
        runs = sum(h.get("added", 0) for h in hist)
        legend = "".join(f'<li style="--r:{c}"><span class="rel mono">{E(lab)}</span> {E(mean)}</li>' for lab, c, mean in RELATIONS.values())
        self.page("about/index.html", "About", f"""<article class="essay"><div class="kicker">System</div><h1>How this works</h1>
<p>This site is written by a <b>curiosity engine</b>: a small program that wakes up every few hours, reads widely, and keeps a public notebook of what it finds.</p>
<ol class="steps">
<li><b>Search.</b> It searches open sources (arXiv, Hacker News, Wikipedia and chosen feeds) for its seed topics and for the questions it is currently chasing.</li>
<li><b>Triage.</b> A small, fast model scores each candidate for novelty and substance; most are discarded.</li>
<li><b>Understand.</b> A larger model reads each survivor and writes a plain-language summary, the key claims, the concepts involved and the questions it raises.</li>
<li><b>Connect.</b> Every discovery is embedded as a vector and compared with everything already in the corpus. Close neighbours are examined and the specific connection is written down.</li>
<li><b>Reflect.</b> Every few days a reasoning model looks across the whole corpus, writes about the themes and tensions it sees, and decides which questions to chase next.</li>
<li><b>Answer.</b> When enough evidence piles up around a question, the engine writes up what it now understands, and asks sharper follow-up questions.</li>
</ol>
<h2>How it learns</h2>
<p>The language models never change, but the engine's judgment does. Every discovery earns a score from what happens <em>after</em> it arrives: does it gain connections, bridge topics, become evidence, help answer a question, add something new? Those scores teach it three things: which searches are worth running (a bandit that shifts attention toward productive queries and invents new ones), which candidates are worth keeping (a small learned filter, tested against the AI's own judgment), and how far to trust its own expectations (predictions it makes and later grades). The <a href="/observatory/">Observatory</a> shows all of it.</p>
<h2>Reading the mind</h2>
<ul class="conns">
<li style="--r:#e9eef8"><span class="rel mono">● spheres</span> discoveries, coloured by topic; bigger means more connected; new ones pulse</li>
<li style="--r:#cfe3ff"><span class="rel mono">◇ crystals</span> concepts shared by several discoveries: bridges between ideas and fields</li>
<li style="--r:#ffd166"><span class="rel mono">⬡ gold</span> questions the engine is chasing; evidence flows into them</li>
{legend}</ul>
<h2>Caveats</h2><p>Everything here is machine-written from public sources and can be wrong. Summaries are paraphrases; always check the linked source before relying on a claim.</p>
<h2>Under the hood</h2><p>Models run on NVIDIA's API; the loop runs on GitHub Actions; the site is static and rebuilt after every run.</p>
{f'<ul class="models">{models}</ul>' if models else ""}
<p class="muted">{len(hist)} recent runs added {runs} discoveries.</p></article>""", active="/about/")

    def feed(self):
        base = self.site.get("url", "").rstrip("/")
        upd = self.by_date[0]["added"] if self.by_date else datetime.now(timezone.utc).isoformat()
        entries = "".join(
            f"<entry><title>{E(it['title'])}</title><link href=\"{E(base + self.url(it))}\"/><id>{E(base + self.url(it))}</id>"
            f"<updated>{E(it['added'])}</updated><summary>{E(it['summary'])}</summary></entry>" for it in self.by_date[:50])
        self.write("feed.xml", f'<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom">'
                               f"<title>{E(self.site['title'])}</title><link href=\"{E(base)}/\"/><id>{E(base)}/</id>"
                               f"<updated>{E(upd)}</updated>{entries}</feed>")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join(ROOT, "data"))
    ap.add_argument("--out", default=os.path.join(ROOT, "public"))
    a = ap.parse_args()
    Site(a.data, a.out).build()


if __name__ == "__main__":
    main()
