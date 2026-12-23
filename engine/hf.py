"""Public models and datasets on the Hugging Face Hub: search, card text, the people behind them, their new work.

A model or dataset is read from its card (the repository's README) the way a GitHub project is read from its
README: the YAML header and the install, licence and citation sections are left out (engine/github.py's cleaner).
Papers it points to come from its arxiv: tags and the card's links. Its maker is the account or organisation that
owns it (the namespace before the slash); only public profile counts are kept, never contact details.

Quantised and re-uploaded copies of other models (GGUF, GPTQ, AWQ, MLX ports and the like) are left out: they are
someone else's work in another format. No key is needed; no language-model calls here."""
import re
import time
from datetime import date, timedelta

import requests

from .github import ARXIV_RE, about, readme_text
from .util import UA, clip, norm_url, strip_html, today

HUB = "https://huggingface.co"
_hf = requests.Session()
_hf.headers.update({"User-Agent": UA})

ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
COPY = re.compile(r"(?i)(gguf|ggml|gptq|awq|exl[23]|\bmlx\b|-mlx|mlc-|[-_](?:2|3|4|5|6|8)bit|int[48]\b|bnb|nf4|quantiz|-fp8|-q[2-8]_|imatrix|"
                  r"-onnx$|llamafile|[-_]npu\b|openvino|[-_]ov$|coreml|tensorrt|[-_]trt$)")
COPIERS = {"thebloke", "bartowski", "mlx-community", "lmstudio-community", "quantfactory", "richarderkhov", "mradermacher",
           "unsloth", "second-state", "maziyarpanahi", "nousresearch-gguf", "tensorblock", "devquasar"}
# Adult content and chat models stripped of their safeguards are never read, whatever their card mentions.
JUNK = re.compile(r"(?i)nsfw|not-for-all-audiences|uncensor|abliterat|heretic|unshackled|jailbreak|unfiltered|unrestricted|"
                  r"roleplay|role-play|erotic|\bnude|nudity|porn|lewd|hentai|waifu|\bsexy?\b")
NOISE_TAG = re.compile(r"^(arxiv|license|region|base_model|dataset|endpoints|autotrain|text-generation-inference|"
                       r"has_space|deploy|doi|size_categories|format|modality|library|task_categories|task_ids|language|"
                       r"annotations_creators|source_datasets|multilinguality)[:_]|^(transformers|safetensors|pytorch|en|tensorboard|"
                       r"model-index|endpoints_compatible|custom_code|diffusers|gguf|jax|tf)$")


def key(name):
    return "h-" + str(name or "").lower()


def url_of(rid, kind="model"):
    return f"{HUB}/datasets/{rid}" if kind == "dataset" else f"{HUB}/{rid}"


def repo_of(url):
    """(id, kind) for a huggingface.co model or dataset URL, or None."""
    m = re.match(r"(?i)^https?://(?:www\.)?huggingface\.co/(datasets/)?([A-Za-z0-9][\w.-]*/[A-Za-z0-9][\w.-]*)/?(?:[#?].*)?$", url or "")
    if not m or m.group(2).split("/")[0].lower() in ("spaces", "docs", "blog", "papers", "api", "collections", "organizations", "settings"):
        return None
    return m.group(2), ("dataset" if m.group(1) else "model")


# Without a key the Hub allows 500 API requests and 50 full-text searches per 5 minutes per address, and a GitHub runner
# shares its address with other users. A 429 rests that bucket for as long as the Hub says (its RateLimit header's t=),
# so the rest of the run's searches fail at once without asking again.
_rest = {"api": 0.0, "search": 0.0}


def _get(path, params=None, timeout=25, bucket="api"):
    if time.time() < _rest[bucket]:
        raise RuntimeError(f"Hugging Face rate limit: resting {int(_rest[bucket] - time.time())}s more")
    r = _hf.get(HUB + path, params=params, timeout=timeout)
    if r.status_code == 429:
        m = re.search(r"\bt=(\d+)", r.headers.get("RateLimit") or "")
        wait = min(3600, int(m.group(1))) if m else 300
        _rest[bucket] = time.time() + wait
        raise RuntimeError(f"Hugging Face rate limit reached (resets in {wait}s)")
    r.raise_for_status()
    return r


def _card(rid, kind):
    """The card's raw markdown ('' when it has none)."""
    if not ID.match(rid or ""):
        return ""
    base = f"{HUB}/datasets/{rid}" if kind == "dataset" else f"{HUB}/{rid}"
    try:
        r = _hf.get(f"{base}/raw/main/README.md", timeout=20)
        return r.text[:400_000] if r.status_code == 200 else ""
    except requests.RequestException:
        return ""


def card_text(raw, limit=14000):
    """A card as readable sections, without its YAML header."""
    raw = re.sub(r"(?s)\A\s*---\n.*?\n---\s*\n", "", raw or "")
    return readme_text(raw, limit)


def card(rid, kind, limit=14000):
    """(reading text body, arXiv ids the card links to)."""
    raw = _card(rid, kind)
    return card_text(raw, limit), list(dict.fromkeys(ARXIV_RE.findall(raw)))[:3]


def reading_text(meta, body):
    head = (meta.get("description") or "").strip()
    what = "DATASET CARD" if meta.get("hf_kind") == "dataset" else "MODEL CARD"
    return (f"DESCRIPTION\n{head}\n\n{what} (selected sections)\n{body}" if body else head).strip()


def _first_para(body):
    for part in (body or "").split("\n\n"):
        text = re.sub(r"^## [^\n]*\n", "", part).strip()
        if len(text) >= 40:
            return clip(text, 300)
    return ""


def _keep(r, kind):
    rid = r.get("id") or r.get("modelId") or ""
    owner = rid.split("/")[0].lower()
    # Gated repositories are left out too: their cards can't be read without signing in.
    if (not ID.match(rid) or r.get("private") or r.get("disabled") or r.get("gated") or owner in COPIERS
            or (kind == "model" and COPY.search(rid))):
        return False
    tags = r.get("tags") or []
    if JUNK.search(rid) or any(JUNK.search(str(t)) for t in tags):
        return False
    return not any(str(t).startswith(("base_model:quantized:", "base_model:merge:")) for t in tags)


def _meta(r, kind):
    rid = r.get("id") or r.get("modelId")
    tags = [str(t) for t in r.get("tags") or []]
    lic = next((t.split(":", 1)[1] for t in tags if t.startswith("license:")), None)
    owner = r.get("author") or rid.split("/")[0]
    m = {"hf": rid, "hf_kind": kind, "owner": owner, "likes": r.get("likes"), "downloads": r.get("downloads"),
         "pipeline": r.get("pipeline_tag"), "library": r.get("library_name"), "license": lic if lic not in (None, "other", "unknown") else None,
         "created": (r.get("createdAt") or "")[:10], "pushed": (r.get("lastModified") or "")[:10],
         "topics": [t for t in tags if not NOISE_TAG.search(t)][:8],
         "papers": {"arxiv": [t.split(":", 1)[1] for t in tags if t.startswith("arxiv:")][:3]},
         "authors": [owner], "makers": [{"login": owner, "type": None, "role": "owner", "host": "huggingface"}]}
    if re.fullmatch(r"[0-9a-f]{40}", str(r.get("sha") or "")):
        m.update(observed_revision=r["sha"], revision_kind="Hub listing revision")
    if "gated" in r:
        m["access"] = "gated" if r["gated"] else "not gated (Hub metadata)"
    return {k: v for k, v in m.items() if v not in (None, "", [], {"arxiv": []})}


def candidate(r, kind, limit=14000):
    meta = _meta(r, kind)
    body, ax = card(meta["hf"], kind, limit)
    meta.setdefault("description", _first_para(body))
    refs = list(dict.fromkeys((meta.get("papers") or {}).get("arxiv", []) + ax))[:3]
    if refs:
        meta["papers"] = {"arxiv": refs}
    if not meta.get("description"):
        meta.pop("description", None)
    full = reading_text(meta, body)
    what = "dataset" if kind == "dataset" else (meta.get("pipeline") or "model").replace("-", " ")
    title = f"{meta['hf']}: {meta['description']}" if meta.get("description") else f"{meta['hf']} ({what})"
    return {"url": norm_url(url_of(meta["hf"], kind)), "title": clip(title, 300), "text": clip(full, 2500),
            "source": "Hugging Face", "published": meta.get("created", ""), "meta": meta, "_reading": full}


def _list(kind, params):
    path = "/api/datasets" if kind == "dataset" else "/api/models"
    return _get(path, {**params, "full": "true"}).json() or []


GENERIC = set("""a an and the of for in on to with from by via how what why model models modelling modeling learning
    machine deep neural network networks generation generative synthesis system systems data dataset datasets analysis theory
    method methods discovery dynamics field fields origin origins history historical record records new ancient modern open
    based large small using study studies feature features science scientific process processing signal""".split())


def queries(query, most=4):
    """The Hub's search matches words in a repository's name, not its description, so a topic phrase often finds
    nothing: the phrase, then its adjacent word pairs, then its distinctive single words (generic ones left out)."""
    words = [w for w in re.findall(r"[A-Za-z0-9][\w-]*", query or "")]
    out = [" ".join(words)] if words else []
    if len(words) >= 3:
        out += [f"{a} {b}" for a, b in zip(words, words[1:]) if not (a.lower() in GENERIC and b.lower() in GENERIC)]
    out += [w for w in words if len(w) >= 4 and w.lower() not in GENERIC]
    return list(dict.fromkeys(out))[:most]


def on_topic(query, c):
    """A hit from a looser search is kept when its name, tags or the start of its card mention at least two of the
    query's topic words (the start only: a very long card mentions almost anything somewhere)."""
    m = c.get("meta") or {}
    return about(query, " ".join([c.get("title", ""), " ".join(m.get("topics") or []), (c.get("_reading") or "")[:2500]]))


def _hit_ok(h, kind, since):
    """A full-text hit worth fetching: public, not a copy of another model, updated since `since`."""
    rid, tags = h.get("name") or "", [t.strip() for t in str(h.get("tags") or "").split(",")]
    owner = rid.split("/")[0].lower()
    try:
        updated = date.fromtimestamp(int(h.get("updatedAt")) / 1000).isoformat()
    except (TypeError, ValueError):
        updated = ""
    return (ID.match(rid) and not h.get("isPrivate") and owner not in COPIERS and not (kind == "model" and COPY.search(rid))
            and not JUNK.search(rid) and not any(JUNK.search(t) for t in tags)
            and not any(t.startswith(("base_model:quantized:", "base_model:merge:")) for t in tags) and updated >= since)


def fulltext(query, kind, since, k=12):
    """Repository ids whose card text matches the query, from the Hub's full-text search, best match first. The
    Hub's name search misses most topic phrases; this reads the cards."""
    try:
        hits = _get("/api/search/full-text", {"q": query, "type": kind, "limit": k}, bucket="search").json().get("hits") or []
    except RuntimeError:   # its own, smaller bucket: while it rests, the name search keeps going
        return []
    except Exception:
        return []
    out = []
    for h in hits:
        if h.get("type") == kind and _hit_ok(h, kind, since) and h["name"] not in out:
            f = h.get("formatted")
            parts = [x.get("text", "") for v in (f.values() if isinstance(f, dict) else []) for x in (v if isinstance(v, list) else []) if isinstance(x, dict)]
            snippet = strip_html(" ".join(parts) if parts else str(f or ""))
            if about(query, f"{h['name']} {h.get('tags') or ''} {snippet}"):
                out.append(h["name"])
    return out


def search(query, n, is_seen=None, min_likes=5, active_days=365, kinds=("model", "dataset"), limit=14000, dataset_days=1095,
           min_likes_text=1):
    """Models and datasets matching the query, updated in the last `active_days` days. Each kind gets about half of
    `n`; a card is fetched only for the ones kept. First the Hub's name search, most liked first (see queries());
    then its full-text search over cards, which finds the less known ones (at least `min_likes_text` likes). Anything
    found by a looser search must be about the query (on_topic)."""
    since_for = {"model": (date.today() - timedelta(days=active_days)).isoformat(),
                 "dataset": (date.today() - timedelta(days=dataset_days)).isoformat()}   # a dataset need not change to stay useful
    out, seen = [], set()

    def take(r, kind, likes, q):
        url = norm_url(url_of(r.get("id") or "", kind))
        if (url in seen or not _keep(r, kind) or (r.get("likes") or 0) < likes
                or (r.get("lastModified") or "")[:10] < since_for[kind] or (is_seen and is_seen(url))):
            return None
        seen.add(url)
        c = candidate(r, kind, limit)
        if len(c["_reading"]) < 300 and not (c["meta"].get("papers") or {}).get("arxiv"):
            return None   # a near-empty card that points to no paper: nothing to read
        if q != query and not on_topic(query, c):
            return None
        return {**c, "hf_query": q} if q != query else c

    for k, kind in enumerate(kinds):
        want = (n - len(out)) if k == len(kinds) - 1 else max(1, n // len(kinds))
        got = 0
        for q in queries(query):
            if got >= want:
                break
            rows = _list(kind, {"search": q, "sort": "likes", "direction": -1, "limit": min(40, want * 8)})
            time.sleep(0.3)
            for r in rows if isinstance(rows, list) else []:
                if got >= want:
                    break
                c = take(r, kind, min_likes if kind == "model" else max(1, min_likes // 2), q)
                if c:
                    out.append(c)
                    got += 1
        for rid in fulltext(query, kind, since_for[kind]) if got < want else []:
            if got >= want:
                break
            if norm_url(url_of(rid, kind)) in seen or (is_seen and is_seen(norm_url(url_of(rid, kind)))):
                continue
            try:
                r = _get(f"/api/{kind}s/{rid}").json()
            except RuntimeError:
                raise
            except Exception:
                continue
            time.sleep(0.3)
            c = take(r, kind, min_likes_text, "full text")
            if c:
                out.append(c)
                got += 1
    return out


def new_items(names, n, is_seen=None, days=120, per=2, limit=14000):
    """Models and datasets these accounts created in the last `days` days, newest first (two requests per account).
    Each candidate carries the account it came from in `_makers`."""
    since = (date.today() - timedelta(days=days)).isoformat()
    out = []
    for name in names:
        if len(out) >= n or not NAME.match(name or ""):
            continue
        got = 0
        for kind in ("model", "dataset"):
            try:
                rows = _list(kind, {"author": name, "sort": "createdAt", "direction": -1, "limit": 6})
            except RuntimeError:
                return out
            except Exception:
                continue
            for r in rows if isinstance(rows, list) else []:
                if got >= per or len(out) >= n:
                    break
                url = norm_url(url_of(r.get("id") or "", kind))
                if (r.get("createdAt") or "")[:10] < since or not _keep(r, kind) or (is_seen and is_seen(url)):
                    continue
                c = candidate(r, kind, limit)
                if len(c["_reading"]) >= 300 or (c["meta"].get("papers") or {}).get("arxiv"):
                    out.append({**c, "_makers": [name]})
                    got += 1
            time.sleep(0.3)
    return out


REFRESH_DAYS = 45


def profile(name):
    """Public counts for an account or an organisation: display name, models, datasets, followers."""
    for path, typ in ((f"/api/users/{name}/overview", "User"), (f"/api/organizations/{name}/overview", "Organization")):
        try:
            d = _get(path).json()
        except RuntimeError:
            raise
        except Exception:
            continue
        return {"name": clip(str(d.get("fullname") or ""), 80) or None, "login": d.get("user") or d.get("name") or name, "type": typ,
                "models": d.get("numModels"), "datasets": d.get("numDatasets"), "followers": d.get("numFollowers"),
                "since": (d.get("createdAt") or "")[:10] or None, "host": "huggingface", "checked": today()}
    raise LookupError(name)
