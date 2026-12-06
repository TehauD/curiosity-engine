#!/usr/bin/env python3
"""Static site generator for the public corpus. Standard library only, so
Cloudflare Pages can run it with no installs:  python3 web/build.py
"""
import argparse
import glob
import html
import json
import os
import re
import shutil
from collections import Counter, defaultdict
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
E = html.escape
REL = {"extends": "extends", "supports": "supports", "contradicts": "in tension", "applies": "applies",
       "analogy": "analogy", "context": "context"}
PALETTE = ["#2a7f78", "#c0603a", "#6a5acd", "#b08a1e", "#3d7cc9", "#a8456b", "#4f8a3a", "#7a6a58"]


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
        conn = f' · <span class="conn">{n} connection{"s" if n != 1 else ""}</span>' if n else ""
        return (f'<article class="card">{self.chip(it["topic"]) if show_topic else ""}'
                f'<h3><a href="{self.url(it)}">{E(it["title"])}</a></h3>'
                f'<p>{E(it["summary"])}</p>'
                f'<div class="meta">{E(it["source"])} · {nice_date(it["date"])}{conn}</div></article>')

    def page(self, rel, title, body, desc="", active=""):
        nav = [("/", "Today"), ("/days/", "Archive"), ("/topics/", "Topics"), ("/questions/", "Questions"),
               ("/reflections/", "Reflections"), ("/graph/", "Graph"), ("/search/", "Search"), ("/about/", "About")]
        links = "".join(f'<a href="{h}"{" class=on" if h == active else ""}>{n}</a>' for h, n in nav)
        full = E(f"{title} · {self.site['title']}" if title else self.site["title"])
        d = E(desc or self.site.get("tagline", ""))
        self.write(rel, f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{full}</title><meta name="description" content="{d}">
<meta property="og:title" content="{full}"><meta property="og:description" content="{d}">
<link rel="stylesheet" href="/assets/style.css"><link rel="alternate" type="application/atom+xml" href="/feed.xml" title="{E(self.site['title'])}">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><circle cx='50' cy='50' r='40' fill='%232a7f78'/><circle cx='50' cy='50' r='16' fill='%23f7f5ef'/></svg>">
</head><body><header class="top"><a class="brand" href="/"><span class="dot"></span>{E(self.site['title'])}</a><nav>{links}</nav></header>
<main>{body}</main>
<footer><p>{E(self.site.get('tagline', ''))}</p><p>Summaries are machine-written from public sources; follow the source links for the originals. <a href="/feed.xml">Feed</a></p></footer>
</body></html>""")

    # ── pages ──────────────────────────────────────────────────
    def build(self):
        if os.path.exists(self.out):
            shutil.rmtree(self.out)
        os.makedirs(self.out)
        shutil.copytree(os.path.join(ROOT, "web", "assets"), os.path.join(self.out, "assets"))
        self.home()
        self.days()
        for it in self.items.values():
            self.item_page(it)
        self.topic_pages()
        self.concept_pages()
        self.question_page()
        self.reflection_pages()
        self.graph()
        self.search()
        self.about()
        self.feed()
        self.page("404.html", "Not found", "<h1>Lost in the corpus</h1><p>That page doesn't exist. <a href='/'>Back to today</a>.</p>")
        print(f"built {len(self.items)} items, {len(self.digests)} days, {len(self.questions)} questions → {self.out}")

    def stats_line(self):
        n_links = sum(1 for it in self.items.values() for l in it.get("links", []) if not l.get("back"))
        n_open = sum(1 for q in self.questions if q["status"] == "open")
        n_ans = sum(1 for q in self.questions if q["status"] in ("answered", "explored"))
        last = (self.state.get("last_run") or {}).get("at", "")
        return (f'<div class="stats"><span><b>{len(self.items)}</b> discoveries</span><span><b>{n_links}</b> connections</span>'
                f'<span><b>{len(self.concepts)}</b> concepts</span><span><b>{n_open}</b> open questions</span>'
                f'<span><b>{n_ans}</b> explored</span>' + (f'<span class="muted">last run {nice_date(last)} {last[11:16]} UTC</span>' if last else "") + "</div>")

    def digest_block(self, d, h="h1", limit=None):
        items = [self.items[i] for i in d["items"] if i in self.items][::-1]
        more = ""
        if limit and len(items) > limit:
            more = f'<p><a href="/days/{d["date"]}/">See all {len(items)} discoveries from {nice_date(d["date"])} →</a></p>'
            items = items[:limit]
        return (self.digest_head(d, h) + f'<div class="cards">{"".join(self.card(it) for it in items)}</div>' + more)

    def digest_head(self, d, h="h1"):
        return (f'<section class="digest"><div class="kicker">{nice_date(d["date"])}</div>'
                f'<{h}>{E(d.get("headline") or "The day in discovery")}</{h}>'
                f'<div class="lede">{self.paras(d.get("narrative", ""))}</div></section>')

    def home(self):
        body = f'<p class="tagline">{E(self.site.get("tagline", ""))}</p>{self.stats_line()}'
        if self.digests:
            d = self.digests[0]
            body += self.digest_head(d)
            chasing = [q for q in self.questions if q["status"] == "open"][:4]
            side = ""
            if chasing:
                side += '<div><div class="kicker">Currently chasing</div><ul class="qlist">' + "".join(
                    f'<li><a href="/questions/#{q["id"]}">{E(q["text"])}</a> <span class="muted">{len(q["evidence"])} leads</span></li>' for q in chasing) + "</ul></div>"
            if self.reflections:
                r = self.reflections[0]
                side += (f'<div><div class="kicker">Latest reflection</div><p><a href="/reflections/{r["date"]}/">{E(r["title"])}</a> '
                         f'<span class="muted">{nice_date(r["date"])}</span></p></div>')
            if side:
                body += f'<aside class="panel">{side}</aside>'
            items = [self.items[i] for i in d["items"] if i in self.items][::-1]
            body += '<h2 class="section">Today\'s discoveries</h2>' + f'<div class="cards">{"".join(self.card(it) for it in items[:12])}</div>'
            if len(items) > 12:
                body += f'<p><a href="/days/{d["date"]}/">See all {len(items)} discoveries from today →</a></p>'
        else:
            body += '<section class="digest"><h1>Warming up</h1><p>The engine hasn\'t published its first discoveries yet. Check back in a few hours.</p></section>'
        self.page("index.html", "", body, active="/")

    def days(self):
        rows = "".join(f'<li><a href="/days/{d["date"]}/">{nice_date(d["date"])}</a> — {E(d.get("headline", ""))} '
                       f'<span class="muted">{len(d["items"])} finds</span></li>' for d in self.digests)
        self.page("days/index.html", "Archive", f'<h1>Archive</h1><ul class="days">{rows or "<li>Nothing yet.</li>"}</ul>', active="/days/")
        for i, d in enumerate(self.digests):
            nav = '<nav class="pager">'
            if i + 1 < len(self.digests):
                nav += f'<a href="/days/{self.digests[i + 1]["date"]}/">← {nice_date(self.digests[i + 1]["date"])}</a>'
            if i > 0:
                nav += f'<a href="/days/{self.digests[i - 1]["date"]}/">{nice_date(self.digests[i - 1]["date"])} →</a>'
            self.page(f"days/{d['date']}/index.html", d.get("headline") or d["date"], self.digest_block(d) + nav + "</nav>",
                      desc=(d.get("narrative") or "")[:200], active="/days/")

    def item_page(self, it):
        conns = ""
        for l in sorted(it.get("links", []), key=lambda l: -l.get("score", 0)):
            o = self.items.get(l["id"])
            if o:
                rel = REL.get(l["relation"], l["relation"])
                conns += (f'<li><span class="rel rel-{E(l["relation"])}">{E(rel)}</span> <a href="{self.url(o)}">{E(o["title"])}</a>'
                          f'<div class="note">{E(l["note"])}</div></li>')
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
        disc = f' · <a href="{E(it["discussion"])}" rel="nofollow noopener">discussion</a>' if it.get("discussion") else ""
        body = f"""<article class="item">{self.chip(it['topic'])}
<h1>{E(it['title'])}</h1>
<div class="meta">{E(it['source'])}{' · published ' + E(it['published']) if it.get('published') else ''} · added {nice_date(it['date'])}</div>
<p class="summary">{E(it['summary'])}</p>
{f'<p class="why"><b>Why it matters.</b> {E(it["why_it_matters"])}</p>' if it.get('why_it_matters') else ''}
<p><a class="source" href="{E(it['url'])}" rel="nofollow noopener">Read the source ↗</a>{disc}</p>
{f'<h2>Key claims</h2><ul class="claims">{claims}</ul>' if claims else ''}
{f'<h2>Connections</h2><ul class="conns">{conns}</ul>' if conns else ''}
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
                     f'<p>{E(t["description"])}</p><div class="meta">{len(its)} discoveries</div></article>')
            self.page(f"topics/{t['id']}/index.html", t["name"],
                      f'<div class="kicker">Topic</div><h1>{E(t["name"])}</h1><p class="tagline">{E(t["description"])}</p>'
                      f'<p class="tags">{tags}</p><div class="cards">{"".join(self.card(it, False) for it in its) or "<p>Nothing yet.</p>"}</div>',
                      desc=t["description"], active="/topics/")
        top = sorted(self.concepts.items(), key=lambda kv: -len(kv[1]))
        cloud = " ".join(f'<a class="tag" href="/concepts/{slug(c)}/">{E(c)} <span>{len(v)}</span></a>' for c, v in top if len(v) >= 2)
        self.page("topics/index.html", "Topics", f'<h1>Topics</h1><div class="cards grid">{rows}</div>'
                  f'<h2 class="section">Concepts that bridge discoveries</h2><p class="tags">{cloud or "<span class=muted>Concepts appear here once two discoveries share one.</span>"}</p>',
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
            return (f'<article class="question" id="{q["id"]}"><h3>{E(q["text"])}</h3>{why}{ans}'
                    f'{f"<details><summary>{len(ev)} leads</summary><ul>{evh}</ul></details>" if ev else ""}</article>')
        groups = [("Chasing now", "open"), ("Explored", "answered"), ("Partially explored", "explored"), ("Resting", "dormant")]
        body = ('<h1>Questions</h1><p class="tagline">The engine turns what it reads into questions, then goes looking for answers. '
                'When enough evidence accumulates, it writes up what it found.</p>')
        for title, st in groups:
            qs = [q for q in self.questions if q["status"] == st]
            if qs:
                body += f'<h2 class="section">{title}</h2>' + "".join(block(q) for q in reversed(qs))
        if not self.questions:
            body += "<p>No questions yet: they appear after the first reflection.</p>"
        self.page("questions/index.html", "Questions", body, active="/questions/")

    def reflection_pages(self):
        rows = "".join(f'<li><a href="/reflections/{r["date"]}/">{E(r["title"])}</a> <span class="muted">{nice_date(r["date"])}</span></li>' for r in self.reflections)
        self.page("reflections/index.html", "Reflections",
                  '<h1>Reflections</h1><p class="tagline">Every few days the engine steps back, looks across everything it has read, '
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

    def graph(self):
        items = self.by_date[:800]
        keep = {it["id"] for it in items}
        idx = {it["id"]: k for k, it in enumerate(items)}
        topics = [t["id"] for t in self.topics]
        nodes = [{"t": it["title"], "u": self.url(it), "g": topics.index(it["topic"]) if it["topic"] in topics else 0} for it in items]
        edges = [[idx[it["id"]], idx[l["id"]], l["relation"]] for it in items for l in it.get("links", [])
                 if not l.get("back") and l["id"] in keep]
        self.write("graph.json", json.dumps({"nodes": nodes, "edges": edges,
                                             "topics": [{"name": t["name"], "color": self.tcolor[t["id"]]} for t in self.topics]}))
        self.page("graph/index.html", "Graph",
                  '<h1>The map</h1><p class="tagline">Every dot is a discovery; every line is a connection the engine found. '
                  'Drag to pan, scroll to zoom, hover to see what links where, click to open. Dashed red lines mark tensions.</p>'
                  '<div id="legend" class="legend"></div><div class="graphwrap"><canvas id="graph"></canvas><div id="tip" class="tip"></div></div>'
                  '<script src="/assets/graph.js"></script>', active="/graph/")

    def search(self):
        idx = [{"t": it["title"], "s": it["summary"], "c": it.get("concepts", []), "u": self.url(it),
                "p": self.tmap.get(it["topic"], {}).get("name", "")} for it in self.by_date]
        self.write("search.json", json.dumps(idx, ensure_ascii=False))
        self.page("search/index.html", "Search",
                  '<h1>Search the corpus</h1><input id="q" class="search" type="search" placeholder="Try a concept, e.g. phase transitions" autofocus>'
                  '<div id="results" class="cards"></div><script src="/assets/search.js"></script>', active="/search/")

    def about(self):
        m = self.state.get("models", {})
        models = "".join(f"<li><b>{E(r)}</b>: {E(n)}</li>" for r, n in m.items())
        hist = self.state.get("history", [])[-30:]
        runs = sum(h.get("added", 0) for h in hist)
        self.page("about/index.html", "About", f"""<article class="essay"><h1>How this works</h1>
<p>This site is written by a <b>curiosity engine</b>: a small program that wakes up every few hours, reads widely, and keeps a public notebook of what it finds.</p>
<ol class="steps">
<li><b>Search.</b> It searches open sources (arXiv, Hacker News, Wikipedia and chosen feeds) for its seed topics and for the questions it is currently chasing.</li>
<li><b>Triage.</b> A small, fast model scores each candidate for novelty and substance; most are discarded.</li>
<li><b>Understand.</b> A larger model reads each survivor and writes a plain-language summary, the key claims, the concepts involved and the questions it raises.</li>
<li><b>Connect.</b> Every discovery is embedded as a vector and compared with everything already in the corpus. Close neighbours are examined and the specific connection is written down: does it extend, support, contradict, or rhyme with what came before?</li>
<li><b>Reflect.</b> Every few days a reasoning model looks across the whole corpus, writes about the themes and tensions it sees, and decides which questions to chase next.</li>
<li><b>Answer.</b> When enough evidence piles up around a question, the engine writes up what it now understands, and asks sharper follow-up questions.</li>
</ol>
<p>Then the loop goes round again. The questions steer the next searches, so the corpus slowly grows towards understanding rather than just accumulating links.</p>
<h2>Caveats</h2><p>Everything here is machine-written from public sources and can be wrong. Summaries are paraphrases; always check the linked source before relying on a claim.</p>
<h2>Under the hood</h2><p>Models run on NVIDIA's API; the loop runs on GitHub Actions; the site is static and rebuilt after every run.</p>
{f"<ul>{models}</ul>" if models else ""}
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
