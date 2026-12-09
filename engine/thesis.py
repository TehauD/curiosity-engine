"""The working thesis: one idea the engine keeps revising as evidence comes in.

The site's owner gives a starting statement and its pillars (config `thesis:`). At each reflection, and weekly
otherwise, one model call reads the discoveries closest to the thesis and rewrites it: the statement, the pillars it
rests on, which discoveries support, qualify or challenge each pillar (with the specific claim that bears on it),
and what would change its mind. Every version is kept, so the history of the idea is part of the record.

The output is checked, not trusted: only discoveries the model was shown may be cited, stances come from a fixed
vocabulary, and pillar ids are kept stable so the argument map does not reshuffle between versions.
"""
import re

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
    return {"statement": re.sub(r"\s+", " ", str(res["statement"])).strip()[:900], "confidence": conf,
            "changed": str(res.get("changed") or "")[:700], "pillars": pillars,
            "would_change": lst("would_change", 5), "next": lst("next", 4)}
