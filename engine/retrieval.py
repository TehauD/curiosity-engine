"""Provider-independent sparse feature-hashed text embeddings.

A separate, versioned lexical vector space, never a substitute for NVIDIA
semantic vectors, their thresholds, novelty, atlas, or learned taste.
No network, extra dependencies, or downloaded model. The same transform
is used for documents and queries; only candidate retrieval is authorized.
"""
from collections import Counter
import hashlib
import math
import re

from .util import read_json, write_json

MODEL = "local/hash-word-bigram-v1-32768"
DIM = 32768
STOP = set("the a an of and or to in on for with by from is are was were be this that it as at not we they our their".split())


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def text_of(it):
    return " ".join([it.get("title") or "", it.get("summary") or "",
                     " ".join(it.get("concepts") or []), " ".join(it.get("key_claims") or [])])


def embed(text):
    words = [w for w in re.findall(r"[^\W_]+", text.casefold(), re.UNICODE) if w not in STOP and len(w) > 1][:1500]
    counts = Counter(words + [a + " " + b for a, b in zip(words, words[1:])])
    v = Counter()
    for term, n in sorted(counts.items()):
        h = hashlib.blake2b(term.encode(), digest_size=8).digest()
        v[str(int.from_bytes(h, "big") % DIM)] += (1 if h[0] & 128 else -1) * (1 + math.log(n))
    norm = math.sqrt(sum(x*x for x in v.values()))
    return {k: round(x/norm, 7) for k, x in sorted(v.items()) if x} if norm else {}


def similarity(a, b):
    if len(a) > len(b):
        a, b = b, a
    return sum(x*b.get(k, 0) for k, x in a.items())


class Index:
    def __init__(self, corpus):
        self.path = corpus._p("retrieval.json")
        saved = read_json(self.path, {}) or {}
        self.rows = saved.get("items", {}) if saved.get("model") == MODEL else {}
        self.update(corpus.items)

    def update(self, items):
        current = {}
        for iid, it in sorted(items.items()):
            if not isinstance(it.get("summary"), str) or not it["summary"].strip():
                continue
            txt = text_of(it)
            key = digest(txt)
            old = self.rows.get(iid) or {}
            current[iid] = old if old.get("hash") == key else {"hash": key, "vector": embed(txt)}
        self.rows = current
        waiting = sorted((it for it in items.values() if it["id"] in current and it.get("vec_wait")),
                         key=lambda it: (it.get("vec_wait") or "", it["id"]), reverse=True)
        self.suggestions = {it["id"]: self.nearest(text_of(it), exclude={it["id"]})
                            for it in waiting[:32]}

    def save(self):
        write_json(self.path, {"model": MODEL, "dimensions": DIM, "items": self.rows, "suggestions": self.suggestions})

    def nearest(self, text, exclude=(), limit=3, eligible=None):
        query = embed(text)
        skip = set(exclude)
        scores = [(iid, similarity(query, row["vector"])) for iid, row in self.rows.items()
                  if iid not in skip and (eligible is None or iid in eligible)]
        return [(iid, round(sc, 4)) for iid, sc in sorted(scores, key=lambda x: (-x[1], x[0]))[:limit] if sc >= 0.15]
