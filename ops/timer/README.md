# The timer: start the engine on time

GitHub runs scheduled workflows on a best-effort basis. On busy hours it starts them late or not at all: in mid-December 2026 it
started only 3 of the 12 scheduled runs planned over 48 hours. This small Cloudflare Worker starts the engine at each
planned slot instead. It runs on Cloudflare's free plan and uses two cron triggers.

What it does and doesn't do:

- At each planned slot it asks GitHub to start the `curiosity-engine` workflow, naming the slot (`full` or `light`).
- It decides nothing else. `engine/pace.py` still chooses whether the slot runs as full or light, or is skipped. For
  example, a slot is skipped when another run started recently, or when GitHub's own late schedule already covered it.
  GitHub's schedule stays in place as a backup, so a timer that stops simply leaves things as they were.
- It has no public web address and keeps no data. Its runs show as **Scheduled** on the site's Runs page.

## Set it up (about five minutes)

### 1. Create the GitHub token

GitHub → **Settings → Developer settings → Fine-grained personal access tokens → Generate new token**, with:

- **Resource owner:** you
- **Expiration:** your choice. When it expires the timer stops and GitHub's own schedule carries on, so set a reminder
  to renew it.
- **Repository access:** *Only select repositories* → `curiosity-engine`
- **Permissions → Repository permissions → Actions:** *Read and write*. Leave everything else at *No access*.
  (GitHub adds *Metadata: Read-only* by itself.)

Copy the token. You'll paste it into Cloudflare in the next step. Don't put it anywhere else.

### 2. Create the Worker

#### Option A: in the Cloudflare dashboard (no tools needed)

1. **Workers & Pages → Create → Create Worker** (start from *Hello World*). Name it `curiosity-engine-timer` and
   **Deploy**.
2. **Edit code**: replace everything with the contents of `ops/timer/worker.js`, then **Deploy**.
3. **Settings → Variables and Secrets → Add**: type *Secret*, name `GH_TOKEN`, value: the token from step 1.
4. **Settings → Trigger Events → Add → Cron Triggers**: add `41 1,13 * * *`, then add `41 5,9,17,21 * * *`.
   Use exactly these two expressions, because the code matches on them.
5. Optional: under **Settings → Domains & Routes**, turn off the `workers.dev` address. The Worker only answers
   "Not found" there anyway.

#### Option B: from a terminal

```bash
cd ops/timer
```

```bash
npx wrangler login
```

```bash
npx wrangler secret put GH_TOKEN
```

```bash
npx wrangler deploy
```

`wrangler.toml` already holds the two cron triggers and turns off the `workers.dev` address.

### 3. Check it

Wait for the next slot (01:41, 05:41, 09:41, 13:41, 17:41 or 21:41 UTC), then check two places:

- **GitHub → Actions → curiosity-engine:** a run started by *workflow_dispatch* at that time.
- **Cloudflare → curiosity-engine-timer → Logs** (or *Cron Events*): `started the full slot` or `started the light slot`.

To try it without waiting, use Option B's folder:

1. Put the line `GH_TOKEN=<the token>` in a file named `.dev.vars` there. It is git-ignored: never commit it.
2. Run `npx wrangler dev --test-scheduled`.
3. Open `http://localhost:8787/__scheduled?cron=41+5,9,17,21+*+*+*`. Be aware that this really starts a run.

## If something goes wrong

- **A cron event fails with `GitHub refused (401)`:** the token expired or was revoked. Make a new one (step 1) and
  replace the `GH_TOKEN` secret.
- **It fails with `GitHub refused (403)` or `(404)`:** the token doesn't cover this repository, or lacks
  *Actions: read and write*.
- **It fails with `GitHub refused (422)`:** the workflow lost its `slot` input, or `main` was renamed.
- **To stop the timer:** delete the Worker, or remove its cron triggers. GitHub's schedule keeps running on its own.

If you change the schedule, change it in all three places: `.github/workflows/engine.yml`, `wrangler.toml` and `SLOTS`
in `worker.js`. The tests check that they still agree.
