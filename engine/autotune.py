"""Self-management without extra model calls.

Tuner   - adjusts a few thresholds from labels the engine produces anyway: how many checked pairs became links, how
          much proposed evidence the model kept, how often the strongest model reversed the fast model's triage, and
          how many searches answered questions needed. Every value is bounded and every change is logged with a reason.
Planner - measures what each kind of optional work yields per model call (reading new papers, re-reading old notes
          from full text, re-checking links, judging evidence) and divides each run's call budget accordingly.
          Runs that find little that is new spend less and bank the rest for the next full run.
"""
import math
from statistics import median

from .util import iso

EMA = 0.35  # weight of the newest run in running averages


def _ema(old, new, w=EMA):
    return new if old is None else (1 - w) * old + w * new


class Tuner:
    # name: (where the default lives, low, high)
    KNOBS = {
        "link_min_similarity": (("linking", "min_similarity", 0.30), 0.25, 0.60),
        "question_match": (("linking", "question_match", 0.35), 0.25, 0.60),
        "triage_margin": (("budget", "triage_margin", 1.0), 0.5, 2.5),
        "shortlist_mult": (("budget", "shortlist_mult", 3.0), 2.0, 4.0),
        "question_dormant_after": (("budget", "question_dormant_after", 8), 5, 12),
    }

    def __init__(self, cfg, state):
        self.cfg = cfg
        self.s = state.setdefault("tuning", {})
        self.s.setdefault("values", {})
        self.s.setdefault("history", [])
        self.s.setdefault("triage_pairs", [])
        self.enabled = (cfg.get("autotune") or {}).get("enabled", True)
        # Read the configured starting points now: apply() writes tuned values into the same config.
        self._defaults = {}
        for name, ((sec, key, dflt), _, _) in self.KNOBS.items():
            self._defaults[name] = (cfg.get(sec) or {}).get(key, dflt)

    def default(self, name):
        return self._defaults[name]

    def value(self, name):
        if not self.enabled:
            return self.default(name)
        return self.s["values"].get(name, self.default(name))

    def apply(self, cfg):
        """Write the current values into this run's config."""
        cfg["linking"]["min_similarity"] = self.value("link_min_similarity")
        cfg["linking"]["question_match"] = self.value("question_match")
        cfg["budget"]["triage_margin"] = self.value("triage_margin")
        cfg["budget"]["shortlist_mult"] = self.value("shortlist_mult")
        cfg["budget"]["question_dormant_after"] = int(self.value("question_dormant_after"))

    def _set(self, name, new, why, changes):
        _, lo, hi = self.KNOBS[name]
        old = self.value(name)
        new = round(min(hi, max(lo, new)), 3)
        if abs(new - old) < 1e-9:
            return
        self.s["values"][name] = new
        msg = f"{name} {old:g} → {new:g}: {why}"
        changes.append(msg)
        self.s["history"] = (self.s["history"] + [{"at": iso(), "knob": name, "from": old, "to": new, "why": why}])[-60:]

    def update(self, run, questions, triage_pairs):
        """Learn from this run. Returns human-readable changes."""
        changes = []
        if not self.enabled:
            return changes
        r = self.s.setdefault("rates", {})

        # Linking: aim for about a third of checked pairs becoming links. Far fewer means the model is shown pairs that
        # were never going to connect (wasted calls); far more means close pairs are being missed.
        pairs, links = run.get("link_pairs") or 0, run.get("links") or 0
        if pairs >= 6:
            r["link_accept"] = _ema(r.get("link_accept"), links / pairs)
            a, v = r["link_accept"], self.value("link_min_similarity")
            if a < 0.15:
                self._set("link_min_similarity", v + 0.02, f"only {a:.0%} of checked pairs became links", changes)
            elif a > 0.5:
                self._set("link_min_similarity", v - 0.02, f"{a:.0%} of checked pairs became links; look a little wider", changes)

        # Evidence: similarity proposes, the model decides. If it rejects most proposals, propose fewer.
        yes, no = run.get("evidence_judged_yes") or 0, run.get("evidence_judged_no") or 0
        if yes + no >= 4:
            r["evidence_accept"] = _ema(r.get("evidence_accept"), yes / (yes + no))
            a, v = r["evidence_accept"], self.value("question_match")
            if a < 0.25:
                self._set("question_match", v + 0.02, f"the model kept only {a:.0%} of proposed evidence", changes)
            elif a > 0.6:
                self._set("question_match", v - 0.02, f"the model kept {a:.0%} of proposed evidence; propose more", changes)

        # Triage: the strongest model's re-scores are free labels for the fast model.
        tp = (self.s["triage_pairs"] + [list(p) for p in triage_pairs])[-240:]
        self.s["triage_pairs"] = tp
        thr = float(self.cfg["budget"].get("triage_threshold", 6))
        recent = [p for p in tp[-60:]]
        if len(recent) >= 15:
            flips = sum((f >= thr) != (s >= thr) for f, s in recent) / len(recent)
            r["triage_flip"] = round(flips, 3)
            m = self.value("shortlist_mult")
            if flips < 0.15:
                self._set("shortlist_mult", m - 0.5, f"fast and strong models agree on {1 - flips:.0%} of the shortlist", changes)
            elif flips > 0.35:
                self._set("shortlist_mult", m + 0.5, f"the strongest model reverses {flips:.0%} of fast calls", changes)
            margin = self.value("triage_margin")
            low = [s for f, s in recent if thr - margin <= f < thr - margin + 1]
            if len(low) >= 8:
                rate = sum(s >= thr for s in low) / len(low)
                if rate >= 0.3:
                    self._set("triage_margin", margin + 0.5, f"{rate:.0%} of the lowest shortlisted band passed on re-check; look deeper", changes)
                elif rate < 0.08:
                    self._set("triage_margin", margin - 0.5, f"the lowest shortlisted band almost never passes ({rate:.0%})", changes)

        # Questions: rest a question after about 1.5x the searches answered ones typically needed.
        firsts = [q["first_evidence_search"] for q in questions if q.get("first_evidence_search")]
        if len(firsts) >= 3:
            target = math.ceil(1.5 * median(firsts))
            v = self.value("question_dormant_after")
            if target != v:
                self._set("question_dormant_after", v + (1 if target > v else -1),
                          f"questions that found evidence needed a median of {median(firsts):g} searches", changes)
        return changes

    def view(self):
        return {"values": {k: self.value(k) for k in self.KNOBS}, "defaults": {k: self.default(k) for k in self.KNOBS},
                "bounds": {k: [lo, hi] for k, (_, lo, hi) in self.KNOBS.items()}, "rates": self.s.get("rates", {}),
                "history": self.s["history"][-20:], "enabled": self.enabled}


class Planner:
    """Each optional activity has a running average of calls spent, value produced and cost per unit of work."""

    ACTS = {
        # activity: (prior value per call, prior calls per unit, unit floor, unit ceiling)
        "read": (0.30, 2.5, 2, None),   # units: new papers read (ceiling: the mode's max_new_items_per_run)
        "deepen": (0.25, 1.3, 0, 6),    # units: older notes re-read
        "relink": (0.20, 0.5, 0, 10),   # units: older discoveries re-checked for links
        "judge": (0.30, 0.1, 12, 48),   # units: question/discovery pairs judged
    }

    def __init__(self, cfg, state):
        self.cfg = cfg
        self.s = state.setdefault("planner", {})
        self.s.setdefault("acts", {})
        self.s.setdefault("bank", 0)
        self.enabled = (cfg.get("autotune") or {}).get("planner", True)

    def yield_per_call(self, act):
        a = self.s["acts"].get(act) or {}
        prior, _, _, _ = self.ACTS[act]
        # Shrink towards the prior until a few runs have been seen.
        n = a.get("n", 0)
        y = a.get("yield")
        return prior if y is None else (n * y + 2 * prior) / (n + 2)

    def unit_cost(self, act):
        a = self.s["acts"].get(act) or {}
        return a.get("cost") or self.ACTS[act][1]

    def allocate(self, budget, overhead, backlog, read_max):
        """Fund the optional work with the calls left after fixed overhead: each activity's floor first, then the best
        value per call first, each up to its backlog and ceiling. With calls to spare everything worthwhile is done;
        when calls are short, the work that has paid least per call is what waits. Returns units and calls per activity."""
        flex = max(0.0, budget - overhead)
        acts = [a for a in self.ACTS if backlog.get(a, 0) > 0]
        alloc, calls = {}, {}
        for a in acts:
            alloc[a] = min(self.ACTS[a][2], backlog[a])
            flex -= alloc[a] * self.unit_cost(a)
        for a in sorted(acts, key=lambda a: -self.yield_per_call(a)):
            hi = read_max if a == "read" else self.ACTS[a][3]
            cap = min(backlog[a], hi if hi is not None else backlog[a])
            more = max(0, min(cap - alloc[a], int(max(0.0, flex) / self.unit_cost(a))))
            alloc[a] += more
            flex -= more * self.unit_cost(a)
        for a in acts:
            calls[a] = round(alloc[a] * self.unit_cost(a), 1)
        return alloc, calls

    def record(self, act, calls, value, units):
        if calls <= 0:
            return
        a = self.s["acts"].setdefault(act, {})
        a["yield"] = round(_ema(a.get("yield"), value / calls), 4)
        if units:
            a["cost"] = round(_ema(a.get("cost"), calls / units), 3)
        a["n"] = a.get("n", 0) + 1
        a["last"] = {"calls": calls, "value": round(value, 3), "units": units}

    def record_overhead(self, calls):
        self.s["overhead"] = round(_ema(self.s.get("overhead"), calls), 1)

    def overhead(self):
        return self.s.get("overhead") or 20

    def view(self):
        return {"acts": {a: {**(self.s["acts"].get(a) or {}), "yield_now": round(self.yield_per_call(a), 4), "cost_now": self.unit_cost(a)}
                         for a in self.ACTS}, "bank": self.s.get("bank", 0), "overhead": self.overhead(), "enabled": self.enabled}
