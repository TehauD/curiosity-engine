"""What the engine learns about its own judgment.

The language models are frozen (the free API can't be fine-tuned), so learning
happens around them, in four honest, measurable ways:

  1. value   - every discovery earns a reward from what happened *after* it was
               added: did it gain links, bridge topics, serve as evidence, help
               answer a question, and was it genuinely new?
  2. bandit  - Thompson sampling over search queries. Queries whose discoveries
               earn value get searched more; weak ones rest; reflection invents
               new ones. (A multi-armed bandit: the simplest form of RL.)
  3. taste   - a small logistic-regression model on candidate embeddings that
               predicts "will this end up mattering?", scored on a time-based
               holdout and compared against the LLM's own triage scores.
  4. predictions - reflections make dated, confidence-weighted predictions about
               what the engine will find; later runs grade them (calibration).

Plus an atlas: a stable 2D semantic map of the corpus, used for the time-lapse.
"""
import hashlib
import math
import os
import random
from collections import defaultdict
from datetime import datetime, timedelta

import numpy as np

from .util import clip, iso, now, read_json, short_hash, today, vec_decode, write_json
from . import linkcheck as LC

DEFAULTS = {
    "reward_weights": {"links": 0.20, "bridge": 0.10, "evidence": 0.10, "answer": 0.10, "prediction": 0.05, "novelty": 0.15, "uptake": 0.30},
    "maturity_days": 5,          # an item's value is judged after this long
    "matters_threshold": 0.45,   # value at/above which an item "mattered"
    "exploit_slots": 1,          # extra searches given to the best arm overall
    "min_train": 30,
    "rest_after_pulls": 12,
}


def parse(ts):
    return datetime.fromisoformat(ts)


def auc(scores, labels):
    """Area under the ROC curve via ranks (ties averaged). None if undefined."""
    s, y = np.asarray(scores, float), np.asarray(labels, int)
    pos, neg = y.sum(), len(y) - y.sum()
    if pos == 0 or neg == 0:
        return None
    order = s.argsort(kind="mergesort")
    ranks = np.empty(len(s))
    sorted_s = s[order]
    i = 0
    while i < len(s):
        j = i
        while j + 1 < len(s) and sorted_s[j + 1] == sorted_s[i]:
            j += 1
        ranks[order[i : j + 1]] = (i + j) / 2 + 1
        i = j + 1
    return float((ranks[y == 1].sum() - pos * (pos + 1) / 2) / (pos * neg))


def logistic_fit(X, y, l2=1.0, iters=400, lr=0.5):
    n, d = X.shape
    w, b = np.zeros(d), 0.0
    pw = (len(y) - y.sum()) / max(1, y.sum())  # balance classes
    sw = np.where(y == 1, pw, 1.0)
    sw = sw / sw.mean()
    for _ in range(iters):
        p = 1 / (1 + np.exp(-(X @ w + b)))
        g = (p - y) * sw
        w -= lr * (X.T @ g / n + l2 * w / n)
        b -= lr * g.mean()
    return w, b


class Learner:
    def __init__(self, cfg, corpus):
        self.cfg = {**DEFAULTS, **(cfg.get("learning") or {})}
        self.topics = {t["id"]: t for t in cfg["topics"]}
        self.c = corpus
        self.dir = os.path.join(corpus.root, "learn")
        self.bandit = read_json(self._p("bandit.json"), {"arms": {}, "picks": []})
        self.taste = read_json(self._p("taste.json"), {"history": []})
        self.predictions = read_json(self._p("predictions.json"), [])
        self.history = read_json(self._p("history.json"), [])
        self.values, self.compare = {}, {}
        self._sync_seed_arms(cfg)

    def _p(self, name):
        return os.path.join(self.dir, name)

    # ── 1. value of each discovery ─────────────────────────────
    def compute_values(self):
        """A discovery's value is what it did for understanding: substantive links (a contradiction counts most,
        an analogy only across fields), judged evidence for open questions, being cited in an answer or in grading
        a prediction, genuine novelty, and how the wider research community has taken it up (so the engine's own
        questions are not the only judge of what mattered). Topic overlap alone earns nothing."""
        W = {"prediction": 0.0, "uptake": 0.0, **self.cfg["reward_weights"]}
        evidence, answered, predicted = set(), set(), set()
        for q in self.c.questions:
            evidence.update(q.get("evidence", []))
            a = q.get("answer") or {}
            answered.update(a.get("cited") or a.get("evidence", []))
        for p in self.predictions:
            if p.get("status") in ("hit", "miss"):
                predicted.update(p.get("evidence") or [])
        vals = {}
        for it in self.c.items.values():
            vals[it["id"]] = round(W["links"] * self.link_score(it) + W["bridge"] * self.bridges(it)
                                   + W["evidence"] * (it["id"] in evidence) + W["answer"] * (it["id"] in answered)
                                   + W["prediction"] * (it["id"] in predicted) + W["uptake"] * self.uptake(it)
                                   + W["novelty"] * (min(1.0, it["novelty"] / 0.5) if it.get("novelty") is not None else 0.5), 3)
        self.values = vals
        self.compare = self.compare_values(evidence, answered, predicted)
        return vals

    # ── 1b. the same discoveries under other weightings: measured, never used ──
    @staticmethod
    def verified(it):
        """0-1: how far a discovery's key claims are checked against its source: the share traced word for word; 0 if a
        supporting quote is not in the source or it was retracted, and halved if a number in it is not in the source."""
        if (it.get("authority") or {}).get("retracted") or it.get("retracted"):
            return 0.0
        n, cs = len(it.get("key_claims") or []), it.get("claim_support") or {}
        xs = (cs.get("items") or []) if cs.get("against") else []
        if not n or not xs:
            return 0.0
        if any(x.get("quote") and not x.get("found") for x in xs):
            return 0.0
        v = sum(1 for x in xs[:n] if x.get("found")) / n
        c = it.get("claim_check") or {}
        return v * 0.5 if c.get("against") and c.get("numbers", 0) > c.get("found", 0) else v

    @staticmethod
    def _ranks(xs):
        order = np.argsort(np.asarray(xs, dtype=float), kind="stable")
        r = np.empty(len(xs))
        r[order] = np.arange(len(xs))
        return r

    def _agree(self, a, b):
        """Spearman's rank correlation, and the share of the top tenth by one that is in the top tenth by the other."""
        if len(a) < 3:
            return {"spearman": None, "top_overlap": None}
        ra, rb = self._ranks(a), self._ranks(b)
        rho = float(np.corrcoef(ra, rb)[0, 1]) if ra.std() and rb.std() else None
        k = max(1, len(a) // 10)
        ta, tb = set(np.argsort(-np.asarray(a))[:k]), set(np.argsort(-np.asarray(b))[:k])
        return {"spearman": round(rho, 3) if rho is not None else None, "top_overlap": round(len(ta & tb) / k, 3)}

    def compare_values(self, evidence, answered, predicted):
        """The discoveries old enough to judge, scored three ways: the production weights (the only ones the engine
        acts on), the weights before the last change (reward_weights_previous), and a discovery-quality hypothesis
        whose integrity gate keeps novelty and uptake from making up for claims that are unchecked or failed
        (shadow_quality). Saved with how far each agrees with production, so a change of weights is judged by what it
        does to the ranking."""
        items = [it for it in self.c.items.values() if self.mature(it)]
        if not items:
            return {}
        th = self.cfg["matters_threshold"]
        comp = []
        for it in items:
            comp.append({"links": self.link_score(it), "bridge": float(self.bridges(it)), "evidence": float(it["id"] in evidence),
                         "answer": float(it["id"] in answered), "prediction": float(it["id"] in predicted), "uptake": self.uptake(it),
                         "novelty": min(1.0, it["novelty"] / 0.5) if it.get("novelty") is not None else 0.5, "verified": self.verified(it)})
        prod = [self.values.get(it["id"], 0.0) for it in items]
        out = {"at": iso(), "n": len(items), "threshold": th, "acts_on": "production",
               "production": {"weights": dict(self.cfg["reward_weights"]), "mattered": round(sum(v >= th for v in prod) / len(prod), 3)}}
        prev = self.cfg.get("reward_weights_previous")
        if prev:
            pv = [sum(w * c.get(k, 0.0) for k, w in prev.items()) for c in comp]
            out["previous"] = {"weights": dict(prev), "mattered": round(sum(v >= th for v in pv) / len(pv), 3), **self._agree(prod, pv)}
        sq = self.cfg.get("shadow_quality") or {}
        if sq.get("weights"):
            W, g = sq["weights"], sq.get("gate") or {}
            lo, cap = float(g.get("min_verified", 0.5)), float(g.get("cap", 0.4))
            qv, gated = [], 0
            for c in comp:
                parts = {"verification": c["verified"], "progress": (c["evidence"] + c["answer"]) / 2,
                         "corroboration": (c["links"] + c["uptake"]) / 2, "cross": c["bridge"], "novelty": c["novelty"], "prediction": c["prediction"]}
                q = sum(w * parts.get(k, 0.0) for k, w in W.items())
                if c["verified"] < lo and q > cap:
                    q, gated = cap, gated + 1
                qv.append(q)
            out["shadow_quality"] = {"weights": dict(W), "gate": {"min_verified": lo, "cap": cap}, "gated": gated,
                                     "verified_share": round(sum(c["verified"] >= lo for c in comp) / len(comp), 3),
                                     "mattered": round(sum(v >= th for v in qv) / len(qv), 3), **self._agree(prod, qv)}
        return out

    @staticmethod
    def uptake(it, on=None):
        """0-1: how the research community has taken the work up, against work of its own field and year: OpenAlex's
        citation percentile, plus a little for each influential citation (Semantic Scholar); for a project, model or
        dataset, its stars or likes on a log scale (1,000 saturate). Work under a year old has had no time to be cited,
        so it never scores below neutral (0.5); a retracted paper scores 0."""
        a = it.get("authority") or {}
        if a.get("retracted") or it.get("retracted"):
            return 0.0
        b = it.get("biblio") or {}
        n = b.get("stars") if b.get("stars") is not None else b.get("likes")
        try:
            age = ((on or now()) - datetime.fromisoformat(str(it.get("published"))[:10] + "T00:00:00+00:00")).days
        except ValueError:
            age = 0
        if n is not None:
            sig = math.log10(1 + max(0, int(n))) / 3
        elif a.get("percentile") is not None:
            sig = float(a["percentile"]) + 0.1 * min(int((it.get("cited") or {}).get("influential") or 0), 3)
        elif a.get("cited_by") is not None and age >= 365:
            sig = math.log1p(int(a["cited_by"]) / (age / 365)) / math.log1p(20)  # 20 citations a year saturate
        else:
            return 0.5
        sig = max(0.0, min(1.0, sig))
        return max(0.5, sig) if age < 365 else sig

    REL_W = {"contradicts": 1.0, "extends": 0.8, "applies": 0.7, "supports": 0.5, "analogy": 0.7}

    def link_score(self, it):
        """0-1: substantive links, weighted by kind; 2.0 of weight (e.g. two contradictions) saturates it."""
        tot = 0.0
        for l in LC.confirmed(it):
            o = self.c.items.get(l["id"])
            if not o:
                continue
            w = self.REL_W.get(l.get("relation"), 0.0)
            if l.get("relation") == "analogy" and o.get("topic") == it.get("topic"):
                w = 0.2
            tot += w
        return min(tot, 2.0) / 2.0

    def bridges(self, it):
        return any(self.REL_W.get(l.get("relation"), 0) and (self.c.items.get(l["id"]) or {}).get("topic") not in (None, it.get("topic"))
                   for l in LC.confirmed(it))

    def mature(self, it):
        return (now() - parse(it["added"])).total_seconds() >= self.cfg["maturity_days"] * 86400

    # ── 2. bandit over search queries ──────────────────────────
    @staticmethod
    def arm_key(topic, query):
        return f"{topic}|{query.strip().lower()}"

    def _sync_seed_arms(self, cfg):
        arms = self.bandit["arms"]
        for t in cfg["topics"]:
            for q in t.get("queries") or [t["name"]]:
                k = self.arm_key(t["id"], q)
                arms.setdefault(k, {"topic": t["id"], "query": q, "origin": "seed", "pulls": 0, "added": iso(), "status": "active"})
        # Seed queries taken out of a topic's config (or moved to another topic) stop being chosen.
        seeds = {self.arm_key(t["id"], q) for t in cfg["topics"] for q in t.get("queries") or [t["name"]]}
        for k, a in arms.items():
            if a.get("origin") == "seed" and k not in seeds and a.get("status") in ("active", "resting"):
                a["status"], a["retired"] = "retired", iso()
        # Arms of topics removed from the config stop being chosen.
        for a in arms.values():
            if a["topic"] not in self.topics:
                a["status"] = "orphaned"

    def arm_stats(self):
        """Sum of value earned by each arm's discoveries."""
        S = defaultdict(float)
        for it in self.c.items.values():
            fv = it.get("found_via") or {}
            if fv.get("question") or not fv.get("query"):
                continue
            S[it.get("arm") or self.arm_key(it["topic"], fv["query"])] += self.values.get(it["id"], 0)
        return S

    def posterior(self, arm, S):
        P = max(arm["pulls"], 0)
        s = min(S, P)  # each pull is worth at most 1
        return 1 + s, 1 + P - s

    def choose(self, rng=None):
        """Pick one query per topic (Thompson sampling) plus exploit slot(s)."""
        rng = rng or random.Random()
        S = self.arm_stats()
        by_topic = defaultdict(list)
        for k, a in self.bandit["arms"].items():
            if a["status"] in ("active", "resting") and a["topic"] in self.topics:
                by_topic[a["topic"]].append((k, a))
        picks, draws = [], []
        for topic, arms in by_topic.items():
            best = None
            for k, a in arms:
                if a["status"] == "resting" and rng.random() > 0.1:
                    continue  # resting arms are re-tried only occasionally
                al, be = self.posterior(a, S.get(k, 0))
                d = rng.betavariate(al, be)
                draws.append((d, k))
                if best is None or d > best[0]:
                    best = (d, k)
            if best:
                picks.append(best[1])
        for d, k in sorted(draws, reverse=True):
            if len(picks) >= len(by_topic) + self.cfg["exploit_slots"]:
                break
            if k not in picks:
                picks.append(k)
        self.bandit["picks"].append({"at": iso(), "arms": picks})
        self.bandit["picks"] = self.bandit["picks"][-1500:]
        return [{"q": self.bandit["arms"][k]["query"], "topic": self.bandit["arms"][k]["topic"], "arm": k} for k in picks]

    def record_pulls(self, arm_keys):
        for k in arm_keys:
            a = self.bandit["arms"].get(k)
            if a:
                a["pulls"] += 1
                a["last_pulled"] = iso()

    def propose(self, proposals, source):
        """New queries invented by reflection become arms with an optimistic start."""
        added = []
        for topic, qs in (proposals or {}).items():
            if topic not in self.topics:
                continue
            for q in (qs or [])[:2]:
                q = str(q).strip()
                k = self.arm_key(topic, q)
                if q and 2 <= len(q.split()) <= 8 and k not in self.bandit["arms"]:
                    self.bandit["arms"][k] = {"topic": topic, "query": q, "origin": "learned", "source": source,
                                              "pulls": 0, "added": iso(), "status": "active"}
                    added.append(k)
        return added

    def update_arm_status(self):
        S = self.arm_stats()
        by_topic = defaultdict(list)
        for k, a in self.bandit["arms"].items():
            if a["status"] in ("active", "resting"):
                al, be = self.posterior(a, S.get(k, 0))
                a["value"] = round(al / (al + be), 3)
                a["earned"] = round(S.get(k, 0), 2)
                by_topic[a["topic"]].append(a)
        for arms in by_topic.values():
            best = max(a["value"] for a in arms)
            for a in arms:
                weak = a["pulls"] >= self.cfg["rest_after_pulls"] and a["value"] < 0.5 * best
                a["status"] = "resting" if weak else "active"
            if all(a["status"] == "resting" for a in arms):  # never silence a whole topic
                max(arms, key=lambda a: a["value"])["status"] = "active"

    # ── 3. taste: a learned "will this matter?" model ──────────
    def dataset(self, model):
        rows = [it for it in self.c.items.values() if it.get("cvec") and it.get("embed_model") == model and self.mature(it)]
        rows.sort(key=lambda it: it["added"])
        if not rows:
            return rows, None, None
        X = np.vstack([vec_decode(it["cvec"]) for it in rows])
        y = np.array([self.values.get(it["id"], 0) >= self.cfg["matters_threshold"] for it in rows], dtype=float)
        return rows, X, y

    def train_taste(self, model):
        rows, X, y = self.dataset(model)
        n = len(rows)
        rec = {"at": iso(), "n": n, "base_rate": round(float(y.mean()), 3) if n else None, "auc": None, "triage_auc": None}
        if n >= self.cfg["min_train"] and 5 <= y.sum() <= n - 5:
            cut = int(n * 0.75)
            w, b = logistic_fit(X[:cut], y[:cut])
            p_test = 1 / (1 + np.exp(-(X[cut:] @ w + b)))
            rec["auc"] = auc(p_test, y[cut:])
            tri = [rows[i].get("triage_score") or 0 for i in range(cut, n)]
            rec["triage_auc"] = auc(tri, y[cut:])
            rec["n_test"] = n - cut
            w, b = logistic_fit(X, y)  # deploy on everything
            self.taste.update({"w": [round(float(v), 5) for v in w], "b": float(b), "model": model,
                               "auc": rec["auc"], "triage_auc": rec["triage_auc"], "n": n, "trained": iso()})
        self.taste["history"] = (self.taste.get("history") or [])[-2000:] + [rec]
        return rec

    def taste_weight(self):
        a = self.taste.get("auc")
        if a is None or not self.taste.get("w"):
            return 0.0
        return float(max(0.0, min(0.5, (a - 0.55) * 2.5)))

    def taste_predict(self, cvecs, model):
        if not self.taste.get("w") or self.taste.get("model") != model or not cvecs:
            return None
        w = np.asarray(self.taste["w"])
        X = np.vstack([np.asarray(v, dtype=np.float32) / (np.linalg.norm(v) or 1) for v in cvecs])
        if X.shape[1] != len(w):
            return None
        return 1 / (1 + np.exp(-(X @ w + self.taste["b"])))

    # ── 4. predictions ─────────────────────────────────────────
    def add_predictions(self, preds, source, adjust=None):
        """Store predictions. A paper prediction carries `resolves_if` and `queries`; a count prediction arrives with
        its windows and baseline already measured (`extra`, `due`). `adjust` maps a stated confidence to a calibrated one."""
        added = []
        for p in (preds or [])[:3]:
            if not isinstance(p, dict) or not p.get("claim"):
                continue
            try:
                conf = float(p.get("confidence", 0.5))
                days = int(p.get("days", 14))
            except (TypeError, ValueError):
                continue
            conf, days = min(0.99, max(0.01, conf)), min(60, max(5, days))
            pid = "p-" + short_hash(str(p["claim"]).lower(), 8)
            if any(x["id"] == pid for x in self.predictions):
                continue
            rec = {"id": pid, "claim": str(p["claim"]).strip(), "confidence": round(conf, 2),
                   "made": iso(), "due": p.get("due") or iso(now() + timedelta(days=days)), "source": source, "status": "pending"}
            if p.get("extra"):
                rec.update(p["extra"])
            else:
                rec["kind"] = "paper"
                rec["resolves_if"] = clip(str(p.get("resolves_if") or ""), 400)
                rec["queries"] = [" ".join(str(q).split()[:5]) for q in p.get("queries") or [] if str(q).strip()][:3]
            if adjust:
                a = adjust(conf)
                if a is not None:
                    rec["adjusted"] = a
            self.predictions.append(rec)
            added.append(pid)
        return added

    def due(self, limit=3):
        return [p for p in self.predictions if p["status"] == "pending" and parse(p["due"]) <= now()][:limit]

    # ── atlas: a stable 2D map of meaning ──────────────────────
    def atlas(self, model, k=8, iters=160, seed=7):
        ids = [it["id"] for it in sorted(self.c.items.values(), key=lambda it: it["added"])
               if it.get("vec") and it.get("embed_model") == model]
        prev = read_json(self._p("atlas.json"), {}) or {}
        old = prev.get("pos", {}) if prev.get("model") == model else {}
        old = {i: p for i, p in old.items() if i not in (prev.get("approx") or {})}  # a guessed place is no warm start
        if len(ids) < 3:
            return
        n = len(ids)
        V = np.vstack([vec_decode(self.c.items[i]["vec"]) for i in ids]).astype(np.float32)
        kk = min(k, n - 1)
        nbr = np.zeros((n, kk), dtype=np.int64)
        for s in range(0, n, 1000):  # chunked kNN keeps memory flat
            sims = V[s : s + 1000] @ V.T
            for r in range(sims.shape[0]):
                sims[r, s + r] = -9
            nbr[s : s + 1000] = np.argpartition(-sims, kk, axis=1)[:, :kk]
        rng = np.random.default_rng(seed)
        src = np.repeat(np.arange(n), kk)
        dst = nbr.reshape(-1)
        Vc = V - V.mean(0)
        _, _, vt = np.linalg.svd(Vc, full_matrices=False)
        P_pca = Vc @ vt[:2].T

        def relax(P, mobility):
            for t in range(iters):
                lr = 0.05 * (1 - t / iters) + 0.005
                F = np.zeros_like(P)
                d = P[dst] - P[src]
                np.add.at(F, src, d * 0.5)                     # pull toward neighbours
                neg = rng.integers(0, n, size=(n, 8))          # push from random others
                dn = P[:, None, :] - P[neg]
                dist2 = (dn ** 2).sum(-1, keepdims=True) + 1e-3
                F += (dn * (0.01 / dist2)).sum(1)
                P += lr * mobility * np.clip(F, -0.2, 0.2)
            return P

        def kept(P):
            """Share of each point's true nearest neighbours that are also nearest on the map."""
            idx = rng.choice(n, size=min(n, 400), replace=False)
            D = ((P[idx, None] - P[None]) ** 2).sum(-1)
            D[np.arange(len(idx)), idx] = 1e9
            near = np.argpartition(D, kk, axis=1)[:, :kk]
            return float(np.mean([len(set(near[r]) & set(nbr[i])) / kk for r, i in enumerate(idx)]))

        def flat(P):
            s = P.std(0)
            return s.min() / (s.max() or 1) < 0.3

        cold = lambda: relax(P_pca / (np.abs(P_pca).max() or 1), np.ones((n, 1)))
        if old:
            P = np.zeros((n, 2))
            known = np.array([i in old for i in ids])
            for j, i in enumerate(ids):
                if known[j]:
                    P[j] = old[i]
            for j in np.where(~known)[0]:  # newcomers start beside their known neighbours
                kn = [m for m in nbr[j] if known[m]]
                P[j] = P[kn].mean(0) + rng.normal(0, 0.02, 2) if kn else rng.normal(0, 0.3, 2)
            P = relax(P, np.where(known, 0.15, 1.0)[:, None])
            # Warm starts keep the map stable between runs, but they can drift into a near-line that
            # keeps fewer true neighbours than plain PCA; when that happens, start again from scratch.
            if flat(P) or kept(P) < kept(P_pca):
                print("atlas: warm layout degraded; rebuilding from scratch")
                P = cold()
        else:
            P = cold()
        P = P - P.mean(0)   # the forces are blind to where the whole sits; keep it at the origin so it does not drift
        # How faithful the flat map is, for readers to judge it by: the share of each discovery's k nearest neighbours in
        # meaning that are also nearest on the map, beside what plain PCA keeps and what chance would.
        pos = {i: [round(float(x), 4), round(float(y), 4)] for i, (x, y) in zip(ids, P)}
        # Discoveries with no vector (read while no embedding model answered) sit beside the discoveries they have
        # confirmed links to, or else those they share most words with, a little apart, and are named as placed so.
        # "kept" above measures the map of meaning alone.
        from .analyze import anchors
        approx = {}
        spread = float(np.median(np.abs(P - P.mean(0)))) or 0.05
        for iid, (how, near) in anchors(self.c, ids).items():
            c = np.mean([pos[i] for i in near], axis=0)
            h = int(hashlib.blake2b(iid.encode(), digest_size=4).hexdigest(), 16)
            ang = (h % 3600) / 3600 * 2 * math.pi
            r = spread * (0.08 + 0.12 * ((h >> 12) % 100) / 100)
            pos[iid] = [round(float(c[0] + r * math.cos(ang)), 4), round(float(c[1] + r * math.sin(ang)), 4)]
            approx[iid] = how
        write_json(self._p("atlas.json"), {"model": model, "updated": iso(), "k": kk,
                                           "kept": round(kept(P), 3), "kept_pca": round(kept(P_pca), 3), "chance": round(kk / max(1, n - 1), 3),
                                           "pos": pos, "approx": approx})

    # ── per-run snapshot for the observatory ───────────────────
    def snapshot(self, run, picks):
        items = self.c.items
        links = sum(1 for it in items.values() for l in LC.confirmed(it) if not l.get("back"))
        cross = sum(1 for it in items.values() for l in LC.confirmed(it)
                    if not l.get("back") and l["id"] in items and items[l["id"]]["topic"] != it["topic"])
        # Largest connected component share (union-find).
        parent = {i: i for i in items}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        for it in items.values():
            for l in LC.confirmed(it):
                if l["id"] in parent:
                    parent[find(it["id"])] = find(l["id"])
        comp = defaultdict(int)
        for i in items:
            comp[find(i)] += 1
        topic_slots = defaultdict(int)
        for k in picks:
            topic_slots[k.split("|")[0]] += 1
        mature = [v for i, v in self.values.items() if i in items and self.mature(items[i])]
        graded = [p for p in self.predictions if p["status"] in ("hit", "miss")]
        snap = {
            "at": iso(), "items": len(items), "links": links,
            "cross_share": round(cross / links, 3) if links else 0,
            "giant_share": round(max(comp.values()) / len(items), 3) if items else 0,
            "answered": sum(1 for q in self.c.questions if q["status"] in ("answered", "explored")),
            "open": sum(1 for q in self.c.questions if q["status"] == "open"),
            "slots": dict(topic_slots), "added": run.get("added", 0), "calls": run.get("calls", 0),
            "taste_auc": self.taste.get("auc"), "triage_auc": self.taste.get("triage_auc"),
            "taste_weight": round(self.taste_weight(), 3),
            "mean_value": round(float(np.mean(mature)), 3) if mature else None,
            "brier": round(float(np.mean([(p["confidence"] - (p["status"] == "hit")) ** 2 for p in graded])), 3) if graded else None,
        }
        self.history.append(snap)
        return snap

    def save(self):
        write_json(self._p("bandit.json"), self.bandit)
        write_json(self._p("taste.json"), self.taste)
        write_json(self._p("predictions.json"), self.predictions)
        write_json(self._p("history.json"), self.history[-5000:])
        write_json(self._p("values.json"), self.values)
        if getattr(self, "compare", None):
            write_json(self._p("values_compare.json"), self.compare)
