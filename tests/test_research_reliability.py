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
