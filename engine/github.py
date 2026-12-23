"""Public software projects on GitHub: search, README text, the people who make them, and their new projects.

A project is read from its README, the way a paper is read from its full text: the description and the README's
own sections (what it does, how, what it reports), with install steps, licences, badges and citation blocks left out.
The same function builds that text at reading and when claims are traced, so a quote is checked against what the
note was written from.

People are the project's owner and its top human contributors, told apart by their GitHub login, never by name.
Only public GitHub metadata is kept: login, display name, account type, public repository and follower counts and
when the account was made. No email, location, company, bio or anything else.

In GitHub Actions the workflow's own token (GITHUB_TOKEN) raises the rate limits; without it the public limits apply
(10 searches and 60 other requests an hour), enough for a small run. No language-model calls here."""
import os
import re
import time
from datetime import date, timedelta

import requests

from .util import UA, clip, norm_url, strip_html, today

API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"

_gh = requests.Session()
_gh.headers.update({"User-Agent": UA, "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
if os.environ.get("GITHUB_TOKEN"):
    _gh.headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
_SEARCH_GAP = 2.2 if os.environ.get("GITHUB_TOKEN") else 6.5   # 30 searches a minute with a token, 10 without
_last_search = [0.0]

FULL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}$")
LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")


def _get(path, params=None, accept=None, timeout=25):
    r = _gh.get(API + path, params=params, timeout=timeout, headers={"Accept": accept} if accept else None)
    if r.status_code in (403, 429) and r.headers.get("X-RateLimit-Remaining") == "0":
        raise RuntimeError("GitHub rate limit reached")
    r.raise_for_status()
    return r


def key(login):
    """The person key used across the site: g- and the login in lower case (GitHub logins ignore case)."""
    return "g-" + str(login or "").lower()


def repo_of(url):
    """'owner/name' for a github.com project URL, or None."""
    m = re.match(r"(?i)^https?://(?:www\.)?github\.com/([A-Za-z0-9][A-Za-z0-9-]*)/([A-Za-z0-9._-]+?)(?:\.git)?/?(?:[#?].*)?$", url or "")
    if not m or m.group(1).lower() in ("orgs", "topics", "features", "sponsors", "settings", "marketplace", "apps", "collections"):
        return None
    return f"{m.group(1)}/{m.group(2)}"


# ── README → reading text ──────────────────────────────────
_SKIP = re.compile(r"(?i)^(install|installation|setup|set ?up|requirements?|dependencies|getting started|quick ?start|build(ing)?|"
                   r"licen[cs]e|contribut|citation|cite|citing|bibtex|acknowledg|contact|changelog|change log|star history|"
                   r"sponsor|support|faq|troubleshoot|table of contents|contents|todo|roadmap|news|updates|community|docker)")
ARXIV_RE = re.compile(r"arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5})", re.I)
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s)\]\"'<>`{}]+)")


def paper_refs(raw):
    """arXiv ids and DOIs a README points to (its paper, usually), at most three of each."""
    ax = list(dict.fromkeys(ARXIV_RE.findall(raw or "")))[:3]
    doi = [d.rstrip(".,;") for d in dict.fromkeys(DOI_RE.findall(raw or "")) if "zenodo" not in d.lower()][:3]
    return {k: v for k, v in (("arxiv", ax), ("doi", doi)) if v}


def readme_text(raw, limit=14000):
    """A README as readable sections: markdown and HTML markup, images, badges, code blocks and the install,
    licence, citation and similar sections removed; headings kept as '## Title' lines."""
    s = re.sub(r"(?s)<!--.*?-->", " ", raw or "")
    s = re.sub(r"(?ms)^\s*(```|~~~).*?^\s*\1[^\n]*$", " ", s)                 # fenced code
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", s)                                # images and badges
    s = re.sub(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)", " ", s)
    s = re.sub(r"(?is)<(img|picture|video|svg)[^>]*>(?:.*?</\1>)?", " ", s)
    s = re.sub(r"\[\[([^\]]+)\]\]\([^)]*\)", r"\1", s)                              # [[Paper]](url)
    s = re.sub(r"\[([^\]]+)\]\((?:[^)]*)\)", r"\1", s)                          # links → their text
    s = re.sub(r"(?i)<h([1-6])[^>]*>(.*?)</h\1>", lambda m: "\n" + "#" * int(m.group(1)) + " " + m.group(2) + "\n", s)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = strip_html(s.replace("\n", " \x00 ")).replace("\x00", "\n")             # entities, then keep line breaks
    secs, title, body = [], "", []
    for line in s.split("\n"):
        line = line.strip()
        m = re.match(r"^(#{1,6})\s*(.+?)\s*#*$", line)
        if m:
            secs.append((title, body))
            title, body = re.sub(r"[*_`]", "", m.group(2)).strip(), []
        elif line and not re.fullmatch(r"[-=*_|:\s]+", line):
            body.append(re.sub(r"(\*\*|__|`)", "", line).lstrip(">").strip())
    secs.append((title, body))
    out = []
    for t, b in secs:
        text = re.sub(r"\s+", " ", " ".join(x for x in b if x)).strip()
        if (t and _SKIP.match(re.sub(r"^[^A-Za-z]+", "", t))) or len(text) < 20:
            continue
        out.append(f"## {t}\n{text}" if t else text)
    return clip("\n\n".join(out), limit)


def reading_text(meta, readme):
    """What a project's note is written from, and what its claims are traced against."""
    head = (meta.get("description") or "").strip()
    return (f"DESCRIPTION\n{head}\n\nREADME (selected sections)\n{readme}" if readme else head).strip()


def fetch_readme(full):
    """The README's raw text ('' when it has none or GitHub can't be reached)."""
    if not FULL.match(full or ""):
        return ""
    try:
        r = _get(f"/repos/{full}/readme", accept="application/vnd.github.raw")
        return r.text[:400_000]
    except Exception:
        pass
    for name in ("README.md", "readme.md", "README.rst", "README"):   # without the API (rate limit), the usual names
        try:
            r = requests.get(f"{RAW}/{full}/HEAD/{name}", timeout=20, headers={"User-Agent": UA})   # no API headers: raw.githubusercontent.com refuses them
            if r.status_code == 200:
                return r.text[:400_000]
        except requests.RequestException:
            break
    return ""


def readme(full, limit=14000):
    """(reading text body, paper refs) for a project."""
    raw = fetch_readme(full)
    return readme_text(raw, limit), paper_refs(raw)


# ── repositories → candidates ──────────────────────────────
def _meta(r):
    lic = (r.get("license") or {}).get("spdx_id")
    home = norm_url(r.get("homepage") or "")
    owner = r.get("owner") or {}
    m = {"github": r.get("full_name"), "owner": owner.get("login"), "owner_type": owner.get("type"),
         "description": clip(strip_html(r.get("description") or ""), 400), "stars": r.get("stargazers_count"),
         "forks": r.get("forks_count"), "open_issues": r.get("open_issues_count"), "default_branch": r.get("default_branch"), "language": r.get("language"), "topics": (r.get("topics") or [])[:8],
         "license": lic if lic and lic != "NOASSERTION" else None, "created": (r.get("created_at") or "")[:10],
         "pushed": (r.get("pushed_at") or "")[:10], "homepage": home or None, "authors": [owner.get("login")] if owner.get("login") else []}
    return {k: v for k, v in m.items() if v not in (None, "", [])}


# Lists of papers or links (often updated by a bot every day) match almost any search through their README: they are
# someone's reading list, not a project.
LISTS = re.compile(r"(?i)^awesome|arxiv[-_ ]?daily|papers?[-_ ]?daily|daily[-_ ]?(arxiv|papers?)|paper[-_ ]?(list|collection)s?$|reading[-_ ]?list")
LIST_DESC = re.compile(r"(?i)curated list|list of awesome|automatically update|collection of (papers|resources|links)|paper ?list|reading list")


def _keep(r):
    name = (r.get("name") or "").lower()
    desc = (r.get("description") or "").lower()
    return (not r.get("fork") and not r.get("archived") and not r.get("is_template") and FULL.match(r.get("full_name") or "")
            and not LISTS.search(name) and not LIST_DESC.search(desc))


def candidate(r, limit=14000):
    """A gather candidate for one repository, with its README read once (kept in _reading for the reading stage)."""
    meta = _meta(r)
    body, refs = readme(meta["github"], limit)
    if refs:
        meta["papers"] = refs
    full = reading_text(meta, body)
    title = meta["github"] + (f": {meta['description']}" if meta.get("description") else "")
    return {"url": norm_url(r.get("html_url") or f"https://github.com/{meta['github']}"), "title": clip(title, 300),
            "text": clip(full, 2500), "source": "GitHub", "published": meta.get("created", ""), "meta": meta,
            "_reading": full}


# Words that say nothing about what a project is: left out of a search, and not counted when judging whether a
# result is about the query. Shared with the Hugging Face source.
STOP = set("a an and the of for in on to with from by via how what why is are at as or into its using based".split())
VAGUE = set("""analysis approach approaches method methods technique techniques study studies data model models modeling
    modelling usage use uses structure structures measurement measurements experiment experiments test tests result results
    effect effects role new system systems theory process detection evidence""".split())


def topic_words(query):
    """The words of a query that say what it is about, in order and lower case."""
    out = []
    for w in re.findall(r"[A-Za-z0-9][\w-]*", query or ""):
        w = w.lower()
        if len(w) >= 3 and w not in STOP and w not in VAGUE and w not in out:
            out.append(w)
    return out


def about(query, text):
    """A text is about a query when it mentions at least two of the query's topic words (or its only one)."""
    words, text = topic_words(query), (text or "").lower()
    stem = lambda w: w[:-1] if w.endswith("s") and len(w) > 4 else w
    return sum(bool(re.search(r"\b" + re.escape(stem(w)), text)) for w in words) >= min(2, len(words))


def search_terms(query, most=3):
    """GitHub matches every word of a search in a project's name, description, topics or README, so a long phrase
    often matches nothing: its topic words together first, then adjacent pairs of them."""
    words = topic_words(query)[:4]
    out = [" ".join(words)] if words else []
    if len(words) >= 3:
        out += [f"{a} {b}" for a, b in zip(words, words[1:])]
    return list(dict.fromkeys(out))[:most]


def search(query, n, is_seen=None, min_stars=10, active_days=365, limit=14000):
    """Projects matching the query, by GitHub's best match over name, description, topics and README: not forks,
    archived or templates, with at least `min_stars` stars and a push in the last `active_days` days. See
    search_terms() for how a phrase is searched; a project found by a looser search must still be about the query."""
    since = (date.today() - timedelta(days=active_days)).isoformat()
    out, seen = [], set()
    for k, terms in enumerate(search_terms(query)):
        if len(out) >= n:
            break
        q = f"{terms} in:name,description,topics,readme fork:false archived:false stars:>={min_stars} pushed:>={since}"
        wait = _last_search[0] + _SEARCH_GAP - time.time()
        if wait > 0:
            time.sleep(wait)
        _last_search[0] = time.time()
        items = _get("/search/repositories", {"q": q, "per_page": min(30, n * 3)}).json().get("items") or []
        for r in items:
            if len(out) >= n:
                break
            url = norm_url(r.get("html_url") or "")
            if not url or url in seen or not _keep(r) or (is_seen and is_seen(url)) or not (r.get("description") or "").strip():
                continue
            seen.add(url)
            c = candidate(r, limit)
            if k and not about(query, c["title"] + " " + c["_reading"]):
                continue
            out.append({**c, "gh_query": terms} if k else c)
    return out


def new_projects(logins, n, is_seen=None, days=120, per=3, limit=14000):
    """Projects the given people (or organisations) created in the last `days` days, newest first: one request
    per person. Each candidate carries the login it came from in `_makers`."""
    since = (date.today() - timedelta(days=days)).isoformat()
    out = []
    for login in logins:
        if len(out) >= n or not LOGIN.match(login or ""):
            continue
        try:
            repos = _get(f"/users/{login}/repos", {"sort": "created", "direction": "desc", "per_page": 6, "type": "owner"}).json()
        except RuntimeError:
            break
        except Exception:
            continue
        got = 0
        for r in repos if isinstance(repos, list) else []:
            if got >= per or len(out) >= n:
                break
            url = norm_url(r.get("html_url") or "")
            if ((r.get("created_at") or "")[:10] < since or not url or not _keep(r) or (is_seen and is_seen(url))
                    or not (r.get("description") or "").strip()):
                continue
            out.append({**candidate(r, limit), "_makers": [login]})
            got += 1
        time.sleep(0.3)
    return out


def observe_revision(meta):
    full = meta.get("github")
    if not FULL.fullmatch(full or ""):
        return
    try:
        # HEAD is an observed default-branch commit, not a guarantee that earlier README bytes came from it.
        sha = _get(f"/repos/{full}/commits/HEAD", timeout=8).json().get("sha")
        if re.fullmatch(r"[0-9a-f]{40}", sha or ""):
            meta.update(observed_revision=sha, revision_kind="observed default-branch head")
    except Exception:
        return  # optional metadata, never an obstacle to a research note


def makers(meta, n=4):
    """The people behind a project: its owner, then its top human contributors (bots and anonymous commits left
    out). [{login, type, role}]"""
    full, owner = meta.get("github"), meta.get("owner")
    out = [{"login": owner, "type": meta.get("owner_type") or "User", "role": "owner", "host": "github"}] if owner else []
    if not FULL.match(full or ""):
        return out
    try:
        cs = _get(f"/repos/{full}/contributors", {"per_page": 10}).json()
    except Exception:
        return out
    for c in cs if isinstance(cs, list) else []:
        login = c.get("login") or ""
        if (c.get("type") != "User" or login.endswith("[bot]") or not LOGIN.match(login)
                or any(m["login"].lower() == login.lower() for m in out)):
            continue
        out.append({"login": login, "type": "User", "role": "contributor", "commits": c.get("contributions"), "host": "github"})
        if len(out) >= n + 1:
            break
    return out


# ── public profiles ────────────────────────────────────────
REFRESH_DAYS = 45


def profile(login):
    d = _get(f"/users/{login}").json()
    return {"name": clip(strip_html(d.get("name") or ""), 80) or None, "login": d.get("login") or login,
            "type": d.get("type"), "repos": d.get("public_repos"), "followers": d.get("followers"),
            "since": (d.get("created_at") or "")[:10] or None, "host": "github", "checked": today()}
