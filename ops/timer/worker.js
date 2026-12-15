// A timer that starts the engine on time. GitHub runs scheduled workflows on a best-effort basis and drops most of them
// on busy hours, so this Cloudflare Worker (free plan) asks GitHub to start the workflow at each planned slot instead.
// It only starts the workflow: engine/pace.py still decides whether the slot runs as full, light or is skipped (for
// example when GitHub's own late-running schedule already covered it). See ops/timer/README.md.
//
// Needs one secret, GH_TOKEN: a fine-grained GitHub token for this repository only, with "Actions: read and write".

const REPO = "TehauD/curiosity-engine";
const WORKFLOW = "engine.yml";
// Cron expression → planned slot. Keep these in step with wrangler.toml and the schedule in .github/workflows/engine.yml.
const SLOTS = { "41 1,13 * * *": "full", "41 5,9,17,21 * * *": "light" };

async function dispatch(slot, token) {
  const url = `https://api.github.com/repos/${REPO}/actions/workflows/${WORKFLOW}/dispatches`;
  for (let attempt = 1; attempt <= 3; attempt++) {
    const r = await fetch(url, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "curiosity-engine-timer",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ ref: "main", inputs: { slot } }),
    });
    if (r.status === 204) return console.log(`started the ${slot} slot`);
    const why = (await r.text()).slice(0, 300);
    // 401/403/404/422 will not get better by retrying: a wrong, expired or under-permitted token, or a renamed workflow.
    if (r.status < 500 && r.status !== 429) throw new Error(`GitHub refused (${r.status}): ${why}`);
    console.log(`GitHub answered ${r.status}; retrying (${attempt}/3)`);
    await new Promise(res => setTimeout(res, attempt * 20000));
  }
  throw new Error("GitHub did not accept the request after 3 tries");
}

export default {
  async scheduled(controller, env, ctx) {
    const slot = SLOTS[controller.cron];
    if (!slot) throw new Error(`no slot for cron "${controller.cron}"`);
    if (!env.GH_TOKEN) throw new Error("the GH_TOKEN secret is not set");
    await dispatch(slot, env.GH_TOKEN);   // awaited, so a failure shows as a failed cron event in the dashboard
  },
  // No web endpoint: the timer is only ever started by its own cron triggers.
  async fetch() {
    return new Response("Not found", { status: 404 });
  },
};
