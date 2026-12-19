"""Fetch candidate discoveries from open sources. All free, no keys required."""
# OpenAlex search and Semantic Scholar recommendations live in scholarly.py.
import re
import time
import xml.etree.ElementTree as ET

from . import github, hf
from .scholarly import openalex_search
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


def _arxiv_query(q, n, sort):
    r = http_get(
        "https://export.arxiv.org/api/query",
        params={"search_query": q, "sortBy": sort, "sortOrder": "descending", "max_results": n},
        timeout=40,
    )
    time.sleep(3)  # arXiv asks for 3s between requests
    root = ET.fromstring(r.content)
    return [c for url, c in map(_arxiv_entry, root.findall(f"{ATOM}entry")) if url]


def arxiv(query, n):
    """Half the results ranked by relevance (papers actually about the query, any age) and half by date (the newest
    that match), merged without duplicates. Date order alone returns recent papers that merely mention the words."""
    terms = [t for t in re.split(r"\s+", query.strip()) if t]
    q = " AND ".join(f"all:{t}" for t in terms)
    rel = _arxiv_query(q, max(1, (n + 1) // 2) + 2, "relevance")
    new = _arxiv_query(q, max(1, n // 2) + 2, "submittedDate") if rel else []
    got, seen = [], set()
    for c in [x for pair in zip(rel, new) for x in pair] + rel[len(new):] + new[len(rel):]:
        if c["url"] not in seen:
            seen.add(c["url"])
            got.append(c)
    got = got[:n]
    if not got and len(terms) > 3:
        # Long, specific questions often match nothing when every word is required: keep the most distinctive words.
        key = sorted(terms, key=len, reverse=True)[:3]
        return arxiv(" ".join(key), n)
    return got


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
# every day, with full metadata (DOI, PDF, journal ref). Archives without subjects (quant-ph, math-ph, gr-qc) count too.
_ARXIV_CAT = r"[A-Za-z-]+(?:\.[A-Za-z-]+)?"
_ARXIV_FEED = re.compile(rf"^(?:arxiv:|https?://(?:rss|export)\.arxiv\.org/(?:rss|atom)/)({_ARXIV_CAT}(?:\+{_ARXIV_CAT})*)/?$", re.I)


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


def public_url(url):
    """True if `url` is http(s) and its host resolves only to public internet addresses: a link found in a story
    must never make the engine reach the runner's own machine, a private network or a cloud metadata service."""
    import ipaddress, socket
    from urllib.parse import urlsplit
    try:
        u = urlsplit(url or "")
        if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
            return False
        port = u.port or (443 if u.scheme == "https" else 80)
        if port not in (80, 443, 8080, 8443):
            return False
        addrs = {a[4][0] for a in socket.getaddrinfo(u.hostname, port, proto=socket.IPPROTO_TCP)}
        return bool(addrs) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addrs)
    except (ValueError, OSError):
        return False


def fetch_page_text(url, limit=5000):
    """Best-effort readable text for thin candidates (e.g. HN links)."""
    if not re.match(r"(?i)^https?://", url or ""):
        return ""
    try:
        from urllib.parse import urljoin
        from .util import _session
        # Redirects are followed by hand so every hop is checked; the stream has a hard cap, so a hostile or huge
        # page can't stall the run or exhaust memory.
        for _ in range(4):
            if not public_url(url):
                return ""
            r = _session.get(url, timeout=20, headers={"Accept": "text/html"}, stream=True, allow_redirects=False)
            if r.is_redirect and r.headers.get("Location"):
                url = urljoin(url, r.headers["Location"]); r.close(); continue
            break
        else:
            return ""
        with r:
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


# How much of each kind of section to keep when reading a paper's full text (characters, before scaling to the limit).
_SECTION_QUOTA = [
    (r"related work|background|prior work|preliminar|notation|acknowledg|reference|bibliograph|appendix|supplement", 0),
    (r"result|experiment|evaluation|finding|analysis|ablation|benchmark|case stud", 4200),
    (r"limitation|discussion|conclusion|future work|outlook|threats", 3000),
    (r"method|approach|model|framework|design|setup|data|procedure|theory|formulation|algorithm|architecture", 2600),
    (r"introduction|motivation|overview", 1500),
]


def _section_quota(title):
    t = title.lower()
    for pat, q in _SECTION_QUOTA:
        if re.search(pat, t):
            return q
    return 1400


def arxiv_fulltext(url, limit=14000):
    """The body of an arXiv paper from its HTML rendering (export.arxiv.org, the host arXiv asks automated clients
    to use), as titled sections: results, limitations and methods are kept in full where possible, related work and
    references are dropped, equations are kept as their LaTeX. Returns "" when the paper has no HTML version."""
    m = re.search(r"arxiv\.org/(?:abs|pdf|html)/([\w.\-/]+?)(?:v\d+)?(?:\.pdf)?/?$", url or "")
    if not m:
        return ""
    try:
        from .util import _session
        with _session.get(f"https://export.arxiv.org/html/{m.group(1)}", timeout=25, headers={"Accept": "text/html"}, stream=True) as r:
            if r.status_code != 200 or "html" not in r.headers.get("Content-Type", ""):
                return ""
            raw = b""
            for chunk in r.iter_content(65536):
                raw += chunk
                if len(raw) >= 6_000_000:
                    break
            doc = raw.decode(r.encoding or "utf-8", errors="replace")
    except Exception:
        return ""
    doc = re.sub(r'(?is)<math[^>]*alttext="([^"]*)"[^>]*>.*?</math>', lambda x: f" ${x.group(1)}$ ", doc)
    doc = re.sub(r'(?is)<(script|style|nav|footer|figure class="ltx_table")[^>]*>.*?</\1>', " ", doc)
    doc = re.sub(r'(?is)<section[^>]*class="[^"]*ltx_(bibliography|appendix)[^"]*".*', " ", doc)
    parts = re.split(r'(?is)<h[2-4][^>]*class="[^"]*ltx_title[^"]*"[^>]*>(.*?)</h[2-4]>', doc)
    if len(parts) < 3:
        return ""
    secs = []
    for title, body in zip(parts[1::2], parts[2::2]):
        title = re.sub(r"^[\dIVXA-Z.\-]+\s+", "", strip_html(title)).strip()
        text = re.sub(r"\s*\[\s*\d+(?:\s*[,–\-]\s*\d+)*\s*\]", "", strip_html(body))
        text = re.sub(r"\{acknowledg\w*\}.*$", "", text, flags=re.I | re.S).strip()
        q = _section_quota(title)
        if q and len(text) > 80:
            secs.append([title, text, q])
    if not secs:
        return ""
    want = sum(min(q, len(t)) for _, t, q in secs)
    scale = min(1.0, limit / want) if want else 1.0
    return "\n\n".join(f"## {t}\n{clip(x, max(300, int(min(q, len(x)) * scale)))}" for t, x, q in secs)


def gather(cfg, queries, mock=False, is_seen=None, allow=None, feeds=True, failed=None):
    """queries: list of dicts {q, topic, question?}. Returns candidates with provenance.
    allow(job, topic) -> bool may switch off the optional sources (hn, wiki, gh, hf) per topic; arXiv always runs.
    failed: a set that gathers "topic|job" for each search that failed (an outage or a rate limit is not a miss).
    GitHub and Hugging Face are searched for topic queries only: a project or a model rarely answers an open question.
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
        oa = src.get("openalex") or {}
        if oa.get("enabled"):
            k = oa.get("per_question", 4) if qd.get("question") else oa.get("per_query", 3)
            jobs.append(("oalex", lambda k=k: openalex_search(qd["q"], k, is_seen)))
        if src["hackernews"].get("enabled") and allow("hn", qd["topic"]):
            jobs.append(("hn", lambda: hackernews(qd["q"], src["hackernews"]["per_query"], src["hackernews"].get("min_points", 30))))
        gh = src.get("github") or {}
        if gh.get("enabled") and not qd.get("question") and allow("gh", qd["topic"]):
            jobs.append(("gh", lambda: github.search(qd["q"], gh.get("per_query", 3), is_seen, gh.get("min_stars", 10),
                                                     gh.get("active_days", 365), cfg["budget"].get("fulltext_chars", 14000))))
        hu = src.get("huggingface") or {}
        if hu.get("enabled") and not qd.get("question") and allow("hf", qd["topic"]):
            jobs.append(("hf", lambda: hf.search(qd["q"], hu.get("per_query", 2), is_seen, hu.get("min_likes", 5),
                                                 hu.get("active_days", 365), tuple(hu.get("kinds") or ("model", "dataset")),
                                                 cfg["budget"].get("fulltext_chars", 14000), hu.get("dataset_days", 1095),
                                                 hu.get("min_likes_text", 1))))
        if src["wikipedia"].get("enabled") and qd.get("question") and allow("wiki", qd["topic"]):
            jobs.append(("wiki", lambda: wikipedia(qd["q"], src["wikipedia"]["per_query"])))
        for name, fn in jobs:
            try:
                got = fn()
                print(f"  {name:5} {len(got):2}  ← {qd['q']!r}")
                out += [{**c, **via, "job": name} for c in got]
            except Exception as e:
                print(f"  {name:5} failed for {qd['q']!r}: {e}")
                if failed is not None:
                    failed.add(f"{qd['topic'] or 'question'}|{name}")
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
