"""Decide what a scheduled run should do, so the engine keeps its pace when GitHub drops or delays scheduled jobs.

GitHub runs scheduled workflows on a best-effort basis: on busy hours a job can start hours late or not at all.
The workflow therefore has backup slots between the planned ones. This prints one word for the workflow:
  skip   another run started too recently (a delayed run and its backup must not both spend the day's budget)
  full   a full run is due (the planned one, or a light or backup slot standing in for a full run that never came)
  light  a light run
Usage: python -m engine.pace full|light|backup. Reads data/state.json only; no network, no model calls."""
import sys
from datetime import datetime, timezone

from .store import DATA
from .util import read_json
import os

MIN_GAP_H = {"full": 1.5, "light": 1.5, "backup": 3.0}   # hours since the last run started
FULL_DUE_H = 14                                          # a light or backup slot runs as full past this
FULL_SKIP_H = 6                                          # a full slot is skipped if a full run started this recently
JUST_STARTED_H = 0.5                                     # ...or any run started this recently (a duplicate start)


def hours_since(iso):
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return (datetime.now(timezone.utc) - (t if t.tzinfo else t.replace(tzinfo=timezone.utc))).total_seconds() / 3600
    except (TypeError, ValueError):
        return 1e9


def decide(slot, history):
    runs = [h for h in history if isinstance(h, dict) and (h.get("started") or h.get("at"))]
    last = runs[-1] if runs else None
    full = [h for h in runs if h.get("mode") == "full"]
    if slot == "full":
        # The planned full run reads the new arXiv announcement. A delayed light or backup run just before it must not
        # swallow it: skip only when a full run already started in the last few hours, or any run moments ago.
        if full and hours_since(full[-1].get("started") or full[-1].get("at")) < FULL_SKIP_H:
            return "skip"
        if last and hours_since(last.get("started") or last.get("at")) < JUST_STARTED_H:
            return "skip"
        return "full"
    if last and hours_since(last.get("started") or last.get("at")) < MIN_GAP_H.get(slot, 3.0):
        return "skip"
    if not full or hours_since(full[-1].get("started") or full[-1].get("at")) >= FULL_DUE_H:
        return "full"
    return "light"


if __name__ == "__main__":
    slot = sys.argv[1] if len(sys.argv) > 1 else "backup"
    st = read_json(os.path.join(DATA, "state.json"), {}) or {}
    print(decide(slot, st.get("history") or []))
