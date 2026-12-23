# Reliability and maker-source discovery

This release improves graceful degradation. It does **not** claim that the currently unavailable NVIDIA embedding model is repaired or that any alternate model shares the same vector space.

## Embedding outages

- `engine/nim.py` caps an embedding HTTP request at `budget.embedding_timeout` seconds and stops retrying that model in the current run when it times out.
- Existing behavior intentionally **does not** fail over to a different embedding model within the same corpus. A changed model needs a deliberate, versioned migration and validation before its vectors can be compared.
- The engine continues reading without embeddings when `read_without_embeddings: true` and marks unembedded discoveries with `vec_wait`. `migrate_embeddings` backfills them when the configured embedding model returns.
- `data/health.json` records the latest research-cycle status, stage outcomes, and the persistent unembedded backlog. An Actions success should not be interpreted as a completely healthy research run.

For recovery, first confirm the NVIDIA embedding endpoint is available to the configured key through the manual `check-key` workflow. Leave the configured embedding model unchanged unless you are deliberately running the corpus migration. Watch the `vec_backlog` count and check that the `migrate` and `policy` stages complete again. Do **not** delete `vec_wait` flags to make the dashboard green.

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
