"""Engine health: notice when something keeps going wrong, and say so where the owner will see it.

Reads the run history the engine already keeps (data/state.json) and looks for patterns that one bad run would not
show: a stage skipped run after run, runs that add nothing, runs that come close to the job's time limit. The result
goes to data/health.json (shown on the Observatory page) and, when run on GitHub, to a single issue labelled
`engine-health` that is opened when a problem appears, updated while it lasts and closed when it clears.

    python -m engine.health            # after a run: check the history
    python -m engine.health --failed   # from the workflow when the run itself failed or was cut off
    python -m engine.health --gate     # exits 1 once a day while runs add nothing, so GitHub reports a failed run
"""
import argparse
import json
import os
import sys

from .util import iso, read_json, write_json

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
LABEL = "engine-health"
TITLE = "Engine health: something keeps going wrong"

SKIP_STREAK = 3      # the same stage skipped in this many runs in a row
EMPTY_STREAK = 4     # this many runs in a row that added nothing
GATE_RUNS = 6        # ...and this many (about a day of planned runs) mark one run failed, then one more every GATE_RUNS
SLOW_SECS = 2580     # 43 minutes: the model calls' hard stop; the job is killed at 50
SLOW_OF = (2, 3)     # slow in 2 of the last 3 runs


PLANNED_PER_DAY = 6  # full and light slots in .github/workflows/engine.yml (backups only stand in for dropped ones)
DROPPED_WINDOW_H = 48
DROPPED_SHARE = 1 / 3  # fewer scheduled runs than this share of the planned ones is reported


def check(history, failed=None, site_failed=None, now=None):
    """Problems in the most recent runs, newest first in each list. Each: {key, title, detail}."""
    h = [r for r in history if isinstance(r, dict)]
    out = []
    if site_failed:
        out.append({"key": "site", "title": "The site did not build with the latest data",
                    "detail": f"See {site_failed}. The candidate was not published; inspect the failed workflow's recovery artifact. The live site keeps its last good build."})
    if failed:
        out.append({"key": "failed", "title": "The last run failed or was stopped before it could save",
                    "detail": f"See {failed}. Its discoveries, if any, were lost; the next run starts from the last saved state."})
    if h and h[-1].get("crashed"):
        out.append({"key": "crashed", "title": "The last run stopped early on an unexpected error",
                    "detail": f"{h[-1]['crashed']}. What it had done by then was saved; see the run's log for where it stopped."})
    if h:
        # Every listed embedding model down: one entry, in place of one per model and one per stage that needs vectors.
        retired = h[-1].get("retired") or {}
        embeds = [m for m in h[-1].get("embed_list") or [] if isinstance(m, str)]
        folded = set(embeds) if embeds and all(m in retired for m in embeds) else set()
        if folded:
            first = retired[embeds[0]] or {}
            since = min(str((retired[m] or {}).get("down_since") or "?")[:10] for m in embeds)
            out.append({"key": "embed-down", "title": f"No embedding model has answered since {since}",
                        "detail": f"All {len(embeds)} embedding models in config/seeds.yaml are unavailable at NVIDIA (latest for {embeds[0]}: "
                                  f"{first.get('reason') or 'no reason given'}). Discoveries are still read; the word index proposes their "
                                  "links, which the chat models judge and confirm as usual, and each is placed beside the discoveries it is "
                                  f"linked to. {embeds[0]} is re-checked once a day; when it answers, what waits is embedded and placed by "
                                  "meaning, with nothing re-embedded. Stages that need vectors (taste, policy, migration) wait until then."})
        for k in sorted((h[-1].get("skipped") or {}).keys()):
            run = _run_streak(h, k)
            why = h[-1]["skipped"][k]
            if folded and str(why or "").startswith("EmbeddingDown"):
                continue
            if run >= SKIP_STREAK:
                out.append({"key": f"skip:{k}", "title": f"The '{k}' stage has been skipped in the last {run} runs",
                            "detail": f"Latest reason: {why}" if why else "No reason was recorded."})
        for m, why in sorted(retired.items()):
            if m in folded:
                continue
            out.append({"key": f"retired:{m}", "title": f"Model {m} has been unavailable for a week and was retired",
                        "detail": f"Unavailable since {str((why or {}).get('down_since'))[:10]}: {(why or {}).get('reason') or 'no reason given'}. "
                                  "Runs use the next model on its list and re-check this one once a day; it returns by itself if it "
                                  "answers again. To stop the daily re-check, remove it from config/seeds.yaml → models."})
        empty = empty_streak(h)
        if empty >= EMPTY_STREAK:
            out.append({"key": "empty", "title": f"The last {empty} runs added no discoveries", "detail": empty_cause(h, empty)})
        dropped = _scheduled_runs(h, now)
        if dropped is not None:
            n, planned = dropped
            if n < planned * DROPPED_SHARE:
                out.append({"key": "dropped", "title": f"GitHub started only {n} of the {planned} scheduled runs planned in the last {DROPPED_WINDOW_H} hours",
                            "detail": "GitHub runs scheduled workflows on a best-effort basis and drops many on busy hours; the backup "
                                      "slots catch some of them. Fewer runs means fewer discoveries, not wrong ones. The timer in ops/timer "
                                      "(a free Cloudflare Worker) starts every planned slot on time; see ops/timer/README.md. A run "
                                      "can also be started by hand from the Actions tab (curiosity-engine → Run workflow)."})
        slow = [r for r in h[-SLOW_OF[1]:] if (r.get("secs") or 0) >= SLOW_SECS]
        if len(slow) >= SLOW_OF[0]:
            out.append({"key": "slow", "title": f"{len(slow)} of the last {min(len(h), SLOW_OF[1])} runs hit the time limit for model calls",
                        "detail": "Usually a slow or unavailable model service. Runs still save, but later stages may be cut short."})
    return out


def empty_streak(h):
    n = 0
    for r in reversed(h):
        if r.get("added", 0):
            break
        n += 1
    return n


def empty_cause(h, n):
    """Why the last n runs added nothing, when the runs recorded it; otherwise the usual suspects."""
    runs = h[-n:] if n else []
    waited = sum(1 for r in runs if r.get("read_waited"))
    stopped = sum(1 for r in runs if r.get("read_stopped"))
    crashed = sum(1 for r in runs if str(r.get("crashed") or "").startswith("RuntimeError: NIM"))
    found = []
    if waited:
        found.append(f"in {waited} no embedding model answered, so reading waited")
    if stopped:
        found.append(f"in {stopped} no reading model answered")
    if crashed:
        found.append(f"in {crashed} a model's error stopped the run")
    if found:
        said = ", ".join(found[:-1]) + (" and " if len(found) > 1 else "") + found[-1]
        return (f"Searches still ran, but of these {n} runs {said}. The models are NVIDIA's (free tier): "
                "see the runs' logs for their errors. The check-key workflow, started by hand with its model check ticked, "
                "lists every model that answers this key; config/seeds.yaml → models sets which are used, in order.")
    return "Searches may be returning nothing new, triage may be too strict, or reading may be failing."


def gate(history, every=GATE_RUNS):
    """(fail this run?, empty streak): once the runs have added nothing for `every` runs, and every `every` runs after,
    so a day with nothing added ends in one failed run, which GitHub reports by email, and not in a day of them."""
    n = empty_streak([r for r in history if isinstance(r, dict)])
    return n >= every and (n - every) % every == 0, n


def _scheduled_runs(h, now=None):
    """(scheduled runs in the window, planned) — or None while the history is too short to tell."""
    from datetime import datetime, timedelta, timezone

    def when(r):
        try:
            t = datetime.fromisoformat(str(r.get("started") or r.get("at")).replace("Z", "+00:00"))
            return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    now = now or datetime.now(timezone.utc)
    times = [(when(r), r) for r in h]
    times = [(t, r) for t, r in times if t]
    if not times or min(t for t, _ in times) > now - timedelta(hours=DROPPED_WINDOW_H):
        return None
    n = sum(1 for t, r in times if t >= now - timedelta(hours=DROPPED_WINDOW_H) and r.get("trigger") == "schedule")
    return n, PLANNED_PER_DAY * DROPPED_WINDOW_H // 24


def _run_streak(h, stage):
    n = 0
    for r in reversed(h):
        if stage not in (r.get("skipped") or {}):
            break
        n += 1
    return n


def stage_status(last):
    """Explain research completeness independently of the CI process exit status."""
    skipped = last.get("skipped") or {}
    stages = {name: dict(value) for name, value in (last.get("stage_status") or {}).items()}
    for name, seconds in (last.get("stages") or {}).items():
        stages.setdefault(name, {"status": "completed"})
        stages[name].setdefault("duration_seconds", seconds)
    for name, reason in skipped.items():
        stages[name] = {"status": "deferred", "reason": reason,
                        "duration_seconds": (last.get("stages") or {}).get(name)}
    pending = int(last.get("vec_backlog", last.get("vec_waiting", 0)) or 0)
    recovery = last.get("recovery") or {}
    question_backlog = int(last.get("question_backlog", 0) or 0)
    if last.get("crashed"):
        state = "failed"
    elif skipped or any(s.get("status") == "deferred" for s in stages.values()) or last.get("budget_hit") or pending or last.get("read_stopped") or last.get("read_waited") or recovery.get("pending") or recovery.get("needs_review") or question_backlog:
        state = "degraded"
    else:
        state = "healthy"
    return {"status": state, "stages": stages, "embedding_backlog": pending,
            "skipped_count": len(skipped), "recovery": recovery, "question_backlog": question_backlog,
            "secondary_indexed": int(last.get("secondary_indexed", 0) or 0), "publication_safe": not bool(last.get("crashed"))}


def report(problems, history, failed=None):
    last = history[-1] if history else {}
    cycle = stage_status(last) if last else {"status": "unknown", "stages": {},
                                           "embedding_backlog": 0, "skipped_count": 0,
                                           "publication_safe": False}
    return {"checked": iso(), "ok": not problems and cycle["status"] == "healthy",
            "status": cycle["status"], "research": cycle,
            "problems": problems, "runs_seen": len(history),
            "last_run": last.get("at"), "last_url": failed or last.get("gh_url")}


def body(rep):
    lines = ["The engine's health check found a pattern that one bad run would not show.", ""]
    for p in rep["problems"]:
        lines += [f"- **{p['title']}.** {p['detail']}"]
    lines += ["", f"Last run: {rep.get('last_url') or rep.get('last_run') or 'unknown'}",
              "", "This issue is updated after each run and closed automatically when the problems clear. "
              "It is written by the engine, not by the site's owner, so Wren does not read it as a reply."]
    return "\n".join(lines)


def sync_issue(rep):
    """Open, update or close the one health issue. Needs GITHUB_TOKEN and GITHUB_REPOSITORY; silently does nothing without."""
    token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not (token and repo):
        return "no GitHub token: issue not touched"
    import requests

    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    api = f"https://api.github.com/repos/{repo}"
    r = s.get(f"{api}/issues", params={"state": "open", "labels": LABEL, "per_page": 5}, timeout=30)
    r.raise_for_status()
    open_ = [i for i in r.json() if "pull_request" not in i]
    if rep["problems"]:
        if open_:
            s.patch(f"{api}/issues/{open_[0]['number']}", json={"body": body(rep)}, timeout=30).raise_for_status()
            return f"updated issue #{open_[0]['number']}"
        r = s.post(f"{api}/issues", json={"title": TITLE, "body": body(rep), "labels": [LABEL]}, timeout=30)
        r.raise_for_status()
        return f"opened issue #{r.json()['number']}"
    for i in open_:
        s.post(f"{api}/issues/{i['number']}/comments", json={"body": "All clear after the latest run. Closing."}, timeout=30)
        s.patch(f"{api}/issues/{i['number']}", json={"state": "closed"}, timeout=30).raise_for_status()
    return f"closed {len(open_)} issue(s)" if open_ else "all clear"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=DATA)
    ap.add_argument("--failed", nargs="?", const="this run", default=None, help="the run failed (optionally: its URL)")
    ap.add_argument("--site-failed", default=None, help="the site did not build with this run's data (its URL)")
    ap.add_argument("--no-issue", action="store_true")
    ap.add_argument("--gate", action="store_true", help="only: exit 1 when this run should be marked failed (see gate)")
    a = ap.parse_args(argv)
    history = (read_json(os.path.join(a.data, "state.json"), {}) or {}).get("history") or []
    if a.gate:
        hit, n = gate(history)
        if hit:
            h = [r for r in history if isinstance(r, dict)]
            print(f"::error::The last {n} runs added no discoveries. {empty_cause(h, n)} This run's data was saved; it is marked "
                  "failed so that GitHub reports it. The engine-health issue and the Observatory page say the same.")
            return 1
        print(f"gate: {n} runs in a row added nothing" if n else "gate: the last run added discoveries")
        return 0
    probs = check(history, a.failed, a.site_failed)
    rep = report(probs, history, a.failed or a.site_failed)
    if rep["status"] == "degraded" and not probs:
        rep["problems"].append({"key": "degraded", "title": "The latest research cycle was incomplete",
                                 "detail": f"{rep['research']['skipped_count']} stages deferred; "
                                           f"{rep['research']['embedding_backlog']} embeddings waiting."})
    rep["ok"] = not rep["problems"] and rep["status"] == "healthy"
    write_json(os.path.join(a.data, "health.json"), rep)
    print(f"health: {'all clear' if not probs else '; '.join(p['title'] for p in probs)}")
    if not a.no_issue:
        try:
            print(f"health: {sync_issue(rep)}")
        except Exception as e:  # noqa: BLE001 — the check must never fail the run
            print(f"::warning::health issue not updated: {type(e).__name__}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
