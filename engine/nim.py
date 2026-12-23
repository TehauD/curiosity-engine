"""NVIDIA NIM client (OpenAI-compatible) with rate limiting, retries and a call budget."""
import hashlib
import json
import random
from collections import Counter
from contextlib import contextmanager
import re
import time
from datetime import datetime, timezone

import requests

from .runlog import scrub
from .util import extract_json, iso, strip_think

BASE = "https://integrate.api.nvidia.com/v1"


class BudgetExhausted(Exception):
    pass


class ContentRejected(ValueError):
    """The API's content-safety screen refused an input. A ValueError, so callers that skip a bad model reply skip
    this too, and never a RuntimeError, so it does not trigger a switch to another model."""


class EmbeddingDown(RuntimeError):
    """No embeddings this run: the corpus's embedding model did not answer, and another model's vectors could not be
    compared with the stored ones. Its message starts with "NIM ", so a stage treats it as NVIDIA's failure and skips."""


class NIM:
    def __init__(self, cfg, api_key):
        b = cfg["budget"]
        self.cfg = cfg
        self.max_calls = int(b.get("max_llm_calls_per_run", 90))
        # A hard stop for model calls, a few minutes before the job's time limit, so a stalled model can never
        # keep the run from saving. Past it, calls raise BudgetExhausted and the run saves what it has.
        self.deadline = time.time() + float(b.get("hard_stop_minutes", 43)) * 60
        self.interval = 60.0 / float(b.get("requests_per_minute", 30))
        self.calls = 0
        self.retries = 0      # network errors and 429/5xx back-offs, for the run log
        self._provider_failures = Counter()
        self._provider_open = set()
        self.models = {}
        # Model health across runs (kept in data/state.json → model_health by the engine): when each model was first
        # and last reported unavailable, when it last answered, when it was last re-checked. See retired().
        self.health = {}
        self.retire_days = float(b.get("retire_after_days", 7))
        # Roles that went a whole run without one reply (state.json → role_health, kept by the engine). The next run
        # tries one model for such a role, a different one each time, instead of spending minutes on every listed
        # model again. See probing().
        self.role_health = {}
        self.probe_roles = set(b.get("probe_after_silent_run") or ["second", "reflect"])
        self._asked, self._answered = set(), set()
        self.probe_hours = float(b.get("retired_probe_hours", 24))
        self._last = 0.0
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {api_key}", "Accept": "application/json"})

    # ── model discovery ────────────────────────────────────────
    # Name hints used when none of a role's preferred models is offered.
    HINTS = {
        "triage": ([], ["nano", "mini", "small", "-8b", "-7b", "-9b", "-4b", "-3b", "-12b", "-14b"]),
        "understand": ([], ["70b", "72b", "49b", "super", "large", "maverick", "scout", "32b", "27b"]),
        "reflect": ([], ["r1", "qwq", "thinking", "reason", "ultra", "super", "70b", "72b"]),
        "embed": (["embed"], ["embedqa", "embed"]),
    }
    AVOID = ("vision", "vl", "guard", "safety", "reward", "coder", "code", "math", "audio", "parse", "rerank", "translate", "retriever")

    @staticmethod
    def family(model):
        """The model's maker, from its id ("moonshotai/kimi-…" → "moonshotai"). Two families judge more independently
        than two sizes of one family, which share training data and habits."""
        return (model or "").removeprefix("mock/").split("/")[0]

    def second_opinion(self, avoid):
        """A chat model from a different family than `avoid`, for a second, independent judgement. The `second` list
        in config/seeds.yaml comes first; then any listed chat model of another family. None if there is none."""
        avail = set(getattr(self, "available", []) or [])
        dead = getattr(self, "_dead", set())
        def usable(m):
            return (m in avail or not avail) and m not in dead and self.family(m) != self.family(avoid)
        first = [m for m in self.ordered(dict.fromkeys(self.cfg["models"].get("second") or [])) if usable(m)]
        rest = [m for m in self.ordered(dict.fromkeys(m for r in ("understand", "reflect", "triage") for m in self.cfg["models"].get(r) or [])) if usable(m)]
        pick = next(iter(self.rotate("second", first) + rest), None)
        if pick:
            self.models["second"] = pick
            self._gave_up = getattr(self, "_gave_up", set()) - {"second"}
        else:
            self.models.pop("second", None)
        return pick

    def resolve_models(self):
        r = self.s.get(f"{BASE}/models", timeout=30)
        r.raise_for_status()
        available = sorted(m["id"] for m in r.json().get("data", []))
        self.available = available
        for role, prefs in self.cfg["models"].items():
            if role == "second":
                continue  # chosen below, relative to the understand model
            pick = next(iter(self.rotate(role, [m for m in self.ordered(prefs, role) if m in available])), None)
            if pick and self.retired(pick):
                self.health.setdefault(pick, {})["last_probe"] = iso()
                print(f"  re-checking retired model {pick} for '{role}' (unavailable since {self.health[pick].get('down_since', '?')[:10]})")
            if not pick:
                pick = self._fallback(role, available)
                if pick:
                    print(f"::warning::None of the preferred '{role}' models is offered; using {pick}. "
                          f"Add a preference in config/seeds.yaml → models.{role} to choose.")
            if not pick and role == "embed":
                # Keep the configured primary identity. The independent lexical index can
                # still retrieve candidates while the provider offers no embedding model.
                pick = next(iter(prefs or []), "unavailable/primary")
                self._gave_up = getattr(self, "_gave_up", set()) | {"embed"}
                print("::warning::No embedding model offered; primary vectors deferred")
            if not pick:
                raise RuntimeError(f"No model for role '{role}' is available to this key. Tried: {prefs}. "
                                   f"Offered: {', '.join(available[:80])}")
            self.models[role] = pick
        if not self.second_opinion(self.models.get("understand")):
            print("::warning::No model of a second family is offered; thesis evidence is judged by one family only")
        for role in sorted(self.probe_roles & set(self.models)):
            if self.probing(role):
                print(f"{role}: no model answered in the last {self.silent_runs(role)} run(s); trying only {self.models[role]} this run")
        return self.models

    # ── roles that went silent ─────────────────────────────────
    def silent_runs(self, role):
        """Runs in a row in which `role` was asked and no model gave a single reply."""
        return int((self.role_health.get(role) or {}).get("silent", 0))

    def probing(self, role):
        """After a run in which no model answered for `role`, this run tries one model for it, not the whole list:
        when every listed model hangs, the next run learns as much from one try as from three, at a third of the wait."""
        return role in self.probe_roles and self.silent_runs(role) > 0

    def rotate(self, role, models):
        """`models` as tried this run: while `role` is silent, each run starts one place further down its list, so a
        different model gets the one try each time and one that recovers is found within a few runs."""
        k = self.silent_runs(role) % len(models) if models and self.probing(role) else 0
        return models[k:] + models[:k]

    def role_report(self):
        """role_health for the next run: a probed role that was asked and never answered is one run more silent; one
        reply of any kind clears it."""
        out = {r: dict(h) for r, h in self.role_health.items() if r in self.probe_roles}
        for role in self._asked & self.probe_roles:
            h = out.setdefault(role, {})
            if role in self._answered:
                for k in ("silent", "since", "tried"):
                    h.pop(k, None)
                h["last_answer"] = iso()
            else:
                h["silent"] = int(h.get("silent", 0)) + 1
                h.setdefault("since", iso())
                h["tried"] = self.models.get(role)
        return {r: h for r, h in out.items() if h}

    def _fallback(self, role, available):
        must, prefer = self.HINTS.get(role, ([], []))
        def ok(m):
            low = m.lower()
            if role == "embed":
                return "embed" in low and "rerank" not in low
            if "embed" in low or any(a in low.split("/")[-1].replace("_", "-").split("-") for a in self.AVOID):
                return False
            return not must or any(x in low for x in must)
        cands = [m for m in available if ok(m)]
        for hint in prefer:
            hit = [m for m in cands if hint in m.lower()]
            if hit:
                return sorted(hit, key=lambda m: (not m.startswith(("nvidia/", "meta/")), m))[0]
        return cands[0] if cands else None

    # ── transport ──────────────────────────────────────────────
    def _throttle(self):
        wait = self._last + self.interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    @contextmanager
    def brief(self, role, seconds):
        """For an optional stage early in a run: each call for `role` gets one try of `seconds`, and a model that does
        not answer in time is not failed over: later stages ask it again with their full patience, then the next models.
        A model that is gone (404, 410, out of service) is still moved past at once."""
        old = dict(getattr(self, "_brief", {}))
        self._brief = {**old, role: float(seconds)}
        try:
            yield
        finally:
            self._brief = old

    def _post(self, path, payload, timeout=180, once=False):
        model = payload.get("model")
        if model in self._provider_open:
            raise RuntimeError(f"NIM timeout: circuit open for {model} this run")
        if self.calls >= self.max_calls:
            raise BudgetExhausted(f"used {self.calls} calls")
        self.calls += 1
        delay = 5.0
        stalls = 0
        # An unresponsive embedding endpoint must not consume the research budget.
        timeout = min(float(timeout), float(self.cfg["budget"].get("embedding_timeout", 30))) if path == "/embeddings" else float(timeout)
        for attempt in range(6):
            self._throttle()
            left = self.deadline - time.time()
            if left < 20:
                raise BudgetExhausted("out of time for model calls this run")
            try:
                r = self.s.post(f"{BASE}{path}", json=payload, timeout=min(timeout, left))
            except requests.RequestException as e:
                # A model that hangs once usually hangs again: give up fast so failover can move on.
                stalls += isinstance(e, requests.Timeout)
                # A long call that times out once is not worth repeating on the same model: move on.
                if stalls >= (1 if timeout > 200 or once or path == "/embeddings" or timeout >= float(self.cfg["budget"].get("max_chat_attempt_seconds", 180)) else 2):
                    self._provider_failures[model] += 1
                    if self._provider_failures[model] >= 2 or path == "/embeddings":
                        self._provider_open.add(model)
                    raise RuntimeError(f"NIM timeout: {model} did not answer within {timeout}s")
                self.retries += 1
                print(f"    ! network error ({e.__class__.__name__}), retrying")
                time.sleep(max(0, min(delay, self.deadline - time.time() - 20)))
                delay *= 2
                continue
            if r.status_code == 429 or r.status_code >= 500:
                self._provider_failures[model] += 1
                if self._provider_failures[model] >= int(self.cfg["budget"].get("provider_failure_threshold", 3)):
                    self._provider_open.add(model)
                    raise RuntimeError(f"NIM timeout: provider circuit open for {model} after repeated {r.status_code} responses")
                try:
                    retry_after = float(r.headers.get("Retry-After", 0) or 0)
                except (ValueError, TypeError):
                    retry_after = 0.0
                self.retries += 1
                print(f"    ! {r.status_code} from NIM, backing off")
                time.sleep(max(0, min(max(retry_after, delay) + random.random(), self.deadline - time.time() - 20)))
                delay = min(delay * 2, 120)
                continue
            if r.status_code == 422 and "safety" in r.text.lower():
                raise ContentRejected(f"NIM {r.status_code}: {scrub(r.text[:200])}")
            if r.status_code >= 400:  # scrubbed: NVIDIA's errors can name the account, and they reach the public logs
                raise RuntimeError(f"NIM {r.status_code}: {scrub(r.text[:400])}")
            self._provider_failures.pop(model, None)
            self.mark_ok(model)
            return r.json()
        raise RuntimeError(f"NIM {path} failed after retries")

    # ── public API ─────────────────────────────────────────────
    def chat(self, role, task, system, user, max_tokens=900, temperature=0.4, meta=None, salvage=None):
        """Ask a model for a JSON object. `task`/`meta` are only used by the mock. `salvage(text)` may recover a
        usable answer from a reply that was cut off, instead of paying for a retry."""
        if role in getattr(self, "_gave_up", set()):
            raise RuntimeError(f"NIM timeout: no '{role}' model answered earlier this run")
        self._asked = getattr(self, "_asked", set()) | {role}
        merged = self.models[role] in getattr(self, "_no_system", set())
        msgs = ([{"role": "user", "content": f"{system}\n\n{user}"}] if merged
                else [{"role": "system", "content": system}, {"role": "user", "content": user}])
        # A model that needed twice the room once this run starts there, instead of spending a call to find out again.
        room = getattr(self, "_room", {}).get(self.models[role], 0)
        budget, attempt, grown = max(max_tokens, 1024, min(room, 2 * max(max_tokens, 1024))), 0, room >= 2 * max(max_tokens, 1024)
        brief = getattr(self, "_brief", {}).get(role)
        while attempt < 2:
            try:
                data = self._post(
                "/chat/completions",
                {
                    "model": self.models[role],
                    "messages": msgs,
                    # Floor: models that think before answering need room, or the JSON is cut off.
                    "max_tokens": budget,
                    "temperature": temperature if attempt == 0 else 0.2,
                },
                timeout=brief or min(float((self.cfg["budget"].get("role_timeout") or {}).get(role, 180)),
                                     float(self.cfg["budget"].get("max_chat_attempt_seconds", 180))),
                once=bool(brief) or role in ("reflect", "second"),
                )
            except RuntimeError as e:
                if brief and "NIM timeout" in str(e):
                    raise
                if self._failover(role, e):
                    return self.chat(role, task, system, user, max_tokens, temperature, meta, salvage)
                # Some chat templates reject a separate system message: fold it in once.
                if "400" in str(e) and not merged:
                    self._no_system = getattr(self, "_no_system", set()) | {self.models[role]}
                    return self.chat(role, task, system, user, max_tokens, temperature, meta, salvage)
                raise
            self._answered = getattr(self, "_answered", set()) | {role}
            choice = data["choices"][0]
            msg = choice.get("message") or {}
            text = msg.get("content") or ""
            try:
                return extract_json(text)
            except (ValueError, json.JSONDecodeError):
                pass
            # Some reasoning models put everything in a separate field.
            for alt in ("reasoning_content", "reasoning"):
                try:
                    return extract_json(msg.get(alt) or "")
                except (ValueError, json.JSONDecodeError):
                    pass
            if salvage:
                got = salvage(strip_think(text) + "\n" + strip_think(msg.get("reasoning_content") or ""))
                if got:
                    print(f"    · {self.models[role]} reply was cut off (finish={choice.get('finish_reason')}); salvaged what it said")
                    return got
            snippet = " ".join(strip_think(text).split())[:160] or "(empty content)"
            print(f"    ! {self.models[role]} gave no JSON (finish={choice.get('finish_reason')}, "
                  f"{len(text)} chars): {snippet}")
            # Ran out of room (a reasoning model can spend the whole budget thinking): that's our budget, not a
            # broken model. Try once more with twice the room before counting it against the model.
            if choice.get("finish_reason") == "length" and not grown:
                grown, budget = True, min(budget * 2, 16000)
                self._room = {**getattr(self, "_room", {}), self.models[role]: max(budget, getattr(self, "_room", {}).get(self.models[role], 0))}
                print(f"    · retrying with max_tokens={budget}")
                continue
            if choice.get("finish_reason") == "length":
                # Even with twice the room it said nothing at all: a model that thinks through every reply. Two of
                # those in a run count against it like two unusable replies, so the role moves to its next model.
                if not strip_think(text).strip():
                    bad = getattr(self, "_bad_json", {})
                    bad[self.models[role]] = bad.get(self.models[role], 0) + 1
                    self._bad_json = bad
                    if bad[self.models[role]] >= 2 and self._failover(role, RuntimeError("NIM badjson: replies empty, out of room")):
                        return self.chat(role, task, system, user, max_tokens, temperature, meta, salvage)
                raise ValueError(f"{task}: reply did not fit in {budget} tokens")
            attempt += 1
            if attempt == 1:
                msgs = msgs + [
                    {"role": "assistant", "content": strip_think(text)[:2000] or "(no answer)"},
                    {"role": "user", "content": "That was not valid JSON. Reply again with ONLY the JSON object."},
                ]
        # A model that keeps failing to produce JSON is moved past after two strikes.
        bad = getattr(self, "_bad_json", {})
        bad[self.models[role]] = bad.get(self.models[role], 0) + 1
        self._bad_json = bad
        if bad[self.models[role]] >= 2 and self._failover(role, RuntimeError("NIM badjson")):
            return self.chat(role, task, system, user, max_tokens, temperature, meta, salvage)
        raise ValueError(f"{task}: model did not return JSON")

    # ── retiring models that stay unavailable ───────────────────
    @staticmethod
    def model_failed(err):
        """A model call that failed on NVIDIA's side (timed out, refused, out of models for the role), as opposed to
        a bug in the engine. A stage can skip one request for this and carry on."""
        return isinstance(err, RuntimeError) and str(err).startswith("NIM ")

    def gave_up(self, role):
        return role in getattr(self, "_gave_up", set())

    @staticmethod
    def unavailable(msg):
        """NVIDIA says the model cannot be used at all (undeployed, gone, or taken out of service), as opposed to a
        slow or garbled reply, which can be bad luck and never counts towards retirement."""
        msg = str(msg)
        return any(k in msg for k in ("NIM 404", "NIM 410")) or (
            msg.startswith("NIM 400") and any(k in msg.lower() for k in ("degraded", "cannot be invoked", "not deployed", "inactive")))

    def mark_down(self, model, msg):
        h = self.health.setdefault(model, {})
        now = iso()
        h.setdefault("down_since", now)
        h["last_down"], h["reason"] = now, scrub(" ".join(str(msg).split()))[:160]
        h["fails"] = int(h.get("fails", 0)) + 1

    def mark_ok(self, model):
        h = self.health.get(model)
        if model and h is not None and "down_since" in h:
            if self.retired(model, probe=False):
                print(f"::notice::{model} answers again; it is back in its place")
            for k in ("down_since", "last_down", "reason", "fails", "last_probe"):
                h.pop(k, None)
            h["last_ok"] = iso()

    def _age_hours(self, t):
        try:
            d = datetime.fromisoformat(str(t).replace("Z", "+00:00"))
            return (datetime.now(timezone.utc) - (d if d.tzinfo else d.replace(tzinfo=timezone.utc))).total_seconds() / 3600
        except (TypeError, ValueError):
            return 0.0

    def retired(self, model, probe=True):
        """Unavailable for retire_after_days with no success since. With probe=True a retired model whose daily
        re-check is due counts as not retired, so it gets one try at its usual place."""
        h = self.health.get(model) or {}
        if "down_since" not in h or self._age_hours(h["down_since"]) < self.retire_days * 24:
            return False
        if probe and self._age_hours(h.get("last_probe") or h.get("last_down") or "") >= self.probe_hours:
            return False
        return True

    def ordered(self, models, role=None):
        """A role's list with retired models moved to the end (still there if nothing else answers). The embedding
        model is never retired: changing it changes every stored vector."""
        models = list(models)
        if role == "embed":
            return models
        return [m for m in models if not self.retired(m)] + [m for m in models if self.retired(m)]

    def retired_now(self):
        """Models retired from use, with when they went down and why, for the run log and the health check."""
        return {m: {k: h.get(k) for k in ("down_since", "last_down", "reason")} for m, h in self.health.items() if self.retired(m, probe=False)}

    def _failover(self, role, err):
        """A listed model can be undeployed for this account (404, 410), taken out of service by NVIDIA (a 400 that
        says the function is DEGRADED or cannot be invoked) or hang: move to the next one."""
        msg = str(err)
        if not (self.unavailable(msg) or any(k in msg for k in ("NIM timeout", "NIM badjson"))):
            return False
        dead = self.models[role]
        self._dead = getattr(self, "_dead", set()) | {dead}
        if self.unavailable(msg):
            self.mark_down(dead, msg)
        if role == "embed":
            # Never another embedding model in the middle of a run: its vectors cannot be compared with the stored ones,
            # so every step after this one would see an empty corpus. Embedding waits for the next run. A change of model
            # is made on purpose in config/seeds.yaml, at the start of a run, and the corpus follows (migrate_embeddings).
            print(f"::warning::{dead} is unavailable ({str(err)[:60]}); no embeddings this run, as another model's vectors "
                  "could not be compared with the stored ones")
            self._gave_up = getattr(self, "_gave_up", set()) | {role}
            return False
        tries = self._tries = getattr(self, "_tries", Counter())
        tries[role] += 1
        limit = 1 if self.probing(role) else int((self.cfg["budget"].get("role_failovers") or {}).get(role, 9))
        if tries[role] >= limit:
            print(f"::warning::{dead} is unavailable ({str(err)[:60]}); no more '{role}' models tried this run"
                  + (f" (no '{role}' model answered last run either, so this run tried one)" if self.probing(role) else ""))
            self._gave_up = getattr(self, "_gave_up", set()) | {role}
            return False
        avail = getattr(self, "available", [])
        if role == "second":  # stay outside the first judge's family
            nxt = self.second_opinion(self.models.get("understand"))
            if nxt:
                print(f"::warning::{dead} is unavailable ({str(err)[:60]}); 'second' now uses {nxt}")
            return bool(nxt)
        nxt = next((m for m in self.ordered(self.cfg["models"][role], role) if m in avail and m not in self._dead), None)
        if not nxt:
            self._gave_up = getattr(self, "_gave_up", set()) | {role}
            return False
        print(f"::warning::{dead} is unavailable ({str(err)[:60]}); '{role}' now uses {nxt}")
        self.models[role] = nxt
        return True

    def embed(self, texts, input_type="passage"):
        if not texts:
            return []
        if self.gave_up("embed"):
            raise EmbeddingDown(f"NIM embed: {self.models.get('embed')} did not answer earlier this run")
        try:
            return self.zero_fill(self._embed(texts, input_type))
        except RuntimeError as e:
            if self._failover("embed", e):
                return self.embed(texts, input_type)
            if self.gave_up("embed"):
                raise EmbeddingDown(f"NIM embed: {self.models.get('embed')} is unavailable this run") from e
            raise

    def _embed(self, texts, input_type):
        out = []
        for i in range(0, len(texts), 16):
            out += self._embed_batch(texts[i : i + 16], input_type)
        return out

    def _embed_batch(self, batch, input_type):
        """One request; if the safety screen refuses it, split it to find the refused text, which gets a zero vector
        (callers drop zero vectors) so one text cannot stop a run."""
        try:
            data = self._post("/embeddings", {"model": self.models["embed"], "input": [t[:6000] for t in batch],
                                              "input_type": input_type, "encoding_format": "float", "truncate": "END"})
        except ContentRejected:
            if len(batch) == 1:
                self.rejected = getattr(self, "rejected", 0) + 1
                print(f"    ! content screen refused a text, skipped: {batch[0][:80]!r}")
                return [None]
            h = len(batch) // 2
            return self._embed_batch(batch[:h], input_type) + self._embed_batch(batch[h:], input_type)
        try:
            rows = sorted(data["data"], key=lambda d: d["index"])
            if [d["index"] for d in rows] != list(range(len(batch))):
                raise ValueError("missing or duplicate indexes")
            vectors = [d["embedding"] for d in rows]
            import numpy as np
            v = np.asarray(vectors, dtype=np.float32)
            if v.ndim != 2 or not v.shape[1] or not np.isfinite(v).all():
                raise ValueError("invalid embedding shape or values")
            return vectors
        except (KeyError, TypeError, ValueError, OverflowError) as e:
            self._gave_up = getattr(self, "_gave_up", set()) | {"embed"}
            raise EmbeddingDown("NIM embed: malformed response; primary vectors deferred") from e

    def zero_fill(self, vecs):
        dim = next((len(v) for v in vecs if v is not None), 1)
        return [v if v is not None else [0.0] * dim for v in vecs]


MOCK_PLACES = [{"name": "Lake Turkana, Kenya", "lat": 3.6, "lon": 36.1}, {"name": "Atacama Desert, Chile", "lat": -24.5, "lon": -69.3},
               {"name": "Greenland", "lat": 72.0, "lon": -40.0}, {"name": "Göbekli Tepe, Turkey", "lat": 37.2, "lon": 38.9},
               {"name": "Lofoten, Norway", "lat": 68.3, "lon": 14.7}, {"name": "North Atlantic Ocean"}]


class MockNIM(NIM):
    """Offline stand-in used for `--mock` test runs. Produces plausible stubs."""

    def __init__(self, cfg):
        super().__init__(cfg, "mock")
        self.interval = 0

    def resolve_models(self):
        self.models = {role: "mock/" + prefs[0] for role, prefs in self.cfg["models"].items() if role != "second"}
        self.available = ["mock/" + m for prefs in self.cfg["models"].values() for m in prefs]
        self.cfg = {**self.cfg, "models": {r: ["mock/" + m for m in prefs] for r, prefs in self.cfg["models"].items()}}
        self.second_opinion(self.models.get("understand"))
        return self.models

    def _count(self):
        if self.calls >= self.max_calls:
            raise BudgetExhausted(f"used {self.calls} calls")
        self.calls += 1

    def chat(self, role, task, system, user, max_tokens=900, temperature=0.4, meta=None, salvage=None):
        self._count()
        meta = meta or {}
        rnd = random.Random(hashlib.md5(user.encode()).hexdigest())
        if task == "triage":
            return {"scores": [{"i": i, "score": rnd.randint(3, 10), "reason": "mock"} for i in range(meta["n"])]}
        if task == "understand":
            t = meta["title"]
            words = [w.lower() for w in t.split() if len(w) > 4][:4] or ["curiosity"]
            return {
                "title": t,
                "summary": f"A mock summary of “{t}”. It describes a finding in plain language and notes what is new.",
                "why_it_matters": "It hints at a pattern that recurs across fields.",
                "key_claims": [f"Claim about {w}" for w in words[:2]],
                "support": ["Not a sentence of the source at all, made up by the mock model.", ""],
                "concepts": words + [rnd.choice(["feedback loops", "scaling laws", "symmetry", "networks"])],
                "questions": [f"What would happen to {words[0]} at a larger scale?"],
                "kind": meta.get("kind", "article"),
                "research_question": f"Does {words[0]} explain the observed pattern?",
                "method": "A mock simulation compared two conditions across several runs.",
                "findings": [f"{words[0].title()} increased by {rnd.randint(5, 60)}% relative to baseline.", "The effect held across conditions."],
                "evidence": {"type": rnd.choice(["experiment", "simulation", "theory", "benchmark", "review"]),
                             "strength": rnd.choice(["strong", "moderate", "preliminary", "anecdotal"]), "rationale": "Mock grade."},
                "limitations": ["Small sample.", "Single setting."][: rnd.randint(1, 2)],
                "novelty": {"level": rnd.choice(["incremental", "notable", "significant", "landmark"]), "rationale": "Mock."},
                "techniques": [rnd.choice(["diffusion model", "finite element", "graph neural network", "spectral analysis"])],
                "fields": [rnd.choice(["acoustics", "machine learning", "geophysics", "physics", "ecology"])],
                "eli5": "A simple explanation of the mock finding.",
                "places": rnd.choice([[], [], [MOCK_PLACES[rnd.randrange(len(MOCK_PLACES))]]]),
            }
        if task == "investigate":  # two rivals, keeping earlier ids; every item weighed; one discriminating experiment
            hs = (meta.get("prev") or [])[:2] + ["", ""]
            hyps = [{"id": hs[0] or None, "text": "The effect is real and general.", "predicts": "It appears in every setting tested."},
                    {"id": hs[1] or None, "text": "Neither: the effect is an artefact of the setting.", "predicts": "It vanishes under a changed setting."}]
            ids = [h or f"h{k + 1}" for k, h in enumerate(hs[:2])]
            return {"hypotheses": [{**h, "id": i} for h, i in zip(hyps, ids)],
                    "weighs": [{"e": e, "h": h, "bears": rnd.choice(["for", "against", "neutral"]), "why": "Mock."} for e in meta["ev"] for h in ids],
                    "experiments": [{"text": "Repeat it in a new setting.", "measure": "effect size", "expect": {ids[0]: "same effect", ids[1]: "no effect"}}],
                    "summary": "Mock: two rivals, not yet separated."}
        if task == "weigh":
            rnd = random.Random(hashlib.md5(("second" + user).encode()).hexdigest())
            return {"weighs": [{"e": e, "h": h, "bears": rnd.choice(["for", "against", "neutral"]), "why": "Mock."} for e in meta["ev"] for h in meta["h"]]}
        if task == "trace":  # quote the source's opening words for the first claim, find nothing for the rest
            words = (meta.get("text") or "").split()
            return {"support": [" ".join(words[:12])] + [""] * (meta["n"] - 1)}
        if task == "places":
            return {"places": {str(i + 1): rnd.choice([[], [MOCK_PLACES[rnd.randrange(len(MOCK_PLACES))]]]) for i in range(meta["n"])}}
        if task == "link":
            rels = ["extends", "supports", "contradicts", "applies", "analogy"]
            return {"links": [{"p": j, "relation": rnd.choice(rels), "note": "This mock item bears on the other."} for j in range(meta["n"]) if rnd.random() < 0.4]}
        if task == "judge":
            if role == "second":  # a different family: same pairs, its own verdicts
                rnd = random.Random(hashlib.md5(("second" + user).encode()).hexdigest())
            return {"evidence": [{"p": j, "stance": rnd.choice(["for", "against", "partial"]), "note": "Mock: bears on the question."}
                                 for j in range(meta["n"]) if rnd.random() < 0.35]}
        if task == "digest":
            return {"headline": "Mock day of discovery", "narrative": "First paragraph of the digest.\n\nSecond paragraph tying threads together.",
                    "thought": "I keep wondering whether the swarm results and the codec results share a structure."}
        if task == "reflect":
            ids = meta.get("ids", [])[:3]
            return {
                "title": "Mock reflection",
                "essay": "Themes are forming.\n\nSome ideas pull against each other.",
                "themes": [{"name": "feedback", "item_ids": ids}],
                "questions": [
                    {"kind": "conflict", "text": "Do feedback loops explain emergence everywhere?", "why": "Two results pull apart.", "from": ids[:2],
                     "settles": "A study measuring both effects in one system.", "queries": ["feedback loops emergence"]},
                    {"kind": "mechanism", "text": "Why do scaling laws show up across domains?", "why": "A surprise.", "from": ids[2:3],
                     "settles": "A derivation that predicts the exponent.", "queries": ["universal scaling laws"]},
                ],
                "retire": [],
                "self_note": "I'll look harder for papers that test a claim rather than restate it.",
                "ask_owner": {"text": "When you stand somewhere very old, does it feel like the past is close, or far away?",
                              "why": "Two finds this week were about how sound behaves in ancient chambers.", "from": ids[:1]},
                "new_queries": {t: [f"{rnd.choice(['hidden','emergent','universal','strange'])} {rnd.choice(['symmetry','scaling','resonance','networks'])}"] for t in meta.get("topics", [])[:2]},
                "predictions": [{"kind": "paper", "claim": f"A paper will report {rnd.choice(['scaling','feedback','symmetry'])} effects #{rnd.randint(0, 10**6)}",
                                 "resolves_if": "A paper in the window reports the effect.", "queries": ["feedback scaling"],
                                 "confidence": round(rnd.uniform(0.1, 0.95), 2), "days": 7} for _ in range(2)]
                               + [{"kind": "count", "claim": "Papers on interbrain synchrony will rise.", "term": "interbrain synchrony", "change": 0.2, "confidence": 0.4, "days": 90}],
            }
        if task == "leaps":
            return {"leaps": [{"p": k, "a": rnd.choice(["ephaptic coupling", "standing waves", "self-organized criticality"]),
                               "c": rnd.choice(["megalithic", "glacier", "drum synthesis"]), "bridge": "A shared resonance.",
                               "hypothesis": "Mock: a connection nobody has tested.", "test": "Measure both.", "caveat": "Probably an analogy.",
                               "confidence": 0.2} for k in range(len(meta.get("pairs", [])[:3]))]}
        if task == "thesis":
            ids = meta.get("ids", [])
            st = ["supports", "qualifies", "challenges"]
            return {"statement": "Mock thesis: minds are instruments; where different instruments agree, they touch the world's structure.",
                    "confidence": 0.3, "changed": "Mock revision.",
                    "pillars": [{"id": pid, "text": f"Mock pillar {pid}.", "status": rnd.choice(["holding", "contested", "weak"]),
                                 "evidence": [{"id": rnd.choice(ids), "stance": rnd.choice(st), "claim": "A mock claim.", "note": "Mock note."}
                                              for _ in range(3)] if ids else []} for pid in meta.get("pillars", ["p1"])],
                    "would_change": ["Mock: a strong counterexample."], "next": ["Mock: look further."]}
        if task == "challenge":
            return {"question": f"Does any study fail to find what this claims: {meta.get('pillar', '')[:80]}",
                    "why": "Mock: a null result would weaken it.", "queries": ["mock null result perception", "mock failed replication synchrony", "mock critique"]}
        if task == "propose":
            ids = re.findall(r"these topic ids only: (.*)\. At most", user)
            words = ["adaptive", "sparse", "emergent", "spectral", "multiscale", "probabilistic", "inverse", "self-supervised"]
            return {"queries": {t.strip(): [f"{rnd.choice(words)} {rnd.choice(words)} {t.strip()} methods"] for t in (ids[0].split(",") if ids else [])}}
        if task == "grade":
            hit = rnd.random() < meta.get("confidence", 0.5)
            return {"outcome": "hit" if hit else "miss", "evidence": meta.get("ids", [])[:1], "reason": "mock"}
        if task == "reshape":
            q = user.split("\n", 1)[0].removeprefix("Question: ").strip()
            return {"text": f"What measurable result would show {q[:1].lower() + q[1:].rstrip('?')}?", "queries": ["mock measurable result", "mock dataset", "mock method"],
                    "settles": "A replicated measurement.", "why": "Mock: asked in the field's own terms."}
        if task == "resolve":
            return {"status": "partial", "answer": "Evidence so far suggests a partial answer. [mock]", "confidence": "low",
                    "follow_ups": [{"text": "What is the mechanism?", "queries": ["mechanism"]}]}
        return {}

    def embed(self, texts, input_type="passage"):
        if not texts:
            return []
        self._count()
        import numpy as np

        out = []
        for t in texts:
            v = np.zeros(64, dtype=np.float32)
            for w in t.lower().split():
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 64] += 1.0
            out.append(v.tolist())
        return out
