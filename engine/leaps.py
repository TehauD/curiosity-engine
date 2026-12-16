"""Uncharted connections: literature-based discovery.

Swanson's method: if A is linked to B in one literature and B to C in another, but nobody has studied A with C, the
gap is a candidate for new knowledge. Here the B is what two discoveries from different domains share (an engine link,
or simply how alike they read). A model names the specific A and C and the connection between them; OpenAlex then
counts how many published papers mention both. Only pairs that are each well studied, but almost never together, are
kept. Each kept leap is watched: when papers published after it was proposed study the pair, it is marked explored.

Costs: one model call per full run, and a handful of OpenAlex requests (term counts are cached).
"""
import re

import numpy as np

from .util import clip, http_get, iso, short_hash, today, vec_decode
from . import linkcheck as LC

OA = "https://api.openalex.org/works"


def _q(*terms):
    return " AND ".join('"' + re.sub(r'["()]', " ", t).strip() + '"' for t in terms)


def oa_count(*terms):
    r = http_get(OA, params={"search": _q(*terms), "per_page": 1, "select": "id"}, timeout=30)
    return int((r.json().get("meta") or {}).get("count") or 0)


def oa_papers(a, c, n=3, since=None):
    params = {"search": _q(a, c), "per_page": n, "select": "id,doi,title,publication_year,publication_date"}
    if since:
        params["filter"] = f"from_publication_date:{since}"
    out = []
    for w in http_get(OA, params=params, timeout=30).json().get("results") or []:
        doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", w.get("doi") or "")
        out.append({"title": clip(w.get("title") or "", 200), "year": w.get("publication_year"), "date": w.get("publication_date"),
                    "url": f"https://doi.org/{doi}" if doi else w.get("id")})
    return out


def pair_key(a, b):
    return "|".join(sorted((a, b)))


def candidate_pairs(items, model, examined, favour, n, min_sim=0.3, max_sim=0.8, families=()):
    """Pairs of discoveries from different domains that share something: the engine's own cross-domain links first,
    then each discovery's closest neighbour in another domain. Near-duplicates (too alike) and strangers are skipped."""
    its = [it for it in items.values() if it.get("vec") and it.get("embed_model") == model]
    if len(its) < 4:
        return []
    idx = {it["id"]: k for k, it in enumerate(its)}
    M = np.vstack([vec_decode(it["vec"]) for it in its])
    S = M @ M.T
    topics = np.array([it["topic"] for it in its])
    scored = {}

    def add(i, j, bonus, note=""):
        a, b = its[i], its[j]
        key = pair_key(a["id"], b["id"])
        sim = float(S[i, j])
        fam = lambda t: next((i for i, f in enumerate(families) if t in f), t)
        if key in examined or fam(a["topic"]) == fam(b["topic"]) or not (min_sim <= sim <= max_sim):
            return
        fav = (a["topic"] in favour) + (b["topic"] in favour)
        s = sim + bonus + (0.1 * fav if fav or not favour else -0.1) + 0.02 * (max(a["added"], b["added"]) >= iso()[:10])
        if s > scored.get(key, (0,))[0]:
            scored[key] = (s, a["id"], b["id"], sim, note)

    for it in its:
        for l in LC.confirmed(it):
            if not l.get("back") and l["id"] in idx:
                add(idx[it["id"]], idx[l["id"]], 0.15, l.get("note", ""))
    for i in range(len(its)):
        fam_i = next((f for f in families if topics[i] in f), [topics[i]])
        row = np.where(~np.isin(topics, list(fam_i)), S[i], -1.0)
        add(i, int(row.argmax()), 0.0)
    best = sorted(scored.values(), reverse=True)[:n]
    return [{"a": a, "b": b, "sim": round(sim, 3), "note": note} for _, a, b, sim, note in best]


class Leaps:
    def __init__(self, store):
        self.d = store  # {"leaps": [...], "terms": {term: {"n": int, "checked": date}}, "examined": {pair: date}}
        for k, v in (("leaps", []), ("terms", {}), ("examined", {})):
            self.d.setdefault(k, v)
        self.requests = 0

    def term_count(self, t, max_age_days=60):
        k = t.lower().strip()
        c = self.d["terms"].get(k)
        if c and (c.get("checked") or "") >= _days_ago(max_age_days):
            return c["n"]
        n = oa_count(t)
        self.requests += 1
        self.d["terms"][k] = {"n": n, "checked": today()}
        return n

    def check(self, prop, cfg, pair, items, model_name):
        """Keep a proposed leap only if both terms are established and rarely studied together."""
        a, c = str(prop.get("a") or "").strip(), str(prop.get("c") or "").strip()
        if not (2 < len(a) <= 40 and 2 < len(c) <= 40) or a.lower() == c.lower():
            return None, "terms missing or too long"
        if len(a.split()) > 4 or len(c.split()) > 4:
            return None, "terms are descriptions, not research terms"
        na, nc = self.term_count(a), self.term_count(c)
        floor = int(cfg.get("min_term_papers", 40))
        if na < floor or nc < floor:
            return None, f"a term is too rare to be an established literature ({a}: {na}, {c}: {nc})"
        co = oa_count(a, c)
        self.requests += 1
        if co > int(cfg.get("max_together", 5)):
            return {"status": "known", "co": co}, f"already studied together in {co} papers"
        closest = oa_papers(a, c) if co else []
        self.requests += bool(co)
        ia, ic = items[pair["a"]], items[pair["b"]]
        lid = "l-" + short_hash(pair_key(a.lower(), c.lower()), 8)
        try:
            conf = max(0.0, min(1.0, float(prop.get("confidence", 0.2))))
        except (TypeError, ValueError):
            conf = 0.2
        return {"id": lid, "a": a, "c": c, "items": [ia["id"], ic["id"]], "topics": [ia["topic"], ic["topic"]],
                "bridge": clip(str(prop.get("bridge") or ""), 400), "hypothesis": clip(str(prop.get("hypothesis") or ""), 600),
                "test": clip(str(prop.get("test") or ""), 400), "caveat": clip(str(prop.get("caveat") or ""), 400),
                "confidence": round(conf, 2), "na": na, "nc": nc, "co": co, "closest": closest,
                "proposed": today(), "checked": today(), "status": "open", "later": [], "model": model_name}, "kept"

    def watch(self, n=3, every_days=7):
        """Re-check the longest-unchecked open leaps for papers published since they were proposed."""
        due = sorted((l for l in self.d["leaps"] if l["status"] == "open" and l["checked"] <= _days_ago(every_days)), key=lambda l: l["checked"])[:n]
        changed = []
        for l in due:
            later = [p for p in oa_papers(l["a"], l["c"], n=5, since=l["proposed"]) if (p.get("date") or "") >= l["proposed"]]
            self.requests += 1
            l["checked"] = today()
            if later:
                l["later"], l["status"], l["explored"] = later, "explored", today()
                changed.append(l)
        return changed


def _days_ago(n):
    from datetime import date, timedelta
    return (date.today() - timedelta(days=n)).isoformat()
