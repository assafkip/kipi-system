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
  Probe: `kipi check` run from inside instance `client_e` fires the gate. Not yet founder-ratified.
- **Date:** 2026-07-29
- **Revisit:** If an instance ever needs a coverage answer scoped to itself

### RULE-006: Allowlist Reasons Name The Data Class, Never The Data
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** An entry in `remote-coverage-allow.json` states the CLASS of sensitive
  content and the path carrying it. Never the content itself.
- **Reason:** That file is committed to a PUBLIC repo. The first draft explained why the
  family repos stay local by quoting a family member's private records into
  kipi-system. gitleaks, blocked-paths, and large-files all passed it. Caught by re-reading,
  not by a gate. A reason that quotes the private data defeats the gate it documents.
- **Date:** 2026-07-29
- **Revisit:** Permanent

### RULE-007: Family Repos Are Never Pushed, Private Included
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** `family_repo` and `travel-agent` stay local-only until their carrier files
  move to gitignored paths.
- **Reason:** Private records about a family member, re-identifying against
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
  assafspace (<channel-id>) via the `colenotify` bot token, through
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

## The destructive-op guard covers direct invocation only, and says so (ASK-1247, 2026-09-13)

### RULE-2026-09-13-A: Accept and state the interpreter bound; no interpreter patterns
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** Of the three options in ASK-1247, option 3 ships: the guard
  `~/.claude/hooks/destructive-op-deny.sh` states in its header that it covers
  direct invocation only, and lists the interpreter forms that walk through it
  (python3 -c, node -e, perl -e, bash <script>). No interpreter pattern is added
  to the deny list. Option 1 (move the boundary to the filesystem or syscall
  layer) and option 2 (a Bash allowlist inside autonomous runs) are not taken
  here; each is a PRD with fleet-wide blast radius.
- **Reason:** Measured by `q-system/.q-system/tests/probe_hook.py` against the
  reference fixture: both controls DENY, all five interpreter forms ALLOW. A
  pattern for `python3 -c` loses to a payload built at runtime, read from a file
  or base64'd, and a parser that decides a string is harmless is a new bypass
  surface in the one hook between an agent and a production volume; the hook's
  own 2026-08-07 comment already rejects that class. Stating the bound costs
  nothing and stops the header being read as coverage it does not have.
  `test_destructive_guard_interpreter_bound.py` pins the ALLOW rows and the
  header sentence to each other, so a change to either goes red.
- **Date:** 2026-09-13
- **Revisit:** When a PRD for option 1 or 2 is approved. The live hook carries
  the header only after
  `q-system/.q-system/proposals/destructive-guard-state-interpreter-bound.json`
  is applied with `apply-claude-changes.sh --root $HOME`; until then the drift
  test in `test_destructive_op_deny_anchor.py` is red on any machine with the
  live hook, which is the signal that it has not been applied.

## PRs and pushes run the owning tests; the full suite runs only nightly (ASK-2316, 2026-10-01)

### RULE-2026-10-01-A: No whole-suite run on a PR or a push; one full run, nightly
- **Origin:** [SYSTEM-INFERRED] (Sana, on the founder's bar "no 6000-test runs on small changes")
- **Decision:** A PR and a push to main run only the tests their change owns, in
  every workflow. validate.yml passes the capability gate a diff base on both
  events; verify.yml runs `verify.sh --changed --base <PR base, or the push's
  before sha, else HEAD^>`; the unscoped prd-os pytest step is gone (verify grades
  that suite scoped). A CI workflow, lefthook.yml or verify.sh change runs the
  tests that name it. Still a full run: the gate, change-size.py, the manifest
  assembler, verify_select.py, any conftest or pytest config, a dependency
  manifest, a capability declaration, a new third-party import, a selection over
  60. The full declared suite runs only in the nightly gates.yml.
- **Reason:** The full suite kept returning through doors nobody listed (the
  validate push, verify --full at 12.5 min on run 36820282302, the prd-os step).
  A workflow edit changes what runs, and the tests that pin each workflow
  (test_ci_workflows.py, test_validate_workflow.py, the verify harnesses) grade
  that; a full run adds no coverage of the edit. A selector or test-config change
  is different: it can make every other selection wrong, and it is rare, so it
  pays the full run. test_ci_workflows.py reads every workflow and fails on any
  whole-suite door outside gates.yml.
- **Date:** 2026-10-01
- **Revisit:** When gates.yml is re-enabled after the freeze. Until then no job
  runs the full declared suite and a too-narrow selection is caught by nothing.

## The Linear worker runs on the Mac again (2026-10-20)

### RULE-2026-10-20-A: com.kipi.dispatch is the Linear worker; the cloud routine stays disabled
- **Origin:** [USER-DIRECTED] (founder, verbatim: "Move the worker back to the Mac.
  I don't want it in the cloud.")
- **Decision:** `com.kipi.dispatch` is loaded again, rendered from
  `q-system/.q-system/scripts/com.kipi.dispatch.plist` the way `install-plist.sh`
  renders it (KIPI_REPO = ~/projects/kipi-system): every 15 minutes, at most 3
  tickets a day. The cloud routine `<trigger-id>` ("Linear worker
  (weekdays x3)") is disabled, not deleted. This reverses the ASK-2176 Phase 5 move
  of 2026-09-30.
- **Reason:** The founder's call. Seen the same day: the cloud routine sat at its
  cap of 5 open own PRs per repo and picked no new ticket.
- **Date:** 2026-10-20
- **Revisit:** Only on a founder order. Turning the routine back on while the Mac
  job runs puts two workers on one queue.

## The founder does not review PRs (2026-10-23)

### RULE-2026-10-23-A: PR review is Sana's job, never the founder's
- **Origin:** [USER-DIRECTED] (founder, verbatim: "I dont review prs. that is sanas job")
- **Decision:** No PR is routed to the founder for review, and no plan step asks
  him to run the reviewer. The independent review is done by the fleet reviewer
  (`pr-review-agent.sh`) run by Sana, with an agent that did not write the PR.
  When the review path is stuck (cap, queue, a missing verdict), the fix is
  Sana's machinery, not a founder step. This extends "I do not want to be the
  merge step - ever" (merge-bypass-gate.py).
- **Reason:** On 2026-10-23 the main session handed PR #557 to the founder to
  review after an author agent self-approved it. He corrected it.
- **Date:** 2026-10-23
- **Revisit:** permanent

## Unattended agents work client repos (2026-10-30)

### RULE-2026-10-30-A: The worker reaches client repos; the 2026-08-13 refusal is superseded
- **Origin:** [USER-DIRECTED] (founder, verbatim: "If consulting tickets and client project tickets are not in the worker, they will never get done. I want to change the ruling that they stay out. The unattended agent should and can reach client repos to work on the tickets. That's the ruling from now on." Then: "I need this ruling to propagate and now be a rule that over supersedes the other one.")
- **Decision:** Supersedes the 2026-08-13 decision (no unattended agents in client repos: "no. unattended agents should not reach a client repo"). repo-preflight.sh check 0 no longer refuses a repo under an engagement root or the root itself. Client repos are opted in per registry row and pass the same remaining checks as every repo: kill switch, hook parity, pinned remote, credentials, branch protection. (The dirty-tree refusal was retired later the same night, ASK-3526 PR #579: the worker cuts every issue tree from origin and never touches the main checkout, so human work is protected structurally.) The archived engagement under RULE-2026-10-23-B stays off limits; that rule lives in the founder's global rules outside this repo, is enforced by its own hook, and is unchanged.
- **Reason:** With the refusal in place, owner:sana tickets in the consulting root and the engagement repos had no worker, so they never got done.
- **Date:** 2026-10-30
- **Revisit:** Only on a founder order. Restoring a refusal is a code change in the open (ASK-3526), never a flag.

## The three structural defects to fix before any further build (2026-11-06)

### RULE-2026-11-06-A: An enforcement claim with no wired executable is a defect, not a rule
- **Origin:** [USER-DIRECTED] (founder, verbatim: "the most important thing I get here is that we say everyitng is bounded by code but nothing actually is.")
- **Decision:** Any rule, memory note, canonical line, RCA action item or terminal-state row that says must, never, always, blocks, refuses or "bounded by code" names the executable that holds it and the settings entry that wires it, or carries a ticket id and an expiry. A claim with neither is lint-red. Hooks that `test -f && ... || true` are advisory and must say so. Every row in `q-system/.q-system/terminal-states.json` names a consumer that exists on main.
- **Reason:** Measured 2026-11-06: 32 of 54 terminal-state rows name no consumer; 69 of consulting's 70 hook entries pass silently when their script is missing; the 3-attempt, 3-round and "Fable RCA at the cap" rulings exist only in memory notes; `no-orphan-findings.md` claims a gate the code does not run. Source: `q-system/output/rca/rca-prd-os-issues-end-half-done-2026-11-06.md`, root causes #1, #7; consulting `rca-enforce-in-code-ends-as-prose-2026-11-06.md`.
- **Date:** 2026-11-06
- **Held by:** not yet wired. Ticket: ASK-3815 (lint ASK-3818). Expires: 2026-12-06.
- **Revisit:** Only on a founder order.

### RULE-2026-11-06-B: No Linear ticket or PR may reach a state with no machine consumer
- **Origin:** [USER-DIRECTED] (founder, verbatim: "we open linear tickets and prs tht just hang there and die.")
- **Decision:** Every cap in the pipeline (worker attempts, converge rounds, reviewer rounds, rebase rounds, auto-merge not armed, review cap on a PR) ends in a coded next action: a Fable RCA of the whole packet, then one attempt by a different runner carrying that RCA, then and only then one page. A ticket the worker picks up returns to Backlog when its run fails, caps or parks. The `needs-triage` promoter is health-checked against its own queue size. Work-item age is measured and a new issue is refused while the oldest open item from the same PRD is past the merged-cycle-time tail. "Needs a human decision" is forbidden output at a cap (restates RULE-015).
- **Reason:** Measured 2026-11-06: the `needs-triage` promoter wrote 0 decisions in 15 passes (queue 701 to 1225); 24 "review round cap" tickets, 9 "stuck after 3 attempts" tickets and 15 In Progress owner:sana tickets (oldest 43 days) with no consumer; 17 open kipi-system PRs including the three that fix this (#529, #530, #532, parked since 2026-10-07). Source: same RCA, root causes #2, #3, #4, #5, #6, #8.
- **Date:** 2026-11-06
- **Held by:** not yet wired. Ticket: ASK-3816. Expires: 2026-12-06.
- **Revisit:** Only on a founder order.

### RULE-2026-11-06-C: A reviewer outage never stalls the fleet and never fails silently
- **Origin:** [USER-DIRECTED] (founder, verbatim: "When codex is out of credits it doenst try the other account or move to opus evertyehre and just dies silently.")
- **Decision:** One reviewer resolver, used by every review call site (pr-review-agent, converge, issue-review, prd-review, the worker's second runner): Codex on the primary account, then Codex on the other account, then Opus stamped `claude-review` / `claude-adversarial`. A degraded (Opus) approval is an approval: `linear-worker.sh` gate 50 (ASK-2036), which disarms auto-merge on it, is removed. A reviewer outage files one health event per day, never one ticket per PR, and is visible in the morning brief. Restates the 2026-09-23 ruling ("you dont need codex credits, you can use opus as a fallback").
- **Reason:** Measured 2026-11-06 over verdict records since 2026-09-16: 486 Claude (not degraded), 22 Codex clean, 39 Codex degraded (newest 2026-10-23). Gate 50 parked those 39 while the memory note said the fallback works; nothing compared the two. Separately, #319 (77cb3a7e, 2026-09-07) set both reviewer defaults to claude, and nothing tests whether Codex is back: on 2026-11-06 `codex exec --model gpt-5.6-sol` on the existing login returned OK, so the fleet still reviews Claude with Claude. Source: same RCA, root cause #9 (corrected 2026-11-06).
- **Date:** 2026-11-06
- **Restated 2026-12-23** (founder, typed, 4:00 PM PT, verbatim): "if codex is down, you switch to opus. that is already in canon". Said after the worker held tickets for a day because Codex was down. No ticket is held, parked or charged because a runner is down. RCA: `q-system/output/rca/rca-codex-down-holds-tickets-2026-12-23.md`.
- **Held by (the worker's second runner, ASK-3817):** the `second-runner` chain in `q-system/.q-system/model-routing.json`, walked by `second_seat_run` in `q-system/.q-system/scripts/linear-worker.sh`, and `q-system/.q-system/scripts/test/test-worker-env-halt-bounds.sh`. The review chain: `q-system/.q-system/scripts/pr-review-agent.sh` with `q-system/.q-system/scripts/test/test-review-chain.sh`.
- **Revisit:** Only on a founder order.

## The fleet worker always has a way out (2026-11-07)

### RULE-2026-11-07-A: The fleet worker never sits at zero progress with no automated way out
- **Origin:** [USER-DIRECTED] (founder, verbatim: "We cant have things be totally stuck with no recourse")
- **Decision:** Every worker tick at a repo does one of four things: works an issue, reworks a movable PR, releases one unmovable PR through a coded exit, or names an external outage that pages once and has an expiry. A stop, cap or ceiling that holds work without one of these exits is a defect. A release closes a PR or adopts it onto a worker branch. It never deletes a branch and never resets a review cap. A kind of hold with no exit row fails the coverage lint.
- **Reason:** Measured 2026-11-07: 9 open own PRs in kipi-system, 1 movable. After it, 8 unmovable PRs against a ceiling of 5, and the worker starts nothing on every tick. No tracked code closes a PR. #613's review predicted this (sp-55e61d4b, filed as ASK-3866), and it shipped as nonblocking. Source: `q-system/output/rca/rca-worker-wip-deadlock-2026-11-07.md`.
- **Date:** 2026-11-07
- **Held by:** `wip_release` in `q-system/.q-system/scripts/linear-worker.sh`, called once from the open-PR block on every pass, keyed on hold kinds through its table `wip_release.kinds` in `q-system/.q-system/terminal-states.json`: only a closed ticket closes a PR there, and every other row names its mover (RULE-2026-12-23-NOPRCOUNT). Wired live by the `WIP-RELEASE-APPLY` block in `kipi-dispatch.sh` (launchd `com.kipi.dispatch`): when the dry pick names a release, it runs `kipi work --release-only --apply`. Test: `q-system/.q-system/scripts/test/test-worker-wip-liveness.sh` (red on d65ac5d5; coverage lint L11; mutants L12 and L13c). Lane adoption with the round count carried: ASK-3938.
- **Revisit:** Only on a founder order.

## The stuck-work program, decided by Sana (2026-11-07)

### RULE-2026-11-07-C: Stuck-work program decisions, taken by Sana on the founder's delegation
- **Origin:** [USER-DIRECTED] (founder, verbatim: "Iwant sana to read the call and decide on the option and decisions and start autonomously"). The decisions themselves are Sana's, with the measurements below. Full record: `q-system/output/analyses/stuck-work-synthesis-2026-11-07.md`, section "Decisions taken 2026-11-07".
- **Decision:**
  - F1, steady triage spend: 30 decisions a night once a healthy pass is measured (written above 0, failed at most 10 percent of attempted), else 8. Tonight's check stays at 100 (the founder's choice).
  - F2, a paid GitHub plan for branch protection: no. F3, token access to client orgs: no. Neither unblocks a ticket today, so nothing goes to the founder.
  - The drafter plist login fix (NEW-2) is not shipped. ASK-278 is re-scoped to name claude's output in its failure reason and to stop the run on a usage-limit message.
  - The outside checker is `.github/workflows/heartbeat.yml` reading the repo variables `KIPI_HB_<JOB>`, one writer per variable, with `heartbeat-red` GitHub issues mirrored into Linear by `fleet-health-daily.py`. No Linear secret goes into GitHub.
- **Reason:** Measured 2026-11-07. A real launchd probe job had HOME, USER and LOGNAME, and `claude -p` returned OK; the 63-char drafter failure was "You've hit your weekly limit" (15 claude session files, 02:00 to 07:00). In 24,499 dispatch log lines, branch-protection refusals stop on 2026-08-22, and "the current gh token cannot see" appears 0 times; today's 6 refused repos all fail hook parity. The repo holds no Actions secrets.
- **Date:** 2026-11-07
- **Held by:** the heartbeat: `q-system/.q-system/scripts/heartbeat.py` (emit, check), `.github/workflows/heartbeat.yml`, `q-system/.q-system/heartbeat-jobs.json`, the `heartbeat-red` detector in `fleet-health-daily.py`, and `--heartbeat` in `com.kipi.linear-dor.plist`. Test: `q-system/.q-system/scripts/test/test-heartbeat.py` (red on c6734f01, two mutants). F1: the `--limit` in `com.kipi.linear-alert-triage.plist`, changed by ticket after the 02:30 pass is read. F2 and F3 change no code. ASK-278 carries the drafter change.
- **Revisit:** F2 when a check-7 refusal appears again (the NEW-13 class ticket names the repo). F3 after NEW-13 clones the no-checkout repos. F1 when NEW-3's heartbeat has two weeks of triage rows.

### RULE-2026-11-07-B: Every board state has an exit by age, or a dated debt
- **Origin:** [USER-DIRECTED] (founder, verbatim: "We cant have things be totally stuck with no recourse"; RULE-2026-11-07-A carried it for PRs, and this carries it for tickets and queues. Proposed in `q-system/output/analyses/stuck-work-synthesis-2026-11-07.md` section 5, decided by Sana on the founder's delegation, RULE-2026-11-07-C.)
- **Decision:** Every open ticket and PR, in every state, is younger than its state's max age or has had its state's coded exit fire. Each state is one row of `q-system/.q-system/terminal-states.json` `ticket_states`, with a max age and its exits. An exit is a consumer that takes items out by age (a file, a literal marker, a declared test) or a debt (the ticket that builds that exit, expiring at most 30 days after it was written). Every ticket-holding row of the per-site `states` registry is covered by a state, or named in `not_a_state` with its reason, so a new stop in a driver cannot land without a dated exit. Every consumer also reports in and done each run, and a report that is missing or reads done = 0 while work waited is a defect (ASK-3947).
- **Reason:** Measured 2026-11-07: of 11 board states, two have an exit by age (started tickets after 24 hours, ASK-3825; fleet PRs at the WIP ceiling, RULE-2026-11-07-A). The other nine had none, and the per-site registry let a written rationale stand in for a coded exit (31 of 53 rows name no consumer).
- **Date:** 2026-11-08
- **Held by:** `q-system/.q-system/scripts/test/test-fleet-liveness.py` (coverage and bounds, in CI; red on 5d281a28, 7 mutants), the `liveness-debt-expired` detector in `q-system/.q-system/scripts/fleet-health-daily.py` (the dates, daily, with a real clock; an expired debt files one Linear issue), and `heartbeat.py` with `.github/workflows/heartbeat.yml` (consumer reports, off the Mac). The 10 debts name ASK-3824, ASK-3950, ASK-3958, ASK-3959, ASK-3960, ASK-3961, ASK-3962 and ASK-3973, and expire 2026-12-08. (ASK-3957's E5 debt was removed on 2026-11-08: #636 shipped it, and it closes the guard gap in client sessions rather than giving the repo-refused state an exit by age, so E6 on ASK-3958 is that state's one debt.)
- **Revisit:** Only on a founder order. A max age moves to a measured SLE once the heartbeat has two weeks of rows.

### RULE-2026-11-12-A: Merged branches and finished trees leave by a script that re-checks live state; the repo stops creating the pile
- **Origin:** [SYSTEM-INFERRED] (founder, verbatim, ASK-4650: "sana should decide". Decided by Sana from the 2026-11-12 census: 1,492 remote branches, 545 with a merged PR, 40 ancestors of main, 31 worktrees contained in main.)
- **Decision:** (1) Remote branches in batches A and D are deleted by `cleanup-merged-refs.sh`, only when the live tip is an ancestor of main or is the head commit of a merged PR, no open PR names it, it is not a protected name, and its tip is older than 24 hours. A branch pushed to after its merge is kept and named. (2) `delete_branch_on_merge` is turned on so merged PRs stop leaving branches. (3) Trees: the 15 pinned machine checkouts the census listed are never removed; the clean merged trees were invisible to `worktree-reaper.py` because three layouts were in no root, so the roots are fixed and the reaper is the ONLY tree remover (`cleanup-merged-refs.sh` has no tree batch and refuses `--batch B`; PR #773 rounds 1 to 3 found a second remover re-learning the reaper's rules, see `q-system/output/rca/rca-cleanup-script-three-rounds-2026-11-12.md`); the 10 trees with uncommitted files are kept (they hold real work). (4) The 931 branches with no PR and the unmerged trees are never bulk-deleted; the reaper logs each tree's keep reason daily.
- **Reason:** The destructive-op hook lets no agent delete a ref, so the delete is left executable for the founder's shell. A list goes stale between measuring and running, so the list only nominates and the script decides per item. 13 of 545 "merged" branches had commits pushed after the merge; a list-only delete would have lost them.
- **Date:** 2026-11-12
- **Held by:** `q-system/.q-system/scripts/cleanup-merged-refs.sh`; test `q-system/.q-system/tests/test_cleanup_merged_refs.py` (16 cases; the no-tree-batch and help-text cases go red under a mutant); roots in `q-system/.q-system/worktree-reaper.json`, test `test_worktree_reaper.py`.
- **Revisit:** If a kept branch class turns out to be pure bookkeeping (post-merge receipt commits), allow it in the script by name.

## 2026-11-12: Seven registry rows for deleted directories move to `eliminated` (ASK-4650)
- **Decision:** `KTLYST_strategy`, `ktlyst-website`, `personal-brand`, `gtm-partner`, `reddit-build-radar`, `client-instance` and `client-instance` leave `instances` and join `eliminated`, rows intact with a note. Origin: [SYSTEM-INFERRED]
- **Reason:** Their directories are gone (cole-gtm deleted 2026-10-16; two under consulting/projects). `kipi-update.sh` counted each as Skipped on every run. `eliminated` is the registry's existing home for removed projects (school-idf precedent), and the validator asserts those paths stay absent.
- **Date:** 2026-11-12
- **Held by:** `q-system/.q-system/scripts/test/test-ask842-dispatch-decision.sh` (reads the dispatch record from either collection).
- **Revisit:** Only if a directory returns, then the row moves back.

## Founder rulings and Sana decisions anchored in code (2026-11-13, ASK-4760)

Founder, 2026-11-13, verbatim: "remember - every decision needs to be anchored in code." Each entry below names its holder, and `q-system/.q-system/tests/test_rulings_anchored.py` reads every one: a missing holder, a holder that does not name the rule id, or an ADVISORY with no reason is red.

### RULE-2026-11-13-A: No cap, pause or budget gate on tokens or spend
- **Origin:** [USER-DIRECTED] (founder, 2026-11-13, verbatim: "I don't want a cap. We never have a cap. It's more of a hindrance than anything else.")
- **Decision:** The dispatcher, the worker, the key door and the libs they source never stop work on a token or spend reading. Every spend-source site in them is declared as a recorder, an environmental stop (no key has credit left) or dated debt. The review round cap, the live-run cap and the daily dispatch count are counts of runs, not spend, and stay.
- **Reason:** PR #783 (ASK-4721) built a 25M-per-24h cap on 2026-11-12 and was closed unmerged the next morning. Measured on origin/main 5432f6cc: two older spend stops are still live, the worker's plan usage breaker (ASK-2010, runs while `KIPI_FLEET_API_KEYS=0`, which dispatch exports during the plan-billing override dated 2026-11-29) and dispatch's daily API-credit allowance (ASK-4311). Removing the allowance costs no extra money: credit is prepaid and auto-reload is off.
- **Date:** 2026-11-13
- **Enforcement:** PARTIAL
- **Held by:** `q-system/.q-system/tests/test_no_spend_cap.py` (red on a new spend site, on a site past a declaration's pinned count, and on a stale declaration; red on PR #783's head).
- **Not yet:** ASK-4761 removes both debt stops and their two declarations.
- **Revisit:** Only on a founder order.

### RULE-2026-11-13-B: A worker or review class never runs Sonnet unless a quality test says it is as good
- **Origin:** [USER-DIRECTED] (founder, 2026-11-13, verbatim: "its critical that we dont use sonnet if the quality of the work is not as good." Reviewers are Opus, relayed 2026-11-12.)
- **Decision:** Every worker and review class resolves through `model_route.pick` to Opus unless a receipt for that job and class exists at `quality_receipts.path` in the routing table (10+ samples, verdict no-worse, a method). None exists, so every class is Opus. Interactive build agents fall under the same rule.
- **Reason:** `q-system/output/analyses/opus-vs-sonnet-fleet-history-2026-11-13.md` (1,927 PRs, 13 repos, 2026-10-24 to 11-13), agent builders: merged 88% (100 of 113) on Sonnet 5.5 vs 96% (452 of 473) on Opus 5.5; first-round approve on small PRs 71% (34 of 48) vs 88% (83 of 94), medium 54% (19 of 35) vs 72% (88 of 122). Every other job class: cannot tell. The unattended worker has never run Sonnet.
- **Date:** 2026-11-13
- **Enforcement:** PARTIAL
- **Held by:** `q-system/.q-system/tests/test_model_routing.py` (QualityReceipt), `q-system/.q-system/model-routing.json` (the ruling in `founder`, the receipt path in `quality_receipts`).
- **Not yet:** ASK-4765 refuses an interactive build agent launched on Sonnet or Haiku with no receipt. ASK-4038's both-models test writes the receipts.
- **Revisit:** When a receipt lands for a class.
- **Amended:** 2026-12-28, for reviews of normal changes only: RULE-2026-12-28-SONNETTRIAL.

### RULE-2026-11-13-C: Nothing waits on the founder, and what reaches him goes through chief
- **Origin:** [USER-DIRECTED] (founder, 2026-11-12, verbatim: "nothing should be waiting for me" and "I dont use the q-morning - I use chief")
- **Decision:** A founder ask is recorded once by `cap-ladder.py --founder-ask` and sent by one sender through chief's phone gate. No job writes to the morning brief as the way to reach him. Built in PR #782 (ASK-4728); nothing new here.
- **Reason:** Before #782 the asks went to the brief, which he does not run, so they reached nobody.
- **Date:** 2026-11-13
- **Enforcement:** ENFORCED
- **Held by:** `q-system/.q-system/scripts/test/test_cap_ladder.py`, `q-system/.q-system/scripts/cap-ladder.py`.
- **Revisit:** Only on a founder order.

### RULE-2026-11-13-D: Work with no reason to wait for a clock time runs now
- **Origin:** [USER-DIRECTED] (founder, 2026-11-13, verbatim: "if there is no actual reason to run some processes at a specifci time, dont wait for htme. do them now")
- **Decision:** A proof, a dry run or a job that can run now runs now (`launchctl kickstart`, `gh workflow run`, a dry path). A clock wait needs a stated reason, such as a spent daily budget of an outside service or a deploy that would move a checkout other jobs run from.
- **Reason:** Restates the 2026-11-08 "prove now" ruling in `no-idle-escalate-to-sana.md`, which measured 4 idle hours on 2026-11-07.
- **Date:** 2026-11-13
- **Enforcement:** ADVISORY
- **Held by:** nothing. No hook sees an agent decide to wait, and no file records why a job runs at its time.
- **Advisory because:** Whether a time has "an actual reason" is judgment. The deterministic slice that exists, a hold must name a consumer (wait-has-consumer.py, RULE-2026-11-09-B), checks who acts, never when. A check that plists carry a reason string would pass on any reason, so it would read as enforcement and enforce nothing. ASK-4764 removes the commonest clock wait, an agent polling a PR.
- **Revisit:** If waits get a recorded reason field that code can read.

### RULE-2026-11-13-E: Headless jobs load only the fleet plugins their class names, and no account connectors
- **Origin:** [SYSTEM-INFERRED] (Sana's decision D1, from the 2026-11-12/13 measurements in ASK-4756.)
- **Decision:** The worker loads kipi-core, prd-os, kipi-dsse and kipi-design (their hooks are the guards it builds through) and no MCP server. The reviewer and background calls load no plugins and no MCP server. No headless job loads account connectors. Interactive: the fleet's plugins stay user scope; the four largest non-fleet plugins leave user scope and stay installed at project scope where a session used them in the last 30 days.
- **Reason:** Every agent re-reads a skill listing of about 7.7k tokens and about 500 deferred MCP tool names (about 8.6k tokens) on every request; 309 skill entries across 24 user-scope plugins, 164 of them from one analytics plugin, 38 from the fleet's own (token-drain analysis section 3, ASK-4756).
- **Date:** 2026-11-13
- **Enforcement:** PARTIAL
- **Held by:** `q-system/.q-system/tests/test_fleet_load_allowlist.py`, `q-system/.q-system/fleet-load-allowlist.json`.
- **Not yet:** ASK-4756 wires the launchers to read the file and moves the interactive plugins. `pr-review-agent.sh` is left alone here while ASK-4743 edits it.
- **Revisit:** When a job class needs a plugin or server it lacks; add it to the file with the reason.

### RULE-2026-11-13-F: Six fixed procedures agents ran by hand become code
- **Origin:** [SYSTEM-INFERRED] (Sana's decision D2, from the six observed on 2026-11-12/13 in ASK-4757.)
- **Decision:** All six are code. What to wait for, and whether to merge, stays with the model; the procedure does not.

| # | Procedure | Verdict | Ticket | Why |
|---|---|---|---|---|
| 1 | Restart a PR at the review cap | code | ASK-4762 | cap-ladder holds the rungs; it lacks a one-PR target and matches only sana/ask-NNNN branches |
| 2 | Carry one skeleton file into an instance and publish its mirror | code | ASK-4763 (post-sync step: ASK-4726) | copy, byte-compare, mapped tests and export are fixed steps |
| 3 | Full review of a commit that only merges main cleanly | code | ASK-4742 ask 3 | whether a merge is clean is a git question |
| 4 | A review finishing on a head that moved | code | ASK-4742 ask 4 | one API read before and after |
| 5 | Sleep-and-recheck poll turns | code | ASK-4764 | a background command exits on the event for nothing |
| 6 | Merge order for sibling PRs | code | ASK-4742 ask 5 | file overlap is a diff computation |

- **Reason:** Each was an agent or a full model run on 2026-11-12/13 doing a step with one right answer (ASK-4757). The census in ASK-4757 still covers the other model call sites.
- **Date:** 2026-11-13
- **Enforcement:** PARTIAL
- **Held by:** `q-system/.q-system/tests/test_rulings_anchored.py` (six rows, each code row names its ticket).
- **Not yet:** ASK-4762, ASK-4763, ASK-4764 and ASK-4742 asks 3 to 5 build them.
- **Revisit:** When the census finds a row that is judgment after all.


## Critical tickets run on the plan, never on spent API credit (2026-11-24)

- **Decision:** A fleet `claude` call for a ticket on the active focus gate's critical list (`~/.config/kipi/focus-gate/focus.json`) runs on the signed-in plan account, with the API key stripped and a stderr line saying so. Every other call keeps the API-key path and its credit checks. Wired today for the PR reviewer call only.
- **Founder, verbatim, 2026-11-24:** "for the critical jobs we use the normal account, not the api key. this is settled already"
- **The earlier ruling he means:** the focus gate, 2026-11-23: "if new tickets get opened that are not critical to Voice Loop, you don't just start working them, but you put them in the fleet to wait for when the credits are back." Waiting on credit is for tickets off the critical list.
- **Reason:** the review of PR #874 (ASK-5586, on the critical list) refused "every known key's cycle credit is spent".
- **Date:** 2026-11-24
- **Enforcement:** PARTIAL
- **Held by:** `q-system/.q-system/scripts/fleet_door.py` `critical_ticket(ticket, gate_path)`, both explicit with no default, used by `fleet_api_key.py exec --ticket --focus-gate`. `pr-review-agent.sh` passes them as `fleet-claude.sh`'s own `--kipi-ticket` and `--kipi-focus-gate` flags on the reviewer call; nothing carries them in the env. Pinned by `q-system/.q-system/tests/test_fleet_door.py::TestACriticalTicketRunsOnThePlan`, `TestTheShimCarriesTheTicketAsFlags`, `TestTheReviewerProducesTheFlags` (runs pr-review-agent.sh's own routing block) and `TestNoTestCanReachTheLiveFocusGate`.
- **Not yet:** ASK-5593 wires the worker's own work call (`linear-worker.sh`).

### RULE-2026-11-19-A: At the review cap the next step is an RCA, never a new PR; loosen the rules that cost rework without adding safety
- **Origin:** [CLAUDE-RECOMMENDED -> MODIFIED] (founder, 2026-11-19, verbatim: "Do option three, but also I need you to In force not being able to game the rule and instead of running a are RCA, you keep just opening a new PR, which is not what you're supposed to do. You're supposed to open an RCA. But again, you are doing way too much work for stuff that's already there and we're making minor changes")
- **Decision:** A PR at the 3-round cap goes to cap-ladder.py (rung 1 is an RCA). Closing it and reopening from the same branch to reset the cap is refused in code. Option 3 also applies: the version bump moves to merge time (ASK-5470); a round where only main or the version moved does not count against the cap (ASK-5434); the token guard allows more calls mid-commit; the send-time voice check runs in report mode until its false-refusal rate on his real sent mail is near zero (ASK-5466); the #861 meaning-check follow-up is parked, and the merged meaning check stays. Changes stay minimal and reuse what already exists.
- **Reason:** On 2026-11-18, five PRs were reopened to reset the cap (#610, #619, #839, #847, #856), and four caps came from version-bump collisions, not code.
- **Date:** 2026-11-19
- **Enforcement:** PARTIAL
- **Held by:** nothing yet. ASK-5485 builds the reopen-refusal check in pr-review-agent.sh.
- **Revisit:** When ASK-5485 merges.

### RULE-2026-11-29-A: stat-verify.py is wired, and it degrades where no registry exists instead of refusing
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** `stat-verify.py` is wired PostToolUse on Edit|Write|MultiEdit in BOTH `.claude/settings.json` and `settings-template.json` (ASK-339, closing the wire-or-delete fork; the 2026-08-03 triage picked wire). Two changes made the wiring shippable: hook mode DEGRADES (exit 0 plus a stderr note naming the absence) when no `canonical/stat-registry.json` is reachable, and `marketing/*.md` left the in-scope set. CLI mode still exits 2 on a missing registry.
- **Reason:** Three measurements, none of them available when the fork was written. (1) `canonical/` is an `INSTANCE_OWNED_SUBTREES` entry that `kipi update` excludes, and `stat-registry-extract.py` deliberately does not auto-write entries, so neither the skeleton nor any script can put a registry into an instance; 1 of 24 had one on 2026-07-23. Refusing on absence would have made every in-scope content write in the other 23 an exit 2, which is a gate red on its own population, and a gate that gets switched off protects nothing. (2) Run against this repo's own 27 in-scope markdown files, `marketing/.*\.md$` produced 4 of the 6 refusals and all four were false positives: a follow-up cadence ("7-10 days"), a posting cadence ("2-3x"), a PRD observation window ("2 weeks"), a loop age ("7+ days"). marketing/ holds templates and guardrails, which are authoring instruction read by a writer, never published. (3) The 2026-05-21 scar was a published tweet, and the `output/` patterns already cover every published surface, so narrowing scope costs no coverage of the defect class.
- **Date:** 2026-11-29
- **Enforcement:** ENFORCED where a usable registry exists, inert where none does. **The degrade note reaches no reader, and that is a known limit, not a claim.** An earlier version of this line said it "says which on stderr every time". It writes the note to stderr and exits 0, and this repo's hook contract feeds a PostToolUse hook's stderr to Claude only on exit 2, so in hook mode the note is written to a stream nobody reads (ASK-339, PR #940 review). Read the hook's silence as "not verified" by default, never as a pass. CLI mode (`python3 stat-verify.py <file>`) is where the reason is actually visible: it exits 2 and prints it.
- **Held by:** `q-system/.q-system/scripts/stat-verify.py`, wired in `.claude/settings.json` and `settings-template.json`, pinned by `q-system/.q-system/scripts/tests/test-stat-verify.py` (25 cases, including `test_missing_registry_degrades_in_hook_mode`, `test_unusable_registry_degrades_in_hook_mode`, `test_a_usable_registry_still_refuses`, `test_marketing_templates_are_out_of_scope` and `test_marketing_assets_are_in_scope`) and by `settings-template-sync-check.py` for the two-file wiring. `stat-verify.py` is classified `NOT_SECURITY` in `q-system/.q-system/tests/test_hook_fail_closed_population.py` (ASK-1180): a PostToolUse lint whose crash costs one unverified number in an unpublished draft.
- **A present registry that cannot verify degrades too** (ASK-339, PR #940 review, both majors). An empty `{}` or `{"stats": []}` stub, a shape mismatch, and malformed JSON all used to reach the lint with an empty approved set and refuse EVERY numeric in every in-scope write -- strictly worse than the absence case this decision fixed. Malformed JSON was not even a refusal: an unhandled `JSONDecodeError` at exit 1. All three now degrade the way absence does, with the fault named.
- **Not yet:** no instance has a registry, so verification is off everywhere until one is curated. **There is no tool that drafts one, and the route named here before did not exist:** `stat-registry-extract.py --audit-all` walks `canonical/` and reports drift against stats already recorded; it does not emit a registry, and the script deliberately does not auto-write entries ("auto-extraction can't fully replace curation"). No registry schema or starter stub ships in this repo either. So the only route in today is hand-writing the file, which is exactly why the three unusable shapes above had to stop being refusals. Shipping a documented schema + stub is captured as `sp-09773393` (a new file, outside this issue's allowed set); the sibling extractor's own wire-or-retire decision is tracked as `sp-e8e5ed80`.
- **Revisit:** When the first instance curates a `canonical/stat-registry.json`, re-measure the refusal rate on that instance's published surfaces before trusting the gate's silence.

### RULE-2026-11-30-A: Token program follow-ups run in a session, not the fleet; apply E1, E2, E3, interactive injections and the Docs connector cut
- **Origin:** [USER-DIRECTED] (founder, 2026-11-30, verbatim: "dont have the fleet take them. do the ticektrs all here. Give me a prompt to run that also to apply E1,2,3, interactive injections and the docs connectors from the fleet runs")
- **Decision:** ASK-6024, 6025, 6026, 6027, 6033, 6034, 6052 and PRs #949 to #955 are worked in a session, lane-marked so review-redrive and the fleet worker skip them. Apply: E1 drop ~/.claude/CLAUDE.md from the fleet worker; E2 omitClaudeMd for sana subagents; E3 narrow over-wide `paths:` frontmatter by a route outside apply_claude_changes; cut voice, lessons and knowledge injections from interactive engineering prompts; remove the claude.ai Docs connector from fleet (headless) runs only.
- **Reason:** Token reduction program, q-system/output/plans/token-reduction-program-2026-11-30.md, Step 4 report.
- **Date:** 2026-11-30
- **Enforcement:** PARTIAL
- **Held by:** focus.json critical list and lane-mark.py now; each cut gets its own test in its PR.
- **Revisit:** When the last of those PRs merges.

### RULE-2026-12-04-A: Fleet runs bill the API credit while any key has credit; the plan only when the founder says so
- **Origin:** [USER-DIRECTED] (founder, 2026-12-04, verbatim: "Ensure that you're using the API credits and not the account usage." and "when we have API credits we use them and when we don't, we either use some of the plan if I say we do, but when we have API credits we should use the API credits, that's the main thing.")
- **Decision:** Key 2 (org 66a0d86c) cycle set to the Console's new grant, $200 expiring 2027-01-04T17:15:00Z, in ~/.config/kipi/fleet-api.json. The standing plan-billing override ~/.config/kipi/fleet-plan-billing-until (2027-11-26) is turned off (renamed .off-2026-12-04), so a fleet with no credit pauses instead of billing the plan. It comes back only when the founder says so, with a date.
- **Reason:** The override had put every fleet run on the plan since key credits read exhausted on 2026-11-29; the new grant landed 2026-12-04.
- **Date:** 2026-12-04
- **Enforcement:** ENFORCED
- **Held by:** kipi-dispatch.sh API KEYS gate (probe rc 0 bills the key; the plan override applies only on probe "paused" with a valid dated file), pinned by q-system/.q-system/scripts/test/test-dispatch-api-key-gate.sh.
- **Open:** manual `kipi work --issue --apply` runs still bill the plan (linear-worker.sh manual_issue_run_bills_plan, from RULE-2026-11-24-FOCUS). Founder decision pending.
- **Superseded:** by RULE-2026-12-15 (2026-12-15). The fleet bills the plan, not the API keys, with no date, until the founder says otherwise.

### RULE-2026-12-04-B: The fleet spends the API credit down; no daily allowance
- **Origin:** [USER-DIRECTED] (founder, 2026-12-04, verbatim: "We have over 500 tickets to get through. I want you to get through as many as you can and finish them completely until you run out of API credits.")
- **Decision:** The dispatcher's daily API allowance (credit left / days left) is removed (ASK-4761, PR #988). The fleet stops only at the founder's reserve_usd floor ($20 per key).
- **Date:** 2026-12-04
- **Enforcement:** ENFORCED
- **Held by:** q-system/.q-system/scripts/test/test-dispatch-api-key-gate.sh case 9; q-system/.q-system/tests/test_no_spend_cap.py.

### RULE-2026-12-04-C: [client] and OpenWitness work is closed; consulting and chief tickets go first
- **Origin:** [USER-DIRECTED] (founder, 2026-12-04, verbatim: "All tickets related to [client], OpenWitness can be closed. I'm not working on these things." and "Consulting and chief are the most critical's tickets to work on. Those should be first.")
- **Decision:** 44 open tickets canceled with the ruling quoted (32 in the [client] project, 9 in openwitness, 3 titled for [client]: ASK-4849, ASK-2575, ASK-962). Consulting and chief preflight refusals are fixed first: consulting by its skeleton sync, chief via ASK-5212 (critical list).
- **Date:** 2026-12-04
- **Enforcement:** PARTIAL
- **Held by:** Linear state (0 open in both projects, verified by query). Nothing yet refuses a NEW ticket filed into either project.
- **Redaction:** the client name is replaced with [client] for the public repo (ASK-6603); the unredacted ruling is quoted on the 44 Linear tickets it closed.

### RULE-2026-12-15: The fleet bills the Ultra plan, not the API keys, until the founder says so
Rule-ID: RULE-2026-12-15
- **Origin:** [USER-DIRECTED] (founder, 2026-12-15, voice, verbatim as transcribed: "I want to move the fleet to the Ultra plan. and take it off the API until I say so.")
- **Decision:** Every fleet `claude -p` run bills the founder's Claude Ultra plan, never the fleet API keys. No expiry date. Supersedes RULE-2026-12-04-A (API credit first, the plan only when he says so, with a date). The switch is `KIPI_FLEET_API_KEYS=0` in every com.kipi launchd job template (36 on 2026-12-15), because the variable is read only from each process's own environment and a plist sets it for its own job alone. The dispatcher skips its API-key gate on it and exports it to every worker and reviewer it starts. The plan's weekly stop is `~/.config/kipi/usage-pacer.py` cap_pct, which reads the same value from the installed plist and then gates.
- **Reason:** The keys are nearly spent (2026-12-15: key 1 refused for low credit, key 2 at $11.21). The first form of the switch, `launchctl setenv KIPI_FLEET_API_KEYS 0`, is dropped by a reboot or logout, so it also lives in the plist template, which a reinstall renders.
- **Date:** 2026-12-15
- **Enforcement:** ENFORCED
- **Enforced by:** q-system/.q-system/scripts/com.kipi.dispatch.plist, q-system/.q-system/scripts/test/test-dispatch-api-key-gate.sh (case 16a: every tracked com.kipi job template sets it; case 16b: with it, a dispatch tick bills the plan and probes no key although a key has credit)
- **Not covered:** an installed job is only as current as its last install. A template change reaches `~/Library/LaunchAgents/` through install-plist.sh or `kipi install-jobs`; until then `launchctl setenv KIPI_FLEET_API_KEYS 0` covers the domain, and a reboot drops it.
- **How to undo:** delete `KIPI_FLEET_API_KEYS` from the job templates and the installed plists in `~/Library/LaunchAgents/`, reload the jobs, `launchctl unsetenv KIPI_FLEET_API_KEYS`, and change case 16a.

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

### RULE-2026-12-13-SECRETS: The second live scan's authority rows stay where they are, recorded
- **Origin:** [SYSTEM-INFERRED]
- **Decision:** These stay as they are today, now recorded: `ABUSECH_AUTH_KEY`,
  `APIFY_API_TOKEN`, `BASE44_API_KEY`, `CENSYS_API_SECRET`, `EXA_API_KEY`,
  `JINA_API_KEY`, `KIPI_LINEAR_API_KEY`, `SHODAN_API_KEY`, `TAVILY_API_KEY`,
  `TYPESAFE_API_KEY`, `URLSCAN_API_KEY`, `base44-token`, `linear-sana-token`,
  `linear-sana-token-meta`, `paged-api-keys-paused`, `personal-tokens`,
  `typesafe-key`, `fleet-api-enroll-key`, and the archived Slack credentials
  `slack-archive-2026-11-11` (a glob over one directory). Five rows are
  knowledge, not authority: two read-only API keys, a token-cost report, saved
  worktree patches, and the rule-gate quarantine of rule-text copies.
- **Why:** same reason as RULE-2026-09-13-B. Each is how a delegated job or an
  investigation tool does its work, and a session running as the founder's uid
  reaches all of them. Five files were classed without being opened, because
  reading a secret to classify it would be the leak. Where no reader was found
  and the name says credential, the row is authority, the same rule as
  `client-tokens` in RULE-2026-09-13-C.
- **Measured 2026-12-13:** the live run at the branch head found 74
  unclassified lines: 14 env names, each also assigned in a shell profile (28
  lines), 32 quarantined rule-text copies, and 14 other files. After these rows,
  2 lines stay unclassified: one env name and its shell assignment, whose name
  carries a client name. A row for it in this public repo would publish that
  name, so it waits on a private registry overlay.
- **Date:** 2026-12-13
- **Revisit:** When the archived Slack credentials are confirmed revoked (the
  row can go), or when `paged-api-keys-paused`, `personal-tokens`,
  `linear-sana-token-meta` or `fleet-api-enroll-key` has a known reader and a
  known grant.

### RULE-2026-12-15-PARALLEL: Independent work runs concurrently; sequence only when forced
- **Origin:** [USER-DIRECTED] (founder, 2026-12-15, verbatim: "Sequential when we have to, and parallel, concurrent when we can.")
- **Decision:** Work items run concurrently unless one needs another's output, they share files, or they must land as one change. In the dispatcher: a free repo still goes first; when every repo is busy, the first busy repo is offered a parallel lane, and a second converge run starts there only if `parallel_eligibility.py decide` rules the pick independent of every live run in that repo (disjoint DoR `**Files:**`, no Linear blocks/duplicate relation, every Files word readable as a repo path or glob, free disk at or over the worktree floor). Anything it cannot prove stays sequential.
- **Supersedes in part:** ASK-811 (2026-08-15, one run per repo). Its only reason was that dispatch could not see which files an issue touches.
- **Date:** 2026-12-15
- **Enforcement:** CODE
- **Held by:** `q-system/.q-system/scripts/parallel_eligibility.py`, called from `kipi-dispatch.sh` (`parallel_lane_gate`); tested by `q-system/.q-system/tests/test_parallel_eligibility.py` and `q-system/.q-system/scripts/test/test-dispatch-per-repo-concurrency.sh`.
- **Residual:** the DoR Files line is a declaration. Converge runs do not enforce it as a write scope, so a run that edits outside its Files line can still collide; that shows up as a conflicted PR, not a lost change.
- **Revisit:** If conflicted PRs between parallel lanes appear in the dispatch log, or when converge enforces the DoR Files scope.
- **Amended 2026-12-21 (ASK-7760) [SYSTEM-INFERRED]:** a ticket whose DoR and body name no file at all is UNKNOWN SCOPE. It runs beside declared work, and only one unknown-scope run per repo at a time. Why: 103 of 189 ready tickets named no file (102 of them chief lesson tickets), and each refused every parallel lane; a declared Files line was never a write scope (Residual above), so a wrong guess costs the same conflicted PR. A Files line the gate cannot read, and a failed Linear read, still stay sequential. Measured greedy concurrency over the 189: 28 at once before, 31 after.

### RULE-2026-12-19-ROUTE: A smart Claude writes the ticket; Bedrock models build and review it, on every path
- **Origin:** [USER-DIRECTED] (founder, voice, 2026-12-19, verbatim: "I want to reduce cloud usage for any ticket work. So when I open a new ticket, the mechanism should be that Opus writes it. Or if we need a more advanced model like Fable to write it ... and then figure out how we can have the work be on cheaper models, especially because I have free Bedrock." / "this should be the default for all work on all projects." / "there are two Codex accounts ... if one is out of credit, you gotta switch to the other account, and then if ... both of them are out of credits, then you switch to Kimi." / "that needs to be for every single path in the code.")
- **Decision:**
  - Writing a ticket (DoR, triage, route decision): Opus, or Fable when the ticket needs it.
  - Building a ticket (worker main run, second runner, redrive, any auto-build): `us.amazon.ergo-1.0` on Bedrock through `opencode run`, never `claude -p`.
  - Reviewing: Codex on the primary account, then Codex on the second account, then `us.moonshotai.kimi-k3.1` on Bedrock. Opus only when Kimi cannot be reached, stamped as degraded.
  - Applies to every repo and every code path that builds or reviews ticket work.
- **Amended 2026-12-23** (founder, typed): the second runner is Codex, the other Codex account, then Opus (RULE-2026-11-06-C), not Ergo. It takes a ticket the Ergo build seat stopped on, so Ergo again was the same runner twice. The worker's main build stays Ergo (ASK-3817).
- **Amended 2026-12-24** (founder, typed: "every single ticket should work with kimi and ergo and we are not waiting"): the second runner is Codex, the other Codex account, Ergo, Kimi, then Opus last. A Bedrock runner that already worked the ticket in the same pass is skipped, so Ergo is not asked twice (ASK-3817).
- **Amended 2026-12-26** (founder, typed: "let kimi build like you suggested" and "I dont care about the kimi cost, all I want is quality and how fast it goes."): the worker's main build is Kimi (`us.moonshotai.kimi-k3.1`), then Ergo when Kimi gives no usable build, then the Claude seat. Each finished build is one `build model=` line in `fleet-run.log` with seconds, exit code and whether it edited (ASK-4617).
- **Supersedes in part:** RULE-2026-11-13-B (every worker class Opus unless a receipt) for the build seat, and RULE-2026-11-06-C (third reviewer is Opus) for the review chain. The quality receipt is chief 2026-12-17..19: 75 Ergo-built PRs, 72 merged, $157 of Bedrock credits; review escapes are held by the chief p1-gate (ASK-7390).
- **Measured 2026-12-19:** Bedrock account 582093722899 answers Ergo, Kimi K3/K3.1, Nova Pro, Nova 2 Lite; every Anthropic model is refused ("not available for this account"), so Claude cannot move onto Bedrock. Dec 10-19 Claude usage at list price: about $5,200; Opus review fallback 19%, headless workers about 15%.
- **Date:** 2026-12-19
- **Held by (kipi-system, ASK-7393):** `routes` in `q-system/.q-system/model-routing.json`, read only by `model_route.py`; the door `q-system/.q-system/scripts/fleet-run.sh` (opencode for Ergo, `bedrock_review.py` over Converse for Kimi, CODEX_HOME per Codex login); the worker's build arm in `linear-worker.sh` and the review chain in `pr-review-agent.sh`; `ticket-route-sites.json` with `tests/test_ticket_route.py` over every agent launch site `call_sites.agent_sites` finds in this repo. End to end: `scripts/test/test-worker-build-route.sh`, `scripts/test/test-review-chain.sh`. Bedrock down holds the ticket (`bedrock is unreachable`, exit 75), never an Opus build. Other repos: one owner:sana issue each. Plan: `q-system/output/plans/bedrock-ticket-routing-2026-12-19.md`.
- **Revisit:** When the Bedrock credits run out, or when Ergo-built PRs show P1 escapes the gate does not catch.

### RULE-2026-12-19-DRAIN: Ergo and Kimi drain the whole open fleet queue to zero, in concurrent lanes sized by the machine
- **Origin:** [USER-DIRECTED] (founder, voice, 2026-12-19, verbatim: "I think the goal for today is to have Ergo and Kimmy close all tickets, work and close and merge all tickets that are in the fleet and critical. So we could start again from zero and that way there are no tickets that are not worked because there's tickets that are more critical ... Or an end state." / "even with the new Kimi and Ergo setup, we should be working tickets concurrently with subagents. That will cut the work time a lot. And because we're not worried about usage ... that shouldn't be an issue ... as long as the computer doesn't get overly, the CPU doesn't get overly worked." / on the hold before it: "I rather the fleet wait until uh, the process to build with the new models is actually built. So let's hold the chief and only continue it once uh, the ergo build is actually live. And it can work tickets.")
- **Decision:**
  - The fleet stays held (`.kipi-no-dispatch`, FOUNDER HOLD) until one real ticket has been built on Ergo and reviewed through the Codex, Codex, Kimi chain, end to end, with the run log as proof.
  - After that, every open owner:sana ticket is worked through RULE-2026-12-19-ROUTE until the queue is empty.
  - Tickets run in concurrent lanes, each in its own worktree. The lane count is set by measured machine limits (free disk against the 5 GB worktree floor, with memory that may swap counted as disk; load per core was removed by RULE-2026-12-23-NOLOADSTOP), never by a fixed number and never by usage.
- **Measured 2026-12-19:** 210 open (Backlog 173, Todo 29, In Progress 8). Dispatch today runs one issue per 900 s tick (`LIMIT=1`, launchd never overlaps a run), a ceiling of 4 per hour. Chief on Ergo: 1.14 PRs/h over 68.5 h, median 31 min from open to merge. Disk 6 GB free against a 5 GB floor at about 0.4 GB per worktree, so disk binds first: 2 lanes now.
- **Date:** 2026-12-19
- **Held by:** pending, ASK-7417 (the lane launcher and its guard test). Until it lands, nothing runs more than one lane per repo.
- **Revisit:** When the queue reaches zero, or when a lane's PRs conflict with another lane's.

### RULE-2026-12-21-NODISKTICKET: A free-disk level never opens a ticket or a page
- **Origin:** [USER-DIRECTED] (founder, voice, 2026-12-21 about 4:05 PM Pacific, speech-recognized, verbatim: "the 5 gigabyte stop shouldn't open a ticket. That's a useless ticket. Never open a ticket on that stop." And: "figure out what's going on with the processes, if they should be closed. Processes should not be draining memory like this.")
- **Decision:** No emitter files a Linear ticket or a page because free disk is under a level: the dispatcher's disk-floor hold, the worktree reaper's ALARM at `alarm_below_gb`, the disk janitor's exhausted line and its HARD_FLOOR_GB (2 GB) line. Each keeps its log line, its stop and its automated action (the reaper run, the janitor run). A janitor delete error still files: it is a script defect a builder can fix.
- **Why:** on 2026-12-21 the low disk was macOS swap (swapfile13 to swapfile16 in /System/Volumes/VM, vm.swapusage 17.1 GB used of 17.4 GB, fseventsd at 15 GB), so ASK-7803 and ASK-7850 asked for disk no ticket builder can free. The janitor's 2 GB page already went to alert-to-linear's disk-low refusal (noise.log), so it reached nobody.
- **Supersedes:** PR #1329's two `ticket-producers.json` routes (reaper-disk-alarm, dispatch-disk-hold), removed; the disk-low refusal is back as the backstop for a deployed copy not yet advanced.
- **Date:** 2026-12-21
- **Enforcement:** CODE
- **Held by:** `kipi-dispatch.sh` (no page_once disk-floor), `worktree-reaper.py` `alarm()`, `disk_janitor.py` `hard_floor()` and `run_janitor()`, the disk-low route in `ticket-producers.json`; tested by `scripts/test/test-dispatch-disk-floor.sh` case 1d, `tests/test_worktree_reaper.py::test_alarm_logs_and_files_no_ticket_under_the_floor`, `tests/test_disk_janitor_reclaim.py::FloorFilesNoTicket`, `tests/test_disk_alarm_consumer.py`.
- **Revisit:** If a free-disk condition appears that a code change can fix; that one names its own consumer and action.

### RULE-2026-12-21-NOUNBUILDABLE: No ticket is created that no builder can fix
- **Origin:** [USER-DIRECTED] (founder, voice, 2026-12-21 about 5:38 PM Pacific, speech-recognized, verbatim: "I don't want any tickets. Created that can't work. Uh, that no builder can fix. I don't understand why I would have those.")
- **Decision:** An alert becomes a ticket only when its own line names what a builder would change (a file, path, function, launchd job, exception, commit or PR, or a fleet command), or when a fleet script raised it (the detector names the script, or a non-test script in a fleet repo holds the line's own words) and a check that can fail (the alert's fingerprint repeat counter). A machine or outside condition (memory, a spent credit or usage limit, a refused key door, a third-party outage, free disk) is a log line with its cause, never a ticket. A route that sends work to a builder names the fleet file it changes (`builds`), and that file exists.
- **Why:** RULE-2026-12-13-CONSUMER proved only that a route DECLARES a consumer and an action. PR #1329 routed two disk alarms to `sana` with a well-formed action and the gate passed them (ASK-7803, ASK-7850 asked a builder to free macOS swap). The alert-to-linear row's action ("fixes the code path the alert names") was applied to lines that name none. Measured 2026-12-22 (PR #1416, the verifier's replay of every non-spillover alert ticket created since 2026-12-08, full lines, through the final gate): 270 alert tickets, 27 ended in a merged PR. origin/main refuses 18; this gate refuses 30 (17 canceled, 9 duplicate, 3 done, 1 open). One of the 30 ended in a merged PR: ASK-7043, free disk, refused on origin/main too under the 2026-12-13 disk ruling, and its PRs built that refusal. This rule adds 12: 10 machine or outside conditions (spent credit, a usage or weekly limit, a refused key door, a third-party outage, the subscription under cron), plus ASK-7146 "--help" and ASK-7057 "a fleet update is running". None of those 12 ended in a merged PR, and the other 26 merged-PR tickets still file. PR #1405 r5 had counted 250 and 12: its pull capped descriptions at 3000 characters and keyed on the fingerprint marker, so it dropped 58 alert tickets. Sana's reading of scope, not the founder's words: it came the same afternoon as RULE-2026-12-21-NODISKTICKET and says "any tickets", so Sana applies it to every alert class, not only disk.
- **Supersedes:** for alert intake only, the "file it thin with MISSING_CODE_MARK" default for a budgeted alert that names no code path. Exempt classes (security, data loss, a red main, the model-gate cap) and spillover still file as before. The dispatcher's memory-gate page (kipi-dispatch.sh) becomes a log line carrying memory_cause.
- **Date:** 2026-12-21
- **Enforcement:** CODE
- **Held by:** `alert-to-linear.py` `no_builder_target()` (called from `no_consumer()`, before any lookup or create, and from `--dry-run`), the `machine-condition` route and the alert row's `builds: named-in-message` in `ticket-producers.json`, the `builds` check for routes in `ticket_producers.py` `row_problems()`, `kipi-dispatch.sh` memory gate; tested by `tests/test_no_unbuildable_tickets.py` and `scripts/test/test-dispatch-fill-verdict.sh`.
- **Revisit:** If an alert class that names no file turns out to end in merged PRs; give that emitter a line that names its file instead of loosening the gate.

### RULE-2026-12-23-NOLOADSTOP: Processor load never stops a ticket lane
- **Origin:** [USER-DIRECTED] (founder, voice, 2026-12-23 about 12:23 PM Pacific, speech-recognized, verbatim: "I don't want to keep the load low. So you can make that go away. And I don't think it needs a new ticket.")
- **Decision:** `linear-lanes.sh` counts lanes without reading the load average, and no other processor number takes its place. Its second line, 2 GB of free memory, was set by an agent with no measurement and went too. Memory is counted as disk since RULE-2026-12-23-MEMISDISK. The 5 GB disk floor, memory counted as disk and the shared-files check still bound the number.
- **Why:** the count was 0 at a load per core of 1.5. One commit check starts a test worker per core, so the fleet's own work closed the gate it waited behind. On 2026-12-23 at 12:13 PM the dispatcher logged no lane free while the disk had room.
- **Supersedes:** the words "load per core" in RULE-2026-12-19-DRAIN.
- **Date:** 2026-12-23
- **Enforcement:** CODE
- **Held by:** `linear-lanes.sh` `lane_capacity()`; tested by `scripts/test/test-linear-lanes.sh` case 3b.
- **Revisit:** Only on his word.

### RULE-2026-12-23-NOPRCOUNT: No number of open PRs holds a ticket or closes a PR
- **Origin:** [USER-DIRECTED] (founder, voice, 2026-12-23, speech-recognized, verbatim, about 12:20 PM Pacific: "I don't want to keep the load low. So you can make that go away. And I don't think it needs a new ticket. It just needs to change where it lives." And about 1:20 PM, on the limit of five open PRs: "But we talked about this. We said that that was not what I meant, and you were about to work on it. Did you not work on it?")
- **Decision:** The limit of five open PRs per repo is removed and no other number takes its place. A PR closes only for its own reason: its ticket is done or canceled (the worker, every pass), or its change is already in main or replaced by another PR (`pr-owner.py` hourly, `cap-ladder.py` every 2 hours). Every pass offers one PR a round can move beside the new tickets; while one rework runs in a repo, new tickets go first.
- **Why:** he never gave the number. An agent put 5 in Chief on 2026-09-30 (ASK-2305) and copied it here on 2026-11-06 (PR #613). At 5 the worker started nothing and closed one PR a pass: 26 closes on 2026-12-22 and 12-23 by the worker log, 22 of them for a review cap or a lane name, among them PR #1508 while its lane was working on it. The reason for the old limit, 82 PRs nobody went back to, is met by the offer in every pass and by a named mover per hold.
- **Supersedes:** the work-in-progress ceiling built under RULE-2026-11-06-B (ASK-3826) and the close by age and by hold kind at that ceiling (ASK-3866). RULE-2026-11-07-A stands: every hold kind has a row and a mover.
- **Date:** 2026-12-23
- **Enforcement:** CODE
- **Held by:** the open-PR block and `wip_release` in `linear-worker.sh`, the table `wip_release.kinds` in `terminal-states.json`; tested by `scripts/test/test-worker-wip-ceiling.sh` and `scripts/test/test-worker-wip-liveness.sh`.
- **Revisit:** Only on his word.

### RULE-2026-12-23-MEMISDISK: Memory stops a run only when it could take the disk under 5 GB
- **Origin:** [SYSTEM-INFERRED] from his rule of no invented limits (founder, voice, 2026-12-23, on the limit of five open PRs: "We said that that was not what I meant, and you were about to work on it. Did you not work on it?"). The 5 GB of free disk is his.
- **Decision:** the dispatcher's memory gate (free memory under 20 percent, or 14 claude processes) is removed. A run starts when free disk stays at 5 GB or more after 0.4 GB for its tree and the memory that new runs may push into swap: 1.1 GB a run, less the memory that is free now. A run this tick started is charged for the memory its own processes have not taken yet. `linear-lanes.sh --capacity` is the one place that counts it, and every dispatcher pass asks it.
- **Why:** an agent set 20 and 14 after the swap event of 2026-11-08 (PR #660). In 52 of the 53 holds from 2026-12-20 to 12-23 the real reading was 29 to 55 percent free. The gate took 5 points for every run of the tick, also for finished ones. The percentage does not show the disk: at 32 to 44 percent free, swap was 8 to 14 GB. Swap and free disk move together: 4.6 GB free with 14.3 GB of swap on the morning of 12-23, 12 GB free with 5.1 GB of swap in the afternoon.
- **Measured:** 1.1 GB is the mean of the highest memory of 13 builds, read every 20 seconds on 2026-12-23 (0.68 to 2.06 GB).
- **Date:** 2026-12-23
- **Enforcement:** CODE
- **Held by:** `lane_capacity` in `q-system/.q-system/scripts/linear-lanes.sh` and `capacity_lane_gate` in `kipi-dispatch.sh`; tested by `scripts/test/test-linear-lanes.sh` (case 6), `scripts/test/test-dispatch-capacity-lanes.sh` (case 16) and `scripts/test/test-dispatch-fill-verdict.sh`.

### RULE-2026-12-23-NORUNCAP: No number of live runs holds a start
- **Origin:** [SYSTEM-INFERRED] from his rule of no invented limits (RULE-2026-12-23-NOPRCOUNT). He never gave a number of runs.
- **Decision:** the dispatcher's cap on live runs is removed and no other number takes its place, no setting either. What bounds the runs: disk and memory (`linear-lanes.sh --capacity`, RULE-2026-12-23-MEMISDISK), one run per issue, and the shared-files check inside a repo.
- **Why:** the number was 1, then 3, then the count of repos in the rotation (PR #660, 2026-11-08), kept as a ceiling on spend. Since parallel lanes several runs share a repo, so the count of repos says nothing. On 2026-12-23 at 6:22 PM Pacific it ended a tick with "12 converge run(s) live, cap 10". A minute later 7 were running: every subshell of a run was counted too.
- **Supersedes:** the derived cap of ASK-4008 (D29).
- **Date:** 2026-12-23
- **Enforcement:** CODE
- **Held by:** `kipi-dispatch.sh` `live_converges` and the `CAPACITY-LANE` block; tested by `scripts/test/test-dispatch-liveness.sh` (case 7) and `scripts/test/test-dispatch-per-repo-concurrency.sh` (case 10b).
- **Revisit:** Only on his word.

### RULE-2026-12-23-TOOLSFORK: A review of code goes to a model with tools
- **Origin:** [USER-DIRECTED] (founder, voice, 2026-12-22, 5:36 PM Pacific, verbatim): "If we need a model with tools, it should be Opus, and there should be a fork saying, 'Does this need tools? Go to Opus. Does this not need tools? Go to Kimi or the other one.'" And at 5:53 PM: "Why would reviewer with no tools leave a note? What's the point of that?" And typed on 2026-12-23: "if codex is down, you switch to opus. that is already in canon".
- **Decision:** the changed files decide, in code, before any call. A change with any code file: Codex on the primary login, Codex on the second login, then Opus, which is not marked degraded there. A change where every file is text (.md, .markdown, .txt, .rst, outside test and fixture folders): Kimi, with a full verdict. A list that is empty or cannot be read counts as code. A seat without tools is never called on code, so there is no note from one.
- **Replaces, for reviews of code only:** two parts of RULE-2026-12-19-ROUTE: "then `us.moonshotai.kimi-k3.1` on Bedrock" and "Opus only when Kimi cannot be reached, stamped as degraded". Builds do not change.
- **HIGH changes:** the second read is another model than the first. After a Codex read it is Opus. With both Codex logins out that is `claude-opus-5-6` and then `claude-opus-5-5` (first reader changed from `claude-opus-5` on 2026-12-28, ASK-3829).
- **Why:** with both Codex logins out on 2026-12-23, Kimi reviewed PR 1535, wrote "Reproducer not run", and blocked it on a major that is false.
- **Date:** 2026-12-23
- **Enforcement:** CODE
- **Held by:** `needs_tools` and `review_door` in `q-system/.q-system/scripts/model_route.py`, `review_door` in `q-system/.q-system/scripts/fleet-run.sh`, and `review_chain` in `q-system/.q-system/scripts/pr-review-agent.sh`; tested by `ReviewFork` in `q-system/.q-system/tests/test_model_routing.py`, `q-system/.q-system/tests/test_ticket_route.py` and `q-system/.q-system/scripts/test/test-review-chain.sh`.

### RULE-2026-12-23-KIMITOOLS: Kimi with tools reviews code before Opus, once its test passes
- **Origin:** [USER-DIRECTED] (founder, typed, 2026-12-23, about 7:30 PM Pacific, verbatim): "great. we should have kimi work as it should and replace opus when its supposed to". And by voice at about 6:45 PM: "The review list should not have Kimi ahead of Opus if the ticket necessitates tools. But can't we just give Kimi the tools that it needs?"
- **Decision:** a review of code goes to Codex on the primary login, Codex on the second login, Kimi with a shell, and Opus last. Kimi is on that list only while its test receipt passes the bar in `model-routing.json`. With no receipt, or one under the bar, the list is the one of RULE-2026-12-23-TOOLSFORK. Nothing is switched on by hand.
- **The shell:** `bedrock_review.py` runs each command in a closed macOS sandbox. It can write in the review's own copy and in its temp folder. It has no network, no home folder and no other process. If the box does not hold, there is no review from Kimi, the log says so, and Opus takes it.
- **Kimi's own work:** a change Kimi built is not reviewed by Kimi.
- **What the test showed:** 14 true majors, 0 false ones, 7 of 8 reviews that refused for a true reason, 8 of 8 usable, 12.44 dollars, 8.4 minutes on average. It missed PR 1458. Of the 10 majors Opus had found in the same 8 PRs, Kimi found 4. The receipt is `q-system/.q-system/kimi-tools-test.json`.
- **The bar, fixed before the test ran:** on 8 past heads, at least 7 true majors, at least 6 reviews that refuse for a true reason, at most 2 false majors, at least 7 usable reviews. A major is true when its own reproducer, run again on a clean copy, prints the fault.
- **Date:** 2026-12-23
- **Enforcement:** CODE
- **Held by:** `receipt_short_of_bar`, `built_by` and `review_door` in `q-system/.q-system/scripts/model_route.py` and `Box` in `q-system/.q-system/scripts/bedrock_review.py`; tested by `q-system/.q-system/tests/test_kimi_box.py`.

### RULE-2026-12-25-SMALL: A change stays small, and a fault is looked for everywhere
- **Origin:** [USER-DIRECTED] (founder, typed, 2026-12-25, 9:16 PM Pacific, verbatim): "bulid this into the instructions for all ticket work for all repos and enforce that in code - this work is top priority ahead of all other work". "This" is the small-change rule. About faults, the same evening: "shouldnt a fix be looked for everywhere so this doesnt happen?"
- **Decision:** a PR stays under 300 changed lines, tests counted; the scripts and the test under "Held by" check it. A bigger ticket lands in parts, one after the other, and each part works alone. Write the parts as `- [ ] Part 1: <outcome; its files; its check>` lines under `**Parts:**` in the ticket's Definition of Ready, never under "Not doing". When a review names a fault, the same fault is looked for everywhere and each place gets an answer. A PR over the limit gets no review, in any round, old or new: it is cut into parts (founder, 2026-12-26: "We cannot have giant reviews anymore, anywhere").
- **Why:** of 308 PRs in one repo from 2026-12-19 to 12-25, 71 of 100 under 150 lines passed their first review, 41 of 100 between 150 and 500, 21 of 100 up to 1500, and 3 of 100 above that. This is a link, not proof, so the rule is also a test.
- **Judged:** per ticket, by all review rounds and hours until it is live. Not per PR.
- **Date:** 2026-12-25
- **Enforcement:** CODE
- **Held by:** `PR_MAX_LINES` in `q-system/.q-system/scripts/change-size.py` and `size_door` in `q-system/.q-system/scripts/pr-review-agent.sh`; the texts by `q-system/.q-system/tests/test_small_change_rule.py`.
- **Revisit:** when the report per ticket shows more rounds or hours than before the rule.

### RULE-2026-12-28-ONEPATH: PRD OS is the only way code and tickets move
- **Origin:** [USER-DIRECTED] (founder, 2026-12-28): go for all steps of the plan of 2026-12-27 except the two for Chief, C6 and D4. About the release from the rule of 2026-12-25 that only Chief tickets run, verbatim: "This work may run now although only Chief tickets were allowed since 12-25. Record that release with these words of mine, for the tickets of this plan only."
- **Decision:** a change merges only when its own order is closed with its receipts, and a ticket is Done only with a receipt. The steps, and what each replaces, are in the sixth amendment of `.prd-os/prds/prd-one-road-2026-12-23.md`. The release covers the tickets of this plan and nothing else. Chief stays parked, and C6 and D4 wait until he resumes it.
- **What runs everywhere:** the review cap job (`cap-ladder.py`) runs in every repository whose changes our reviewer reads, Chief included. [USER-DIRECTED] (founder, 2026-12-28 7:01 PM PT), verbatim: "I want the 4th round rule to be applied everywhere that it was supposed to be - in every repo - you must make sure of that". Correction: this line said that the job stays off outside Chief by his ruling of 2026-12-25. He never said that; a session disabled the job. It was switched on again at 7:04 PM PT on 2026-12-28. The archived engagement stays out (RULE-2026-10-23-B).
- **No waiting:** no step waits for a day, a quiet period or a count of normal changes. Founder, 2026-12-27, verbatim: "nothing needs to wait for anything, you can manufacture all of the tests yourself."
- **A project that has not started costs nothing:** [USER-DIRECTED] (founder, 2026-12-28 about 8:00 PM PT), verbatim: "you dont have to work all the stuck ticket in this session. this is just the speed and cost work. The stuck tickets should be read to work when I start their projects" ("read" means ready). The review cap job covers every repository, but while `.kipi-no-dispatch` is in a project's path or its dispatch copy it only names the capped change as ready. When that file goes, the next run works it with no other step.
- **Date:** 2026-12-28
- **Enforcement:** PARTIAL
- **Held by:** `q-system/.q-system/scripts/spec-merge-gate.py` and `.github/workflows/road.yml`, which only report today.
- **Not yet:** the check is not required on main (step C4), and Done asks for no receipt (steps D1 to D3). ASK-3829.
- **Revisit:** when he resumes Chief.

### RULE-2026-12-28-JUDGE: The road check starts on workflow_run and reports until the switch
- **Origin:** [SYSTEM-INFERRED] Decided by the lead session on 2026-12-28. The founder was not asked and did not rule on it.
- **Decision:** the judge starts on `workflow_run`, after `verify`, and not on `pull_request_target` as the plan said. GitHub's protection that blocks `pull_request_target` on public repositories stays on. The check reports as `kipi/road-report` until step C4. Only then does `kipi/road` become a required check.
- **Why:** GitHub blocks `pull_request_target` on public repositories since 2026-12-02. `workflow_run` also takes its workflow from main, so a PR still cannot change its own judge, and no protection has to be switched off.
- **Date:** 2026-12-28
- **Enforcement:** CODE
- **Held by:** `.github/workflows/road.yml`.
- **Revisit:** at step C4.

### RULE-2026-12-28-LANEEND: Step S6 comes after step C3
- **Origin:** [SYSTEM-INFERRED] Decided by the lead session on 2026-12-28. The founder was not asked and did not rule on it.
- **Decision:** step S6, a lane may end when a script owns the next step, is built after step C3 and not in the first wave. S7 stays after S6. C3 also gives a young PR with a closed order, green tests and an approval its next step, and a lane's own mark does not count as a next step.
- **Why:** today the only yes for a fresh PR comes from a mark that the agent writes itself, because `pr-owner.py` leaves PRs alone for 48 hours. A lane would end with nobody behind it.
- **Date:** 2026-12-28
- **Enforcement:** ADVISORY
- **Advisory because:** it is an order of building, and neither step is built yet. The code that holds it comes with C3 and S6 themselves.
- **Revisit:** when C3 is live.

### RULE-2026-12-28-SONNETTRIAL: Sonnet 5.6 reads normal changes as a trial
- **Origin:** [USER-DIRECTED] (founder, 2026-12-28): his go for all steps of the plan of 2026-12-27, here step S5 (RULE-2026-12-28-ONEPATH).
- **Decision:** when a review falls to the Claude seat, Sonnet 5.6 reads it if the change is normal: one code file, several code files, tests, config or text. Risky kinds, client work, unknown changes and every change that needs two models stay on Opus 5.6. A later round whose diff shows only a part of the change counts as unknown. Builds stay under RULE-2026-11-13-B. It runs for kipi-system alone, the one repo whose misses are counted.
- **Off switch:** a miss is a merged PR that Sonnet read last and that was reverted or was the first red commit on main. Two among its last 30 merges end the trial by script. Without a count from the last three days Opus reads too.
- **Why:** 16 old changes, one read each: Sonnet 5.6 found 11 of 15 known faults for $0.47 a read, Opus 5.6 about 12 for $1.05. That is a hint and no receipt: not blind, and no change of tests, config or text alone was among them.
- **Date:** 2026-12-28
- **Enforcement:** CODE
- **Held by:** `review_trial` in `q-system/.q-system/scripts/model_route.py`, `trial_count` in `q-system/.q-system/scripts/review-outcome-watch.py`, the `trial` row in `q-system/.q-system/model-routing.json`; `q-system/.q-system/tests/test_model_routing.py` (ReviewTrial).
- **Revisit:** when the count ends the trial.
