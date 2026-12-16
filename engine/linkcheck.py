"""When a written link counts, and the statistics that describe how links are found. Standard library only: the site
build imports it too, so the engine and the pages apply one rule.

A link is proposed by similarity, written by one model family, and counts only when a model of another family, shown
the same pair blind among others with the same rules, also finds a link of the same kind. Similarity decides only which
pairs are asked about; it never decides whether a link stands, and it is not a measure of how strong a link is."""
import hashlib
import math

# Kinds of link that mean the same thing for agreement: building on or backing an idea; pulling against it; carrying
# a method or mechanism across fields. A second model that reads "supports" where the first read "extends" agrees that
# the two are connected and how; one that reads "contradicts" where the first read "supports" does not.
FAMILY = {"extends": "agree", "supports": "agree", "contradicts": "tension", "applies": "cross", "analogy": "cross"}


LABELS = tuple(FAMILY) + ("none",)   # what a person reviewing a pair can say: one of the kinds, or no real link


def verdict(l):
    """Whether a link counts. A person's review of the pair, where there is one, decides: a link of the same kind
    confirms it, "none" rejects it, another kind disputes it. Otherwise the two model families decide
    (model_verdict)."""
    h = l.get("human")
    if h in LABELS:
        if h == "none":
            return "rejected"
        return "confirmed" if FAMILY[h] == FAMILY.get(l.get("relation")) else "disputed"
    return model_verdict(l)


def model_verdict(l):
    """The two families' verdict, whatever a person said: "confirmed" when the second family found a link of the same
    kind, "disputed" when it found none or one of another kind, "pending" before it has been asked."""
    v = l.get("second")
    if not v:
        return "pending"
    r = v.get("relation")
    return "confirmed" if r and FAMILY.get(r) and FAMILY.get(r) == FAMILY.get(l.get("relation")) else "disputed"


def confirmed(it):
    """The links of a discovery that count: drawn on the map, counted, and used by anything that learns or reasons."""
    return [l for l in it.get("links", []) if verdict(l) == "confirmed"]


def order(a, b, salt=""):
    """A fixed pseudo-random rank for a pair, the same on every run: used to sample pairs and to shuffle them, so a
    sample is reproducible and a model cannot tell which pairs another model accepted from where they sit."""
    return hashlib.md5(f"{salt}{a}|{b}".encode()).hexdigest()


def wilson(k, n, z=1.96):
    """95% Wilson score interval for a proportion k/n: honest near 0% and 100% and with few trials. None when n is 0."""
    if not n:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def kappa(p1, a, b):
    """Cohen's kappa between two model families over all pairs asked, from what can be measured: p1, the first
    family's rate of finding a link; a, the second family's rate of finding one where the first did (every such pair
    is checked); b, its rate where the first did not (a fixed random sample is checked). The joint table is rebuilt from
    those three rates, so the sample of rejected pairs is weighted for how many rejected pairs it stands for. 1 is
    perfect agreement, 0 is what chance would give."""
    yy, ny, nn = p1 * a, (1 - p1) * b, (1 - p1) * (1 - b)   # both yes; only the second; both no
    p2 = yy + ny
    pe = p1 * p2 + (1 - p1) * (1 - p2)
    return None if pe >= 1 else ((yy + nn) - pe) / (1 - pe)


# ── a person's check ─────────────────────────────────────────────
# The models are judged against a person, not against each other. Every pair the engine has considered falls in one
# stratum; the owner reviews a fixed random sample from each, blind to what the models said. For a written link the
# question is whether a person reads a link of the same kind (precision); for a pair the engine did not link, whether
# a person finds one it missed. Each stratum is sampled at random within itself, so each rate estimates that stratum.
STRATA = {
    "confirmed": "written by one family and confirmed by the other",
    "disputed": "written by one family, not confirmed by the other",
    "pending": "written by one family, not yet checked by the other",
    "declined": "asked about and turned down by the linking model",
    "unasked": "close in meaning, but below the bar to be asked about",
}
WRITTEN = ("confirmed", "disputed", "pending")


def key(a, b):
    """A pair, whichever way round it is named."""
    return (a, b) if a < b else (b, a)


def strata(items, state):
    """{pair key: (stratum, the relation the engine wrote or "")} for every pair the engine has considered. Links are
    read from "links" and, where the site has split them off, "links_unconfirmed"."""
    out = {}
    for x in (state or {}).get("unasked_sample") or []:
        if isinstance(x, list) and len(x) >= 2 and x[0] in items and x[1] in items:
            out[key(x[0], x[1])] = ("unasked", "")
    for x in (state or {}).get("link_log") or []:
        if isinstance(x, list) and len(x) >= 4 and not x[1] and x[2] in items and x[3] in items:
            out[key(x[2], x[3])] = ("declined", "")
    for it in items.values():
        for l in (it.get("links") or []) + (it.get("links_unconfirmed") or []):
            if not l.get("back") and l.get("id") in items:
                out[key(it["id"], l["id"])] = (model_verdict(l), l.get("relation", ""))
    return out


def agrees(stratum, relation, label):
    """Whether a person's label bears the engine out: a written link of the same kind, or no link where none was written."""
    if stratum in WRITTEN:
        return label != "none" and FAMILY.get(label) == FAMILY.get(relation)
    return label == "none"


def review_sample(st, reviewed, per=4):
    """Pairs to put to a person: up to `per` not yet reviewed from each stratum, each stratum's in a fixed random
    order, then all shuffled together so their position gives nothing away. [(a, b, stratum)]."""
    pick = []
    for s in STRATA:
        pool = sorted((k for k, v in st.items() if v[0] == s and k not in reviewed), key=lambda k: order(*k, salt="review"))
        pick += [(a, b, s) for a, b in pool[:per]]
    return sorted(pick, key=lambda p: order(p[0], p[1], salt="show"))


def review_stats(reviews, st):
    """Per stratum: how many pairs a person reviewed, how many bore the engine out, and how many they read as linked.
    The latest label for a pair is the one that counts. {stratum: {"n", "agree", "linked"}}."""
    last = {}
    for r in reviews or []:
        if isinstance(r, dict) and r.get("label") in LABELS and r.get("a") and r.get("b"):
            last[key(r["a"], r["b"])] = r["label"]
    out = {s: {"n": 0, "agree": 0, "linked": 0} for s in STRATA}
    for k, lab in last.items():
        if k in st:
            s, rel = st[k]
            out[s]["n"] += 1
            out[s]["agree"] += agrees(s, rel, lab)
            out[s]["linked"] += lab != "none"
    return out
