"""Check the data files before they are saved to the repository.

A run's data is pushed after a rebase onto any newer commit, and a line-based merge can in principle leave a JSON file
that no longer parses; a run cut off mid-write can leave a file half written. Either would break every later run and
the site build. This reads every data file and checks the shapes the engine and the site rely on, and exits non-zero
(naming each problem) if anything is wrong, so the workflow refuses to push it.

    python -m engine.verify [--data DIR]
"""
import argparse
import glob
import json
import os
import sys

from .store import DATA
from .util import vec_decode

# File → the JSON type it must hold (files not listed only have to parse).
SHAPES = {"state.json": dict, "seen.json": dict, "questions.json": list, "people.json": dict, "runlog.json": list,
          "dialogue.json": list, "leaps.json": dict, "trends.json": dict, "thesis.json": dict, "ingenuity.json": dict,
          "analysis.json": dict, "meta.json": dict, "health.json": dict, "geo.json": dict, "reviews.json": dict}


def problems(root=DATA):
    import numpy as np

    out = []
    dimensions = {}
    for path in sorted(glob.glob(os.path.join(root, "**", "*.json"), recursive=True)):
        rel = os.path.relpath(path, root)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            out.append(f"{rel}: does not read as JSON ({e})")
            continue
        want = SHAPES.get(rel)
        if want and not isinstance(data, want):
            out.append(f"{rel}: should hold a JSON {want.__name__}, holds {type(data).__name__}")
        elif rel == "state.json" and not isinstance(data.get("history", []), list):
            out.append("state.json: 'history' should be a list")
        elif rel == "questions.json" and not all(isinstance(q, dict) and q.get("id") and q.get("text") for q in data):
            out.append("questions.json: every question needs an id and a text")
        elif rel.startswith("items" + os.sep):
            base = os.path.splitext(os.path.basename(rel))[0]
            if not isinstance(data, dict) or data.get("id") != base or not data.get("title") or not data.get("url"):
                out.append(f"{rel}: an item needs an id matching its file name, a title and a url")
                continue
            if data.get("vec"):
                model = data.get("embed_model")
                if not isinstance(model, str) or not model.strip():
                    out.append(f"{rel}: embedding has no model identity")
                    continue
                try:
                    vector = vec_decode(data["vec"])
                    if not vector.size or not np.isfinite(vector).all() or not np.any(vector):
                        raise ValueError("empty, zero or nonfinite vector")
                    expected = dimensions.setdefault(model, vector.size)
                    if vector.size != expected:
                        raise ValueError(f"dimension {vector.size} differs from {expected} for {model}")
                except (ValueError, TypeError, OverflowError) as e:
                    out.append(f"{rel}: invalid embedding ({e})")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=DATA)
    a = ap.parse_args(argv)
    found = problems(a.data)
    for p in found:
        print(f"::error::data check: {p}")
    print(f"data check: {'ok' if not found else f'{len(found)} problem(s)'}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
