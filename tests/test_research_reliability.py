"""Deterministic fixtures and fault injection; no live corpus or provider needed."""
from collections import defaultdict
from types import SimpleNamespace

import pytest

from engine import experiments, health, recovery, retrieval, verify
from engine.nim import BudgetExhausted, EmbeddingDown, MockNIM, NIM
from engine.run import Engine, load_cfg
from engine.store import Corpus
from engine.util import vec_encode

CANDIDATE = {"url": "https://example.org/replication", "title": "Tidal mixing in coastal waters",
             "source": "arXiv", "topic": "earth", "text": "Tidal mixing controls coastal oxygen transport."}


def note(cand=CANDIDATE):
    return {"id": Corpus.item_id(cand["url"]), "title": cand["title"], "url": cand["url"], "source": cand["source"],
            "topic": cand["topic"], "summary": cand["text"], "added": "2026-01-01T00:00:00+00:00",
            "date": "2026-01-01", "slug": "tidal-mixing", "links": [], "answers": [],
            "concepts": ["tidal mixing", "oxygen transport"], "key_claims": [cand["text"]], "found_via": {}}


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    monkeypatch.setenv("CE_NOW", "2026-01-01T00:00:00+00:00")
    return Corpus(str(tmp_path))


def test_checkpoint_survives_budget_exhaustion_and_retry(corpus):
    cfg = load_cfg()
    nim = MockNIM(cfg)
    nim.resolve_models()
    eng = Engine(cfg, corpus, nim, mock=True)
    iid = eng.recovery.enqueue(CANDIDATE)
    corpus.save_recovery()
    eng.understand = lambda cand: (_ for _ in ()).throw(BudgetExhausted("simulated read interruption"))
    with pytest.raises(BudgetExhausted):
        eng.read_checkpoint(iid, CANDIDATE)
    assert iid in Corpus(corpus.root).recovery
    eng.understand = lambda cand: note(cand)
    it = eng.read_checkpoint(iid, CANDIDATE)
    nim.embed = lambda *a: (_ for _ in ()).throw(BudgetExhausted("simulated embed interruption"))
    with pytest.raises(BudgetExhausted):
        eng.embed_items([it])
    restored = Corpus(corpus.root)
    assert restored.items[iid]["summary"] == CANDIDATE["text"]
    assert restored.items[iid]["vec_wait"] and restored.items[iid]["question_wait"]
    assert not restored.recovery
    assert verify.problems(corpus.root) == []


def test_failed_reads_back_off_across_restarts_and_are_not_silently_dropped(corpus):
    q = recovery.Recovery(corpus)
    iid = q.enqueue(CANDIDATE)
    for attempt in range(1, recovery.MAX_ATTEMPTS + 1):
        q.failed(iid, "unusable note")
        c = Corpus(corpus.root)
        assert c.recovery[iid]["attempts"] == attempt
        assert not recovery.Recovery(c).due(10)
        c.state["runs"] = c.recovery[iid]["next_run"]
        q = recovery.Recovery(c)
    assert q.report()["needs_review"] == 1
    assert not q.due(10)


def test_legacy_empty_summary_is_recovered_not_indexed(corpus):
    it = note()
    it["summary"] = ""
    corpus.checkpoint_item(it)
    q = recovery.Recovery(corpus)
    q.reconcile()
    assert q.due(1)[0][0] == it["id"]
    assert not retrieval.Index(corpus).rows


def test_local_index_independent_deterministic_and_separate(corpus):
    a = note()
    b = note({**CANDIDATE, "url": "https://example.org/other", "title": "Ancient ceramics",
              "text": "Ancient pottery and clay firing techniques."})
    b["concepts"] = ["ceramic kiln"]
    b["key_claims"] = []
    a["vec"], a["embed_model"] = vec_encode([1, 0]), "primary"
    corpus.checkpoint_item(a)
    corpus.checkpoint_item(b)
    index = retrieval.Index(corpus)
    index.save()
    first = (index.rows.copy(), index.nearest("tidal mixing coastal oxygen"))
    restored = retrieval.Index(Corpus(corpus.root))
    assert restored.rows == first[0] and restored.nearest("tidal mixing coastal oxygen") == first[1]
    assert first[1][0][0] == a["id"]
    assert corpus.vectors("primary")[0] == [a["id"]]
    assert not corpus.vectors(retrieval.MODEL)[0]
    assert verify.problems(corpus.root) == []


def test_fallback_nominates_question_candidates_without_semantic_vectors(corpus):
    it = note()
    corpus.checkpoint_item(it)
    q = corpus.add_question("How does tidal mixing control coastal oxygen transport?")
    n = SimpleNamespace(models={"embed": "primary"}, gave_up=lambda role: True)
    e = SimpleNamespace(c=corpus, nim=n, reserve_ok=lambda _: False, cfg={"linking": {"question_match": .9}},
                        active_questions=lambda: [q], stats=defaultdict(int), judge_evidence=lambda: None)
    e.secondary_index = lambda: Engine.secondary_index(e)
    Engine.match_questions(e, [it])
    assert q["candidates"] == [it["id"]]
    assert q["candidate_retrieval"][it["id"]]["model"] == retrieval.MODEL
    assert not q["evidence"] and not it.get("vec") and e.stats["secondary_candidates"] == 1


def test_malformed_provider_indices_defer_batch():
    n = NIM({"budget": {}}, "test")
    n.models["embed"] = "primary"
    n._post = lambda *a, **k: {"data": [{"index": 0, "embedding": [1, 0]}, {"index": 0, "embedding": [0, 1]}]}
    with pytest.raises(EmbeddingDown):
        n.embed(["one", "two"])
    assert n.gave_up("embed")


def test_claim_challenge_excludes_original_and_records_replication_results(corpus):
    it = note()
    corpus.checkpoint_item(it)
    e = SimpleNamespace(c=corpus, b={}, stats=defaultdict(int))
    Engine.adversarial(e)
    q, = corpus.questions
    assert q["adversarial"] == it["id"]
    assert any("failed replication" in term for term in q["queries"])
    Engine.adversarial(e)
    assert len(corpus.questions) == 1
    plan = {k: "example " + k for k in experiments.FIELDS}
    eid = experiments.plan(corpus, it["id"], **plan)
    with pytest.raises(ValueError):
        experiments.record(corpus, eid, "reproduced", "", "https://example.org/data", "notes")
    for outcome in ("not_reproduced", "inconclusive"):
        experiments.record(corpus, eid, outcome, "measured value", "https://example.org/data", "limitations")
    assert len(experiments.load(corpus)[eid]["results"]) == 2
    assert verify.problems(corpus.root) == []


def test_degraded_health_counts_recovery_and_index():
    r = health.stage_status({"recovery": {"pending": 2, "needs_review": 1}, "secondary_indexed": 8})
    assert r["status"] == "degraded" and r["secondary_indexed"] == 8


@pytest.mark.parametrize("interruption", ["provider", "budget"])
def test_mixed_new_and_recovered_notes_report_distinct_embedding_backlogs(corpus, interruption):
    """Regression: a live corpus may contain an empty historical note AND older
    waiting notes. The new-discovery counter must not count either as new."""
    legacy = note({**CANDIDATE, "url": "https://example.org/legacy",
                   "title": "Previously incomplete tidal mixing note"})
    old_id = legacy["id"]
    legacy["abstract"], legacy["summary"] = legacy["summary"], ""
    corpus.checkpoint_item(legacy)
    prior = note({**CANDIDATE, "url": "https://example.org/already-waiting",
                  "title": "Previously read tidal mixing note"})
    prior["vec_wait"] = "2025-12-31T00:00:00+00:00"
    corpus.checkpoint_item(prior)

    cfg = load_cfg()
    cfg["budget"].update((cfg.get("modes") or {}).get("light") or {})
    nim = MockNIM(cfg)
    nim.resolve_models()

    def unavailable(texts, *args):
        if not texts:
            return []
        nim._gave_up = {"embed"}
        raise EmbeddingDown("NIM embed: simulated outage")

    nim.embed = unavailable
    eng = Engine(cfg, Corpus(corpus.root), nim, mock=True, mode="light")
    eng.gather = lambda queries: [dict(CANDIDATE)]
    eng.triage = lambda candidates: candidates
    eng.understand = lambda candidate: note(candidate)
    if interruption == "budget":
        eng.embed_items = lambda items: (_ for _ in ()).throw(BudgetExhausted("simulated batch interruption"))

    eng.run()
    persisted = Corpus(corpus.root)
    last = persisted.state["last_run"]
    new_id = Corpus.item_id(CANDIDATE["url"])
    assert not last.get("crashed"), last
    assert last["added"] == 1
    assert last["notes_recovered"] == 1
    assert last["vec_waiting"] == 1
    assert last["vec_waiting_recovered"] == 1
    assert last["vec_backlog"] == 3
    assert set(persisted.items) == {old_id, prior["id"], new_id}
    assert all(it.get("vec_wait") and not it.get("vec") and it.get("summary")
               for it in persisted.items.values())
    assert not persisted.recovery

    # When the provider recovers, all three categories must get primary vectors;
    # counters are not a substitute for inspecting persisted work.
    healthy_cfg = load_cfg()
    healthy_cfg["budget"].update((healthy_cfg.get("modes") or {}).get("light") or {})
    healthy_nim = MockNIM(healthy_cfg)
    healthy_nim.resolve_models()
    healthy = Engine(healthy_cfg, Corpus(corpus.root), healthy_nim, mock=True, mode="light")
    healthy.gather = lambda queries: []
    healthy.triage = lambda candidates: []
    healthy.run()
    restored = Corpus(corpus.root)
    assert restored.state["last_run"]["vec_backlog"] == 0
    assert restored.state["last_run"]["vec_waiting"] == 0
    assert restored.state["last_run"]["vec_waiting_recovered"] == 0
    assert all(it.get("vec") and it["embed_model"] == healthy_nim.models["embed"]
               and "vec_wait" not in it and it.get("novelty") is not None
               for it in restored.items.values())
    assert not restored.state["last_run"].get("crashed")


def test_source_less_legacy_note_waits_for_read_even_when_embeddings_return(corpus):
    """A title and legacy vec_wait marker do not constitute a research note."""
    unread = note({**CANDIDATE, "url": "https://example.org/no-source",
                   "title": "A previously unread paper"})
    unread.update(summary="", abstract="", vec_wait="2025-12-31T00:00:00+00:00")
    ready = note({**CANDIDATE, "url": "https://example.org/ready",
                  "title": "A completed paper waiting for primary vectors"})
    ready["vec_wait"] = "2025-12-31T00:00:00+00:00"
    corpus.checkpoint_item(unread)
    corpus.checkpoint_item(ready)

    cfg = load_cfg()
    cfg["budget"].update((cfg.get("modes") or {}).get("light") or {})
    nim = MockNIM(cfg)
    nim.resolve_models()
    eng = Engine(cfg, Corpus(corpus.root), nim, mock=True, mode="light")
    eng.gather = lambda queries: []
    eng.triage = lambda candidates: []
    eng.run()

    persisted = Corpus(corpus.root)
    assert not persisted.state["last_run"].get("crashed")
    assert persisted.items[ready["id"]].get("vec")
    assert not persisted.items[ready["id"]].get("vec_wait")
    assert not persisted.items[unread["id"]].get("vec")
    assert persisted.items[unread["id"]].get("vec_wait")
    assert persisted.recovery[unread["id"]]["status"] == "pending"
    assert persisted.recovery[unread["id"]]["attempts"] == 1
    assert persisted.state["last_run"]["vec_backlog"] == 1
    assert unread["id"] not in retrieval.Index(persisted).rows
