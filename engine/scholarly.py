"""Scholarly sources beyond arXiv. No language-model calls and no keys required.

OpenAlex search      - finds peer-reviewed journal and conference papers (with abstracts) for a query, so searches,
                       above all question searches, reach published work and not only preprints.
OpenAlex watch       - the newest work by researchers whose earlier work here proved valuable (engine-side following).
Semantic Scholar     - how later papers cite a discovery: why (background, method, result), whether the citation is
                       influential, and the sentence it appears in; plus papers similar to the engine's best finds.
                       Works without a key at low rates; set SEMANTIC_SCHOLAR_API_KEY for more.
Crossref             - correction, retraction and expression-of-concern notices for published DOIs, including the
                       Retraction Watch database that Crossref now distributes.
"""
import os
import re
import time
from datetime import date

import requests

from . import authority
from .util import clip, http_get, today

OPENALEX = "https://api.openalex.org/works"
S2 = "https://api.semanticscholar.org"
CROSSREF = "https://api.crossref.org/works"
VENUE_TYPES = "journal|conference"
YEARS_BACK = 3        # OpenAlex search looks at this and the previous two calendar years first...
YEARS_WIDE = 6        # ...and widens to this when that finds too little for a narrow query


def _key_terms(query, k=4):
    terms = [t for t in re.split(r"[^\w\-]+", query) if len(t) > 2]
    return " ".join(sorted(terms, key=len, reverse=True)[:k])


def _abstract(inv):
    """OpenAlex stores abstracts as an inverted index (word -> positions)."""
    if not inv:
        return ""
    pos = [(p, w) for w, ps in inv.items() for p in ps]
    return " ".join(w for _, w in sorted(pos))


def _arxiv_of_work(w):
    for l in w.get("locations") or []:
        m = re.search(r"arxiv\.org/(?:abs|pdf)/([^?#\s/]+?)(?:v\d+)?(?:\.pdf)?$", l.get("landing_page_url") or l.get("pdf_url") or "")
        if m:
            return m.group(1)
    return None


def _strip_doi(d):
    return re.sub(r"^https?://(dx\.)?doi\.org/", "", d or "").lower() or None


def openalex_search(query, n, is_seen=None):
    """Published (journal or conference), non-retracted papers from the last few years that match the query, best
    matches first. Each comes with its OpenAlex record already summarised, so it needs no separate authority lookup."""
    def ask(q, years=YEARS_BACK - 1):
        since = f"{date.today().year - years}-01-01"
        r = http_get(OPENALEX, params={
            "search": q, "per_page": n + 4, "select": authority.FIELDS + ",publication_date,abstract_inverted_index",
            "filter": f"primary_location.source.type:{VENUE_TYPES},has_abstract:true,is_retracted:false,from_publication_date:{since}",
        }, timeout=30)
        return r.json().get("results") or []

    # Current work first: the recent window; older work only when a query finds too little that is recent.
    works = ask(query)
    if not works and len(query.split()) > 4:
        works = ask(_key_terms(query))
    if len(works) < n:
        seen_ids = {w.get("id") for w in works}
        works += [w for w in ask(query, YEARS_WIDE) if w.get("id") not in seen_ids]
    out = _candidates(works, n, is_seen)
    time.sleep(0.2)
    return out


def _candidates(works, n, is_seen=None):
    """OpenAlex works -> candidates (url, title, abstract, provenance), skipping anything already seen."""
    out = []
    for w in works:
        doi = _strip_doi(w.get("doi"))
        ax = _arxiv_of_work(w)
        url = (f"https://arxiv.org/abs/{ax}" if ax and (not doi or doi.startswith("10.48550/")) else f"https://doi.org/{doi}" if doi else None) or (w.get("primary_location") or {}).get("landing_page_url") or w.get("id")
        if not url or (is_seen and (is_seen(url) or (ax and is_seen(f"https://arxiv.org/abs/{ax}")))):
            continue
        a = authority.summarise(w, "search")
        meta = {"authors": [((x.get("author") or {}).get("display_name") or "") for x in (w.get("authorships") or [])][:40],
                "doi": doi, "arxiv_id": ax, "venue": a.get("venue"), "year": w.get("publication_year"),
                "cited_by": a.get("cited_by"), "openalex": w.get("id"), "authority": a}
        out.append({"url": url, "title": clip(w.get("title") or "", 300), "text": clip(_abstract(w.get("abstract_inverted_index")), 2500),
                    "source": "OpenAlex", "published": w.get("publication_date") or "", "meta": {k: v for k, v in meta.items() if v not in (None, [], "")},
                    "_authors": [x for x in (authority.short_id((a.get("author") or {}).get("id")) for a in (w.get("authorships") or [])) if x]})
        if len(out) >= n:
            break
    return out


def openalex_by_authors(ids, n, days=60, is_seen=None):
    """The newest work (preprints included) by any of these OpenAlex author ids, from the last `days` days.
    One request for up to 50 people. Each candidate carries the ids of its authors in `_authors`."""
    if not ids:
        return []
    since = date.fromordinal(date.today().toordinal() - days).isoformat()
    r = http_get(OPENALEX, params={
        "filter": f"authorships.author.id:{'|'.join(ids[:50])},has_abstract:true,is_retracted:false,from_publication_date:{since}",
        "sort": "publication_date:desc", "per_page": min(50, n * 4), "select": authority.FIELDS + ",publication_date,abstract_inverted_index",
    }, timeout=30)
    time.sleep(0.2)
    return _candidates(r.json().get("results") or [], n, is_seen)


# ── Semantic Scholar ─────────────────────────────────────────
_s2 = requests.Session()
_s2.headers["User-Agent"] = "curiosity-engine (open-source research digest)"
if os.environ.get("SEMANTIC_SCHOLAR_API_KEY"):
    _s2.headers["x-api-key"] = os.environ["SEMANTIC_SCHOLAR_API_KEY"]
_S2_GAP = 1.1 if os.environ.get("SEMANTIC_SCHOLAR_API_KEY") else 3.5


def _s2_call(method, path, tries=5, **kw):
    """Semantic Scholar's keyless pool is shared and often answers 429; wait and retry rather than fail."""
    for attempt in range(tries):
        try:
            r = _s2.request(method, S2 + path, timeout=30, **kw)
        except requests.RequestException:
            r = None
        time.sleep(_S2_GAP)
        if r is not None and r.status_code == 200:
            return r.json()
        if r is not None and r.status_code == 404:
            return None
        time.sleep(4 * (attempt + 1))
    raise RuntimeError("Semantic Scholar unavailable (rate limited)")


def s2_id(it):
    b = it.get("biblio") or {}
    ax = b.get("arxiv_id") or (re.search(r"arxiv\.org/abs/([^?#\s/]+?)(?:v\d+)?$", it.get("url") or "") or [None, None])[1]
    if ax:
        return f"ARXIV:{ax}"
    doi = b.get("doi") or (it.get("authority") or {}).get("published_doi")
    return f"DOI:{_strip_doi(doi)}" if doi else None


def citation_context(it, limit=200):
    """Who cites this discovery and why. Returns a compact record for the dossier and for evidence judging."""
    pid = s2_id(it)
    if not pid:
        return None
    data = _s2_call("GET", f"/graph/v1/paper/{pid}/citations",
                    params={"fields": "contexts,intents,isInfluential,title,year,externalIds", "limit": limit})
    if data is None:
        return {"found": False, "checked": today(), "source": "Semantic Scholar"}
    rows = data.get("data") or []
    intents = {"background": 0, "methodology": 0, "result": 0}
    notable = []
    for c in rows:
        for i in c.get("intents") or []:
            if i in intents:
                intents[i] += 1
        p = c.get("citingPaper") or {}
        ctx = [x for x in (c.get("contexts") or []) if x]
        if ("result" in (c.get("intents") or []) or c.get("isInfluential")) and p.get("title"):
            ext = p.get("externalIds") or {}
            url = (f"https://arxiv.org/abs/{ext['ArXiv']}" if ext.get("ArXiv") else f"https://doi.org/{ext['DOI']}" if ext.get("DOI")
                   else f"https://www.semanticscholar.org/paper/{p.get('paperId')}")
            notable.append({"title": clip(p["title"], 200), "year": p.get("year"), "url": url, "influential": bool(c.get("isInfluential")),
                            "intents": c.get("intents") or [], "context": clip(ctx[0], 400) if ctx else ""})
    notable.sort(key=lambda x: (-("result" in x["intents"]), -x["influential"], -(len(x["context"]) > 0), -(x["year"] or 0)))
    return {"found": True, "checked": today(), "source": "Semantic Scholar", "n": len(rows), "capped": len(rows) >= limit,
            "influential": sum(bool(c.get("isInfluential")) for c in rows), "intents": intents, "notable": notable[:6]}


def recommendations(positive_items, n):
    """Papers Semantic Scholar finds similar to a set of the engine's most valued discoveries."""
    ids = [p for p in (s2_id(it) for it in positive_items) if p][:10]
    if not ids:
        return []
    data = _s2_call("POST", "/recommendations/v1/papers", params={"fields": "title,abstract,externalIds,year,venue,citationCount,url,authors,publicationDate", "limit": n + 4},
                    json={"positivePaperIds": ids}) or {}
    out = []
    for p in data.get("recommendedPapers") or []:
        ext = p.get("externalIds") or {}
        if not p.get("title") or not p.get("abstract"):
            continue
        ax, doi = ext.get("ArXiv"), _strip_doi(ext.get("DOI"))
        url = f"https://arxiv.org/abs/{ax}" if ax else f"https://doi.org/{doi}" if doi else p.get("url")
        meta = {"authors": [a.get("name") for a in (p.get("authors") or []) if a.get("name")][:40], "arxiv_id": ax, "doi": doi,
                "venue": p.get("venue") or None, "year": p.get("year"), "cited_by": p.get("citationCount")}
        out.append({"url": url, "title": clip(p["title"], 300), "text": clip(p["abstract"], 2500), "source": "Semantic Scholar",
                    "published": p.get("publicationDate") or "", "meta": {k: v for k, v in meta.items() if v not in (None, [], "")}})
        if len(out) >= n:
            break
    return out


# ── Crossref ─────────────────────────────────────────────────
def published_doi(it):
    a, b = it.get("authority") or {}, it.get("biblio") or {}
    for d in (a.get("published_doi"), b.get("doi")):
        d = _strip_doi(d)
        if d and not d.startswith("10.48550/"):  # arXiv's own DOIs are not in Crossref
            return d
    return None


def crossref_updates(dois, batch=20):
    """{doi: [notice, ...]} for corrections, retractions, expressions of concern and similar notices."""
    found = {d: [] for d in dois}
    for i in range(0, len(dois), batch):
        chunk = dois[i:i + batch]
        r = http_get(CROSSREF, params={"filter": ",".join(f"updates:{d}" for d in chunk), "rows": 200,
                                       "select": "DOI,type,update-to,title"}, timeout=40)
        for w in (r.json().get("message") or {}).get("items") or []:
            for u in w.get("update-to") or []:
                d = (u.get("DOI") or "").lower()
                if d in found:
                    dp = ((u.get("updated") or {}).get("date-parts") or [[None]])[0]
                    found[d].append({"type": u.get("type"), "label": u.get("label") or u.get("type"), "notice": f"https://doi.org/{w.get('DOI')}",
                                     "date": "-".join(f"{x:02d}" if j else str(x) for j, x in enumerate(dp) if x) if dp and dp[0] else None,
                                     "source": u.get("source") or "publisher"})
        time.sleep(1)
    return found
