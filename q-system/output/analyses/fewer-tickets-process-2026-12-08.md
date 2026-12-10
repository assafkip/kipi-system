# Fewer tickets through a better process (ASK-6627)

Date: 2026-12-08. Owner: Sana. Run state (not committed, it holds client text): `~/.local/state/kipi/spillover-review/fewer/`.
Decisions with reasons: `~/.local/state/kipi/spillover-review/STATUS.md`, section "Fewer tickets", F1 onward.

## Summary

- **Most reviewer tickets are about code the PR itself touched.** 78% of reviewer spillover rows that name their
  PR name a file in that PR's diff (194 of 249). Across all 542 Opus-labelled tickets the share is 44.6%.
- **So the biggest change is fix-in-PR (C1).** Send an in-diff nonblocking major back as rework while review
  rounds remain. Ceiling: 7.0 of the 9.0 reviewer tickets a day. Not shipped from this run; captured as
  `sp-5547e18c` (high), in the queue `prd_runner.py spillover needs-dor` drains (owner Sana).
- **The REVIEW.md bar (C3) cut would-file tickets per PR by 32% (Haiku) and 67% (Sonnet) in replay**, with no
  loss of the needed findings on a hand check of 5. Too small a base to change the Opus reviewer's prompt. An Opus
  replay on the 136-PR pool decides it (parked: spend over $50).
- **Haiku and Sonnet cannot replace Opus as the judge.** Known answers: Opus 90.7%, Sonnet 83.3%, Haiku 74.1%
  (bar 90%). Agreement with Opus on closable: Sonnet 72%, Haiku 68% (bar 80%).
- **Fixes:** Sonnet turned 19 of 35 in-file findings into a patch whose new test fails first and passes after (54%); Haiku 10 of 35 (29%). Sonnet costs about $0.46 per verified fix.
- **Existing tickets:** batch-fix the 107 labelled needed in-file tickets, one PR per file (89 PRs), at about $27 in model calls and about 58 verified drafts. Ticket closes come from merged fixes, not from a judge.
- **Spend this run:** $36.15 of the $50 cap (judges $14.23, replay $8.35, matcher $2.23, fix tests $11.34).

## 1. Sources read

Every quote below is from a page that was opened during this run. "Vendor" means the source sells the thing it describes.

| # | Source | Tag | What it adds |
|---|---|---|---|
| 1 | The AI-native SDLC playbook (claude.com, all 713 lines of the text copy) | vendor (Anthropic) | REVIEW.md: "Reserve Important for findings that would break behavior, leak data or breach a policy. Style and naming are nits." "Report at most five nits per review; summarize the rest as a count." "When a review flags a mistake for the second time, the correction goes into `CLAUDE.md`." Scans: "Dismiss with a reason, so the dismissal is recorded and the same finding does not return as new on the next run." "a fix that fits in one PR goes through the review gate, and anything larger becomes an `intent.md`." Metric: "The share of findings that become merged fixes". |
| 2 | Code Review docs, customize page (code.claude.com/docs/en/code-review-customize) | vendor (Anthropic) | "This is how you cut nit volume, stop comments on generated files, or add a rule your team cares about." "Findings that turn out to be wrong: require evidence before a class of finding is posted." |
| 3 | Code Review docs, PR page (code.claude.com/docs/en/code-review-pull-requests) | vendor (Anthropic) | Three severities: "Important: A bug that should be fixed before merging" / "Nit: A minor issue worth fixing" / "Pre-existing: A bug that was in the codebase before this PR". "If the same kind of finding keeps coming back, ask a maintainer to add a rule to REVIEW.md." |
| 4 | How the Claude Code team thinks about verification (claude.dev blog) | vendor (Anthropic) | Candidate rules "must occur in at least two PRs and be identifiable from a diff to be considered a potential rule." "The 'pre-existing' tag means that the reviewer shouldn't hold the author responsible for something that was already a bug." "Rules need cleaning up too." |
| 5 | How Anthropic secures its AI-native SDLC (claude.com) | vendor (Anthropic) | "Once an agent discovers a bug class, the relevant file is updated to prevent it recurring in future code." "requiring the agents to write a proof that their finding is valid". |
| 6 | Claude Tag on-call for CI/CD (claude.com) | vendor (Anthropic) | Fixes arrive "in the form of a PR that the on-call can review, merge, and then deploy". A fixed threshold decides what escalates. |
| 7 | Building verification loops with skills (claude.com) | vendor (Anthropic) | "a deterministic rule no generic linter will catch but a project-specific one will." |
| 8 | Google eng-practices, "How to write code review comments" | independent | "Nit: This is a minor thing." "FYI: I don't expect you to do this in this CL". |
| 9 | Sadowski et al., "Lessons from Building Static Analysis Tools at Google", CACM 2018 (MIT mirror PDF; the CACM page returned 403) | independent | "Produce less than 10% effective false positives." "If the ratio for an analyzer goes above 10%, the Tricorder team disables the analyzer until the author(s) improve it." |
| 10 | Sadowski et al., "Tricorder", ICSE 2015 (UMD PDF) | independent | "we only display results for most analyses on changed lines by default; this keeps analysis results relevant to the code review at hand." |
| 11 | GitHub Dependabot, "Optimizing PR creation" | vendor (GitHub) | "You can use groups to consolidate updates for multiple dependencies into a single pull request." |
| 12 | Renovate, "Noise reduction" | vendor (Mend) | Grouping helps, but "Sometimes you are better off getting a single PR per dependency!" |

The enterprise guide to securing coding agents was opened; it has nothing on finding volume.
Quotes from rows 2 to 7, 11 and 12 came through a page-extraction step and may differ slightly in wording from the live page; rows 1, 3, 9 and 10 are exact text.

What the sources agree on, mapped to kipi:
- One narrow bar for "important", a nit cap, and a separate "pre-existing" bucket that is not the PR's problem.
- Report on changed code (Tricorder, Code Review "pre-existing").
- A finding is closed by a fix in a PR, not by a ticket.
- A class that repeats becomes a rule; a dismissal carries a reason so the class does not return.
- A producer whose findings are mostly ignored gets switched off until fixed (Tricorder's 10%).

## 2. Process changes, ranked by measured effect

### Where tickets come from (open tickets created 2026-11-24 to 2026-12-07, per day)

Counted from the 3,158-ticket population snapshot. Closed tickets are not in it, so these are tickets still
open, a floor on inflow, not the full inflow (the earlier measure was about 37 spillover tickets a day created).

| Producer | Open per day | Birth point |
|---|---|---|
| alert-to-linear | 11.8 | `alert-to-linear.py` |
| spillover, no PR named | 10.1 | `prd_runner.py spillover add` from sessions and workers (`linear-worker.sh:3914`, `findings_writer.py`, `issue_findings.py`) |
| spillover, reviewer nonblocking major | 9.0 | `pr-review-agent.sh:2576` |
| unmarked (founder requests and others) | 8.4 | hand-filed |
| spillover, other PR named | 4.4 | worker and session captures that name a PR |
| chief-bot | 3.5 | chief jobs |
| all others | 5.3 | health checks, lessons, review follow-ups |

### The ranking

Effect is "open tickets per day this change would not have filed", from the producer table above. "Measured"
means a number from this run; "bounded" means an upper limit only.

| Rank | Change | Birth point | State today (grepped on origin/main) | Effect on tickets per day |
|---|---|---|---|---|
| 1 | **C1. Fix-in-PR.** A nonblocking major whose file is in the PR's diff goes back to the author as rework while rounds remain; only the last round files | `pr-review-agent.sh:2542-2587` files every nonblocking major at APPROVE WITH NITS | New. The verdict rule at 1815-1845 has no in-diff test | Measured ceiling: 78% of reviewer rows are in-file (3a), so up to 7.0 of 9.0 a day. Realized = ceiling x fix rate: Sonnet verified 19/35 = 54%, so about 3.8 a day (the Opus author with tools should do better). In the replay, routing at the 54% fix rate leaves 0.44 (Haiku) and 0.16 (Sonnet) tickets per PR to file, against 0.95 and 0.30 today |
| 2 | **C3. REVIEW.md bar in the reviewer prompt** (arm B: narrow "important", pre-existing as minor, style as nit, at most 5 minor/nit, zero findings valid; drop "A bar this high ALWAYS finds something") | `pr-review-agent.sh:1686-1842` | New. Severity anchors exist (1750-1767); no nit cap, no pre-existing bucket | Measured on cheap models: nonblocking majors per PR fell 32% (Haiku 0.95 to 0.65) and 67% (Sonnet 0.30 to 0.10). Applied to 9.0 a day: 2.9 to 6.0 fewer. Recall held on a hand check of 5 needed originals (3c), too few to change the Opus reviewer's prompt. Not shipped; Opus replay parked (P3) |
| 3 | **C2. A leftover small finding becomes a PR, not a ticket** | `prd_runner.py spillover add` from sessions and workers (10.1 a day, no PR named) | Partly built: minors are refused at `prd_runner.py:2924`, so a minor is already never a ticket. Majors with no PR have no fix path | Bounded: 0 of 162 no-PR rows are in a PR diff, so fix-in-PR cannot reach them. Up to 10.1 a day if every one became a PR; at the 54% fix rate about 5.5 a day. Not replayed |
| 4 | **C4. A repeat class becomes a rule or hook** | same as C1 and C2 | Partly built: rules and hooks exist per scar; no step reads spillover classes into them. The reviewer prompt reads no lessons file (grep found none) | Bounded: 39% of open spillover falls in 8 keyword classes (unbounded/cap 12%, silent failure 11%, concurrency 9%, ...). A rule that catches a class at write time removes its future share. Not measured per class |
| 5 | **C5. Dismissals carry a reason and are read back** | `prd_runner.py spillover add` | Partly built: `--void <reason>` exists. Nothing reads void reasons back before filing (grep found no reader) | Measured, small: duplicates are 6 of 542 labelled (1.1%), about 0.3 a day of spillover |
| 6 | **C7. Detector precision floor (Tricorder's 10%)** | `alert-to-linear.py`, chief-bot, health checks | Partly built: alert-to-linear dedups by fingerprint (line 290) and has a budget (213-238) | Measured, small on repeats: 15 of 449 open alert tickets share a fingerprint. The larger gain would be switching off a detector whose tickets are mostly closed unworked; that needs closed-ticket outcome data per detector, not in this snapshot |
| 7 | **C6. One fix PR per file** (Dependabot groups) | any producer | Partly built: per-PR bundle ticket in `spillover-linear-check.py` (`bundle_key`) | No effect on inflow. It acts on the stock (section 5, path B) |

The ranks add up to more than the inflow because C1 to C3 act on the same reviewer rows. Together they reach at
most the 9.0 reviewer rows plus the 10.1 no-PR rows: 19.1 of 52.7 open tickets a day.

## 3. Haiku and Sonnet results

Models pinned: `claude-haiku-5-5`, `claude-sonnet-5-5`. Labels to compare against: the Opus 5 (`claude-opus-5`)
verdicts, prompt v2. All calls billed the plan (`KIPI_FLEET_API_KEYS=0`). Per-call cost is the CLI's
`total_cost_usd`; time is wall clock per call.

### 3a. In-file share (no model)

`bin/infile2.py`, gh and git only. Of the 542 Opus-labelled spillover tickets:

| Rows | A file the finding names is in the source PR's diff |
|---|---|
| All 542 (no PR counts as not in-file) | 242 = 44.6% |
| Rows that name their PR ("PR #N review, nonblocking major", one repo resolved) | 174/202 = 86.1%; with the 25 two-repo rows and 22 others: 194/249 = 78% |
| Rows whose PR was inferred from the source ticket | 48/131 = 36.6% |
| Rows with no PR at all | 0/162 |
| Opus-needed rows only | 153/370 = 41.4% |

**Control:** the matcher needs a hit on a row whose PR file list was read by hand (kipi-system #587:
`fleet-reach-audit.py` is in the PR and in the finding: hit) and a miss on a row that names another repo's file
(round 1 looked PR #487 up in kipi-system and found `lessons-daily.sh` while the finding named a consulting file:
miss, which is how the round-1 repo bug was found). The 0/162 is by construction: those rows name no PR.

Round 1 of this measure (42% on named PRs) looked the PR up in the ledger's repo. pr-review-agent.sh files every
review into the kipi-system ledger (`cd "$SKEL"`, line 2575), so 97 of 249 named-PR rows point at a PR in another
repo. The same defect sits in the Opus labelling run's `prrefs.py`: those 97 rows were judged at the wrong commit
and read cannot-judge 31 and gone 32, against 4 and 20 on the 152 right-repo rows (STATUS F3). Every label count
below reports the right-repo subset next to the total.

### 3b. Can a cheap model judge? (known answers and agreement with Opus)

Same judge prompt (v2), same read-only git tools, same inputs as the Opus run (`bin/judge_cheap.py` swaps only
the model and writes its own log). Strict scoring: cannot-judge counts as a miss.

**Calibration:** the scorer (`bin/score_cheap.py`) re-derives Opus's known-answer score from the verdict log:
49/54 = 90.7%, the number recorded when that run ended (STATUS D24).

| Known answers (n = 54) | Opus 5 | Sonnet 5.5 | Haiku 5.5 |
|---|---|---|---|
| Strict accuracy (stop line 90%) | 49/54 = 90.7% | 45/54 = 83.3% | 40/54 = 74.1% |
| Real defects found real | 46/49 | 44/49 | 38/49 |
| Non-defects found not real | 3/5 | 1/5 | 2/5 |
| Abstained (cannot-judge) | 5 | 9 | 11 |
| Confident wrong answers | 0 | 0 | 3 |
| Agrees with Opus on real/not real | | 48/54 | 45/54 |
| Cost per ticket (mean) | $0.577 | $0.122 | $0.013 |
| Wall per ticket (mean) | about 80 s | 24 s | 44 s |

A caveat on the known-answer bar: 49 of the 54 known answers are real defects, so a judge that always answers
"real" also scores 49/54 = 90.7%. Only the 5 negatives tell a judge from that constant (Opus 3/5, Sonnet 1/5,
Haiku 2/5). The cheap models fail the bar on the positives too, so the result here stands, but the bar itself
needs more negatives (captured as spillover `sp-50e2972a`).

Agreement with Opus on 50 labelled spillover tickets (stratified by Opus's action, so 30 of 50 are closable
against 245 of 542 in the full set; right-repo subset in brackets, n = 37):

| Field | Sonnet 5.5 | Haiku 5.5 |
|---|---|---|
| Closable or not (the field a close needs; line 80%) | 36/50 = 72% (25/37) | 34/50 = 68% (24/37) |
| Action (work, fixed, gone, not-worth, duplicate) | 32/50 (23/37) | 29/50 (22/37) |
| Needed (real and worth a ticket) | 33/50 (23/37) | 33/50 (25/37) |
| When it says closable, Opus agrees | 19/22 | 18/22 |
| Spend for 104 tickets | $12.89 | $1.34 |

Main disagreement for Sonnet: Opus "not-worth", Sonnet "work" (5 of 18). For Haiku: Opus "fixed", Haiku "work" (5 of 21).

**Result:** Haiku and Sonnet both fall short of the plan's bar (90% known answers, 80% agreement). Sonnet is the closer
one and never gave a confident wrong answer on the known set; it abstains instead. So a cheap model does not
replace Opus as the judge, and does not serve as the second judge that would release the 542 Opus labels.

### 3c. Replay of the reviewer prompt, arm A (live) vs arm B (REVIEW.md pattern)

20 PRs drawn across 5 repos from the 136-PR pool (each had at least one reviewer spillover row; 22 rows in
all, 1.1 a PR). Each PR reviewed 4 times: arm A (the live prompt, `pr-review-agent.sh` 1686-1842 from origin/main)
and arm B (same text, the "ALWAYS finds something" line removed, the REVIEW.md bar added), each on Haiku and
Sonnet. Both arms get the same diff and no tools. 80 of 80 parsed (2 unparsed on the first try, retried).

| Per PR, mean (n = 20 paired) | Haiku A | Haiku B | Sonnet A | Sonnet B |
|---|---|---|---|---|
| Findings | 6.2 | 4.8 | 4.1 | 3.1 |
| Majors (incl. blocker) | 1.75 | 1.6 | 0.5 | 0.15 |
| Tickets filed today (nonblocking majors) | 0.95 | 0.65 | 0.30 | 0.10 |
| Tickets after fix-in-PR routing, if every rework lands (majors outside the diff) | 0 | 0 | 0.05 | 0.05 |
| Same, at the measured 54% fix rate (a failed rework files at the last round) | 0.44 | 0.30 | 0.16 | 0.07 |
| Minor and nit | 4.45 | 3.2 | 3.6 | 2.95 |
| Cost, 20 reviews | $0.40 | $0.35 | $3.79 | $3.57 |
| Mean wall per review | 126 s | 103 s | 60 s | 51 s |

Paired spread: nonblocking majors A minus B, Haiku mean 0.30 (sd 0.98), Sonnet 0.20 (sd 0.62). About 75 to 85
PRs give 80% power on that drop; the 136-PR pool is large enough. Findings per PR need only about 10 to 20.

**Recall of the original Opus findings.** The model matcher failed its hand check twice (STATUS F11, F18): on
kipi-system #799 it paired two opposite claims both times. So recall below is matched by hand, on the 7
kipi-system PRs only (client text stays out of this repo).

**Known-answer case:** kipi-system #587, original "gate_note is computed but never printed ... reports as clear".
Haiku A said "a probe that cannot run returns a note the text output never prints, so an unprobed target shows as
green": a hit. Sonnet A has no finding about the note: a miss.

| Of the 5 originals Opus labelled needed | Haiku A | Haiku B | Sonnet A | Sonnet B |
|---|---|---|---|---|
| Found, any severity | 2 | 3 | 1 | 2 |
| Found as a major | 2 | 3 | 0 | 1 |

Arm B found as many or more than arm A on both models, so the F8 bar (B at least 90% of A) holds. But the base is
5 findings, and a text-only cheap replay finds only 1 to 3 of the 5 that the Opus reviewer with tools found.
This is evidence about the prompt text, not about the Opus reviewer. **Decision:** the reviewer prompt in
`pr-review-agent.sh` is not changed from this run. That needs an Opus replay of both arms on the 136-PR pool
(STATUS P3).

### 3d. Fix-in-PR test

Input: the finding text, the named file at origin/main, the source PR's diff (first 40k characters). Output: one
unified diff with a failing-first test and the fix. Verified in a `git archive` export of origin/main (no
worktree): the patch applies, the new test FAILS with only the code part reversed, and the new test plus the
file's owning tests PASS with the whole patch. Cases: Opus-needed, still-open, in-file kipi-system findings whose
owning tests are green on the export.

**Control:** `bin/fixtest_selftest.py`. A patch whose test passes on the old code must not count (got
red_first False); a patch whose test reads a marker the code change adds must count (got red_first True,
green True). Three rounds to get there, all in the self-test fixture (RCA:
`q-system/output/rca/rca-ask6627-fix-verifier-selftest-three-rounds-2026-12-08.md`).

| Set | Model | Verified fixes | Patch applied | Cost total | Mean wall |
|---|---|---|---|---|---|
| 8 hand-picked | Haiku 5.5 | 4/8 | 6/8 | $0.13 | 62 s |
| 8 hand-picked | Sonnet 5.5 | 5/8 | 7/8 | $1.68 | 33 s |
| 27 at scale, prompt v2 (owning tests shown) | Haiku 5.5 | 6/27 | 11/27 | $0.47 | 54 s |
| 27 at scale, prompt v2 | Sonnet 5.5 | 14/27 | 20/27 | $7.08 | 34 s |
| Pooled, 35 cases | Haiku 5.5 | 10/35 = 29% | 17/35 | $0.60 | |
| Pooled, 35 cases | Sonnet 5.5 | 19/35 = 54% | 27/35 | $8.76 | |

The first scale run (prompt v1, code file only) got no diff in 15 of 19 answers: the models asked for the test
file. That measured missing context, not skill, and is not reported as a rate (STATUS F19).

Limits: "verified" means the model's own new test goes red then green and nothing else breaks. It does not prove
the test targets the finding; 2 of the verified patches per model add only a new code file, so their red-first proves little. A hand
audit of 2 Sonnet patches: ASK-3565 is on target (the alert now goes through `notify()`); ASK-3979 is partial (it
logs the missing deny rules but does not supply them). So a verified patch is a draft PR for the reviewer, never
a close on its own.

## 4. How to test at scale on the existing tickets (no live trial)

Founder, 2026-12-07: "I didn't ask for a seven-day trial. You have enough tickets you don't need to do a
seven-day trial. We have 3,000 tickets we can go through." So the test set is history, replayed offline.

**Test set.** The 3,158 open tickets, the 542 with an Opus label, the 55 known answers, and the source PRs of every
ticket that names one. 136 reviewed PRs carry a reviewer spillover row whose PR resolves to exactly one repo
(`fewer/replay_pool.json`); 20 were replayed here.

**Unit and arms.** One PR is one unit. Each change is an arm replayed on the same PRs and the same tickets, so the
comparison is paired. The live process is arm A.

**Metrics, the same instrument every round** (`bin/score_replay.py`, `bin/score_cheap.py`, `bin/fixtest.py`):
1. Tickets that would be filed per PR: nonblocking majors (filed today at `pr-review-agent.sh:2576`), and the same
   after fix-in-PR routing (majors whose file is outside the diff).
2. Recall of the original findings Opus labelled needed, by a matcher that passed a hand check (F8c). A change
   that cuts tickets by losing real findings fails.
3. Share of findings that end as a verified fix: patch applies, new test red on old code, green with the fix,
   owning tests green (`bin/fixtest.py`; self-test NEG and POS both pass).
4. Spillover tickets created per day, read from the population snapshot by producer, before and after each ship.

**Sample size from this run's variance.** The 20-PR replay gave findings-per-PR standard deviations reported in
section 3. A paired difference in tickets per PR of the size seen needs about n = (2.8 x sd_diff / effect)^2 PRs
for 80% power at 5% two-sided. The pool of 136 is the ceiling; the replay scales to all 136 on the arm that
passes, on the model the live reviewer runs.

**Ship bar** (STATUS F8, set before results): recall of needed findings at least 90% of arm A's, tickets per PR
lower, matcher hand check clean. A cheap judge replaces Opus on the stock only at the plan's stop line
(known-answer >= 90% strict, n >= 50; agreement with Opus >= 80%, n >= 50).

**What a replay cannot show.** The live reviewer is Opus with tools that run reproducers; the replay arms are
text-only. A prompt change that passes on Haiku or Sonnet text-only is evidence about the prompt, not proof for
the Opus agentic reviewer. The live engine's cost per review is not logged anywhere this run could find
(the review logs carry findings, not cost), so replaying it is a spend decision parked as P3 in STATUS.

## 5. The existing tickets: plan with counts and cost

Binding: closes go only through `spillover-linear-check.py` (spillover) and the linear-sync close verb of PR #1032
(other tickets, round 2 owed). The plan's stop line stays binding: known-answer >= 90% strict and judge
agreement >= 80%, each with n >= 50, and at least 20 known NOT-real cases judged. Measured: with 49 real of 54 an
always-real judge scores 90.7%, above the 90% floor, so accuracy alone releases nothing true (sp-50e2972a). The
verdict run's own instrument (`analyze.py`, kept in the run's state dir `~/.local/state/kipi/spillover-review/bin`, not in
this repo) refuses a pass below 20 judged negatives: its `analysis.json` reports `stop_line.ka_neg_n` and `ka_neg_min`,
and `pass` is false while `ka_neg_n` < 20. Today `ka_neg_n` is 5. Whoever releases a label-based close reads that field;
this repo holds the rule, the instrument holds the check. Independent negatives are scarce on purpose: the only other
voided not-real rows are the Opus verdicts this run wrote, which cannot grade the judge that wrote them.

| Path | Tickets it reaches | Cost | Status |
|---|---|---|---|
| A. Act on the 542 Opus labels already paid for | 245 closable by label (fixed 112, gone 73, not-worth 54, duplicate 6); 185 of them on rows whose PR repo was read right (STATUS F3); 60 are blocker or high and close only on two-judge agreement | $0 | Blocked by the stop line's agreement half: codex pairs n = 6. Sonnet as the second judge agrees with Opus on closable 36/50 = 72%, below 80%, so it does not release them (section 3b) |
| B. One fix PR per file instead of one ticket per finding | Open spillover: 176 files carry 597 tickets (2 or more each), so 176 fix PRs would answer 597 tickets. Other open: 173 files carry 971 | per fix PR, see C | Grouping only; a ticket closes when its fix merges, with the commit naming every id |
| C. Batch-fix the in-file findings from merged PRs | 107 labelled tickets are needed, still open and in a file their PR touched (tickets by repo: kipi-system 42, chief 25, client repos 40; they sit in 89 distinct files, 9 of which carry 2 or more). Projected on the 1,228 open spillover by the same rate: about 240 | Sonnet about $0.25 a fix attempt, so about $0.46 per verified fix at Sonnet's 54% | Each fix ships as a PR through the review gate; the ticket closes on merge via `--resolution-commit` |
| D. A repeated detector shape becomes one rule plus one bulk close | alert-to-linear already dedups by `fingerprint()` (alert-to-linear.py:290). Using that same function on the 449 open alert tickets: 434 fingerprints, 15 extra tickets in 14 groups. A first count by truncated title said 123; that was the instrument (70-character titles merge different alerts) | $0, deterministic | Bulk close of the 15 as duplicates of the newest in each group, through the PR #1032 close verb after its round 2. Small: the alert producer is not where the repeats are |
| E. Judge the 2,616 tickets with no label using a cheaper model | 2,616 (686 spillover, 1,930 other; 3,158 minus the 542 labelled) | Haiku 2,616 x $0.013 = about $34; Sonnet 2,616 x $0.124 = about $324; Opus 2,616 x $0.577 = about $1,509 | Not run. Haiku 74.1% and Sonnet 83.3% on known answers, both under 90%. Opus is over the $50 cap: parked as P3 in STATUS |

**Picked:** C with B. Batch-fix the 107 labelled, needed, in-file findings, one PR per file (89 files), kipi-system
first (42). Model cost about 107 x $0.25 = $27 for attempts, about 58 verified drafts at 54%. Each draft goes
through the normal reviewer; the ticket closes on merge via `--resolution-commit`, which is a close by evidence,
not by a judge, so the stop line is not needed for it. Runner: `bin/fixtest.py` with the v2 prompt, then a PR per
patch. Next actor: the Sana lane (linear-worker.sh), from the queue `prd_runner.py spillover needs-dor`. D (15
alert duplicates) follows PR #1032's round 2. A and E wait: neither cheap judge passes, and Opus is parked (P3).
