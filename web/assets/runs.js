/* Runs: what each turn of the loop did, its log, and when the next one is due. */
(async () => {
  const D = await (await fetch("/runs.json")).json();
  const { esc, $, $$ } = CE;
  const C = Charts;
  const runs = D.runs || [];
  const rev = runs.slice().reverse();
  const n = v => v ?? 0;
  const mins = s => s == null ? "–" : s < 60 ? `${Math.round(s)} s` : `${(s / 60).toFixed(s < 600 ? 1 : 0)} min`;
  const label = (iso, long) => { const d = new Date(iso); return long ? CE.fmtDate(iso, "datetime") : `${d.getDate()} ${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][d.getMonth()]} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };
  const warned = r => !!(r.budget_hit || (r.skipped && Object.keys(r.skipped).length) || r.read_failed);
  const trig = r => r.trigger === "schedule" ? "Scheduled" : r.trigger === "manual" ? "Manual" : r.trigger === "local" ? "Local" : "–";

  // ── status: next and last run (refreshes every 30 s) ──
  function status() {
    const x = CE.schedule(), last = runs[runs.length - 1];
    let next = `<p class="muted">No schedule found.</p>`;
    if (x?.next) {
      const typical = x.S.delay != null ? `GitHub has started scheduled runs a median of <b>${x.S.delay} min</b> late (${x.S.nDelay} runs)` : "GitHub usually starts scheduled runs a few minutes late, sometimes more at busy times";
      const upcoming = x.slots.filter(s => s > x.now).slice(0, 6).map((s, i) => `<span class="slot${i ? "" : " on"}${x.S.sched.full && x.isFull(s) ? " full" : ""}" title="${x.S.sched.full ? (x.isFull(s) ? "Full run: reads arXiv's daily feeds too" : "Light run: searches only") : ""}">${esc(CE.clock(s))}${x.S.sched.full ? `<small>${x.isFull(s) ? "full" : "light"}</small>` : ""}</span>`).join("");
      next = x.running
        ? `<div class="k">Now</div><div class="big live-dot">Running</div><p>The run scheduled for <b>${esc(CE.clock(x.pending))}</b> is probably in progress. New discoveries should appear around <b>${esc(CE.clock(new Date(+x.pending + x.delay + x.dur + x.deploy)))}</b>.</p>`
        : `<div class="k">Next run</div><div class="big">in ${esc(CE.span(x.start - x.now))}</div>
           <p>Scheduled for <b>${esc(CE.clock(x.next))}</b>, expected to start around <b>${esc(CE.clock(x.start))}</b>. It usually takes ${mins(x.S.secs ?? x.dur / 1e3)}, so new discoveries should be on the site by about <b>${esc(CE.clock(x.appear))}</b>.</p>
           ${x.overdue ? `<p class="callout warn small">The run scheduled for ${esc(CE.clock(x.pending))} hasn't shown up. GitHub occasionally skips or heavily delays scheduled runs; the next one should pick up where it left off.</p>` : ""}`;
      next += `<p class="xs muted">${typical}. Times in ${CE.prefs.tz === "utc" ? "UTC" : "your time zone"}.</p><div class="slots"><span class="xs muted">Upcoming</span>${upcoming}</div>`;
    }
    const lastCard = last ? `<div class="k">Last run</div><div class="big">${esc(CE.span(Date.now() - new Date(last.at)))} ago</div>
      <p><time datetime="${esc(last.at)}" data-f="datetime"></time> · ${trig(last)}${last.secs ? ` · took ${mins(last.secs)}` : ""}</p>
      <p><b>${n(last.added)}</b> added from ${n(last.candidates)} candidates found · ${n(last.links)} connections · ${n(last.calls)} model calls${last.retries ? ` · ${last.retries} retries` : ""}</p>
      <p>${warned(last) ? `<span class="badge st bad">Finished with warnings</span>` : `<span class="badge st pub">Completed</span>`}
      ${last.gh_url ? ` <a class="small" href="${esc(last.gh_url)}" rel="external nofollow noopener">GitHub log ↗</a>` : ""}</p>` : `<p class="muted">No runs yet.</p>`;
    $("#runStatus").innerHTML = `<div class="panel pad">${next}</div><div class="panel pad">${lastCard}</div>`;
    CE.formatDates($("#runStatus"));
  }
  status(); setInterval(status, 30e3);
  addEventListener("ce:prefs", e => { if (["tz", "dates", "*"].includes(e.detail.key)) status(); });

  // ── tiles ──
  const avg = k => runs.length ? runs.reduce((a, r) => a + n(r[k]), 0) / runs.length : 0;
  const timed = runs.filter(r => r.secs), medSecs = timed.length ? timed.map(r => r.secs).sort((a, b) => a - b)[timed.length >> 1] : null;
  const candT = runs.reduce((a, r) => a + n(r.candidates), 0), addT = runs.reduce((a, r) => a + n(r.added), 0);
  const tot = k => runs.reduce((a, r) => a + n(r[k]), 0);
  // Four figures up front; the rest of the totals fold beneath them.
  const tile = ([k, b, s]) => `<div class="tile"><div class="k">${k}</div><b>${b}</b><span>${esc(s)}</span></div>`;
  const yieldPct = candT ? `${Math.round((addT / candT) * 100)}%` : "–";
  const lead = [
    ["Discoveries added", addT.toLocaleString(), `${yieldPct} of ${candT.toLocaleString()} candidates found · ${avg("added").toFixed(1)} per run`],
    ["Connections made", tot("links").toLocaleString(), `from ${tot("link_pairs").toLocaleString()} pairs checked${tot("links_dropped") ? ` · ${tot("links_dropped")} older ones dropped` : ""}`],
    ["Typical duration", mins(medSecs), timed.length ? `median of ${timed.length} timed runs` : "timed from the next run"],
    ["Runs with warnings", runs.filter(warned).length.toString(), `of ${runs.length.toLocaleString()} · a stage skipped or the call budget hit`],
  ];
  const rest = [
    ["Runs recorded", runs.length.toLocaleString(), runs.length ? `since ${CE.fmtDate(runs[0].at)} · ${runs.filter(r => r.mode === "full").length} full · ${runs.filter(r => r.mode === "light").length} light` : ""],
    ["Evidence for questions", tot("evidence_judged_yes").toLocaleString(), `kept · ${tot("evidence_judged_no").toLocaleString()} rejected · ${tot("question_searches").toLocaleString()} question searches`],
    ["Read from full text", tot("read_full_text").toLocaleString(), `${tot("read_abstract").toLocaleString()} from the abstract only`],
    ["Model calls", tot("calls").toLocaleString(), `${avg("calls").toFixed(0)} per run · cap ${D.cap}`],
  ];
  $("#runTiles").innerHTML = lead.map(tile).join("");
  $("#runTiles").insertAdjacentHTML("afterend", `<details class="howc runmore"><summary>All the totals</summary><div class="tiles">${rest.map(tile).join("")}</div></details>`);

  // ── self-management: budget by value per call, self-tuned settings ──
  const ACT = { read: ["Reading new papers", "paper", "papers"], deepen: ["Re-reading older notes from full text", "note", "notes"], relink: ["Re-checking links of older discoveries", "discovery", "discoveries"], judge: ["Judging evidence for questions", "pair", "pairs"] };
  const KNOB = {
    link_min_similarity: ["Closeness needed before a pair is checked for a link", v => (v == null ? "retired" : v.toFixed(2)), "retired: the bar is now a fixed share of the closest pairs"],
    question_match: ["Closeness needed to propose evidence for a question", v => v.toFixed(2), "rises when the model rejects most proposals"],
    triage_margin: ["How far below the bar the strongest model re-checks", v => `${v} point${v === 1 ? "" : "s"}`, "deeper when low scorers often pass on re-check"],
    shortlist_mult: ["Shortlist size, in multiples of a run's reading", v => `${v}×`, "grows when the fast model is often reversed"],
    question_dormant_after: ["Searches before a question without evidence is reworded (and as many again before it is retired)", v => `${v}`, "≈1.5× what answered questions needed"],
  };
  const SM = D.self || {};
  if (SM.planner) {
    const P = SM.planner;
    $("#selfPlan").innerHTML = `<div class="tw" tabindex="0"><table><thead><tr><th>Work</th><th class="n" title="Value produced per model call (links weighted by kind, evidence kept, notes upgraded)">Value per call</th><th class="n">Calls each</th><th class="n">Last run</th></tr></thead><tbody>${
      Object.entries(P.acts).sort((a, b) => b[1].yield_now - a[1].yield_now).map(([a, v]) => `<tr><td>${esc(ACT[a]?.[0] || a)}${v.n ? "" : ` <span class="xs muted">(prior)</span>`}</td><td class="n">${v.yield_now.toFixed(2)}</td><td class="n">${(+v.cost_now).toFixed(1)}</td>
        <td class="n small">${v.last ? `${v.last.units} ${esc(ACT[a]?.[v.last.units === 1 ? 1 : 2] || "")} · ${v.last.calls} call${v.last.calls === 1 ? "" : "s"}` : "–"}</td></tr>`).join("")}</tbody></table></div>
      <p class="small muted">Fixed work (planning, searching, triage, digest, reflection) takes about ${Math.round(P.overhead)} calls a run. Calls banked for the next full run: <b>${P.bank}</b>.</p>`;
  } else $("#selfPlan").innerHTML = `<p class="empty-msg">Starts with the next run.</p>`;
  if (SM.tuning) {
    const T = SM.tuning;
    $("#selfTune").innerHTML = `<div class="tw" tabindex="0"><table><thead><tr><th>Setting</th><th class="n">Now</th><th class="n">Started at</th><th class="n">Allowed</th></tr></thead><tbody>${
      Object.entries(T.values).map(([k, v]) => { const [label, fmt, why] = KNOB[k] || [k, String, ""]; const b = T.bounds[k] || [];
        return `<tr><td>${esc(label)}<div class="xs muted">${esc(why)}</div></td><td class="n"${v !== T.defaults[k] ? ` style="color:var(--accent)"` : ""}>${esc(fmt(+v))}</td><td class="n muted">${esc(fmt(+T.defaults[k]))}</td><td class="n xs muted">${esc(fmt(+b[0]))} – ${esc(fmt(+b[1]))}</td></tr>`; }).join("")}</tbody></table></div>`;
    $("#selfHist").innerHTML = T.history?.length ? `<ul class="plain small">${T.history.slice().reverse().map(h => `<li><time datetime="${esc(h.at)}" data-f="datetime"></time> · <b>${esc(KNOB[h.knob]?.[0] || h.knob)}</b>: ${esc(KNOB[h.knob]?.[1](+h.from) ?? h.from)} → ${esc(KNOB[h.knob]?.[1](+h.to) ?? h.to)}, because ${esc(h.why)}</li>`).join("")}</ul>` : `<p class="small muted">No adjustments yet: settings move only once there is enough evidence.</p>`;
    CE.formatDates($("#selfHist"));
  } else { $("#selfTune").innerHTML = `<p class="empty-msg">Starts with the next run.</p>`; $("#selfHist").innerHTML = ""; }

  // ── charts ──
  const x = runs.map(r => r.at);
  C.bars("#r-added", { cats: x, catFmt: label, series: [{ name: "Added", color: T => T.accent, values: runs.map(r => n(r.added)) }], height: 200 });
  C.lines("#r-funnel", { x, xFmt: label, series: [
    { name: "Candidates", color: T => T.seq[3], values: runs.map(r => r.candidates ?? null) },
    { name: "Passed triage", color: T => T.seq[5], values: runs.map(r => r.passed_triage ?? null) },
    { name: "Added", color: T => T.accent, values: runs.map(r => r.added ?? null), dash: "dash" }] });
  // Stages folded into six groups, in a fixed order so colours never move.
  const GROUPS = [["Search", ["plan", "gather"]], ["Triage", ["triage"]], ["Read", ["read"]], ["Connect", ["connect", "relink", "judge", "digest"]], ["Enrich", ["deepen", "authority"]], ["Reflect & learn", ["reflect", "resolve", "grade", "learn"]]];
  const staged = runs.filter(r => r.stages);
  if (staged.length) {
    C.bars("#r-dur", { cats: staged.map(r => r.at), catFmt: label, height: 220, yFmt: v => `${Math.round(v)}`, unit: " min",
      series: GROUPS.map(([g, ks], i) => ({ name: g, color: T => T.topics[i], values: staged.map(r => ks.reduce((a, k) => a + n(r.stages[k]), 0) / 60) })) });
    C.hbars("#r-stage", { rows: GROUPS.map(([g, ks], i) => ({ label: g, value: staged.reduce((a, r) => a + ks.reduce((b, k) => b + n(r.stages[k]), 0), 0) / staged.length / 60, color: T => T.topics[i] })),
      fmt: v => `${v.toFixed(1)} min`, valueLabel: "Average", labelW: 120 });
  } else ["#r-dur", "#r-stage"].forEach(id => ($(id).innerHTML = `<p class="empty-msg">Stage timings start with the next run.</p>`));
  C.lines("#r-calls", { x, xFmt: label, yMax: Math.ceil(Math.max(D.cap, ...runs.map(r => Math.max(n(r.calls), n(r.cap)))) / 10) * 10, series: [
    { name: "Calls", color: T => T.accent, values: runs.map(r => r.calls ?? null) },
    { name: "Cap", color: T => T.ink3, values: runs.map(r => r.cap ?? D.cap), dash: "dot" }] });
  const src = {};
  runs.forEach(r => Object.entries(r.sources || {}).forEach(([k, v]) => (src[k] = (src[k] || 0) + v)));
  if (Object.keys(src).length) C.hbars("#r-src", { rows: Object.entries(src).sort((a, b) => b[1] - a[1]).map(([k, v]) => ({ label: k, value: v })), valueLabel: "Candidates", labelW: 120 });
  else $("#r-src").innerHTML = `<p class="empty-msg">Source counts start with the next run.</p>`;

  // ── run list with lazy logs ──
  let filter = "all", logs = null;
  const kv = (k, v) => v == null || v === "" ? "" : `<div><dt>${k}</dt><dd>${v}</dd></div>`;
  function detail(r) {
    const stages = r.stages ? Object.entries(r.stages).filter(([, v]) => v >= 0.1).map(([k, v]) => `${esc(k)} ${mins(v)}`).join(" · ") : "";
    const skipped = Object.entries(r.skipped || {}).map(([k, v]) => `<li><b>${esc(k)}</b> skipped: <code>${esc(v)}</code></li>`).join("");
    return `<dl class="kv">${kv("Started", r.started ? `<time datetime="${esc(r.started)}" data-f="datetime"></time>` : "")}${kv("Finished", `<time datetime="${esc(r.at)}" data-f="datetime"></time>`)}
      ${kv("Duration", r.secs ? mins(r.secs) : "")}${kv("Trigger", trig(r))}${kv("Kind", r.mode ? (r.mode === "full" ? "Full (search + arXiv feeds)" : "Light (search only)") : "")}${kv("Corpus after", r.corpus)}
      ${kv("Found → passed triage → added", `${n(r.candidates)} → ${n(r.passed_triage)} → ${n(r.added)}`)}
      ${kv("Shortlist re-checked by the strongest model", r.triage_rescored ? `${n(r.triage_rescored)} candidates · ${n(r.triage_flipped)} changed from keep to drop or back` : "")}
      ${kv("How papers were read", r.read_full_text != null || r.read_abstract != null ? `${n(r.read_full_text)} from full text · ${n(r.read_abstract)} from the abstract only` : "")}
      ${kv("Searches for open questions", r.question_searches ? `${n(r.question_searches)}${r.questions_watched ? ` (${n(r.questions_watched)} for an answered question still watching)` : ""}${r.questions_reshaped ? ` · ${n(r.questions_reshaped)} reworded after finding nothing` : ""}${r.questions_retired ? ` · ${n(r.questions_retired)} retired` : ""}${r.questions_dormant ? ` · ${n(r.questions_dormant)} question(s) paused for lack of evidence` : ""}` : "")}
      ${kv("Evidence checked", r.evidence_judged_yes != null || r.evidence_judged_no != null ? `${n(r.evidence_judged_yes)} kept · ${n(r.evidence_judged_no)} rejected as not bearing on the question` : "")}
      ${kv("Budget plan", r.alloc && Object.keys(r.alloc).length ? Object.entries(r.alloc).map(([a, u]) => `${esc(ACT[a]?.[0] || a)}: ${u}`).join(" · ") : "")}
      ${kv("Calls spent → value", r.spent ? Object.entries(r.spent).map(([a, c]) => `${esc(ACT[a]?.[0] || a)} ${c} → ${(r.value?.[a] ?? 0).toFixed(1)}`).join(" · ") : "")}
      ${kv("Calls banked", r.banked ? `${r.banked} saved for the next full run` : r.bank_used ? `${r.bank_used} drawn from the bank` : "")}
      ${kv("Self-tuning", r.tuning?.length ? r.tuning.map(t => esc(t)).join("<br>") : "")}
      ${kv("Duplicates skipped before triage", r.dup_corpus != null ? `${n(r.dup_corpus)} already in the corpus · ${n(r.dup_batch)} within the run` : "")}
      ${kv("Optional sources", r.gated_on != null ? `${n(r.gated_on)} searched · ${n(r.gated_off)} skipped by the learned gate` : "")}
      ${kv("Re-embedded", r.migrated ? `${n(r.migrated)} older discoveries moved to the current embedding model` : "")}${kv("Connections", r.links != null || r.link_pairs ? `${n(r.links)} made from ${n(r.link_pairs)} pairs checked${r.links_dropped ? ` · ${n(r.links_dropped)} older one${r.links_dropped === 1 ? "" : "s"} dropped on re-check` : ""}` : "")}${kv("Questions resolved", r.resolved)}
      ${kv("Model calls", `${n(r.calls)} of ${r.cap ?? D.cap}${r.retries ? `, ${r.retries} retries` : ""}${r.budget_hit ? " (budget reached)" : ""}`)}
      ${kv("OpenAlex", r.authority_checked ? `${n(r.authority_found)} of ${r.authority_checked} matched` : "")}
      ${kv("Corrections & retractions", r.notices_checked ? `${n(r.notices_found)} of ${r.notices_checked} published papers flagged (Crossref)` : "")}
      ${kv("Cited by", r.citations_checked ? `checked who cites ${n(r.citations_checked)} discoveries (Semantic Scholar)` : "")}
      ${kv("Sources", r.sources ? Object.entries(r.sources).map(([k, v]) => `${esc(k)} ${v}`).join(" · ") : "")}${kv("Stages", stages)}
      ${kv("Models", r.models ? Object.entries(r.models).map(([k, v]) => `${esc(k)}: <code>${esc(v)}</code>`).join("<br>") : "")}</dl>
      ${skipped ? `<ul class="plain small">${skipped}</ul>` : ""}
      ${r.log ? `<div class="logbox" data-log="${esc(r.at)}"><p class="muted small">Loading log…</p></div>` : `<p class="small muted">No saved log for this run${r.gh_url ? "; see GitHub" : ""}.</p>`}`;
  }
  function logHTML(lines) {
    const cls = s => /^::error|error|failed|Traceback/i.test(s) ? "e" : /^::warning|^\s*!|skipped|budget reached/i.test(s) ? "w" : /^\s*\+ \[/.test(s) ? "g" : "";
    return `<pre class="log">${lines.map(([t, s]) => `<span class="${cls(s)}"><i>${String(Math.floor(t / 60)).padStart(2, "0")}:${String(Math.round(t % 60)).padStart(2, "0")}</i>${esc(s)}</span>`).join("\n")}</pre>`;
  }
  async function loadLog(box) {
    try { logs ??= await (await fetch("/runlog.json")).json(); } catch { box.innerHTML = `<p class="small muted">The log could not be loaded.</p>`; return; }
    const l = logs.find(x => x.at === box.dataset.log);
    box.innerHTML = l ? `<div class="toolbar" style="margin:.4rem 0"><span class="small muted grow">${l.lines.length} lines · times are minutes:seconds into the run</span><button class="btn ghost sm" data-copylog>Copy</button></div>${logHTML(l.lines)}` : `<p class="small muted">Log not found.</p>`;
  }
  let upto = 20;   // the newest 20 runs show; "Show more" adds 20 at a time
  function list() {
    const all = rev.filter(r => filter === "all" || (filter === "warn" ? warned(r) : r.trigger === filter)), rows = all.slice(0, upto);
    $("#runList").innerHTML = rows.length ? rows.map(r => `<details class="run" data-at="${esc(r.at)}"><summary>
      <span class="r-when"><time datetime="${esc(r.at)}" data-f="datetime"></time></span>
      <span class="badge">${trig(r)}</span>
      <span class="r-num" title="Added">+${n(r.added)}</span>
      <span class="r-meta">${n(r.candidates)} candidates · ${n(r.links)} links · ${n(r.calls)} calls${r.secs ? ` · ${mins(r.secs)}` : ""}</span>
      ${warned(r) ? `<span class="badge st bad">Warnings</span>` : ""}
      ${r.gh_url ? `<a class="small" href="${esc(r.gh_url)}" rel="external nofollow noopener">GitHub ↗</a>` : ""}</summary>${detail(r)}</details>`).join("")
      : `<p class="muted">No runs match.</p>`;
    if (all.length > rows.length) $("#runList").insertAdjacentHTML("beforeend", `<p class="center"><button class="btn ghost sm" data-runmore>Show ${Math.min(20, all.length - rows.length)} more of ${(all.length - rows.length).toLocaleString()}</button></p>`);
    CE.formatDates($("#runList"));
  }
  list();
  $("#runList").addEventListener("toggle", e => { const box = e.target.querySelector?.(".logbox:not([data-done])"); if (e.target.open && box) { box.dataset.done = 1; loadLog(box); } }, true);
  $("#runList").addEventListener("click", e => {
    if (e.target.closest("[data-runmore]")) { upto += 20; list(); return; }
    const b = e.target.closest("[data-copylog]"); if (!b) return;
    CE.copy(b.closest(".logbox").querySelector("pre").innerText);
  });
  $("#runFilter").addEventListener("click", e => { const b = e.target.closest("button"); if (!b) return; filter = b.dataset.v; upto = 20; $$("#runFilter button").forEach(x => x.setAttribute("aria-pressed", x === b)); list(); });
  $("#runCsv").addEventListener("click", () => {
    const head = ["finished", "started", "seconds", "trigger", "added", "candidates", "passed_triage", "links", "calls", "retries", "budget_hit", "openalex_checked", "openalex_found", "warnings", "github"];
    const q = v => { let t = String(v ?? ""); if (/^[=+\-@\t\r]/.test(t)) t = "'" + t; return `"${t.replace(/"/g, '""')}"`; };
    CE.download("discover-runs.csv", [head.join(","), ...rev.map(r => [r.at, r.started, r.secs, r.trigger, r.added, r.candidates, r.passed_triage, r.links, r.calls, r.retries, r.budget_hit,
      r.authority_checked, r.authority_found, Object.keys(r.skipped || {}).join("; "), r.gh_url].map(q).join(","))].join("\n"), "text/csv");
  });
  if (location.hash && $(location.hash)) $(location.hash).scrollIntoView();
})();
