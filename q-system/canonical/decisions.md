# Decision Log

> Active rules governing system behavior. Referenced during morning routine and pipeline management.

## Format <!-- pin -->

```
### RULE-XXX: [Name]
- **Origin:** [USER-DIRECTED] / [CLAUDE-RECOMMENDED -> APPROVED/MODIFIED/REJECTED] / [SYSTEM-INFERRED]
- **Decision:** [what we do]
- **Reason:** [why]
- **Date:** [when decided]
- **Revisit:** [when to reconsider, or "permanent"]
```

Monthly audit (1st of month): count decisions by origin tag. If >60% are rubber-stamped approvals, flag for review.

## Starter Rules <!-- pin -->

### RULE-001: Warm Intro Beats Cold
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** If a warm intro path exists, use it. Do not cold-DM someone you can reach through a connector.
- **Reason:** Warm intros convert 5-10x better. Cold outreach burns goodwill.
- **Revisit:** Permanent

### RULE-002: Auto-Close Dead Loops
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** 3 outreach touches + no response + 14 days = auto-close to "Passed." No founder decision needed.
- **Reason:** Open loops consume working memory. Close them automatically.
- **Revisit:** Permanent

### RULE-003: Max 1 Value Drop Per Person Per Week
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** Never send more than 1 unsolicited value message to any person in a 7-day window.
- **Reason:** Frequency = spam. Quality + spacing = relationship.
- **Revisit:** Permanent

## Git Coverage (2026-07-29) <!-- pin -->

### RULE-004: A Private Remote Is The Default, Local-Only Is A Declaration
- **Origin:** [USER-DIRECTED]
- **Decision:** `kipi new` creates a private GitHub repo by default. Opting out requires
  `KIPI_LOCAL_ONLY=1` AND `KIPI_LOCAL_ONLY_REASON="why"`, written to
  `remote-coverage-allow.json` at creation. Missing reason = exit 1. The push happens
  after the seed commit, since an empty remote reads as covered and is not.
- **Reason:** Inflow was automated, outflow was manual. 12 repos existed on one disk,
  oldest 219 commits, several client engagements. Nothing reported the gap.
- **Date:** 2026-07-29
- **Revisit:** Permanent

### RULE-005: One Fleet-Wide Coverage Gate, Not Per-Instance Copies
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** `remote-coverage-check.py` lives once at kipi-system root, audits
  `~/projects` as a whole, returns the same answer from any cwd. It does not ship
  per-instance. It also flags directories that are not repos at all, and asks git what
  it TRACKS rather than trusting an ancestor `.git`.
- **Reason:** N copies means N identical scans and N allowlists drifting apart. One gate
  that sees every system IS fleet coverage. The tracks-not-ancestor check exists because
  `personal/.gitignore` line 1 is `projects/`, so nested work looked covered and was invisible.
- **Note:** Diverges from the literal instruction ("push this to all of the systems").
  Probe: `kipi check` run from inside instance `thaena` fires the gate. Not yet founder-ratified.
- **Date:** 2026-07-29
- **Revisit:** If an instance ever needs a coverage answer scoped to itself

### RULE-006: Allowlist Reasons Name The Data Class, Never The Data
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** An entry in `remote-coverage-allow.json` states the CLASS of sensitive
  content and the path carrying it. Never the content itself.
- **Reason:** That file is committed to a PUBLIC repo. The first draft explained why the
  family repos stay local by quoting a minor's diagnosis and school materials into
  kipi-system. gitleaks, blocked-paths, and large-files all passed it. Caught by re-reading,
  not by a gate. A reason that quotes the private data defeats the gate it documents.
- **Date:** 2026-07-29
- **Revisit:** Permanent

### RULE-007: Family-Medical Repos Are Never Pushed, Private Included
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** `AUDHD_KIDS` and `travel-agent` stay local-only until their carrier files
  move to gitignored paths.
- **Reason:** Health and education records about a specific minor, re-identifying against
  the owner's public identity. Private on someone else's servers is still off-disk.
- **Probe:** `git remote` returns 0 remotes for both, and `gh repo view` returns not-found,
  re-run after the private-by-default flip.
- **Date:** 2026-07-29
- **Revisit:** Once the carrier paths are gitignored

### RULE-008: History Gets A Parallel Clean Branch, Not A Rewrite
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** `story-podcast` (two committed venv libs, 178MB + 123MB, over GitHub's
  100MB limit) got a fresh orphan `main` with clean source, pushed private. The original
  `master` with full history stays intact locally and unpushed.
- **Reason:** Non-destructive. Source is now off-disk; nothing was destroyed to get there.
- **Open:** The full history still exists only on the laptop, so the repo is covered for
  its source and NOT for its history. A real rewrite is still undecided.
- **Date:** 2026-07-29
- **Revisit:** When the 300MB history matters enough to rewrite

### RULE-009: Audit The Class, Not The Artifact You Were Handed
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** When hardening one deployed surface, enumerate every surface in the same
  class first. A deployed site with no source on disk is invisible to any gate that walks
  directories.
- **Reason:** The `deliverables` site was hardened while the demos actually emailed to
  prospects sat on two other Vercel projects nobody had looked at, fully indexable, naming
  real organizations. The constraint that drove the original fix ("renaming breaks links
  already shared") was an inference, never probed, and was false. Cole probed it four ways
  and found no link had ever been sent. See `q-system/lessons/prove-a-negative-with-a-live-probe.md`.
- **Date:** 2026-07-29
- **Revisit:** Permanent

### RULE-010: A Clean Review Round Is Not Evidence Of Sufficiency
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** When a defect class has produced a finding every round on one surface,
  restructure regardless of the next round's verdict, and decide it BEFORE that verdict
  arrives so the outcome cannot shape the decision.
- **Reason:** For a property enforced at N independent seams, a quiet round means one
  reviewer did not find the N+1th seam. Blindness was enforced at four seams on the judge
  and three were wrong. Validated twice: after the override, the very next round found a
  real hole in the half already called stable and one commit from shipping.
- **Date:** 2026-08-05
- **Revisit:** Permanent

### RULE-011: Kill A Defect Class By Deleting The Mechanism
- **Origin:** [CLAUDE-RECOMMENDED -> MODIFIED]
- **Decision:** Three successive hardenings of a date inference were retired by deleting
  the exemption mechanism entirely, so the gate consults no date at all.
- **Reason:** A creation-date floor exempted every FUTURE decision on any pre-floor PRD;
  35 of 36 PRDs predated it, making the gate near-permanently inert. The recommendation
  was mine and the measurement showing it was inert was in hand and misread as "safe".
  Codex caught it. Before deleting, the protected set was measured, not assumed.
- **Date:** 2026-08-05
- **Revisit:** Permanent

### RULE-012: The Runtime Is Not The Repo, And The Clone Is Not The Runtime
- **Origin:** [CLAUDE-RECOMMENDED -> MODIFIED]
- **Decision:** Verify the copy that actually loads. Plugins run from a version-pinned
  cache registered in `installed_plugins.json`, not from the marketplace clone and not
  from a project's `plugins/` dir. Refreshing the clone alone changes nothing.
- **Reason:** After two days of merged work, the loaded plugin was version 0.1.0 from
  April. My acceptance criteria targeted the clone, so following them would have gone
  green over five-month-old code. Sana found the second layer. Detector shipped
  (`runtime-plugin-freshness.py`), with the stated gap that version parity alone cannot
  see commit drift.
- **Date:** 2026-08-05
- **Revisit:** When plugin loading changes

### RULE-013: Migration Receipts Carry No Judge Run
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** Re-dispositioning historical decisions to satisfy a receipt gate is done
  WITHOUT a judge run, so the records satisfy the gate while being excluded from
  calibration by construction.
- **Reason:** Freezing today's workflow context against a decision made two months ago
  manufactures precisely the retroactive artifact the whole system exists to prevent.
  A receipt with `human` and no `judge` is excluded from scoring by construction.
- **Date:** 2026-08-05
- **Revisit:** Permanent

### RULE-014: A Gate's Refusal Is Information, Not An Obstacle
- **Origin:** [CLAUDE-RECOMMENDED -> MODIFIED]
- **Decision:** An unbuildable PRD was released with `clear`, not `archive`, after the
  archive gate refused. Its 8 accepted findings were NOT re-triaged to `rejected` to buy
  the transition.
- **Reason:** I recommended archive. Sana ran it to capture the real refusal: the findings
  lack issue receipts and can never have them, because they INVALIDATE the PRD rather than
  describe work. Archiving would assert "done and accounted for" about something never
  built. Re-triaging would have erased a real review's conclusions for a state change.
  Gate/model mismatch captured as `sp-8c286548` instead of papered over.
- **Date:** 2026-08-05
- **Revisit:** When prd-os gains a disposition for self-invalidating findings

### RULE-015: Autonomous Is The Target; CLI Constraints Are Not Blockers
- **Origin:** [USER-DIRECTED]
- **Decision:** Rank runtime paths by who drives them. The agent/plugin/scheduled path is
  the product; a hand-typed CLI is a convenience wrapper. A broken CLI is a footnote, not
  an incident. "Needs a human decision" is a defective deferral, not a terminal state.
- **Reason:** Founder, 2026-08-05: "The way this should work is completely autonomous so
  I dont care about the cli and command constraints." I had elevated a broken CLI to equal
  status with the agent path that actually executes the work. Safety holds (destructive
  ops, another session's uncommitted work, irreversible deletions) are NOT overridden by
  this; they get decided by an agent with evidence rather than escalated as questions.
- **Date:** 2026-08-05
- **Revisit:** Permanent

### RULE-016: A Root That Holds Nested Repos Is Not Dispatchable, Even Outside An Engagement Root
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** ASK-842 option (b). `cole-gtm` (registry `gtm-partner`) and
  `reddit-build-radar` stay OFF for unattended dispatch. Their 4 issues (ASK-127,
  ASK-717, ASK-718, ASK-146) are worked as supervised founder-initiated runs. The
  decision is stored as `dispatch.enabled: false` carrying its issue id and reason,
  not as an absent key, and `test-ask842-dispatch-decision.sh` turns red if either
  row is flipped without editing the record.
- **Reason:** Measured 2026-08-14. `cole-gtm` tracks **0 files under `projects/`**
  while holding **9 nested separate git repos** there, and tracks 3001 files under
  `gtm/`, the live outbound engine. That is the identical shape ASK-754 refused at
  the consulting root: preflight check 5 (dirty) is structurally blind to all nine
  nested repos while a dispatched agent still has filesystem reach into them, so an
  `OK` from the gate would be an OK the gate cannot back. Check 0 does not catch it
  because `cole-gtm` is a persona root, not an engagement root, so the blast-radius
  property is present with no refusal in front of it. `reddit-build-radar` was filed
  as curable control-code *drift*; it is *absence* -- no `linear-worker.sh` and no
  `.claude/settings.json` at all, which follows from its deliberate
  `skeleton_managed: false` (ASK-117). Curing it reverses ASK-117 rather than
  clearing drift, so option (c) is the expensive path, not the cheap one.
  Explicitly NOT decided on cost: every remaining `cole-gtm` preflight failure is
  curable. The reason is blast radius.
- **Date:** 2026-08-14
- **Revisit:** When preflight can see into nested repos a dispatch root does not
  track (`sp` captured), or when the 4 issues are worked and the surfaces go quiet

## A fleet alert is a notification, not dispatch work (ASK-839)

- **Origin:** [SYSTEM-INFERRED]
- **Decision:** Two halves, both shipped together.
  1. `alert-to-linear.py` now sets a `projectId` on every ticket it files,
     derived from the alerting repo through `instance-registry.json`'s
     `linear_project` field. Attribution, so a ticket says which instance raised
     it in a field a query can filter on.
  2. Alert tickets are **excluded from the automatic dispatch queue** by their
     `kipi-alert-fingerprint` marker: `linear-worker.sh` drops them from both
     `ready()` and `ready_ignoring_project()`, and `linear-dor-drafter.py`
     refuses to draft onto them. They stay on the board, labelled `owner:sana`
     and now project-attributed, for a human or a triage pass to convert into a
     real issue. They do not enter the loop as pre-scoped work.
- **The fork this answers:** ASK-839 asked for the 81 existing project-unset
  alert tickets to be BACKFILLED with a project, OR for an explicit decision
  that they are not dispatch work. Backfill was refused on the measurement, not
  on taste: of the 81 open unset alert tickets, only 33 carry a `[label]` prefix
  that names a real project. 22 were raised from a cwd of `/` and 16 more from a
  worktree directory (`.wt-ask791`, `kipi-wt-ask729`, `cleanmain`). A backfill
  invents routing for the majority and then hands a worker a raw alert line
  ("auto-commit left 3 file(s) uncommitted") as if it were a spec.
- **Second question, answered in the same change:** yes, the DoR drafter refuses
  to draft onto a project-unset issue. Drafting a Definition of Ready onto an
  unroutable ticket does not make it executable, it makes it READY-SHAPED, and
  ready-shaped is the only thing the worker queue checks. That promotion is what
  moved these from "not ready" (honest) to "ready and reachable by nobody".
  Refusals of REAL unrouted issues are counted and named on stdout rather than
  silently skipped.
- **Measured 2026-08-15, live ASK board (832 issues):** 81 open alert tickets,
  all project-unset. 19 already drafted onto, and all 19 were ready-shaped and
  unset -- 100% of that population and 43% of the 20-issue UNREACHABLE bucket.
  After the change the worker dry run reports 1 unreachable issue and no
  `(unset)` at all.
- **Date:** 2026-08-15
- **Revisit:** If alert tickets start needing to be worked automatically, the
  right move is a converter that turns one into a scoped issue, not re-admitting
  raw alert bodies to the queue.

## Retire the 9-phase /q-morning pipeline (2026-08-30)

### RULE-2026-08-30-A: The morning routine is one Slack message, not a 37-agent pipeline
- **Origin:** [USER-DIRECTED]
- **Decision:** The 9-phase `/q-morning` agent pipeline is RETIRED. It is replaced
  by `q-system/.q-system/scripts/morning-brief.py`, a scheduled job
  (`com.kipi.morning-brief`, 07:00 local) that posts one Slack message with four
  sections: today's calendar, mail needing an answer, owed today, overnight jobs.
  No HTML, no action cards, no scores. Its freshness is watched by a SEPARATE
  launchd job, `com.kipi.morning-brief-deadman`, on a different trigger class.
- **Amended 2026-09-03 [SYSTEM-INFERRED]:** the schedule moved from 07:00 to 07:40
  local. The brief now MIRRORS the consulting state card, which is written at 07:30 by
  `io.askconsulting.ask-crm-state-card`; at 07:00 it mirrored yesterday. A second job
  at 07:40 was the alternative and was rejected, because two jobs racing one board is
  how two writers start. The plist is the record; `test_the_documented_hour_is_the_one
  _launchd_runs` holds the docs to it.
- **Reason:** Founder-directed 2026-08-30: fully automated, no HTML page, one
  Slack message each morning. Measured the same day: the pipeline's last artifact
  is `schedule-data-2026-04-04.json`, 148 days old, and `find . -name
  'morning-log*'` returns zero files. It died silently and no decision record
  retired it, so it was neither running nor formally dead.

  Three causes, all measured, none of them fixable by trying again:
  1. `preflight.md` probed `Google_Calendar__gcal_list_events` and
     `Gmail__gmail_search_messages`. Both tools were renamed (`list_events`,
     `search_threads`) and the fallback for both rows was "None. Halt."
  2. The same table listed Chrome MCP as CRITICAL with fallback "None. Halt.",
     so a headless run was impossible by construction. A 7am job has no browser.
  3. It was never automated at all: it needed the founder to open a session and
     type a command, and it returned an HTML page. An output nobody opens is the
     same as no output.

  Not revived rather than rebuilt because most of what the nine phases did
  (LinkedIn posts, engagement hitlist, lead sourcing, prospect pipeline, content
  intel) is covered TODAY by live `com.cole.*` launchd jobs. Reviving the
  orchestrator would build a second copy of running work. What was genuinely
  missing is only the briefing.
- **Date:** 2026-08-30
- **Revisit:** The 37 agent prompt files under
  `q-system/.q-system/agent-pipeline/agents/` STAY ON DISK until the brief has
  run green for a week (earliest removal 2026-09-06), and removing them is a
  separate deliberate act, not a cleanup. `morning-pipeline.md` and
  `preflight.md` still describe the retired pipeline; they are the follow-up.

### RULE-2026-08-30-B: The morning brief lands in #general, not a DM or a new webhook
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** The brief and the 4pm Linear digest both deliver to #general in
  assafspace (C04Q71LA283) via the `colenotify` bot token, through
  `q-system/.q-system/scripts/slack_founder.py`. That module tries an incoming
  webhook FIRST and falls back to the bot token, so nothing changes the day a
  webhook exists again.
- **Reason:** `~/.config/kipi/slack-webhook` was retired 2026-08-19 and the two
  alternatives both fail on the same rule. A founder-private DM is unreachable:
  the bot token lacks `users:read` and `users:read.email` (both return
  `missing_scope`), so the founder's user id cannot even be resolved, and
  granting scopes is a Slack app-config change only he can make. Wiring a new
  incoming webhook is likewise his action. Either would leave the brief
  undelivered until he did something, and a design whose terminal state waits on
  the founder is the design failing.

  #general is the least-bad reachable channel and it is not a compromise on
  privacy: it has three members, the bot plus two people. It is already where
  `cole-gtm/gtm/scripts/lib/founder_notify.sh` sends founder-directed alerts
  (founder-directed 2026-08-28) and where `slack_listener/poll.py` reads his
  replies FROM, so it is proven two-way.

  This does not reopen the 2026-08-10 decision that moved ALERTS off Slack. That
  was about a flood: 100 messages in four and a half hours, 86 from two emitters.
  This is one curated message a morning. Alerts still go to Linear.
- **Date:** 2026-08-30
- **Revisit:** When the bot gains `users:read` + `im:write`, or a founder webhook
  exists, move to a private destination. Captured so it is not lost.

### RULE-2026-08-30-C: "Owed today" leads with what is the founder's and counts the rest
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** The brief's third section lists only issues carrying `owner:assaf`,
  issues due today or overdue, and open loops flagged `needs_founder`. Everything
  else assigned to him becomes one counted line per group, split by owner label.
- **Reason:** Measured on the live board 2026-08-30 before choosing: 72 open
  issues are assigned to the founder, 50 carry `owner:sana`, 1 carries
  `owner:assaf`, 21 carry no owner label, and exactly 1 has a due date. The
  literal spec rendered 15 engineering rows and "...and 57 more" -- his
  engineer's queue presented as his day.

  A due-date filter was the obvious alternative and would have been a guard that
  cannot fire, since one issue in seventy-two carries a due date. Hence three
  lead signals rather than one.

  The tail is counted rather than dropped on purpose. 50 issues labelled
  `owner:sana` sitting on the founder's assignee is itself a finding about the
  board, and deleting the line would hide it every morning it goes unfixed.
- **Date:** 2026-08-30
- **Revisit:** When the `owner:` labels are complete (21 issues carry none) this
  gets sharper. Re-measure then, do not assume.

## Spillover capture reaches Linear; new minors are never queued (ASK-1552, 2026-09-12)

### RULE-2026-09-12-A: New minors are fixed or rejected; medium and up file a Linear issue at capture
- **Origin:** [CLAUDE-RECOMMENDED -> APPROVED]
- **Decision:** A NEW minor finding (severity minor, low or nit) is fixed in the
  change that found it or rejected with a reason. It is never queued:
  `prd_runner.py spillover add` refuses it (exit 2), and a `deferred` disposition
  on it is refused in both findings systems (findings_writer.py and
  issue_findings.py). Findings at medium, high, major or blocker are captured as a
  ledger row AND one Linear issue for Sana, filed at capture through
  alert-to-linear.py, with the identifier recorded on the row.
  `q-system/.q-system/scripts/spillover-linear-check.py` (launchd
  `com.kipi.spillover-linear-check`, daily) retries rows whose filing failed and
  alerts Sana once when any stay unlinked. The existing ledger is cleaned once:
  majors to Linear, minors older than 30 days voided with a reason, recent minors
  get one triage pass.
- **Reason:** Founder, 2026-09-12, verbatim: "Backlog where? In linear or is it
  going to disappear", then "You told me you saved this exact thing to memory many
  times. Is not true." and "New minor findings: fix or reject, never queue."
  Measured by script that day: `.prd-os/spillover.jsonl` is untracked in git in
  chief, consulting and kipi-system, nothing carried it to Linear, and the open
  rows were kipi-system 1,318, consulting 529, chief 3. Memory notes are not
  enforcement; the refusal and the filing are code, pinned by
  test_spillover_files_linear.py, test_deferred_spillover_files_linear.py and
  test_spillover_linear_check.py.
- **Date:** 2026-09-12
- **Revisit:** After the one-time cleanup of the pre-existing rows (the daily check
  skips rows created before its CREATED_AT_CUTOFF and prints their count). The
  review agent's APPROVE WITH NITS path still tries to capture minors as spillover
  and is now refused; that path is the follow-up.

## Reachable secrets get an inventory and a decision per authority row (ASK-1251, 2026-09-13)

The rows live in `q-system/.q-system/secret-reach-registry.json`.
`q-system/.q-system/scripts/secret-reach-inventory.py` fails when a reachable
secret has no row, or an authority row has no tagged decision here that names it.

### RULE-2026-09-13-B: Every other reachable authority secret stays where it is, recorded rather than moved
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** These stay as they are today: `kipi-linear-api-key`,
  `claude-credentials`, `gh-hosts`, `git-credentials`, `netrc`, `npmrc`,
  `aws-credentials`, `docker-config`, `ssh-id-ed25519`, `ssh-id-rsa`,
  `APIFY_TOKEN`, `CLAUDE_CODE_MESSAGING_TOKEN`, `ELEVENLABS_API_KEY`,
  `NOTION_TOKEN`, `NOTION_TOKEN_ASK`, `PERPLEXITY_API_KEY`, `POSTHOG_API_KEY`,
  `VIRUSTOTAL_API_KEY`, `WHOISXML_API_KEY`. A row for a file that does not
  exist on a given machine costs nothing and is reported `absent`.
- **Why:** each of these is how an unattended job already does its work: the
  worker writes the board, `gh` opens PRs, scheduled jobs spend API credits. A
  session running as the founder's uid can reach every one of them, so `0600`
  does not stop this process. Moving them behind a per-use capability token would
  stop the loops the founder delegated to. The ask on ASK-1251 was an inventory
  and a decision per row, "not a scramble to lock things down". What changes is
  that the reach is now written down and refreshed by a script, not remembered.
- **Measured 2026-09-13:** this session's own environment held 9 secret-shaped
  variable names, the 9 env rows above, with names read and values never
  read. The 2026-09-04 probe on the issue found 3 exported in `~/.zshrc`.
- **Date:** 2026-09-13
- **Revisit:** If any row gains an irreversible or public effect beyond what is
  written in its `grants` field, or the agent moves to a separate uid. Run
  `python3 q-system/.q-system/scripts/secret-reach-inventory.py` from the
  kipi-system root. A new secret-named variable in the environment or assigned
  in a declared shell profile (or a file it sources by a literal path), or a
  new secret-named file under a scan dir, shows up as UNCLASSIFIED and the run
  exits 1. It does not see a name built at run time, a file sourced through a
  variable path (printed NOT-SCANNED), or a secret stored under a name the
  pattern does not match.

### RULE-2026-09-13-C: The first live file and shell scan's authority rows stay where they are, recorded
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** These stay as they are today, now recorded: `N8N_API_KEY`,
  `GEMINI_API_KEY`, `ask-crm-gmail-token`, `ask-crm-slack-token`,
  `bitbucket-token`, `client-tokens`, `cockpit-token`, `groupme-token`,
  `linear-relay-token`, `n8n-api-key`, `notion-token`, `openai-key`,
  `posthog-api-key`, `publer-api-key`, `slack-bot-token`,
  `slack-webhook-old-workspace`, `slack-webhook-retired-2026-08-19`,
  `voice-gate-key`, and the logged-in browser sessions `browser-profiles`,
  `linkedin-profile`, `reddit-profile`, `substack-profile`. The four browser
  rows are globs: each classifies everything under one named directory, so a
  cookie file Chromium adds tomorrow is already covered. A new profile
  directory is not, and shows up UNCLASSIFIED.
- **Why:** same reason as RULE-2026-09-13-B. Each is how a delegated job does
  its work (the CRM sends mail and DMs, the bots post), and a session running as
  the founder's uid reaches all of them. The DoR asked for an inventory and a
  decision per row, not a lockdown.
- **Measured 2026-09-13:** the first live `--source file --source shell` run
  (review round 3 of PR #345) found 63 unclassified names: these 22 rows plus
  two empty spillover-ratchet ack files, classed knowledge by glob.
  `ask-crm-gmail-token.json` is mode 0644, readable by every local user, not
  only this uid. Its mode is captured as ASK-1667 (sp-0265abf0), not changed
  here.
- **Date:** 2026-09-13
- **Revisit:** When either retired Slack webhook is confirmed dead (the row can
  go), or when `client-tokens`, `posthog-api-key` or `voice-gate-key` has a
  known reader and a known grant.

### RULE-2026-09-13-D: The CRM local-proof file is an OPEN RISK, recorded and not decided
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** none yet. `ask-crm-local-proof` is recorded as an open risk.
  What is known: its job is to keep a cloud clone or CI checkout from sending
  real Gmail, and those environments do not have the file. On this machine the
  file exists, and a session running as the founder's uid can read it and could
  create it with `touch`, so it is NOT a control against a local agent and no
  doc should cite it as one. The authority to send sits in the Gmail credential
  the CRM uses (`ask-crm-gmail-token`, bound in RULE-2026-09-13-C).
- **Why it stays open:** the 2026-12-13 triage on ASK-1251 ruled that a `touch`
  enabling real Gmail sending is a risk call, so the agent records it and does
  not settle it. The one option weighed and not taken: a per-use capability
  token. The destructive-op token needs Touch ID per use, and CRM sending is
  delegated to unattended bots (founder-directed 2026-09-11), so a biometric
  per send would make the founder the next actor on every message.
- **Date:** 2026-09-13, reworded to an open risk 2026-12-13. Renumbered from
  RULE-2026-09-13-A, which ASK-1247 holds on main.
- **Revisit:** If the CRM starts sending from an environment other than this
  machine, or the agent moves to a separate uid. The consulting doc wording
  is captured as spillover from ASK-1251.

