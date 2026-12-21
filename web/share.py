"""Share cards: the picture a link preview shows (1200×630 PNG) when a page is pasted into a chat or a post.

One card for the site and one for each discovery: its topic, title, authors and a small time spiral with the
discovery marked where it arrived. Drawn with Pillow; without Pillow the build skips the cards and pages keep
their text-only previews.
"""
import hashlib
import math
import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # the site still builds, without picture previews
    Image = None

W, H = 1200, 630
BG, INK, INK2, INK3, LINE, ACCENT = "#f6f7f9", "#14171c", "#4a5361", "#69727f", "#e2e5ea", "#1b64be"
TOPIC = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647", "#8a94a6", "#a0662c", "#b5179e", "#7c3855"]


def available():
    return Image is not None


def _font(size):
    return ImageFont.load_default(size)


def _wrap(text, font, width, lines):
    words, out, cur = (text or "").split(), [], ""
    for w in words:
        t = f"{cur} {w}".strip()
        if font.getlength(t) <= width:
            cur = t
            continue
        if cur:
            out.append(cur)
        cur = w
        if len(out) == lines:
            break
    if cur and len(out) < lines:
        out.append(cur)
    if len(out) == lines and " ".join(out) != " ".join(words):
        last = out[-1]
        while last and font.getlength(last + "…") > width:
            last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
        out[-1] = last.rstrip(",;:") + "…"
    return out


def _h01(s):
    return int(hashlib.md5(s.encode()).hexdigest()[:8], 16) / 2 ** 32


class Cards:
    def __init__(self, site, items_oldest_first, topics, out):
        self.site, self.items, self.topics, self.out = site, items_oldest_first, topics, out
        self.rank = {it["id"]: i for i, it in enumerate(items_oldest_first)}

    def _spiral(self, d, cx, top, bot, rx, ry, mark=None, scale=1.0):
        """The time spiral as dots, back to front; `mark` is the id of the discovery to ring."""
        n, nt, tw = len(self.items), max(1, len(self.topics)), math.pi * 1.1
        for f in (0, .25, .5, .75, 1):
            y = bot - f * (bot - top)
            d.ellipse([cx - rx * 1.18, y - ry * 1.18, cx + rx * 1.18, y + ry * 1.18], outline=LINE, width=2)
        d.line([cx, top - 26, cx, bot + 26], fill=LINE, width=2)
        dots, hit = [], None
        for i, it in enumerate(self.items):
            tf = i / max(1, n - 1)
            g = self.topics.index(it["topic"]) if it["topic"] in self.topics else 0
            h = _h01(it["id"])
            a = (g + 0.15 + 0.7 * h) / nt * 2 * math.pi + tw * tf
            rr = 0.82 + 0.36 * ((h * 7.31) % 1)
            depth = (math.sin(a) + 1) / 2
            p = (cx + rx * rr * math.cos(a), bot - tf * (bot - top) + ry * rr * math.sin(a), (2.2 + 3.4 * depth) * scale, TOPIC[g % 12], depth)
            dots.append(p)
            if it["id"] == mark:
                hit = p
        for x, y, r, c, depth in sorted(dots, key=lambda p: p[4]):
            col = c if depth > 0.45 else _mix(c, BG, 0.55)
            if mark:
                col = _mix(col, BG, 0.45)
            d.ellipse([x - r, y - r, x + r, y + r], fill=col)
        if hit:
            x, y, _, c, _ = hit
            d.ellipse([x - 22, y - 22, x + 22, y + 22], outline=c, width=4)
            d.ellipse([x - 10, y - 10, x + 10, y + 10], fill=c)

    def _brand(self, d, x, y):
        d.ellipse([x, y, x + 40, y + 40], fill=ACCENT)
        for cx, cy in ((11, 25), (19, 13), (29, 18), (25, 30)):
            d.ellipse([x + cx - 3.5, y + cy - 3.5, x + cx + 3.5, y + cy + 3.5], fill="white")
        d.text((x + 54, y + 1), self.site.get("title", "Discover"), font=_font(32), fill=INK, stroke_width=1, stroke_fill=INK)

    def _save(self, im, rel):
        path = os.path.join(self.out, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        # Fast octree colour reduction and ordinary compression: the same picture to the eye and the same file size
        # as an adaptive palette with optimize=True, at about a quarter of the time (a build draws one per discovery).
        im.quantize(colors=128, method=Image.Quantize.FASTOCTREE).save(path, compress_level=6)
        return "/" + rel

    def default(self):
        im = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(im)
        self._brand(d, 64, 60)
        f1 = _font(68)
        y = 190
        for line in ("A living map", "of discovery"):
            d.text((64, y), line, font=f1, fill=INK, stroke_width=2, stroke_fill=INK)
            y += 84
        tag = self.site.get("tagline", "")
        if tag.lower().startswith("a living map of "):   # the headline already says it
            tag = tag[16:17].upper() + tag[17:]
        for line in _wrap(tag, _font(28), 560, 3):
            d.text((66, y + 18), line, font=_font(28), fill=INK2)
            y += 40
        host = self.site.get("url", "").split("//")[-1].rstrip("/")
        d.text((66, H - 78), f"{len(self.items):,} discoveries · {host}", font=_font(24), fill=INK3)
        self._spiral(d, 900, 120, 520, 200, 44, scale=1.25)
        return self._save(im, "og/default.png")

    def item(self, it, topic_name, authors, year):
        g = self.topics.index(it["topic"]) if it["topic"] in self.topics else 0
        col = TOPIC[g % 12]
        im = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, 12, H], fill=col)
        self._brand(d, 64, 56)
        d.text((66, 150), (topic_name or "").upper(), font=_font(24), fill=_mix(col, INK, 0.25), stroke_width=1, stroke_fill=_mix(col, INK, 0.25))
        ft = _font(54)
        y = 196
        for line in _wrap(it.get("title", ""), ft, 720, 4):
            d.text((64, y), line, font=ft, fill=INK, stroke_width=1, stroke_fill=INK)
            y += 66
        sub = " · ".join(x for x in (authors, str(year) if year else "") if x)
        for line in _wrap(sub, _font(26), 720, 1):
            d.text((66, max(y + 22, 470)), line, font=_font(26), fill=INK2)
        d.text((66, H - 70), "Machine-written notes · links to the original", font=_font(22), fill=INK3)
        self._spiral(d, 1010, 150, 500, 130, 30, mark=it["id"])
        when = it.get("date", "")
        if when:
            try:
                from datetime import date
                when = "found " + date.fromisoformat(when[:10]).strftime("%-d %b %Y")
            except ValueError:
                pass
            d.text((1010 - _font(20).getlength(when) / 2, 548), when, font=_font(20), fill=INK3)
        return self._save(im, f"og/d/{it['slug']}.png")


# ── every discovery's card, across the machine's CPUs ─────────────
CARD_FIELDS = ("id", "topic", "title", "date", "slug")
_cards = None


def _start(site, items, topics, out):
    global _cards
    _cards = Cards(site, items, topics, out)


def _draw(job):
    it, topic_name, authors, year = job
    return it["id"], _cards.item(it, topic_name, authors, year)


def cpus():
    """CPUs this process may use (at most 4: past that the build gains little)."""
    n = getattr(os, "process_cpu_count", None)
    n = n() if n else (len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count())
    return max(1, min(4, n or 1))


def draw_items(site, items_oldest_first, topics, out, jobs, workers=None, min_parallel=64):
    """Draw a card for each job (discovery, topic name, authors, year): {discovery id: path}. Cards are independent,
    so with more than one CPU and enough of them they are drawn in parallel processes; the files are the same."""
    slim = lambda it: {k: it.get(k) for k in CARD_FIELDS}
    items, jobs = [slim(it) for it in items_oldest_first], [(slim(it), *rest) for it, *rest in jobs]
    workers = workers or cpus()
    if workers > 1 and len(jobs) >= min_parallel:
        try:
            with ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn"), initializer=_start,
                                     initargs=(site, items, topics, out)) as ex:
                return dict(ex.map(_draw, jobs, chunksize=max(1, len(jobs) // (workers * 4))))
        except Exception as e:  # a machine that cannot start processes still gets every card, one at a time
            print(f"share cards: drawing in parallel failed ({type(e).__name__}: {e}); drawing them one at a time")
    _start(site, items, topics, out)
    return dict(map(_draw, jobs))


def _mix(a, b, t):
    a, b = a.lstrip("#"), b.lstrip("#")
    ca = [int(a[i:i + 2], 16) for i in (0, 2, 4)]
    cb = [int(b[i:i + 2], 16) for i in (0, 2, 4)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(ca, cb))
