"""Fetch candidate discoveries from open sources. All free, no keys required."""
import re
import time
import xml.etree.ElementTree as ET

from .util import clip, http_get, norm_url, strip_html

ATOM = "{http://www.w3.org/2005/Atom}"
AX = "{http://arxiv.org/schemas/atom}"
DC = "{http://purl.org/dc/elements/1.1/}"


def _cand(url, title, text, source, published="", meta=None, **via):
    return {
        "url": norm_url(url),
        "title": strip_html(title)[:300],
        "text": clip(strip_html(text), 2500),
        "source": source,
        "published": published,
        "meta": meta or {},
        **via,
    }


def arxiv_id(url):
    m = re.search(r"arxiv\.org/(?:abs|pdf)/([^?#\s]+?)(?:v\d+)?(?:\.pdf)?$", url or "")
    return m.group(1) if m else None


def _arxiv_entry(e):
    """Bibliographic record from an arXiv API Atom entry."""
    url = (e.findtext(f"{ATOM}id") or "").strip()
    authors = [(a.findtext(f"{ATOM}name") or "").strip() for a in e.findall(f"{ATOM}author")]
    cats = [c.get("term") for c in e.findall(f"{ATOM}category") if c.get("term")]
    prim = e.find(f"{AX}primary_category")
    pdf = next((l.get("href") for l in e.findall(f"{ATOM}link") if l.get("title") == "pdf"), None)
    meta = {
        "authors": [a for a in authors if a][:40],
        "arxiv_id": arxiv_id(url),
        "primary_category": prim.get("term") if prim is not None else (cats[0] if cats else None),
        "categories": cats[:8],
        "doi": (e.findtext(f"{AX}doi") or "").strip() or None,
        "journal_ref": (e.findtext(f"{AX}journal_ref") or "").strip() or None,
        "comment": clip((e.findtext(f"{AX}comment") or "").strip(), 200) or None,
        "pdf": pdf,
        "updated": (e.findtext(f"{ATOM}updated") or "")[:10],
    }
    abstract = e.findtext(f"{ATOM}summary") or ""
    return url, _cand(url, e.findtext(f"{ATOM}title") or "", abstract, "arXiv",
                      (e.findtext(f"{ATOM}published") or "")[:10], meta={k: v for k, v in meta.items() if v})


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
    return [c for url, c in map(_arxiv_entry, root.findall(f"{ATOM}entry")) if url]


def arxiv_lookup(ids):
    """Full records for known arXiv ids (used to deepen older items)."""
    if not ids:
        return {}
    r = http_get("https://export.arxiv.org/api/query", params={"id_list": ",".join(ids), "max_results": len(ids)}, timeout=40)
    time.sleep(3)
    root = ET.fromstring(r.content)
    out = {}
    for e in root.findall(f"{ATOM}entry"):
        url, c = _arxiv_entry(e)
        if c["meta"].get("arxiv_id"):
            out[c["meta"]["arxiv_id"]] = c
    return out


# arXiv category feeds: rss.arxiv.org/rss/cs.SD (or "arxiv:cs.SD", or "cs.SD+eess.AS") are read through the API instead
# of RSS. The RSS feed only holds the latest announcement and is empty on weekends; the API lists recent submissions
# every day, with full metadata (DOI, PDF, journal ref).
_ARXIV_FEED = re.compile(r"^(?:arxiv:|https?://(?:rss|export)\.arxiv\.org/(?:rss|atom)/)([A-Za-z-]+\.[A-Za-z-]+(?:\+[A-Za-z-]+\.[A-Za-z-]+)*)/?$", re.I)


def arxiv_feed_categories(url):
    m = _ARXIV_FEED.match((url or "").strip())
    return m.group(1).split("+") if m else None


def arxiv_category(cats, n, is_seen=None, lookback=50):
    """The n newest submissions in these categories that the corpus hasn't seen yet."""
    r = http_get(
        "https://export.arxiv.org/api/query",
        params={"search_query": " OR ".join(f"cat:{c}" for c in cats), "sortBy": "submittedDate",
                "sortOrder": "descending", "max_results": lookback},
        timeout=40,
    )
    time.sleep(3)  # arXiv asks for 3s between requests
    root = ET.fromstring(r.content)
    out = []
    for url, c in map(_arxiv_entry, root.findall(f"{ATOM}entry")):
        if url and c["url"] and not (is_seen and is_seen(c["url"])):
            out.append(c)
            if len(out) >= n:
                break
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
        meta = {"points": h.get("points"), "comments": h.get("num_comments"), "author": h.get("author")}
        out.append(_cand(url, h.get("title") or "", text, "Hacker News", (h.get("created_at") or "")[:10],
                         meta={k: v for k, v in meta.items() if v is not None},
                         discussion=f"https://news.ycombinator.com/item?id={h['objectID']}"))
    return out[:n]


def wikipedia(query, n):
    r = http_get(
        "https://en.wikipedia.org/w/api.php",
        params={"action": "query", "format": "json", "generator": "search", "gsrsearch": query, "gsrlimit": n,
                "prop": "extracts|info", "exintro": 1, "explaintext": 1, "exlimit": "max", "inprop": "url"},
    )
    pages = (r.json().get("query") or {}).get("pages", {}).values()
    return [_cand(p["fullurl"], p["title"], p.get("extract", ""), "Wikipedia", meta={"pageid": p.get("pageid")})
            for p in pages if p.get("extract")]


def feed(url, n):
    r = http_get(url, accept="application/rss+xml, application/atom+xml, application/xml, text/xml")
    root = ET.fromstring(r.content)
    out = []
    for it in root.iter("item"):  # RSS
        link = it.findtext("link") or ""
        creators = it.findtext(f"{DC}creator") or ""
        meta = {"authors": [a.strip() for a in re.split(r",\s*", strip_html(creators)) if a.strip()][:40]} if creators else {}
        if arxiv_id(link):
            meta["arxiv_id"] = arxiv_id(link)
        desc = it.findtext("description") or ""
        desc = re.sub(r"(?is)^.*?Abstract:\s*", "", desc)  # arXiv RSS prefixes "arXiv:… Announce Type: … Abstract:"
        source = "arXiv" if meta.get("arxiv_id") else _host(url)
        out.append(_cand(link, it.findtext("title") or "", desc, source, (it.findtext("pubDate") or "")[:16], meta=meta))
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
    if not re.match(r"(?i)^https?://", url or ""):
        return ""
    try:
        from .util import _session
        # Stream with a hard cap: a hostile or huge page can't stall the run or exhaust memory.
        with _session.get(url, timeout=20, headers={"Accept": "text/html"}, stream=True) as r:
            if r.status_code != 200 or "html" not in r.headers.get("Content-Type", ""):
                return ""
            raw, cap = b"", 2_000_000
            for chunk in r.iter_content(65536):
                raw += chunk
                if len(raw) >= cap:
                    break
            html_text = raw[:cap].decode(r.encoding or "utf-8", errors="replace")
        body = re.search(r"(?is)<(article|main)[^>]*>(.*?)</\1>", html_text)
        text = strip_html(body.group(2) if body else html_text)
        return clip(text, limit)
    except Exception:
        return ""


def gather(cfg, queries, mock=False, is_seen=None, allow=None, feeds=True):
    """queries: list of dicts {q, topic, question?}. Returns candidates with provenance.
    allow(job, topic) -> bool may switch off the optional sources (hn, wiki) per topic; arXiv always runs.
    feeds=False skips the per-topic feeds (they only change once a day)."""
    allow = allow or (lambda job, topic: True)
    if mock:
        from .mocksrc import gather_mock

        return gather_mock(cfg, queries, allow, feeds)
    src = cfg["sources"]
    out = []
    for qd in queries:
        via = {"topic": qd["topic"], "query": qd["q"], "question": qd.get("question"), "arm": qd.get("arm"), "pull": qd.get("pull")}
        jobs = []
        if src["arxiv"].get("enabled"):
            jobs.append(("arxiv", lambda: arxiv(qd["q"], src["arxiv"]["per_query"])))
        if src["hackernews"].get("enabled") and allow("hn", qd["topic"]):
            jobs.append(("hn", lambda: hackernews(qd["q"], src["hackernews"]["per_query"], src["hackernews"].get("min_points", 30))))
        if src["wikipedia"].get("enabled") and qd.get("question") and allow("wiki", qd["topic"]):
            jobs.append(("wiki", lambda: wikipedia(qd["q"], src["wikipedia"]["per_query"])))
        for name, fn in jobs:
            try:
                got = fn()
                print(f"  {name:5} {len(got):2}  ← {qd['q']!r}")
                out += [{**c, **via, "job": name} for c in got]
            except Exception as e:
                print(f"  {name:5} failed for {qd['q']!r}: {e}")
    for t in (cfg["topics"] if feeds else []):
        for f in t.get("feeds") or []:
            try:
                cats = arxiv_feed_categories(f)
                got = (arxiv_category(cats, src["feeds"]["per_feed"], is_seen) if cats
                       else feed(f, src["feeds"]["per_feed"]))
                print(f"  {'arxiv' if cats else 'feed':5} {len(got):2}  ← {f}{' (newest unseen)' if cats else ''}")
                out += [{**c, "topic": t["id"], "query": f, "question": None, "job": "feed"} for c in got]
            except Exception as e:
                print(f"  feed failed {f}: {e}")
    return out
