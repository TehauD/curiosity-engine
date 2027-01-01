"""One turn of the curiosity loop:

    plan → gather → triage → understand → embed → connect → match questions
         → daily digest → (every few days) reflect → resolve a question

Run:  python -m engine.run            (needs NVIDIA_API_KEY)
      python -m engine.run --check    (verify key + model picks)
      python -m engine.run --mock --data /tmp/x   (offline test)
"""
import argparse
import hashlib
import json
import math
from contextlib import contextmanager
import os
import random
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta

import numpy as np
import yaml

from . import authority, claims, currency as CUR, forecast as FC, geo, github, hf, inquiry as IQ, leaps as LP, linkcheck as LC, owner, people, prompts as P, runlog, scholarly, thesis as TH
from .learn import Learner
from .recovery import Recovery, has_note
from . import retrieval as R
from .retrieval import Index, MODEL as SECONDARY_MODEL
from .policy import Policy
from .nim import NIM, BudgetExhausted, ContentRejected, EmbeddingDown, MockNIM
from .autotune import Planner, Tuner
from .sources import arxiv_fulltext, fetch_page_text, gather
from .store import DATA, Corpus
from .util import clip, http_get, iso, now, read_json, slugify, today, vec_decode, vec_encode, write_json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RELATIONS = {"extends", "supports", "contradicts", "applies", "analogy"}  # "context" (same topic) is no longer stored


def load_cfg():
    with open(os.path.join(ROOT, "config", "seeds.yaml"), encoding="utf-8") as f:
        return yaml.safe_load(f)


_LINK_OBJ = re.compile(r'\{\s*"(?:p|j)"\s*:\s*(\d+)\s*,\s*"relation"\s*:\s*"([a-z]+)"\s*,\s*"note"\s*:\s*"((?:[^"\\]|\\.)*)"\s*\}')


def salvage_links(text):
    """Complete link objects from a reply that was cut off mid-list."""
    def unesc(n):
        try:
            return json.loads(f'"{n}"')
        except ValueError:
            return n
    found = [{"p": int(p), "relation": r, "note": unesc(n)} for p, r, n in _LINK_OBJ.findall(text or "")]
    return {"links": found} if found else None


def norm_concept(c):
    c = " ".join(str(c).lower().replace("_", " ").split())
    return c.strip(" .,'\"")[:40]


RISING_SCOPE = 2   # how rising ideas are counted: 1, in the source paper's main field; 2, in the fields of all its topics


class Engine:
    def __init__(self, cfg, corpus, nim, mock=False, mode="full"):
        self.cfg, self.c, self.nim, self.mock = cfg, corpus, nim, mock
        self.topics = {t["id"]: t for t in cfg["topics"]}
        self.b = cfg["budget"]
        self.stats = defaultdict(int)
        self.L = Learner(cfg, corpus)
        self.picks = []
        self.t0, self.started = time.time(), iso()
        self.timer = runlog.Timer()
        self.skipped, self.sources, self.budget_hit = {}, Counter(), False
        self.stage_status = {}
        self.mode = mode
        # Self-management (no model calls): tuned thresholds, and a call budget split by measured yield.
        self.tuner, self.planner = Tuner(cfg, corpus.state), Planner(cfg, corpus.state)
        self.tuner.apply(cfg)
        self.spent, self.gain, self.units = Counter(), Counter(), Counter()
        self.rescore_pairs, self.bank_used = [], 0
        bank = int(self.planner.s.get("bank", 0))
        if mode == "full" and bank and self.planner.enabled:
            self.bank_used = min(bank, int((cfg.get("autotune") or {}).get("bank_max_use", 30)))
            self.planner.s["bank"] = bank - self.bank_used
            nim.max_calls += self.bank_used
        self.rng = random.Random()
        self.gate_used = {}
        self.gate_failed = set()  # "topic|job" searches that failed this run: neither a hit nor a miss
        self.recovery = Recovery(corpus)

    def reserve_ok(self, need=6):
        held = (getattr(self, "hold", None) or (0, 0))[0]
        if time.time() - self.t0 > (float(self.b.get("max_minutes", 40)) - held) * 60:
            return False  # leave time to save before the job's time limit, and the reserve for the stages that need it
        if getattr(self, "until", None) and time.time() > self.until:
            return False  # a reserved stage's share is spent; the next stage gets the rest
        return self.nim.calls < self.nim.max_calls - need

    def late_ok(self, frac):
        """Whether a late, optional stage may start more work: inside the reserve its own share decides, elsewhere the
        old rule (only in the first `frac` of the run)."""
        if getattr(self, "until", None):
            return time.time() < self.until
        return time.time() - self.t0 <= float(self.b.get("max_minutes", 40)) * 60 * frac

    # ── the reserve: time and calls kept back for investigations and claim tracing ──
    # On a slow day reading alone took the whole run, and the stages after it never came. A few minutes and calls are
    # held back from everything else; when the rest of the run ends (done, or out of its smaller budget) they are
    # released and those stages run, each with its own share.
    # Tracing first, with a capped share: it stops cleanly after any discovery, while one investigation (two slow
    # calls) cannot stop halfway and, run first, once took the whole reserve. Investigations get everything left.
    RESERVED = (("trace", "trace_claims", 0.35), ("investigate", "investigate", 1.0))

    def hold_reserve(self):
        rv = self.b.get("reserve") or {}
        m, k = float(rv.get("minutes", 0)), int(rv.get("calls", 0))
        if m <= 0 and k <= 0:
            return
        self.hold = (m, k)
        self.nim.deadline -= m * 60
        self.nim.max_calls -= k

    def release_reserve(self):
        m, k = getattr(self, "hold", None) or (0, 0)
        self.nim.deadline += m * 60
        self.nim.max_calls += k
        self.hold = None

    def run_reserved(self):
        """The reserved stages, after everything else. Each gets its share of the time left to the run's soft end
        (and at least what it would have got from the reserve alone); what one leaves unused passes to the next."""
        held = (getattr(self, "hold", None) or (0, 0))[0]
        self.release_reserve()
        # The usual soft end, or the whole reserve from now if the rest ran up to its own limit; never past the point
        # where calls stop for good, with a minute to spare.
        end = min(self.nim.deadline - 60, max(self.t0 + float(self.b.get("max_minutes", 40)) * 60, time.time() + held * 60))
        try:
            for name, fn, share in self.RESERVED:
                now = time.time()
                self.until = now + max(0.0, end - now) * share if share < 1 else end
                if held and self.until <= now:
                    print(f"{name}: no time left this run, even in the reserve")
                    continue
                self._stage(name, getattr(self, fn))
        finally:
            self.until = None

    @contextmanager
    def spend(self, act):
        c0 = self.nim.calls
        try:
            yield
        finally:
            self.spent[act] += self.nim.calls - c0

    def backlog(self):
        return {"read": int(self.b.get("max_new_items_per_run", 6)), "deepen": len(self.deepen_queue()),
                "relink": len(self.relink_queue()),
                "judge": max(12, sum(len(q.get("candidates") or []) for q in self.active_questions()))}

    def allocate(self, budget=None, overhead=None, only=None, min_yield=None):
        """Split this run's calls across the optional work by what each kind has been worth per call."""
        if not self.planner.enabled:
            return
        bl = self.backlog()
        if only:
            bl = {a: (v if a in only else 0) for a, v in bl.items()}
        if min_yield is not None:  # spend only on work worth at least this much per call; bank the rest
            bl = {a: (v if self.planner.yield_per_call(a) >= min_yield else 0) for a, v in bl.items()}
        budget = self.nim.max_calls if budget is None else budget
        overhead = self.planner.overhead() if overhead is None else overhead
        alloc, calls = self.planner.allocate(budget, overhead, bl, int(self.mode_max_items))
        if "read" in alloc:
            self.b["max_new_items_per_run"] = max(1, alloc["read"])
        for a, key, sec in (("deepen", "per_run", "deepen"), ("relink", "relink_per_run", "linking")):
            if a in bl:
                self.cfg.setdefault(sec, {})[key] = alloc.get(a, 0)
        if "judge" in alloc:
            self.b["judge_pairs_per_run"] = alloc["judge"]
        self.alloc = {**getattr(self, "alloc", {}), **alloc}
        if not alloc:
            print(f"budget plan: nothing optional worth spending on; {budget} calls left")
            return
        print("budget plan: " + ", ".join(f"{a} {alloc.get(a, 0)} (~{calls.get(a, 0):g} calls, {self.planner.yield_per_call(a):.2f}/call)"
                                          for a in bl if bl[a]) + f"; {budget} calls, ~{overhead:g} overhead")

    # ── 0. listen: the owner's replies ─────────────────────────
    def listen(self):
        """Take in what the site's owner has written back (issues they opened on the repository). No model calls."""
        name = (self.cfg.get("persona") or {}).get("name") or "Wren"
        read = self.c.state.setdefault("owner_issues_read", [])
        new = owner.listen(self.c.dialogue, read, name=name, site_url=self.cfg["site"].get("url", ""))
        self.stats["owner_replies"] = len(new)
        for t in new:
            print(f"owner {'replied' if t.get('about') else 'wrote'} (issue #{t['issue']}): {clip(t['text'], 100)!r}")
        del read[:-200]
        revs = self.c.reviews.setdefault("links", [])
        try:
            n = owner.link_reviews(revs, read, self.c.items, name=name, site_url=self.cfg["site"].get("url", ""))
        except Exception as e:  # reading reviews is never worth a run
            print(f"link reviews: could not read ({str(e)[:100]})")
            n = 0
        self.stats["link_reviews"] = n
        if n:
            print(f"link reviews: the owner reviewed {n} pair{'s' if n != 1 else ''}")
        self.apply_reviews()
        del read[:-200]

    def apply_reviews(self):
        """Put the owner's latest verdict on each reviewed pair onto its link, if one was written: a person's reading
        decides whether a link counts (linkcheck.verdict). Pairs with no link stay as reviews only: they measure what
        the engine misses, and a link is never written without a model's note on it."""
        last = {LC.key(r["a"], r["b"]): r["label"] for r in self.c.reviews.get("links") or [] if r.get("label") in LC.LABELS}
        for it in self.c.items.values():
            for l in it.get("links", []):
                lab = last.get(LC.key(it["id"], l["id"]))
                if lab and l.get("human") != lab:
                    l["human"] = lab
                    self.c.touch(it["id"])

    # ── 1. plan ────────────────────────────────────────────────
    def add_asked(self):
        """Questions the owner asks in the config: added once and pinned. A pinned question is never rested or retired by a
        reflection; like any question it is reworded once if searching finds nothing, and retired if the new wording
        finds nothing either (see plan). Once answered it keeps watching for new evidence (see watching)."""
        for a in self.cfg.get("asked") or []:
            if not isinstance(a, dict) or not a.get("text"):
                continue
            q = self.c.add_question(str(a["text"]), "Asked directly by the site's owner.",
                                    [str(x) for x in a.get("queries") or []] or None, origin={"asked": today()})
            if q:
                tops = [t for t in ([a.get("topic")] if a.get("topic") else []) + list(a.get("topics") or []) if t in self.topics]
                q.update({"pinned": True, "horizon": "long-shot", "kind": a.get("kind") or "other", "settles": str(a.get("settles") or ""),
                          "topic": tops[0] if tops else None})
                if len(tops) > 1:
                    q["bridges"] = list(dict.fromkeys(tops))
                print(f"asked: added {q['text']!r}")

    def plan(self):
        self.add_asked()
        run = self.c.state.get("runs", 0)
        qs = self.choose_queries(run)
        self.picks = [q["arm"] for q in qs]
        self.L.record_pulls(self.picks)
        # Open questions steer the search: the least recently searched first, rotating through each one's queries.
        waiting = self.barren_questions()
        # The pillar under test (a challenge question) is searched every run; the others take turns. An owner's
        # answered question still watching for news takes one turn a run, when there are more open ones than turns.
        slots = int(self.b.get("questions_per_run", 2))
        pending = sorted((q for q in self.c.open_questions() if q["id"] not in waiting), key=lambda q: (not q.get("challenge"), q.get("last_searched") or "", not q.get("adversarial")))
        watch = sorted((q for q in self.c.questions if self.watching(q)), key=lambda q: q.get("last_searched") or "")[: int(self.b.get("questions_watched_per_run", 1))]
        chosen = pending[: slots - len(watch[:1]) if len(pending) >= slots else slots]
        chosen += watch[: max(0, slots - len(chosen))]
        for q in chosen:
            k = q.get("searches", 0)
            qs.append({"q": q["queries"][k % len(q["queries"])], "topic": q.get("topic"), "question": q["id"]})
            q["last_searched"], q["searches"] = iso(), k + 1
        self.stats["question_searches"] = sum(1 for x in qs if x.get("question"))
        self.stats["questions_watched"] = sum(1 for q in chosen if self.watching(q))
        return qs

    # ── question lifecycle ─────────────────────────────────────
    # A question that finds nothing is usually asked in words the research is not written in. After
    # question_dormant_after searches with no evidence and nothing waiting to be judged, it is reworded once (same id,
    # same curiosity, the field's own vocabulary). If the new wording also finds nothing in as many searches, it is
    # retired (an owner's question) or rested (one of Wren's own, so the next reflection can ask a better one). A
    # question with some evidence that stops finding more is written up with what it has (see resolve). An owner's
    # answered question keeps watching: searched now and then, its new evidence judged, its answer written again once
    # enough has come in.
    def watching(self, q):
        return bool(q.get("pinned")) and q["status"] in ("answered", "explored")

    def active_questions(self):
        """Questions still gathering evidence: the open ones first, then the owner's answered ones that keep watching."""
        return self.c.open_questions() + [q for q in self.c.questions if self.watching(q)]

    def barren_questions(self):
        """Reword, retire or rest the questions that found nothing. Returns the ids of those waiting for their turn to
        be reworded (a few a run), which are not searched again in their old words meanwhile."""
        after = int(self.b.get("question_dormant_after", 8))
        left, waiting = int(self.b.get("question_reshapes_per_run", 2)), set()
        for q in self.c.open_questions():
            if q.get("evidence") or q.get("candidates") or q.get("searches", 0) < after:
                continue
            if not q.get("reshaped") and not q.get("challenge") and q.get("reshape_tries", 0) < 2:
                if left > 0:
                    left -= 1
                    if self.reshape(q):
                        continue
                waiting.add(q["id"])
                continue
            total = q.get("searches", 0) + int((q.get("reshaped") or {}).get("searches", 0))
            if q.get("pinned"):
                why = (f"No evidence in {total} searches, before and after it was reworded." if q.get("reshaped")
                       else f"No evidence in {total} searches; it could not be reworded.")
                q["status"], q["retired"] = "retired", {"date": today(), "why": why}
                self.stats["questions_retired"] += 1
                print(f"question retired: {why} {q['text']!r}")
            else:
                q["status"], q["dormant"] = "dormant", iso()
                self.stats["questions_dormant"] += 1
                print(f"question dormant after {total} searches with no evidence: {q['text']!r}")
        return waiting

    def reshape(self, q):
        """One call: the question in words research is written in, with new queries. Same id, so an owner's question
        is not added again from the config; the old wording is kept and shown."""
        if not self.reserve_ok(6):
            return False
        rej = [self.c.items[i] for i in (q.get("rejected") or [])[-5:] if i in self.c.items]
        t = self.topics.get(q.get("topic")) or {}
        user = P.RESHAPE_USER.format(question=q["text"], why=q.get("why") or "(not given)",
                                     topic=f"{t.get('name', q.get('topic') or 'any')}: {t.get('description', '')}".strip(": "),
                                     searches=q.get("searches", 0), queries="; ".join(q.get("queries") or []),
                                     rejected="\n".join(f"- {it['title']}: {clip(it.get('summary') or '', 160)}" for it in rej) or "(none)")
        try:
            res = self.nim.chat("understand", "reshape", P.RESHAPE_SYS, user, max_tokens=900, temperature=0.4)
        except (ValueError, RuntimeError) as e:
            q["reshape_tries"] = q.get("reshape_tries", 0) + 1
            print(f"  rewording {q['id']} failed: {str(e)[:100]}")
            return False
        text = clip(" ".join(str(res.get("text") or "").split()), 300)
        queries = [clip(" ".join(str(x).split()), 80) for x in res.get("queries") or [] if str(x).strip()][:3]
        if len(text) < 15 or not queries or text.lower().strip("? ") == q["text"].lower().strip("? "):
            q["reshape_tries"] = q.get("reshape_tries", 0) + 1
            print(f"  rewording {q['id']} gave nothing usable")
            return False
        q["reshaped"] = {"from": q["text"], "queries": list(q.get("queries") or []), "searches": q.get("searches", 0), "date": today(),
                         "model": self.nim.models.get("understand"), "why": clip(" ".join(str(res.get("why") or "").split()), 300)}
        q["text"], q["queries"], q["searches"], q["last_searched"] = text, queries, 0, None
        if str(res.get("settles") or "").strip():
            q["settles"] = clip(" ".join(str(res["settles"]).split()), 300)
        for k in ("vec", "embed_model", "reshape_tries"):
            q.pop(k, None)
        self.stats["questions_reshaped"] += 1
        print(f"question reworded after {q['reshaped']['searches']} searches with no evidence: {q['reshaped']['from']!r} → {text!r}")
        return True

    def choose_queries(self, run):
        """The learned search policy (contextual Thompson sampling); the simpler per-query bandit is the fallback."""
        model = self.nim.models.get("embed")
        self.policy = Policy(self.L, self.c, self.cfg)
        try:
            n = self.policy.ensure_vectors(self.nim)
            if self.reserve_ok(30):
                self.propose_queries(model)
                n += self.policy.ensure_vectors(self.nim)
            qs = self.policy.choose(model, run, extra=self.L.cfg["exploit_slots"])
            ev = self.policy.state["events"][-len(qs):]
            for q, e in zip(qs, ev):
                print(f"  policy → [{q['topic']}] {q['q']!r}  p={e['p']:.2f} expected={e['mu']:.2f}±{e['sd']:.2f}{' (exploring)' if e['explored'] else ''}")
            print(f"policy: {len(qs)} picks, {n} query vectors embedded")
            return qs
        except BudgetExhausted:
            raise
        except Exception as e:  # noqa: BLE001 — never lose a run to the policy
            print(f"::warning::policy fell back to the per-query bandit: {type(e).__name__}: {e}")
            self.skipped["policy"] = f"{type(e).__name__}: {e}"[:300]
            self.policy = None
            qs = self.L.choose(random.Random())
            for q in qs:
                print(f"  bandit → [{q['topic']}] {q['q']!r}")
            return qs

    def propose_queries(self, model):
        need, arms = self.policy.proposal_prompt(model)
        if not need:
            return
        top = sorted((it for it in self.c.items.values() if it["id"] in self.L.values), key=lambda it: -self.L.values[it["id"]])[:6]
        try:
            res = self.nim.chat("triage", "propose", P.PROPOSE_SYS, P.PROPOSE_USER.format(
                arms=arms, topics="\n".join(f"- {t}: {self.topics[t]['description']}" for t in need),
                wins="\n".join(f"- [{it['topic']}] {it['title']}" for it in top) or "(none yet)", need=", ".join(need)),
                max_tokens=400, temperature=0.7)
        except ValueError as e:
            print(f"  proposals skipped: {e}")
            return
        added = self.policy.add_proposals(res.get("queries") if isinstance(res.get("queries"), dict) else {}, model)
        self.stats["proposed"] = len(added)
        for k in added:
            print(f"  proposed → {k}")

    # ── 2. gather + dedupe ─────────────────────────────────────
    GATED = ("hn", "wiki", "gh", "hf")
    BUILD = ("GitHub", "Hugging Face")

    # Fields a pick gets from this run's scoring and ranking: a carried pick is scored afresh in the next run.
    FRESH = ("triage", "currency", "_cur_applied", "cvec_raw", "blend", "taste_p", "underfilled")

    def carry_over(self, rest):
        """Picks that passed triage but that this run had no time left to read (a slow model day) are kept for the next
        run's triage (budget.carry_over of them; twice at most), instead of being lost: scored candidates are marked
        seen, so no search would bring them back."""
        keep = [{k: v for k, v in c.items() if not k.startswith(self.FRESH)} for c in rest if int(c.get("carried") or 0) < 2]
        keep = keep[: int(self.b.get("carry_over", 8))]
        if keep:
            self.c.state["read_next"] = keep
            print(f"reading stopped: {len(keep)} picks wait for the next run")
        return keep

    def carried_picks(self, found=()):
        """The picks the last run had no time to read, offered to this run's triage with the new candidates (`found`:
        their URLs, so a pick this run's searches found again is not offered twice)."""
        got = [c for c in self.c.state.pop("read_next", None) or []
               if c.get("url") not in found and Corpus.item_id(c.get("url") or "") not in self.c.items]
        for c in got:
            c["carried"] = int(c.get("carried") or 0) + 1
        if got:
            print(f"carried over: {len(got)} picks the last run had no time to read")
        return got

    def build_slot(self, picked, good, thr):
        """Software, models and datasets compete with papers for few slots: a run reads up to budget.build_slots of them
        (modes set their own) that passed triage, in slots of their own after its papers, so no paper loses its place.
        Projects picked on merit count toward them; a source and a topic not yet among them come first. Read last,
        they are the first to wait for the next run when calls run short. 0 turns this off. Extends `picked` in place."""
        want = int(self.b.get("build_slots", 1)) - sum(x.get("source") in self.BUILD for x in picked)
        pool = [x for x in good if x.get("source") in self.BUILD and x.get("triage", 0) >= thr and x not in picked]
        added = []
        floors = {"GitHub": int(self.b.get("github_build_min", 0)),
                  "Hugging Face": int(self.b.get("huggingface_build_min", 0))}
        # Prefer a missing source while preserving the total build-slot cap and quality bar.
        while want > 0 and pool:
            had = [x for x in picked if x.get("source") in self.BUILD]
            counts = Counter(x["source"] for x in had)
            tops = {x.get("topic") for x in had}
            x = min(pool, key=lambda x: (counts[x["source"]] >= floors[x["source"]],
                                         counts[x["source"]], x.get("topic") in tops,
                                         -float(x.get("triage") or 0)))
            pool.remove(x)
            picked.append(x)
            added.append(x)
            want -= 1
            print(f"build slot: [{x.get('topic')}] {x['title'][:70]!r} ({x['source']}, triage {x.get('triage', 0):g})")
        self.stats["build_slot"] = len(added)
        return added

    def build_taste(self, good, p):
        """The learned taste has been trained on papers: until the library holds budget.build_taste_until projects,
        models and datasets, they are ranked as if their taste were the median of this run's other candidates, so triage
        decides between them and papers. Returns the scores to rank by; `p` is left as it is."""
        until = int(self.b.get("build_taste_until", 20))
        have = sum(it.get("source") in self.BUILD for it in self.c.items.values())
        p = [float(v) for v in p]
        builds = [i for i, x in enumerate(good) if x.get("source") in self.BUILD]
        if have >= until or not builds:
            return p
        rest = sorted(v for x, v in zip(good, p) if x.get("source") not in self.BUILD)
        mid = (rest[(len(rest) - 1) // 2] + rest[len(rest) // 2]) / 2 if rest else 0.5
        for i in builds:
            p[i] = mid
        print(f"taste: {len(builds)} projects, models and datasets scored at the median ({mid:.2f}) "
              f"until the library holds {until} (it holds {have})")
        return p

    # Beliefs learned from searches that said nothing about the source, forgotten once each (state source_gate_reset).
    GATE_RESETS = ((1, ("|gh", "|hf"), "GitHub and Hugging Face beliefs learned from searches that could not match"),
                   (2, ("|hf",), "Hugging Face beliefs that counted a rate limit as a miss"))

    def forget_gate_misses(self):
        """The first GitHub and Hugging Face searches asked whole phrases of names and descriptions and found almost
        nothing, and later a Hugging Face rate limit was counted as misses: those say nothing about the sources, so
        their beliefs are forgotten once."""
        st = self.c.state
        g = st.get("source_gate") or {}
        for level, ends, why in self.GATE_RESETS:
            if int(st.get("source_gate_reset") or 0) >= level:
                continue
            gone = [k for k in g if k.endswith(ends)]
            for k in gone:
                del g[k]
            st["source_gate_reset"] = level
            if gone:
                print(f"source gate: forgot {len(gone)} {why}")

    def allow(self, job, topic):
        """Thompson gate for the optional sources: a Beta belief per topic and source that a search there turns up at
        least one candidate worth reading. Sources that rarely pay off for a topic are searched less, but never switched off for good."""
        key = f"{topic or 'question'}|{job}"
        if key in self.gate_used:
            return self.gate_used[key]
        a, b = (self.c.state.get("source_gate") or {}).get(key, [0.0, 0.0])
        p = self.rng.betavariate(1 + a, 1 + b)
        floor = float(self.b.get("project_gate_floor", 0.65) if job in ("gh", "hf")
                      else self.b.get("source_gate_floor", 0.12))
        ok = p >= float(self.b.get("source_gate_min", 0.2)) or self.rng.random() < floor
        self.gate_used[key] = ok
        return ok

    def update_gate(self, cands):
        """After triage: did each source searched this run, per topic, produce at least one candidate that passed?"""
        thr = float(self.b.get("triage_threshold", 6))
        gate = self.c.state.setdefault("source_gate", {})
        hits = defaultdict(int)
        for x in cands:
            if x.get("job") in self.GATED and not x.get("carried") and x.get("triage_model", x.get("triage", 0)) >= thr:
                hits[f"{x.get('topic') or 'question'}|{x['job']}"] += 1
        decay = float(self.b.get("source_gate_decay", 0.97))  # old evidence fades, so a source can earn its way back
        report = []
        for key, ok in sorted(self.gate_used.items()):
            if not ok:
                report.append(f"{key} off")
                continue
            a, b = gate.get(key, [0.0, 0.0])
            hit = hits[key] > 0
            if not hit and key in getattr(self, "gate_failed", ()):  # the source did not answer (an outage, a rate limit)
                report.append(f"{key} failed")
                continue
            gate[key] = [round(a * decay + hit, 3), round(b * decay + (not hit), 3)]
            report.append(f"{key} {'hit' if hit else 'miss'}")
        self.stats["gated_off"] = sum(not v for v in self.gate_used.values())
        self.stats["gated_on"] = sum(bool(v) for v in self.gate_used.values())
        if report:
            print("source gate: " + ", ".join(report))

    def gather(self, queries):
        self.forget_gate_misses()
        seen_now, out = set(), []
        for cand in gather(self.cfg, queries, mock=self.mock, is_seen=self.c.is_seen, allow=self.allow, feeds=self.mode == "full",
                           failed=self.gate_failed):
            u = cand["url"]
            if not u or not cand["title"] or u in seen_now or self.c.is_seen(u):
                continue
            seen_now.add(u)
            out.append(cand)
        for cand in self.recommended() + self.watched():
            if cand["url"] and cand["url"] not in seen_now and not self.c.is_seen(cand["url"]):
                seen_now.add(cand["url"])
                out.append(cand)
        out = self.merge_versions(out)
        self.stats["candidates"] = len(out)
        self.sources = Counter(c.get("source") or "other" for c in out)
        return out

    def merge_versions(self, cands):
        """The same paper often arrives as an arXiv preprint and as its published version. Keep the published record
        (venue, citations) and carry the arXiv id across, so its full text can still be read."""
        key = lambda c: re.sub(r"[^a-z0-9]+", "", c["title"].lower())[:90]
        rank = {"OpenAlex": 0, "Semantic Scholar": 1, "arXiv": 2}
        best = {}
        for c in cands:
            k = key(c)
            if k in best and len(k) > 20:
                a, b = best[k], c
                keep, drop = (a, b) if rank.get(a["source"], 3) <= rank.get(b["source"], 3) else (b, a)
                ax = (drop.get("meta") or {}).get("arxiv_id")
                if ax and not (keep.get("meta") or {}).get("arxiv_id"):
                    keep.setdefault("meta", {})["arxiv_id"] = ax
                if drop.get("question") and not keep.get("question"):
                    keep.update({f: drop.get(f) for f in ("question", "topic", "query")})
                self.c.mark_seen(drop["url"])
                best[k] = keep
                self.stats["merged_versions"] += 1
            else:
                best[k if len(k) > 20 else id(c)] = c
        return list(best.values())

    def known_values(self):
        """Discovery values as of the last run (this run's are computed only at its end)."""
        v = getattr(self.L, "values", None) or read_json(self.L._p("values.json"), {}) or {}
        return {k: (x.get("value") if isinstance(x, dict) else x) or 0 for k, x in v.items()}

    def recommended(self):
        """Full runs ask Semantic Scholar for papers like each topic's most valued discoveries (no model calls)."""
        s2 = self.cfg["sources"].get("semantic_scholar") or {}
        if self.mode != "full" or not s2.get("recommend"):
            return []
        vals = self.known_values()
        out = []
        for tid, t in self.topics.items():
            best = sorted((it for it in self.c.items.values() if it["topic"] == tid and vals.get(it["id"], 0) > 0 and scholarly.s2_id(it)),
                          key=lambda it: -vals[it["id"]])[:5]
            if len(best) < 2:
                continue
            try:
                got = (self._mock_recs(tid, best) if self.mock else scholarly.recommendations(best, int(s2.get("per_topic", 3))))
            except Exception as e:
                print(f"  s2rec failed for {tid}: {e}")
                continue
            print(f"  s2rec {len(got):2}  ← like the best of {t['name']}")
            out += [{**c, "topic": tid, "query": f"like the best of {t['name']}", "question": None, "job": "s2rec"} for c in got]
        return out

    def watch_list(self, limit=40):
        """The researchers the engine follows: lead, senior and corresponding authors of its most valued discoveries,
        then anyone it has read more than once. Returns {OpenAlex id: (name, topic)}."""
        vals = self.known_values()
        its = sorted(self.c.items.values(), key=lambda it: (-(vals.get(it["id"]) or 0), it.get("date") or ""))
        count = Counter(a["openalex"] for it in its for a in (it.get("authority") or {}).get("authors") or [] if a.get("openalex"))
        out = {}
        for it in its:
            if (vals.get(it["id"]) or 0) <= 0:
                break
            au = [a for a in (it.get("authority") or {}).get("authors") or [] if a.get("openalex")]
            for a in [x for k, x in enumerate(au) if k in (0, len(au) - 1) or x.get("corresponding")]:
                out.setdefault(a["openalex"], (a.get("name") or "", it["topic"]))
            if len(out) >= limit:
                return dict(list(out.items())[:limit])
        for it in its:
            for a in (it.get("authority") or {}).get("authors") or []:
                if count.get(a.get("openalex"), 0) >= 2 and len(out) < limit:
                    out.setdefault(a["openalex"], (a.get("name") or "", it["topic"]))
        return out

    def watched(self):
        return self.watch_researchers() + self.watch_makers()

    @staticmethod
    def maker_key(m):
        return (hf.key if m.get("host") == "huggingface" else github.key)(m["login"])

    def maker_watch_list(self, limit=20):
        """The makers the engine follows: owners and top contributors of its most valued GitHub projects and Hugging
        Face models and datasets, then anyone behind more than one it read. Returns {key: (login, host, topic)}."""
        vals = self.known_values()
        its = sorted((it for it in self.c.items.values() if (it.get("biblio") or {}).get("makers")),
                     key=lambda it: (-(vals.get(it["id"]) or 0), it.get("date") or ""))
        count = Counter(self.maker_key(m) for it in its for m in it["biblio"]["makers"])
        out = {}
        for it in its:
            if (vals.get(it["id"]) or 0) <= 0:
                break
            for m in it["biblio"]["makers"][:3]:
                out.setdefault(self.maker_key(m), (m["login"], m.get("host") or "github", it["topic"]))
        for it in its:
            for m in it["biblio"]["makers"]:
                if count[self.maker_key(m)] >= 2:
                    out.setdefault(self.maker_key(m), (m["login"], m.get("host") or "github", it["topic"]))
        return dict(list(out.items())[:limit])

    def watch_makers(self):
        """Full runs check what the followed makers have started lately (one GitHub request each, no model calls)."""
        if self.mode != "full":
            return []
        src, out, total = self.cfg["sources"], [], 0
        for host, job, mod, conf in (("github", "ghwatch", github, src.get("github") or {}), ("huggingface", "hfwatch", hf, src.get("huggingface") or {})):
            n = int(conf.get("watch", 0) or 0)
            if not n or not conf.get("enabled"):
                continue
            who = {v[0]: v for v in self.maker_watch_list(int(conf.get("watch_people", 20))).values() if v[1] == host}
            if not who:
                continue
            total += len(who)
            try:
                got = (self._mock_maker_watch(who, host) if self.mock else
                       (github.new_projects if host == "github" else hf.new_items)(
                           list(who), n, is_seen=self.c.is_seen, days=int(conf.get("watch_days", 120)), limit=int(self.b.get("fulltext_chars", 14000))))
            except Exception as e:
                print(f"  {job} failed: {e}")
                continue
            k = 0
            for c in got:
                login = (c.pop("_makers", None) or [None])[0]
                if login not in who or who[login][2] not in self.topics:
                    continue
                out.append({**c, "topic": who[login][2], "query": f"new work by {login}", "question": None, "job": job, "watched": mod.key(login)})
                k += 1
            print(f"  {job} {k:2}  ← new work by {len(who)} followed makers on {'GitHub' if host == 'github' else 'Hugging Face'}")
        self.stats["watch_makers"] = total
        self.stats["watch_projects"] = len(out)
        return out

    def _mock_maker_watch(self, who, host="github"):
        login = next(iter(who))
        if host == "huggingface":
            return [{"url": f"https://huggingface.co/{login}/new-model", "title": f"{login}/new-model: a new open model", "source": "Hugging Face",
                     "text": "DESCRIPTION\nA new open model.", "_reading": "DESCRIPTION\nA new open model.", "published": "2026-12-05",
                     "meta": {"hf": f"{login}/new-model", "hf_kind": "model", "owner": login, "description": "A new open model", "likes": 9,
                              "pushed": "2026-12-10", "authors": [login], "makers": [{"login": login, "type": None, "role": "owner", "host": "huggingface"}]},
                     "_makers": [login]}]
        return [{"url": f"https://github.com/{login}/new-instrument", "title": f"{login}/new-instrument: a new open instrument", "source": "GitHub",
                 "text": "DESCRIPTION\nA new open instrument extending earlier work.", "_reading": "DESCRIPTION\nA new open instrument extending earlier work.",
                 "published": "2026-12-05", "meta": {"github": f"{login}/new-instrument", "owner": login, "owner_type": "User",
                                                     "description": "A new open instrument", "stars": 12, "pushed": "2026-12-10", "authors": [login]},
                 "_makers": [login]}]

    @staticmethod
    def _mock_makers(b):
        mk = [{"login": b["owner"], "type": b.get("owner_type") or "User", "role": "owner", "host": "github"}] if b.get("owner") else []
        return mk + ([{"login": "shared-contributor", "type": "User", "role": "contributor", "commits": 7, "host": "github"}] if mk else [])

    def watch_researchers(self):
        """Full runs check what the followed researchers have published lately (one OpenAlex request, no model calls)."""
        oa = self.cfg["sources"].get("openalex") or {}
        n = int(oa.get("watch", 0) or 0)
        if self.mode != "full" or not n or not oa.get("enabled"):
            return []
        who = self.watch_list()
        if not who:
            return []
        try:
            got = (self._mock_watch(who) if self.mock else scholarly.openalex_by_authors(list(who), n, is_seen=self.c.is_seen))
        except Exception as e:
            print(f"  watch failed: {e}")
            return []
        out = []
        for c in got:
            k = next((a for a in c.pop("_authors", []) if a in who), None)
            if not k or who[k][1] not in self.topics:
                continue
            out.append({**c, "topic": who[k][1], "query": f"new work by {who[k][0]}", "question": None, "job": "watch", "watched": k})
        self.stats["watch_people"] = len(who)
        self.stats["watch_candidates"] = len(out)
        print(f"  watch {len(out):2}  ← new work by {len(who)} followed researchers")
        return out

    def _mock_watch(self, who):
        k, (name, _) = next(iter(who.items()))
        return [{"url": f"https://example.org/watch/{k}", "title": f"New results from {name or k}", "source": "OpenAlex",
                 "text": "A new study by a followed researcher, extending their earlier work. " * 3, "published": "2026-12-05",
                 "meta": {"authors": [name or "W. Example"], "venue": "Mock Letters"}, "_authors": [k]}]

    def _mock_recs(self, tid, best):
        return [{"url": f"https://example.org/s2/{tid}/{b['id']}-{k}", "title": f"Follow-up to {b['title'][:60]} ({k})", "source": "Semantic Scholar",
                 "text": "A follow-up study extending these results with a larger sample. " * 3, "published": "2026-12-01",
                 "meta": {"authors": ["G. Example"], "venue": "Mock Letters", "cited_by": 3}} for k, b in enumerate(best[:2])]

    # ── 3. triage (small model) ────────────────────────────────
    @staticmethod
    def ident_keys(title, url, meta=None):
        """What makes two records the same work without comparing meanings: its arXiv id, its DOI and its title
        (lower case, letters and digits only, at least four words so a short generic title never matches)."""
        from .sources import arxiv_id
        meta = meta or {}
        keys = set()
        ax = meta.get("arxiv_id") or arxiv_id(url or "")
        if ax:
            keys.add("ax:" + re.sub(r"v\d+$", "", str(ax).lower()))
        doi = str(meta.get("doi") or "").lower().removeprefix("https://doi.org/").strip()
        if doi:
            keys.add("doi:" + doi)
        words = re.findall(r"[a-z0-9]+", str(title or "").lower())
        if len(words) >= 4:
            keys.add("t:" + " ".join(words))
        return keys

    def prefilter_plain(self, cands):
        """The duplicate check for a run with no embeddings: a candidate is dropped when its arXiv id, DOI or title is
        already in the corpus or earlier in this run's list. Near-duplicates under other titles get past it; they are
        rarer than exact ones, and the linking stage still sees both once vectors are back."""
        known = set()
        for it in self.c.items.values():
            b = it.get("biblio") or {}
            for t in {it.get("title"), it.get("original_title")}:
                known |= self.ident_keys(t, it.get("url"), b)
        keep, dup_c, dup_b, seen = [], 0, 0, set()
        for x in cands:
            k = self.ident_keys(x.get("title"), x.get("url"), x.get("meta"))
            if k & known:
                dup_c += 1
                self.c.mark_seen(x["url"])
            elif k & seen:
                dup_b += 1
                self.c.mark_seen(x["url"])
            else:
                keep.append(x)
                seen |= k
        self.stats["dup_corpus"], self.stats["dup_batch"] = dup_c, dup_b
        print(f"prefilter (no embeddings): {len(keep)}/{len(cands)} kept ({dup_c} already in the corpus, {dup_b} duplicates "
              "within the run, by arXiv id, DOI or title)")
        return keep

    def prefilter(self, cands):
        """Embed every candidate once (one call per 16) and drop near-duplicates before any model reads them:
        of something already in the corpus, or of another candidate this run. The vectors are reused later."""
        model = self.nim.models.get("embed")
        if not cands or not model or not self.reserve_ok(30):
            return cands
        vecs = self.nim.embed([f"{x['title']}. {clip(x['text'], 600)}" for x in cands], "passage")
        refused = [x for x, v in zip(cands, vecs) if not any(v)]
        if refused:  # the API's content screen refused these: skip them for good
            for x in refused:
                self.c.mark_seen(x["url"])
            self.stats["content_refused"] += len(refused)
            print(f"prefilter: {len(refused)} candidate(s) refused by the API's content screen, skipped")
            cands, vecs = map(list, zip(*[(x, v) for x, v in zip(cands, vecs) if any(v)])) if len(refused) < len(cands) else ([], [])
            if not cands:
                return cands
        V = np.vstack([np.asarray(v, dtype=np.float32) / (np.linalg.norm(v) or 1) for v in vecs])
        ids, M = self.c.vectors(model)
        near = (V @ M.T).max(1) if len(ids) and M.shape[1] == V.shape[1] else np.zeros(len(cands))
        keep, kept_v, dup_c, dup_b = [], [], 0, 0
        for x, v, nv, raw in zip(cands, V, near, vecs):
            if nv >= self.b.get("dup_corpus", 0.93):
                dup_c += 1
                self.c.mark_seen(x["url"])
                continue
            if kept_v and max(float(v @ k) for k in kept_v) >= self.b.get("dup_batch", 0.95):
                dup_b += 1
                self.c.mark_seen(x["url"])
                continue
            x["cvec_raw"] = raw
            keep.append(x)
            kept_v.append(v)
        self.stats["dup_corpus"], self.stats["dup_batch"] = dup_c, dup_b
        print(f"prefilter: {len(keep)}/{len(cands)} kept ({dup_c} already in the corpus, {dup_b} duplicates within the run)")
        return keep

    @staticmethod
    def salvage_scores(text):
        """Recover the complete {"i", "score", ...} entries from a triage reply cut off mid-list; the first
        entry for each candidate wins, so a draft in the model's reasoning never overrides its answer."""
        seen = {}
        for obj in re.findall(r"\{[^{}]*\}", text or ""):
            try:
                sc = json.loads(obj)
                k, v = int(sc["i"]), float(sc["score"])
            except (ValueError, KeyError, TypeError):
                continue
            if 0 <= v <= 10:
                seen.setdefault(k, {"i": k, "score": v, "reason": str(sc.get("reason", ""))})
        return {"scores": list(seen.values())} if seen else None

    def _score_chunk(self, chunk, t, qline, role="triage"):
        def tag(x):
            m = x.get("meta") or {}
            v = f", published in {m['venue']}" if m.get("venue") else ""
            when = CUR.age_label(x)
            rc = CUR.recent_citations(x)
            sw = (f", software project, {m.get('stars', 0)} stars, last updated {m.get('pushed', '?')}" if m.get("github") else
                  f", {m.get('hf_kind', 'model')} on Hugging Face, {m.get('likes', 0)} likes, last updated {m.get('pushed', '?')}" if m.get("hf") else "")
            return (f"{x['source']}{v}{sw}{', ' + when if when else ''}{', cited ' + str(m['cited_by']) + 'x' if m.get('cited_by') else ''}"
                    f"{f' ({rc} in the last two years)' if rc else ''}")
        lines = "\n".join(f"[{k}] ({tag(x)}) {x['title']} - {clip(x['text'], 350)}" for k, x in enumerate(chunk))
        try:
            res = self.nim.chat(
                role, "triage", P.TRIAGE_SYS,
                P.TRIAGE_USER.format(topic=t["name"], description=t["description"], question_line=qline, candidates=lines),
                max_tokens=(150 + 60 * len(chunk)) if role == "triage" else 3000 + 120 * len(chunk), temperature=0.1, meta={"n": len(chunk)},
                salvage=self.salvage_scores)
        except ContentRejected:
            if len(chunk) == 1:
                print(f"  triage: content screen refused {chunk[0]['title'][:70]!r}, skipped")
                self.stats["content_refused"] += 1
                return 0
            h = len(chunk) // 2  # find the refused candidate rather than lose the whole chunk
            return self._score_chunk(chunk[:h], t, qline, role) + self._score_chunk(chunk[h:], t, qline, role)
        except ValueError as e:
            print(f"  triage chunk skipped: {e}")
            return 0
        except RuntimeError as e:
            # Every model for the role timed out or is unavailable: skip this chunk. What stays unscored is picked up
            # by the rescue below (the strongest model scores a shortlist), so a slow model never stops the run.
            if not NIM.model_failed(e):
                raise
            print(f"  triage chunk skipped: {e}")
            self.stats["triage_model_failed"] += 1
            return 0
        got = 0
        for sc in res.get("scores", []):
            try:
                k = int(sc.get("i", -1))
                if 0 <= k < len(chunk):
                    chunk[k]["triage"] = float(sc.get("score", 0))
                    chunk[k].pop("_cur_applied", None)
                    chunk[k]["triage_reason"] = str(sc.get("reason", ""))[:120]
                    got += 1
            except (TypeError, ValueError, AttributeError):
                pass
        return got

    def score_candidates(self, cands, mark_seen=True):
        """Triage scores (0-10) from the triage model, in chunks of 12 per topic or question. Fast models sometimes
        skip candidates in a long list; those are asked about again once, in a shorter list, rather than dropped."""
        groups = defaultdict(list)
        for cand in cands:
            groups[(cand.get("topic"), cand.get("question"))].append(cand)
        qtext = {q["id"]: q["text"] for q in self.c.questions}
        ctx = {}
        for (topic, qid), group in groups.items():
            t = self.topics.get(topic) or {"name": "Open question", "description": qtext.get(qid, "")}
            qline = f"Open question being chased: {qtext[qid]}" if qid in qtext else ""
            for x in group:
                ctx[id(x)] = ((topic, qid), t, qline)
            for i in range(0, len(group), 12):
                if not self.reserve_ok(25):
                    break
                self._score_chunk(group[i : i + 12], t, qline)
            missed = [x for x in group if x.get("triage") is None]
            for i in range(0, len(missed), 6):
                if not self.reserve_ok(25):
                    break
                self._score_chunk(missed[i : i + 6], t, qline)
        unscored = [x for x in cands if x.get("triage") is None]
        # Rescue: when the triage models fail on most of a run (all down, or all thinking past their room), the strongest
        # model scores a shortlist (each group's best search matches, round-robin), so the run still reads its best.
        if len(unscored) >= 6 and len(unscored) > 0.5 * len(cands) and self.reserve_ok(30):
            per = defaultdict(list)
            for x in unscored:
                per[ctx[id(x)][0]].append(x)
            short, lists = [], list(per.values())
            want = max(8, 2 * int(self.b.get("max_new_items_per_run", 10)))
            while len(short) < want and any(lists):
                for g in lists:
                    if g and len(short) < want:
                        short.append(g.pop(0))
            by = defaultdict(list)
            for x in short:
                by[ctx[id(x)][0]].append(x)
            print(f"triage rescue: {len(unscored)}/{len(cands)} unscored; the strongest model scores {len(short)} of them")
            for group in by.values():
                _, t, qline = ctx[id(group[0])]
                for i in range(0, len(group), 10):
                    if not self.reserve_ok(25):
                        break
                    self._score_chunk(group[i : i + 10], t, qline, role="understand")
            self.stats["triage_rescued"] = sum(x.get("triage") is not None for x in short)
        if mark_seen:
            for x in cands:
                if x.get("triage") is not None:
                    self.c.mark_seen(x["url"])
        self.stats["triage_unscored"] = sum(x.get("triage") is None for x in cands)
        return ctx

    def rescore_shortlist(self, cands, ctx):
        """Only a handful of candidates are read per run, so the decision near the top matters most: the strongest
        model re-scores the shortlist (everything the fast model put at or near the bar)."""
        thr = float(self.b.get("triage_threshold", 6))
        limit = int(self.b.get("max_new_items_per_run", 10))
        margin, mult = float(self.b.get("triage_margin", 1.0)), float(self.b.get("shortlist_mult", 3.0))
        short = sorted((x for x in cands if (x.get("triage") or 0) >= thr - margin), key=lambda x: -x["triage"])[: max(8, int(mult * limit))]
        if not short or not self.b.get("triage_rescore", True) or not self.reserve_ok(30):
            return
        if self.nim.models.get("triage") == self.nim.models.get("understand"):
            return  # triage already ran on the strongest model (the fast ones are down): asking it twice adds nothing
        for x in short:
            x["triage_fast"] = x["triage"]
        groups = defaultdict(list)
        for x in short:
            groups[ctx[id(x)][0]].append(x)
        for group in groups.values():
            _, t, qline = ctx[id(group[0])]
            for i in range(0, len(group), 10):
                if not self.reserve_ok(25):
                    break
                self._score_chunk(group[i : i + 10], t, qline, role="understand")
        CUR.apply(short, self.cfg.get("currency"))
        moved = sum((x["triage"] >= thr) != (x["triage_fast"] >= thr) for x in short)
        self.rescore_pairs += [(x["triage_fast"], x["triage"]) for x in short if x.get("triage") is not None]
        self.stats["triage_rescored"], self.stats["triage_flipped"] = len(short), moved
        print(f"rescore: strongest model re-scored {len(short)} shortlisted candidates; {moved} changed side of the bar")

    def triage(self, cands):
        try:
            cands = self.prefilter(cands)
        except RuntimeError as e:
            if not NIM.model_failed(e):
                raise
            if not self.b.get("read_without_embeddings", True):
                # The old way: reading waits. The candidates are not marked seen, so searches can bring them back; the
                # picks carried from the last run stay.
                print(f"::warning::reading waits for the next run: no embedding this run ({str(e)[:80]})")
                self.stats["read_waited"] = len(cands)
                self.carry_over([c for c in cands if c.get("carried")])
                return []
            # A discovery is linked, placed on the meaning map and matched to questions by its vector. Without one this
            # run, it is still read and saved: duplicates are checked by arXiv id, DOI and title instead, and the next run
            # with embeddings gives it a vector, links it and places it (migrate_embeddings). An embedding model that is
            # down for days no longer stops the library growing (19-21 Dec 2026: 15 runs added nothing).
            print(f"::warning::no embeddings this run ({str(e)[:80]}): reading goes on; the word index proposes "
                  "links for what is read, and it is placed by meaning once embeddings are back")
            self.stats["read_unembedded"] = 1
            cands = self.prefilter_plain(cands)
        ctx = self.score_candidates(cands, mark_seen=False)
        # The model judged content; how current and active the work is adjusts the score (engine/currency.py).
        CUR.apply(cands, self.cfg.get("currency"))
        self.rescore_shortlist(cands, ctx)
        CUR.apply(cands, self.cfg.get("currency"))
        adj = [x["currency"] for x in cands if x.get("currency") is not None]
        if adj:
            self.stats["currency_mean"] = round(sum(adj) / len(adj), 2)
            self.stats["currency_lowered"] = sum(a < 0 for a in adj)
            print(f"currency: mean adjustment {self.stats['currency_mean']:+.2f}; {self.stats['currency_lowered']} of {len(adj)} lowered for age")
        self.update_gate(cands)
        thr = float(self.b.get("triage_threshold", 6))
        good = sorted((x for x in cands if x.get("triage", 0) >= thr), key=lambda x: -x["triage"])
        if good and self.reserve_ok(22):
            good = good[:48]
            missing = [x for x in good if not x.get("cvec_raw")]
            try:
                for x, v in zip(missing, self.nim.embed([f"{x['title']}. {clip(x['text'], 600)}" for x in missing], "passage")):
                    x["cvec_raw"] = v
            except EmbeddingDown as e:
                print(f"taste: not blended in this run ({e})")
            vecs = [x["cvec_raw"] for x in good] if all(x.get("cvec_raw") for x in good) else None
            p, w = (self.L.taste_predict(vecs, self.nim.models["embed"]) if vecs else None), self.L.taste_weight()
            if p is not None:
                used = self.build_taste(good, p)  # ranks by these; the learned score itself is kept as it is
                for x, pi, ui in zip(good, p, used):
                    x["taste_p"] = round(float(pi), 3)
                    x["blend"] = (1 - w) * x["triage"] / 10 + w * ui
                good.sort(key=lambda x: -x["blend"])
                print(f"taste: learned filter blended in at weight {w:.2f}")
        deficit = self.deficits()
        good += self.reserve_underfilled(good, cands, thr, deficit)
        picked = self.pick_reads(good, deficit)
        extra = self.build_slot(picked, good, thr)
        self.stats["passed_triage"] = len(good)
        for x in cands:
            if x.get("triage") is not None:
                self.c.mark_seen(x["url"])
        print(f"triage: {len(good)}/{len(cands)} passed, keeping {len(picked)}"
              + (f" ({len(extra)} in project, model and dataset slots)" if extra else ""))
        return picked

    def pick_reads(self, good, deficit):
        """Which of the candidates that passed triage are read this run."""
        # Round-robin across topics/questions so one busy topic can't crowd out the rest.
        # Question buckets come first, so evidence for open questions is read before general browsing.
        buckets = defaultdict(list)
        for x in sorted(good, key=lambda x: not x.get("question")):
            buckets[x.get("question") or x.get("topic")].append(x)
        # No topic may take more than half a run's slots (a busy arXiv feed would otherwise crowd out the rest).
        # Priority topics (weight above 1) come first in each round and take that many picks per round.
        weight = lambda k: max(1, int(round(float(self.topics.get(k, {}).get("weight") or 1)))) if k in self.topics else 1
        # Questions first; then the domains furthest behind their share of the search; then by weight.
        order = sorted(buckets, key=lambda k: (not str(k).startswith("q-"), not buckets[k][0].get("underfilled"), -round(deficit.get(k, 0), 2), -weight(k)))
        picked, limit = [], int(self.b.get("max_new_items_per_run", 10))
        cap, per = max(1, -(-limit // 2)), Counter()
        # Questions take at most question_share of the reads (rounded up): their evidence is read first, but what the
        # engine happens to be asking must not set the whole library's course. Slots left once everything else that
        # passed has been read go back to them.
        qcap, qn = max(1, math.ceil(limit * float(self.b.get("question_share", 0.34)))), 0
        for spill in (False, True):
            while len(picked) < limit and any(buckets.values()):
                n0 = len(picked)
                for k in order:
                    isq = str(k).startswith("q-")
                    for _ in range(weight(k)):
                        while buckets[k] and per[buckets[k][0].get("topic")] >= cap and not buckets[k][0].get("question"):
                            buckets[k].pop(0)
                        if buckets[k] and len(picked) < limit and (spill or not isq or qn < qcap):
                            x = buckets[k].pop(0)
                            per[x.get("topic")] += 1
                            qn += isq
                            picked.append(x)
                if len(picked) == n0:
                    break
        self.stats["question_reads"] = qn
        return picked

    def reserve_underfilled(self, good, cands, thr, deficit):
        """Domains whose share of the library trails their share of search get a reserved slot: if none of their
        candidates cleared the bar, their best one may still be read when it falls just short of it."""
        margin, nres = float(self.b.get("underfilled_margin", 1)), int(self.b.get("underfilled_slots", 1))
        extra = []
        for k in [k for k, d in sorted(deficit.items(), key=lambda kv: -kv[1]) if d >= 0.05][:nres]:
            if any(x.get("topic") == k for x in good):
                continue
            near = sorted((x for x in cands if x.get("topic") == k and not x.get("question") and thr - margin <= x.get("triage", 0) < thr),
                          key=lambda x: -x["triage"])
            if near:
                near[0]["underfilled"] = True
                extra.append(near[0])
                self.stats["underfilled_slots"] += 1
                print(f"underfilled: {k} ({deficit[k]:+.0%} behind its share) reads {near[0]['title'][:70]!r} at {near[0]['triage']}")
        return extra

    def deficits(self):
        """Per domain: its share of the search weight minus its share of the library (positive = underfilled)."""
        w = {k: max(1.0, float(t.get("weight") or 1)) for k, t in self.topics.items()}
        have = Counter(it["topic"] for it in self.c.items.values())
        W, N = sum(w.values()) or 1, max(1, sum(have[k] for k in w))
        return {k: w[k] / W - have[k] / N for k in w}

    # ── 4. understand (mid model) ──────────────────────────────
    def _project_text(self, m, refs=True):
        """A GitHub project's or Hugging Face model's reading text, fetched again ("" when it can't be). With refs, the
        papers it points to are stored on `m`."""
        limit = int(self.b.get("fulltext_chars", 14000))
        if m.get("github"):
            body, got = github.readme(m["github"], limit)
            text = github.reading_text(m, body) if body else ""
        elif m.get("hf"):
            body, ax = hf.card(m["hf"], m.get("hf_kind", "model"), limit)
            text = hf.reading_text(m, body) if body else ""
            got = {"arxiv": list(dict.fromkeys((m.get("papers") or {}).get("arxiv", []) + ax))[:3]} if ax else {}
        else:
            return ""
        if refs and got:
            m["papers"] = got
        return text

    def _read(self, cand, topic_hint):
        """Ask the understand model for a structured research note on one source."""
        text, depth = cand["text"], "abstract" if cand["source"] == "arXiv" else "summary"
        ax = (cand.get("meta") or {}).get("arxiv_id")
        ax_url = cand["url"] if cand["source"] == "arXiv" else (f"https://arxiv.org/abs/{ax}" if ax else None)
        full = "" if self.mock or not ax_url else arxiv_fulltext(ax_url, int(self.b.get("fulltext_chars", 14000)))
        if cand["source"] in ("GitHub", "Hugging Face"):
            reading = cand.get("_reading")
            if reading is None and not self.mock:
                m = cand.setdefault("meta", {})
                reading = self._project_text(m)
            if reading:
                text, depth = reading, "readme" if cand["source"] == "GitHub" else "card"
        elif full:
            text, depth = f"ABSTRACT\n{cand['text']}\n\nFULL TEXT (selected sections)\n{full}", "full text"
        elif not self.mock and len(text) < 500 and cand["source"] not in ("arXiv", "Wikipedia", "OpenAlex", "Semantic Scholar"):
            page = fetch_page_text(cand["url"])
            if page:
                text, depth = (text + "\n\n" + page).strip(), "page"
        if not str(text or "").strip():
            raise ValueError("no source text available for reading")
        cand["read_depth"] = depth
        self.stats[f"read_{depth.replace(' ', '_')}"] += 1
        t = self.topics.get(topic_hint)
        topic_line = f"{t['name']} - {t['description']}" if t else "(choose the best fit)"
        m = cand.get("meta") or {}
        biblio = ""
        if m.get("authors"):
            biblio += f"Authors: {', '.join(m['authors'][:12])}{' et al.' if len(m['authors']) > 12 else ''}\n"
        if m.get("categories"):
            biblio += f"Categories: {', '.join(m['categories'])}\n"
        if m.get("comment"):
            biblio += f"Comment: {m['comment']}\n"
        if m.get("github"):
            biblio += (f"Software project on GitHub: {m['github']}" + (f", written in {m['language']}" if m.get("language") else "")
                       + f", {m.get('stars', 0)} stars, created {m.get('created', '?')}, last updated {m.get('pushed', '?')}"
                       + (f", licence {m['license']}" if m.get("license") else "") + "\n")
        if m.get("hf"):
            biblio += (f"{'Dataset' if m.get('hf_kind') == 'dataset' else 'Model'} on Hugging Face: {m['hf']}"
                       + (f", task {m['pipeline']}" if m.get("pipeline") else "") + (f", library {m['library']}" if m.get("library") else "")
                       + f", {m.get('likes', 0)} likes, {m.get('downloads', 0)} downloads last month, created {m.get('created', '?')}, last updated {m.get('pushed', '?')}"
                       + (f", licence {m['license']}" if m.get("license") else "") + "\n")
        if m.get("github") or m.get("hf"):
            refs = [f"arXiv:{a}" for a in (m.get("papers") or {}).get("arxiv", [])] + [f"DOI {d}" for d in (m.get("papers") or {}).get("doi", [])]
            if refs:
                biblio += f"It points to: {', '.join(refs)}\n"
        if m.get("journal_ref"):
            biblio += f"Published in: {m['journal_ref']}\n"
        elif m.get("venue"):
            biblio += f"Published in: {m['venue']}{' (' + str(m['year']) + ')' if m.get('year') else ''}\n"
        res = self.nim.chat(
            "understand", "understand", P.UNDERSTAND_SYS,
            P.UNDERSTAND_USER.format(topic=topic_line, source=cand["source"], title=cand["title"], biblio=biblio, depth=depth,
                                     text=clip(text, int(self.b.get("fulltext_chars", 14000)) + 3000))
            + "\nAlso include \"topic\": the id of the domain this work is mainly about, from this list:\n"
            + "\n".join(f"- {k}: {v['name']} - {v['description']}" for k, v in self.topics.items())
            + "\nFile by what the work studies, not by the methods it uses: a model that predicts weather is 'earth', one "
              "that folds proteins is 'life', even though both are machine learning; 'latent' is for AI itself (how models "
              "learn, represent, reason and fail). 'mind' is for biological brains and minds, including comparisons of brains "
              "with AI models; 'quantum' is quantum technology and information (qubits, algorithms, error correction, networks, "
              "sensing), while what quantum theory says about reality is 'reality', and so is entanglement measured in particle "
              "collisions. Use 'wonder' only for work that fits no domain.",
            max_tokens=6000, temperature=0.3, meta={"title": cand["title"]})
        return res, text

    @staticmethod
    def _research_fields(res):
        """Normalise the model's research note into the item schema (v2)."""
        def strs(key, n, size=400):
            v = res.get(key) or []
            v = v if isinstance(v, list) else [v]
            return [clip(str(x).strip(), size) for x in v if str(x).strip()][:n]

        def terms(key, n):
            out = []
            for x in strs(key, n + 3, 60):
                x = norm_concept(x)
                if x and x not in out:
                    out.append(x)
            return out[:n]

        ev = res.get("evidence") if isinstance(res.get("evidence"), dict) else {}
        nov = res.get("novelty") if isinstance(res.get("novelty"), dict) else {}
        pick = lambda v, allowed, d: next((a for a in allowed if a in str(v or "").lower()), d)
        return {
            "schema": 2,
            "summary": res["summary"].strip() if isinstance(res.get("summary"), str) else "",
            "why_it_matters": str(res.get("why_it_matters", "")).strip(),
            "research_question": clip(str(res.get("research_question") or "").strip(), 400),
            "method": clip(str(res.get("method") or "").strip(), 800),
            "findings": strs("findings", 5),
            "evidence": {
                "type": pick(ev.get("type"), ("experiment", "simulation", "theory", "benchmark", "observational", "review",
                                              "case study", "software", "dataset", "opinion", "reference"), "unspecified"),
                "strength": pick(ev.get("strength"), ("strong", "moderate", "preliminary", "anecdotal"), "preliminary"),
                "rationale": clip(str(ev.get("rationale") or ""), 300),
            },
            "limitations": strs("limitations", 3),
            "novelty_level": pick(nov.get("level"), ("incremental", "notable", "significant", "landmark"), "incremental"),
            "novelty_rationale": clip(str(nov.get("rationale") or ""), 300),
            "key_claims": strs("key_claims", 4, 300),
            "concepts": terms("concepts", 7),
            "techniques": terms("techniques", 4),
            "fields": terms("fields", 3),
            "places": geo.clean_places(res.get("places")),
            "eli5": clip(str(res.get("eli5") or "").strip(), 400),
            "questions": strs("questions", 3, 300),
            "kind": str(res.get("kind", "article")).split("|")[0].strip() or "article",
        }

    def understand(self, cand):
        res, text = self._read(cand, cand.get("topic"))
        iid = Corpus.item_id(cand["url"])
        title = clip(str(res.get("title") or cand["title"]), 120)
        topic = res.get("topic") if res.get("topic") in self.topics else (cand.get("topic") if cand.get("topic") in self.topics else list(self.topics)[0])
        meta = dict(cand.get("meta") or {})
        found_auth = meta.pop("authority", None)
        it = {
            "id": iid,
            "slug": f"{slugify(title, 50)}-{iid[:6]}",
            "url": cand["url"],
            "discussion": cand.get("discussion"),
            "source": cand["source"],
            "published": cand.get("published", ""),
            "added": iso(),
            "date": today(),
            "topic": topic,
            "found_via": {"query": cand.get("query"), "question": cand.get("question")},
            "title": title,
            "original_title": cand["title"],
            "biblio": meta,
            # arXiv abstracts are openly licensed metadata; keep them for reference. Other text is not stored.
            "abstract": clip(cand["text"], 3000) if cand["source"] == "arXiv" else "",
            "read_depth": cand.get("read_depth"),
            "triage_score": cand.get("triage_model", cand.get("triage")),
            "currency": cand.get("currency"),
            "triage_reason": cand.get("triage_reason", ""),
            "taste_p": cand.get("taste_p"),
            "arm": cand.get("arm"),
            "pull": cand.get("pull"),
            "cvec": vec_encode(cand["cvec_raw"]) if cand.get("cvec_raw") else None,
            "understand_model": self.nim.models.get("understand"),
            "links": [],
            "answers": [],
        }
        if found_auth:
            it["authority"] = found_auth
        if cand.get("job") in ("oalex", "s2rec", "watch", "gh", "ghwatch", "hf", "hfwatch"):
            it["found_via"]["service"] = {"oalex": "OpenAlex search", "s2rec": "Semantic Scholar recommendations", "watch": "Researcher watch (OpenAlex)",
                                          "gh": "GitHub search", "ghwatch": "Maker watch (GitHub)", "hf": "Hugging Face search",
                                          "hfwatch": "Maker watch (Hugging Face)"}[cand["job"]]
        if it["biblio"].get("github"):
            if not self.mock and self.reserve_ok(16):
                github.observe_revision(it["biblio"])
            n = int((self.cfg["sources"].get("github") or {}).get("contributors", 4))
            mk = self._mock_makers(it["biblio"]) if self.mock else github.makers(it["biblio"], n)
            if mk:
                it["biblio"]["makers"] = mk
                it["biblio"]["authors"] = [m["login"] for m in mk]
        if cand.get("watched"):
            it["found_via"]["person"] = cand["watched"]
        it.update(self._research_fields(res))
        if not has_note(it):
            raise ValueError("reading produced no usable research note")
        it["claim_check"] = claims.check(it, text, cand.get("read_depth"))
        it["claim_support"] = claims.support(it["key_claims"], res.get("support"), text, cand.get("read_depth"))
        return it

    # ── 4b. deepen: bring older items up to the current research schema ──
    def deepen_queue(self):
        """Older discoveries on the old schema first, then arXiv papers only read from their abstract, then notes written
        by a small fallback model. Among the rest, the ones that have earned value come first."""
        weak = set(self.cfg["models"].get("triage") or [])
        shallow = lambda it: ((it.get("source") == "arXiv" and it.get("read_depth") != "full text" and not it.get("fulltext_tried"))
                              or (it.get("understand_model") in weak and not it.get("reread_strong")))
        vals = self.known_values()
        return sorted((it for it in self.c.items.values() if has_note(it) and (it.get("schema", 1) < 2 or shallow(it))),
                      key=lambda it: (it.get("schema", 1) >= 2, -vals.get(it["id"], 0), it["added"]))

    def relink_queue(self):
        # Discoveries with no link that were checked before `relink_since` go round again: while the similarity bar was
        # self-tuned up to 0.58, most had no neighbour close enough to be put to the model at all.
        since = self.c.state.setdefault("relink_since", iso())
        return sorted((it for it in self.c.items.values() if it.get("vec") and it.get("embed_model") == self.nim.models["embed"]
                       and has_note(it) and (not it.get("linked") or (it["linked"] < since and not it.get("links")))),
                      key=lambda it: it["added"], reverse=True)

    def deepen(self):
        n = int((self.cfg.get("deepen") or {}).get("per_run", 4))
        weak = set(self.cfg["models"].get("triage") or [])
        old = self.deepen_queue()[:n]
        if not old:
            return
        from .sources import arxiv_id, arxiv_lookup
        recs = {}
        ids = [arxiv_id(it["url"]) for it in old if arxiv_id(it["url"])]
        if ids and not self.mock:
            try:
                recs = arxiv_lookup(ids)
            except Exception as e:
                print(f"  deepen: arXiv lookup failed: {e}")
        done = 0
        for it in old:
            if not self.reserve_ok(14):
                break
            rec = recs.get(arxiv_id(it["url"]) or "")
            cand = rec or {"url": it["url"], "title": it.get("original_title") or it["title"], "source": it["source"],
                           "text": f"{it['summary']} {it.get('why_it_matters', '')} Claims: {'; '.join(it.get('key_claims', []))}",
                           "meta": it.get("biblio") or {}}
            try:
                res, text = self._read(cand, it["topic"])
            except ValueError as e:
                print(f"  deepen failed: {e}")
                continue
            fields = self._research_fields(res)
            if not has_note(fields):
                continue
            if not rec:  # no fresh source text: keep the original summary rather than a summary of a summary
                fields.pop("summary", None)
                fields["evidence"]["rationale"] = (fields["evidence"]["rationale"] + " (Graded from the engine's earlier notes.)").strip()
            it.update(fields)
            if rec:
                it["biblio"] = rec.get("meta") or {}
                it["abstract"] = clip(rec["text"], 3000)
                it["published"] = it.get("published") or rec.get("published", "")
            it["read_depth"] = cand.get("read_depth")
            if self.nim.models.get("understand") not in weak:
                it["reread_strong"] = iso()
            if it.get("source") == "arXiv" and cand.get("read_depth") != "full text":
                it["fulltext_tried"] = iso()  # no HTML version (yet); don't ask again every run
            it["understand_model"] = self.nim.models.get("understand")
            it["deepened"] = iso()
            if rec:  # checked against the paper; notes graded from the engine's own notes have no source to check
                it["claim_check"] = claims.check(it, text, cand.get("read_depth"))
                it["claim_support"] = claims.support(it["key_claims"], res.get("support"), text, cand.get("read_depth"))
            else:
                it.pop("claim_check", None)
                it.pop("claim_support", None)  # claims rewritten from the engine's own notes: traced later against the source
            self.c.touch(it["id"])
            done += 1
        full = sum(it.get("read_depth") == "full text" for it in old[:done])
        self.gain["deepen"] += 0.4 * full + 0.2 * (done - full)
        self.units["deepen"] += done
        if done:
            print(f"deepen: re-read {done} older discoveries ({sum(it.get('read_depth') == 'full text' for it in old[:done])} from full text)")

    # ── 4c. claim check: numbers in older notes against their source text ──
    def verify_claims(self):
        """Backfill the number check for discoveries read before it existed. No model calls: it fetches the text the
        note was written from (the arXiv full text or abstract, or the web page) and compares the numbers."""
        n = int((self.cfg.get("claim_check") or {}).get("per_run", 20))
        todo = sorted((it for it in self.c.items.values() if not it.get("claim_check")), key=lambda it: it["added"], reverse=True)
        # Flags from an older checker are checked again against the same kind of text: it may have learnt the way the
        # source writes a number ("8.2 ka" for 8,200 years). A note checked against a summary cannot be fetched again.
        todo += [it for it in self.c.items.values() if (it.get("claim_check") or {}).get("missing")
                 and int(it["claim_check"].get("v") or 1) < claims.V and it.get("read_depth") in ("full text", "abstract", "page")]
        todo = todo[:n]
        if not todo:
            return
        tally = Counter()
        for it in todo:
            if time.time() - self.t0 > float(self.b.get("max_minutes", 40)) * 60 * 0.5:
                break  # the backfill is never worth a discovery; it waits for the next run
            depth = it.get("read_depth")
            text, _ = self._source_text(it, summary=False)
            if (depth == "full text" or it.get("claim_check")) and not text:
                continue  # the text was unreachable this time; try again next run rather than check less of it
            it["claim_check"] = claims.check(it, text, depth if text else None)
            self.c.touch(it["id"])
            tally["flagged" if it["claim_check"]["missing"] else "clean" if text else "no source"] += 1
        if tally:
            print("claim check: " + ", ".join(f"{v} {k}" for k, v in tally.items()))

    def _source_text(self, it, summary=True):
        """The text a discovery's note was written from, fetched again (only the arXiv abstract is stored), laid out as
        at reading: the abstract, then the full text's sections. (text, what it is); text is "" when unreachable. With
        `summary`, a note written from a scholarly index's summary gets that summary back from OpenAlex."""
        depth, ab = it.get("read_depth"), it.get("abstract") or ""
        if self.mock:
            return ab or it.get("summary", ""), depth
        if depth == "full text":
            full = arxiv_fulltext(it["url"] if it.get("source") == "arXiv" else
                                  f"https://arxiv.org/abs/{(it.get('biblio') or {}).get('arxiv_id', '')}",
                                  int(self.b.get("fulltext_chars", 14000)))
            time.sleep(1)  # arXiv asks automated clients to pace their requests
            return (f"ABSTRACT\n{ab}\n\nFULL TEXT (selected sections)\n{full}" if full else ""), depth
        if depth == "abstract":
            return ab, depth
        if depth in ("readme", "card"):
            return self._project_text(dict(it.get("biblio") or {}), refs=False), depth
        if depth == "page":
            return fetch_page_text(it["url"]), depth
        oa = str((it.get("biblio") or {}).get("openalex") or "").rsplit("/", 1)[-1]
        if summary and depth == "summary" and re.fullmatch(r"W\d+", oa):
            try:
                w = http_get(f"https://api.openalex.org/works/{oa}", params={"select": "abstract_inverted_index"}).json()
            except Exception:
                return "", depth
            return scholarly._abstract(w.get("abstract_inverted_index")), "abstract"
        return "", depth

    def trace_claims(self):
        """Trace each key claim of older discoveries to the sentence of the source that supports it (discoveries read
        now are traced as they are read). The reading model copies a sentence per claim; claims.support checks it is in
        the text word for word. What answers rest on first, then other evidence for questions, then the newest; a few a
        run, one discovery to a call."""
        cfg = self.cfg.get("claim_check") or {}
        tries = int(cfg.get("trace_tries", 2))
        cited = {k for q in self.c.questions for k in ((q.get("answer") or {}).get("cited") or [])}
        evidence = {k for q in self.c.questions for k in q.get("evidence") or []}
        tier = lambda it: 0 if it["id"] in cited else 1 if it["id"] in evidence else 2
        # A discovery whose reply failed this many times is set aside (still shown as not traced yet, never as lacking
        # support): it would otherwise head the list every run and stop tracing for good.
        todo = sorted((it for it in self.c.items.values() if it.get("key_claims") and "claim_support" not in it
                       and it.get("trace_tries", 0) < tries), key=lambda it: (tier(it), [-ord(ch) for ch in it["added"]]))[: int(cfg.get("trace_per_run", 5))]
        self.stats["trace_evidence_first"] = sum(1 for it in todo if tier(it) < 2)
        tally = Counter()
        for it in todo:
            if not self.late_ok(0.6) or not self.reserve_ok(6):
                break  # never worth a discovery; it waits for the next run
            text, depth = self._source_text(it)
            if not text:
                if it.get("read_depth") in ("full text", "page"):
                    continue  # unreachable this time; try again next run
                it["claim_support"] = claims.support(it["key_claims"], [], "", None)  # nothing kept to trace against
                self.c.touch(it["id"])
                tally["no source text"] += 1
                continue
            listing = "\n".join(f"{i + 1}. {c}" for i, c in enumerate(it["key_claims"]))
            try:
                res = self.nim.chat("understand", "trace", P.TRACE_SYS,
                                    P.TRACE_USER.format(depth=depth, text=clip(text, int(self.b.get("fulltext_chars", 14000)) + 3000), claims=listing),
                                    max_tokens=1200 + 350 * len(it["key_claims"]), temperature=0.1, meta={"n": len(it["key_claims"]), "text": text})
            except ValueError as e:  # this discovery's reply did not fit or did not parse: the next one may well work
                it["trace_tries"] = it.get("trace_tries", 0) + 1
                self.c.touch(it["id"])
                left = "set aside" if it["trace_tries"] >= tries else "trying again next run"
                print(f"  claim tracing failed on “{clip(it['title'], 60)}”: {str(e)[:100]}; {left}")
                tally["failed"] += 1
                continue
            except RuntimeError as e:  # no model answers this run: the rest would fail the same way
                print(f"  claim tracing stopped: {str(e)[:120]}; the rest wait for the next run")
                break
            it["claim_support"] = claims.support(it["key_claims"], (res or {}).get("support"), text, depth)
            self.c.touch(it["id"])
            got = it["claim_support"]["items"]
            tally["traced"] += sum(1 for x in got if x["found"])
            tally["quoted but not in the text"] += sum(1 for x in got if x["quote"] and not x["found"])
            tally["no single sentence"] += sum(1 for x in got if not x["quote"])
        if tally:
            print("claim tracing: " + ", ".join(f"{v} {k}" for k, v in tally.items()))

    # ── 5. embed + 6. connect ──────────────────────────────────
    # ── domains: re-filing after the domain list changes ───────
    DOMAIN_RULES = "2026-12-21"   # change when the rules below change, so they are applied once more
    QUANTUM_RE = re.compile(r"\bqubits?\b|quantum[- ](?:comput|error[- ]correct|algorithm|circuit|network|key distribution|processor|advantage|memor|sensing|simulat|information)", re.I)
    # Entanglement measured in particle collisions is particle physics that borrows quantum information's words: it
    # stays in Fundamental physics unless its title is about quantum technology itself (rules of 2026-12-21).
    COLLIDER_RE = re.compile(r"\bLHC\b|collider|\bquarks?\b|\bhadrons?\b|\bBelle\b", re.I)
    WHY_QUANTUM = "quantum computing or information (its title and concepts, or OpenAlex topic and arXiv category)"
    WHY_MIND = "brain science (OpenAlex field or arXiv category)"
    WHY_AI = "AI is what it studies (arXiv category and OpenAlex subfield agree)"
    RULE_WHYS = (WHY_QUANTUM, WHY_MIND, WHY_AI)   # moves a later version of the rules may take back
    AI_CATS = {"cs.LG", "cs.AI", "cs.CL", "cs.CV", "stat.ML"}
    AI_SUBFIELDS = {"Artificial Intelligence", "Computer Vision and Pattern Recognition"}

    @classmethod
    def collider(cls, it):
        a, b = it.get("authority") or {}, it.get("biblio") or {}
        return (b.get("primary_category") == "hep-ex" or "particle physics" in (a.get("topic") or "").lower()
                or bool(cls.COLLIDER_RE.search(" ".join([it.get("title") or ""] + list(it.get("concepts") or [])))))

    @classmethod
    def quantum_work(cls, it):
        """Quantum technology or information is what the work is about: its title says so, or OpenAlex and arXiv agree;
        or its concepts say so and it is not a measurement in particle physics."""
        a, b = it.get("authority") or {}, it.get("biblio") or {}
        if cls.QUANTUM_RE.search(it.get("title") or "") or (
                a.get("topic") == "Quantum Information and Cryptography" and b.get("primary_category") == "quant-ph"):
            return True
        return bool(cls.QUANTUM_RE.search(" ".join(it.get("concepts") or []))) and not cls.collider(it)

    @classmethod
    def refile_back(cls, it, merged, topics):
        """A discovery an earlier version of the rules moved, which the current rules would not move: back where it came
        from, and why; else (None, None). Merges, the engine's own filing and moves back are never taken back."""
        t, last = it.get("topic"), (it.get("refiled") or [None])[-1]
        if not last or last.get("to") != t or last.get("why") not in cls.RULE_WHYS or last.get("from") not in topics:
            return None, None
        again, _ = cls.refile_rule({**it, "topic": last["from"]}, merged, topics)
        if again == t:
            return None, None
        if t == "quantum" and cls.collider(it):
            return last["from"], "taken back: a measurement in particle physics, not quantum technology (rules of 2026-12-21)"
        return last["from"], "taken back: the current rules no longer place it there"

    @classmethod
    def refile_rule(cls, it, merged, topics):
        """Where a discovery belongs under the current domains, and why, or (None, None) to leave it. Conservative:
        a merged domain's discoveries follow it; otherwise a move needs the work's own metadata (OpenAlex field or topic,
        arXiv category) to say so. The wildcard is never emptied."""
        t, a, b = it.get("topic"), it.get("authority") or {}, it.get("biblio") or {}
        if t in merged and merged[t] in topics:
            return merged[t], "its domain was merged"
        pc = b.get("primary_category")
        if "quantum" in topics and t in ("reality", "latent", "emergence", "math") and cls.quantum_work(it):
            return "quantum", cls.WHY_QUANTUM
        if "mind" in topics and t == "latent" and (a.get("field") in ("Neuroscience", "Psychology") or pc == "q-bio.NC"):
            return "mind", cls.WHY_MIND
        if "latent" in topics and t in ("emergence", "math") and pc in cls.AI_CATS and a.get("subfield") in cls.AI_SUBFIELDS:
            return "latent", cls.WHY_AI
        return None, None

    def migrate_domains(self):
        """Once per version of the rules: re-file discoveries and questions under the current domains. Each moved
        discovery keeps where it came from in "refiled" (oldest first), so the move can be undone."""
        st = self.c.state
        if st.get("migrated_domains") == self.DOMAIN_RULES:
            return
        merged = {k: v for k, v in (self.cfg.get("topics_merged") or {}).items() if v in self.topics}
        moved = Counter()
        for it in self.c.items.values():
            to, why = self.refile_rule(it, merged, self.topics)
            if not to:
                to, why = self.refile_back(it, merged, self.topics)
            if to and to != it.get("topic"):
                it.setdefault("refiled", []).append({"from": it.get("topic"), "to": to, "why": why, "date": today()})
                moved[(it.get("topic"), to)] += 1
                it["topic"] = to
                self.c.touch(it["id"])
        for q in self.c.questions:
            if q.get("topic") in merged:
                q["topic"] = merged[q["topic"]]
            if q.get("bridges"):
                q["bridges"] = list(dict.fromkeys(merged.get(t, t) for t in q["bridges"]))
        st["migrated_domains"] = self.DOMAIN_RULES
        st.setdefault("domain_moves", {})[self.DOMAIN_RULES] = {f"{a}→{b}": n for (a, b), n in moved.items()}
        self.stats["refiled"] = sum(moved.values())
        print(f"domains: re-filed {sum(moved.values())} discoveries: " + (", ".join(f"{a} → {b}: {n}" for (a, b), n in moved.most_common()) or "none"))

    def migrate_meaning(self):
        """One-time: drop "context" links (topic overlap, not insight) and send similarity-only question evidence to be judged."""
        st = self.c.state
        if not st.get("migrated_context"):
            n = 0
            for it in self.c.items.values():
                keep = [l for l in it.get("links", []) if l.get("relation") != "context"]
                if len(keep) != len(it.get("links", [])):
                    n += len(it["links"]) - len(keep)
                    it["links"] = keep
                    self.c.touch(it["id"])
            st["migrated_context"] = iso()
            print(f"meaning: removed {n} 'context' link ends")
        if not st.get("migrated_evidence"):
            n = 0
            opened = {q["id"] for q in self.c.open_questions()}
            for q in self.c.open_questions():
                if q.get("evidence") and not q.get("evidence_notes"):
                    q["candidates"] = list(dict.fromkeys((q.get("candidates") or []) + q["evidence"]))
                    n += len(q["evidence"])
                    q["evidence"] = []
            for it in self.c.items.values():
                if any(a in opened for a in it.get("answers", [])):
                    it["answers"] = [a for a in it["answers"] if a not in opened]
                    self.c.touch(it["id"])
            st["migrated_evidence"] = iso()
            print(f"meaning: {n} similarity-only evidence links sent for judging")

    def migrate_embeddings(self):
        """When the embedding model changes, re-embed older discoveries a batch per run (newest first) so that
        similarity, linking, the atlas and the taste model all compare vectors from one model."""
        model = self.nim.models.get("embed")
        old = sorted((it for it in self.c.items.values() if (it.get("vec_wait") or it.get("embed_model") != model or not it.get("vec")) and has_note(it)),
                     key=lambda it: it.get("added") or "", reverse=True)
        if not model or not old:
            return
        cap = int(self.b.get("migrate_per_run", 160))
        # Discoveries read while no embedding model answered come first. They are few and need a request or two, so a
        # light run, too small to move a batch of older ones, still gives them their vectors.
        waiting = sorted((it for it in old if it.get("vec_wait")), key=lambda it: (it.get("vec_wait") or "", it["id"]))[:32]
        batch = waiting + [it for it in old if not it.get("vec_wait")][: max(0, cap - len(waiting))]
        if not self.reserve_ok(2 * (len(batch) // 16 + 1) + 40):
            batch = waiting
            if not batch or not self.reserve_ok(2 * (len(batch) // 16 + 1) + 12):
                return
        cvecs = self.nim.embed([f"{it['title']}. {clip(it.get('summary') or it.get('abstract') or '', 600)}" for it in batch], "passage")
        if len(cvecs) != len(batch):
            raise RuntimeError("Embedding response cardinality mismatch during migration")
        self.embed_items(batch)
        for it, cv in zip(batch, cvecs):
            it["cvec"] = vec_encode(cv)
            self.c.touch(it["id"])
        waited = [it for it in batch if it.pop("vec_wait", None)]
        self.stats["migrated"] = len(batch) - len(waited)
        if len(batch) > len(waited):
            print(f"embeddings: moved {len(batch) - len(waited)} discoveries to {model}, {len(old) - len(batch)} still to go")
        if waited:
            # Read while no embedding model answered: now measured against the corpus and matched to questions here, and
            # linked after this run's reading as if read today. Any the budget leaves unlinked, relink takes later.
            ids, M = self.c.vectors(model)
            pos = {i: j for j, i in enumerate(ids)}
            for it in waited:
                sims = M @ vec_decode(it["vec"])
                if it["id"] in pos:
                    sims[pos[it["id"]]] = -1
                it["novelty"] = round(1 - float(sims.max()), 3) if len(ids) > 1 else 1.0
            self.stats["vec_filled"] = len(waited)
            self.filled = waited  # linked after this run's reading, with it (run)
            print(f"embeddings: {len(waited)} discoveries read while embeddings were down now have vectors")
            for it in waited:
                it["question_wait"] = iso()
                self.c.touch(it["id"])
            self.match_questions(waited)

    def embed_items(self, items):
        texts = [f"{it['title']}. {it.get('summary') or it.get('abstract') or ''} {it.get('why_it_matters') or ''} Concepts: {', '.join(it.get('concepts') or [])}" for it in items]
        vectors = self.nim.embed(texts, "passage")
        if len(vectors) != len(items):
            raise RuntimeError("Embedding response cardinality mismatch")
        encoded = [vec_encode(v) for v in vectors]
        for it, v in zip(items, encoded):
            it["vec"] = v
            it["embed_model"] = self.nim.models["embed"]

    def relink(self):
        """Discoveries checked while the similarity bar was too high, or whose linking never completed, go round again.
        What this is worth to the budget planner is the links it adds that a second model family confirms."""
        lk = self.cfg["linking"]
        retry = self.relink_queue()[: int(lk.get("relink_per_run", 6))]
        if retry:
            self.gain["relink"] += self.confirm_links(self.connect(retry))
            self.units["relink"] += len(retry)
        # Discoveries read while no embedding model answered: the word index proposes their pairs instead.
        words = self.word_queue()[: int(lk.get("word_link_per_run", 12))]
        if words and self.reserve_ok(8):
            self.gain["relink"] += self.confirm_links(self.connect_words(words))
            self.units["relink"] += len(words)

    def word_queue(self):
        """Discoveries with a note and no vector from the current embedding model that the word index has not yet
        proposed pairs for, newest first."""
        model = self.nim.models["embed"]
        return sorted((it for it in self.c.items.values() if has_note(it) and not (it.get("vec") and it.get("embed_model") == model)
                       and not it.get("linked") and not it.get("linked_words")),
                      key=lambda it: (it["added"], it["id"]), reverse=True)

    def word_floor(self, index):
        """connect_words' bars: the same quantiles as link_floor, over pairs scored by the word index, whose scores sit
        on a scale of their own. Once a run."""
        if getattr(self, "_wfloor", None) is None:
            lk = self.cfg["linking"]
            q, qx = float(lk.get("word_quantile", lk.get("pair_quantile", 0.93))), float(lk.get("word_cross_quantile", lk.get("cross_quantile", 0.85)))
            keys = sorted(index.rows)
            if len(keys) > 250:
                keys = sorted(np.random.default_rng(7).choice(keys, 250, replace=False).tolist())
            vs = [index.rows[k]["vector"] for k in keys]
            s = [R.similarity(vs[a], vs[b]) for a in range(len(vs)) for b in range(a + 1, len(vs))]
            self._wfloor = (float(np.quantile(s, q)), float(np.quantile(s, qx))) if s else (1.0, 1.0)
            self.c.state["word_floor"] = {"q": q, "value": round(self._wfloor[0], 3), "cross_q": qx, "cross": round(self._wfloor[1], 3),
                                          "pairs": len(s), "model": SECONDARY_MODEL, "at": iso()}
        return self._wfloor

    def connect_words(self, new_items):
        """connect() for discoveries with no vector: while no embedding model answers, the word index (shared words
        and word pairs, engine/retrieval.py) proposes each one's nearest few, its nearest in another domain and its
        concept twin. Only the proposing changes. The linking model sees the pairs as it always does, shuffled and
        without scores, and a link still counts only once a model of another family confirms it. A discovery gets
        vector linking as well once embeddings return. Returns the links written."""
        index = self.secondary_index()
        rows = index.rows
        if len(rows) < 3:
            return []
        floor, cross = self.word_floor(index)
        k = int(self.cfg["linking"].get("max_links_per_item", 4))
        terms = self.rare_terms()
        done, plan = set(), []
        for it in new_items:
            if not has_note(it) or it["id"] not in rows:
                continue
            have = {l["id"] for l in it.get("links", [])}
            q = rows[it["id"]]["vector"]
            scored = sorted(((R.similarity(q, r["vector"]), oid) for oid, r in rows.items()
                             if oid != it["id"] and oid not in have and oid in self.c.items and (oid, it["id"]) not in done),
                            key=lambda x: (-x[0], x[1]))
            near = [(oid, sc) for sc, oid in scored if sc >= floor][:k]
            ids = {o for o, _ in near}
            far = next(((oid, sc) for sc, oid in scored if sc >= cross and oid not in ids
                        and self.c.items[oid].get("topic") != it.get("topic")), None)
            skip = ids | ({far[0]} if far else set()) | have | {b for a, b in done if a == it["id"]} | {a for a, b in done if b == it["id"]}
            twin = self.concept_twin(it, terms, skip, need_vec=False)
            sc_of = {oid: sc for sc, oid in scored}
            neigh = ([(o, sc, "words") for o, sc in near] + ([(far[0], far[1], "words-far")] if far else [])
                     + ([(twin, sc_of.get(twin, 0.0), "words-concept")] if twin else []))
            done.update((it["id"], o) for o, _, _ in neigh)
            if neigh:
                plan.append((it, neigh))
            else:
                it["linked_words"] = iso()  # nothing close enough to check
                self.c.touch(it["id"])
        self.stats["word_link_items"] += len(plan)
        return self._link_plan(plan, mark="linked_words")

    def link_floor(self, M):
        """The similarity a pair needs to be asked about, as quantiles of every pair in the corpus this run: one for a
        discovery's nearest neighbours, a lower one for its nearest neighbour in another domain. A quantile is the same
        bar whatever scale an embedding model's similarities sit on, so a new model does not silently change how many
        pairs are considered, as a fixed number would."""
        if getattr(self, "_floor", None) is None:
            lk = self.cfg["linking"]
            q, qx = float(lk.get("pair_quantile", 0.93)), float(lk.get("cross_quantile", 0.85))
            rows = M if len(M) <= 3000 else M[np.random.default_rng(7).choice(len(M), 3000, replace=False)]
            s = (rows @ rows.T)[np.triu_indices(len(rows), 1)]
            self._floor = (float(np.quantile(s, q)), float(np.quantile(s, qx))) if len(s) else (1.0, 1.0)
            self.c.state["link_floor"] = {"q": q, "value": round(self._floor[0], 3), "cross_q": qx, "cross": round(self._floor[1], 3),
                                          "pairs": int(len(s)), "at": iso()}
        return self._floor

    def connect(self, new_items):
        """Put each discovery's nearest neighbours in meaning to the linking model: its closest few above the corpus's
        bar, and its closest discovery in another domain above a lower one, because an analogy across fields reads less
        alike than two papers on one subject. Similarity only chooses which pairs are asked: the model sees them in a
        fixed shuffled order, without scores, and decides. Returns the links written, as (subject, other) ids."""
        lk = self.cfg["linking"]
        ids, M = self.c.vectors(self.nim.models["embed"])
        if not ids:
            return []
        floor, cross = self.link_floor(M)
        k = int(lk.get("max_links_per_item", 4))
        topic = [self.c.items[i]["topic"] for i in ids]
        pos = {i: j for j, i in enumerate(ids)}
        terms = self.rare_terms()
        unasked = self.c.state.setdefault("unasked_sample", [])
        u_left = int(lk.get("unasked_per_run", 6))
        done, plan = set(), []
        for it in new_items:
            if not str(it.get("summary") or "").strip():
                continue
            sims = M @ vec_decode(it["vec"])
            have = {l["id"] for l in it.get("links", [])}  # a pair once linked is not asked again: links do not flip
            ranked = [j for j in np.argsort(-sims) if ids[j] != it["id"] and ids[j] not in have and (ids[j], it["id"]) not in done
                      and str(self.c.items[ids[j]].get("summary") or "").strip()]
            near = [j for j in ranked if sims[j] >= floor][:k]
            far = next((j for j in ranked if topic[j] != it["topic"] and sims[j] >= cross and j not in near), None)
            # A third way in: the discovery that shares its rarest concepts or techniques, however its summary reads.
            # Two papers can name one uncommon method or mechanism and still read unalike as wholes.
            twin = self.concept_twin(it, terms, {ids[j] for j in near} | ({ids[far]} if far is not None else set()) | have
                                     | {b for a, b in done if a == it["id"]} | {a for a, b in done if b == it["id"]})
            neigh = ([(ids[j], float(sims[j]), "near") for j in near] + ([(ids[far], float(sims[far]), "far")] if far is not None else [])
                     + ([(twin, float(sims[pos[twin]]), "concept")] if twin in pos else []))
            done.update((it["id"], oid) for oid, _, _ in neigh)
            # Pairs close in meaning but below the bar, sampled at random for a person to check: the only way to learn
            # what the bar itself misses. They are not put to a model.
            if u_left > 0:
                below = [j for j in ranked[: 4 * k + 8] if sims[j] < floor and ids[j] not in {o for o, _, _ in neigh}]
                if below:
                    j = min(below, key=lambda j: LC.order(it["id"], ids[j], salt="unasked"))
                    unasked.append([it["id"], ids[j], round(float(sims[j]), 3)])
                    u_left -= 1
            if neigh:
                plan.append((it, neigh))
            else:
                it["linked"] = iso()  # nothing close enough to check
                self.c.touch(it["id"])
        del unasked[:-600]
        return self._link_plan(plan)

    def rare_terms(self):
        """{term: how many discoveries name it} over concepts and techniques, once a run."""
        if getattr(self, "_df", None) is None:
            df = Counter()
            for it in self.c.items.values():
                df.update(set(it.get("concepts") or []) | set(it.get("techniques") or []))
            self._df = df
        return self._df

    def concept_twin(self, it, df, skip, need_vec=True):
        """The discovery sharing the most informative concepts or techniques with `it` (summed inverse document
        frequency), counting only terms few discoveries name (linking.concept_max_df), or None. Ties fall to a fixed
        random order, so the choice never depends on file order."""
        cap = int(self.cfg["linking"].get("concept_max_df", 5))
        mine = {t for t in set(it.get("concepts") or []) | set(it.get("techniques") or []) if 2 <= df.get(t, 0) <= cap}
        if not mine or not int(self.cfg["linking"].get("concept_pairs", 1)):
            return None
        n = max(2, len(self.c.items))
        best = None
        for o in self.c.items.values():
            if o["id"] == it["id"] or o["id"] in skip or (not o.get("vec") if need_vec else not has_note(o)):
                continue
            shared = mine & (set(o.get("concepts") or []) | set(o.get("techniques") or []))
            if shared:
                sc = (round(sum(math.log(n / df[t]) for t in shared), 9), LC.order(it["id"], o["id"], salt="twin"))
                best = max(best, (sc, o["id"])) if best else (sc, o["id"])
        return best[1] if best else None

    def bridge(self):
        """Cross-topic linking. Ordinary linking shows the model each discovery's nearest neighbours, which are nearly
        always in its own topic, so links across topics are rarely even considered. Each run, the closest cross-topic
        pairs with no link yet (from the last analysis) are put to the same linking call; each pair is asked once."""
        n = int((self.cfg.get("linking") or {}).get("bridge_pairs_per_run", 6))
        ids, M = self.c.vectors(self.nim.models["embed"])
        if not ids:
            return
        thr = self.link_floor(M)[0]
        cross = (read_json(self.c._p("analysis.json"), {}) or {}).get("across", {}).get("pairs") or {}
        asked = self.c.state.setdefault("bridges_asked", {})
        I = self.c.items
        cand = sorted(((sc, a, b) for rows in cross.values() for a, b, sc, lk in rows
                       if not lk and sc >= thr and a in I and b in I and f"{a}|{b}" not in asked and f"{b}|{a}" not in asked
                       and b not in {l["id"] for l in I[a].get("links", [])}), reverse=True)
        if not cand or not self.reserve_ok(6):
            return
        group = defaultdict(list)
        for sc, a, b in cand[:n]:
            group[a].append((b, sc, "bridge"))
            asked[f"{a}|{b}"] = today()
        made = self._link_plan([(I[a], nb) for a, nb in group.items()], mark=False)
        ok = self.confirm_links(made)
        self.stats["bridge_links"] += ok
        print(f"bridges: asked about {sum(len(v) for v in group.values())} close cross-topic pairs, {len(made)} link{'s' if len(made) != 1 else ''} "
              f"written, {ok} confirmed by a second model family")

    def _link_plan(self, plan, mark=True):
        """Ask the linking model about each planned pair, a few discoveries per call. Returns the links written."""
        # Retrieval-only records must not be presented to the scientific linking model.
        plan = [(it, [n for n in neigh if str(self.c.items[n[0]].get("summary") or "").strip()])
                for it, neigh in plan if str(it.get("summary") or "").strip()]
        plan = [(it, neigh) for it, neigh in plan if neigh]
        made = []
        for b in range(0, len(plan), 3):
            if not self.reserve_ok(4):
                break
            batch = plan[b : b + 3]
            pairs, groups = [], []
            for it, neigh in batch:
                g = [f"NEW: {it['title']}: {clip(it['summary'], 320)}"]
                # A fixed shuffle, not similarity order: where a pair sits must not hint at how alike the two read.
                for oid, score, how in sorted(neigh, key=lambda x: LC.order(it["id"], x[0])):
                    g.append(f"  [{len(pairs)}] {self.c.items[oid]['title']}: {clip(self.c.items[oid]['summary'], 240)}")
                    pairs.append((it, oid, score, how))
                groups.append("\n".join(g))
            try:
                res = self.nim.chat("understand", "link", P.LINK_SYS, P.LINK_USER.format(groups="\n\n".join(groups)),
                                    max_tokens=3000 + 150 * len(pairs), temperature=0.1, meta={"n": len(pairs)}, salvage=salvage_links)
            except ValueError:
                continue
            for it, _ in batch:
                if mark:
                    it["linked" if mark is True else mark] = iso()
                    self.c.touch(it["id"])
            got = self._parse_links(res, len(pairs))
            for j, (rel, note) in got.items():
                it, oid, score, how = pairs[j]
                other = self.c.items[oid]
                for x, y in ((it, other), (other, it)):  # never two links between one pair
                    x["links"] = [l for l in x.get("links", []) if l["id"] != y["id"]]
                it["links"].append({"id": oid, "relation": rel, "note": note, "score": round(score, 3), "via": how})
                other["links"].append({"id": it["id"], "relation": rel, "note": note, "score": round(score, 3), "via": how, "back": True})
                self.c.touch(it["id"])
                self.c.touch(oid)
                made.append((it["id"], oid))
                self.stats["links"] += 1
            self.stats["link_pairs"] += len(pairs)
            # Every pair put to the model, with its similarity, what became of it and which pair it was: Methods shows
            # how often a pair becomes a link at each level of similarity, and pairs turned down are sampled for the
            # second family's check.
            log = self.c.state.setdefault("link_log", [])
            log += [[round(score, 3), got[j][0] if j in got else "", it["id"], oid, how] for j, (it, oid, score, how) in enumerate(pairs)]
            del log[:-4000]
        return made

    @staticmethod
    def _parse_links(res, n):
        """{pair number: (relation, note)} from a linking reply, keeping the first valid answer for each pair."""
        got = {}
        for l in (res or {}).get("links", []) or []:
            try:
                j = int(l.get("p", l.get("j", -1)))
            except (TypeError, ValueError, AttributeError):
                continue
            rel = str(l.get("relation", "")).lower().strip()
            if 0 <= j < n and rel in RELATIONS and j not in got:
                got[j] = (rel, clip(str(l.get("note", "")), 300))
        return got

    def confirm_waiting(self):
        """Links waiting from earlier runs, checked at the start, before reading can use up the run's time. Optional this
        early, as the check near the end asks again: a second-family model gets one short try per batch
        (linking.confirm_first_timeout), and one that does not answer leaves the links for that check, instead of the run
        spending minutes failing over from model to model (three hung for 4 minutes each, three runs in a row)."""
        with self.nim.brief("second", float((self.cfg.get("linking") or {}).get("confirm_first_timeout", 120))):
            return self.confirm_links(brief=True)

    def confirm_links(self, only=None, sample=False, brief=False):
        """The agreement step. A link counts (is drawn, counted, and used by anything that learns or reasons) only when
        a model of another family, shown the pair blind with the same prompt and rules, finds a link of the same kind
        (engine/linkcheck.py). `only`: check just these new links. Otherwise the oldest unchecked links, and with
        `sample` a fixed random sample of pairs the first model turned down, mixed in and shuffled so the second model
        cannot tell which pairs were accepted; how often it finds a link there measures what one model alone misses.
        Returns how many of the links checked were confirmed."""
        lk = self.cfg.get("linking") or {}
        I = self.c.items
        pend = [(it, l) for it in sorted(I.values(), key=lambda it: it["added"]) for l in it.get("links", [])
                if not l.get("back") and "second" not in l and l["id"] in I and has_note(it) and has_note(I[l["id"]])]
        if only is not None:
            want = set(only)
            pend = [(it, l) for it, l in pend if (it["id"], l["id"]) in want]
        pend = pend[: int(lk.get("confirm_per_run", 40))]
        negs = []
        if sample:
            st = self.c.state
            seen = {(a, b) for a, b, _ in st.get("second_negatives") or []}
            linked = {(it["id"], l["id"]) for it in I.values() for l in it.get("links", [])}
            pool = {(e[2], e[3]) for e in st.get("link_log") or [] if len(e) >= 4 and not e[1]}
            pool = sorted((p for p in pool if p not in seen and p not in linked and p[0] in I and p[1] in I and has_note(I[p[0]]) and has_note(I[p[1]])), key=lambda p: LC.order(*p, salt="neg"))
            negs = pool[: int(lk.get("confirm_negatives", 6))]
        if not (pend or negs):
            return 0
        first, second = self.nim.models.get("understand"), self.nim.models.get("second")
        if second and NIM.family(second) == NIM.family(first):
            second = self.nim.second_opinion(first)
        if not second:
            print("link check: no model of another family available; new links wait, uncounted, for the next run")
            return 0
        jobs = sorted([(it["id"], l["id"], l) for it, l in pend] + [(a, b, None) for a, b in negs], key=lambda j: LC.order(j[0], j[1], salt="mix"))
        conf = asked = 0
        # Small batches: a reasoning model asked about many pairs at once thinks past its reply room or the time
        # limit (8 pairs did, where 1 and 2 answered). A batch that fails is split in half and tried again, so one
        # long batch no longer ends the check; a few failures, or a role with no model left, do.
        size = max(1, int(lk.get("confirm_chunk", 4)))
        queue, fails = [jobs[s : s + size] for s in range(0, len(jobs), size)], 0
        while queue:
            if not self.reserve_ok(3):
                break
            chunk = queue.pop(0)
            groups = [f"NEW: {I[a]['title']}: {clip(I[a]['summary'], 320)}\n  [{k}] {I[b]['title']}: {clip(I[b]['summary'], 240)}"
                      for k, (a, b, _) in enumerate(chunk)]
            try:
                res = self.nim.chat("second", "link", P.LINK_SYS, P.LINK_USER.format(groups="\n\n".join(groups)),
                                    max_tokens=1500 + 150 * len(chunk), temperature=0.1, meta={"n": len(chunk)}, salvage=salvage_links)
            except (ValueError, RuntimeError) as e:
                fails += 1
                who = self.nim.models.get("second") or second
                if brief and "NIM timeout" in str(e):
                    print(f"  link check ({who}) did not answer in time; the waiting links are asked again near the end of the run")
                    break
                if fails > int(lk.get("confirm_retries", 3)) or self.nim.gave_up("second"):
                    print(f"  link check ({who}) failed: {str(e)[:120]}; the rest wait, uncounted, for the next run")
                    break
                if len(chunk) > 1:
                    h = len(chunk) // 2
                    queue[:0] = [chunk[:h], chunk[h:]]
                    print(f"  link check ({who}) failed on {len(chunk)} pairs: {str(e)[:100]}; trying them {h} and {len(chunk) - h} at a time")
                else:
                    print(f"  link check ({who}) failed on one pair: {str(e)[:100]}; it waits for the next run")
                continue
            got = self._parse_links(res, len(chunk))
            for k, (a, b, l) in enumerate(chunk):
                r = got[k][0] if k in got else None
                if l is None:
                    self.c.state.setdefault("second_negatives", []).append([a, b, r or ""])
                    self.stats["negatives_checked"] += 1
                    continue
                v = {"model": self.nim.models.get("second") or second, "relation": r, "checked": today()}
                if k in got and got[k][1]:
                    v["note"] = got[k][1]  # the second family's own reading of the pair, shown beside the first's
                l["second"] = v
                for x in I[b].get("links", []):
                    if x["id"] == a and x.get("back"):
                        x["second"] = v
                self.c.touch(a)
                self.c.touch(b)
                asked += 1
                ok = LC.model_verdict(l) == "confirmed"
                conf += ok
                self.stats["links_confirmed" if ok else "links_disputed"] += 1
        if "second_negatives" in self.c.state:
            del self.c.state["second_negatives"][:-3000]
        if asked:
            print(f"link check: a second model family ({self.nim.models.get('second') or second}) confirmed {conf} of {asked} links")
        return conf

    # ── 7. match items to open questions ───────────────────────
    def adversarial(self):
        """One bounded, claim-specific counter-evidence search outside the working thesis."""
        past = [q for q in self.c.questions if q.get("adversarial")]
        if any(q.get("status") == "open" for q in past):
            return
        interval = max(1, int(self.b.get("adversarial_every_runs", 4)))
        if self.c.state.get("runs", 0) % interval:
            return
        tested = {q["adversarial"] for q in past}
        items = sorted((it for it in self.c.items.values() if has_note(it) and it.get("key_claims")
                        and it["id"] not in tested and not it.get("retracted")),
                       key=lambda it: (-len(it.get("answers") or []), it.get("added", ""), it["id"]))
        if not items:
            return
        it = items[0]
        claim = clip(it["key_claims"][0], 220)
        terms = " ".join((it.get("concepts") or [])[:3]) or clip(it["title"], 100)
        q = self.c.add_question(f"Does this reported finding hold in independent tests: {claim}?",
                                "Seek null results, failed replications, limitations and alternative explanations.",
                                [f"{terms} failed replication", f"{terms} null results limitations",
                                 f"{terms} independent replication"], origin={"adversarial": it["id"]})
        if q:
            q.update(adversarial=it["id"], topic=it.get("topic"), kind="challenge")
            self.stats["adversarial_opened"] += 1

    def secondary_index(self):
        if not hasattr(self, "secondary"):
            self.secondary = Index(self.c)
        else:
            self.secondary.update(self.c.items)
        self.secondary.save()
        self.stats["secondary_indexed"] = len(self.secondary.rows)
        return self.secondary

    def match_questions(self, new_items):
        model = self.nim.models["embed"]
        open_q = self.active_questions()
        need = [q for q in open_q if q.get("embed_model") != model or not q.get("vec")]
        if need and self.reserve_ok(3) and not self.nim.gave_up("embed"):
            try:
                for q, v in zip(need, self.nim.embed([q["text"] for q in need], "query")):
                    if any(v):
                        q["vec"], q["embed_model"] = vec_encode(v), model
            except RuntimeError as e:
                if not NIM.model_failed(e):
                    raise
        thr = self.cfg["linking"]["question_match"]
        new_items = [it for it in new_items if has_note(it)]
        fallback = {it["id"] for it in new_items if not it.get("vec") or it.get("embed_model") != model}
        index = self.secondary_index() if fallback or any(not q.get("vec") or q.get("embed_model") != model for q in open_q) or self.nim.gave_up("embed") else None
        for q in open_q:
            qv = vec_decode(q["vec"]) if q.get("embed_model") == model and q.get("vec") else None
            eligible = fallback if qv is not None else {it["id"] for it in new_items}
            excluded = set(q.get("evidence", [])) | set(q.get("rejected", [])) | set(q.get("candidates", []))
            origin = q.get("adversarial")
            if origin:
                excluded.add(origin)
            local = index.nearest(q["text"], exclude=excluded, eligible=eligible) if index and eligible else []
            local_ids = {iid for iid, _ in local}
            for it in new_items:
                if it["id"] in excluded:
                    continue
                direct = (it.get("found_via") or {}).get("question") == q["id"]
                close = (qv is not None and it.get("vec") and it.get("embed_model") == model
                         and float(vec_decode(it["vec"]) @ qv) >= thr)
                if direct or close or it["id"] in local_ids:
                    q.setdefault("candidates", []).append(it["id"])
                    if it["id"] in local_ids and not (direct or close):
                        q.setdefault("candidate_retrieval", {})[it["id"]] = {"model": SECONDARY_MODEL, "score": dict(local)[it["id"]]}
                        self.stats["secondary_candidates"] += 1
        # Candidate list is durable; judging itself is retried by the existing judge stage.
        for it in new_items:
            if it.pop("question_wait", None):
                self.c.touch(it["id"])
        self.judge_evidence()

    @staticmethod
    def _cited_line(it):
        """What later papers said when citing this one for its results (from Semantic Scholar), for the judge to weigh."""
        c = it.get("cited") or {}
        notes = [n for n in c.get("notable") or [] if n.get("context")][:2]
        status = " This paper has been RETRACTED." if it.get("retracted") else ""
        if not notes:
            return status
        return status + " Later work citing it: " + " | ".join(f'{n["title"][:80]} ({n.get("year") or "?"}): "{clip(n["context"], 200)}"' for n in notes)

    def judge_evidence(self):
        """Similarity only proposes evidence; the model decides whether a discovery really bears on a question."""
        pairs = [(q, iid) for q in self.active_questions() for iid in q.get("candidates", []) if iid in self.c.items and has_note(self.c.items[iid]) and iid != q.get("adversarial")]
        for b in range(0, min(len(pairs), int(self.b.get("judge_pairs_per_run", 36))), 12):
            if not self.reserve_ok(8):
                break
            batch = pairs[b : b + 12]
            text = "\n\n".join(f"[{i}] QUESTION: {q['text']}\n    DISCOVERY: {self.c.items[iid]['title']}: {clip(self.c.items[iid]['summary'], 300)}"
                                 f"{' Findings: ' + '; '.join(self.c.items[iid].get('findings', [])[:3]) if self.c.items[iid].get('findings') else ''}"
                                 f"{self._cited_line(self.c.items[iid])}"
                                 for i, (q, iid) in enumerate(batch))
            try:
                res = self.nim.chat("understand", "judge", P.JUDGE_SYS, P.JUDGE_USER.format(pairs=text),
                                    max_tokens=2500 + 120 * len(batch), temperature=0.1, meta={"n": len(batch)})
            except ValueError as e:
                print(f"  evidence judging failed: {e}")
                continue
            yes = self._verdicts(res, len(batch))
            first = self.nim.models.get("understand")
            for j in yes:
                yes[j]["judge"] = first
            self._second_judge(batch, yes, first)
            for j, (q, iid) in enumerate(batch):
                q["candidates"].remove(iid)
                it = self.c.items[iid]
                if j in yes:
                    if not q["evidence"]:
                        q["first_evidence_search"] = max(1, q.get("searches", 0))
                    q["evidence"].append(iid)
                    q["evidence_search"] = q.get("searches", 0)  # when it last found something, for the stall rule
                    q.setdefault("evidence_notes", {})[iid] = yes[j]
                    if q["id"] not in it["answers"]:
                        it["answers"].append(q["id"])
                        self.c.touch(iid)
                    self.stats["evidence_judged_yes"] += 1
                    print(f"  evidence ({yes[j]['stance']}): {it['title'][:60]!r} → {q['text'][:60]!r}")
                else:
                    q.setdefault("rejected", []).append(iid)
                    if q["id"] in it.get("answers", []):
                        it["answers"].remove(q["id"])
                        self.c.touch(iid)
                    self.stats["evidence_judged_no"] += 1

    @staticmethod
    def _verdicts(res, n):
        yes = {}
        for e in res.get("evidence") or []:
            try:
                j = int(e.get("p"))
            except (TypeError, ValueError, AttributeError):
                continue
            if 0 <= j < n:
                stance = str(e.get("stance", "partial")).lower()
                yes[j] = {"stance": stance if stance in ("for", "against", "partial") else "partial", "note": clip(str(e.get("note", "")), 300)}
        return yes

    def _second_judge(self, batch, yes, first):
        """Evidence on a thesis pillar under test is judged again by a model of another family, blind to the first
        verdict. The thesis is written by one family; letting the same family alone decide what counts against it
        invites it to wave away awkward results. A pair either judge accepts counts as evidence; where they differ,
        both verdicts are kept and shown, and the revision sees the disagreement."""
        idx = [j for j, (q, _) in enumerate(batch) if q.get("challenge") or q.get("adversarial")]
        if not idx:
            return
        second = self.nim.models.get("second")
        if second and NIM.family(second) == NIM.family(first):  # the first judge failed over into the second's family
            second = self.nim.second_opinion(first)
        if not second:
            for j in idx:
                if j in yes:
                    yes[j]["second"] = None
            return
        text = "\n\n".join(f"[{k}] QUESTION: {batch[j][0]['text']}\n    DISCOVERY: {self.c.items[batch[j][1]]['title']}: "
                            f"{clip(self.c.items[batch[j][1]]['summary'], 300)}"
                            f"{' Findings: ' + '; '.join(self.c.items[batch[j][1]].get('findings', [])[:3]) if self.c.items[batch[j][1]].get('findings') else ''}"
                            f"{self._cited_line(self.c.items[batch[j][1]])}" for k, j in enumerate(idx))
        try:
            res = self.nim.chat("second", "judge", P.JUDGE_SYS, P.JUDGE_USER.format(pairs=text),
                                max_tokens=2500 + 120 * len(idx), temperature=0.1, meta={"n": len(idx)})
        except (ValueError, RuntimeError) as e:
            print(f"  second judge ({second}) failed: {str(e)[:120]}; one family's verdict stands this time")
            for j in idx:
                if j in yes:
                    yes[j]["second"] = None
            return
        two = self._verdicts(res, len(idx))
        for k, j in enumerate(idx):
            b = two.get(k)
            self.stats["second_judged"] += 1
            if j in yes:
                yes[j]["second"] = {"model": second, "stance": b["stance"] if b else "none", "note": b["note"] if b else ""}
                if not b or b["stance"] != yes[j]["stance"]:
                    self.stats["judges_disagreed"] += 1
            elif b:  # the first judge passed over it; the second family saw it bearing on the pillar
                yes[j] = {**b, "judge": second, "second": {"model": first, "stance": "none", "note": ""}, "by_second": True}
                self.stats["judges_disagreed"] += 1
                self.stats["found_by_second"] += 1

    # ── 8. digest ──────────────────────────────────────────────
    def digest(self, new_items):
        date = today()
        d = self.c.load_digest(date) or {"date": date, "items": [], "headline": "", "narrative": ""}
        d["items"] += [it["id"] for it in new_items if it["id"] not in d["items"]]
        items = [self.c.items[i] for i in d["items"] if i in self.c.items]
        lines = "\n".join(f"- [{it['topic']}] {it['title']}: {clip(it['summary'], 260)}" for it in items[-15:])
        links = []
        for it in items:
            for l in LC.confirmed(it):
                if not l.get("back") and l["id"] in self.c.items:
                    links.append(f"- {it['title']} ↔ {self.c.items[l['id']]['title']} ({l['relation']}): {l['note']}")
        try:
            res = self.nim.chat("understand", "digest", P.DIGEST_SYS + P.persona(self.cfg),
                                P.DIGEST_USER.format(date=date, items=lines, links="\n".join(links[:12]) or "(none yet)"),
                                max_tokens=3500, temperature=0.6)
        except ValueError as e:
            print(f"  digest: {e}; keeping a plain digest")
            res = {}
        if P.echoes_template(res.get("headline", "")):   # the template's placeholder, not a headline
            print("  digest: the model returned the template's placeholder as the headline; using a plain one")
            res.pop("headline", None)
        if P.echoes_template(d.get("headline", "")):
            d["headline"] = ""
        if res.get("headline") or not d["headline"]:
            tops = Counter(it["topic"] for it in items).most_common(2)
            names = {t["id"]: t["name"] for t in self.cfg.get("topics", [])}
            d["headline"] = clip(str(res.get("headline") or f"{len(items)} discoveries, mostly in {' and '.join(names.get(t, t) for t, _ in tops)}"), 120)
        if res.get("narrative") or not d["narrative"]:
            d["narrative"] = str(res.get("narrative") or "\n\n".join(f"{it['title']}. {clip(it['summary'], 220)}" for it in items[-4:])).strip()
        if res.get("thought"):
            d["thought"] = clip(str(res["thought"]).strip(), 300)
        d["updated"] = iso()
        self.c.save_digest(date, d)

    # ── 9. reflect (big model, every few days) ─────────────────
    def reflection_due(self):
        """Reflect on a schedule, and also when something happens that should change the engine's line of thought:
        a question answered or gone quiet, or a prediction graded (at most once per `min_hours`)."""
        rc = self.cfg["reflection"]
        self.reflect_trigger = None
        if len(self.c.items) < rc["min_items"]:
            return False
        last = self.c.state.get("last_reflection")
        if not last:
            self.reflect_trigger = "first reflection"
            return True
        age = (now() - datetime.fromisoformat(last)).total_seconds()
        if age >= rc["every_days"] * 86400 - 3600:
            self.reflect_trigger = f"scheduled (every {rc['every_days']} days)"
            return True
        if age < float(rc.get("min_hours", 12)) * 3600:
            return False
        events = []
        for q in self.c.questions:
            if (q.get("answered_at") or "") > last:
                events.append(f"question {'answered' if q['status'] == 'answered' else 'partly answered'}: {q['text']}")
            if (q.get("dormant") or "") > last:
                events.append(f"question went quiet: {q['text']}")
        for p in self.L.predictions:
            if (p.get("graded") or "") > last:
                events.append(f"prediction graded {p['status']}: {p['claim']}")
        for t in self.c.dialogue:
            if t.get("who") == "owner" and (t.get("at") or "") > last:
                events.append(f"the site's owner {'answered your question' if t.get('about') else 'wrote to you'}")
                break
        if not self.c.state.get("question_kinds_reviewed") and any(q["status"] == "open" and "kind" not in q for q in self.c.questions):
            events.append("open questions predate the engine's question kinds (feasibility, mechanism, conflict, limits); review them")
        if events:
            self.reflect_trigger = "; ".join(events)[:600]
            return True
        return False

    def puzzles(self, recent):
        """What the engine can't yet explain, from its own records (no model calls): tensions between discoveries,
        the discoveries least like anything else, evidence that cut against its own questions, and connections it
        withdrew on re-reading."""
        I, out = self.c.items, []
        tensions = [(it, l) for it in I.values() for l in LC.confirmed(it) if not l.get("back") and l["relation"] == "contradicts" and l["id"] in I]
        for it, l in sorted(tensions, key=lambda x: x[0]["added"])[-8:]:
            out.append(f"TENSION {it['id']} vs {l['id']}: {it['title']} / {I[l['id']]['title']}: {l.get('note', '')}")
        for l in [l for l in (self.c.leaps.get("leaps") or []) if l["status"] in ("open", "explored")][-4:]:
            out.append(f"UNCHARTED {l['items'][0]} × {l['items'][1]}: {l['a']} × {l['c']} ({l['co']} papers mention both"
                       f"{'; others have since studied it' if l['status'] == 'explored' else ''}): {l['hypothesis']}")
        for it in sorted(recent, key=lambda it: -(it.get("novelty") or 0))[:5]:
            if (it.get("novelty") or 0) > 0:
                out.append(f"SURPRISE {it['id']} (least like anything read before, distance {it['novelty']:.2f}): {it['title']}: {clip(it.get('summary', ''), 160)}")
        for q in self.c.questions:
            for iid, n in (q.get("evidence_notes") or {}).items():
                if n.get("stance") == "against" and iid in I:
                    out.append(f"AGAINST {iid}: cut against your question \"{clip(q['text'], 120)}\": {n.get('note', '')}")
        for it in recent:
            if it.get("retracted"):
                out.append(f"RETRACTED {it['id']}: {it['title']}")
        return "\n".join(out[:24]) or "(none recorded yet: look for surprises and tensions among the discoveries above)"

    def reflect(self):
        rc = self.cfg["reflection"]
        recent = sorted(self.c.items.values(), key=lambda it: it["added"])[-40:]
        items = "\n".join(f"{it['id']} | {it['topic']} | {it['title']} | {clip(it['summary'], 220)} | {', '.join(it['concepts'])}" for it in recent)
        links = []
        for it in recent:
            for l in LC.confirmed(it):
                if not l.get("back") and l["relation"] in ("contradicts", "analogy", "extends") and l["id"] in self.c.items:
                    links.append(f"{it['id']} {l['relation']} {l['id']}: {l['note']}")
        def ev(q):
            notes = q.get("evidence_notes") or {}
            return "; ".join(f"[{i}] {notes[i]['stance']}: {notes[i]['note']}" for i in q.get("evidence", []) if i in notes) or "none yet"
        openq = "\n".join(f"{q['id']} | {q['text']}{' (asked by the owner: keep)' if q.get('pinned') else ''} | {q.get('horizon', 'near-term')} | {q.get('searches', 0)} | {ev(q)}"
                          for q in self.c.open_questions()) or "(none)"
        answered = "\n".join(f"- {q['text']} → {clip((q.get('answer') or {}).get('text', ''), 300)} ({(q.get('answer') or {}).get('confidence', '?')})"
                             for q in self.c.questions if q["status"] in ("answered", "explored"))[-2500:] or "(none)"
        dormant = "\n".join(f"- {q['text']} ({q.get('searches', 0)} searches; queries: {', '.join(q.get('queries') or [])})"
                            for q in self.c.questions if q["status"] == "dormant")[-1500:] or "(none)"
        graded = "\n".join(f"- {p['claim']} | {p['confidence']:.0%} | {p['status']} | {p.get('reason', '')}"
                           for p in self.L.predictions if p["status"] in ("hit", "miss", "unclear"))[-1500:] or "(none yet)"
        rec = FC.record(self.L.predictions)
        record = "\n".join(f"- stated {r['label']}: {r['hits']} of {r['n']} came true (you said {r['stated']:.0%} on average)" for r in rec) or "(nothing graded yet)"
        self.L.compute_values()
        self.L.update_arm_status()
        arms = sorted((a for a in self.L.bandit["arms"].values() if a["pulls"]), key=lambda a: -a.get("value", 0))
        arms_txt = "\n".join(f"{a['topic']} | {a['query']} | {a['pulls']} | {a.get('value', 0):.2f}" for a in arms[:30]) or "(no data yet)"
        res = self.nim.chat("reflect", "reflect", P.REFLECT_SYS + P.persona(self.cfg),
                            P.REFLECT_USER.format(items=items, puzzles=self.puzzles(recent), links="\n".join(links[:25]) or "(none)", open_questions=openq,
                                                  answered=answered, arms=arms_txt, topic_ids=", ".join(self.topics), max_new=5,
                                                  dormant=dormant, graded=graded, conversation=owner.transcript(self.c.dialogue),
                                                  record=record, rising=self.rising_text(),
                                                  trigger=getattr(self, "reflect_trigger", None) or "scheduled"),
                            max_tokens=6000, temperature=0.6, meta={"ids": [it["id"] for it in recent], "topics": list(self.topics)})
        date = today()
        created = []
        long_shots = sum(1 for q in self.c.open_questions() if q.get("horizon") == "long-shot")
        for qd in (res.get("questions") or [])[:5]:
            if isinstance(qd, dict) and qd.get("text"):
                horizon = "long-shot" if "long" in str(qd.get("horizon", "")).lower() else "near-term"
                if horizon == "long-shot" and long_shots >= 1:
                    continue  # at most one long shot open at a time
                queries = [" ".join(str(x).split()[:5]) for x in qd.get("queries") or [] if str(x).strip()]
                q = self.c.add_question(str(qd["text"]), str(qd.get("why", "")), queries or None, origin={"reflection": date})
                if q:
                    q["horizon"] = horizon
                    kind = str(qd.get("kind", "")).lower().strip()
                    q["kind"] = kind if kind in ("feasibility", "mechanism", "conflict", "limits") else "other"
                    q["settles"] = clip(str(qd.get("settles") or ""), 300)
                    q["sparked_by"] = [i for i in (qd.get("from") or []) if isinstance(i, str) and i in self.c.items][:6]
                    if any(str(i).lower() == "owner" for i in (qd.get("from") or [])):
                        q["from_owner"] = True
                    long_shots += horizon == "long-shot"
                    created.append(q["id"])
        retire = set(res.get("retire") or [])
        for q in self.c.questions:
            if q["id"] in retire and q["status"] == "open" and not q.get("pinned"):
                q["status"] = "retired"
        # Keep the open list focused.
        open_q = sorted((q for q in self.c.open_questions() if not q.get("pinned")), key=lambda q: (len(q["evidence"]), q["created"]))
        for q in open_q[: max(0, len(open_q) - rc["max_open_questions"])]:
            q["status"] = "dormant"
        themes = [{"name": str(t.get("name", "")), "item_ids": [i for i in t.get("item_ids", []) if i in self.c.items]}
                  for t in res.get("themes") or [] if isinstance(t, dict)]
        new_arms = self.L.propose(res.get("new_queries") if isinstance(res.get("new_queries"), dict) else {}, f"reflection {date}")
        preds = self.L.add_predictions(self.prepare_predictions(res.get("predictions")), f"reflection {date}",
                                       adjust=lambda c: FC.adjust(c, self.c.state.get("calibration")))
        self.c.save_reflection(date, {"date": date, "title": str(res.get("title", "Reflection")), "essay": str(res.get("essay", "")).strip(),
                                      "trigger": getattr(self, "reflect_trigger", None) or "scheduled",
                                      "self_note": clip(str(res.get("self_note") or "").strip(), 500),
                                      "themes": themes, "questions": created, "new_queries": new_arms, "predictions": preds, "model": self.nim.models["reflect"], "items_considered": len(recent)})
        asked = owner.ask(self.c.dialogue, res, self.c.items, date)
        if asked:
            print(f"asked the owner: {asked['text']!r}")
        self.c.state["last_reflection"] = iso()
        self.c.state["question_kinds_reviewed"] = True
        print(f"reflection: {len(created)} new questions, {len(themes)} themes, {len(new_arms)} new queries, {len(preds)} predictions")

    # ── the working thesis ─────────────────────────────────────
    def thesis(self):
        """Revise the working thesis (engine/thesis.py): one model call, after a reflection or at least weekly."""
        cfg = self.cfg.get("thesis") or {}
        if not cfg.get("statement"):
            return
        d = self.c.thesis
        d.setdefault("name", cfg.get("name", "The working thesis"))
        d.setdefault("versions", [])
        last = d["versions"][-1]["at"] if d["versions"] else None
        tests = [q for q in self.c.questions if q.get("challenge")]
        found = sum(len(q.get("evidence", [])) for q in tests)
        fresh = found > d.get("challenge_evidence_seen", 0)
        due = (not last or getattr(self, "reflected", False) or fresh
               or (now() - datetime.fromisoformat(last)).days >= int(cfg.get("every_days", 7)))
        if not due or not self.reserve_ok(2):
            return
        cur = TH.current(d, cfg)
        # The discoveries closest in meaning to the thesis and its pillars, plus everything it already cites.
        model = self.nim.models["embed"]
        ids, M = self.c.vectors(model)
        texts = [cur["statement"]] + [p["text"] for p in cur["pillars"]]
        chosen = []
        if len(ids):
            Q = np.asarray(self.nim.embed(texts, "query"), dtype="float32")
            sims = (M / (np.linalg.norm(M, axis=1, keepdims=True) + 1e-9)) @ (Q / (np.linalg.norm(Q, axis=1, keepdims=True) + 1e-9)).T
            best = sims.max(1)
            chosen = [ids[i] for i in np.argsort(-best)[: int(cfg.get("items", 50))]]
        cited = [e["id"] for p in cur["pillars"] for e in p.get("evidence", [])]
        recent = [it["id"] for it in sorted(self.c.items.values(), key=lambda it: it["added"])[-8:]]
        against = [i for q in tests for i in q.get("evidence", [])]
        shown = list(dict.fromkeys([i for i in against + cited + chosen + recent if i in self.c.items]))[:76]
        related = [q for q in self.c.questions if q["status"] in ("open", "answered", "explored") and (q.get("pinned") or q.get("challenge"))]

        def qline(q):
            head = f"- CHALLENGE to pillar {q['challenge']}: " if q.get("challenge") else "- "
            notes = q.get("evidence_notes") or {}
            def judged(n):
                two = n.get("second") or {}
                if not two:
                    return n.get("stance", "?")
                if two.get("stance") == n.get("stance"):
                    return f"{n['stance']}; a second model family agrees"
                return (f"{n.get('stance', '?')}; a second model family {'saw no bearing' if two.get('stance') == 'none' else 'says ' + two['stance']}"
                        + (f": {clip(two.get('note', ''), 120)}" if two.get("note") else ""))
            found = "".join(f"\n    found [{i}] ({judged(notes.get(i) or {})}): {clip((notes.get(i) or {}).get('note', ''), 180)}"
                            for i in q.get("evidence", [])[:6] if i in shown)
            return (head + f"{q['text']} ({q['status']}; searched {q.get('searches', 0)} times; {len(q.get('evidence', []))} pieces of evidence"
                    + (f"; answer: {clip((q.get('answer') or {}).get('text', ''), 200)}" if q.get("answer") else "") + ")" + found)
        qtxt = "\n".join(qline(q) for q in related) or "(none)"
        res = self.nim.chat("reflect", "thesis", P.THESIS_SYS + P.persona(self.cfg),
                            P.THESIS_USER.format(version=cur.get("version", 0), current=TH.describe(cur),
                                                 items="\n".join(TH.item_line(self.c.items[i]) for i in shown),
                                                 questions=qtxt, conversation=owner.transcript(self.c.dialogue)),
                            max_tokens=5000, temperature=0.4, meta={"ids": shown, "pillars": [p["id"] for p in cur["pillars"]]})
        v = TH.clean(res, cur, set(shown))
        if not v:
            print("thesis: the revision was unusable; keeping the current version")
            return
        v.update({"version": len(d["versions"]) + 1, "date": today(), "at": iso(), "model": self.nim.models["reflect"],
                  "items_considered": len(shown), "trigger": "reflection" if getattr(self, "reflected", False) else ("first revision" if not last else "weekly")})
        v["trigger"] = "evidence against a pillar" if fresh and last and not getattr(self, "reflected", False) else v["trigger"]
        d["versions"].append(v)
        d["challenge_evidence_seen"] = found
        n = sum(len(p["evidence"]) for p in v["pillars"])
        print(f"thesis: version {v['version']}, {len(v['pillars'])} pillars, {n} pieces of evidence, confidence {v['confidence']}")
        # A test that has been searched enough and weighed in a revision is done: the next pillar takes its turn.
        for q in tests:
            if q["status"] == "open" and q.get("evidence") and q.get("searches", 0) >= 3:
                q["status"], q["tested_in"] = "explored", v["version"]

    def challenge(self):
        """Keep one pillar of the thesis under test: an open question searched every run for evidence against it.
        When it goes dormant (nothing found) or has been weighed in a revision, the next pillar takes its turn."""
        cfg, d = self.cfg.get("thesis") or {}, self.c.thesis
        if not cfg.get("statement") or not d.get("versions"):
            return
        past = [q for q in self.c.questions if q.get("challenge")]
        if any(q["status"] == "open" for q in past):
            return
        if not self.reserve_ok(2):
            print("challenge: no time or calls left this run; next run")
            return
        cur = d["versions"][-1]
        p = TH.pick_target(cur, past)
        if not p:
            return
        ev = "\n".join(f"- {e['stance']}: {e.get('claim', '')}" for e in p.get("evidence", [])) or "(none yet)"
        tried = "\n".join(f"- {q['challenge']}: {q['text']} (queries: {', '.join(q.get('queries') or [])})" for q in past) or "(none)"
        try:
            res = self.nim.chat("understand", "challenge", P.CHALLENGE_SYS + P.persona(self.cfg),
                                P.CHALLENGE_USER.format(statement=cur["statement"], pid=p["id"], status=p.get("status", "new"),
                                                        pillar=p["text"], evidence=ev, tried=tried),
                                max_tokens=900, temperature=0.5, meta={"pillar": p["text"]})
        except ValueError as e:
            print(f"  challenge question failed ({e}); using a plain one")
            res = None
        except RuntimeError as e:
            print(f"  challenge question skipped, the model is unavailable ({e}); trying again next run")
            return
        text, why, queries = TH.clean_challenge(res, p)
        q = self.c.add_question(text, why, queries, origin={"challenge": p["id"], "thesis": cur["version"]})
        if not q:
            return
        tops = Counter(self.c.items[e["id"]]["topic"] for e in p.get("evidence", []) if e["id"] in self.c.items)
        q.update({"challenge": p["id"], "kind": "challenge", "topic": tops.most_common(1)[0][0] if tops else None})
        print(f"challenge: testing pillar {p['id']} with {q['text']!r} ({'; '.join(queries)})")

    # ── human ingenuity ────────────────────────────────────────
    def ingenuity(self):
        """Sort discoveries into the capabilities of config/ingenuity.json by meaning. One embedding call, only
        when the capability descriptions or the embedding model change; no chat calls."""
        try:
            caps = read_json(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "ingenuity.json"), {}).get("capabilities") or []
        except ValueError:
            caps = []
        if not caps:
            return
        model = self.nim.models["embed"]
        ids, M = self.c.vectors(model)
        if not len(ids):
            print(f"ingenuity: no discoveries embedded with {model} yet")
            return
        texts = [c["about"] for c in caps]
        key = model + ":" + hashlib.sha1("\n".join(texts).encode()).hexdigest()[:12]
        g = self.c.ingenuity
        if g.get("key") != key:
            if not self.reserve_ok(1):
                return
            g["key"], g["vecs"] = key, [vec_encode(v) for v in self.nim.embed(texts, "query")]
        Q = np.vstack([vec_decode(v) for v in g["vecs"]])
        S = (M / (np.linalg.norm(M, axis=1, keepdims=True) + 1e-9)) @ (Q / (np.linalg.norm(Q, axis=1, keepdims=True) + 1e-9)).T
        best, top = S.argmax(1), S.max(1)
        home = [i for i, iid in enumerate(ids) if self.c.items[iid]["topic"] == "ancient"]
        # Everything in the ancient domain is placed; a discovery from another domain only if it matches a capability
        # at least as closely as the typical ancient one does (the corpus calibrates its own threshold).
        thr = float(np.median(top[home])) if len(home) >= 6 else 0.35
        out = {c["id"]: [] for c in caps}
        for i, iid in enumerate(ids):
            # A floor keeps loosely related ancient finds (a drought record, a DNA survey) off the capability cards.
            if (i in set(home) and top[i] >= float((self.cfg.get("ingenuity") or {}).get("floor", 0.22))) or top[i] >= thr:
                out[caps[best[i]]["id"]].append((float(top[i]), iid))
        g.update({"updated": today(), "model": model, "threshold": round(thr, 4),
                  "caps": {k: [{"id": iid, "s": round(s, 4)} for s, iid in sorted(v, reverse=True)] for k, v in out.items()}})
        print(f"ingenuity: {sum(len(v) for v in out.values())} discoveries sorted into {len(caps)} capabilities (threshold {thr:.3f})")

    # ── uncharted connections ──────────────────────────────────
    def leaps(self):
        """Literature-based discovery (engine/leaps.py): one model call per full run, a few OpenAlex counts."""
        cfg = self.cfg.get("leaps") or {}
        if not cfg.get("enabled", True):
            return
        if self.mock:  # offline: literature counts and papers come from a stand-in, never from OpenAlex
            LP.oa_count = lambda *terms: 1000 * len(terms)
            LP.oa_papers = lambda *a, **k: []
        L = LP.Leaps(self.c.leaps)
        changed = L.watch(n=int(cfg.get("watch_per_run", 3)))
        for l in changed:
            print(f"leap explored by others since {l['proposed']}: {l['a']} × {l['c']} ({len(l['later'])} papers)")
        if self.mode != "full" or not self.reserve_ok(10) or time.time() - self.t0 > float(self.b.get("max_minutes", 40)) * 60 * 0.85:
            return
        pairs = LP.candidate_pairs(self.c.items, self.nim.models.get("embed"), L.d["examined"], set(cfg.get("favour") or []),
                                   int(cfg.get("pairs_per_run", 5)), families=[set(f) for f in cfg.get("families") or []])
        if not pairs:
            return
        I = self.c.items
        side = lambda it: f"{it['topic']}: {it['title']} | {clip(it.get('summary', ''), 260)} | {', '.join(it.get('concepts') or [])}"
        lines = "\n".join(f"{k} | {side(I[p['a']])} ‖ {side(I[p['b']])} | {p['note'] or '-'}" for k, p in enumerate(pairs))
        res = self.nim.chat("reflect", "leaps", P.LEAP_SYS + P.persona(self.cfg), P.LEAP_USER.format(pairs=lines, max_new=int(cfg.get("propose_per_run", 3))),
                            max_tokens=3000, temperature=0.5, meta={"pairs": pairs})
        for p in pairs:
            L.d["examined"][LP.pair_key(p["a"], p["b"])] = today()
        kept = 0
        existing = {l["id"] for l in L.d["leaps"]}
        for prop in (res.get("leaps") or [])[: int(cfg.get("propose_per_run", 3))]:
            try:
                pair = pairs[int(prop.get("p"))]
            except (TypeError, ValueError, IndexError):
                continue
            leap, why = L.check(prop, cfg, pair, I, self.nim.models["reflect"])
            print(f"  leap {prop.get('a')!r} × {prop.get('c')!r}: {why}")
            if leap and leap.get("status") == "known":
                L.d.setdefault("known", []).append({"a": prop.get("a"), "c": prop.get("c"), "co": leap["co"], "items": [pair["a"], pair["b"]], "date": today()})
                del L.d["known"][:-40]
            if leap and leap.get("id") and leap["id"] not in existing and kept < int(cfg.get("keep_per_run", 2)):
                L.d["leaps"].append(leap)
                existing.add(leap["id"])
                kept += 1
        for k in list(L.d["examined"])[:-600]:
            del L.d["examined"][k]
        self.stats["leaps_kept"] += kept
        self.stats["openalex_leap_requests"] += L.requests
        print(f"leaps: {len(pairs)} pairs considered, {kept} uncharted connections kept, {L.requests} OpenAlex requests")

    # ── 10. resolve one ripe question ──────────────────────────
    @staticmethod
    def answered_with(q):
        """How many pieces of evidence the question had when its answer was written."""
        a = q.get("answer") or {}
        if "n_evidence" in a:
            return int(a["n_evidence"])
        used = [q["evidence"].index(i) for i in a.get("evidence") or [] if i in q.get("evidence", [])]
        return max(used) + 1 if used else len(q.get("evidence") or [])

    def resolve(self):
        """One write-up a run: a question with enough evidence first; then an owner's answered question whose new
        evidence since the answer is as much again (the answer is written afresh, the earlier one kept); then a question
        that found some evidence but none for question_dormant_after searches (written up with what it has, as a
        partial answer, rather than searched for ever)."""
        need = self.cfg["reflection"]["evidence_to_resolve"]
        after = int(self.b.get("question_dormant_after", 8))
        since = lambda q: q.get("searches", 0) - int(q.get("evidence_search", q.get("first_evidence_search", 0)) or 0)
        ripe = [q for q in self.c.open_questions() if len(q["evidence"]) >= need]
        again = [q for q in self.c.questions if self.watching(q) and len(q["evidence"]) - self.answered_with(q) >= need]
        stalled = [q for q in self.c.open_questions() if q["evidence"] and len(q["evidence"]) < need and not q.get("candidates")
                   and not q.get("challenge") and since(q) >= after]
        if ripe:
            q, basis = max(ripe, key=lambda q: len(q["evidence"])), None
        elif again:
            q, basis = max(again, key=lambda q: len(q["evidence"]) - self.answered_with(q)), "revised"
        elif stalled:
            q, basis = max(stalled, key=since), "stalled"
        else:
            return
        ev = [self.c.items[i] for i in q["evidence"][-8:] if i in self.c.items]
        notes = q.get("evidence_notes") or {}
        lines = "\n".join(f"{it['id']} | {it['title']} | {(notes.get(it['id']) or {}).get('stance', '?')}: {(notes.get(it['id']) or {}).get('note', '')}"
                          f" | {it['summary']} | {'; '.join(it['key_claims'])}" for it in ev)
        res = self.nim.chat("reflect", "resolve", P.RESOLVE_SYS + P.persona(self.cfg), P.RESOLVE_USER.format(question=q["text"], evidence=lines),
                            max_tokens=4000, temperature=0.4)
        if basis == "revised":
            q["earlier_answers"] = ((q.get("earlier_answers") or []) + [{**q["answer"], "status": q["status"]}])[-3:]
        q["status"] = "answered" if str(res.get("status")).startswith("answered") else "explored"
        q["answered_at"] = iso()
        q["answer"] = {"text": str(res.get("answer", "")).strip(), "confidence": str(res.get("confidence", "low")),
                       "date": today(), "model": self.nim.models["reflect"], "evidence": [it["id"] for it in ev], "n_evidence": len(q["evidence"]),
                       **({"basis": basis} if basis else {})}
        cited = set(re.findall(r"\[([0-9a-f]{12})\]", q["answer"]["text"]))
        q["answer"]["cited"] = [it["id"] for it in ev if it["id"] in cited]
        # Follow-ups only from a first full answer: a revision or a write-up of a stalled question adds no new questions.
        for f in (res.get("follow_ups") or [])[:2] if not basis else []:
            if isinstance(f, dict) and f.get("text"):
                nq = self.c.add_question(str(f["text"]), f"Follow-up to: {q['text']}", [str(x) for x in f.get("queries") or []] or None,
                                         origin={"question": q["id"]})
                if nq:
                    nq["topic"] = q.get("topic")
        self.stats["resolved"] += 1
        print(f"resolved{f' ({basis})' if basis else ''}: {q['text']!r} → {q['status']}")

    # ── 10b. investigations: competing hypotheses for each question ──
    def _ev_lines(self, q, notes=True):
        I = self.c.items
        out = []
        for i in q.get("evidence") or []:
            if i not in I:
                continue
            it, n = I[i], (q.get("evidence_notes") or {}).get(i) or {}
            ev = it.get("evidence") or {}
            bits = [i, it["title"], f"{ev.get('type', '?')}, {ev.get('strength', '?')}"]
            if notes:
                bits.append(f"{n.get('stance', '?')}: {n.get('note', '')}" if n else "?")
            bits.append("; ".join(it.get("key_claims") or [])[:500])
            out.append(" | ".join(bits))
        return "\n".join(out)

    def investigate(self):
        """Turn questions with evidence into investigations (engine/inquiry.py): competing hypotheses, what each
        predicts, how each piece of evidence bears on each, and experiments that would tell them apart. One family
        frames it; a model of another family weighs the same evidence blind; only readings both agree on count.
        Reframed when the evidence changes. A few questions a run, the cheap second checks first."""
        cfg = self.cfg.get("investigation") or {}
        if not cfg.get("enabled", True):
            return
        rank = {"open": 0, "explored": 1, "answered": 2}
        tries = int(cfg.get("tries", 2))
        # A reply that fails (too long, or unreadable) is tied to the step, the evidence and the framing it was for. Two
        # failures on the same one set that investigation aside until its evidence or framing changes: checks go first,
        # so one investigation a model cannot answer would otherwise stop all of them every run.
        tag = lambda need, q: f'{need}:{len(q.get("evidence") or [])}:{(q.get("investigation") or {}).get("v", 0)}'
        stuck = lambda need, q: (q.get("inv_fail") or {}).get("key") == tag(need, q) and q["inv_fail"].get("n", 0) >= tries

        def failed(need, q, e, what):
            f = q.get("inv_fail") or {}
            q["inv_fail"] = {"key": tag(need, q), "n": (f.get("n", 0) if f.get("key") == tag(need, q) else 0) + 1}
            left = "set aside until its evidence changes" if q["inv_fail"]["n"] >= tries else "trying again next run"
            print(f"  {what} of {q['id']} failed: {str(e)[:100]}; {left}")
            done["failed"] += 1

        todo = sorted(((IQ.needs(q, int(cfg.get("min_evidence", 2))), q) for q in self.c.questions), key=lambda x: (
            x[0] != "check", rank.get(x[1].get("status"), 3), -len(x[1].get("evidence") or [])))
        todo = [(n, q) for n, q in todo if n and not stuck(n, q)][: int(cfg.get("per_run", 3))]
        done = Counter()
        for need, q in todo:
            if not self.late_ok(0.7) or not self.reserve_ok(8):
                break
            ev = [i for i in q["evidence"] if i in self.c.items]
            if need == "frame":
                prev = q.get("investigation") or {}
                before = "\n".join(f'{h["id"]}: {h["text"]}' for h in IQ.live(prev)) or "(none yet)"
                try:
                    res = self.nim.chat("understand", "investigate", P.INVESTIGATE_SYS,
                                        P.INVESTIGATE_USER.format(question=q["text"], why=q.get("why") or "", settles=q.get("settles") or "(not stated)",
                                                                  previous=before, evidence=self._ev_lines(q)),
                                        max_tokens=min(9000, 3000 + 250 * len(ev)), temperature=0.2, meta={"ev": ev, "prev": [h["id"] for h in IQ.live(prev)]})
                except ValueError as e:
                    failed(need, q, e, "framing")
                    continue
                except RuntimeError as e:  # no model answers this run: the rest would fail the same way
                    print(f"  investigations stopped: {str(e)[:120]}; the rest wait for the next run")
                    break
                framed = IQ.clean_frame(res, set(ev), prev, iso())
                if not framed:
                    print(f"  investigation of {q['id']}: the reply had fewer than two hypotheses; trying again next run")
                    continue
                hyps, weighs, exps, summary = framed
                q.pop("inv_fail", None)
                q["investigation"] = {"v": int(prev.get("v", 0)) + 1, "framed": iso(), "model": self.nim.models.get("understand"),
                                      "evidence_seen": sorted(q["evidence"]), "hypotheses": hyps, "weighs": weighs, "experiments": exps,
                                      "summary": summary, "checked": False, "history": prev.get("history") or []}
                done["framed"] += 1
            inv = q["investigation"]
            first = inv.get("model") or self.nim.models.get("understand")
            second = self.nim.models.get("second")
            if second and NIM.family(second) == NIM.family(first):
                second = self.nim.second_opinion(first)
            if not second:
                print("  investigation check: no model of another family available; readings wait, uncounted")
                continue
            hyp_txt = "\n".join(f'{h["id"]}: {h["text"]} (predicts: {h["predicts"]})' for h in IQ.live(inv))
            try:
                res = self.nim.chat("second", "weigh", P.WEIGH_SYS,
                                    P.WEIGH_USER.format(question=q["text"], hypotheses=hyp_txt, evidence=self._ev_lines(q, notes=False)),
                                    max_tokens=min(10000, 2000 + 150 * len(IQ.live(inv)) * len(ev)), temperature=0.1,
                                    meta={"ev": ev, "h": [h["id"] for h in IQ.live(inv)]})
            except ValueError as e:  # this one's reply did not fit or parse; its readings wait, uncounted
                failed("check", q, e, f"the check ({self.nim.models.get('second') or second})")
                continue
            except RuntimeError as e:
                print(f"  investigation checks stopped ({self.nim.models.get('second') or second}): {str(e)[:120]}; readings wait, uncounted")
                break
            q.pop("inv_fail", None)
            IQ.merge_second(inv, IQ.clean_weighs(res, {h["id"] for h in IQ.live(inv)}, set(ev)), self.nim.models.get("second") or second)
            inv["checked"] = iso()
            inv["history"] = (inv.get("history") or []) + [IQ.snapshot(inv, iso())]
            del inv["history"][:-60]
            state, lead = IQ.standing(inv)
            done["checked"] += 1
            done["agreed"] += sum(1 for w in inv["weighs"] if IQ.counted(w))
            print(f"  investigation {q['id']}: {len(IQ.live(inv))} hypotheses, {state}{' (' + lead + ')' if lead else ''}")
        self.stats["investigations_framed"] += done["framed"]
        self.stats["investigations_checked"] += done["checked"]
        if done:
            print("investigations: " + ", ".join(f"{v} {k}" for k, v in done.items()))

    # ── 11. grade predictions that have come due ───────────────
    def prepare_predictions(self, preds):
        """Count predictions get their windows and baseline measured now (OpenAlex); paper predictions pass through."""
        out = []
        for p in (preds if isinstance(preds, list) else [])[:3]:
            if not isinstance(p, dict) or not p.get("claim"):
                continue
            if str(p.get("kind", "")).lower() == "count" or p.get("term"):
                try:
                    t = (self.c.trends.get("terms") or {}).get(str(p.get("term") or "").strip().lower()) or {}
                    f = {"name": t["field"], "id": t["field_id"]} if t.get("field_id") else None
                    extra = None if self.mock else FC.new_count_prediction(p, iso(), f)
                except Exception as e:
                    print(f"  count prediction skipped: {type(e).__name__}")
                    extra = None
                if not extra:
                    continue
                out.append({**p, "due": extra.pop("due"), "extra": extra})
            else:
                out.append(p)
        return out

    def grade(self):
        """Grade due predictions. Count predictions: OpenAlex counts, no model call. Paper predictions: the engine's own
        discoveries plus arXiv and OpenAlex searched over the prediction's window, judged against its resolves_if."""
        due = self.L.due()
        for p in [p for p in due if p.get("kind") == "count"]:
            try:
                out, got, why = FC.grade_count(p) if not self.mock else ("unclear", None, "mock")
            except Exception as e:
                print(f"  count grading deferred: {type(e).__name__}")
                continue
            p.update({"status": out, "observed_change": got, "reason": why, "graded": iso()})
            print(f"prediction graded: {p['status']} ({p['confidence']:.0%}) {p['claim']!r}")
        due = [p for p in due if p.get("kind") != "count"]
        if due and self.reserve_ok(len(due) * 2 + 2):
            model = self.nim.models["embed"]
            try:
                qv = [vec_decode(vec_encode(v)) for v in self.nim.embed([p["claim"] for p in due], "query")]
            except RuntimeError as e:  # no embedding model answers: papers are ordered by the words they share with the claim
                if not NIM.model_failed(e):
                    raise
                qv = [None] * len(due)
                print("  grading orders papers by shared words: no embeddings this run")
            by_words = lambda claim, rows, txt: [r for _, _, r in sorted(((-R.similarity(R.embed(claim), R.embed(txt(r))), n, r)
                                                                          for n, r in enumerate(rows)), key=lambda z: z[:2])]
            for p, qvec in zip(due, qv):
                window = [it for it in self.c.items.values() if p["made"] <= it["added"] <= p["due"]]
                if qvec is not None:
                    window = [it for it in window if it.get("vec") and it.get("embed_model") == model]
                    window.sort(key=lambda it: -float(vec_decode(it["vec"]) @ qvec))
                else:
                    window = by_words(p["claim"], [it for it in window if has_note(it)], R.text_of)
                rows = [(it["id"], "corpus", it.get("published") or it["added"][:10], it["title"], clip(it.get("summary", ""), 240)) for it in window[:8]]
                if not self.mock:
                    queries = p.get("queries") or [scholarly._key_terms(p["claim"], 4)]
                    lit = FC.literature_window(queries, p["made"][:10], p["due"][:10])
                    if lit:
                        lv = None
                        if qvec is not None:
                            try:
                                lv = self.nim.embed([f"{x['title']}. {x['text']}" for x in lit], "passage")
                            except RuntimeError as e:
                                if not NIM.model_failed(e):
                                    raise
                        if lv is not None:
                            lit = [x for _, x in sorted(zip((float(vec_decode(vec_encode(e)) @ qvec) for e in lv), lit), key=lambda z: -z[0])][:12]
                        else:
                            lit = by_words(p["claim"], lit, lambda x: f"{x['title']}. {x['text']}")[:12]
                    p["papers_checked"] = len(lit)
                    rows += [(f"L{k}", x["source"], x["date"], x["title"], x["text"]) for k, x in enumerate(lit)]
                else:
                    lit = []
                lines = "\n".join(" | ".join(map(str, r)) for r in rows) or "(no papers found in the window)"
                try:
                    res = self.nim.chat("understand", "grade", P.GRADE_SYS,
                                        P.GRADE_USER.format(made=p["made"][:10], due=p["due"][:10], confidence=p["confidence"], claim=p["claim"],
                                                            resolves_if=p.get("resolves_if") or "(not stated: judge the claim as written)", items=lines),
                                        max_tokens=2000, temperature=0.1, meta={"confidence": p["confidence"], "ids": [it["id"] for it in window[:3]]})
                except ValueError:
                    continue
                out = str(res.get("outcome", "")).lower()
                refs = [str(i) for i in res.get("evidence") or []]
                p["status"] = out if out in ("hit", "miss", "unclear") else "unclear"
                p["evidence"] = [i for i in refs if i in self.c.items][:5]
                p["papers"] = [{k: lit[int(i[1:])][k] for k in ("title", "url", "source", "date")} for i in refs
                               if re.fullmatch(r"L\d+", i) and int(i[1:]) < len(lit)][:5]
                p["reason"] = clip(str(res.get("reason", "")), 300)
                p["graded"] = iso()
                print(f"prediction graded: {p['status']} ({p['confidence']:.0%}) {p['claim']!r}")
        cal = FC.fit_calibration(self.L.predictions)
        if cal:
            self.c.state["calibration"] = cal

    # ── rising fields ──────────────────────────────────────────
    def field_of(self, it):
        """The OpenAlex fields a discovery belongs to (those of its topics, main one first), else the commonest field
        among its domain's discoveries. A phrase is counted only within them, so a word that means something else in
        another field (coherence in optics and in climate records) is not counted as the same idea, while a paper that
        spans two fields (Psychology and Neuroscience) is counted in both. {"name", "id", "names"}, or None if unknown."""
        names = FC.fields()
        a = (it or {}).get("authority") or {}
        fs = [f for f in a.get("topic_fields") or [] if f.get("name") in names]
        if not fs and a.get("field") in names:
            fs = [{"name": a["field"], "id": names[a["field"]]}]
        if not fs and (it or {}).get("topic"):
            c = Counter((x.get("authority") or {}).get("field") for x in self.c.items.values() if x.get("topic") == it["topic"])
            fs = [{"name": n, "id": names[n]} for n, _ in c.most_common() if n in names][:1]
        if not fs:
            return None
        return {"name": " / ".join(f["name"] for f in fs), "id": "|".join(f["id"] for f in fs), "names": [f["name"] for f in fs]}

    def rising(self):
        """Yearly share of a field's papers (OpenAlex) for ideas from the corpus; no model calls. Full runs only, except
        that counts made under an older way of choosing the field are redone in any run, since the Horizon page shows them."""
        cfg = self.cfg.get("rising") or {}
        if not cfg.get("enabled", True) or self.mock:
            return
        T = self.c.trends.setdefault("terms", {})
        redo = sorted(((c, self.c.items.get(t.get("item")) or {"topic": t.get("topic")}) for c, t in T.items() if t.get("scope") != RISING_SCOPE),
                      key=lambda x: not (T[x[0]].get("m") or {}).get("rising"))[: int(cfg.get("redo_per_run", 80))]
        if self.mode != "full" and not redo:
            return
        stale = FC._d(iso(now() - timedelta(days=int(cfg.get("recheck_days", 60)))))
        favour = set((self.cfg.get("leaps") or {}).get("favour") or [])
        cands = []
        for it in sorted(self.c.items.values(), key=lambda it: it["added"], reverse=True)[:120]:
            for c in it.get("concepts") or []:
                c = c.strip().lower()
                if 3 < len(c) <= 50 and len(c.split()) <= 4 and (c not in T or T[c].get("checked", "") < stale):
                    cands.append((-(it["topic"] in favour), c, it))
        for l in self.c.leaps.get("leaps") or []:
            for c, i in zip((l["a"], l["c"]), l["items"]):  # each term belongs to the discovery on its own side
                if c.lower() not in T:
                    cands.append((-1, c.lower(), self.c.items.get(i) or {}))
        seen, todo = {c for c, _ in redo}, list(redo)
        for _, c, it in sorted(cands, key=lambda x: x[0]):
            if c not in seen and len(todo) < len(redo) + (int(cfg.get("terms_per_run", 6)) if self.mode == "full" else 0):
                seen.add(c)
                todo.append((c, it))
        # Papers recorded before all their topics' fields were kept get them now, 50 to a request.
        need = {it["authority"]["openalex"]: it for _, it in todo if (it.get("authority") or {}).get("openalex") and "topic_fields" not in it["authority"]}
        for wid, fs in (authority.fetch_topic_fields(list(need)) if need else {}).items():
            for w, it in need.items():
                if str(w).rsplit("/", 1)[-1] == wid:
                    it["authority"]["topic_fields"] = fs
                    self.c.touch(it["id"])
        end = FC.last_complete_year()
        n = 0
        for c, it in todo:
            f = self.field_of(it)
            fid = f["id"] if f else None
            s = FC.year_series(c, fid)
            m = FC.momentum(s, FC.total_series(fid), end, int(cfg.get("min_papers", 20)))
            T[c] = {"term": c, "topic": it.get("topic"), "item": it.get("id"), "field": f["name"] if f else None, "fields": f["names"] if f else [],
                    "field_id": fid, "scope": RISING_SCOPE, "series": {y: s[y] for y in sorted(s) if int(y) >= end - 9}, "checked": today(), "m": m}
            n += 1
        rising = sorted((t for t in T.values() if (t.get("m") or {}).get("rising")), key=lambda t: -t["m"]["score"])
        self.c.trends["updated"] = today()
        self.stats["rising_checked"] = n
        print(f"rising: checked {n} terms in OpenAlex{f' ({len(redo)} re-counted within their fields)' if redo else ''}; "
              f"{len(rising)} rising of {len(T)} tracked" + (f" (top: {rising[0]['term']} {rising[0]['m']['g1'] - 1:+.0%})" if rising else ""))

    def rising_text(self, n=8):
        T = (self.c.trends.get("terms") or {}).values()
        top = sorted((t for t in T if (t.get("m") or {}).get("rising")), key=lambda t: -t["m"]["score"])[:n]
        return "\n".join(f"- {t['term']} | {t.get('topic')} | {t.get('field') or 'all fields'} | {t['m']['papers']} | {t['m']['g1'] - 1:+.0%} | "
                         f"{t['m']['g3'] - 1:+.0%}/yr" for t in top) or "(none tracked yet)"

    # ── the loop ───────────────────────────────────────────────
    def authority(self):
        """Publication status, venue, citations and impact from OpenAlex (no model calls)."""
        before = {i: it.get("authority") for i, it in self.c.items.items()}
        looked, found = authority.enrich(list(self.c.items.values()), mock=self.mock)
        for i, it in self.c.items.items():
            if it.get("authority") is not before[i]:
                self.c.touch(i)
        if looked:
            print(f"authority: checked {looked} papers in OpenAlex, {found} found")
        self.stats["authority_checked"], self.stats["authority_found"] = looked, found

    def people(self):
        """Public profiles (OpenAlex) of the people who wrote what the engine kept, so the site can show who did the work."""
        path = self.c._p("people.json")
        store = read_json(path, {}) or {}
        n = int((self.cfg.get("people") or {}).get("per_run", 400))
        asked, found = people.refresh(list(self.c.items.values()), store, limit=n, mock=self.mock)
        if asked:
            print(f"people: looked up {asked} authors in OpenAlex, {found} found ({len(store)} known)")
        gh = self.cfg["sources"].get("github") or {}
        m_asked, m_found = people.refresh_makers(list(self.c.items.values()), store, limit=int(gh.get("profiles_per_run", 60)), mock=self.mock)
        if m_asked:
            print(f"people: looked up {m_asked} makers on GitHub and Hugging Face, {m_found} found")
        if asked or m_asked:
            write_json(path, store)
        self.stats["people_checked"], self.stats["people_found"] = asked, found
        self.stats["makers_checked"], self.stats["makers_found"] = m_asked, m_found

    def places_queue(self):
        """Discoveries read before places were asked for, those whose domain is most often about a place first."""
        first = {"earth": 0, "ancient": 0, "life": 1, "wonder": 1, "sound": 2}
        return sorted((it for it in self.c.items.values() if "places" not in it),
                      key=lambda it: (first.get(it.get("topic"), 3), it["added"]))

    def places(self):
        """Where on Earth the work was about (places named by the reading model, found on Wikipedia) and where it was
        done (the authors' institutions, located by OpenAlex), stored in geo.json for the World page."""
        cfg = self.cfg.get("places") or {}
        if not cfg.get("enabled", True):
            return
        path = self.c._p("geo.json")
        store = read_json(path, {}) or {}
        P_, I_ = store.setdefault("places", {}), store.setdefault("institutions", {})
        changed = False
        # 1. older discoveries: ask where they were about, a batch to a call
        size, calls = int(cfg.get("batch", 10)), int(cfg.get("calls_per_run", 3))
        asked = 0
        queue = self.places_queue()
        for k in range(0, min(len(queue), size * calls), size):
            if not self.reserve_ok(8):
                break
            batch = queue[k : k + size]
            notes = "\n\n".join(f"{n}. {it['title']}\n{clip(it.get('summary') or '', 500)}\nMethod: {clip(it.get('method') or '', 300)}"
                                 for n, it in enumerate(batch, 1))
            try:
                res = self.nim.chat("understand", "places", P.PLACES_SYS, P.PLACES_USER.format(notes=notes), max_tokens=1500,
                                    temperature=0.2, meta={"n": len(batch)})
            except (ValueError, RuntimeError) as e:
                if isinstance(e, RuntimeError) and not NIM.model_failed(e):
                    raise
                print(f"  places: a batch failed ({e})")
                if self.nim.gave_up("understand"):
                    break
                continue
            got = res.get("places") if isinstance(res.get("places"), dict) else {}
            if not got:
                continue
            for n, it in enumerate(batch, 1):
                it["places"] = geo.clean_places(got.get(str(n)) or [])
                self.c.touch(it["id"])
            asked += len(batch)
        # 2. look up the places named, new ones first; ones not found are asked again after a while
        stale = iso(now() - timedelta(days=int(cfg.get("retry_days", 45))))[:10]
        guess = {}
        for it in sorted(self.c.items.values(), key=lambda it: it["added"], reverse=True):
            for p in it.get("places") or []:
                guess.setdefault(p["name"], (p.get("lat"), p.get("lon")))
        todo = [n for n in guess if n not in P_ or (P_[n].get("precision") != "place" and P_[n].get("checked", "") < stale)
                or ("lat" not in P_[n] and geo.country_named(n))]  # unplaced, but a country can now be read from its name
        todo = todo[: int(cfg.get("lookups_per_run", 60))]
        found = 0
        if todo:
            got = geo.locate(todo, None if self.mock else http_get, today(), searches=int(cfg.get("searches_per_run", 15)))
            for n, rec in got.items():
                if rec.get("precision") != "place" and not geo.is_country(n):
                    rec = geo.from_guess(n, *guess[n], today()) or rec
                P_[n] = rec
                found += "lat" in rec
            changed = True
        # 3. where the work was done: the authors' institutions
        ids = {str(i.get("openalex")).rsplit("/", 1)[-1] for it in self.c.items.values()
               for a in (it.get("authority") or {}).get("authors") or [] for i in a.get("institutions") or [] if i.get("openalex")}
        missing = sorted(ids - set(I_))[: int(cfg.get("institutions_per_run", 400))]
        if missing and not self.mock:
            try:
                got = geo.institutions(missing, http_get)
            except Exception as e:  # noqa: BLE001 — tried again next run
                print(f"  places: institution lookup failed ({e})")
                got = {}
            for i in missing:
                I_[i] = got.get(i) or {"checked": today()}
            changed = changed or bool(got)
        if asked or changed:
            store["updated"] = today()
            write_json(path, store)
        placed = sum("lat" in r for r in P_.values())
        print(f"places: asked about {asked} discoveries; looked up {len(todo)} places, {found} placed ({placed} of {len(P_)} known); "
              f"{len(missing) if not self.mock else 0} institutions looked up ({sum('lat' in r for r in I_.values())} located)")
        self.stats["places_asked"], self.stats["places_found"] = asked, found

    def scrutiny(self):
        """How the wider literature treats what the engine has kept, without model calls: Crossref notices (corrections,
        retractions, expressions of concern) for published papers, and Semantic Scholar's record of who cites each
        discovery and why. A retracted paper stops counting as evidence for any question."""
        src = self.cfg["sources"]
        if (src.get("crossref") or {}).get("enabled", True):
            due = {}
            for it in self.c.items.values():
                d = scholarly.published_doi(it)
                if d and authority._age_days((it.get("notices") or {}).get("checked")) >= 30:
                    due[d] = it
            if due:
                try:
                    found = {d: [] for d in due} if self.mock else scholarly.crossref_updates(sorted(due))
                except Exception as e:
                    print(f"  crossref failed: {e}")
                    found = {}
                flagged = 0
                for d, notes in found.items():
                    it = due[d]
                    it["notices"] = {"checked": today(), "source": "Crossref", "items": notes}
                    self.c.touch(it["id"])
                    if notes:
                        flagged += 1
                        print(f"  notice: {', '.join(n['label'] for n in notes)} for {it['title'][:60]!r}")
                    if any(n.get("type") == "retraction" for n in notes):
                        self.retract(it)
                self.stats["notices_checked"], self.stats["notices_found"] = len(found), flagged
                print(f"crossref: checked {len(found)} published papers for notices, {flagged} flagged")
        s2 = src.get("semantic_scholar") or {}
        n = int(s2.get("citations_per_run", 8))
        if n <= 0:
            return
        age = int(s2.get("cite_after_days", 21))
        todo = sorted((it for it in self.c.items.values() if scholarly.s2_id(it) and authority._age_days(it.get("published") or it["date"]) >= age
                       and authority._age_days((it.get("cited") or {}).get("checked")) >= 30),
                      key=lambda it: ((it.get("cited") or {}).get("checked") or "", -len(it.get("answers") or [])))[:n]
        got, t_start = 0, time.time()
        limit = float(self.b.get("max_minutes", 40)) * 60
        for it in todo:
            # Citation checks are slow without a key (Semantic Scholar's shared pool); they wait for the next run rather
            # than push a slow run towards the job's time limit.
            if not self.mock and (time.time() - self.t0 > limit or time.time() - t_start > 150):
                print("  citations: out of time for this run; the rest wait for the next")
                break
            try:
                rec = ({"found": True, "checked": today(), "source": "Semantic Scholar", "n": 2, "influential": 1,
                        "intents": {"background": 1, "methodology": 0, "result": 1},
                        "notable": [{"title": "A mock replication", "year": 2026, "url": "https://example.org/rep", "influential": True,
                                     "intents": ["result"], "context": "consistent with the results of the earlier study"}]}
                       if self.mock else scholarly.citation_context(it))
            except Exception as e:
                print(f"  citations: stopping ({e})")
                break
            if rec:
                it["cited"] = rec
                self.c.touch(it["id"])
                got += 1
        self.stats["citations_checked"] = got
        if got:
            print(f"citations: checked who cites {got} discoveries (Semantic Scholar)")

    def retract(self, it):
        it["retracted"] = True
        for q in self.c.questions:
            if it["id"] in q.get("evidence", []):
                q["evidence"].remove(it["id"])
                q.setdefault("rejected", []).append(it["id"])
                q.setdefault("evidence_notes", {})[it["id"]] = {"stance": "withdrawn", "note": "The paper was retracted."}
                print(f"  withdrawn as evidence (retracted): {it['title'][:60]!r} from {q['text'][:60]!r}")
        if it["id"] in self.c.items:
            it["answers"] = []
            self.c.touch(it["id"])

    def _stage(self, name, fn, *args):
        """Record stage-level health without losing completed discoveries."""
        try:
            with self.timer(name):
                fn(*args)
            self.stage_status[name] = {"status": "completed"}
        except BudgetExhausted:
            self.stage_status[name] = {"status": "deferred", "reason": "budget exhausted"}
            raise
        except Exception as e:  # noqa: BLE001 — logged and surfaced as a workflow warning
            self.skipped[name] = runlog.scrub(f"{type(e).__name__}: {e}")[:300]
            self.stage_status[name] = {"status": "deferred", "reason": self.skipped[name]}
            print(f"::warning::{name} skipped this run: {type(e).__name__}: {e}")

    def read_checkpoint(self, iid, cand):
        """A completed note is stored before any embedding or scientific linking call."""
        old = self.c.items.get(iid)
        try:
            it = self.understand(cand)
            if not has_note(it):
                raise ValueError("missing research note")
        except ContentRejected:
            self.recovery.failed(iid, "content screen refused source", terminal=True)
            self.stats["content_refused"] += 1
            return None
        except (ValueError, RuntimeError) as e:
            if isinstance(e, RuntimeError) and not NIM.model_failed(e):
                raise
            self.recovery.failed(iid, "model unavailable" if NIM.model_failed(e) else "unusable research note or source")
            self.stats["read_failed"] += 1
            return None
        if old:
            # Preserve identity, first discovery time and existing evidence history.
            it = {**old, **it, **{k: old[k] for k in ("id", "slug", "added", "date", "links", "answers", "found_via") if k in old}}
            for k in ("vec", "cvec", "embed_model", "novelty", "linked"):
                it.pop(k, None)
            self.stats["notes_recovered"] += 1
        it["vec_wait"] = iso()
        it["question_wait"] = iso()
        self.c.checkpoint_item(it)
        self.recovery.complete(iid)
        print(f"  + [{it['topic']}] {it['title']}")
        return it

    def recover_notes(self, new_items):
        self.recovery.reconcile()
        for iid, cand in self.recovery.due(int(self.b.get("recovery_reads_per_run", 2))):
            if not self.reserve_ok(20) or self.nim.gave_up("understand"):
                break
            # Legacy notes without stored source text must fetch the original, not summarize the title.
            if not cand.get("text") and not self.mock:
                cand["text"] = fetch_page_text(cand["url"])
            it = self.read_checkpoint(iid, cand)
            if it:
                new_items.append(it)

    def run(self):
        new_items = []
        initial_ids = set(self.c.items)
        st = self.c.state
        for k in ("history", "last_run"):  # records saved before a scrub pattern was added are cleaned on the next run
            if k in st:
                st[k] = runlog.scrub_tree(st[k])
        try:
            self.hold_reserve()
            try:
                self._stage("domains", self.migrate_domains)
                self._stage("meaning", self.migrate_meaning)
                self._stage("migrate", self.migrate_embeddings)
                self.mode_max_items = int(self.b.get("max_new_items_per_run", 6))
                self._stage("listen", self.listen)
                self.allocate()
                with self.spend("read"):
                    self._stage("recover_notes", self.recover_notes, new_items)
                self._stage("secondary_index", self.secondary_index)
                recovered_ids = {it["id"] for it in new_items}
                pending_q = [it for it in self.c.items.values() if it.get("question_wait") and has_note(it) and it["id"] not in recovered_ids]
                if pending_q:
                    self._stage("recover_question_matches", self.match_questions, pending_q[:32])
                if any(q.get("candidates") for q in self.active_questions()):
                    y0 = self.stats["evidence_judged_yes"] + self.stats["evidence_judged_no"]
                    with self.spend("judge"):
                        self._stage("judge", self.judge_evidence)
                    self.gain["judge"] += self.stats["evidence_judged_yes"]
                    self.units["judge"] += self.stats["evidence_judged_yes"] + self.stats["evidence_judged_no"] - y0
                # Before planning, so the pillar under test is searched this run; one quick call.
                self._stage("challenge", self.challenge)
                self._stage("adversarial", self.adversarial)
                self._stage("claims", self.verify_claims)
                # Links already waiting from earlier runs are checked before reading can use up the run's time: on a slow
                # day reading alone takes all of it, and the check at the end never came (17 links waited three runs).
                if (self.cfg.get("linking") or {}).get("confirm_waiting_first", True):
                    self._stage("confirm_waiting", self.confirm_waiting)
                self._stage("ingenuity", self.ingenuity)  # early, cheap: no chat calls, one embedding when the list changes
                with self.timer("plan"):
                    queries = self.plan()
                print(f"plan: {len(queries)} queries")
                with self.timer("gather"):
                    cands = self.gather(queries)
                print(f"gather: {len(cands)} new candidates")
                # Recovery owns selected work; do not triage a pending read a second time.
                cands = [c for c in cands if Corpus.item_id(c["url"]) not in self.c.recovery]
                with self.timer("triage"):
                    picked = self.triage(cands)
                quiet = len(cands) < int(self.b.get("quiet_candidates", 4))
                if quiet:
                    print(f"quiet run: only {len(cands)} new candidates")
                with self.timer("read"), self.spend("read"):
                    queued = [(self.recovery.enqueue(cand), cand) for cand in picked]
                    self.c.save_recovery()
                    for iid, cand in queued:
                        if iid is None:
                            continue
                        if not self.reserve_ok(12):
                            break
                        it = self.read_checkpoint(iid, cand)
                        if it:
                            new_items.append(it)
                        if self.nim.gave_up("understand"):
                            self.stats["read_stopped"] = 1
                            break
                if new_items:
                    with self.timer("connect"), self.spend("read"):
                        try:
                            self.embed_items(new_items)
                        except (RuntimeError, ValueError) as e:
                            if isinstance(e, RuntimeError) and not NIM.model_failed(e):
                                raise
                            for it in new_items:  # saved as read; the next run with embeddings links and places them
                                it["vec_wait"] = iso()
                            print(f"  no embeddings this run: {len(new_items)} read or recovered notes are linked by the word index; they are placed by meaning once embeddings return")
                        done = [it for it in new_items if it.get("vec") and it.get("embed_model") == self.nim.models["embed"]]
                        ids, M = self.c.vectors(self.nim.models["embed"])
                        new_ids = {it["id"] for it in new_items}
                        prior = [j for j, iid in enumerate(ids) if iid not in new_ids]
                        for it in done:
                            it["novelty"] = round(1 - float((M[prior] @ vec_decode(it["vec"])).max()), 3) if prior else 1.0
                            it.pop("vec_wait", None)
                            self.c.touch(it["id"])
                        if done:
                            self.confirm_links(self.connect(done))  # counted below only once a second family agrees
                        unvec = [it for it in new_items if it not in done]
                        if unvec:  # no embeddings this run: the word index proposes their pairs
                            self.confirm_links(self.connect_words(unvec))
                        self.match_questions(new_items)
                    for it in new_items:
                        self.gain["read"] += (self.L.link_score(it) + 0.5 * bool(it.get("answers"))
                                              + 0.3 * min(1.0, (it.get("novelty") or 0) / 0.5))
                    self.units["read"] += len(new_items)
                    fresh = [it for it in new_items if it["id"] not in initial_ids]
                    if fresh:
                        self._stage("digest", self.digest, fresh)
                filled = [it for it in getattr(self, "filled", []) if not it.get("linked")]
                if filled:  # read while embeddings were down; their vectors came this run (migrate_embeddings)
                    with self.timer("connect"), self.spend("read"):
                        self._stage("link_waited", lambda: self.confirm_links(self.connect(filled)))
                # Re-plan the maintenance work with what is actually left. A light run spends it only on work that has paid
                # as well per call as reading new papers; the rest is banked for the next full run.
                left = self.nim.max_calls - self.nim.calls
                self.allocate(budget=left, overhead=8, only=("deepen", "relink"),
                              min_yield=self.planner.yield_per_call("read") if self.mode == "light" else None)
                with self.spend("relink"):
                    self._stage("relink", self.relink)
                    self._stage("bridge", self.bridge)
                self._stage("confirm", self.confirm_links, None, True)
                with self.spend("deepen"):
                    self._stage("deepen", self.deepen)
                self._stage("authority", self.authority)
                self._stage("people", self.people)
                with self.spend("places"):
                    self._stage("places", self.places)
                self._stage("scrutiny", self.scrutiny)
                self._stage("leaps", self.leaps)
                self._stage("rising", self.rising)
                self._stage("resolve", self.resolve)
                self._stage("grade", self.grade)
                if self.reflection_due():  # after resolve/grade, so what just happened can prompt a reflection now
                    print(f"reflecting: {self.reflect_trigger}")
                    self._stage("reflect", self.reflect)
                    self.reflected = "reflect" not in self.skipped
                self._stage("thesis", self.thesis)
                if not any(q.get("challenge") and q["status"] == "open" for q in self.c.questions):
                    self._stage("challenge", self.challenge)  # the next pillar's turn, if a revision just closed a test
            except BudgetExhausted as e:
                self.budget_hit = True
                print(f"budget reached ({e}); saving what we have" + (", then the reserved stages" if getattr(self, "hold", None) else ""))
                for it in new_items:
                    if it["id"] not in self.c.items and (it.get("vec") or it.get("vec_wait")):
                        self.c.add_item(it)
            self.run_reserved()
        except BudgetExhausted as e:
            self.budget_hit = True
            print(f"budget reached ({e}); saving what we have")
            for it in new_items:
                if it["id"] not in self.c.items and (it.get("vec") or it.get("vec_wait")):
                    self.c.add_item(it)
        except Exception as e:  # noqa: BLE001 — an unexpected error must not throw away what the run already did
            import traceback
            self.crashed = runlog.scrub(f"{type(e).__name__}: {e}")[:300]
            print(f"::error::the run stopped early: {self.crashed}")
            traceback.print_exc(file=sys.stdout)
            for it in new_items:
                if it["id"] not in self.c.items and (it.get("vec") or it.get("vec_wait")):
                    self.c.add_item(it)
        finally:
            st = self.c.state
            st["runs"] = st.get("runs", 0) + 1
            st["models"] = self.nim.models
            st["model_health"] = {m: h for m, h in getattr(self.nim, "health", {}).items() if h}
            if hasattr(self.nim, "role_report"):
                st["role_health"] = self.nim.role_report()
            # A batch can include historical notes repaired by recovery as well as
            # newly discovered items. Count the persisted work by identity, even
            # when budget exhaustion stopped the run before the embed stage.
            added_ids = set(self.c.items) - initial_ids
            recovered_ids = {it["id"] for it in new_items} & initial_ids
            self.stats["vec_waiting"] = sum(bool(self.c.items[iid].get("vec_wait")) for iid in added_ids)
            self.stats["vec_waiting_recovered"] = sum(bool(self.c.items[iid].get("vec_wait")) for iid in recovered_ids)
            run = {"at": iso(), "mode": self.mode, "cap": self.nim.max_calls, "added": len(added_ids), "calls": self.nim.calls, **self.stats,
                   "started": self.started, "retries": getattr(self.nim, "retries", 0), "budget_hit": self.budget_hit,
                   "sources": dict(self.sources), "skipped": self.skipped, "stage_status": self.stage_status, "models": dict(self.nim.models), "retired": self.nim.retired_now() if hasattr(self.nim, "retired_now") else {},
                   "embed_list": list(self.cfg["models"].get("embed") or []), "corpus": len(self.c.items),
                   **({"crashed": self.crashed} if getattr(self, "crashed", None) else {}),
                   **runlog.github()}
            self._stage("learn", self.learn, run)
            try:
                for a in self.planner.ACTS:
                    self.planner.record(a, self.spent[a], self.gain[a], self.units[a])
                self.planner.record_overhead(self.nim.calls - sum(self.spent[a] for a in self.planner.ACTS))
                unused = max(0, self.nim.max_calls - self.nim.calls)
                if self.mode == "light" and not self.budget_hit and self.planner.enabled:
                    dep = min(unused, int((self.cfg.get("autotune") or {}).get("bank_per_run", 15)))
                    self.planner.s["bank"] = min(int(self.planner.s.get("bank", 0)) + dep, int((self.cfg.get("autotune") or {}).get("bank_cap", 45)))
                    run["banked"] = dep
                run["bank_used"] = self.bank_used
                run["spent"] = {a: self.spent[a] for a in self.planner.ACTS if self.spent[a]}
                run["value"] = {a: round(self.gain[a], 2) for a in self.planner.ACTS if self.gain[a]}
                run["alloc"] = getattr(self, "alloc", {})
                run["tuning"] = self.tuner.update(run, self.c.questions, self.rescore_pairs)
                self.c.state["selfman"] = {"tuning": self.tuner.view(), "planner": self.planner.view(), "at": run["at"]}
                for ch in run["tuning"]:
                    print(f"self-tuning: {ch}")
                print(f"budget: spent {dict(run['spent'])}, banked {run.get('banked', 0)}, bank now {self.planner.s.get('bank', 0)}")
            except Exception as e:  # noqa: BLE001 — self-management must never lose a run
                print(f"::warning::self-management skipped: {type(e).__name__}: {e}")
            run["vec_backlog"] = sum(bool(it.get("vec_wait")) for it in self.c.items.values())
            run["recovery"] = self.recovery.report()
            run["question_backlog"] = sum(bool(it.get("question_wait")) for it in self.c.items.values())
            # Keep the independent index current even when the run exhausted its model budget.
            self._stage("secondary_index_save", self.secondary_index)
            run["stages"] = self.timer.secs
            run["secondary_indexed"] = self.stats["secondary_indexed"]
            run["secs"] = round(time.time() - self.t0)
            st["last_run"] = run
            st["history"] = (st.get("history") or [])[-89:] + [run]
            self.c.save()
            print(f"done: {run['added']} added, {run['calls']} calls, {run['secs']}s")
            runlog.save(self.c.root, run["at"], getattr(self, "tee", None))


TRIAGE_BENCH = ["nvidia/nemotron-3-nano-omni-30b-a3b-reasoning", "poolside/laguna-xs-2.1", "thinkingmachines/inkling-2-mini",
                "qwen/qwen4-35b-a3b", "nvidia/nemotron-3.5-lightning-30b-a3b", "nvidia/nemotron-3.5-bolt-e4b"]


def _ranks(v):
    v = np.asarray(v, float)
    order = v.argsort(kind="mergesort")
    r = np.empty(len(v))
    i = 0
    while i < len(v):
        j = i
        while j + 1 < len(v) and v[order[j + 1]] == v[order[i]]:
            j += 1
        r[order[i : j + 1]] = (i + j) / 2
        i = j + 1
    return r


def bench_triage(cfg, nim, data, n=36):
    """Score one live batch of candidates with each fast model and compare with the strongest model's scores.
    Reads the corpus but never saves it."""
    eng = Engine(cfg, Corpus(data), nim)
    nim.max_calls = 10 ** 6
    cands = eng.gather(eng.L.choose(random.Random(7)))
    random.Random(7).shuffle(cands)
    cands = cands[:n]
    print(f"gathered {len(cands)} candidates", flush=True)
    thr = float(cfg["budget"].get("triage_threshold", 6))
    avail = set(getattr(nim, "available", []))
    ref_model = nim.models["understand"]  # the strongest model that answers: the reading model (config/seeds.yaml order)

    def scores(model):
        nim.models["triage"] = model
        for x in cands:
            x.pop("triage", None)
        t0, c0 = time.time(), nim.calls
        try:
            eng.score_candidates(cands, mark_seen=False)
        except Exception as e:  # noqa: BLE001
            print(f"  {model}: failed ({e})")
        used = nim.models["triage"]
        print(f"  {model}: {sum(x.get('triage') is not None for x in cands)}/{len(cands)} scored in {time.time() - t0:.0f}s, {nim.calls - c0} calls", flush=True)
        return [x.get("triage") for x in cands], time.time() - t0, nim.calls - c0, used

    print(f"triage bench: {len(cands)} live candidates, reference {ref_model}")
    ref, rt, _, _ = scores(ref_model)
    rows = []
    for m in TRIAGE_BENCH:
        if avail and m not in avail:
            continue
        got, secs, calls, used = scores(m)
        both = [(a, b) for a, b in zip(ref, got) if a is not None and b is not None]
        cover = sum(g is not None for g in got) / max(1, len(got))
        if len(both) < 8:
            rows.append({"model": m, "coverage": round(cover, 2), "secs": round(secs, 1), "note": "too few scores"})
            continue
        a, b = np.array(both).T
        rho = float(np.corrcoef(_ranks(a), _ranks(b))[0, 1]) if a.std() and b.std() else 0.0
        agree = float(np.mean((a >= thr) == (b >= thr)))
        k = min(10, len(both))
        top = len(set(np.argsort(-a, kind="stable")[:k]) & set(np.argsort(-b, kind="stable")[:k])) / k
        rows.append({"model": m, "served_by": used, "spearman": round(rho, 3), "pass_agreement": round(agree, 3), "top10_overlap": round(top, 2),
                     "coverage": round(cover, 2), "secs": round(secs, 1), "calls": calls,
                     "score": round(0.5 * rho + 0.3 * agree + 0.2 * top - (1 - cover), 3)})
    rows.sort(key=lambda r: -(r.get("score") if r.get("score") is not None else -9))
    print(f"{'model':45} {'score':>6} {'rho':>6} {'agree':>6} {'top10':>6} {'cover':>6} {'secs':>6}")
    for r in rows:
        print(f"{r['model']:45} {r.get('score', '–'):>6} {r.get('spearman', '–'):>6} {r.get('pass_agreement', '–'):>6} "
              f"{r.get('top10_overlap', '–'):>6} {r['coverage']:>6} {r['secs']:>6}")
    print("BENCH_TRIAGE " + json.dumps({"reference": ref_model, "reference_secs": round(rt, 1), "n": len(cands), "rows": rows}))


BENCH_SHORT = ("Read this and return JSON {\"summary\": \"one sentence\", \"concepts\": [\"three\", \"short\", \"concepts\"]}.\n\n"
               "Text: Researchers found that drum patterns played by groups of musicians self-organise into shared micro-timing, "
               "much like flocking birds align their headings.")
BENCH_ITEMS = [
    ("Tidal mixing sets the depth of the Atlantic overturning", "Simulations and mooring records show that tidal energy dissipated over rough topography controls how deep the overturning circulation reaches."),
    ("A sparse autoencoder recovers rotation symmetry in vision features", "Features learned by a sparse autoencoder on a vision model fall into orbits under rotation, revealing an equivariant structure."),
    ("Old Babylonian tablet computes reciprocal pairs", "A newly read tablet lists regular reciprocal pairs with a worked procedure, earlier than known sources."),
    ("Infants synchronise their gaze to rhythmic speech", "Eye-tracking of 60 infants shows gaze shifts phase-locked to the syllable rhythm of their parents' speech."),
    ("Faster matrix multiplication for small sizes found by search", "A learned search discovers schemes for 4x5 by 5x5 products with fewer multiplications than known."),
    ("A hot rocky exoplanet shows signs of a thin atmosphere", "JWST thermal emission from a lava world is cooler on the day side than a bare rock would allow."),
    ("Ravens plan tool use for future events", "Ravens choose and keep a tool for a task they can only do after a delay, as apes do."),
    ("Topological phonons in a metamaterial carry a quantum metric", "A mechanical lattice shows edge vibrations whose geometry matches a predicted quantum metric."),
]
BENCH_REAL = ("Score each discovery 0-10 for how surprising and well-founded it is to a curious generalist. Return ONLY JSON: "
              "{\"scores\": [{\"i\": 1, \"score\": 7, \"why\": \"a few words\"}, ...]} with one entry per item.\n\n"
              + "\n".join(f"{i}. {t}: {a}" for i, (t, a) in enumerate(BENCH_ITEMS, 1)))


def bench_all(cfg, nim, timeout=75, real_timeout=150, workers=6, minutes=38):
    """Try every chat and embedding model NVIDIA lists for this key, once each, a few at a time, and report which
    answer: for when the models listed in config/seeds.yaml stop answering. A chat model gets a short JSON task, and if it
    answers, a realistic one (scoring eight discoveries); an embedding model embeds one passage. Errors are scrubbed, as
    these logs are public. Ends with one BENCH_ALL line of JSON."""
    import threading
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from .nim import BASE
    from .util import extract_json
    avail = list(getattr(nim, "available", []) or [])
    pref = [m for r in ("understand", "triage", "reflect", "second") for m in cfg["models"].get(r) or []]
    embeds = [m for m in avail if any(w in m.lower() for w in ("embed", "clip")) and "rerank" not in m.lower()]  # nvclip embeds text too
    def chat_ok(m):
        parts = m.lower().split("/")[-1].replace("_", "-").replace(".", "-").split("-")
        return m not in embeds and "rerank" not in m.lower() and not any(a in parts for a in NIM.AVOID)
    chats = sorted((m for m in avail if chat_ok(m)), key=lambda m: (m not in pref, pref.index(m) if m in pref else 0, m))
    print(f"bench: {len(avail)} models offered; probing {len(chats)} chat and {len(embeds)} embedding models, {workers} at a time", flush=True)
    lock, last, stop = threading.Lock(), [0.0], time.time() + minutes * 60
    local = threading.local()

    def post(path, payload, secs):
        if not hasattr(local, "s"):
            local.s = __import__("requests").Session()
            local.s.headers.update(nim.s.headers)
        for attempt in range(3):
            with lock:  # NVIDIA allows about 40 requests a minute
                wait = last[0] + 1.6 - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                last[0] = time.monotonic()
            t0 = time.time()
            try:
                r = local.s.post(f"{BASE}{path}", json=payload, timeout=secs)
            except Exception as e:  # noqa: BLE001
                return None, time.time() - t0, "timeout" if "Timeout" in e.__class__.__name__ else f"network {e.__class__.__name__}"
            if r.status_code == 429 and attempt < 2:
                time.sleep(15)
                continue
            if r.status_code >= 400:
                return None, time.time() - t0, runlog.scrub(f"NIM {r.status_code}: {' '.join(r.text.split())[:150]}")
            try:
                return r.json(), time.time() - t0, None
            except ValueError:
                return None, time.time() - t0, "not JSON"
        return None, 0.0, "rate limited"

    def reply(data):
        ch = (data.get("choices") or [{}])[0]
        msg = ch.get("message") or {}
        for txt in (msg.get("content"), msg.get("reasoning_content"), msg.get("reasoning")):
            try:
                return extract_json(txt or ""), ch.get("finish_reason")
            except (ValueError, json.JSONDecodeError):
                pass
        return None, ch.get("finish_reason")

    def probe_chat(m):
        if time.time() > stop:
            return {"model": m, "kind": "chat", "status": "not tried (out of time)"}
        msgs = lambda u: [{"role": "system", "content": "You answer with a single JSON object."}, {"role": "user", "content": u}]
        data, secs, err = post("/chat/completions", {"model": m, "messages": msgs(BENCH_SHORT), "max_tokens": 2000, "temperature": 0.2}, timeout)
        row = {"model": m, "kind": "chat", "secs": round(secs, 1)}
        if err:
            return {**row, "status": err}
        got, fin = reply(data)
        if not got:
            return {**row, "status": f"no JSON (finish={fin})"}
        row["status"] = "ok"
        if time.time() > stop:
            return row
        data, secs, err = post("/chat/completions", {"model": m, "messages": msgs(BENCH_REAL), "max_tokens": 3000, "temperature": 0.2}, real_timeout)
        row["real_secs"] = round(secs, 1)
        if err:
            row["real"] = err
        else:
            got, fin = reply(data)
            n = len([x for x in (got or {}).get("scores") or [] if isinstance(x, dict) and "score" in x]) if isinstance(got, dict) else 0
            row["real"] = "ok" if n >= len(BENCH_ITEMS) - 1 else f"{n}/{len(BENCH_ITEMS)} scored (finish={fin})"
        return row

    def probe_embed(m):
        if time.time() > stop:
            return {"model": m, "kind": "embed", "status": "not tried (out of time)"}
        data, secs, err = post("/embeddings", {"model": m, "input": ["Tidal mixing sets the depth of the Atlantic overturning circulation."],
                                               "input_type": "passage", "encoding_format": "float", "truncate": "END"}, timeout)
        if err and "DEGRADED" not in err and "404" not in err:  # some models (nvclip) take only input and model
            data, secs, err2 = post("/embeddings", {"model": m, "input": ["Tidal mixing sets the depth of the Atlantic overturning circulation."],
                                                    "encoding_format": "float"}, timeout)
            err = err2 and f"{err} | plain request: {err2}"
            if not err2:
                data = {**data, "_plain": True}
        row = {"model": m, "kind": "embed", "secs": round(secs, 1)}
        if err:
            return {**row, "status": err}
        if data.get("_plain"):
            row["plain"] = True
        try:
            row.update(status="ok", dim=len(data["data"][0]["embedding"]))
        except (KeyError, IndexError, TypeError):
            row["status"] = "odd reply"
        return row

    rows = []
    with ThreadPoolExecutor(workers) as ex:
        futs = [ex.submit(probe_embed, m) for m in embeds] + [ex.submit(probe_chat, m) for m in chats]
        for f in as_completed(futs):
            r = f.result()
            rows.append(r)
            print(f"bench {r['kind']:5} {r['model']:50} {r.get('secs', 0):6.1f}s  {r['status'][:90]}"
                  + (f"  | real task: {r['real'][:60]} in {r.get('real_secs')}s" if "real" in r else "")
                  + (f"  | {r['dim']} dims" if "dim" in r else "") + ("  (needs a plain request)" if r.get("plain") else ""), flush=True)
    good_chat = sorted((r for r in rows if r["kind"] == "chat" and r.get("real") == "ok"), key=lambda r: r.get("real_secs", 999))
    good_emb = [r for r in rows if r["kind"] == "embed" and r["status"] == "ok"]
    print("\nanswering chat models, fastest on the real task first:")
    for r in good_chat:
        print(f"  {r['model']:50} {r['secs']:6.1f}s short, {r['real_secs']:6.1f}s real" + ("  (in seeds.yaml)" if r["model"] in pref else ""))
    print("answering embedding models:")
    for r in good_emb:
        print(f"  {r['model']:50} {r['secs']:6.1f}s, {r['dim']} dims" + ("  (the corpus's model)" if r["model"] == (cfg["models"].get("embed") or [None])[0] else ""))
    print("BENCH_ALL " + json.dumps({"offered": len(avail), "rows": sorted(rows, key=lambda r: (r["kind"], r["model"]))}), flush=True)


def check_key_expiry(cfg):
    exp = str((cfg.get("api_key") or {}).get("expires") or "")
    if not exp:
        return
    days = (datetime.fromisoformat(exp).date() - now().date()).days
    if days < 0:
        print(f"::error::NVIDIA API key expired on {exp}. Create a new key at build.nvidia.com, update the "
              "NVIDIA_API_KEY secret, and set api_key.expires in config/seeds.yaml.")
    elif days <= 14:
        print(f"::warning::NVIDIA API key expires in {days} days ({exp}). Create a new key at build.nvidia.com, "
              "update the NVIDIA_API_KEY secret, and set api_key.expires in config/seeds.yaml.")
    else:
        print(f"api key: {days} days until expiry ({exp})")


def _learn(self, run):
    """End-of-run learning. No API calls, so it runs even when the budget is spent."""
    L, model = self.L, self.nim.models.get("embed")
    L.compute_values()
    L.update_arm_status()
    pol = getattr(self, "policy", None)
    if pol is not None and model:
        try:
            pol.settle()
            retired = pol.prune(model)
            ope = pol.evaluate(model)
            pol.save(model)
            best = max((v for v in (ope.get("policies") or {}).items()), key=lambda kv: kv[1].get("value") or -1, default=None)
            run["policy_events"] = len(pol.state["events"])
            print(f"policy: {len(pol.state['events'])} decisions logged, {len(retired)} arms retired"
                  + (f", best estimated policy: {best[0]} ({best[1]['value']:.3f})" if best else f", evaluation needs more decisions ({ope['n']}/10)"))
        except Exception as e:  # noqa: BLE001
            print(f"policy learning skipped: {type(e).__name__}: {e}")
    rec = L.train_taste(model)
    try:
        L.atlas(model)
    except Exception as e:  # the map is a nicety; never fail a run over it
        print(f"atlas skipped: {e}")
    try:
        from .analyze import analyse
        a = analyse(self.c, model, self.c._p("analysis.json"))
        if not a.get("kept"):
            print(f"analysis: {len(a['clusters'])} clusters, {a['graph']['edges']} edges, {len(a['graph']['components'])} components")
    except Exception as e:
        print(f"analysis skipped: {e}")
    snap = L.snapshot(run, self.picks)
    L.save()
    print(f"learn: taste auc={rec['auc']} vs triage {rec['triage_auc']} (n={rec['n']}), "
          f"cross-topic {snap['cross_share']:.0%}, giant component {snap['giant_share']:.0%}")


Engine.learn = _learn


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock", action="store_true", help="offline run with fake sources and models")
    ap.add_argument("--check", action="store_true", help="verify the API key and show model picks")
    ap.add_argument("--data", default=DATA, help="data directory")
    ap.add_argument("--max-items", type=int, help="override max_new_items_per_run")
    ap.add_argument("--mode", choices=["full", "light"], default="full",
                    help="full: read the daily arXiv feeds and add more; light: searches only, fewer additions")
    ap.add_argument("--bench", action="store_true", help="try every chat and embedding model NVIDIA lists for this key")
    ap.add_argument("--bench-triage", action="store_true", help="compare fast models' triage with the strongest model on live candidates")
    args = ap.parse_args()

    tee = runlog.start() if not (args.check or args.bench or args.bench_triage) else None
    cfg = load_cfg()
    mode_cfg = (cfg.get("modes") or {}).get(args.mode) or {}
    cfg["budget"].update(mode_cfg)
    if args.max_items is not None:
        cfg["budget"]["max_new_items_per_run"] = args.max_items
    print(f"mode: {args.mode}" + (f" ({', '.join(f'{k}={v}' for k, v in mode_cfg.items())})" if mode_cfg else ""))
    if args.mock:
        nim = MockNIM(cfg)
    else:
        # Pasted secrets often carry a trailing newline or a "Bearer " prefix.
        key = "".join((os.environ.get("NVIDIA_API_KEY") or "").split())
        key = key[len("Bearer"):] if key.lower().startswith("bearer") else key
        if not key:
            sys.exit("NVIDIA_API_KEY is not set")
        if not key.startswith("nvapi-"):
            print("::warning::NVIDIA_API_KEY does not start with 'nvapi-'. Make sure the secret is the API key itself, not its key ID.")
        nim = NIM(cfg, key)
    check_key_expiry(cfg)
    # Which models have been unavailable, and since when: a model down for a week is retired to the end of its list.
    prev = read_json(os.path.join(args.data, "state.json"), {}) or {}
    nim.health = runlog.scrub_tree(dict(prev.get("model_health") or {}))
    # Roles no model answered for last run: this run tries one model for each, a different one each time.
    nim.role_health = dict(prev.get("role_health") or {})
    models = nim.resolve_models()
    gone = nim.retired_now()
    embeds = list(cfg["models"].get("embed") or [])
    if embeds and all(m in gone for m in embeds):  # one line, not one per model
        print(f"::warning::no embedding model has answered since {min(str(gone[m].get('down_since'))[:10] for m in embeds)} "
              f"(all {len(embeds)} listed); links are proposed by the word index, and {embeds[0]} is re-checked once a day")
        gone = {m: h for m, h in gone.items() if m not in embeds}
    for m, h in gone.items():
        print(f"::warning::{m} has been unavailable since {str(h.get('down_since'))[:10]}; retired to the end of its list "
              f"and re-checked once a day. Consider removing it from config/seeds.yaml → models.")
    for role, m in models.items():
        print(f"model {role:10} → {m}")
    if args.bench_triage:
        bench_triage(cfg, nim, args.data)
        return
    if args.bench:
        bench_all(cfg, nim)
        return
    if args.check:
        print(f"\n{len(getattr(nim, 'available', []))} models offered to this key:")
        for m in getattr(nim, "available", []):
            print(f"  {m}")
        failed = False
        for role, toks in (("triage", 300), ("understand", 600), ("reflect", 4000)):
            try:
                t0 = __import__("time").time()
                r = nim.chat(role, "check", "You answer with a single JSON object.",
                             'Return {"ok": true, "word": "<one word describing curiosity>"}', max_tokens=toks)
                print(f"check {role:10} ok in {__import__('time').time() - t0:.1f}s: {r}")
            except Exception as e:
                failed = True
                print(f"::error::check {role} ({nim.models[role]}) failed: {str(e)[:300]}")
        try:
            e = nim.embed(["hello world"], "passage")
            q = nim.embed(["hello"], "query")
            print(f"check embed      ok: {len(e[0])} dims")
        except Exception as ex:
            failed = True
            print(f"::error::check embed ({nim.models['embed']}) failed: {str(ex)[:300]}")
        sys.exit(1 if failed else 0)
    corpus = Corpus(args.data)
    corpus.write_meta(cfg)
    eng = Engine(cfg, corpus, nim, mock=args.mock, mode=args.mode)
    eng.tee = tee
    eng.run()


if __name__ == "__main__":
    main()
