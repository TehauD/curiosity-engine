"""Fault-injection and source-diversity checks for the resilience release."""
from collections import defaultdict
from types import SimpleNamespace

import pytest
import requests

from engine import health
from engine.nim import NIM, EmbeddingDown
from engine.run import Engine


def test_degraded_research_is_not_green_when_workflow_completed():
    run = {"at": "2026-12-23T18:22:00+00:00", "added": 3,
           "stages": {"gather": 2.0, "migrate": 0.2},
           "skipped": {"migrate": "EmbeddingDown: provider unavailable"},
           "vec_backlog": 17}
    report = health.report([], [run])
    assert report["status"] == "degraded"
    assert not report["ok"]
    assert report["research"]["embedding_backlog"] == 17
    assert report["research"]["stages"]["migrate"]["status"] == "deferred"
    assert report["research"]["stages"]["gather"]["status"] == "completed"


def test_provider_timeout_opens_circuit_without_switching_embedding_models():
    n = NIM({"budget": {"embedding_timeout": 3, "requests_per_minute": 1000}}, "test-key")
    n.models["embed"] = "original-embedding-model"
    observed = []

    def hang(url, json, timeout):
        observed.append((json["model"], timeout))
        raise requests.Timeout("simulated outage")

    n.s.post = hang
    n._throttle = lambda: None
    with pytest.raises(EmbeddingDown):
        n.embed(["a source document"])
    assert observed == [("original-embedding-model", 3.0)]
    assert n.models["embed"] == "original-embedding-model"
    with pytest.raises(EmbeddingDown):
        n.embed(["another source document"])
    assert len(observed) == 1, "an outage must not repeatedly consume run time"


def test_project_slots_preserve_both_project_sources_and_quality_floor():
    e = SimpleNamespace(BUILD=Engine.BUILD,
                        b={"build_slots": 2, "github_build_min": 1, "huggingface_build_min": 1},
                        stats=defaultdict(int))
    def candidate(source, title, score):
        return {"source": source, "title": title, "topic": "ai", "triage": score}
    good = [candidate("GitHub", "Open implementation", 8.7),
            candidate("GitHub", "Another implementation", 8.4),
            candidate("Hugging Face", "Open model", 7.9),
            candidate("Hugging Face", "Below quality bar", 5.0)]
    selected = []
    Engine.build_slot(e, selected, good, 7)
    assert {c["source"] for c in selected} == {"GitHub", "Hugging Face"}
    assert len(selected) == 2
    assert all(c["triage"] >= 7 for c in selected)


def test_model_circuit_limits_repeated_transient_provider_failures(monkeypatch):
    n = NIM({"budget": {"provider_failure_threshold": 2, "requests_per_minute": 1000}}, "test-key")
    n._throttle = lambda: None
    monkeypatch.setattr("engine.nim.time.sleep", lambda _: None)
    calls = []
    class Overloaded:
        status_code = 503
        headers = {"Retry-After": "not-a-number"}
        text = "overloaded"
    def overloaded(url, json, timeout):
        calls.append(url)
        return Overloaded()
    n.s.post = overloaded
    with pytest.raises(RuntimeError, match="circuit open"):
        n._post("/chat/completions", {"model": "slow-model"})
    with pytest.raises(RuntimeError, match="circuit open"):
        n._post("/chat/completions", {"model": "slow-model"})
    assert len(calls) == 2


def test_short_embedding_response_does_not_mutate_discoveries():
    items = [{"title": "A", "summary": "A", "why_it_matters": "", "concepts": []},
             {"title": "B", "summary": "B", "why_it_matters": "", "concepts": []}]
    n = SimpleNamespace(models={"embed": "m"}, embed=lambda *args: [[1.0, 0.0]])
    e = SimpleNamespace(nim=n)
    with pytest.raises(RuntimeError, match="cardinality"):
        Engine.embed_items(e, items)
    assert all("vec" not in it and "embed_model" not in it for it in items)


def test_waiting_item_with_current_model_is_not_excluded_from_recovery():
    from engine.util import vec_encode
    item = {"id": "a", "title": "A", "summary": "A", "why_it_matters": "",
            "concepts": [], "embed_model": "m", "vec": vec_encode([1.0, 0.0]),
            "vec_wait": "2026-12-20"}
    e = SimpleNamespace(nim=SimpleNamespace(models={"embed": "m"}),
                        c=SimpleNamespace(items={"a": item}), b={},
                        reserve_ok=lambda need: False)
    calls = []
    e.reserve_ok = lambda need: calls.append(need) or False
    Engine.migrate_embeddings(e)
    assert calls, "pending same-model item must be considered for recovery"
    assert item.get("vec_wait"), "budget deferral must preserve the pending marker"


@pytest.mark.parametrize("vector", [[], [0, 0], [float("nan"), 1], [float("inf"), 1], [[1, 2]]])
def test_invalid_embedding_rejected(vector):
    from engine.util import vec_encode
    with pytest.raises(ValueError):
        vec_encode(vector)


def test_publication_rejects_mixed_dimensions_for_same_model(tmp_path):
    from engine.verify import problems
    from engine.util import vec_encode, write_json
    for iid, vector in [("a", [1, 0]), ("b", [1, 0, 0])]:
        write_json(str(tmp_path / "items" / (iid + ".json")),
                   {"id": iid, "title": iid, "url": "https://example.org/" + iid,
                    "embed_model": "same-model", "vec": vec_encode(vector)})
    assert any("dimension" in p for p in problems(str(tmp_path)))


def test_explicitly_deferred_stage_is_degraded_without_mutating_history():
    run = {"stage_status": {"migrate": {"status": "deferred"}},
           "stages": {"migrate": 2}}
    assert health.stage_status(run)["status"] == "degraded"
    assert run["stage_status"]["migrate"] == {"status": "deferred"}
