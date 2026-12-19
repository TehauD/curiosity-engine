"""Check the numbers in a machine-written note against the source text it was written from.

A model that summarises a paper can slip: a 34% becomes 43%, a sample of 120 becomes 1,200, a figure from a related
paper creeps in. Words are hard to check without another model, but numbers are not: every number in a key claim,
finding or summary should appear somewhere in the text the engine read. A number that does not is flagged on the
discovery's page, so a reader knows to check that sentence against the original. A flag means "not found in the text
the engine read", not "wrong": tables, figures and sections the engine did not read can hold the number."""
import re

from .util import iso

WORDS = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                         "fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
WORDS.update({"thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70", "eighty": "80", "ninety": "90",
              "hundred": "100", "thousand": "1000", "million": "1000000", "billion": "1000000000", "dozen": "12"})
# Units that scale a number: thousands and millions, and the geologist's ka / kyr, Ma / Myr and Ga / Gyr, so "8.2 ka" in
# a paper and "8,200 years" in a note are recognised as the same figure.
SCALE = {"thousand": 1e3, "k": 1e3, "million": 1e6, "billion": 1e9, "bn": 1e9, "trillion": 1e12,
         "ka": 1e3, "kyr": 1e3, "kyrs": 1e3, "ma": 1e6, "myr": 1e6, "myrs": 1e6, "ga": 1e9, "gyr": 1e9, "gyrs": 1e9}
NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(?:\s*(thousand|million|billion|trillion|bn|kyrs?|ka|myrs?|ma|gyrs?|ga|k)\b)?", re.I)
FIELDS = (("key_claims", "Key claim"), ("findings", "Finding"))
# The checker's version. Raise it when it learns a new way a number is written, and flagged discoveries are checked again.
V = 3
# A number right after one of these words points into the paper (Section 3.2, Figure 5, Eq. 4): a place, not a quantity.
REF = re.compile(r"(?:\b(?:sections?|sec|figures?|figs?|tables?|tab|equations?|eqs?|appendix|chapter|theorem|lemma|corollary|"
                 r"proposition|algorithm|step|line|row|column|panel)\.?|§)\s*$", re.I)
# Names with a number inside them: a transient (AT2017gfo, SN2011fe) or an event code (GW170817, GRB 170817A).
GLUED = re.compile(r"(?<=[A-Za-z])(\d{2,})")
EVENT = re.compile(r"\b[A-Z]{1,4}[ -]?(\d{2})(\d{2})(\d{2})[A-Za-z]?\b")


def _val(num, scale=None):
    v = float(num.replace(",", ""))
    return v * SCALE.get((scale or "").lower(), 1)


def numbers(text):
    """The numbers in a piece of text, as values. Single digits are left out of claims (they are usually counts the
    source spells as words, or list labels); identifiers such as SU(2), 3D or GPT-4 are left out too."""
    out = []
    for m in NUM.finditer(text or ""):
        a, b = m.span()
        after = text[b:b + 1]
        before = text[max(0, a - 1):a]
        if (before and before in "-(/^_") or (after.isalpha() and not m.group(2)):
            continue  # part of a name: SU(2), GPT-4, 3D, x^2
        if REF.search(text[max(0, a - 16):a]):
            continue  # a pointer into the paper: Section 3.2, Figure 5
        out.append((m.group(0).strip(), _val(m.group(1), m.group(2))))
    return out


def source_values(text):
    """Every value the source text states, digits or words, including percent/fraction forms of the same number."""
    t = re.sub(r"(\d)\s*[   ]\s*(\d{3})\b", r"\1\2", text or "")  # 10 000 → 10000
    vals = {v for _, v in numbers_all(t)}
    # A year or count written inside a name still counts: "the 2017 merger" for AT2017gfo or GW170817.
    vals |= {float(g) for g in GLUED.findall(t)}
    for yy, mm, dd in EVENT.findall(t):
        if 1 <= int(mm) <= 12 and 1 <= int(dd) <= 31:
            vals.add(float((1900 if int(yy) > 70 else 2000) + int(yy)))
    for w in re.findall(r"[a-z]+", t.lower()):
        if w in WORDS:
            vals.add(float(WORDS[w]))
    more = set()
    for v in vals:
        more |= {round(v * 100, 6), round(v / 100, 6)}  # 0.34 ↔ 34%
    return {round(v, 6) for v in vals} | more


def numbers_all(text):
    return [(m.group(0), _val(m.group(1), m.group(2))) for m in NUM.finditer(text or "")]


def _found(v, have):
    if round(v, 6) in have:
        return True
    # Rounding: the note may say 34% where the paper says 33.8%, or 1.2 million for 1,234,567.
    for h in have:
        if h and abs(h - v) / max(abs(h), abs(v)) <= 0.02 and len(str(int(abs(v)))) == len(str(int(abs(h)))):
            return True
    return False


def check(it, text, against):
    """Compare the numbers in a discovery's claims, findings and summary with the source text. Returns a record for
    it["claim_check"]: how many numbers were checked, and each statement with a number the text does not hold."""
    if not (text or "").strip():
        return {"checked": iso(), "v": V, "against": None, "numbers": 0, "found": 0, "missing": []}
    have = source_values(text)
    total = found = 0
    missing = []
    stmts = [(f, i, s) for f, _ in FIELDS for i, s in enumerate(it.get(f) or [])] + [("summary", 0, it.get("summary") or "")]
    for field, i, s in stmts:
        nums = [(raw, v) for raw, v in numbers(s) if v >= 10 or "." in raw]
        miss = [raw for raw, v in nums if not _found(v, have)]
        total += len(nums)
        found += len(nums) - len(miss)
        if miss:
            missing.append({"field": field, "i": i, "numbers": list(dict.fromkeys(miss))})
    return {"checked": iso(), "v": V, "against": against, "numbers": total, "found": found, "missing": missing}


def flagged(it, field, i):
    """The numbers the check could not find in one statement, or []."""
    for m in (it.get("claim_check") or {}).get("missing") or []:
        if m.get("field") == field and m.get("i") == i:
            return m.get("numbers") or []
    return []


# ── tracing claims to the passage that supports them ──────────────────
# Each key claim is traced to one sentence of the source text: the reading model copies it, and the engine checks that
# it is there word for word. A quote that is not in the text is the clearest sign a model made something up, so it is
# kept and shown as such, never silently dropped. The check is exact apart from case, spacing, and curly quotes and
# dashes; a quote with an ellipsis must have every part in the text, in order.
FOLD = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "−": "-",
                      " ": " ", " ": " ", " ": " "})
TRACE_V = 1
MIN_WORDS = 5   # a shorter "quote" is a phrase, not a passage: too little to show that a claim is supported


def _fold(s):
    return re.sub(r"\s+", " ", (s or "").translate(FOLD).lower()).strip()


def sections(text):
    """[(section name, text)] of a source text as the engine reads it: the abstract, then the full text's "## " sections."""
    t = text or ""
    if "FULL TEXT (selected sections)" in t:
        head, body = t.split("FULL TEXT (selected sections)", 1)
        out = [("abstract", head.replace("ABSTRACT", "", 1))]
        parts = re.split(r"(?m)^## (.+)$", body)
        out += [(name.strip(), part) for name, part in zip(parts[1::2], parts[2::2])]
        return out
    return [("", t)]


def locate(quote, text):
    """The name of the section of `text` holding `quote` ("" when the text has no sections), or None when it is not there."""
    q = _fold(quote).strip(" \"'")
    q = re.sub(r"[.;:,]$", "", q)
    parts = [p.strip(" .,;") for p in re.split(r"\.{3}|…|\[\.\.\.\]", q)]
    parts = [p for p in parts if p]
    if len(" ".join(parts).split()) < MIN_WORDS:
        return None
    for name, body in sections(text):
        b, at = _fold(body), 0
        for p in parts:
            at = b.find(p, at)
            if at < 0:
                break
            at += len(p)
        else:
            return name
    return None


def support(key_claims, quotes, text, against):
    """A record for it["claim_support"]: for each key claim, in order, the quote offered for it, whether it is in the
    source text word for word, and in which section."""
    quotes = quotes if isinstance(quotes, list) else []
    items = []
    for i, _ in enumerate(key_claims or []):
        q = quotes[i] if i < len(quotes) and isinstance(quotes[i], str) else ""
        q = re.sub(r"\s+", " ", q).strip()[:600]
        where = locate(q, text) if q else None
        items.append({"quote": q, "found": where is not None, **({"section": where} if where else {})})
    return {"checked": iso(), "v": TRACE_V, "against": against if (text or "").strip() else None, "items": items}
