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


def verdict(l):
    """"confirmed" when the second family found a link of the same kind, "disputed" when it found none or one of
    another kind, "pending" before it has been asked."""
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
