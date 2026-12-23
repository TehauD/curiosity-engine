"""Durable reading queue. Retry selected work, not every rejected search result."""
from .util import clip, iso
from .store import Corpus

MAX_ATTEMPTS = 6
FIELDS = ("url", "title", "source", "published", "topic", "query", "question", "job",
          "meta", "discussion", "triage", "triage_model", "triage_reason", "currency",
          "arm", "pull", "watched")


def has_note(item):
    return isinstance(item.get("summary"), str) and item["summary"].strip().casefold() not in ("", "none", "null", "n/a")


class Recovery:
    def __init__(self, corpus):
        self.c = corpus
        self.rows = corpus.recovery
        self.run = int(corpus.state.get("runs", 0))

    def enqueue(self, cand, reason="selected for reading", existing_id=None):
        iid = existing_id or Corpus.item_id(cand["url"])
        if iid in self.c.items and has_note(self.c.items[iid]):
            return
        if iid not in self.rows:
            payload = {k: cand[k] for k in FIELDS if k in cand}
            # No full pages, README/card body, embeddings or model-generated scores outside
            # the explicit fields. Fresh project content is fetched when the retry runs.
            payload["text"] = clip(cand.get("text") or "", 2500)
            self.rows[iid] = {"candidate": payload, "status": "pending", "attempts": 0,
                              "next_run": self.run, "created": iso(), "reason": reason}
        return iid

    def reconcile(self):
        # Import the previous short-lived carry-over queue and discover legacy empty notes.
        for cand in self.c.state.pop("read_next", []) or []:
            if cand.get("url") and cand.get("title"):
                self.enqueue(cand, "previously carried read")
        for iid, it in sorted(self.c.items.items()):
            if has_note(it):
                self.rows.pop(iid, None)
            elif it.get("url") and it.get("title"):
                self.enqueue({"url": it["url"], "title": it.get("original_title") or it["title"],
                              "source": it.get("source", "unknown"), "topic": it.get("topic"),
                              "published": it.get("published"), "meta": it.get("biblio") or {},
                              "text": it.get("abstract") or ""}, "missing research note", iid)
        self.c.save_recovery()

    def due(self, limit):
        rows = [(iid, r) for iid, r in self.rows.items()
                if r["status"] == "pending" and r["next_run"] <= self.run]
        rows.sort(key=lambda x: (x[1]["next_run"], x[1]["created"], x[0]))
        return [(iid, dict(r["candidate"])) for iid, r in rows[:max(0, limit)]]

    def failed(self, iid, reason, terminal=False):
        r = self.rows[iid]
        r["attempts"] += 1
        r["last_attempt"] = iso()
        r["reason"] = reason  # caller gives a compact, non-sensitive categorical reason
        r["status"] = "needs_review" if terminal or r["attempts"] >= MAX_ATTEMPTS else "pending"
        r["next_run"] = self.run + min(2 ** (r["attempts"] - 1), 16)
        self.c.save_recovery()

    def complete(self, iid):
        self.rows.pop(iid, None)
        self.c.save_recovery()

    def report(self):
        return {"pending": sum(r["status"] == "pending" for r in self.rows.values()),
                "needs_review": sum(r["status"] == "needs_review" for r in self.rows.values()),
                "due": sum(r["status"] == "pending" and r["next_run"] <= self.run
                           for r in self.rows.values())}


def main(argv=None):
    import argparse
    import json
    from .store import DATA
    parser = argparse.ArgumentParser(description="Inspect and requeue durable research reads.")
    parser.add_argument("--data", default=DATA)
    parser.add_argument("command", choices=("list", "retry"))
    parser.add_argument("item", nargs="?")
    args = parser.parse_args(argv)
    q = Recovery(Corpus(args.data))
    if args.command == "list":
        print(json.dumps({iid: {k: v for k, v in row.items() if k != "candidate"} |
                         {"title": row["candidate"]["title"]} for iid, row in sorted(q.rows.items())}, indent=2))
    else:
        if args.item not in q.rows:
            parser.error("unknown recovery item")
        row = q.rows[args.item]
        row.update(status="pending", attempts=0, next_run=q.run, reason="operator requested retry")
        q.c.save_recovery()


if __name__ == "__main__":
    main()
