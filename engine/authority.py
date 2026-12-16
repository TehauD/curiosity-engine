"""Authority metadata from OpenAlex: publication status, venue, citations, field-normalised impact,
open access, institutions and retraction flags.

Papers are matched only on identifiers (DOI, or arXiv id via its 10.48550 DOI), never on title, so a
record is never attached to the wrong work. Lookups are batched (one request per 40 papers) and need no
API key. Citations move, so records are refreshed every few weeks; papers too new for OpenAlex are retried
for a while. No language-model calls are involved.
"""
import re
import time
from datetime import datetime, timezone

from .util import http_get, iso, today

API = "https://api.openalex.org/works"
FIELDS = ("id,doi,ids,title,type,publication_year,cited_by_count,fwci,citation_normalized_percentile,is_retracted,"
          "open_access,primary_location,locations,authorships,primary_topic,topics,counts_by_year,referenced_works_count")
PUBLISHED_VENUES = {"journal", "conference", "book series", "ebook platform"}
REFRESH_DAYS = 21          # re-check citations this often
RETRY_MISSING_DAYS = 3     # new preprints take a few days to appear in OpenAlex
GIVE_UP_DAYS = 120         # stop retrying papers OpenAlex never indexed
BATCH = 40

_DOI = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>?#]+)", re.I)



def topic_fields(w):
    """The OpenAlex fields of all of a work's topics (up to three), main topic first: [{"name", "id"}]."""
    out = []
    for t in [w.get("primary_topic") or {}] + list(w.get("topics") or []):
        f = t.get("field") or {}
        fid = str(f.get("id") or "").rsplit("/", 1)[-1]
        if fid and f.get("display_name") and all(x["id"] != fid for x in out):
            out.append({"name": f["display_name"], "id": fid})
    return out


def fetch_topic_fields(work_ids):
    """Topic fields for OpenAlex works recorded before they were kept, 50 per request: {work id: [{"name", "id"}]}."""
    ids = sorted({str(w).rsplit("/", 1)[-1] for w in work_ids if w})
    out = {}
    for k in range(0, len(ids), 50):
        r = http_get(API, params={"filter": "openalex:" + "|".join(ids[k : k + 50]), "select": "id,primary_topic,topics", "per_page": 50}, timeout=30)
        for w in r.json().get("results") or []:
            out[str(w.get("id")).rsplit("/", 1)[-1]] = topic_fields(w)
    return out

def identifiers(it):
    """DOIs to look up for an item, most specific first."""
    b = it.get("biblio") or {}
    dois = []
    if b.get("doi"):
        dois.append(b["doi"])
    m = _DOI.search(it.get("url") or "")
    if m:
        dois.append(m.group(1))
    ax = b.get("arxiv_id") or _arxiv_from_url(it.get("url"))
    if ax:
        dois.append(f"10.48550/arXiv.{ax}")
    seen, out = set(), []
    for d in dois:
        d = d.strip().rstrip(".").lower()
        if d and d not in seen:
            seen.add(d)
            out.append(d)
    return out


def _arxiv_from_url(url):
    m = re.search(r"arxiv\.org/(?:abs|pdf)/([^?#\s/]+?)(?:v\d+)?(?:\.pdf)?$", url or "")
    return m.group(1) if m else None


def _age_days(d):
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(str(d)[:10]).replace(tzinfo=timezone.utc)).days
    except ValueError:
        return 10 ** 6


def due(it):
    """Should this item be looked up (again) this run?"""
    if not identifiers(it):
        return False
    a = it.get("authority")
    if not a:
        return True
    if not a.get("found"):
        return _age_days(it.get("added") or it.get("date")) <= GIVE_UP_DAYS and _age_days(a.get("checked")) >= RETRY_MISSING_DAYS
    if "authors" not in a:      # records from before authorships were kept: fetch them once
        return True
    return _age_days(a.get("checked")) >= REFRESH_DAYS


def short_id(url):
    """https://openalex.org/A123 -> A123."""
    return url.rsplit("/", 1)[-1] if url else None


def summarise(w, matched_by):
    """The parts of an OpenAlex work the site shows, with the source kept alongside."""
    locs = [l for l in (w.get("locations") or []) if l]
    pub = next((l for l in locs if ((l.get("source") or {}).get("type") or "") in PUBLISHED_VENUES), None)
    src = (pub or {}).get("source") or {}
    pct = w.get("citation_normalized_percentile") or {}
    oa = w.get("open_access") or {}
    insts, countries = [], []
    for a in w.get("authorships") or []:
        for i in a.get("institutions") or []:
            n = i.get("display_name")
            if n and n not in insts:
                insts.append(n)
            c = i.get("country_code")
            if c and c not in countries:
                countries.append(c)
    authors = []
    for a in (w.get("authorships") or [])[:60]:
        au = a.get("author") or {}
        if not au.get("display_name"):
            continue
        authors.append({"name": au["display_name"], "openalex": short_id(au.get("id")), "orcid": au.get("orcid") or None,
                        "position": a.get("author_position"), "corresponding": bool(a.get("is_corresponding")),
                        "institutions": [{"name": i.get("display_name"), "openalex": short_id(i.get("id")), "ror": i.get("ror"), "country": i.get("country_code")}
                                         for i in (a.get("institutions") or [])[:4] if i.get("display_name")]})
    topic = w.get("primary_topic") or {}
    years = sorted(((y.get("year"), y.get("cited_by_count", 0)) for y in (w.get("counts_by_year") or []) if y.get("year")))
    return {
        "found": True,
        "source": "OpenAlex",
        "openalex": w.get("id"),
        "matched_by": matched_by,
        "checked": today(),
        "type": w.get("type"),
        "year": w.get("publication_year"),
        "status": "retracted" if w.get("is_retracted") else ("published" if pub else "preprint"),
        "venue": src.get("display_name"),
        "venue_type": src.get("type"),
        "publisher": src.get("host_organization_name"),
        "published_doi": (pub or {}).get("doi") or (w.get("doi") if pub else None),
        "cited_by": w.get("cited_by_count") or 0,
        "fwci": w.get("fwci"),
        "percentile": pct.get("value"),
        "top1": bool(pct.get("is_in_top_1_percent")),
        "top10": bool(pct.get("is_in_top_10_percent")),
        "references": w.get("referenced_works_count"),
        "retracted": bool(w.get("is_retracted")),
        "oa_status": oa.get("oa_status"),
        "oa_url": oa.get("oa_url"),
        "institutions": insts[:12],
        "authors": authors,
        "countries": countries[:12],
        "field": (topic.get("field") or {}).get("display_name"),
        "topic_fields": topic_fields(w),
        "subfield": (topic.get("subfield") or {}).get("display_name"),
        "topic": topic.get("display_name"),
        "citations_by_year": [list(y) for y in years][-6:],
    }


def lookup(dois):
    """{lowercase doi or arxiv doi: OpenAlex work} for a list of DOIs (batched)."""
    found = {}
    for i in range(0, len(dois), BATCH):
        chunk = dois[i:i + BATCH]
        r = http_get(API, params={"filter": "doi:" + "|".join(chunk), "per_page": 200, "select": FIELDS}, timeout=30)
        for w in r.json().get("results", []):
            ids = w.get("ids") or {}
            keys = [w.get("doi"), ids.get("doi")]
            ax = _arxiv_from_url(ids.get("arxiv"))
            if ax:
                keys.append(f"10.48550/arxiv.{ax}")
            for k in keys:
                if k:
                    found[re.sub(r"^https?://(dx\.)?doi\.org/", "", k).lower()] = w
        time.sleep(0.2)
    return found


def enrich(items, limit=400, mock=False):
    """Attach or refresh `authority` on items that are due. Returns (looked_up, found)."""
    todo = [it for it in items if due(it)][:limit]
    if not todo:
        return 0, 0
    if mock:
        return _mock(todo)
    wanted = sorted({d for it in todo for d in identifiers(it)})
    works = lookup(wanted)
    n_found = 0
    for it in todo:
        hit = next(((d, works[d]) for d in identifiers(it) if d in works), None)
        if hit:
            d, w = hit
            it["authority"] = summarise(w, "arxiv" if d.startswith("10.48550/") else "doi")
            n_found += 1
        else:
            prev = it.get("authority") or {}
            it["authority"] = {**prev, "found": prev.get("found", False), "source": "OpenAlex", "checked": today()} if prev.get("found") \
                else {"found": False, "source": "OpenAlex", "checked": today()}
    return len(todo), n_found


def _mock(todo):
    import hashlib
    for it in todo:
        h = int(hashlib.md5(it["id"].encode()).hexdigest(), 16)
        published = h % 3 == 0
        cites = (h >> 4) % 60 if published else (h >> 4) % 6
        it["authority"] = {
            "found": True, "source": "OpenAlex", "openalex": f"https://openalex.org/W{h % 10 ** 9}", "matched_by": "arxiv",
            "checked": today(), "type": "article" if published else "preprint", "year": int(it["date"][:4]),
            "status": "published" if published else "preprint", "venue": "Journal of Mock Results" if published else None,
            "venue_type": "journal" if published else None, "publisher": "Mock Press" if published else None,
            "cited_by": cites, "fwci": round(cites / 8, 2), "percentile": min(0.99, cites / 60), "top1": cites > 57,
            "top10": cites > 50, "references": 20 + h % 40, "retracted": False, "oa_status": "green",
            "oa_url": it["url"], "institutions": ["Mock University", "Institute of Examples"][: 1 + h % 2],
            "countries": ["NO"], "field": "Computer Science", "subfield": "Artificial Intelligence", "topic": "Mock topic",
            "citations_by_year": [[int(it["date"][:4]), cites]],
            "authors": [{"name": n, "openalex": f"A{int(hashlib.md5(n.encode()).hexdigest(), 16) % 10 ** 9}", "orcid": None,
                         "position": "first" if k == 0 else "middle", "corresponding": k == 0,
                         "institutions": [{"name": "Mock University", "openalex": "I1", "ror": None, "country": "NO"}]}
                        for k, n in enumerate((it.get("biblio") or {}).get("authors") or [])],
        }
    return len(todo), len(todo)


__all__ = ["enrich", "identifiers", "due", "summarise", "lookup", "iso", "short_id"]
