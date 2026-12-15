"""The working thesis: one idea the engine keeps revising as evidence comes in.

The site's owner gives a starting statement and its pillars (config `thesis:`). At each reflection, and weekly
otherwise, one model call reads the discoveries closest to the thesis and rewrites it: the statement, the pillars it
rests on, which discoveries support, qualify or challenge each pillar (with the specific claim that bears on it),
and what would change its mind. Every version is kept, so the history of the idea is part of the record.

The output is checked, not trusted: only discoveries the model was shown may be cited, stances come from a fixed
vocabulary, and pillar ids are kept stable so the argument map does not reshuffle between versions.
"""
import re
from collections import Counter

STANCES = ("supports", "qualifies", "challenges")
STATUS = ("holding", "contested", "weak", "new")


def current(d, cfg):
    """The latest version, or the owner's seed (version 0) before the first revision."""
    if d.get("versions"):
        return d["versions"][-1]
    t = cfg or {}
    return {"version": 0, "statement": t.get("statement", ""), "confidence": None, "changed": "",
            "pillars": [{"id": f"p{i + 1}", "text": str(p), "status": "new", "evidence": []} for i, p in enumerate(t.get("pillars") or [])],
            "would_change": [], "next": []}


def describe(v):
    lines = [f"STATEMENT: {v['statement']}"]
    if v.get("confidence") is not None:
        lines.append(f"CONFIDENCE you gave last time: {v['confidence']:.2f}")
    for p in v.get("pillars", []):
        lines.append(f"PILLAR {p['id']} ({p.get('status', 'new')}): {p['text']}")
        for e in p.get("evidence", [])[:8]:
            lines.append(f"   {e['stance']} [{e['id']}]: {e.get('claim', '')}")
    for w in v.get("would_change", []):
        lines.append(f"WOULD CHANGE YOUR MIND: {w}")
    return "\n".join(lines)


def item_line(it):
    claims = "; ".join(str(c) for c in (it.get("key_claims") or [])[:2])
    ev = (it.get("evidence") or {}).get("strength", "?")
    return f"{it['id']} | {it['topic']} | {it['title']} | claims: {claims[:320]} | evidence: {ev}"


def clean(res, prev, shown, max_pillars=6, per_pillar=8):
    """Validate the model's revision against what it was shown. Returns a version dict, or None if unusable."""
    if not isinstance(res, dict) or not str(res.get("statement") or "").strip():
        return None
    old = {p["id"] for p in prev.get("pillars", [])}
    used, pillars = set(), []
    for p in (res.get("pillars") or [])[:max_pillars]:
        if not isinstance(p, dict) or not str(p.get("text") or "").strip():
            continue
        pid = str(p.get("id") or "")
        if pid not in old or pid in used:
            n = 1
            while f"p{n}" in old or f"p{n}" in used:
                n += 1
            pid = f"p{n}"
        used.add(pid)
        ev, seen = [], set()
        for e in p.get("evidence") or []:
            if not isinstance(e, dict) or e.get("id") not in shown or e.get("id") in seen:
                continue
            st = str(e.get("stance", "")).lower().strip()
            if st not in STANCES:
                continue
            seen.add(e["id"])
            ev.append({"id": e["id"], "stance": st, "claim": str(e.get("claim") or "")[:300], "note": str(e.get("note") or "")[:300]})
            if len(ev) >= per_pillar:
                break
        status = str(p.get("status", "")).lower().strip()
        pillars.append({"id": pid, "text": str(p["text"])[:240], "status": status if status in STATUS else "new", "evidence": ev})
    if not pillars:
        return None
    try:
        conf = max(0.0, min(1.0, float(res.get("confidence"))))
    except (TypeError, ValueError):
        conf = None
    lst = lambda k, n: [str(x)[:300] for x in (res.get(k) or []) if str(x).strip()][:n]
    return {"statement": whole_sentences(re.sub(r"\s+", " ", str(res["statement"])).strip(), 700), "confidence": conf,
            "changed": str(res.get("changed") or "")[:700], "pillars": pillars,
            "would_change": lst("would_change", 5), "next": lst("next", 4)}


def whole_sentences(s, n):
    """At most n characters, ending on a sentence boundary: never a word cut in half."""
    if len(s) <= n:
        return s
    cut = s[:n]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "), cut.rfind("; "))
    if end > n // 3:
        return cut[:end + 1].rstrip(";") + ("" if cut[end] in ".?!" else ".")
    return cut[:cut.rfind(" ")].rstrip(",;:") + "…"


RANK = {"weak": 0, "contested": 1, "new": 2, "holding": 3}


def pick_target(v, past):
    """The pillar to test next: the least-tested first, and among those the weakest, then the one with fewest challenges."""
    tried = Counter(q.get("challenge") for q in past)
    pills = v.get("pillars") or []
    if not pills:
        return None
    return min(pills, key=lambda p: (tried[p["id"]], RANK.get(p.get("status"), 2),
                                     sum(e["stance"] == "challenges" for e in p.get("evidence", []))))


def clean_challenge(res, pillar):
    """A usable challenge question and its queries, or a plain fallback built from the pillar itself."""
    res = res if isinstance(res, dict) else {}
    text = re.sub(r"\s+", " ", str(res.get("question") or "")).strip()[:300]
    queries = []
    for x in res.get("queries") or []:
        w = str(x).split()
        if 2 <= len(w):
            queries.append(" ".join(w[:6]))
    if not text or not queries:
        claim = pillar["text"].rstrip(".")
        text = f"What evidence contradicts or limits the claim that {claim[0].lower() + claim[1:]}?"
        words = [t for t in re.split(r"[^\w\-]+", claim) if len(t) > 3]
        core = " ".join(sorted(words, key=len, reverse=True)[:3])
        queries = [f"{core} null result", f"{core} failed replication", f"{core} critique"]
    why = str(res.get("why") or "Searched for evidence against this pillar, so the thesis is tested and not only confirmed.")[:300]
    return text, why, queries[:3]
