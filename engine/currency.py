"""How current a candidate is: a small, explainable adjustment to its triage score.

The triage model judges content (novelty, substance, relevance). This module adds what a model reading a title and an
abstract cannot weigh reliably: whether the work belongs to research that is happening now.

    age      Past a grace period, points are lost as a paper ages, quickly at first and then more slowly, up to a cap.
    activity Older work earns those points back when it is still being cited now (citations in the last two years,
             from OpenAlex) or is cited well above its field (field-weighted citation impact).
    fresh    Work from the last few weeks gets a small bonus: the corpus should track what is new.
    software A software project's age counts from its creation; it earns points back while it is still being worked
             on (a push in the last few months), the way a paper does while it is still being cited.
    question Evidence for an open question is held to a softer age rule: a settled older result can be the answer.

Candidates with no date (encyclopaedia pages, some news) are left as the model scored them. Settings: currency: in
config/seeds.yaml.
"""
import math
from datetime import date

DEFAULTS = {"grace_months": 6, "age_slope": 1.3, "max_penalty": 2.5, "fresh_days": 45, "fresh_bonus": 0.5,
            "cites_credit": 1.2, "fwci_at": 2.0, "fwci_credit": 0.5, "question_factor": 0.5, "active_days": 90, "active_credit": 1.2}


def _published(x):
    p = str(x.get("published") or "")[:10]
    try:
        return date.fromisoformat(p) if len(p) == 10 else None
    except ValueError:
        pass
    y = (x.get("meta") or {}).get("year")
    try:
        return date(int(y), 7, 1) if y else None
    except (TypeError, ValueError):
        return None


def _day(s):
    try:
        return date.fromisoformat(str(s)[:10]) if s else None
    except ValueError:
        return None


def recent_citations(x, today=None):
    """Citations received this year and last, from the OpenAlex record when there is one."""
    today = today or date.today()
    a = (x.get("meta") or {}).get("authority") or {}
    return sum(int(n or 0) for y, n in (a.get("citations_by_year") or []) if y and int(y) >= today.year - 1)


def currency(x, cfg=None, today=None):
    """(points to add to the 0-10 triage score, the parts it is made of)."""
    c = {**DEFAULTS, **(cfg or {})}
    today = today or date.today()
    pub = _published(x)
    if not pub:
        return 0.0, {}
    days = max(0, (today - pub).days)
    eff = max(0.0, days / 365.25 - c["grace_months"] / 12)
    penalty = min(c["max_penalty"], c["age_slope"] * math.log2(1 + eff)) if eff else 0.0
    if x.get("question"):
        penalty *= c["question_factor"]
    rc = recent_citations(x, today)
    fwci = ((x.get("meta") or {}).get("authority") or {}).get("fwci") or 0
    pushed = _day((x.get("meta") or {}).get("pushed"))
    active = c["active_credit"] if pushed and (today - pushed).days <= c["active_days"] else 0.0
    credit = min(penalty, c["cites_credit"] * math.log10(1 + rc) + (c["fwci_credit"] if fwci >= c["fwci_at"] else 0.0) + active)
    fresh = c["fresh_bonus"] if days <= c["fresh_days"] else 0.0
    adj = round(fresh - penalty + credit, 2)
    return adj, {"days": days, "penalty": round(penalty, 2), "credit": round(credit, 2), "fresh": fresh, "recent_citations": rc}


def apply(cands, cfg=None, today=None):
    """Set each scored candidate's triage score to the model's score plus its currency adjustment (kept apart as
    triage_model and currency), so thresholds and ranking see both. Safe to call again after a re-score."""
    for x in cands:
        if x.get("triage") is None:
            continue
        if x.get("_cur_applied"):
            continue  # already adjusted, and not re-scored since (a new model score clears the mark)
        adj, parts = currency(x, cfg, today)
        x["triage_model"] = x["triage"]
        x["currency"], x["currency_parts"] = adj, parts
        x["triage"] = round(max(0.0, min(10.0, x["triage"] + adj)), 2)
        x["_cur_applied"] = True


def age_label(x, today=None):
    """'published 2026-12-10, 3 days ago' for the triage prompt, or ''."""
    pub = _published(x)
    if not pub:
        return ""
    d = max(0, ((today or date.today()) - pub).days)
    ago = "today" if d == 0 else f"{d} days ago" if d < 60 else f"{d // 30} months ago" if d < 730 else f"{d // 365} years ago"
    return f"published {pub.isoformat() if str(x.get('published') or '')[:10] == pub.isoformat() else pub.year}, {ago}"
