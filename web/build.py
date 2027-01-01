#!/usr/bin/env python3
"""Static site generator for the public corpus. Standard library only, so
Cloudflare Pages can run it with no installs:  python3 web/build.py
"""
import argparse
import csv
import glob
import html
import io
import json
import math
import os
import re
import shutil
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from urllib.parse import quote as quote_url
from xml.sax.saxutils import escape as xesc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import openkg  # noqa: E402
import pack as PACK  # noqa: E402
import people as PPL  # noqa: E402
import share as SHARE  # noqa: E402
import world as WORLD  # noqa: E402
from engine import inquiry as IQ  # noqa: E402
from engine import linkcheck as LC  # noqa: E402
from engine import prompts as PR  # noqa: E402
from engine.project import project_signals  # noqa: E402
E = html.escape

# Relation vocabulary: label, colour family (theme token), line style, meaning.
# Three validated hues (agreement / tension / cross-field) plus a neutral; style separates members of a family.
RELATIONS = {
    "extends":     ("extends",    "agree",   "",     "builds on an earlier idea"),
    "supports":    ("supports",   "agree",   "dot",  "independent evidence for the same idea"),
    "contradicts": ("in tension", "tension", "dash", "the two pull against each other"),
    "applies":     ("applies",    "cross",   "",     "puts one idea to work on the other"),
    "analogy":     ("analogy",    "cross",   "dot",  "the same pattern in a different field"),
    "context":     ("context",    "context", "",     "background that helps explain it"),
}
STRENGTH = ["anecdotal", "preliminary", "moderate", "strong"]
NOVELTY = ["incremental", "notable", "significant", "landmark"]
STRENGTH_HELP = {
    "strong": "Robust design and clear results, e.g. controlled experiments or large benchmarks with comparisons.",
    "moderate": "Sound method with meaningful results, but limited scope, comparisons or replication.",
    "preliminary": "Early results, small samples, or judged from an abstract alone.",
    "anecdotal": "Opinion, demonstration or single observation without systematic evidence.",
}
# The header: the map on its own, then every page in five groups, each a menu on wide screens and a section of the menu on
# narrow ones. Every page in NAV is in a group; a page's own group is marked while it is open.
NAV_GROUPS = [
    ("Discover", "What is arriving and where it leads", [("/", "Map"), ("/today/", "Front page"), ("/atlas/", "Atlas"), ("/for-you/", "For you"), ("/explore/", "Explore"),
                                                       ("/horizon/", "Horizon"), ("/world/", "World"), ("/uncharted/", "Uncharted")]),
    ("Library", "Everything read, and what it supports", [("/library/", "Library"), ("/evidence/", "Evidence"), ("/questions/", "Questions"),
                                                          ("/investigations/", "Investigations"), ("/topics/", "Topics"), ("/trail/", "Your trail")]),
    ("People", "The researchers and makers behind it", [("/people/", "People"), ("/people/network/", "How they connect"), ("/people/following/", "Following")]),
    ("Insight", "What Wren makes of it", [("/thesis/", "Thesis"), ("/analysis/", "Analysis"), ("/reflections/", "Reflections"), ("/conversation/", "Conversation"),
                                          ("/ingenuity/", "Ingenuity"), ("/observatory/", "Observatory"), ("/simulate/", "Simulate")]),
    ("About", "How it works, and its data", [("/methods/", "Methods"), ("/review/", "Review links"), ("/runs/", "Runs"), ("/data/", "Data"), ("/api/", "API")]),
]
NAV = [("/", "Map"), ("/for-you/", "For you"), ("/explore/", "Explore"), ("/people/", "People"), ("/horizon/", "Horizon"), ("/today/", "Front page"), ("/thesis/", "Thesis"), ("/library/", "Library"), ("/evidence/", "Evidence"), ("/questions/", "Questions"),
       ("/world/", "World"), ("/conversation/", "Conversation"), ("/ingenuity/", "Ingenuity"), ("/uncharted/", "Uncharted"), ("/topics/", "Topics"), ("/analysis/", "Analysis"),
       ("/reflections/", "Reflections"), ("/trail/", "Your trail"), ("/observatory/", "Observatory"), ("/simulate/", "Simulate"), ("/investigations/", "Investigations"), ("/review/", "Review links"), ("/methods/", "Methods"), ("/atlas/", "Atlas")]
ICONS = {
    "search": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
    "star": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z"/></svg>',
    "sliders": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/></svg>',
    "menu": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 7h16M4 12h16M4 17h16"/></svg>',
    "moon": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>',
}
LOGO = ('<svg class="mark" viewBox="0 0 32 32" aria-hidden="true"><circle cx="16" cy="16" r="15" fill="var(--accent)"/>'
        '<g stroke="var(--surface)" stroke-width="1.6" fill="none"><path d="M9 20 15 11l8 4M15 11l-1 12M9 20l14-5"/></g>'
        '<g fill="var(--surface)"><circle cx="9" cy="20" r="2.4"/><circle cx="15" cy="11" r="2.4"/><circle cx="23" cy="15" r="2.4"/><circle cx="14" cy="23" r="2"/></g></svg>')
# Served as /assets/boot.js and loaded synchronously in <head>, so the saved theme and text size never flash.
HEAD_JS = ("(function(){var p={};try{p=JSON.parse(localStorage.getItem('ce.prefs'))||{}}catch(e){}"
           "var t=p.theme||'light';if(t==='system')t=matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';"
           "var d=document.documentElement;d.dataset.theme=t;d.dataset.size=p.size||'m';d.dataset.width=p.width||'normal';"
           "d.dataset.font=p.font||'sans';d.dataset.density=p.density||'comfortable';if(p.contrast)d.dataset.contrast='high';"
           "if(p.motion&&p.motion!=='system')d.dataset.motion=p.motion;"
           # Start-page preference: the map is home unless the visitor chose Today or For you.
           "try{var h={today:'/today/',foryou:'/for-you/'}[p.home];if(location.pathname==='/'&&h&&!location.search&&!sessionStorage.getItem('ce.map'))location.replace(h)}catch(e){}"
           "})()")


def rj(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "x"


def title_case(s):
    """A concept or theme name as a title: "quantum entanglement · bell nonlocality" becomes "Quantum entanglement · Bell
    nonlocality". Only a part that starts with a plain lowercase word is touched, so "mRNA", "qLDPC" and "LLM" stay."""
    def one(p):
        m = re.match(r"(\s*)([a-z]+)(\b.*)", p, re.S)
        return m.group(1) + m.group(2)[0].upper() + m.group(2)[1:] + m.group(3) if m and not re.match(r"[a-z]+[A-Z0-9]", p.strip()) else p
    return " · ".join(one(p) for p in str(s).split(" · "))


def ordinal(x):
    """93 → "93rd", 0.85 as a share → use ordinal(85)."""
    n = int(round(x))
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def nice_date(d):
    try:
        return datetime.strptime(d[:10], "%Y-%m-%d").strftime("%-d %b %Y")
    except (ValueError, TypeError):
        return d or ""


def parse_date(s):
    s = (s or "").strip()
    for fmt, n in (("%Y-%m-%d", 10), ("%a, %d %b %Y", 16)):
        try:
            return datetime.strptime(s[:n], fmt).date()
        except ValueError:
            pass
    return None


def whole_sentences(s):
    """Text that stops mid-sentence (cut by a length limit) shown up to its last complete sentence."""
    s = s.strip()
    if not s or s[-1] in ".?!…\"”')":
        return s
    end = max(s.rfind(". "), s.rfind("? "), s.rfind("! "))
    return s[:end + 1] if end > len(s) // 3 else s + "…"


def similar_ask(a, b):
    """Word overlap of two questions (as engine/owner.py measures it): rephrasings of one question score high."""
    A, B = (set(re.findall(r"[a-z][a-z'-]{3,}", x.lower())) for x in (a, b))
    return len(A & B) / len(A | B) if A and B else 0.0


def clip(s, n):
    s = (s or "").strip()
    return s if len(s) <= n else s[: n - 1].rsplit(" ", 1)[0] + "…"


def cron_schedule():
    """The engine's schedule, read from its workflow (UTC). Every cron line is merged; the first line is the full-run
    schedule (see engine.yml), so its hours are listed as "full". Handles minute and hour fields of the forms used
    there: a number, a comma list, * and */n, with the same minutes on every line. Anything fancier is unknown."""
    path = os.path.join(ROOT, ".github", "workflows", "engine.yml")
    try:
        with open(path, encoding="utf-8") as f:
            # Backup slots only run when a planned one was dropped (engine/pace.py), so they are not shown as runs.
            crons = [c for c, note in re.findall(r'cron:\s*["\']([^"\']+)["\'][ \t]*(#[^\n]*)?', f.read()) if "backup" not in note]
    except OSError:
        crons = []
    if not crons:
        return None
    label = " · ".join(crons)

    def field(f, hi):
        if f == "*":
            return list(range(hi))
        if f.startswith("*/") and f[2:].isdigit() and int(f[2:]) > 0:
            return list(range(0, hi, int(f[2:])))
        if all(x.isdigit() and int(x) < hi for x in f.split(",")):
            return sorted(int(x) for x in f.split(","))
        return None

    mins, hours, full = None, set(), []
    for i, c in enumerate(crons):
        expr = c.split()
        if len(expr) != 5 or expr[2:] != ["*", "*", "*"]:
            return {"cron": label}
        m, h = field(expr[0], 60), field(expr[1], 24)
        if m is None or h is None or (mins is not None and m != mins):
            return {"cron": label}
        mins = m
        hours.update(h)
        if i == 0 and len(crons) > 1:
            full = h
    out = {"cron": label, "minutes": mins, "hours": sorted(hours)}
    if full:
        out["full"] = full
    return out


def tm(iso, kind="date"):
    """A <time> element; the client reformats it to the reader's date preferences."""
    if not iso:
        return ""
    return f'<time datetime="{E(iso)}" data-f="{kind}">{nice_date(iso)}</time>'


def week(d):
    return datetime.strptime(d[:10], "%Y-%m-%d").strftime("%G-W%V")


def jdump(obj):
    # "<", ">" and "&" are escaped so JSON can never close a <script> block or open a comment, wherever it is embedded.
    return (json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


class SafeCSV:
    """csv.writer that defuses spreadsheet formulas: a cell starting with = + - @ (or tab/CR) gets a leading apostrophe."""
    def __init__(self, f):
        self.w = csv.writer(f)

    def writerow(self, row):
        self.w.writerow(["'" + c if isinstance(c, str) and c[:1] in ("=", "+", "-", "@", "\t", "\r") else c for c in row])


REPO_URL = "https://github.com/TehauD/curiosity-engine"

# The legal page is static on purpose: it changes only when this text is edited, not with the data.
LEGAL_UPDATED = "13 December 2026"
LEGAL_HTML = f"""<article class="prose legal">
<div class="pagehead"><div class="kicker">Terms · credits · disclaimers · last updated {LEGAL_UPDATED}</div><h1>Legal &amp; acknowledgements</h1>
<p class="lede">The research on this site is not ours. It belongs to the people who did it and the publishers who carry it.
What Discover adds is a lens: which work is noticed, how it is connected, which questions it raises, and the notes written about it.
This page sets out whose work is whose, the terms the material is used under, what the site does and does not claim, and how to ask for a correction or removal.</p></div>

<nav class="legaltoc" aria-label="On this page"><ol>
<li><a href="#whose">Whose work is whose</a></li><li><a href="#what">What this site is</a></li><li><a href="#copyright">How research is used</a></li>
<li><a href="#warranty">No advice, no warranty</a></li><li><a href="#liability">Limits of liability</a></li><li><a href="#researchers">Researchers on this site</a></li>
<li><a href="#removal">Corrections and removal</a></li><li><a href="#sources">Sources</a></li><li><a href="#notes-licence">Reusing the notes and data</a></li>
<li><a href="#privacy">Privacy</a></li><li><a href="#security">Security</a></li><li><a href="#general">General</a></li></ol></nav>

<h2 id="whose">Whose work is whose</h2>
<ul>
<li><b>The research belongs to its authors.</b> Every finding, idea, method, dataset and result described here is the work of the researchers named with it, published under the terms they and their publishers chose.
Discover does not claim authorship, credit or priority for any of it, and nothing on the site should be read as such a claim.</li>
<li><b>The lens is the site's own.</b> The choice of what to read, the way discoveries are arranged in time and connected to one another, the questions, appraisals, summaries,
digests and reflections, and the software that produces them, are the contribution of Discover and its operator. That contribution is offered under the terms in
<a href="#notes-licence">Reusing the notes and data</a>.</li>
<li><b>Links and names are references, not affiliations.</b> Naming a researcher, institution, journal or source identifies the work. It does not mean that any of them
know of, take part in, endorse or are responsible for this site.</li>
</ul>

<h2 id="what">What this site is</h2>
<p>Discover is kept by a curiosity engine: software that searches open sources, reads papers, and writes summaries, appraisals, connections, questions and reflections.
Nearly all text on the site is <b>generated by language models</b> and is published without a person checking it first. It can be wrong, incomplete, out of date,
or put a finding more strongly or weakly than its authors did. "Wren" is the name the engine writes under; it is software, not a person, and its opinions are not those of any researcher.</p>

<h2 id="copyright">How research is used</h2>
<ul>
<li>Every discovery links to its original source. Titles, author names and bibliographic details identify that work; the work itself remains the property of its authors and publishers, under whatever licence they chose.</li>
<li>The engine reads only openly available versions (such as arXiv preprints and open-access pages). It never gets past a paywall, login or technical restriction.</li>
<li>The engine may read a paper's full text to write its notes, but the site does not republish full texts. It shows its own summaries and commentary and, where noted, short quotations with attribution.</li>
<li>Abstracts are shown only for arXiv papers, whose metadata arXiv makes available for reuse. Text from other sources is not republished.</li>
<li>Short excerpts of citing papers (the sentence in which they cite a discovery) are quoted for commentary, with a link to the citing paper.</li>
<li>The notes are written to send readers to the originals, not to stand in for them: they comment on, criticise, compare and connect work for research and study,
which is the kind of use that copyright law permits as fair use or fair dealing in many countries.</li>
</ul>

<h2 id="warranty">No advice, no warranty</h2>
<p>Nothing here is professional, scientific, medical, financial, legal or any other advice, and nothing here is a statement of fact by the authors of the work it describes.
Always read the original source before relying on a claim, and cite the original work, not this site.</p>
<p>The site, its notes, data, feed and API are provided <b>"as is" and "as available", without warranties of any kind</b>, express or implied, including
accuracy, completeness, timeliness, fitness for a particular purpose, non-infringement, and that the site will be available or free of errors.</p>

<h2 id="liability">Limits of liability</h2>
<p>To the fullest extent the law allows, the operator of Discover is not liable for any loss or damage, direct or indirect, arising from the use of, or reliance on,
the site, its notes, data, feed or API, from errors or omissions in them, or from the content of sites it links to. Where the law does not allow liability to be excluded,
it is limited to the smallest extent the law permits. You are responsible for how you use what you find here, including any reuse of the notes and data.</p>
<p>Links lead to sites that Discover does not control. Their content, availability, terms and privacy practices are their owners' responsibility.</p>

<h2 id="researchers">Researchers on this site</h2>
<p>People pages, circles and the network are built from public scholarly records: names, affiliations, ORCID identifiers and publication lists from
<a href="https://openalex.org">OpenAlex</a> (released under CC0), for researchers whose work appears among the discoveries. Ties between people
("co-authors", "close in meaning", "share an idea", "colleagues") and the names of circles are computed by software from those records. They describe patterns in
published work, not personal relationships, opinions or endorsements, and they can be wrong.</p>
<p>Makers of software, models and datasets the engine read are listed the same way: a GitHub project's owner and its top contributors, and the account or
organisation that owns a Hugging Face model or dataset, by their public login, with only the display name, the public counts (projects, models, datasets,
followers) and the date the account was made, as GitHub and Hugging Face show them publicly. No email, location, company, biography or photo is kept. Ties between
makers come from the work here, never from anything else they do on those sites.</p>
<p>If you are a researcher or maker listed here, you can ask for your page to be corrected, merged with another record, or removed, without giving a reason. See below.</p>

<h2 id="removal">Corrections and removal</h2>
<p>Authors, rights holders, researchers and anyone who finds an error can ask for a correction or removal by opening an issue on the
<a href="{REPO_URL}/issues">project's issue tracker</a>. Please include the page's address, what is wrong or what you want removed, and, for a copyright request,
the work concerned and your connection to it. Issues are public: if your request involves details you would rather not publish, open an issue that says only that,
and a private channel will be arranged.</p>
<p>Requests are acted on promptly, usually within a week. Removed items are taken out of the corpus and disappear from the site at the next build, and the engine will not add the same link again.
Mistakes in the engine's notes are corrected or the note is withdrawn.</p>

<h2 id="sources">Sources and acknowledgements</h2>
<dl class="facts">
<dt>arXiv</dt><dd>Thank you to arXiv for use of its open access interoperability. Paper records come from the arXiv API and full texts are read from arXiv's HTML renderings.
arXiv metadata is released under <a href="https://creativecommons.org/publicdomain/zero/1.0/">CC0 1.0</a>; each paper keeps its own licence. This site is not affiliated with or endorsed by arXiv.
<a href="https://info.arxiv.org/help/api/tou.html">API terms of use</a>.</dd>

<dt>OpenAlex</dt><dd>Publication status, venues, citation counts, field-weighted impact, institutions and searches for published work come from <a href="https://openalex.org">OpenAlex</a>, run by the nonprofit OurResearch.
OpenAlex data is released under CC0. Citation: Priem, J., Piwowar, H., &amp; Orr, R. (2022). <i>OpenAlex: A fully-open index of scholarly works, authors, venues, institutions, and concepts.</i> arXiv:2205.01833.</dd>

<dt>Semantic Scholar</dt><dd>Citation contexts (who cites a discovery, why, and in which sentence), influential-citation flags and paper recommendations come from the
<a href="https://www.semanticscholar.org/product/api">Semantic Scholar API</a> of the Allen Institute for AI, used under its
<a href="https://www.semanticscholar.org/product/api/license">API license agreement</a>. Citation: Kinney, R., et al. (2023). <i>The Semantic Scholar Open Data Platform.</i> arXiv:2301.10140.</dd>

<dt>Crossref and Retraction Watch</dt><dd>Corrections, retractions and expressions of concern come from <a href="https://www.crossref.org">Crossref</a> metadata, which includes the
<a href="https://retractionwatch.com">Retraction Watch</a> database, made openly available through Crossref by agreement with the Center for Scientific Integrity.
Crossref's <a href="https://www.crossref.org/documentation/retrieve-metadata/rest-api/">REST API</a> is used under its terms.</dd>

<dt>Hacker News</dt><dd>Story titles and links are found through the <a href="https://hn.algolia.com/api">HN Search API by Algolia</a>. Hacker News is operated by Y Combinator; neither endorses this site.</dd>

<dt>Wikipedia</dt><dd>Some open questions are researched through <a href="https://www.wikipedia.org">Wikipedia</a>. Wikipedia text is available under
<a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a>; credit goes to the Wikipedia contributors of the linked articles. The site links to articles and writes its own notes rather than reproducing them.</dd>

<dt>GitHub</dt><dd>Public software projects are found through the <a href="https://docs.github.com/en/rest">GitHub REST API</a> and read from their README files.
README text belongs to each project's authors under the project's own licence; the site keeps only links, project names, public counts and its own notes. GitHub is a trademark of GitHub, Inc., which does not endorse this site.</dd>

<dt>Hugging Face</dt><dd>Public models and datasets are found through the <a href="https://huggingface.co/docs/hub/api">Hugging Face Hub API</a> and read from their model and dataset cards.
Card text belongs to each repository's authors under its own licence; the site keeps only links, names, public counts and its own notes. Hugging Face does not endorse this site.</dd>

<dt>Publisher and journal feeds</dt><dd>Some topics follow RSS or Atom feeds. Their content belongs to the publishers; the site keeps only links, titles and its own notes.</dd>

<dt>Language models</dt><dd>Reading, appraisal, linking and writing are done by language models served through NVIDIA's API (the current models are listed on the <a href="/methods/">Methods</a> page) and used under NVIDIA's terms and the models' licences.
NVIDIA does not review or endorse the output.</dd>
</dl>

<h2>Software</h2>
<p>The site's own code is open source under the MIT License (<a href="https://github.com/TehauD/curiosity-engine/blob/main/LICENSE">LICENSE</a>). The 3D map uses
<a href="https://threejs.org">three.js</a>, <a href="https://github.com/vasturiano/3d-force-graph">3d-force-graph</a> and
<a href="https://github.com/vasturiano/three-spritetext">three-spritetext</a>, with their dependencies (among them d3 modules, ngraph, preact and DOMPurify), under the
MIT, ISC, BSD-3-Clause and MPL-2.0/Apache-2.0 licences. The full notices are in <a href="/assets/vendor/THIRD-PARTY-NOTICES.txt">THIRD-PARTY-NOTICES.txt</a>.
The engine runs on GitHub Actions and the site is hosted on Cloudflare Pages.</p>

<h2 id="notes-licence">The engine's notes and data downloads</h2>
<p>The engine's own notes (summaries, appraisals, connections, questions, digests, reflections and the analysis built from them), on these pages and in the <a href="/data/">Data</a> exports, are licensed under
<a href="https://creativecommons.org/licenses/by/4.0/">Creative Commons Attribution 4.0 International (CC BY 4.0)</a>. You may share and adapt them for any purpose, including commercially, if you give credit: name "Discover" with a link to the site, link to the licence, and say if you changed anything.</p>
<p>This licence covers only the engine's own notes. The research they describe belongs to its authors, and third-party metadata in the exports (titles, authors, abstracts, venues, citation data) stays under its sources' terms above, for example CC0 for arXiv and OpenAlex metadata.
Notes are machine-generated and provided as is, without warranty. If you reuse them, credit the original works too.</p>

<h3>Using the site, data and API</h3>
<ul>
<li>Reading, linking, and automated access to the data exports, feed and API are welcome. Keep automated requests reasonable, and fetch the exports rather than crawling every page.</li>
<li>When you reuse the notes, present them as machine-written commentary from Discover, not as the words or findings of the researchers they describe, and do not suggest that the researchers or sources endorse your use.</li>
<li>Do not use the site to harass, profile or target anyone named in it.</li>
</ul>

<h2 id="privacy">Privacy</h2>
<p>The site sets no cookies and runs no advertising. It counts visits with <a href="https://www.cloudflare.com/web-analytics/">Cloudflare Web Analytics</a>, which records page views and performance in aggregate without cookies, local storage or fingerprinting. Your preferences, saved items, reading trail, the researchers, makers and investigations you follow, and when you last opened For you are kept in your own browser's local storage and never sent to Discover;
you can export or clear them in <a href="/settings/">Settings</a>.</p>
<p>Apart from that counter, pages load nothing from third parties, with one exception you choose: on <a href="/people/following/">Following</a>, "Check their latest papers" asks OpenAlex directly from your browser
for recent work by the researchers you follow. That request sends their public OpenAlex ids, and, as with any web request, your IP address, to OpenAlex under
<a href="https://openalex.org">its terms</a>. For makers you follow, the same button asks GitHub's or Hugging Face's public API for their recently updated work, sending their public logins and your IP address to
<a href="https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement">GitHub</a> or <a href="https://huggingface.co/privacy">Hugging Face</a> under their privacy policies. Nothing is sent unless you press the button.</p>
<p>Like any website, the hosting provider (Cloudflare) processes standard request data, such as IP addresses, to deliver pages and protect the site. For researchers' data, see <a href="#researchers">Researchers on this site</a>.</p>

<h2 id="security">Security</h2>
<p>Please report a security problem privately through the repository's <a href="{REPO_URL}/security/advisories/new">vulnerability report form</a>
(also listed in <a href="/.well-known/security.txt">security.txt</a>), not in a public issue. Good-faith research that avoids harm to the site, its data and its visitors is welcome.</p>

<h2>Trademarks</h2>
<p>arXiv, OpenAlex, Semantic Scholar, Crossref, Retraction Watch, GitHub, Hugging Face, Hacker News, Wikipedia, NVIDIA, and the names of journals, publishers and institutions are trademarks or names of their respective owners and are used only to identify sources.</p>

<h2 id="general">General</h2>
<p>By using the site you accept these terms. They may change as the site does; the date at the top shows the latest version. If any part of them cannot be enforced, the rest still applies.
Nothing here limits rights that the law does not allow to be limited.</p>
</article>"""


QKIND = {"feasibility": "Can it be done?", "mechanism": "Why does it work?", "conflict": "Which result holds?", "limits": "Where does it break?"}


def safe_url(u):
    """Only http(s) links from sources reach the page; anything else (javascript:, data:, …) is dropped."""
    u = str(u or "").strip()
    return u if re.match(r"(?i)^https?://[^\s<>\"']+$", u) else ""


class Site:
    def __init__(self, data, out, pack=True):
        self.data, self.out = data, out
        self.pack, self.packable = pack, []  # pages served from bundles (see pack.py and worker.js)
        meta = rj(os.path.join(data, "meta.json"), {}) or {}
        self.site = meta.get("site", {"title": "Discover", "tagline": "", "url": ""})
        self.params = meta.get("params") or {}
        self.topics = meta.get("topics", [])
        self.tmap = {t["id"]: t for t in self.topics}
        self.tidx = {t["id"]: i for i, t in enumerate(self.topics)}
        # Domains folded into another (config topics_merged): their old pages forward to the new one, and anything still
        # filed under the old id is read as the new one. The engine re-files the items themselves and keeps the old id.
        self.merged = {a: b for a, b in (meta.get("topics_merged") or {}).items() if b in self.tmap and a not in self.tmap}
        self.former = {k: v for k, v in (meta.get("topics_former") or {}).items() if k not in self.tmap}
        self.items = {}
        # Sorted: a folder lists its files in an order that differs between machines and fresh checkouts, and that
        # order would decide ties in lists, so the same data would build different pages on Cloudflare each time.
        for p in sorted(glob.glob(os.path.join(data, "items", "*.json"))):
            it = rj(p)
            if not it:
                continue
            it.pop("vec", None)
            it.pop("cvec", None)
            # Only links a second model family confirmed count: drawn, counted, analysed and exported as links. The rest
            # are kept apart, shown on the discovery's page with the reason they do not count.
            ls = it.get("links") or []
            it["links"] = [l for l in ls if LC.verdict(l) == "confirmed"]
            it["links_unconfirmed"] = [l for l in ls if LC.verdict(l) != "confirmed"]
            if it.get("topic") in self.merged:
                it["topic"] = self.merged[it["topic"]]
            self.items[it["id"]] = it
        self.by_date = sorted(self.items.values(), key=lambda it: it["added"], reverse=True)
        self.questions = rj(os.path.join(data, "questions.json"), []) or []
        for q in self.questions:
            if q.get("topic") in self.merged:
                q["topic"] = self.merged[q["topic"]]
        self.qmap = {q["id"]: q for q in self.questions}
        self.dialogue = rj(os.path.join(data, "dialogue.json"), []) or []
        self.leaps = rj(os.path.join(data, "leaps.json"), {}) or {}
        self.trends = rj(os.path.join(data, "trends.json"), {}) or {}
        self.thesis_d = rj(os.path.join(data, "thesis.json"), {}) or {}
        self.ingen_d = rj(os.path.join(data, "ingenuity.json"), {}) or {}
        self.ingen_cfg = rj(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "ingenuity.json"), {}) or {}
        self.state = rj(os.path.join(data, "state.json"), {}) or {}
        self.experiments = defaultdict(list)
        for exp in (rj(os.path.join(data, "experiments.json"), {}) or {}).values():
            if exp.get("item") in self.items:
                self.experiments[exp["item"]].append(exp)
        self.retrieval_suggestions = (rj(os.path.join(data, "retrieval.json"), {}) or {}).get("suggestions") or {}
        # The owner's blind reviews of link pairs, and the strata every considered pair falls in: how far each kind of
        # verdict can be trusted is measured against a person, not against the models themselves (engine/linkcheck.py).
        self.reviews = [r for r in ((rj(os.path.join(data, "reviews.json"), {}) or {}).get("links") or []) if isinstance(r, dict)]
        self.link_strata = LC.strata(self.items, self.state)
        self.rstats = LC.review_stats(self.reviews, self.link_strata)
        self.runlog = rj(os.path.join(data, "runlog.json"), []) or []
        self.schedule = cron_schedule()
        self.sched_json = jdump(self.run_summary())
        self.digests = sorted((d for d in (rj(p) for p in sorted(glob.glob(os.path.join(data, "digests", "*.json")))) if d),
                              key=lambda d: d["date"], reverse=True)
        # A day whose saved headline is the prompt's placeholder ("max 80 chars, ...") reads as the engine would title it
        # without one; the next run that writes that day's digest replaces it for good.
        for d in self.digests:
            if PR.echoes_template(d.get("headline", "")):
                its = [self.items[i] for i in d.get("items", []) if i in self.items]
                tops = Counter(it["topic"] for it in its).most_common(2)
                d["headline"] = f"{len(its)} discoveries, mostly in {' and '.join(self.tmap.get(t, {}).get('name', t) for t, _ in tops)}" if tops else "The day's discoveries"
        self.reflections = sorted((r for r in (rj(p) for p in sorted(glob.glob(os.path.join(data, "reflections", "*.json")))) if r),
                                  key=lambda r: r["date"], reverse=True)
        self.A = rj(os.path.join(data, "analysis.json"), {}) or {}
        L = os.path.join(data, "learn")
        self.values = rj(os.path.join(L, "values.json"), {}) or {}
        self.atlas = rj(os.path.join(L, "atlas.json"), {}) or {}
        self.atlas_pos = self.atlas.get("pos", {})
        self.bandit = rj(os.path.join(L, "bandit.json"), {}) or {}
        self.concepts = defaultdict(list)
        for it in self.by_date:
            for c in it.get("concepts", []):
                self.concepts[c].append(it)
        self.clusters = self.A.get("clusters", [])
        self.cmap = {c["id"]: c for c in self.clusters}
        self.item_cluster = self.A.get("item_cluster", {})
        self.graph = self.A.get("graph", {})

    # ── helpers ────────────────────────────────────────────────
    def write(self, rel, content, pack=False):
        if pack:
            self.packable.append(rel)
        path = os.path.join(self.out, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(content)

    def url(self, it):
        return f"/d/{it['slug']}/"

    def tvar(self, topic_id):
        return f"var(--t{self.tidx.get(topic_id, 0) % 12})"

    def chip(self, topic_id):
        t = self.tmap.get(topic_id)
        if not t:
            return ""
        return f'<a class="chip" style="--c:{self.tvar(topic_id)}" href="/topics/{E(topic_id)}/">{E(t["name"])}</a>'

    def ev_badge(self, it, short=False):
        ev = it.get("evidence") or {}
        s = ev.get("strength")
        if s not in STRENGTH:
            return ""
        k = STRENGTH.index(s) + 1
        bars = "".join(f'<i class="{"on" if j < k else ""}"></i>' for j in range(4))
        typ = ev.get("type") if ev.get("type") not in (None, "unspecified") else ""
        label = s.title() + ("" if short or not typ else f" · {typ}")
        return f'<span class="badge" title="Evidence: {E(s)}{(" (" + E(typ) + ")") if typ else ""}. {E(STRENGTH_HELP[s])}"><span class="bars">{bars}</span>{E(label)}</span>'

    def nov_badge(self, it):
        n = it.get("novelty_level")
        if n not in NOVELTY:
            return ""
        k = NOVELTY.index(n) + 1
        bars = "".join(f'<i class="{"on" if j < k else ""}"></i>' for j in range(4))
        return f'<span class="badge nov" title="Novelty: {E(n)}. {E(it.get("novelty_rationale", ""))}"><span class="bars">{bars}</span>{E(n.title())}</span>'

    def authors(self, it, n=3):
        a = (it.get("biblio") or {}).get("authors") or []
        if not a:
            return ""
        return ", ".join(a[:n]) + (" et al." if len(a) > n else "")

    def rel_mark(self, rel):
        label, fam, dash, meaning = RELATIONS.get(rel, RELATIONS["context"])
        return f'<span class="rel" style="--r:var(--r-{fam})" title="{E(meaning)}"><i class="{dash}"></i>{E(label)}</span>'

    def cite(self, text):
        def rep(m):
            out = []
            for iid in re.split(r"\s*,\s*", m.group(1)):
                it = self.items.get(iid)
                out.append(f'<a class="cite" href="{self.url(it)}" title="{E(it["title"])}">[{len(out) + 1}]</a>' if it else "")
            return "".join(out)
        return re.sub(r"\[((?:[0-9a-f]{12})(?:\s*,\s*[0-9a-f]{12})*)\]", rep, text)

    def paras(self, text):
        blocks = [b.strip() for b in re.split(r"\n\s*\n", text or "") if b.strip()]
        return "".join(f"<p>{self.cite(E(b)).replace(chr(10), '<br>')}</p>" for b in blocks)

    # ── authority (OpenAlex) ───────────────────────────────────
    @staticmethod
    def young(it, a):
        """Under a year between publication and the OpenAlex check: too soon for a citation score to mean anything."""
        pub = parse_date(it.get("published")) or (parse_date(f'{a["year"]}-07-01') if a.get("year") else None)
        seen = parse_date(a.get("checked")) or datetime.now(timezone.utc).date()
        return bool(pub) and (seen - pub).days < 365

    @classmethod
    def auth(cls, it):
        a = it.get("authority") or {}
        if it.get("retracted"):  # a Crossref retraction notice counts even where OpenAlex has not caught up
            a = {**a, "found": True, "retracted": True, "status": "retracted"}
        if not a.get("found"):
            return None
        # A field-weighted impact of 0.00 or a "0th percentile" for a paper weeks old reads as a verdict; it is only a
        # clock. Both scores are withheld (shown as too new to judge) until the paper is a year old.
        if cls.young(it, a) and (a.get("fwci") is not None or a.get("percentile") is not None):
            a = {**a, "fwci": None, "percentile": None, "top1": False, "top10": False, "young": True}
        return a

    def status_badge(self, it, short=False):
        a = self.auth(it)
        if not a:
            return ""
        if a.get("retracted"):
            return '<span class="badge st bad" title="Flagged as retracted in OpenAlex (Retraction Watch)">⚠ Retracted</span>'
        if a.get("status") == "published":
            v = a.get("venue") or "a journal or conference"
            return f'<span class="badge st pub" title="Published in {E(v)}">Published{"" if short else " · " + E(clip(v, 40))}</span>'
        return '<span class="badge st pre" title="Not yet found in a journal or conference">Preprint</span>'

    @staticmethod
    def notices_html(it):
        """Corrections, retractions and expressions of concern recorded in Crossref."""
        n = it.get("notices") or {}
        if not n.get("checked"):
            return ""
        items = n.get("items") or []
        if not items:
            return f'<p class="muted small">No corrections, retractions or expressions of concern in Crossref (checked {nice_date(n["checked"])}).</p>'
        rows = "".join(f'<li><b>{E(x.get("label") or x.get("type") or "Notice")}</b>{" · " + nice_date(x["date"]) if x.get("date") else ""} · '
                       f'<a href="{E(safe_url(x.get("notice")) or "#")}" rel="external nofollow noopener">read the notice</a>'
                       f'{" <span class=muted>(Retraction Watch)</span>" if x.get("source") == "retraction-watch" else ""}</li>' for x in items)
        return f'<div class="callout{" warn" if any(x.get("type") in ("retraction", "expression_of_concern") for x in items) else ""}"><b>Notices on this paper</b><ul class="plain">{rows}</ul></div>'

    @staticmethod
    def cited_html(it):
        """Who cites this discovery and why, from Semantic Scholar."""
        c = it.get("cited") or {}
        if not c.get("found"):
            return ""
        n, inf, I = c.get("n", 0), c.get("influential", 0), c.get("intents") or {}
        if not n:
            return f'<p class="muted">No citing papers recorded in Semantic Scholar yet (checked {nice_date(c["checked"])}).</p>'
        why = ", ".join(f"{v} for its {k if k != 'methodology' else 'method'}{'s' if k == 'result' else ''}" for k, v in I.items() if v)
        h = (f'<p>{n:,}{"+" if c.get("capped") else ""} citing paper{"s" if n != 1 else ""} in Semantic Scholar, {inf} of them influential'
             f'{" (cited " + why + ")" if why else ""}. <span class="muted">Checked {nice_date(c["checked"])}.</span></p>')
        notes = c.get("notable") or []
        def row(x):
            quote = f'<blockquote>{E(x["context"])}</blockquote>' if x.get("context") else ""
            tags = (" · influential" if x.get("influential") else "") + (" · cites its results" if "result" in (x.get("intents") or []) else "")
            return (f'<li><a href="{E(safe_url(x.get("url")) or "#")}" rel="external nofollow noopener">{E(x["title"])}</a>'
                    f' <span class="muted small">{x.get("year") or ""}{tags}</span>{quote}</li>')
        if notes:
            h += '<ul class="cites">' + "".join(row(x) for x in notes) + "</ul>"
        h += '<p class="muted small">Why a paper is cited (background, method, result) and whether a citation is influential are classified by Semantic Scholar, not by this engine.</p>'
        return h

    @staticmethod
    def pct_text(a):
        p = a.get("percentile")
        if p is None:
            return None
        if a.get("top1"):
            return "top 1%"
        top = max(1, round((1 - p) * 100))
        return f"top {top}%" if top <= 50 else f"{round(p * 100)}th percentile"

    def standing(self, it):
        """The 'Publication & standing' section: what OpenAlex records about this paper, with its source."""
        a = self.auth(it)
        raw = it.get("authority") or {}
        if not a:
            if raw.get("checked"):
                return (f'<p class="muted">No OpenAlex record yet (checked {tm(raw["checked"])}). New preprints usually appear '
                        f'within a few days; the engine keeps checking.</p>')
            return ""
        h = ""
        if a.get("retracted"):
            h += ('<div class="callout warn"><b>This paper is flagged as retracted</b> (Retraction Watch data, via OpenAlex or Crossref). '
                  'Treat its findings as unreliable; it no longer counts as evidence for any question.</div>')
        if a.get("status") == "published":
            vt = {"journal": "journal", "conference": "conference", "book series": "book series"}.get(a.get("venue_type"), "venue")
            pdoi = safe_url(a.get("published_doi"))
            venue = E(a.get("venue") or "a journal or conference")
            venue = f'<a href="{E(pdoi)}" rel="external nofollow noopener">{venue}</a>' if pdoi else venue
            h += (f'<p><b>Published</b> in {venue} <span class="muted">({vt}{", " + E(a["publisher"]) if a.get("publisher") else ""}'
                  f'{", " + str(a["year"]) if a.get("year") else ""})</span>. Publication in a journal or conference usually means '
                  f'peer review, though standards vary by venue.</p>')
        elif not a.get("retracted"):
            h += ('<p><b>Preprint.</b> No journal or conference version is recorded yet, so it has not necessarily been peer '
                  'reviewed. Many strong papers start this way; read the claims with that in mind.</p>')
        pct = self.pct_text(a)
        fw = a.get("fwci")
        tiles = [("Citations", f'{a.get("cited_by", 0):,}', f"as of {nice_date(a.get('checked'))}"),
                 ("Field-weighted impact", f"{fw:.2f}" if isinstance(fw, (int, float)) else "—",
                  "1.00 = world average for its field and year" if isinstance(fw, (int, float)) else
                  "too new to judge: under a year old" if a.get("young") else "not scored by OpenAlex"),
                 ("Citation percentile", pct or "—", "among papers of its field and year" if pct else
                  "too new to judge: under a year old" if a.get("young") else "not scored by OpenAlex")]
        if a.get("references") is not None:
            tiles.append(("References", f'{a["references"]:,}', "works it cites"))
        h += '<div class="tiles">' + "".join(f'<div class="tile"><div class="k">{k}</div><b>{v}</b><span>{E(n)}</span></div>' for k, v, n in tiles) + "</div>"
        yrs = [y for y in a.get("citations_by_year") or [] if y[1]]
        if len(yrs) >= 2:
            mx = max(c for _, c in yrs)
            h += ('<div class="cy" role="img" aria-label="Citations by year">' + "".join(
                f'<div><i style="height:{max(4, round(c / mx * 44))}px" title="{y}: {c} citations"></i><span>{y}</span><b>{c}</b></div>' for y, c in yrs) + "</div>")
        rows = []
        if a.get("institutions"):
            rows.append(("Institutions", E("; ".join(a["institutions"][:8])) + (f' <span class="muted">and {len(a["institutions"]) - 8} more</span>' if len(a["institutions"]) > 8 else "")))
        if a.get("field"):
            rows.append(("Field", E(" › ".join(x for x in (a.get("field"), a.get("subfield"), a.get("topic")) if x))))
        oa = a.get("oa_status")
        if oa:
            OA = {"gold": "open in an open-access journal", "diamond": "open, no fees to read or publish", "green": "free copy in a repository",
                  "hybrid": "open in a subscription journal", "bronze": "free to read on the publisher site", "closed": "paywalled"}
            link = safe_url(a.get("oa_url"))
            rows.append(("Open access", f'{E(oa.title())} <span class="muted">({OA.get(oa, "")})</span>' + (f' · <a href="{E(link)}" rel="external nofollow noopener">free copy ↗</a>' if link and oa != "closed" else "")))
        if a.get("type"):
            rows.append(("Work type", E(a["type"].replace("-", " "))))
        if rows:
            h += '<dl class="facts">' + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in rows) + "</dl>"
        oid = safe_url(a.get("openalex"))
        h += (f'<p class="note">Source: <a href="{E(oid)}" rel="external nofollow noopener">OpenAlex record</a>, matched by '
              f'{"arXiv id" if a.get("matched_by") == "arxiv" else "DOI"}, checked {tm(a.get("checked"))}. Citation counts lag and '
              f'grow; the record is refreshed every few weeks. Impact measures compare with papers of the same field and year.</p>')
        return h

    def card(self, it, show_topic=True):
        n = len(it.get("links", []))
        au = self.authors(it, 2)
        links = f'<span>{n} link{"s" if n != 1 else ""}</span>' if n else ""
        return (f'<article class="card" data-topic="{E(it["topic"])}" data-read-id="{it["id"]}">'
                f'<div class="head">{self.chip(it["topic"]) if show_topic else ""}{self.ev_badge(it, True)}{self.status_badge(it, True)}'
                f'<button class="star" data-id="{it["id"]}" aria-pressed="false" aria-label="Save">☆</button></div>'
                f'<h3><a href="{self.url(it)}">{E(it["title"])}</a></h3><p>{E(clip(it["summary"], 300))}</p>'
                f'<div class="meta"><span>{E(it["source"])}</span>{f"<span>{E(au)}</span>" if au else ""}'
                f'<span>{tm(it["added"])}</span>{links}</div></article>')

    def page(self, rel, title, body, desc="", active="", body_class="", head="", scripts="", width="wide", image=None, image_alt="", pack=False):
        if pack:
            self.packable.append(rel)
        link = lambda h, n: f'<a href="{h}"{" class=on" if h == active else ""}{" aria-current=page" if h == active else ""}>{n}</a>'
        mine = lambda g: any(h == active for h, _ in g[2])
        links = (f'<a class="navmap{" on" if active == "/" else ""}" href="/"{" aria-current=page" if active == "/" else ""}>Map</a>'
                 + "".join(f'<details class="navmore"><summary{" class=on" if mine(g) else ""}>{g[0]}</summary><div class="navpop"><span class="navhint">{g[1]}</span>'
                           + "".join(link(h, n) for h, n in g[2]) + "</div></details>" for g in NAV_GROUPS)
                 + '<span class="navflat">' + "".join(f'<span class="navsec"><span class="navh">{g[0]}</span>' + "".join(link(h, n) for h, n in g[2]) + "</span>"
                                                     for g in NAV_GROUPS) + "</span>")
        full = E(f"{title} · {self.site['title']}" if title else f"{self.site['title']} · a living map of discovery")
        d = E(clip(desc or self.site.get("tagline", ""), 200))
        base = self.site.get("url", "").rstrip("/")
        canon = base + "/" + rel.replace("index.html", "") if base else ""
        footer = (f'<footer class="site"><div class="in"><span>{E(self.site.get("tagline", ""))}</span>'
                  f'<span>Machine-written from public sources — check the originals. Notes <a href="/legal/#notes-licence" rel="license">CC BY 4.0</a> · <a href="/methods/">Methods</a> · <a href="/data/">Data</a> · <a href="/api/">API</a> · '
                  f'<a href="/runs/">Runs</a> · <a href="/settings/">Settings</a> · <a href="/feed.xml">Feed</a> · <a href="/legal/">Legal</a>'
                  f'<span class="nextrun" data-nextrun></span></span></div></footer>')
        # A long plain-text title gets the smaller title size.
        body = re.sub(r"<h1>([^<]{56,})</h1>", r'<h1 class="long">\1</h1>', body)
        main = body if body_class == "mind" else f'<div class="{width}">{body}</div>'
        self.write(rel, f"""<!doctype html><html lang="en" data-theme="light"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<script src="/assets/boot.js"></script>
<meta name="theme-color" content="#f6f7f9">
<title>{full}</title><meta name="description" content="{d}">
<meta property="og:title" content="{full}"><meta property="og:description" content="{d}"><meta property="og:type" content="{"article" if image else "website"}">
<meta property="og:site_name" content="{E(self.site['title'])}">{f'<meta property="og:url" content="{E(canon)}">' if canon else ''}{self.og_meta(image, image_alt or title, base)}
{f'<link rel="canonical" href="{E(canon)}">' if canon else ''}
<link rel="stylesheet" href="/assets/style.css"><link rel="manifest" href="/manifest.webmanifest"><link rel="alternate" type="application/atom+xml" href="/feed.xml" title="{E(self.site['title'])}">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'><circle cx='16' cy='16' r='15' fill='%231b64be'/><g fill='white'><circle cx='9' cy='20' r='2.6'/><circle cx='15' cy='11' r='2.6'/><circle cx='23' cy='15' r='2.6'/></g></svg>">
<script src="/assets/app.js" defer></script>{head}</head><body class="{body_class}">
<a class="sr" href="#main">Skip to content</a>
<header class="top"><div class="in"><a class="brand" href="/">{LOGO}<span class="bname">{E(self.site["title"])}</span></a><nav class="nav" aria-label="Main">{links}</nav>
<div class="tools"><button class="iconbtn search-btn" data-palette title="Search (⌘K or /)">{ICONS['search']}<span class="lbl">Search</span><kbd>⌘K</kbd></button>
<a class="iconbtn" href="/saved/" title="Saved discoveries">{ICONS['star']}<span class="count" id="savedCount"></span></a>
<button class="iconbtn" id="themeBtn" title="Toggle theme (t)">{ICONS['moon']}</button>
<span style="position:relative"><button class="iconbtn" id="prefsBtn" aria-expanded="false" aria-controls="prefsPop" title="Display settings">{ICONS['sliders']}</button><div class="pop" id="prefsPop" hidden></div></span>
<button class="iconbtn menu-toggle" id="menuBtn" aria-label="Menu">{ICONS['menu']}</button></div></div></header>
<main id="main">{main}</main>{footer}<script type="application/json" id="sched">{self.sched_json}</script>{scripts}
</body></html>""")

    # ── build ──────────────────────────────────────────────────
    def build(self):
        if os.path.exists(self.out):
            shutil.rmtree(self.out)
        os.makedirs(self.out)
        shutil.copytree(os.path.join(ROOT, "web", "assets"), os.path.join(self.out, "assets"))
        with open(os.path.join(self.out, "assets", "boot.js"), "w", encoding="utf-8") as f:
            f.write(HEAD_JS + "\n")
        for name in ("_headers", "robots.txt"):
            shutil.copy(os.path.join(ROOT, "web", name), os.path.join(self.out, name))
        self.people = PPL.People(self)
        self.world = WORLD.World(self)
        self.share_cards()
        self.mind()
        self.today()
        self.days()
        for it in self.items.values():
            self.item_page(it)
        self.library()
        self.topic_pages()
        self.concept_pages()
        self.cluster_pages()
        self.question_page()
        self.reflection_pages()
        self.conversation()
        self.uncharted()
        self.horizon()
        self.world.page()
        self.thesis_page()
        self.ingenuity()
        self.simulate()
        self.analysis()
        self.observatory()
        self.runs_page()
        self.methods()
        self.legal()
        self.data_page()
        self.saved_page()
        self.review_page()
        self.investigation_pages()
        self.explore_page()
        self.evidence_page()
        self.atlas_page()
        self.trail_page()
        self.people.pages()
        self.for_you_page()
        openkg.build(self)
        self.settings()
        self.search()
        self.feed()
        redirect = lambda to: f'<!doctype html><meta http-equiv="refresh" content="0;url={to}"><link rel="canonical" href="{to}">'
        self.write("graph/index.html", redirect("/"))
        self.write("about/index.html", redirect("/methods/"))
        self.merged_redirects(redirect)
        self.page("404.html", "Not found", '<div class="wrap"><h1>Lost in the corpus</h1><p>That page doesn\'t exist. <a href="/">Back to the map</a> or press <kbd>/</kbd> to search.</p></div>')
        self.finish()
        if self.pack:
            host = re.sub(r"^https?://", "", self.site.get("url", "")).strip("/")
            if self.packable:
                n, b = PACK.pack(self.out, self.packable, host)
                print(f"packed {n} researcher, concept and discovery records into {b} bundles (served by web/worker.js)")
            parts = PACK.split(self.out, host)
            if parts:
                print(f"split {len(parts)} large downloads into {sum(k for _, _, k in parts)} parts (joined by web/worker.js): "
                      + ", ".join(f"{a} {size / 1048576:.1f} MiB" for a, size, _ in parts))
            # Cloudflare's free plan refuses a deploy with more than 20,000 files or any file over 25 MiB: say so here, plainly.
            count = sum(len(f) for _, _, f in os.walk(self.out))
            big = PACK.check(self.out)
            print(f"site: {count:,} files (Cloudflare's limit is 20,000)")
            if big or count > 20000:
                why = ([f"{count:,} files (the limit is 20,000)"] if count > 20000 else []) + [f"{r} is {n / 1048576:.1f} MiB (the limit is 25)" for r, n in big]
                raise SystemExit("Cloudflare would refuse this site: " + "; ".join(why))
        print(f"built {len(self.items)} items, {len(self.digests)} days, {len(self.questions)} questions, {len(self.clusters)} clusters → {self.out}")

    def share_cards(self):
        """Link-preview pictures: one for the site, one per discovery (see share.py). Skipped without Pillow."""
        self.og_default, self.og_cards = None, {}
        if not SHARE.available():
            print("share cards skipped: Pillow is not installed")
            return
        spiral, topics = list(reversed(self.by_date[:900])), [t["id"] for t in self.topics]
        self.og_default = SHARE.Cards(self.site, spiral, topics, self.out).default()
        year = lambda it: (it.get("biblio") or {}).get("year") or (it.get("published") or it.get("date") or "")[:4]
        jobs = [(it, (self.tmap.get(it["topic"]) or {}).get("name", ""), self.authors(it, 3), year(it)) for it in self.items.values()]
        self.og_cards = SHARE.draw_items(self.site, spiral, topics, self.out, jobs)

    def og_meta(self, image, alt, base):
        image = image or self.og_default
        if not image or not base:
            return '<meta name="twitter:card" content="summary">'
        return (f'<meta property="og:image" content="{E(base + image)}"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">'
                f'<meta property="og:image:alt" content="{E(clip(alt, 200))}"><meta name="twitter:card" content="summary_large_image">')

    def finish(self):
        """Last pass over the output: version asset links so browsers can cache them for a year, then write the
        sitemap, security.txt and the web app manifest."""
        import hashlib
        adir = os.path.join(self.out, "assets")
        ver = {}
        for d, _, fs in os.walk(adir):
            for f in fs:
                fp = os.path.join(d, f)
                with open(fp, "rb") as fh:
                    ver["/" + os.path.relpath(fp, self.out).replace(os.sep, "/")] = hashlib.sha256(fh.read()).hexdigest()[:10]
        ref = re.compile(r'((?:src|href|data-lib)=")(/assets/[^"?#]+)(")')
        base = self.site.get("url", "").rstrip("/")
        urls = []
        for d, _, fs in os.walk(self.out):
            for f in fs:
                if not f.endswith(".html"):
                    continue
                fp = os.path.join(d, f)
                with open(fp, encoding="utf-8") as fh:
                    h = fh.read()
                h2 = ref.sub(lambda m: m.group(1) + m.group(2) + (f"?v={ver[m.group(2)]}" if m.group(2) in ver else "") + m.group(3), h)
                if h2 != h:
                    with open(fp, "w", encoding="utf-8") as fh:
                        fh.write(h2)
                rel = os.path.relpath(fp, self.out).replace(os.sep, "/")
                if f == "index.html" and 'http-equiv="refresh"' not in h[:400] and not rel.startswith("assets/"):
                    urls.append("/" + rel[: -len("index.html")])
        if base:
            urls.sort(key=lambda u: (u.count("/"), u))
            self.write("sitemap.xml", '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                       + "".join(f"<url><loc>{E(base + u)}</loc></url>\n" for u in urls) + "</urlset>\n")
            with open(os.path.join(self.out, "robots.txt"), "a", encoding="utf-8") as fh:
                fh.write(f"\nSitemap: {base}/sitemap.xml\n")
            expires = (datetime.now(timezone.utc) + timedelta(days=180)).strftime("%Y-%m-%dT00:00:00Z")
            self.write(".well-known/security.txt",
                       "# Report security problems privately through the advisory form (first Contact). If it is unavailable, open an issue\n# that says only that you have a security report, and a private channel will be arranged.\n"
                       f"Contact: {REPO_URL}/security/advisories/new\nContact: {REPO_URL}/issues\nExpires: {expires}\nPreferred-Languages: en\n"
                       f"Canonical: {base}/.well-known/security.txt\nPolicy: {base}/legal/#security\n")
        self.write("manifest.webmanifest", json.dumps({
            "name": self.site["title"], "short_name": self.site["title"], "description": self.site.get("tagline", ""),
            "start_url": "/", "scope": "/", "display": "standalone", "background_color": "#f6f7f9", "theme_color": "#f6f7f9",
            "icons": [{"src": "/assets/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"}]}, indent=1))

    def atlas_quality(self):
        """One sentence on how faithful the flat map of meaning is, from the numbers the engine records each run."""
        a = self.atlas
        if "kept" not in a:
            return ""
        pct = lambda v: f"{round(100 * float(v))}%"
        return (f"On the latest run it kept {pct(a['kept'])} of each discovery's {int(a.get('k', 8))} nearest neighbours in meaning "
                f"as its nearest on the map (plain PCA keeps {pct(a.get('kept_pca', 0))}; chance would keep {pct(a.get('chance', 0))}). "
                "So near on the map means alike, but long distances and directions across it carry little meaning."
                + (f" {len(a['approx']):,} discoveries read while no embedding model answered are not placed by meaning: each sits beside the "
                   "discoveries it has confirmed links to, or else those it shares most words with, until its embedding arrives." if a.get("approx") else ""))

    def counts(self):
        return {
            "nodes": len(self.items),
            "links": sum(1 for it in self.items.values() for l in it.get("links", []) if not l.get("back")),
            "concepts": sum(1 for v in self.concepts.values() if len(v) >= 2),
            "open": sum(1 for q in self.questions if q["status"] == "open"),
            "explored": sum(1 for q in self.questions if q["status"] in ("answered", "explored")),
            "evidence": sum(len(q.get("evidence_notes") or {}) for q in self.questions),
            "last": (self.state.get("last_run") or {}).get("at", ""),
            "clusters": len(self.clusters),
            "sources": len({it["source"] for it in self.items.values()}),
        }

    def stats_line(self):
        s = self.counts()
        last = f'<span><a href="/runs/">last cycle</a> {tm(s["last"], "datetime")}</span>' if s["last"] else ""
        last += '<span class="nextrun" data-nextrun></span>' 
        return (f'<div class="stats"><span><b>{s["nodes"]:,}</b> discoveries</span><span><b>{s["links"]:,}</b> connections</span>'
                f'<span><b>{s["concepts"]:,}</b> shared concepts</span><span><b>{s["clusters"]}</b> themes</span>'
                f'<span><b>{s["open"]}</b> questions under investigation</span><span><b>{s["evidence"]}</b> pieces of evidence</span>'
                f'<span><b>{s["explored"]}</b> answered or partly answered</span>{last}</div>')

    # ── emerging hubs: what keeps gathering discoveries ───────
    def hubs(self, keep, top=10):
        """Ideas, circles of researchers and people that keep drawing discoveries to them, ranked by how much of that
        happened lately. Recent = the last third of the library's life (at least three days). State: forming (first
        seen in that window), growing (two or more recent arrivals on an older base) or steady."""
        its = [self.items[i] for i in keep]
        if not its:
            return []
        d0, d1 = min(it["date"] for it in its), max(it["date"] for it in its)
        span_days = (datetime.strptime(d1, "%Y-%m-%d") - datetime.strptime(d0, "%Y-%m-%d")).days
        cut = (datetime.strptime(d1, "%Y-%m-%d") - timedelta(days=max(3, span_days // 3))).strftime("%Y-%m-%d")
        topics = [t["id"] for t in self.topics]
        cands = []

        def add(kind, key, name, url, ids, extra=None):
            ids = sorted({i for i in ids if i in keep}, key=lambda i: self.items[i]["date"])
            if len(ids) < (2 if kind == "person" else 3):
                return
            tc = Counter(self.items[i]["topic"] for i in ids)
            recent = sum(self.items[i]["date"] > cut for i in ids)
            first = self.items[ids[0]]["date"]
            state = "forming" if first > cut else "growing" if recent >= 2 else "steady"
            score = recent * (1 + 0.5 * (len(tc) - 1)) + 0.25 * len(ids) + (0.5 if kind == "circle" else 0) - (0.75 if kind == "person" else 0)
            cands.append({"id": f"hub:{kind}:{key}", "kind": kind, "t": name, "u": url, "m": ids, "n": len(ids), "recent": recent,
                          "g": topics.index(tc.most_common(1)[0][0]) if tc.most_common(1)[0][0] in topics else 0, "span": len(tc),
                          "state": state, "first": first, "last": self.items[ids[-1]]["date"], "score": round(score, 2), **(extra or {})})
        for c, xs in self.concepts.items():
            add("concept", slug(c), c, f"/concepts/{slug(c)}/", [x["id"] for x in xs])
        PP = getattr(self, "people", None)
        if PP:
            for c in PP.circ:
                add("circle", str(c["n"]), PP.circle_name(c), f"/people/network/#circle-{c['n']}", c["items"],
                    {"ppl": len(c["members"]), "who": [PP.P[k]["name"] for k in c["lead"][:3]]})
            for p in PP.P.values():
                if len(p["items"]) >= 2:
                    add("person", p["key"], p["name"], p["url"], p["items"])
        cands.sort(key=lambda h: (-h["score"], -h["n"], h["t"]))
        out = []
        for h in cands:   # one hub per group of discoveries: skip near-duplicates of a stronger hub
            m = set(h["m"])
            if any(len(m & set(o["m"])) / len(m | set(o["m"])) >= 0.6 for o in out):
                continue
            out.append(h)
            if len(out) >= top:
                break
        return out

    # ── the map: home page ─────────────────────────────────────
    def mind_data(self):
        items = self.by_date[:900]
        keep = {it["id"] for it in items}
        topics = [t["id"] for t in self.topics]
        nodes, links = [], []
        # The people and rising fields behind each discovery, so the map can open either from a discovery's card.
        PP = self.people
        rise = [r for r in self.rising() if any(i in keep for i in r["ids"])]
        hz = defaultdict(list)
        for k, r in enumerate(rise):
            for i in r["ids"]:
                hz[i].append(k)
        who = {}
        for it in items:
            for k in PP.anchors(it["id"]):
                if k in PP.P:
                    who.setdefault(PP.P[k]["slug"], [PP.P[k]["name"], []])[1].append(it["id"])
        for it in items:
            deg = sum(1 for l in it.get("links", []) if l["id"] in keep)
            cl = self.item_cluster.get(it["id"])
            nodes.append({"id": it["id"], "k": "i", "t": it["title"], "g": topics.index(it["topic"]) if it["topic"] in topics else 0,
                          "cl": next((i for i, c in enumerate(self.clusters) if c["id"] == cl), -1),
                          "v": self.values.get(it["id"]), "nov": it.get("novelty"),
                          "tp": it["topic"], "d": it["date"], "deg": deg, "s": clip(it["summary"], 320), "w": clip(it.get("why_it_matters", ""), 220),
                          "src": it["source"], "u": self.url(it), "ev": (it.get("evidence") or {}).get("strength"), **self.slice_fields(it), "pp": [PP.P[k]["slug"] for k in PP.anchors(it["id"])[:3] if k in PP.P],
                          "np": len(PP.by_item.get(it["id"]) or []), **({"hz": hz[it["id"]]} if it["id"] in hz else {}),
                          **({"a": self.atlas_pos[it["id"]]} if it["id"] in self.atlas_pos else {}),
                          **({"geo": g} if (g := self.world.node_geo(it["id"])) else {})})
            for l in it.get("links", []):
                if not l.get("back") and l["id"] in keep:
                    r2 = (l.get("second") or {}).get("relation")
                    links.append({"source": l["id"], "target": it["id"], "r": l["relation"], "n": l.get("note", ""),
                                  **({"sim": l["score"]} if l.get("score") is not None else {}), **({"r2": r2} if r2 and r2 != l["relation"] else {}),
                                  **({"h": l["human"]} if l.get("human") else {}), **({"m2": 1} if LC.model_verdict(l) == "confirmed" else {})})
        # Kinship: each discovery's two closest neighbours in meaning (embedding cosine), where no relation was
        # written down. Faint threads: resemblance the engine measured but hasn't explained.
        said = {frozenset((l["source"], l["target"])) for l in links}
        kin = set()
        for it in items:
            for j, sim in [x for x in (self.A.get("neighbours") or {}).get(it["id"], []) if x[0] in keep][:2]:
                pair = frozenset((it["id"], j))
                if sim >= 0.4 and pair not in said and pair not in kin:
                    kin.add(pair)
                    links.append({"source": j, "target": it["id"], "r": "kin", "w": round(sim, 3)})
        for c, its in self.concepts.items():
            its = [it for it in its if it["id"] in keep]
            if len(its) < 2:
                continue
            cid = "c:" + slug(c)
            span = len({it["topic"] for it in its})
            nodes.append({"id": cid, "k": "c", "t": c, "n": len(its), "span": span,
                          "d": sorted(it["date"] for it in its)[1], "u": f"/concepts/{slug(c)}/"})
            links += [{"source": it["id"], "target": cid, "r": "concept"} for it in its]
        for q in self.questions:
            if q["status"] not in ("open", "answered", "explored"):
                continue
            nodes.append({"id": q["id"], "k": "q", "t": q["text"], "st": q["status"], "d": q["created"][:10],
                          "ev": len(q["evidence"]), "u": f"/questions/#{q['id']}", "kind": QKIND.get(q.get("kind"), ""), "settles": q.get("settles", ""),
                          "s": clip((q.get("answer") or {}).get("text", "") or q.get("why", ""), 320)})
            links += [{"source": i, "target": q["id"], "r": "evidence"} for i in q["evidence"] if i in keep]
        # The working thesis as an argument: the thesis, the pillars it rests on, and each discovery's stance on a pillar.
        tname, tv, _ = self.thesis_now()
        thesis = None
        if tv:
            nodes.append({"id": "thesis", "k": "t", "t": tname, "s": tv["statement"], "conf": tv.get("confidence"), "ver": tv.get("version", 0),
                          "d": tv.get("date") or (items[-1]["date"] if items else ""), "u": "/thesis/"})
            for p in tv.get("pillars") or []:
                pid = "p:" + p["id"]
                nodes.append({"id": pid, "k": "p", "t": p["text"], "st": p.get("status", "new"), "n": len(p.get("evidence") or []),
                              "d": tv.get("date") or "", "u": f"/thesis/#{p['id']}"})
                links.append({"source": pid, "target": "thesis", "r": "pillar"})
                for e in p.get("evidence") or []:
                    if e["id"] in keep:
                        links.append({"source": e["id"], "target": pid, "r": "arg", "st": e["stance"], "n": e.get("claim", "")})
            thesis = {"name": tname, "version": tv.get("version", 0)}
        today = self.digests[0] if self.digests else None
        themes = [{"id": c["id"], "label": c["label"], "size": c["size"], "concepts": c.get("concepts", [])[:4], "u": f"/clusters/{c['id']}/",
                   "topics": c.get("topics", {}), "cohesion": c.get("cohesion"),
                   "new": sum(1 for i in c.get("items", []) if i in self.items and self.items[i]["date"] >= (self.by_date[0]["date"] if self.by_date else "") )}
                  for c in self.clusters]
        return {
            "who": who, "rising": [{"key": r["key"], "term": r["term"], "g1": r["m"]["g1"], "year": r["m"]["year"], "papers": r["m"]["papers"],
                                    "share": r["m"]["share"], "field": r.get("field") or "all"} for r in rise],
            "themes": themes, "insights": self.insights(keep), "persona": self.persona_state(), "thesis": thesis, "hubs": self.hubs(keep),
            "topics": [{"id": t["id"], "name": t["name"], "u": f"/topics/{t['id']}/"} for t in self.topics],
            "relations": {k: {"label": v[0], "fam": v[1], "dash": v[2], "meaning": v[3]} for k, v in RELATIONS.items()},
            "nodes": nodes, "links": links, "stats": self.counts(), **({"atlas": {k: self.atlas[k] for k in ("k", "kept", "kept_pca", "chance")}} if "kept" in self.atlas else {}),
            "today": {"date": today["date"], "headline": today.get("headline", ""), "narrative": today.get("narrative", ""),
                      "items": [i for i in today["items"] if i in keep][::-1]} if today else None,
            "chasing": [q["id"] for q in self.questions if q["status"] == "open"][:6],
            "reflection": {"title": self.reflections[0]["title"], "u": f"/reflections/{self.reflections[0]['date']}/"} if self.reflections else None,
        }

    EC_KEY = {"Established": "est", "Supported": "sup", "Preliminary": "pre", "Hypothesis": "hyp", "Opinion": "op",
              "Software": "sw", "Dataset": "ds", "Retracted": "ret"}

    @staticmethod
    def via_code(it):
        """How the engine came to read a discovery, in one letter for the map's "Found by" slicer: p following a person,
        q chasing a question, r a citation-graph recommendation, f a watched feed, s a topic search."""
        v = it.get("found_via") or {}
        if v.get("person"):
            return "p"
        if v.get("question"):
            return "q"
        if (v.get("service") or "").startswith("Semantic Scholar rec"):
            return "r"
        if (v.get("query") or "").startswith("http"):
            return "f"
        return "s"

    def slice_fields(self, it):
        """The compact fields the map's slicers filter on: kind, publication record, standing and how it was found."""
        a = self.auth(it)
        ps = "" if not a else "x" if a.get("retracted") else {"published": "p"}.get(a.get("status") or "", "r")
        return {"kd": it.get("kind") or "", "ps": ps, "ec": self.EC_KEY.get(self.ev_class(it)[0], ""), "fv": self.via_code(it)}

    @staticmethod
    def config_persona():
        """Until a run has recorded it, read the persona straight from the config (no YAML dependency needed)."""
        try:
            txt = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "seeds.yaml")).read()
            m = re.search(r"^persona:\s*\n\s+name:\s*(.+)$", txt, re.M)
            return {"name": m.group(1).strip()} if m else {}
        except OSError:
            return {}

    def persona_state(self):
        """What the engine is doing, said plainly and in its own name: computed from its records, no model calls."""
        p = self.params.get("persona") or self.config_persona()
        hist = (self.state.get("history") or [])[-4:]
        recent = [it for it in self.by_date[:12]]
        tot = lambda k: sum((r.get(k) or 0) for r in hist)
        tensions = [(it, l) for it in recent for l in it.get("links", []) if l["relation"] == "contradicts" and not l.get("back")]
        bridges = [(it, l) for it in recent for l in it.get("links", []) if not l.get("back") and l["id"] in self.items
                   and self.items[l["id"]]["topic"] != it["topic"]]
        answered = [q for q in self.questions if q.get("answered_at") and q["answered_at"] >= (hist[0].get("started") or "" if hist else "")]
        trouble = self.model_trouble()
        if trouble:
            state, why = trouble
        elif answered:
            state, why = "Writing up an answer", f"{len(answered)} of my questions gathered enough evidence to answer."
        elif tensions:
            state, why = "Puzzling over a tension", f"{clip(tensions[0][0]['title'], 70)} pulls against something I'd read before."
        elif tot("evidence_judged_yes") >= 2:
            state, why = "Following a lead", f"{tot('evidence_judged_yes')} new pieces of evidence came in for my open questions."
        elif bridges:
            state, why = "Connecting fields", f"{clip(bridges[0][0]['title'], 70)} links to work in a different field."
        elif hist and tot("added") <= len(hist):
            state, why = "Searching", "Little new has passed my bar lately; I'm casting wider."
        else:
            state, why = "Reading", "Taking in new work and looking for what connects."
        cur = sorted((q for q in self.questions if q["status"] == "open"), key=lambda q: (-len(q.get("evidence") or []), q.get("last_searched") or ""))
        thought = next((d.get("thought") for d in self.digests if d.get("thought")), "")
        note = next((r.get("self_note") for r in self.reflections if r.get("self_note")), "")
        surprise = max(recent, key=lambda it: it.get("novelty") or 0, default=None)
        return {"name": p.get("name") or "", "state": state, "why": why, "thought": thought, "note": note, "ask": self.open_ask(),
                "question": cur[0]["id"] if cur else None, "surprise": surprise["id"] if surprise and surprise.get("novelty") else None,
                "dropped": tot("links_dropped"), "against": sum(1 for q in self.questions for n in (q.get("evidence_notes") or {}).values() if n.get("stance") == "against")}

    def model_trouble(self):
        """When the models are what holds the engine back, it says so, rather than a mood: for two days in December 2026
        it said "Little new has passed my bar lately" while no embedding model would answer and 15 runs added nothing.
        Taken from the run history: since when, counted back from the latest run."""
        h = [r for r in (self.state.get("history") or []) if isinstance(r, dict)]
        if not h:
            return None
        nim = lambda r: str(r.get("crashed") or "").startswith("RuntimeError: NIM")
        blocked = lambda r: not r.get("added") and (r.get("read_waited") or r.get("read_stopped") or nim(r))
        partial = lambda r: r.get("read_unembedded") or r.get("vec_waiting") or r.get("vec_waiting_recovered")
        def since(test):
            n = 0
            for r in reversed(h):
                if not test(r):
                    break
                n += 1
            return n, nice_date(str(h[-n].get("started") or h[-n].get("at") or "")).rsplit(" ", 1)[0] if n else ""
        n, day = since(blocked)
        if n:
            if h[-1].get("read_waited"):
                return "Waiting on my models", (f"The model I check new work against hasn't answered since {day}, so I've held "
                                                "off reading. I'll pick up where I left off when it's back.")
            return "Waiting on my models", (f"The models I read with haven't answered since {day}, so nothing new has come in. "
                                            "I'll pick up where I left off when they're back.")
        n, day = since(partial)
        if n:
            return "Reading, linking later", (f"The model I place and link discoveries with hasn't answered since {day}. I'm "
                                              "still reading; what I read is linked and placed on the map once it's back.")
        return None

    # ── conversation with the owner ────────────────────────────
    def persona_name(self):
        return (self.params.get("persona") or self.config_persona()).get("name") or "the engine"

    def issue_url(self, title, hint):
        repo = self.site.get("repo") or "TehauD/curiosity-engine"
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
            return ""
        body = f"<!-- {hint} -->\n\n"
        return f"https://github.com/{repo}/issues/new?title={quote(title)}&body={quote(body)}"

    def open_ask(self):
        """The engine's latest question to the owner, with a link that opens a prefilled reply."""
        ask = next((t for t in reversed(self.dialogue) if t.get("who") == "engine"), None)
        if not ask:
            return None
        name = self.persona_name()
        replied = any(t.get("who") == "owner" and t.get("about") == ask["id"] for t in self.dialogue)
        hint = (f"Write your answer below this line. It is public: it appears on the site's Conversation page. "
                f"{name} reads it at its next run (every few hours), then closes this issue. Only issues opened by the repository's owner are read.")
        return {"id": ask["id"], "text": ask["text"], "why": ask.get("why") or "", "date": ask["date"], "replied": replied,
                "answer": self.issue_url(f"Answer to {name} [{ask['id']}]", hint)}

    def conversation(self):
        name = self.persona_name()
        ask = self.open_ask()
        hint = (f"Write to {name} below this line: a thought, a question, something you want it to look into. It is public. "
                f"{name} reads it at its next run, then closes this issue.")
        write = self.issue_url(f"Tell {name}: ", hint)
        head = (f'<div class="pagehead"><div class="kicker">Conversation</div><h1>Talking with {E(name)}</h1>'
                f'<p class="lede">Each time {E(name)} reflects, it leaves one question here for the person it searches for. Their replies go into its next '
                f'reflection, where it answers them, and they shape the questions it chases and the searches it runs. It weighs what they say against the '
                f'evidence like anything else: it will say so when the research points elsewhere.</p></div>')
        cur = ""
        if ask and not ask["replied"]:
            cur = (f'<div class="panel pad askcard"><div class="kicker gold">{E(name)} asks its owner</div><p class="askq">{E(ask["text"])}</p>'
                   + (f'<p class="muted small">{E(ask["why"])}</p>' if ask["why"] else "")
                   + (f'<p><a class="btn" href="{E(ask["answer"])}" target="_blank" rel="noopener">Answer on GitHub →</a></p>' if ask["answer"] else "")
                   + '<p class="muted xs">For the owner of this site: only their replies are read, and answers are public.</p></div>')
        # A question asked again in other words is shown once, as last asked.
        engine = [t for t in self.dialogue if t.get("who") == "engine"]
        again = {t["id"] for k, t in enumerate(engine) if any(similar_ask(t["text"], u["text"]) >= 0.5 for u in engine[k + 1:])}
        answered = {t.get("about") for t in self.dialogue if t.get("who") == "owner"}
        turns = ""
        for t in self.dialogue:
            if cur and ask and t["id"] == ask["id"]:
                continue  # shown in the card above
            if t["id"] in again and t["id"] not in answered:
                continue
            if t.get("who") == "engine":
                spark = [self.items[i] for i in t.get("from") or [] if i in self.items]
                turns += (f'<div class="turn engine" id="{E(t["id"])}"><div class="who">{E(name)} <span class="muted xs">{tm(t["date"])}'
                          + (f' · <a href="/reflections/{E(t["reflection"])}/">from this reflection</a>' if t.get("reflection") else "") + '</span></div>'
                          f'<p class="askq">{E(t["text"])}</p>' + (f'<p class="muted small">{E(t["why"])}</p>' if t.get("why") else "")
                          + ('<p class="small muted">Prompted by ' + ", ".join(f'<a href="{self.url(it)}">{E(clip(it["title"], 70))}</a>' for it in spark) + "</p>" if spark else "")
                          + "</div>")
            else:
                link = safe_url(t.get("url"))
                turns += (f'<div class="turn owner" id="{E(t["id"])}"><div class="who">The owner <span class="muted xs">{tm(t["date"])}'
                          + (f' · <a href="{E(link)}" rel="nofollow noopener">on GitHub</a>' if link else "") + '</span></div>'
                          f'<div class="prose">{self.paras(t["text"])}</div></div>')
        grew = [q for q in self.questions if q.get("from_owner")]
        if grew:
            turns += (f'<h2>Questions that grew out of this conversation</h2><ul class="plain">'
                      + "".join(f'<li><a href="/questions/#{q["id"]}">{E(q["text"])}</a></li>' for q in grew) + "</ul>")
        if not turns and not cur:
            turns = f'<p class="muted">Nothing yet. {E(name)} asks its first question at its next reflection.</p>'
        more = f'<p class="small"><a href="{E(write)}" target="_blank" rel="noopener">Write to {E(name)} without waiting for a question →</a></p>' if write else ""
        self.page("conversation/index.html", f"Talking with {name}", f'<div class="wrap">{head}{cur}<div class="dialogue">{turns}</div>{more}</div>',
                  desc=f"{name}'s questions for the person it searches for, and their replies.", active="/conversation/")

    # ── fitness versus truth: a playable model ─────────────────
    def ingenuity(self):
        """What people achieved before modern science, sorted by capability, with the discoveries Wren has found on each."""
        cfg = self.ingen_cfg
        caps, traits = cfg.get("capabilities") or [], {t["id"]: t for t in cfg.get("traits") or []}
        if not caps:
            return
        who = self.persona_name()
        placed = (self.ingen_d.get("caps") or {})
        when = lambda y: (f"c. {abs(y):,} BCE" if y <= -10000 else f"c. {abs(y)} BCE") if y < 0 else f"c. {y} CE"
        # Timeline: one row per capability; time runs left to right on a logarithmic scale of years ago,
        # so the long prehistory is compressed and the crowded last three thousand years get room.
        NOW, A0, A1 = 2026, 12500, 450
        W, L, R, RH, TOP = 1000, 222, 24, 32, 28
        X = lambda y: L + (math.log(A0) - math.log(max(NOW - y, A1))) / (math.log(A0) - math.log(A1)) * (W - L - R)
        H = TOP + RH * len(caps) + 8
        svg = [f'<svg class="itl" viewBox="0 0 {W} {H}" role="group" aria-label="Timeline of landmark achievements by capability, from about 9500 BCE to 1450 CE">']
        for y in (-9000, -5000, -3000, -1000, 1, 1000):
            x = X(y)
            svg.append(f'<line class="g" x1="{x:.1f}" x2="{x:.1f}" y1="{TOP - 6}" y2="{H - 6}"/><text class="tk" x="{x:.1f}" y="{TOP - 12}" text-anchor="middle">{"1 CE" if y == 1 else when(y)[3:]}</text>')
        for r, c in enumerate(caps):
            y = TOP + r * RH + RH / 2
            svg.append(f'<g class="row" data-traits="{E(" ".join(c.get("traits") or []))}"><a href="#cap-{E(c["id"])}"><text class="rl" x="{L - 12}" y="{y + 4:.1f}" text-anchor="end">{E(c["name"])}</text></a>'
                       f'<line class="rb" x1="{L}" x2="{W - R}" y1="{y:.1f}" y2="{y:.1f}"/>')
            for m in c.get("landmarks") or []:
                prim = (m.get("source") or {}).get("doi")
                svg.append(f'<a href="{E("https://doi.org/" + prim if prim else m["url"])}" target="_blank" rel="noopener" aria-label="{E(m["name"])}, {E(when(m["year"]))}"><circle class="lm" cx="{X(m["year"]):.1f}" cy="{y:.1f}" r="6" '
                           f'data-t="{E(m["name"])}" data-d="{E(when(m["year"]))}" data-l="{E(m["line"])}" data-s="{E((m.get("source") or {}).get("cite", ""))}"/></a>')
            svg.append("</g>")
        svg.append("</svg>")
        tl = "".join(svg)
        tchips = "".join(f'<button class="fchip trait" data-trait="{E(k)}" title="{E(t["line"])}">{E(t["name"])}</button>' for k, t in traits.items())
        cards = ""
        total = 0
        for c in caps:
            found = [x for x in placed.get(c["id"], []) if x["id"] in self.items]
            total += len(found)
            def lmsrc(m):
                sc = m.get("source") or {}
                doi = f'https://doi.org/{quote(sc["doi"], safe="/:;()._-")}' if sc.get("doi") else ""
                prim = (f'<a class="psrc" href="{E(doi)}" rel="external nofollow noopener" title="{E(sc.get("title", ""))}">'
                        f'{E(sc["cite"])}, <i>{E(clip(sc.get("venue", ""), 50))}</i> ↗</a>' if doi else '<span class="muted">no primary study linked yet</span>')
                return f'<p class="lsrc small">Primary source: {prim} · <a class="muted" href="{E(m["url"])}" target="_blank" rel="noopener">background</a></p>'
            lm = "".join(f'<li><span class="mono when">{E(when(m["year"]))}</span><div><b>{E(m["name"])}</b>'
                         f'<p>{E(m["line"])}</p>{lmsrc(m)}</div></li>' for m in c.get("landmarks") or [])
            row = lambda x: (f'<li><a href="{self.url(self.items[x["id"]])}">{E(self.items[x["id"]]["title"])}</a> {self.chip(self.items[x["id"]]["topic"])}</li>')
            lib = ("".join(row(x) for x in found[:5])
                   + (f'<li class="more"><details><summary class="small">{len(found) - 5} more</summary><ul class="plain">{"".join(row(x) for x in found[5:])}</ul></details></li>' if len(found) > 5 else ""))
            tags = "".join(f'<span class="tag trait-tag">{E(traits[t]["name"])}</span>' for t in c.get("traits") or [] if t in traits)
            cards += (f'<article class="panel pad cap" id="cap-{E(c["id"])}" data-traits="{E(" ".join(c.get("traits") or []))}"><h3>{E(c["name"])}</h3>'
                      f'<p class="capline">{E(c["line"])}</p><div class="captags"><span class="muted xs">What it took</span>{tags}</div>'
                      f'<h4 class="kicker">Landmarks</h4><ul class="plain lms">{lm}</ul>'
                      f'<h4 class="kicker">From the library <span class="muted">· {len(found)}</span></h4>'
                      + (f'<ul class="plain capfound">{lib}</ul>' if found else f'<p class="muted small">Nothing yet. {E(who)} files new discoveries here as they come in.</p>')
                      + "</article>")
        qs = [q for q in self.questions if q.get("topic") == "ancient" and q.get("pinned")]
        qhtml = "".join(f'<li><a href="/questions/#{q["id"]}">{E(q["text"])}</a> <span class="muted small">· {len(q.get("evidence") or [])} pieces of evidence · {E(q["status"])}</span></li>' for q in qs)
        upd = self.ingen_d.get("updated")
        body = f"""<div class="wrap ingen">
<section class="pagehead"><div class="kicker accent">Human ingenuity</div><h1>What people have been capable of</h1>
<p class="lede">Long before modern science, people raised stones of many tonnes, predicted eclipses, crossed open ocean without instruments, made concrete that heals itself and soils that are still fertile. This page gathers what that record shows about the range of human capability, and what made it possible: curiosity, patient observation, ingenuity and ambition.</p>
<p class="muted small">These are achievements of people, with the tools and knowledge of their time; that is the point. Claims stay with the evidence, and where scholars still disagree, the text says so.</p></section>

<section class="panel pad"><h2 class="h3">Ten kinds of capability, across eleven thousand years</h2>
<div class="ilegend"><span class="muted xs">What it took:</span>{tchips}<button class="fchip trait-clear" hidden>Show all</button></div>
<div class="itlwrap">{tl}</div>
<p class="muted xs">Each dot is a landmark achievement; hover for what it was, click to read more. Time is logarithmic: the deep past is compressed so the last three thousand years have room. Dates are approximate. Choose a quality above to see where it mattered.</p></section>

<h2>The capabilities</h2>
<p class="muted">Each holds a few landmarks, then the discoveries {E(who)} has found that bear on it ({total} so far{f", sorted {tm(upd)}" if upd else ""}), placed by meaning, not by keyword.</p>
<div class="caps">{cards}</div>

<section><h2>What {E(who)} is asking</h2>{f'<ul class="plain iqs">{qhtml}</ul>' if qhtml else '<p class="muted">Questions appear after the next run.</p>'}</section>

<section class="panel pad ifut"><h2 class="h3">What might we become?</h2>
<p>None of these needed a lab. They needed people who watched the same sky for generations, tried a recipe a hundred times, carried what they learned in songs and cords, and began works they would not see finished. Those capacities have not gone anywhere. The open question this page keeps asking is which conditions brought them out, and which of those conditions we could build again.</p></section>

<section class="muted small"><h2>How this works</h2><p>The landmarks are a short, hand-checked list kept in the site's settings (config/ingenuity.json). Each links a primary or peer-reviewed study where one exists, its DOI checked against Crossref, plus a background page; the few without one say so. Discoveries are placed by the engine: it embeds a description of each capability once, then files every discovery from the ancient-cultures domain under the closest capability, and a discovery from another domain only if it matches at least as closely as the typical ancient one. No model writes anything on this page.</p></section>
</div>"""
        self.page("ingenuity/index.html", "Human ingenuity", body, desc="What people achieved before modern science, by kind of capability, what made it possible, and the research that bears on it.",
                  active="/ingenuity/", head='<script src="/assets/charts.js" defer></script>', scripts='<script src="/assets/ingenuity.js" defer></script>')

    def simulate(self):
        body = """<div class="wrap sim">
<section class="pagehead"><div class="kicker accent">A playable model</div><h1>Fitness versus truth</h1>
<p class="lede">Two kinds of creature forage in the same world. One sees <b>how much</b> of a resource each patch holds. The other sees only <b>how good</b> each patch would be for it. Both have the same few colours to see with. Change the world and watch which one evolution keeps.</p></section>

<div class="simgrid">
<section class="panel pad simctl" aria-label="Settings">
  <label>What the creature needs <output id="o-shape"></output><input type="range" id="shape" min="0" max="1" step="0.05" value="0.7"></label>
  <p class="muted xs">Left: more is always better. Right: there is a sweet spot, and too much is as bad as too little (like water, salt or heat).</p>
  <label>Where the sweet spot is <output id="o-peak"></output><input type="range" id="peak" min="0.2" max="0.8" step="0.05" value="0.5"></label>
  <label>Colours each creature can see <output id="o-cats"></output><input type="range" id="cats" min="2" max="8" step="1" value="3"></label>
  <label>Patches to choose between <output id="o-k"></output><input type="range" id="k" min="2" max="5" step="1" value="3"></label>
  <div class="simbtns"><button class="btn" id="run">▶ Evolve</button><button class="btn ghost" id="reset">Reset</button><button class="btn ghost" id="step">One encounter</button></div>
  <p class="simverdict" id="verdict" aria-live="polite"></p>
</section>

<section class="panel pad">
  <h2 class="h3">The world, and how each creature sees it</h2>
  <canvas id="cv-world" height="230" aria-label="Payoff curve with the two creatures' perception strips"></canvas>
  <p class="muted xs">The curve is how much a patch is worth to the creature at each amount of resource. The strips are what each creature sees: the truth-seer's colours step up with the amount; the interface's colours step up with the payoff, so amounts that pay the same look the same, even when they are very different amounts.</p>
</section>

<section class="panel pad">
  <h2 class="h3">One encounter</h2>
  <div id="encounter" class="encounter"></div>
</section>

<section class="panel pad">
  <h2 class="h3">Who survives</h2>
  <canvas id="cv-pop" height="220" aria-label="Share of each creature in the population over generations"></canvas>
  <p class="muted xs">Each generation, every creature forages many times; each type's share grows in proportion to the food it found (replicator dynamics). Both start at half.</p>
</section>

<section class="panel pad simwide">
  <h2 class="h3">Across every world</h2>
  <canvas id="cv-sweep" height="260" aria-label="Which creature wins for each combination of need shape and number of colours"></canvas>
  <p class="muted xs">Each cell compares the food each creature finds on average, for one shape of need (across) and one number of colours (up). Blue: seeing the truth pays more. Orange: seeing payoff pays more. Grey: no difference. The outlined cell is your current setting.</p>
</section>
</div>

<section class="prose sim-notes">
<h2>What this shows, and what it doesn't</h2>
<p>This is a small version of the evolutionary games behind Donald Hoffman's <i>interface theory of perception</i> (Mark, Marion and Hoffman 2010; Prakash and colleagues' "fitness beats truth" theorem, 2021). When what a creature needs rises steadily with the amount of a resource, seeing the amount and seeing the payoff come to the same thing, and the two tie. When the need has a sweet spot, the creature that sees payoff wins, often by a lot, because the truth-seer cannot tell a dangerous excess from a good amount without more colours.</p>
<p>The model is a sketch, and the argument about it is real. "Truth" here means colours that keep the order of one quantity; critics point out that real perception tracks many structures at once, that a payoff-tuned view still carries information about the world, and that the theorem's conclusion depends on how "truth" and "perception" are defined. What it makes vivid is the core claim of the <a href="/thesis/">working thesis</a>: a mind built by selection is an instrument for its owner's needs, not a window.</p>
</section></div>"""
        self.page("simulate/index.html", "Fitness versus truth", body, desc="A playable evolutionary model: does perception tuned to fitness beat perception tuned to truth?",
                  active="/simulate/", scripts='<script src="/assets/simulate.js" defer></script>')

    # ── the working thesis ─────────────────────────────────────
    def thesis_seed(self):
        t = self.params.get("thesis")
        if not t:
            try:
                import yaml
                t = yaml.safe_load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "seeds.yaml"))).get("thesis")
            except Exception:
                t = None
        return t or {}

    def thesis_now(self):
        """(name, current version, all versions). Version 0 is the owner's starting statement."""
        seed, vs = self.thesis_seed(), self.thesis_d.get("versions") or []
        name = self.thesis_d.get("name") or seed.get("name") or "The working thesis"
        if vs:
            # Earlier runs cut long statements at a fixed length, sometimes mid-word: show them to their last whole sentence.
            vs = [{**v, "statement": whole_sentences(v.get("statement") or "")} for v in vs]
            return name, vs[-1], vs
        if not seed.get("statement"):
            return name, None, []
        return name, {"version": 0, "statement": seed["statement"], "confidence": None, "changed": "",
                      "pillars": [{"id": f"p{i + 1}", "text": p, "status": "new", "evidence": []} for i, p in enumerate(seed.get("pillars") or [])],
                      "would_change": [], "next": []}, []

    STANCE = {"supports": ("supports", "stance-for", "↑"), "qualifies": ("qualifies", "stance-q", "≈"), "challenges": ("challenges", "stance-against", "↓")}
    PSTATUS = {"holding": "holding", "contested": "contested", "weak": "weak", "new": "new"}

    def thesis_page(self):
        name, v, vs = self.thesis_now()
        who = self.persona_name()
        if not v:
            return
        conf = v.get("confidence")
        head = (f'<section class="pagehead"><div class="kicker accent">Working thesis'
                + (f' · version {v["version"]} · revised {tm(v["date"])}' if v.get("version") else " · starting statement")
                + f'</div><h1>{E(name)}</h1><p class="thesis-st">{E(v["statement"])}</p>'
                + (f'<div class="tconf"><span>{E(who)}\'s confidence</span><b style="--w:{conf * 100:.0f}%"></b><em class="mono">{conf:.2f}</em></div>'
                   f'<p class="muted small">How well the evidence {E(who)} has read supports the whole statement. Broad ideas like this deserve modest numbers; watch it move as evidence comes in.</p>' if conf is not None else "")
                + '<p class="actions"><a class="btn" href="/?form=argument">See it as an argument on the map</a><a class="btn ghost" href="/simulate/">Play the fitness-vs-truth model</a></p></section>')
        if not v.get("version"):
            head += f'<div class="panel pad"><p>This is the starting statement. {E(who)} revises it after its next reflection, or within a week: it will tie each pillar to the discoveries that support, qualify or challenge it, and say what would change its mind.</p></div>'
        changed = self.voice(v["changed"], "What changed:") if v.get("changed") else ""
        def ev_row(e):
            it = self.items.get(e["id"])
            if not it:
                return ""
            lab, cls, mark = self.STANCE.get(e["stance"], ("", "", "·"))
            return (f'<li class="tev {cls}"><span class="tmk" title="{lab}">{mark}</span><div><span class="tag {cls}">{lab}</span> '
                    f'<a href="{self.url(it)}">{E(it["title"])}</a> {self.chip(it["topic"])}'
                    + (f'<p class="tclaim">{E(e["claim"])}</p>' if e.get("claim") else "")
                    + (f'<p class="muted small">{E(e["note"])}</p>' if e.get("note") else "") + "</div></li>")
        pillars = ""
        for i, p in enumerate(v.get("pillars") or []):
            ev = sorted(p.get("evidence") or [], key=lambda e: ["supports", "qualifies", "challenges"].index(e["stance"]) if e["stance"] in self.STANCE else 3)
            cnt = Counter(e["stance"] for e in ev)
            tally = " · ".join(f'{cnt[s]} {s}' for s in ("supports", "qualifies", "challenges") if cnt.get(s))
            pillars += (f'<article class="panel pad pillar" id="{E(p["id"])}"><div class="kicker">Pillar {i + 1} <span class="tag pst-{E(p.get("status", "new"))}">{E(p.get("status", "new"))}</span>'
                        f'{f" <span class=muted>{tally}</span>" if tally else ""}</div><h3>{E(p["text"])}</h3>'
                        + (f'<ul class="tevs">{"".join(ev_row(e) for e in ev)}</ul>' if ev else '<p class="muted small">No evidence tied to it yet.</p>')
                        + f'<p class="links mono small"><a href="/?form=argument&amp;focus=p:{E(p["id"])}">On the map →</a></p></article>')
        # The test in progress: one pillar at a time is searched for evidence against it.
        tests = [q for q in self.questions if q.get("challenge")]
        pnames = {p["id"]: (k + 1, p["text"]) for k, p in enumerate(v.get("pillars") or [])}
        def test_row(q, live):
            num, _ = pnames.get(q["challenge"], ("?", ""))
            ev = [i for i in q.get("evidence", []) if i in self.items]
            notes = q.get("evidence_notes") or {}
            second = self.judge_tag
            found = "".join(f'<li><a href="{self.url(self.items[i])}">{E(self.items[i]["title"])}</a>'
                            + (f' <span class="muted small">— {E(notes[i]["note"])}</span>' if (notes.get(i) or {}).get("note") else "")
                            + second(notes.get(i)) + "</li>" for i in ev)
            state = ("searching now" if live else {"explored": f"weighed in version {q.get('tested_in', '?')}", "dormant": "nothing found; set aside"}.get(q["status"], q["status"]))
            return (f'<li><div><a href="/questions/#{q["id"]}">{E(q["text"])}</a></div><div class="meta"><span>pillar {num}</span><span>{state}</span>'
                    f'<span>searched {q.get("searches", 0)}×</span><span>{len(ev)} found</span><span class="mono">{E(" · ".join(q.get("queries") or []))}</span></div>'
                    + (f'<ul class="small">{found}</ul>' if found else "") + "</li>")
        live = [q for q in tests if q["status"] == "open"]
        done = [q for q in tests if q["status"] != "open"]
        testing = ""
        if tests:
            cur_t = live[0] if live else None
            lead = (f'<p>{E(who)} is trying to break pillar {pnames.get(cur_t["challenge"], ("?",))[0]}: each run it searches for null results, failed replications, rival '
                    f'explanations and limits, and what it finds goes straight into the next revision. Every candidate is judged twice, '
                    f'blind, by models from two different families, so the family that wrote the thesis is not the only one deciding what counts against it.</p>' if cur_t else
                    f'<p>No pillar is under test this moment; the next one is chosen after the coming run.</p>')
            testing = (f'<section><h2>Trying to prove it wrong</h2>{lead}<ul class="plain tests">{"".join(test_row(q, True) for q in live)}'
                       f'{"".join(test_row(q, False) for q in reversed(done))}</ul></section>')
        lists = testing
        if v.get("would_change"):
            lists += f'<section><h2>What would change {E(who)}\'s mind</h2><ul>{"".join(f"<li>{E(x)}</li>" for x in v["would_change"])}</ul></section>'
        if v.get("next"):
            lists += f'<section><h2>Looking for next</h2><ul>{"".join(f"<li>{E(x)}</li>" for x in v["next"])}</ul></section>'
        hist = ""
        if vs:
            rows = ""
            for h in reversed(vs[:-1]):
                hc = h.get("confidence")
                conf_txt = f" · confidence {hc:.2f}" if hc is not None else ""
                plist = "".join(f'<li>{E(p["text"])} <span class="muted">({E(p.get("status", "new"))})</span></li>' for p in h["pillars"])
                rows += (f'<details class="tver"><summary><b>Version {h["version"]}</b> <span class="muted">{tm(h["date"])}{conf_txt}</span></summary>'
                         f'<p>{E(h["statement"])}</p>' + (f'<p class="muted small">{E(h["changed"])}</p>' if h.get("changed") else "")
                         + f'<ol class="small">{plist}</ol></details>')
            seed = self.thesis_seed()
            if seed.get("statement"):
                rows += (f'<details class="tver"><summary><b>Starting statement</b> <span class="muted">from the owner</span></summary><p>{E(seed["statement"])}</p>'
                         f'<ol class="small">{"".join(f"<li>{E(x)}</li>" for x in seed.get("pillars") or [])}</ol></details>')
            hist = f'<section><h2>How the idea has changed</h2><p class="muted small">Every version is kept. The oldest is the owner\'s starting statement; each later one is {E(who)}\'s revision.</p>{rows}</section>'
        method = (f'<section class="muted small"><h2>How this works</h2><p>At each reflection, and at least weekly, {E(who)} reads the discoveries closest in meaning to the thesis '
                  f'and its pillars, the questions it is chasing, and what the owner has said, then rewrites the thesis in one model call. It may only cite discoveries it was shown, '
                  f'and it is asked to record challenges, not only support. The confidence is its own judgement, not a statistic.</p>'
                  f'<p>Because a library gathered by curiosity leans towards agreement, one pillar at a time is also put under test: {E(who)} writes a question whose answer '
                  f'could count against it, with searches aimed at contrary evidence, and that question is searched every run. Anything it turns up triggers a revision. '
                  f'When the test has been weighed, or finds nothing after several searches, the next pillar takes its turn, the least-tested and weakest first.</p></section>')
        body = f'<div class="wrap thesis">{head}{changed}<h2>The pillars it rests on</h2><div class="pillars">{pillars}</div>{lists}{hist}{method}</div>'
        self.page("thesis/index.html", name, body, desc="The working thesis, the evidence for and against each of its pillars, and how it has changed.", active="/thesis/")

    def uncharted(self):
        name = self.persona_name()
        L = [l for l in self.leaps.get("leaps") or [] if all(i in self.items for i in l["items"])]
        n = lambda x: f"{x:,}"
        def card(l):
            a, b = (self.items[i] for i in l["items"])
            tn = lambda t: E(self.tmap.get(t, {}).get("name", t))
            together = ("No published paper mentions both" if not l["co"] else f'Only {l["co"]} published paper{"s" if l["co"] != 1 else ""} mention both')
            closest = "".join(f'<li><a href="{E(safe_url(p["url"]))}" rel="nofollow noopener">{E(p["title"])}</a> <span class="muted xs">{E(str(p.get("year") or ""))}</span></li>'
                              for p in l.get("closest") or [] if safe_url(p.get("url")))
            later = "".join(f'<li><a href="{E(safe_url(p["url"]))}" rel="nofollow noopener">{E(p["title"])}</a> <span class="muted xs">{E(p.get("date") or "")}</span></li>'
                            for p in l.get("later") or [] if safe_url(p.get("url")))
            status = (f'<span class="tag stance-for">Explored by others since {tm(l["explored"])}</span>' if l["status"] == "explored"
                      else '<span class="tag">Uncharted</span>')
            return (f'<article class="panel pad leap" id="{E(l["id"])}"><div class="leapterms"><span>{E(l["a"])}</span><i aria-hidden="true">×</i><span>{E(l["c"])}</span></div>'
                    f'<p class="small muted">{tn(l["topics"][0])} × {tn(l["topics"][1])} · proposed {tm(l["proposed"])} · {name}\'s confidence {round(100 * l.get("confidence", 0))}%</p>'
                    f'<p class="leaph">{E(l["hypothesis"])}</p>'
                    + (f'<p><b>What links them:</b> {E(l["bridge"])}</p>' if l.get("bridge") else "")
                    + (f'<p class="settles"><b>How to test it:</b> {E(l["test"])}</p>' if l.get("test") else "")
                    + (f'<p class="small"><b>Why it may be wrong:</b> {E(l["caveat"])}</p>' if l.get("caveat") else "")
                    + f'<div class="meta">{status}<span>{together} ({n(l["na"])} papers on the first, {n(l["nc"])} on the second; OpenAlex, {tm(l["checked"])})</span></div>'
                    + (f'<details><summary class="small">Closest existing work</summary><ul class="plain small">{closest}</ul></details>' if closest else "")
                    + (f'<div class="answer"><div class="kicker">Published since it was proposed</div><ul class="plain small">{later}</ul></div>' if later else "")
                    + f'<p class="small muted">Found between <a href="{self.url(a)}">{E(clip(a["title"], 80))}</a> and <a href="{self.url(b)}">{E(clip(b["title"], 80))}</a>.</p></article>')
        head = (f'<div class="pagehead"><div class="kicker">Literature-based discovery</div><h1>Uncharted connections</h1>'
                f'<p class="lede">Connections between fields that, as far as the published record shows, nobody has studied: two ideas that each have a '
                f'literature of their own, yet almost never appear together.</p>'
                '<details class="howc"><summary>How this is counted</summary>'
                f'<p class="small">{E(name)} looks for two discoveries '
                f'from different domains that share a mechanism or structure, names a specific idea from each side, and proposes how they might connect. '
                f'OpenAlex (about 250 million works) then counts the papers that mention both. A connection is kept only if each idea has a real literature of its own '
                f'yet the two almost never appear together.</p>'
                f'<p class="small">This is the method Don Swanson used in the 1980s to spot, from two literatures that never cited each other, that fish oil '
                f'might help Raynaud\'s disease; a clinical trial later found it did. Most proposals here will turn out to be wrong or already known under another '
                f'name: each says how it could be tested and why it might fail. {E(name)} re-checks each one weekly; when papers published after the proposal '
                f'study the pair, it is marked as explored by others.</p></details></div>')
        body = head
        for title, st in (("Uncharted", "open"), ("Explored by others since", "explored")):
            xs = [l for l in L if l["status"] == st]
            if xs:
                body += f"<h2>{title}</h2>" + "".join(card(l) for l in reversed(xs))
        if not L:
            body += f'<p class="muted">Nothing yet. {E(name)} looks for uncharted connections on each full run.</p>'
        known = [k for k in self.leaps.get("known") or [] if k.get("a") and k.get("c")][-12:]
        if known:
            body += ('<h2>Checked and already studied</h2><p class="muted small">Proposals dropped because the literature already joins them: a sign the idea was sound, just not new.</p><ul class="plain small">'
                     + "".join(f'<li>{E(k["a"])} × {E(k["c"])} <span class="muted">({n(k["co"])} papers, {tm(k["date"])})</span></li>' for k in reversed(known)) + "</ul>")
        self.page("uncharted/index.html", "Uncharted connections", f'<div class="wrap">{body}</div>',
                  desc="Connections between fields that nobody seems to have studied, proposed and checked against the published literature.", active="/uncharted/")

    @staticmethod
    def spark(series, label):
        """A one-series sparkline (share of all papers per year), with the values in its tooltip."""
        ys = sorted(series)
        if len(ys) < 2:
            return ""
        v = [series[y] for y in ys]
        lo, hi = min(v), max(v)
        w, h, pad = 96, 26, 3
        pts = [(pad + i * (w - 2 * pad) / (len(v) - 1), h - pad - (0 if hi == lo else (x - lo) / (hi - lo)) * (h - 2 * pad)) for i, x in enumerate(v)]
        tip = E(f"{label}: papers per million published, " + ", ".join(f"{y} {series[y]:g}" for y in ys))
        return (f'<svg class="spark" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="{tip}"><title>{tip}</title>'
                f'<polyline points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in pts)}"/><circle cx="{pts[-1][0]:.1f}" cy="{pts[-1][1]:.1f}" r="2.6"/></svg>')

    def rising_ticker(self):
        drawn = {it["id"] for it in self.by_date[:900]}
        n = sum(1 for r in self.rising() if any(i in drawn for i in r["ids"]))
        return f'<button data-id="set:rising" disabled title="Ideas growing fastest within their field of research, and what here belongs to them"><b>{n}</b> rising field{"s" if n != 1 else ""}</button>' if n else ""

    def lenses(self, here):
        """The three ways into the corpus, shown together on each, so that one leads to the others."""
        L = [("/", "Map", "what is arriving"), ("/people/", "People", "who is behind it"), ("/horizon/", "Horizon", "where it is heading")]
        return ('<nav class="lenses" aria-label="Three ways in">' + "".join(
            (f'<span class="on" aria-current="page"><b>{n}</b> {d}</span>' if h == here else f'<a href="{h}"><b>{n}</b> {d}</a>') for h, n, d in L) + "</nav>")

    def rising(self):
        """Rising fields (Horizon), each with the discoveries here that mention it and the people who wrote them:
        the thread that ties the map, the people and the horizon together."""
        if hasattr(self, "_rising"):
            return self._rising
        out = []
        T = sorted((t for t in (self.trends.get("terms") or {}).values() if (t.get("m") or {}).get("rising")), key=lambda t: -t["m"]["score"])
        def fields_of(it):
            a = it.get("authority") or {}
            return {f["name"] for f in a.get("topic_fields") or [] if f.get("name")} or ({a["field"]} if a.get("field") else set())
        # a discovery shares the idea's sense of the phrase if it is in one of the fields the idea is counted in
        same = lambda t, it: not t.get("field") or not fields_of(it) or bool(fields_of(it) & set(t.get("fields") or [t["field"]]))
        for t in T[:20]:
            rx = re.compile(r"(?<![\w-])" + re.escape(t["term"].lower()) + r"(?![\w-])")
            ids = [t["item"]] if t.get("item") in self.items else []
            # discoveries that use the phrase, if they are from the same field: the same word elsewhere may mean something else
            ids += [it["id"] for it in self.by_date if it["id"] not in ids and same(t, it)
                    and rx.search(" ".join([it.get("title", ""), it.get("summary", ""), " ".join(it.get("concepts") or [])]).lower())]
            # and the discoveries closest in meaning to the one it came from, which are likely about the same thing
            ids += [j for j, sim in (self.A.get("neighbours") or {}).get(t.get("item"), []) if sim >= 0.45 and j in self.items and j not in ids][:4]
            PP = getattr(self, "people", None)
            who = Counter(k for i in ids for k in (PP.anchors(i) if PP else []) if PP and k in PP.P)
            out.append({**t, "key": slug(t["term"]), "ids": ids, "who": [PP.P[k] for k, _ in who.most_common(6)] if PP else []})
        self._rising = out
        return out

    @staticmethod
    def second_line(l):
        """Why a link does or does not count: what a person who reviewed the pair said, where one did, and what a model
        of another family made of the same pair, shown it blind, with its own reading."""
        v, mv = LC.verdict(l), LC.model_verdict(l)
        s2 = l.get("second") or {}
        r, h = s2.get("relation"), l.get("human")
        lab = lambda x: RELATIONS.get(x, (x,))[0]
        if h:
            line = ("✓ Checked by a person, blind, who read it as “{}”".format(E(lab(h))) if v == "confirmed" else
                    "✗ Not counted: a person who reviewed the pair, blind, found no real link" if v == "rejected" else
                    "✗ Not counted: a person who reviewed the pair, blind, read it as “{}”, a different kind of link".format(E(lab(h))))
            line += {"confirmed": "; the two model families agreed too", "disputed": "; the two model families had not agreed",
                     "pending": "; the second model family has not checked it yet"}[mv] + "."
        elif v == "confirmed":
            line = ("✓ Found independently by two model families"
                    + (f'; the second read it as “{E(lab(r))}”, the same kind of link' if r != l["relation"] else "") + '.')
        elif v == "pending":
            line = "Not counted yet: waiting for a model of another family to check it, blind."
        elif r:
            line = f'✗ Not counted: a model of another family, shown the pair blind, read it as “{E(lab(r))}”, a different kind of link.'
        else:
            line = '✗ Not counted: a model of another family, shown the pair blind, found no link.'
        out = f'<p class="xs muted">{line}</p>'
        if s2.get("note") and r:
            out += f'<p class="xs muted"><span class="nowrap">The second family’s reading:</span> {E(s2["note"])}</p>'
        return out

    def trust_line(self):
        """How far confirmed links can be trusted, from the owner's blind reviews: the share a person bore out, with its
        95% interval. One figure for the class of link, not a score per link: nothing per link is calibrated."""
        c = self.rstats.get("confirmed") or {}
        if not c.get("n"):
            return ('No confirmed link has been reviewed by a person yet, so how often they hold is not measured. '
                    '<a href="/review/">Review a few, blind</a> · <a href="/methods/#link-review">how this is measured</a>.')
        lo, hi = LC.wilson(c["agree"], c["n"])
        return (f'A person reviewing confirmed links blind bore out {c["agree"]} of {c["n"]} ({c["agree"] / c["n"]:.0%}, 95% interval {lo:.0%}–{hi:.0%}). '
                '<a href="/methods/#link-review">How this is measured</a> · <a href="/review/">review more</a>.')

    def link_evidence(self):
        """For Methods: how pairs are chosen, how often a pair becomes a link by similarity, and how far the two model
        families agree, each rate with a 95% Wilson interval. From the engine's own records; parts appear as data builds."""
        st = self.state
        fl = st.get("link_floor") or {}
        log = [x for x in st.get("link_log") or [] if isinstance(x, list) and len(x) >= 2]
        full_log = log
        # Pairs the word index proposed carry its scores, on a scale of their own: the similarity table leaves them out.
        log = [x for x in log if not (len(x) >= 5 and str(x[4]).startswith("words"))]
        wf = st.get("word_floor") or {}
        P = lambda x: f"{x:.0%}"
        ci = lambda k, n: "{}–{}".format(*map(P, LC.wilson(k, n)))
        out = '<h3 id="link-yield">How links are found, and how far to trust them</h3>'
        if fl:
            out += (f'<p>On the latest run a pair needed a similarity of at least {fl["value"]:.3f} to be asked about: the {ordinal(fl["q"] * 100)} percentile of all '
                    f'{fl["pairs"]:,} pairs in the corpus. Each discovery\'s closest discovery in another domain is also asked about above {fl["cross"]:.3f} '
                    f'(the {ordinal(fl["cross_q"] * 100)} percentile), because an analogy across fields reads less alike than two papers on one subject. '
                    'A percentile, unlike a fixed number, means the same thing whatever scale an embedding model\'s similarities sit on.</p>')
        if len(log) >= 20:
            rows = ""
            for lo, hi in [(0.0, 0.3), (0.3, 0.4), (0.4, 0.5), (0.5, 0.6), (0.6, 0.7), (0.7, 1.01)]:
                got = [x[1] for x in log if lo <= x[0] < hi]
                if got:
                    k = sum(1 for r in got if r)
                    lab = f"below {hi:.1f}" if lo == 0 else f"{lo:.1f}–{hi:.1f}" if hi <= 1 else f"{lo:.1f} and above"
                    rows += (f'<tr><th scope="row">{lab}</th><td class="n">{len(got):,}</td><td class="n">{k:,}</td>'
                             f'<td class="n">{P(k / len(got))}</td><td class="n">{ci(k, len(got))}</td></tr>')
            out += (f'<p>The last {len(log):,} pairs put to the linking model, by the similarity that proposed them, and how many the first model linked. '
                    'Similarity only chooses the pair: the model sees pairs in a fixed shuffled order, without their scores.</p>'
                    '<div class="tw" tabindex="0"><table><thead><tr><th scope="col">Similarity</th><th scope="col" class="n">Pairs asked</th>'
                    '<th scope="col" class="n">Linked</th><th scope="col" class="n">Share</th><th scope="col" class="n">95% interval</th></tr></thead>'
                    f'<tbody>{rows}</tbody></table></div>')
        every = [l for it in self.items.values() for l in it.get("links", []) + it.get("links_unconfirmed", []) if not l.get("back")]
        chk = [l for l in every if LC.verdict(l) != "pending"]
        negs = [x for x in st.get("second_negatives") or [] if isinstance(x, list) and len(x) == 3]
        if chk:
            k = sum(1 for l in chk if LC.verdict(l) == "confirmed")
            anyk = sum(1 for l in chk if (l.get("second") or {}).get("relation"))
            out += (f'<p><b>Agreement.</b> A link counts only when a model of another family, shown the pair blind among others with the same rules, '
                    f'finds a link of the same kind. Of {len(chk):,} links one family wrote and the other has checked, {k:,} were confirmed '
                    f'({P(k / len(chk))}, 95% interval {ci(k, len(chk))}); the rest stay on their discoveries\' pages as not counted.')
            if negs:
                bk = sum(1 for x in negs if x[2])
                out += (f' Mixed into the same check, so the second model cannot tell them apart, are pairs the first model turned down, sampled at random: '
                        f'it found a link in {bk} of {len(negs)} ({P(bk / len(negs))}, 95% interval {ci(bk, len(negs))}). That is an estimate of how many '
                        'connections one model alone would miss, or of how much more readily the second model links.')
                if len(log) >= 50 and len(chk) >= 20 and len(negs) >= 20:
                    p1 = sum(1 for x in full_log if x[1]) / len(full_log)
                    kap = LC.kappa(p1, anyk / len(chk), bk / len(negs))
                    if kap is not None:
                        out += (f' Weighting that sample for the share of all pairs the first model turned down, Cohen\'s kappa between the two families on '
                                f'whether a pair is linked at all is {kap:.2f} (0 is the agreement chance would give, 1 is perfect).')
            out += '</p>'
        ways = {"near": "Nearest few above the bar", "far": "Nearest in another domain", "concept": "Shares a rare concept or technique",
                "bridge": "Closest cross-topic pairs", "words": "Nearest few by shared words, with no embeddings",
                "words-far": "Nearest in another domain by shared words", "words-concept": "Shares a rare concept, with no embeddings"}
        by = defaultdict(list)
        for x in full_log:
            if len(x) >= 5 and x[4] in ways:
                by[x[4]].append(x)
        if by:
            conf = {LC.key(a, b) for a, b in ((it["id"], l["id"]) for it in self.items.values() for l in it.get("links", []))}
            rows = ""
            for w, lab in ways.items():
                xs = by.get(w) or []
                if xs:
                    k = sum(1 for x in xs if x[1])
                    c = sum(1 for x in xs if x[1] and LC.key(x[2], x[3]) in conf)
                    rows += (f'<tr><th scope="row">{lab}</th><td class="n">{len(xs):,}</td><td class="n">{k:,}</td><td class="n">{ci(k, len(xs))}</td>'
                             f'<td class="n">{c:,}</td></tr>')
            out += ('<p><b>Where pairs come from.</b> Three ways in, so a connection is not missed only because two summaries read unalike: '
                    'a discovery\'s nearest few by meaning, its nearest in another domain, and the discovery that shares its rarest concepts or '
                    'techniques (named by at most a few discoveries, rarer ones weighted more), plus the closest cross-topic pairs each run.'
                    + (f' While no embedding model answers, a discovery\'s nearest few and its nearest in another domain come from the words and word pairs it '
                       f'shares with others instead, above the {ordinal(wf["q"] * 100)} and {ordinal(wf["cross_q"] * 100)} percentiles of those scores '
                       f'({wf["value"]:.3f} and {wf["cross"]:.3f} on the latest such run). '
                       'Only the proposing changes: the same model judges each pair, and a second family must confirm it.' if wf and any(w.startswith("words") for w in by) else "")
                    + '</p>'
                    '<div class="tw" tabindex="0"><table><thead><tr><th scope="col">Proposed as</th><th scope="col" class="n">Pairs asked</th>'
                    '<th scope="col" class="n">Linked</th><th scope="col" class="n">95% interval</th><th scope="col" class="n">Counted now</th></tr></thead>'
                    f'<tbody>{rows}</tbody></table></div>')
        out += self.review_evidence(ci, P)
        if out.endswith("</h3>"):
            out += '<p class="muted">These figures appear once the engine has run under these rules.</p>'
        return out

    def review_evidence(self, ci, P):
        """Methods: the models measured against a person. Per stratum, how many pairs the owner reviewed blind and how
        many bore the engine out, each with a 95% interval."""
        rs = self.rstats
        out = ('<h3 id="link-review">Measured against a person</h3><p>Agreement between two models shows they agree, not that they are right. '
               'So the site\'s owner reviews pairs <a href="/review/">blind</a>: shown two discoveries without what any model said, they choose the kind '
               'of link or “no real link”. Pairs are drawn at random from each stratum below, so each rate estimates its stratum. '
               'A person\'s reading also decides whether that link counts. The reviews are never shown to the models: they stay a fair yardstick.</p>')
        if not any(v["n"] for v in rs.values()):
            return out + '<p class="muted">No pair has been reviewed yet.</p>'
        rows = ""
        for st, desc in LC.STRATA.items():
            v = rs.get(st) or {}
            n = v.get("n", 0)
            if not n:
                rows += f'<tr><th scope="row">{E(desc)}</th><td class="n">0</td><td class="n">—</td><td class="n">—</td><td class="n">—</td></tr>'
                continue
            k = v["agree"]
            rows += (f'<tr><th scope="row">{E(desc)}</th><td class="n">{n}</td><td class="n">{k}</td><td class="n">{P(k / n)}</td>'
                     f'<td class="n">{ci(k, n)}</td></tr>')
        return out + ('<div class="tw" tabindex="0"><table><thead><tr><th scope="col">Pairs</th><th scope="col" class="n">Reviewed</th>'
                      '<th scope="col" class="n">Bore the engine out</th><th scope="col" class="n">Share</th><th scope="col" class="n">95% interval</th></tr></thead>'
                      f'<tbody>{rows}</tbody></table></div><p class="note">For a written link, borne out means the person read a link of the same kind '
                      '(building on or backing; in tension; carried across fields). For a pair with no link, it means the person found none either; '
                      'the rest are connections the engine missed.</p>')

    @staticmethod
    def rise_ci(t):
        """95% interval for a term's one-year growth in share, treating each year's paper count as a Poisson count. The
        field's total is thousands of times larger, so its noise is negligible next to the term's. (low, high) or None."""
        m, ser = t.get("m") or {}, t.get("series") or {}
        a, b = ser.get(str(m.get("year"))), ser.get(str((m.get("year") or 0) - 1))
        if not (a and b and m.get("g1")):
            return None
        half = 1.96 * math.sqrt(1 / a + 1 / b)
        return m["g1"] * math.exp(-half), m["g1"] * math.exp(half)

    def horizon(self):
        name = self.persona_name()
        T = list((self.trends.get("terms") or {}).values())
        rising = self.rising()
        pct = lambda x: f"{x:+.0%}"
        def card(t):
            m = t["m"]
            its = [self.items[i] for i in t["ids"] if i in self.items]
            src = ", ".join(f'<a href="{self.url(it)}">{E(clip(it["title"], 70))}</a>' for it in its[:3]) + (f" and {len(its) - 3} more" if len(its) > 3 else "")
            who = ", ".join(f'<a href="{p["url"]}">{E(p["name"])}</a>' for p in t["who"][:5])
            return (f'<article class="panel pad rise" id="rise-{t["key"]}"><div class="risehead"><div><h3>{E(t["term"])}</h3>'
                    f'{self.chip(t["topic"]) if t.get("topic") in self.tmap else ""}</div>{self.spark(m["share"], t["term"])}</div>'
                    f'<p class="risenums"><b>{pct(m["g1"] - 1)}</b> growth in its share of {E(t["field"]) if t.get("field") else "all"} papers in {m["year"]} · {pct(m["g3"] - 1)}/yr before that · {m["papers"]:,} papers</p>'
                    + (f'<p class="small muted">95% interval {pct(ci[0] - 1)} to {pct(ci[1] - 1)}'
                       + ('. <b>Could be chance</b>: the interval includes no growth.' if ci[0] <= 1 else '.') + '</p>'
                       if (ci := self.rise_ci(t)) else "")
                    + ('<p class="small muted">Counted across all fields, so it may include other meanings of the phrase; the next run re-counts it within its own field.</p>'
                       if "field" not in t else "")
                    + (f'<p class="small"><span class="muted">Seen here in</span> {src}</p>' if src else "")
                    + (f'<p class="small"><span class="muted">People behind it</span> {who}</p>' if who else "")
                    + (f'<p class="small"><a href="/?focus=rise:{t["key"]}">See it on the map →</a></p>' if its else "")
                    + "</article>")
        yr = rising[0]["m"]["year"] if rising else None
        body = (f'<div class="pagehead"><div class="kicker">Forecasting</div><h1>Horizon</h1>'
                f'<p class="lede">What may be coming: research areas from {E(name)}\'s reading whose share of everything published is growing fastest, '
                f'and the dated predictions {E(name)} makes, graded against the wider literature, with its track record kept in the open.</p>{self.lenses("/horizon/")}</div>')
        body += ('<h2>Rising fields</h2><p class="muted small">Ideas whose share of the papers in their own field grew at least 25% in the last complete '
                 f'year{f" ({yr})" if yr else ""}, by OpenAlex counts. Treat them as leads.</p>'
                 '<details class="howc"><summary>How this is counted</summary><p class="small">Each idea is looked up in OpenAlex by year, counted only among papers in the fields of the '
                 'discovery it came from (OpenAlex files each paper under up to three topics, each in one of 26 fields), and taken as a share of all papers in those fields that year, because OpenAlex keeps adding sources and raw counts rise '
                 'for everything. The field matters because one word can name different things: “spatial coherence” is mostly optics and signal processing, '
                 'and only about a tenth of its papers are in the Earth sciences. Rising means its share grew at least 25% in the last complete '
                 f'year{f" ({yr})" if yr else ""}; ideas speeding up from their earlier pace rank higher. Each growth figure has a 95% interval from the '
                 'two years\' paper counts (treated as Poisson counts), so a jump from a handful of papers is marked as possibly chance; the interval '
                 'covers counting noise only, not changes in what OpenAlex indexes. Each lists the discoveries here from the same field that '
                 'mention it or sit closest in meaning to where it was found, and the people who wrote them. A field can still hold more than one sense of a '
                 'phrase, so treat these as leads. <a href="/methods/#words">How words are told apart</a>.</p></details>')
        if rising:
            body += '<div class="risegrid">' + "".join(card(t) for t in rising) + "</div>"
        else:
            body += f'<p class="muted">{"Nothing rising among the " + str(len(T)) + " ideas tracked so far." if T else "Nothing tracked yet: ideas are looked up on each full run."}</p>'
        steady = sorted((t for t in T if t.get("m") and not t["m"].get("rising")), key=lambda t: -t["m"]["score"])
        if steady:
            body += (f'<details><summary class="small">Tracked but not rising ({len(steady)})</summary><ul class="plain small">'
                     + "".join(f'<li>{E(t["term"])} <span class="muted">{pct(t["m"]["g1"] - 1)} last year, {t["m"]["papers"]:,} papers</span></li>' for t in steady[:40]) + "</ul></details>")

        P = self.predictions()
        cal = self.state.get("calibration")
        def conf(p):
            s = f'{round(100 * p["confidence"])}% stated'
            return s + (f' · {round(100 * p["adjusted"])}% after calibration' if p.get("adjusted") is not None else "")
        def pred(p):
            kind = "Count" if p.get("kind") == "count" else "Paper"
            st = p.get("status", "pending")
            tag = {"hit": '<span class="tag stance-for">Came true</span>', "miss": '<span class="tag stance-against">Did not</span>',
                   "unclear": '<span class="tag">Unclear</span>'}.get(st, f'<span class="tag">Due {tm(p["due"][:10])}</span>')
            det = ""
            if p.get("kind") == "count" and p.get("baseline"):
                b = p["baseline"]
                det = (f'<p class="small muted">Measured by OpenAlex: papers with “{E(p["term"])}” from {tm(p["target"]["start"])} to {tm(p["target"]["end"])}, as a share of all {E(p["field"]) + " " if p.get("field") else ""}papers, '
                       f'against {b["n"]:,} in {tm(b["start"])} to {tm(b["end"])}. Predicted change {pct(p["change"])}.</p>')
            elif p.get("resolves_if"):
                det = f'<p class="settles"><b>Counts as true if:</b> {E(p["resolves_if"])}</p>'
            if p.get("reason") and st != "pending":
                det += f'<p class="small">{E(p["reason"])}</p>'
            refs = [f'<a href="{self.url(self.items[i])}">{E(clip(self.items[i]["title"], 70))}</a>' for i in p.get("evidence") or [] if i in self.items]
            refs += [f'<a href="{E(safe_url(x["url"]))}" rel="nofollow noopener">{E(clip(x["title"], 70))}</a>' for x in p.get("papers") or [] if safe_url(x.get("url"))]
            if refs:
                det += '<p class="small muted">Decided by ' + ", ".join(refs) + "</p>"
            if p.get("papers_checked") is not None and st != "pending":
                det += f'<p class="xs muted">{p["papers_checked"]} papers from arXiv and OpenAlex checked, plus {name}\'s own discoveries.</p>'
            return (f'<article class="panel pad pred"><div class="meta">{tag}<span class="tag">{kind}</span><span>{E(conf(p))}</span><span>made {tm(p["made"][:10])}</span></div>'
                    f'<p class="predc">{E(p["claim"])}</p>{det}</article>')
        pending = sorted((p for p in P if p.get("status") == "pending"), key=lambda p: p["due"])
        graded = sorted((p for p in P if p.get("status") != "pending"), key=lambda p: p.get("graded", ""), reverse=True)
        body += (f'<h2>Forecasts</h2><p class="muted small">{E(name)} makes up to three predictions at each reflection, each saying up front what would make it true. '
                 'Paper predictions are checked against arXiv and OpenAlex searched over their own window, not only against what the engine happened to keep. '
                 'Count predictions are checked by OpenAlex counts alone, with no model involved.</p>')
        body += ("".join(pred(p) for p in pending) or '<p class="muted">None waiting.</p>')
        if graded:
            body += "<h3>Graded</h3>" + "".join(pred(p) for p in graded[:30])
        rec = []
        for lo, hi, label in [(0, .35, "under 35%"), (.35, .55, "35–55%"), (.55, .75, "55–75%"), (.75, 1.01, "75% and over")]:
            g = [p for p in P if p.get("status") in ("hit", "miss") and lo <= p["confidence"] < hi]
            if g:
                rec.append((label, len(g), sum(p["status"] == "hit" for p in g), sum(p["confidence"] for p in g) / len(g)))
        nb = sum(1 for p in P if p.get("status") in ("hit", "miss"))
        body += ('<h2>Track record</h2><p class="muted small">A well-calibrated forecaster\'s 70% predictions come true about 70% of the time. '
                 f'Once 12 predictions have been graded, stated confidences are adjusted to match how often {E(name)}\'s predictions at that confidence actually came true '
                 '(Platt scaling, pulled toward the stated value while the record is short); both numbers are shown.</p>')
        if rec:
            body += ('<div class="tw" tabindex="0"><table><thead><tr><th>Stated confidence</th><th class="n">Graded</th><th class="n">Came true</th><th class="n">Average stated</th></tr></thead><tbody>'
                     + "".join(f'<tr><td>{l}</td><td class="n">{n}</td><td class="n">{h} ({h / n:.0%})</td><td class="n">{s:.0%}</td></tr>' for l, n, h, s in rec) + "</tbody></table></div>")
        body += (f'<p class="small">{nb} graded so far. ' + (f'Calibration fitted on {cal["n"]} on {tm(cal["fitted"])}.' if cal else f'Calibration starts at 12 ({max(0, 12 - nb)} to go).') + "</p>")
        self.page("horizon/index.html", "Horizon", f'<div class="wrap">{body}</div>', desc="Rising research fields and dated, graded predictions, with the engine's track record.", active="/horizon/")

    def insights(self, keep):
        """Short observations about the shape of the corpus, each pointing at what it describes on the map."""
        out, I = [], self.items
        rise = sorted((t for t in (self.trends.get("terms") or {}).values() if (t.get("m") or {}).get("rising") and t.get("item") in keep), key=lambda t: -t["m"]["score"])
        if rise:
            t = rise[0]
            out.append({"kind": "rising", "text": f"Rising: {t['term']}, up {t['m']['g1'] - 1:.0%} as a share of {t.get('field') or 'all'} papers in {t['m']['year']}.", "focus": t["item"]})
        open_leaps = [l for l in self.leaps.get("leaps") or [] if l["status"] == "open" and l["items"][0] in keep]
        if open_leaps:
            l = open_leaps[-1]
            out.append({"kind": "leap", "text": f"Uncharted: {l['a']} × {l['c']}. {'No published paper mentions both' if not l['co'] else 'Almost no published papers mention both'}.", "focus": l["items"][0]})
        tname = {t["id"]: t["name"] for t in self.topics}
        if self.clusters:
            big = max(self.clusters, key=lambda c: c["size"])
            top = max((big.get("topics") or {"?": 0}).items(), key=lambda kv: kv[1])[0]
            out.append({"kind": "theme", "text": f"Largest line of thought: {big['label']} ({big['size']} discoveries, mostly {tname.get(top, top)}).", "focus": "theme:" + big["id"]})
            mixed = [c for c in self.clusters if len(c.get("topics") or {}) >= 3]
            if mixed:
                m = max(mixed, key=lambda c: len(c["topics"]))
                out.append({"kind": "theme", "text": f"Most cross-cutting theme: {m['label']}, drawing on {len(m['topics'])} topics.", "focus": "theme:" + m["id"]})
        links = [(it, l) for it in I.values() for l in it.get("links", []) if not l.get("back") and l["id"] in I and it["id"] in keep and l["id"] in keep]
        cross = [(it, l) for it, l in links if I[l["id"]]["topic"] != it["topic"]]
        if cross:
            it, l = max(cross, key=lambda x: x[1].get("score", 0))
            out.append({"kind": "bridge", "text": f"{len(cross)} of my {len(links)} connections cross between topics. Strongest: {it['title']} ↔ {I[l['id']]['title']}.", "focus": it["id"]})
        tension = [(it, l) for it, l in links if l["relation"] == "contradicts"]
        if tension:
            it, l = tension[-1]
            out.append({"kind": "tension", "text": f"In tension: {it['title']} and {I[l['id']]['title']}. {l.get('note', '')}".strip(), "focus": it["id"]})
        alone = [it for it in self.by_date if it["id"] in keep and not it.get("links")]
        if alone:
            out.append({"kind": "frontier", "text": f"{len(alone)} discoveries aren't connected to anything yet: frontier, or noise I haven't placed.", "focus": alone[0]["id"]})
        need = (self.params.get("reflection") or {}).get("evidence_to_resolve", 3)
        oq = sorted((q for q in self.questions if q["status"] == "open" and q.get("evidence")), key=lambda q: -len(q["evidence"]))
        if oq:
            out.append({"kind": "question", "text": f"Closest to an answer: {oq[0]['text']} ({len(oq[0]['evidence'])} of {need} pieces of evidence).", "focus": oq[0]["id"]})
        nov = max((it for it in self.by_date[:20] if it["id"] in keep), key=lambda it: it.get("novelty") or 0, default=None)
        if nov and nov.get("novelty"):
            out.append({"kind": "novel", "text": f"Least like anything else I've read recently: {nov['title']}.", "focus": nov["id"]})
        return out

    def mind(self):
        self.write("mind.json", jdump(self.mind_data()))
        self.write("earth.json", jdump(self.world.earth()))
        s = self.counts()
        body = f"""
{self.map_text(s)}
<div id="mind" data-lib="/assets/vendor/mind-vendor.js" role="img" aria-label="3D map of {s['nodes']:,} discoveries and how they connect. The same information is in the text version above and on the Today, Library and Questions pages."></div>
<div id="poster" aria-hidden="true">{self.poster_svg()}<button class="btn go" id="posterGo" type="button">Explore the 3D map</button></div>
<div class="hud" id="hud">
  <div class="ticker" id="ticker">
    <button data-id="set:stream" disabled title="Step through every discovery, newest first"><b>{s['nodes']:,}</b> discoveries</button><button data-id="set:links" disabled title="Show the written connections"><b>{s['links']:,}</b> connections</button>
    <button data-id="set:concepts" disabled title="Show the concepts that join discoveries"><b>{s['concepts']}</b> shared concepts</button><button data-id="set:questions" disabled title="Show the open questions"><b>{s['open']}</b> open questions</button>{self.rising_ticker()}
    {f'<span class="live"><i></i>last cycle {tm(s["last"], "datetime")}</span>' if s['last'] else ''}
  </div>
  <section class="hpanel feedp glass" id="today" aria-label="Latest discoveries"><button class="collapse" id="todayToggle" aria-expanded="true">Discoveries ▾</button><div class="inner" id="todayInner"></div></section>
  <section class="hpanel cardp glass" id="inspector" role="region" aria-label="Selected on the map" hidden></section>
  <svg class="peekline" id="peekLine" aria-hidden="true"><path d=""/><circle class="pk-ring" r="9"/><circle class="pk-pulse" r="9"/></svg>
  <div class="dock glass">
    <div class="search-wrap"><input id="find" type="search" placeholder="Find in the map…  ( / )" autocomplete="off"><div id="findResults" class="find-results"></div></div>
    <div class="filters" id="filters" role="toolbar" aria-label="Filter the map"></div>
    <div class="slicebar" id="sliceBar" hidden></div>
    <div class="timeline"><button id="play" title="Replay how the map grew, day by day">▶ Replay</button><button data-sample title="Jump to a random discovery (R)">⤨ Sample</button><button id="layoutBtn" type="button" aria-haspopup="true" aria-expanded="false" aria-controls="layoutPop" title="Arrange the panels: presets, and Reset">▦ Layout</button><div class="tlr"><canvas id="timeRib" aria-hidden="true"></canvas><input id="time" type="range" min="0" max="0" value="0" aria-label="Timeline: how far into the map's history to show"></div><span id="timeLabel"></span></div>
  </div>
  <div class="slicepop glass" id="slicePop" role="group" hidden></div>
  <div class="layoutpop glass" id="layoutPop" role="dialog" aria-label="Layout of the map's panels" hidden></div>
  <div class="maplegend glass" id="mapLegend">
    <button class="collapse" id="legendToggle" type="button" aria-expanded="true" aria-controls="legendInner">Shape and key ▾</button>
    <div class="lens" id="legendInner">
    <div class="forms" id="formBy" role="radiogroup" aria-label="Shape of the map: what to see the discoveries by">
      <button data-form="spiral" title="Time spiral (1)"><svg viewBox="0 0 24 24"><path d="M5 20c6 0 14-1 14-3.5S5 14 5 11.5 19 9 19 6.5 11 3 6 3"/></svg><span>When it arrived<small>Time</small></span></button>
      <button data-form="constellation" title="Constellation (2)"><svg viewBox="0 0 24 24"><circle cx="6" cy="7" r="2"/><circle cx="17" cy="6" r="2"/><circle cx="12" cy="17" r="2"/><path d="M6 7l11-1M6 7l6 10M17 6l-5 11"/></svg><span>What connects<small>Constellation</small></span></button>
      <button data-form="field" title="Field of meaning (5)"><svg viewBox="0 0 24 24"><path d="M3 17l5-3 4 2 5-4 4 2M3 12l5-3 4 2 5-4 4 2"/></svg><span>What reads alike<small>Meaning</small></span></button>
      <button data-form="earth" title="On Earth (7)"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c-3 3.2-3 13.8 0 17M12 3.5c3 3.2 3 13.8 0 17"/></svg><span>Where it was studied<small>Earth</small></span></button>
      <button data-form="argument" title="The working thesis as an argument (6)"><svg viewBox="0 0 24 24"><circle cx="12" cy="4.5" r="2"/><path d="M12 6.5v3M12 9.5 5 14M12 9.5l7 4.5M12 9.5V14"/><circle cx="5" cy="15.5" r="1.6"/><circle cx="12" cy="15.5" r="1.6"/><circle cx="19" cy="15.5" r="1.6"/><path d="M3 20.5l2-3.4M7 20.5l-2-3.4M12 17.1v3.4M17 20.5l2-3.4"/></svg><span>How the thesis stands<small>Argument</small></span></button>
      <div class="formextra" id="formExtra">
      <button data-form="torus" title="Torus (3)"><svg viewBox="0 0 24 24"><ellipse cx="12" cy="12" rx="9" ry="5.5"/><ellipse cx="12" cy="11.4" rx="3.4" ry="1.6"/></svg><span>Across domains<small>Torus</small></span></button>
      <button data-form="sphere" title="Hologram sphere (4)"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5"/><ellipse cx="12" cy="12" rx="8.5" ry="3"/><circle cx="12" cy="12" r="1.6"/></svg><span>Domain by time<small>Sphere</small></span></button>
      </div>
    </div>
    <p class="formatlas"><button class="formmore" id="formMore" type="button" aria-expanded="false" aria-controls="formExtra">More shapes</button><a href="/atlas/">Flat atlas →</a></p>
    <p class="formnote" id="formNote" aria-live="polite"></p>
    <details class="lmore howto"><summary>How to read it</summary><p class="formnote" id="formHow"></p></details>
    <label>Colour <select id="colorBy"><option value="topic">topic</option><option value="theme">theme</option><option value="age">age</option><option value="value">value</option><option value="nov">novelty</option><option value="ev">evidence</option></select></label>
    <details class="lmore"><summary>Links, size, motion</summary>
    <label>Size <select id="sizeBy"><option value="deg">connections</option><option value="value">value</option><option value="nov">novelty</option><option value="same">equal</option></select></label>
    <label>Links <select id="edgesBy"><option value="all">all</option><option value="cross">between domains</option><option value="within">within a domain</option></select></label>
    <label>Link colour <select id="ecolBy"><option value="rel">by relation</option><option value="blend">blend of both ends</option></select></label>
    <label>Labels <select id="labelsBy"><option value="hubs">a few at a time</option><option value="all">all that fit</option><option value="none">none</option></select></label>
    <label>Arrange <select id="arrangeBy"><option value="topic">by topic</option><option value="theme">by theme</option></select></label>
    <div class="lchecks"><label><input type="checkbox" id="flowOn"> flow</label><label><input type="checkbox" id="surfOn"> guides</label><label><input type="checkbox" id="kinOn"> kinship</label></div>
    </details></div>
    <div id="legend"></div>
  </div>
</div>
<noscript><p class="nojs">The map needs JavaScript. <a href="/today/">Read the front page</a> or browse the <a href="/library/">library</a>.</p></noscript>"""
        # The 3D library is not in the page: mind.js loads it after the first paint (or on a tap, on slow connections),
        # so the poster and the map's data arrive first.
        self.page("index.html", "", body, active="/", body_class="mind",
                  head='<link rel="preload" href="/mind.json" as="fetch" crossorigin>',
                  scripts='<script src="/assets/mind.js" defer></script>')

    def map_text(self, s):
        """The map as text, first in the page: what screen readers read, and a panel that appears for keyboard users
        when they tab into it. The 3D map itself is a picture of the same data."""
        latest = "".join(f'<li><a href="{self.url(it)}">{E(it["title"])}</a> <span class="muted">{E((self.tmap.get(it["topic"]) or {}).get("name", ""))}, {E(it["date"])}</span></li>'
                         for it in self.by_date[:12])
        q = [x for x in self.questions if x["status"] == "open"][:5]
        qs = "".join(f'<li><a href="/questions/#{E(x["id"])}">{E(x["text"])}</a></li>' for x in q)
        return (f'<section class="maptext" id="mapText" aria-labelledby="mapTextH"><h1 id="mapTextH">{E(self.site["title"])}: a living map of discovery</h1>'
                f'<p>{s["nodes"]:,} discoveries, {s["links"]:,} connections between them, {s["concepts"]} shared concepts and {s["open"]} open questions. '
                f'The 3D map shows them over time; everything in it is also here as text.</p>'
                f'<ul class="plain"><li><a href="/today/">The front page: the latest discoveries and the day\'s digest</a></li><li><a href="/library/">The whole library, as a table</a></li>'
                f'<li><a href="/questions/">Questions under investigation</a></li><li><a href="/people/network/">How the researchers connect</a></li><li><a href="/world/">Where the research was done and what places it studied</a></li><li><a href="/topics/">Topics and how they relate</a></li></ul>'
                f'<h2>Latest discoveries</h2><ol class="plain">{latest}</ol>'
                + (f'<h2>Open questions</h2><ul class="plain">{qs}</ul>' if qs else "")
                + '<p><a href="#find">Go to the map\'s search</a> · <a href="#main">Back to the top</a></p></section>')

    def poster_svg(self):
        """A still of the time spiral, drawn into the page so the home page shows the map at once, before any script."""
        import hashlib
        items = list(reversed(self.by_date[:900]))
        if not items:
            return ""
        topics = [t["id"] for t in self.topics]
        nt, n, tw = max(1, len(topics)), len(items), math.pi * 1.1
        top, bot, rx, ry = 150.0, 850.0, 250.0, 52.0
        rings = "".join(f'<ellipse class="ring" cx="500" cy="{bot - f * (bot - top):.0f}" rx="{rx * 1.18:.0f}" ry="{ry * 1.18:.0f}"/>' for f in (0, .25, .5, .75, 1))
        dots = []
        for i, it in enumerate(items):
            tf = i / max(1, n - 1)
            g = topics.index(it["topic"]) if it["topic"] in topics else 0
            h = int(hashlib.md5(it["id"].encode()).hexdigest()[:8], 16) / 2 ** 32
            a = (g + 0.15 + 0.7 * h) / nt * 2 * math.pi + tw * tf
            rr = 0.82 + 0.36 * ((h * 7.31) % 1)
            depth = (math.sin(a) + 1) / 2
            dots.append((depth, f'<circle class="g{g % 12}" cx="{500 + rx * rr * math.cos(a):.1f}" cy="{bot - tf * (bot - top) + ry * rr * math.sin(a):.1f}" '
                                f'r="{2.4 + 3.2 * depth:.1f}" opacity="{0.3 + 0.65 * depth:.2f}"/>'))
        dots.sort(key=lambda d: d[0])
        return (f'<svg class="poster-svg" viewBox="0 0 1000 1000" preserveAspectRatio="xMidYMid meet">{rings}'
                f'<line class="ring" x1="500" y1="{top - 40:.0f}" x2="500" y2="{bot + 40:.0f}"/>{"".join(d for _, d in dots)}</svg>')

    # ── reading pages ──────────────────────────────────────────
    def digest_head(self, d, h="h1"):
        return (f'<section class="pagehead"><div class="kicker accent">{nice_date(d["date"])}</div>'
                f'<{h}>{E(d.get("headline") or "The day in discovery")}</{h}>'
                f'<div class="prose lede">{self.paras(d.get("narrative", ""))}</div>{self.voice(d.get("thought"))}</section>')

    def voice(self, text, label=""):
        """A line in the engine's own voice, signed with its persona's name."""
        if not text:
            return ""
        name = (self.params.get("persona") or self.config_persona()).get("name") or "The engine"
        return f'<blockquote class="pthought">{E(label) + " " if label else ""}{E(text)}<cite>— {E(name)}</cite></blockquote>'

    def day_summary(self, items, date=""):
        if not items:
            return ""
        tops = Counter(it["topic"] for it in items)
        ev = Counter((it.get("evidence") or {}).get("strength") for it in items if it.get("evidence"))
        # A connection is new on the day it was confirmed, wherever its two discoveries sit: most are confirmed a run
        # or more after they were written, so counting only links on the day's own discoveries showed 0 on a day ten
        # were confirmed.
        nl = sum(1 for it in self.items.values() for l in it.get("links", []) if not l.get("back") and date and (l.get("second") or {}).get("checked") == date)
        bars = "".join(f'<i style="--c:{self.tvar(t)};flex:{n}" title="{E(self.tmap.get(t, {}).get("name", t))}: {n}"></i>' for t, n in tops.most_common())
        evs = " · ".join(f"{ev[s]} {s}" for s in reversed(STRENGTH) if ev.get(s))
        name = lambda t: E(self.tmap.get(t, {}).get("name", t))
        leg = "".join(f'<span><i style="--c:{self.tvar(t)}"></i>{name(t)} {n}</span>' for t, n in tops.most_common())
        return (f'<div class="panel pad daysum"><div class="kicker">The day at a glance</div><div class="stats" style="margin:0"><span><b>{len(items)}</b> discoveries</span>'
                f'<span title="Links between discoveries confirmed by a second model family on this day, wherever they sit in the library"><b>{nl}</b> connection{"" if nl == 1 else "s"} confirmed</span><span><b>{len(tops)}</b> topics</span>{f"<span>evidence: {evs}</span>" if evs else ""}</div>'
                f'<div class="mix" style="height:8px;margin:.7rem 0 .3rem">{bars}</div>'
                f'<div class="legend">{leg}</div></div>')

    def digest_block(self, d):
        """The day: headline across the top; the story and the engine's thought on the left; the day at a glance and
        where to start on the right (stacked below on narrow screens); then every discovery."""
        items = [self.items[i] for i in d["items"] if i in self.items][::-1]
        val = lambda it: (lambda v: (v.get("value") if isinstance(v, dict) else v) or 0)(self.values.get(it["id"]))
        leads = sorted(items, key=lambda it: (-val(it), -(it.get("novelty") or 0)))[:5]
        lead = "".join(f'<li><a class="t" href="{self.url(it)}">{E(it["title"])}</a><div class="small muted">{self.chip(it["topic"])} {E(clip(it.get("why_it_matters") or it.get("summary") or "", 140))}</div></li>'
                       for it in leads)
        side = (f'<aside class="dside">{self.day_summary(items, d.get("date", ""))}'
                + (f'<section class="panel pad"><div class="kicker">Start with</div><ol class="leadlist">{lead}</ol></section>' if lead else "") + "</aside>")
        return (f'<header class="dayhead"><div class="kicker accent">{nice_date(d["date"])}</div><h1>{E(d.get("headline") or "The day in discovery")}</h1></header>'
                f'<div class="dayhero"><div class="dmain"><div class="prose lede">{self.paras(d.get("narrative", ""))}</div>{self.voice(d.get("thought"))}</div>{side}</div>'
                f'<h2 class="dayall">All {len(items)} discoveries</h2><div class="cards grid">{"".join(self.card(it) for it in items)}</div>')

    # ── the front page: what has arrived, set like a newspaper ────────────────────────────
    NOV_W = {"landmark": 3, "significant": 2, "notable": 1, "incremental": 0}
    EV_W = {"strong": 2, "moderate": 1.2, "preliminary": 0.5, "anecdotal": 0}
    FRONT_DAYS = 3

    def front_score(self, it):
        """How strongly a recent discovery leads the front page: how novel it is, how strong its evidence, whether it
        was read in full, its confirmed connections and its triage score. Published on the page and in Methods."""
        ev = (it.get("evidence") or {}).get("strength")
        links = sum(1 for l in it.get("links", []) if not l.get("back"))
        return (self.NOV_W.get(it.get("novelty_level"), 1) + self.EV_W.get(ev, 0.5) + (0.5 if it.get("read_depth") == "full text" else 0)
                + 0.4 * min(links, 2) + (it.get("triage_score") or 7) / 10)

    def front_picks(self, pool, n):
        """The strongest first, then the strongest of each further domain before a second from the same one."""
        out, seen = [], Counter()
        rest = sorted(pool, key=lambda it: (-self.front_score(it), -int(it["date"].replace("-", "")), it["id"]))
        while rest and len(out) < n:
            best = min(range(len(rest)), key=lambda k: (seen[rest[k]["topic"]], k))
            it = rest.pop(best); out.append(it); seen[it["topic"]] += 1
        return out

    @staticmethod
    def per_day(items):
        ds = sorted(it["date"] for it in items)
        span = (datetime.strptime(ds[-1], "%Y-%m-%d") - datetime.strptime(ds[0], "%Y-%m-%d")).days + 1 if ds else 1
        return round(len(items) / max(1, span))

    def front_byline(self, it, n=3):
        au = self.authors(it, n)
        return " · ".join(x for x in [E(au) if au else "", E(it["source"]), tm(it.get("added") or it["date"])] if x)

    def front_kicker(self, it):
        lab = self.ev_class(it)[0]
        return (f'<div class="fp-kick"><span class="fp-desk" style="--c:{self.tvar(it["topic"])}">{E(self.tmap.get(it["topic"], {}).get("name", it["topic"]))}</span>'
                f'<span class="fp-stand{" bad" if lab == "Retracted" else ""}">{E(lab)}</span></div>')

    def pulse(self, items, dates, week):
        """Four figures across the top: how much, this week by desk, the fields rising fastest, and how the evidence stands."""
        N, first = len(items), min(dates)
        linked = {it["id"] for it in items for l in it.get("links", []) if not l.get("back")} | {l["id"] for it in items for l in it.get("links", []) if not l.get("back")}
        share = len(linked & {it["id"] for it in items}) / N if N else 0
        one_in = round(1 / share) if share else 0
        tiles = [f'<section class="fp-tile"><h2 class="fp-tk">By the numbers</h2><p class="fp-big">{N:,}</p>'
                 f'<p class="fp-note">discoveries since {nice_date(first)}, about {self.per_day(items)} a day.'
                 + (f' {"About 1 in " + str(one_in) if one_in > 1 else "Every one"} has a connection to another confirmed by two model families.' if share else "")
                 + "</p></section>"]
        wk = Counter(it["topic"] for it in week)
        if wk:
            top = max(wk.values())
            rows = "".join(f'<li><a href="#desk-{E(t)}">{E(self.tmap.get(t, {}).get("name", t))}</a><span class="fp-bar"><i style="--c:{self.tvar(t)};width:{max(4, round(100 * c / top))}%"></i></span><b>{c}</b></li>'
                           for t, c in wk.most_common(8))
            tiles.append(f'<section class="fp-tile"><h2 class="fp-tk">The last 7 days, by desk</h2><ol class="fp-bars">{rows}</ol>'
                         f'<p class="fp-note">{len(week)} discoveries in {len(wk)} desks{f"; the other {len(wk) - 8} are under The desks" if len(wk) > 8 else ""}.</p></section>')
        rise = sorted(self.rising()[:8], key=lambda r: -abs((r.get("m") or {}).get("g1", 1) - 1))[:4]
        if rise:
            li = "".join(f'<li><a href="/?focus=rise:{E(r["key"])}">{E(r["term"])}</a><b>+{round(abs((r.get("m") or {}).get("g1", 1) - 1) * 100):,}%</b>'
                         f'<span>{E(r.get("field") if r.get("field") and r.get("field") != "all" else "all research")}{", " + str(r["year"]) if r.get("year") else ""}</span></li>' for r in rise)
            tiles.append(f'<section class="fp-tile"><h2 class="fp-tk">Rising fastest</h2><ol class="fp-rise">{li}</ol>'
                         f'<p class="fp-note">Growth in a phrase’s share of its field’s papers, from OpenAlex. <a href="/horizon/">The horizon</a></p></section>')
        order = ["Established", "Supported", "Preliminary", "Hypothesis"]
        ec = Counter(self.ev_class(it)[0] for it in items)
        parts = [(k, ec.get(k, 0)) for k in order] + [("Other", sum(v for k, v in ec.items() if k not in order))]
        parts = [(k, v) for k, v in parts if v]
        bar = "".join(f'<i class="st-{E(k.lower())}" style="flex:{v}" title="{E(k)}: {v}"></i>' for k, v in parts)
        leg = "".join(f'<li><i class="st-{E(k.lower())}"></i>{E(k)} <b>{v}</b></li>' for k, v in parts)
        tiles.append(f'<section class="fp-tile"><h2 class="fp-tk">How it stands</h2><div class="fp-stack" role="img" aria-label="'
                     + E(", ".join(f"{k} {v}" for k, v in parts)) + f'">{bar}</div><ul class="fp-leg">{leg}</ul>'
                     f'<p class="fp-note">Standing is the strength of the evidence, not importance. <a href="/methods/#appraisal">How it is graded</a></p></section>')
        return f'<div class="fp-pulse" aria-label="The pulse">{"".join(tiles)}</div>'

    def today(self):
        items = list(self.items.values())
        if not items:
            body = '<section class="pagehead"><h1>Warming up</h1><p>The engine hasn\'t published its first discoveries yet. Check back in a few hours.</p></section>'
            return self.page("today/index.html", "Front page", body, active="/today/")
        name = self.persona_name()
        dates = sorted({it["date"] for it in items})
        last = dates[-1]
        recent = set(dates[-self.FRONT_DAYS:])
        week0 = (datetime.strptime(last, "%Y-%m-%d") - timedelta(days=6)).strftime("%Y-%m-%d")
        week = [it for it in items if it["date"] >= week0]
        pool = [it for it in items if it["date"] in recent and self.ev_class(it)[0] != "Retracted"]
        picks = self.front_picks(pool, 5)
        lr = (self.state.get("last_run") or {})
        when = lr.get("at", "")
        cycle = (f'{lr.get("added", 0)} new this cycle · last cycle {tm(when, "datetime")}' if when else "")
        head = (f'<header class="fp-mast"><div class="fp-line"><span>{datetime.strptime(last, "%Y-%m-%d").strftime("%A %-d %B %Y")}</span>'
                f'<span title="The {ordinal(len(dates))} day with new discoveries">Edition {len(dates)}</span><span>{cycle}</span></div>'
                f'<h1 class="fp-name">{E(self.site["title"])}</h1>'
                f'<p class="fp-tag">What {E(name)} has read in open research: {len(items):,} discoveries in {len(self.topics)} domains, each with its evidence graded and its sources linked.</p>'
                f'<nav class="fp-desks" aria-label="Desks">' + "".join(f'<a href="#desk-{E(t["id"])}">{E(t["name"])}</a>' for t in self.topics) + "</nav></header>")
        body = head + self.pulse(items, dates, week)
        main = ""
        if picks:
            L = picks[0]
            summ = self.paras(L.get("summary") or "")
            main += (f'<article class="fp-lead">{self.front_kicker(L)}<h2><a href="{self.url(L)}">{E(L["title"])}</a></h2>'
                     + (f'<p class="fp-stand-first">{E(L["why_it_matters"])}</p>' if L.get("why_it_matters") else "")
                     + f'<p class="fp-by">{self.front_byline(L)}</p><div class="fp-cols">{summ}</div>'
                     f'<p class="fp-more"><a href="{self.url(L)}">Read the dossier →</a><a href="/?focus={E(L["id"])}">See it on the map</a></p></article>')
        if len(picks) > 1:
            main += '<div class="fp-seconds">' + "".join(
                f'<article class="fp-sec">{self.front_kicker(it)}<h3><a href="{self.url(it)}">{E(it["title"])}</a></h3>'
                f'<p>{E(clip(it.get("why_it_matters") or it.get("summary") or "", 230))}</p><p class="fp-by">{self.front_byline(it, 2)}</p></article>' for it in picks[1:]) + "</div>"
        d = self.digests[0] if self.digests else None
        if d and (d.get("narrative") or d.get("headline")):
            main += (f'<section class="fp-note-wren"><h2 class="fp-tk">From {E(name)}’s notebook · {nice_date(d["date"])}</h2>'
                     f'<h3>{E(d.get("headline") or "")}</h3><div class="prose">{self.paras(d.get("narrative", ""))}</div>{self.voice(d.get("thought"))}'
                     f'<p class="fp-more"><a href="/days/{d["date"]}/">The day in full: all {len(d["items"])} discoveries →</a><a href="/days/">Every day so far</a></p></section>')
        # The desks: every domain, with how many arrived this week and its strongest of the last fortnight.
        f0 = (datetime.strptime(last, "%Y-%m-%d") - timedelta(days=13)).strftime("%Y-%m-%d")
        shown = {it["id"] for it in picks}
        desks = ""
        for t in self.topics:
            its = [it for it in items if it["topic"] == t["id"]]
            if not its:
                continue
            fresh = sorted((it for it in its if it["date"] >= f0 and it["id"] not in shown), key=lambda it: (-self.front_score(it), it["date"]))[:3]
            fresh = fresh or sorted(its, key=lambda it: it["date"], reverse=True)[:2]
            nw = sum(1 for it in its if it["date"] >= week0)
            li = "".join(f'<li><a href="{self.url(it)}">{E(it["title"])}</a><span>{E(self.ev_class(it)[0])} · {nice_date(it["date"])}</span></li>' for it in fresh)
            desks += (f'<section class="fp-desk-box" id="desk-{E(t["id"])}" style="--c:{self.tvar(t["id"])}"><h3><a href="/topics/{E(t["id"])}/">{E(t["name"])}</a></h3>'
                      f'<p class="fp-dn">{nw} this week · {len(its)} in all</p><ul>{li}</ul></section>')
        main += f'<section class="fp-desks-all" aria-label="The desks"><h2 class="fp-tk fp-rule">The desks</h2><div class="fp-desk-grid">{desks}</div></section>'
        newest = sorted(items, key=lambda it: (it["date"], it.get("added", "")), reverse=True)[:12]
        rail = "".join(f'<li><span class="fp-when">{tm(it.get("added") or it["date"])}</span><a href="{self.url(it)}">{E(it["title"])}</a>'
                       f'<span class="fp-desk" style="--c:{self.tvar(it["topic"])}">{E(self.tmap.get(it["topic"], {}).get("name", it["topic"]))}</span></li>' for it in newest)
        aside = (f'<aside class="fp-rail"><section><h2 class="fp-tk fp-rule">Latest</h2><ol class="fp-latest">{rail}</ol>'
                 f'<p class="fp-more"><a href="/">All {len(items):,} on the map →</a></p></section>'
                 f'<section class="fp-how"><h2 class="fp-tk">How to read this page</h2>'
                 f'<p>{E(name)} reads open research around the clock, about {self.per_day(items)} discoveries a day, across {len(self.topics)} domains, and grades each one’s evidence.</p>'
                 f'<p>The lead and the stories under it are the strongest of the last {self.FRONT_DAYS} days with new discoveries: the most novel and best-evidenced, read in full where it could be, with confirmed connections counting for more; no domain gets a second story before every other has had one. It is a <a href="/methods/#front">published rule</a>, not an editor’s judgement.</p>'
                 f'<p>Standing is the strength of the evidence, not importance. The counts describe what was read here, not whole fields.</p>'
                 f'<p><a href="/methods/">Methods</a> · <a href="/runs/">Runs</a> · <a href="/data/">Data</a></p></section></aside>')
        body += f'<div class="fp-grid"><div class="fp-main">{main}</div>{aside}</div>'
        desc = f'{len(items):,} discoveries in open research, with their evidence graded. Leading: {picks[0]["title"]}' if picks else ""
        self.page("today/index.html", "Front page", f'<div class="front">{body}</div>', desc=desc, active="/today/")

    def days(self):
        rows = "".join(f'<li><span class="d">{nice_date(d["date"])}</span><a href="/days/{d["date"]}/">{E(d.get("headline", ""))}</a> '
                       f'<span class="muted small" style="margin-left:auto">{len(d["items"])} finds</span></li>' for d in self.digests)
        self.page("days/index.html", "Archive", f'<div class="wrap"><div class="pagehead"><div class="kicker">Archive</div><h1>Every day so far</h1></div>'
                  f'<ul class="days">{rows or "<li>Nothing yet.</li>"}</ul></div>', active="/today/")
        for i, d in enumerate(self.digests):
            nav = '<nav class="pager">'
            if i + 1 < len(self.digests):
                nav += f'<a href="/days/{self.digests[i + 1]["date"]}/">← {nice_date(self.digests[i + 1]["date"])}</a>'
            nav += '<span></span>'
            if i > 0:
                nav += f'<a href="/days/{self.digests[i - 1]["date"]}/">{nice_date(self.digests[i - 1]["date"])} →</a>'
            self.page(f"days/{d['date']}/index.html", d.get("headline") or d["date"], self.digest_block(d) + nav + "</nav>",
                      desc=(d.get("narrative") or "")[:200], active="/today/")

    # ── dossier ────────────────────────────────────────────────
    def constellation(self, it):
        W, H, cx, cy = 720, 340, 360, 170
        sat = []
        for l in sorted(it.get("links", []), key=lambda l: -l.get("score", 0))[:8]:
            o = self.items.get(l["id"])
            if o:
                sat.append(("i", o, l["relation"]))
        for qid in it.get("answers", [])[:2]:
            if qid in self.qmap:
                sat.append(("q", self.qmap[qid], "evidence"))
        if len(sat) < 3:
            for c in it.get("concepts", [])[: 6 - len(sat)]:
                sat.append(("c", c, "concept"))
        if not sat:
            return ""
        parts = [f'<svg class="constellation" viewBox="0 0 {W} {H}" role="group" aria-label="Connections of this discovery">']
        n = len(sat)
        nodes_svg = []
        for k, (kind, obj, rel) in enumerate(sat):
            a = -math.pi / 2 + 2 * math.pi * k / n + (0.3 if n % 2 == 0 else 0)
            x, y = cx + math.cos(a) * 270, cy + math.sin(a) * 125
            ly = y + (24 if y >= cy else -16)
            if kind == "i":
                label, fam, dash, _ = RELATIONS.get(rel, RELATIONS["context"])
                da = {"dash": ' stroke-dasharray="7 5"', "dot": ' stroke-dasharray="1.5 4" stroke-linecap="round"'}.get(dash, "")
                mx, my = (cx + x) / 2, (cy + y) / 2
                if rel == "analogy":
                    qx, qy = mx + (y - cy) * 0.35, my - (x - cx) * 0.35
                    parts.append(f'<path d="M{cx},{cy} Q{qx:.0f},{qy:.0f} {x:.0f},{y:.0f}" style="stroke:var(--r-{fam})" fill="none" stroke-width="2"{da}/>')
                    mx, my = (cx + 2 * qx + x) / 4, (cy + 2 * qy + y) / 4
                else:
                    parts.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.0f}" y2="{y:.0f}" style="stroke:var(--r-{fam})" stroke-width="2"{da}/>')
                parts.append(f'<text x="{mx:.0f}" y="{my - 6:.0f}" class="rl" text-anchor="middle">{E(label)}</text>')
                nodes_svg.append(f'<a href="{self.url(obj)}"><circle cx="{x:.0f}" cy="{y:.0f}" r="8" style="fill:{self.tvar(obj["topic"])};stroke:var(--surface)" stroke-width="2.5"/>'
                                 f'<text x="{x:.0f}" y="{ly:.0f}" text-anchor="middle" class="nl">{E(clip(obj["title"], 36))}</text><title>{E(obj["title"])}</title></a>')
            elif kind == "q":
                parts.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.0f}" y2="{y:.0f}" style="stroke:var(--gold-mark)" stroke-width="1.5" stroke-dasharray="2 5"/>')
                nodes_svg.append(f'<a href="/questions/#{obj["id"]}"><path d="M{x:.0f},{y - 10:.0f} L{x + 10:.0f},{y:.0f} L{x:.0f},{y + 10:.0f} L{x - 10:.0f},{y:.0f}Z" style="fill:var(--surface);stroke:var(--gold-mark)" stroke-width="2"/>'
                                 f'<text x="{x:.0f}" y="{ly + 2:.0f}" text-anchor="middle" class="nl q">{E(clip(obj["text"], 40))}</text></a>')
            else:
                parts.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.0f}" y2="{y:.0f}" style="stroke:var(--line-2)" stroke-width="1"/>')
                nodes_svg.append(f'<a href="/concepts/{slug(obj)}/"><rect x="{x - 6:.0f}" y="{y - 6:.0f}" width="12" height="12" transform="rotate(45 {x:.0f} {y:.0f})" style="fill:var(--surface);stroke:var(--ink-3)" stroke-width="1.5"/>'
                                 f'<text x="{x:.0f}" y="{ly:.0f}" text-anchor="middle" class="nl c">{E(obj)}</text></a>')
        parts += nodes_svg
        parts.append(f'<circle cx="{cx}" cy="{cy}" r="24" style="fill:{self.tvar(it["topic"])}" opacity=".16"/>'
                     f'<circle cx="{cx}" cy="{cy}" r="13" style="fill:{self.tvar(it["topic"])};stroke:var(--surface)" stroke-width="3"/></svg>')
        return "".join(parts)

    def _auth_cols(self, it):
        a = self.auth(it) or {}
        return [a.get("status", ""), a.get("venue") or "", a.get("cited_by", ""), a.get("fwci") if a.get("fwci") is not None else "",
                a.get("percentile") if a.get("percentile") is not None else "", "yes" if a.get("retracted") else ("no" if a else ""),
                a.get("oa_status") or "", "; ".join(a.get("institutions") or []), a.get("openalex") or "", (it.get("authority") or {}).get("checked", "")]

    def citations(self, it):
        b = it.get("biblio") or {}
        authors = b.get("authors") or []
        pub = parse_date(it.get("published")) or parse_date(it.get("date"))
        year = pub.year if pub else ""
        title = it.get("original_title") or it["title"]
        last = lambda a: a.split()[-1] if a.split() else a
        key = re.sub(r"[^A-Za-z]", "", last(authors[0]) if authors else it["source"])[:20].lower() + str(year) + re.sub(r"[^a-z]", "", title.lower().split()[0] if title.split() else "x")
        url = safe_url(it["url"]) or (self.site.get("url", "") + self.url(it))
        bib = [f"@{'article' if b.get('journal_ref') else 'misc'}{{{key},", f"  title = {{{title}}},"]
        if authors:
            bib.append(f"  author = {{{' and '.join(authors)}}},")
        if year:
            bib.append(f"  year = {{{year}}},")
        if b.get("arxiv_id"):
            bib += [f"  eprint = {{{b['arxiv_id']}}},", "  archivePrefix = {arXiv},"]
            if b.get("primary_category"):
                bib.append(f"  primaryClass = {{{b['primary_category']}}},")
        if b.get("journal_ref"):
            bib.append(f"  journal = {{{b['journal_ref']}}},")
        if b.get("doi"):
            bib.append(f"  doi = {{{b['doi']}}},")
        bib.append(f"  url = {{{url}}}\n}}")

        def apa_name(a):
            p = a.split()
            return f"{p[-1]}, {' '.join(x[0] + '.' for x in p[:-1])}" if len(p) > 1 else a
        au = ", ".join(apa_name(a) for a in authors[:19]) if authors else it["source"]
        ident = f" arXiv:{b['arxiv_id']}." if b.get("arxiv_id") else ""
        doi = f" https://doi.org/{b['doi']}" if b.get("doi") else f" {url}"
        apa = f"{au} ({year or 'n.d.'}). {title}.{ident}{doi}"
        base = self.site.get("url", "").rstrip("/")
        note = f"{self.site['title']} ({datetime.now(timezone.utc).year}). {it['title']} [Machine-written research note]. {base}{self.url(it)}"
        return {"BibTeX": "\n".join(bib), "APA": apa, "This note": note}

    # ── provenance ─────────────────────────────────────────────
    @staticmethod
    def ev_class(it):
        """Where a discovery stands between established evidence and hypothesis, from its evidence grade and
        publication record. (label, css key, one-line meaning)."""
        ev = it.get("evidence") or {}
        typ, st = ev.get("type"), ev.get("strength")
        a = Site.auth(it) or {}
        if a.get("retracted"):
            return "Retracted", "bad", "Withdrawn by its authors or publisher. Not evidence for anything."
        if typ == "software" and st not in ("strong", "moderate"):
            return "Software", "sw", "A working tool or model, read from its README or card. What it does is shown; claims about how well it works are not tested here."
        if typ == "dataset" and st not in ("strong", "moderate"):
            return "Dataset", "sw", "A collection of data, read from its card. What it holds is described; its quality is not tested here."
        if typ in ("theory", "opinion") or st == "anecdotal":
            if typ == "theory":
                return "Hypothesis", "hyp", "A theoretical proposal or model. Not yet tested against observation in this work."
            return "Opinion", "hyp", "An argument, demonstration or single observation, without systematic evidence."
        peer = a.get("status") == "published"
        if st == "strong" and peer:
            return "Established", "est", "Strong design, clear results and published in a peer-reviewed venue."
        if st in ("strong", "moderate"):
            return "Supported", "sup", "Sound evidence with limits of scope, comparison or replication" + ("." if peer else ", not yet peer reviewed.")
        return "Preliminary", "pre", "Early results, small samples, or judged from an abstract alone."

    @staticmethod
    def claim_flags(it, field, i):
        for m in (it.get("claim_check") or {}).get("missing") or []:
            if m.get("field") == field and m.get("i") == i:
                return m.get("numbers") or []
        return []

    def flag_li(self, it, field, xs):
        out = ""
        for i, x in enumerate(xs):
            miss = self.claim_flags(it, field, i)
            mark = (f' <span class="cflag" title="Not found in the text the engine read: {E(", ".join(miss))}. Check this against the original.">'
                    f'⚠ {E(", ".join(miss[:3]))}{"…" if len(miss) > 3 else ""} not in source text</span>') if miss else ""
            out += f"<li>{E(x)}{mark}</li>"
        return out

    def claim_line(self, it):
        c = it.get("claim_check")
        if not c:
            return "Not checked yet"
        if not c.get("against"):
            return '<span class="muted">No source text kept to check against</span>'
        n, f = c.get("numbers", 0), c.get("found", 0)
        where = {"full text": "the full text", "abstract": "the abstract", "page": "the web page", "summary": "the source summary", "readme": "the README", "card": "the model or dataset card"}.get(c["against"], E(c["against"]))
        if not n:
            return f'<span class="muted">No numbers to check (against {where})</span>'
        if n == f:
            return f'<span class="ok">✓</span> All {n} number{"s" if n != 1 else ""} found in {where} the engine read'
        bad = n - f
        first = (c.get("missing") or [{}])[0].get("field")
        at = {"findings": "#findings", "key_claims": "#claims"}.get(first, "#top")
        return (f'<span class="cflag">⚠ {bad} of {n}</span> number{"s" if n != 1 else ""} not found in {where}; '
                f'<a href="{at}">marked with ⚠</a>, check them in the original')

    TRACE = {"traced": ("Traced", "ok", "A sentence of the source supports it, found there word for word."),
             "missing": ("Quote not in source", "bad", "The model's supporting quote is not in the source text: treat the claim as unsupported."),
             "none": ("No single sentence", "warn", "No one sentence of the source supports it on its own."),
             "untraced": ("Not traced yet", "muted", "Not yet traced to the source.")}
    WHERE = {"full text": "the full text", "abstract": "the abstract", "page": "the web page", "summary": "the source summary", "readme": "the README", "card": "the model or dataset card"}

    @staticmethod
    def trace_state(it, i):
        """The state of key claim i's trace to its source: one of Site.TRACE, and its record."""
        cs = it.get("claim_support") or {}
        xs = cs.get("items") or []
        if not cs or i >= len(xs) or not cs.get("against"):
            return "untraced", {}
        x = xs[i]
        return ("traced" if x.get("found") else "missing" if x.get("quote") else "none"), x

    @staticmethod
    def passage_url(it, quote, section):
        """A link to the passage in the original. Where the quote is plain text, a text fragment (#:~:text=) makes
        browsers that support it scroll to the passage and highlight it; elsewhere it opens the page."""
        ax = (it.get("biblio") or {}).get("arxiv_id")
        cs = it.get("claim_support") or {}
        base = (f'https://arxiv.org/{"abs" if section == "abstract" or cs.get("against") == "abstract" else "html"}/{ax}' if ax
                else safe_url(it.get("url")) or "")
        if not base or re.search(r"[$\\{}^_]", quote or ""):
            return base
        words = re.sub(r"[.;:,]+$", "", re.split(r"\.\.\.|…", quote)[0].strip()).split()
        if len(words) < 3:
            return base
        enc = lambda x: quote_url(x, safe="").replace("-", "%2D")
        frag = enc(" ".join(words)) if len(words) <= 10 else enc(" ".join(words[:5])) + "," + enc(" ".join(words[-5:]))
        return f"{base}#:~:text={frag}"

    def trace_summary(self, it):
        """"3 of 4 claims traced to the source" and the like, for the provenance card and listings."""
        n = len(it.get("key_claims") or [])
        if not n:
            return ""
        st = Counter(self.trace_state(it, i)[0] for i in range(n))
        if st["untraced"] == n:
            return '<span class="muted">Not traced to the source yet</span>'
        out = f'{st["traced"]} of {n} claim{"s" if n != 1 else ""} traced to a sentence of the source, word for word'
        if st["missing"]:
            out += f' · <span class="cflag">⚠ {st["missing"]} quote{"s" if st["missing"] != 1 else ""} not in the source</span>'
        return out + ' · <a href="#claims">the evidence trail</a>'

    # How far a discovery's own claims have been checked against its source, as one label wherever it is used as
    # evidence: a symbol and words as well as a colour, so unchecked readings never look like checked ones.
    INTEGRITY = {"traced": ("✓", "Claims traced", "tr-ok", "Every key claim was found, word for word, in a sentence of the source."),
                 "partly": ("◐", "Partly traced", "tr-warn", "Some key claims were found word for word in the source; the rest are not traced yet or have no single sentence."),
                 "failed": ("⚠", "Quote not in source", "tr-bad", "The model's supporting quote for at least one claim is not in the source text: treat that claim as unsupported."),
                 "untraced": ("○", "Not traced yet", "tr-muted", "Its claims are a model's reading of the source, not yet checked against it."),
                 "none": ("○", "No claims to trace", "tr-muted", "No key claims were drawn from it."),
                 "retracted": ("⚠", "Retracted", "tr-bad", "A retraction notice was found for it (Crossref, Retraction Watch).")}

    INTEG_PHRASE = {"traced": "with every claim traced to its source", "partly": "partly traced", "untraced": "not traced yet",
                    "failed": "with a quote not found in its source", "retracted": "retracted", "none": "with no claims to trace"}

    def integrity(self, it):
        """(state, "k of n") for a discovery's claims: one of Site.INTEGRITY."""
        if it.get("retracted") or (it.get("authority") or {}).get("retracted"):
            return "retracted", ""
        n = len(it.get("key_claims") or [])
        if not n:
            return "none", ""
        st = Counter(self.trace_state(it, i)[0] for i in range(n))
        if st["missing"]:
            return "failed", f'{st["missing"]} of {n}'
        if st["untraced"] == n:
            return "untraced", ""
        return ("traced", "") if st["traced"] == n else ("partly", f'{st["traced"]} of {n}')

    def integrity_tag(self, it):
        state, part = self.integrity(it)
        sym, lab, cls, tip = self.INTEGRITY[state]
        c = it.get("claim_check") or {}
        nums = c.get("numbers", 0) - c.get("found", 0) if c.get("against") else 0
        extra = f' · ⚠ {nums} number{"s" if nums != 1 else ""} not in source' if nums > 0 else ""
        return (f'<a class="itag {cls}" href="{self.url(it)}#claims" title="{E(tip)}">{sym} {lab}{" · " + part if part else ""}'
                f'{extra}</a>')

    def judge_tag(self, n):
        """A second model family's blind verdict on a piece of evidence, where one was asked."""
        two = (n or {}).get("second")
        if not two:
            return ""
        fam = E(two["model"].split("/")[0]) if two.get("model") else "another family"
        if two.get("stance") == n.get("stance"):
            return f' <span class="judge ok" title="Judged again, blind, by a model from {fam}">✓ second family agrees</span>'
        say = "saw no bearing" if two.get("stance") == "none" else f'says “{E(two["stance"])}”'
        lead = "found only by the second family" if n.get("by_second") else f"second family {say}"
        return f' <span class="judge split" title="{E(two.get("note") or "")}">⚖ judges differ: {lead}</span>'

    def answer_basis(self, a, q):
        """What an answer rests on: a model's synthesis, and how far the discoveries it cites have been checked."""
        ids = [i for i in (a.get("cited") or a.get("evidence") or q.get("evidence") or []) if i in self.items]
        if not ids:
            return '<p class="small muted abasis">Written by a model. It cites no discovery still in the library.</p>'
        st = Counter(self.integrity(self.items[i])[0] for i in ids)
        parts = [f'{st[k]} {w}' for k, w in self.INTEG_PHRASE.items() if st.get(k)]
        warn = (' <span class="cflag">⚠ None of it is checked against its source yet: the confidence is the model\'s own.</span>'
                if not st.get("traced") and not st.get("partly") else "")
        return (f'<p class="small muted abasis">A model\'s synthesis of {len(ids)} discover{"ies" if len(ids) != 1 else "y"} it cites: '
                f'{", ".join(parts)}. What each source itself says is on its page, claim by claim.{warn}</p>')

    def integrity_stats(self):
        """How much of what the site says is checked, in counts: key claims by trace state, discoveries used as
        evidence and cited in answers by their label, the number check, links and who confirmed them, second-family
        verdicts on evidence, predictions graded, and how production values compare with the alternatives measured
        alongside them (learn/values_compare.json). Computed from the data at build time; nothing here is estimated."""
        if hasattr(self, "_integ"):
            return self._integ
        items = list(self.items.values())
        claims = Counter(self.trace_state(it, i)[0] for it in items for i in range(len(it.get("key_claims") or [])))
        ev_ids = {k for q in self.questions for k in q.get("evidence") or [] if k in self.items}
        cited = {k for q in self.questions for k in ((q.get("answer") or {}).get("cited") or []) if k in self.items}
        lab = lambda ids: dict(Counter(self.integrity(self.items[k])[0] for k in ids))
        nums = [it["claim_check"] for it in items if (it.get("claim_check") or {}).get("numbers")]
        notes = [n for q in self.questions for n in (q.get("evidence_notes") or {}).values()]
        two = [n for n in notes if n.get("second")]
        conf = [l for it in items for l in it.get("links", []) if not l.get("back")]
        unconf = [l for it in items for l in it.get("links_unconfirmed", []) if not l.get("back")]
        preds = self.predictions()
        graded = [p for p in preds if p.get("status") in ("hit", "miss")]
        cmp_ = rj(os.path.join(self.data, "learn", "values_compare.json"), {}) or {}
        tot = sum(claims.values())
        self._integ = {
            "claims": {"total": tot, **{k: claims.get(k, 0) for k in self.TRACE}, "traced_share": round(claims.get("traced", 0) / tot, 3) if tot else None,
                       "found_when_traced": round(claims.get("traced", 0) / (tot - claims.get("untraced", 0)), 3) if tot - claims.get("untraced", 0) else None},
            "evidence": {"discoveries": len(ev_ids), "by_label": lab(ev_ids)},
            "cited_in_answers": {"discoveries": len(cited), "by_label": lab(cited)},
            "numbers": {"discoveries_with_numbers": len(nums), "with_a_number_not_in_source": sum(1 for c in nums if c.get("against") and c.get("numbers", 0) > c.get("found", 0))},
            "links": {"confirmed_by_two_families": len(conf), "not_confirmed": len(unconf), "contradictions_confirmed": sum(1 for l in conf if l.get("relation") == "contradicts"),
                      "human_reviews": len(self.reviews), "reviews_agreeing": sum(v["agree"] for v in self.rstats.values()), "reviews_counted": sum(v["n"] for v in self.rstats.values())},
            "evidence_second_family": {"asked": len(two), "agree": sum(1 for n in two if n["second"].get("stance") == n.get("stance"))},
            "predictions": {"made": len(preds), "pending": sum(1 for p in preds if p.get("status") == "pending"), "graded": len(graded),
                            "due_ungraded": sum(1 for p in preds if p.get("status") == "pending" and str(p.get("due", "9")) <= datetime.now(timezone.utc).isoformat()),
                            "brier": round(sum((p["confidence"] - (p["status"] == "hit")) ** 2 for p in graded) / len(graded), 3) if graded else None},
            "values": cmp_,
        }
        return self._integ

    def integrity_section(self):
        I = self.integrity_stats()
        c, ev, ca, lk, pr, two = I["claims"], I["evidence"], I["cited_in_answers"], I["links"], I["predictions"], I["evidence_second_family"]
        P = lambda a, b: f"{100 * a / b:.0f}%" if b else "—"
        row = lambda d: ", ".join(f'{n} {self.INTEG_PHRASE[k]}' for k, n in sorted(d.items(), key=lambda kv: -kv[1])) or "none yet"
        vc = I["values"]
        vtxt = ""
        if vc.get("production"):
            pv, sq = vc.get("previous") or {}, vc.get("shadow_quality") or {}
            fmt = lambda d: f'ranks agree ρ = {d.get("spearman")}, {P(round((d.get("top_overlap") or 0) * 100), 100)} of the top tenth in common, {P(round(d.get("mattered", 0) * 100), 100)} would count as mattering'
            vtxt = (f'<p><b>Value weights, compared.</b> Of {vc["n"]} discoveries old enough to judge, {P(round(vc["production"]["mattered"] * 100), 100)} matter under the weights the engine uses. '
                    + (f'Under the weights before the last change: {fmt(pv)}. ' if pv else "")
                    + (f'Under a quality hypothesis that weighs checked claims first and caps anything with fewer than half its claims traced at {sq["gate"]["cap"]} (so novelty and uptake cannot make up for unchecked evidence): {fmt(sq)}; '
                       f'{sq["gated"]} were capped, and only {P(round(sq["verified_share"] * 100), 100)} have half their claims traced so far. ' if sq else "")
                    + 'Only the first is acted on; the others are measured so a change of weights is judged by what it does.</p>')
        return (f'<section id="integrity"><h2>Evidence integrity</h2><p>What the site says comes in two kinds: what a source reports, and what a model made of it. '
                f'Each key claim is traced to a sentence of the source, found there word for word or not; every discovery used as evidence carries a label for how far its claims are checked '
                f'(✓ traced, ◐ partly, ○ not traced yet, ⚠ quote not in source or retracted), and every answer says it is a model\'s synthesis and how many of the discoveries it cites are checked.</p>'
                f'<ul class="plain">'
                f'<li><b>Key claims:</b> {c["total"]:,}; {c["traced"]:,} traced word for word ({P(c["traced"], c["total"])}), {c["missing"]:,} with a quote not in the source, {c["none"]:,} with no single supporting sentence, {c["untraced"]:,} not traced yet. Of those traced, {P(c["traced"], c["total"] - c["untraced"])} were found.</li>'
                f'<li><b>Discoveries used as evidence:</b> {ev["discoveries"]}: {row(ev["by_label"])}. <b>Cited in answers:</b> {ca["discoveries"]}: {row(ca["by_label"])}. These are traced first.</li>'
                f'<li><b>Numbers:</b> {I["numbers"]["with_a_number_not_in_source"]} of {I["numbers"]["discoveries_with_numbers"]} discoveries with numbers have one not found in the source.</li>'
                f'<li><b>Links:</b> {lk["confirmed_by_two_families"]} confirmed by two model families ({lk["contradictions_confirmed"]} contradictions), {lk["not_confirmed"]} not confirmed and not counted. '
                f'Human reviews: {lk["human_reviews"]}' + (f', {lk["reviews_agreeing"]} of {lk["reviews_counted"]} bearing the engine out' if lk["reviews_counted"] else ": precision against a person is not measured until there are some (<a href=\"/review/\">review a few</a>)") + '.</li>'
                f'<li><b>Evidence judged again by a second family:</b> {two["asked"]}, agreeing on {two["agree"]}.</li>'
                f'<li><b>Predictions:</b> {pr["made"]} made, {pr["graded"]} graded' + (f', Brier score {pr["brier"]}' if pr["brier"] is not None else "") + (f', {pr["due_ungraded"]} due and waiting to be graded' if pr["due_ungraded"] else ", the rest not due yet" if pr["pending"] else "") + '.</li></ul>'
                f'{vtxt}<p class="small muted">The same numbers as data: <a href="/api/v1/integrity.json">integrity.json</a>.</p></section>')

    def tensions(self, it):
        """Confirmed links in tension with a discovery, either way round: [(other, link)]."""
        return [(self.items[l["id"]], l) for l in it.get("links", []) if l["relation"] == "contradicts" and l["id"] in self.items]

    def evidence_trail(self, it):
        """Each key claim with the passage of the source that supports it, whether that passage is really there, the
        number check, and then what pulls against the discovery: findings in tension, stated limits and notices."""
        against = self.WHERE.get((it.get("claim_support") or {}).get("against"), "the source")
        rows = ""
        for i, c in enumerate(it.get("key_claims") or []):
            state, x = self.trace_state(it, i)
            miss = self.claim_flags(it, "key_claims", i)
            flag = (f' <span class="cflag" title="Not found in the text the engine read">⚠ {E(", ".join(miss[:3]))} not in source text</span>' if miss else "")
            lab, key, _ = self.TRACE[state]
            if state == "traced":
                sec = x.get("section") or ""
                where = f'{against}{f", section “{E(sec)}”" if sec and sec != "abstract" else ""}'
                href = self.passage_url(it, x["quote"], sec)
                body = (f'<blockquote class="cquote">“{E(x["quote"])}”</blockquote><p class="xs muted"><span class="ok">✓</span> Found word for word in {where}.'
                        + (f' <a href="{E(href)}" rel="external nofollow noopener">Open at this passage ↗</a>' if href else "") + '</p>')
            elif state == "missing":
                body = (f'<p class="xs"><span class="cflag">⚠ The passage the model gave for this claim is not in {against} the engine read.</span> '
                        f'Treat the claim as unsupported until it is checked in the original.</p>'
                        f'<details class="xs muted"><summary>What the model quoted</summary><p>“{E(x["quote"])}”</p></details>')
            elif state == "none":
                body = (f'<p class="xs muted">No single sentence of {against} supports this on its own: it may rest on a figure, a table or several '
                        'passages together. Check it in the original.</p>')
            else:
                body = '<p class="xs muted">Not traced to the source yet: older discoveries are traced a few at a time.</p>'
            rows += f'<li class="claim" data-trace="{state}"><p class="ctext">{E(c)}{flag}</p>{body}</li>'
        if not rows:
            return ""
        lab, key, meaning = self.ev_class(it)
        a = self.auth(it) or {}
        status = ("published in a peer-reviewed venue" if a.get("status") == "published" else "a preprint, not yet peer reviewed" if a
                  else f'from {E(it.get("source", "the web"))}')
        head = (f'<p class="note">Where each claim comes from. The reading model copied, for each claim, the sentence of the source that supports it; the '
                f'engine then checked the sentence is in the source word for word. A quote that is not there is shown as such. '
                f'Source: {status} · evidence class <span class="evc {key}">{lab}</span> · read from {self.WHERE.get(it.get("read_depth"), "its summary")}.</p>')
        pull = ""
        ten = self.tensions(it)
        if ten:
            pull += "<p><b>Findings in tension</b> <span class=\"xs muted\">(confirmed links)</span></p><ul class=\"plain\">" + "".join(
                f'<li><a href="{self.url(o)}">{E(o["title"])}</a><p class="note">{E(l.get("note", ""))}</p></li>' for o, l in ten) + "</ul>"
        weak = [l for l in it.get("links_unconfirmed", []) if l["relation"] == "contradicts" and l["id"] in self.items]
        if weak:
            pull += f'<p class="xs muted">{len(weak)} more possible tension{"s" if len(weak) != 1 else ""} written by one model and not confirmed: see <a href="#connections">Connections</a>.</p>'
        if it.get("limitations"):
            pull += '<p><b>Stated limits</b></p><ul class="plain">' + "".join(f"<li>{E(x)}</li>" for x in it["limitations"]) + "</ul>"
        if a.get("retracted"):
            pull += '<p class="cflag">Retracted: not evidence for anything. See <a href="#standing">Publication &amp; standing</a>.</p>'
        elif (it.get("notices") or {}).get("items"):
            pull += '<p><b>Notices</b> <a href="#standing">corrections or updates in Crossref</a></p>'
        if not ten and not weak:
            pull += '<p class="xs muted">No confirmed finding in this library is in tension with it. That is the absence of a known challenge here, not a confirmation.</p>'
        return head + f'<ol class="claims">{rows}</ol><h3 class="h4">What pulls against it</h3>{pull}'

    def code_index(self):
        """Papers and their code, matched by arXiv id or DOI: a project's README pointing to a paper, or a paper's
        abstract or comment pointing to a github.com project. {("ax"|"doi"|"gh", key): [item ids]}"""
        if hasattr(self, "_code_ix"):
            return self._code_ix
        ix = defaultdict(list)
        for it in self.items.values():
            b = it.get("biblio") or {}
            if b.get("github"):
                ix[("gh", b["github"].lower())].append(it["id"])
            elif b.get("hf"):
                ix[("hf", b["hf"].lower())].append(it["id"])
            else:
                ax = b.get("arxiv_id") or (re.search(r"arxiv\.org/abs/([^?#\s/]+?)(?:v\d+)?$", it.get("url") or "") or [None, None])[1]
                if ax:
                    ix[("ax", ax)].append(it["id"])
                if b.get("doi"):
                    ix[("doi", str(b["doi"]).lower())].append(it["id"])
        self._code_ix = ix
        return ix

    CODE_RE = re.compile(r"github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100})")
    HF_RE = re.compile(r"huggingface\.co/(datasets/)?((?!spaces/|docs/|blog/|papers/)[A-Za-z0-9][\w.-]{0,95}/[A-Za-z0-9][\w.-]{0,95})")

    def code_paper_bits(self, it):
        """'Paper:' links on a project's page and 'Code:' links on a paper's page, to the library copy when there is one."""
        ix, b, out = self.code_index(), it.get("biblio") or {}, []
        link = lambda iid: f'<a href="{self.url(self.items[iid])}">{E(clip(self.items[iid]["title"], 60))}</a>'
        if b.get("github") or b.get("hf"):
            refs = b.get("papers") or {}
            got = [link(i) for k in refs.get("arxiv", []) for i in ix.get(("ax", k), [])[:1]]
            got += [link(i) for k in refs.get("doi", []) for i in ix.get(("doi", k.lower()), [])[:1]]
            got += [f'<a href="https://arxiv.org/abs/{E(k)}" rel="external nofollow noopener">arXiv:{E(k)}</a>' for k in refs.get("arxiv", []) if not ix.get(("ax", k))]
            got += [f'<a href="https://doi.org/{E(quote(k, safe="/:;()._-"))}" rel="external nofollow noopener">DOI {E(k)}</a>' for k in refs.get("doi", []) if not ix.get(("doi", k.lower()))]
            if got:
                out.append(f'<span>Paper: {", ".join(dict.fromkeys(got[:3]))}</span>')
        else:
            text = f'{it.get("abstract") or ""} {b.get("comment") or ""}'
            repos = list(dict.fromkeys(m.rstrip(".").removesuffix(".git") for m in self.CODE_RE.findall(text)))[:3]
            got = [link(ix[("gh", r.lower())][0]) if ix.get(("gh", r.lower())) else
                   f'<a href="https://github.com/{E(r)}" rel="external nofollow noopener">{E(r)} ↗</a>' for r in repos]
            for ds, r in list(dict.fromkeys((d, r.rstrip(".")) for d, r in self.HF_RE.findall(text)))[:3]:
                got.append(link(ix[("hf", r.lower())][0]) if ix.get(("hf", r.lower())) else
                           f'<a href="https://huggingface.co/{"datasets/" if ds else ""}{E(r)}" rel="external nofollow noopener">{E(r)} ↗</a>')
            if got:
                out.append(f'<span>Code: {", ".join(got)}</span>')
        return out

    def provenance_card(self, it):
        """The first-class provenance block at the top of a discovery: where it comes from, who made it, how far the
        evidence goes, whether the machine-written numbers match the source, and what agrees or disagrees with it."""
        b, a = it.get("biblio") or {}, self.auth(it) or {}
        lab, key, meaning = self.ev_class(it)
        ev = it.get("evidence") or {}
        rows = [("Evidence class", f'<span class="evc {key}">{lab}</span> <span class="muted">{E(meaning)}</span>')]
        src = safe_url(a.get("published_doi")) or (f"https://doi.org/{b['doi']}" if b.get("doi") else "") or safe_url(it.get("url"))
        venue = (f'Published in {E(clip(a.get("venue") or "a journal", 60))}' if a.get("status") == "published"
                 else "Preprint, not yet peer reviewed" if a else
                 f'Software project on GitHub ({E(b["github"])}), not peer reviewed' if b.get("github") else
                 f'{"Dataset" if b.get("hf_kind") == "dataset" else "Model"} on Hugging Face ({E(b["hf"])}), not peer reviewed' if b.get("hf") else E(it.get("source", "")))
        pd = parse_date(it.get("published") or "")
        when = f" · {tm(pd.isoformat())}" if pd else (f' · {a["year"]}' if a.get("year") else "")
        rows.append(("Primary source", (f'<a href="{E(src)}" rel="external nofollow noopener">{venue}</a>' if src else venue) + when))
        au = b.get("authors") or []
        inst = a.get("institutions") or []
        if au or inst:
            who = (self.people.short(it) or E(", ".join(au[:3]) + (" et al." if len(au) > 3 else ""))) if au or self.people.by_item.get(it["id"]) else ""
            if inst:
                who += f'{" · " if who else ""}<span class="muted">{E("; ".join(inst[:2]))}{f" and {len(inst) - 2} more" if len(inst) > 2 else ""}</span>'
            rows.append(("Made by" if b.get("github") or b.get("hf") else "Authors", who))
        where = self.world.facts(it) if hasattr(self, "world") else ""
        if where:
            rows.append(("Where", where))
        conf = (f'{self.ev_badge(it)}' if ev.get("strength") else "—")
        lim = len(it.get("limitations") or [])
        depth = it.get("read_depth")
        conf += (f' <span class="muted">· {lim} stated limitation{"s" if lim != 1 else ""}' if lim else ' <span class="muted">') + \
                (f' · read from the {E(depth)}</span>' if depth else "</span>")
        rows.append(("Confidence", conf))
        rows.append(("Numbers checked", self.claim_line(it)))
        if it.get("key_claims"):
            rows.append(("Claims traced", self.trace_summary(it)))
        # Each link is stored on both discoveries (one end marked "back"), so a discovery's own list has every pair once.
        rel = Counter(l["relation"] for l in it.get("links", []) if l["id"] in self.items)
        agree = rel["supports"] + rel["extends"]
        tension = rel["contradicts"]
        if agree or tension:
            rows.append(("Other findings", f'{agree} agree{"s" if agree == 1 else ""} or build on it · '
                                           f'{f"<b>{tension} in tension</b>" if tension else "none in tension"} · <a href="#connections">see connections</a>'))
        n = it.get("notices") or {}
        if n.get("checked"):
            k = len(n.get("items") or [])
            rows.append(("Corrections", f'<a href="#standing">{k} notice{"s" if k != 1 else ""} in Crossref</a>' if k else
                         f'<span class="muted">None in Crossref (checked {nice_date(n["checked"])})</span>'))
        return (f'<div class="provcard" id="at-a-glance"><div class="kicker">Provenance at a glance</div><dl class="facts">'
                + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in rows)
                + '</dl><p class="note">Machine-written from public sources — check the originals.</p></div>')

    def replication_panel(self, it):
        project = project_signals(it)
        experiments = self.experiments.get(it["id"], [])
        challenges = [q for q in self.questions if q.get("adversarial") == it["id"]]
        if not (project or experiments or challenges or it.get("key_claims")):
            return ""
        out = '<p class="note">Availability and study plans are not independent replication. Results below, if any, are operator-reported, not verified by Discover.</p>'
        if project:
            facts = [("Source", project["host"]), ("License reported", project["license"] or "unknown"),
                     ("Readme/card read", "yes" if project["documentation"] else "not confirmed"),
                     ("Paper references", str(project["paper_references"])),
                     ("Revision", project["revision"] or "not recorded"),
                     ("Revision provenance", project["revision_kind"] or "unknown"),
                     ("Last update reported", project["last_updated"] or "unknown")]
            if project["access"]:
                facts.append(("Access", project["access"]))
            if project["open_issues"] is not None:
                facts.append(("Open issues / pull requests (host count)", str(project["open_issues"])))
            out += '<dl class="facts">' + "".join(f'<dt>{E(k)}</dt><dd>{E(str(v))}</dd>' for k, v in facts) + '</dl>'
        for exp in sorted(experiments, key=lambda x: (x.get("created", ""), x["id"])):
            spec = exp.get("plan") or {}
            out += f'<h3>{E(exp["id"])} · {E(exp.get("status", "planned").replace("_", " "))}</h3><dl class="facts">'
            out += "".join(f'<dt>{E(k.title())}</dt><dd>{E(str(v))}</dd>' for k, v in spec.items())
            out += '</dl>'
            for result in exp.get("results") or []:
                url = safe_url(result.get("artifact"))
                artifact = f'<a href="{E(url)}" rel="external nofollow noopener">Evidence artifact ↗</a>' if url else ""
                out += f'<p><b>{E(result["outcome"].replace("_", " "))}</b> · {E(result["at"])}<br>{E(result["observed"])}<br>{E(result["notes"])} {artifact}</p>'
        if not experiments:
            out += '<p>No replication experiment has been registered for this discovery.</p>'
        if challenges:
            out += '<h3>Adversarial search</h3><ul>' + "".join(
                f'<li><a href="/questions/#{E(q["id"])}">{E(q["text"])}</a> · {E(q["status"])}</li>' for q in challenges) + '</ul>'
        return out

    def item_page(self, it):
        b = it.get("biblio") or {}
        ev = it.get("evidence") or {}
        au = b.get("authors") or []
        def conn_rows(ls):
            out = ""
            # A fixed order by kind of link, then title: similarity proposed the pair and does not rank the link.
            for l in sorted(ls, key=lambda l: (list(RELATIONS).index(l["relation"]) if l["relation"] in RELATIONS else 99,
                                              (self.items.get(l["id"]) or {}).get("title", ""))):
                o = self.items.get(l["id"])
                if o:
                    sc = l.get("score")
                    terms = lambda x: set(x.get("concepts") or []) | set(x.get("techniques") or [])
                    shared = sorted(terms(it) & terms(o))
                    via = (f'<p class="xs muted">Proposed because both name {E(", ".join(shared[:3]))}, terms few discoveries share.</p>'
                           if l.get("via") in ("concept", "words-concept") and shared else "")
                    out += (f'<li>{self.rel_mark(l["relation"])}<div><a href="{self.url(o)}">{E(o["title"])}</a> {self.chip(o["topic"])}'
                            f'<p class="note">{E(l["note"])}</p>{self.second_line(l)}{via}</div>'
                            + (f'<span class="xs muted nowrap" title="How alike the two summaries read. It only chose this pair to be asked about; it is not a measure of the link.">'
                               f'similarity {sc:.2f}</span>' if sc is not None else "") + '</li>')
            return out
        conns, unconf = conn_rows(it.get("links", [])), conn_rows(it.get("links_unconfirmed", []))
        linked = {l["id"] for l in it.get("links", [])}
        nb = [(self.items[i], s) for i, s in (self.A.get("neighbours") or {}).get(it["id"], []) if i in self.items]
        nbrows = "".join(f'<tr data-topic="{E(o["topic"])}"><td><a class="t" href="{self.url(o)}">{E(o["title"])}</a></td><td>{self.chip(o["topic"])}</td>'
                         f'<td class="n" data-v="{s}"><span class="simbar"><i style="width:{max(0, s) * 100:.0f}%"></i></span>{s:.3f}</td>'
                         f'<td>{"linked" if o["id"] in linked else ""}</td></tr>' for o, s in nb)
        li = lambda xs: "".join(f"<li>{E(x)}</li>" for x in xs)
        tags = lambda xs, pre: " ".join(f'<a class="tag" href="/{pre}/{slug(c)}/">{E(c)}</a>' if pre else f'<span class="tag">{E(c)}</span>' for c in xs)
        chasing = "".join(f'<li><a href="/questions/#{qid}">{E(self.qmap[qid]["text"])}</a></li>' for qid in it.get("answers", []) if qid in self.qmap)
        via = it.get("found_via") or {}
        who = self.people.P.get(via.get("person") or "") if getattr(self, "people", None) else None
        if who:
            via_txt = (f'following the {"maker" if who.get("handle") else "researcher"} <a href="{who["url"]}">{E(who["name"])}</a>, '
                       f'whose earlier {"projects" if who.get("handle") else "work"} here proved valuable')
        elif via.get("question") in self.qmap:
            via_txt = f'chasing the question <a href="/questions/#{via["question"]}">{E(self.qmap[via["question"]]["text"])}</a>'
        elif (via.get("query") or "").startswith("http"):
            via_txt = f'watching the feed <code>{E(via["query"])}</code>'
        elif via.get("query"):
            via_txt = f'searching “{E(via["query"])}”'
        else:
            via_txt = "—"
        cl = self.cmap.get(self.item_cluster.get(it["id"], ""))
        val = self.values.get(it["id"])
        val = val.get("value") if isinstance(val, dict) else val
        g = self.graph
        pr_rank = ""
        if g.get("pagerank", {}).get(it["id"]):
            order = sorted(g["pagerank"], key=lambda k: -g["pagerank"][k])
            pr_rank = f"#{order.index(it['id']) + 1} of {len(self.items)}"
        cites = self.citations(it)
        cite_json = jdump(cites)
        biblio_bits = []
        if b.get("arxiv_id"):
            biblio_bits.append(f'<span>arXiv:<a href="https://arxiv.org/abs/{E(b["arxiv_id"])}" rel="external nofollow noopener">{E(b["arxiv_id"])}</a></span>')
        if b.get("primary_category") or b.get("categories"):
            biblio_bits.append(f'<span>{E(", ".join(b.get("categories") or [b.get("primary_category")]))}</span>')
        if it.get("published"):
            pd = parse_date(it["published"])
            biblio_bits.append(f'<span>{"created" if b.get("github") or b.get("hf") else "published"} {tm(pd.isoformat()) if pd else E(it["published"])}</span>')
        if b.get("doi"):
            biblio_bits.append(f'<span>DOI <a href="https://doi.org/{E(quote(str(b["doi"]), safe="/:;()._-"))}" rel="external nofollow noopener">{E(b["doi"])}</a></span>')
        if b.get("journal_ref"):
            biblio_bits.append(f'<span>{E(b["journal_ref"])}</span>')
        if b.get("points") is not None:
            biblio_bits.append(f'<span>{b["points"]} points · {b.get("comments", 0)} comments on HN</span>')
        if b.get("github"):
            biblio_bits.append(f'<span>{b.get("stars", 0):,} stars{" · " + E(b["language"]) if b.get("language") else ""}'
                               f'{" · licence " + E(b["license"]) if b.get("license") else ""} · last updated {E(b.get("pushed") or "?")}</span>')
        if b.get("hf"):
            biblio_bits.append(f'<span>{"dataset" if b.get("hf_kind") == "dataset" else E((b.get("pipeline") or "model").replace("-", " "))} on Hugging Face · '
                               f'{b.get("likes", 0):,} likes · {b.get("downloads", 0):,} downloads last month{" · " + E(b["library"]) if b.get("library") else ""}'
                               f'{" · licence " + E(b["license"]) if b.get("license") else ""} · last updated {E(b.get("pushed") or "?")}</span>')
        biblio_bits += self.code_paper_bits(it)
        pdf = f'<a class="btn ghost" href="{E(safe_url(b["pdf"]))}" rel="external nofollow noopener">PDF ↗</a>' if safe_url(b.get("pdf")) else ""
        disc = f'<a class="btn ghost" href="{E(safe_url(it["discussion"]))}" rel="external nofollow noopener">Discussion ↗</a>' if safe_url(it.get("discussion")) else ""
        sec = []  # (anchor, title, html)
        if it.get("eli5"):
            sec.append(("plain", "In plain words", f'<div class="callout eli5"><p>{E(it["eli5"])}</p></div>'))
        if it.get("why_it_matters"):
            sec.append(("why", "Why it matters", f'<div class="prose"><p>{E(it["why_it_matters"])}</p></div>'))
        if it.get("research_question") or it.get("method"):
            rq = f'<p><b>Question.</b> {E(it["research_question"])}</p>' if it.get("research_question") else ""
            me = f'<p><b>Method.</b> {E(it["method"])}</p>' if it.get("method") else ""
            sec.append(("design", "Question & method", f'<div class="prose">{rq}{me}</div>'))
        if it.get("findings"):
            sec.append(("findings", "Findings", f'<ol class="findings">{self.flag_li(it, "findings", it["findings"])}</ol>'))
        if ev.get("strength") or it.get("limitations"):
            rub = STRENGTH_HELP.get(ev.get("strength"), "")
            h = f'<p>{self.ev_badge(it)} {self.nov_badge(it)}</p>'
            if ev.get("rationale"):
                h += f'<p class="prose"><b>Evidence.</b> {E(ev["rationale"])} <span class="muted">{E(rub)}</span></p>'
            if it.get("novelty_rationale"):
                h += f'<p class="prose"><b>Novelty.</b> {E(it["novelty_rationale"])}</p>'
            if it.get("limitations"):
                h += f'<p class="note">{len(it["limitations"])} stated limit{"s" if len(it["limitations"]) != 1 else ""}: under <a href="#claims">What pulls against it</a>.</p>'
            sec.append(("appraisal", "Appraisal", h))
        stand = self.standing(it) + self.notices_html(it)
        if stand:
            sec.append(("standing", "Publication & standing", stand))
        cited = self.cited_html(it)
        if cited:
            sec.append(("cited", "How later work cites it", cited))
        if it.get("key_claims"):
            sec.append(("claims", "Evidence trail", self.evidence_trail(it) + f'<p class="note">Numbers checked: {self.claim_line(it)}.</p>'))
        replication = self.replication_panel(it)
        if replication:
            sec.append(("replication", "Replication & project readiness", replication))
        suggestions = [(self.items[oid], _) for oid, _ in self.retrieval_suggestions.get(it["id"], []) if oid in self.items]
        if it.get("vec_wait") and suggestions:
            sec.append(("fallback-retrieval", "Related reading (offline retrieval)",
                        '<p class="note">Lexical matches from a separate local index while semantic embeddings are pending. These are places to look, not research connections.</p><ul>' +
                        "".join(f'<li><a href="{self.url(o)}">{E(o["title"])}</a></li>' for o, _ in suggestions) + '</ul>'))
        # The source's own words (its title, the authors' note on the paper, its abstract) fold together, out of the way of the headline.
        own_t = it.get("original_title") if it.get("original_title") and it["original_title"].strip().lower() != it["title"].strip().lower() else ""
        if it.get("abstract") or own_t or b.get("comment"):
            what = [w for w, on in (("title", own_t), ("authors' note", b.get("comment")), ("abstract", it.get("abstract"))) if on]
            sec.append(("abstract", "From the source", f'<details><summary class="small muted">The source\'s own {", ".join(what[:-1]) + " and " + what[-1] if len(what) > 1 else what[0]}</summary>'
                        + (f'<p class="small"><b>Original title:</b> {E(own_t)}</p>' if own_t else "")
                        + (f'<p class="small"><b>Authors\' note:</b> {E(b["comment"])}</p>' if b.get("comment") else "")
                        + (f'<p class="abstract">{E(it["abstract"])}</p>' if it.get("abstract") else "") + '</details>'))
        cons = self.constellation(it)
        if cons:
            sec.append(("constellation", "Constellation", f'<div class="figure">{cons}</div><p class="note">Line colour = relation family (blue agreement, orange tension, teal cross-field, grey context); dashes and dots separate members of a family. Gold diamonds are questions this feeds; outlined squares are concepts.</p>'))
        if conns or unconf:
            sec.append(("connections", "Connections",
                        (f'<p class="note">Specific relationships between this and other discoveries, each found independently: one model family wrote it, '
                         f'and a model of another family, shown the pair blind, found a link of the same kind (or a person reviewing it blind did). '
                         f'{self.trust_line()}</p><ul class="conns">{conns}</ul>' if conns else "")
                        + (f'<details class="unconf"><summary class="small">Not counted ({len(it.get("links_unconfirmed", []))}): written by one model, '
                           f'not confirmed by a second</summary><p class="note">Kept for the record, not drawn on the map or counted anywhere.</p>'
                           f'<ul class="conns">{unconf}</ul></details>' if unconf else "")))
        if nbrows:
            sec.append(("neighbours", "Semantic neighbours", f'<p class="note">The closest discoveries by meaning (cosine similarity of text embeddings), whether or not a relationship was written down.</p>'
                                                            f'<div class="tw" tabindex="0"><table class="sortable"><thead><tr><th data-sort="text">Discovery</th><th>Topic</th><th class="n" data-sort="num">Similarity</th><th></th></tr></thead><tbody>{nbrows}</tbody></table></div>'))
        acr = [(self.items[o], sc) for o, sc in ((self.A.get("across") or {}).get("items") or {}).get(it["id"], []) if o in self.items]
        if acr:
            rows_ = "".join(f'<li class="bpair"><div><a href="{self.url(o)}">{E(o["title"])}</a> {self.chip(o["topic"])}'
                            f'<p class="small muted">{E(clip(o.get("summary", ""), 150))}</p></div><div class="bmid"><span class="xs muted nowrap" title="Cosine similarity of the two embeddings">'
                            f'<span class="simbar"><i style="width:{max(0, min(1, sc)) * 100:.0f}%"></i></span>{sc:.2f}</span>'
                            f'<a class="small" href="{self.pair_url(it["topic"], o["topic"])}">the bridge →</a></div></li>' for o, sc in acr)
            sec.append(("across", "Across the map", f'<p class="note">The closest discovery in each other territory, by meaning. A place to look for a connection, not a claim that one exists.</p><ul class="plain bpairs across">{rows_}</ul>'))
        if it.get("questions"):
            sec.append(("raises", "Open questions it raises", f'<ul class="plain">{li(it["questions"])}</ul>'))
        if chasing:
            sec.append(("evidence-for", "Evidence for", f'<ul class="plain">{chasing}</ul>'))
        tagbits = ""
        if it.get("concepts"):
            tagbits += f'<p><span class="small muted">Concepts</span><br>{tags(it["concepts"], "concepts")}</p>'
        if it.get("techniques"):
            tagbits += f'<p><span class="small muted">Techniques</span><br>{tags(it["techniques"], "")}</p>'
        if it.get("fields"):
            tagbits += f'<p><span class="small muted">Fields</span><br>{tags(it["fields"], "")}</p>'
        if tagbits:
            sec.append(("tags", "Concepts & fields", f'<div class="tags">{tagbits}</div>'))
        if via.get("service"):
            via_txt += f' <span class="muted">via {E(via["service"])}</span>'
        prov = [("Found by", via_txt), ("Source", E(it["source"])), ("Added", tm(it["added"], "datetime"))]
        if it.get("triage_score") is not None:
            cur = it.get("currency")
            cur_txt = f' <span class="muted">· {cur:+.1f} for how current it is</span>' if cur else ""
            prov.append(("Triage score", f'{it["triage_score"]:.0f}/10{cur_txt}{" · " + E(it["triage_reason"]) if it.get("triage_reason") else ""}'))
        if it.get("taste_p") is not None:
            prov.append(("Learned-taste score", f'{it["taste_p"]:.2f}'))
        if it.get("novelty") is not None:
            prov.append(("Distance from corpus", f'{it["novelty"]:.3f} <span class="muted">(1 − similarity to nearest earlier item)</span>'))
        if val is not None:
            prov.append(("Value so far", f'{val:.2f} <span class="muted">(links, bridges, evidence, answers, novelty)</span>'))
        if it.get("understand_model"):
            prov.append(("Written by", f'<code>{E(it["understand_model"])}</code>'))
        if it.get("embed_model"):
            prov.append(("Embedded with", f'<code>{E(it["embed_model"])}</code>'))
        if it.get("deepened"):
            prov.append(("Re-read", tm(it["deepened"])))
        if it.get("refiled"):
            tname = lambda t: (self.tmap.get(t) or {}).get("name") or self.former.get(t) or t
            why = lambda r: f' <span class="muted">— {E(r["why"])}</span>' if r.get("why") else ""
            prov.append(("Re-filed", "; ".join(f'from {E(tname(r.get("from")))} to {E(tname(r.get("to")))} on {tm(r["date"]) if r.get("date") else "—"}{why(r)}'
                                                for r in it["refiled"])))
        prov.append(("Record", f'<a href="/api/v1/discoveries/{it["id"]}.json">API</a> · <a href="/data/items/{it["id"]}.json">raw JSON</a> · schema v{it.get("schema", 1)}'))
        sec.append(("provenance", "Provenance", '<dl class="facts">' + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in prov) + "</dl>"))

        toc = "".join(f'<a href="#{a}">{E(t)}</a>' for a, t, _ in sec)
        body_secs = "".join(f'<section id="{a}"><h2>{E(t)}</h2>{h}</section>' for a, t, h in sec)
        facts = [("Topic", self.chip(it["topic"])), ("Evidence", self.ev_badge(it) or "—"), ("Novelty", self.nov_badge(it) or "—"),
                 ("Kind", E(it.get("kind", ""))), ("Links", str(len(it.get("links", []))))]
        a = self.auth(it)
        if a:
            facts.insert(1, ("Status", self.status_badge(it, True)))
            facts.insert(2, ("Citations", f'{a.get("cited_by", 0):,}' + (f' <span class="muted">· {E(self.pct_text(a))}</span>' if self.pct_text(a) else "")))
        if cl:
            facts.append(("Theme", f'<a href="/clusters/{cl["id"]}/">{E(cl["label"])}</a>'))
        if pr_rank:
            facts.append(("Centrality", f'{pr_rank} <span class="muted">PageRank</span>'))
        aside = (f'<div class="panel pad"><dl class="facts">{"".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in facts)}</dl></div>'
                 f'<nav class="panel pad toc" aria-label="On this page"><div class="kicker">On this page</div>{toc}</nav>')
        byline = self.people.byline(it) or (f'<p class="byline">{E(", ".join(au[:8]) + (f" and {len(au) - 8} more" if len(au) > 8 else ""))}</p>' if au else "")
        body = f"""<div class="split"><article class="dossier keep" data-id="{it['id']}" data-topic="{E(it['topic'])}">
<div class="crumbs"><a href="/library/">Library</a> / <a href="/topics/{E(it['topic'])}/">{E(self.tmap.get(it['topic'], {}).get('name', it['topic']))}</a></div>
<h1>{E(it['title'])}</h1>
{'<div class="callout warn" role="alert"><b>Retracted.</b> OpenAlex flags this paper as retracted. See <a href="#standing">Publication &amp; standing</a>.</div>' if (self.auth(it) or {}).get("retracted") else ''}
{byline}<div class="biblio">{"".join(biblio_bits)}</div>
<p class="actions">{f'<a class="btn" href="{E(safe_url(it["url"]))}" rel="external nofollow noopener">Read the source ↗</a>' if safe_url(it["url"]) else ''}{pdf}{disc}
<button class="btn ghost" data-cite-open>Cite</button><button class="btn ghost star" data-id="{it['id']}" aria-pressed="false" style="font-size:.86rem">☆</button>
<a class="btn ghost" href="/?focus={it['id']}">View in map</a></p>
<p class="summary">{E(it['summary'])}{self.flag_li(it, "summary", [""]).replace("<li>", " ").replace("</li>", "") if self.claim_flags(it, "summary", 0) else ""}</p>
{self.provenance_card(it)}
{body_secs}
</article><aside>{aside}</aside></div>
<script type="application/json" id="cite-data">{cite_json}</script>"""
        card = self.og_cards.get(it["id"])
        self.page(f"d/{it['slug']}/index.html", it["title"], body, desc=it["summary"][:200], active="/library/", image=card,
                  image_alt=f"{it['title']}: a discovery on Discover",
                  head=f'<script type="application/ld+json">{jdump(openkg.item_jsonld(self, it))}</script>',
                  scripts='<script src="/assets/trail.js" defer></script>')

    # ── library ────────────────────────────────────────────────
    def lib_row(self, it):
        b = it.get("biblio") or {}
        val = self.values.get(it["id"])
        val = val.get("value") if isinstance(val, dict) else val
        cl = self.item_cluster.get(it["id"])
        pd = parse_date(it.get("published"))
        return {
            "id": it["id"], "t": it["title"], "u": self.url(it), "tp": it["topic"], "src": it["source"],
            "au": (b.get("authors") or [])[:6], "nau": len(b.get("authors") or []), "pub": pd.isoformat() if pd else "", "add": it["added"],
            "ev": (it.get("evidence") or {}).get("strength") or "", "et": (it.get("evidence") or {}).get("type") or "",
            "nov": it.get("novelty_level") or "", "k": it.get("kind", ""), "l": len(it.get("links", [])),
            "v": round(val, 3) if isinstance(val, (int, float)) else None, "d": it.get("novelty"),
            "cl": cl, "s": clip(it["summary"], 260), "c": it.get("concepts", [])[:6], "f": it.get("fields", []),
            "ax": b.get("arxiv_id"), "doi": b.get("doi"), "pr": (self.graph.get("pagerank") or {}).get(it["id"]),
            **self.lib_auth(it),
        }

    def lib_auth(self, it):
        """Compact authority fields for the Library's slicers (absent when OpenAlex has no record)."""
        a = self.auth(it)
        if not a:
            return {"st": ""}
        pc = a.get("percentile")
        return {
            "st": "retracted" if a.get("retracted") else (a.get("status") or "preprint"),
            "cit": a.get("cited_by") or 0, "fw": a.get("fwci"), "pc": round(pc * 100, 1) if isinstance(pc, (int, float)) else None,
            "ven": a.get("venue") or "", "vt": a.get("venue_type") or "", "yr": a.get("year"), "oa": a.get("oa_status") or "",
            "ins": (a.get("institutions") or [])[:6], "fld": a.get("field") or "", 
            "oal": a.get("openalex") or "",
        }

    def library(self):
        rows = [self.lib_row(it) for it in self.by_date]
        self.write("library.json", jdump({
            "topics": [{"id": t["id"], "name": t["name"], "g": i} for i, t in enumerate(self.topics)],
            "clusters": {c["id"]: c["label"] for c in self.clusters}, "rows": rows}))
        noscript = "".join(f'<li><a href="{r["u"]}">{E(r["t"])}</a></li>' for r in rows[:200])
        body = f"""<div class="pagehead"><div class="kicker">Library</div><h1>Every discovery</h1>
<p class="lede">The full corpus as a research table. Slice it by topic, evidence, publication status, citations, impact, venue, year, open access or institution; drag across a histogram to filter by a range. Sort, and export to CSV or BibTeX. Your filters stay in the address bar, so you can share or bookmark a view.</p></div>
{self.stats_line()}
<div id="lib" data-managed></div>
<noscript><ul>{noscript}</ul></noscript>"""
        self.page("library/index.html", "Library", body, active="/library/",
                  head='<script src="/assets/charts.js" defer></script>', scripts='<script src="/assets/library.js" defer></script>')

    # ── topics, concepts, clusters ─────────────────────────────
    # ── topic maturity and relationships ──────────────────────
    MATURITY = [("seed", "Not started", "The engine has not filed anything here yet."),
                ("frontier", "Frontier", "Early days: the engine has only begun filing here, so few discoveries is expected, not a gap."),
                ("sparse", "Sparse", "Searched for a while, but few papers have passed the bar."),
                ("growing", "Growing", "Filling in: enough discoveries to see themes, few ties to other topics yet."),
                ("established", "Established", "A body of work with its own themes, questions and ties to other topics.")]

    def maturity(self, tid):
        """How far the engine has got in one topic, so an empty frontier reads as new, not neglected."""
        its = [it for it in self.items.values() if it["topic"] == tid]
        n = len(its)
        cross = sum(1 for it in its for l in it.get("links", []) if l["id"] in self.items and self.items[l["id"]]["topic"] != tid)
        qs = sum(1 for q in self.questions if q.get("status") == "open" and (q.get("topic") == tid or any(
            self.items.get(e, {}).get("topic") == tid for e in q.get("evidence", []))))
        first = min((it["date"] for it in its), default=None)
        fd = parse_date(first) if first else None
        days = (datetime.now(timezone.utc).date() - (fd.date() if isinstance(fd, datetime) else fd)).days if fd else 0
        if n == 0:
            key = "seed"
        elif n < 5:
            key = "frontier" if days < 21 else "sparse"
        elif n < 15 or not cross:
            key = "growing"
        else:
            key = "established"
        k = [m[0] for m in self.MATURITY].index(key)
        _, label, meaning = self.MATURITY[k]
        W = sum(t.get("weight", 1) for t in self.topics) or 1
        share = next((t.get("weight", 1) for t in self.topics if t["id"] == tid), 1) / W
        lib = n / max(1, len(self.items))
        return {"key": key, "label": label, "meaning": meaning, "step": min(k, 4) if key != "sparse" else 1, "n": n, "cross": cross,
                "questions": qs, "first": first, "days": days, "share": share, "lib": lib, "catching_up": share - lib >= 0.05}

    def maturity_html(self, m, long=False):
        steps = ["frontier", "growing", "established"]
        at = {"seed": 0, "frontier": 1, "sparse": 1, "growing": 2, "established": 3}[m["key"]]
        meter = "".join(f'<i class="{"on" if j < at else ""}"></i>' for j in range(3))
        since = f' First discovery {tm(m["first"])}.' if m.get("first") else ""
        extra = (f'<p class="note">{E(m["meaning"])}{since}'
                 + (f' The engine gives it extra reading slots while it catches up ({m["share"]:.0%} of the search effort, {m["lib"]:.0%} of the library).' if m["catching_up"] else "")
                 + "</p>") if long else ""
        return (f'<span class="mat {m["key"]}" title="{E(m["meaning"])}"><span class="mbar">{meter}</span>{E(m["label"])}</span>{extra}')

    def topic_relations(self):
        """Topic-to-topic ties: written links between their discoveries and concepts they share."""
        tids = [t["id"] for t in self.topics]
        pairs = defaultdict(lambda: {"links": [], "concepts": []})
        for it in self.items.values():
            for l in it.get("links", []):
                o = self.items.get(l["id"])
                if not o or l.get("back") or o["topic"] == it["topic"]:
                    continue
                a, b = sorted((it["topic"], o["topic"]), key=tids.index) if it["topic"] in tids and o["topic"] in tids else (None, None)
                if a:
                    pairs[(a, b)]["links"].append({"a": it["title"], "au": self.url(it), "b": o["title"], "bu": self.url(o),
                                                   "rel": RELATIONS.get(l["relation"], RELATIONS["context"])[0]})
        for c, its in self.concepts.items():
            per = Counter(it["topic"] for it in its if it["topic"] in tids)
            ts = sorted(per, key=tids.index)
            for i, a in enumerate(ts):
                for b in ts[i + 1:]:
                    pairs[(a, b)]["concepts"].append([c, min(per[a], per[b]), f"/concepts/{slug(c)}/"])
        edges = []
        for (a, b), v in pairs.items():
            v["concepts"].sort(key=lambda x: (-x[1], x[0]))
            w = 3 * len(v["links"]) + len(v["concepts"])
            if w:
                edges.append({"a": a, "b": b, "w": w, "url": self.pair_url(a, b), "nl": len(v["links"]), "nc": len(v["concepts"]),
                              "links": v["links"][:6], "concepts": v["concepts"][:10]})
        edges.sort(key=lambda e: -e["w"])
        return edges

    def topic_graph(self, mats):
        """An SVG of the topics as a ring, joined by their ties. Positions are fixed (a ring ordered so strongly tied
        topics sit side by side), so the picture is the same on every visit and readable without motion."""
        edges = self.topic_relations()
        tids = [t["id"] for t in self.topics]
        wt = defaultdict(int)
        for e in edges:
            wt[(e["a"], e["b"])] = wt[(e["b"], e["a"])] = e["w"]
        order = [max(tids, key=lambda t: mats[t]["n"])]
        while len(order) < len(tids):
            last = order[-1]
            order.append(max((t for t in tids if t not in order), key=lambda t: (wt[(last, t)], mats[t]["n"])))
        W, H, R = 1200, 600, 235
        cx, cy = W / 2, H / 2
        pos = {}
        for i, t in enumerate(order):
            ang = -math.pi / 2 + 2 * math.pi * i / len(order)
            pos[t] = (cx + R * 1.42 * math.cos(ang), cy + R * math.sin(ang), math.cos(ang))
        mx = max((e["w"] for e in edges), default=1)
        svg = [f'<svg viewBox="0 0 {W} {H}" class="tg" role="group" aria-label="Topics joined by shared concepts and written links">']
        for i, e in enumerate(edges):
            (x1, y1, _), (x2, y2, _) = pos[e["a"]], pos[e["b"]]
            mx_, my_ = (x1 + x2) / 2, (y1 + y2) / 2
            qx, qy = mx_ + (cx - mx_) * 0.35, my_ + (cy - my_) * 0.35  # bow toward the centre so lines don't stack on the ring
            sw = 1.2 + 7 * (e["w"] / mx) ** 0.7
            svg.append(f'<path class="te{" lk" if e["nl"] else ""}" data-e="{i}" d="M{x1:.1f},{y1:.1f} Q{qx:.1f},{qy:.1f} {x2:.1f},{y2:.1f}" style="stroke-width:{sw:.1f}px"><title>{E(self.tmap[e["a"]]["name"])} ↔ {E(self.tmap[e["b"]]["name"])}: {e["nc"]} shared concepts, {e["nl"]} written links</title></path>')
            svg.append(f'<path class="hit" data-e="{i}" d="M{x1:.1f},{y1:.1f} Q{qx:.1f},{qy:.1f} {x2:.1f},{y2:.1f}"/>')
        for t in order:
            x, y, c = pos[t]
            m = mats[t]
            r = 9 + 3.2 * math.sqrt(m["n"])
            anchor, lx = ("start", x + r + 8) if c > 0.2 else ("end", x - r - 8) if c < -0.2 else ("middle", x)
            ly = y + 4 if anchor != "middle" else (y - r - 10 if y < cy else y + r + 20)
            svg.append(f'<g class="tn {m["key"]}" data-t="{E(t)}" tabindex="0" role="button" style="--c:{self.tvar(t)}">'
                       f'<circle class="halo" cx="{x:.1f}" cy="{y:.1f}" r="{r + 6:.1f}"/><circle class="dot" cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}"/>'
                       f'<text class="full" x="{lx:.1f}" y="{ly:.1f}" text-anchor="{anchor}">{E(self.tmap[t]["name"])}</text>'
                       f'<text class="short" aria-hidden="true" x="{lx:.1f}" y="{ly + (8 if anchor != "middle" else 22 if y > cy else 0):.1f}" text-anchor="{anchor}">{E(self.tmap[t].get("short") or re.split(r"[,:&]", self.tmap[t]["name"])[0].strip())}</text>'
                       f'<text class="sub" x="{lx:.1f}" y="{ly + 16:.1f}" text-anchor="{anchor}">{m["n"]} · {E(m["label"].lower())}</text></g>')
        svg.append("</svg>")
        data = {"edges": edges, "topics": {t: {"name": self.tmap[t]["name"], "url": f"/topics/{t}/", "n": mats[t]["n"], "label": mats[t]["label"],
                                               "meaning": mats[t]["meaning"], "key": mats[t]["key"], "cross": mats[t]["cross"], "q": mats[t]["questions"],
                                               "c": self.tvar(t)} for t in tids}}
        rows = "".join(f'<tr><td>{self.chip(e["a"])} ↔ {self.chip(e["b"])}</td><td class="n">{e["nc"]}</td><td class="n">{e["nl"]}</td>'
                       f'<td>{" · ".join(f"<a href=\"{c[2]}\">{E(c[0])}</a>" for c in e["concepts"][:4]) or "<span class=muted>—</span>"}</td><td><a href="{e['url']}">Explore →</a></td></tr>' for e in edges[:15])
        table = (f'<details class="tgtable"><summary class="small muted">Strongest ties as a table</summary><div class="tw" tabindex="0"><table><thead><tr><th>Topics</th>'
                 f'<th class="n">Shared concepts</th><th class="n">Written links</th><th>Bridging concepts</th><th></th></tr></thead><tbody>{rows}</tbody></table></div></details>')
        return "".join(svg), data, table

    # ── cross-topic exploration ────────────────────────────────
    def domains_note(self):
        """How discoveries are filed, and what moved the last time the domains changed (state.json domain_moves)."""
        moves = self.state.get("domain_moves") or {}
        last = moves.get(self.state.get("migrated_domains")) or {}
        name = lambda t: (self.tmap.get(t) or {}).get("name") or self.former.get(t) or t
        moved = ", ".join(f"{n} from {E(name(k.split('→')[0]))} to {E(name(k.split('→')[1]))}" for k, n in sorted(last.items(), key=lambda kv: -kv[1]))
        merged = "; ".join(f"{E(name(a))} joined {E(name(b))}" for a, b in self.merged.items())
        eg = [f"{what} under {E(name(t))}" for t, what in (("latent", "AI as the subject"), ("mind", "brain–AI comparisons"),
                                                         ("quantum", "quantum technology"), ("reality", "the foundations of physics")) if t in self.tmap]
        wild = " The Wildcard takes only what fits nowhere else." if "wonder" in self.tmap else ""
        return (f'<p class="note">Each discovery is filed under one domain, by what it studies rather than the method it uses{": " + ", ".join(eg) if eg else ""}.{wild} '
                f'When the domains change, a discovery moves only if its domain was merged or its own metadata (OpenAlex field or topic, arXiv category) '
                f'says where it belongs; it keeps where it came from, so each move can be undone{". " + merged if merged else ""}{". Last change: " + moved if moved else ""}.</p>')

    def merged_redirects(self, redirect):
        """A domain folded into another keeps its addresses: its topic page and every pair page it had, in either order,
        forward to the domain it joined, so old links and bookmarks still land somewhere true."""
        for old, new in self.merged.items():
            if os.path.exists(os.path.join(self.out, "topics", old, "index.html")):
                continue
            self.write(f"topics/{old}/index.html", redirect(f"/topics/{new}/"))
            for t in self.topics:
                to = f"/topics/{new}/" if t["id"] == new else self.pair_url(new, t["id"])
                for rel in (f"topics/{old}/{t['id']}/index.html", f"topics/{t['id']}/{old}/index.html"):
                    if not os.path.exists(os.path.join(self.out, rel)):
                        self.write(rel, redirect(to))

    def pair_url(self, a, b):
        tids = [t["id"] for t in self.topics]
        a, b = sorted((a, b), key=lambda t: tids.index(t) if t in tids else 99)
        return f"/topics/{a}/{b}/"

    def bridges(self, edges):
        """Everything that joins each pair of topics, from every source the site has."""
        tids = [t["id"] for t in self.topics]
        E_ = {(e["a"], e["b"]): e for e in edges}
        cross = (self.A.get("across") or {}).get("pairs") or {}
        aff = (self.A.get("similarity") or {}).get("topic_affinity") or {}
        leaps = self.leaps.get("leaps") or []
        out = {}
        for i, a in enumerate(tids):
            for b in tids[i + 1:]:
                e = E_.get((a, b)) or {"links": [], "concepts": [], "nl": 0, "nc": 0, "w": 0}
                cp = cross.get(f"{a}|{b}") or [[y, x, sc, lk] for x, y, sc, lk in cross.get(f"{b}|{a}") or []]
                cp = [[x, y, sc, lk] for x, y, sc, lk in cp if x in self.items and y in self.items]
                lp = [l for l in leaps if set(l.get("topics") or []) == {a, b} and all(k in self.items for k in l["items"])]
                qs = [q for q in self.questions if q.get("status") in ("open", "answered", "explored")
                      and {a, b} <= {self.items[k]["topic"] for k in q.get("evidence", []) if k in self.items}]
                out[(a, b)] = {"a": a, "b": b, "edge": e, "close": cp, "leaps": lp, "questions": qs,
                               "affinity": (aff.get(a) or {}).get(b), "unlinked": sum(1 for x in cp if not x[3])}
        return out

    def bridge_pages(self, mats, br):
        for (a, b), d in br.items():
            e = d["edge"]
            ta, tb = self.tmap[a], self.tmap[b]
            title = f'{ta["name"]} ↔ {tb["name"]}'
            per = {t: Counter(c for it in self.items.values() if it["topic"] == t for c in it.get("concepts", [])) for t in (a, b)}
            concepts = "".join(f'<li><a class="tag" href="{c[2]}">{E(c[0])}</a> <span class="muted small">{per[a][c[0]]} in {E(ta["name"])} · {per[b][c[0]]} in {E(tb["name"])}</span></li>'
                               for c in e["concepts"]) or '<li class="muted">No concept is shared yet.</li>'
            def pair_row(x, y, sc=None, rel=None, note=""):
                ox, oy = self.items[x], self.items[y]
                side = lambda o: f'<div><a href="{self.url(o)}">{E(o["title"])}</a> {self.chip(o["topic"])}<p class="small muted">{E(clip(o.get("summary", ""), 160))}</p></div>'
                mid = (self.rel_mark(rel) if rel else "") + (f'<span class="xs muted nowrap" title="Cosine similarity of the two embeddings"><span class="simbar"><i style="width:{max(0, min(1, sc)) * 100:.0f}%"></i></span>{sc:.2f}</span>' if sc is not None else "")
                return f'<li class="bpair">{side(ox)}<div class="bmid">{mid}</div>{side(oy)}{f"<p class=note>{E(note)}</p>" if note else ""}</li>'
            written = []
            for it in self.items.values():
                if it["topic"] not in (a, b):
                    continue
                for l in it.get("links", []):
                    o = self.items.get(l["id"])
                    if o and not l.get("back") and {it["topic"], o["topic"]} == {a, b}:
                        written.append(pair_row(it["id"], o["id"], l.get("score"), l["relation"], l.get("note", "")))
            unl = [x for x in d["close"] if not x[3]]
            close = "".join(pair_row(x, y, sc) for x, y, sc, _ in unl)
            leaps = "".join(f'<li><a href="/uncharted/#{E(l["id"])}"><b>{E(l["a"])}</b> × <b>{E(l["c"])}</b></a><p class="small">{E(l["hypothesis"])}</p></li>' for l in d["leaps"])
            qs = "".join(f'<li><a href="/questions/#{q["id"]}">{E(q["text"])}</a> <span class="muted small">{E(q["status"])}</span></li>' for q in d["questions"])
            aff = d["affinity"]
            n_w = len(written)
            lead = (f'{n_w} written link{"s" if n_w != 1 else ""}, {e["nc"]} shared concept{"s" if e["nc"] != 1 else ""}, '
                    f'{len(unl)} close pair{"s" if len(unl) != 1 else ""} with no link written yet, {len(d["leaps"])} uncharted leap{"s" if len(d["leaps"]) != 1 else ""} '
                    f'and {len(d["questions"])} question{"s" if len(d["questions"]) != 1 else ""} drawing on both.')
            if not (n_w or e["nc"] or unl or d["leaps"]):
                lead += " Nothing joins these two yet. With " + ", ".join(f'{mats[t]["n"]} discoveries in {E(self.tmap[t]["name"])}' for t in (a, b)) + ", that may simply be too early."
            sim = (f'<span><b>{aff:.2f}</b> similarity of the two topics as a whole</span>' if isinstance(aff, (int, float)) else "")
            others = "".join(f'<a class="chip" style="--c:{self.tvar(t["id"])}" href="{self.pair_url(a, t["id"])}">{E(t["name"])}</a>' for t in self.topics if t["id"] not in (a, b))
            body = f"""<div class="pagehead"><div class="crumbs"><a href="/topics/">Topics</a> / Bridge</div>
<h1 class="bh">{self.chip(a)}<span aria-hidden="true">↔</span>{self.chip(b)}</h1>
<p class="lede">What joins {E(ta['name'])} and {E(tb['name'])}: {lead}</p>
<div class="stats"><span>{self.maturity_html(mats[a])} {E(ta['name'])}</span><span>{self.maturity_html(mats[b])} {E(tb['name'])}</span>{sim}</div></div>
<div class="cols2"><section><h2>Bridging concepts</h2><p class="note">Concepts tagged in discoveries on both sides.</p><ul class="plain bconcepts">{concepts}</ul></section>
<section><h2>Questions drawing on both</h2><p class="note">Open or settled questions with evidence from each side.</p><ul class="plain bqs">{qs or '<li class="muted">None yet.</li>'}</ul>
<h2>Uncharted leaps</h2><p class="note">Ideas that join the two which almost nobody has published on.</p><ul class="plain bleaps">{leaps or '<li class="muted">None proposed between these two yet.</li>'}</ul></section></div>
<section class="block"><h2>Written links</h2><p class="note">Relationships the engine found and described between a discovery on each side.</p><ul class="plain bpairs">{"".join(written) or '<li class="muted">None yet.</li>'}</ul></section>
<section class="block"><h2>Close, but not yet linked</h2><p class="note">Discoveries on either side that read most alike (cosine similarity of their embeddings), where no link has been written. Similarity of wording and subject, not a claim that one bears on the other: a place to look.</p>
<ul class="plain bpairs">{close or '<li class="muted">No close pairs above 0.25 similarity.</li>'}</ul></section>
<section class="block"><h2>Other bridges</h2><p class="note">{E(ta['name'])} with:</p><p class="chips">{others}</p></section>"""
            self.page(f"topics/{a}/{b}/index.html", title, body, desc=f"What joins {ta['name']} and {tb['name']}.", active="/topics/")

    def topic_pages(self):
        rows = ""
        mats = {t["id"]: self.maturity(t["id"]) for t in self.topics}
        br = self.bridges(self.topic_relations())
        self.bridge_pages(mats, br)
        def bridge_rows(tid):
            rows_ = []
            for (a, b), d in br.items():
                if tid not in (a, b):
                    continue
                o = b if a == tid else a
                e = d["edge"]
                score = 3 * e["nl"] + e["nc"] + d["unlinked"] + 2 * len(d["leaps"])
                rows_.append((score, f'<tr><td>{self.chip(o)}</td><td class="n">{e["nl"]}</td><td class="n">{e["nc"]}</td><td class="n">{d["unlinked"]}</td>'
                                     f'<td class="n">{len(d["leaps"])}</td><td><a href="{self.pair_url(tid, o)}">Explore →</a></td></tr>'))
            return "".join(r for _, r in sorted(rows_, key=lambda r: -r[0]))
        weeks = sorted({week(it["date"]) for it in self.items.values()})
        arms = (self.bandit.get("arms") or {}).values()
        for t in self.topics:
            its = [it for it in self.by_date if it["topic"] == t["id"]]
            per = Counter(week(it["date"]) for it in its)
            spark = [per.get(w, 0) for w in weeks]
            m = mats[t["id"]]
            rows += (f'<article class="card tcard {m["key"]}" data-topic="{E(t["id"])}"><div class="head">{self.chip(t["id"])}{self.maturity_html(m)}</div>'
                     f'<h3><a href="/topics/{t["id"]}/">{E(t["name"])}</a></h3><p class="clamp">{E(t["description"])}</p>'
                     f'<div class="meta"><span><b>{len(its)}</b> discoveries</span><span>{m["cross"]} cross-topic links</span><span>{m["questions"]} open questions</span></div>'
                     + (f'<p class="note">{E(m["meaning"])}{" First discovery " + tm(m["first"]) + "." if m.get("first") else ""}</p>' if m["key"] in ("seed", "frontier", "sparse") else "") +
                     f'<div data-spark="{",".join(map(str, spark))}" style="--c:{self.tvar(t["id"])}"></div></article>')
            # Per-topic page
            cc = Counter(c for it in its for c in it.get("concepts", [])).most_common(16)
            ev = Counter((it.get("evidence") or {}).get("strength") for it in its)
            srcs = Counter(it["source"] for it in its).most_common(8)
            cross = Counter()
            for it in its:
                for l in it.get("links", []):
                    o = self.items.get(l["id"])
                    if o:
                        cross[o["topic"]] += 1
            top_conn = sorted(its, key=lambda it: -len(it.get("links", [])))[:8]
            tarms = sorted((a for a in arms if a.get("topic") == t["id"]), key=lambda a: -(a.get("value") or 0))
            arm_rows = "".join(f'<tr><td>{E(a["query"])}{" <span class=badge>learned</span>" if a.get("origin") == "learned" else ""}</td><td class="n">{a["pulls"]}</td>'
                               f'<td class="n" data-v="{a.get("value") or 0}">{(a.get("value") or 0):.2f}</td><td>{E(a.get("status", ""))}</td></tr>' for a in tarms)
            tclusters = sorted((c for c in self.clusters if c["topics"].get(t["id"])), key=lambda c: -c["topics"][t["id"]])[:8]
            data = {"weeks": weeks, "counts": spark, "ev": [ev.get(s, 0) for s in STRENGTH], "g": self.tidx[t["id"]],
                    "concepts": [[c, n] for c, n in cc], "sources": srcs}
            body = f"""<div class="pagehead"><div class="crumbs"><a href="/topics/">Topics</a></div><h1>{E(t['name'])}</h1><p class="lede">{E(t['description'])}</p>
<div class="matline">{self.maturity_html(m, long=True)}</div>
<div class="stats"><span><b>{len(its)}</b> discoveries</span><span><b>{len(cc)}</b>+ concepts</span><span><b>{sum(cross.values())}</b> link ends</span><span><b>{len(tarms)}</b> search queries</span></div>
<p class="actions"><a class="btn" href="/library/?topic={E(t['id'])}">Open in Library</a><a class="btn ghost" href="/analysis/#atlas">See on the atlas</a></p></div>
<div class="cols2"><section><h2>Discoveries per week</h2><div class="chart" id="tw"></div></section>
<section><h2>Evidence strength</h2><div class="chart" id="tev"></div></section>
<section><h2>Top concepts</h2><div class="chart" id="tcc"></div></section>
<section><h2>Sources</h2><div class="chart" id="tsrc"></div></section></div>
<section class="block"><h2>Bridges to other topics</h2><p class="note">What joins this topic to each of the others: links the engine wrote, concepts both share, discoveries that read alike but have no link yet, and uncharted leaps. Strongest first.</p>
<div class="tw" tabindex="0"><table><thead><tr><th>Topic</th><th class="n">Written links</th><th class="n">Shared concepts</th><th class="n">Close, unlinked</th><th class="n">Leaps</th><th></th></tr></thead><tbody>{bridge_rows(t["id"])}</tbody></table></div></section>
<section class="block"><h2>People working here</h2><p class="note">The researchers whose work the engine has read in this territory; the number is how many of their discoveries are here. <a href="/people/">Everyone →</a></p><p class="tags">{self.people.topic_people(t["id"]) or '<span class="muted">No authors recorded yet.</span>'}</p></section>
<section class="block"><h2>Themes</h2><p class="note">Clusters of meaning that include this topic.</p><ul class="rows">{"".join(f'<li><span class="grow"><a href="/clusters/{c["id"]}/">{E(c["label"])}</a></span><span class="side">{c["topics"][t["id"]]} of {c["size"]}</span></li>' for c in tclusters) or '<li class=muted>Themes appear once the corpus is large enough.</li>'}</ul></section>
<section class="block"><h2>How the engine searches here</h2><p class="note">Each query is a bandit arm; value is the average worth of what it found (0–1).</p>
<div class="tw" tabindex="0"><table class="sortable"><thead><tr><th data-sort="text">Query</th><th class="n" data-sort="num">Searches</th><th class="n" data-sort="num">Value</th><th>Status</th></tr></thead><tbody>{arm_rows or '<tr><td colspan=4 class=muted>No searches yet</td></tr>'}</tbody></table></div></section>
<section class="block"><h2>Most connected</h2><div class="cards grid">{"".join(self.card(it, False) for it in top_conn)}</div>
<p><a href="/library/?topic={E(t['id'])}">All {len(its)} discoveries in this topic →</a></p></section>
<script type="application/json" id="tdata">{jdump(data)}</script>"""
            self.page(f"topics/{t['id']}/index.html", t["name"], body, desc=t["description"], active="/topics/",
                      head='<script src="/assets/charts.js" defer></script>', scripts='<script src="/assets/pages.js" defer></script>')
        top = sorted(self.concepts.items(), key=lambda kv: -len(kv[1]))
        cloud = " ".join(f'<a class="tag" href="/concepts/{slug(c)}/">{E(c)}<b>{len(v)}</b></a>' for c, v in top if len(v) >= 2)
        svg, gdata, gtable = self.topic_graph(mats)
        opts = lambda pick: "".join(f'<option value="{E(t["id"])}"{" selected" if k == pick else ""}>{E(t["name"])}</option>' for k, t in enumerate(self.topics))
        legend = "".join(f'<span>{self.maturity_html({"key": k, "label": l, "meaning": mn})}</span>' for k, l, mn in self.MATURITY if k != "seed")
        self.page("topics/index.html", "Topics", f'<div class="pagehead"><div class="kicker">Territories</div><h1>Topics</h1>'
                  f'<p class="lede">The territories the engine explores and how they connect. Each line is a tie between two topics: concepts '
                  f'their discoveries share, and links the engine wrote between them. Select a topic or a line to see what bridges them.</p></div>'
                  f'<form class="toolbar bpick" data-order="{E(" ".join(t["id"] for t in self.topics))}"><label class="small muted" for="bpa">Compare</label>'
                  f'<select id="bpa">{opts(0)}</select><label class="small muted" for="bpb">with</label><select id="bpb">{opts(1)}</select>'
                  f'<button class="btn sm" type="submit">See the bridge →</button></form>'
                  f'<section class="tgwrap"><div class="tgfig">{svg}<div class="tglegend">{legend}<span class="small muted">Circle size = discoveries · thicker line = stronger tie · solid line = written links</span></div></div>'
                  f'<aside class="tgpanel panel pad" aria-live="polite"><div class="kicker">Explore</div><p class="muted">Select a topic or a line. '
                  f'The strongest tie right now is <b>{E(self.tmap[gdata["edges"][0]["a"]]["name"]) if gdata["edges"] else "—"}</b>'
                  f'{(" ↔ <b>" + E(self.tmap[gdata["edges"][0]["b"]]["name"]) + "</b>") if gdata["edges"] else ""}.</p></aside></section>{gtable}'
                  f'<script type="application/json" id="tgdata">{jdump(gdata)}</script>'
                  f'<section class="block"><h2>Every territory</h2><p class="note">How far the engine has got in each: '
                  f'<b>frontier</b> topics are newly opened, so few discoveries is expected; <b>sparse</b> ones have been searched for a while with little passing the bar.</p>'
                  f'<div class="cards grid">{rows}</div></section>'
                  f'<section class="block"><div class="sechead"><h2>Shared concepts</h2><a href="/concepts/">All concepts →</a></div>'
                  f'<p class="note">Concepts that appear in two or more discoveries.</p><p class="tags">{cloud or "<span class=muted>Appear once two discoveries share a concept.</span>"}</p></section>',
                  active="/topics/", head='<script src="/assets/charts.js" defer></script>', scripts='<script src="/assets/pages.js" defer></script><script src="/assets/topics.js" defer></script>')

    def concept_stats(self):
        weeks = sorted({week(it["date"]) for it in self.items.values()})
        out = {}
        for c, its in self.concepts.items():
            per = Counter(week(it["date"]) for it in its)
            out[c] = {"n": len(its), "weeks": [per.get(w, 0) for w in weeks], "first": min(it["date"] for it in its),
                      "topics": dict(Counter(it["topic"] for it in its))}
        return weeks, out

    def concept_pages(self):
        weeks, st = self.concept_stats()
        co = defaultdict(Counter)
        for it in self.items.values():
            cs = it.get("concepts", [])
            for a in cs:
                for b in cs:
                    if a != b:
                        co[a][b] += 1
        for c, its in self.concepts.items():
            s = st[c]
            spans = sorted(s["topics"], key=lambda t: -s["topics"][t])
            rel = " ".join(f'<a class="tag" href="/concepts/{slug(o)}/">{E(o)}<b>{n}</b></a>' for o, n in co[c].most_common(16))
            body = (f'<div class="pagehead"><div class="crumbs"><a href="/concepts/">Concepts</a></div><h1>{E(title_case(c))}</h1>'
                    f'<div class="stats"><span><b>{s["n"]}</b> discoveries</span><span>first seen {tm(s["first"])}</span><span><b>{len(spans)}</b> topic{"s" if len(spans) != 1 else ""}</span></div>'
                    f'<p>{" ".join(self.chip(t) for t in spans)}</p><p class="small"><a href="/explore/#e={quote_url("c:" + c, safe="")}">Explore from here →</a></p></div>'
                    f'<div class="cols2"><section><h2>Mentions per week</h2><div class="chart" id="cw"></div></section>'
                    f'<section><h2>Appears alongside</h2><p class="tags">{rel or "<span class=muted>Nothing yet.</span>"}</p></section></div>'
                    f'<section class="block"><h2>Discoveries</h2><div class="cards grid">{"".join(self.card(it) for it in its)}</div></section>'
                    f'<script type="application/json" id="cdata">{jdump({"weeks": weeks, "counts": s["weeks"]})}</script>')
            self.page(f"concepts/{slug(c)}/index.html", c, body, active="/topics/", pack=True,
                      head='<script src="/assets/charts.js" defer></script>', scripts='<script src="/assets/pages.js" defer></script>')
        TOP = 100   # the most frequent show first; the filter and "Show all" reach the rest
        rows = "".join(f'<tr{" data-x" if k >= TOP else ""}><td><a class="t" href="/concepts/{slug(c)}/">{E(c)}</a></td><td class="n">{st[c]["n"]}</td><td class="n">{len(st[c]["topics"])}</td>'
                       f'<td data-v="{st[c]["first"]}">{tm(st[c]["first"])}</td><td data-spark="{",".join(map(str, st[c]["weeks"][-12:]))}" style="--c:var(--q5)"></td></tr>'
                       for k, c in enumerate(sorted(st, key=lambda c: (-st[c]["n"], c))))
        self.page("concepts/index.html", "Concepts", f'<div class="pagehead"><div class="crumbs"><a href="/topics/">Topics</a></div><h1>Concepts</h1>'
                  f'<p class="lede">Every concept the engine has tagged, with how often it appears, how many topics it bridges, and its recent trend.</p>'
                  f'<p class="small muted">The {min(TOP, len(st))} most frequent of {len(st):,} are shown; filter to find any of them.</p></div>'
                  f'<div class="toolbar"><input type="search" id="cfilter" placeholder="Filter concepts…" class="grow"><button class="btn ghost sm" data-csv="ctable">Download CSV</button></div>'
                  f'<div class="tw" tabindex="0"><table class="sortable" id="ctable"><thead><tr><th data-sort="text">Concept</th><th class="n" data-sort="num">Discoveries</th><th class="n" data-sort="num">Topics</th>'
                  f'<th data-sort="text">First seen</th><th>Last 12 weeks</th></tr></thead><tbody>{rows}</tbody></table></div>'
                  + (f'<p class="center"><button class="btn ghost sm" id="call">Show all {len(st):,}</button></p>' if len(st) > TOP else ""),
                  active="/topics/", head='<script src="/assets/charts.js" defer></script>', scripts='<script src="/assets/pages.js" defer></script>')

    def cluster_pages(self):
        for c in self.clusters:
            its = [self.items[i] for i in c["items"] if i in self.items]
            mix = "".join(f'<i style="--c:{self.tvar(t)};flex:{n}" title="{E(self.tmap.get(t, {}).get("name", t))}: {n}"></i>' for t, n in sorted(c["topics"].items(), key=lambda kv: -kv[1]))
            body = (f'<div class="pagehead"><div class="crumbs"><a href="/analysis/#themes">Themes</a></div><h1>{E(title_case(c["label"]))}</h1>'
                    f'<div class="stats"><span><b>{c["size"]}</b> discoveries</span><span>cohesion <b>{c["cohesion"]:.2f}</b></span><span><b>{len(c["topics"])}</b> topics</span>'
                    + (f'<span><b>{c["approx"]}</b> placed by links or words</span>' if c.get("approx") else "") + '</div>'
                    f'<div class="mix" style="height:8px">{mix}</div><p class="tags">{" ".join(f"<a class=tag href=/concepts/{slug(x)}/>{E(x)}</a>" for x in c["concepts"])}</p>'
                    f'<p class="note">A theme is a group of discoveries that sit close together in meaning (k-means on text embeddings), named by the concepts most distinctive to it. '
                    f'Cohesion is the mean similarity of members to the theme centre. Members are listed from most to least central'
                    + (f'; the last {c["approx"]} were read while no embedding model answered and joined the theme most of the discoveries they are linked to, or share most words with, are in' if c.get("approx") else "")
                    + '.</p></div>'
                    f'<div class="cards grid">{"".join(self.card(it) for it in its)}</div>')
            self.page(f"clusters/{c['id']}/index.html", c["label"], body, active="/analysis/")

    # ── questions & reflections ────────────────────────────────
    def question_page(self):
        def block(q):
            ev = [self.items[i] for i in q.get("evidence", []) if i in self.items]
            notes = q.get("evidence_notes") or {}
            STANCE = {"for": "Points toward yes", "against": "Points toward no", "partial": "Related result or method"}
            evh = "".join(f'<li><a href="{self.url(it)}">{E(it["title"])}</a> <span class="muted xs">{tm(it["added"])}</span> {self.integrity_tag(it)}'
                          + (f'<div class="small"><span class="tag stance-{E(n["stance"])}">{E(STANCE.get(n["stance"], n["stance"]))}</span> {E(n.get("note", ""))}{self.judge_tag(n)}</div>' if (n := notes.get(it["id"])) else "")
                          + '</li>' for it in ev[-12:][::-1])
            need = (self.params.get("reflection") or {}).get("evidence_to_resolve", 3)
            pend = len(q.get("candidates") or [])
            rej = len(q.get("rejected") or [])
            rejected = f'<span>{rej} candidate{"s" if rej != 1 else ""} checked and rejected</span>' if rej else ""
            searched = f'<span>{q["searches"]} search{"es" if q["searches"] != 1 else ""} so far</span>' if q.get("searches") else ""
            horizon = (f'<span class="tag">{"Long shot" if q.get("horizon") == "long-shot" else "Near-term"}</span>' if q.get("horizon") else "")
            if q.get("kind") in QKIND:
                horizon = f'<span class="tag qkind" title="{E(q["kind"])} question">{QKIND[q["kind"]]}</span>' + horizon
            ans = ""
            if q.get("answer"):
                a = q["answer"]
                basis = {"revised": "Written again after new evidence came in", "stalled": "Written up with the evidence found so far, after searching stopped finding more"}.get(a.get("basis"), "")
                earlier = "".join(f'<details class="small"><summary>Earlier answer · {E("answered" if e.get("status") == "answered" else "partial")} · confidence {E(e.get("confidence", "?"))} · {tm(e.get("date", ""))}</summary>'
                                  f'<div class="prose">{self.paras(e.get("text", ""))}</div></details>' for e in reversed(q.get("earlier_answers") or []))
                ans = (f'<div class="answer"><div class="kicker">{"Answer" if q["status"] == "answered" else "Partial answer: what is known so far"} · '
                       f'confidence {E(a.get("confidence", "?"))} · {tm(a.get("date", ""))}</div>'
                       + (f'<p class="small muted">{basis}.</p>' if basis else "")
                       + f'<div class="prose">{self.paras(a.get("text", ""))}</div>{self.answer_basis(a, q)}{earlier}</div>')
            why = f'<p class="muted">{E(q.get("why") or "")}</p>' if q.get("why") else ""
            if q.get("settles"):
                why += f'<p class="settles"><b>What would settle it:</b> {E(q["settles"])}</p>'
            if q.get("bridges"):
                why += '<p class="small"><span class="tag bridge">Bridge</span> ' + " · ".join(E(self.tmap.get(t, {}).get("name", t)) for t in q["bridges"]) + "</p>"
            if q.get("from_owner"):
                why += '<p class="small muted">Grew out of <a href="/conversation/">a conversation with the site\'s owner</a>.</p>'
            if q.get("reshaped"):
                r = q["reshaped"]
                why += (f'<p class="small muted">Reworded {tm(r.get("date", ""))} after {r.get("searches", "?")} searches found no evidence. '
                        f'It was: “{E(r.get("from", ""))}”' + (f' {E(r["why"])}' if r.get("why") else "") + '</p>')
            if q["status"] == "retired" and q.get("retired"):
                why += f'<p class="small muted">Retired {tm(q["retired"].get("date", ""))}: {E(q["retired"].get("why", ""))}</p>'
            spark = [self.items[i] for i in q.get("sparked_by") or [] if i in self.items]
            if spark:
                why += '<p class="small muted">Sparked by ' + ", ".join(f'<a href="{self.url(it)}">{E(clip(it["title"], 70))}</a>' for it in spark) + "</p>"
            meter = "".join('<i class="on"></i>' if k < len(ev) else "<i></i>" for k in range(max(3, min(len(ev), 12))))
            origin = q.get("origin") or {}
            org = ("asked directly by the site's owner" if origin.get("asked") else f'from the reflection of {tm(origin["reflection"])}' if origin.get("reflection") else
                   f'follow-up to <a href="#{origin["question"]}">an earlier question</a>' if origin.get("question") else
                   f'a test of <a href="/thesis/#{E(origin["challenge"])}">the working thesis</a>, looking for evidence against it' if origin.get("challenge") else "seeded")
            searches = f'<span>search terms: {E(" · ".join(q.get("queries") or []))}</span>' if q.get("queries") else ""
            if q.get("pinned") and q["status"] in ("answered", "explored"):
                horizon += '<span class="tag" title="The owner\'s questions keep being searched now and then after an answer; enough new evidence and the answer is written again">Still watching</span>'
            return (f'<article class="question panel pad" id="{q["id"]}"><div class="evm" title="{len(ev)} of {need} pieces of evidence needed for an answer">{meter}</div>'
                    f'<h3>{E(q["text"])}</h3>{why}<div class="meta">{horizon}<span>{len(ev)} piece{"s" if len(ev) != 1 else ""} of evidence</span><span>asked {tm(q["created"])}</span><span>{org}</span>'
                    f'{searches}{searched}'
                    f'{rejected}{f"<span>{pend} waiting to be checked</span>" if pend else ""}</div>{ans}'
                    f'{f"<details><summary class=small>Show the evidence ({len(ev)})</summary><ul class=plain>{evh}</ul></details>" if ev else ""}'
                    f'<p class="small" style="margin-bottom:0">'
                    + (f'<a href="/investigations/{q["id"]}/">Open the investigation →</a> · ' if q.get("investigation") and IQ.live(q["investigation"]) else "")
                    + f'<a href="/?focus={q["id"]}">View in map</a></p></article>')
        groups = [("Under investigation", "open"), ("Answered", "answered"), ("Partly answered", "explored"),
                  ("Paused: no evidence found", "dormant"), ("Retired", "retired")]
        st = Counter(q["status"] for q in self.questions)
        body = ('<div class="wrap"><div class="pagehead"><div class="kicker">Inquiry</div><h1>Questions</h1><p class="lede">The engine turns what it reads into questions, then goes looking for answers. '
                'Each discovery that might bear on a question is checked by a model, and kept as evidence only if it does. '
                'When enough evidence accumulates, it writes up what it found, with a stated confidence.</p>'
                f'<div class="stats">{"".join(f"<span><b>{st.get(s, 0)}</b> {t.split(chr(58))[0].lower()}</span>" for t, s in groups)}</div></div>'
                + self.inquiry_totals())
        for title, s in groups:
            qs = [q for q in self.questions if q["status"] == s]
            if qs:
                # Open questions are all shown; the others a few at a time, the settled ones first.
                per = {"open": 0, "answered": 8, "explored": 8}.get(s, 5)
                body += f'<h2>{title}</h2><div class="qlist"{f" data-pager={chr(34)}{per}{chr(34)}" if per else ""}>' + "".join(block(q) for q in reversed(qs)) + "</div>"
        if not self.questions:
            body += "<p>No questions yet: they appear after the first reflection.</p>"
        self.page("questions/index.html", "Questions", body + "</div>", active="/questions/")

    def predictions(self):
        if not hasattr(self, "_preds"):
            p = os.path.join(self.data, "learn", "predictions.json")
            try:
                with open(p, encoding="utf-8") as f:
                    self._preds = json.load(f) or []
            except (OSError, ValueError):
                self._preds = []
        return self._preds

    def inquiry_totals(self):
        """The engine's line of thought, in totals: questions, the searching and checking behind them, answers, predictions."""
        Q, P = self.questions, self.predictions()
        st = Counter(q["status"] for q in Q)
        notes = [n for q in Q for n in (q.get("evidence_notes") or {}).values()]
        stance = Counter(n.get("stance") for n in notes)
        rejected = sum(len(q.get("rejected") or []) for q in Q)
        waiting = sum(len(q.get("candidates") or []) for q in Q)
        ps = Counter(p.get("status") for p in P)
        pending = sorted((p for p in P if p.get("status") == "pending"), key=lambda p: p.get("due", ""))
        nxt = f"next due {nice_date(pending[0]['due'][:10])}" if pending else "none waiting"
        last_r = self.reflections[0] if self.reflections else None
        tiles = [
            ("Questions asked", len(Q), f"{st.get('open', 0)} under investigation · {st.get('answered', 0) + st.get('explored', 0)} answered or partly · {st.get('dormant', 0)} paused · {st.get('retired', 0)} retired"),
            ("Searches for questions", sum(q.get("searches", 0) for q in Q), "arXiv, Hacker News and Wikipedia searches made to chase open questions"),
            ("Evidence checked", len(notes) + rejected, f"{len(notes)} kept · {rejected} rejected as not bearing on the question" + (f" · {waiting} waiting" if waiting else "")),
            ("Evidence kept", len(notes), f"{stance.get('for', 0)} toward yes · {stance.get('against', 0)} toward no · {stance.get('partial', 0)} related result or method"),
            ("Answers written", st.get("answered", 0) + st.get("explored", 0), f"{st.get('answered', 0)} full · {st.get('explored', 0)} partial"),
            ("Predictions", len(P), f"{ps.get('hit', 0)} came true · {ps.get('miss', 0)} didn't · {ps.get('unclear', 0)} unclear · {ps.get('pending', 0)} waiting ({nxt})"),
            ("Reflections", len(self.reflections), (f"latest {nice_date(last_r['date'])}: {self.trigger_label(last_r.get('trigger'))}" if last_r else "the first comes once there is enough to reflect on")),
        ]
        # One sentence on the work behind the questions; every total is one click away beneath it.
        line = (f'{len(notes) + rejected:,} pieces of evidence checked, {len(notes):,} kept'
                f' · {sum(q.get("searches", 0) for q in Q):,} searches'
                + ((lambda g: f' · {len(P)} prediction{"s" if len(P) != 1 else ""}, '
                    + (f'{ps.get("hit", 0)} of {g} graded came true' if g else "none due yet"))(ps.get("hit", 0) + ps.get("miss", 0) + ps.get("unclear", 0)) if P else "")
                + f' · {len(self.reflections)} reflection{"s" if len(self.reflections) != 1 else ""}')
        return (f'<p class="muted small qtotals">{E(line)}.</p><details class="howc"><summary>All the totals</summary><div class="tiles">' + "".join(
            f'<div class="tile"><div class="k">{E(k)}</div><b>{v:,}</b><span>{E(n)}</span></div>' for k, v, n in tiles) + "</div></details>")

    @staticmethod
    def trigger_label(t):
        if not t or t == "scheduled" or str(t).startswith("scheduled"):
            return "on its regular schedule"
        if t == "first reflection":
            return "the first reflection"
        n = str(t).count(";") + 1
        t = str(t)
        kinds = [k for k, hit in (("a question was answered", "question answered:" in t), ("a question was partly answered", "partly answered:" in t),
                                  ("a question went quiet", "went quiet" in t), ("a prediction was graded", "prediction graded" in t)) if hit]
        return ("because " + ", ".join(kinds) if kinds else "because something changed") + (f" ({n} events)" if n > 1 else "")

    def reflection_pages(self):
        rows = "".join(f'<li><span class="d">{nice_date(r["date"])}</span><a href="/reflections/{r["date"]}/">{E(r["title"])}</a> <span class="muted small">{E(self.trigger_label(r.get("trigger")))}</span></li>' for r in self.reflections)
        self.page("reflections/index.html", "Reflections",
                  '<div class="wrap"><div class="pagehead"><div class="kicker">Synthesis</div><h1>Reflections</h1><p class="lede">Every few days the engine steps back, looks across everything it has read, '
                  'and writes about the patterns, tensions and gaps it sees: every few days, and sooner when a question is answered or goes quiet, or a prediction is graded. It also makes dated predictions, which are graded later on the Observatory.</p></div>' + f'<ul class="days">{rows or "<li>None yet.</li>"}</ul></div>',
                  active="/reflections/")
        for r in self.reflections:
            themes = ""
            for t in r.get("themes", []):
                its = "".join(f'<li><a href="{self.url(self.items[i])}">{E(self.items[i]["title"])}</a></li>' for i in t["item_ids"] if i in self.items)
                themes += f'<h3>{E(t["name"])}</h3><ul class="plain">{its}</ul>'
            qs = "".join(f'<li><a href="/questions/#{q}">{E(self.qmap[q]["text"])}</a></li>' for q in r.get("questions", []) if q in self.qmap)
            preds = "".join(f'<li>{E(p.get("claim", ""))} <span class="muted small">({round((p.get("confidence") or 0) * 100)}% · due {nice_date(p.get("due", ""))})</span></li>'
                            for p in r.get("predictions", []) if isinstance(p, dict))
            sn = self.voice(r.get("self_note"))
            nq = r.get("new_queries") or []
            nqh = ", ".join(E(a.split("|", 1)[-1] if isinstance(a, str) else str(a)) for a in nq)
            self.page(f"reflections/{r['date']}/index.html", r["title"],
                      f'<article class="wrap"><div class="pagehead"><div class="crumbs"><a href="/reflections/">Reflections</a> · {nice_date(r["date"])}</div><h1>{E(r["title"])}</h1>'
                      f'<p class="muted">Written {E(self.trigger_label(r.get("trigger")))}.{(" " + E(r["trigger"])) if r.get("trigger") and r["trigger"] not in ("scheduled", "first reflection") and not str(r["trigger"]).startswith("scheduled") else ""}</p></div>'
                      f'<div class="prose">{self.paras(r.get("essay", ""))}</div>{f"<h2>From here on</h2>{sn}" if sn else ""}{f"<h2>Themes</h2>{themes}" if themes else ""}'
                      f'{f"<h2>New questions</h2><ul class=plain>{qs}</ul>" if qs else ""}{f"<h2>Predictions</h2><ul class=plain>{preds}</ul>" if preds else ""}'
                      f'{f"<h2>New search queries</h2><p>{nqh}</p>" if nqh else ""}'
                      f'<p class="muted small">Written by <code>{E(r.get("model", ""))}</code> over {r.get("items_considered", "?")} recent discoveries.</p></article>',
                      active="/reflections/")

    # ── analysis ───────────────────────────────────────────────
    def analysis_data(self):
        items = list(self.items.values())
        topics = [t["id"] for t in self.topics]
        weeks = sorted({week(it["date"]) for it in items})
        wk = defaultdict(lambda: [0] * len(topics))
        for it in items:
            if it["topic"] in self.tidx:
                wk[week(it["date"])][self.tidx[it["topic"]]] += 1
        ev_topic = {t: [0] * 4 for t in topics}
        for it in items:
            s = (it.get("evidence") or {}).get("strength")
            if s in STRENGTH and it["topic"] in ev_topic:
                ev_topic[it["topic"]][STRENGTH.index(s)] += 1
        etype = Counter((it.get("evidence") or {}).get("type") for it in items if (it.get("evidence") or {}).get("type") not in (None, "unspecified"))
        nov = Counter(it.get("novelty_level") for it in items if it.get("novelty_level"))
        srcs = Counter(it["source"] for it in items)
        kinds = Counter(it.get("kind") for it in items)
        authors = Counter(a for it in items for a in (it.get("biblio") or {}).get("authors", []))
        fields = Counter(f for it in items for f in it.get("fields", []))
        techs = Counter(f for it in items for f in it.get("techniques", []))
        cats = Counter(c for it in items for c in (it.get("biblio") or {}).get("categories", []))
        # Concepts: top, emerging, co-occurrence.
        cw, cst = self.concept_stats()
        top = sorted(cst, key=lambda c: -cst[c]["n"])[:25]
        last = max((it["date"] for it in items), default=None)
        emerging = []
        if last:
            ld = datetime.strptime(last, "%Y-%m-%d")
            a0, b0 = (ld - timedelta(days=13)).strftime("%Y-%m-%d"), (ld - timedelta(days=27)).strftime("%Y-%m-%d")
            for c, its in self.concepts.items():
                now_n = sum(1 for it in its if it["date"] >= a0)
                prev_n = sum(1 for it in its if b0 <= it["date"] < a0)
                if now_n >= 2:
                    emerging.append([c, now_n, prev_n, round((now_n + 1) / (prev_n + 1), 2), cst[c]["weeks"][-10:], len(cst[c]["topics"])])
            emerging.sort(key=lambda r: (-r[3], -r[1]))
        co_top = top[:18]
        cnt = Counter()
        for it in items:
            cs = [c for c in it.get("concepts", []) if c in co_top]
            for i, a in enumerate(cs):
                for b in cs[i + 1:]:
                    cnt[(a, b)] += 1
                    cnt[(b, a)] += 1
        co = [[cnt.get((a, b), 0) if a != b else None for b in co_top] for a in co_top]
        # Network.
        rel = Counter(l["relation"] for it in items for l in it.get("links", []) if not l.get("back"))
        tl = [[0] * len(topics) for _ in topics]
        for it in items:
            for l in it.get("links", []):
                o = self.items.get(l["id"])
                if not l.get("back") and o and it["topic"] in self.tidx and o["topic"] in self.tidx:
                    a, b = self.tidx[it["topic"]], self.tidx[o["topic"]]
                    tl[a][b] += 1
                    if a != b:
                        tl[b][a] += 1
        g = self.graph
        degs = list((g.get("degree") or {}).values()) + [0] * (g.get("isolates") or 0)
        dmax = max(degs) if degs else 0
        dhist = [sum(1 for d in degs if d == k) for k in range(dmax + 1)]
        central = []
        for i in sorted(g.get("pagerank") or {}, key=lambda k: -g["pagerank"][k])[:15]:
            it = self.items.get(i)
            if it:
                central.append([it["title"], self.url(it), it["topic"], g["pagerank"][i], (g.get("betweenness") or {}).get(i, 0), (g.get("degree") or {}).get(i, 0)])
        brokers = []
        for i in sorted(g.get("betweenness") or {}, key=lambda k: -g["betweenness"][k])[:8]:
            it = self.items.get(i)
            if it:
                brokers.append([it["title"], self.url(it), it["topic"], g["betweenness"][i]])
        # Atlas points.
        pts = []
        cl_idx = {c["id"]: k for k, c in enumerate(self.clusters)}
        for it in sorted(items, key=lambda it: it["added"]):
            p = self.atlas_pos.get(it["id"])
            if p:
                s = (it.get("evidence") or {}).get("strength")
                pts.append([p[0], p[1], self.tidx.get(it["topic"], 0), it["title"], self.url(it), cl_idx.get(self.item_cluster.get(it["id"]), -1),
                            STRENGTH.index(s) if s in STRENGTH else -1, it["date"], len(it.get("links", []))])
        # Publication → discovery lag (days).
        lags = []
        for it in items:
            pd = parse_date(it.get("published"))
            if pd:
                lags.append(max(0, (datetime.strptime(it["date"], "%Y-%m-%d").date() - pd).days))
        lag_bins = [0] * 12  # 0-1,1-2,... weeks up to 11+
        for d in lags:
            lag_bins[min(11, d // 7)] += 1
        sim = self.A.get("similarity") or {}
        aff = sim.get("topic_affinity") or {}
        affm = [[aff.get(a, {}).get(b) if a != b else None for b in topics] for a in topics]
        outl = [[self.items[i]["title"], self.url(self.items[i]), self.items[i]["topic"], s] for i, s in self.A.get("outliers", []) if i in self.items]
        return {
            "topics": [{"id": t["id"], "name": t["name"], "g": i} for i, t in enumerate(self.topics)],
            "strength": STRENGTH, "novelty": NOVELTY,
            "weeks": weeks, "weekly": [wk[w] for w in weeks],
            "ev_topic": [[self.tmap[t]["name"], ev_topic[t]] for t in topics],
            "etype": etype.most_common(), "nov": [[n, nov.get(n, 0)] for n in NOVELTY], "sources": srcs.most_common(10), "kinds": kinds.most_common(),
            "authors": authors.most_common(15), "fields": fields.most_common(15), "techniques": techs.most_common(15), "categories": cats.most_common(15),
            "concepts": [[c, cst[c]["n"], len(cst[c]["topics"])] for c in top], "emerging": emerging[:15],
            "co": {"labels": co_top, "m": co},
            "rel": [[k, rel.get(k, 0), RELATIONS[k][0], RELATIONS[k][1], RELATIONS[k][2]] for k in RELATIONS],
            "topic_links": tl, "affinity": affm,
            "graph": {k: g.get(k) for k in ("nodes", "edges", "density", "mean_degree", "clustering", "isolates")} | {"components": len(g.get("components") or []), "giant": (g.get("components") or [0])[0]},
            "dhist": dhist, "central": central, "brokers": brokers,
            "atlas": pts, "clusters": [{"id": c["id"], "label": c["label"], "size": c["size"]} for c in self.clusters],
            "sim_pairs": sim.get("pairs") or [], "sim_links": sim.get("links") or [],
            "lag": lag_bins, "lag_n": len(lags), "outliers": outl, "standing": self.standing_data(items),
            "n": len(items), "n_authors": len(authors), "n_concepts": len(self.concepts), "n_sources": len(srcs),
            "ev_n": sum(1 for it in items if (it.get("evidence") or {}).get("strength")),
        }

    CIT_BINS = [(0, 1, "0"), (1, 5, "1–4"), (5, 10, "5–9"), (10, 25, "10–24"), (25, 50, "25–49"), (50, 100, "50–99"), (100, None, "100+")]
    PC_BINS = [(0, 50, "Below median"), (50, 75, "50th–75th"), (75, 90, "75th–90th"), (90, 99, "Top 10%"), (99, None, "Top 1%")]

    def standing_data(self, items):
        """Publication standing across the corpus, from OpenAlex records."""
        checked = [it for it in items if (it.get("authority") or {}).get("checked")]
        found = [(it, self.auth(it)) for it in items if self.auth(it)]
        if not found:
            return {"n_found": 0, "n_checked": len(checked)}
        status = lambda it, a: "retracted" if a.get("retracted") else (a.get("status") or "preprint")
        st_topic = []
        for t in self.topics:
            row = [0, 0, 0, 0]
            for it in items:
                if it["topic"] != t["id"]:
                    continue
                a = self.auth(it)
                row[["published", "preprint", "retracted"].index(status(it, a)) if a else 3] += 1
            st_topic.append([t["name"], t["id"], row])

        def binned(vals, bins):
            return [[lab, lo, hi, sum(1 for v in vals if v is not None and v >= lo and (hi is None or v < hi))] for lo, hi, lab in bins]

        cites = sorted(a.get("cited_by") or 0 for _, a in found)
        pcs = [round(a["percentile"] * 100, 1) for _, a in found if isinstance(a.get("percentile"), (int, float))]
        fw = [a["fwci"] for _, a in found if isinstance(a.get("fwci"), (int, float))]
        oa = Counter(a.get("oa_status") or "unknown" for _, a in found)
        top = sorted(found, key=lambda p: -(p[1].get("cited_by") or 0))[:12]
        return {
            "n_checked": len(checked), "n_found": len(found),
            "n_pub": sum(1 for it, a in found if status(it, a) == "published"),
            "n_retracted": sum(1 for it, a in found if status(it, a) == "retracted"),
            "cites_total": sum(cites), "cites_median": cites[len(cites) // 2],
            "n_top10": sum(1 for p in pcs if p >= 90), "n_top1": sum(1 for p in pcs if p >= 99),
            "fwci_above": sum(1 for v in fw if v >= 1), "n_fwci": len(fw),
            "n_open": sum(n for k, n in oa.items() if k in ("gold", "green", "hybrid", "bronze", "diamond")),
            "status_topic": st_topic,
            "cit_bins": binned(cites, self.CIT_BINS), "pc_bins": binned(pcs, self.PC_BINS), "n_pc": len(pcs),
            "venues": Counter(a["venue"] for _, a in found if a.get("venue")).most_common(12),
            "institutions": Counter(i for _, a in found for i in (a.get("institutions") or [])).most_common(12),
            "countries": Counter(c for _, a in found for c in (a.get("countries") or [])).most_common(12),
            "fields": Counter(a["field"] for _, a in found if a.get("field")).most_common(10),
            "years": sorted(Counter(a["year"] for _, a in found if a.get("year")).items()),
            "oa": oa.most_common(),
            "top": [[it["title"], self.url(it), it["topic"], a.get("cited_by") or 0, a.get("fwci"),
                     round(a["percentile"] * 100, 1) if isinstance(a.get("percentile"), (int, float)) else None, a.get("venue") or "", status(it, a)]
                    for it, a in top if (a.get("cited_by") or 0) > 0],
        }

    def standing_section(self, d):
        s = d.get("standing") or {}
        if not s.get("n_found"):
            return ('<section class="block" id="standing"><h2>Publication & standing</h2><p class="muted">Citation and venue data from OpenAlex '
                    'appears after the next engine run.</p></section>')
        pct = lambda a, b: f"{round(100 * a / b)}%" if b else "–"
        n = s["n_found"]
        L = "/library/?"
        return f"""<section class="block" id="standing"><h2>Publication & standing</h2>
<p class="note">How the papers in the corpus are doing in the wider literature, from <a href="https://openalex.org/">OpenAlex</a> records matched by DOI or arXiv id ({n} of {s['n_checked']} checked). Every tile and bar opens the matching discoveries in the <a href="/library/">Library</a>, where you can keep slicing.</p>
<div class="tiles">
<a class="tile" href="{L}st=published"><div class="k">Peer-reviewed</div><b>{s['n_pub']:,}</b><span>{pct(s['n_pub'], n)} in a journal or conference</span></a>
<a class="tile" href="{L}st=preprint"><div class="k">Preprints</div><b>{n - s['n_pub'] - s['n_retracted']:,}</b><span>not yet in a venue</span></a>
<a class="tile" href="{L}cit=1-&amp;sort=cit"><div class="k">Citations</div><b>{s['cites_total']:,}</b><span>median {s['cites_median']} per paper</span></a>
<a class="tile" href="{L}pc=90-&amp;sort=pc"><div class="k">Top 10% cited</div><b>{s['n_top10']:,}</b><span>{s['n_top1']} in the top 1% for their field and year</span></a>
<a class="tile" href="{L}fw=1&amp;sort=fw"><div class="k">Above-average impact</div><b>{s['fwci_above']:,}</b><span>FWCI ≥ 1, of {s['n_fwci']} a year or more old</span></a>
<a class="tile" href="{L}oa=open"><div class="k">Open access</div><b>{pct(s['n_open'], n)}</b><span>{s['n_open']} free to read</span></a>
{f'<a class="tile bad" href="{L}st=retracted"><div class="k">Retracted</div><b>{s["n_retracted"]}</b><span>flagged in OpenAlex</span></a>' if s['n_retracted'] else ''}
</div>
<div class="cols2"><section><h3>Status by topic</h3><p class="note">Share of each topic's discoveries that are published, preprints, or not papers (no scholarly record).</p><div class="chart" id="c-st"></div></section>
<section><h3>Citations</h3><p class="note">Papers by times cited. New preprints start at zero; citations accrue over months.</p><div class="chart" id="c-cit"></div></section>
<section><h3>Citation percentile</h3><p class="note">Where each paper sits among works of the same field, type and year ({s['n_pc']} with a percentile; papers under a year old are left out, as too new to judge).</p><div class="chart" id="c-pc"></div></section>
<section><h3>Open access</h3><p class="note">How each paper can be read for free, if at all.</p><div class="chart" id="c-oa"></div></section>
<section><h3>Venues</h3><p class="note">Journals and conferences that published papers in the corpus.</p><div class="chart" id="c-ven"></div></section>
<section><h3>Institutions</h3><p class="note">Author affiliations, counted once per paper.</p><div class="chart" id="c-ins"></div></section></div>
<h3>Most cited</h3><div class="tw" tabindex="0"><table class="sortable"><thead><tr><th data-sort="text">Discovery</th><th>Topic</th><th data-sort="text">Venue</th><th class="n" data-sort="num">Citations</th><th class="n" data-sort="num">FWCI</th><th class="n" data-sort="num">Percentile</th></tr></thead><tbody id="topCited"></tbody></table></div>
</section>"""

    def analysis(self):
        d = self.analysis_data()
        self.write("analysis.json", jdump(d))
        cl_cards = ""
        for c in self.clusters:
            mix = "".join(f'<i style="--c:{self.tvar(t)};flex:{n}" title="{E(self.tmap.get(t, {}).get("name", t))}: {n}"></i>' for t, n in sorted(c["topics"].items(), key=lambda kv: -kv[1]))
            rep = self.items.get(c["rep"])
            mem = "".join(f'<li><a href="{self.url(self.items[i])}">{E(self.items[i]["title"])}</a></li>' for i in c["items"][:8] if i in self.items)
            repl = f'<p class="small">Most central: <a href="{self.url(rep)}">{E(rep["title"])}</a></p>' if rep else ""
            more = f'<p class="small"><a href="/clusters/{c["id"]}/">All {c["size"]} →</a></p>' if c["size"] > 8 else ""
            cl_cards += (f'<article class="card cluster"><div class="meta"><span>Theme {c["id"][1:]}</span><span>{c["size"]} discoveries</span><span>cohesion {c["cohesion"]:.2f}</span></div>'
                         f'<h3><a href="/clusters/{c["id"]}/">{E(c["label"])}</a></h3><div class="mix">{mix}</div>'
                         f'<p class="tags">{" ".join(f"<a class=tag href=/concepts/{slug(x)}/>{E(x)}</a>" for x in c["concepts"][:5])}</p>'
                         f'{repl}<details><summary>Members</summary><ol>{mem}</ol>{more}</details></article>')
        g = d["graph"]
        upd = self.A.get("updated", "")
        sec = [
            ("overview", "Overview"), ("composition", "Composition"), ("standing", "Standing"), ("atlas", "Semantic atlas"), ("themes", "Themes"),
            ("concepts", "Concepts"), ("network", "Network"), ("similarity", "Similarity"), ("people", "Authors & fields"), ("frontier", "Frontier"), ("timing", "Timing"),
        ]
        toc = " · ".join(f'<a href="#{a}">{t}</a>' for a, t in sec)
        body = f"""<div class="pagehead"><div class="kicker">Analysis</div><h1>What the corpus contains</h1>
<p class="lede">A research view of everything collected so far: what it is made of, how it clusters by meaning, which ideas recur and spread, how the web of connections is shaped, and where the edges of the known map are.</p>
<p class="small muted">Recomputed every engine run{f" (last {tm(upd, 'datetime')})" if upd else ""}. Every chart has a table view; <a href="/analysis.json">download the data</a>. Jump to: {toc}</p></div>

<section class="block" id="overview"><div class="tiles">
<div class="tile"><div class="k">Discoveries</div><b>{d['n']:,}</b><span>from {d['n_sources']} sources · {d['n_authors']:,} authors</span></div>
<div class="tile"><div class="k">Themes</div><b>{len(self.clusters)}</b><span>meaning clusters · {d['n_concepts']:,} concepts, {sum(1 for v in self.concepts.values() if len(v) >= 2):,} shared</span></div>
<div class="tile"><div class="k">Connections</div><b>{(g.get('edges') or 0):,}</b><span>the largest web holds {(g.get('giant') or 0):,} of {g.get('nodes') or 0} · mean degree {g.get('mean_degree') or 0}</span></div>
</div></section>

<section class="block" id="composition"><h2>Composition</h2>
<div class="sechead"><h3>Discoveries per week, by topic</h3></div><div class="chart" id="c-weekly"></div>
<div class="cols2"><section><h3>Evidence strength by topic</h3><p class="note">How well-supported discoveries are, graded by the reading model from what the source shows. {d['ev_n']} of {d['n']} graded.</p><div class="chart" id="c-ev"></div></section>
<section><h3>Kind of evidence</h3><p class="note">The research design behind each discovery.</p><div class="chart" id="c-etype"></div></section>
<section><h3>Novelty</h3><p class="note">The model's judgement of how much each discovery changes the field.</p><div class="chart" id="c-nov"></div></section>
<section><h3>Sources</h3><p class="note">Where discoveries come from.</p><div class="chart" id="c-src"></div></section></div></section>

{self.standing_section(d)}

<section class="block" id="atlas"><h2>Semantic atlas</h2>
<p class="note">Every discovery placed by meaning: similar ideas sit close together (a 2D layout of text embeddings that preserves nearest neighbours). Colour and shape show topic; switch to colour by evidence strength or highlight a theme. Scroll or pinch to zoom, drag to pan, click a point to open it.{f" {len(self.atlas['approx']):,} discoveries read while no embedding model answered sit beside the discoveries they are linked to, or share most words with, until they can be placed by meaning." if self.atlas.get("approx") else ""}</p>
<div class="toolbar"><div class="seg" id="atlasMode"><button data-v="topic" aria-pressed="true">Topic</button><button data-v="ev" aria-pressed="false">Evidence</button><button data-v="links" aria-pressed="false">Connectedness</button></div>
<select id="atlasCluster" aria-label="Highlight a theme"><option value="-1">Highlight a theme…</option></select><input type="search" id="atlasFind" aria-label="Highlight titles" placeholder="Highlight titles…" class="grow"></div>
<div class="atlas-wrap"><canvas id="atlasCv"></canvas><div class="atlas-zoom"><button class="iconbtn" id="azIn" aria-label="Zoom in">+</button><button class="iconbtn" id="azOut" aria-label="Zoom out">−</button><button class="iconbtn" id="azReset" aria-label="Reset view">⟲</button></div></div>
<div class="legend" id="atlasLegend"></div></section>

<section class="block" id="themes"><h2>Themes</h2>
<p class="note">Groups of discoveries that sit close in meaning (k-means on text embeddings, warm-started each run so themes keep their identity), named by the concepts most distinctive to each. The bar shows each theme's topic mix; themes that mix topics are where fields meet.</p>
<div class="clusters">{cl_cards or '<p class="muted">Themes appear once there are enough discoveries.</p>'}</div></section>

<section class="block" id="concepts"><h2>Concepts</h2>
<div class="cols2"><section><h3>Most frequent</h3><p class="note">Bar length is how many discoveries mention it; the note gives how many topics it spans.</p><div class="chart" id="c-concepts"></div></section>
<section><h3>Emerging</h3><p class="note">Concepts appearing more in the last 14 days than the 14 before (growth = (recent + 1) / (previous + 1)).</p><div id="c-emerging"></div></section></div>
<h3>Co-occurrence</h3><p class="note">How often the most frequent concepts appear in the same discovery. Dense blocks are tightly-knit vocabularies; isolated rows are concepts that travel alone.</p><div class="chart" id="c-co"></div></section>

<section class="block" id="network"><h2>Network</h2>
<div class="tiles"><div class="tile"><div class="k">Density</div><b>{(g.get('density') or 0):.4f}</b><span>share of possible links</span></div>
<div class="tile"><div class="k">Clustering</div><b>{(g.get('clustering') or 0):.2f}</b><span>avg. local coefficient</span></div>
<div class="tile"><div class="k">Isolates</div><b>{g.get('isolates') or 0}</b><span>no connections yet</span></div>
<div class="tile"><div class="k">Components</div><b>{g.get('components') or 0}</b><span>separate webs</span></div></div>
<div class="cols2"><section><h3>Relationship types</h3><p class="note">What kind of connections the engine finds. Colour is the family; line style separates members.</p><div class="chart" id="c-rel"></div></section>
<section><h3>Degree distribution</h3><p class="note">How many connections each discovery has. A long tail means a few hubs hold the web together.</p><div class="chart" id="c-deg"></div></section></div>
<div class="cols2"><section><h3>Links between topics</h3><p class="note">Count of connections between each pair of topics; the diagonal is links within a topic.</p><div class="chart" id="c-tl"></div></section>
<section><h3>Semantic affinity between topics</h3><p class="note">Cosine similarity of topic centroids: how close the territories are in meaning, regardless of explicit links.</p><div class="chart" id="c-aff"></div></section></div>
<h3>Most central discoveries</h3><p class="note">PageRank measures overall importance in the web; betweenness measures how often a discovery sits on the shortest path between others (a broker between areas).</p>
<div class="tw" tabindex="0"><table class="sortable" id="central"><thead><tr><th data-sort="text">Discovery</th><th>Topic</th><th class="n" data-sort="num">PageRank</th><th class="n" data-sort="num">Betweenness</th><th class="n" data-sort="num">Links</th></tr></thead><tbody id="centralBody"></tbody></table></div></section>

<section class="block" id="similarity"><h2>Similarity</h2><p class="note">Left: similarity between random pairs of discoveries (the background). Right: similarity of pairs the engine actually linked. Links should sit well to the right of the background; if they don't, the linking threshold is too loose.</p>
<div class="chart" id="c-sim"></div></section>

<section class="block" id="people"><h2>Authors & fields</h2><div class="cols3">
<section><h3>Most frequent authors</h3><div class="chart" id="c-auth"></div></section>
<section><h3>Fields</h3><div class="chart" id="c-fields"></div></section>
<section><h3>Techniques</h3><div class="chart" id="c-tech"></div></section>
<section><h3>arXiv categories</h3><div class="chart" id="c-cats"></div></section></div></section>

<section class="block" id="frontier"><h2>Frontier</h2><p class="note">Discoveries furthest from everything else in the corpus (lowest similarity to their nearest neighbours). These are the edges of the known map: candidates for new territory, or noise.</p>
<div class="tw" tabindex="0"><table class="sortable"><thead><tr><th data-sort="text">Discovery</th><th>Topic</th><th class="n" data-sort="num">Isolation</th></tr></thead><tbody id="frontierBody"></tbody></table></div></section>

<section class="block" id="timing"><h2>Timing</h2><p class="note">Delay between a source's publication and the engine finding it, in weeks ({d['lag_n']} with a known publication date). Short delays mean it is reading the frontier; long ones mean it is mining the archive.</p>
<div class="chart" id="c-lag"></div></section>"""
        self.page("analysis/index.html", "Analysis", body, active="/analysis/",
                  head='<script src="/assets/charts.js" defer></script>', scripts='<script src="/assets/analysis.js" defer></script>')

    # ── observatory: is it learning? ───────────────────────────
    def observatory_data(self):
        L = os.path.join(self.data, "learn")
        hist = rj(os.path.join(L, "history.json"), []) or []
        preds = rj(os.path.join(L, "predictions.json"), []) or []
        topics = [t["id"] for t in self.topics]
        tidx = self.tidx
        daily, slots = {}, defaultdict(lambda: [0] * len(topics))
        for h in hist:
            d = h["at"][:10]
            daily[d] = h
            for t, n in (h.get("slots") or {}).items():
                t = self.merged.get(t, t)
                if t in tidx:
                    slots[d][tidx[t]] += n
        days = sorted(daily)
        series = {k: [daily[d].get(k) for d in days] for k in
                  ("items", "links", "answered", "open", "cross_share", "giant_share", "taste_auc", "triage_auc", "mean_value", "brier")}
        weeks = defaultdict(lambda: defaultdict(list))
        for it in self.items.values():
            if it.get("novelty") is not None and it["topic"] in tidx:
                weeks[it["topic"]][week(it["date"])].append(it["novelty"])
        allw = sorted({w for t in weeks.values() for w in t})
        saturation = [{"topic": t["name"], "g": i,
                       "values": [round(sum(weeks[t["id"]][w]) / len(weeks[t["id"]][w]), 3) if weeks[t["id"]].get(w) else None for w in allw]}
                      for i, t in enumerate(self.topics)]
        graded = [p for p in preds if p["status"] in ("hit", "miss")]
        buckets = []
        for lo in (0, 0.2, 0.4, 0.6, 0.8):
            b = [p for p in graded if lo <= p["confidence"] < lo + 0.2 or (lo == 0.8 and p["confidence"] == 1)]
            if b:
                buckets.append({"conf": round(sum(p["confidence"] for p in b) / len(b), 3),
                                "hit": round(sum(p["status"] == "hit" for p in b) / len(b), 3), "n": len(b), "lo": lo})
        brier = round(sum((p["confidence"] - (p["status"] == "hit")) ** 2 for p in graded) / len(graded), 3) if graded else None
        arms = [{"topic": self.tmap[a["topic"]]["name"], "g": tidx[a["topic"]], "q": a["query"], "origin": a["origin"],
                 "pulls": a["pulls"], "value": a.get("value"), "status": a["status"], "earned": a.get("earned", 0)}
                for a in (self.bandit.get("arms") or {}).values() if a["topic"] in tidx and a["status"] != "orphaned"]
        arms.sort(key=lambda a: (-(a["value"] or 0), -a["pulls"]))
        atlas = self.atlas_pos
        dayidx = {d: i for i, d in enumerate(sorted({it["date"] for it in self.items.values()}))}
        tl_days = sorted(dayidx)
        tl_nodes, keep = [], {}
        for it in sorted(self.items.values(), key=lambda it: it["added"]):
            if it["id"] in atlas:
                keep[it["id"]] = len(tl_nodes)
                tl_nodes.append([atlas[it["id"]][0], atlas[it["id"]][1], tidx.get(it["topic"], 0), dayidx[it["date"]], it["title"], self.url(it)])
        rels = list(RELATIONS)
        tl_links = [[keep[l["id"]], keep[it["id"]], rels.index(l["relation"]) if l["relation"] in rels else len(rels) - 1]
                    for it in self.items.values() for l in it.get("links", [])
                    if not l.get("back") and it["id"] in keep and l["id"] in keep]
        runs = [{"at": h.get("at"), "cand": h.get("candidates"), "pass": h.get("passed_triage"), "add": h.get("added"),
                 "links": h.get("links"), "calls": h.get("calls")} for h in (self.state.get("history") or [])]
        return {
            "topics": [{"name": t["name"], "g": i} for i, t in enumerate(self.topics)],
            "relations": [{"label": RELATIONS[r][0], "fam": RELATIONS[r][1]} for r in rels],
            "days": days, "series": series, "slots": [slots[d] for d in days],
            "weeks": allw, "saturation": saturation, "calibration": buckets, "brier": brier,
            "predictions": sorted(preds, key=lambda p: p["made"], reverse=True)[:40], "arms": arms,
            "timelapse": {"days": tl_days, "nodes": tl_nodes, "links": tl_links}, "runs": runs,
        }

    # ── the learned search policy (reinforcement learning) ─────
    def policy_section(self):
        pv = rj(os.path.join(self.data, "learn", "policy_view.json"), None)
        if not pv:
            return ('<section class="obs" id="policy"><h2>How it learns where to look</h2><p class="muted">The learned search policy '
                    'starts logging decisions on the next engine run.</p></section>')
        self.write("policy.json", jdump(pv))
        return f"""<section class="obs" id="policy"><h2>How it learns where to look</h2>
<p class="note">Choosing what to search is a reinforcement-learning problem: each query is an action, and its reward is what its discoveries turn out to be worth.
A <b>contextual bandit</b> (Bayesian linear model, Thompson sampling) predicts each query's reward from its meaning, topic, origin and how explored its region already is,
so new queries proposed by the model are rated before they are tried. Rewards blend a calibrated early estimate into each discovery's settled value as it matures, plus a
<b>curiosity bonus</b> (weight {pv.get('beta_int', 0.25)}) for sparse regions and for topics where the reward model is still learning. Every choice logs its probability, so
alternative strategies can be scored on the same history (<b>off-policy evaluation</b>).</p>
<div class="tiles" id="pol-tiles"></div>
<div class="cols2"><section><h3>Which strategy would have done best?</h3><p class="note">Estimated reward per decision, with 90% intervals (self-normalised importance sampling; each decision judged by a model fitted only on earlier ones). Overlapping intervals mean no clear winner yet.</p><div class="chart" id="p-ope"></div></section>
<section><h3>Reward per run</h3><p class="note">Extrinsic: what discoveries are worth (early estimates firm up over {self.params.get('learning', {}).get('maturity_days', 5)} days). Intrinsic: the curiosity bonus. Error: how far the model's expectation was from the result.</p><div class="chart" id="p-reward"></div></section>
<section><h3>Exploration</h3><p class="note">Share of choices that were not the model's current favourite, and how spread out its choice probabilities were (1 = uniform). Both should fall as it learns, but not to zero.</p><div class="chart" id="p-explore"></div></section>
<section><h3>Learning progress by topic</h3><p class="note">How much the reward model's error has fallen in each topic. Topics where it is still improving earn a curiosity bonus.</p><div class="chart" id="p-lp"></div></section></div>
<h3>What it believes about each query</h3><p class="note">Expected reward with ±2 standard deviations. Wide bars are uncertain (worth exploring); arms confidently below their topic's best are retired. ◆ proposed by the model, ● learned from reflection, ○ seed.</p>
<div class="toolbar"><select id="p-topic" aria-label="Topic"></select><label class="small muted"><input type="checkbox" id="p-retired"> Show retired</label></div>
<div class="chart" id="p-arms"></div>
<h3>What the model has learned</h3><p class="note">Coefficients of the reward model for the interpretable features (the remaining {24} capture query meaning).</p><div id="p-coef"></div>
<h3>Recent decisions</h3><div class="tw" tabindex="0" style="max-height:420px;overflow:auto"><table class="sortable"><thead><tr><th data-sort="text">When</th><th>Topic</th><th data-sort="text">Query</th><th class="n" data-sort="num">Probability</th><th class="n" data-sort="num">Expected</th><th class="n" data-sort="num">Reward</th><th>Kind</th></tr></thead><tbody id="p-recent"></tbody></table></div>
</section>"""

    # ── runs: history, logs, the next scheduled turn ───────────
    @staticmethod
    def _dt(iso):
        try:
            return datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        except ValueError:
            return None

    def _slot_before(self, t):
        """The scheduled time at or before t (UTC), or None."""
        sc = self.schedule or {}
        if not sc.get("hours"):
            return None
        for back in range(0, 49):
            h = t - timedelta(hours=back)
            if h.hour in sc["hours"]:
                for mi in sorted(sc["minutes"], reverse=True):
                    cand = h.replace(minute=mi, second=0, microsecond=0)
                    if cand <= t:
                        return cand
        return None

    def cfg_budget(self):
        return self.params.get("budget") or {}

    def run_summary(self):
        """What the client needs to predict the next run: the schedule, plus how late and how long runs usually are."""
        hist = self.state.get("history") or []
        delays, secs = [], []
        for r in hist[-30:]:
            if r.get("secs"):
                secs.append(r["secs"])
            st = self._dt(r.get("started"))
            if r.get("trigger") == "schedule" and st:
                sl = self._slot_before(st)
                if sl:
                    delays.append((st - sl).total_seconds() / 60)
        med = lambda v: sorted(v)[len(v) // 2] if v else None
        last = hist[-1] if hist else {}
        return {"sched": self.schedule, "last": last.get("at"), "lastAdded": last.get("added"),
                "delay": round(med(delays)) if delays else None, "nDelay": len(delays), "secs": med(secs)}

    def runs_page(self):
        hist = self.state.get("history") or []
        keep = ("at", "mode", "cap", "alloc", "spent", "value", "tuning", "banked", "bank_used", "triage_rescored", "triage_flipped", "triage_unscored", "evidence_judged_yes", "evidence_judged_no",
                "links_dropped", "read_full_text", "read_abstract", "question_searches", "questions_dormant", "questions_reshaped", "questions_retired", "questions_watched", "question_reads", "migrated", "dup_corpus", "dup_batch", "gated_on", "gated_off", "link_pairs", "started", "secs", "trigger", "gh_url", "added", "candidates", "passed_triage", "links", "calls", "retries",
                "budget_hit", "resolved", "authority_checked", "authority_found", "notices_checked", "notices_found", "citations_checked", "read_failed", "corpus", "stages", "skipped", "sources", "models")
        runs = [{k: r.get(k) for k in keep if r.get(k) not in (None, {}, "")} for r in hist]
        for r in runs:
            if r.get("gh_url") and not safe_url(r["gh_url"]).startswith("https://github.com/"):
                r.pop("gh_url")
        has_log = {l.get("at") for l in self.runlog}
        for r in runs:
            r["log"] = r["at"] in has_log
        selfman = self.state.get("selfman") or {}  # written by the engine each run (engine/autotune.py)
        self.write("runs.json", jdump({"summary": self.run_summary(), "runs": runs, "self": selfman,
                                       "cap": self.cfg_budget().get("max_llm_calls_per_run", 90), "max_items": self.cfg_budget().get("max_new_items_per_run", 10)}))
        self.write("runlog.json", jdump(self.runlog))
        sc = self.schedule or {}
        every = ""
        if sc.get("full"):
            m0 = sc["minutes"][0]
            every = (f"{len(sc['hours'])} times a day: full runs at {', '.join(f'{h:02d}:{m0:02d}' for h in sc['full'])} UTC, "
                     f"just after arXiv's daily announcement and half a day later, and lighter search-only runs in between")
        elif sc.get("hours") and len(sc["hours"]) > 1:
            gaps = {b - a for a, b in zip(sc["hours"], sc["hours"][1:])}
            every = f"every {gaps.pop()} hours" if len(gaps) == 1 else f"{len(sc['hours'])} times a day"
        elif sc.get("hours"):
            every = "once a day"
        when = (every if sc.get("full") else f"{every}, at {', '.join(f':{m:02d}' for m in sc['minutes'])} past the hour (UTC)") if sc.get("minutes") else (f"on the schedule <code>{E(sc.get('cron', '?'))}</code>" if sc else "on demand")
        body = f"""<div class="pagehead"><div class="kicker">Runs</div><h1>Every turn of the loop</h1>
<p class="lede">The engine runs on GitHub Actions {when}. Each run gathers candidates, reads the best, links them into the corpus and learns from what happened. Here is what each run did, how long it took, its log, and when the next one is due.</p></div>
<section class="block" id="next"><div class="runstatus" id="runStatus"><p class="muted">Loading…</p></div></section>
<section class="block" id="overview"><div class="tiles" id="runTiles"></div></section>
{self.recovery_panel()}
<section class="block" id="self"><h2>How it manages itself</h2>
<p class="note">No extra model calls: each run measures what every kind of optional work produced per call, and splits the next run's call budget so the best-paying work is funded first. Light runs bank calls they don't need for the next full run. A few thresholds tune themselves from labels the engine produces anyway, each within fixed bounds.</p>
<div class="grid2"><div><h3>Budget by value per call</h3><div id="selfPlan"></div></div><div><h3>Self-tuned settings</h3><div id="selfTune"></div></div></div>
<h3>Recent adjustments</h3><div id="selfHist"></div></section>
<section class="block" id="trends"><h2>Trends</h2>
<div class="cols2"><section><h3>Discoveries per run</h3><p class="note">New discoveries added (cap {self.cfg_budget().get('max_new_items_per_run', 10)} per run).</p><div class="chart" id="r-added"></div></section>
<section><h3>Funnel</h3><p class="note">Candidates found, how many passed triage, and how many were added.</p><div class="chart" id="r-funnel"></div></section>
<section><h3>Duration</h3><p class="note">Minutes per run, split by stage (stage timings are recorded from December 2026 on).</p><div class="chart" id="r-dur"></div></section>
<section><h3>Model calls</h3><p class="note">API calls per run against the hard cap of {self.cfg_budget().get('max_llm_calls_per_run', 90)}.</p><div class="chart" id="r-calls"></div></section>
<section><h3>Where candidates came from</h3><p class="note">New candidates by source, over the runs shown.</p><div class="chart" id="r-src"></div></section>
<section><h3>Where the time goes</h3><p class="note">Average minutes per stage.</p><div class="chart" id="r-stage"></div></section></div></section>
<section class="block" id="log"><h2>Run log</h2><p class="note">Newest first. Open a run to read its console log (secrets are scrubbed before saving; the full log is on GitHub Actions).</p>
<div class="toolbar"><div class="seg" id="runFilter"><button data-v="all" aria-pressed="true">All runs</button><button data-v="warn" aria-pressed="false">With warnings</button><button data-v="schedule" aria-pressed="false">Scheduled</button><button data-v="manual" aria-pressed="false">Manual</button></div>
<span class="grow"></span><button class="btn ghost sm" id="runCsv">Export CSV</button></div>
<div id="runList"></div></section>"""
        self.page("runs/index.html", "Runs", body, desc="Run history, logs and the next scheduled run of the curiosity engine.", active="/observatory/",
                  head='<script src="/assets/charts.js" defer></script>', scripts='<script src="/assets/runs.js" defer></script>')

    def health_panel(self):
        """The engine's own health check (engine/health.py), at the top of the Observatory."""
        h = rj(os.path.join(self.data, "health.json"), {}) or {}
        if not h:
            return ""
        when = tm(h["checked"]) if h.get("checked") else ""
        if h.get("ok"):
            return (f'<div class="health ok" role="status"><span class="hmark" aria-hidden="true">✓</span><div><b>Engine health: all clear</b>'
                    f'<span class="muted small"> · checked {when} over the last {h.get("runs_seen", 0)} runs</span></div></div>')
        # What needs attention reads as a short list; the log lines behind each (model errors, ids) fold away beneath it.
        probs = h.get("problems") or []
        items = "".join(f'<li>{E(p["title"])}</li>' for p in probs)
        detail = "".join(f'<li><b>{E(p["title"])}.</b> {E(p["detail"])}</li>' for p in probs if p.get("detail"))
        return (f'<div class="health warn" role="status"><span class="hmark" aria-hidden="true">!</span><div><b>Engine health: needs attention</b>'
                f'<span class="muted small"> · {len(probs)} {"thing" if len(probs) == 1 else "things"} · checked {when}</span><ul>{items}</ul>'
                + (f'<details class="hdetail"><summary>What the run logs say</summary><ul class="small">{detail}</ul></details>' if detail else "")
                + '</div></div>')

    def recovery_panel(self):
        run = self.state.get("last_run") or {}
        recovery = run.get("recovery")
        if recovery is None:
            return ""
        adversarial = [q for q in self.questions if q.get("adversarial")]
        projects = sum(bool(project_signals(it)) for it in self.items.values())
        reports = sum(len(exp.get("results") or []) for exps in self.experiments.values() for exp in exps)
        return (f'<section class="obs"><h2>Research recovery & replication</h2><p>'
                f'<b>{recovery.get("pending", 0)}</b> reads pending · <b>{recovery.get("needs_review", 0)}</b> need review · '
                f'<b>{run.get("vec_backlog", 0)}</b> primary embeddings pending · <b>{run.get("question_backlog", 0)}</b> question matches pending.</p>'
                f'<p><b>{run.get("secondary_indexed", 0)}</b> notes indexed for independent lexical retrieval. '
                'This index does not supply semantic links, map coordinates or novelty.</p>'
                f'<p><b>{projects}</b> projects · <b>{len(adversarial)}</b> claim-specific adversarial searches · '
                f'<b>{sum(len(v) for v in self.experiments.values())}</b> registered replication plans · '
                f'<b>{reports}</b> operator-reported results. <a href="/questions/">Review research questions</a>.</p></section>')

    def observatory(self):
        d = self.observatory_data()
        self.write("observatory.json", jdump(d))
        s = d["series"]
        last = lambda k: next((v for v in reversed(s.get(k) or []) if v is not None), None)
        learned = sum(1 for a in d["arms"] if a["origin"] == "learned")
        graded = [p for p in d["predictions"] if p["status"] in ("hit", "miss")]
        hits = sum(p["status"] == "hit" for p in graded)
        tauc, triauc = last("taste_auc"), last("triage_auc")
        fmt = lambda v: f"{v:.2f}" if isinstance(v, (int, float)) else "—"
        runs = d["runs"]
        tot = lambda k: sum((r.get(k) or 0) for r in runs)
        tiles = (f'<div class="tile"><div class="k">Discoveries</div><b>{len(self.items):,}</b><span>in {len(d["timelapse"]["days"])} days · {len(runs)} recent runs</span></div>'
                 f'<div class="tile"><div class="k">Learned taste</div><b>{fmt(tauc)}</b><span>AUC · LLM triage {fmt(triauc)}</span></div>'
                 f'<div class="tile"><div class="k">Queries invented</div><b>{learned}</b><span>of {len(d["arms"])} it searches with</span></div>'
                 f'<div class="tile"><div class="k">Predictions</div><b>{hits}/{len(graded)}</b><span>came true · Brier {fmt(d["brier"])}</span></div>'
                 f'<div class="tile"><div class="k">Yield</div><b>{(tot("add") / tot("cand") * 100 if tot("cand") else 0):.0f}%</b><span>of candidates kept (recent runs)</span></div>')
        body = f"""<div class="pagehead"><div class="kicker">Observatory</div><h1>Watching the engine learn</h1>
<p class="lede">The language models are frozen; what learns is the engine's judgment: where it looks, what it keeps, and what it expects. These charts show whether that judgment is improving.</p>
<p class="small"><a href="/runs/">Run history, logs and the next scheduled run →</a></p></div>
{self.health_panel()}
<div class="tiles">{tiles}</div>

<section class="obs" id="timelapse-sec"><h2>Time-lapse</h2>
<p class="note">Every discovery placed by meaning: similar ideas sit close together. Press play to watch the map fill in, day by day. Lines are the connections it found.</p>
<div class="tl"><canvas id="tl"></canvas><div id="tltip" class="tip-sm"></div>
<div class="tl-hud"><span id="tlDate"></span><span id="tlCount"></span></div></div>
<div class="tl-controls"><button id="tlPlay">▶ Play</button><input id="tlTime" type="range" min="0" max="0" value="0" aria-label="Day"><span class="legend-inline" id="tlLegend"></span></div></section>

<section class="obs"><h2>The funnel</h2><p class="note">Each run: candidates gathered → passed triage → kept as discoveries, plus connections made and API calls used.</p>
<div class="chart" id="c-funnel"></div></section>

<section class="obs"><h2>Is its taste improving?</h2>
<p class="note">A small model learns, from the engine's own history, which candidates turn out to matter (gain links, bridge topics, feed questions, add something new). Scored on discoveries it hasn't seen (AUC: 0.5 is a coin flip, 1.0 is perfect), against the LLM's triage scores on the same items. Once it beats chance, it is blended into what the engine keeps.</p>
<div class="chart" id="c-taste"></div></section>

<section class="obs"><h2>Where it chooses to look</h2>
<p class="note">Each search query is an arm of a bandit. Queries whose discoveries prove valuable get searched more; weak ones rest; reflections invent new ones. Bars show the share of each day's searches per topic.</p>
<div class="chart" id="c-attention"></div><div id="arms"></div></section>

{self.policy_section()}

<section class="obs"><h2>Does it know what it knows?</h2>
<p class="note">Reflections make dated predictions with a stated confidence; later runs grade them. A calibrated engine's 70% predictions come true about 70% of the time, so dots sit near the diagonal. Lower Brier score is better (0.25 = always saying 50%).</p>
<div class="chart" id="c-calib"></div><div id="preds"></div></section>

<section class="obs"><h2>Saturation</h2>
<p class="note">Average novelty of each week's discoveries per topic (how far each sits from everything already known). A falling line means the territory is getting mapped; a jump means something genuinely new arrived.</p>
<div class="chart smalls" id="c-sat"></div></section>

<section class="obs"><h2>Integration</h2>
<p class="note">Is the knowledge joining up? Share of connections that cross topics, and share of discoveries in the largest connected web.</p>
<div class="chart" id="c-integ"></div></section>

<section class="obs"><h2>Growth</h2><div class="chart smalls" id="c-growth"></div></section>"""
        self.page("observatory/index.html", "Observatory", body, active="/observatory/",
                  head='<script src="/assets/charts.js" defer></script>', scripts='<script src="/assets/observatory.js" defer></script><script src="/assets/policy.js" defer></script>')

    # ── methods, data, saved, settings ─────────────────────────
    def legal(self):
        """Acknowledgements, sources, licences and disclaimers. Deliberately static: edit the text here."""
        body = LEGAL_HTML
        self.page("legal/index.html", "Legal & acknowledgements", f'<div class="wrap">{body}</div>', desc="Sources, acknowledgements, licences and disclaimers.")

    def methods(self):
        P = self.params
        m = self.state.get("models", {}) or (P.get("models") and {k: v[0] for k, v in P["models"].items()}) or {}
        b, lk, rf, ln, src = P.get("budget") or {}, P.get("linking") or {}, P.get("reflection") or {}, P.get("learning") or {}, P.get("sources") or {}
        rw = ln.get("reward_weights") or {}
        mo = self.params.get("modes") or {}
        pn = (P.get("persona") or self.config_persona()).get("name")
        persona_line = (f"{pn} is the name this engine writes under. Its daily thoughts, notes to itself and the first-person observations on the map "
                        "are generated by the same language models that read the papers, in the same calls (a persona costs no extra calls). "
                        f"{pn} is not a person and has no experiences; the voice is a way of showing what the engine is attending to, what it doubts "
                        "and what it has changed its mind about. The state shown on the map is computed from its records, not written by a model."
                        ) if pn else "The engine writes in a neutral voice."
        um = Counter(it.get("understand_model") for it in self.items.values() if it.get("understand_model"))
        steps = [
            ("Plan", "", f"A contextual Thompson-sampling policy picks one query per topic plus {ln.get('exploit_slots', 1)} exploit slot(s). Open questions steer the search: {(mo.get('full') or {}).get('questions_per_run', b.get('questions_per_run', 3))} are searched in each full run and {(mo.get('light') or {}).get('questions_per_run', b.get('questions_per_run', 3))} in each light run, least recently searched first, and their candidates are read before general ones, up to {round(100 * float(b.get('question_share', 0.34)))}% of a run's reads (rounded up), so what it happens to be asking does not set the library's course. A question searched {b.get('question_dormant_after', 8)} times without judged evidence is reworded once in the vocabulary research uses (the old wording is kept and shown); if the new wording also finds nothing in as many searches, an owner's question is retired and one the engine asked itself rests. A question with some evidence that finds no more in as many searches is written up with what it has, as a partial answer. The owner's answered questions keep watching: {b.get('questions_watched_per_run', 1)} takes a search turn each run, and once as much new evidence again has come in, the answer is written afresh and the earlier one kept."),
            ("Gather", "", f"arXiv API ({(src.get('arxiv') or {}).get('per_query', 6)}/query, half by relevance and half newest, so searches stay on topic without missing new work), OpenAlex search for published journal and conference papers from the last six years ({(src.get('openalex') or {}).get('per_question', 4)} per question search, {(src.get('openalex') or {}).get('per_query', 3)} per topic search), Semantic Scholar recommendations of papers like each topic's most valued discoveries (full runs), Hacker News via Algolia (≥{(src.get('hackernews') or {}).get('min_points', 20)} points, last 60 days), public GitHub projects for topic searches (≥{(src.get('github') or {}).get('min_stars', 10)} stars, pushed in the last {(src.get('github') or {}).get('active_days', 365)} days, no forks, archives, templates, link lists or paper lists; matched on name, description, topics and README by the query's topic words, then adjacent pairs of them; read from their README, with install, licence and citation sections left out) public Hugging Face models and datasets for topic searches (≥{(src.get('huggingface') or {}).get('min_likes', 5)} likes, updated in the last {(src.get('huggingface') or {}).get('active_days', 365)} days, found by name and then by the Hub's full-text search over cards (≥{(src.get('huggingface') or {}).get('min_likes_text', 1)} like), each about at least two of the query's topic words; no quantised or re-uploaded copies of other models, adult content or models stripped of their safeguards; read from their cards), slots of their own, after the papers, for projects, models and datasets that passed triage ({(mo.get('full') or {}).get('build_slots', 2)} in each full run and {(mo.get('light') or {}).get('build_slots', 1)} in each light run; one picked on merit counts toward them, and a second source comes before a second of the same kind), and, on full runs, new work by the makers of the most valued projects, models and datasets, Wikipedia for questions, and topic RSS/Atom feeds. Every URL is deduplicated against everything seen."),
            ("Triage", "triage", f"A small model scores each candidate's content 0–10 for novelty × substance × relevance. The engine then adjusts that score for how current the work is: no change for the first {(P.get('currency') or {}).get('grace_months', 6)} months, a growing deduction for older work (at most {(P.get('currency') or {}).get('max_penalty', 2.5)} points) that is won back by citations in the last two years or a field-weighted impact of {(P.get('currency') or {}).get('fwci_at', 2)}× or more, a small bonus for the last {(P.get('currency') or {}).get('fresh_days', 45)} days, and half the deduction for evidence on an open question. ≥{b.get('triage_threshold', 6)} after the adjustment passes. OpenAlex searches the last three years first and reaches back six only when a query finds too little. Candidates it skips are asked about again, and if the fast models fail on most of a run, the strongest model scores a shortlist; the strongest model then re-scores the shortlist near the bar, because a benchmark on live candidates showed fast models rank only moderately like it (rank correlation about 0.65). Survivors are embedded so the learned taste model can re-rank them once it beats chance. It has been trained on papers, so until the library holds {b.get('build_taste_until', 20)} projects, models and datasets it ranks them as average and triage decides. Picks a run had no time left to read (a slow day for the models) are offered to the next run's triage, twice at most, instead of being lost."),
            ("Understand", "understand", f"A larger model reads the paper's full text where arXiv has an HTML version (up to {b.get('fulltext_chars', 14000):,} characters: results, limitations and methods first; related work and references dropped), otherwise the abstract, and writes a structured research note: research question, method, findings with numbers, evidence type and strength, limitations, novelty, concepts, techniques and fields. It is told to take findings from the results, not the abstract's claims. Older notes read from abstracts are re-read from full text, a few per run."),
            ("Embed", "embed", "Title, summary, significance and concepts are embedded as one vector per discovery."),
            ("Connect", "understand", f"Each new discovery's {lk.get('max_links_per_item', 4)} nearest neighbours in meaning above the {ordinal(float(lk.get('pair_quantile', 0.93)) * 100)} percentile of all pairs' similarity, and its nearest discovery in another domain above the {ordinal(float(lk.get('cross_quantile', 0.85)) * 100)}, are put to the model, in a fixed shuffled order and without their scores: similarity only chooses which pairs are asked. A pair once linked is not asked again, so links do not flip from run to run. A link counts only when a model of another family, shown the pair blind among pairs the first model turned down, finds a link of the same kind; the rest are kept on the discovery's page as not counted. A link is kept only if it contradicts, extends, applies, independently supports a specific claim, or is an analogy across fields; sharing a topic or technique is not a link."),
            ("Match", "embed + understand", f"Similarity (≥{lk.get('question_match', 0.35)}) or being found while chasing a question only proposes a discovery as evidence; the model then judges whether it really bears on the question, and whether it points toward yes, no, or is a partial result or method. Rejected near-misses are remembered."),
            ("Digest", "understand", "A daily editor's note connects the day's finds."),
            ("Reflect", "reflect", f"Every {rf.get('every_days', 3)} days, and sooner (at most every {rf.get('min_hours', 12)} hours) when a question is answered or goes quiet or a prediction is graded, a reasoning model reads the recent corpus, writes an essay on themes and tensions, proposes questions that papers in the coming weeks could plausibly bear on (at most one long shot). Questions grow out of puzzles the engine records without any model call (tensions between discoveries, its most surprising finds, evidence that cut against its own questions) and come in four kinds: can it be done, why does it work, which conflicting result holds, and where does it break. Each says what result would settle it. It learns from questions that went quiet and from graded predictions, invents search queries from the bandit's performance table, and makes dated predictions."),
            ("Answer", "reflect", f"A question with ≥{rf.get('evidence_to_resolve', 3)} pieces of judged evidence gets a written answer with a stated confidence and follow-up questions."),
            ("Authority", "", "No model calls: each paper is looked up in OpenAlex by DOI or arXiv id for its publication status, venue, citations, field-weighted impact, open access and retraction flags; records refresh every 21 days."),
            ("Manage itself", "", "No model calls: the run's calls are split across optional work by measured value per call (best-paying first; light runs bank what they don't need for the next full run), and link closeness, evidence closeness, the triage re-check and the question pause point adjust within fixed bounds from the run's own outcomes. See the Runs page."),
            ("Analyse & learn", "", "No model calls: values are assigned, the bandit and taste model update, predictions are graded, and the atlas, themes, neighbours and network metrics are recomputed."),
        ]
        steps_html = "".join(f'<li><b>{E(n)}</b>{f" <code>{E(m.get(r, r))}</code>" if r else ""}<br><span class="muted">{E(t)}</span></li>' for n, r, t in steps)
        box = lambda x, y, w, t, sub, ai=False: (f'<rect class="bx{" ai" if ai else ""}" x="{x}" y="{y}" width="{w}" height="46" rx="10" stroke-width="1.5"/>'
                                                  f'<text x="{x + w / 2}" y="{y + 20}" text-anchor="middle">{t}</text><text class="sub" x="{x + w / 2}" y="{y + 35}" text-anchor="middle">{sub}</text>')
        arrow = lambda x1, y1, x2, y2: f'<path class="ar" d="M{x1},{y1} L{x2},{y2}" stroke-width="1.5" marker-end="url(#ah)"/>'
        flow = ('<svg class="flow" viewBox="0 0 900 190" role="img" aria-label="Pipeline"><defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
                '<path d="M0,0 L10,5 L0,10z" style="fill:var(--ink-3)"/></marker></defs>'
                + box(10, 20, 100, "Plan", "bandit") + arrow(110, 43, 130, 43) + box(130, 20, 100, "Gather", "open sources") + arrow(230, 43, 250, 43)
                + box(250, 20, 100, "Triage", "small model", True) + arrow(350, 43, 370, 43) + box(370, 20, 110, "Understand", "research note", True) + arrow(480, 43, 500, 43)
                + box(500, 20, 100, "Embed", "vectors", True) + arrow(600, 43, 620, 43) + box(620, 20, 110, "Connect", "name relations", True) + arrow(730, 43, 750, 43)
                + box(750, 20, 140, "Match & digest", "questions · daily", True)
                + box(130, 120, 150, "Analyse & learn", "values · bandit · taste") + box(330, 120, 140, "Reflect", "every few days", True)
                + box(520, 120, 140, "Answer", "when evidence piles up", True) + box(710, 120, 180, "Publish", "commit · rebuild site")
                + '<path class="ar" d="M820,66 V95 H205 V118" stroke-width="1.5" marker-end="url(#ah)"/>' + arrow(280, 143, 328, 143) + arrow(470, 143, 518, 143) + arrow(660, 143, 708, 143)
                + '<path class="ar" d="M205,166 V182 H60 V68" stroke-width="1.5" stroke-dasharray="4 4" marker-end="url(#ah)"/><text class="sub" x="70" y="178">feedback: what proved valuable</text></svg>')
        rels = "".join(f'<li>{self.rel_mark(k)} {E(v[3])}</li>' for k, v in RELATIONS.items())
        rub = "".join(f'<tr><td><b>{s.title()}</b></td><td>{E(STRENGTH_HELP[s])}</td></tr>' for s in reversed(STRENGTH))
        runs = (self.state.get("history") or [])[::-1]
        run_rows = "".join(f'<tr><td data-v="{E(r.get("at", ""))}">{tm(r.get("at", ""), "datetime")}</td><td class="n">{r.get("candidates", "")}</td><td class="n">{r.get("passed_triage", "")}</td>'
                           f'<td class="n">{r.get("added", "")}</td><td class="n">{r.get("links", "")}</td><td class="n">{r.get("calls", "")}</td></tr>' for r in runs[:120])
        models = "".join(f'<tr><td>{E(r)}</td><td><code>{E(n)}</code></td></tr>' for r, n in m.items())
        um_rows = "".join(f'<tr><td><code>{E(k)}</code></td><td class="n">{v}</td></tr>' for k, v in um.most_common())
        topics = "".join(f'<tr><td>{self.chip(t["id"])}</td><td>{E(", ".join(t.get("queries") or []))}</td><td>{len(t.get("feeds") or [])}</td></tr>' for t in self.topics)
        reward = " + ".join(f"{v} × {k}" for k, v in rw.items()) or "links, bridges, evidence, answers, novelty, uptake"
        body = f"""<div class="split"><article>
<div class="pagehead"><div class="kicker">Methods</div><h1>How this corpus is made</h1>
<p class="lede">Everything here is produced by an automated pipeline that runs every four hours on GitHub Actions, reads open sources, and thinks with models served by NVIDIA. This page documents each step, its parameters, and its limits, so the corpus can be read critically.</p></div>
<section id="voice"><h2>Voice</h2><p>{E(persona_line)}</p></section>
<section id="pipeline"><h2>Pipeline</h2><div class="figure">{flow}</div><ol class="steps">{steps_html}</ol></section>
<section id="models"><h2>Models</h2><p class="note">Current model per role. Each role lists fallbacks; a model that is unavailable or keeps failing is skipped automatically. One that NVIDIA reports unavailable for a week is retired to the end of its list and re-checked once a day, so it returns by itself when it answers again.</p>
<div class="tw" tabindex="0"><table><thead><tr><th>Role</th><th>Model</th></tr></thead><tbody>{models}</tbody></table></div>
{f'<h3>Notes written per model</h3><div class="tw" tabindex="0"><table><thead><tr><th>Model</th><th class="n">Discoveries</th></tr></thead><tbody>{um_rows}</tbody></table></div>' if um_rows else ''}</section>
<section id="scrutiny"><h2>Checking against the literature</h2><p>No model calls are involved. Every month each published paper's DOI is checked in Crossref for corrections, retractions and expressions of concern, including the Retraction Watch database. A retracted paper is flagged on its page and stops counting as evidence for any question. Once a discovery is three weeks old, Semantic Scholar is asked who cites it, why (background, method or result), whether the citation is influential, and the sentence it appears in. The sentences from papers citing it for its results are shown on its page and given to the model when it judges whether the discovery bears on a question, so evidence rests partly on what other researchers wrote about it.</p></section>
<section id="appraisal"><h2>Appraisal</h2><p>Each discovery's evidence is graded by the reading model from what the source text shows. Most sources are read from their abstract, so grades are conservative and provisional.</p>
<div class="tw" tabindex="0"><table><thead><tr><th>Strength</th><th>Meaning</th></tr></thead><tbody>{rub}</tbody></table></div>
<p>Novelty is judged on a four-step scale (incremental, notable, significant, landmark) with a one-line rationale. Separately, the engine measures <em>distance from the corpus</em>: one minus the similarity to the nearest earlier discovery.</p></section>
<section id="relations"><h2>Relationships</h2><p>When two discoveries are close in meaning, the model names how they relate, or rejects the pair as superficial:</p><ul class="plain">{rels}</ul>
<h3 id="words">Same word, different meaning</h3>
<p>A shared term is not a relationship. “Coherence” is a property of light in optics and means regions changing together in climate records; a link drawn on the word alone would look like a discovery and be nothing. Four things guard against it:</p>
<ul class="plain"><li><b>Pairs are proposed by meaning, not vocabulary.</b> Each discovery is embedded as a whole (title, summary, significance and concepts), so two papers that share a phrase but not a subject usually sit far apart and are rarely put to the model as a pair.</li>
<li><b>The linking model is told a shared word is not a link.</b> A shared topic, technique or term is rejected; an analogy needs the same mechanism in both fields, named in its note. It is told to favour precision, and most close pairs get no link.</li>
<li><b>Uncharted connections must name the mechanism.</b> Each states what links the two ideas, how to test it, and the strongest reason it may be wrong, including that it may be a shared word rather than a shared mechanism.</li>
<li><b>Rising fields are counted within the source's own fields.</b> An idea is counted only among papers whose main topic is in one of the OpenAlex fields of the discovery it came from (OpenAlex files each paper under up to three topics, each in one of 26 fields; if it has none, the commonest field in the discovery's domain), and only discoveries from those fields are listed with it. A paper on brain-to-brain synchrony filed under Psychology and Neuroscience is counted in both; optics stays out of a climate paper's count.</li></ul>
<p>What this does not catch: two families agreeing is not proof, since they learnt from overlapping text and can share a mistake, and a connection both miss is never found; and one field can hold more than one sense of a phrase (spatial coherence of ground motion in seismology and of climate change across regions are both Earth sciences).</p>
{self.link_evidence()}</section>
<section id="front"><h2>The front page</h2><p>The <a href="/today/">front page</a> leads with the strongest discovery of the last {self.FRONT_DAYS} days with new ones, by a fixed rule rather than an editor: novelty (landmark 3, significant 2, notable 1, incremental 0) plus the strength of its evidence (strong 2, moderate 1.2, preliminary 0.5, anecdotal 0), half a point for being read in full text, 0.4 for each confirmed connection (up to two), and its triage score out of 10, divided by 10. Retracted work never leads. The four stories under the lead are the next strongest, taken so that no domain has a second story before every domain in the pool has one; ties go to the newest. A discovery's value (below) would be the better measure, but it is only settled five days after arrival, so the newest have none yet. The pulse counts what was read here: the share with a connection counts discoveries at either end of a confirmed link, and "rising fastest" is the growth of a phrase's share of its field's papers, from OpenAlex, as on the <a href="/horizon/">Horizon</a>.</p></section>
<section id="value"><h2>Value & learning</h2><p>Five days after arriving, a discovery is scored by what happened next: <code>{E(reward)}</code>. Uptake is how the wider research community has taken the work up, judged against work of its own field and year (OpenAlex's citation percentile, plus a little for each influential citation; stars or likes for projects, models and datasets); work under a year old has had no time to be cited and is never scored below neutral for it. It is there so that the engine's own questions (evidence and answers) are not the only judge of what mattered. Values train three things: the search bandit (Beta posteriors per query; weak queries rest after {ln.get('rest_after_pulls', 12)} searches), a logistic-regression taste model on candidate embeddings (time-based 75/25 holdout, blended in only when its AUC beats chance), and prediction calibration (Brier score). See the <a href="/observatory/">Observatory</a>.</p>
<p><b>Search policy.</b> Queries are chosen by linear Thompson sampling over query features (a fixed 24-dimensional random projection of the query embedding, topic, origin, local corpus density, log tries), ridge prior 1, posterior scale {E(str((self.params.get('learning') or {}).get('exploration', 0.35)))}. Each run the fast model proposes up to two variants per topic (topics below 12 live queries); arms confidently worse than their topic's best (mean + 2 sd below, after 4 tries) are retired. A decision's reward is the soft-or of its discoveries' rewards, each blended from a calibrated proxy (triage score, novelty, early links; linear fit on mature items) to its settled value over the maturity window, plus an intrinsic bonus × {E(str((self.params.get('learning') or {}).get('intrinsic_weight', 0.25)))}: half count-style (1 − density of the queried region), half learning progress (fall in the reward model's absolute error per topic). Every choice logs its Thompson probability (300 posterior samples); alternative policies are scored prequentially with self-normalised importance sampling (weights clipped at 20) and 200-sample bootstrap intervals. Feed items (arXiv categories) are outside the policy and earn it nothing.</p>
<p><b>Cost controls.</b> Before triage every candidate is embedded once and dropped if its cosine similarity to an existing discovery is at least {E(str(self.cfg_budget().get('dup_corpus', 0.93)))} or to another candidate in the run at least {E(str(self.cfg_budget().get('dup_batch', 0.95)))}. Hacker News, GitHub, Hugging Face and Wikipedia are searched for a topic only when a Thompson sample from its Beta(1 + hits, 1 + misses) belief (a hit is a search that yields a candidate passing triage; evidence decays ×{E(str(self.cfg_budget().get('source_gate_decay', 0.97)))} per run) is at least {E(str(self.cfg_budget().get('source_gate_min', 0.2)))}, or otherwise with probability {E(str(self.cfg_budget().get('source_gate_floor', 0.12)))}; arXiv is always searched. Links are judged three new discoveries per call. Full runs, after arXiv's daily announcement, also read the arXiv category feeds; light runs only search.</p></section>
{self.integrity_section()}
<section id="analysis"><h2>Analysis methods</h2><ul class="plain">
<li><b>Atlas.</b> A 2D layout of the embeddings: PCA initialisation, then k-nearest-neighbour attraction (k=8) with negative-sampling repulsion; warm-started each run so positions are stable; if a warm start drifts into a near-line that keeps fewer true neighbours than plain PCA, it is rebuilt from scratch. {self.atlas_quality()} The <a href="/atlas/">Atlas</a> page draws the same layout flat: density contours come from a Gaussian kernel density estimate on a 72-column grid, traced at five fractions of the peak; theme and concept labels sit at the mean position of their discoveries, and labels that would overlap are left out. On both maps only a few labels are named at once: each candidate's weight (its kind, size and how recent it is) times how long it has waited since it was last named decides which comes next, and each stays about 14 seconds.</li>
<li><b>Map forms.</b> The home map can take seven shapes built from the same data. Time spiral (the default) stacks discoveries by the order they arrived, each domain winding up its own strand. Constellation is a force layout. Torus puts each domain in a slice of a ring (time around the slice, theme around the tube). Sphere puts discoveries on a surface (domain as longitude, time as latitude) and each concept or question at the mean of the unit vectors of what it connects, so one joining distant domains sits deeper. Meaning uses the atlas (centred, scaled by its spread, and squeezed only at the edges so no outlier stretches it), with height for time. Argument arranges the evidence around the working thesis. Earth is a globe: each discovery stands over the place it studied, or else its authors' institution, at a height set by when it arrived (see <a href="#world">Places</a>). Except for Earth, these shapes are ways to read the data, not claims about the world. Faint <i>kinship</i> threads join each discovery to its two closest neighbours by embedding similarity (cosine ≥ 0.4) where no relation was written down.</li>
<li><b>Map slicers.</b> The map filters on what each discovery's record already says: its source (where the engine found it; feeds and other sites count together), its kind, its standing (the same class its page shows, from its evidence grade and publication record), its publication status by OpenAlex (published, preprint, retracted, or no scholarly record, as for software and datasets), what led the engine to it (a question it was chasing, a domain's standing search, a person it follows, a citation recommendation, a watched feed), its domain, and, in your browser only, whether it is by someone you follow. Values within a slicer combine with “or”, slicers with “and”; each count is what that value would leave given the other slicers and the timeline. <i>Only those with these links</i> keeps discoveries with a shown link to another that passes. The filters change what is drawn, never the layout or the data.</li>
<li><b>Working thesis.</b> One idea the engine keeps revising (the <a href="/thesis/">Thesis</a> page). After each reflection, and at least weekly, one model call reads the 50 discoveries closest in meaning to the thesis and its pillars (embedding similarity), everything it already cites, the pinned questions and the owner's messages, and rewrites the statement, its pillars, each piece of evidence's stance (supports, qualifies, challenges) and what would change its mind. Only discoveries it was shown may be cited; every version is kept. The map's <i>Argument</i> form draws it.</li>
<li id="investigations"><b>Investigations.</b> A question with at least two pieces of evidence becomes an <a href="/investigations/">investigation</a>. The reading model states 2–4 rival hypotheses, what each predicts that the others do not, how each piece of evidence bears on each (for, against or neutral), and 1–3 experiments whose expected outcome differs between hypotheses (an “experiment” that predicts the same under every hypothesis is dropped). A model of another family is then shown the same hypotheses and evidence, without the first reading, and weighs them itself. A reading counts only where both families agree it is for or against; disagreements are shown as contested. Support for a hypothesis is the share of counted evidence bearing on it that supports it, with a 95% Wilson interval, and a hypothesis leads only when its interval lies wholly above every rival's (a rival with no counted evidence is not ruled out). Hypotheses keep their ids when an investigation is reframed with new evidence, so their support can be followed over time; dropped ones are kept as retired. Evidence items are counted, not weighted by quality, and are not independent experiments: the tally shows how a question is moving, not the probability that a hypothesis is true. An investigation whose reply fails twice at the same step (too long, or not readable) is set aside until its evidence or framing changes, so it cannot hold up the others; its readings stay uncounted meanwhile.</li>
<li id="for-you"><b>For you.</b> <a href="/for-you/">For you</a> is put together in your browser from what you chose here: the domains you keep (Settings), the people you follow, the investigations you follow, what you saved and the trail of what you opened. It shows what arrived since you last opened it (the time is kept in this browser; a reload in the same visit keeps the same starting point), unread first, then new work by the people you follow, investigations that gained evidence since you last looked, and where you left off. The site ships only the 300 newest discoveries with who made them and which questions they bear on, plus, for a first visit, the people with the most discoveries in each domain and the open investigations in the domains you keep (those with the most evidence first) as suggestions to follow. Nothing about you is sent anywhere, and nothing is ranked by a model.</li>
<li id="explore"><b>Explore.</b> The <a href="/explore/">explorer</a> lets you start from any concept, technique, field, question, territory or discovery and walk what is next to it: confirmed links (the same two-family rule as everywhere else), the terms a discovery shares with others, the questions it bears on, and its nearest discoveries by meaning in other territories. Nearness by meaning is drawn dashed and labelled as a place to look, never as a link. The places to start are chosen by fixed rules: the investigation with the most evidence, the concept named in the most territories, a confirmed link between two territories, a contested finding or question, and the newest discovery. Your path stays in this browser for the visit, and its discoveries can be saved as a trail; nothing is sent anywhere.</li>
<li><b>Thesis tests.</b> One pillar at a time is put under test: a question whose answer could count against it, with searches aimed at null results, failed replications and rival explanations, searched every run until it has been weighed in a revision or goes quiet. New evidence from a test triggers a revision. Each candidate is judged twice, blind: by the reading model and by a model from a different maker (config/seeds.yaml, models.second); a pair either accepts counts, and where they differ both verdicts are kept, shown on the Thesis page and passed to the revision.</li>
<li id="software"><b>Software, models and datasets.</b> A GitHub project is read like a paper, from its description and README, and a Hugging Face model or dataset from its card: what it does or holds, how it was made, and only the results the text itself reports. Its evidence class is “Software” or “Dataset” unless it reports a benchmark, and claims of speed or quality it does not show evidence for are graded anecdotal. Its age counts from its creation, but a push in the last 90 days earns points back the way recent citations do for a paper. The people behind a GitHub project are the owner and up to four top human contributors (bots left out), by login; behind a Hugging Face model or dataset, the account or organisation that owns it. Work that points to a paper (an arXiv id or DOI in its README or card, or an arxiv: tag), or a paper whose abstract points to a project, model or dataset, is shown with a link between the two.</li>
<li id="evidence"><b>Claim tracing.</b> For each key claim, the reading model copies the one sentence of the source that supports it, or says none does. The engine then looks for that sentence in the text it read, word for word apart from case, spacing and typographic quotes and dashes; a quote with an ellipsis must have every part there, in order, and a quote under five words does not count. A claim is “traced” only when the sentence is found. A quote that is not in the source is kept and shown as such, because it is the clearest sign of a made-up claim, and its rate is published on the <a href="/evidence/">Evidence</a> page with a 95% interval. Older discoveries are traced a few each run against their source fetched again; a note written from a scholarly index's summary is traced against the abstract OpenAlex holds, and a software project, model or dataset against its README or card as read (if it has changed since, a quote may no longer be found). A discovery whose tracing reply fails twice (too long, or not readable) is set aside and stays marked as not traced, never as lacking support, so it cannot hold up the others.</li>
<li><b>Number check.</b> Every number in a discovery's key claims, findings and summary is looked for in the text the engine read (full text, abstract or page), allowing for rounding, percent/fraction forms, numbers written as words, and years or counts written inside a name (the 2017 merger for AT2017gfo or GW170817). Numbers that point into the paper (Section 3.2, Figure 5) and parts of names (SU(2), GPT-4) are not checked. Numbers not found are marked ⚠ on the discovery's page. A mark means "not in what the engine read", not "wrong": tables and unread sections can hold it. No model is involved.</li>
<li><b>Evidence class.</b> Each discovery's provenance card places it as Established (strong evidence, published in a peer-reviewed venue), Supported (moderate or strong), Preliminary, Hypothesis (theory, not yet tested here) or Opinion, from its evidence grade and OpenAlex publication record; a retraction overrides everything.</li>
<li><b>Bridges between topics.</b> Each pair of topics has a page joining what the engine has: written links, shared concepts, uncharted leaps, questions with evidence from both, and the discoveries on either side that read most alike (cosine similarity of embeddings, at least 0.25) with no link written. Every discovery lists its closest match in each other topic. Because ordinary linking only shows the model a discovery's nearest neighbours, which are nearly always in its own topic, each run also puts the {E(str((self.params.get('linking') or {}).get('bridge_pairs_per_run', 6)))} closest unlinked cross-topic pairs to the linking model, each pair once.</li>
<li><b>Topic maturity.</b> Frontier: under five discoveries, first one under three weeks ago. Sparse: under five after that. Growing: under fifteen, or no links to other topics. Established: the rest. Ties between topics on the Topics page count shared concepts plus three per written cross-topic link.</li>
<li><b>Human ingenuity.</b> The <a href="/ingenuity/">Ingenuity</a> page sorts discoveries into ten capabilities (config/ingenuity.json). Each capability's description is embedded once; every discovery in the ancient-cultures domain goes to its nearest capability by cosine similarity, and a discovery from another domain only if its similarity reaches the median of the ancient ones. The landmarks on that page are a hand-checked list, each with a primary study (DOI checked against Crossref) where one exists; no model writes them.</li>
<li><b>Balance.</b> Domains whose share of the library trails their share of the search read first, and the one furthest behind may read its best candidate even when it falls one point short of the triage bar.</li>
<li><b>Health and tests.</b> After every run a health check looks for patterns one run would not show (a stage skipped three runs running, four runs adding nothing and why, runs hitting the time limit, GitHub dropping most scheduled runs, a run stopped early by an unexpected error) and reports them at the top of the <a href="/observatory/">Observatory</a> and in one GitHub issue that closes itself when they clear; after about a day of runs that add nothing, one run a day is marked failed so the owner hears of it. When the embedding model does not answer, reading goes on: duplicates are checked by arXiv id, DOI and title, and what is read is linked and placed once embeddings are back. Completed notes are checkpointed before embedding; selected reads have a persistent retry queue with backoff and a needs-review state. A separate offline lexical index suggests related reading and evidence candidates without changing semantic scores. Claim-specific searches deliberately query failed replications and null results; registered experiments and operator-reported outcomes are shown on discovery pages without claiming independent verification. Every data file is checked before publication. Every code change is tested before it reaches a live run: the engine's logic, a full offline cycle, the whole build with hostile text in it, every internal link, and every main page in a browser.</li>
<li><b>Fitness versus truth.</b> The <a href="/simulate/">Simulate</a> page runs a small evolutionary game in the browser: two perceptual strategies with the same number of categories, one binning the resource quantity and one binning its payoff, compete under replicator dynamics.</li>
<li><b>Themes.</b> Spherical k-means on normalised embeddings, k = √(n/2) clamped to 2–24, warm-started from the previous run's most central members. Named with class-based TF-IDF over concepts.</li>
<li><b>Network.</b> Undirected graph of named relationships. PageRank (damping 0.85), betweenness (Brandes; sampled from 400 sources above 400 nodes), local clustering coefficient, connected components.</li>
<li><b>Neighbours.</b> Top-8 cosine neighbours per discovery, shown on each dossier.</li>
<li><b>People.</b> Each paper\'s authorships (names, ORCID iDs and affiliations as printed) come from OpenAlex, matched by identifier, and each author\'s public OpenAlex profile is refreshed every 45 days. People are told apart by OpenAlex id, never by name. Nothing beyond public scholarly metadata is collected; corrections go to OpenAlex.</li>
<li><b>How people connect.</b> Two researchers are tied when they co-wrote a paper, when the engine wrote a relation between their papers, when their papers are close in meaning (embedding cosine 0.45 or more), when both papers build on a specific idea (a concept in at most six discoveries), or when they share an institution. Beyond co-authorship each person keeps their eight strongest ties; teams of more than twelve connect outward only through lead, senior and corresponding authors. Circles are found by weighted label propagation; bridges are people whose ties reach two or more other circles.</li>
<li><b>Researcher watch.</b> Full runs ask OpenAlex, in one request, for the last 60 days of work by up to 40 researchers: the lead, senior and corresponding authors of the most valued discoveries, then anyone read more than once. What comes back is triaged like any other candidate, at most six a run. Following on the site is separate and stays in your browser.</li>
<li><b>Open knowledge graph.</b> After each run the site writes a typed graph (notes, the works they describe, topics, concepts, questions, themes) as static JSON, JSON-LD and CSV under <a href="/api/">/api/v1/</a>. Every edge records its basis (model, embedding, metadata, search or derived), so a model\'s judgement is never presented as a fact. Discovery pages embed the same description as JSON-LD.</li>
<li><b>Similarity.</b> 20,000 random pairs for the background distribution, compared with linked pairs.</li>
<li><b>Rising fields.</b> On full runs a few concepts from recent discoveries are looked up in OpenAlex by year (an exact-phrase search), counted only among papers whose main topic is in one of the OpenAlex fields of the discovery the concept came from (the fields of its up to three topics), and taken as a share of all papers in those fields that year. Rising means the share grew at least 25% in the last complete year, with at least {E(str((self.params.get('rising') or {}).get('min_papers', 20)))} papers; ideas speeding up from their earlier pace rank higher. Count predictions on the <a href="/horizon/">Horizon</a> page are measured the same way.</li></ul></section>
<section id="params"><h2>Parameters</h2>{self.domains_note()}<div class="tw" tabindex="0"><table><thead><tr><th>Topic</th><th>Seed queries</th><th>Feeds</th></tr></thead><tbody>{topics}</tbody></table></div>
<details class="data"><summary>All configuration</summary><pre style="white-space:pre-wrap;font-size:.78rem">{E(json.dumps(P, indent=2))}</pre></details></section>
<section id="runs"><h2>Run log</h2><p class="note">The most recent runs. Charts, per-stage timings, console logs and the next scheduled run are on the <a href="/runs/">Runs</a> page. Calls are model API calls (hard cap {b.get('max_llm_calls_per_run', 90)} per run, ≤{b.get('requests_per_minute', 30)}/min).</p>
<div class="toolbar"><button class="btn ghost sm" data-csv="runlog">Download CSV</button></div>
<div class="tw" tabindex="0" style="max-height:420px;overflow:auto"><table class="sortable" id="runlog"><thead><tr><th data-sort="text">Run</th><th class="n" data-sort="num">Candidates</th><th class="n" data-sort="num">Passed triage</th><th class="n" data-sort="num">Added</th><th class="n" data-sort="num">Links</th><th class="n" data-sort="num">Calls</th></tr></thead><tbody>{run_rows}</tbody></table></div></section>
<section id="authority"><h2>Authority metadata</h2>
<p>Every paper is looked up in <a href="https://openalex.org" rel="external nofollow noopener">OpenAlex</a>, an open index of scholarly works, by its DOI or arXiv id (never by title, so a record is never attached to the wrong paper). From it the dossier shows:</p>
<ul class="plain"><li><b>Status</b>: <i>published</i> when OpenAlex lists a journal or conference version (usually peer reviewed, though standards vary), <i>preprint</i> otherwise, and a prominent warning if the work is flagged <i>retracted</i> (Retraction Watch data).</li>
<li><b>Citations</b>, with the date they were counted, and citations by year.</li>
<li><b>Field-weighted citation impact</b>: citations relative to the world average for papers of the same field, year and type (1.00 = average). <b>Citation percentile</b>: the same comparison as a rank. Both need a year or so to mean anything, so the site withholds them, shown as too new to judge, until a paper is a year old; it then counts in the Analysis charts. OpenAlex's raw values stay in the full download, <a href="/data/corpus.json">corpus.json</a>.</li>
<li><b>Open access</b> status and a link to a free copy, <b>institutions</b> of the authors, and OpenAlex's <b>field, subfield and topic</b>.</li></ul>
<p>Records are refreshed every 21 days; papers too new to be indexed are retried every 3 days for up to 120 days. Discoveries from Wikipedia or general web links have no record. These are signals of standing, not of truth: a highly cited paper can be wrong, and a new preprint can be right.</p></section>
<section id="world"><h2>Places</h2>
<p>The map's <a href="/?form=earth">Earth form</a> puts each discovery at the place it studied, or, if it names none, where its first author worked, with height for when it arrived; the <a href="/world/">World</a> page counts both kinds of place by country and region. <b>Where the work was done</b> is each paper's author affiliations as OpenAlex records them, with the institutions' locations from OpenAlex: where the authors worked, which need not be where the work happened. <b>Where it was about</b> is up to four places the reading model names from the text (a site, lake, region, sea or country studied, sampled or excavated; none for lab, theory or computation), each as "place, country" with its rough coordinates. Discoveries read before places were asked for are asked in batches of ten from their notes.</p>
<p>Each named place is looked up on English Wikipedia: first as an article title, then the part before its first comma, then as a search. Disambiguation pages and articles without coordinates on Earth are skipped. A found point must fall inside the country the name gives, or within about 60 km of its outline (the 1:110m outlines are coarse), otherwise it is taken to be a different place of the same name and not used. When nothing is found, the model's own coordinates are used if they fall in the named country, and failing that the place is drawn at its country, as a ring. Places not found are tried again after 45 days.</p>
<p>Country shapes are Natural Earth's 1:110m admin-0 countries (public domain), with countries too small for that scale kept as points from the 1:50m set, drawn in the Equal Earth projection so areas stay true. Borders follow Natural Earth and imply no view on disputed territory.</p></section>
<section id="caveats"><h2>Limitations</h2><ul class="plain">
<li>Everything is machine-written and can be wrong. Summaries paraphrase; numbers are copied from source text but not verified. Always check the original.</li>
<li>Most papers are read from their abstracts only, which limits how well methods and evidence can be judged.</li>
<li>Coverage follows the seed topics and what open APIs return; it is not a systematic review.</li>
<li>Themes, atlas positions and centrality depend on one embedding model and shift as the corpus grows.</li>
<li>A word can mean different things in different fields. Links and rising fields are guarded against this (see <a href="#words">Same word, different meaning</a>), but the guard is a model\'s judgement and a field classification, not a check of what each paper means by the word.</li>
<li>Places are named by a model and can be missed, too broad or wrong; affiliations say where authors worked, not where research happened. The sources read are mostly English-language and arXiv-heavy, so some regions are under-represented.</li>
<li>Arxiv abstracts are stored as openly licensed metadata; other source text is not republished.</li></ul></section>
</article><aside><nav class="panel pad toc"><div class="kicker">On this page</div><a href="#pipeline">Pipeline</a><a href="#models">Models</a><a href="#appraisal">Appraisal</a><a href="#relations">Relationships</a><a href="#front">The front page</a><a href="#value">Value & learning</a><a href="#integrity">Evidence integrity</a><a href="#analysis">Analysis methods</a><a href="#authority">Authority metadata</a><a href="#world">Places</a><a href="#params">Parameters</a><a href="#runs">Run log</a><a href="#caveats">Limitations</a></nav>
<div class="panel pad small"><div class="kicker">Data</div><p style="margin:.3rem 0">The whole corpus is downloadable as JSON, CSV, BibTeX and GraphML.</p><a href="/data/">Downloads →</a></div></aside></div>"""
        self.page("methods/index.html", "Methods", body, active="/methods/")

    def data_page(self):
        items = self.by_date
        os.makedirs(os.path.join(self.out, "data", "items"), exist_ok=True)
        for it in items:
            self.write(f"data/items/{it['id']}.json", json.dumps(it, ensure_ascii=False, indent=1), pack=True)
        corpus = {"generated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "site": self.site.get("url"),
                  "license": "CC-BY-4.0 for the engine's own notes; third-party metadata keeps its sources' terms (see /legal/)",
                  "license_url": "https://creativecommons.org/licenses/by/4.0/",
                  "topics": self.topics, "items": items, "questions": [{k: v for k, v in q.items() if k != "vec"} for q in self.questions]}
        self.write("data/corpus.json", json.dumps(corpus, ensure_ascii=False))
        buf = io.StringIO()
        w = SafeCSV(buf)
        cols = ["id", "title", "topic", "source", "authors", "published", "added", "url", "arxiv_id", "doi", "evidence_type", "evidence_strength",
                "novelty_level", "distance_from_corpus", "links", "concepts", "fields", "techniques", "summary", "why_it_matters", "research_question", "method", "findings", "limitations",
                "status", "venue", "cited_by", "fwci", "citation_percentile", "retracted", "open_access", "institutions", "openalex", "authority_checked"]
        w.writerow(cols)
        for it in items:
            b, ev = it.get("biblio") or {}, it.get("evidence") or {}
            w.writerow([it["id"], it["title"], it["topic"], it["source"], "; ".join(b.get("authors") or []), it.get("published", ""), it["added"], it["url"],
                        b.get("arxiv_id", ""), b.get("doi", ""), ev.get("type", ""), ev.get("strength", ""), it.get("novelty_level", ""), it.get("novelty", ""),
                        len(it.get("links", [])), "; ".join(it.get("concepts", [])), "; ".join(it.get("fields", [])), "; ".join(it.get("techniques", [])),
                        it.get("summary", ""), it.get("why_it_matters", ""), it.get("research_question", ""), it.get("method", ""),
                        " | ".join(it.get("findings", [])), " | ".join(it.get("limitations", [])),
                        *self._auth_cols(it)])
        self.write("data/corpus.csv", buf.getvalue())
        self.write("data/corpus.bib", "\n\n".join(self.citations(it)["BibTeX"] for it in items))
        # The yardstick for linking, open like the rest: each blind review with the stratum its pair is in now.
        self.write("data/link_reviews.json", json.dumps({
            "about": "The site owner's blind reviews of link pairs (label: a kind of link, or none) and, per stratum, how many bore the engine out. See /methods/#link-review.",
            "strata": LC.STRATA, "stats": self.rstats,
            "reviews": [{**r, "stratum": (self.link_strata.get(LC.key(r["a"], r["b"])) or ("", ""))[0]} for r in self.reviews if r.get("a") and r.get("b")]},
            ensure_ascii=False, indent=1))
        edges = [{"source": l["id"], "target": it["id"], "relation": l["relation"], "similarity": l.get("score"), "note": l.get("note", "")}
                 for it in items for l in it.get("links", []) if not l.get("back") and l["id"] in self.items]
        nodes = [{"id": it["id"], "title": it["title"], "topic": it["topic"], "cluster": self.item_cluster.get(it["id"]),
                  "pagerank": (self.graph.get("pagerank") or {}).get(it["id"]), "x": (self.atlas_pos.get(it["id"]) or [None, None])[0],
                  "y": (self.atlas_pos.get(it["id"]) or [None, None])[1], "url": self.url(it)} for it in items]
        self.write("data/graph.json", json.dumps({"nodes": nodes, "edges": edges}, ensure_ascii=False))
        gml = ['<?xml version="1.0" encoding="UTF-8"?>', '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">',
               '<key id="title" for="node" attr.name="title" attr.type="string"/><key id="topic" for="node" attr.name="topic" attr.type="string"/>',
               '<key id="cluster" for="node" attr.name="cluster" attr.type="string"/><key id="relation" for="edge" attr.name="relation" attr.type="string"/>',
               '<key id="similarity" for="edge" attr.name="similarity" attr.type="double"/>', '<graph id="discover" edgedefault="undirected">']
        for n in nodes:
            gml.append(f'<node id="{n["id"]}"><data key="title">{xesc(n["title"])}</data><data key="topic">{xesc(n["topic"])}</data><data key="cluster">{xesc(n["cluster"] or "")}</data></node>')
        for k, e in enumerate(edges):
            gml.append(f'<edge id="e{k}" source="{e["source"]}" target="{e["target"]}"><data key="relation">{e["relation"]}</data><data key="similarity">{e["similarity"] or 0}</data></edge>')
        gml += ["</graph>", "</graphml>"]
        self.write("data/graph.graphml", "\n".join(gml))
        buf = io.StringIO()
        w = SafeCSV(buf)
        w.writerow(["concept", "discoveries", "topics", "first_seen"])
        for c, its in sorted(self.concepts.items(), key=lambda kv: -len(kv[1])):
            w.writerow([c, len(its), len({it["topic"] for it in its}), min(it["date"] for it in its)])
        self.write("data/concepts.csv", buf.getvalue())
        self.write("data/clusters.json", json.dumps(self.clusters, ensure_ascii=False))
        buf = io.StringIO()
        w = SafeCSV(buf)
        w.writerow(self.world.COLS)
        for r in self.world.rows():
            w.writerow(r)
        self.write("data/places.csv", buf.getvalue())
        size = lambda p: os.path.getsize(os.path.join(self.out, p))
        kb = lambda n: f"{n / 1024:.0f} KB" if n < 1048576 else f"{n / 1048576:.1f} MB"
        files = [("corpus.json", "Everything: topics, discoveries (all fields except vectors) and questions."),
                 ("corpus.csv", "One row per discovery, flat columns for spreadsheets and R/pandas."),
                 ("corpus.bib", "BibTeX for every source, for Zotero, Mendeley or LaTeX."),
                 ("graph.json", "Nodes and named, scored edges, with atlas coordinates, theme and PageRank."),
                 ("graph.graphml", "The same graph for Gephi, Cytoscape or networkx."),
                 ("concepts.csv", "Concept frequencies, topic spread and first appearance."),
                 ("clusters.json", "Themes with members, distinctive concepts and cohesion."),
                 ("places.csv", "Where each discovery is: the places it studied and its authors' institutions, with latitude, longitude and how each was located.")]
        rows = "".join(f'<tr><td><a href="/data/{f}" download>{f}</a></td><td class="n">{kb(size("data/" + f))}</td><td>{E(d)}</td></tr>' for f, d in files)
        schema = [("id", "12-char hash of the source URL"), ("title / original_title", "rewritten title and the source's own"), ("topic", "seed topic id"),
                  ("biblio", "authors, arxiv_id, categories, doi, journal_ref, pdf, HN points"), ("summary, why_it_matters, eli5", "machine-written prose"),
                  ("research_question, method, findings[], limitations[]", "structured research note"), ("evidence {type, strength, rationale}", "appraisal"),
                  ("novelty_level, novelty_rationale", "model's novelty judgement"),
                  ("authority", "from OpenAlex, matched by DOI or arXiv id: status (published / preprint / retracted), venue, cited_by, fwci, percentile, open access, institutions, field, citations_by_year, checked"), ("novelty", "measured distance from the corpus at arrival (0–1)"),
                  ("concepts[], techniques[], fields[]", "normalised lower-case tags"), ("links[] {id, relation, note, score, via, back, second, human}", "relationships two model families found independently; score is the similarity that proposed the pair (not a strength), via how the pair was proposed (near, far, concept, bridge), second the other family's blind verdict and reading, human the site owner's blind review where there is one (it decides), back = stored on the older item"), ("links_unconfirmed[]", "the same for links written by one model and not confirmed by the other, or not yet checked"),
                  ("answers[]", "ids of questions it is evidence for"), ("found_via, arm, triage_score, triage_reason, taste_p", "provenance"),
                  ("understand_model, embed_model, schema, deepened", "which models wrote it and when")]
        body = (f'<div class="wrap"><div class="pagehead"><div class="kicker">Data</div><h1>Download the corpus</h1><p class="lede">The full corpus is open. Files are rebuilt after every engine run '
                f'({len(items):,} discoveries, {len(edges):,} connections). Each discovery is also at <code>/data/items/&lt;id&gt;.json</code>. For a typed graph, JSON-LD and per-record endpoints, see the <a href="/api/">open knowledge graph &amp; API</a>.</p></div>'
                f'<div class="tw" tabindex="0"><table><thead><tr><th>File</th><th class="n">Size</th><th>Contents</th></tr></thead><tbody>{rows}</tbody></table></div>'
                f'<h2>Discovery schema</h2><dl class="facts">{"".join(f"<dt><code>{E(k)}</code></dt><dd>{E(v)}</dd>" for k, v in schema)}</dl>'
                f'<h2>Terms</h2><p>The engine\'s own notes (summaries, appraisals, connections, questions, digests and reflections) are licensed under <a href="https://creativecommons.org/licenses/by/4.0/">Creative Commons Attribution 4.0 International (CC BY 4.0)</a>: reuse them with credit to Discover and a link to the site. They are machine-generated and provided as is. Source texts belong to their authors; follow the links to the originals and cite them. Third-party metadata keeps its sources\' terms (see <a href="/legal/">Legal</a>). '
                f'arXiv metadata (titles, authors, abstracts) is used under arXiv\'s open metadata licence.</p></div>')
        self.page("data/index.html", "Data", body, active="/methods/")

    STAND_IN_STOP = {"with", "from", "that", "this", "their", "using", "based", "into", "over", "between", "across", "through",
                     "under", "when", "what", "which", "than", "more", "show", "shows", "reveal", "reveals", "study", "new"}

    def stand_in_neighbours(self, ids, k=6):
        """For discoveries not yet placed by meaning (read while the embedding model was down): the discoveries that
        share the most of their rarer words (title, concepts, techniques, fields), each word weighted by how rare it
        is in the library, with the rarest word shared. A stand-in until the vectors come, and named as one."""
        def words(it):
            text = " ".join([it.get("title") or ""] + [str(x) for f in ("concepts", "techniques", "fields") for x in (it.get(f) or [])])
            return {w for w in re.findall(r"[a-z][a-z0-9-]{3,}", text.lower()) if w not in self.STAND_IN_STOP}
        W = {i: words(it) for i, it in self.items.items()}
        df = Counter(w for ws in W.values() for w in ws)
        idf = {w: math.log(len(W) / n) for w, n in df.items()}
        mass = {i: sum(idf[w] for w in ws) for i, ws in W.items()}
        out = {}
        for i in ids:
            mine, sc = W.get(i) or set(), []
            for j, ws in W.items():
                shared = sorted(mine & ws)
                if j == i or not shared:
                    continue
                v = sum(idf[w] for w in shared) / math.sqrt((mass[i] * mass[j]) or 1)
                sc.append((round(v, 3), j, max(shared, key=lambda w: idf[w])))
            sc.sort(key=lambda r: (-r[0], r[1]))
            out[i] = [[j, v, w] for v, j, w in sc[:k] if v >= 0.08]
        return out

    def trail_data(self):
        """Everything the trail page needs to suggest where to go next, computed in the browser from what the visitor
        read (kept in their browser only): for each discovery its neighbours by meaning, written links, closest
        matches in other topics, and concepts; for one not yet placed by meaning, stand-ins by shared words."""
        nb = self.A.get("neighbours") or {}
        acr = (self.A.get("across") or {}).get("items") or {}
        unplaced = [i for i in self.items if not any(o in self.items for o, _ in nb.get(i, []))]
        stand = self.stand_in_neighbours(unplaced) if unplaced else {}
        items = {}
        for it in self.items.values():
            items[it["id"]] = {"t": it["title"], "u": self.url(it), "p": it["topic"], "d": it.get("date", ""),
                               "n": [[o, s] for o, s in nb.get(it["id"], [])[:6] if o in self.items],
                               "l": [[l["id"], l["relation"]] for l in it.get("links", []) if l["id"] in self.items],
                               "x": [[o, s] for o, s in acr.get(it["id"], [])[:3] if o in self.items],
                               "c": (it.get("concepts") or [])[:6],
                               **({"s": stand[it["id"]]} if stand.get(it["id"]) else {})}
        topics = {t["id"]: {"name": t["name"], "c": self.tidx[t["id"]] % 12, "url": f"/topics/{t['id']}/"} for t in self.topics}
        self.write("trail.json", json.dumps({"items": items, "topics": topics, "order": [t["id"] for t in self.topics]}, separators=(",", ":")))

    def trail_page(self):
        self.trail_data()
        body = ('<div class="pagehead"><div class="kicker">Yours alone</div><h1>Your trail</h1>'
                '<p class="lede">The path you have taken through the discoveries, where it might lead next, and trails you can name, '
                'order and share. All of it is kept in this browser only: nothing is sent anywhere, and clearing it here removes it.</p></div>'
                '<div id="trailApp"><noscript><p class="muted">Trails need JavaScript.</p></noscript><p class="muted">Loading…</p></div>')
        self.page("trail/index.html", "Your trail", body, active="/trail/", scripts='<script src="/assets/trail.js" defer></script>')

    def evidence_page(self):
        """The evidence explorer: every key claim in the library with where it comes from, whether the passage that
        supports it is really in the source, its number check, its evidence class and any confirmed tension."""
        rows, st, offered = [], Counter(), Counter()
        for it in self.by_date:
            cls, key, _ = self.ev_class(it)
            a = self.auth(it) or {}
            peer = "Published" if a.get("status") == "published" else "Preprint" if a else "Other"
            ten = len(self.tensions(it))
            tname = (self.tmap.get(it["topic"]) or {}).get("name", it["topic"])
            for i, c in enumerate(it.get("key_claims") or []):
                state, x = self.trace_state(it, i)
                st[state] += 1
                if x.get("quote"):
                    offered["quoted"] += 1
                    offered["missing"] += not x.get("found")
                miss = self.claim_flags(it, "key_claims", i)
                nums = "flag" if miss else ("ok" if (it.get("claim_check") or {}).get("against") else "na")
                lab, tk, tip = self.TRACE[state]
                href = self.passage_url(it, x["quote"], x.get("section") or "") if state == "traced" else ""
                rows.append(f'<tr data-trace="{state}" data-class="{key}" data-peer="{peer}" data-topic="{E(it["topic"])}">'
                            f'<td>{E(c)}' + (f'<details class="xs muted"><summary>passage</summary>“{E(x["quote"])}”'
                                             + (f' <a href="{E(href)}" rel="external nofollow noopener">open ↗</a>' if href else "") + '</details>' if state == "traced" else "")
                            + f'</td><td><a href="{self.url(it)}#claims">{E(clip(it["title"], 80))}</a></td><td>{E(tname)}</td>'
                            f'<td data-v="{key}"><span class="evc {key}">{cls}</span></td><td>{peer}</td>'
                            f'<td data-v="{state}" title="{E(tip)}"><span class="tr-{tk}">{lab}</span></td>'
                            f'<td data-v="{nums}">{"⚠ " + E(", ".join(miss[:2])) if miss else "✓" if nums == "ok" else "—"}</td>'
                            f'<td class="n" data-v="{ten}">{ten or ""}</td></tr>')
        total = sum(st.values())
        P = lambda k, n: f"{k / n:.0%}" if n else "—"
        ci = lambda k, n: "{:.0%}–{:.0%}".format(*LC.wilson(k, n)) if n else "—"
        lede = (f'<p class="lede">Every key claim the engine has written, {total:,} of them, with the trail back to the original: the sentence of the source '
                'that supports it, checked to be there word for word; whether its numbers are in the source; how strong the evidence behind it is; '
                'and whether a confirmed finding pulls against it. Filter to what you need, open the passage, and judge for yourself.</p>')
        facts = (f'<dl class="facts"><dt>Traced to a sentence</dt><dd>{st["traced"]:,} of {total:,} ({P(st["traced"], total)})</dd>'
                 f'<dt>No single sentence</dt><dd>{st["none"]:,}</dd><dt>Not traced yet</dt><dd>{st["untraced"]:,} <span class="muted">(older discoveries are traced a few each run)</span></dd>'
                 f'<dt>Quotes not in the source</dt><dd>{offered["missing"]:,} of {offered["quoted"]:,} quotes offered ({P(offered["missing"], offered["quoted"])}, '
                 f'95% interval {ci(offered["missing"], offered["quoted"])}) <span class="muted">· how often the reading model offers evidence that is not there</span></dd></dl>')
        # How the claims stand, as one bar: each part (and its key) filters the table to that state.
        TONE = {"traced": ("✓", "var(--good)"), "none": ("–", "var(--ink-3)"), "untraced": ("…", "var(--line-2)"), "missing": ("✕", "var(--bad)")}
        parts = [(k, st[k]) for k in ("traced", "none", "untraced", "missing") if st[k]]
        bar = ('<div class="evbar" id="evBar"><div class="evsegs" aria-hidden="true">'
               + "".join(f'<i data-trace="{k}" style="flex:{n};--c:{TONE[k][1]}" title="{self.TRACE[k][0]}: {n:,} ({P(n, total)})"></i>' for k, n in parts)
               + '</div><div class="evkey" role="group" aria-label="Show only claims that are">'
               + "".join(f'<button type="button" data-trace="{k}" aria-pressed="false" title="{E(self.TRACE[k][2])}"><i style="--c:{TONE[k][1]}"></i>{TONE[k][0]} {self.TRACE[k][0]} '
                         f'<b>{n:,}</b> <span class="muted">{P(n, total)}</span></button>' for k, n in parts)
               + '</div></div>') if total else ""
        opt = lambda name, vals: (f'<label class="small">{name} <select data-f="{name.lower()}"><option value="">all</option>'
                                  + "".join(f'<option value="{E(v)}">{E(l)}</option>' for v, l in vals) + '</select></label>')
        tools = ('<div class="toolbar evtools">'
                 + opt("Trace", [(k, v[0]) for k, v in self.TRACE.items()])
                 + opt("Class", [(k, l) for l, k in dict.fromkeys((self.ev_class(it)[0], self.ev_class(it)[1]) for it in self.items.values())])
                 + opt("Peer", [("Published", "Published"), ("Preprint", "Preprint"), ("Other", "Other")])
                 + opt("Topic", [(t["id"], t["name"]) for t in self.topics])
                 + '<input type="search" data-f="q" placeholder="Search claims" aria-label="Search claims">'
                 + '<span class="small muted" id="evCount"></span><button class="btn ghost sm" data-csv="evtable">CSV</button></div>')
        table = ('<div class="tw" tabindex="0"><table class="sortable" id="evtable" data-pager><thead><tr><th data-sort="text">Claim</th><th data-sort="text">Discovery</th>'
                 '<th data-sort="text">Topic</th><th data-sort="text">Evidence</th><th data-sort="text">Peer review</th><th data-sort="text">Trace</th>'
                 '<th data-sort="text">Numbers</th><th class="n" data-sort="num">Tensions</th></tr></thead><tbody>' + "".join(rows) + '</tbody></table></div>')
        body = (f'<div class="pagehead"><div class="kicker">Evidence explorer</div><h1>Trace every claim</h1>{lede}</div>{bar}{facts}{tools}{table}'
                '<p class="note">Traced: the reading model copied the sentence it relies on and the engine found it in the source word for word (apart from case, '
                'spacing and typographic quotes). “Open” uses a text fragment, so browsers that support one scroll to the passage. Quote not in source: the '
                'model offered a passage the source does not contain, the clearest sign of a fabricated claim. Numbers: every number in the claim was found '
                'in the source text (⚠ lists those that were not). Evidence and peer review describe the discovery as a whole. See '
                '<a href="/methods/#evidence">Methods</a>.</p>')
        self.page("evidence/index.html", "Evidence", body, desc="Every claim the engine has written, traced to the passage of the source that supports it.",
                  active="/evidence/", scripts='<script src="/assets/evidence.js" defer></script>')

    # ── atlas ───────────────────────────────────────────────────
    def atlas_page(self):
        """The Atlas: every discovery on a flat map of meaning (the engine's own 2D layout of the text embeddings), drawn
        without the 3D library. Density contours, labels that refine as you zoom (themes, then concepts, then titles), a
        lasso, and a timeline, facets and table that follow what is picked, ready to open in the Library."""
        pos = self.atlas_pos
        cl_idx = {c["id"]: k for k, c in enumerate(self.clusters)}
        its = [it for it in sorted(self.items.values(), key=lambda it: it["added"]) if it["id"] in pos]
        pts = []
        for it in its:
            x, y = pos[it["id"]]
            st = (it.get("evidence") or {}).get("strength")
            pts.append([it["id"], round(x, 4), round(y, 4), self.tidx.get(it["topic"], 0), cl_idx.get(self.item_cluster.get(it["id"]), -1), it["date"],
                        it["title"], self.url(it), it.get("source") or "", it.get("kind") or "paper", STRENGTH.index(st) if st in STRENGTH else -1])
        mean = lambda ps: [round(sum(p[0] for p in ps) / len(ps), 4), round(sum(p[1] for p in ps) / len(ps), 4)]
        themes = []
        for c in self.clusters:
            ps = [pos[i] for i in c["items"] if i in pos and i in self.items]
            if ps:
                themes.append({"label": c["label"], "n": len(ps), "at": mean(ps)})
        conc = []
        for name, members in self.concepts.items():
            ps = [pos[m["id"]] for m in members if m["id"] in pos]
            if len(ps) >= 2:
                conc.append([name, len(ps), *mean(ps)])
        conc.sort(key=lambda c: (-c[1], c[0]))
        self.write("atlas.json", jdump({"topics": [{"id": t["id"], "name": t["name"], "g": i} for i, t in enumerate(self.topics)],
                                        "strength": STRENGTH, "pts": pts, "themes": themes, "concepts": conc[:240]}))
        n = len(pts)
        body = (f'<div class="pagehead"><div class="kicker">Atlas</div><h1>The map of meaning, flat</h1>'
                f'<p class="lede">{n:,} discoveries placed by what they say: neighbours read alike, whatever their domain. Zoom in for concepts, then titles; '
                'lasso a region, and the timeline, counts and table follow it to the Library.</p></div>'
                '<div class="toolbar attools">'
                '<div class="seg" id="atMode" role="group" aria-label="Dragging on the map"><button type="button" data-v="pan" aria-pressed="true">Move</button>'
                '<button type="button" data-v="lasso" aria-pressed="false">Lasso</button></div>'
                '<label class="small">Colour <select id="atColor"><option value="topic">domain</option><option value="theme">theme</option>'
                '<option value="age">age</option><option value="ev">evidence</option></select></label>'
                '<label class="small chk"><input type="checkbox" id="atDensity" checked> density</label>'
                '<input type="search" id="atFind" class="grow" placeholder="Keep titles that match…" aria-label="Keep discoveries whose title matches">'
                '<span class="small muted" id="atCount" aria-live="polite"></span></div>'
                f'<div class="atstage" id="atWrap"><canvas id="atGL" role="img" aria-label="Flat map of {n:,} discoveries placed by meaning. The same discoveries are listed in the table below."></canvas>'
                '<canvas id="atOv" aria-hidden="true"></canvas>'
                '<div class="atlas-zoom"><button class="iconbtn" type="button" id="atIn" aria-label="Zoom in">+</button><button class="iconbtn" type="button" id="atOut" aria-label="Zoom out">−</button>'
                '<button class="iconbtn" type="button" id="atReset" aria-label="Show the whole map">⟲</button></div><div class="tt" id="atTip" hidden></div></div>'
                '<div class="legend" id="atLegend"></div>'
                '<div class="atlinked">'
                '<section class="panel pad"><h2 class="h5">When they arrived</h2><svg id="atTime" role="img" aria-label="Discoveries per day"></svg>'
                '<p class="xs muted" id="atTimeNote">Drag across days to keep only those.</p></section>'
                '<section class="panel pad"><h2 class="h5">Domain</h2><div class="atfacet" id="atDom" role="group" aria-label="Keep only a domain"></div></section>'
                '<section class="panel pad"><h2 class="h5">Source</h2><div class="atfacet" id="atSrc" role="group" aria-label="Keep only a source"></div></section></div>'
                '<div class="toolbar atsel"><span id="atSelInfo" aria-live="polite"></span><a class="btn" id="atLib" href="/library/">Open in the Library</a>'
                '<button class="btn ghost sm" type="button" id="atClear" hidden>Clear the pick</button><button class="btn ghost sm" data-csv="atTable" type="button">CSV</button></div>'
                '<div class="tw" tabindex="0"><table class="sortable" id="atTable" data-pager><thead><tr><th data-sort="text">Discovery</th><th data-sort="text">Domain</th>'
                '<th data-sort="text">Source</th><th data-sort="text">Added</th></tr></thead><tbody></tbody></table></div>'
                f'<p class="note">The positions are the engine\'s own flat layout of the text embeddings, the same as the map\'s Meaning shape. '
                f'{self.atlas_quality() or "Near means alike; long distances and directions across the map carry little meaning."} Density contours show where discoveries crowd, '
                'for what is shown. The 3D map is <a href="/?form=field">here</a>.</p>'
                '<noscript><p>The Atlas needs JavaScript. The same discoveries are in the <a href="/library/">Library</a>.</p></noscript>')
        self.page("atlas/index.html", "Atlas", body, desc="Every discovery on a flat map of meaning, with a lasso, a timeline and the Library one click away.",
                  active="/atlas/", head='<link rel="preload" href="/atlas.json" as="fetch" crossorigin>', scripts='<script src="/assets/atlas.js" defer></script>')

    # ── investigations ─────────────────────────────────────────
    STANDING = {"leads": ("Leads", "One hypothesis's interval lies wholly above every rival's."),
                "undecided": ("Not yet decided", "The evidence counted so far does not separate the hypotheses."),
                "unchecked": ("Awaiting a second reading", "Framed by one model family; a model of another family has not yet weighed the evidence.")}

    def forest(self, inv, lead=None):
        """A forest plot of each live hypothesis's support: the share of counted evidence bearing on it that supports it
        (dot) and its 95% Wilson interval (line), on one 0-100% axis. Numbers are also written beside each row."""
        S = IQ.support(inv)
        hs = IQ.live(inv)
        W, L, R, row = 640, 46, 150, 34
        H = 30 + row * len(hs)
        x = lambda v: L + (W - L - R) * v
        g = "".join(f'<line x1="{x(t):.1f}" x2="{x(t):.1f}" y1="18" y2="{H - 6}" stroke="var(--grid)"/>'
                    f'<text x="{x(t):.1f}" y="12" text-anchor="middle" class="ax">{t:.0%}</text>' for t in (0, 0.25, 0.5, 0.75, 1))
        for k, h in enumerate(hs):
            v, y = S[h["id"]], 30 + row * k + row / 2 - 4
            lab = f'<text x="0" y="{y + 4:.1f}" class="hl">{h["id"].upper()}</text>'
            if v["n"]:
                tip = f'{h["id"].upper()}: {v["for"]} for, {v["against"]} against; {v["share"]:.0%} (95% interval {v["lo"]:.0%}–{v["hi"]:.0%})'
                strong = ' stroke-width="3"' if h["id"] == lead else ' stroke-width="2"'
                g += (f'<g><title>{E(tip)}</title>{lab}<line x1="{x(v["lo"]):.1f}" x2="{x(v["hi"]):.1f}" y1="{y:.1f}" y2="{y:.1f}" stroke="var(--accent)"{strong} stroke-linecap="round"/>'
                      f'<circle cx="{x(v["share"]):.1f}" cy="{y:.1f}" r="5" fill="var(--accent)" stroke="var(--surface)" stroke-width="2"/>'
                      f'<text x="{W - R + 12}" y="{y + 4:.1f}" class="nv">{v["for"]} for · {v["against"]} against</text></g>')
            else:
                g += f'<g>{lab}<text x="{x(0) + 4:.1f}" y="{y + 4:.1f}" class="nv muted">no counted evidence yet</text></g>'
        return (f'<svg class="forest" viewBox="0 0 {W} {H}" role="img" aria-label="Support for each hypothesis with 95% intervals; the same figures are listed below">{g}</svg>')

    def history_svg(self, inv):
        """How each hypothesis's support moved over the investigation's history: share (line) and interval (band) per
        reading, one small chart per hypothesis on a shared 0-100% axis."""
        hist = [h for h in inv.get("history") or [] if h.get("s")]
        if len(hist) < 2:
            return '<p class="note">The history starts once the investigation has been reweighed with new evidence.</p>'
        out = ""
        for h in IQ.live(inv):
            pts = []
            for k, snap in enumerate(hist):
                f, a = (snap["s"].get(h["id"]) or [0, 0])
                ci = LC.wilson(f, f + a)
                pts.append((k, f / (f + a) if f + a else None, ci, snap))
            W, H, P = 220, 70, 6
            xx = lambda k: P + (W - 2 * P) * (k / max(1, len(hist) - 1))
            yy = lambda v: H - P - (H - 2 * P) * v
            band = [(xx(k), yy(ci[1]), yy(ci[0])) for k, v, ci, _ in pts if ci]
            poly = (" ".join(f"{a:.1f},{b:.1f}" for a, b, _ in band) + " " + " ".join(f"{a:.1f},{c:.1f}" for a, _, c in reversed(band))) if len(band) > 1 else ""
            line = " ".join(f"{xx(k):.1f},{yy(v):.1f}" for k, v, _, _ in pts if v is not None)
            dots = "".join(f'<circle cx="{xx(k):.1f}" cy="{yy(v):.1f}" r="3" fill="var(--accent)"><title>{E(tm(sn["at"]))}: {v:.0%} of {sn["n"]} pieces of evidence</title></circle>'
                           for k, v, _, sn in pts if v is not None)
            out += (f'<figure class="hist"><figcaption class="xs">{h["id"].upper()}</figcaption><svg viewBox="0 0 {W} {H}" role="img" aria-label="Support for {h["id"].upper()} over {len(hist)} readings">'
                    f'<line x1="{P}" x2="{W - P}" y1="{yy(0.5):.1f}" y2="{yy(0.5):.1f}" stroke="var(--grid)"/>'
                    + (f'<polygon points="{poly}" fill="var(--accent-soft)"/>' if poly else "")
                    + (f'<polyline points="{line}" fill="none" stroke="var(--accent)" stroke-width="2"/>' if line else "") + dots + '</svg></figure>')
        return f'<div class="hists">{out}</div><p class="note">Share supporting each hypothesis at each reading, with its 95% interval as a band; the faint line marks 50%.</p>'

    def investigation_pages(self):
        Q = [q for q in self.questions if q.get("investigation") and IQ.live(q["investigation"])]
        STANCE_SYM = {"for": ("▲", "for"), "against": ("▼", "against"), "neutral": ("·", "neutral")}
        cards, follow = [], {}
        for q in Q:
            inv = q["investigation"]
            state, lead = IQ.standing(inv)
            S = IQ.support(inv)
            hs = IQ.live(inv)
            lab, meaning = self.STANDING[state]
            follow[q["id"]] = {"v": inv.get("v", 1), "n": len(inv.get("evidence_seen") or []), "t": clip(q["text"], 140), "u": f"/investigations/{q['id']}/",
                               "tp": q.get("topic") or "", "st": lab, "at": inv.get("checked") or inv.get("framed") or ""}
            ldh = next((h for h in hs if h["id"] == lead), None)
            head = (f'<p class="standing st-{state}"><b>{lab}{": " + ldh["id"].upper() if ldh else ""}</b> <span class="muted">{meaning}</span></p>')
            hyp = "".join(
                f'<li id="{h["id"]}"><b>{h["id"].upper()}</b> {E(h["text"])}'
                + (f'<p class="xs muted">{S[h["id"]]["for"]} for · {S[h["id"]]["against"]} against · {S[h["id"]]["share"]:.0%} (95% interval {S[h["id"]]["lo"]:.0%}–{S[h["id"]]["hi"]:.0%})</p>'
                   if S[h["id"]]["n"] else '<p class="xs muted">No counted evidence yet.</p>')
                + (f'<p class="small"><b>Predicts:</b> {E(h["predicts"])}</p>' if h.get("predicts") else "") + '</li>' for h in hs)
            ev = [i for i in inv.get("evidence_seen") or [] if i in self.items]
            W = {(w["e"], w["h"]): w for w in inv.get("weighs") or []}
            def cell(e, h):
                w = W.get((e, h))
                if not w:
                    return '<td class="c muted" title="Not weighed">–</td>'
                a, b = w.get("bears"), w.get("second")
                if b is None:
                    sym, cls, txt = "…", "muted", f"First family: {a}. The second has not read it yet."
                elif IQ.counted(w):
                    sym, cls, txt = STANCE_SYM[a][0], a, f"Both families: {a}."
                elif IQ.contested(w):
                    sym, cls, txt = "?", "contested", f"Contested: one family read {a}, the other {b}. Not counted."
                else:
                    sym, cls, txt = "·", "muted", "Both families: neutral."
                return f'<td class="c {cls}" title="{E(txt + (" " + w["why"] if w.get("why") else ""))}">{sym}<span class="sr"> {E(txt)}</span></td>'
            mrows = "".join(f'<tr><th scope="row"><a href="{self.url(self.items[e])}">{E(clip(self.items[e]["title"], 90))}</a> '
                            f'<span class="evc {self.ev_class(self.items[e])[1]}">{self.ev_class(self.items[e])[0]}</span> {self.integrity_tag(self.items[e])}</th>'
                            + "".join(cell(e, h["id"]) for h in hs) + '</tr>' for e in ev)
            matrix = ('<div class="tw" tabindex="0"><table class="evmatrix"><thead><tr><th scope="col">Evidence</th>'
                      + "".join(f'<th scope="col" class="c">{h["id"].upper()}</th>' for h in hs) + f'</tr></thead><tbody>{mrows}</tbody></table></div>'
                      '<p class="note evlegend"><span><b class="for">▲</b> both model families read it as supporting the hypothesis</span> '
                      '<span><b class="against">▼</b> both read it as against</span> <span><b>?</b> the families disagree: not counted</span> '
                      '<span><b>·</b> neutral</span> <span><b>…</b> waiting for the second family</span> Hover a cell for the reasons.</p>')
            def exp_li(x):
                meas = f' <span class="small muted">Measure: {E(x["measure"])}</span>' if x.get("measure") else ""
                return (f'<li><p><b>{E(x["text"])}</b>{meas}</p><dl class="facts xs">'
                        + "".join(f'<dt>If {k.upper()} holds</dt><dd>{E(v)}</dd>' for k, v in x["expect"].items()) + '</dl></li>')
            exps = "".join(exp_li(x) for x in inv.get("experiments") or [])
            retired = [h for h in inv.get("hypotheses") or [] if h.get("retired")]
            ret = ('<details class="small"><summary>Retired hypotheses (' + str(len(retired)) + ')</summary><ul class="plain">'
                   + "".join(f'<li><b>{h["id"].upper()}</b> {E(h["text"])} <span class="muted">retired {tm(h["retired"])}</span></li>' for h in retired)
                   + '</ul></details>') if retired else ""
            ans = q.get("answer") or {}
            body = (f'<div class="wrap"><div class="pagehead"><div class="kicker"><a href="/investigations/">Investigation</a> · {E(q["status"])}</div>'
                    f'<h1>{E(q["text"])}</h1>'
                    + (f'<p class="lede">{E(inv["summary"])}</p>' if inv.get("summary") else "")
                    + f'</div>{head}<p class="actions"><button class="btn ghost sm" data-follow-inv="{q["id"]}" data-v="{inv.get("v", 1)}" data-n="{len(inv.get("evidence_seen") or [])}" aria-pressed="false">Follow</button> '
                    f'<a class="btn ghost sm" href="/questions/#{q["id"]}">The question</a></p>'
                    + (f'<p class="settles"><b>What would settle it:</b> {E(q["settles"])}</p>' if q.get("settles") else "")
                    + f'<section><h2>Hypotheses</h2>{self.forest(inv, lead)}<ol class="hyps">{hyp}</ol>'
                    '<p class="note">Support is the share of counted evidence bearing on a hypothesis that supports it, with a 95% Wilson interval. A piece of '
                    'evidence counts only where two model families, each reading it separately, agree it is for or against. A hypothesis leads only when its '
                    'interval lies wholly above every rival\'s. Evidence items are not independent experiments and are not weighted by quality: this is a '
                    'tally of how the question is moving, not a probability.</p>' + ret + '</section>'
                    f'<section><h2>Evidence against each hypothesis</h2>{matrix}</section>'
                    + (f'<section><h2>Experiments that would tell them apart</h2><ol class="exps">{exps}</ol></section>' if exps else "")
                    + f'<section><h2>How support has moved</h2>{self.history_svg(inv)}</section>'
                    + (f'<section><h2>The engine\'s answer so far</h2><div class="prose">{self.paras(ans["text"])}</div><p class="note">Confidence {E(ans.get("confidence", "?"))}, {tm(ans.get("date", ""))}.</p></section>' if ans.get("text") else "")
                    + f'<p class="note">Framed by <code>{E(inv.get("model") or "?")}</code>, version {inv.get("v", 1)}, {tm(inv.get("framed", ""))}; '
                    f'evidence weighed blind by <code>{E(inv.get("second_model") or "—")}</code>{(", " + tm(inv["checked"])) if inv.get("checked") else ""}.</p></div>')
            self.page(f"investigations/{q['id']}/index.html", f"Investigation: {clip(q['text'], 70)}", body, desc=clip(q["text"], 200),
                      active="/investigations/", scripts='<script src="/assets/investigations.js" defer></script>')
            cards.append((state, q, lead, S, hs))
        order = {"leads": 0, "undecided": 1, "unchecked": 2}
        self.inv_follow = follow   # For you reads it too, to say which followed investigations moved
        cards.sort(key=lambda c: (order[c[0]], -len(c[1]["investigation"].get("evidence_seen") or [])))
        lis = "".join(f'<li class="panel pad invcard"><div class="invstat small muted">{self.STANDING[st][0]}{": " + ld.upper() if ld else ""} · {len(hs)} hypotheses · '
                      f'{len(q["investigation"].get("evidence_seen") or [])} pieces of evidence</div><h3><a href="/investigations/{q["id"]}/">{E(q["text"])}</a></h3>'
                      f'{self.forest(q["investigation"], ld)}</li>' for st, q, ld, S, hs in cards)
        body = (f'<div class="wrap"><div class="pagehead"><div class="kicker">Inquiry</div><h1>Investigations</h1><p class="lede">Each question with evidence becomes an '
                'investigation: rival hypotheses, what each predicts, how every piece of evidence bears on each, and the experiments that would tell them apart. '
                'Two model families weigh the evidence separately; only what both agree on counts. Follow one to see when it moves.</p></div>'
                '<section id="invFollowing" hidden><h2>Following</h2><ul class="plain" id="invFollowList"></ul></section>'
                + (f'<ul class="plain invcards">{lis}</ul>' if lis else '<p class="muted">No investigation yet: questions become investigations once they have two pieces of evidence.</p>')
                + f'<script type="application/json" id="inv-index">{jdump(follow)}</script></div>')
        self.page("investigations/index.html", "Investigations", body, desc="Open questions as investigations: rival hypotheses, evidence, predictions and experiments.",
                  active="/investigations/", scripts='<script src="/assets/investigations.js" defer></script>')

    # ── explore: start anywhere, follow the connections ────────
    def explore_data(self):
        """Everything the explorer walks: discoveries with their terms, questions, confirmed links, closest matches in
        other territories and neighbours by meaning; the terms (concepts, techniques, fields) with the discoveries that
        name them; questions with their evidence; and a few starting points chosen from the data."""
        nb = self.A.get("neighbours") or {}
        acr = (self.A.get("across") or {}).get("items") or {}
        terms, tix = [], {}
        def ti(kind, name):
            k = f"{kind}:{name}"
            if k not in tix:
                tix[k] = len(terms)
                terms.append([kind, name] + ([slug(name)] if kind == "c" else []))
            return tix[k]
        qs_of = defaultdict(list)
        for q in self.questions:
            if q.get("status") == "retired":
                continue
            for i in set((q.get("evidence") or []) + (q.get("sparked_by") or [])):
                qs_of[i].append(q["id"])
        items = {}
        for it in self.by_date:
            items[it["id"]] = {"t": it["title"], "u": self.url(it), "p": it["topic"], "d": it.get("date", ""), "s": clip(it.get("summary", ""), 220),
                               "c": [ti("c", x) for x in it.get("concepts") or []], "k": [ti("k", x) for x in it.get("techniques") or []],
                               "f": [ti("f", x) for x in it.get("fields") or []], "q": qs_of.get(it["id"], []),
                               "l": [[l["id"], l["relation"]] for l in it.get("links", []) if l["id"] in self.items],
                               "x": [o for o, _ in acr.get(it["id"], [])[:3] if o in self.items],
                               "n": [o for o, _ in nb.get(it["id"], [])[:5] if o in self.items]}
        questions = {q["id"]: {"t": q["text"], "s": q["status"], "e": [i for i in q.get("evidence") or [] if i in self.items],
                               "b": [i for i in q.get("sparked_by") or [] if i in self.items], "p": q.get("topic"),
                               "u": f"/investigations/{q['id']}/" if q.get("investigation") and IQ.live(q["investigation"]) else f"/questions/#{q['id']}"}
                     for q in self.questions if q.get("status") != "retired"}
        # Starting points, each chosen by a stated rule so a first visit has somewhere to go.
        starts = []
        inv = [q for q in self.questions if q.get("investigation") and q["id"] in questions]
        q0 = max(inv or [q for q in self.questions if q["id"] in questions], key=lambda q: len(q.get("evidence") or []), default=None)
        if q0:
            starts.append({"e": f"q:{q0['id']}", "k": "A question under investigation", "t": q0["text"], "why": f'{len(q0.get("evidence") or [])} pieces of evidence so far'})
        spread, named = defaultdict(set), Counter()
        for it in self.items.values():
            for kind, key in (("c", "concepts"), ("k", "techniques"), ("f", "fields")):
                for x in it.get(key) or []:
                    spread[(kind, x)].add(it["topic"])
                    named[(kind, x)] += 1
        if spread:
            # A concept before a technique or a field: "machine learning" crosses everything and says little.
            (kind, name), tops = max(spread.items(), key=lambda kv: (len(kv[1]) > 1 and kv[0][0] == "c", len(kv[1]), named[kv[0]], kv[0][1]))
            if len(tops) > 1:
                starts.append({"e": f"{kind}:{name}", "k": "An idea that crosses territories", "t": name, "why": f"named by {named[(kind, name)]} discoveries in {len(tops)} territories"})
        cross = [(it, l) for it in self.by_date for l in it.get("links", []) if not l.get("back") and l["id"] in self.items
                 and self.items[l["id"]]["topic"] != it["topic"]]
        if cross:
            it, l = cross[0]
            starts.append({"e": f"d:{it['id']}", "k": "A link across fields", "t": it["title"], "why": f'{RELATIONS.get(l["relation"], (l["relation"],))[0]} “{clip(self.items[l["id"]]["title"], 60)}”'})
        elif acr:
            a = max((i for i in acr if i in self.items and acr[i]), key=lambda i: (acr[i][0][1], i), default=None)
            if a:
                starts.append({"e": f"d:{a}", "k": "Close across fields", "t": self.items[a]["title"], "why": "its nearest discoveries in other territories"})
        ten = [(it, l) for it in self.by_date for l in it.get("links", []) if l["relation"] == "contradicts" and l["id"] in self.items]
        conf = [q for q in self.questions if q.get("kind") == "conflict" and q["id"] in questions and q is not q0]
        conf = [q for q in conf if not q0 or q.get("topic") != q0.get("topic")] or conf
        if ten:
            starts.append({"e": f"d:{ten[0][0]['id']}", "k": "Something contested", "t": ten[0][0]["title"], "why": "a confirmed finding pulls against it"})
        elif conf:
            starts.append({"e": f"q:{conf[-1]['id']}", "k": "Which result holds?", "t": conf[-1]["text"], "why": "two lines of work disagree"})
        used = {s["e"] for s in starts}
        new = next((it for it in self.by_date if f"d:{it['id']}" not in used), None)
        if new:
            starts.append({"e": f"d:{new['id']}", "k": "The newest discovery", "t": new["title"], "why": f'added {new["added"][:10]}'})
        topics = {t["id"]: {"n": t["name"], "c": self.tidx[t["id"]] % 12} for t in self.topics}
        self.write("explore.json", json.dumps({"items": items, "terms": terms, "questions": questions, "topics": topics, "starts": starts,
                                               "concept_url": "/concepts/"}, separators=(",", ":"), ensure_ascii=False))

    def explore_page(self):
        self.explore_data()
        body = ('<div class="pagehead"><div class="kicker">Explore</div><h1>Start anywhere, follow the connections</h1>'
                '<p class="lede">Pick a concept, a technique, a field, a question or a discovery, and walk from it: to the discoveries that share it, the '
                'questions they bear on, and the territories beyond the one you started in. Your path is kept as you go, and its discoveries can be saved '
                'as a trail.</p></div>'
                '<div class="exsearch"><label for="exQ" class="small muted">Start anywhere</label>'
                '<input id="exQ" type="search" autocomplete="off" placeholder="A concept, field, technique, question or discovery" role="combobox" aria-expanded="false" aria-autocomplete="list" aria-controls="exHits">'
                '<ul id="exHits" class="exhits" role="listbox" hidden></ul></div>'
                '<section id="exStarts" class="exstarts" aria-label="Places to start"></section>'
                '<div id="explore" class="explore" aria-live="polite"><p class="muted">Loading…</p></div>'
                '<noscript><p>The explorer needs JavaScript. The <a href="/library/">Library</a>, <a href="/concepts/">Concepts</a> and '
                '<a href="/questions/">Questions</a> pages hold the same material.</p></noscript>')
        self.page("explore/index.html", "Explore", body, desc="Start from any concept, field, question or discovery and follow the connections across fields.",
                  active="/explore/", scripts='<script src="/assets/explore.js" defer></script>')

    def review_page(self):
        """Blind review of link pairs: a random sample from each stratum (linkcheck.review_sample), shown without what any
        model said. Choices stay in the browser until sent: "Send" opens a prefilled issue on the repository, and only
        the owner's issues are read. What the models said is shown only after a choice is made."""
        reviewed = {LC.key(r["a"], r["b"]) for r in self.reviews if r.get("a") and r.get("b")}
        I = self.items
        sample = LC.review_sample(self.link_strata, reviewed, per=4)
        links = {LC.key(it["id"], l["id"]): l for it in I.values() for l in it.get("links", []) + it.get("links_unconfirmed", []) if not l.get("back")}
        lab = lambda x: RELATIONS.get(x, (x,))[0]
        side = lambda o: {"id": o["id"], "t": o["title"], "s": clip(o.get("summary", ""), 600), "tp": (self.tmap.get(o["topic"]) or {}).get("name", o["topic"]),
                          "u": safe_url(o.get("url")) or "", "p": self.url(o)}
        pairs = []
        for a, b, st in sample:
            l = links.get(LC.key(a, b)) or {}
            s2 = l.get("second") or {}
            said = (f'The linking model wrote “{lab(l["relation"])}”: {l.get("note", "")}' if l else
                    "The linking model was asked and found no link." if st == "declined" else
                    "No model was asked: the pair was close in meaning, but below the bar.")
            if l and s2:
                said += f' A model of another family read it as “{lab(s2["relation"])}”.' if s2.get("relation") else " A model of another family found no link."
            pairs.append({"a": side(I[a]), "b": side(I[b]), "said": said})
        kinds = [{"k": k, "l": RELATIONS[k][0], "m": RELATIONS[k][3]} for k in LC.FAMILY]
        data = {"pairs": pairs, "kinds": kinds, "issue": self.issue_url(f"Link review for {self.persona_name()}", "")}
        n = len(self.reviews)
        body = (f'<div class="pagehead"><div class="kicker">The yardstick</div><h1>Review links, blind</h1>'
                f'<p class="lede">Two discoveries at a time, without what any model said. Choose how the first bears on the second, or “no real link”. '
                f'Your choices are how the linking is measured: see <a href="/methods/#link-review">Methods</a>.</p></div>'
                f'<div class="callout"><p class="small">The pairs are a random sample: some links the engine counts, some it wrote but does not count, '
                f'some it turned down, some it never asked about. Judge from the summaries, or open the sources. A discovery\'s page on this site shows '
                f'what the models said, so leave those for after. What the models said appears under a pair once you choose. Choices stay in this '
                f'browser until you send them; only reviews the site\'s owner sends are counted. {n} review{"s" if n != 1 else ""} recorded so far.</p></div>'
                f'<div class="toolbar"><span id="revCount" class="small muted"></span><button class="btn sm" id="revSend" disabled>Send reviews</button>'
                f'<button class="btn ghost sm" id="revClear">Clear my choices</button></div>'
                f'<ol id="revList" class="revlist"><li class="muted">{"Loading…" if pairs else "Nothing to review right now: every sampled pair has a review."}</li></ol>'
                f'<script type="application/json" id="review-data">{jdump(data)}</script>')
        self.page("review/index.html", "Review links", body, desc="Review the engine's links between discoveries, blind.", active="/review/",
                  scripts='<script src="/assets/review.js" defer></script>')

    def for_you_page(self):
        """For you: one page gathering what is new for one visitor, worked out in their browser from what they chose here
        (domains kept, people and investigations followed, saved, read). The site ships the newest arrivals, who made them
        and which questions they bear on, the investigations' current state, and suggestions for a first visit."""
        PP = self.people
        recent = sorted(self.items.values(), key=lambda it: it.get("added") or it["date"], reverse=True)[:300]
        items = []
        for it in recent:
            ks = [k for k in (PP.by_item.get(it["id"]) or []) if k in PP.P]
            qs = [q for q in it.get("answers", []) if q in self.qmap]
            items.append({"id": it["id"], "t": it["title"], "u": self.url(it), "tp": it["topic"], "a": it.get("added") or it["date"] + "T00:00:00+00:00",
                          "w": clip(it.get("why_it_matters") or it.get("summary", ""), 220), "src": it["source"], "kd": it.get("kind") or "",
                          "ec": self.ev_class(it)[0], **({"pk": ks} if ks else {}), **({"q": qs} if qs else {})})
        # For a first visit: in each domain, the people with the most discoveries there, to follow with one tap.
        suggest = {}
        for t in self.topics:
            ppl = sorted((p for p in PP.P.values() if p["topics"].get(t["id"])), key=lambda p: (-p["topics"][t["id"]], -len(p["items"]), p["name"]))[:6]
            suggest[t["id"]] = [[p["key"], p["name"], p["url"], p["topics"][t["id"]], clip(PP.affiliation_text(p) or "", 60)] for p in ppl]
        self.write("for-you.json", jdump({"topics": [{"id": t["id"], "name": t["name"], "g": i, "u": f"/topics/{t['id']}/"} for i, t in enumerate(self.topics)],
                                          "latest": self.by_date[0]["date"] if self.by_date else "", "items": items,
                                          "inv": getattr(self, "inv_follow", {}), "suggest": suggest}))
        body = ('<div class="pagehead"><div class="kicker">Yours alone</div><h1>For you</h1><p class="lede">What is new for you since your last visit: in the domains you keep, '
                'from the people and investigations you follow, and where you left off. It is put together in this browser from what you chose here; nothing is sent anywhere.</p></div>'
                '<div id="fyApp"><p class="muted">Loading…</p></div>'
                '<noscript><p>This page is put together in your browser, so it needs JavaScript. <a href="/today/">The front page</a> lists what arrived.</p></noscript>')
        self.page("for-you/index.html", "For you", body, active="/for-you/", desc="What is new for you: your domains, the people and investigations you follow, and what you saved.",
                  scripts='<script src="/assets/follow.js" defer></script><script src="/assets/foryou.js" defer></script>')

    def saved_page(self):
        body = ('<div class="pagehead"><div class="kicker">Your list</div><h1>Saved</h1><p class="lede">Discoveries you have starred. They are kept in this browser only; '
                'export them from <a href="/settings/">Settings</a> to move them.</p></div>'
                '<div class="toolbar"><button class="btn ghost sm" id="savedBib">Export BibTeX</button><button class="btn ghost sm" id="savedCsv">Export CSV</button></div>'
                '<div id="savedList" class="cards grid"><p class="muted">Loading…</p></div>')
        self.page("saved/index.html", "Saved", body, scripts='<script src="/assets/pages.js" defer></script>')

    def settings(self):
        seg = lambda k, opts: f'<div class="seg ctl" role="group" data-pref="{k}">' + "".join(f'<button type="button" data-v="{v}">{E(l)}</button>' for v, l in opts) + "</div>"
        sw = lambda k: f'<label class="switch ctl"><input type="checkbox" data-pref="{k}"><span class="sr">{k}</span></label>'
        row = lambda lab, desc, ctl: f'<div class="setting"><div class="lab">{lab}</div><div class="desc">{desc}</div>{ctl}</div>'
        topics = "".join(f'<label class="switch" style="margin:.3rem 1.2rem .3rem 0"><input type="checkbox" data-pref="hidden" data-topic="{E(t["id"])}"> <span class="dot" style="--c:{self.tvar(t["id"])}"></span>{E(t["name"])}</label>' for t in self.topics)
        body = f"""<div class="wrap"><div class="pagehead"><div class="kicker">Preferences</div><h1>Settings</h1>
<p class="lede">Changes apply instantly and are saved in this browser. Nothing is sent anywhere.</p></div>
<form class="settings">
<fieldset><legend>Appearance</legend>
{row("Theme", "Light is the default. Auto follows your system.", seg("theme", [("light", "Light"), ("dark", "Dark"), ("system", "Auto")]))}
{row("Text size", "Scales all text and spacing.", seg("size", [("s", "Small"), ("m", "Medium"), ("l", "Large"), ("xl", "Extra large")]))}
{row("Page width", "Wide uses more of large screens for tables and charts.", seg("width", [("normal", "Normal"), ("wide", "Wide")]))}
{row("Reading font", "Typeface for summaries, essays and findings.", seg("font", [("sans", "Sans-serif"), ("serif", "Serif")]))}
{row("Density", "Compact shows more per screen (shorter card text, tighter tables).", seg("density", [("comfortable", "Comfortable"), ("compact", "Compact")]))}
{row("High contrast", "Darker secondary text and borders.", sw("contrast"))}
{row("Motion", "Animations and transitions. System follows your OS setting.", seg("motion", [("system", "System"), ("reduce", "Reduce"), ("full", "Full")]))}
</fieldset>
<fieldset><legend>Content</legend>
{row("Topics", "Hide topics you are not interested in from lists, cards, the library and the map.", '<div class="ctl" style="justify-self:start;grid-column:1/-1;grid-row:auto">' + topics + '</div>')}
{row("Start page", "What opens when you visit the home page.", seg("home", [("map", "3D map"), ("today", "Front page"), ("foryou", "For you")]))}
{row("Dates", "Show absolute dates or how long ago.", seg("dates", [("absolute", "Absolute"), ("relative", "Relative")]))}
{row("Time zone", "Times in your local zone or UTC.", seg("tz", [("local", "Local"), ("utc", "UTC")]))}
{row("Library page size", "Rows per page in the Library, and rows shown at a time in the Evidence table.", seg("perPage", [(25, "25"), (50, "50"), (100, "100"), (250, "250")]))}
{row("Open sources in a new tab", "Links to papers and articles open in a new tab.", sw("newtab"))}
{row("Remember what I read", "Dim discoveries you have opened and keep your trail. Kept only in this browser; nothing is sent anywhere.", sw("markRead"))}
</fieldset>
<fieldset><legend>3D map</legend>
{row("Glow", "Bloom lighting in dark theme. Turn off for speed or clarity.", sw("bloom"))}
{row("Signal particles", "Pulses travelling along connections.", sw("particles"))}
{row("Auto-rotate", "Slow orbit when idle.", sw("orbit"))}
{row("Labels", "A few at a time, the most important first, each held long enough to read and swapped while you are not using the map; or every label that has room; or none. Pointing at anything still names it.", seg("labels", [("hubs", "A few at a time"), ("all", "All that fit"), ("none", "None")]))}
{row("Panel layout", "On the map, the Layout button offers a few arrangements, and any panel can be dragged by its title bar or resized from its corner. This puts every panel back in its standard place, unfolded.", '<button class="btn ghost sm ctl" id="layoutReset" type="button">Reset</button>')}
{row("Node size", "Scale every node.", '<input class="ctl" type="range" min="0.6" max="1.8" step="0.1" data-pref="nodeScale" aria-label="Node size">')}
</fieldset>
<fieldset><legend>Your data</legend>
{row("Export", "Download your settings, saved list, the people and investigations you follow, and your trails as JSON, to bring For you to another browser.", '<button class="btn ghost sm ctl" id="prefsExport" type="button">Export</button>')}
{row("Import", "Restore what an export holds. Anything it lacks is left as it is.", '<label class="btn ghost sm ctl">Import<input type="file" id="prefsImport" accept="application/json" hidden></label>')}
{row("Reading history", "Forget which discoveries you have opened.", '<button class="btn ghost sm ctl" id="clearRead" type="button">Clear</button>')}
{row("Saved list", "Remove every saved discovery.", '<button class="btn ghost sm ctl" id="clearSaved" type="button">Clear</button>')}
{row("Reset", "Restore all settings to their defaults.", '<button class="btn ghost sm ctl" id="prefsReset" type="button">Reset</button>')}
</fieldset>
<fieldset><legend>Keyboard</legend><p class="small">Press <kbd>?</kbd> anywhere for shortcuts: <kbd>⌘K</kbd> search, <kbd>t</kbd> theme, <kbd>g</kbd> then a letter to jump between sections, <kbd>s</kbd> to save a discovery.</p></fieldset>
</form></div>"""
        self.page("settings/index.html", "Settings", body)

    def search(self):
        idx = [{"k": "page", "t": n, "u": h} for h, n in NAV] + [
            {"k": "page", "t": "Settings", "u": "/settings/"}, {"k": "page", "t": "Saved", "u": "/saved/"}, {"k": "page", "t": "For you", "u": "/for-you/"}, {"k": "page", "t": "Data downloads", "u": "/data/"},
            {"k": "page", "t": "Archive", "u": "/days/"}, {"k": "page", "t": "Concepts", "u": "/concepts/"}, {"k": "page", "t": "Open knowledge graph & API", "u": "/api/"}]
        idx += [{"k": "topic", "t": t["name"], "s": t["description"], "u": f"/topics/{t['id']}/"} for t in self.topics]
        idx += [{"k": "theme", "t": c["label"], "s": f"{c['size']} discoveries · " + ", ".join(c["concepts"][:5]), "u": f"/clusters/{c['id']}/"} for c in self.clusters]
        idx += [{"k": "question", "t": q["text"], "s": q.get("why", ""), "u": f"/questions/#{q['id']}"} for q in self.questions if q["status"] != "retired"]
        idx += [{"k": "concept", "t": c, "s": f"{len(v)} discoveries", "u": f"/concepts/{slug(c)}/"} for c, v in self.concepts.items() if len(v) >= 2]
        idx += self.people.search_entries()
        idx += [{"k": "discovery", "t": it["title"], "s": it["summary"], "c": it.get("concepts", []) + it.get("fields", []), "a": (it.get("biblio") or {}).get("authors", [])[:8],
                 "u": self.url(it), "tp": it["topic"], "d": it["date"], "ev": (it.get("evidence") or {}).get("strength", "")} for it in self.by_date]
        self.write("search.json", jdump(idx))
        opts = "".join(f'<option value="{E(t["id"])}">{E(t["name"])}</option>' for t in self.topics)
        self.page("search/index.html", "Search",
                  '<div class="wrap"><div class="pagehead"><div class="kicker">Query</div><h1>Search</h1><p class="lede">Search titles, summaries, concepts, fields and authors. Use quotes for exact phrases and a minus sign to exclude a word.</p></div>'
                  f'<input id="q" class="search" type="search" placeholder="e.g. avalanche “neural network” -review" autofocus>'
                  f'<div class="toolbar"><select id="qt"><option value="">All kinds</option><option>discovery</option><option>person</option><option>concept</option><option>question</option><option>theme</option><option>topic</option></select>'
                  f'<select id="qtp"><option value="">All topics</option>{opts}</select><select id="qev"><option value="">Any evidence</option>{"".join(f"<option>{s}</option>" for s in reversed(STRENGTH))}</select>'
                  '<span class="muted small grow" id="qn"></span></div><div id="results"></div></div>',
                  active="", scripts='<script src="/assets/search.js" defer></script>')

    def feed(self):
        base = self.site.get("url", "").rstrip("/")
        upd = self.by_date[0]["added"] if self.by_date else datetime.now(timezone.utc).isoformat()
        entries = "".join(
            f"<entry><title>{E(it['title'])}</title><link href=\"{E(base + self.url(it))}\"/><id>{E(base + self.url(it))}</id>"
            f"<updated>{E(it['added'])}</updated><category term=\"{E(it['topic'])}\"/><summary>{E(it['summary'])}</summary></entry>" for it in self.by_date[:50])
        self.write("feed.xml", f'<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom">'
                               f"<title>{E(self.site['title'])}</title><link href=\"{E(base)}/\"/><id>{E(base)}/</id>"
                               f"<updated>{E(upd)}</updated>{entries}</feed>")


def main():
    # Python orders sets by a hash seeded at random in each process. Fixed, every build of the same data writes the
    # same files, so pages that did not change keep their ETag in visitors' browsers and are not uploaded again.
    if os.environ.get("PYTHONHASHSEED") != "0":
        os.environ["PYTHONHASHSEED"] = "0"
        os.execv(sys.executable, [sys.executable, os.path.abspath(__file__), *sys.argv[1:]])
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join(ROOT, "data"))
    ap.add_argument("--out", default=os.path.join(ROOT, "public"))
    ap.add_argument("--no-pack", action="store_true", help="leave every page and download as its own file, unpacked and unsplit (local browsing)")
    a = ap.parse_args()
    Site(a.data, a.out, pack=not a.no_pack).build()


if __name__ == "__main__":
    main()
