"""Human-authored replication ledger. A plan is not an executed experiment.

Usage: python -m engine.experiments --data data plan ITEM --hypothesis ... --metric ...
       --criterion ... --protocol ... --environment ... --revision ...
       python -m engine.experiments --data data record EXPERIMENT --outcome inconclusive
       --observed ... --artifact https://... --notes ...
No third-party code is downloaded or run by this module.
"""
import argparse
import hashlib
import json
import re

from .store import Corpus, DATA
from .util import iso, norm_url, read_json, write_json

OUTCOMES = ("reproduced", "not_reproduced", "inconclusive", "failed")
FIELDS = ("hypothesis", "metric", "criterion", "protocol", "environment", "revision")



def load(corpus):
    return read_json(corpus._p("experiments.json"), {}) or {}


def require(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must not be empty")
    return value.strip()


def plan(corpus, iid, **fields):
    item = corpus.items.get(iid)
    if not item or not isinstance(item.get("summary"), str) or not item["summary"].strip():
        raise ValueError("a complete discovery is required")
    spec = {k: require(fields.get(k), k) for k in FIELDS}
    eid = "exp-" + hashlib.sha256(json.dumps([iid, spec], sort_keys=True).encode()).hexdigest()[:16]
    rows = load(corpus)
    if eid not in rows:
        rows[eid] = {"id": eid, "item": iid, "created": iso(), "status": "planned",
                     "plan": spec, "results": [], "source": item["url"]}
        write_json(corpus._p("experiments.json"), rows)
    return eid


def record(corpus, eid, outcome, observed, artifact, notes):
    if outcome not in OUTCOMES:
        raise ValueError("invalid outcome")
    observed = require(observed, "observed result")
    notes = require(notes, "notes")
    artifact = norm_url(artifact)
    if not artifact:
        raise ValueError("an HTTP(S) evidence artifact URL is required")
    rows = load(corpus)
    if eid not in rows:
        raise ValueError("unknown experiment; register a plan first")
    row = rows[eid]
    result = {"at": iso(), "outcome": outcome, "observed": observed, "artifact": artifact,
              "notes": notes, "reported_by": "operator"}
    row["results"].append(result)
    row["status"] = "results_reported"
    write_json(corpus._p("experiments.json"), rows)
    return row


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", default=DATA)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("plan")
    p.add_argument("item")
    for k in FIELDS:
        p.add_argument("--" + k, required=True)
    r = commands.add_parser("record")
    r.add_argument("experiment")
    r.add_argument("--outcome", required=True, choices=OUTCOMES)
    for k in ("observed", "artifact", "notes"):
        r.add_argument("--" + k, required=True)
    args = parser.parse_args(argv)
    c = Corpus(args.data)
    try:
        if args.command == "plan":
            print(plan(c, args.item, **{k: getattr(args, k) for k in FIELDS}))
        else:
            print(json.dumps(record(c, args.experiment, args.outcome, args.observed, args.artifact, args.notes), indent=2))
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
