"""Forecasting: checking predictions against the wider literature, predictions that grade themselves, calibration,
and rising fields.

1. Paper predictions ("a study will show X within 30 days") are graded against arXiv and OpenAlex searched over the
   prediction's own window, not only against the few papers the engine kept, so a paper the engine skipped still counts.
2. Each prediction states up front what would make it true (resolves_if) and how to search for it (queries).
3. Count predictions ("papers on X will rise at least 20% as a share of all papers") are graded by OpenAlex counts
   alone, with no model call. Counts are compared as a share of everything OpenAlex indexed in the same window, and
   both windows are measured at the same age, because OpenAlex keeps adding sources and indexes recent work late.
4. Calibration: once enough predictions are graded, stated confidences are mapped to how often such predictions
   actually came true (Platt scaling, shrunk toward "as stated" while the record is short).
5. Rising fields: for ideas from the corpus, OpenAlex's papers per year as a share of all papers, to spot literatures
   that are starting to grow fast.
"""
import math
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone

from .util import clip, http_get, today

OA = "https://api.openalex.org/works"
ATOM = "{http://www.w3.org/2005/Atom}"
LAG_DAYS = 45          # OpenAlex indexes recent work late: a window is only counted once it is this old
_totals = {}           # window -> all works in it, cached per run


# ── windowed literature search (1, 2) ───────────────────────
def _d(s):
    return str(s)[:10]


def arxiv_window(query, start, end, n=8):
    terms = [t for t in re.split(r"[^\w\-]+", query) if len(t) > 1][:5]
    if not terms:
        return []
    q = " AND ".join(f"all:{t}" for t in terms) + f" AND submittedDate:[{_d(start).replace('-', '')}0000 TO {_d(end).replace('-', '')}2359]"
    r = http_get("https://export.arxiv.org/api/query", params={"search_query": q, "sortBy": "relevance", "max_results": n}, timeout=40)
    time.sleep(3)
    out = []
    for e in ET.fromstring(r.content).findall(f"{ATOM}entry"):
        url = re.sub(r"v\d+$", "", (e.findtext(f"{ATOM}id") or "").strip()).replace("http://", "https://")
        if url:
            out.append({"url": url, "title": " ".join((e.findtext(f"{ATOM}title") or "").split()), "source": "arXiv",
                        "date": (e.findtext(f"{ATOM}published") or "")[:10], "text": clip(" ".join((e.findtext(f"{ATOM}summary") or "").split()), 400)})
    return out


def _abstract(inv):
    if not inv:
        return ""
    return " ".join(w for _, w in sorted((p, w) for w, ps in inv.items() for p in ps))


def openalex_window(query, start, end, n=8):
    r = http_get(OA, params={"search": query, "per_page": n, "select": "id,doi,title,publication_date,abstract_inverted_index",
                             "filter": f"from_publication_date:{_d(start)},to_publication_date:{_d(end)}"}, timeout=30)
    out = []
    for w in r.json().get("results") or []:
        doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", w.get("doi") or "")
        out.append({"url": f"https://doi.org/{doi}" if doi else w.get("id"), "title": clip(w.get("title") or "", 250), "source": "OpenAlex",
                    "date": w.get("publication_date") or "", "text": clip(_abstract(w.get("abstract_inverted_index")), 400)})
    return out


def literature_window(queries, start, end, per=6):
    """Papers from arXiv and OpenAlex in [start, end] for each query, without duplicates."""
    seen, out = set(), []
    for q in queries[:3]:
        for fn in (arxiv_window, openalex_window):
            try:
                got = fn(q, start, end, per)
            except Exception as e:  # one source failing should not stop grading
                print(f"  {fn.__name__} failed: {type(e).__name__}")
                got = []
            for p in got:
                key = re.sub(r"\W+", " ", p["title"].lower()).strip()
                if key and key not in seen:
                    seen.add(key)
                    out.append(p)
    return out


# ── count predictions (3) ───────────────────────────────────
def _quote(t):
    return '"' + re.sub(r'["()]', " ", t).strip() + '"'


def _in_field(field_id):
    """OpenAlex filter for papers whose main topic is in one field (its 26 fields: Physics and Astronomy, Earth and
    Planetary Sciences, ...). A phrase is counted only where it means what it meant in the paper it came from:
    "spatial coherence" is mostly optics and signal processing, and only a tenth of its papers are in the Earth sciences."""
    return f",primary_topic.field.id:{field_id}" if field_id else ""


def count_window(term, start, end, field_id=None):
    r = http_get(OA, params={"search": _quote(term), "per_page": 1, "select": "id",
                             "filter": f"from_publication_date:{_d(start)},to_publication_date:{_d(end)}{_in_field(field_id)}"}, timeout=30)
    return int((r.json().get("meta") or {}).get("count") or 0)


def total_window(start, end, field_id=None):
    k = (_d(start), _d(end), field_id)
    if k not in _totals:
        r = http_get(OA, params={"per_page": 1, "select": "id", "filter": f"from_publication_date:{k[0]},to_publication_date:{k[1]}{_in_field(field_id)}"}, timeout=30)
        _totals[k] = int((r.json().get("meta") or {}).get("count") or 0)
    return _totals[k]


def new_count_prediction(p, made, field=None):
    """Fill in a count prediction's windows and measure its baseline now. Returns None if the term is too rare to
    forecast (fewer than 10 papers in the baseline window). `field` ({"name", "id"}) keeps the count to one field."""
    term = str(p.get("term") or "").strip()
    if not (2 < len(term) <= 60):
        return None
    try:
        days = min(180, max(30, int(p.get("days", 90))))
        change = max(-0.9, min(3.0, float(p.get("change", 0.2))))
    except (TypeError, ValueError):
        return None
    m = date.fromisoformat(_d(made))
    b_end = m - timedelta(days=LAG_DAYS)
    b_start = b_end - timedelta(days=days - 1)
    t_start, t_end = m, m + timedelta(days=days - 1)
    fid = (field or {}).get("id")
    n, tot = count_window(term, b_start, b_end, fid), total_window(b_start, b_end, fid)
    if n < 10 or not tot:
        return None
    return {"kind": "count", "term": term, "change": round(change, 3), "window_days": days,
            **({"field": field["name"], "field_id": fid} if fid else {}),
            "baseline": {"start": b_start.isoformat(), "end": b_end.isoformat(), "n": n, "total": tot},
            "target": {"start": t_start.isoformat(), "end": t_end.isoformat()},
            "due": datetime.combine(t_end + timedelta(days=LAG_DAYS), datetime.min.time(), tzinfo=timezone.utc).isoformat()}


def grade_count(p):
    t = p["target"]
    fid = p.get("field_id")
    n, tot = count_window(p["term"], t["start"], t["end"], fid), total_window(t["start"], t["end"], fid)
    b = p["baseline"]
    if not tot or not b["total"]:
        return "unclear", None, "OpenAlex returned no totals for the window."
    ratio = (n / tot) / (b["n"] / b["total"])
    got = ratio - 1
    hit = got >= p["change"] if p["change"] >= 0 else got <= p["change"]
    t["n"], t["total"] = n, tot
    return ("hit" if hit else "miss"), round(got, 3), (
        f"{p['term']}: {n:,} papers in {t['start']} to {t['end']} vs {b['n']:,} in the baseline window; as a share of all "
        f"{p['field'] + ' ' if fid and p.get('field') else ''}papers that is "
        f"{got:+.0%} (predicted {p['change']:+.0%} or {'more' if p['change'] >= 0 else 'lower'}).")


# ── calibration (4) ─────────────────────────────────────────
def _logit(p):
    p = min(0.99, max(0.01, p))
    return math.log(p / (1 - p))


def fit_calibration(preds, min_n=12, prior=8.0):
    """Platt scaling: P(hit) = sigmoid(a·logit(stated) + b), with a ridge pull toward a=1, b=0 ("as stated") whose
    strength fades as graded predictions accumulate. None until `min_n` hits and misses exist."""
    g = [(p["confidence"], p["status"] == "hit") for p in preds if p.get("status") in ("hit", "miss")]
    if len(g) < min_n:
        return None
    a, b = 1.0, 0.0
    for _ in range(50):  # Newton steps on the penalised log-likelihood
        ga, gb, haa, hab, hbb = prior * (a - 1), prior * b, prior, 0.0, prior
        for c, y in g:
            x = _logit(c)
            q = 1 / (1 + math.exp(-(a * x + b)))
            ga += (q - y) * x
            gb += q - y
            w = q * (1 - q)
            haa, hab, hbb = haa + w * x * x, hab + w * x, hbb + w
        det = haa * hbb - hab * hab
        if det <= 1e-9:
            break
        da, db = (hbb * ga - hab * gb) / det, (haa * gb - hab * ga) / det
        a, b = a - da, b - db
        if abs(da) + abs(db) < 1e-6:
            break
    return {"a": round(a, 4), "b": round(b, 4), "n": len(g), "fitted": today()}


def adjust(conf, cal):
    if not cal:
        return None
    return round(1 / (1 + math.exp(-(cal["a"] * _logit(conf) + cal["b"]))), 3)


def record(preds):
    """Hit rates by stated confidence, for the reflection prompt and the site."""
    buckets = [(0, .35, "under 35%"), (.35, .55, "35-55%"), (.55, .75, "55-75%"), (.75, 1.01, "75% and over")]
    out = []
    for lo, hi, label in buckets:
        g = [p for p in preds if p.get("status") in ("hit", "miss") and lo <= p["confidence"] < hi]
        if g:
            out.append({"label": label, "n": len(g), "hits": sum(p["status"] == "hit" for p in g),
                        "stated": round(sum(p["confidence"] for p in g) / len(g), 2)})
    return out


# ── rising fields (5) ───────────────────────────────────────
def _by_year(params):
    r = http_get(OA, params={**params, "group_by": "publication_year", "per_page": 200}, timeout=30)
    return {str(g["key"]): int(g["count"]) for g in r.json().get("group_by") or [] if str(g.get("key", "")).isdigit()}


def year_series(term, field_id=None):
    return _by_year({"search": _quote(term), **({"filter": _in_field(field_id)[1:]} if field_id else {})})


def total_series(field_id=None):
    """All papers per year, or all papers in one field: a field's share is measured against its own growth."""
    k = ("years", field_id)
    if k not in _totals:
        _totals[k] = _by_year({"filter": _in_field(field_id)[1:]} if field_id else {})
    return _totals[k]


def fields():
    """OpenAlex's 26 fields, {display name: id}. One request a run."""
    if "fields" not in _totals:
        r = http_get("https://api.openalex.org/fields", params={"per_page": 50, "select": "id,display_name"}, timeout=30)
        _totals["fields"] = {f["display_name"]: f["id"].rsplit("/", 1)[-1] for f in r.json().get("results") or [] if f.get("id")}
    return _totals["fields"]


def last_complete_year(d=None):
    d = d or date.today()
    return d.year - 1 if d.month >= 4 else d.year - 2  # a year counts as complete once its stragglers are indexed


def momentum(series, totals, end_year, min_papers=20):
    """Share-of-all-papers growth: last complete year over the one before (g1), and the three years before that (g3).
    Rising means a real literature (min_papers in the last year) whose share grew at least 25% in the last year; the
    score also rewards acceleration (growth above its earlier pace)."""
    ys = [str(y) for y in range(end_year - 5, end_year + 1)]
    share = {y: series.get(y, 0) / totals[y] for y in ys if totals.get(y)}
    last, prev = str(end_year), str(end_year - 1)
    if series.get(last, 0) < min_papers or not share.get(prev) or not share.get(str(end_year - 4)):
        return None
    g1 = share[last] / share[prev]
    g3 = (share[prev] / share[str(end_year - 4)]) ** (1 / 3) if share[str(end_year - 4)] else g1
    score = math.log(g1) + 0.5 * math.log(max(g1, 1e-6) / max(g3, 1e-6))
    return {"g1": round(g1, 3), "g3": round(g3, 3), "score": round(score, 3), "papers": series.get(last, 0),
            "share": {y: round(v * 1e6, 3) for y, v in share.items()}, "year": end_year,
            "rising": g1 >= 1.25}
