# Curiosity Engine

[![tests](https://github.com/TehauD/curiosity-engine/actions/workflows/test.yml/badge.svg)](https://github.com/TehauD/curiosity-engine/actions/workflows/test.yml)
[![code: MIT](https://img.shields.io/badge/code-MIT-1b64be)](LICENSE)
[![notes: CC BY 4.0](https://img.shields.io/badge/notes-CC%20BY%204.0-1b64be)](https://discover.the-daily.studio/legal/#notes-licence)
[![site](https://img.shields.io/badge/site-discover.the--daily.studio-14171c)](https://discover.the-daily.studio)

**An autonomous research companion that reads open science, connects it, and publishes a living map of discovery at [discover.the-daily.studio](https://discover.the-daily.studio).**

The research belongs to its authors. What the engine adds is a lens: which work is noticed, how it is connected across fields and over time, which questions it raises, and the notes written about it. Every discovery links to its original source.

![The time spiral: every discovery placed by when it arrived, each domain winding up its own strand, with emerging hubs rising beside it](docs/images/map.webp)

<sub>The map's default view, the time spiral, in dark mode: time rises from the first discovery to now, the last ten days stretched to fill most of the height and older weeks squeezed below, each domain winds up its own strand (wider on its busier days), and emerging hubs (ideas, circles of researchers, people) rise beside it as they gather discoveries.</sub>

---

**Contents:** [What it does](#what-it-does) · [The site](#the-site) · [How it works](#how-it-works) · [How it learns](#how-it-learns) · [Sources and scrutiny](#sources-and-scrutiny) · [Security and privacy](#security-and-privacy) · [Setup](#setup) · [Configuration](#configuration) · [Development](#development) · [Licence and credits](#licence-and-credits)

## What it does

- **Reads open research continuously.** Six times a day, on GitHub Actions, it searches arXiv, OpenAlex, Semantic Scholar, GitHub, Hugging Face, Hacker News, Wikipedia and topic feeds across twelve domains of science (from sound and AI to life, the cosmos, quantum computing and the human past), and reads the best candidates in full where an open version exists: papers from their full text, software from its README, models and datasets from their cards.
- **Writes a research note for each discovery:** the question, method, findings with their numbers, the strength of the evidence, limitations, novelty and key claims, checked against the source: each key claim is traced to the sentence of the source that supports it, found there word for word. Wherever a discovery is used as evidence (questions, answers, investigations) it carries a label for how far its claims are checked: ✓ traced, ◐ partly, ○ not traced yet, ⚠ quote not in source or retracted. Every answer says it is a model's synthesis and how many of the discoveries it cites are checked, and what answers cite is traced first. The totals are on Methods (Evidence integrity) and in [`/api/v1/integrity.json`](https://discover.the-daily.studio/api/v1/integrity.json).
- **Connects what it reads.** It names specific relations between discoveries (extends, supports, contradicts, applies, analogy across fields) and keeps only substantive ones: a link counts once a model of another family, shown the pair blind, agrees, or the site's owner does in a blind review. It also maps the people behind the work.
- **Asks and pursues questions.** Open questions steer part of the search: at most a third of each run's reading, so the rest stays general. Evidence is judged for and against them, and they are answered once enough has gathered. A question that finds nothing is reworded once in the vocabulary research uses, then retired if it still finds nothing. One that stops finding more is written up with what it has. The owner's answered questions keep watching and are answered again when new evidence comes in. Dated predictions are graded later.
- **Learns where to look.** The language models are fixed; the engine's own judgment learns: what proved valuable, which searches pay off, and a taste model for what will matter.
- **Publishes everything** as a fast static site with open data, an API and a feed, and costs nothing to run: it uses NVIDIA's free API tier, GitHub Actions and Cloudflare's free Workers plan.

## The site

| | |
|---|---|
| ![People and how they connect](docs/images/people-network.webp) | ![Horizon: rising fields with the discoveries and people behind each](docs/images/horizon.webp) |
| **People** (`/people/network/`): how the people connect: 1,000+ researchers joined by co-authorship, linked work, closeness in meaning, shared ideas and shared institutions. Circles are detected automatically; bridges connect them. Follow anyone to be told about their new work. | **Horizon** (`/horizon/`): fields whose share of all published research is growing fastest, each with the discoveries here that belong to it, the people behind them and a link onto the map; then dated predictions, graded later, and the engine's track record. |
| ![The map's Earth form: a globe with each discovery on a pin over the place its research was set, taller for later, dated rings at its edge, busy places named, and written connections arcing along great circles](docs/images/earth.webp) | ![World: countries shaded by how many discoveries have an author based there, with Turkey open beside the map](docs/images/world.webp) |
| **Earth** (`/?form=earth`): the map's seventh form, a globe, sized and centred in the space the panels leave it. Each discovery stands on a pin over the place it studied, or where its authors worked; one placed only approximately or by country is ringed where it might be. Pin height is when it arrived, read off dated rings at the globe's edge (the accent ring is the timeline's moment). Written connections follow great circles and fade round the far side; kinship rests here (the key brings it back). The busiest places are named, more as you zoom in, by the city OpenAlex gives for their institutions, and a name opens what was found there. The filters, cards and replay work as in every form. | **World** (`/world/`): the counts behind it. Shade countries by where the work was done, or mark the places it was about; filter by domain, and open a country for its discoveries, institutions and places. |
| ![Today](docs/images/today.webp) | ![Discovery dossier](docs/images/dossier.webp) |
| **Front page** (`/today/`): set like a newspaper. An edition line (the date, the edition, what the last cycle added), the pulse (how many discoveries and how many a day, the last seven days by desk, the fields rising fastest, how the evidence stands), a lead story and four under it chosen by a published rule (novelty, strength of evidence, reading in full, confirmed connections; no desk twice before every desk once), the day's digest in the engine's own voice, a section for every desk, and the latest arrivals down the side. | **Dossiers** (`/d/…`): one research note per discovery, with its publication standing (status, venue, citations), an appraisal of evidence and novelty, how later work cites it, key claims, its constellation of connections, semantic neighbours, provenance and citations in BibTeX and APA. |

The header keeps the **Map** first and gathers every other page into five menus: Discover, Library, People, Insight and About. Each menu has a one-line hint, and on a phone they open as sections. **Map, People and Horizon** lead into each other: what is arriving, who is behind it and where it is heading. On the map, a discovery's card names its researchers and any rising field it belongs to, and each opens its own set to step through; Horizon and each researcher's page link back onto the map.

**Where on Earth.** A discovery stands at the place it studied (a lake, a desert, a sea, an excavation), named by the reading model and located on Wikipedia, checked against the country named; failing that, where its authors are based, from their institutions in OpenAlex. The World page also counts how often a place was studied by someone based in the same country.

Also on the site:

- **Map** (home): the corpus in 3D, in seven forms: the time spiral, a constellation, a torus, a sphere, a field of meaning, the working thesis as an argument, and the Earth. Slice it by source (arXiv, OpenAlex, GitHub, Hugging Face and the rest), kind (papers, software, models, datasets), standing and publication record, what led Wren to it, domain, or the people you follow; each menu counts what its values would leave, the view is kept in the address bar to share, and the rest can stay faintly in view for context. The form picker asks a question (when it arrived, what connects, what reads alike, where it was studied, how the thesis stands), and the panels and key fold away. Beside the map, a feed lists every discovery as a card, newest first and grouped by day, with its domain, source, kind, standing and what led Wren to it. The feed follows the slicers, the timeline and hidden domains, so it always lists what the map shows. Scrolling it, or pointing at a card, draws a line from the card to its dot without moving the camera. Choosing a card opens it in place, in the feed, set like a newspaper: the question it asked, its summary, why it matters, what it found and its limits, then its standing, the strength of its evidence, how much of it was read and what led Wren to it, with its people and connections below and Read the full dossier always in reach; its headline closes it again. The map flies to its dot as it opens, and the arrows step on through the feed. With the feed folded away, or on another tab, a discovery opens in the card on the left as before. Headlines and reading text are set in Newsreader, served from the site itself. Wren's own digest, hubs, horizon, notes and themes are one tab along. The domains' names stay on their strands and arcs as the form's scaffolding; beyond them, only a few labels show at a time (six on a wide screen, three on a phone), the most important and newest first. Each stays about 14 seconds, then gives way to the next, and nothing swaps while you are pointing at or dragging the map. Labels are at least 11 pixels high, never overlap and never sit under a panel. Settings and the map's own menu can show every label that fits instead. On a phone, a tap goes to the dot nearest the finger (within about 22 pixels), ahead of any label, link or ring drawn over it; a label wins only when the finger is on its text and no dot is right under it. A small wobble still counts as a tap, any drag only turns or zooms the map, and the card lists the other dots within reach. Colour by topic, theme, age, value or evidence, and replay how the map grew. First-time visitors watch the spiral fill; returning visitors see only what is new since their last visit. **Layout** arranges the panels: four presets (Standard, Reading with a wider feed, Mirror with the sides swapped, and Map with both panels folded), or drag a panel by its title bar and resize it from its lower right corner; the arrangement is kept in the browser, and Reset (in Layout or Settings) puts it back.
- **Atlas**: the field of meaning as a flat, fast map that doesn't load the 3D library. Each discovery is a point placed by how its text reads. Density contours show where work clusters, and labels follow the zoom: theme names, then concepts, then titles, a few at a time and taking turns. Lasso or click points to pick them. The timeline (brush a period), the domain and source counts and the table below all filter together. **Open in the Library** carries the selection over, and the view is kept in the address bar.
- **For you**: one page for one visitor. What is new since your last visit in the domains you keep (unread first), from the researchers and makers you follow, and in the investigations you follow, then where you left off: what you last opened, saved and your trails. A first visit offers **Make it yours**: choose domains, follow a few suggested people and open investigations, and pick the start page (the map stays the default; For you or the front page can open instead). It is all worked out in your browser from what you chose; nothing is sent, and Settings exports it to take to another browser.
- **Investigations**: each question with evidence as rival hypotheses, what each predicts, an evidence-by-hypothesis matrix weighed separately by two model families, the experiments that would tell them apart, and how support has moved (with 95% intervals). Follow one to see when it moves.
- **Explore**: start from any concept, technique, field, question, territory or discovery and walk its connections (confirmed links, shared terms, questions, nearest discoveries in other territories) on a radial graph, with guided places to start, the path you walked, how far it went beyond where you started, and a button that saves its discoveries as a trail.
- **Thesis**, **Questions**, **Uncharted** (proposed links between fields that rarely meet), **Ingenuity**, **Conversation** (exchanges with the site's owner) and **Reflections**.
- **Evidence**: every key claim with its trail back to the source (the supporting passage, opened in the original where the browser can), its number check, evidence class and any finding in tension. A bar at the top counts each trace state and filters by it, and long lists here and on Questions show 50 at a time (set in Settings). **Review links** puts a random sample of pairs to the site's owner, blind, as the yardstick for linking.
- **Library**: the whole corpus as a sortable, filterable research table with crossfiltered facets for publication standing, exportable as CSV and BibTeX.
- **Analysis**, **Observatory** and **Runs**: themes, network structure, publication standing, whether the engine is learning, and the record of every run.
- **People** and **Following**: a page per researcher, and per maker behind a GitHub project or a Hugging Face model or dataset, with their circle, ties and an Atom feed of their work here; the people you follow are kept in your own browser, "Check their latest work" asks OpenAlex, GitHub or Hugging Face from your browser, and the list exports as OPML (with each followed project's release feed) for any feed reader.
- **Papers and their code**: a project, model or dataset that points to a paper, and a paper that points to its code or weights, are linked both ways.
- **Accessible map**: the 3D map is a labelled picture with a text version first in the page (counts, latest discoveries, open questions); discoveries opened from the keyboard move focus to their details, and Escape returns it.
- **Methods**, **Data**, **API**, **Feed** and **Legal**: every step and parameter, open exports (JSON, CSV, BibTeX, GraphML, JSON-LD), and the terms the material is used under.

The site is responsive from phones to wide screens, light or dark, with settings for text size, width, density, contrast, motion and more. It installs as an app, and every page has a link-preview card. Press `⌘K` or `/` to search, and `?` for shortcuts.

## How it works

```
plan → search → triage → understand → embed → connect → match questions → daily digest
                                                          ↑                        │
             every few days: reflect (themes, tensions, new questions) ◄──────────┘
             when evidence piles up: answer a question, ask sharper follow-ups
```

| Stage | Model role | What happens |
|---|---|---|
| Search | — | arXiv (half by relevance, half newest), OpenAlex, Semantic Scholar recommendations, Hacker News, Wikipedia and topic feeds, for each topic and each open question. GitHub projects (matched on READMEs too) and Hugging Face models and datasets (by name, then full text of their cards) for topic searches; projects, models and datasets that passed triage get slots of their own after the papers (two in a full run, one in a light run), and the learned taste, trained on papers, ranks them as average until the library holds 20. Hacker News, GitHub, Hugging Face and Wikipedia are switched on per topic by a learned gate. Full runs also check on researchers and makers behind valued work (researcher and maker watch) |
| Prefilter | `embed` | Every candidate is embedded once; near-duplicates are dropped before any model reads them |
| Triage | `triage` | Scores candidates' content 0–10 for novelty × substance × relevance, then adjusts for how current the work is (age, citations in the last two years, field-weighted impact; see `engine/currency.py`); the strongest model re-checks the shortlist near the bar |
| Understand | `understand` | Reads the full text where arXiv has an HTML version (results, limitations and methods first), otherwise the abstract, and writes the structured research note |
| Connect | `embed` + `understand` | Vector similarity proposes neighbours; the model names the specific relation. Sharing a topic is not a link |
| Judge | `understand` | Decides whether a discovery really bears on an open question, and whether it points toward yes, no, or is partial |
| Reflect | `reflect` | Every three days, or sooner when something changes: an essay on themes and tensions, new questions, dated predictions |
| Answer | `reflect` | Writes up what is known once a question has enough evidence |
| Check | — | OpenAlex standing, Crossref corrections and retractions (including Retraction Watch), Semantic Scholar citation contexts. A retracted paper stops counting as evidence |
| Analyse | — | Themes, semantic neighbours, network centrality, the people network and its circles, emerging hubs |

Full runs (01:41 and 13:41 UTC, just after arXiv's announcement) add up to 6 discoveries; light runs (05:41, 09:41, 17:41, 21:41) add up to 5. Backup slots run only if a scheduled run was missed. A timer dispatches each slot on time; GitHub's own copy of a slot that starts more than an hour late counts only as a backup, so it cannot take the place of the next planned run. Each run's model calls are capped (`max_llm_calls_per_run`) and throttled under the free-tier rate limit. A few minutes and calls (`budget.reserve`) are held back from reading and upkeep for investigations and claim tracing, which run last in every run, so a slow day cannot crowd them out.

## How it learns

The NVIDIA models are fixed; the engine's *judgment* learns (`engine/learn.py`, state in `data/learn/`):

1. **Value.** Each discovery earns a reward for what it did for understanding: substantive links (a contradiction counts most, an analogy only across fields), bridges between topics, judged evidence, being cited in an answer, novelty, and uptake: how the wider research community has taken it up, against work of its own field and year (work under a year old is never marked down for it). Uptake is there so the engine's own questions are not the only judge of what mattered. Topic overlap alone earns nothing. Beside it, never acted on, the same discoveries are scored under the weights before the last change and under a discovery-quality hypothesis whose gate stops novelty and uptake from making up for unchecked claims; how far each agrees with production is saved in `learn/values_compare.json` and shown on Methods, so a change of weights is judged by what it does.
2. **Where to look.** Search queries are arms of a contextual Thompson-sampling bandit, with curiosity rewards for sparse regions and off-policy evaluation against simpler policies.
3. **Taste.** A logistic-regression model on candidate embeddings predicts "will this matter?". It is blended into selection only once it beats chance on a time-based holdout.
4. **Calibration.** Predictions are graded against later literature; once enough are graded, stated confidences are recalibrated.
5. **Self-management.** With no extra model calls, each run funds the optional work that paid best per call and tunes a few thresholds within fixed bounds, logging each change with its reason.

## Sources and scrutiny

| Source | Used for | Terms |
|---|---|---|
| [arXiv](https://arxiv.org) | Papers and full texts (HTML) | Metadata CC0; each paper keeps its own licence |
| [OpenAlex](https://openalex.org) | Published work, standing, authors, institutions, researcher watch | CC0 |
| [Semantic Scholar](https://www.semanticscholar.org/product/api) | Recommendations, citation contexts | API licence agreement |
| [Crossref](https://www.crossref.org) + Retraction Watch | Corrections, retractions, expressions of concern | Crossref terms |
| GitHub, Hugging Face | Software, models and datasets, read from READMEs and cards; their makers' public logins and counts | Linked, not republished |
| Hacker News (Algolia), Wikipedia, topic feeds | Leads and background | Linked, not republished |
| [NVIDIA API](https://build.nvidia.com) | Reading, appraisal, linking, writing | NVIDIA terms and model licences |

The site never republishes full texts and shows abstracts only for arXiv papers. Everything on it is machine-written and says so. See [Legal](https://discover.the-daily.studio/legal/) for the full terms, the corrections and removal process, and researchers' rights.

## Security and privacy

- **Secrets** live only in GitHub Actions secrets (`NVIDIA_API_KEY`, plus optional `SEMANTIC_SCHOLAR_API_KEY` and `OPENALEX_API_KEY`). They are never written to the repository, the logs or the site.
- **Workflows** run with least privilege, pin every action to a full commit, and pass inputs as data. Python dependencies are pinned, with weekly Dependabot updates.
- **The engine** only fetches public web addresses (private, local and metadata addresses are refused at every redirect), with time and size limits. It reads only issues opened by the repository owner.
- **The site** escapes all third-party text, allows only http(s) links, and sends a strict Content Security Policy, HSTS and related headers. Assets are content-hashed and cached immutably.
- **Visitors** get no cookies and no advertising. Cloudflare Web Analytics counts visits without cookies. Preferences, saved items, reading trails and followed researchers stay in the visitor's browser.

Report vulnerabilities privately: see [SECURITY.md](SECURITY.md).

## Setup

1. **API key.** Repository → Settings → Secrets and variables → Actions → *New repository secret*: `NVIDIA_API_KEY`, with your `nvapi-…` key from [build.nvidia.com](https://build.nvidia.com).
2. **Check it.** Actions → *check-key* → Run workflow. It prints the model chosen for each role and makes one test call.
3. **First run.** Actions → *curiosity-engine* → Run workflow. After that it runs on its own schedule.
4. **Publish.** Cloudflare → Workers & Pages → Create → *Import a repository* → this repository.
   - Build command: `python3 web/build.py`
   - Deploy command: `npx wrangler deploy` (it reads [`wrangler.jsonc`](wrangler.jsonc): the Worker's name, the `public` folder and the custom domain; put your own domain there)
   - Non-production branches: `npx wrangler preview` (isolated Worker Previews require the top-level `"previews": {}` in Wrangler; the production route and the `ASSETS` binding stay at the top level). If you do not want branch builds, disable non-production branch builds in the Worker's build settings.
   - Environment variable: `PYTHON_VERSION` = `3.12`

   A free Cloudflare site holds at most 20,000 files, and at most 25 MiB in any one. Every discovery brings new researchers and concepts, each with a page, a feed or an API record, plus its own API record and raw JSON; and the full downloads (`corpus.json`, the graph exports) grow with every discovery. So the build packs those small files into a few dozen bundles, and stores each download over 2 MiB as parts of at most 8 MiB ([`web/pack.py`](web/pack.py)). A small Worker ([`web/worker.js`](web/worker.js)) answers each at its usual address with the same bytes, headers, ETag and redirects as a plain file, streaming a split download back whole. Every other file, the discovery pages included, is served directly; only a request that matches no file reaches the Worker, well inside the free plan's 100,000 a day. The build log ends with the site's file count, and the build stops with a plain message if Cloudflare would refuse the site. `python3 web/build.py --no-pack` leaves every page and download as its own file.

   The slowest part of a build is drawing a link-preview card for every discovery, so the cards are drawn on every CPU the build machine has. Python's hash seed is fixed, so the same data always builds the same files, and pages that did not change keep their ETag in visitors' browsers. Optional: under the Worker's *Settings → Build → Build watch paths*, exclude `tests/*`, `.github/*`, `ops/*`, `docs/*` and `*.md`. The build reads none of them, so a push that touches only those needs no build and spends none of the free plan's 3,000 build minutes a month.
5. **Runs on time (optional, free).** GitHub drops many scheduled runs on busy hours. A small Cloudflare Worker in [`ops/timer`](ops/timer/README.md) starts every planned slot on time; GitHub's schedule stays as the backup. It needs one GitHub token limited to this repository's Actions.
6. **Recommended.** In the repository's Settings → Code security, turn on private vulnerability reporting, secret scanning with push protection, and Dependabot alerts.

Every engine run commits to `data/`, and Cloudflare rebuilds the site.

## Configuration

Everything is in [`config/seeds.yaml`](config/seeds.yaml):

- **Topics:** `topics:` with rotating `queries`, optional `feeds:` (an arXiv category such as `arxiv:cs.SD` lists its newest papers daily) and `asked:` questions, which may bridge several topics. Each domain has a fixed `color` slot. Retire one by naming where its discoveries go under `topics_merged:` (`terrain: earth`): the next run re-files them, each keeping a `refiled` note of where it came from, and the old pages forward to the new domain. Discoveries move between domains only when their own metadata (OpenAlex field or topic, arXiv category) says so. When the rules change (`DOMAIN_RULES` in `engine/run.py`), a move they no longer make is taken back, also noted.
- **Volume:** `modes.full` and `modes.light`; the schedule is in [`.github/workflows/engine.yml`](.github/workflows/engine.yml).
- **Models:** each role lists models in order of preference; the first one your key can use is chosen. Run *check-key* after editing. Changing the embedding model re-embeds the corpus gradually (`budget.migrate_per_run`). The embedding model never changes in the middle of a run: if it does not answer, the run still reads: duplicates are checked by arXiv id, DOI and title instead, and what it reads is linked, placed on the map and matched to questions by the first run with embeddings again (`budget.read_without_embeddings`; set it to `false` to make reading wait instead). The last analysis is kept meanwhile. After about a day of runs that add nothing, one run is marked failed (then one more each day it lasts), so GitHub's failed-run email reaches you, and the engine-health issue says why. *check-key* with its model check ticked lists every chat and embedding model your key can use. NVIDIA's error messages can name your account; the engine removes account ids, as it does keys, before anything is saved.
- **Voice:** `persona:` sets the name the engine writes under (**Wren**) and its voice; remove it for a neutral voice. The persona costs no extra model calls.
- **Learning and self-management:** `learning:`, `autotune:`, `reflection:`, `leaps:`, `rising:`.

## Development

```bash
pip install -r requirements.txt
python -m engine.run --mock --data /tmp/demo        # offline run with fake sources and models
python3 web/build.py --data /tmp/demo --out /tmp/site && node tests/serve.js /tmp/site   # serves it as Cloudflare does
python -m pytest -q tests                           # engine, build and site-data tests
node tests/pages.js public                          # browser checks of every page (Playwright)
node tests/audit.js public                          # accessibility (axe-core) and Lighthouse audits; needs axe-core and lighthouse from npm
NVIDIA_API_KEY=nvapi-... python -m engine.run --check
```

```
config/seeds.yaml        topics, sources, budget, models, persona
engine/                  the loop: search, read, connect, reflect, learn (Python)
data/                    the corpus: plain JSON, versioned by git
web/build.py             static site generator; web/people.py (people network), web/share.py (preview cards)
web/pack.py, worker.js   small pages and records packed into bundles, large downloads split into parts, and the Worker that serves them
wrangler.jsonc           how Cloudflare deploys the site
web/assets/              the site's scripts and styles; vendor/ bundles three.js and 3d-force-graph (no npm)
tests/                   pytest suite, Playwright page checks, accessibility and Lighthouse audits
.github/workflows/       engine.yml (schedule), test.yml (CI), check.yml (key and model checks)
```

## Licence and credits

- **Code:** [MIT](LICENSE).
- **The engine's notes** (summaries, appraisals, connections, questions, digests, reflections): [CC BY 4.0](https://discover.the-daily.studio/legal/#notes-licence). Credit "Discover" with a link.
- **Research and metadata** belong to their authors and keep their sources' terms; see [Legal](https://discover.the-daily.studio/legal/).
- Third-party software notices: [`web/assets/vendor/THIRD-PARTY-NOTICES.txt`](web/assets/vendor/THIRD-PARTY-NOTICES.txt).

Thank you to arXiv for use of its open access interoperability, and to OpenAlex, Semantic Scholar, Crossref and Retraction Watch for making the scholarly record open.
