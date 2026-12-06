"""Fetch candidate discoveries from open sources. All free, no keys required."""
import re
import time
import xml.etree.ElementTree as ET

from .util import clip, http_get, norm_url, strip_html

ATOM = "{http://www.w3.org/2005/Atom}"


def _cand(url, title, text, source, published="", **via):
    return {
        "url": norm_url(url),
        "title": strip_html(title)[:300],
        "text": clip(strip_html(text), 2500),
        "source": source,
        "published": published,
        **via,
    }


def arxiv(query, n):
    terms = [t for t in re.split(r"\s+", query.strip()) if t]
    q = " AND ".join(f"all:{t}" for t in terms)
    r = http_get(
        "https://export.arxiv.org/api/query",
        params={"search_query": q, "sortBy": "submittedDate", "sortOrder": "descending", "max_results": n},
        timeout=40,
    )
    time.sleep(3)  # arXiv asks for 3s between requests
    root = ET.fromstring(r.content)
    out = []
    for e in root.findall(f"{ATOM}entry"):
        url = (e.findtext(f"{ATOM}id") or "").strip()
        if not url:
            continue
        out.append(_cand(url, e.findtext(f"{ATOM}title") or "", e.findtext(f"{ATOM}summary") or "",
                         "arXiv", (e.findtext(f"{ATOM}published") or "")[:10]))
    return out


def hackernews(query, n, min_points=30):
    r = http_get(
        "https://hn.algolia.com/api/v1/search",
        params={"query": query, "tags": "story", "hitsPerPage": n * 2,
                "numericFilters": f"points>={min_points},created_at_i>{int(time.time()) - 60 * 86400}"},
    )
    out = []
    for h in r.json().get("hits", []):
        url = h.get("url") or f"https://news.ycombinator.com/item?id={h['objectID']}"
        text = h.get("story_text") or ""
        out.append(_cand(url, h.get("title") or "", text, "Hacker News", (h.get("created_at") or "")[:10],
                         discussion=f"https://news.ycombinator.com/item?id={h['objectID']}"))
    return out[:n]


def wikipedia(query, n):
    r = http_get(
        "https://en.wikipedia.org/w/api.php",
        params={"action": "query", "format": "json", "generator": "search", "gsrsearch": query, "gsrlimit": n,
                "prop": "extracts|info", "exintro": 1, "explaintext": 1, "exlimit": "max", "inprop": "url"},
    )
    pages = (r.json().get("query") or {}).get("pages", {}).values()
    return [_cand(p["fullurl"], p["title"], p.get("extract", ""), "Wikipedia") for p in pages if p.get("extract")]


def feed(url, n):
    r = http_get(url, accept="application/rss+xml, application/atom+xml, application/xml, text/xml")
    root = ET.fromstring(r.content)
    out = []
    for it in root.iter("item"):  # RSS
        out.append(_cand(it.findtext("link") or "", it.findtext("title") or "",
                         it.findtext("description") or "", _host(url), (it.findtext("pubDate") or "")[:16]))
    for e in root.iter(f"{ATOM}entry"):  # Atom
        link = e.find(f"{ATOM}link[@rel='alternate']")
        if link is None:
            link = e.find(f"{ATOM}link")
        href = link.get("href") if link is not None else ""
        out.append(_cand(href, e.findtext(f"{ATOM}title") or "",
                         e.findtext(f"{ATOM}summary") or e.findtext(f"{ATOM}content") or "",
                         _host(url), (e.findtext(f"{ATOM}updated") or "")[:10]))
    return [c for c in out if c["url"]][:n]


def _host(url):
    m = re.match(r"https?://(?:www\.)?([^/]+)", url)
    return m.group(1) if m else "feed"


def fetch_page_text(url, limit=5000):
    """Best-effort readable text for thin candidates (e.g. HN links)."""
    try:
        r = http_get(url, timeout=20, retries=0, accept="text/html")
        if "html" not in r.headers.get("Content-Type", ""):
            return ""
        body = re.search(r"(?is)<(article|main)[^>]*>(.*?)</\1>", r.text)
        text = strip_html(body.group(2) if body else r.text)
        return clip(text, limit)
    except Exception:
        return ""


def gather(cfg, queries, mock=False):
    """queries: list of dicts {q, topic, question?}. Returns candidates with provenance."""
    if mock:
        from .mocksrc import gather_mock

        return gather_mock(cfg, queries)
    src = cfg["sources"]
    out = []
    for qd in queries:
        via = {"topic": qd["topic"], "query": qd["q"], "question": qd.get("question"), "arm": qd.get("arm")}
        jobs = []
        if src["arxiv"].get("enabled"):
            jobs.append(("arxiv", lambda: arxiv(qd["q"], src["arxiv"]["per_query"])))
        if src["hackernews"].get("enabled"):
            jobs.append(("hn", lambda: hackernews(qd["q"], src["hackernews"]["per_query"], src["hackernews"].get("min_points", 30))))
        if src["wikipedia"].get("enabled") and qd.get("question"):
            jobs.append(("wiki", lambda: wikipedia(qd["q"], src["wikipedia"]["per_query"])))
        for name, fn in jobs:
            try:
                got = fn()
                print(f"  {name:5} {len(got):2}  ← {qd['q']!r}")
                out += [{**c, **via} for c in got]
            except Exception as e:
                print(f"  {name:5} failed for {qd['q']!r}: {e}")
    for t in cfg["topics"]:
        for f in t.get("feeds") or []:
            try:
                got = feed(f, src["feeds"]["per_feed"])
                print(f"  feed  {len(got):2}  ← {f}")
                out += [{**c, "topic": t["id"], "query": f, "question": None} for c in got]
            except Exception as e:
                print(f"  feed failed {f}: {e}")
    return out
