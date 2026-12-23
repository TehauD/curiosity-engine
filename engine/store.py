"""The corpus lives in plain JSON files under data/, versioned by git."""
import glob
import os

from .util import iso, read_json, short_hash, today, vec_decode, write_json

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")


class Corpus:
    def __init__(self, root=DATA):
        self.root = root
        self.items = {}
        for p in glob.glob(os.path.join(root, "items", "*.json")):
            it = read_json(p)
            self.items[it["id"]] = it
        self.seen = read_json(self._p("seen.json"), {})
        self.questions = read_json(self._p("questions.json"), [])
        self.state = read_json(self._p("state.json"), {"runs": 0})
        self.dialogue = read_json(self._p("dialogue.json"), [])  # Wren's conversation with the site's owner
        self.leaps = read_json(self._p("leaps.json"), {})  # uncharted connections (engine/leaps.py)
        self.trends = read_json(self._p("trends.json"), {})  # rising fields (engine/forecast.py)
        self.thesis = read_json(self._p("thesis.json"), {})
        self.reviews = read_json(self._p("reviews.json"), {})  # the owner's blind reviews of link pairs: the yardstick for linking
        self.ingenuity = read_json(self._p("ingenuity.json"), {})  # discoveries sorted by capability (config/ingenuity.json)  # the working thesis and its history (engine/thesis.py)
        self.recovery = read_json(self._p("recovery.json"), {}) or {}
        self._dirty_items = set()

    def _p(self, *parts):
        return os.path.join(self.root, *parts)

    # ── items ──────────────────────────────────────────────────
    @staticmethod
    def item_id(url):
        return short_hash(url, 12)

    def is_seen(self, url):
        return self.item_id(url) in self.seen or self.item_id(url) in self.items

    def mark_seen(self, url):
        self.seen.setdefault(self.item_id(url), today())

    def add_item(self, item):
        self.items[item["id"]] = item
        self._dirty_items.add(item["id"])

    def touch(self, item_id):
        self._dirty_items.add(item_id)

    def vectors(self, model):
        """(ids, matrix) for items embedded with `model`."""
        import numpy as np

        ids, vecs = [], []
        for it in self.items.values():
            if it.get("vec") and it.get("embed_model") == model:
                ids.append(it["id"])
                vecs.append(vec_decode(it["vec"]))
        return ids, (np.vstack(vecs) if vecs else np.zeros((0, 1), dtype="float32"))

    # ── questions ──────────────────────────────────────────────
    def add_question(self, text, why="", queries=None, origin=None):
        qid = "q-" + short_hash(text.lower(), 8)
        if any(q["id"] == qid for q in self.questions):
            return None
        q = {"id": qid, "text": text.strip(), "why": why, "queries": (queries or [text])[:3],
             "status": "open", "created": iso(), "origin": origin, "evidence": [],
             "last_searched": None, "answer": None}
        self.questions.append(q)
        return q

    def open_questions(self):
        return [q for q in self.questions if q["status"] == "open"]

    # ── persistence ────────────────────────────────────────────
    def save_recovery(self):
        write_json(self._p("recovery.json"), self.recovery)

    def checkpoint_item(self, item):
        self.add_item(item)
        write_json(self._p("items", f"{item['id']}.json"), item)

    def save(self):
        self.save_recovery()
        for iid in self._dirty_items:
            write_json(self._p("items", f"{iid}.json"), self.items[iid])
        self._dirty_items.clear()
        write_json(self._p("seen.json"), self.seen)
        write_json(self._p("questions.json"), self.questions)
        write_json(self._p("state.json"), self.state)
        if self.trends:
            write_json(self._p("trends.json"), self.trends)
        if self.leaps:
            write_json(self._p("leaps.json"), self.leaps)
        if self.thesis:
            write_json(self._p("thesis.json"), self.thesis)
        if self.ingenuity:
            write_json(self._p("ingenuity.json"), self.ingenuity)
        if self.dialogue:
            write_json(self._p("dialogue.json"), self.dialogue)
        if self.reviews:
            write_json(self._p("reviews.json"), self.reviews)

    def save_digest(self, date, digest):
        write_json(self._p("digests", f"{date}.json"), digest)

    def load_digest(self, date):
        return read_json(self._p("digests", f"{date}.json"))

    def save_reflection(self, date, refl):
        write_json(self._p("reflections", f"{date}.json"), refl)

    def write_meta(self, cfg):
        """Site metadata for the stdlib-only site builder (which can't read YAML)."""
        prev = read_json(self._p("meta.json"), {}) or {}
        ids = {t["id"] for t in cfg["topics"]}
        # The names of domains that left the list, kept for good, so a re-filed discovery can say where it came from.
        former = {k: v for k, v in (prev.get("topics_former") or {}).items() if k not in ids}
        former.update({t["id"]: t.get("name") or t["id"] for t in prev.get("topics") or [] if isinstance(t, dict) and t.get("id") and t["id"] not in ids})
        write_json(self._p("meta.json"), {
            "site": cfg["site"],
            # In colour-slot order, so a domain's place in the list is its colour on the site (see config: color).
            "topics": [{k: t.get(k) for k in ("id", "name", "description", "queries", "feeds", "color")}
                       for _, t in sorted(enumerate(cfg["topics"]), key=lambda kt: (kt[1].get("color", kt[0]), kt[0]))],
            "topics_merged": dict(cfg.get("topics_merged") or {}),
            "topics_former": former,
            # Parameters shown on the Methods page, so readers can see exactly how the corpus is made.
            "params": {k: cfg.get(k) for k in ("sources", "budget", "currency", "linking", "reflection", "learning", "deepen", "models", "modes", "autotune", "persona", "leaps", "rising", "thesis")},
        })
