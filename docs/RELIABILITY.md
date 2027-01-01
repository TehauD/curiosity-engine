# Reliability and maker-source discovery

This release improves graceful degradation. It does **not** claim that the currently unavailable NVIDIA embedding model is repaired or that any alternate model shares the same vector space.

## Embedding outages

- `engine/nim.py` caps an embedding HTTP request at `budget.embedding_timeout` seconds and stops retrying that model in the current run when it times out.
- Existing behavior intentionally **does not** fail over to a different embedding model within the same corpus. A changed model needs a deliberate, versioned migration and validation before its vectors can be compared.
- The engine continues reading without embeddings when `read_without_embeddings: true` and marks unembedded discoveries with `vec_wait`. `migrate_embeddings` backfills them when the configured embedding model returns.
- While no embedding model answers, the word index (`data/retrieval.json`) proposes links instead (`connect_words` in `engine/run.py`): each unembedded discovery's nearest few above the `linking.word_quantile` percentile of word-index scores, its nearest in another domain above `linking.word_cross_quantile`, and its rare-concept twin. Only the proposing changes: the linking model sees the pairs shuffled and without scores, and a link counts only once a second model family confirms it. New discoveries are linked the run they are read; the backlog goes `linking.word_link_per_run` at a time. Those pairs are logged with `via` `words`, `words-far` or `words-concept`, and Methods reports them apart from similarity-proposed pairs. A discovery linked this way is marked `linked_words` and is linked by vectors as well once embeddings return.
- Unembedded discoveries are placed on the atlas beside the discoveries they have confirmed links to, or else the three they share most words with, and join the theme most of those are in. `atlas.json` and `analysis.json` list them under `approx`, the site says how many were placed so, and the atlas's fidelity figures are measured on vectors alone. Prediction grading orders papers by shared words when there are no vectors.
- When every listed embedding model is retired, the health check and the run log give one entry for the outage instead of one per model and one per stage that needs vectors. On 1 Jan 2027 none of the 8 embedding models NVIDIA lists for the key answered (`nvidia/nvclip` included; the check now probes it as an embedding model).
- `data/health.json` records the latest research-cycle status, stage outcomes, and the persistent unembedded backlog. An Actions success should not be interpreted as a completely healthy research run.

For recovery, first confirm the NVIDIA embedding endpoint is available to the configured key through the manual `check-key` workflow. Leave the configured embedding model unchanged unless you are deliberately running the corpus migration. Watch the `vec_backlog` count (all pending notes) and check that the `migrate` and `policy` stages complete again. Run history distinguishes `vec_waiting` (new discoveries pending primary vectors) from `vec_waiting_recovered` (historical notes repaired this cycle and pending vectors). Both are derived from saved notes, including after a budget interruption. Prior pending notes are counted only in the total backlog. Do **not** delete `vec_wait` flags to make the dashboard green.

## Model latency

- `embedding_timeout`: per-request embedding timeout.
- `max_chat_attempt_seconds`: upper bound for chat model attempts (including `reflect` and `second`).
- `provider_failure_threshold`: number of transient service failures after which this run opens a circuit for that specific model.
- Existing call budgets and reserve are retained. These settings trade long waits for the possibility of deferred work; tune from actual run histories, not merely job-exit status.

Circuit breakers reset on the next run, allowing recovery without a permanent model ban.

## GitHub and Hugging Face

Discovery is increased, without relaxing the research triage threshold:

| Setting | Previous | Proposed |
| --- | ---: | ---: |
| GitHub projects per query | 3 | 5 |
| GitHub minimum stars | 10 | 5 |
| Hugging Face entries per query | 2 | 4 |
| Hugging Face minimum likes | 5 | 3 |
| Search recency | 365 days | 540 days |
| Full-run extra project slots | 2 | 3 |
| Light-run extra project slots | 1 | 2 |

The source gate now explores GitHub and Hugging Face at a higher floor even if earlier searches were unproductive. The extra build slots favor an eligible project from each source if both are present, but **do not** guarantee that a source will be represented when no candidate passes triage.

Monitor source search request rates, candidate counts, project retention, quality scores, and watch-list yields before raising the limits further. GitHub and Hugging Face may rate-limit the free runners.

## Browser fallback

The 3D map probes actual WebGL context usability; if unavailable or initial rendering fails, the visitor receives direct links to the Canvas 2D Atlas, library, and today's discoveries. A lost WebGL context triggers a recovery link rather than a dead end.

The Canvas Atlas already exists; this change makes it an obvious fallback rather than building a second research map.

## Content Security Policy

The repository's `web/_headers` intentionally prohibits unsafe inline scripts. Cloudflare may inject a Web Analytics bootstrap that is blocked by that policy even when `static.cloudflareinsights.com` is allowed as an external script origin.

1. Compare `curl -I https://discover.the-daily.studio/` with the deployed `_headers`.
2. Inspect the generated and deployed HTML around the browser's `sourceFile` and `lineNumber` from the CSP console error.
3. If Cloudflare Web Analytics is injecting inline code, prefer disabling automatic injection and installing a CSP-compliant external analytics loader if supported, or remove analytics when not essential.
4. Do not add script `unsafe-inline` or `unsafe-eval` merely to silence the error.
5. Check the deployed site's browser console and effective headers after updating Cloudflare.

`node tests/security.js public` checks the generated CSP baseline, not the effective production response. A separate production-browser verification is still required.

## Checks

```bash
python -m pytest -q tests/test_resilience.py
python -m pytest -q tests
python web/build.py
node tests/resilience.js public
node tests/security.js public
```

The pull request workflow also runs the existing browser tests, axe-core accessibility checks, and Lighthouse audits.

## Next architectural milestone

A **true** embedding failover needs a versioned provider registry, separate indexed embedding spaces, content-hash caches, a migration/backfill plan, and quality evaluation before atomic activation. A local CPU embedding model is a candidate to test; it is not a safe drop-in for stored NVIDIA vectors.

Do not enable production deployment of this branch until CI and a preview deployment pass.

## Research continuity and scientific follow-up

- **Two vector spaces:** the primary provider's vectors remain the only vectors used by semantic similarity, atlas layout, novelty and taste (unembedded discoveries are only placed beside what they are linked to; see Embedding outages). `data/retrieval.json` maintains a separate, versioned sparse feature-hashed word/bigram index (32,768 dimensions, normalized, deterministic, no model download or API key). It suggests question candidates and related reading for recent pending notes, never publishes links or evidence without the normal judge. This is a lexical baseline, not a semantic model; cross-language/paraphrase recall is not equivalent and the threshold is provisional. An independently hosted learned embedding model can later replace this secondary index under a new model identity; evaluate it before expanding its role.
- **Recovery:** `data/recovery.json` retains selected reads and identified empty notes, including their attempt count, next eligible run, and reason. Two oldest due reads are attempted per cycle by default; failed attempts back off up to 16 runs, and after six unsuccessful attempts they require operator review. A content-screen rejection requires review immediately. Queue state and usable notes are checkpointed before further model calls. `vec_wait` and `question_wait` independently track subsequent work. Legacy `read_next` entries are imported. Unscored candidates are not marked seen. To inspect or retry a reviewed row, run:

  ```sh
  python -m engine.recovery list
  python -m engine.recovery retry ITEM_ID
  ```

  A recovery attempt is not a guarantee that the source is still reachable. Sources with no usable text/notes are not embedded or offered to the scientific judging stages.

- **Release gate:** the scheduled loop verifies data and builds the site before pushing a publication candidate; a changed parent after rebase triggers another build. On failure, the workflow retains the candidate `data/` as a 14-day recovery artifact instead of publishing it. Download that artifact, inspect the failure, and reconcile it on a review branch against current main (do not overwrite newer data wholesale). The PR's test and audit jobs should be required checks in repository branch rules; configuring those and checking the actual Cloudflare preview remains an operator/deployment task.
- **Adversarial research:** one claim-specific question at a time searches for failed replications, null results, limitations and independent replications, on a four-cycle interval by default. Its original discovery cannot be its own evidence. The independent-family second judge is used when available; neither model agreement nor a search result is replication.
- **Project intelligence:** project notes expose reported license, README/card reading, linked paper count, activity, revision identity if obtainable, and access metadata. GitHub observes a selected repository's default-branch HEAD separately from its earlier README read; Hugging Face uses the revision supplied by its Hub listing. Neither pins all source bytes used by the note. Missing metadata is shown as unknown rather than guessed. No third-party repository or model code is executed.
- **Replication tracking:** register a specific claim, protocol, environment, revision, metric and success criterion *before* recording a result. Results require an observed value, an evidence artifact URL and notes. Every attempt (including null and failed attempts) is appended and shown on the discovery page as operator-reported. Editing these versioned records remains possible through Git; no execution or independent verification is claimed.

  ```sh
  python -m engine.experiments plan ITEM_ID \
    --hypothesis "The result holds on the named benchmark" \
    --metric "accuracy" --criterion "within 1 percentage point" \
    --protocol "Specify dataset, split, baseline and steps" \
    --environment "Specify hardware, OS and dependency lock" \
    --revision "Specify immutable code/data revision"
  python -m engine.experiments record EXPERIMENT_ID \
    --outcome inconclusive --observed "Recorded measurement" \
    --artifact https://example.org/result --notes "Describe limitations and deviations"
  ```

The Observatory exposes pending reads, review-needed reads, embedding/matching backlog, fallback index coverage, adversarial questions and experiment counts. Discovery pages show project signals, replication plans and outcomes, and explicitly labelled offline related-reading suggestions. The six changes are foundational: an independent neural embedding provider, measured retrieval/contradiction quality, sandboxed execution, dataset/code pinning, and automated result verification are follow-up work.
