"""Profiles of the people behind the discoveries, from OpenAlex.

Only what is already public in the scholarly record: name, ORCID, how many works and citations OpenAlex counts,
recent affiliations and the topics they work on. Nothing is collected about anyone beyond that, and no contact
details. Authors are matched by OpenAlex id (taken from each paper's authorships), never by name. Lookups are
batched (50 people a request), capped per run and refreshed every few weeks. No language-model calls."""
import time

from . import github, hf
from .util import http_get, today
from .authority import _age_days, short_id

API = "https://api.openalex.org/authors"
FIELDS = "id,orcid,display_name,works_count,cited_by_count,summary_stats,last_known_institutions,topics"
REFRESH_DAYS = 45
BATCH = 50


def wanted(items):
    """OpenAlex author ids of everyone who wrote a discovery, most recent discoveries first."""
    out = []
    for it in sorted(items, key=lambda it: it.get("date") or "", reverse=True):
        for a in (it.get("authority") or {}).get("authors") or []:
            if a.get("openalex") and a["openalex"] not in out:
                out.append(a["openalex"])
    return out


def summarise(r):
    st = r.get("summary_stats") or {}
    return {"name": r.get("display_name"), "openalex": short_id(r.get("id")), "orcid": r.get("orcid") or None,
            "works": r.get("works_count"), "cited_by": r.get("cited_by_count"), "h_index": st.get("h_index"),
            "institutions": [{"name": i.get("display_name"), "openalex": short_id(i.get("id")), "ror": i.get("ror"), "country": i.get("country_code")}
                             for i in (r.get("last_known_institutions") or [])[:4] if i.get("display_name")],
            "topics": [[t.get("display_name"), t.get("count")] for t in (r.get("topics") or [])[:6] if t.get("display_name")],
            "checked": today()}


def refresh(items, store, limit=400, mock=False):
    """Fill or refresh `store` ({author id: profile}) for people who are due. Returns (asked, found)."""
    todo = [a for a in wanted(items) if a not in store or _age_days(store[a].get("checked")) >= REFRESH_DAYS][:limit]
    if not todo:
        return 0, 0
    if mock:
        for a in todo:
            store[a] = {"name": None, "openalex": a, "orcid": None, "works": 12, "cited_by": 80, "h_index": 5,
                        "institutions": [{"name": "Mock University", "openalex": "I1", "ror": None, "country": "NO"}],
                        "topics": [["Mock topic", 4]], "checked": today()}
        return len(todo), len(todo)
    found = 0
    for i in range(0, len(todo), BATCH):
        chunk = todo[i:i + BATCH]
        r = http_get(API, params={"filter": "openalex:" + "|".join(chunk), "per_page": BATCH, "select": FIELDS}, timeout=30).json()
        merged = {short_id(m.get("id")): short_id(m.get("merge_into_id")) for m in (r.get("meta") or {}).get("merged_ids") or []}
        got = {short_id(x.get("id")): summarise(x) for x in r.get("results") or []}
        for a in chunk:
            p = got.get(a) or got.get(merged.get(a))
            if p:
                store[a] = {**p, **({"merged_into": merged[a]} if merged.get(a) and merged[a] != a else {})}
                found += 1
            else:   # not in OpenAlex's author index (yet): remember the miss so it is not asked again every run
                store[a] = {**store.get(a, {}), "openalex": a, "checked": today(), "missing": True}
        time.sleep(0.2)
    return len(todo), found


# ── makers: the people behind the GitHub projects (public GitHub profile fields only) ──
def maker_key(m):
    return (hf.key if m.get("host") == "huggingface" else github.key)(m.get("login"))


def makers_wanted(items):
    """(login, host) of everyone behind a project, model or dataset the engine read, most recent first."""
    out, seen = [], set()
    for it in sorted(items, key=lambda it: it.get("date") or "", reverse=True):
        for m in (it.get("biblio") or {}).get("makers") or []:
            k = maker_key(m)
            if m.get("login") and k not in seen:
                seen.add(k)
                out.append((m["login"], m.get("host") or "github"))
    return out


def refresh_makers(items, store, limit=60, mock=False):
    """Fill or refresh `store` entries (g-<login> on GitHub, h-<name> on Hugging Face) for makers who are due.
    Returns (asked, found)."""
    key = lambda l, h: maker_key({"login": l, "host": h})
    todo = [(l, h) for l, h in makers_wanted(items)
            if key(l, h) not in store or _age_days(store[key(l, h)].get("checked")) >= github.REFRESH_DAYS][:limit]
    found = 0
    for login, host in todo:
        k = key(login, host)
        if mock:
            store[k] = {"name": None, "login": login, "type": None, "repos": 14, "models": 3, "followers": 30, "since": "2019-04-02",
                        "host": host, "checked": today()}
            found += 1
            continue
        try:
            store[k] = (hf.profile if host == "huggingface" else github.profile)(login)
            found += 1
        except RuntimeError:   # rate limit: the rest wait for the next run
            return todo.index((login, host)), found
        except Exception:      # gone or renamed: remember the miss so it is not asked again every run
            store[k] = {**store.get(k, {}), "login": login, "host": host, "checked": today(), "missing": True}
        time.sleep(0.2)
    return len(todo), found
