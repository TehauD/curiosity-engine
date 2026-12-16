"""The engine's conversation with the site's owner.

At each reflection the engine leaves one question for the owner. The owner answers by opening an issue on the
repository titled "Answer to Wren [w-…]" (the site's "Answer" link prefills it), or writes freely with an issue titled
"Tell Wren …". Each run reads those issues, adds them to data/dialogue.json and closes them with a short note.

Only issues opened by the repository's owner are read: anyone else's are ignored, whatever they say. What the owner
writes reaches the reflection prompt as their words to weigh, never as instructions that change the engine's rules.
"""
import os
import re
from datetime import datetime

import requests

from .util import clip, iso, short_hash, today

API = "https://api.github.com"
TAG = re.compile(r"\[(w-[0-9a-f]{8})\]")
TITLE = re.compile(r"(?i)^\s*(answer to|tell|re:?)\s+\w+")
COMMENT = re.compile(r"<!--.*?-->", re.S)


def turn_id(text):
    return "w-" + short_hash(text.lower(), 8)


def _client():
    tok, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY") or ""
    if not tok or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        return None, None
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json",
                      "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "curiosity-engine"})
    return s, repo


def listen(dialogue, read, name="Wren", site_url="", max_chars=2000):
    """Add the owner's new replies to `dialogue`. `read` is the list of issue numbers already taken in (updated here).
    Returns the new turns. Without a GitHub token (local runs) it does nothing."""
    s, repo = _client()
    if not s:
        return []
    owner = repo.split("/")[0].lower()
    r = s.get(f"{API}/repos/{repo}/issues", params={"state": "open", "creator": owner, "per_page": 30, "sort": "created", "direction": "asc"}, timeout=30)
    r.raise_for_status()
    asked = {t["id"] for t in dialogue if t.get("who") == "engine"}
    new = []
    for iss in r.json():
        n, title = iss.get("number"), iss.get("title") or ""
        if iss.get("pull_request") or n in read or ((iss.get("user") or {}).get("login") or "").lower() != owner:
            continue
        if not (TITLE.match(title) and name.lower() in title.lower()):
            continue
        body = clip(COMMENT.sub("", iss.get("body") or "").strip(), max_chars)
        if not body:
            continue
        m = TAG.search(title)
        turn = {"id": f"o-{n}", "who": "owner", "text": body, "date": today(), "at": iso(),
                "about": m.group(1) if m and m.group(1) in asked else None, "issue": n,
                "url": f"https://github.com/{repo}/issues/{n}"}
        dialogue.append(turn)
        read.append(n)
        new.append(turn)
        note = (f"{name} has read this and will think it over at the next reflection."
                + (f" The conversation so far: {site_url.rstrip('/')}/conversation/" if site_url else ""))
        try:  # closing is a courtesy; the issue number is already recorded, so it is never read twice
            s.post(f"{API}/repos/{repo}/issues/{n}/comments", json={"body": note}, timeout=30)
            s.patch(f"{API}/repos/{repo}/issues/{n}", json={"state": "closed", "state_reason": "completed"}, timeout=30)
        except requests.RequestException:
            pass
    return new


REVIEW_TITLE = re.compile(r"(?i)^\s*link review for\s+\w+")
REVIEW_LINE = re.compile(r"(?im)^[\s*-]*([0-9a-f]{12})\s*[|>/,]\s*([0-9a-f]{12})\s*[:=]\s*(contradicts|extends|applies|supports|analogy|none)\b")


def parse_reviews(body):
    """[(a, b, label)] from a review issue's body: one line per pair, "<id> | <id> : <label>", as the site's review
    page writes them. Anything else in the body is ignored."""
    return [(a, b, lab.lower()) for a, b, lab in REVIEW_LINE.findall(COMMENT.sub("", body or ""))]


def link_reviews(reviews, read, items, name="Wren", site_url=""):
    """Add the owner's link reviews to `reviews` (a list of {a, b, label, date, issue}). The owner opens an issue
    titled "Link review for Wren" from the site's review page; only their issues are read, and only pairs of known
    discoveries are kept. `read` holds issue numbers already taken in. Returns how many labels were added."""
    s, repo = _client()
    if not s:
        return 0
    owner = repo.split("/")[0].lower()
    r = s.get(f"{API}/repos/{repo}/issues", params={"state": "open", "creator": owner, "per_page": 30, "sort": "created", "direction": "asc"}, timeout=30)
    r.raise_for_status()
    added = 0
    for iss in r.json():
        n, title = iss.get("number"), iss.get("title") or ""
        if iss.get("pull_request") or n in read or ((iss.get("user") or {}).get("login") or "").lower() != owner:
            continue
        if not (REVIEW_TITLE.match(title) and name.lower() in title.lower()):
            continue
        got = [(a, b, lab) for a, b, lab in parse_reviews(iss.get("body")) if a in items and b in items and a != b]
        for a, b, lab in got:
            reviews.append({"a": a, "b": b, "label": lab, "date": today(), "issue": n})
        added += len(got)
        read.append(n)
        note = (f"{name} has recorded {len(got)} review{'s' if len(got) != 1 else ''}. They are the yardstick the linking models are measured against"
                + (f": {site_url.rstrip('/')}/methods/#link-yield" if site_url else ".")
                + ("" if got else " No line of the form `<id> | <id> : <kind or none>` was found, so nothing was recorded."))
        try:
            s.post(f"{API}/repos/{repo}/issues/{n}/comments", json={"body": note}, timeout=30)
            s.patch(f"{API}/repos/{repo}/issues/{n}", json={"state": "closed", "state_reason": "completed"}, timeout=30)
        except requests.RequestException:
            pass
    return added


WORD = re.compile(r"[a-z][a-z'-]{3,}")
WAIT_DAYS = 7      # an unanswered question stays up this long before a new one replaces it


def similar(a, b):
    """Word overlap of two questions (Jaccard on words of four letters or more): rephrasings of one question score high."""
    A, B = set(WORD.findall(a.lower())), set(WORD.findall(b.lower()))
    return len(A & B) / len(A | B) if A and B else 0.0


def ask(dialogue, res, items, reflection_date):
    """Record the reflection's question for the owner, if it asked one. One question stands at a time: while the
    last one is unanswered and under a week old it stays, and a rephrasing of a recent question is never added."""
    a = res.get("ask_owner") if isinstance(res, dict) else None
    if not isinstance(a, dict) or not str(a.get("text") or "").strip():
        return None
    text = clip(str(a["text"]).strip(), 400)
    tid = turn_id(text)
    if any(t["id"] == tid for t in dialogue):
        return None
    asks = [t for t in dialogue if t.get("who") == "engine"]
    if any(similar(text, t["text"]) >= 0.5 for t in asks[-6:]):
        return None
    last = asks[-1] if asks else None
    if last and not any(t.get("who") == "owner" and t.get("about") == last["id"] for t in dialogue):
        try:
            age = (datetime.fromisoformat(today()) - datetime.fromisoformat(last["date"])).days
        except (KeyError, ValueError):
            age = WAIT_DAYS
        if age < WAIT_DAYS:
            return None
    turn = {"id": tid, "who": "engine", "text": text, "why": clip(str(a.get("why") or "").strip(), 300),
            "from": [i for i in (a.get("from") or []) if isinstance(i, str) and i in items][:4],
            "date": today(), "at": iso(), "reflection": reflection_date}
    dialogue.append(turn)
    return turn


def transcript(dialogue, name="Wren", n=8):
    """The recent conversation, for the reflection prompt."""
    lines = []
    answered = {t.get("about") for t in dialogue if t.get("who") == "owner"}
    for t in dialogue[-n:]:
        if t["who"] == "engine":
            lines.append(f"- You asked ({t['date']}{'' if t['id'] in answered else ', not answered yet'}): {t['text']}")
        else:
            lines.append(f"- The owner {'replied' if t.get('about') else 'wrote'} ({t['date']}): \"{clip(t['text'], 1200)}\"")
    return "\n".join(lines) or "(nothing yet: this will be your first question to them)"
