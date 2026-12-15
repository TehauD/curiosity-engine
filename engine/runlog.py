"""Run records for the site's Runs page: per-stage timing, the GitHub Actions context, and a scrubbed copy of
the console log. The repository and its Actions logs are public already; this only makes them easier to read."""
import json
import os
import re
import sys
import time
from contextlib import contextmanager

KEEP_RUNS = 40          # logs kept in data/runlog.json
MAX_LINES = 260         # lines kept per run (head and tail if longer)
_SECRET = [
    (re.compile(r"nvapi-[A-Za-z0-9_\-]+"), "nvapi-•••"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+"), r"\1•••"),
    (re.compile(r"(?i)((?:api[_-]?key|token|secret|password)\s*[=:]\s*)\S+"), r"\1•••"),
]


# The secrets the workflow hands the engine: their exact values are removed from saved logs whatever the text around
# them looks like (the repository is public, and GitHub's own masking covers only its Actions logs, not data files).
SECRET_ENV = ("NVIDIA_API_KEY", "SEMANTIC_SCHOLAR_API_KEY", "OPENALEX_API_KEY", "GITHUB_TOKEN")


def scrub(line):
    for name in SECRET_ENV:
        v = (os.environ.get(name) or "").strip()
        if len(v) >= 8:
            line = line.replace(v, "•••")
    for rx, rep in _SECRET:
        line = rx.sub(rep, line)
    return line


class Tee:
    """Mirror stdout into a buffer of lines, so the run's log can be saved with the data."""

    def __init__(self, stream):
        self.stream, self.lines, self._part, self.t0 = stream, [], "", time.time()

    def write(self, s):
        self.stream.write(s)
        self._part += s
        while "\n" in self._part:
            line, self._part = self._part.split("\n", 1)
            self.lines.append((round(time.time() - self.t0, 1), scrub(line.rstrip())[:400]))
        return len(s)

    def flush(self):
        self.stream.flush()

    def __getattr__(self, k):
        return getattr(self.stream, k)


def start():
    tee = Tee(sys.stdout)
    sys.stdout = tee
    return tee


def github():
    """Where this run lives on GitHub (empty when run locally)."""
    rid, repo = os.environ.get("GITHUB_RUN_ID"), os.environ.get("GITHUB_REPOSITORY")
    if not (rid and repo and rid.isdigit() and re.fullmatch(r"[\w.-]+/[\w.-]+", repo)):
        return {"trigger": "local"}
    # A run started by the timer (ops/timer) arrives as workflow_dispatch but stands in for a scheduled slot.
    timer = os.environ.get("CE_TRIGGER") == "timer"
    return {"trigger": "schedule" if timer else {"schedule": "schedule", "workflow_dispatch": "manual"}.get(os.environ.get("GITHUB_EVENT_NAME", ""), "other"),
            **({"via": "timer"} if timer else {}),
            "gh_run": int(rid), "gh_url": f"https://github.com/{repo}/actions/runs/{rid}",
            "attempt": int(os.environ.get("GITHUB_RUN_ATTEMPT", "1") or 1)}


class Timer:
    def __init__(self):
        self.secs = {}

    @contextmanager
    def __call__(self, name):
        t = time.time()
        try:
            yield
        finally:
            self.secs[name] = round(self.secs.get(name, 0) + time.time() - t, 1)


def save(data_dir, at, tee, keep=KEEP_RUNS):
    """Append this run's log to data/runlog.json, keeping the most recent runs."""
    if tee is None:
        return
    lines = tee.lines
    if len(lines) > MAX_LINES:
        half = MAX_LINES // 2
        lines = lines[:half] + [(lines[half][0], f"… {len(lines) - MAX_LINES} lines omitted …")] + lines[-half:]
    path = os.path.join(data_dir, "runlog.json")
    try:
        with open(path, encoding="utf-8") as f:
            logs = json.load(f)
    except (OSError, ValueError):
        logs = []
    logs = [l for l in logs if l.get("at") != at][-(keep - 1):] + [{"at": at, "lines": [[t, s] for t, s in lines]}]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(logs, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)
