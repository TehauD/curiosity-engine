"""Fast checks of the engine's own logic (no network, no model calls). Run: python -m pytest -q tests"""
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
from collections import Counter, defaultdict
from types import SimpleNamespace

import numpy as np
import pytest
import requests
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from engine import analyze, claims, currency as CUR, health, linkcheck as LC, runlog, thesis as TH  # noqa: E402
from engine.nim import NIM, BudgetExhausted, EmbeddingDown  # noqa: E402
from engine.run import Engine  # noqa: E402
from engine.util import iso  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "web"))
import pack as PACK  # noqa: E402

CFG = yaml.safe_load(open(os.path.join(ROOT, "config", "seeds.yaml")))


# ── thesis ─────────────────────────────────────────────────────
def test_thesis_clean_keeps_only_shown_ids_and_stable_pillars():
    prev = {"pillars": [{"id": "p1", "text": "a"}, {"id": "p2", "text": "b"}]}
    res = {"statement": "S.", "confidence": 1.7, "pillars": [
        {"id": "p2", "text": "B", "status": "holding", "evidence": [
            {"id": "seen", "stance": "supports", "claim": "c"}, {"id": "unseen", "stance": "supports"}, {"id": "seen2", "stance": "maybe"}]},
        {"id": "new", "text": "C", "status": "bogus", "evidence": []}]}
    v = TH.clean(res, prev, {"seen", "seen2"})
    assert [p["id"] for p in v["pillars"]] == ["p2", "p3"]
    assert [e["id"] for e in v["pillars"][0]["evidence"]] == ["seen"]   # unseen id and unknown stance dropped
    assert v["pillars"][1]["status"] == "new" and v["confidence"] == 1.0


def test_thesis_clean_rejects_empty():
    assert TH.clean({}, {"pillars": []}, set()) is None
    assert TH.clean({"statement": "x", "pillars": []}, {"pillars": []}, set()) is None


def test_pick_target_least_tested_then_weakest():
    v = {"pillars": [{"id": "p1", "status": "holding", "evidence": []}, {"id": "p2", "status": "weak", "evidence": []},
                     {"id": "p3", "status": "weak", "evidence": [{"stance": "challenges"}]}]}
    assert TH.pick_target(v, [])["id"] == "p2"
    assert TH.pick_target(v, [{"challenge": "p2"}])["id"] == "p3"
    assert TH.pick_target(v, [{"challenge": "p2"}, {"challenge": "p3"}])["id"] == "p1"


def test_challenge_fallback_when_model_gives_nothing():
    text, why, qs = TH.clean_challenge(None, {"text": "Brains and machines converge on shared structure."})
    assert text.startswith("What evidence contradicts") and len(qs) == 3


# ── model client: time limit and failover ──────────────────────
def _nim():
    n = NIM(CFG, "test-key")
    n._throttle = lambda: None
    n.available = CFG["models"]["reflect"] + CFG["models"]["understand"]
    n.models = {"reflect": CFG["models"]["reflect"][0], "understand": CFG["models"]["understand"][0]}
    return n


def test_hard_deadline_stops_model_calls():
    n = _nim()
    n.deadline = time.time() + 5
    with pytest.raises(BudgetExhausted):
        n._post("/chat/completions", {"model": "m"})


def test_slow_role_gives_up_without_blocking_other_roles():
    n, seen = _nim(), []

    class Ok:
        status_code, headers, text = 200, {}, ""

        @staticmethod
        def json():
            return {"choices": [{"message": {"content": '{"ok": 1}'}, "finish_reason": "stop"}]}

    def post(url, json, timeout):
        seen.append((json["model"], timeout))
        if len(seen) <= 2:
            raise requests.Timeout()  # two failing reasoning models; reading must remain usable
        return Ok()

    n.s.post = post
    for _ in range(2):
        with pytest.raises(RuntimeError):
            n.chat("reflect", "x", "s", "u")
    assert len(seen) == 2                              # two reasoning models, one attempt each, then it stops
    assert n.chat("understand", "x", "s", "u") == {"ok": 1}   # the shared first model still serves reading


def test_degraded_model_fails_over_to_the_next():
    n, seen = _nim(), []
    first, second = CFG["models"]["understand"][:2]

    class R:
        headers = {}

        def __init__(self, code, text):
            self.status_code, self.text = code, text

        def json(self):
            return {"choices": [{"message": {"content": '{"ok": 1}'}, "finish_reason": "stop"}]}

    def post(url, json, timeout):
        seen.append(json["model"])
        if json["model"] == first:
            return R(400, '{"status":400,"detail":"Function id \'x\': DEGRADED function cannot be invoked"}')
        return R(200, "")

    n.s.post = post
    assert n.chat("understand", "x", "s", "u") == {"ok": 1}
    assert seen == [first, second] and n.models["understand"] == second


def test_model_down_for_a_week_is_retired_rechecked_daily_and_restored():
    n = _nim()
    first, second = CFG["models"]["understand"][:2]
    week_ago = "2026-01-01T00:00:00+00:00"
    n.mark_down(first, "NIM 400: DEGRADED function cannot be invoked")
    assert first in n.health and not n.retired(first)              # one day down is not yet a retirement
    n.health[first].update(down_since=week_ago, last_down=iso())   # down for a week, failed again today
    assert n.retired(first) and n.ordered([first, second]) == [second, first]
    assert n.ordered([first, second], "embed") == [first, second]  # the embedding model is never retired
    n.health[first]["last_probe"] = week_ago                       # its daily re-check is due: one try at its place
    assert not n.retired(first) and n.ordered([first, second]) == [first, second]
    assert first in n.retired_now()
    n.mark_ok(first)                                               # it answered: back in its place, record cleared
    assert not n.retired(first) and "down_since" not in n.health[first] and n.health[first]["last_ok"]
    assert not NIM.unavailable("NIM timeout: x did not answer") and NIM.unavailable("NIM 404: not found")
    keys = {p["key"] for p in health.check([{"retired": {first: {"down_since": week_ago, "reason": "DEGRADED"}}, "added": 1}])}
    assert f"retired:{first}" in keys


def test_model_that_thinks_through_every_reply_is_moved_past():
    n, seen = _nim(), []
    first, second = CFG["models"]["understand"][:2]

    class R:
        status_code, headers, text = 200, {}, ""

        def __init__(self, model):
            self.model = model

        def json(self):
            if self.model == first:   # all thinking, no answer, even with twice the room
                return {"choices": [{"message": {"content": ""}, "finish_reason": "length"}]}
            return {"choices": [{"message": {"content": '{"ok": 1}'}, "finish_reason": "stop"}]}

    def post(url, json, timeout):
        seen.append(json["model"])
        return R(json["model"])

    n.s.post = post
    with pytest.raises(ValueError):
        n.chat("understand", "x", "s", "u")            # first strike: this request is lost
    assert n.chat("understand", "x", "s", "u") == {"ok": 1}   # second strike moves the role on, and it answers
    assert n.models["understand"] == second and seen.count(first) == 3, "the second strike starts with the room the first needed"


def test_a_model_that_needed_more_room_starts_there_next_time():
    n, sent = _nim(), []

    class R:
        status_code, headers, text = 200, {}, ""

        def __init__(self, room):
            self.room = room

        def json(self):
            if self.room < 2048:
                return {"choices": [{"message": {"content": ""}, "finish_reason": "length"}]}
            return {"choices": [{"message": {"content": '{"ok": 1}'}, "finish_reason": "stop"}]}

    def post(url, json, timeout):
        sent.append(json["max_tokens"])
        return R(json["max_tokens"])

    n.s.post = post
    assert n.chat("understand", "x", "s", "u") == {"ok": 1} and n.chat("understand", "y", "s", "u") == {"ok": 1}
    assert sent == [1024, 2048, 2048], "one call to learn the model's room, not one per request"


def test_an_early_optional_check_gives_a_hanging_model_one_short_try_and_no_failover():
    import requests as rq
    n, seen = _nim(), []
    first = n.models["understand"]

    def post(url, json, timeout):
        seen.append((json["model"], timeout))
        raise rq.Timeout("hung")

    n.s.post = post
    with n.brief("understand", 50):
        with pytest.raises(RuntimeError, match="NIM timeout"):
            n.chat("understand", "x", "s", "u")
    assert seen == [(first, 50)] and n.models["understand"] == first, "one short try; later stages ask it again"
    assert not getattr(n, "_brief", {}) and "understand" not in getattr(n, "_gave_up", set())


def test_after_a_silent_run_one_backup_model_is_tried_and_the_next_run_tries_another():
    import requests as rq
    second = [m for m in CFG["models"]["second"] if NIM.family(m) != NIM.family(CFG["models"]["understand"][0])]
    seen = []

    def run(health):
        n = _nim()
        n.available = sorted(set(n.available) | set(second))
        n.role_health = health
        n.models["understand"] = CFG["models"]["understand"][0]
        n.second_opinion(n.models["understand"])
        first = n.models["second"]

        def post(url, json, timeout):
            seen.append(json["model"])
            raise rq.Timeout("hung")

        n.s.post = post
        for _ in range(3):
            with pytest.raises(RuntimeError):
                n.chat("second", "x", "s", "u")
        return n, first

    n, first = run({})
    assert len(seen) == min(3, len(second)) and seen[0] == second[0], "a normal run tries the listed models"
    health = n.role_report()
    assert health["second"]["silent"] == 1

    seen.clear()
    n, first = run(health)
    assert seen == [second[1]], "after a silent run: one try, one place further down the list"
    health = n.role_report()
    assert health["second"]["silent"] == 2

    seen.clear()
    n, first = run(health)
    assert seen == [second[2 % len(second)]]

    n.role_health, n._asked, n._answered = health, {"second"}, {"second"}
    assert "silent" not in n.role_report()["second"], "one reply clears it"


# ── questions: reworded, retired, still watching ───────────────
def _q(qid, text, **kw):
    q = {"id": qid, "text": text, "why": "", "queries": [text], "status": "open", "created": iso(), "origin": {}, "evidence": [],
         "last_searched": None, "answer": None}
    q.update(kw)
    return q


def _life(questions, items=None):
    calls = []

    class N:
        models = {"understand": "a/u", "reflect": "a/r"}

        def chat(self, role, task, system, user, **kw):
            calls.append((role, task, user))
            if task == "reshape":
                return {"text": "Which measured result would show it?", "queries": ["measured result", "benchmark", "dataset"],
                        "settles": "A replicated measurement.", "why": "Asked in the field's own terms."}
            return {"status": "partial", "answer": "So far [aaaaaaaaaaaa].", "confidence": "low", "follow_ups": [{"text": "And then?", "queries": ["then"]}]}

    added = []
    c = SimpleNamespace(questions=questions, items=items or {}, state={"runs": 1}, touch=lambda i: None,
                        open_questions=lambda: [q for q in questions if q["status"] == "open"], add_question=lambda *a, **k: added.append(a))
    e = SimpleNamespace(c=c, nim=N(), b={"question_dormant_after": 8, "question_reshapes_per_run": 1, "questions_per_run": 3, "questions_watched_per_run": 1},
                        stats=defaultdict(int), cfg=CFG, topics={t["id"]: t for t in CFG["topics"]}, L=SimpleNamespace(record_pulls=lambda p: None),
                        reserve_ok=lambda n=6: True, add_asked=lambda: None, choose_queries=lambda run: [])
    for f in ("plan", "barren_questions", "reshape", "watching", "active_questions", "resolve"):
        setattr(e, f, getattr(Engine, f).__get__(e))
    e.answered_with = Engine.answered_with
    return e, calls, added


def test_a_question_that_finds_nothing_is_reworded_once_then_retired():
    owner = _q("q-owner", "Is mathematics discovered or invented?", pinned=True, searches=8, rejected=["x"])
    wren = _q("q-wren", "Why do things happen?", searches=8)
    e, calls, _ = _life([owner, wren])
    qs = e.plan()
    assert owner["text"] == "Which measured result would show it?" and owner["id"] == "q-owner", "same id, so the config does not add it again"
    assert owner["reshaped"]["from"] == "Is mathematics discovered or invented?" and owner["reshaped"]["searches"] == 8
    assert [x["question"] for x in qs] == ["q-owner"] and owner["searches"] == 1, "the new wording is searched; the other waits its turn"
    assert wren["status"] == "open" and wren["searches"] == 8 and "reshaped" not in wren
    e.plan()
    assert wren.get("reshaped") and wren["searches"] == 1, "one rewording a run: its turn comes next run"
    owner["searches"] = wren["searches"] = 8
    e.plan()
    assert owner["status"] == "retired" and "before and after" in owner["retired"]["why"] and "16 searches" in owner["retired"]["why"]
    assert wren["status"] == "dormant", "Wren's own rests, for a reflection to ask a better one"
    assert [t for _, t, _ in calls] == ["reshape", "reshape"]


def test_an_owners_answered_question_keeps_watching_and_is_answered_again():
    items = {i * 12: {"id": i * 12, "title": i, "summary": i, "key_claims": [i]} for i in "abcdefgh"}
    ev = [i * 12 for i in "abc"]
    owner = _q("q-own", "Old question?", pinned=True, status="answered", evidence=list(ev), searches=3, last_searched="2026-01-01",
               answer={"text": "First answer.", "confidence": "medium", "date": "2026-12-01", "evidence": list(ev)})
    opens = [_q(f"q-{k}", f"Open {k}?", last_searched=f"2026-12-0{k}") for k in range(1, 5)]
    e, calls, added = _life([owner] + opens, items)
    assert e.active_questions()[-1] is owner, "its new evidence is still judged, after the open questions'"
    qs = e.plan()
    assert [x["question"] for x in qs] == ["q-1", "q-2", "q-own"], "one turn a run, after the open questions"
    e.resolve()
    assert not calls, "nothing new since the answer"
    owner["evidence"] += [i * 12 for i in "def"]
    e.resolve()
    assert owner["answer"]["basis"] == "revised" and owner["answer"]["n_evidence"] == 6
    assert owner["earlier_answers"][0]["text"] == "First answer." and owner["status"] == "explored"
    assert not added, "a revision asks no follow-up questions"


def test_a_question_that_stops_finding_evidence_is_written_up_with_what_it_has():
    items = {"a" * 12: {"id": "a" * 12, "title": "A", "summary": "A", "key_claims": []}}
    q = _q("q-stall", "Half found?", evidence=["a" * 12], searches=10, evidence_search=2)
    fresh = _q("q-fresh", "Just found?", evidence=["a" * 12], searches=4, evidence_search=3)
    e, calls, added = _life([q, fresh], items)
    e.resolve()
    assert q["status"] == "explored" and q["answer"]["basis"] == "stalled" and fresh["status"] == "open"
    assert not added


def test_questions_take_at_most_their_share_of_the_reads_unless_nothing_else_passed():
    e = SimpleNamespace(b={"max_new_items_per_run": 6, "question_share": 0.34}, stats=defaultdict(int), topics={t["id"]: t for t in CFG["topics"]})
    e.pick_reads = Engine.pick_reads.__get__(e)
    qs = [{"title": f"q{i}", "topic": "mind", "question": f"q-{i % 3}"} for i in range(6)]
    general = [{"title": f"t{i}", "topic": t} for i, t in enumerate(["sound", "earth", "cosmos", "sound", "reality"])]
    got = e.pick_reads(qs + general, {})
    assert sum(1 for x in got if x.get("question")) == 3 == e.stats["question_reads"] and len(got) == 6
    got = e.pick_reads(qs + general[:1], {})
    assert len(got) == 6 and sum(1 for x in got if x.get("question")) == 5, "slots nothing else could fill go back to questions"


def test_uptake_judges_work_against_its_field_and_year_and_spares_new_work():
    from datetime import datetime, timezone
    from engine.learn import Learner
    on = datetime(2026, 12, 19, tzinfo=timezone.utc)
    up = lambda **kw: Learner.uptake({"published": kw.pop("published", "2022-01-01"), "authority": kw.pop("authority", {}), **kw}, on)
    assert up(published="2026-11-01", authority={"cited_by": 0, "percentile": 0.0}) == 0.5, "too new to have been cited: neutral"
    assert up(published="2026-06-01", authority={"percentile": 0.97}) == 0.97, "new work already taken up is credited"
    assert up(authority={"percentile": 0.1}) == 0.1, "a few years on and rarely cited"
    assert up(authority={"percentile": 0.8}, cited={"influential": 5}) == pytest.approx(1.0)
    assert up(authority={"cited_by": 0}) == 0.0 and 0.9 < up(authority={"cited_by": 100}) <= 1.0
    assert up(authority={"percentile": 0.99, "retracted": True}) == 0.0
    assert up(biblio={"stars": 999}) == pytest.approx(1.0) and 0.4 < up(biblio={"stars": 30}) < 0.6
    assert up() == 0.5, "no record: neutral"


def test_currency_weighs_age_and_current_activity():
    from datetime import date
    T = date(2026, 12, 13)

    def adj(pub, recent=0, fwci=0, question=False):
        x = {"published": pub, "meta": {"authority": {"citations_by_year": [[2025, recent // 2], [2026, recent - recent // 2]], "fwci": fwci}}}
        if question:
            x["question"] = "q-1"
        return CUR.currency(x, CFG.get("currency"), T)[0]

    assert adj("2026-12-08") > 0                       # brand new: a small bonus
    assert adj("2026-09-10") == 0                      # within the grace period: as the model scored it
    assert adj("2024-12-01") < adj("2025-12-10") < 0   # older loses more...
    assert adj("2021-06-01") >= -CFG["currency"]["max_penalty"]       # ...up to a cap
    assert adj("2024-12-01", recent=12) > adj("2024-12-01")           # still being cited: points back
    assert adj("2014-05-01", recent=200, fwci=4) == 0                 # a classic still in use loses nothing
    assert adj("2021-06-01", question=True) > adj("2021-06-01")       # softer for evidence on an open question
    assert CUR.currency({"title": "no date"}, None, T)[0] == 0         # undated sources are left alone
    xs = [{"published": "2021-06-01", "triage": 8.0}]
    CUR.apply(xs, CFG.get("currency"), T)
    CUR.apply(xs, CFG.get("currency"), T)               # applying twice does not adjust twice
    assert xs[0]["triage_model"] == 8.0 and xs[0]["triage"] == 8.0 + xs[0]["currency"] < 8.0


def test_triage_rescue_scores_a_shortlist_when_the_fast_model_fails():
    calls = []

    def score(chunk, t, qline, role="triage"):
        calls.append((role, len(chunk)))
        if role == "understand":
            for x in chunk:
                x["triage"] = 8.0
        return 0

    eng = SimpleNamespace(topics={"t": {"name": "T", "description": "d"}}, c=SimpleNamespace(questions=[], mark_seen=lambda u: None),
                          b={"max_new_items_per_run": 5}, stats=Counter(), reserve_ok=lambda n: True, _score_chunk=score)
    cands = [{"topic": "t", "url": f"u{i}", "title": f"c{i}"} for i in range(30)]
    Engine.score_candidates(eng, cands)
    assert eng.stats["triage_rescued"] == 10                       # 2 x the run's reading slots, by the strong model
    assert eng.stats["triage_unscored"] == 20 and all(r == "understand" for r, _ in calls if r != "triage")
    assert [x.get("triage") for x in cands[:10]] == [8.0] * 10    # each group's best search matches first


def test_triage_model_timeout_skips_the_chunk_instead_of_stopping_the_run(monkeypatch):
    monkeypatch.setattr("engine.nim.time.sleep", lambda s: None)
    n, seen = _nim(), []
    n.models["triage"] = CFG["models"]["triage"][-1]
    n.available = [n.models["triage"]]                        # the only triage model offered: nowhere to fail over to

    def post(url, json, timeout):
        seen.append(json["model"])
        raise requests.Timeout()

    n.s.post = post
    eng = SimpleNamespace(nim=n, stats=Counter(), salvage_scores=lambda text: None)
    chunk = [{"source": "arXiv", "title": f"c{i}", "text": "t", "meta": {}} for i in range(3)]
    assert Engine._score_chunk(eng, chunk, {"name": "T", "description": "d"}, "") == 0
    assert eng.stats["triage_model_failed"] == 1 and len(seen) == 2   # two stalls, then the chunk is skipped
    assert Engine._score_chunk(eng, chunk, {"name": "T", "description": "d"}, "") == 0
    assert len(seen) == 2 and n.gave_up("triage")             # the role gave up: no more waiting on it this run
    assert NIM.model_failed(RuntimeError("NIM 503: x")) and not NIM.model_failed(RuntimeError("bug"))
    with pytest.raises(RuntimeError):                         # an engine bug still surfaces
        Engine._score_chunk(SimpleNamespace(nim=SimpleNamespace(chat=lambda *a, **k: (_ for _ in ()).throw(RuntimeError("bug"))),
                                            stats=Counter(), salvage_scores=None), chunk, {"name": "T", "description": "d"}, "")


def test_rising_ideas_are_counted_within_their_own_field(monkeypatch):
    from engine import forecast as FC
    calls = []
    monkeypatch.setattr(FC, "fields", lambda: {"Earth and Planetary Sciences": "19", "Physics and Astronomy": "31"})
    monkeypatch.setattr(FC, "year_series", lambda term, fid=None: calls.append((term, fid)) or {str(y): 100 + 10 * y % 7 for y in range(2016, 2026)})
    monkeypatch.setattr(FC, "total_series", lambda fid=None: {str(y): 10_000 for y in range(2016, 2026)})
    monkeypatch.setattr(FC, "last_complete_year", lambda d=None: 2025)
    earth = {"Earth and Planetary Sciences"}
    items = {"a": {"id": "a", "topic": "earth", "added": "2026-12-01", "concepts": ["regional asynchrony"], "authority": {"field": "Earth and Planetary Sciences"}},
             "b": {"id": "b", "topic": "earth", "added": "2026-11-01", "concepts": []}}   # no OpenAlex field of its own
    old = {"term": "spatial coherence", "topic": "earth", "item": "a", "m": {"rising": True, "score": 1.0, "g1": 1.67, "g3": 1.06}}
    eng = SimpleNamespace(cfg={"rising": {"terms_per_run": 1, "min_papers": 1}, "leaps": {}}, mode="light", mock=False, stats=Counter(),
                          c=SimpleNamespace(trends={"terms": {"spatial coherence": dict(old), "quiet": {"term": "quiet", "m": {"rising": False}}}},
                                            items=items, leaps={}))
    eng.field_of = lambda it: Engine.field_of(eng, it)
    Engine.rising(eng)                       # a light run only re-counts what was counted the older way, rising ones first
    assert calls == [("spatial coherence", "19"), ("quiet", None)]
    T = eng.c.trends["terms"]
    assert T["spatial coherence"]["field"] in earth and T["spatial coherence"]["field_id"] == "19"
    eng.mode = "full"
    Engine.rising(eng)                       # a full run adds new ideas, each within its discovery's field
    assert calls[2:] == [("regional asynchrony", "19")]
    assert Engine.field_of(eng, items["b"])["name"] in earth   # no field of its own: its domain's commonest field
    both = {"authority": {"field": "Psychology", "topic_fields": [{"name": "Psychology", "id": "32"}, {"name": "Neuroscience", "id": "28"}]}}
    monkeypatch.setattr(FC, "fields", lambda: {"Psychology": "32", "Neuroscience": "28"})
    assert Engine.field_of(eng, both) == {"name": "Psychology / Neuroscience", "id": "32|28", "names": ["Psychology", "Neuroscience"]}
    seen = []
    monkeypatch.setattr(FC, "http_get", lambda url, params=None, timeout=None: seen.append(params) or SimpleNamespace(json=lambda: {"meta": {"count": 3}}))
    FC.count_window("spatial coherence", "2026-01-01", "2026-03-01", "19")
    assert seen[0]["filter"].endswith(",primary_topic.field.id:19") and FC.total_window("2026-01-01", "2026-03-01", "19") == 3
    sys.path.insert(0, os.path.join(ROOT, "web"))
    import build                              # the Horizon list names only discoveries from the same field as the idea
    site = SimpleNamespace(trends={"terms": {"spatial coherence": {**old, "field": "Earth and Planetary Sciences", "fields": ["Earth and Planetary Sciences", "Environmental Science"], "item": "a"}}}, items={
        "a": items["a"], "o": {"id": "o", "title": "Spatial coherence of a laser beam", "authority": {"field": "Physics and Astronomy"}},
        "c": {"id": "c", "title": "Spatial coherence of Holocene droughts", "authority": {"field": "Earth and Planetary Sciences"}},
        "e": {"id": "e", "title": "Spatial coherence of rainfall", "authority": {"field": "Physics and Astronomy", "topic_fields": [{"name": "Environmental Science", "id": "23"}]}}}, A={})
    site.by_date = list(site.items.values())
    assert build.Site.rising(site)[0]["ids"] == ["a", "c", "e"]


def test_arxiv_archives_without_a_subject_are_feeds():
    from engine.sources import arxiv_feed_categories as cats
    assert cats("arxiv:quant-ph") == ["quant-ph"] and cats("arxiv:math-ph") == ["math-ph"]
    assert cats("arxiv:cs.SD") == ["cs.SD"] and cats("https://rss.arxiv.org/rss/cs.SD+gr-qc") == ["cs.SD", "gr-qc"]
    assert cats("https://example.org/feed.xml") is None and cats("arxiv:") is None
    for t in CFG["topics"]:                                   # every arXiv feed in the config is read through the API
        for f in t.get("feeds") or []:
            assert not f.startswith("arxiv:") or cats(f), f


# ── health ─────────────────────────────────────────────────────
def test_health_flags_repeated_skips_empty_runs_and_slowness():
    h = [{"skipped": {}, "added": 3, "secs": 600}] + [{"skipped": {"reflect": "timeout"}, "added": 0, "secs": 2700}] * 4
    keys = {p["key"] for p in health.check(h)}
    assert {"skip:reflect", "empty", "slow"} <= keys
    assert health.check([{"skipped": {"reflect": "x"}, "added": 2, "secs": 100}] * 2) == []   # two in a row is not yet a pattern
    assert health.check([], failed="url")[0]["key"] == "failed"


def test_runs_that_add_nothing_name_the_cause_and_fail_once_a_day():
    waited = {"added": 0, "read_waited": 140}
    h = [{"added": 3}] + [waited] * 5
    empty = next(p for p in health.check(h) if p["key"] == "empty")
    assert "in 5 no embedding model answered" in empty["detail"] and "check-key" in empty["detail"]
    plain = next(p for p in health.check([{"added": 3}] + [{"added": 0}] * 5) if p["key"] == "empty")
    assert plain["detail"].startswith("Searches may be returning nothing new")
    runs = [{"added": 2}] + [{"added": 0}] * 20
    failed = [n for n in range(1, 21) if health.gate(runs[: n + 1])[0]]
    assert failed == [6, 12, 18], "a day of empty runs fails one run, then one more a day, never a day of red runs"
    assert health.gate(runs[:1]) == (False, 0)


def test_wren_says_when_the_models_are_what_holds_it_back():
    sys.path.insert(0, os.path.join(ROOT, "web"))
    import build
    trouble = lambda h: build.Site.model_trouble(SimpleNamespace(state={"history": h}))
    good = {"added": 3, "started": "2026-12-19T10:00:00+00:00"}
    waited = lambda day: {"added": 0, "read_waited": 140, "started": f"2026-12-{day}T02:00:00+00:00"}
    assert trouble([good]) is None and trouble([]) is None
    state, why = trouble([good, waited(19), waited(20), waited(21)])
    assert state == "Waiting on my models" and "since 19 Dec" in why and "held off reading" in why
    state, why = trouble([good, waited(19), {"added": 0, "read_stopped": 1, "started": "2026-12-20T02:00:00+00:00"}])
    assert "models I read with" in why and "since 19 Dec" in why
    state, why = trouble([waited(18), good, {"added": 2, "read_unembedded": 1, "vec_waiting": 2, "started": "2026-12-21T02:00:00+00:00"}])
    assert state == "Reading, linking later" and "since 21 Dec" in why
    assert trouble([{"added": 0, "started": "2026-12-21T02:00:00+00:00"}]) is None, "nothing new that passed the bar is not a model's fault"


# ── reading slots for underfilled domains ──────────────────────
def _fake_engine(items_by_topic):
    topics = {t["id"]: t for t in CFG["topics"]}
    items = {f"{t}{i}": {"topic": t} for t, n in items_by_topic.items() for i in range(n)}
    return SimpleNamespace(topics=topics, c=SimpleNamespace(items=items), b={"underfilled_slots": 1, "underfilled_margin": 1},
                           stats=defaultdict(int))


def test_deficits_point_at_underfilled_domains():
    e = _fake_engine({"sound": 40, "latent": 40, "ancient": 2})
    d = Engine.deficits(e)
    assert d["ancient"] > 0.05 and d["sound"] < 0


def test_underfilled_domain_gets_one_near_miss():
    # Every other domain holds some discoveries, so the one far behind its share is the one that gets the slot.
    e = _fake_engine({**{t["id"]: 10 for t in CFG["topics"]}, "sound": 40, "latent": 40, "ancient": 2})
    d = Engine.deficits(e)
    good = [{"topic": "sound", "triage": 8}]
    cands = good + [{"topic": "ancient", "triage": 6, "title": "near"}, {"topic": "ancient", "triage": 4, "title": "far"}]
    extra = Engine.reserve_underfilled(e, good, cands, 7, d)
    assert [x["title"] for x in extra] == ["near"]
    good.append({"topic": "ancient", "triage": 9})
    assert Engine.reserve_underfilled(e, good, cands, 7, d) == []   # already represented: no extra slot


# ── claim check: numbers in machine-written notes against the source ──
def test_claim_check_flags_a_changed_number_and_tolerates_rounding():
    it = {"key_claims": ["Accuracy rose to 43% on 1,200 samples", "Works for SU(2) and GPT-4 in 3D"],
          "findings": ["Error fell by 0.34 over twelve trials", "The model has 2.5 million parameters"],
          "summary": "Recall reached 33.8 percent."}
    src = "accuracy rose to 34 % on 1200 samples. Error fell 34 percent over twelve trials; 2,500,000 parameters; recall 33.8%"
    r = claims.check(it, src, "full text")
    assert [(m["field"], m["i"], m["numbers"]) for m in r["missing"]] == [("key_claims", 0, ["43"])]
    assert r["numbers"] == 5 and r["found"] == 4          # identifiers such as SU(2), GPT-4, 3D are not checked
    assert claims.check(it, "", None)["against"] is None   # no source text: nothing is claimed either way


def test_claim_check_reads_geological_units_and_records_its_version():
    it = {"key_claims": ["A dry spell about 8,200 years ago", "Cycles of 2.4 million years"], "findings": [], "summary": ""}
    r = claims.check(it, "A dry event at 8.2 ka, and a 2.4 Myr cycle.", "full text")
    assert r["missing"] == [] and r["found"] == 2 and r["v"] == claims.V


def test_claim_check_reads_numbers_inside_names_and_skips_pointers():
    it = {"key_claims": ["The kilonova is dimmer than the 2017 merger", "The 1987 supernova and the 2011 one"],
          "findings": ["See Section 3.2 and Figure 5 for the 41.7 dB result"], "summary": ""}
    src = "Compared with AT2017gfo (GW170817) and SN 1987A, and SN2011fe, the gain is 41.7 dB."
    r = claims.check(it, src, "full text")
    assert r["missing"] == [] and r["found"] == 4      # 2017, 1987, 2011, 41.7: section and figure numbers are not checked
    assert claims.check({"key_claims": ["Since 2015"], "findings": [], "summary": ""}, "GW150914 was the first", "full text")["missing"] == []
    assert claims.check({"key_claims": ["Since 2015"], "findings": [], "summary": ""}, "GW1509 was the first", "full text")["missing"]   # not a date


def test_atlas_is_centred_and_says_how_faithful_it_is(tmp_path):
    from engine.learn import Learner
    from engine.util import vec_encode
    rng = np.random.default_rng(1)
    centres = rng.normal(0, 1, (3, 16))
    items = {f"i{k}": {"id": f"i{k}", "added": f"2026-01-{k % 28 + 1:02d}", "embed_model": "m",
                       "vec": vec_encode((centres[k % 3] + rng.normal(0, 0.15, 16)).astype(np.float32))} for k in range(45)}
    L = object.__new__(Learner)
    L.c, L.dir = SimpleNamespace(items=items), str(tmp_path)
    Learner.atlas(L, "m", iters=60)
    a = json.loads((tmp_path / "atlas.json").read_text())
    P = np.array(list(a["pos"].values()))
    assert np.abs(P.mean(0)).max() < 1e-3 * np.abs(P).max()          # centred, so the Meaning form is not squashed to one side
    assert a["k"] == 8 and a["chance"] < a["kept"] <= 1               # better than chance at keeping each point's neighbours


def test_site_withholds_citation_scores_from_papers_under_a_year_old():
    sys.path.insert(0, os.path.join(ROOT, "web"))
    import build
    a = {"found": True, "checked": "2026-12-16", "fwci": 0.0, "percentile": 0.0, "year": 2026}
    young = build.Site.auth({"published": "2026-11-30", "authority": a})
    assert young["fwci"] is None and young["percentile"] is None and young["young"]
    old = build.Site.auth({"published": "2025-06-01", "authority": a})
    assert old["fwci"] == 0.0 and not old.get("young")
    assert build.Site.auth({"authority": {"found": False}}) is None
    assert build.Site.auth({"retracted": True, "authority": {}})["status"] == "retracted"


def test_rising_growth_carries_a_counting_interval():
    sys.path.insert(0, os.path.join(ROOT, "web"))
    import build
    big = {"series": {"2024": 400, "2025": 600}, "m": {"year": 2025, "g1": 1.5}}
    small = {"series": {"2024": 4, "2025": 6}, "m": {"year": 2025, "g1": 1.5}}
    lo, hi = build.Site.rise_ci(big)
    assert 1 < lo < 1.5 < hi                                          # hundreds of papers: the rise is real
    assert build.Site.rise_ci(small)[0] < 1                           # a handful: could be chance
    assert build.Site.rise_ci({"series": {}, "m": {"year": 2025, "g1": 1.5}}) is None


# ── a second model family judges evidence against the thesis ───
def test_second_opinion_comes_from_another_family():
    n = _nim()
    n.available = n.available + ["moonshotai/kimi-k3.1-pro"]
    assert NIM.family(n.second_opinion("nvidia/nemotron-3-ultra-550b-a55b")) != "nvidia"
    assert NIM.family(n.second_opinion("stepfun-ai/step-5-preview")) not in ("stepfun-ai",)
    n.available = ["nvidia/a", "nvidia/b"]
    assert n.second_opinion("nvidia/a") is None and "second" not in n.models


def test_a_link_counts_only_when_a_second_family_finds_the_same_kind():
    from engine import linkcheck as LC
    l = {"relation": "extends"}
    assert LC.verdict(l) == "pending"
    assert LC.verdict({**l, "second": {"relation": "extends"}}) == "confirmed"
    assert LC.verdict({**l, "second": {"relation": "supports"}}) == "confirmed"      # same kind: building on or backing it
    assert LC.verdict({**l, "second": {"relation": "contradicts"}}) == "disputed"    # opposite meaning is not agreement
    assert LC.verdict({**l, "second": {"relation": None}}) == "disputed"
    it = {"links": [{**l, "second": {"relation": "applies"}}, {"relation": "analogy", "second": {"relation": "applies"}}, l]}
    assert [x["relation"] for x in LC.confirmed(it)] == ["analogy"]
    lo, hi = LC.wilson(0, 10)
    assert lo == 0 and 0.25 < hi < 0.32                                            # zero of ten is not "never"
    lo, hi = LC.wilson(50, 100)
    assert abs((lo + hi) / 2 - 0.5) < 1e-9 and 0.40 < lo < 0.41
    assert LC.wilson(0, 0) is None
    assert abs(LC.kappa(0.2, 1.0, 0.0) - 1) < 1e-9                                 # the second agrees on every pair
    assert abs(LC.kappa(0.2, 0.3, 0.3)) < 1e-9                                     # its answers ignore the first's: chance
    assert LC.order("a", "b") == LC.order("a", "b") != LC.order("b", "a")


def test_second_family_checks_new_links_blind_and_samples_rejected_pairs():
    items = {"a": {"id": "a", "title": "a", "summary": "s", "added": "1", "links": [{"id": "b", "relation": "extends", "note": "n"}]},
             "b": {"id": "b", "title": "b", "summary": "s", "added": "2", "links": [{"id": "a", "relation": "extends", "note": "n", "back": True},
                                                                                   {"id": "c", "relation": "analogy", "note": "m"}]},
             "c": {"id": "c", "title": "c", "summary": "s", "added": "3", "links": [{"id": "b", "relation": "analogy", "note": "m", "back": True}]},
             "d": {"id": "d", "title": "d", "summary": "s", "added": "4", "links": []}}
    seen = []

    class FakeNIM:
        models = {"understand": "nvidia/x", "second": "moonshotai/y"}

        def chat(self, role, task, system, user, **kw):
            pairs = re.findall(r"NEW: (\w): s\n  \[(\d+)\] (\w):", user)
            seen.append((role, task, pairs))
            # the second family agrees a→b backs it, reads b→c as a tension, and links the pair the first turned down, a→d
            say = {("a", "b"): "supports", ("b", "c"): "contradicts", ("a", "d"): "applies"}
            return {"links": [{"p": int(k), "relation": say[(x, y)], "note": "x"} for x, k, y in pairs if (x, y) in say]}

    touched = set()
    state = {"link_log": [[0.3, "", "a", "d"], [0.4, "extends", "a", "b"]]}
    e = SimpleNamespace(nim=FakeNIM(), c=SimpleNamespace(items=items, touch=touched.add, state=state), stats=defaultdict(int), cfg={},
                        reserve_ok=lambda n: True, _parse_links=Engine._parse_links)
    assert Engine.confirm_links(e, only=[("a", "b")]) == 1                          # just the new link
    assert len(seen) == 1 and [(x, y) for x, _, y in seen[0][2]] == [("a", "b")]
    assert items["a"]["links"][0]["second"]["relation"] == "supports" and items["b"]["links"][0]["second"]["relation"] == "supports"
    assert Engine.confirm_links(e, None, True) == 0                                 # b→c read as a tension: disputed, not counted
    assert {(x, y) for x, _, y in seen[1][2]} == {("b", "c"), ("a", "d")}          # the rejected pair is mixed in, blind
    assert state["second_negatives"] == [["a", "d", "applies"]] and e.stats["links_disputed"] == 1
    assert items["c"]["links"][0]["second"]["relation"] == "contradicts" and touched == {"a", "b", "c"}
    Engine.confirm_links(e, None, True)
    assert len(seen) == 2                                                          # nothing left to check: no call


def test_link_check_sends_small_batches_and_records_the_model_that_answered():
    ids = [f"n{i}" for i in range(21)]
    items = {i: {"id": i, "title": i, "summary": "s", "added": i, "links": []} for i in ids}
    for a, b in zip(ids[:20], ids[1:]):
        items[a]["links"].append({"id": b, "relation": "extends", "note": "n"})
    sizes = []

    class FakeNIM:
        models = {"understand": "nvidia/x", "second": "stepfun-ai/y"}

        def chat(self, role, task, system, user, **kw):
            self.models["second"] = "moonshotai/z"                                # failed over mid-run
            pairs = re.findall(r"\[(\d+)\]", user)
            sizes.append(len(pairs))
            return {"links": [{"p": int(k), "relation": "supports", "note": "x"} for k in pairs]}

    e = SimpleNamespace(nim=FakeNIM(), c=SimpleNamespace(items=items, touch=lambda i: None, state={}), stats=defaultdict(int),
                        cfg={}, reserve_ok=lambda n: True, _parse_links=Engine._parse_links)
    assert Engine.confirm_links(e) == 20
    assert sizes == [4, 4, 4, 4, 4]                                               # never one long request
    assert {l["second"]["model"] for it in items.values() for l in it["links"]} == {"moonshotai/z"}


def test_a_batch_that_overflows_is_split_and_tried_again():
    ids = [f"n{i}" for i in range(9)]
    items = {i: {"id": i, "title": i, "summary": "s", "added": i, "links": []} for i in ids}
    for a, b in zip(ids[:8], ids[1:]):
        items[a]["links"].append({"id": b, "relation": "extends", "note": "n"})
    sizes = []

    class FakeNIM:
        models = {"understand": "nvidia/x", "second": "stepfun-ai/y"}

        def gave_up(self, role):
            return False

        def chat(self, role, task, system, user, **kw):
            pairs = re.findall(r"\[(\d+)\]", user)
            sizes.append(len(pairs))
            if len(pairs) > 2:
                raise ValueError("link: reply did not fit in 5400 tokens")         # a reasoning model out of room
            return {"links": [{"p": int(k), "relation": "extends"} for k in pairs]}

    e = SimpleNamespace(nim=FakeNIM(), c=SimpleNamespace(items=items, touch=lambda i: None, state={}), stats=defaultdict(int),
                        cfg={"linking": {"confirm_chunk": 4, "confirm_retries": 3}}, reserve_ok=lambda n: True, _parse_links=Engine._parse_links)
    assert Engine.confirm_links(e) == 8                                            # every pair checked despite the overflow
    assert sizes == [4, 2, 2, 4, 2, 2]
    sizes.clear()
    for it in items.values():
        for l in it["links"]:
            l.pop("second", None)
    e.cfg["linking"]["confirm_retries"] = 1
    assert Engine.confirm_links(e) == 4 and sizes == [4, 2, 2, 4]                  # past the cap the rest wait for the next run


def test_candidates_come_from_quantiles_and_include_another_domain(monkeypatch):
    from engine.autotune import Tuner
    import engine.run as R
    state = {"tuning": {"values": {"link_min_similarity": 0.58}, "history": []}}
    cfg = {"linking": {"question_match": 0.35}, "budget": {}}
    Tuner(cfg, state).apply(cfg)
    assert "min_similarity" not in cfg["linking"] and "link_min_similarity" not in state["tuning"]["values"]
    rng = np.random.default_rng(3)
    base = rng.normal(0, 1, (2, 32))
    unit = lambda v: v / np.linalg.norm(v)
    V = {f"s{i}": unit(base[0] + rng.normal(0, 0.5, 32)) for i in range(12)} | {f"t{i}": unit(base[1] + rng.normal(0, 0.5, 32)) for i in range(12)}
    items = {k: {"id": k, "topic": "sound" if k[0] == "s" else "terrain", "summary": "Synthetic research summary for " + k, "links": [], "vec": v} for k, v in V.items()}
    ids, plan = list(V), []
    e = SimpleNamespace(cfg={"linking": {"pair_quantile": 0.9, "cross_quantile": 0.5, "max_links_per_item": 3}},
                        c=SimpleNamespace(items=items, state={}, vectors=lambda m: (ids, np.vstack([V[i] for i in ids]))),
                        nim=SimpleNamespace(models={"embed": "m"}), _link_plan=lambda p: plan.extend(p) or [])
    e.link_floor = lambda M: Engine.link_floor(e, M)
    e.rare_terms = lambda: Engine.rare_terms(e)
    e.concept_twin = lambda it, df, skip: Engine.concept_twin(e, it, df, skip)
    monkeypatch.setattr(R, "vec_decode", lambda v: v)
    Engine.connect(e, [items["s0"]])
    fl = e.c.state["link_floor"]
    assert fl["q"] == 0.9 and fl["value"] > fl["cross"] and fl["pairs"] == 24 * 23 // 2
    (it, neigh), = plan
    topics = [items[o]["topic"] for o, _, how in neigh if how != "concept"]
    assert len(topics) <= 4 and topics[-1] == "terrain"                           # plus its nearest in another domain
    assert all(s >= fl["value"] for _, s, how in neigh if how == "near")
    assert len(e.c.state["unasked_sample"]) == 1                                   # one pair below the bar kept for a person


def test_starved_discoveries_go_round_again():
    items = {"old": {"id": "old", "vec": "v", "summary": "A research note.", "embed_model": "m", "added": "1", "linked": "2026-12-01"},
             "kept": {"id": "kept", "vec": "v", "summary": "A research note.", "embed_model": "m", "added": "2", "linked": "2026-12-01", "links": [{"id": "x"}]},
             "new": {"id": "new", "vec": "v", "summary": "A research note.", "embed_model": "m", "added": "3", "linked": "2026-12-20"}}
    e = SimpleNamespace(c=SimpleNamespace(items=items, state={"relink_since": "2026-12-16"}), nim=SimpleNamespace(models={"embed": "m"}))
    assert [it["id"] for it in Engine.relink_queue(e)] == ["old"]
    assert Engine._parse_links({"links": [{"p": "1", "relation": "Extends", "note": "n"}, {"p": 1, "relation": "applies"},
                                          {"p": 5, "relation": "extends"}, {"p": 0, "relation": "context"}]}, 2) == {1: ("extends", "n")}


def test_site_counts_only_confirmed_links_and_reports_agreement_with_intervals():
    sys.path.insert(0, os.path.join(ROOT, "web"))
    import build
    l = {"relation": "extends"}
    assert "waiting" in build.Site.second_line(l)
    assert "two model families" in build.Site.second_line({**l, "second": {"relation": "extends"}})
    assert "“supports”, the same kind" in build.Site.second_line({**l, "second": {"relation": "supports"}})
    assert "found no link" in build.Site.second_line({**l, "second": {"relation": None}})
    assert "a different kind" in build.Site.second_line({**l, "second": {"relation": "contradicts"}})
    yes, no = {"id": "b", "relation": "extends", "second": {"relation": "extends"}}, {"id": "c", "relation": "analogy", "second": {"relation": None}}
    log = [[0.35, "", "a", "x"]] * 58 + [[0.62, "extends", "a", "b"], [0.65, "", "a", "c"]]
    negs = [["a", f"n{i}", ""] for i in range(19)] + [["a", "n19", "applies"]]
    floor = {"q": 0.93, "value": 0.302, "cross_q": 0.85, "cross": 0.246, "pairs": 37401}
    site = SimpleNamespace(state={"link_log": log, "second_negatives": negs, "link_floor": floor},
                           items={"a": {"links": [yes], "links_unconfirmed": [no]}}, rstats=LC.review_stats([], {}))
    site.review_evidence = lambda ci, P: build.Site.review_evidence(site, ci, P)
    h = build.Site.link_evidence(site)
    assert "0.302" in h and "37,401" in h and "0.3–0.4" in h and "0.6–0.7" in h and "95% interval" in h
    assert "1 were confirmed" in h and "1 of 20" in h and "kappa" not in h        # too few checked links for kappa yet
    site.items = {"a": {"links": [yes] * 15, "links_unconfirmed": [no] * 5}}
    h = build.Site.link_evidence(site)
    assert "15 were confirmed" in h and "kappa" in h
    empty = SimpleNamespace(state={}, items={}, rstats=LC.review_stats([], {}))
    empty.review_evidence = lambda ci, P: build.Site.review_evidence(empty, ci, P)
    assert "No pair has been reviewed yet" in build.Site.link_evidence(empty)


def test_a_person_is_the_yardstick_for_links():
    from engine import owner
    # A person's blind review decides whether a link counts; the families' verdict is kept apart for the statistics.
    l = {"relation": "extends", "second": {"relation": None}}
    assert LC.verdict(l) == "disputed" and LC.verdict({**l, "human": "supports"}) == "confirmed"
    assert LC.verdict({**l, "human": "none"}) == "rejected" and LC.model_verdict({**l, "human": "supports"}) == "disputed"
    assert LC.verdict({**l, "human": "contradicts"}) == "disputed"
    # every considered pair falls in one stratum; a review is scored against the engine's verdict in that stratum
    items = {i: {"id": i, "links": []} for i in "abcdef"}
    items["a"]["links"] = [{"id": "b", "relation": "extends", "second": {"relation": "supports"}},
                           {"id": "c", "relation": "analogy", "second": {"relation": None}}]
    items["d"]["links"] = [{"id": "a", "relation": "applies"}]
    state = {"link_log": [[0.4, "", "e", "a", "near"]], "unasked_sample": [["f", "a", 0.2]]}
    st = LC.strata(items, state)
    assert st[LC.key("a", "b")] == ("confirmed", "extends") and st[LC.key("c", "a")][0] == "disputed"
    assert st[LC.key("a", "d")][0] == "pending" and st[LC.key("a", "e")][0] == "declined" and st[LC.key("a", "f")][0] == "unasked"
    reviews = [{"a": "a", "b": "b", "label": "none"}, {"a": "b", "b": "a", "label": "supports"},   # the latest label counts
               {"a": "a", "b": "e", "label": "analogy"}, {"a": "a", "b": "f", "label": "none"}]
    rs = LC.review_stats(reviews, st)
    assert rs["confirmed"] == {"n": 1, "agree": 1, "linked": 1} and rs["declined"] == {"n": 1, "agree": 0, "linked": 1}
    assert rs["unasked"]["agree"] == 1 and rs["disputed"]["n"] == 0
    sample = LC.review_sample(st, {LC.key("a", "b")}, per=4)
    assert {x[2] for x in sample} == {"disputed", "pending", "declined", "unasked"}      # reviewed pairs are not asked again
    assert sample == LC.review_sample(st, {LC.key("a", "b")}, per=4)                     # reproducible
    # the owner's issue: one line per pair; anything else is ignored
    body = "<!-- a | b : none -->\n\n0123456789ab | ba9876543210 : Extends\nnot a line\n- aaaaaaaaaaaa > bbbbbbbbbbbb : none\nffffffffffff | eeeeeeeeeeee : maybe"
    assert owner.parse_reviews(body) == [("0123456789ab", "ba9876543210", "extends"), ("aaaaaaaaaaaa", "bbbbbbbbbbbb", "none")]
    # on the site, the person's reading is named
    sys.path.insert(0, os.path.join(ROOT, "web"))
    import build
    assert "Checked by a person" in build.Site.second_line({"relation": "extends", "human": "supports", "second": {"relation": "extends"}})
    assert "found no real link" in build.Site.second_line({"relation": "extends", "human": "none"})
    assert "reading:</span> It backs" in build.Site.second_line({"relation": "extends", "second": {"relation": "supports", "note": "It backs it."}})


def test_second_judge_keeps_both_verdicts_and_adds_what_the_first_missed():
    items = {i: {"title": i, "summary": "s", "findings": []} for i in ("a", "b", "c")}
    calls = []

    class FakeNIM:
        models = {"understand": "nvidia/x", "second": "moonshotai/y"}

        def chat(self, role, task, system, user, **kw):
            calls.append(role)
            return {"evidence": [{"p": 0, "stance": "against", "note": "cuts against"}, {"p": 1, "stance": "partial", "note": "missed"}]}

    e = SimpleNamespace(nim=FakeNIM(), c=SimpleNamespace(items=items), stats=defaultdict(int),
                        _cited_line=Engine._cited_line, _verdicts=Engine._verdicts)
    pill, plain = {"text": "q", "challenge": "p1"}, {"text": "other"}
    batch = [(pill, "a"), (pill, "b"), (plain, "c")]
    yes = {0: {"stance": "for", "note": "supports", "judge": "nvidia/x"}}
    Engine._second_judge(e, batch, yes, "nvidia/x")
    assert calls == ["second"]                                   # one extra call, only for the pillar's pairs
    assert yes[0]["stance"] == "for" and yes[0]["second"]["stance"] == "against"
    assert yes[1]["by_second"] and yes[1]["judge"] == "moonshotai/y"
    assert 2 not in yes and e.stats["judges_disagreed"] == 2


def test_ingenuity_landmarks_cite_checked_primary_sources():
    d = json.load(open(os.path.join(ROOT, "config", "ingenuity.json")))
    lms = [m for c in d["capabilities"] for m in c["landmarks"]]
    with_src = [m for m in lms if m.get("source")]
    assert len(with_src) >= 20
    for m in with_src:
        assert m["source"]["doi"].startswith("10.") and m["source"]["cite"] and m["url"].startswith("https://")


# ── cross-topic exploration ────────────────────────────────────
def test_across_finds_close_pairs_between_topics_and_flags_written_links():
    import numpy as np
    V = np.array([[1, 0, 0], [0.9, 0.1, 0], [0, 1, 0], [0.95, 0, 0.05], [0, 0.2, 1]], dtype=np.float32)
    V /= np.linalg.norm(V, axis=1, keepdims=True)
    ids = ["a1", "a2", "a3", "b1", "b2"]
    items = {i: {"id": i, "topic": i[0], "links": []} for i in ids}
    items["a1"]["links"] = [{"id": "b1", "relation": "supports"}]
    out = analyze.across(SimpleNamespace(items=items), ids, V)
    top = out["pairs"]["a|b"][0]
    assert top[:2] == ["a1", "b1"] and top[3] is True          # the closest pair, already linked
    assert any(not lk for *_, lk in out["pairs"]["a|b"])        # and close pairs with no link yet
    assert out["items"]["a3"] == [] or out["items"]["a3"][0][0] in ("b1", "b2")
    assert out["items"]["b1"][0][0] == "a1"                     # its closest discovery in the other topic


# ── end to end, offline ────────────────────────────────────────
def test_mock_run_and_full_build(tmp_path):
    """A full engine cycle against a copy of the real data with the mock model, then the whole site."""
    data, site = tmp_path / "data", tmp_path / "site"
    shutil.copytree(os.path.join(ROOT, "data"), data)
    qf = data / "questions.json"   # start with no pillar under test, so the cycle must create one
    qf.write_text(json.dumps([q for q in json.loads(qf.read_text()) if not q.get("challenge")]))
    (data / "ingenuity.json").unlink(missing_ok=True)
    env = {**os.environ, "PYTHONPATH": ROOT}
    for mode in ("light", "full"):
        r = subprocess.run([sys.executable, "-m", "engine.run", "--mock", "--mode", mode, "--data", str(data)],
                           cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
        assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-3000:]
        assert "Traceback" not in r.stdout
        skipped = [l for l in r.stdout.splitlines() if "skipped this run" in l]
        assert not skipped, skipped
    from engine import verify
    assert verify.problems(str(data)) == [], "the cycle left data that would be refused before a push"
    # Hostile text from a feed must reach the pages as text, never as markup or a script link.
    victim = sorted((data / "items").glob("*.json"))[0]
    it = json.loads(victim.read_text())
    it["title"] = 'Hostile </script><script>alert(1)</script> "><img src=x onerror=alert(2)> title'
    it["summary"] = "<iframe src=javascript:alert(3)></iframe> summary"
    it.setdefault("meta", {})["pdf"] = "javascript:alert(4)"
    victim.write_text(json.dumps(it))
    qs = json.loads((data / "questions.json").read_text())
    assert any(q.get("challenge") for q in qs), "no pillar of the thesis is under test after a full cycle"
    assert json.loads((data / "ingenuity.json").read_text()).get("caps"), "ingenuity sorting produced nothing"
    r = subprocess.run([sys.executable, "web/build.py", "--data", str(data), "--out", str(site)], cwd=ROOT, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-3000:]
    # The same data builds the same site, whatever hash seed Python starts with: only the build time differs, so pages
    # that did not change keep their ETag. Preview cards drawn in parallel are the same files as drawn one at a time.
    again = tmp_path / "again"
    r2 = subprocess.run([sys.executable, "web/build.py", "--data", str(data), "--out", str(again)], cwd=ROOT, capture_output=True, text=True,
                        timeout=600, env={**os.environ, "PYTHONHASHSEED": "12345"})
    assert r2.returncode == 0, r2.stdout[-3000:] + r2.stderr[-3000:]
    stamp = re.compile(rb'"(?:generated|dateModified)": ?"[^"]*"')
    first, second = _served(site), _served(again)
    assert set(first) == set(second) and any(a.startswith("/og/d/") for a in first)
    assert [a for a in first if stamp.sub(b"", first[a]) != stamp.sub(b"", second[a])] == []
    # Researcher and concept pages, their feeds and API records, and each discovery's API record and raw JSON are packed
    # into bundles that the site's Worker serves (web/pack.py, web/worker.js): none is left as a file, each answers
    # through the Worker as stored, and unpacked they are the pages the rest of this test reads.
    assert "packed " in r.stdout and (site / "_pack" / "index.json").exists() and "Cloudflare's limit is 20,000" in r.stdout
    left = [*site.glob("people/*/feed.xml"), *site.glob("concepts/*/index.html"), *site.glob("api/v1/people/*.json"), *site.glob("api/v1/concepts/*.json"),
            *site.glob("api/v1/discoveries/*.json"), *site.glob("data/items/*.json"),
            *(f for f in site.glob("people/*/index.html") if f.parent.name not in ("network", "following"))]
    assert not left, left[:5]
    if shutil.which("node"):
        chk = subprocess.run(["node", "tests/serve.js", "--check", str(site)], cwd=ROOT, capture_output=True, text=True, timeout=300)
        assert chk.returncode == 0, chk.stdout[-3000:] + chk.stderr[-2000:]
    assert PACK.unpack(str(site)) > 0
    for f in site.rglob("*.html"):
        h = f.read_text()
        assert not re.search(r"<script>alert|<img src=x|<iframe src=javascript|onerror=alert\(2\)>|(?:href|src)=\"javascript:", h), f
    assert any("&lt;img src=x onerror=alert(2)&gt;" in f.read_text() for f in (site / "d").rglob("index.html")), "the hostile title never reached a page"
    assert _broken_links(site) == [], "pages link to files the build did not write"
    for page in ("index.html", "thesis/index.html", "ingenuity/index.html", "library/index.html", "questions/index.html",
                 "observatory/index.html", "simulate/index.html", "methods/index.html", "mind.json"):
        assert (site / page).exists(), page
    items = [json.loads(f.read_text()) for f in (data / "items").glob("*.json")]
    assert sum(1 for it in items if it.get("claim_check")) >= 20, "the claim check backfill did not run"
    # Domains: the merged one's discoveries moved and say so; its old addresses forward to where they went.
    assert not any(it["topic"] == "terrain" for it in items) and any(r["from"] == "terrain" for it in items for r in it.get("refiled", []))
    assert 'url=/topics/earth/"' in (site / "topics/terrain/index.html").read_text()
    assert 'url=/topics/cosmos/earth/"' in (site / "topics/terrain/cosmos/index.html").read_text()
    assert 'url=/topics/sound/earth/"' in (site / "topics/sound/terrain/index.html").read_text()
    assert "/topics/terrain/" not in (site / "sitemap.xml").read_text() if (site / "sitemap.xml").exists() else True
    assert json.loads((site / "api/v1/topics/terrain.json").read_text())["data"]["merged_into"] == "earth"
    moved = next(it for it in items if any(r["from"] == "terrain" for r in it.get("refiled", [])))
    assert "Re-filed" in (site / "d" / moved["slug"] / "index.html").read_text()
    # Evidence integrity: every piece of evidence wears a label, every answer says what it rests on, and the totals are
    # published as data that adds up.
    qp = (site / "questions/index.html").read_text()
    assert 'class="itag' in qp and 'class="small muted abasis"' in qp and "A model's synthesis of" in qp
    assert 'id="integrity"' in (site / "methods/index.html").read_text()
    ig = json.loads((site / "api/v1/integrity.json").read_text())["data"]
    c = ig["claims"]
    assert c["total"] == c["traced"] + c["missing"] + c["none"] + c["untraced"] > 0
    assert sum(ig["evidence"]["by_label"].values()) == ig["evidence"]["discoveries"] > 0
    assert (data / "learn" / "values_compare.json").exists() and ig["values"].get("acts_on") == "production"
    topics = (site / "topics" / "index.html").read_text()
    assert 'id="tgdata"' in topics and 'class="mat ' in topics
    geo_d = json.loads((data / "geo.json").read_text())
    assert any("lat" in r for r in geo_d["places"].values()), "no place named by the reading model was placed"
    world = (site / "world" / "index.html").read_text()
    assert 'id="wdata"' in world and 'class="wmap"' in world and world.count("<path") > 150
    wd = json.loads(re.search(r'id="wdata">(.*?)</script>', world, re.S).group(1))
    assert wd["places"] and wd["done"], "the World page has no places or no countries"
    st = json.loads((data / "state.json").read_text())
    assert st.get("bridges_asked"), "the bridge step asked about no cross-topic pairs"
    assert (site / "topics" / "sound" / "ancient" / "index.html").exists()
    assert "Bridges to other topics" in (site / "topics" / "ancient" / "index.html").read_text()
    assert any('id="across"' in (d / "index.html").read_text() for d in list((site / "d").iterdir())[:20])
    page = next((site / "d").iterdir()) / "index.html"
    assert 'class="provcard"' in page.read_text() and "check the originals" in page.read_text()
    trail = json.loads((site / "trail.json").read_text())
    assert len(trail["items"]) == len(items) and set(trail["order"]) == set(trail["topics"])
    assert any(v["n"] for v in trail["items"].values()), "trail data carries no neighbours to suggest from"
    assert 'id="trailApp"' in (site / "trail" / "index.html").read_text() and "/assets/trail.js" in page.read_text()
    api = site / "api" / "v1"
    idx = json.loads((api / "index.json").read_text())
    assert idx["counts"]["nodes"]["discovery"] == len(items) and idx["counts"]["nodes"]["work"] >= 1
    for ep in idx["endpoints"]:
        if "{" not in ep["path"]:
            assert (api / ep["path"].rsplit("/v1/", 1)[1]).exists(), ep["path"]
    g = json.loads((api / "graph.json").read_text())["data"]
    ids = {n["id"] for n in g["nodes"]}
    assert all(e["s"] in ids and e["o"] in ids and e["basis"] for e in g["edges"]), "an edge points at a missing node or lacks its basis"
    one = json.loads((api / "discoveries" / f"{items[0]['id']}.json").read_text())
    assert one["kind"] == "discovery" and one["data"]["edges"]["out"] and one["jsonld"]["about"]["@type"] == "ScholarlyArticle"
    assert not {"arm", "pull", "taste_p"} & set(one["data"]), "engine bookkeeping leaked into the API"
    ld = json.loads((api / "graph.jsonld").read_text())
    assert set(ld) == {"@context", "@graph"} and len(ld["@graph"]) > len(items)
    assert json.loads((api / "openapi.json").read_text())["openapi"].startswith("3.")
    assert "application/ld+json" in page.read_text() and (site / "api" / "index.html").exists()
    assert any((it.get("authority") or {}).get("authors") for it in items if (it.get("authority") or {}).get("found")), "authorships were not kept"
    assert json.loads((data / "people.json").read_text()), "the people stage stored no profiles"
    ppl = json.loads((api / "people.json").read_text())["data"]
    assert ppl and (site / "people" / "index.html").exists()
    assert (api / "people" / f"{ppl[0]['id']}.json").exists() and (site / ppl[0]["html"].split("://", 1)[-1].split("/", 1)[1] / "index.html").exists()
    assert 'class="who"' in page.read_text(), "discovery bylines do not link to people"
    assert "People working here" in (site / "topics" / "ancient" / "index.html").read_text()
    mind = json.loads((site / "mind.json").read_text())
    assert sum(n.get("k") == "i" for n in mind["nodes"]) > 0
    ids = {n["id"] for n in mind["nodes"]}
    assert mind["hubs"] and all(set(h["m"]) <= ids and h["state"] in ("forming", "growing", "steady") for h in mind["hubs"]), "no emerging hubs, or a hub names unknown discoveries"
    net = json.loads((site / "people" / "network.json").read_text())
    assert net["nodes"] and net["edges"] and net["circles"], "the people network is empty"
    assert all(0 <= e[0] < len(net["nodes"]) and 0 <= e[1] < len(net["nodes"]) and e[3] for e in net["edges"])
    assert any(e[3] != 1 for e in net["edges"]), "no ties beyond co-authorship"
    assert (site / "people" / "network" / "index.html").exists() and (site / "people" / "following" / "index.html").exists()
    assert json.loads((site / "people" / "index.json").read_text())
    import xml.etree.ElementTree as ET
    feeds = list((site / "people").glob("*/feed.xml"))
    assert feeds and all(ET.parse(f).getroot().find("{http://www.w3.org/2005/Atom}entry") is not None for f in feeds[:50]), "researcher feeds missing or empty"
    assert any("Their circle" in (d / "index.html").read_text() for d in (site / "people").iterdir() if (d / "index.html").exists())
    watched = [it for it in json.loads(json.dumps(items)) if (it.get("found_via") or {}).get("service") == "Researcher watch (OpenAlex)"]
    runlog = (data / "state.json").read_text()
    assert watched or '"watch_people"' in runlog, "the full run did not check on followed researchers"
    # Link previews: a picture card for the site and for each discovery, named in the page's meta tags.
    sys.path.insert(0, os.path.join(ROOT, "web"))
    import share
    if share.available():
        assert (site / "og" / "default.png").stat().st_size > 5000
        page = next((site / "d").iterdir()) / "index.html"
        m = re.search(r'og:image" content="[^"]*/og/d/([^"]+\.png)"', page.read_text())
        assert m and (site / "og" / "d" / m.group(1)).exists() and 'summary_large_image' in page.read_text()


def _broken_links(site):
    """Site-relative href/src targets in the built pages that have no file behind them."""
    from urllib.parse import unquote
    files = {str(p.relative_to(site)).replace(os.sep, "/") for p in site.rglob("*") if p.is_file()}
    bad = set()
    for f in site.rglob("*.html"):
        rel = str(f.parent.relative_to(site)).replace(os.sep, "/")
        for u in re.findall(r'(?:href|src)="([^"#?]+)', f.read_text()):
            if re.match(r"[a-z][a-z0-9+.-]*:", u, re.I):
                continue
            t = unquote(u) if u.startswith("/") else "/" + os.path.normpath(os.path.join(rel, unquote(u))).replace(os.sep, "/")
            t = t.lstrip("/")
            if t in ("", ".") or t.endswith("/"):
                t = (t if t not in ("", ".") else "") + "index.html"
            if t not in files and t + "/index.html" not in files:
                bad.add(f"{u} (in {f.relative_to(site)})")
    return sorted(bad)[:20]


def test_pace_guard():
    """Backup slots only run when a planned run was dropped, and stand in for a missing full run."""
    from datetime import datetime, timedelta, timezone
    from engine.pace import decide
    ago = lambda h: (datetime.now(timezone.utc) - timedelta(hours=h)).isoformat()
    recent = [{"started": ago(9), "mode": "full"}, {"started": ago(1), "mode": "light"}]
    assert decide("backup", recent) == "skip" and decide("light", recent) == "skip"
    # A delayed light run just before the planned full one must not swallow it; a full run that already ran does.
    assert decide("full", recent) == "full"
    assert decide("full", [{"started": ago(2), "mode": "full"}]) == "skip"
    assert decide("full", [{"started": ago(9), "mode": "full"}, {"started": ago(0.2), "mode": "light"}]) == "skip"
    gap = [{"started": ago(9), "mode": "full"}, {"started": ago(4), "mode": "light"}]
    assert decide("backup", gap) == "light" and decide("full", gap) == "full"
    stale = [{"started": ago(20), "mode": "full"}, {"started": ago(5), "mode": "light"}]
    assert decide("backup", stale) == "full" and decide("light", stale) == "full"
    assert decide("backup", []) == "full"


def test_a_late_github_copy_of_a_slot_is_only_a_backup():
    """2026-12-16: GitHub's 13:41 full cron fired at 21:55, ran full, and the timer's 01:41 full run then skipped."""
    from datetime import datetime, timedelta, timezone
    from engine.pace import decide, lateness
    at = datetime(2026, 12, 16, 21, 55, tzinfo=timezone.utc)
    assert abs(lateness("41 1,13 * * *", at) - 8.233) < 0.01 and abs(lateness("41 5,9,17,21 * * *", at) - 0.233) < 0.01
    assert abs(lateness("41 1,13 * * *", datetime(2026, 12, 17, 0, 30, tzinfo=timezone.utc)) - 10.82) < 0.01   # yesterday's 13:41
    assert lateness("not a cron") == 0.0
    ago = lambda h: (datetime.now(timezone.utc) - timedelta(hours=h)).isoformat()
    hist = [{"started": ago(9), "mode": "full"}, {"started": ago(1.5), "mode": "light"}]
    assert decide("full", hist) == "full"                       # on time: the planned full run
    assert decide("full", hist, late_h=8.2) == "skip"           # 8 hours late: a backup, and a run started 1.5 h ago
    quiet = [{"started": ago(9), "mode": "full"}, {"started": ago(3.2), "mode": "light"}]
    assert decide("full", quiet, late_h=8.2) == "light"         # stands in for a dropped run, but not as the full one
    assert decide("light", hist, late_h=0.3) == "light"         # a little late is still the slot itself


def test_page_fetch_refuses_private_addresses():
    from engine.sources import public_url
    for u in ["http://127.0.0.1/", "http://169.254.169.254/latest/meta-data", "http://localhost/", "http://10.1.2.3/",
              "http://[::1]/", "https://a:b@example.com/", "file:///etc/passwd", "https://example.com:22/"]:
        assert not public_url(u), u


def test_triage_salvage_keeps_complete_scores_from_a_cut_off_reply():
    from engine.run import Engine
    cut = '{"scores":[{"i":0,"score":7.5,"reason":"new method"},{"i":1,"score":3,"reason":"survey"},{"i":2,"sco'
    got = Engine.salvage_scores(cut + '\n{"i":0,"score":2,"reason":"draft in reasoning"}')
    assert got == {"scores": [{"i": 0, "score": 7.5, "reason": "new method"}, {"i": 1, "score": 3.0, "reason": "survey"}]}
    assert Engine.salvage_scores('{"scores":[{"i":0,"sc') is None
    assert Engine.salvage_scores('{"i":0,"score":42}') is None


def test_run_log_never_keeps_a_secret(monkeypatch):
    from engine import runlog
    monkeypatch.setenv("OPENALEX_API_KEY", "oa-secret-12345")
    monkeypatch.setenv("GITHUB_TOKEN", "ghs_abcdefghijklmnop")
    line = runlog.scrub("GET https://api.openalex.org/works?search=x&api_key=oa-secret-12345 token ghs_abcdefghijklmnop nvapi-AbC_12")
    assert "oa-secret-12345" not in line and "ghs_abcdefghijklmnop" not in line and "AbC_12" not in line


def test_health_reports_a_crash_a_failed_build_and_dropped_schedules():
    from datetime import datetime, timedelta, timezone
    now = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
    at = lambda h, trig="schedule": {"started": (now - timedelta(hours=h)).isoformat(), "trigger": trig, "added": 1, "skipped": {}}
    keys = lambda hist, **kw: {p["key"] for p in health.check(hist, now=now, **kw)}
    assert "crashed" in keys([at(1) | {"crashed": "KeyError: 'x'"}])
    assert "site" in keys([at(1)], site_failed="url")
    sparse = [at(60), at(40), at(20, "manual"), at(3)]
    assert "dropped" in keys(sparse)
    assert "dropped" not in keys([at(60)] + [at(h) for h in range(2, 48, 4)])
    assert "dropped" not in keys([at(20), at(3)])   # less than two days of history: too soon to tell


def test_data_check_refuses_broken_or_misshapen_files(tmp_path):
    from engine import verify
    (tmp_path / "items").mkdir()
    (tmp_path / "state.json").write_text('{"history": []}')
    (tmp_path / "items" / "abc.json").write_text('{"id": "abc", "title": "T", "url": "https://x"}')
    assert verify.problems(str(tmp_path)) == []
    (tmp_path / "questions.json").write_text('[{"id": "q1", "text": "Why?"},')   # cut off mid-write
    (tmp_path / "items" / "def.json").write_text('{"id": "other", "title": "T", "url": "https://x"}')
    (tmp_path / "seen.json").write_text("[]")
    found = " | ".join(verify.problems(str(tmp_path)))
    assert "questions.json" in found and "def.json" in found and "seen.json" in found
    assert verify.main(["--data", str(tmp_path)]) == 1


def test_an_unexpected_error_keeps_the_runs_work(tmp_path, monkeypatch):
    """An unexpected error outside the optional stages stops the run early, but what it read is saved and the error
    recorded, so the workflow still commits it and the health check reports it."""
    from engine import run as R
    from engine.nim import MockNIM
    from engine.store import Corpus
    data = tmp_path / "data"
    shutil.copytree(os.path.join(ROOT, "data"), data)
    before = len(list((data / "items").glob("*.json")))
    cfg = R.load_cfg()
    cfg["budget"].update((cfg.get("modes") or {}).get("light") or {})
    nim = MockNIM(cfg)
    nim.resolve_models()
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(R.Engine, "match_questions", lambda self, items: (_ for _ in ()).throw(KeyError("boom")))
    eng = R.Engine(cfg, Corpus(str(data)), nim, mock=True, mode="light")
    eng.run()
    last = json.loads((data / "state.json").read_text())["history"][-1]
    assert last.get("crashed", "").startswith("KeyError"), last
    after = len(list((data / "items").glob("*.json")))
    assert after > before and after == last["corpus"] and last["added"] == after - before


def test_timer_schedule_matches_the_workflow():
    """ops/timer starts the planned slots; its crons, its slot table and the workflow's schedule must agree."""
    import yaml
    wf = yaml.safe_load(open(os.path.join(ROOT, ".github", "workflows", "engine.yml")))
    on = wf.get("on") or wf.get(True)
    crons = [c["cron"] for c in on["schedule"]]
    js = open(os.path.join(ROOT, "ops", "timer", "worker.js")).read()
    toml = open(os.path.join(ROOT, "ops", "timer", "wrangler.toml")).read()
    slots = dict(re.findall(r'"([^"]+)":\s*"(full|light)"', js.split("const SLOTS", 1)[1].split(";", 1)[0]))
    assert slots == {crons[0]: "full", crons[1]: "light"}, slots
    assert re.findall(r'"([^"]+)"', toml.split("crons", 1)[1].split("]", 1)[0]) == list(slots)
    assert "slot" in on["workflow_dispatch"]["inputs"]


def test_timer_runs_count_as_scheduled(monkeypatch):
    from engine import runlog
    monkeypatch.setenv("GITHUB_RUN_ID", "1"); monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    assert runlog.github()["trigger"] == "manual"
    monkeypatch.setenv("CE_TRIGGER", "timer")
    g = runlog.github()
    assert g["trigger"] == "schedule" and g["via"] == "timer"


def test_one_question_for_the_owner_stands_at_a_time(monkeypatch):
    from engine import owner
    q = "When you stand in a Neolithic passage tomb, do you sense the geometry was meant to be felt in the body?"
    d = [{"id": "w-1", "who": "engine", "text": q, "date": "2026-12-10"}]
    say = lambda t: {"ask_owner": {"text": t, "why": "", "from": []}}
    monkeypatch.setattr(owner, "today", lambda: "2026-12-12")
    # unanswered and under a week old: it stays up
    assert owner.ask(d, say("Does deep time feel close to you when you look at the night sky?"), {}, "2026-12-12") is None
    # a week on, a rephrasing is still refused, a new subject is asked
    monkeypatch.setattr(owner, "today", lambda: "2026-12-18")
    assert owner.ask(d, say("When you walk in a Neolithic passage tomb, do you sense its geometry was meant to be felt in the body?"), {}, "x") is None
    assert owner.ask(d, say("Does deep time feel close to you when you look at the night sky?"), {}, "x")
    # once answered, the next question need not wait
    d.append({"id": "o-1", "who": "owner", "text": "yes", "about": d[-1]["id"], "date": "2026-12-18"})
    assert owner.ask(d, say("What makes a place feel like it has been listened to?"), {}, "x")
    assert "not answered yet" in owner.transcript(d) and owner.transcript(d).count("not answered yet") == 2


def test_thesis_statement_never_ends_mid_word():
    from engine.thesis import whole_sentences
    long = "First claim holds here. " * 20 + "And whether extended optimisation matters"
    out = whole_sentences(long, 300)
    assert len(out) <= 300 and out.endswith(".")
    assert whole_sentences("Short and whole.", 300) == "Short and whole."
    assert whole_sentences("word " * 100, 60).endswith("…")


def test_places_are_checked_against_the_country_their_name_gives():
    from engine import geo

    assert geo.country_named("Lake Turkana, Kenya") == "KE" and geo.country_named("Côte d'Ivoire") == "CI"
    assert geo.country_named("North Atlantic Ocean") is None and geo.is_country("the Netherlands")
    assert geo.country_named("Mesopotamia, Iraq/Turkey") == "IQ" and geo.country_named("Iraq and Turkey") == "IQ"
    assert geo.country_named("Trinidad and Tobago") == "TT" and geo.country_named("Bosnia and Herzegovina") == "BA"
    assert geo.country_at(*geo.project(36.1, 3.6)) == "KE" and geo.country_at(*geo.project(-30, 40)) is None
    assert geo.clean_places(["Earth", {"name": "Lake Turkana, Kenya", "lat": 3.6, "lon": 36.1}, "global", "lake turkana, kenya", {"name": "Sahara", "lat": "x"}]) == \
        [{"name": "Lake Turkana, Kenya", "lat": 3.6, "lon": 36.1}, {"name": "Sahara"}]
    # Wikipedia, stubbed: "Paris" alone is the one in France, so "Paris, Texas, USA" must not land there.
    pages = {"Lake Turkana": (3.5833, 36.1167), "Paris": (48.8567, 2.3522), "Paris, Texas": (33.6609, -95.5555)}
    class R:
        def __init__(self, d):
            self.d = d
        def json(self):
            return self.d
    def http_get(url, params=None, timeout=None):
        def page(t):
            if t not in pages:
                return {"title": t, "missing": True}
            lat, lon = pages[t]
            return {"title": t, "coordinates": [{"lat": lat, "lon": lon, "primary": True, "globe": "earth"}]}
        if "titles" in params:
            ts = params["titles"].split("|")
            norm = [{"from": t, "to": t.split(",")[0]} for t in ts if t == "Lake Turkana, Kenya"]
            return R({"query": {"normalized": norm, "pages": [page(t.split(",")[0] if t == "Lake Turkana, Kenya" else t) for t in ts]}})
        q = params["gsrsearch"]
        hit = "Paris, Texas" if q.startswith("Paris, Texas") else None
        return R({"query": {"pages": [page(hit)]}} if hit else {})
    got = geo.locate(["Lake Turkana, Kenya", "Paris, Texas, USA", "Kenya", "Nowhere Ridge, Peru"], http_get, "2026-12-16", pause=0)
    assert got["Lake Turkana, Kenya"]["precision"] == "place" and got["Lake Turkana, Kenya"]["a2"] == "KE"
    assert got["Paris, Texas, USA"]["title"] == "Paris, Texas" and got["Paris, Texas, USA"]["a2"] == "US"
    assert got["Kenya"]["precision"] == "country" and got["Nowhere Ridge, Peru"]["precision"] == "country"
    # the model's own guess is kept only inside the country it names
    assert geo.from_guess("Nowhere Ridge, Peru", -13.5, -71.9)["precision"] == "approximate"
    assert geo.from_guess("Nowhere Ridge, Peru", 40.0, -3.7) is None
    # a lookup that fails leaves the names out, so they are tried again next run
    def down(url, params=None, timeout=None):
        raise OSError("offline")
    assert set(geo.locate(["Lake Turkana, Kenya", "Kenya"], down, "2026-12-16", pause=0)) == {"Kenya"}


def test_claims_are_traced_to_a_sentence_found_word_for_word():
    text = ("ABSTRACT\nWe measure the effect in 120 lakes.\n\nFULL TEXT (selected sections)\n## Results\n"
            "Warming of 2.1 °C reduced ice cover by 34% across the 120 lakes we sampled \u2014 a robust trend.\n## Limitations\nOnly northern lakes.")
    sup = claims.support(["Ice cover fell 34%", "It holds worldwide", "Made up", "Tiny"],
                         ["warming of 2.1 \u00b0C reduced ice cover by 34% across the 120 lakes we sampled - a robust trend.",
                          "", "Ice cover rose sharply in every southern lake.", "Only northern"], text, "full text")
    got = sup["items"]
    assert got[0] == {"quote": got[0]["quote"], "found": True, "section": "Results"}          # case, dashes and spacing folded
    assert got[1] == {"quote": "", "found": False}                                             # no single sentence: a valid answer
    assert got[2]["quote"] and not got[2]["found"]                                             # offered, not there: kept and shown
    assert not got[3]["found"]                                                                 # too short to be a passage
    assert claims.locate("We measure the effect ... in 120 lakes", text) == "abstract"         # ellipsis: every part, in order
    assert claims.locate("in 120 lakes ... We measure the effect", text) is None
    assert claims.support(["a"], ["x y z w v"], "", None)["against"] is None


def test_older_discoveries_are_traced_a_few_a_run():
    items = {i: {"id": i, "title": i, "added": i, "read_depth": "abstract", "abstract": f"The {i} result is large and holds across many runs.",
                 "key_claims": ["c1", "c2"]} for i in ("a", "b", "c")}
    items["c"]["claim_support"] = {"items": []}

    class FakeNIM:
        models = {"understand": "nvidia/x"}

        def chat(self, role, task, system, user, **kw):
            assert task == "trace" and "1. c1" in user
            return {"support": [kw["meta"]["text"], "not in the text at all, invented"]}

    e = SimpleNamespace(nim=FakeNIM(), c=SimpleNamespace(items=items, questions=[], touch=lambda i: None), cfg={"claim_check": {"trace_per_run": 5}},
                        b={}, t0=time.time(), mock=True, reserve_ok=lambda n: True, stats=defaultdict(int))
    e.late_ok = lambda frac: Engine.late_ok(e, frac)
    e._source_text = lambda it, summary=True: Engine._source_text(e, it, summary)
    Engine.trace_claims(e)
    for i in ("a", "b"):
        x = items[i]["claim_support"]["items"]
        assert x[0]["found"] and not x[1]["found"] and items[i]["claim_support"]["against"] == "abstract"
    assert items["c"]["claim_support"] == {"items": []}                                        # already traced: left alone


def test_a_discovery_that_cannot_be_traced_does_not_block_the_rest():
    items = {i: {"id": i, "title": i, "added": i, "read_depth": "abstract", "abstract": f"The {i} result is large and holds across many runs.",
                 "key_claims": ["c1", "c2"]} for i in ("a", "b", "z")}           # z is newest: first in line every run
    asked, out = [], {"z": "bad"}

    class FakeNIM:
        models = {"understand": "nvidia/x"}

        def chat(self, role, task, system, user, **kw):
            it = next(i for i in items if f"The {i} result" in user)
            asked.append((it, kw["max_tokens"]))
            if out.get(it) == "bad":
                raise ValueError("trace: reply did not fit in 3000 tokens")
            if out.get(it) == "down":
                raise RuntimeError("NIM timeout: no 'understand' model answered earlier this run")
            return {"support": [kw["meta"]["text"], ""]}

    e = SimpleNamespace(nim=FakeNIM(), c=SimpleNamespace(items=items, questions=[], touch=lambda i: None), cfg={"claim_check": {"trace_per_run": 5, "trace_tries": 2}},
                        b={}, t0=time.time(), mock=True, reserve_ok=lambda n: True, stats=defaultdict(int))
    e.late_ok = lambda frac: Engine.late_ok(e, frac)
    e._source_text = lambda it, summary=True: Engine._source_text(e, it, summary)
    Engine.trace_claims(e)
    assert [x for x, _ in asked] == ["z", "b", "a"] and asked[0][1] == 1200 + 350 * 2  # room grows with the claims
    assert items["z"]["trace_tries"] == 1 and "claim_support" not in items["z"]          # not marked as lacking support
    assert items["a"]["claim_support"]["items"][0]["found"] and items["b"]["claim_support"]["items"][0]["found"]
    for i in ("a", "b"):
        del items[i]["claim_support"]
    out.update(b="down")
    asked.clear()
    Engine.trace_claims(e)
    assert [x for x, _ in asked] == ["z", "b"] and items["z"]["trace_tries"] == 2       # a second failure; then no model answers: stop
    assert "claim_support" not in items["a"]
    out.pop("b")
    asked.clear()
    Engine.trace_claims(e)
    assert [x for x, _ in asked] == ["b", "a"]                                          # set aside after two tries


def test_evidence_trail_shows_each_claim_with_its_passage():
    sys.path.insert(0, os.path.join(ROOT, "web"))
    import build
    it = {"id": "a", "title": "t", "url": "https://arxiv.org/abs/2601.00001", "biblio": {"arxiv_id": "2601.00001"}, "read_depth": "full text",
          "key_claims": ["Ice fell 34%", "Holds worldwide", "Invented", "Later"],
          "claim_support": {"against": "full text", "items": [{"quote": "Warming of 2.1 C reduced ice cover by 34% across the 120 lakes we sampled", "found": True, "section": "Results"},
                                                              {"quote": "", "found": False}, {"quote": "Ice rose in every lake.", "found": False}]},
          "links": [], "links_unconfirmed": [], "limitations": ["Only northern lakes."]}
    assert [build.Site.trace_state(it, i)[0] for i in range(4)] == ["traced", "none", "missing", "untraced"]
    url = build.Site.passage_url(it, it["claim_support"]["items"][0]["quote"], "Results")
    assert url.startswith("https://arxiv.org/html/2601.00001#:~:text=Warming%20of%202.1%20C%20reduced,") and "%2D" not in url.split(",")[0]
    assert build.Site.passage_url(it, "the $\\alpha$ bound holds here", "Results") == "https://arxiv.org/html/2601.00001"   # LaTeX: page only
    site = SimpleNamespace(items={"a": it}, auth=lambda x: {}, url=lambda x: "/d/x/", ev_class=lambda x: ("Supported", "sup", ""),
                           claim_flags=build.Site.claim_flags, trace_state=build.Site.trace_state, passage_url=build.Site.passage_url,
                           TRACE=build.Site.TRACE, WHERE=build.Site.WHERE)
    site.tensions = lambda x: build.Site.tensions(site, x)
    h = build.Site.evidence_trail(site, it)
    assert "Found word for word in the full text, section “Results”" in h and "Open at this passage" in h
    assert "is not in the full text the engine read" in h and "No single sentence" in h and "Not traced to the source yet" in h
    assert "Only northern lakes." in h and "No confirmed finding in this library is in tension" in h


def test_investigations_count_only_what_two_families_agree_on():
    from engine import inquiry as IQ
    ev = {"e1", "e2", "e3", "e4"}
    res = {"hypotheses": [{"id": "h1", "text": "A", "predicts": "pa"}, {"id": "h9", "text": "B", "predicts": "pb"}, {"text": ""}],
           "weighs": [{"e": "e1", "h": "h1", "bears": "for"}, {"e": "e2", "h": "h1", "bears": "for"}, {"e": "e3", "h": "h1", "bears": "for"},
                      {"e": "e4", "h": "h1", "bears": "for"}, {"e": "e1", "h": "h9", "bears": "against"}, {"e": "e2", "h": "h9", "bears": "against"},
                      {"e": "zz", "h": "h1", "bears": "for"}, {"e": "e1", "h": "h1", "bears": "against"}],
           "experiments": [{"text": "x", "expect": {"h1": "up", "h9": "down"}}, {"text": "y", "expect": {"h1": "up", "h9": "up"}}]}
    hyps, weighs, exps, _ = IQ.clean_frame(res, ev, {}, "t0")
    assert [h["id"] for h in hyps] == ["h1", "h2"]                                 # a new hypothesis gets the next free id...
    assert {w["h"] for w in weighs} == {"h1", "h2"} and exps[0]["expect"] == {"h1": "up", "h2": "down"}   # ...and its readings follow it
    assert len(weighs) == 6 and all(w["second"] is None for w in weighs)          # unknown evidence and repeats dropped
    assert [x["text"] for x in exps] == ["x"]                                      # an experiment must tell hypotheses apart
    inv = {"hypotheses": hyps, "weighs": weighs, "evidence_seen": sorted(ev)}
    assert IQ.standing(inv) == ("unchecked", None)
    IQ.merge_second(inv, [{"e": "e1", "h": "h1", "bears": "for"}, {"e": "e2", "h": "h1", "bears": "for"}, {"e": "e3", "h": "h1", "bears": "for"},
                          {"e": "e4", "h": "h1", "bears": "against"}, {"e": "e1", "h": "h2", "bears": "against"}, {"e": "e2", "h": "h2", "bears": "against"}], "m2")
    inv["checked"] = "t1"
    assert IQ.tally(inv) == {"h1": (3, 0), "h2": (0, 2)}                           # e4 contested: not counted
    assert IQ.contested(next(w for w in inv["weighs"] if w["e"] == "e4"))
    S = IQ.support(inv)
    assert S["h1"]["share"] == 1.0 and S["h2"]["share"] == 0.0
    assert IQ.standing(inv) == ("undecided", None)                                 # 3 for v 2 against: the intervals still overlap
    more = [{"e": f"x{k}", "h": h, "bears": b, "second": b} for k in range(6) for h, b in (("h1", "for"), ("h2", "against"))]
    inv["weighs"] += more
    S = IQ.support(inv)
    assert S["h1"]["lo"] > S["h2"]["hi"] and IQ.standing(inv) == ("leads", "h1")
    # one rival with no counted evidence at all is not ruled out
    inv["hypotheses"].append({"id": "h3", "text": "C", "predicts": ""})
    assert IQ.standing(inv) == ("undecided", None)
    # a reframing keeps ids, retires what it drops, and the question is framed again only when its evidence changes
    hyps2, *_ = IQ.clean_frame({"hypotheses": [{"id": "h2", "text": "B, sharper"}, {"text": "D"}]}, ev, inv, "t2")
    assert {h["id"]: bool(h.get("retired")) for h in hyps2} == {"h2": False, "h4": False, "h1": True, "h3": True}
    q = {"status": "open", "evidence": ["e1", "e2"], "investigation": {"evidence_seen": ["e1", "e2"], "checked": "t"}}
    assert IQ.needs(q) is None and IQ.needs({**q, "evidence": ["e1", "e2", "e3"]}) == "frame"
    assert IQ.needs({**q, "investigation": {"evidence_seen": ["e1", "e2"]}}) == "check" and IQ.needs({**q, "status": "retired"}) is None


def test_investigate_stage_frames_then_has_another_family_weigh_blind():
    items = {i: {"id": i, "title": i, "key_claims": ["c"], "evidence": {"type": "experiment", "strength": "moderate"}} for i in ("e1", "e2")}
    q = {"id": "q1", "text": "Q?", "status": "open", "evidence": ["e1", "e2"], "evidence_notes": {"e1": {"stance": "for", "note": "n"}}}
    seen = []

    class FakeNIM:
        models = {"understand": "nvidia/x", "second": "moonshotai/y"}

        def chat(self, role, task, system, user, **kw):
            seen.append((role, task, user))
            if task == "investigate":
                return {"hypotheses": [{"id": "h1", "text": "yes", "predicts": "p"}, {"id": "h2", "text": "no", "predicts": "q"}],
                        "weighs": [{"e": "e1", "h": "h1", "bears": "for"}, {"e": "e2", "h": "h2", "bears": "for"}],
                        "experiments": [], "summary": "s"}
            return {"weighs": [{"e": "e1", "h": "h1", "bears": "for"}, {"e": "e2", "h": "h2", "bears": "against"}]}

        @staticmethod
        def second_opinion(first):
            return None

    e = SimpleNamespace(nim=FakeNIM(), c=SimpleNamespace(items=items, questions=[q]), cfg={}, b={}, t0=time.time(),
                        stats=defaultdict(int), reserve_ok=lambda n: True)
    e.late_ok = lambda frac: Engine.late_ok(e, frac)
    e._ev_lines = lambda q, notes=True: Engine._ev_lines(e, q, notes)
    Engine.investigate(e)
    assert [(r, t) for r, t, _ in seen] == [("understand", "investigate"), ("second", "weigh")]
    assert "for: n" in seen[0][2] and "for: n" not in seen[1][2]                   # the second family never sees the first's reading
    inv = q["investigation"]
    assert inv["checked"] and inv["v"] == 1 and len(inv["history"]) == 1 and inv["history"][0]["s"] == {"h1": [1, 0], "h2": [0, 0]}
    Engine.investigate(e)
    assert len(seen) == 2                                                          # nothing changed: nothing asked


def test_an_investigation_a_model_cannot_answer_does_not_block_the_rest():
    items = {i: {"id": i, "title": i, "key_claims": ["c"]} for i in ("e1", "e2", "e3")}
    frame = {"hypotheses": [{"id": "h1", "text": "yes", "predicts": "p"}, {"id": "h2", "text": "no", "predicts": "q"}],
             "weighs": [{"e": "e1", "h": "h1", "bears": "for"}], "experiments": [], "summary": "s"}
    qs = [{"id": f"q{k}", "text": f"Q{k}?", "status": "open", "evidence": ["e1", "e2", "e3"][: 2 + (k == 1)]} for k in (1, 2)]
    seen, bad = [], {"Q1?": ValueError("weigh: reply did not fit in 8000 tokens")}   # q1 has more evidence: first in line

    class FakeNIM:
        models = {"understand": "nvidia/x", "second": "minimaxai/y"}

        def chat(self, role, task, system, user, **kw):
            qtext = re.search(r"Q\d\?", user).group(0)
            seen.append((task, qtext, kw["max_tokens"]))
            if task == "weigh" and qtext in bad:
                raise bad[qtext]
            return frame if task == "investigate" else {"weighs": [{"e": "e1", "h": "h1", "bears": "for"}]}

        @staticmethod
        def second_opinion(first):
            return None

    e = SimpleNamespace(nim=FakeNIM(), c=SimpleNamespace(items=items, questions=qs), cfg={"investigation": {"tries": 2}}, b={}, t0=time.time(),
                        stats=defaultdict(int), reserve_ok=lambda n: True)
    e.late_ok = lambda frac: Engine.late_ok(e, frac)
    e._ev_lines = lambda q, notes=True: Engine._ev_lines(e, q, notes)
    Engine.investigate(e)
    assert [(t, x) for t, x, _ in seen] == [("investigate", "Q1?"), ("weigh", "Q1?"), ("investigate", "Q2?"), ("weigh", "Q2?")]
    assert seen[1][2] == 2000 + 150 * 2 * 3 and seen[3][2] == 2000 + 150 * 2 * 2   # room grows with hypotheses × evidence
    assert qs[1]["investigation"]["checked"] and not qs[0]["investigation"]["checked"]  # q2 weighed despite q1's failure
    assert qs[0]["inv_fail"]["n"] == 1 and "inv_fail" not in qs[1]
    seen.clear()
    bad["Q1?"] = RuntimeError("NIM timeout: no 'second' model answered earlier this run")
    qs[1]["evidence"].append("e3")                                                  # q2 must be reframed: it would be next
    Engine.investigate(e)
    assert [(t, x) for t, x, _ in seen] == [("weigh", "Q1?")]                       # no model answers: the stage stops
    assert qs[0]["inv_fail"]["n"] == 1                                              # an outage is not the investigation's fault
    bad["Q1?"] = ValueError("weigh: reply did not fit")
    seen.clear()
    Engine.investigate(e)
    assert qs[0]["inv_fail"]["n"] == 2 and [(t, x) for t, x, _ in seen][0] == ("weigh", "Q1?")
    seen.clear()
    Engine.investigate(e)
    assert all(x != "Q1?" for _, x, _ in seen)                                      # set aside after two failures
    qs[0]["evidence"].append("e2")                                                 # new evidence: a fresh start
    Engine.investigate(e)
    assert any(x == "Q1?" for _, x, _ in seen)


def test_explorer_walks_terms_questions_and_links_and_offers_distinct_starts():
    sys.path.insert(0, os.path.join(ROOT, "web"))
    import build
    from collections import defaultdict as dd
    def disc(i, topic, added, **kw):
        return {"id": i, "title": f"T{i}", "topic": topic, "added": added, "date": added[:10], "summary": "s", "links": [], **kw}
    a = disc("a", "x", "2026-12-01T00:00:00", concepts=["shared idea"], fields=["machine learning"],
             links=[{"id": "b", "relation": "analogy"}, {"id": "gone", "relation": "extends"}])
    b = disc("b", "y", "2026-12-02T00:00:00", concepts=["shared idea"], fields=["machine learning"])
    c = disc("c", "y", "2026-12-03T00:00:00", fields=["machine learning"], techniques=["fmri"])
    inv = {"hypotheses": [{"id": "h1", "text": "one"}, {"id": "h2", "text": "two"}]}
    qs = [{"id": "q1", "text": "Which?", "status": "open", "topic": "x", "evidence": ["a", "b"], "investigation": inv},
          {"id": "q2", "text": "Clash?", "status": "open", "topic": "y", "kind": "conflict", "evidence": ["c"]},
          {"id": "q3", "text": "Old", "status": "retired", "evidence": ["a"]}]
    out = {}
    site = SimpleNamespace(items={"a": a, "b": b, "c": c}, by_date=[c, b, a], questions=qs, url=lambda it: f"/d/{it['id']}/",
                           topics=[{"id": "x", "name": "X"}, {"id": "y", "name": "Y"}], tidx={"x": 0, "y": 1},
                           A={"neighbours": {"a": [["c", 0.8], ["gone", 0.9]]}, "across": {"items": {"c": [["a", 0.7]]}}},
                           write=lambda rel, s: out.__setitem__(rel, json.loads(s)))
    build.Site.explore_data(site)
    d = out["explore.json"]
    assert set(d["questions"]) == {"q1", "q2"}                                     # retired questions are not walked
    assert d["questions"]["q1"]["u"] == "/investigations/q1/" and d["questions"]["q2"]["u"] == "/questions/#q2"
    ia = d["items"]["a"]
    assert ia["l"] == [["b", "analogy"]] and ia["n"] == ["c"] and ia["q"] == ["q1"]   # links and neighbours only to discoveries that exist
    names = {tuple(t[:2]): t for t in d["terms"]}
    assert names[("c", "shared idea")][2] == "shared-idea" and len(names[("f", "machine learning")]) == 2   # concepts carry their page's slug
    assert sorted(d["items"]["c"]["k"] + d["items"]["c"]["f"]) == sorted([d["terms"].index(names[("k", "fmri")]), d["terms"].index(names[("f", "machine learning")])])
    st = {s["k"]: s for s in d["starts"]}
    assert st["A question under investigation"]["e"] == "q:q1"
    assert st["An idea that crosses territories"]["e"] == "c:shared idea"        # a concept before an equally wide field
    assert st["A link across fields"]["e"] == "d:a"
    assert st["Which result holds?"]["e"] == "q:q2"
    assert len({s["e"] for s in d["starts"]}) == len(d["starts"])                 # no place offered twice
    assert st["The newest discovery"]["e"] == "d:c"


def test_a_reserve_is_held_for_investigations_and_tracing():
    now = time.time()
    nim = SimpleNamespace(calls=0, max_calls=60, deadline=now + 43 * 60)
    e = SimpleNamespace(nim=nim, b={"max_minutes": 40, "reserve": {"minutes": 8, "calls": 12}}, t0=now - 33 * 60, hold=None, until=None)
    for f in ("reserve_ok", "late_ok", "hold_reserve", "release_reserve", "run_reserved"):
        setattr(e, f, getattr(Engine, f).__get__(e))
    e.RESERVED = Engine.RESERVED
    e.hold_reserve()
    assert nim.max_calls == 48 and round((nim.deadline - now) / 60) == 35
    assert not e.reserve_ok(1)                                    # 33 minutes in: past the 32 left to everything else
    assert not e.late_ok(0.7)                                     # and past the old rule for late stages
    seen = []

    def stage(name, fn):
        seen.append((name, e.reserve_ok(1), e.late_ok(0.7), nim.max_calls, round((e.until - time.time()) / 60, 1)))
    e._stage, e.investigate, e.trace_claims = stage, None, None
    e.run_reserved()
    (n1, ok1, late1, calls1, left1), (n2, ok2, late2, calls2, left2) = seen
    assert (n1, n2) == ("trace", "investigate") and ok1 and late1 and ok2 and late2   # each may work inside its share
    assert calls1 == 60 and round((nim.deadline - now) / 60) == 43                   # the calls and time held back are released
    assert 2.5 <= left1 <= 2.8 and 7.5 <= left2 <= 8.0                                # tracing a capped share, investigations the rest
    assert e.until is None and e.hold is None


def test_a_day_counts_the_connections_confirmed_that_day():
    sys.path.insert(0, os.path.join(ROOT, "web"))
    import build
    old = {"id": "o", "topic": "x", "links": [{"id": "n", "relation": "supports", "second": {"checked": "2026-12-16"}},
                                              {"id": "n", "relation": "extends", "back": True, "second": {"checked": "2026-12-16"}},
                                              {"id": "p", "relation": "extends", "second": {"checked": "2026-12-15"}}]}
    new = {"id": "n", "topic": "x", "links": []}
    site = SimpleNamespace(items={"o": old, "n": new}, tmap={}, tvar=lambda t: "var(--t0)")
    h = build.Site.day_summary(site, [new], "2026-12-16")
    assert "<b>1</b> connection confirmed" in h                                     # an older discovery's link, confirmed today
    assert "<b>0</b> connections confirmed" in build.Site.day_summary(site, [new], "2026-12-14")


# ── software, models and datasets (GitHub, Hugging Face) ──────
README = """[![build](https://img.shields.io/badge/x.svg)](https://ci)
# Terrain Diffusion [[Paper]](https://arxiv.org/abs/2512.08309)
A learned successor to Perlin noise for infinite terrain. See the [project page](https://x.io).

## ⬇ Installation
```bash
pip install terrain-diffusion
```

## Results
On held-out DEMs the 90m model lowers FID from 41.2 to 17.8.

| Model | FID |
|---|---|
| ours | 17.8 |

## Citation
```bibtex
@article{x, doi={10.1145/3799902.3811080}}
```

## License
MIT
"""


def test_a_readme_is_read_without_install_steps_badges_code_or_licence():
    from engine import github as G
    t = G.readme_text(README)
    assert "Perlin noise" in t and "## Results" in t and "lowers FID from 41.2 to 17.8" in t
    assert "pip install" not in t and "shields.io" not in t and "MIT" not in t and "bibtex" not in t and "Installation" not in t
    assert "project page" in t and "https://x.io" not in t           # a link keeps its words, not its address
    assert G.paper_refs(README) == {"arxiv": ["2512.08309"], "doi": ["10.1145/3799902.3811080"]}
    assert G.repo_of("https://github.com/xandergos/terrain-diffusion") == "xandergos/terrain-diffusion"
    assert G.repo_of("https://github.com/orgs/acme") is None and G.repo_of("https://example.org/a/b") is None


def test_github_search_keeps_active_original_projects_and_reads_their_readme(monkeypatch):
    from engine import github as G
    asked = []

    def fake_get(path, params=None, accept=None, timeout=25):
        asked.append((path, params))
        repo = lambda name, **kw: {"full_name": f"lab/{name}", "html_url": f"https://github.com/lab/{name}", "name": name, "description": f"{name} tool",
                                   "owner": {"login": "lab", "type": "Organization"}, "stargazers_count": 50, "pushed_at": "2026-12-01T00:00:00Z",
                                   "created_at": "2025-01-02T00:00:00Z", "license": {"spdx_id": "MIT"}, "topics": ["terrain"], **kw}
        return SimpleNamespace(json=lambda: {"items": [repo("fork", fork=True), repo("awesome-terrain"), repo("seen"), repo("nodesc", description=None),
                                                       repo("good"), repo("good2"), repo("good3")]})
    monkeypatch.setattr(G, "_get", fake_get)
    monkeypatch.setattr(G, "fetch_readme", lambda full: README)
    monkeypatch.setattr(G, "_SEARCH_GAP", 0)
    got = G.search("terrain generation", 2, is_seen=lambda u: u.endswith("/seen"))
    q = asked[0][1]["q"]
    assert "fork:false" in q and "archived:false" in q and "stars:>=10" in q and "pushed:>=" in q
    assert [c["meta"]["github"] for c in got] == ["lab/good", "lab/good2"]
    c = got[0]
    assert c["source"] == "GitHub" and c["published"] == "2025-01-02" and c["meta"]["pushed"] == "2026-12-01"
    assert c["meta"]["papers"]["arxiv"] == ["2512.08309"] and c["meta"]["license"] == "MIT" and c["meta"]["owner_type"] == "Organization"
    assert c["_reading"].startswith("DESCRIPTION\ngood tool") and "lowers FID" in c["_reading"] and len(c["text"]) <= 2500


def test_makers_are_the_owner_then_human_contributors(monkeypatch):
    from engine import github as G
    cs = [{"login": "lab", "type": "User", "contributions": 90}, {"login": "dependabot[bot]", "type": "Bot", "contributions": 40},
          {"login": "ana", "type": "User", "contributions": 30}, {"login": "bo", "type": "User", "contributions": 9}, {"login": "cy", "type": "User", "contributions": 2}]
    monkeypatch.setattr(G, "_get", lambda path, params=None, **kw: SimpleNamespace(json=lambda: cs))
    m = G.makers({"github": "lab/tool", "owner": "lab", "owner_type": "Organization"}, n=2)
    assert [x["login"] for x in m] == ["lab", "ana", "bo"] and m[0]["role"] == "owner" and all(x["host"] == "github" for x in m)


def test_hugging_face_cards_lose_their_header_and_copies_of_other_models_are_left_out(monkeypatch):
    from engine import hf as H
    card = "---\nlicense: apache-2.0\ntags: [audio]\n---\n# Drum VAE\nA variational autoencoder for drum one-shots trained on 40k samples.\n\n## Evaluation\nIt reconstructs held-out hits with 0.12 spectral loss.\n\n## Citation\n@misc{x}"
    t = H.card_text(card)
    assert "license:" not in t and "variational autoencoder" in t and "0.12 spectral loss" in t and "@misc" not in t
    base = {"id": "lab/drum-vae", "likes": 30, "lastModified": "2026-11-01T00:00:00.000Z", "createdAt": "2026-03-01T00:00:00.000Z",
            "tags": ["audio", "license:apache-2.0", "arxiv:2603.01234", "pytorch"], "pipeline_tag": "audio-to-audio", "downloads": 900}
    assert H._keep(base, "model")
    assert not H._keep({**base, "id": "lab/drum-vae-GGUF"}, "model") and not H._keep({**base, "id": "TheBloke/drum-vae"}, "model")
    assert not H._keep({**base, "tags": ["base_model:quantized:lab/drum-vae"]}, "model") and not H._keep({**base, "private": True}, "model")
    m = H._meta(base, "model")
    assert m["license"] == "apache-2.0" and m["papers"] == {"arxiv": ["2603.01234"]} and m["topics"] == ["audio"]
    assert m["makers"] == [{"login": "lab", "type": None, "role": "owner", "host": "huggingface"}] and m["pushed"] == "2026-11-01"
    rows = {"model": [base, {**base, "id": "lab/old", "lastModified": "2023-01-01T00:00:00Z"}, {**base, "id": "lab/unloved", "likes": 1}],
            "dataset": [{**base, "id": "lab/drum-hits", "description": "40k drum one-shots, labelled by kit piece.", "likes": 4}]}
    monkeypatch.setattr(H, "_list", lambda kind, params: rows[kind])
    monkeypatch.setattr(H, "_card", lambda rid, kind: card)
    got = H.search("drum synthesis", 2, min_likes=5)
    assert [c["meta"]["hf"] for c in got] == ["lab/drum-vae", "lab/drum-hits"]
    assert got[0]["url"] == "https://huggingface.co/lab/drum-vae" and got[1]["url"] == "https://huggingface.co/datasets/lab/drum-hits"
    assert got[0]["meta"]["description"].startswith("A variational"), "a description is the card's first paragraph"
    assert H.queries("neural population coding") == ["neural population coding", "neural population", "population coding", "population"]
    assert H.queries("terrain generation") == ["terrain generation", "terrain"], "generic words are not searched alone"
    off = {"title": "lab/global_population_data", "_reading": "Population counts per country."}
    assert not H.on_topic("neural population coding", off) and H.on_topic("drum synthesis", {"title": "lab/drums", "_reading": "drum synthesis from noise"})
    assert not H.on_topic("drum synthesis", {"title": "lab/drums", "_reading": "drum hits"}), "two topic words asked for: both are needed"
    assert got[0]["source"] == "Hugging Face" and "MODEL CARD" in got[0]["_reading"] and "DATASET CARD" in got[1]["_reading"]
    assert H.repo_of("https://huggingface.co/datasets/lab/drum-hits") == ("lab/drum-hits", "dataset") and H.repo_of("https://huggingface.co/spaces/a/b") is None


def test_github_search_reads_readmes_and_falls_back_to_word_pairs(monkeypatch):
    from engine import github as G
    assert G.search_terms("cognitive map hippocampus") == ["cognitive map hippocampus", "cognitive map", "map hippocampus"]
    assert G.search_terms("digital elevation model usage") == ["digital elevation"], "vague words are not searched"
    assert G.about("ancient DNA migration", "gargammel: an ancient DNA simulator") and not G.about("ancient DNA migration", "migration-bench for java")
    asked = []

    def fake_get(path, params=None, accept=None, timeout=25):
        asked.append(params["q"])
        repo = lambda name, desc: {"full_name": f"lab/{name}", "html_url": f"https://github.com/lab/{name}", "name": name, "description": desc,
                                   "owner": {"login": "lab", "type": "User"}, "stargazers_count": 40, "pushed_at": "2026-12-01T00:00:00Z", "created_at": "2025-01-02T00:00:00Z"}
        if params["q"].startswith("cognitive map hippocampus "):
            return SimpleNamespace(json=lambda: {"items": []})
        return SimpleNamespace(json=lambda: {"items": [repo("arxiv-daily", "Automatically update arXiv papers every day"),
                                                       repo("grid-cells", "Grid and place cells: a cognitive map model"), repo("mapviz", "Map tiles")]})
    monkeypatch.setattr(G, "_get", fake_get)
    monkeypatch.setattr(G, "fetch_readme", lambda full: "# x\nA hippocampus model of the cognitive map." if full == "lab/grid-cells" else "# x\nA tile server.")
    monkeypatch.setattr(G, "_SEARCH_GAP", 0)
    got = G.search("cognitive map hippocampus", 2)
    assert all("in:name,description,topics,readme" in q for q in asked) and asked[1].startswith("cognitive map ")
    assert [c["meta"]["github"] for c in got] == ["lab/grid-cells"], "a paper list and an off-topic project are left out"
    assert got[0]["gh_query"] == "cognitive map"


def test_hugging_face_reads_cards_by_full_text_and_leaves_junk_out(monkeypatch):
    from engine import hf as H
    now = 1797000000000
    hits = [{"name": "lab/hyperscan-eeg", "type": "dataset", "tags": "eeg, neuroscience", "updatedAt": str(now), "formatted": {"fileContent": [{"text": "Hyperscanning EEG of pairs in joint action"}]}},
            {"name": "bad/eeg-NSFW-lora", "type": "dataset", "tags": "eeg", "updatedAt": str(now), "formatted": {"fileContent": [{"text": "hyperscanning eeg"}]}},
            {"name": "lab/old-eeg", "type": "dataset", "tags": "eeg", "updatedAt": "1500000000000", "formatted": {"fileContent": [{"text": "hyperscanning eeg"}]}},
            {"name": "lab/chat", "type": "dataset", "tags": "chat", "updatedAt": str(now), "formatted": {"fileContent": [{"text": "a joint venture"}]}}]
    calls = []

    def fake_get(path, params=None, timeout=25, bucket="api"):
        calls.append(path)
        if path == "/api/search/full-text":
            return SimpleNamespace(json=lambda: {"hits": hits})
        rid = path.split("/", 3)[3]
        return SimpleNamespace(json=lambda: {"id": rid, "likes": 2, "lastModified": "2026-12-01T00:00:00.000Z", "createdAt": "2026-10-01T00:00:00.000Z",
                                             "tags": ["eeg"], "description": "Hyperscanning EEG recordings of 40 pairs."})
    monkeypatch.setattr(H, "_get", fake_get)
    monkeypatch.setattr(H, "_list", lambda kind, params: [])
    monkeypatch.setattr(H, "_card", lambda rid, kind: "# EEG\n" + "Hyperscanning EEG recordings of 40 pairs during joint action, with markers. " * 6)
    monkeypatch.setattr(H.time, "sleep", lambda s: None)
    got = H.search("hyperscanning eeg joint action", 1, kinds=("dataset",))
    assert [c["meta"]["hf"] for c in got] == ["lab/hyperscan-eeg"] and got[0]["hf_query"] == "full text"
    assert "/api/datasets/bad/eeg-NSFW-lora" not in calls and "/api/datasets/lab/old-eeg" not in calls, "junk and stale hits are never fetched"
    assert not H._keep({"id": "x/Model-Uncensored-Abliterated", "tags": []}, "model") and not H._keep({"id": "x/y", "tags": ["not-for-all-audiences"]}, "dataset")
    # The Hub allows 50 full-text searches per 5 minutes without a key: a refusal rests that search, not the source,
    # for as long as the Hub says, and nothing is asked again while it rests.
    monkeypatch.undo()
    asked = []
    monkeypatch.setattr(H, "_rest", {"api": 0.0, "search": 0.0})
    monkeypatch.setattr(H._hf, "get", lambda url, params=None, timeout=25: asked.append(url) or SimpleNamespace(
        status_code=429, headers={"RateLimit": '"search";r=0;t=120'}))
    assert H.fulltext("hyperscanning eeg", "dataset", "2020-01-01") == [] and len(asked) == 1
    assert 100 < H._rest["search"] - H.time.time() <= 120 and H._rest["api"] == 0.0
    assert H.fulltext("hyperscanning eeg", "model", "2020-01-01") == [] and len(asked) == 1, "resting: not asked again"
    with pytest.raises(RuntimeError, match="resets in 300s"):
        monkeypatch.setattr(H._hf, "get", lambda url, params=None, timeout=25: SimpleNamespace(status_code=429, headers={}))
        H._list("model", {"search": "eeg"})
    with pytest.raises(RuntimeError, match="resting"):
        H.search("hyperscanning eeg joint action", 1, kinds=("model",))


def test_a_project_or_model_that_passed_triage_gets_a_slot_once_the_gate_forgets_broken_searches():
    e = SimpleNamespace(b={"build_slots": 2}, stats=defaultdict(int), BUILD=Engine.BUILD)
    papers = [{"title": f"paper {i}", "source": "arXiv", "triage": 9, "topic": "sound"} for i in range(4)]
    q = {"title": "evidence", "source": "OpenAlex", "triage": 9, "question": "q-1"}
    tool = {"title": "lab/tool", "source": "GitHub", "triage": 8, "topic": "sound"}
    tool2 = {"title": "lab/tool2", "source": "GitHub", "triage": 8, "topic": "latent"}
    model = {"title": "hub/model", "source": "Hugging Face", "triage": 7, "topic": "sound"}
    weak = {"title": "lab/weak", "source": "Hugging Face", "triage": 5, "topic": "mind"}
    picked = papers[:3] + [q]
    got = Engine.build_slot(e, picked, papers + [q, tool, tool2, weak, model], 7)
    assert picked[:4] == papers[:3] + [q], "no paper and no question's evidence loses its place"
    assert got == [tool, model] and picked[4:] == got, "the best first, then the other source before a second project"
    assert e.stats["build_slot"] == 2
    picked = papers[:2] + [tool]
    assert Engine.build_slot(e, picked, papers + [tool, tool2, model], 7) == [model], "a project picked on merit counts"
    e.b = {"build_slots": 1}
    picked = papers[:2]
    assert Engine.build_slot(e, picked, papers + [tool, model], 7) == [tool] and len(picked) == 3, "a light run reads one more"
    picked = papers[:2]
    assert Engine.build_slot(e, picked, papers + [weak], 7) == [] and picked == papers[:2], "only what passed triage"
    e.b = {"build_slots": 0}
    picked = papers[:4]
    assert Engine.build_slot(e, picked, papers + [tool], 7) == [] and picked == papers[:4]
    st = {"source_gate": {"latent|gh": [0, 3], "sound|hf": [0, 2], "sound|hn": [1, 4]}}
    g = SimpleNamespace(c=SimpleNamespace(state=st), GATE_RESETS=Engine.GATE_RESETS)
    Engine.forget_gate_misses(g)
    assert st["source_gate"] == {"sound|hn": [1, 4]} and st["source_gate_reset"] == 2
    st["source_gate"]["latent|gh"] = [0, 1]
    Engine.forget_gate_misses(g)
    assert st["source_gate"]["latent|gh"] == [0, 1], "only once"
    st = {"source_gate": {"latent|gh": [2, 3], "sound|hf": [1, 2]}, "source_gate_reset": 1}
    Engine.forget_gate_misses(SimpleNamespace(c=SimpleNamespace(state=st), GATE_RESETS=Engine.GATE_RESETS))
    assert st["source_gate"] == {"latent|gh": [2, 3]} and st["source_gate_reset"] == 2, "a rate limit's misses: Hugging Face only"
    # A search that failed (an outage, a rate limit) is neither a hit nor a miss.
    e = SimpleNamespace(b={"triage_threshold": 7}, GATED=Engine.GATED, stats=defaultdict(int), gate_failed={"sound|hf"},
                        gate_used={"sound|hf": True, "sound|gh": True, "latent|hf": True},
                        c=SimpleNamespace(state={"source_gate": {"sound|hf": [1.0, 1.0]}}))
    Engine.update_gate(e, [{"job": "gh", "topic": "sound", "triage": 8}, {"job": "hf", "topic": "latent", "triage": 3}])
    gate = e.c.state["source_gate"]
    assert gate["sound|hf"] == [1.0, 1.0] and gate["sound|gh"] == [1.0, 0.0] and gate["latent|hf"] == [0.0, 1.0]


def test_picks_a_run_had_no_time_to_read_wait_for_the_next_runs_triage():
    from engine.store import Corpus
    st = {}
    e = SimpleNamespace(b={"carry_over": 2}, FRESH=Engine.FRESH, c=SimpleNamespace(state=st, items={}))
    a = {"url": "https://github.com/lab/tool", "title": "lab/tool", "source": "GitHub", "job": "gh", "topic": "latent",
         "triage": 9, "triage_model": 9, "currency": 0, "_cur_applied": True, "cvec_raw": [0.1] * 4, "blend": 0.8, "taste_p": 0.3}
    b = {"url": "https://arxiv.org/abs/1", "title": "paper", "source": "arXiv", "job": "arxiv", "topic": "math", "triage": 8}
    c = {"url": "https://arxiv.org/abs/2", "title": "third", "source": "arXiv", "job": "arxiv", "topic": "math", "triage": 7}
    old = {"url": "https://arxiv.org/abs/3", "title": "twice", "source": "arXiv", "triage": 8, "carried": 2}
    Engine.carry_over(e, [old, a, b, c])
    assert [x["title"] for x in st["read_next"]] == ["lab/tool", "paper"], "up to carry_over of them, twice at most"
    kept = st["read_next"][0]
    assert set(kept) == {"url", "title", "source", "job", "topic"}, "scored afresh next run; no vectors kept"
    json.dumps(st)
    e.c.items = {Corpus.item_id(b["url"]): {}}
    got = Engine.carried_picks(e, {"https://example.org/new"})
    assert [x["title"] for x in got] == ["lab/tool"] and got[0]["carried"] == 1 and "read_next" not in st, "not what is now in the library"
    Engine.carry_over(e, [a])
    assert Engine.carried_picks(e, {a["url"]}) == [], "a pick this run's searches found again is not offered twice"
    g = SimpleNamespace(b={"triage_threshold": 7}, GATED=Engine.GATED, stats=defaultdict(int), gate_failed=set(),
                        gate_used={"latent|gh": True}, c=SimpleNamespace(state={}))
    Engine.update_gate(g, [{**a, "carried": 1}])
    assert g.c.state["source_gate"]["latent|gh"] == [0.0, 1.0], "a carried pick says nothing about this run's search"


def test_projects_and_models_are_ranked_at_the_median_taste_until_the_library_holds_enough():
    e = SimpleNamespace(b={}, BUILD=Engine.BUILD, c=SimpleNamespace(items={"a": {"source": "arXiv"}, "b": {"source": "GitHub"}}))
    good = [{"source": "arXiv"}, {"source": "GitHub"}, {"source": "OpenAlex"}, {"source": "Hugging Face"}, {"source": "arXiv"}]
    p = [0.9, 0.1, 0.5, 0.2, 0.7]
    assert Engine.build_taste(e, good, p) == [0.9, 0.7, 0.5, 0.7, 0.7], "the taste learned on papers does not hold them back"
    assert p == [0.9, 0.1, 0.5, 0.2, 0.7], "the learned scores are kept as they are"
    e.b = {"build_taste_until": 1}
    assert Engine.build_taste(e, good, p) == p, "once the library holds enough, the learned taste ranks them too"


def test_a_project_still_being_worked_on_earns_back_its_age():
    from datetime import date
    old = {"published": "2023-01-01", "triage": 7, "meta": {"github": "a/b", "pushed": "2023-02-01"}}
    live = {"published": "2023-01-01", "triage": 7, "meta": {"github": "a/b", "pushed": "2026-12-01"}}
    d = date(2026, 12, 18)
    assert CUR.currency(live, today=d)[0] > CUR.currency(old, today=d)[0]
    assert CUR.currency(live, today=d)[0] <= 0.0     # activity earns points back, never more than age took


def test_makers_of_valued_work_are_watched_on_github_and_hugging_face():
    from functools import partial
    items = {"p1": {"id": "p1", "topic": "sound", "date": "2026-12-01", "biblio": {"github": "lab/tool", "makers": [
                 {"login": "lab", "host": "github", "role": "owner"}, {"login": "ana", "host": "github", "role": "contributor"}]}},
             "p2": {"id": "p2", "topic": "latent", "date": "2026-12-02", "biblio": {"hf": "hub/model", "makers": [{"login": "hub", "host": "huggingface", "role": "owner"}]}},
             "p3": {"id": "p3", "topic": "sound", "date": "2026-12-03", "biblio": {"github": "zed/x", "makers": [{"login": "zed", "host": "github"}]}}}
    e = SimpleNamespace(c=SimpleNamespace(items=items, is_seen=lambda u: False), known_values=lambda: {"p1": 2.0, "p2": 1.0, "p3": 0.0},
                        maker_key=Engine.maker_key, mode="full", mock=True, topics={"sound": {}, "latent": {}}, stats=defaultdict(int), b={},
                        cfg={"sources": {"github": {"enabled": True, "watch": 3}, "huggingface": {"enabled": True, "watch": 3}}})
    e.maker_watch_list = partial(Engine.maker_watch_list, e)
    e._mock_maker_watch = partial(Engine._mock_maker_watch, e)
    who = e.maker_watch_list()
    assert set(who) == {"g-lab", "g-ana", "h-hub"}, "only makers of valued work are watched, keyed by host"
    got = Engine.watch_makers(e)
    assert {c["job"] for c in got} == {"ghwatch", "hfwatch"} and {c["watched"] for c in got} <= {"g-lab", "g-ana", "h-hub"}
    assert all(c["topic"] in e.topics for c in got)
    e.mode = "light"
    assert Engine.watch_makers(e) == [], "light runs do not watch"


def test_maker_profiles_come_from_each_host(monkeypatch):
    from engine import github as G, hf as H, people as PE
    monkeypatch.setattr(G, "profile", lambda l: {"login": l, "repos": 3, "host": "github", "checked": "2026-12-18"})
    monkeypatch.setattr(H, "profile", lambda l: {"login": l, "models": 2, "host": "huggingface", "checked": "2026-12-18"})
    monkeypatch.setattr(PE.time, "sleep", lambda s: None)
    items = [{"date": "2026-12-01", "biblio": {"makers": [{"login": "Lab", "host": "github"}, {"login": "lab", "host": "huggingface"}]}}]
    store = {}
    assert PE.refresh_makers(items, store) == (2, 2)
    assert store["g-lab"]["repos"] == 3 and store["h-lab"]["models"] == 2, "the same login on two hosts is two people"
    assert PE.refresh_makers(items, store) == (0, 0), "fresh profiles are not asked again"


def test_papers_and_their_code_link_both_ways():
    sys.path.insert(0, os.path.join(ROOT, "web"))
    import build
    items = {"pa": {"id": "pa", "title": "Terrain diffusion paper", "url": "https://arxiv.org/abs/2512.08309", "biblio": {"arxiv_id": "2512.08309"},
                    "abstract": "Code: https://github.com/xandergos/terrain-diffusion and weights at https://huggingface.co/lab/terrain-90m."},
             "gh": {"id": "gh", "title": "xandergos/terrain-diffusion", "biblio": {"github": "xandergos/terrain-diffusion", "papers": {"arxiv": ["2512.08309"]}}},
             "hf": {"id": "hf", "title": "lab/terrain-90m", "biblio": {"hf": "lab/terrain-90m", "papers": {"arxiv": ["2512.08309", "2401.00001"]}}}}
    s = SimpleNamespace(items=items, url=lambda it: f"/d/{it['id']}/", CODE_RE=build.Site.CODE_RE, HF_RE=build.Site.HF_RE)
    s.code_index = lambda: build.Site.code_index(s)
    paper = " ".join(build.Site.code_paper_bits(s, items["pa"]))
    assert 'href="/d/gh/"' in paper and 'href="/d/hf/"' in paper and paper.startswith("<span>Code:")
    code = " ".join(build.Site.code_paper_bits(s, items["hf"]))
    assert 'href="/d/pa/"' in code and "arxiv.org/abs/2401.00001" in code and code.startswith("<span>Paper:")


def test_domains_are_refiled_once_by_the_works_own_metadata_and_can_be_undone():
    topics = {t["id"]: t for t in CFG["topics"]}
    assert len({t.get("color") for t in CFG["topics"]}) == len(CFG["topics"]), "every domain has its own colour slot"
    assert all(v in topics and k not in topics for k, v in (CFG.get("topics_merged") or {}).items())
    it = lambda i, topic, title, **kw: {"id": i, "topic": topic, "title": title, "concepts": kw.pop("concepts", []), **kw}
    items = {
        "a": it("a", "terrain", "Avalanche risk from snowpack models"),
        "b": it("b", "reality", "Logical qubits below threshold with surface codes"),
        "c": it("c", "reality", "Black hole entropy and the quantum vacuum"),                      # foundations stay put
        "d": it("d", "latent", "Grid cells in rodents", authority={"field": "Neuroscience"}),
        "e": it("e", "math", "Scaling laws for transformers", biblio={"primary_category": "cs.LG"}, authority={"subfield": "Artificial Intelligence"}),
        "f": it("f", "math", "Scaling laws for transformers", biblio={"primary_category": "cs.LG"}),  # one source alone is not enough
        "g": it("g", "wonder", "Qubits in a teacup"),                                               # the wildcard is never emptied
    }
    qs = [_q("q1", "Where do glaciers go?", topic="terrain", bridges=["terrain", "earth", "cosmos"])]
    touched = []
    st = {}
    e = SimpleNamespace(c=SimpleNamespace(items=items, questions=qs, state=st, touch=touched.append), cfg=CFG, topics=topics,
                        stats=defaultdict(int), DOMAIN_RULES=Engine.DOMAIN_RULES, refile_rule=Engine.refile_rule,
                        refile_back=Engine.refile_back)
    Engine.migrate_domains(e)
    assert [items[k]["topic"] for k in "abcdefg"] == ["earth", "quantum", "reality", "mind", "latent", "math", "wonder"]
    assert items["a"]["refiled"] == [{"from": "terrain", "to": "earth", "why": "its domain was merged", "date": items["a"]["refiled"][0]["date"]}]
    assert "refiled" not in items["c"] and sorted(touched) == ["a", "b", "d", "e"]
    assert qs[0]["topic"] == "earth" and qs[0]["bridges"] == ["earth", "cosmos"]
    assert st["migrated_domains"] == Engine.DOMAIN_RULES and e.stats["refiled"] == 4
    assert st["domain_moves"][Engine.DOMAIN_RULES]["terrain→earth"] == 1
    Engine.migrate_domains(e)                                  # once per version of the rules
    assert len(touched) == 4 and len(items["a"]["refiled"]) == 1
    for x in items.values():                                   # undo: every move says where it came from
        for r in reversed(x.get("refiled", [])):
            x["topic"] = r["from"]
    assert [items[k]["topic"] for k in "abcdefg"] == ["terrain", "reality", "reality", "latent", "math", "math", "wonder"]


def test_a_later_version_of_the_domain_rules_takes_back_a_move_it_no_longer_makes():
    topics = {t["id"]: t for t in CFG["topics"]}
    by_rule = [{"from": "reality", "to": "quantum", "why": Engine.WHY_QUANTUM, "date": "2026-12-19"}]
    it = lambda i, title, concepts, **kw: {"id": i, "topic": "quantum", "title": title, "concepts": concepts, **kw}
    items = {
        "lhc": it("lhc", "First observation of quantum entanglement in top quark pairs at the LHC",
                  ["quantum entanglement", "top quark", "quantum information"], refiled=list(by_rule)),
        "qubit": it("qubit", "Decoherence sources in room-temperature qubits", [], refiled=list(by_rule)),
        "sim": it("sim", "Quantum simulation of quark confinement on a trapped-ion processor", ["quarks"], refiled=list(by_rule)),
        "read": it("read", "Spin correlations of top quarks at the LHC", ["quantum information"]),  # filed by reading: left alone
        "new": dict(it("new", "Bell inequality violation in top quark pairs", ["quantum information", "top quark"]), topic="reality"),
    }
    st, touched = {"migrated_domains": "2026-12-20"}, []
    e = SimpleNamespace(c=SimpleNamespace(items=items, questions=[], state=st, touch=touched.append), cfg=CFG, topics=topics,
                        stats=defaultdict(int), DOMAIN_RULES=Engine.DOMAIN_RULES, refile_rule=Engine.refile_rule,
                        refile_back=Engine.refile_back)
    Engine.migrate_domains(e)
    assert [items[k]["topic"] for k in ("lhc", "qubit", "sim", "read", "new")] == ["reality", "quantum", "quantum", "quantum", "reality"]
    back = items["lhc"]["refiled"][-1]
    assert (back["from"], back["to"]) == ("quantum", "reality") and back["why"].startswith("taken back: a measurement in particle physics")
    assert touched == ["lhc"] and st["domain_moves"][Engine.DOMAIN_RULES] == {"quantum→reality": 1}
    st["migrated_domains"] = "a later version"                 # a take-back is never taken back, nor moved in again
    Engine.migrate_domains(e)
    assert items["lhc"]["topic"] == "reality" and len(items["lhc"]["refiled"]) == 2 and touched == ["lhc"]


def test_embedding_never_switches_model_mid_run_and_reading_waits_instead():
    n, seen = _nim(), []
    first = n.models["embed"] = CFG["models"]["embed"][0]
    n.available = list(CFG["models"]["embed"])

    class R:
        headers, status_code = {}, 400
        text = '{"status":400,"detail":"Function id \'x\': DEGRADED function cannot be invoked for account \'AcCt1234\'"}'

    n.s.post = lambda url, json, timeout: seen.append(json["model"]) or R()
    with pytest.raises(EmbeddingDown) as err:
        n.embed(["a text"])
    assert n.models["embed"] == first and seen == [first], "another model's vectors could not be compared with the stored ones"
    assert first in n.health and "AcCt1234" not in n.health[first]["reason"] and "AcCt1234" not in str(err.value.__cause__)
    with pytest.raises(EmbeddingDown):
        n.embed(["another text"])                              # no second request this run
    assert seen == [first] and NIM.model_failed(err.value)

    carried = []
    def down(cands):
        raise EmbeddingDown("NIM embed: down")
    e = SimpleNamespace(prefilter=down, stats=defaultdict(int), carry_over=carried.extend, b={"read_without_embeddings": False})
    cands = [{"url": "https://example.org/a"}, {"url": "https://example.org/b", "carried": 1}]
    assert Engine.triage(e, cands) == [] and e.stats["read_waited"] == 2
    assert carried == [cands[1]], "with reading without embeddings turned off, a pick carried from the last run keeps waiting"


def test_duplicates_are_caught_by_arxiv_id_doi_and_title_when_there_are_no_embeddings():
    k = Engine.ident_keys
    assert k("A Study of Quantum Error Correction Codes", "https://arxiv.org/abs/2512.01234v2", {}) >= {"ax:2512.01234"}
    assert k("x", "https://example.org", {"doi": "https://doi.org/10.1/AbC"}) == {"doi:10.1/abc"}
    assert k("Attention Is All", "https://example.org", {}) == set(), "a title under four words never matches on its own"
    items = {"a": {"title": "Neural Scaling Laws for Sparse Mixtures", "url": "https://arxiv.org/abs/2511.00001v1", "biblio": {}},
             "b": {"title": "Ein Titel", "original_title": "The Physics of Singing Sand Dunes Explained", "url": "https://x.org/1",
                   "biblio": {"doi": "10.5/dune"}}}
    seen = []
    e = SimpleNamespace(c=SimpleNamespace(items=items, mark_seen=seen.append), stats=defaultdict(int), ident_keys=Engine.ident_keys)
    cands = [{"url": "https://arxiv.org/abs/2511.00001v3", "title": "A new version", "meta": {}},              # same arXiv id
             {"url": "https://journal.org/x", "title": "the physics of singing sand-dunes, explained", "meta": {}},  # same title
             {"url": "https://doi.org/10.5/DUNE", "title": "Different words entirely here", "meta": {"doi": "10.5/dune"}},
             {"url": "https://example.org/new", "title": "Coral Reefs Recover After Heat Waves", "meta": {}},
             {"url": "https://other.org/new", "title": "Coral reefs recover after heat waves!", "meta": {}}]         # twice in a run
    kept = Engine.prefilter_plain(e, cands)
    assert [x["url"] for x in kept] == ["https://example.org/new"]
    assert e.stats["dup_corpus"] == 3 and e.stats["dup_batch"] == 1 and len(seen) == 4


def _down_nim(cfg):
    from engine.nim import MockNIM

    class Down(MockNIM):
        def embed(self, texts, input_type="passage"):
            if not texts:
                return []
            self._gave_up = getattr(self, "_gave_up", set()) | {"embed"}
            raise EmbeddingDown("NIM embed: the embedding model is unavailable this run")
    nim = Down(cfg)
    nim.resolve_models()
    return nim


def test_discoveries_are_read_while_embeddings_are_down_and_linked_once_they_are_back(tmp_path, monkeypatch):
    """19-21 Dec 2026: the embedding model was refused for two days and 15 runs added nothing. Reading now goes on: what
    is read is saved without a vector, and the next run with embeddings gives it one, its novelty, its questions and links."""
    from engine import run as R
    from engine.nim import MockNIM
    from engine.recovery import has_note
    from engine.store import Corpus
    data = tmp_path / "data"
    shutil.copytree(os.path.join(ROOT, "data"), data)
    before = {p.stem for p in (data / "items").glob("*.json")}
    # A live snapshot may hold both completed notes awaiting vectors and historical
    # records awaiting an actual source read. Embedding a title-only record just
    # to clear vec_wait would bypass research recovery.
    earlier = {p.stem: json.loads(p.read_text()) for p in (data / "items").glob("*.json")}
    earlier = {iid: it for iid, it in earlier.items() if it.get("vec_wait")}
    incomplete = {iid for iid, it in earlier.items() if not has_note(it)}
    monkeypatch.chdir(ROOT)

    def cfg():
        c = R.load_cfg()
        c["budget"].update((c.get("modes") or {}).get("light") or {})
        return c
    c1 = cfg()
    R.Engine(c1, Corpus(str(data)), _down_nim(c1), mock=True, mode="light").run()
    last = json.loads((data / "state.json").read_text())["history"][-1]
    new = {p.stem for p in (data / "items").glob("*.json")} - before
    assert new and last["added"] == len(new), last
    assert last.get("read_unembedded") and last.get("vec_waiting") == len(new) and not last.get("crashed"), last
    waiting = [json.loads((data / "items" / f"{i}.json").read_text()) for i in new]
    assert all(it.get("vec_wait") and not it.get("vec") and it.get("summary") for it in waiting)

    # A recovered historical note becomes eligible once the read succeeds;
    # source-less records must remain queued and unembedded instead.
    after_outage = Corpus(str(data))
    eligible = {iid for iid in earlier if has_note(after_outage.items[iid])}
    deferred = incomplete - eligible
    for iid in deferred:
        assert iid in after_outage.recovery
        assert after_outage.items[iid].get("vec_wait")
        if not earlier[iid].get("vec"):
            assert not after_outage.items[iid].get("vec")
    c2 = cfg()
    nim = MockNIM(c2)
    nim.resolve_models()
    R.Engine(c2, Corpus(str(data)), nim, mock=True, mode="light").run()
    last = json.loads((data / "state.json").read_text())["history"][-1]
    pending = new | eligible
    # Assert persisted recovery, not the history counter (which can omit items
    # migrated by other stages). Each cycle must make progress within its budget.
    remaining = set(pending)
    for _ in range(len(pending)):
        after = {i for i in remaining
                 if json.loads((data / "items" / f"{i}.json").read_text()).get("vec_wait")}
        assert after < remaining, (last, sorted(after))
        remaining = after
        if not remaining:
            break
        c2 = cfg()
        nim = MockNIM(c2)
        nim.resolve_models()
        R.Engine(c2, Corpus(str(data)), nim, mock=True, mode="light").run()
        last = json.loads((data / "state.json").read_text())["history"][-1]
    assert not remaining, (last, sorted(remaining))
    back = [json.loads((data / "items" / f"{i}.json").read_text()) for i in pending]
    assert all(it.get("vec") and it.get("embed_model") == nim.models["embed"] and "vec_wait" not in it and it.get("novelty") is not None
               for it in back)
    assert any(it.get("linked") for it in back), "the waiting discoveries are put to the linking model once they have vectors"
    final = Corpus(str(data))
    for iid in deferred:
        it = final.items[iid]
        if not has_note(it):
            assert iid in final.recovery and it.get("vec_wait"), "unread records remain visible in recovery"
            if not earlier[iid].get("vec"):
                assert not it.get("vec"), "a title-only record must not receive a research embedding"
        else:
            assert it.get("vec_wait") or it.get("vec"), "a newly recovered note retains its embedding lifecycle"


def test_while_no_embedding_model_answers_the_word_index_proposes_links_and_places_discoveries(tmp_path, monkeypatch):
    """From 19 Dec 2026 no embedding model NVIDIA lists answered this key. Discoveries read then are linked anyway: the
    word index proposes the pairs, the chat models judge them as usual, and each is placed beside what it is linked to."""
    from engine import run as R
    from engine.store import Corpus
    data = tmp_path / "data"
    shutil.copytree(os.path.join(ROOT, "data"), data)
    before = {p.stem for p in (data / "items").glob("*.json")}
    monkeypatch.chdir(ROOT)
    c = R.load_cfg()
    c["budget"].update((c.get("modes") or {}).get("light") or {})
    nim = _down_nim(c)
    nim.models["embed"] = c["models"]["embed"][0]  # the corpus's own model, as on the live engine
    eng = R.Engine(c, Corpus(str(data)), nim, mock=True, mode="light")
    backlog = len(eng.word_queue())
    eng.run()
    st = json.loads((data / "state.json").read_text())
    new = {p.stem for p in (data / "items").glob("*.json")} - before
    assert new and not st["history"][-1].get("crashed"), st["history"][-1]
    its = {p.stem: json.loads(p.read_text()) for p in (data / "items").glob("*.json")}
    worded = {i for i, it in its.items() if it.get("linked_words")}
    assert new & worded, "what is read during the outage is put to the linking model the same run"
    assert len(worded) > len(new & worded) or not backlog, "the backlog from earlier runs is worked through too"
    assert not any(it.get("vec") for i, it in its.items() if i in new), "no vector from any other model is mixed in"
    asked = [x for x in st.get("link_log") or [] if len(x) >= 5 and str(x[4]).startswith("words")]
    assert asked and {x[2] for x in asked} <= set(its), "word-proposed pairs are logged apart"
    assert st["word_floor"]["value"] > 0 and st["word_floor"]["q"] == c["linking"]["word_quantile"]
    for x in asked:  # each word-proposed pair is one the model was shown, never a pair already linked
        assert x[3] in its
    # Placed beside confirmed links or shared words; named as placed so; the map's fidelity is measured on vectors alone.
    atlas = json.loads((data / "learn" / "atlas.json").read_text())
    approx = atlas.get("approx") or {}
    assert new & set(approx) and set(approx.values()) <= {"links", "words"}
    assert all(i in atlas["pos"] for i in approx) and not any(its[i].get("vec") for i in approx if i in its)
    an = json.loads((data / "analysis.json").read_text())
    placed = set(an.get("approx") or {})
    assert new & placed and all(an["item_cluster"].get(i) for i in placed)
    assert sum(cl.get("approx", 0) for cl in an["clusters"]) == len(placed)
    assert sum(cl["size"] for cl in an["clusters"]) == an["n"] + len(placed)


def test_one_health_entry_when_every_embedding_model_is_down():
    from engine import health
    down = {"down_since": "2026-12-19T01:00:00+00:00", "reason": "NIM 400: DEGRADED function cannot be invoked"}
    run = {"at": "2027-01-01T04:00:00+00:00", "added": 3, "embed_list": ["e/one", "e/two"],
           "retired": {"e/one": down, "e/two": {**down, "down_since": "2026-12-20T00:00:00+00:00"}, "c/chat": down},
           "skipped": {"policy": "EmbeddingDown: NIM embed: e/one is unavailable this run", "thesis": "ValueError: bad reply"}}
    got = {p["key"]: p for p in health.check([run] * 4)}
    assert "embed-down" in got and "2026-12-19" in got["embed-down"]["title"]
    assert not any(k in got for k in ("retired:e/one", "retired:e/two", "skip:policy")), sorted(got)
    assert "retired:c/chat" in got and "skip:thesis" in got, "other problems are still reported one by one"
    one_up = {**run, "retired": {"e/one": down, "c/chat": down}}
    got = {p["key"] for p in health.check([one_up] * 4)}
    assert "embed-down" not in got and "retired:e/one" in got and "skip:policy" in got


def test_analysis_is_kept_while_the_embedding_model_covers_fewer_discoveries(tmp_path):
    from engine.util import vec_encode
    path = tmp_path / "analysis.json"
    path.write_text(json.dumps({"model": "m", "n": 3, "clusters": [{"id": 0}]}))
    items = {f"i{k}": {"id": f"i{k}", "added": str(k), "vec": vec_encode([1.0, float(k)]), "embed_model": "m", "topic": "math",
                       "title": f"t{k}", "concepts": [], "links": []} for k in range(3)}
    corpus = SimpleNamespace(items=items)
    a = analyze.analyse(corpus, "another-model", str(path))   # an outage, or a migration still under way
    assert a.get("kept") and json.loads(path.read_text()) == {"model": "m", "n": 3, "clusters": [{"id": 0}]}
    path.write_text(json.dumps({"model": "another-model", "n": 0}))   # what an outage wrote before this fix
    a = analyze.analyse(corpus, "m", str(path))
    assert not a.get("kept") and json.loads(path.read_text())["n"] == 3, "the next good run rebuilds it"


def test_account_ids_are_scrubbed_from_errors_records_and_saved_logs(tmp_path):
    msg = 'NIM 404: {"status":404,"detail":"Function \'f\': Not found for account \'AcCt1234xyz\'"}'
    assert "AcCt1234" not in runlog.scrub(msg) and "account '•••'" in runlog.scrub(msg)
    assert "AcCt1234" not in runlog.scrub("reason: … for account 'AcCt1234")   # cut short before the closing quote
    assert "AcCt1234" not in runlog.scrub('{"account_id": "AcCt1234xyz"}')
    assert "AcCt1234" not in json.dumps(runlog.scrub_tree({"history": [{"crashed": msg, "n": 3}]}))
    (tmp_path / "runlog.json").write_text(json.dumps([{"at": "earlier", "lines": [[0.0, msg]]}]))
    runlog.save(str(tmp_path), "now", SimpleNamespace(lines=[(0.0, "done")]))
    saved = (tmp_path / "runlog.json").read_text()
    assert "AcCt1234" not in saved and json.loads(saved)[-1]["at"] == "now", "earlier runs' lines are cleaned too"


def test_meta_keeps_the_names_of_domains_that_left(tmp_path):
    from engine.store import Corpus
    c = Corpus(str(tmp_path))
    old = dict(CFG, topics=[{"id": "terrain", "name": "Terrain, snow & climate models"}] + CFG["topics"])
    c.write_meta(old)
    c.write_meta(CFG)
    c.write_meta(CFG)                                          # still kept after it is gone from the previous meta too
    meta = json.load(open(tmp_path / "meta.json"))
    assert meta["topics_former"] == {"terrain": "Terrain, snow & climate models"}
    assert [t["color"] for t in meta["topics"]] == list(range(len(CFG["topics"]))), "list position is the colour slot"
    assert meta["topics_merged"] == {"terrain": "earth"}


def test_claims_behind_answers_are_traced_before_newer_discoveries():
    items = {i: {"id": i, "title": i, "added": d, "read_depth": "abstract", "abstract": f"The {i} result is large.", "key_claims": ["c1"]}
             for i, d in (("new", "2026-12-19"), ("mid", "2026-12-10"), ("old", "2026-12-01"))}
    seen = []

    class FakeNIM:
        models = {"understand": "nvidia/x"}

        def chat(self, role, task, system, user, **kw):
            seen.append(kw["meta"]["text"])
            return {"support": [kw["meta"]["text"]]}

    qs = [_q("q1", "Why?", evidence=["mid", "old"], answer={"cited": ["old"], "text": "x"})]
    e = SimpleNamespace(nim=FakeNIM(), c=SimpleNamespace(items=items, questions=qs, touch=lambda i: None), cfg={"claim_check": {"trace_per_run": 2}},
                        b={}, t0=time.time(), mock=True, reserve_ok=lambda n: True, stats=defaultdict(int))
    e.late_ok = lambda frac: Engine.late_ok(e, frac)
    e._source_text = lambda it, summary=True: Engine._source_text(e, it, summary)
    Engine.trace_claims(e)
    assert [x.split()[1] for x in seen] == ["old", "mid"], "what an answer cites, then other evidence, before what is merely newest"
    assert "claim_support" not in items["new"] and e.stats["trace_evidence_first"] == 2


def test_other_value_weightings_are_measured_beside_production_and_never_used(tmp_path):
    from engine.store import Corpus
    from engine import learn
    c = Corpus(str(tmp_path))
    old = "2026-11-01T00:00:00+00:00"
    traced = {"against": "abstract", "items": [{"found": True, "quote": "a"}, {"found": True, "quote": "b"}]}
    c.items = {
        "a": {"id": "a", "topic": "sound", "added": old, "novelty": 0.1, "key_claims": ["x", "y"], "claim_support": traced},
        "b": {"id": "b", "topic": "sound", "added": old, "novelty": 0.9, "key_claims": ["x", "y"], "biblio": {"stars": 5000}},   # unchecked, novel, popular
        "c": {"id": "c", "topic": "math", "added": old, "novelty": 0.9, "key_claims": ["x"], "biblio": {"stars": 5000},
              "claim_support": {"against": "abstract", "items": [{"found": False, "quote": "made up"}]}},                       # its quote is not in the source
    }
    c.questions = [{"id": "q", "status": "open", "evidence": ["a", "b"], "answer": {"cited": ["a"]}}]
    cfg = {**CFG, "learning": {**CFG["learning"], "shadow_quality": {**CFG["learning"]["shadow_quality"], "gate": {"min_verified": 0.5, "cap": 0.15}}}}
    L = learn.Learner(cfg, c)
    vals = L.compute_values()
    cmp_ = L.compare
    assert cmp_["acts_on"] == "production" and cmp_["n"] == 3
    assert vals == L.values and cmp_["production"]["weights"] == CFG["learning"]["reward_weights"], "production values are what the engine uses"
    assert cmp_["previous"]["weights"] == CFG["learning"]["reward_weights_previous"] and "spearman" in cmp_["previous"]
    assert learn.Learner.verified(c.items["a"]) == 1.0 and learn.Learner.verified(c.items["b"]) == 0.0 and learn.Learner.verified(c.items["c"]) == 0.0
    sq = cmp_["shadow_quality"]
    assert sq["gated"] == 2 and sq["verified_share"] == round(1 / 3, 3), "novelty and uptake cannot lift unchecked or failed claims past the cap"
    L.save()
    assert json.load(open(tmp_path / "learn" / "values_compare.json"))["n"] == 3


def _served(site):
    """Every address a built site answers, with its bytes: plain files, packed pages and joined downloads."""
    out = {}
    for f in site.rglob("*"):
        rel = f.relative_to(site).as_posix()
        if f.is_file() and not rel.startswith(("_pack/", "_parts/")):
            out["/" + rel] = f.read_bytes()
    if (site / "_pack" / "index.json").exists():
        out.update((a, PACK.body(e)) for a, e in PACK.entries(str(site)))
    if (site / "_parts" / "index.json").exists():
        out.update((a, PACK.joined(str(site), a)) for a in json.loads((site / "_parts" / "index.json").read_text())["files"])
    return out


def test_share_cards_drawn_in_parallel_are_the_same_files(tmp_path, capsys):
    """Cards drawn across processes are byte for byte the cards drawn one at a time, and each is a 1200x630 PNG."""
    sys.path.insert(0, os.path.join(ROOT, "web"))
    import share
    if not share.available():
        pytest.skip("Pillow is not installed")
    items = [{"id": f"i{n:02d}", "slug": f"item-{n}", "topic": ["cosmos", "mind", "life"][n % 3], "title": f"Discovery number {n} about something",
              "date": f"2026-12-{n % 28 + 1:02d}", "summary": "not drawn", "vec": [0.1] * 8} for n in range(12)]
    jobs = [(it, "Topic", "A. Author, B. Author", 2026) for it in items]
    one, two = tmp_path / "one", tmp_path / "two"
    a = share.draw_items({"title": "Discover"}, items, ["cosmos", "mind", "life"], str(one), jobs, workers=1)
    b = share.draw_items({"title": "Discover"}, items, ["cosmos", "mind", "life"], str(two), jobs, workers=2, min_parallel=0)
    assert "parallel failed" not in capsys.readouterr().out, "the cards were not drawn in parallel"
    assert a == b == {it["id"]: f"/og/d/{it['slug']}.png" for it in items}
    for it in items:
        f = f"og/d/{it['slug']}.png"
        assert (one / f).read_bytes() == (two / f).read_bytes()
        with share.Image.open(one / f) as im:
            assert im.size == (1200, 630) and im.format == "PNG"


def test_split_downloads_join_to_the_same_bytes_and_headers(tmp_path):
    """A large download under /data/ or /api/ is stored as parts and removed; joined, the parts are the file byte for
    byte; it keeps its headers (_headers included) and an ETag of its whole body; small files, unknown file types and
    files elsewhere stay as they are; splitting twice gives the same parts; through the real Worker each split file
    answers whole (when node is available); and the limit check names a file Cloudflare would refuse."""
    site = tmp_path / "site"
    rnd = random.Random(7)
    blob = rnd.randbytes
    files = {"data/corpus.json": b'{"items":"' + blob(3_500_000).hex().encode()[:3_500_000] + b'"}',
             "api/v1/graph.jsonld": "é".encode() + blob(2_300_000)}
    keep = {"data/small.json": b"{}", "data/blob.xyz": blob(2_200_000), "assets/big.js": blob(2_200_000),
            "people/index.html": b"<!doctype html>people", "people/ada-l/index.html": b"<!doctype html>Ada"}
    for rel, data in {**files, **keep}.items():
        (site / rel).parent.mkdir(parents=True, exist_ok=True)
        (site / rel).write_bytes(data)
    shutil.copy(os.path.join(ROOT, "web", "_headers"), site / "_headers")
    PACK.pack(str(site), ["people/ada-l/index.html"], "discover.the-daily.studio")
    done = PACK.split(str(site), "discover.the-daily.studio", part=1024 * 1024)
    assert sorted(a for a, _, _ in done) == ["/api/v1/graph.jsonld", "/data/corpus.json"]
    assert dict((a, k) for a, _, k in done) == {"/data/corpus.json": 4, "/api/v1/graph.jsonld": 3}
    assert not any((site / r).exists() for r in files) and all((site / r).exists() for r in keep if r != "people/ada-l/index.html")
    m = json.loads((site / "_parts" / "index.json").read_text())["files"]
    for rel, data in files.items():
        f = m["/" + rel]
        assert PACK.joined(str(site), "/" + rel) == data and f["size"] == len(data) == sum(n for _, n in f["parts"])
        assert f["etag"] == hashlib.md5(data).hexdigest() and all(n <= 1024 * 1024 for _, n in f["parts"])
        h = {k.lower(): v for k, v in f["headers"]}
        assert h["access-control-allow-origin"] == "*" and h["cache-control"] == PACK.CACHE and "strict-transport-security" in h
    assert {k.lower(): v for k, v in m["/api/v1/graph.jsonld"]["headers"]}["content-type"] == "application/ld+json; charset=utf-8"
    assert {k.lower(): v for k, v in m["/data/corpus.json"]["headers"]}["content-type"] == "application/json"
    first = {str(f.relative_to(site)): f.read_bytes() for f in (site / "_parts").rglob("*") if f.is_file()}
    if shutil.which("node"):
        chk = subprocess.run(["node", "tests/serve.js", "--check", str(site)], cwd=ROOT, capture_output=True, text=True, timeout=120)
        assert chk.returncode == 0 and "2 split downloads answer whole" in chk.stdout, chk.stdout + chk.stderr
    assert PACK.unpack(str(site)) == 3
    assert all((site / r).read_bytes() == d for r, d in files.items())
    shutil.rmtree(site / "_parts")
    PACK.split(str(site), "discover.the-daily.studio", part=1024 * 1024)
    assert {str(f.relative_to(site)): f.read_bytes() for f in (site / "_parts").rglob("*") if f.is_file()} == first, "the same file split differently"
    assert PACK.check(str(site)) == [] and set(PACK.check(str(site), limit=2_000_000)) == {("data/blob.xyz", 2_200_000), ("assets/big.js", 2_200_000)}


def test_packed_pages_keep_every_byte_header_and_redirect(tmp_path):
    """Packing moves the named files into bundles and nothing else; unpacked they are byte for byte what was written;
    each carries the headers Cloudflare gave the plain file (_headers included); the bundles do not change when the
    pages do not; and through the real Worker each page answers as stored (when node is available)."""
    site = tmp_path / "site"
    pages = {"people/ada-l/index.html": "<!doctype html><title>Ada</title>é", "people/ada-l/feed.xml": "<feed>Ada</feed>",
             "concepts/entropy/index.html": "<!doctype html><title>Entropy</title>", "api/v1/people/A1.json": '{"kind":"person"}',
             "api/v1/concepts/entropy.json": '{"kind":"concept"}'}
    keep = {"people/network/index.html": "<!doctype html>network", "people/index.html": "<!doctype html>people", "api/v1/people.json": "[]"}
    for rel, txt in {**pages, **keep}.items():
        (site / rel).parent.mkdir(parents=True, exist_ok=True)
        (site / rel).write_text(txt, encoding="utf-8")
    shutil.copy(os.path.join(ROOT, "web", "_headers"), site / "_headers")
    n, b = PACK.pack(str(site), list(pages), "discover.the-daily.studio")
    assert n == len(pages) and b >= 16 and b & (b - 1) == 0
    assert all(not (site / r).exists() for r in pages) and all((site / r).exists() for r in keep)
    assert not (site / "people" / "ada-l").exists() and not (site / "concepts").exists()
    first = {f.name: f.read_bytes() for f in (site / "_pack").iterdir()}
    m = json.loads((site / "_pack" / "index.json").read_text())
    recs = dict(PACK.entries(str(site)))
    assert set(recs) == {"/people/ada-l/", "/people/ada-l/feed.xml", "/concepts/entropy/", "/api/v1/people/A1.json", "/api/v1/concepts/entropy.json"}
    hdr = lambda a, i=0: {k.lower(): v for k, v in m["headers"][recs[a][i]]}
    assert hdr("/people/ada-l/")["content-type"] == "text/html" and "content-security-policy" in hdr("/people/ada-l/")
    assert hdr("/people/ada-l/feed.xml")["content-type"] == "application/atom+xml; charset=utf-8"
    assert hdr("/people/ada-l/feed.xml")["access-control-allow-origin"] == "*" == hdr("/api/v1/people/A1.json")["access-control-allow-origin"]
    assert "access-control-allow-origin" not in hdr("/concepts/entropy/") and "x-robots-tag" not in hdr("/concepts/entropy/")
    redirect = hdr("/people/ada-l/", 3)
    assert "content-type" not in redirect and "strict-transport-security" in redirect and recs["/people/ada-l/feed.xml"][3] == -1
    if shutil.which("node"):
        chk = subprocess.run(["node", "tests/serve.js", "--check", str(site)], cwd=ROOT, capture_output=True, text=True, timeout=120)
        assert chk.returncode == 0 and "5 packed pages" in chk.stdout, chk.stdout + chk.stderr
    assert PACK.unpack(str(site)) == len(pages)
    assert all((site / r).read_text(encoding="utf-8") == t for r, t in pages.items())
    PACK.pack(str(site), list(pages), "discover.the-daily.studio")
    assert {f.name: f.read_bytes() for f in (site / "_pack").iterdir()} == first, "the same pages packed into different bundles"
    with pytest.raises(ValueError):
        PACK.pack(str(site), ["people/index.html"], "discover.the-daily.studio")


def test_front_page_lead_and_desk_spread():
    import build
    S = build.Site
    site = SimpleNamespace(NOV_W=S.NOV_W, EV_W=S.EV_W)
    site.front_score = lambda it: S.front_score(site, it)
    it = lambda i, t, nov="notable", ev="moderate", **k: {"id": i, "topic": t, "date": "2026-12-30", "novelty_level": nov,
                                                         "evidence": {"strength": ev}, "triage_score": 8, **k}
    pool = [it("a1", "ai", "landmark", "strong", read_depth="full text"), it("a2", "ai", "significant", "strong"),
            it("a3", "ai", "significant", "strong"), it("m1", "math"), it("s1", "space", "incremental", "preliminary")]
    picks = [x["id"] for x in S.front_picks(site, pool, 4)]
    assert picks[0] == "a1"                                   # the strongest leads
    assert set(picks[1:3]) == {"m1", "s1"}                    # every other desk has a story before a second from AI
    assert picks[3] == "a2"
    # read in full and confirmed links count for more; a back-link (the other end's copy) does not count twice
    assert S.front_score(site, it("x", "ai", read_depth="full text")) > S.front_score(site, it("y", "ai"))
    linked = it("z", "ai", links=[{"id": "q"}, {"id": "r", "back": True}])
    assert abs(S.front_score(site, linked) - S.front_score(site, it("w", "ai")) - 0.4) < 1e-9


def test_template_placeholder_is_not_a_headline():
    """A model that echoes the digest template's placeholder must not title a day with it."""
    from engine import prompts as P
    assert P.echoes_template("max 80 chars, specific not clickbait")
    assert P.echoes_template("Max 80 chars — specific, not clickbait")
    assert not P.echoes_template("Shared geometry across brains, LLMs and image-text models")
    assert not P.echoes_template("")


def test_title_case_keeps_acronyms():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web"))
    import build
    assert build.title_case("quantum entanglement · bell nonlocality") == "Quantum entanglement · Bell nonlocality"
    assert build.title_case("mRNA vaccines") == "mRNA vaccines"
    assert build.title_case("qLDPC codes") == "qLDPC codes"
