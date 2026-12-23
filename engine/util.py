import base64
import hashlib
import html
import json
import os
import re
import time
import unicodedata
from datetime import datetime, timezone

import requests

UA = "curiosity-engine/0.1 (open-source discovery bot)"

_session = requests.Session()
_session.headers.update({"User-Agent": UA})


def now():
    # CE_NOW lets tests simulate weeks of runs in seconds.
    fake = os.environ.get("CE_NOW")
    return datetime.fromisoformat(fake) if fake else datetime.now(timezone.utc)


def iso(dt=None):
    return (dt or now()).replace(microsecond=0).isoformat()


def today():
    return now().strftime("%Y-%m-%d")


def short_hash(s, n=12):
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:n]


def norm_url(url):
    url = str(url or "").strip()
    # Only web links are kept: a feed can't smuggle javascript:, data: or file: URLs into the corpus or the fetcher.
    if not re.match(r"(?i)^https?://[^\s<>\"']+$", url):
        return ""
    url = re.sub(r"#.*$", "", url)
    url = re.sub(r"[?&](utm_[^=&]+|ref|source)=[^&]*", "", url)
    url = url.replace("http://", "https://", 1)
    url = re.sub(r"arxiv\.org/(abs|pdf)/([0-9.]+)(v\d+)?(\.pdf)?", r"arxiv.org/abs/\2", url)
    return url.rstrip("/")


def slugify(s, maxlen=60):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s[:maxlen].strip("-") or "item"


def strip_html(s):
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s or "")
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def clip(s, n):
    s = (s or "").strip()
    return s if len(s) <= n else s[: n - 1].rsplit(" ", 1)[0] + "…"


def http_get(url, params=None, timeout=25, retries=2, accept=None):
    headers = {"Accept": accept} if accept else None
    last = None
    for attempt in range(retries + 1):
        try:
            if url.startswith("https://api.openalex.org") and os.environ.get("OPENALEX_API_KEY"):
                params = {**(params or {}), "api_key": os.environ["OPENALEX_API_KEY"]}  # optional: a larger free daily allowance
            r = _session.get(url, params=params, timeout=timeout, headers=headers)
            if r.status_code == 429 or r.status_code >= 500:
                raise requests.HTTPError(f"{r.status_code}")
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            last = e
            time.sleep(2 * (attempt + 1))
    raise last


def strip_think(text):
    text = re.sub(r"(?is)<think>.*?</think>", "", text or "")
    if "</think>" in text:  # opening tag was cut from the stream
        text = text.split("</think>", 1)[1]
    return text.strip()


def extract_json(text):
    """Pull the first JSON object out of an LLM reply."""
    text = strip_think(text)
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.M)
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object in reply")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start : i + 1])
    # Unbalanced (truncated) - try a lenient close.
    return json.loads(text[start:] + "}")


def vec_encode(vec):
    import numpy as np

    v = np.asarray(vec, dtype=np.float32)
    if v.ndim != 1 or not v.size or not np.isfinite(v).all():
        raise ValueError("Embedding must be a nonempty finite vector")
    norm = np.linalg.norm(v.astype(np.float64))
    if not np.isfinite(norm) or norm <= 0:
        raise ValueError("Embedding must have a finite positive norm")
    v = v / norm
    return base64.b64encode(v.astype(np.float16).tobytes()).decode()


def vec_decode(s):
    import numpy as np

    return np.frombuffer(base64.b64decode(s), dtype=np.float16).astype(np.float32)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def write_json(path, data):
    import os

    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=False)
        f.write("\n")
    os.replace(tmp, path)
