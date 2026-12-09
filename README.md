# Curiosity Engine

A rolling discovery loop that runs on GitHub Actions, thinks with NVIDIA's free API, and publishes a public corpus of discovery to **[discover.the-daily.studio](https://discover.the-daily.studio)**.

Six times a day it turns the loop once: two **full** runs (01:17 and 13:17 UTC, the first just after arXiv's daily announcement) that also read the arXiv category feeds and may add up to 6 discoveries, and four **light** runs in between that only search and add up to 4. Fewer, better-read discoveries: the aim is understanding, not volume.

```
plan → search → triage → understand → embed → connect → match questions → daily digest
                                                          ↑                        │
             every few days: reflect (themes, tensions, new questions) ◄──────────┘
             when evidence piles up: answer a question, ask sharper follow-ups
```

| Stage | Model role | What happens |
|---|---|---|
| Search | none | arXiv, Hacker News, Wikipedia and optional RSS feeds, for each seed topic and each open question. Hacker News and Wikipedia are switched on per topic by a learned gate (a Beta belief that a search there yields something that passes triage, Thompson-sampled, with a floor so a source can earn its way back) |
| Prefilter | `embed` | Every candidate is embedded once; near-duplicates of the corpus or of each other are dropped before any model reads them, and the vectors are reused by the taste model |
| Triage | `triage` (small, fast) | Scores candidates 0–10; most are discarded. `python -m engine.run --bench-triage` (or *check-key* with *bench_triage*) compares fast models against the strongest one on live candidates |
| Understand | `understand` (large) | Reads the paper's full text where arXiv has an HTML version (results, limitations and methods first), otherwise the abstract, and writes a structured research note: summary, research question, method, findings with numbers, evidence type and strength, limitations, novelty, claims, concepts, techniques, fields. Thin candidates get their page text fetched first; arXiv papers carry authors, categories and DOI |
| Connect | `embed` + `understand` | Vector similarity finds neighbours; the model names the specific link (extends / supports / contradicts / applies / analogy), three new discoveries per call. Only substantive links are kept (contradicts, extends, applies, independently supports, or an analogy across fields); sharing a topic is not a link |
| Judge | `understand` | Similarity only proposes a discovery as evidence for an open question; the model decides whether it really bears on it, and whether it points toward yes, no, or is partial. Open questions steer each run's search, and a question searched 8 times without evidence rests |
| Reflect | `reflect` (reasoning) | Essay on themes and tensions; picks the next questions to chase. Runs every 3 days, and sooner (at most every 12 hours) when a question is answered or goes quiet or a prediction is graded. Questions must be ones papers in the coming weeks could plausibly bear on, with at most one long shot; it sees which earlier questions went quiet and how its predictions fared |
| Answer | `reflect` | Writes up what's known once a question has enough evidence |
| Deepen | `understand` | Each run re-reads a few older discoveries written before the research note existed, so the corpus upgrades itself |
| Analyse | none | Themes (k-means on embeddings, named by c-TF-IDF), semantic neighbours, PageRank and betweenness, similarity baselines and outliers → `data/analysis.json` |

A run uses about 30 API calls (hard cap: `budget.max_llm_calls_per_run`), throttled under the free-tier rate limit.

## How it learns

The NVIDIA models are frozen; the engine's *judgment* learns (`engine/learn.py`, state in `data/learn/`):

1. **Value.** Each discovery earns a reward from what it did for understanding: substantive links (a contradiction counts most, an analogy only across fields), a cross-topic bridge, judged evidence for an open question, being cited in an answer or in grading a prediction, and novelty. Topic overlap alone earns nothing, so the search policy can't learn to chase easy-to-link papers.
2. **Where to look.** Search queries are arms of a Thompson-sampling bandit. Valuable queries get searched more, weak ones rest, and reflections invent new queries from the performance table.
3. **Taste.** A logistic-regression model on candidate embeddings predicts "will this matter?", scored on a time-based holdout against the LLM's triage. Once it beats chance it is blended into selection, weighted by how well it scores.
4. **Calibration.** Reflections make dated predictions with confidences; later runs grade them.

A stable 2D semantic atlas of the corpus is recomputed each run for the time-lapse.

## Layout

```
config/seeds.yaml        topics, sources, budget, model preferences  ← edit this
engine/                  the loop (Python)
data/                    the corpus: plain JSON, versioned by git
web/build.py             static site generator (stdlib only)
web/assets/               app.js (prefs, themes, search), charts.js, mind.js (3D map), page scripts
web/assets/vendor/       bundled three.js + 3d-force-graph (no npm needed at build time)
.github/workflows/       engine.yml (every 4h), check.yml (test your key)
```

## The site

Light theme by default; dark and "follow system" are one click away (or press `t`). Everything else is in **Settings** (`/settings/`, or the sliders icon for quick access): text size, page width, reading font, density, high contrast, motion, absolute or relative dates, time zone, start page, topics to hide, library page size, links in new tabs, read-tracking, and the 3D map's glow, particles, labels, rotation and node size. Preferences, saved items and reading history stay in your browser and can be exported. `⌘K` or `/` searches everything; `?` lists shortcuts.

- **Map** (home): the corpus in 3D. Spheres are discoveries (colour = topic, size = connectedness, new ones pulse), wireframe crystals are concepts that bridge topics, gold shapes are questions being chased. Edge colour gives the relation family (blue agreement, orange tension, teal cross-field) and arcs mark analogies. Click to fly in and inspect, filter relations, replay how the map grew. **Colour by** topic, theme, age, value or strength of evidence, and **arrange by** topic or by theme: themes (groups of discoveries that read alike, whatever their topic) appear as soft regions you can open for their topic mix, shared concepts and most connected members. The side panel has *Today*, *What I notice* (observations computed from the corpus: the largest and most cross-cutting themes, the strongest bridge between topics, tensions, unconnected discoveries, the question closest to an answer, the least familiar recent discovery) and *Themes*.
- **Dossiers** (`/d/…`): a research note per discovery: authors and bibliographic line, plain-words explanation, question and method, findings, an appraisal of evidence strength and novelty with limitations, key claims, abstract, a constellation of its connections, semantic neighbours with similarity scores, provenance (how it was found, triage and taste scores, models used), and citations in BibTeX/APA.
- **Library** (`/library/`): the whole corpus as a sortable, filterable research table (topic, source, evidence, novelty, kind, theme, date; phrase and exclusion search), with crossfiltered slicers for publication standing: status (published, preprint, retracted), publication year, citations, citation percentile, field-weighted impact, open access, venue, institution and field. Drag across a histogram to filter by a range; each facet counts what the other filters leave. Filters live in the URL; exports CSV and BibTeX (published papers export as `@article`/`@inproceedings`).
- **Observatory → How it learns where to look**: the search policy is a contextual bandit (linear Thompson sampling over query meaning, topic, origin and how explored a region is) with model-proposed query variants, curiosity rewards (sparse regions, learning progress), partial rewards that firm up as discoveries mature, and off-policy evaluation comparing it with the previous per-query bandit, a greedy policy and random choice. Tune with `learning.exploration` and `learning.intrinsic_weight` in `config/seeds.yaml`.
- **Self-management** (Runs page → *How it manages itself*): with no extra model calls, each run measures what every kind of optional work (reading new papers, re-reading older notes from full text, re-checking links, judging evidence) produced per call and funds the best-paying work first in the next run; light runs bank calls they don't need for the next full run; and a few thresholds tune themselves from labels the engine produces anyway (how many checked pairs became links, how much proposed evidence was kept, how often the strongest model reversed triage, how many searches answered questions needed), each within fixed bounds and logged with its reason. `autotune:` in `config/seeds.yaml` turns either off.
- **Questions** (`/questions/`): every question with its time horizon, searches so far, the evidence kept (with whether it points toward yes, toward no, or is a related result or method, and why) and how many candidates were rejected; totals for the whole line of thought: questions, searches, evidence checked and kept, answers, predictions and reflections (with what prompted each).
- **Runs** (`/runs/`): every run's results, per-stage timings, sources, warnings and its console log (secrets scrubbed), with trend charts and a live countdown to the next scheduled run (from the workflow's cron, adjusted by how late GitHub has started recent runs). Every page's stats line and footer show the next run time.
- **Analysis → Publication & standing**: peer-reviewed share, citations, top-cited percentiles, open access, venues and institutions; every tile and bar opens that slice of the Library.
- **Analysis** (`/analysis/`): composition over time, evidence by topic, an interactive semantic atlas, themes with topic mix and cohesion, frequent and emerging concepts, concept co-occurrence, network structure (degree, centrality, links and affinity between topics), similarity baselines, authors, fields, techniques, arXiv categories, the frontier of least-connected discoveries, and discovery lag. Every chart has a table view.
- **Topics, concepts, themes** each have their own pages with charts; **Questions**, **Reflections** (with predictions), **Today** and daily archive.
- **Observatory** (`/observatory/`): is it learning? The run funnel, learned taste vs LLM triage, where it chooses to look, prediction calibration, saturation, and a time-lapse of the semantic map filling in.
- **Methods** (`/methods/`): the pipeline, models, appraisal rubric, analysis methods, every parameter, the run log, and known limitations.
- **Data** (`/data/`): the corpus as JSON, CSV, BibTeX, GraphML and per-item JSON, with a schema. Plus an Atom feed.
- **Legal** (`/legal/`): sources and acknowledgements, licences, privacy and removal requests. The engine's own notes are licensed CC BY 4.0; third-party metadata keeps its sources' terms; the code is MIT.

## Sources and scrutiny

Candidates come from arXiv (half by relevance, half newest), **OpenAlex** search for published journal and conference papers (question searches get the most), **Semantic Scholar** recommendations of papers like each topic's most valued discoveries, Hacker News, Wikipedia and topic feeds. After reading, the engine checks what it kept against the literature, with no model calls: **Crossref** notices (corrections, retractions, expressions of concern, including Retraction Watch) for published papers, and Semantic Scholar's record of who cites each discovery and why. A retracted paper stops counting as evidence. Semantic Scholar works without a key but rate-limits heavily; for more citation checks per run, request a free key and add it as the repository secret `SEMANTIC_SCHOLAR_API_KEY` (optional).

## Voice

The engine writes under a name, **Wren**, set with `persona:` in `config/seeds.yaml` (change the name or the `voice` description, or remove the block for a neutral voice). Wren's daily thought, its note to itself after each reflection, and the first-person digests come from the same model calls the engine already makes, so the persona costs no extra calls or tokens. The state on the map ("Following a lead", "Puzzling over a tension") is computed from the engine's records, not written by a model. Methods says plainly that Wren is an automated engine, not a person.

**Talking with Wren.** Each reflection leaves one question for the site's owner, shown on the map and on `/conversation/`. The "Answer" link opens a prefilled GitHub issue titled `Answer to Wren [w-…]`; an issue titled `Tell Wren: …` writes to it unprompted. Each run reads open issues **opened by the repository's owner only** (anyone else's are ignored), adds them to `data/dialogue.json`, closes them with a short note, and the next reflection answers them and lets them shape its questions (it still weighs them against the evidence). Replies are public. This uses the run's own `GITHUB_TOKEN` (`issues: write`) and no extra model calls.

**Uncharted connections.** On full runs the engine looks for pairs of discoveries from different domains that share a mechanism or structure; the reflective model names a specific idea from each side and how they might connect (Swanson's literature-based discovery). OpenAlex counts the papers that mention both: a proposal is kept only if each idea has its own literature (`min_term_papers`) but they almost never appear together (`max_together`). Kept leaps appear on `/uncharted/` with how to test them and why they may be wrong, and are re-checked weekly for papers published since. One model call per full run; settings under `leaps:`. An optional `OPENALEX_API_KEY` secret raises OpenAlex's free daily allowance.

**Horizon: forecasts and rising fields.** Reflections make up to three dated predictions. *Paper* predictions state up front what would make them true (`resolves_if`) and how to search for them; they are graded against arXiv and OpenAlex searched over their own window plus the engine's own discoveries, so a paper the engine skipped still counts. *Count* predictions forecast an idea's share of all papers in OpenAlex over a coming window and are graded by counts alone, no model call (both windows measured at the same age, as a share of everything indexed, because OpenAlex indexes recent work late and keeps adding sources). After 12 graded predictions, stated confidences are recalibrated (Platt scaling, shrunk toward "as stated") and both are shown. On full runs, ideas from the corpus are looked up in OpenAlex by year (one request each) to find literatures whose share is rising fastest; Wren's count predictions are made about those. All on `/horizon/`; settings under `rising:`.

**Bridge questions.** Questions under `asked:` can list several `topics:`; they are marked as bridges between those domains on the Questions page.

## Setup

1. **API key.** Repo → Settings → Secrets and variables → Actions → *New repository secret*: name `NVIDIA_API_KEY`, value is your `nvapi-…` key from build.nvidia.com.
2. **Test it.** Actions → *check-key* → Run workflow. It prints the model chosen for each role and makes one test call.
3. **First run.** Actions → *curiosity-engine* → Run workflow. After that it runs on its own schedule.
4. **Cloudflare Pages.** Workers & Pages → Create → Pages → *Connect to Git* → choose this repo.
   - Build command: `python3 web/build.py`
   - Build output directory: `public`
   - Environment variable: `PYTHON_VERSION` = `3.11`
   - Then *Custom domains* → add `discover.the-daily.studio` (Cloudflare adds the DNS record for you).

Every engine run commits to `data/`, and Pages rebuilds the site.

## Tuning

- **Topics:** edit `topics:` in `config/seeds.yaml`. Each topic rotates through its `queries`; add `feeds:` for blogs or journals you like. For an arXiv category use `arxiv:cs.SD` (or `arxiv:cs.SD+eess.AS`): it lists the newest papers the engine hasn't seen yet, every day. arXiv's own RSS feeds are empty at weekends and only hold the latest announcement, so rss.arxiv.org URLs are read the same way.
- **Volume:** `modes.full` / `modes.light` in `config/seeds.yaml` (they override `budget`), and the cron schedule in `.github/workflows/engine.yml` (its first line is the full-run schedule; the site reads both to label upcoming runs).
- **Models:** each role lists models in order of preference; the first one your key can see is used. Run *check-key* after editing.
- If you change the embedding model, older discoveries are re-embedded a batch per run (`budget.migrate_per_run`, newest first) until the whole corpus uses the new one.

## Local

```bash
pip install -r requirements.txt
python -m engine.run --mock --data /tmp/demo      # offline run with fake sources and models
python3 web/build.py --data /tmp/demo --out /tmp/site && python3 -m http.server -d /tmp/site
NVIDIA_API_KEY=nvapi-... python -m engine.run --check
```

Everything on the site is machine-written from public sources and links back to the originals.
