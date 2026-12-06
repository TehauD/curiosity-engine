# Curiosity Engine

A rolling discovery loop that runs on GitHub Actions, thinks with NVIDIA's free API, and publishes a public corpus of discovery to **[discover.the-daily.studio](https://discover.the-daily.studio)**.

Every 4 hours it turns the loop once:

```
plan → search → triage → understand → embed → connect → match questions → daily digest
                                                          ↑                        │
             every few days: reflect (themes, tensions, new questions) ◄──────────┘
             when evidence piles up: answer a question, ask sharper follow-ups
```

| Stage | Model role | What happens |
|---|---|---|
| Search | none | arXiv, Hacker News, Wikipedia and optional RSS feeds, for each seed topic and each open question |
| Triage | `triage` (small, fast) | Scores candidates 0–10; most are discarded |
| Understand | `understand` (mid) | Summary, why it matters, key claims, concepts, questions |
| Connect | `embed` + `understand` | Vector similarity finds neighbours; the model names the specific link (extends / supports / contradicts / applies / analogy) |
| Reflect | `reflect` (reasoning) | Essay on themes and tensions; picks the next questions to chase |
| Answer | `reflect` | Writes up what's known once a question has enough evidence |

A run uses about 30 API calls (hard cap: `budget.max_llm_calls_per_run`), throttled under the free-tier rate limit.

## How it learns

The NVIDIA models are frozen; the engine's *judgment* learns (`engine/learn.py`, state in `data/learn/`):

1. **Value.** Each discovery earns a reward from what happens afterwards: links gained, topics bridged, evidence for a question, use in an answer, novelty.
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
web/assets/mind.js        the 3D map on the home page
web/assets/vendor/       bundled three.js + 3d-force-graph (no npm needed at build time)
.github/workflows/       engine.yml (every 4h), check.yml (test your key)
```

## The site

- **Mind** (home): a live 3D map of the corpus. Spheres are discoveries (colour = topic, size = connectedness, new ones pulse), crystals are concepts that bridge discoveries, gold shapes are questions being chased. Edge colour and motion carry the relation: tensions are red with fast pulses, analogies arc, "extends" sends signals forward in time. Click to fly in and inspect; filter relations; replay how the mind grew.
- **Dossiers** (`/d/…`): one page per discovery with a constellation diagram of its connections.
- **Observatory** (`/observatory/`): is it learning? Learned taste vs LLM triage, where it chooses to look, prediction calibration, saturation per topic, integration, growth, and a time-lapse of the semantic map filling in.
- **Today, Archive, Topics, Questions, Reflections, Search, About**, plus an Atom feed.

## Setup

1. **API key.** Repo → Settings → Secrets and variables → Actions → *New repository secret*: name `NVIDIA_API_KEY`, value is your `nvapi-…` key from build.nvidia.com.
2. **Test it.** Actions → *check-key* → Run workflow. It prints the model chosen for each role and makes one test call.
3. **First run.** Actions → *curiosity-engine* → Run workflow. After that it runs every 4 hours on its own.
4. **Cloudflare Pages.** Workers & Pages → Create → Pages → *Connect to Git* → choose this repo.
   - Build command: `python3 web/build.py`
   - Build output directory: `public`
   - Then *Custom domains* → add `discover.the-daily.studio` (Cloudflare adds the DNS record for you).

Every engine run commits to `data/`, and Pages rebuilds the site.

## Tuning

- **Topics:** edit `topics:` in `config/seeds.yaml`. Each topic rotates through its `queries`; add `feeds:` for blogs or journals you like.
- **Volume:** `budget.max_new_items_per_run`, the cron schedule in `.github/workflows/engine.yml`.
- **Models:** each role lists models in order of preference; the first one your key can see is used. Run *check-key* after editing.
- If you change the embedding model, older items keep their old vectors and won't link to new ones; pick one and stick with it.

## Local

```bash
pip install -r requirements.txt
python -m engine.run --mock --data /tmp/demo      # offline run with fake sources and models
python3 web/build.py --data /tmp/demo --out /tmp/site && python3 -m http.server -d /tmp/site
NVIDIA_API_KEY=nvapi-... python -m engine.run --check
```

Everything on the site is machine-written from public sources and links back to the originals.
