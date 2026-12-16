"""Investigations: an open question turned into competing hypotheses, each with what it predicts, the evidence that
bears on it, and experiments that would tell the hypotheses apart.

One model family frames the hypotheses and says how each piece of evidence bears on each. A model of another family,
shown the same hypotheses and evidence but not the first family's reading, says the same. A reading counts only where
both families agree it is for or against; the rest is shown as contested. Support for a hypothesis is the share of
the counted evidence bearing on it that supports it, with a 95% Wilson interval. One hypothesis leads only when the
lower end of its interval is above the upper end of every rival's. Evidence items are not independent experiments and
are not weighted by quality, so this is a tally that shows how a question is moving, not a probability.

Standard library only: the site build imports it, so the engine and the pages apply one rule.
"""
import re

from . import linkcheck as LC

BEARS = ("for", "against", "neutral")
HID = re.compile(r"^h(\d{1,2})$")


def _s(x, n):
    return re.sub(r"\s+", " ", str(x or "")).strip()[:n]


def live(inv):
    """The hypotheses still in play (a reframing can retire one; it is kept for the record)."""
    return [h for h in (inv or {}).get("hypotheses") or [] if not h.get("retired")]


def clean_frame(res, evidence, prev, when):
    """Validate a framing from the model against the question's evidence and the previous framing. Hypotheses keep
    their ids across framings (so their support can be followed over time); a new one gets the next free id, and one
    the model no longer lists is retired, not deleted. Returns (hypotheses, weighs, experiments, summary)."""
    res = res if isinstance(res, dict) else {}
    old = {h["id"]: h for h in (prev or {}).get("hypotheses") or []}
    nxt = max([int(HID.match(k).group(1)) for k in old if HID.match(k)] + [0]) + 1
    hyps, seen, remap = [], set(), {}
    for h in (res.get("hypotheses") or [])[:4]:
        if not isinstance(h, dict) or not _s(h.get("text"), 400):
            continue
        said = str(h.get("id") or "").strip().lower()
        hid = said
        if hid not in old or hid in seen:  # only an earlier hypothesis keeps its id; a new one takes the next free id
            hid = f"h{nxt}"
            nxt += 1
        if said and said not in remap:
            remap[said] = hid  # the model's own label, so its readings and experiments land on the right hypothesis
        seen.add(hid)
        hyps.append({"id": hid, "text": _s(h.get("text"), 400), "predicts": _s(h.get("predicts"), 400),
                     "since": (old.get(hid) or {}).get("since") or when})
    if len(hyps) < 2:
        return None
    for hid, h in old.items():
        if hid not in seen:
            hyps.append({**h, "retired": h.get("retired") or when})
    ids = {h["id"] for h in hyps if not h.get("retired")}
    res = {**res, "weighs": [{**w, "h": remap.get(str(w.get("h") or "").strip().lower(), "")} for w in res.get("weighs") or [] if isinstance(w, dict)],
           "experiments": [{**x, "expect": {remap.get(str(k).strip().lower(), ""): v for k, v in x["expect"].items()}}
                           if isinstance(x, dict) and isinstance(x.get("expect"), dict) else x for x in res.get("experiments") or []]}
    weighs = [{**w, "second": None} for w in clean_weighs(res, ids, evidence)]
    exps = []
    for x in (res.get("experiments") or [])[:3]:
        if not isinstance(x, dict) or not _s(x.get("text"), 500):
            continue
        exp = {k: _s(v, 300) for k, v in (x.get("expect") or {}).items() if str(k).lower() in ids and _s(v, 300)} if isinstance(x.get("expect"), dict) else {}
        exp = {str(k).lower(): v for k, v in exp.items()}
        if len(set(exp.values())) >= 2:  # it must tell at least two hypotheses apart, or it is not an experiment for this
            exps.append({"text": _s(x["text"], 500), "measure": _s(x.get("measure"), 300), "expect": exp})
    return hyps, weighs, exps, _s(res.get("summary"), 600)


def clean_weighs(res, hyp_ids, evidence):
    """[{e, h, bears, why}] from a reply, one per (evidence, hypothesis) pair, keeping the first valid answer."""
    out, seen = [], set()
    for w in (res or {}).get("weighs") or []:
        if not isinstance(w, dict):
            continue
        e, h, b = str(w.get("e") or "").strip(), str(w.get("h") or "").strip().lower(), str(w.get("bears") or "").strip().lower()
        if e in evidence and h in hyp_ids and b in BEARS and (e, h) not in seen:
            seen.add((e, h))
            out.append({"e": e, "h": h, "bears": b, "why": _s(w.get("why"), 300)})
    return out


def merge_second(inv, second, model):
    """Put the second family's blind reading on each of the first family's: neutral where it said nothing."""
    got = {(w["e"], w["h"]): w["bears"] for w in second}
    for w in inv.get("weighs") or []:
        w["second"] = got.get((w["e"], w["h"]), "neutral")
    inv["second_model"] = model


def counted(w):
    """A reading counts when both families read the evidence the same way, for or against."""
    return w.get("bears") in ("for", "against") and w.get("second") == w.get("bears")


def contested(w):
    """Checked, and the families do not agree, where at least one read it as for or against."""
    return (w.get("second") is not None and not counted(w)
            and (w.get("bears") in ("for", "against") or w.get("second") in ("for", "against")))


def tally(inv):
    """{hypothesis id: (for, against)} over counted readings."""
    t = {h["id"]: [0, 0] for h in live(inv)}
    for w in (inv or {}).get("weighs") or []:
        if w["h"] in t and counted(w):
            t[w["h"]][0 if w["bears"] == "for" else 1] += 1
    return {k: tuple(v) for k, v in t.items()}


def support(inv):
    """{hypothesis id: {for, against, n, share, lo, hi}}: the share of counted evidence bearing on it that supports it,
    with its 95% Wilson interval (lo, hi are None when no counted evidence bears on it)."""
    out = {}
    for hid, (k, m) in tally(inv).items():
        n = k + m
        lo_hi = LC.wilson(k, n)
        out[hid] = {"for": k, "against": m, "n": n, "share": (k / n) if n else None,
                    "lo": lo_hi[0] if lo_hi else None, "hi": lo_hi[1] if lo_hi else None}
    return out


def standing(inv):
    """(state, hypothesis id or None): "leads" when one hypothesis's interval lies wholly above every rival's,
    "undecided" when the evidence does not yet separate them, "unchecked" before the second family has read it."""
    if not inv or not inv.get("checked"):
        return "unchecked", None
    s = support(inv)
    rated = {h: v for h, v in s.items() if v["n"]}
    if not rated:
        return "undecided", None
    best = max(rated, key=lambda h: (rated[h]["lo"], rated[h]["n"]))
    rivals = [v["hi"] if v["n"] else 1.0 for h, v in s.items() if h != best]  # a rival with no evidence is not ruled out
    return ("leads", best) if rivals and all(rated[best]["lo"] > r for r in rivals) else ("undecided", None)


def snapshot(inv, when):
    """One point of the investigation's history: how many pieces of evidence, and each hypothesis's tally."""
    return {"at": when, "v": inv.get("v", 1), "n": len(inv.get("evidence_seen") or []), "s": {h: list(v) for h, v in tally(inv).items()}}


def needs(q, min_evidence=2):
    """What a question's investigation needs this run: "frame" (none yet, or the evidence changed), "check" (framed,
    not yet read by the second family), or None."""
    if q.get("status") not in ("open", "explored", "answered") or len(q.get("evidence") or []) < min_evidence:
        return None
    inv = q.get("investigation")
    if not inv or sorted(inv.get("evidence_seen") or []) != sorted(q.get("evidence") or []):
        return "frame"
    return None if inv.get("checked") else "check"
