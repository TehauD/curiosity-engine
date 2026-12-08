"""The search policy: which query to run next, learned by reinforcement.

The engine's actions are search queries; the environment is the open web plus the corpus; the reward is what a
query's discoveries turn out to be worth. Rewards are sparse, delayed (a discovery's value settles over days) and
there are only a few dozen decisions a day, so the methods are chosen for that regime:

  * Contextual bandit (linear Thompson sampling). Each query is described by features (its meaning, via a fixed
    random projection of its embedding; its topic; where it came from; how crowded its region of the corpus is;
    how often it has been tried). A Bayesian linear model maps features to expected reward and is sampled to
    choose, so exploration follows uncertainty and a brand-new query is scored by what similar queries earned.
  * Candidate generation. The model proposes new query variants (mutations of what works, aimed at gaps); the
    bandit rates them before any is tried. Weak arms are retired, so the pool stays small.
  * Intrinsic reward (curiosity). A count-style bonus for querying sparse regions of the map, and a
    learning-progress bonus for topics where the reward model's errors are shrinking (robust to noise, unlike raw
    surprise).
  * Partial rewards. A discovery's value blends from a calibrated proxy (triage score, novelty, early links) to its
    settled value as it matures, so every run updates the policy instead of waiting days.
  * Off-policy evaluation. Every decision logs the probability the policy gave its choice. Alternative policies
    are then scored on the logged data with self-normalised importance sampling, prequentially (each decision is
    judged by a model fitted only on decisions before it), with bootstrap intervals.
"""
import math
import random
from collections import defaultdict

import numpy as np

from .util import iso, now, read_json, short_hash, vec_decode, vec_encode, write_json

D_PROJ = 24             # dims of the projected query embedding
PRIOR = 1.0             # ridge prior precision
NOISE = 0.35            # posterior scale for Thompson sampling (exploration strength)
MC = 300                # Monte Carlo samples for propensities
BETA_INT = 0.25         # weight of intrinsic reward
MAX_ACTIVE = 12         # proposals stop when a topic has this many live arms
EVENTS_KEPT = 4000
ORIGINS = ("seed", "learned", "proposed")


def _parse(ts):
    from datetime import datetime
    return datetime.fromisoformat(ts)


class Policy:
    def __init__(self, learner, corpus, cfg):
        self.L, self.c = learner, corpus
        self.topics = [t["id"] for t in cfg["topics"]]
        self.weights = {t["id"]: max(1, int(round(float(t.get("weight") or 1)))) for t in cfg["topics"]}
        lc = cfg.get("learning") or {}
        self.beta_int = float(lc.get("intrinsic_weight", BETA_INT))
        self.noise = float(lc.get("exploration", NOISE))
        self.maturity = float(learner.cfg["maturity_days"])
        self.state = read_json(learner._p("policy.json"), {}) or {}
        self.state.setdefault("events", [])
        self.vecs = read_json(learner._p("arm_vecs.json"), {}) or {}   # arm key → {"model", "v"}
        self._proj = {}

    # ── features ───────────────────────────────────────────────
    def proj(self, dim):
        if dim not in self._proj:
            rng = np.random.default_rng(1234 + dim)   # fixed, so features mean the same thing every run
            self._proj[dim] = rng.normal(0, 1 / math.sqrt(D_PROJ), (dim, D_PROJ)).astype(np.float32)
        return self._proj[dim]

    @property
    def dim(self):
        return D_PROJ + len(self.topics) + len(ORIGINS) + 3

    def ensure_vectors(self, nim):
        """Embed arms that have no query vector for the current model (one batched call)."""
        model = nim.models.get("embed")
        todo = [k for k, a in self.L.bandit["arms"].items() if a.get("status") != "retired" and a["topic"] in self.topics
                and (self.vecs.get(k) or {}).get("model") != model]
        if todo:
            for k, v in zip(todo, nim.embed([self.L.bandit["arms"][k]["query"] for k in todo], "query")):
                self.vecs[k] = {"model": model, "v": vec_encode(v)}
        return len(todo)

    def density(self, keys, model):
        """Mean similarity of each query to its 10 nearest discoveries: how explored its region already is."""
        ids, M = self.c.vectors(model)
        out = {}
        for k in keys:
            rec = self.vecs.get(k)
            if not rec or rec.get("model") != model or not len(ids):
                out[k] = 0.0
                continue
            s = M @ vec_decode(rec["v"])
            top = np.sort(s)[-min(10, len(s)):]
            out[k] = float(np.clip(top.mean(), 0, 1))
        return out

    def features(self, keys, model, dens=None):
        dens = dens if dens is not None else self.density(keys, model)
        X = np.zeros((len(keys), self.dim), dtype=np.float64)
        for r, k in enumerate(keys):
            a = self.L.bandit["arms"][k]
            rec = self.vecs.get(k)
            if rec and rec.get("model") == model:
                v = vec_decode(rec["v"])
                X[r, :D_PROJ] = v @ self.proj(len(v))
            o = D_PROJ
            if a["topic"] in self.topics:
                X[r, o + self.topics.index(a["topic"])] = 1
            o += len(self.topics)
            X[r, o + (ORIGINS.index(a.get("origin")) if a.get("origin") in ORIGINS else 1)] = 1
            o += len(ORIGINS)
            X[r, o] = dens.get(k, 0.0)
            X[r, o + 1] = math.log1p(a.get("pulls", 0)) / 3
            X[r, o + 2] = 1.0
        return X

    # ── rewards ────────────────────────────────────────────────
    def proxy(self, it):
        """What a discovery looks worth the moment it arrives."""
        tri = (it.get("triage_score") or 0) / 10
        nov = min(1.0, (it.get("novelty") or 0) / 0.5)
        lk = self.L.link_score(it)
        return 0.45 * tri + 0.3 * nov + 0.25 * lk

    def calibrate(self):
        """Linear map from proxy to settled value, fitted on mature discoveries."""
        xs, ys = [], []
        for it in self.c.items.values():
            if self.L.mature(it) and it["id"] in self.L.values:
                xs.append(self.proxy(it))
                ys.append(self.L.values[it["id"]])
        if len(xs) >= 12 and np.std(xs) > 1e-6:
            a, b = np.polyfit(xs, ys, 1)
            r = float(np.corrcoef(xs, ys)[0, 1])
        else:
            a, b, r = 1.0, 0.0, None
        self.state["proxy_cal"] = {"a": round(float(a), 4), "b": round(float(b), 4), "r": None if r is None else round(r, 3), "n": len(xs)}
        return a, b

    def item_reward(self, it, cal):
        age = (now() - _parse(it["added"])).total_seconds() / 86400
        m = min(1.0, max(0.0, age / self.maturity))
        p = float(np.clip(cal[0] * self.proxy(it) + cal[1], 0, 1))
        return m * self.L.values.get(it["id"], p) + (1 - m) * p, m

    def learning_progress(self):
        """Per topic: how much the reward model's absolute error has fallen (older vs recent decisions)."""
        lp = {}
        by = defaultdict(list)
        for e in self.state["events"]:
            if e.get("R_ext") is not None and e.get("mu") is not None:
                by[e["topic"]].append(abs(e["R_ext"] - e["mu"]))
        for t in self.topics:
            errs = by.get(t, [])
            if len(errs) < 8:
                lp[t] = 0.0
                continue
            h = len(errs) // 2
            lp[t] = round(max(0.0, float(np.mean(errs[:h]) - np.mean(errs[h:]))), 4)
        mx = max(lp.values() or [0]) or 1
        self.state["lp"] = lp
        return {t: v / mx for t, v in lp.items()}   # normalised to [0, 1]

    def settle(self):
        """Recompute every logged decision's reward from what its discoveries are worth now."""
        cal = self.calibrate()
        by_pull = defaultdict(list)
        for it in self.c.items.values():
            if it.get("pull"):
                by_pull[it["pull"]].append(it)
        lpn = self.learning_progress()
        for e in self.state["events"]:
            its = by_pull.get(e["id"], [])
            rs = [self.item_reward(it, cal) for it in its]
            e["n_items"] = len(its)
            e["R_ext"] = round(1 - float(np.prod([1 - r for r, _ in rs])), 4) if rs else 0.0   # soft-or: diminishing returns
            e["settled"] = round(float(np.mean([m for _, m in rs])), 3) if rs else 1.0
            e["R_int"] = round(0.5 * (1 - e.get("dens", 0.5)) + 0.5 * lpn.get(e["topic"], 0.0), 4)
            e["R"] = round(e["R_ext"] + self.beta_int * e["R_int"], 4)

    # ── the model ──────────────────────────────────────────────
    def xof(self, e, model):
        """The features an arm had when it was chosen (logged), else its features now."""
        if e.get("x") and len(e["x"]) == self.dim and e.get("model") == model:
            return np.asarray(e["x"], dtype=np.float64)
        return self.features([e["arm"]], model)[0]

    def fit(self, events, model):
        A = PRIOR * np.eye(self.dim)
        b = np.zeros(self.dim)
        use = [e for e in events if e.get("R") is not None and e["arm"] in self.L.bandit["arms"]]
        if use:
            X = np.vstack([self.xof(e, model) for e in use])
            R = np.array([e["R"] for e in use])
            A += X.T @ X
            b += X.T @ R
        return A, b

    def posterior(self, A, b):
        Ainv = np.linalg.inv(A)
        mu = Ainv @ b
        L = np.linalg.cholesky(self.noise ** 2 * Ainv + 1e-9 * np.eye(self.dim))
        return mu, Ainv, L

    def probs(self, X, mu, L, rng, n=MC):
        """Thompson-sampling choice probabilities over the rows of X."""
        th = mu[None, :] + rng.standard_normal((n, len(mu))) @ L.T
        wins = np.bincount((X @ th.T).argmax(0), minlength=len(X))
        p = (wins + 0.5) / (n + 0.5 * len(X))   # smoothed: no choice has probability 0
        return p / p.sum()

    # ── act ────────────────────────────────────────────────────
    def choose(self, model, run_no, extra=1, rng=None):
        rng = rng or random.Random()
        nrng = np.random.default_rng(rng.randrange(2 ** 32))
        self.settle()
        A, b = self.fit(self.state["events"], model)
        mu, Ainv, L = self.posterior(A, b)
        by_topic = defaultdict(list)
        for k, a in self.L.bandit["arms"].items():
            if a.get("status") in ("active", "resting") and a["topic"] in self.topics:
                by_topic[a["topic"]].append(k)
        allk = [k for ks in by_topic.values() for k in ks]
        dens = self.density(allk, model)
        theta = mu + L @ nrng.standard_normal(self.dim)   # one posterior sample per run
        picks, events, rest = [], [], []
        for t in self.topics:
            ks = by_topic.get(t)
            if not ks:
                continue
            X = self.features(ks, model, dens)
            p = self.probs(X, mu, L, nrng)
            s = X @ theta
            j = int(s.argmax())
            means, sds = X @ mu, np.sqrt(np.einsum("ij,jk,ik->i", X, Ainv, X)) * self.noise
            k = ks[j]
            picks.append(k)
            events.append(self._event(run_no, t, "topic", k, ks, p[j], means[j], sds[j], dens[k], float(-(p * np.log(p)).sum() / math.log(max(2, len(ks)))),
                                      int(means.argmax()) != j, X[j], model))
            # A priority topic (weight above 1) also searches its next best sampled queries, logged like exploit slots.
            order = [i for i in np.argsort(-s) if i != j]
            for i in order[: self.weights.get(t, 1) - 1]:
                picks.append(ks[i])
                events.append(self._event(run_no, t, "exploit", ks[i], [ks[i]], 1.0, means[i], sds[i], dens[ks[i]], 0.0, False, X[i], model))
            taken = set(order[: self.weights.get(t, 1) - 1])
            rest += [(s[i], ks[i], means[i], sds[i], X[i]) for i in range(len(ks)) if i != j and i not in taken]
        for s, k, m, sd, x in sorted(rest, key=lambda r: -r[0])[:extra]:   # exploit slot(s): best remaining sampled score
            picks.append(k)
            events.append(self._event(run_no, self.L.bandit["arms"][k]["topic"], "exploit", k, [k], 1.0, m, sd, dens[k], 0.0, False, x, model))
        self.state["events"] = (self.state["events"] + events)[-EVENTS_KEPT:]
        self.state["last_choice"] = {"at": iso(), "picks": picks}
        return [{"q": self.L.bandit["arms"][e["arm"]]["query"], "topic": e["topic"], "arm": e["arm"], "pull": e["id"]} for e in events]

    def _event(self, run_no, topic, kind, arm, cands, p, mu, sd, dens, ent, explored, x, model):
        return {"x": [round(float(v), 4) for v in x], "model": model,"id": "e-" + short_hash(f"{iso()}|{arm}|{random.random()}", 10), "at": iso(), "run": run_no, "topic": topic, "kind": kind,
                "arm": arm, "cands": cands, "p": round(float(p), 5), "mu": round(float(mu), 4), "sd": round(float(sd), 4),
                "dens": round(float(dens), 4), "entropy": round(ent, 3), "explored": bool(explored)}

    # ── grow and prune the arm pool ────────────────────────────
    def proposal_prompt(self, model, max_topics=5):
        """Context for the model to propose new queries: what works, what doesn't, per topic."""
        A, b = self.fit(self.state["events"], model)
        mu, _, _ = self.posterior(A, b)
        lines, need = [], []
        for t in self.topics:
            ks = [k for k, a in self.L.bandit["arms"].items() if a["topic"] == t and a.get("status") in ("active", "resting")]
            if len(ks) >= MAX_ACTIVE or not ks:
                continue
            m = self.features(ks, model) @ mu
            order = np.argsort(-m)
            best = [self.L.bandit["arms"][ks[i]]["query"] for i in order[:3]]
            worst = [self.L.bandit["arms"][ks[i]]["query"] for i in order[-2:]] if len(ks) > 4 else []
            lines.append(f"- {t}: strongest {best}; weakest {worst}")
            need.append(t)
        return need[:max_topics], "\n".join(lines)

    def add_proposals(self, proposals, model):
        added = []
        for t, qs in (proposals or {}).items():
            if t not in self.topics:
                continue
            live = sum(1 for a in self.L.bandit["arms"].values() if a["topic"] == t and a.get("status") in ("active", "resting"))
            for q in (qs or [])[: max(0, min(2, MAX_ACTIVE - live))]:
                q = " ".join(str(q).split())[:80]
                k = self.L.arm_key(t, q)
                if q and 2 <= len(q.split()) <= 8 and k not in self.L.bandit["arms"]:
                    self.L.bandit["arms"][k] = {"topic": t, "query": q, "origin": "proposed", "source": "policy", "pulls": 0,
                                                "added": iso(), "status": "active"}
                    added.append(k)
        return added

    def prune(self, model):
        """Retire arms the model is confident are worse than their topic's best (keeps the pool bounded)."""
        A, b = self.fit(self.state["events"], model)
        mu, Ainv, _ = self.posterior(A, b)
        retired = []
        for t in self.topics:
            ks = [k for k, a in self.L.bandit["arms"].items() if a["topic"] == t and a.get("status") in ("active", "resting")]
            if len(ks) <= 4:
                continue
            X = self.features(ks, model)
            m, sd = X @ mu, np.sqrt(np.einsum("ij,jk,ik->i", X, Ainv, X)) * self.noise
            best = m.max()
            for i, k in enumerate(ks):
                a = self.L.bandit["arms"][k]
                if a.get("pulls", 0) >= 4 and m[i] + 2 * sd[i] < best and len(ks) - len(retired) > 4:
                    a["status"] = "retired"
                    a["retired"] = iso()
                    retired.append(k)
        return retired

    # ── evaluate: would other policies have done better? ───────
    def evaluate(self, model, boot=200, seed=11):
        """Prequential off-policy evaluation (SNIPS) on per-topic decisions."""
        ev = [e for e in self.state["events"] if e["kind"] == "topic" and e.get("R") is not None and e.get("p")
              and e["arm"] in self.L.bandit["arms"] and all(c in self.L.bandit["arms"] for c in e["cands"])]
        ev.sort(key=lambda e: e["at"])
        out = {"n": len(ev), "at": iso()}
        if len(ev) < 10:
            self.state["ope"] = out
            return out
        rng = np.random.default_rng(seed)
        allk = sorted({c for e in ev for c in e["cands"]})
        idx = {k: i for i, k in enumerate(allk)}
        Xall = self.features(allk, model)
        A = PRIOR * np.eye(self.dim)
        b = np.zeros(self.dim)
        succ, pulls = defaultdict(float), defaultdict(int)
        W = defaultdict(list)
        R = np.array([e["R"] for e in ev])
        for e in ev:
            X = Xall[[idx[c] for c in e["cands"]]]
            j = e["cands"].index(e["arm"])
            mu, _, L = self.posterior(A, b)
            pt = {
                "Contextual Thompson (current)": self.probs(X, mu, L, rng, 200)[j],
                "Greedy on the same model": float(int((X @ mu).argmax()) == j),
                "Per-query Thompson (previous)": self._beta_probs(e["cands"], succ, pulls, rng)[j],
                "Uniform random": 1 / len(e["cands"]),
            }
            for name, p in pt.items():
                W[name].append(min(20.0, p / e["p"]))
            x = self.xof(e, model)
            A += np.outer(x, x)
            b += e["R"] * x
            succ[e["arm"]] += min(1.0, e["R"])
            pulls[e["arm"]] += 1
        pol = {}
        for name, w in W.items():
            w = np.array(w)
            v = float((w * R).sum() / w.sum()) if w.sum() > 0 else None
            bs = []
            for _ in range(boot):
                i = rng.integers(0, len(R), len(R))
                if w[i].sum() > 0:
                    bs.append(float((w[i] * R[i]).sum() / w[i].sum()))
            pol[name] = {"value": None if v is None else round(v, 4), "lo": round(float(np.percentile(bs, 5)), 4) if bs else None,
                         "hi": round(float(np.percentile(bs, 95)), 4) if bs else None,
                         "ess": round(float(w.sum() ** 2 / (w ** 2).sum()), 1) if (w ** 2).sum() > 0 else 0}
        logged = {"value": round(float(R.mean()), 4)}
        bs = [float(R[rng.integers(0, len(R), len(R))].mean()) for _ in range(boot)]
        logged.update(lo=round(float(np.percentile(bs, 5)), 4), hi=round(float(np.percentile(bs, 95)), 4), ess=len(R))
        pol = {"Logged (what actually ran)": logged, **pol}
        out["policies"] = pol
        self.state["ope"] = out
        return out

    @staticmethod
    def _beta_probs(cands, succ, pulls, rng, n=200):
        al = np.array([1 + min(succ[c], pulls[c]) for c in cands])
        be = np.array([1 + pulls[c] - min(succ[c], pulls[c]) for c in cands])
        wins = np.bincount(rng.beta(al[None, :].repeat(n, 0), be[None, :].repeat(n, 0)).argmax(1), minlength=len(cands))
        p = (wins + 0.5) / (n + 0.5 * len(cands))
        return p / p.sum()

    # ── what the site shows ────────────────────────────────────
    def view(self, model):
        A, b = self.fit(self.state["events"], model)
        mu, Ainv, _ = self.posterior(A, b)
        arms = [(k, a) for k, a in self.L.bandit["arms"].items() if a["topic"] in self.topics]
        keys = [k for k, _ in arms]
        out = []
        if keys:
            X = self.features(keys, model)
            m, sd = X @ mu, np.sqrt(np.einsum("ij,jk,ik->i", X, Ainv, X)) * self.noise
            n_dec = defaultdict(int)
            for e in self.state["events"]:
                n_dec[e["arm"]] += 1
            for (k, a), mi, si, x in zip(arms, m, sd, X):
                out.append({"key": k, "topic": a["topic"], "query": a["query"], "origin": a.get("origin"), "status": a.get("status"),
                            "pulls": a.get("pulls", 0), "mean": round(float(mi), 4), "sd": round(float(si), 4),
                            "density": round(float(x[D_PROJ + len(self.topics) + len(ORIGINS)]), 3), "added": a.get("added")})
        ev = [e for e in self.state["events"] if e.get("R") is not None]
        runs = defaultdict(list)
        for e in ev:
            runs[e["run"]].append(e)
        series = [{"run": r, "at": min(e["at"] for e in es), "R_ext": round(float(np.mean([e["R_ext"] for e in es])), 4),
                   "R_int": round(float(np.mean([e["R_int"] for e in es])), 4),
                   "explore": round(float(np.mean([e["explored"] for e in es if e["kind"] == "topic"] or [0])), 3),
                   "entropy": round(float(np.mean([e["entropy"] for e in es if e["kind"] == "topic"] or [0])), 3),
                   "err": round(float(np.mean([abs(e["R_ext"] - e["mu"]) for e in es])), 4), "settled": round(float(np.mean([e["settled"] for e in es])), 3)}
                  for r, es in sorted(runs.items(), key=lambda kv: min(e["at"] for e in kv[1]))]
        coef = {"density": round(float(mu[D_PROJ + len(self.topics) + len(ORIGINS)]), 4),
                "tried": round(float(mu[D_PROJ + len(self.topics) + len(ORIGINS) + 1]), 4),
                "topics": {t: round(float(mu[D_PROJ + i]), 4) for i, t in enumerate(self.topics)},
                "origins": {o: round(float(mu[D_PROJ + len(self.topics) + i]), 4) for i, o in enumerate(ORIGINS)}}
        return {"updated": iso(), "arms": out, "series": series[-200:], "ope": self.state.get("ope"), "lp": self.state.get("lp"),
                "proxy_cal": self.state.get("proxy_cal"), "coef": coef, "n_events": len(self.state["events"]),
                "beta_int": self.beta_int, "noise": self.noise, "recent": [{k: e.get(k) for k in ("at", "topic", "kind", "arm", "p", "mu", "sd", "R", "R_ext", "R_int", "n_items", "explored", "settled")}
                                                                          for e in self.state["events"][-60:]]}

    def save(self, model):
        write_json(self.L._p("policy.json"), self.state)
        write_json(self.L._p("arm_vecs.json"), self.vecs)
        try:
            write_json(self.L._p("policy_view.json"), self.view(model))
        except Exception as e:  # noqa: BLE001 — the view is a nicety
            print(f"policy view skipped: {e}")
