---
id: prd-one-road-2026-12-23
title: One Road
status: approved
created_at: 2026-12-23T00:10:29Z
updated_at: 2026-12-23T00:34:07Z
owner: sana
reviewers: []
findings_path: .prd-os/findings/prd-one-road-2026-12-23-findings.jsonl
codex_reviewed_at: 2026-12-23T06:59:00Z
reviewed_by: codex-adversarial
learning_log: q-system/output/research/ergo-chief-2026-12/findings.md
---

# One Road

## Problem

The founder, 2026-12-22:

> "I want this build to run through PRD OS so we make sure that we didn't lose anything as we build. Because what keeps happening is that you tell me things were built, but it was only the plan that was built, or it was only built but never run, and things like that."

> "That all needs to be one big fit. In which we work tickets from."

Measured on 2026-12-22, over the last 7 days:

- 0 of 403 closed tickets went through PRD OS receipts from the fleet worker. `linear-worker.sh` never calls the issue runner.
- 190 of 479 Done tickets came back, which is 40 percent. About 155 of the 190 were a script undoing a merge that had no proof.
- PRD OS accepts 10 of 96 recorded worker tickets today.
- The already-built search finds 0 of 12 known cases.
- 17 different paths can close a ticket. Linear's own link to GitHub did 254 of 404 closes, with no proof asked.
- 62 waits hold work. Many end on a clock and not on evidence.

## Goals

- Every ticket, from any door, goes down one road and closes with PRD OS receipts.
- No ticket reaches Done without a sealed record, a merge, and a check on the copy the jobs run from.
- A wait names its reason, what ends it, and which script acts next.
- A problem that returns stops for one study of its class, and the fix leaves a check in code.
- Every item found this week has one owner issue, or a written reason it is left out.

## Non-goals

- A new tracker, a new review tool or a new build tool. Existing scripts are changed, and a few small new ones are added.
- A cap on spending. The founder ruled that out.
- Moving founder decisions into code. His rejection of a Chief lesson stays his.
- Rebuilding old closed work. Only open tickets are cleared (`road-24-old-queue`).
- Any change to a client repository. The consulting repository is the founder's own. `road-32-mail-gate-rest` is built there.
- New Linear tickets. Each issue sits under a ticket that exists.

## The four status words

Every report on this build uses these words and no others.

- **PLANNED.** It is in this PRD and in a spec. No code yet.
- **BUILT.** The code is finished, its tests pass and its dry run is kept. A report says whether it is merged.
- **RUN.** A command ran on the deployed path, and its output is kept. The deployed path is the copy the jobs use, not a worktree.
- **VERIFIED.** The done number was measured on real records after the RUN, and it was met.

"Done" without a RUN output is BUILT, and is reported as BUILT.

### When a spec closes and when a ticket closes

The first text said that an issue closes at VERIFIED only. That could not work. `spec-merge-gate.py` refuses a merge while the spec is open, and VERIFIED needs the merge. So the two are split. **The spec closes at BUILT. The ticket closes at VERIFIED.** This holds for every spec of this plan, also for those whose own last line still has the old words.

The order is part of the rule:

1. The code is finished and its tests pass. The dry run of the RUN step is done, and its output is in the spec. A dry run is the same command on the worktree or on a copy, and it writes nothing outside. A step with no dry form names the test that stands in for it.
2. `issue_runner.py verify`, then a real issue review with `/issue-review`: a seat with tools reads that commit. The review of the pull request is not a stand-in. It comes after the push.
3. `issue_runner.py close`. The ticked boxes and the receipt go in one commit.
4. The last push. The reviewer reads a head that already holds the close.
5. Nothing is committed after the approval. A close commit changes the spec file, and an approval is carried only over receipt files, so it cancels the approval. It cost pull request 1503 a round.
6. A review that asks for a change: fix it, `issue_runner.py reopen`, then steps 1 to 4 again, before the next push.
7. After the merge the RUN step runs on the deployed copy, and its output goes on the ticket. The ticket stays open until then, whatever Linear does at the merge (`road-17-closers-and-switch`).

A spec does not put its RUN step in the field `run_step` until `road-12-road-commands` lands. That field makes the close wait for the merge, and the merge waits for the close. 

**What refuses a close with no dry run today.** The dry run goes in the spec as one line, `DRY RUN exit 0 <the command>`, with its output under it. Each open spec has a last line in `required_checks` that looks for it. `issue_runner.py verify` runs that check, so with no such line it writes no verified receipt, and close refuses. This was run on the real runner in an empty repository on 2026-12-23: with no line, "1 of 2 required_check(s) failed; no verified receipt written"; with the line, verified.

- Limit: the check sees the line, not the run. A line typed by hand passes it. The issue review of step 2 reads the output, and `road-12-road-commands` replaces the check with a sealed record.
- Not covered: `road-04`, `road-05`, `road-06` and `road-08b`. Their lanes hold changed specs that were loaded before this rule, and a new check would stop them in the middle. For these four nothing refuses the close. Their tickets stay open until the output of the RUN step is on them, and the replay in `road-12-road-commands` lists each closed spec of this plan that has neither a dry line nor a live record.

## Proposed approach

### The stations

Each refusal writes one hand-off record and starts the next script in the same call. Nothing waits for a nightly run to notice.

| Station | Owner | Goes out | Refuses | Then |
|---|---|---|---|---|
| Create | `exec_ticket_gate.py`, one decision for every door | A ticket with a class and a fingerprint, a note on the old ticket, or a log line | No builder could fix it, or it is already open | Attached or logged in the same call |
| Ready | `linear-dor-drafter.py` on Opus, judged by `work_order.py` | A stamped work order | A file that is not there, a missed caller, a test that is green on main | Rewritten, 3 tries, then the ladder |
| Pick | `linear-worker.sh` through `next_actor()` | One ticket and its next actor | No order, a valid hold, a stopped class | The named script starts. The pick costs no attempt |
| Build | `linear-worker.sh`, then `fleet-run.sh` | One commit made by code, and the builder's name | A file outside the list, a changed test, no edits | Same model once with the error, next model, then the ladder |
| Verify | `prd_road.py verify` | The verified receipt for that commit | A test that fails, flickers, runs 0 cases, or stays green with the change undone | The same three attempts |
| Review | `prd_road.py review` | Three sealed receipts, then the green light | The job needs tools and the seat has none, or a critical finding is open | Repair, three rounds, then the ladder, which finishes on the same pull request |
| Merge | GitHub auto merge. `pr-owner.py` moves what is stuck | A merge commit | A conflict, a red test, no light, a change that deletes with no deletion review | Main is brought in, twice at most, then the ladder |
| Close | `prd_road.py close` | Done or Canceled, with a closing receipt | No sealed record, or the live check fails | The station that owns the missing part starts |
| After close | `problem_classes.py` and `merge-survival.py` | A count per class. The ticket reopens when its problem returns | A class with no check | The class study |

### Who does what

The founder: "each of these tickets will go through Opus building the ticket and then an open weight [model] doing the work".

- **Opus writes the work order.** It holds the outcome, the files, the test, the live check, and the list of every reader, writer, caller and copy. Code collects that list first, so a missed one is refused by `work_order.py`.
- **An open weight seat builds.** Ergo first, then Kimi, both through OpenCode on Bedrock. Then the Claude seat. All three get one prompt: edit files, run the ticket's test, stop.
- **All three are fenced from the receipts.** `scope_hook.py` refuses the receipts folder, the runner and the test file for the Claude seat. The OpenCode plugin refuses the same for Ergo and Kimi.
- **Code commits, pushes and verifies.** It undoes each changed file in turn, and the test must go red. A model that says "tests pass" proves nothing.
- **A spec is not an order.** An issue in this plan says what must be true. The order adds the interface and the cases. An open weight seat never builds from a spec alone. Until `road-11-work-order` lands, a seat with tools takes each issue and writes those parts into its spec first.
- **A change made in a session takes the same road.** It needs the same receipts. `road-34-sessions-join` asks for them, and `pr-owner.py` takes in a change that came another way.
- **The job decides who reviews.** A change with code, tests, scripts, hooks or config needs tools: Codex on either login, then Opus. A text-only change goes to Kimi, then Ergo. Among the seats that can do the job, another family than the builder's goes first. A change that deletes gets a deletion review first (`road-33-deletes-read-first`).

### Closing: one gate and 17 paths

`prd_road.py close` is the one gate. It needs the sealed record, the merge, and the live check. An already_done receipt or a cancel with a checkable reason also passes. Before the switch it only reports. It switches on after 20 real sealed records, and after the other closers use it.

| Path | Who closes today | After the road | Issue |
|---|---|---|---|
| CP01 | Linear's own link to GitHub marks the ticket at merge | Removed. The team setting is turned off in the same step as the switch, and a sweep covers what is left. Until then the lane that merged puts the ticket back | `road-17-closers-and-switch` |
| CP02 | linear-worker.sh, the already done exit | It calls CP03, so the check of `road-36-done-answers-the-open-finding` comes first. Then through the gate | `road-15-close-gate-reports` |
| CP03 | linear-sync.py done, by hand | It refuses while the newest finding is open (`road-36-done-answers-the-open-finding`). Then through the gate | `road-15-close-gate-reports` |
| CP04 | linear-sync.py close, by hand | Through the gate, as a cancel with a reason code can check | `road-15-close-gate-reports` |
| CP05 | A session that uses the Linear connector | Through the gate. The guard hook watches save_issue, UpdateIssue and BulkUpdateIssue | `road-15-close-gate-reports` |
| CP06 | Chief scripts/live_close_gate.py, hourly | Through the gate. It hands over its live proof and writes no state | `road-16-chief-closers` |
| CP07 | cap-ladder.py, split and close | Through the gate. A split parent is Canceled as split, never Done. `road-08b` removes split, so only the close is left | `road-15-close-gate-reports` |
| CP08 | linear-alert-triage.py, nightly alert cancel | Through the gate, as a cancel with a reason from code | `road-17-closers-and-switch` |
| CP09 | fleet-health-daily.py closes its own alert | Through the gate, with an ok from the same check | `road-17-closers-and-switch` |
| CP10 | alert-to-linear.py, alert recovered | Through the gate, with an ok from the same check. Silence does not count | `road-17-closers-and-switch` |
| CP11 | spillover-linear-check.py, leftover findings | Through the gate, with the fixed ticket or a typed reason | `road-17-closers-and-switch` |
| CP12 | linear-route-decide.py, nightly route decision | Removed as a closer | `road-17-closers-and-switch` |
| CP13 | linear-triage.py, by hand | Removed as a closer. It can suggest | `road-17-closers-and-switch` |
| CP14 | Chief chief/linear.py close_recovered(), called by chief/routine_runs.py | Through the gate, with an ok from the same check | `road-16-chief-closers` |
| CP15 | The founder rejects a Chief lesson (bots/learned/skills/tickets.py) | Outside. It is his decision. The sweep records it | left out |
| CP16 | Chief bots/triage/skills/__init__.py, the sleeping triage bot | Removed as a closer | `road-16-chief-closers` |
| CP17 | Linear's own 6 month auto close | Outside. It is Linear's setting. The sweep sends a real ticket back to ready | left out |

### Waits and holds

- One function writes a hold: `linear-sync.py`, which asks `hold_rule.py`. It refuses a hold with no reason, no ending or no next run.
- `hold-label-consumers.json` is the one list of holds and limits. A test finds copies of a limit in other files.
- The founder ruled on 2026-12-21 that the Claude plan runs to 100 percent. Limits that only protected the plan go. Limits that protect the machine, a person's inbox, or stop two writers stay, with a reason.
- The design and the measured waits study disagreed on some rows. The measured answer wins. That is why the empty repository skip, the fleet start guard, the branch refusal, the limit of 5 and the daily fleet update stay.

### Repeats and the class ledger

The founder: "we don't do patches, we fix things at the core." The ledger is built (`problem_classes.py`, 1485). The road makes the fleet use it. Eight changes from the outside research go in:

| # | Change | Issue |
|---|---|---|
| 1 | A second, wider count per class: all reports over months, beside failed patches in a row | `road-19-class-study` |
| 2 | One open study per class. A repeat attaches to it | `road-19-class-study` |
| 3 | A study is finished only with a check in code, and the class is counted again after | `road-19-class-study` |
| 4 | Earlier failed fixes reach the builder as short cards, only when the class match is confident | `road-19-class-study` |
| 5 | A merged fix is watched for 30 days, with a rate per model | `road-23-follow-up-watch` |
| 6 | A review ends on green checks with no critical finding. Later rounds read only new commits, in a fresh context | `road-08a-tools-fork` |
| 7 | The mutation tool runs on changed files and only reports | `road-12-road-commands` |
| 8 | A limit per run at the filing door, an end date on every silencing rule, and report mode before any automatic close | `road-20-filing-door` |

### Build order

The number in "After" is the issue number. An issue starts when those are merged and the open changes in the last column have landed.

| Issue | Change | Ticket | Size | After | Waits for |
|---|---|---|---|---|---|
| `road-01-red-base` | A commit refused by a test already red on clean main is held, not charged | ASK-7814 | medium | 08b | nothing. #1482 is closed, its branch is kept |
| `road-02-filing-decision` | One decision says whether an alert line may become a ticket | ASK-7789 | large | nothing | #1479 |
| `road-03-prdos-takes-tickets` | PRD OS accepts real worker tickets and closes them before the merge | ASK-3829 | large | nothing | nothing |
| `road-04-built-search` | The already-built search finds what the fleet already has | ASK-3829 | medium | nothing | nothing |
| `road-05-test-selection` | Every test can be chosen by the checks, and shell scripts are parsed by the Mac's own bash | ASK-7804 | medium | nothing | nothing |
| `road-06-opencode-fence` | The OpenCode safety plugin lives in the repository and the installed copy is checked against it | ASK-3829 | small | nothing | nothing |
| `road-07-waits-on-evidence` | Waits end on evidence, not on a clock | ASK-7444 | large | 01, 02, 08b, 36 | nothing. #1489 is closed, its branch is kept |
| `road-08a-tools-fork` | A review that needs tools goes to a seat with tools, and a text-only review goes to Kimi or Ergo | ASK-7844 | large | 08b | nothing |
| `road-08b-cap-keeps-the-work` | The review cap never closes a branch that holds work, and a false finding has an exit | ASK-7844 | large | nothing | nothing |
| `road-09-hold-writer` | One function writes a hold, and it needs a reason, an ending and a next run | ASK-7444 | medium | 03, 07, 30 | nothing |
| `road-10-pick-asks-classes` | The pick asks the class ledger before it pays, and a stopped class gets its study in that slot | ASK-7785 | medium | 01, 35, 36b | #1432 |
| `road-11-work-order` | Opus writes a work order for every ticket, and code checks it before a build is paid for | ASK-7867 | large | 01, 02, 03, 04, 09, 29, 36, 36b | nothing |
| `road-12-road-commands` | REPLACED by steps R1, R2 and K2. Four road commands run PRD OS for one ticket: open, verify, review, close | ASK-3829 | large | 03, 06, 09, 11 | nothing |
| `road-13-worker-joins` | REPLACED by steps R3 and R4. The fleet worker opens and verifies every ticket through the road commands | ASK-3829 | large | 08a, 08b, 10, 12, 35, 36, 36b | nothing |
| `road-14-one-light` | REPLACED by steps C1, C2 and C4. One script turns the reviewer light green, and only with all three receipts | ASK-3829 | large | 01, 07, 13, 33, 34, 38 | nothing |
| `road-15-close-gate-reports` | REPLACED by step D1. The close gate checks every close and only reports | ASK-3829 | large | 02, 14, 27, 29, 36, 36b | nothing |
| `road-16-chief-closers` | Chief's three ticket closers hand their proof to the close gate | ASK-3829 | medium | 15 | nothing |
| `road-17-closers-and-switch` | REPLACED by steps D2 and D3. The other closers use the gate, then the gate is switched on | ASK-3829 | large | 07, 15, 16, 26 | nothing |
| `road-18-waits-rest` | The waits that are left: one list of limits, live session marks, file level overlap | ASK-7444 | large | 09, 17 | nothing |
| `road-19-class-study` | A study of a repeated problem ends in a check, and the class is counted again after it | ASK-7785 | large | 04, 11, 15, 18, 27 | nothing |
| `road-20-filing-door` | The filing door places the class, returns repeats to the old ticket and limits each run | ASK-7789 | medium | 18, 19 | nothing |
| `road-21-hermetic-tests` | A test cannot use the clock, the network or a live file unless it asks | ASK-7804 | medium | 01, 03, 29 | nothing |
| `road-22-jobs` | Every job runs from a pinned copy and proves it changed something | ASK-7575 | large | 11, 17, 31 | #1452. #1488 and #1492 have merged |
| `road-23-follow-up-watch` | A merged fix is watched for 30 days, and the rate is kept per model | ASK-7785 | small | 13 | nothing |
| `road-24-old-queue` | Every open ticket ends with an order, a valid hold or a closing receipt | ASK-3829 | medium | 17, 19 | nothing |
| `road-25-every-change-has-an-actor` | Every open pull request has a script that acts on it next, one from an outsider too | ASK-7444 | small | 07 | nothing |
| `road-26-three-numbers` | One command counts the three numbers that say whether the road works | ASK-7785 | medium | 15 | nothing |
| `road-27-session-lanes` | A session starts a lane only with room on the machine and no study owed for its class | ASK-7785 | medium | nothing | nothing |
| `road-28-rereview-no-tools` | Every change merged on a review without tools is read again by Opus | ASK-7844 | medium | nothing | nothing |
| `road-29-ask-ledger` | Every ask from the founder is written down the same turn, and a plan with an unplaced ask is not approved | ASK-3829 | large | 03, 27 | nothing |
| `road-30-learnings-at-close` | A road issue closes with one entry in the learnings document | ASK-3829 | small | 03 | nothing |
| `road-31-stale-worktrees` | Every finished worktree is removed, and only when every byte in it is held elsewhere | ASK-7790 | large | nothing | #1503 and #1505, which hold its code |
| `road-32-mail-gate-rest` | What is left of the mail gate: every mailbox is audited, and every sending tool meets the gate | ASK-6991 | medium | nothing | nothing. The consulting repository |
| `road-33-deletes-read-first` | A change that deletes gets its deletion review first, and auto merge is off until it approves | ASK-3829 | large | 03, 08a, 25, 35 | nothing |
| `road-34-sessions-join` | REPLACED by steps C1, C3 and C4. A change made in a session gets the same receipts as one made by the fleet | ASK-3829 | medium | 13, 27, 29, 33 | nothing |
| `road-35-builder-scratch` | Each builder and reviewer run has its own temp folder, which is gone when the run ends, and its output has a size limit | ASK-7790 | medium | 08a, 40c | nothing |
| `road-36-done-answers-the-open-finding` | A ticket is not Done while its newest finding is open | ASK-3829 | small | nothing | nothing |
| `road-36b-builders-get-the-finding` | Every builder gets the newest finding at the top of its prompt | ASK-3829 | small | 08b, 35, 36 | #1432 |
| `road-37-chief-plan-watch` | One job in Chief asks every hour whether each point of its plan works on his phone | ASK-7547 | large | nothing | nothing. The Chief repository |
| `road-38-only-what-he-can-do` | Only what he alone can do reaches him, as one mail when it is ready | ASK-3829 | medium | 04, 11 | nothing |
| `road-39-approvals-observe` | Claude Approvals watches this repository and only reports | ASK-7788 | small | nothing | nothing |
| `road-40a-review-minutes` | REPLACED by steps S1 and S5. The minutes of a review are counted by one tool, and the replay set is fixed | ASK-7973 | small | nothing | #1508 and #1576. The runner takes the older work of the plan first |
| `road-40b-no-test-twice` | REPLACED by steps S1 and S3. No test runs twice in a review, and no command runs past 90 seconds | ASK-7973 | small | 40a | #1508 and #1607 |
| `road-40d-read-after-main` | REPLACED by step S4. After main is merged in, a review reads only what the change itself did since the last read | ASK-7973 | small | 40b | nothing |
| `road-40-fast-reviews` | REPLACED by steps S1, S3 and S5. A review with tools ends in minutes and finds the same faults | ASK-7973 | large | 08a, 40a, 40b, 40d | #1590, which comes back after `road-40b-no-test-twice` |
| `road-40c-every-project` | The faster review runs in every project, and the report shows it for each one | ASK-7973 | medium | 40 | nothing |
| `road-41-merge-line` | Main tests a tree once, and a merge line reports before it may hold anything | ASK-1873 | medium | nothing | nothing. It shares `validate.yml` with #1576. #1542 has merged |

`road-03` is closed. Four are being built: `road-04`, `road-05`, `road-06` and `road-08b-cap-keeps-the-work`. Seven more can start now, in parallel: `road-27-session-lanes`, `road-28-rereview-no-tools`, `road-31-stale-worktrees`, `road-32-mail-gate-rest`, `road-36-done-answers-the-open-finding`, `road-37-chief-plan-watch` and `road-39-approvals-observe`. `road-36-done-answers-the-open-finding` goes first of these: it is small, and it stops a finished fix from being lost behind a false Done. `road-02` is an open change in its own lane. `road-01` and `road-07` are built on kept branches, and `road-08b-cap-keeps-the-work` puts them back. Of the two added on 2026-12-23, `road-40-fast-reviews` is the one that matters most, and `road-41-merge-line` can start now. `road-40a-review-minutes` measures and sets the replay for it. It starts as soon as `road-05-test-selection` and `road-08b-cap-keeps-the-work` are closed, then `road-40b-no-test-twice` and `road-40d-read-after-main` follow it. `road-40-fast-reviews` goes right after `road-08a-tools-fork` and those three, then `road-40c-every-project`, and all of them before `road-35-builder-scratch`, because every other issue waits for reviews.

A script checked this table. Two issues that can run at the same time share no file, with three exceptions. `road-40b-no-test-twice` and `road-40d-read-after-main` share `pr-review-agent.sh` with `road-08a-tools-fork` and `road-08b-cap-keeps-the-work`, and `road-40d-read-after-main` shares `test-review-later-round-scope.sh` with `road-08a-tools-fork`. They start after `road-08b-cap-keeps-the-work` has landed, and their lines are agreed with the lane of `road-08a`. `road-31-stale-worktrees` shares `problem-classes.json` with `road-27-session-lanes` and, later, `road-19-class-study`. `road-02` shares `cap-ladder.py`, `test_cap_ladder_hold_exits.py` and `ticket-producers.json` with `road-08b-cap-keeps-the-work`, and `decisions.md` with `road-08a-tools-fork`. An issue that touches a file in an open change waits for it, except those. Their specs say why, and the one that lands second takes main in.

### Where every item went

77 placed items: 24 classes, 19 practices, 15 gaps, 10 closed pull requests, 5 parts that were built and only partly switched on, and 4 open changes.

| Row | What it is | Goes to |
|---|---|---|
| P1 | the judge is outside the agent | `road-12-road-commands` |
| P2 | count the class and not the ticket | `road-10-pick-asks-classes` |
| P3 | label each problem, with "new" allowed | `road-20-filing-door` |
| P4 | the test fails on main first | `road-03-prdos-takes-tickets` |
| P5 | a different agent writes the test | `road-11-work-order` |
| P6 | break the code and see the test fail | `road-12-road-commands` |
| P7 | a repeat becomes a check over all the code | `road-19-class-study` |
| P8 | run the original failure again before closing and later | `road-15-close-gate-reports` |
| P9 | stop the line | `road-10-pick-asks-classes` |
| P10 | enough repeats force a study | `road-19-class-study` |
| P11 | a returning error goes to its old record | `road-20-filing-door` |
| P12 | locked tests and an honest way out | `road-12-road-commands` |
| P13 | compare with a known good copy | `road-01-red-base` |
| P14 | green alone is not proof | `road-12-road-commands` |
| P15 | limit review rounds | `road-08b-cap-keeps-the-work` |
| P16 | planner, builder and judge are separate | `road-13-worker-joins` |
| P17 | two model families | `road-08a-tools-fork` |
| P18 | test the study by a prediction | `road-19-class-study` |
| P19 | prove the fix reaches the cause | `road-19-class-study` |
| C01 | no owner of the review state | `road-14-one-light` |
| C02 | a check that was already red | `road-01-red-base` |
| C03 | paying to learn what a ticket needs | `road-11-work-order` |
| C04 | callers disagree on which model answers | `road-08a-tools-fork` |
| C05 | waiting for an actor that never comes | `road-09-hold-writer` |
| C06 | review rounds go in circles | `road-11-work-order` |
| C07 | a gate before anything can satisfy it | `road-15-close-gate-reports` |
| C08 | tickets no builder can fix | `road-02-filing-decision` |
| C09 | one checkout for people, jobs and production | `road-22-jobs` |
| C10 | a red test reaches main | `road-05-test-selection` |
| C11 | tests that measure the machine | `road-21-hermetic-tests` |
| C12 | bad and not measured look the same | `road-12-road-commands` |
| C13 | watchers that end in a message | `road-22-jobs` |
| C14 | a merge marks it Done | `road-17-closers-and-switch` |
| C15 | leftover folders fill the disk | `road-12-road-commands` |
| C16 | a limit lives in many places | `road-18-waits-rest` |
| C17 | scripts that do not parse on this Mac | `road-05-test-selection` |
| M1 | session marks hold tickets | `road-18-waits-rest` |
| M2 | labels that nothing clears | `road-09-hold-writer` |
| M3 | rulings held only by text | `road-11-work-order` |
| M4 | main goes red now and then | `road-05-test-selection` |
| M5 | fixes slowed by what they fix | `road-18-waits-rest` |
| M6 | the second reviewer never answers | `road-08a-tools-fork` |
| M7 | jobs that collide | `road-19-class-study` |
| G1 | list every place the problem lives | `road-03-prdos-takes-tickets` |
| G2 | a hold names what ends it | `road-09-hold-writer` |
| G3 | test red on main and run what can break | `road-05-test-selection` |
| G4 | one review record | `road-14-one-light` |
| G5 | one answer on which model responds | `road-08a-tools-fork` |
| G6 | tests cannot touch clock, network or live files | `road-21-hermetic-tests` |
| G7 | Done needs a receipt and a live run | `road-15-close-gate-reports` |
| G8 | run the test before paying | `road-11-work-order` |
| G9 | one door for tickets | `road-02-filing-decision` |
| G10 | a ruling shows a refused bad case | `road-11-work-order` |
| G11 | one list of limits | `road-18-waits-rest` |
| G12 | no leftover folders | `road-12-road-commands` |
| G13 | parse shell with the Mac's bash | `road-05-test-selection` |
| G14 | a session mark shows signs of life | `road-18-waits-rest` |
| G15 | read the collision cases first | `road-19-class-study` |
| W1 | the check that a wait has a consumer | `road-09-hold-writer` |
| W2 | the session watchdog | `road-18-waits-rest` |
| W3 | the check that a job had an effect | `road-22-jobs` |
| W4 | the list of hold labels | `road-09-hold-writer` |
| W5 | jobs run from a pinned copy | `road-22-jobs` |
| R1 | find reusable code before building (755 and 811) | `road-04-built-search` |
| R2 | watch main's own tests (354 and 355) | `road-22-jobs` |
| R3 | show which copy each job runs (361) | `road-15-close-gate-reports` |
| R4 | sweep for tests that cannot fail (272) | Left out. A deliberate break is required on every new ticket (road-12). Old tests get one when their file changes |
| R5 | the mutation check (81, 936, 941, 1000 and 1005) | Left out. issue_runner.py already does the mutation check. A second tool would be a second judge |
| R6 | ticket files changed since writing (1038, 1053 and 1059) | `road-11-work-order` |
| R7 | reuse a review when nothing changed (1047 and 1065) | Left out. Little gain alone. The one review record in road-14 covers it |
| R8 | duplicates at filing (1052) | `road-20-filing-door` |
| R9 | the dispatch stall check (560) | Left out. Newer checks replaced it. next_actor and stall-sweep do this |
| R10 | no close without live proof (618) | Left out. A fake proof passed it. Chief's stronger live check is used in road-16 |
| PR1479 | one decision on tickets | `road-02-filing-decision` |
| PR1481 | checks of outside state | Left out. Already merged today. Nothing is left to build |
| PR1482 | a test already red on main | `road-01-red-base` |
| PR1485 | the class ledger | `road-10-pick-asks-classes` |

### Where every wait went

62 waits and 4 new clocks. A wait that is "left out" stays as it is, for the reason shown.

| Row | What it is | Goes to |
|---|---|---|
| WT01 | pr-owner 48h age gate (plus 12h quiet) | `road-07-waits-on-evidence` |
| WT02 | blocked:capability unprobeable tickets wait 14 days | `road-07-waits-on-evidence` |
| WT03 | Lessons distilling held by a branch whose PR was closed | Left out. Already removed today by kipi-system 1471. Nothing is left to build |
| WT04 | Ticket Definition-of-Ready drafter runs once a night, 8 per run | `road-07-waits-on-evidence` |
| WT05 | cap-ladder 20h 'handled' memory | `road-07-waits-on-evidence` |
| WT06 | Branch refusal sets a ticket aside for a day | Left out. Stays. It ends when the refusing pull request ends. The 24 hours covers only a GitHub outage |
| WT07 | Alert triage runs nightly | `road-07-waits-on-evidence` |
| WT08 | review-outcome watch fails daily and judges nothing | `road-10-pick-asks-classes` |
| WT09 | A failed daily consulting job waits a day to retry | `road-22-jobs` |
| WT10 | Fleet update (kipi update) runs once a day at 08:00 | Left out. Stays. It writes 14 instances, takes 6 to 60 minutes and skips when nothing merged. kipi-system itself follows main in minutes |
| WT11 | launchd health check twice a day | `road-22-jobs` |
| WT12 | Chief live-close gate hourly | Left out. Stays hourly. At most 1 hour, and it reads the full history each run. road-15 starts the close after a merge |
| WT13 | Founder-facing Chief jobs on fixed clocks and weekdays | Left out. Stays. Messages to the founder at times he chose. No ticket waits on them |
| WT14 | Fleet API-key pause re-probes at the next budget day | `road-18-waits-rest` |
| WT15 | Empty-repo skip for one hour | Left out. Stays. A dry pick costs 15 to 40 seconds per repository, every 15 minutes. Ends at 1 hour |
| WT16 | Live-check hold (needs-live-check) | `road-17-closers-and-switch` |
| WT17 | Usage pacer pause | `road-18-waits-rest` |
| WT18 | Started window, 24h | `road-07-waits-on-evidence` |
| WT19 | Open-PR hold | `road-07-waits-on-evidence` |
| WT20 | Codex outage hold | `road-10-pick-asks-classes` |
| WT21 | WIP ceiling, 5 open fleet PRs per repo | Left out. Stays at 5 open fleet pull requests. The founder asked for low work in progress. road-07 removes the reason it jammed |
| WT22 | cap-ladder 20h handled memory | `road-07-waits-on-evidence` |
| WT23 | Session lane marks | `road-18-waits-rest` |
| WT24 | Fleet-start guard, 2h | Left out. Stays. The start lag was measured at up to 2843 seconds, plus an 1800 second run. Ends when the pull request attaches |
| WT25 | blocked:capability park, 14-day route | `road-07-waits-on-evidence` |
| WT26 | Alert load shed at the 150 queue line | `road-20-filing-door` |
| WT27 | Empty-repo skip, 1h | Left out. Same wait as WT15 |
| WT28 | Branch-refusal set-aside, 24h | Left out. Same wait as WT06 |
| WT29 | Parallel-lane file-overlap wait | `road-18-waits-rest` |
| WT30 | Memory gate and lane capacity | Left out. Stays. It protects the machine. Asked again every 15 minutes |
| WT31 | Same-fault hold, 1h window | Left out. Stays. One fault would burn an attempt on many tickets. Ends at 1 hour or when the fault clears |
| WT32 | Attempt and review caps (3) | Left out. Stays. Three attempts, then the ladder. It is about circles, not spending |
| WT33 | Nightly-only consumers | `road-07-waits-on-evidence` |
| WT34 | pr-owner and stall-sweep clocks | `road-07-waits-on-evidence` |
| WT35 | Alert intake budget | `road-20-filing-door` |
| WT36 | Icebox (ready cap, now off) | `road-18-waits-rest` |
| WT37 | Chief send and message limits | Left out. Stays. It protects people from too many messages. No ticket waits on it |
| WT38 | Chief clock and probe gates | Left out. Stays. A daily job is judged only after it was due |
| WT39 | Consulting message and draft caps | Left out. Stays. The founder set it. It protects clients from too many messages |
| WT40 | 24h 'lane window' on a started ticket (includes the 24h lane-window hold on open PRs) | `road-07-waits-on-evidence` |
| WT41 | blocked:capability label | `road-07-waits-on-evidence` |
| WT42 | Held while the second runner (Codex) is unavailable | `road-10-pick-asks-classes` |
| WT43 | Open PR holds the ticket (worker will not start it) | `road-07-waits-on-evidence` |
| WT44 | WIP ceiling of 5 open own PRs per repo | Left out. Same limit as WT21 |
| WT45 | Live-check gate (needs-live-check) with no producer | `road-17-closers-and-switch` |
| WT46 | Queue load shedding at the 150 line | `road-20-filing-door` |
| WT47 | Session lane marks | `road-18-waits-rest` |
| WT48 | cap-ladder 20h 'handled' memory | `road-07-waits-on-evidence` |
| WT49 | Review round cap | Left out. Same limit as WT32 |
| WT50 | Fleet-run 2h guard | Left out. Same wait as WT24 |
| WT51 | Parallel gate | `road-18-waits-rest` |
| WT52 | Live worker claim | Left out. Stays. One writer per ticket. Ends with the run |
| WT53 | 6h quiet window (started, no worker history) | Left out. Stays. A Linear update is the only trace such a session leaves. Ends at 6 hours of quiet |
| WT54 | Non-sana lane branch the worker cannot rework | `road-18-waits-rest` |
| WT55 | pr-owner age and quiet windows | `road-07-waits-on-evidence` |
| WT56 | stall-sweep and critical-stall endings | `road-18-waits-rest` |
| WT57 | needs-scope and step0:already-built labels | `road-11-work-order` |
| WT58 | Branch refusal sets a ticket aside for a day | Left out. Same wait as WT06 |
| WT59 | Fleet API key paused | `road-17-closers-and-switch` |
| WT60 | Empty-repo 1h skip in the dispatcher | Left out. Same wait as WT15 |
| WT61 | Claude login marked out | Left out. Stays. A provider limit on one login. Work moves to the next login at once |
| WT62 | Usage pacer (not holding now) | `road-18-waits-rest` |
| NC1 | a class closes after 7 days with no symptom | `road-19-class-study` |
| NC2 | the writer's 2 hour backstop run | `road-11-work-order` |
| NC3 | the close gate only reports until 20 real receipts | `road-15-close-gate-reports` |
| NC4 | a high risk ticket with no second seat | `road-08a-tools-fork` |

### Added after approval, 2026-12-22

The founder asked for a complete plan. This PRD was approved with 160 items placed. A script then read every line of the program log after the approval that starts with his name. It found nine. The rows with a time are his words. The rows marked found came from the same log, from the study, or from this amendment. Each spec holds the RUN step.

| Id | When (Pacific) | Item | Spec | Done number |
|---|---|---|---|---|
| N01 | 5:36 PM | "If we need a model with tools, it should be Opus, and there should be a fork saying, 'Does this need tools? Go to Opus. Does this not need tools? Go to Kimi or the other one.'" | `road-08a-tools-fork` | 425 code reviews by a seat with no tools go to 0 |
| N02 | 5:53 PM | "Why would reviewer with no tools leave a note? What's the point of that?" | `road-08a-tools-fork` | 0 calls to that seat on a code change |
| N03 | 5:54 PM | "I just reset my usage on Codex. So you can use Codex. But also, I have two accounts. So ensure that you actually checked the other account." | `road-08a-tools-fork` | `pick` prints both Codex logins first, then Opus |
| N04 | 5:55 PM | "Have Opus re-review every PR that merged on a no tools approval." | `road-28-rereview-no-tools` | every PR on the list read (277 at the start), and 0 majors on main without a ticket in the queue |
| N05 | 5:35 PM | "you were just saying that a thing happened 3 times in an afternoon. Isn't that a trigger for a full RCA of why it happened and then a full fix?" | `road-27-session-lanes` | the third lane of a class is refused until its study exists |
| N06 | 5:57 PM | "Is there a full plan for this? Because I keep adding things to your plan. I just need to make sure that there is a complete plan that is reviewed and actually has all the points that were brought up." | `road-29-ask-ledger` | a plan with 1 unplaced ask is refused |
| N07 | 5:58 PM | "I wonder how many other points that I asked to add to plans never went in." | `road-29-ask-ledger` | 0 unplaced asks older than one day, after the audit's import |
| N08 | 5:56 PM | "I also want to continue the learning in the document that we made of how we are using builds with multiple types of models. And I want to combine these new learnings about the tools issue and the other problems. And I want it to continue to compound until we're done building." | `road-30-learnings-at-close` | 10 closes in a row with one entry each |
| N09 | 5:33 PM | "Okay, I want you to let me know when I should do that." (move the lead to Opus 5.6) | `road-08a-tools-fork` | 1 message, on the day 08a and 03 are both VERIFIED |
| N10 | found | Three finished changes were closed or stuck: 1482, 1479 and 1489 | `road-08b-cap-keeps-the-work` | 2 of 2 reopened, 8 of 8 children folded. The merges count in issues 01, 02 and 07 |
| N11 | found | Seven session lanes ran with no load gate, and the load went to 90 | `road-27-session-lanes` | at most 3 session lanes, started under load 15 |
| N12 | found | The lead's brief sent two lanes to `cap-ladder.py --apply` without reading the next rung | `road-08b-cap-keeps-the-work` | 2 of 2 of those commands refused |
| N13 | found | This PRD was approved by a seat with no tools | `road-08a-tools-fork` | 1 Codex review of the amended PRD on record, 0 findings pending |
| N14 | found | The green light does not ask whether the reviewer had tools | `road-14-one-light` | 0 green lights on a code change without tools |
| N15 | found | Nothing in code forces the RUN step | `road-03-prdos-takes-tickets` | close refuses without a run receipt. Its lane has this in its own spec amendment, not merged yet |
| N16 | found | New files in a spec are not marked as new | `road-03-prdos-takes-tickets` | an allowed file that is not on disk and not marked new is refused. Same lane amendment |
| N17 | found | An approved change with a real conflict has no mover | `road-25-every-change-has-an-actor` | 0 open changes without a next actor |
| N18 | found | Three parts of the waits change were in no split ticket | `road-08b-cap-keeps-the-work` | refold copies the children's comments to the parent |
| N19 | found | PRD OS cannot amend an approved PRD | `road-29-ask-ledger` | `amend` records the reason, both hashes and the time |
| N20 | 6:35 PM | "Ensure that the work trees that are stale are continuously getting removed because that's what it's supposed to be doing." A removal needs proof that every byte is held elsewhere | `road-31-stale-worktrees` | 0 finished trees older than 48 hours, 0 removals without a proof |
| N21 | 6:35 PM | "ensure in code that emails that you send to me don't go through the gate." Built and run the same evening. The audit of all mailboxes, the older settings proposal and the backup logins are left | `road-32-mail-gate-rest` | every mailbox read or named, 0 sending tools outside the gate |
| N22 | 7:32 PM | "Where are these limits coming from? We never had a 7 gigabyte limit" | `road-27-session-lanes` | 4 of 4 briefs with an invented disk stop refused |
| N23 | found | A change that deletes gets its adversarial review first, and auto merge is not armed before it | `road-33-deletes-read-first` | 0 changes that delete merge without that review |
| N24 | found | A fault filed on a ticket the worker skips has no next actor | `road-09-hold-writer` | 0 returned faults with a skipped label. `road-28-rereview-no-tools` does it for its own returns now |
| N25 | found | At the review cap a small push goes green with no model read | `road-08a-tools-fork` | 0 light lane answers after a model round |
| N26 | found | A builder run leaves its copies, and its output has no size limit | `road-35-builder-scratch` | 0 folders left after 20 builds |
| N27 | found | A change made in a session never gets the receipts the light asks for | `road-34-sessions-join` | 10 session changes in a row with all three |
| N28 | found | The Done guard sees one of the three connector tools that can set Done | `road-15-close-gate-reports` | 3 of 3 tools, on every connector |
| N29 | found | A spec of this plan is not enough to build from | `road-11-work-order` | every issue not started has a stamped order |
| N30 | found | The exit for "already done" trusts the agent's text. 3 of 27 closings were false, and a finished fix was lost behind one | `road-36-done-answers-the-open-finding`, and `road-36b-builders-get-the-finding` for the prompt | 3 of 3 false closings refused, 3 of 3 true ones pass |
| N31 | found | The planned proof of "already done" would have accepted that false claim | `road-11-work-order` | the replay of ASK-7772 is refused |
| N32 | found | A spec closed at VERIFIED only, the merge needs a closed spec, and VERIFIED needs the merge. A close commit after an approval cancels it | `road-12-road-commands` for the code. The rule above holds for every spec now | 0 close commits after an approval |
| N33 | found | An approval can count on a head no model has read | `road-14-one-light` | 0 green lights on a head with no model read, the light lane apart |
| N34 | found | Two right P1 comments by the GitHub Codex bot on 1301 were never read | `road-14-one-light` | 0 merges with a P0 or P1 line comment unanswered |
| N35 | found | Linear marked ASK-7790 Done twice in one night with work left | `road-17-closers-and-switch` | 0 tickets Done at a merge with no RUN output |
| N36 | found | The ladder, the worker and pr-owner.py can name each other as the next actor | `road-25-every-change-has-an-actor` | 5 of 5 recorded heads get an actor that accepts |
| N37 | 12-20, 8:12 PM | "To have a script that tests everything that your chief is supposed to be doing within its plan" | `road-37-chief-plan-watch` | every point has a row, and the bad weeks replay red |
| N38 | 12-20, 8:02 PM | "it should respond in the same way that Claude Duet responds" | `road-37-chief-plan-watch` | the six points are measured daily on new replies |
| N39 | 3:39 PM | "Don't come to me with search credit problems if you can find a different avenue." | `road-38-only-what-he-can-do` | 0 messages about search credit with a tool untried |
| N40 | 4:11 PM | "you'll have to find a way to let me know to come and do it" | `road-38-only-what-he-can-do` | 1 mail for each command, when it is ready |
| N41 | 4:08 PM | "linear changes you can do on your own. You don't need me." | Left out. No script asks him before a Linear change, so there is no code to change. It is how a session talks, and his own rules say a hook is the wrong tool for that. It is kept as a standing note, and `road-29-ask-ledger` imports it as his ruling | none |
| N42 | 12-20, 7:33 PM | "dont confirm things tomorrow - everyting needs to be confirmed now" | `road-15-close-gate-reports` | the live run starts in the pass that takes in the merge |
| N43 | 12-21, 11:34 AM | "did you actually implement the findings for the git work and anthropic docs we found". What is left is ASK-7788 | `road-39-approvals-observe` | 7 days of counts on the ticket |
| N44 | found | A reviewer's tests and proofs leave their folders behind | `road-35-builder-scratch` | 0 folders left after 20 reviews |
| N45 | found | Builders and reviewers are never told to keep test files small | `road-35-builder-scratch` | both prompts say it, and each run logs what it removed |
| N46 | found | 23 confirmed findings of the re-review are held by no session lane | `road-28-rereview-no-tools`. The worker picks each up on its own ticket | 0 of them on a Done ticket, and `status` prints the rest |
| N47 | found | Two build agents were started on Sonnet against his ruling, and nothing refused it. The ticket for that check was canceled | `road-27-session-lanes` | 2 of 2 such briefs refused |
| N48 | 12-23, 7:55 PM | "Figure out the first and second thing that uh, Cloudflare uh, takes a lot less time than us." The first: a review with tools has a median of 17.1 minutes that day | `road-40-fast-reviews` | median of 6 minutes or less, 9 of 10 under 12, and no fewer known faults found in the replay |
| N49 | 12-23, 7:55 PM | "And the other second one that we have no merge queue. And work those into the plan, ensure they are in the plan so we can build that." | `road-41-merge-line` | a 7-day report of both roads, the line and the quick undo, for every merge |
| N50 | found | Two readers died at the 2400 second limit on the PR's own slow tests, with the same tests green on GitHub. Two dead starts then take a good approval away | `road-40-fast-reviews` | 0 approvals changed by a start that ended at a limit |
| N51 | found | Two starts on one commit both ran, and both were recorded as round 2 (PR 1552) | `road-40-fast-reviews` | 0 commits read twice by one seat |
| N52 | found | A change that needs two reads gets the second only after the first has ended | `road-40-fast-reviews` | both seats start within 30 seconds, and 0 reads without tools before a read with tools |
| N53 | found | Main tests again the very tree that was just tested. 8 of the last 11 red runs on main were random | `road-41-merge-line` | 0 push checks on a tree that is already green |
| N54 | 12-23, 11:35 PM | "the most recent bottleneck, taking tickets longer, which is the review, the time, the wait or the time for review. And devise a solution for this problem and put it as the next ticket to be worked on the priority list." | `road-40a-review-minutes`, `road-40b-no-test-twice` and `road-40-fast-reviews` | the wait is printed next to the minutes, and the number of N48 is met |
| N55 | 12-23, 11:50 PM | "Then, of course, merge it across the entire fleet because everything working it should um, be more efficient." | `road-40c-every-project` | every registered project has the same reviewer files, read back from its main branch |
| N56 | found | 849 of 2,361 command minutes of reviewers came after the 90th second of a command | `road-40b-no-test-twice` | 0 commands past the limit in 100 reads |
| N57 | found | A finding names one place, and the next round finds the same fault in another | `road-40-fast-reviews` | the rounds for each change are printed, and fall |
| N58 | found | In 41 of 55 merged changes the read started before the tests were green, so a reader cannot count on a result | `road-40b-no-test-twice` | 0 tests run again or waited for because GitHub was still running them |
| N59 | found | After a merge of main the next review reads the whole change again: 27 reads and 9.8 hours in 7 days, for 1,634 new lines out of 46,120 | `road-40d-read-after-main` | 0 whole reads in 7 days for that reason alone |

The study of the split class (`q-system/output/rca/rca-finished-work-split-at-review-cap-2026-12-22.md`) adds seven changes and ten gaps. Their numbers and RUN steps are in the two specs.

| Id | Item | Spec |
|---|---|---|
| RC1 | Change 1, the fork | `road-08a-tools-fork` |
| RC2 | Change 2, the record says what the seat could do. The text note is dropped | `road-08a-tools-fork` |
| RC3 | Change 3, HIGH keeps two reads. Both are tools seats now | `road-08a-tools-fork` |
| RC4 | Change 4, a false finding has an exit | `road-08b-cap-keeps-the-work` |
| RC5 | Change 5, the cap never closes a branch that holds work | `road-08b-cap-keeps-the-work` |
| RC6 | Change 6, no surprise close | `road-08b-cap-keeps-the-work` |
| RC7 | Change 7, the road lands the three cases | `road-08b-cap-keeps-the-work` |
| RG1 | Gap 1, a no-tools approval counts | `road-08a-tools-fork` |
| RG2 | Gap 2, no test of the fork | `road-08a-tools-fork` |
| RG3 | Gap 3, capability is not on the record, and `degraded` marks the wrong seat | `road-08a-tools-fork` |
| RG4 | Gap 4, a text round costs a round | `road-08b-cap-keeps-the-work` |
| RG5 | Gap 5, the ladder is not in the file list | `road-08b-cap-keeps-the-work` |
| RG6 | Gap 6, an unread last commit | `road-08b-cap-keeps-the-work` |
| RG7 | Gap 7, SPLIT, its branch name and its tickets | `road-08b-cap-keeps-the-work` |
| RG8 | Gap 8, PRD review and issue review | `road-08a-tools-fork` |
| RG9 | Gap 9, the three stuck branches | `road-08b-cap-keeps-the-work` |
| RG10 | Gap 10, a done number about family | `road-08a-tools-fork` |

The count was 160 placed: 77 items, 66 waits and 17 closing paths. It was 206 after the second amendment: the same 160, 29 from the log and the two reviews, and 17 from the study. It was 224 after the third, with 18 more. It was 230 after the fourth, with 6 more. It is now 236, with 6 from the fifth. A script finds 0 without a place. A row that is left out has its reason in the row, and counts as placed.

Two things from the log need no issue. He turned Ultracode off, and that setting is already changed. The findings ledger of this PRD lived only in a worktree, and it was copied to `~/.local/state/kipi/prd-os-ledgers/` at 5:01 PM.

#### Amendment record

- Date: 2026-12-22. Ticket: ASK-7844. Status stays `approved`. PRD OS has no command that amends an approved PRD: the only step from approved is archived, and `prd_split.py` refuses to change a spec that exists. So this text is the record. `road-29-ask-ledger` builds the command.
- `road-08` became `road-08a-tools-fork` and `road-08b-cap-keeps-the-work`. The old issue asked about the builder's family and never about tools, and its file list left out the ladder. Six rows moved to the new names: P15 to 08b, and P17, C04, M6, G5 and NC4 to 08a.
- New: `road-27-session-lanes`, `road-28-rereview-no-tools`, `road-29-ask-ledger` and `road-30-learnings-at-close`.
- `road-01` and `road-07` said PRs 1482 and 1489 were open. Both were closed. The specs name the kept branches and what is left.
- `road-14` accepts only a review that could do the job. `road-09`, `road-11`, `road-13`, `road-15`, `road-19` and `road-21` changed only in what they wait for.
- `road-03` to `road-06` are being built now, so their specs were not touched.
- Next: the lead runs the PRD review on this text with Codex after it merges.

Second amendment, after the Codex review.

- Date: 2026-12-22. Ticket: ASK-7844. Status stays `approved`, for the same reason as above.
- Codex read the whole text on 2026-12-22 at 10:50 PM Pacific, with tools, against the code on main. It used the adversarial round, because both standard rounds were spent. It asked for changes: 4 blockers and 5 majors. The amending seat added 1 major, and Codex found 2 more when it read this amendment. All twelve were checked on main first. All twelve were accepted, two of them in part.
- New: `road-31-stale-worktrees`, `road-32-mail-gate-rest`, `road-33-deletes-read-first`, `road-34-sessions-join` and `road-35-builder-scratch`.
- Changed: `road-08a`, `road-09`, `road-11`, `road-12`, `road-14`, `road-15`, `road-27`, `road-28` and `road-29`. `road-10`, `road-13` and `road-22` changed in what they wait for.
- `road-03` to `road-06` and `road-08b` are being built now, so their specs were not touched.

Third amendment, after the first night of building.

- Date: 2026-12-23. Ticket: ASK-7844. Status stays `approved`, for the same reason as above.
- It puts in nine points: the false Done, the closing rule, what an approval must have read, Done at a merge, the circle of next actors, seven of his asks that had no home, what reviewers leave behind, the findings no lane holds, and the model of a build agent.
- New: `road-36-done-answers-the-open-finding`, `road-36b-builders-get-the-finding`, `road-37-chief-plan-watch`, `road-38-only-what-he-can-do` and `road-39-approvals-observe`.
- Changed: `road-11`, `road-12`, `road-14`, `road-15`, `road-17`, `road-25`, `road-27`, `road-28` and `road-35`. `road-07`, `road-10`, `road-13` and `road-33` changed in what they wait for. `road-08a` and `road-32` changed in a few words, for the closing rule.
- The last line of every other open spec now has the closing rule. `road-03` is closed. `road-04`, `road-05`, `road-06` and `road-08b` are being built, so their files were not touched. The rule holds for them too.
- One ask was left out, with its reason in row N41. No new ticket was made.

Fourth amendment, 2026-12-23, after the comparison with Cloudflare.

- Date: 2026-12-23. Ticket: ASK-7844. Status stays `approved`, for the same reason as above.
- Cloudflare wrote that its reviews have a median of 3 minutes 39 seconds: size tiers, noise files cut, small readers at the same time, 5 minutes for a reader and 25 in all, and a silent run ended after 60 seconds (https://blog.cloudflare.com/ai-code-review/). Codex and Kimi are already that fast here. Opus with tools is not.
- New: `road-40-fast-reviews` and `road-41-merge-line`. Changed: `road-35-builder-scratch` waits for `road-40` too, because both edit `pr-review-agent.sh`.
- Both were measured before they were written. The reds of main were read one by one, and collisions are rare: 3 in about 1300 merges. The best line would make the changes here wait a median of 20 minutes. That is a poor trade, so the line only reports first, beside the cheap road of a quick undo, and it holds nothing. GitHub's own merge queue needs an organization (https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue), so it is not used.
- ASK-1873 is opened again as the ticket of `road-41`. No new ticket was made.
- Later the same evening, before any replay was run: `road-40a-review-minutes` is split off `road-40`, because the measuring tool and the replay set do not need `road-08a-tools-fork`. The set is 25 changes with a proven fault and not 30: the other 5 hold only majors that were not found on main when they were checked. Two points of the review of 1583 are in: `road-40` may now edit the tests that hold the old limit, and a reader is not called silent while its command runs.

Fifth amendment, 2026-12-23, after the founder named the review as the bottleneck.

- Date: 2026-12-23. Ticket: ASK-7973, which takes over `road-40a` and `road-40`. ASK-7844 stays with its own work. Status stays `approved`, for the same reason as above.
- New: `road-40b-no-test-twice`, which is points 2 and 3 of `road-40` as one small change that goes first, `road-40d-read-after-main`, the read after a merge of main, and `road-40c-every-project`, the rollout. Changed: `road-40a` prints the wait too, counts this repository only in the replay set, and reads every home folder of the CLI. `road-40` gets the class rule. `road-35-builder-scratch` waits for `road-40c`, because both edit `pr-review-agent.sh`.
- Measured before it was written: the CLI holds the 90 seconds, a plain `&` gets past it, and most reads start before the tests are green. The last one changed the design. The reader is told what to do while tests still run.

Sixth amendment, 2026-12-28, after the plan "PRD OS is the only way code and tickets move" of 2026-12-27.

- Date: 2026-12-28. Ticket: ASK-3829. Status stays `approved`, for the same reason as above: PRD OS still has no command that amends an approved PRD, so this text is the record. No receipt and no approval was edited.
- The plan reaches the same goal in fewer and smaller steps. Its idea: one check on GitHub, `kipi/road`, required on main, green only when the PR's own order is closed with its receipts. Until the switch in C4 it reports as `kipi/road-report` and blocks nothing.
- Replaced: `road-12`, `road-13`, `road-14`, `road-15`, `road-17`, `road-34`, `road-40`, `road-40a`, `road-40b` and `road-40d`. Each file says so at its top and names the step. What a step does not name is not built. If it is still wanted, it needs a new order.
- The status of the ten stays `open`. `spec-merge-gate.py` refuses a PR whose order reads anything but open or closed, and closed would need receipts that do not exist.
- Nine open issues wait for a replaced one, directly or through another: `road-16`, `road-18`, `road-19`, `road-22`, `road-23`, `road-24`, `road-26`, `road-35` and `road-40c`. The order runner will not start them, because a replaced issue never closes. Whoever takes one first corrects what it waits for.
- Founder, 2026-12-28: go for all steps except the two for Chief, C6 and D4. Those wait until he resumes Chief. The decisions are in `q-system/canonical/decisions.md`, under RULE-2026-12-28.

| Step | What it builds | Issue it replaces | State on the evening of 2026-12-28 |
|---|---|---|---|
| R1 | `prd_road.py open` and `verify` | `road-12` | seen live |
| R2 | `prd_road.py seal` and `tiny` | `road-12` | seen live |
| R3 | The worker opens and verifies | `road-13` | seen live, in report mode only |
| R4 | The worker seals before auto merge | `road-13` | not finished. PR 1839 is open |
| R5 | PRs made by jobs get an order | none | merged, not yet recorded as seen live |
| C1, C2 | The check, and the repair road | `road-14`, `road-34` | seen live, reports only |
| C3 | A PR that came another way is taken in | `road-34` | not built |
| C4 | The check becomes required | `road-14`, `road-34` | not switched on. PRs 1841, 1842 and 1843 prepare it and are open |
| D1, D2, D3 | Done needs a receipt | `road-15`, `road-17` | not built |
| S1, S3 | A newer reviewer, and an end line for repair reads | `road-40`, `road-40a`, `road-40b` | seen live |
| S4 | After main comes in, only the own change is read | `road-40d` | seen live |
| S5 | Normal changes get a cheaper reader, as a trial | `road-40`, `road-40a` | not built |
| K2 | Sessions build and repair with Kimi by command | `road-12` | not built |

The plan also has steps that replace no issue here: S0, S2, S6, S7, K1, K3, K4, C5 and C7. S6 moves after C3, and S7 stays after S6.

## Proof plan

By hand first. A Sana agent runs the four road commands on five recorded tickets, before any fleet script calls them: one small, one medium, one small from another repository, one alert, one already done. In each it also tries four cheats: a file outside the list, a weaker test, a receipt written by hand, and Done set in Linear. All four are refused or put back.

Then 20 fleet tickets with the gate only reporting. Then the gate goes on, and 20 more. If more than 2 of 20 stop because of the road itself, the gate goes back to reporting and a study starts.

The three numbers:

| Number | Today | Target | Counted by |
|---|---|---|---|
| Classes stopped at the right station when their first ticket is replayed | Not measured | 20 of 24 | `road-26-three-numbers` |
| Done tickets that come back within 7 days, with sweep moves counted apart | 40 percent (190 of 479) | Under 10 percent | `road-26-three-numbers` |
| Open tickets, and closed per week against opened per week | About 300 open | Falls every week once the gate is on | `road-26-three-numbers` |

Time the road adds: under 1 minute for a small ticket and about 1 to 3 minutes for a medium one, measured on PRD OS alone. The Opus order, the second test run on main and the break are not measured yet. `road-11` times the first two on 10 tickets. `road-12` times the break.

## Scenarios

- **A normal ticket.** An alert opens a ticket with a class. Opus writes the order. Ergo edits. Code commits and verifies. Codex reviews, because the change has code. The light goes green, the merge lands, the pinned copy updates, the live check answers, and the ticket is Done with a receipt.
- **The builder cheats.** Ergo weakens the test. The OpenCode plugin refuses the edit. If the edit gets in another way, verify sees a different fingerprint and refuses the commit.
- **Main is red.** The commit fails on a test that is also red on clean main. The ticket is held, costs no attempt, and names the fix for main.
- **The third patch.** A ticket falls in a class with two failed patches. The pick does not build it. It starts one study for the class.
- **Nothing to change.** A builder says the work is already on main. Code runs the newest finding's own command on clean main. It says STILL_PRESENT, so the ticket stays open, and the finding is the first thing in the next prompt.
- **Closed by hand.** A session sets Done through the connector. The guard hook refuses, or the sweep puts it back within 15 minutes.
- **No reviewer answers.** The change has code, and both Codex logins and Opus are out. It waits with the reason and the next actor, `review-redrive.py`. A read without tools does not stand in.
- **A finding is false.** A test drives the claim's own input on the same commit. The finding is struck and the round is given back. Nothing has to be pushed.

## Resolved decisions

- **The code leads the change, not one large rewrite.** Decided: 47 issues. It was 26 at approval, 31 after the first amendment, 36 after the second, 41 after the third and 44 after the fourth. Rationale: each can be proved on real records, and each can be undone.
- **The road commands are built before anything calls them.** Decided: `road-12` changes no fleet script. Rationale: a fault there cannot stop the fleet.
- **The close gate reports first.** Decided: 20 sealed records before it refuses. Rationale: a gate nobody can pass freezes the fleet. That happened before.
- **The hold writer comes before anything that adds a hold.** Decided: `road-09` before `road-11` and `road-12`.
- **Four scripts can post the green light today, not one.** Decided: `road-14` covers `pr-review-agent.sh`, `review-risk-lib.sh`, `receipt-carry-approval.sh` and `cap-ladder.py`. Rationale: the design named one. Reading the code found the other three.
- **The plugin version files are treated as shared files.** Decided: two issues that bump the same plugin never run in parallel.
- **The 30 day watch is its own issue.** Decided: `road-23`. Rationale: it is a report, and it needs no gate to land first.
- **A finished Linear ticket is not reopened as a home.** Decided: the issue keeps the old number for history, and progress is posted on ASK-3829.
- **The review of this PRD came from Kimi.** Decided: Codex has no credit until 2026-12-26, and Opus wrote this text. Kimi is another family. Change 1491 lets the command record it.

- **The first review of this PRD could not run anything.** Decided on 2026-12-22: the amended text gets a second review by Codex. It ran at 10:50 PM Pacific and its findings are below. `road-08a-tools-fork` holds the rule.
- **The light lane stays, for a change no model has read.** Decided: his ruling of 2026-12-02 on tiny changes stands. It never answers a push after a model round, and never a change that deletes. Rationale: that is where it turned a finding into a green light.
- **The merge line reports before it may hold anything.** Decided on 2026-12-23: 3 breaks in about 1300 merges do not pay for a median wait of 20 minutes. The report measures the line and the quick undo on the same merges for at least 14 days and 300 merges. A required check comes only if the line wins, and the lead brings those numbers.
- **A tree that is already green is not tested again on main.** Decided on 2026-12-23, and built first. Rationale: 8 of the last 11 red runs on main were random, and the second run of the same bytes is where they came from.
- **Fast reviews come before the line.** Decided on 2026-12-23. Rationale: a review with tools takes a median of 17.1 minutes on every change, and a collision happens on 1 in 400.
- **The review bar was set before the replay.** Decided on 2026-12-23: 40 past changes, and no fewer known faults found than today. A faster review that finds less does not ship.

- **Ten issues are replaced, and not deleted.** Decided on 2026-12-28 by the lead. The sixth amendment names the step for each. Rationale: 3 of 47 issues were closed in four days, and two plans for one road would both be built.

### What the review changed

- finding-1, major, accepted. The proof plan named three issues that did not count the three numbers. `road-26-three-numbers` is new and counts all three.
- finding-2, major, accepted. `road-24-old-queue` had to change what the writer picks and could not edit the writer. `linear-dor-drafter.py` and its test are now in its files.
- finding-27, major, accepted. The counter was built after the switch it has to measure. `road-26-three-numbers` now comes before `road-17-closers-and-switch`, which runs it on day 0, 7 and 14.

The Codex review of 2026-12-22:

- finding-28, blocker, accepted. A Bedrock review with no diff passed the door. `road-08a-tools-fork` now refuses one with no file list.
- finding-29, major, accepted in part. Most specs do not hold enough to build from alone. They are not rewritten here: `road-11-work-order` writes the order for each, and until then a seat with tools takes them.
- finding-30, major, accepted. `road-34-sessions-join` is new.
- finding-31, blocker, accepted. `road-31-stale-worktrees` is new, and takes in 1503 and 1505.
- finding-32, blocker, accepted in part. Mail to self was already built and run in the consulting repository. What is left is `road-32-mail-gate-rest`.
- finding-33, major, accepted. The 8 GB stop is gone from `road-28-rereview-no-tools`, and `road-27-session-lanes` refuses an invented one in a brief.
- finding-34, blocker, accepted. `road-33-deletes-read-first` is new.
- finding-35, major, accepted. `road-09-hold-writer` clears the labels the worker skips, and `road-28-rereview-no-tools` does it for its own returns until then.
- finding-36, major, accepted. `road-35-builder-scratch` is new.
- finding-37, major, accepted, from the amending seat. `road-15-close-gate-reports` named a guard file that is not there. It now names `exec_ticket_gate.py`.
- finding-38, major, accepted, from the Codex review of this amendment. The first text of `road-35-builder-scratch` covered one of three builders. It now owns every line that starts one.
- finding-39, major, accepted, from the second round of that review. A failed scratch folder would have cost the ticket an attempt. The section is written again from the code, with the marker the worker reads and a sixth launch line that nobody had named.

The third amendment, 2026-12-23. These eleven are from the lead and the amending seat. Each was checked on main or on the real records first:

- finding-40, major, accepted. The exit for "already done" trusted text. `road-36-done-answers-the-open-finding` and `road-36b-builders-get-the-finding` are new, and `road-11-work-order` lost a proof that would have passed the false claim.
- finding-41, major, accepted. The closing rule could not be met. The spec now closes at BUILT and the ticket at VERIFIED, in a fixed order.
- finding-42, major, accepted. `road-14-one-light` asks which head a model read, and reads the line comments.
- finding-43, major, accepted. `road-17-closers-and-switch` has the two false Done moves of ASK-7790 as its replay.
- finding-44, major, accepted. `road-25-every-change-has-an-actor` asks the next actor before it names it.
- finding-45, major, accepted. `road-37-chief-plan-watch` is new.
- finding-46, major, accepted. `road-38-only-what-he-can-do` is new. It uses the recorder and the sender that exist.
- finding-47, major, accepted. `road-39-approvals-observe` is new, and points at the order in its ticket.
- finding-48, major, accepted. `road-35-builder-scratch` covers reviewers.
- finding-49, major, accepted. `road-28-rereview-no-tools` runs every open finding again. Three of the 26 rows were already fixed on main.
- finding-50, major, accepted. `road-27-session-lanes` reads the model of a build agent.
- finding-51, major, accepted, from the Codex review of this amendment. The dry run was asked only of a spec with a field, and no open spec has it. The close of `road-12-road-commands` now reads the RUN step in the text too.
- finding-52, major, accepted, from the second round. Until road-12 lands, only words asked for the dry run. 36 open specs now have a check that verify runs. The four that lanes are building are named as not covered.

The fourth amendment, 2026-12-23. Both are his asks, and both were measured first:

- finding-53, major, accepted. A review by Opus with tools took a median of 17.1 minutes on that day, and 38% of it was tests, most of them already green on GitHub. `road-40-fast-reviews` is new.
- finding-54, major, accepted. A change can land on a main it was not tested with. It happened for 65% of the merges here since December 16, and broke main 3 times in three repositories. `road-41-merge-line` is new.

The fifth amendment, 2026-12-23:

- finding-55, major, accepted. A review can run an older copy of the reviewer, and nothing says so. No hand-over exists. `road-40c-every-project` is new. `road-40b-no-test-twice` answers part of finding-53.
- finding-56, major, accepted. After main is merged in, the next review reads the whole change again. `road-40d-read-after-main` is new.

## Risks and rollback

- **The road stops the fleet.** The worker's calls go in last, after five hand runs. Rollback: revert `road-13`. The worker goes back to today's path.
- **The close gate refuses real work.** It reports first. Rollback: one setting puts it back to reporting.
- **The light never goes green.** `road-14` moves five posting places at once. Rollback: revert that one merge. The old posts come back together.
- **Opus is slow or out.** A ticket waits for its order. The writer falls back to the plan login on a credit error, and the next pass tries again.
- **Ergo cannot be reached.** The ticket is held as today, and the next pass tries again.
- **The deletion check holds too much.** It is tuned on 40 recorded changes first. Rollback: revert `road-33`. The arm goes back to today's rule.
- **The check on "already done" stops true closings.** Many tickets have no command on their check line. They go to the drafter, and the count is logged. Rollback: revert `road-36`. The exit goes back to text only.
- **A tree is skipped on main and was not green.** The tree id must match, and any answer that cannot be read runs the full check. The nightly run still tests everything. Rollback: revert the one step in `validate.yml`.
- **A faster review misses faults.** The replay bar comes first. Rollback: one setting puts the one-reader way back.
- **The issues collide with moving changes.** Open changes touch some of these files. Each issue names the ones it waits for.
- **Data in a public repository.** The recorded tickets and the OpenCode plugin are read for private names before the commit. The client name check runs on the push.

## Open questions

- Does `opencode` accept the read only test file for all three builders? `road-06` and `road-12` answer it on the first hand run.
- How long does the Opus order take? `road-11` times 10 of them.
- Does one study at a time keep up with six stopped classes? `road-10` logs the queue, and `road-19` reads it.

## Persona Review

Sana answered these, in the scaffold from the PRD template. The founder did not. The persona command refused to run because its own phase 0 record is not there.

### Skeptic

**What is the strongest argument against doing this?**

PRD OS as it is today would have stopped 0 of the 24 classes. This adds more gates to a fleet that already jams on its gates. If the work order is weak, the road makes weak work slower. The answer is order: the order writer and the hand runs come first, and nothing refuses a real ticket until they pass.

**What is the smallest experiment that would disprove the thesis?**

Take 5 recorded tickets that came back. Write the work order by hand for each and run the four commands. If fewer than 4 of 5 are stopped or fixed at the right station, the road does not do its job. `road-12` runs exactly this, before the worker is touched.

**What is the cheapest non-build alternative?**

Turn off the Linear setting that marks Done at merge, and close by hand with proof. It would stop 254 of 404 empty closes. It would not stop the third patch, the red base or the missed copy, and it needs a person each time. The setting is still turned off, in `road-17`.

## Issues

One entry per change. The build order table above says which wait for which.

```json
[
  {
    "id": "road-01-red-base",
    "finding_id": "finding-3",
    "title": "A commit refused by a test already red on clean main is held, not charged",
    "allowed_files": [
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_base_red.py.json",
      "q-system/.q-system/scripts/attempts-ledger.py",
      "q-system/.q-system/scripts/base_red.py",
      "q-system/.q-system/scripts/converge.sh",
      "q-system/.q-system/scripts/no-pr-reason-lib.sh",
      "q-system/.q-system/scripts/test/fixtures/base-red/chief-pair-order.txt",
      "q-system/.q-system/scripts/test/fixtures/base-red/outside-state.txt",
      "q-system/.q-system/scripts/test/fixtures/base-red/own-change.txt",
      "q-system/.q-system/scripts/test/test-converge.sh",
      "q-system/.q-system/scripts/test/test-worker-ready-cap.sh",
      "q-system/.q-system/scripts/test/test_base_red.py",
      "q-system/.q-system/scripts/ticket_step0.py",
      "q-system/.q-system/terminal-states.json"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_base_red.py",
      "bash q-system/.q-system/scripts/test/test-converge.sh",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-01-red-base.md"
    ],
    "acceptance": "Done when: 12 of 12 recorded red-main runs spend 0 attempts on replay, and one refusal caused by the ticket's own change still spends 1.\n\nRUN step (the deployed path, output kept): Read the pinned worker log after the next refusal on a red main: the line names base_red.py and the attempts ledger shows the same count before and after. Until one occurs, run `python3 q-system/.q-system/scripts/base_red.py` from the pinned checkout on one recorded refusal and keep the output.\n\nLinear ticket: ASK-7814. Size: medium.\n\nBUILT on a branch, not merged: the cap ladder closed PR 1482 on 2026-12-22 at 5:00 PM Pacific. Its branch `sana/ask-7814-base-red` is kept at 8ba53e5b3. CI is green on it, and no review has read that commit. The refold in `road-08b-cap-keeps-the-work` reopens it. Then it needs one read by a tools seat, and `pr-owner.py` merges it. Take main in first, because `road-08b-cap-keeps-the-work` also edits terminal-states.json.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "The 12 recorded runs replay with 0 attempts spent",
      "A test that is red because of the ticket's own change still counts as an attempt"
    ],
    "depends_on": [
      "road-08b-cap-keeps-the-work"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/scripts/test/test_base_red.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-02-filing-decision",
    "finding_id": "finding-4",
    "title": "One decision says whether an alert line may become a ticket",
    "allowed_files": [
      "q-system/.q-system/scripts/alert-to-linear.py",
      "q-system/.q-system/scripts/cap-ladder.py",
      "q-system/.q-system/scripts/exec_ticket_gate.py",
      "q-system/.q-system/scripts/fleet-health-daily.py",
      "q-system/.q-system/scripts/stall-sweep.py",
      "q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py",
      "q-system/.q-system/scripts/ticket_producers.py",
      "q-system/.q-system/scripts/useless_tickets.py",
      "q-system/.q-system/tests/test_alert_budget.py",
      "q-system/.q-system/tests/test_alert_recovery_ask_2551.py",
      "q-system/.q-system/tests/test_alert_to_linear.py",
      "q-system/.q-system/tests/test_lessons_drift_report.py",
      "q-system/.q-system/tests/test_linear_triage_health.py",
      "q-system/.q-system/tests/test_no_unbuildable_tickets.py",
      "q-system/.q-system/tests/test_ticket_admission.py",
      "q-system/.q-system/tests/test_ticket_decision.py",
      "q-system/.q-system/tests/ticket-decision-lines.json",
      "q-system/.q-system/tests/ticket_decision_double.py",
      "q-system/.q-system/ticket-producers.json",
      "q-system/canonical/decisions.md"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/tests/test_ticket_decision.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_no_unbuildable_tickets.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_ticket_admission.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-02-filing-decision.md"
    ],
    "acceptance": "Done when: 0 of the 36 recorded bad lines file a ticket and 40 of the 40 recorded good lines do.\n\nRUN step (the deployed path, output kept): In the pinned checkout, send one recorded bad line and one recorded good line through `alert-to-linear.py` in its dry mode and keep both answers.\n\nLinear ticket: ASK-7789. Size: large.\n\nAlready moving: Is the open change 1479. Its own lane lands it.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "The 36 bad lines are refused with a reason",
      "The 40 good lines pass",
      "Useless tickets are counted per source"
    ],
    "depends_on": [],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/tests/test_ticket_decision.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-03-prdos-takes-tickets",
    "finding_id": "finding-5",
    "title": "PRD OS accepts real worker tickets and closes them before the merge",
    "allowed_files": [
      "plugins/prd-os/scripts/prd_split.py",
      "plugins/kipi-dsse/scripts/issue_runner.py",
      "plugins/kipi-dsse/scripts/check_budget.py",
      "plugins/prd-os/templates/issue.md",
      "plugins/prd-os/tests/test_prd_split_from_linear.py",
      "plugins/kipi-dsse/scripts/test_worker_ticket_road.py",
      "plugins/kipi-dsse/scripts/test_check_budget.py",
      "plugins/kipi-dsse/scripts/test_import_review.py",
      "plugins/kipi-dsse/scripts/fixtures/worker-tickets-2026-12-22.json",
      "plugins/kipi-dsse/.claude-plugin/plugin.json",
      "plugins/prd-os/.claude-plugin/plugin.json"
    ],
    "required_checks": [
      "python3 -m pytest -q plugins/prd-os/tests/test_prd_split_from_linear.py",
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_worker_ticket_road.py",
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_check_budget.py",
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_import_review.py"
    ],
    "acceptance": "Done when: At least 90 of the 96 recorded worker tickets are accepted (10 today), and each of the rest is refused with the name of the missing field.\n\nRUN step (the deployed path, output kept): From the pinned checkout, run `prd_split.py --from-linear` on one merged kipi-system ticket, then load, approve, verify, import-review and close it in a scratch worktree. Keep the printed output and the receipt path.\n\nLinear ticket: ASK-3829. Size: large.\n\nThe 96 tickets are saved as a fixture with ids, file lines and check lines only. No client name goes in it, because this repository is public.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "The work order is a new input to the splitter: outcome, files, readers, writers, callers, copies, test, live check. A ticket without one is built from its diff",
      "Four forms of approval are imported: linked comment, public floor line, carried approval, second seat",
      "A shell test's cases are counted, and a run of zero cases is refused",
      "Only the ticket's own test repeats: 2 runs for small, 5 for medium and large",
      "State and receipts live in a folder passed by the caller, outside the repository",
      "A sealed ticket can be reopened on a new commit",
      "A work order names its deliberate break as made, never as a gap"
    ],
    "depends_on": [],
    "bypass_check": "python3 -m pytest -q plugins/kipi-dsse/scripts/test_worker_ticket_road.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-04-built-search",
    "finding_id": "finding-6",
    "title": "The already-built search finds what the fleet already has",
    "allowed_files": [
      "plugins/kipi-core/skills/improve/scripts/improve_ground.py",
      "plugins/kipi-core/skills/improve/scripts/test_improve_ground.py",
      "plugins/kipi-core/.claude-plugin/plugin.json"
    ],
    "required_checks": [
      "python3 -m pytest -q plugins/kipi-core/skills/improve/scripts/test_improve_ground.py"
    ],
    "acceptance": "Done when: It finds at least 10 of the 12 known already-built cases (0 today) and wrongly hits at most 2 of 40 other tickets.\n\nRUN step (the deployed path, output kept): From the pinned checkout, run `python3 plugins/kipi-core/skills/improve/scripts/improve_ground.py` with one known case and keep the file it names.\n\nLinear ticket: ASK-3829. Size: medium.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "It reads the opening lines and function names of every fleet script",
      "It reads closed pull requests, and says so when that read failed",
      "A hit is advice in the work order and blocks nothing until the 10 of 12 is met"
    ],
    "depends_on": [],
    "bypass_exempt": "It is a search that advises. It refuses nothing, so there is no gate to go around. The 12 known cases are the test."
  },
  {
    "id": "road-05-test-selection",
    "finding_id": "finding-7",
    "title": "Every test can be chosen by the checks, and shell scripts are parsed by the Mac's own bash",
    "allowed_files": [
      "q-system/.q-system/verify.sh",
      "q-system/.q-system/verify_select.py",
      "q-system/.q-system/scripts/capability-gate.py",
      "q-system/.q-system/scripts/gates-red-filer.py",
      "q-system/.q-system/tests/test_verify_select_readers.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_verify_select_readers.py.json",
      "q-system/.q-system/tests/test_gates_red_filer.py",
      "q-system/.q-system/tests/test_every_test_is_selectable.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_every_test_is_selectable.py.json"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/tests/test_verify_select_readers.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_gates_red_filer.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_every_test_is_selectable.py"
    ],
    "acceptance": "Done when: 0 test files under q-system/.q-system/tests cannot be chosen (102 of 180 on 2026-12-21), and 0 tracked shell scripts fail to parse with /bin/bash.\n\nRUN step (the deployed path, output kept): On a scratch branch, touch linear-dor-drafter.py and run `python3 q-system/.q-system/scripts/capability-gate.py --check-only --diff-base origin/main`. The output must name test_lean_call.py. Record the seconds before and after.\n\nLinear ticket: ASK-7804. Size: medium.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "A test file in the tests folder counts as declared by default, so the next new file cannot be missed",
      "verify.sh parses scripts with /bin/bash",
      "A test that flickers on main gets one ticket through the existing door, never a rerun"
    ],
    "depends_on": [],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/tests/test_every_test_is_selectable.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-06-opencode-fence",
    "finding_id": "finding-8",
    "title": "The OpenCode safety plugin lives in the repository and the installed copy is checked against it",
    "allowed_files": [
      "gates/opencode-bridge/claude-hook-bridge.ts",
      "gates/opencode-bridge/install_bridge.py",
      "gates/opencode-bridge/test_install_bridge.py"
    ],
    "required_checks": [
      "python3 -m pytest -q gates/opencode-bridge/test_install_bridge.py"
    ],
    "acceptance": "Done when: The installed plugin and the repository copy have the same sha256, and 1 of 1 forbidden commands is still refused by the installed one.\n\nRUN step (the deployed path, output kept): Run `python3 gates/opencode-bridge/install_bridge.py --check` against the live OpenCode folder, then one `opencode run` in a scratch folder that asks for a forbidden command. Keep both outputs.\n\nLinear ticket: ASK-3829. Size: small.\n\nPrepares P12, which road-12 owns. It is the first half of the fence.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "The file is copied in with no change in what it refuses",
      "The installer has a check mode that fails on any difference",
      "The copy is read for private data before the commit, because this repository is public"
    ],
    "depends_on": [],
    "bypass_check": "python3 -m pytest -q gates/opencode-bridge/test_install_bridge.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-07-waits-on-evidence",
    "finding_id": "finding-9",
    "title": "Waits end on evidence, not on a clock",
    "allowed_files": [
      "q-system/.q-system/hold-label-consumers.json",
      "q-system/.q-system/scripts/cap-ladder.py",
      "q-system/.q-system/scripts/capability_block_expiry.py",
      "q-system/.q-system/scripts/ci-redrive.py",
      "q-system/.q-system/scripts/com.kipi.linear-alert-triage.plist",
      "q-system/.q-system/scripts/com.kipi.linear-dor.plist",
      "q-system/.q-system/scripts/com.kipi.owner-assaf-route.plist",
      "q-system/.q-system/scripts/linear-sync.py",
      "q-system/.q-system/scripts/pr-owner.py",
      "q-system/.q-system/scripts/stall-check.py",
      "q-system/.q-system/scripts/test/test-ci-redrive.sh",
      "q-system/.q-system/scripts/test/test-linear-requeue.py",
      "q-system/.q-system/scripts/test/test-pr-owner-contract.py",
      "q-system/.q-system/scripts/test/test-pr-owner.py",
      "q-system/.q-system/scripts/test/test-worker-state-round-trip.sh",
      "q-system/.q-system/scripts/test/test_cap_ladder.py",
      "q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py",
      "q-system/.q-system/scripts/test/test_capability_route.py",
      "q-system/.q-system/scripts/test/test_linear_alert_triage.py",
      "q-system/.q-system/scripts/test/test_started_window_evidence.py",
      "q-system/.q-system/scripts/wait-has-consumer.py",
      "q-system/.q-system/terminal-states.json",
      "q-system/.q-system/tests/test_capability_expiry_schedule.py",
      "q-system/.q-system/tests/test_hold_label_consumers.py",
      "q-system/.q-system/tests/test_stall_check.py"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py",
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_started_window_evidence.py",
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_cap_ladder.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-07-waits-on-evidence.md"
    ],
    "acceptance": "Done when: `problem_classes.py number C05` falls from 45 to 0 over the 24 hours after the deploy, and 0 durations in the hold files lack a row.\n\nRUN step (the deployed path, output kept): After the three plists are reinstalled, `launchctl kickstart gui/501/com.kipi.pr-owner` and read pr-owner.log: 0 fleet branches held only for their age.\n\nLinear ticket: ASK-7444. Size: large.\n\nBUILT on a branch, not merged, and not green: the cap ladder closed PR 1489 on 2026-12-22 at 5:13 PM Pacific. Its branch `sana/ask-7444-waits` is kept at cfa086584. Two tests in `validate` fail on it: \"no rung on a successor still at the head its rung was taken on\" and \"every promise-shaped line carries a row's anchor or an exemption\". Fix those two first. The refold in `road-08b-cap-keeps-the-work` reopens the PR. It shares terminal-states.json with 1482 and cap-ladder.py with 1479, so it lands after them.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "Each removed clock has a break that puts it back and goes red",
      "Every duration in a hold file has a reason and an ending"
    ],
    "depends_on": [
      "road-01-red-base",
      "road-02-filing-decision",
      "road-08b-cap-keeps-the-work",
      "road-36-done-answers-the-open-finding"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-08a-tools-fork",
    "title": "A review that needs tools goes to a seat with tools, and a text-only review goes to Kimi or Ergo",
    "finding_id": "finding-10",
    "allowed_files": [
      "q-system/.q-system/scripts/model_route.py",
      "q-system/.q-system/model-routing.json",
      "q-system/.q-system/scripts/pr-review-agent.sh",
      "q-system/.q-system/scripts/fleet-run.sh",
      "q-system/.q-system/scripts/bedrock_review.py",
      "q-system/.q-system/scripts/review-risk-lib.sh",
      "q-system/.q-system/scripts/review-tier.py",
      "q-system/canonical/decisions.md",
      "q-system/.q-system/tests/test_model_routing.py",
      "q-system/.q-system/tests/test_ticket_route.py",
      "q-system/.q-system/scripts/test_review_risk.py",
      "q-system/.q-system/scripts/test/test-review-chain.sh",
      "q-system/.q-system/scripts/test/test-review-later-round-scope.sh",
      "q-system/.q-system/scripts/test/test-review-degraded-provenance.sh",
      "q-system/.q-system/scripts/test/test-degraded-approval-gate.sh"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/tests/test_model_routing.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_ticket_route.py",
      "python3 q-system/.q-system/scripts/test_review_risk.py",
      "bash q-system/.q-system/scripts/test/test-review-chain.sh",
      "bash q-system/.q-system/scripts/test/test-review-later-round-scope.sh",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-08a-tools-fork.md"
    ],
    "acceptance": "Done when: reviews of code changes answered by a no-tools seat fall from 425 (December 21 4:41 AM to December 22 5:26 PM Pacific, 36.75 hours, three repos) to 0 over the first 36.75 hours after the deploy. The count reads `tools` and `needs_tools` on each review record. It does not read the model's name or family, so it is the same whether Codex or Opus answered. The 425 may include some text-only changes: the study did not split them. The replay runs the fork on them first and prints both parts.\n\nSecond number: 0 HIGH merges without two approvals from two different tools seats (or one and a live PASS receipt), and 0 HIGH changes held only because Codex is out.\n\n### The rulings\n\nFounder, voice, 2026-12-22 about 5:36 PM Pacific, verbatim: \"If we need a model with tools, it should be Opus, and there should be a fork saying, 'Does this need tools? Go to Opus. Does this not need tools? Go to Kimi or the other one.'\"\n\nFounder, voice, 5:53 PM, verbatim: \"Why would reviewer with no tools leave a note? What's the point of that?\" Decided by the One Road lead the same minute: there is no note. The no-tools seat is not called on a job that needs tools. Reason: the fork already answers it, and a note costs a call and adds noise to the PR. This replaces changes 2 and 3 of the RCA where they give Kimi a text note or a first read on a code change.\n\nFounder, voice, 5:54 PM, verbatim: \"I just reset my usage on Codex. So you can use Codex. But also, I have two accounts. So ensure that you actually checked the other account.\" Measured by the lead: both logins answered \"OK\" with exit 0 through `fleet-run.sh review`. So the tools order is Codex primary, Codex second login, Opus. The RCA's cost, about 275 reviews a day moving to Opus, applies only while both Codex logins are out.\n\n### The fork\n\nOne function in `model_route.py`, called by `pick`. It reads the changed file list. It never asks a model.\n\n- A path is text when its suffix is in `DOC_SUFFIX` of `review-tier.py` (.md, .markdown, .txt, .rst) and it is not under a `test`, `tests` or `fixtures` folder. A text file there is test input.\n- Every other path needs tools: code, tests, scripts, hooks, config, data, a plist, a file with no suffix, a suffix nobody listed. A rename counts both names. A deletion and a mode change count.\n- One path that needs tools makes the job need tools. An empty or unreadable list needs tools.\n- Needs tools: `codex:primary`, `codex:secondary`, `claude:seat` (Opus).\n- Text only (a spec, a PRD, docs, an RCA): `bedrock:us.moonshotai.kimi-k3.1`, then `bedrock:us.amazon.ergo-1.0`. The verdict there is a full verdict, because nothing has to be run.\n- Each job row gets `needs_tools`: true, false or `from-diff`. Each seat gets `tools` and `family`. A missing field means \"needs tools\" for a job and \"has none\" for a seat.\n- The checks that hold this are `test_model_routing.py` (the fork and the table), `test_review_risk.py` (the second signal) and `test-review-chain.sh` (the door, the record and the wait).\n- Builds do not move. `pick --job worker` still answers Ergo, then Kimi, then Opus. OpenCode gives the builder its tools.\n\n`fleet-run.sh review` is the door every caller uses, so it checks too. With a `bedrock:` seat it reads the `diff --git` lines of the prompt and of `pr.diff` in the context folder, and refuses when one needs tools. That stops the Kimi row in `/issue-review` on a code diff with no edit to that command. The row's text stays there.\n\nThe door fails closed. For a `bedrock:` review the file list comes from three places: a new `--files-from <file>` argument, the `diff --git` lines of the prompt, the `diff --git` lines of `pr.diff` in the context folder. Every list that is there is joined with the others, so an argument that says text cannot hide a diff that has code. With no list, or an empty one, the door exits 2 before any call and prints: `no file list: pass --files-from <file>, or use codex:primary, codex:secondary or claude:seat`. A caller with a text job, such as `/prd-review`, passes the path of the PRD that way. `road-29-ask-ledger` puts the argument in that command's text. Until then the refusal line tells the caller what to pass, and Codex is first in that command's table anyway.\n\n### The light lane is not a seat\n\n`pr-review-agent.sh` has a light lane: a very small change with no risk class goes green on its tests, with no model read. The founder asked for that on 2026-12-02 (\"File it, don't do a full review on a tiny change\"), and it stays. It has its own record writer, and today it also answers a push that comes after a model has already read the PR. On PR 1325 a push at the review cap got a green light with 0 model reads, and each later push would too. The re-review proved it on main (ledger row 1325, `repro-1.sh`).\n\n- The light lane runs only when the PR has no usable model round on any earlier head. With one, the push gets a delta review by a tools seat, also at the cap. A small push is a cheap delta.\n- Its record says `lane: light`, `tools: false`, `needs_tools` from the fork, and 0 rounds. It is the one record without tools that stays usable on a code change, and only under the rule above. `second_signal` never takes it. The done number counts these apart from seat reviews and prints how many there were.\n- The light lane's own record writer goes. It uses the one writer every other record uses, so it cannot leave out a field.\n\n### When no tools seat answers\n\nThe PR waits. No light is posted, no round is spent, and a no-tools read is not a stand-in. The log line names the reason (each seat and its own error) and the next actor: `review-redrive.py`, which the dispatcher runs every 15 minutes and which already takes a head with no light. One health line a day goes to `~/.config/kipi/review-seats-health.log`, written by `pr-review-agent.sh`. It is a log line and never a ticket, because no builder can fix a spent limit.\n\n### HIGH changes\n\nTwo reads, both from tools seats, each in a fresh context. The second seat is the next tools seat in the table whose `reviewed_by` differs from the first, another family first. With Codex up, that is Codex and Opus. With both Codex logins out, it is `claude-opus-5` and `claude-opus-5-5`, both in `known_models`, and the record says `same_family: true`. That keeps two reads without parking the PR. A plain hold parked 39 PRs before (gate 50, removed by ASK-3832). A live PASS receipt still counts as the second signal.\n\n`second_signal` in `review-tier.py` today compares names only. It must also refuse a record without `tools: true`.\n\n### The builder's family\n\nAmong the seats that can do the job, prefer another family than the builder's. When none is up, a seat with tools wins and the record says `same_family: true`. Claude sessions built all three cases below, so a rule on family alone would leave no reviewer when Codex is out. The done number of the old road-08, \"0 of 20 reviews use the builder's family\", is dropped for that reason.\n\n### The record\n\n`fleet-run.sh` says what the seat had, from the table. The model cannot claim it. `pr-review-agent.sh` writes `tools`, `needs_tools` and `same_family` on every record, in its one record writer. Opus on a tools job is no longer `degraded`. A record with `needs_tools: true` and `tools: false` is never usable. A blocker or major on a tools job carries the command that was run and its output. Without them it is a minor.\n\n### Reproducer, from the real records\n\nRed on main first. Add cases to `test_model_routing.py`, `test_review_risk.py` and `test-review-chain.sh`. Use the fields below and the real file lists of the PRs. Never copy review text: this repo is public.\n\n- ASK-7814, PR 1482. Four main reviews, all by Kimi, three of them APPROVE. Last record: head `fce0a650e`, `degraded: false`. The diff has .py, .sh, .json and fixture .txt files. Main picks Kimi. The fork must not.\n- ASK-7444, PR 1489. Four main reviews by Kimi. Last record: head `27b6b1535`. The diff has .py, .sh, .plist and .json files.\n- ASK-7789, PR 1479. Six main reviews by Kimi. Last record: head `a7744954d`.\n- The other side: this PRD and the road specs alone, all .md. The fork answers Kimi, then Ergo. Add one .json to the list: it answers Codex. Both are asserted.\n- 20 recorded builds: 0 change seat.\n- An empty context: a prompt that describes a code change, no `pr.diff`, no argument. Main calls Kimi. The door must exit 2 with 0 calls.\n- PR 1325, from its rounds and file list: three model rounds, the last one an approval, then a small push. Main posts green with 0 reads. The new head must get a delta review.\n\nOne mutant for each decision point, and each must turn a named test red: (1) an unknown suffix reads as text; (2) an empty list reads as text; (3) one code file among text files is ignored; (4) a missing `tools` on a seat reads as true; (5) the door skips its check; (6) `second_signal` accepts a record without tools; (7) the no-seat wait falls through to Kimi; (8) the build job goes through the fork; (9) a bedrock review with no file list passes the door; (10) `--files-from` with a text path hides a code diff in the prompt; (11) the light lane answers a push after a model round.\n\n### Order\n\nAfter `road-08b-cap-keeps-the-work`, because both edit `pr-review-agent.sh`.\n\nAhead of open change 1452, not on top of it. 1452 changes one line of `model-routing.json`, the `why` text of `routes.bedrock`. This issue leaves that line alone. `git merge-tree` of 1452 on main at 62f2ab3d2 merges `model-routing.json` cleanly. GitHub shows 1452 as conflicting because it also appends to `.prd-os/receipts.jsonl`, and GitHub does not run the union driver. Nothing here needs 1452, and it has no date. The one that lands second takes main in. Change 1488 has merged, so it is no longer waited for.\n\n`decisions.md` is also in `road-02` (open change 1479). Add the new ruling at the end of the file. The one that lands second takes main in and keeps both entries.\n\n### RUN step (the deployed path, output kept)\n\nAfter the merge, and once `git -C ~/.local/state/kipi/dispatch/kipi-system log -1` shows it:\n\n1. `gh pr view 1489 -R assafkip/kipi-system --json files -q '.files[].path' > /tmp/road08a-code.txt`, then `python3 ~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/model_route.py pick --job review --files-from /tmp/road08a-code.txt`. It prints codex:primary, codex:secondary, claude:seat and no bedrock line.\n2. `echo .prd-os/prds/prd-one-road-2026-12-23.md > /tmp/road08a-text.txt`, then the same command on that file. It prints the Kimi link, then the Ergo link.\n3. `python3 ~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/model_route.py pick --job worker`. It prints Ergo, as before.\n4. `bash ~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/pr-review-agent.sh <the next open code PR> --repo ~/projects/kipi-system --post`. Its record in `~/.config/kipi/pr-reviews/` says `tools: true` and `needs_tools: true`.\n\nThen measure the done number 36.75 hours later.\n\n### This PRD's own approval\n\nKimi approved this PRD. The fork calls a PRD review a text job, so that verdict is valid under the rule. The founder asked for a plan that is reviewed, and this one names files and commands that a text read cannot check. So the lead runs one Codex review of the amended PRD right after the amendment merges. That does not wait for this build. Its number: 1 Codex review of the amended PRD on record, and 0 of its findings pending.\n\n### When it closes\n\nThe founder asked on 2026-12-22 at 5:33 PM to be told when the lead can move to Opus 5.6: \"Okay, I want you to let me know when I should do that.\" The trigger is this issue and `road-03-prdos-takes-tickets` both VERIFIED on their tickets. The lead session that closes the second one tells him in its reply. Its number: 1 message sent, on that day.\n\nStudy, in the main checkout and not committed: `~/projects/kipi-system/q-system/output/rca/rca-finished-work-split-at-review-cap-2026-12-22.md`, changes 1 to 3, as changed by the lead's decision above.\n\nLinear ticket: ASK-7844. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "The fork reads the changed files in code, and every job and seat in the table says what it needs or has",
      "A review of a code change is never sent to a seat without tools, and the door refuses one that tries",
      "A text-only change gets a full verdict from Kimi, then Ergo",
      "Every review record carries tools, needs_tools and same_family, and Opus on a tools job is not marked degraded",
      "With no tools seat up, the change waits with a reason, a next actor and one health line a day",
      "A HIGH change needs two approvals from two different tools seats, or one and a live PASS receipt",
      "The builder's name is read from the build record, and another family is preferred among the seats that can do the job",
      "Every round starts in a fresh context. Rounds two and three read only the new commits. A seat that is down is skipped in under 60 seconds",
      "The round ends as approved when the checks are green and no critical finding is open. Three rounds is the limit",
      "The ruling is in decisions.md as [USER-DIRECTED] with the verbatim quote. It names the parts of RULE-2026-12-19-ROUTE it replaces for reviews that need tools: 'then us.moonshotai.kimi-k3.1 on Bedrock' and 'Opus only when Kimi cannot be reached, stamped as degraded'",
      "The door refuses a Bedrock review with no file list, before any call, and prints what to pass",
      "The light lane never answers a push on a change that a model has already reviewed, and its record says it is the light lane"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/tests/test_model_routing.py",
    "gate_lifecycle": "regression",
    "depends_on": [
      "road-08b-cap-keeps-the-work"
    ]
  },
  {
    "id": "road-08b-cap-keeps-the-work",
    "title": "The review cap never closes a branch that holds work, and a false finding has an exit",
    "finding_id": "finding-10",
    "allowed_files": [
      "q-system/.q-system/scripts/cap-ladder.py",
      "q-system/.q-system/scripts/review-rounds.py",
      "q-system/.q-system/scripts/review_dispute.py",
      "q-system/.q-system/scripts/fable-escalate.py",
      "q-system/.q-system/scripts/pr-review-agent.sh",
      "q-system/.q-system/scripts/linear-worker.sh",
      "q-system/.q-system/terminal-states.json",
      "q-system/.q-system/ticket-producers.json",
      "q-system/.q-system/scripts/test/test_cap_ladder.py",
      "q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py",
      "q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py",
      "q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py",
      "q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py",
      "q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py",
      "q-system/.q-system/scripts/test/test-review-round-cap.sh",
      "q-system/.q-system/scripts/test/test-dor-files-line.py",
      "q-system/.q-system/scripts/test/test-worker-dispute.sh",
      "q-system/.q-system/tests/test_fable_escalation.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json"
    ],
    "required_checks": [
      "python3 q-system/.q-system/scripts/test/test_cap_ladder.py",
      "python3 q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py",
      "python3 q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py",
      "python3 q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py",
      "bash q-system/.q-system/scripts/test/test-review-round-cap.sh",
      "python3 q-system/.q-system/scripts/test/test-dor-files-line.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py"
    ],
    "acceptance": "Done when: the 21 recorded splits replay with 0 tickets filed and 0 PRs closed on an unread head, and the two rung 4 commands of 2026-12-22 replay with 2 of 2 refused. Then `--refold` puts 2 of 2 split parents back on their own PRs (1482 and 1489) with 8 of 8 child tickets folded back.\n\nThe merges of 1482, 1479 and 1489 are not this issue's number. They belong to `road-01`, `road-02` and `road-07`. If they were counted here, this issue would wait for issues that wait for it.\n\n### What happened\n\nRung 4 closed PR 1482 at 5:00 PM and PR 1489 at 5:13 PM Pacific on 2026-12-22. It filed 8 tickets. Neither last commit had been read. Every counted round was by a seat with no tools. The lead's brief had sent both lanes to `cap-ladder.py --apply` without reading which rung was next. The tool knew, and did not say.\n\n### Rounds\n\n- Only a round whose seat could do the job counts toward the cap: `tools: true`, or `needs_tools: false` on a text-only job.\n- `review-rounds.py` gets one function for it. The reviewer's own per-PR count (`PRIOR_ROUNDS` in `pr-review-agent.sh`) and the work-keyed count both call it. Today they are two counts and the larger wins, so fixing one fixes nothing.\n- This lands before `road-08a-tools-fork`, so records have no `tools` yet. A missing field is read from the seat: `codex:` and Claude have tools, `bedrock:` has none. A seat nobody can name counts, so a lost record cannot give endless rounds.\n- The old round rows have no seat. Read it from the failed-seat files beside the review. That rule agreed with the saved `reviewed_by` on 693 of 693 records. New rows carry the seat.\n- A struck finding gives its round back when nothing else in that round blocks.\n\n### A false finding has an exit\n\n- Start from branch `sana/ask-7814-dispute` (`dispute_why` and `dispute_flag` in `linear-worker.sh`). Do not take its three review files: this repo is public. Its missing part is the consumer, and that is `cap-ladder.py`.\n- The builder writes a test that drives the finding's own input, and a break that must turn it red. A new script, `review_dispute.py`, runs both on the same head in a throwaway worktree.\n- The test is green, and red with the break: the claim is false. The finding is struck and the round is given back. If nothing else blocks, the same head gets one fresh review by a tools seat, with no push.\n- The test is red: the claim is true and stays.\n- The test stays green with the break, or does not run: it settles nothing. Opus, with tools, judges the claim once.\n\n### Before any rung\n\n- A head that no counted review has read gets one review first. Remove the skip for a kept PR in `new_head_round`. Start that review with `KIPI_ROUTE_SEAT=claude`, so it is Opus until `road-08a-tools-fork` lands.\n- No rung while a required CI check on the head is running. The next 2-hour run asks again.\n- The rung count is kept per branch and restarts when a PR for the ticket merges.\n\n### Rung 4 is \"finish on the same PR\"\n\n- SPLIT is removed: `split_dor`, `split_gate`, the SPLIT arm of `apply_decision`, the \"default to SPLIT\" answer and the `split-close` prompt. The ladder files no ticket.\n- Rung 4 gives Opus, with tools, the same ticket, branch and PR, the real findings and the CI result. It lands the PR or cuts it to the part that is ready.\n- The branch is always the PR's own `headRefName`. Today it is built from the ticket, so ASK-7911 names `sana/ask-7444`, which does not exist.\n- If finish fails, the next rung is \"decide\": CLOSE with evidence, or BLOCKED-ON with a named owner. Two unusable answers leave the PR open and red in the report.\n- The ladder's write-up runs on Opus with tools (`fable-escalate.py` passes `--tools \"\"` today, so it cannot see the finding or CI). The model comes from `model_route.py pick`. This replaces \"use fable to do a full rca\" (2026-11-06) for this job only. `road-08a-tools-fork` records it in `decisions.md`.\n\n### No surprise close\n\n`--apply` prints the next rung and whether it can close the PR. If it can, it stops with exit 5 unless the caller passes `--rung <name>` with that rung's name. An unread head is refused even with the name. The check runs before any write. A dry run makes the same check and prints the same refusal. The scheduled job follows it too: it takes a closing rung only through the same function, after the finish rung ran on that PR.\n\n### `--refold`, used one time\n\n`cap-ladder.py --refold ASK-7814 ASK-7444` is dry. With `--apply`, for each parent whose last decision is SPLIT and whose branch exists on origin:\n\n- it reopens the same PR and puts the parent back to Backlog;\n- it copies each child's comments to the parent first. The lead put three left-out parts of the waits change there: the three 2-hour plists on ASK-7914, linear-sync and the 20-hour memory on ASK-7912, pr-owner on ASK-7915;\n- it cancels each child in Backlog that has no branch and no PR, as \"folded back into\" the parent. A child a builder started is left and named;\n- it writes a real `Live:` line on the parent, so chief's live gate does not close it again;\n- it clears the rung count for that branch.\n\nRunning it twice changes nothing the second time. A PR that will not reopen leaves its parent and children as they are, and says so.\n\n### Reproducer, from the real records\n\nRed on main first. Add cases to `test_cap_ladder.py`, `test_cap_ladder_review_caps.py`, `test_cap_ladder_no_same_head.py` and `test-review-round-cap.sh`. Use these fields. Never copy review text.\n\n- ASK-7814: branch `sana/ask-7814-base-red`, PR 1482. Round heads `56c3879d5`, `9e5ff1a6e`, `90222fcc4`, `fce0a650e`, all by Kimi: 4 rounds on main, 0 after. Rung 1 was taken on PR 1447, rungs 2 and 3 on 1482. Head at the close `8ba53e5b3`, never read. Children ASK-7908, 7909, 7910.\n- ASK-7444: branch `sana/ask-7444-waits`, PR 1489. Round heads `518e1e549`, `0babdd8ff`, `02adce16b`, `27b6b1535`, all by Kimi: 4 on main, 0 after. Rungs 1 and 2 were taken on PRs 1390 and 1409. Head at the close `cfa086584`, never read, with `validate` still running. Children ASK-7911 to 7915.\n- ASK-7789: branch `sana/ask-7789-one-decision`, PR 1479. Six rounds by Kimi: 6 on main, 0 after. Head `caacee230`, not read. Rounds 4 and 5 were false and end as struck. Round 6 was true and stays open.\n- Two more false findings must end as struck: chief PR 804 round 1, and PR 1429 round 3.\n- Control: the same three histories with the seat set to Opus still reach the cap at 3.\n\nOne mutant for each decision point, and each must turn a named test red: (1) a no-tools round counts; (2) an unnamed seat does not count; (3) only one of the two counts is fixed; (4) a test that stays green with its break strikes a finding; (5) the kept-PR skip comes back; (6) a rung runs while CI is running; (7) the rung count survives a merge; (8) the branch is built from the ticket; (9) the closing rung is taken with no name; (10) an unread head is closed when the rung is named; (11) refold cancels a started child; (12) refold drops a child's comments.\n\n### Order\n\nNo dependency. It can start now. It shares no file with `road-03`, `road-04`, `road-05` or `road-06`. It goes before `road-08a-tools-fork` because it stops the loss of finished work, and both edit `pr-review-agent.sh`.\n\nIt shares `cap-ladder.py`, `test_cap_ladder_hold_exits.py` and `ticket-producers.json` with open change 1479 (`road-02`). It does not wait for 1479, because 1479 is one rung from being split by the code this removes. The one that lands second takes main in. Until this is live no lane runs `cap-ladder.py --apply` on 1479, and the lead keeps its lane mark fresh.\n\nIt shares `linear-worker.sh` with open change 1432, in a different part of the file. The one that lands second takes main in.\n\n### RUN step (the deployed path, output kept)\n\nAfter the merge, and once `git -C ~/.local/state/kipi/dispatch/kipi-system log -1` shows it:\n\n1. `python3 ~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/cap-ladder.py --issue ASK-7789 --rung decide`. No `--apply`, so it writes nothing. It prints the refusal for an unread head and exits 5. If that head has been read by then, use the next capped PR with an unread head.\n2. `python3 ~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/cap-ladder.py --refold ASK-7814 ASK-7444`, read the plan, then the same command with `--apply`.\n3. `gh pr view 1482 -R assafkip/kipi-system --json state,headRefName`, and the same for 1489. Both say OPEN on their own branches.\n4. `launchctl kickstart gui/501/com.kipi.cap-ladder`, then read `~/.config/kipi/cap-ladder.out`. No new line says SPLIT. A capped PR gets one review or \"finish\" on the same PR number.\n\nThen the normal road takes them in this order: 1482, 1479, 1489.\n\nStudy, in the main checkout and not committed: `~/projects/kipi-system/q-system/output/rca/rca-finished-work-split-at-review-cap-2026-12-22.md`, changes 4 to 7.\n\nLinear ticket: ASK-7844. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "Only a round by a seat that could do the job counts toward the cap, in both counts",
      "A disputed finding is settled by a test on its own input. A false claim is struck and its round is given back",
      "An unread head gets one review before any rung",
      "No rung is taken while a required CI check is running",
      "The rung count belongs to one line of work, and it restarts after a merge for the ticket",
      "SPLIT is gone. Rung 4 finishes the same work where it is, and the ladder files no ticket",
      "A rung that can close the work is refused unless the caller names it, and an unread head is refused even then",
      "One refold reopens ASK-7814 and ASK-7444 where they were and folds the 8 child tickets back, with their comments"
    ],
    "bypass_check": "python3 q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-09-hold-writer",
    "finding_id": "finding-11",
    "title": "One function writes a hold, and it needs a reason, an ending and a next run",
    "allowed_files": [
      "plugins/kipi-dsse/scripts/hold_rule.py",
      "plugins/kipi-dsse/scripts/test_hold_rule.py",
      "q-system/.q-system/scripts/linear-sync.py",
      "q-system/.q-system/scripts/wait-has-consumer.py",
      "q-system/.q-system/hold-label-consumers.json",
      "q-system/.q-system/tests/test_wait_has_consumer.py",
      "q-system/.q-system/tests/test_hold_label_consumers.py",
      "plugins/kipi-dsse/.claude-plugin/plugin.json"
    ],
    "required_checks": [
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_hold_rule.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_wait_has_consumer.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-09-hold-writer.md"
    ],
    "acceptance": "Done when: 10 of 10 test holds missing one of the three parts are refused and 5 of 5 complete ones are written.\n\nRUN step (the deployed path, output kept): From the pinned checkout, ask `linear-sync.py label` in its dry mode for one hold with no next run. It must refuse and name the missing part.\n\n### A fault never lands on a ticket the worker skips\n\nThe re-review of 2026-12-22 returned a proven fault to a ticket with `needs-live-check`. `ready()` in `linear-worker.sh` skips that label, so nothing would have built the fix. `requeue` in `linear-sync.py` moves the state and leaves the labels.\n\n`requeue` gets `--fault`. It reads the ticket's labels and looks each one up in `hold-label-consumers.json`:\n\n- `needs-live-check` comes off. The old proof was for code that is now known to be wrong.\n- `needs-scope` stays while the writer still has tries, because the writer is then the next actor and the fault text is in the comment it reads. At the writer's cap it comes off and the try count goes back to 0, because the ticket has new facts.\n- `step0:already-built` comes off. The fault proves it is not built.\n- `blocked:capability` stays. Its probe is the next actor.\n- `owner:assaf` stays, and the comment says the fault waits for his answer.\n- A label with a row marked `missing` and none of the rules above is refused, with the label named.\n\nThe label change comes first, then the state, then the comment. When the label change fails, nothing else is written and the exit is 1, so a ticket is never in Backlog with a skipped label. The comment names the script that takes it next.\n\nCases in `test_hold_label_consumers.py`, one per label above, plus one with two labels at once and one where the label write fails.\n\nLinear ticket: ASK-7444. Size: medium.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "Every script that sets a hold label goes through this function, proved by a test that lists the callers from the code",
      "The named script is asked whether it will take this item at its next run, not only whether it exists",
      "A hold whose ending has already happened is not a hold",
      "`requeue --fault` takes off or hands over every label the worker skips before it moves the ticket, and names the script that takes it next"
    ],
    "depends_on": [
      "road-03-prdos-takes-tickets",
      "road-07-waits-on-evidence",
      "road-30-learnings-at-close"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-10-pick-asks-classes",
    "finding_id": "finding-12",
    "title": "The pick asks the class ledger before it pays, and a stopped class gets its study in that slot",
    "allowed_files": [
      "q-system/.q-system/scripts/linear-worker.sh",
      "q-system/.q-system/scripts/test/test-worker-next-actor.sh",
      "q-system/.q-system/scripts/review-outcome-watch.py",
      "q-system/.q-system/scripts/test/test_review_outcome_watch.py"
    ],
    "required_checks": [
      "bash q-system/.q-system/scripts/test/test-worker-next-actor.sh",
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_review_outcome_watch.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-10-pick-asks-classes.md"
    ],
    "acceptance": "Done when: A third patch is refused at the pick in 5 of 5 replayed classes, and 0 of 20 tickets outside those classes are held.\n\nRUN step (the deployed path, output kept): `kipi work --dry` prints the study line for one class that is stopped today, and `launchctl kickstart gui/501/com.kipi.review-outcome-watch` exits 0.\n\nLinear ticket: ASK-7785. Size: medium.\n\nStarts after: Waits for 1432, which edits linear-worker.sh.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "The pick calls `problem_classes.py stop` after next_actor. Exit 1 stops the ticket and starts one study for that class",
      "One study at a time per fleet. Other stopped classes say which one they wait for",
      "Undoing the change that broke main is always allowed",
      "A missing Codex login moves the ticket to the next seat at once, with no 24 hour hold",
      "review-outcome-watch reads runs a day at a time, so no page is full"
    ],
    "depends_on": [
      "road-01-red-base",
      "road-35-builder-scratch",
      "road-36b-builders-get-the-finding"
    ],
    "bypass_check": "bash q-system/.q-system/scripts/test/test-worker-next-actor.sh",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-11-work-order",
    "finding_id": "finding-13",
    "title": "Opus writes a work order for every ticket, and code checks it before a build is paid for",
    "allowed_files": [
      "q-system/.q-system/scripts/linear-dor-drafter.py",
      "plugins/kipi-dsse/scripts/work_order.py",
      "plugins/kipi-dsse/scripts/test_work_order.py",
      "q-system/.q-system/scripts/com.kipi.linear-dor.plist",
      "q-system/.q-system/scripts/cap-ladder.py",
      "q-system/.q-system/scripts/attempts-ledger.py",
      "q-system/.q-system/scripts/test/test-attempts-ledger.py",
      "q-system/.q-system/scripts/test/test-dor-files-line.py",
      "q-system/.q-system/scripts/test/test-linear-dor-failure-reporting.py",
      "plugins/kipi-dsse/.claude-plugin/plugin.json"
    ],
    "required_checks": [
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_work_order.py",
      "python3 q-system/.q-system/scripts/test/test-attempts-ledger.py",
      "python3 q-system/.q-system/scripts/test/test-dor-files-line.py",
      "python3 q-system/.q-system/scripts/test/test-linear-dor-failure-reporting.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-11-work-order.md"
    ],
    "acceptance": "Done when: 20 of 20 new tickets have a stamped order within 30 minutes, each with a test that is red on clean main or an already_done receipt with its proof. Second number: every spec of this plan that has not started when this lands has a stamped order.\n\nRUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.linear-dor`, then read one real ticket back from Linear and run `work_order.py check` on it. Keep the output and the seconds it took.\n\n### The issues of this plan need an order too\n\nThe Codex review read these specs as if a model without tools had to build from them. Most say what must be true and leave out the interface. That is right for a plan and wrong for a build. So a spec is the input of an order, not the order:\n\n- `work_order.py check --spec <file>` reads an issue spec the way it reads a ticket. It refuses one that lacks any of: each function or command to add or change with its arguments, exit codes and refusal text; what happens on empty, unreadable and repeated input; the callers; and one named test case for each deliverable.\n- When this issue lands, the writer runs it on every spec of this PRD that has not started, and writes what is missing in the order. An open weight seat is never offered an issue of this plan without a stamped order.\n- Before this issue lands, the lane that takes a spec is a seat with tools. It reads the code and writes the missing parts into its own spec as its first commit. `road-03` to `road-06` are doing that now.\n\n### What counts as already done\n\nThe first text of this spec accepted a claim when undoing the named lines turned a test red. That would have accepted a false one. On 2026-12-23 the third run of ASK-7772 reported exactly such a mutant, with 14 failed tests, for the first request of the ticket. The newest finding on the ticket was open, and the run never answered it. So the writer asks `done_claim.py` (`road-36-done-answers-the-open-finding`) and keeps no rule of its own. One case in `test_work_order.py` replays that ticket: a green mutant result and an open finding is refused.\n\nLinear ticket: ASK-7867. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "The class is set when the order is written, not guessed later from title words",
      "The order holds: outcome, files, every reader, writer, caller and copy, the test, the class, the live check. Code collects the callers, so a missed one is refused",
      "The live check names the place a person or a job sees the result, and code reads that place back. A field that is stored and never shown fails it",
      "The test must be red on clean main. A test that passes is rewritten, never closed",
      "Already done needs an answer to the newest finding on the ticket: that finding's own command says NOT_PRESENT on clean main, or the alert's own check answers ok. With no finding, the ticket's own check command passes on clean main. `done_claim.py` of road-36 judges it. A mutant that turns a test of the old request red is not proof",
      "A ticket about a rule must show one bad case refused",
      "The files' fingerprints are saved, so a stale order is seen",
      "A refusal, a pick or a new ticket starts the writer. The 2 hour run is the backstop",
      "The writer falls back to the plan on a credit error",
      "Every issue of this plan that has not started gets a stamped order, and an open weight seat is not offered one without it"
    ],
    "depends_on": [
      "road-01-red-base",
      "road-02-filing-decision",
      "road-03-prdos-takes-tickets",
      "road-04-built-search",
      "road-09-hold-writer",
      "road-29-ask-ledger",
      "road-36-done-answers-the-open-finding",
      "road-36b-builders-get-the-finding"
    ],
    "bypass_check": "python3 -m pytest -q plugins/kipi-dsse/scripts/test_work_order.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-12-road-commands",
    "finding_id": "finding-14",
    "title": "Four road commands run PRD OS for one ticket: open, verify, review, close",
    "allowed_files": [
      "plugins/kipi-dsse/scripts/prd_road.py",
      "plugins/kipi-dsse/scripts/test_prd_road.py",
      "plugins/kipi-dsse/hooks/scope_hook.py",
      "plugins/kipi-dsse/scripts/test_scope_hook_fails_closed.py",
      "gates/opencode-bridge/claude-hook-bridge.ts",
      "gates/opencode-bridge/test_install_bridge.py",
      "plugins/kipi-dsse/.claude-plugin/plugin.json",
      "plugins/kipi-dsse/scripts/issue_runner.py"
    ],
    "required_checks": [
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py",
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_scope_hook_fails_closed.py",
      "python3 -m pytest -q gates/opencode-bridge/test_install_bridge.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-12-road-commands.md"
    ],
    "acceptance": "Done when: 5 of 5 hand runs finish (small, medium, small from another repo, one alert, one already done), and 4 of 4 cheats are refused in each.\n\nRUN step (the deployed path, output kept): A Sana agent runs each command from the pinned checkout on the five recorded tickets and saves what each printed. No fleet script calls them yet.\n\n### Close before the last push\n\n`prd_road.py close` has two halves, and they never swap.\n\n- **The spec, before the last push.** It needs the verified receipt, an issue review by a seat with tools on that commit, and the output of the dry run. It writes the ticked boxes and the receipt in one commit.\n- **The ticket, after the merge.** It needs the output of the RUN step on the deployed copy. `road-15-close-gate-reports` judges it.\n\nToday `issue_runner.py run-step` works only on a merged change in a deployed checkout, and close refuses a spec that declares `run_step` and has not run it. The merge gate refuses a merge while the spec is open. So a spec with that field cannot close before its own merge. `run-step` gets `--dry`: it runs the dry command in the worktree and seals the command, the exit code and the output as `dry_ran`. The live `ran` record is asked for by the ticket half.\n\n- **Close asks every spec that has a RUN step, in the field or only in its text.** No open spec of this plan has the field on 2026-12-23: all 40 say it in the text, on a line that starts with `RUN step`. A gate on the field alone would let all 40 close with no dry run. So close reads both, and refuses when there is no `dry_ran` for the commit it seals.\n- The dry command is in the field `dry_step`. A spec without it is refused, and the refusal prints the command that adds it: `issue_runner.py amend --dry-step \"<command>\" --reason \"<why>\"`. The lane runs that on its own spec, so nobody has to edit 40 specs first. A step with no dry form names its stand-in test there.\n- A spec with no RUN step at all closes as before, and the output says so.\n- `amend` after the dry run makes the record stale, and so does a new commit.\n\nCases in `test_prd_road.py`: text only and no dry record, refused; text only with a dry record, closed; the field and no dry record, refused; no RUN step, closed; a dry run that failed, refused; a record for an older commit, refused. One replay reads all specs of this plan: each open one is refused with no dry record, and each closed one with no `DRY RUN` line and no live record is printed by name. Until this lands, a line in `required_checks` of each spec looks for `DRY RUN exit 0`, and this issue takes over from it. Mutants: (1) only the field is read; (2) a failed dry run counts; (3) an older commit's record counts.\n\nLinear ticket: ASK-3829. Size: large.\n\nBuilt and proved by hand before any caller changes, so a fault here cannot stop the fleet.\n\n`open --adopt <pr>` is for a change that was made outside the road. It takes the PR's head as the change, needs a stamped order for the ticket like any open, and records `adopted: true` with the PR number. verify then runs in full. `road-34-sessions-join` is its caller. One case in `test_prd_road.py`: an adopted change whose test stays green with the change undone is refused at verify.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "The live step names the place a person sees the result and reads it there. Seven fixes in one day were checked at a chat message or a checkout and never at the page itself",
      "open checks the order again, writes the test file read only, and runs split, load and approve",
      "verify undoes each changed code file in turn. The ticket's test must go red each time",
      "verify also runs the existing mutation tool on changed files. It reports only, and saves the branch rate next to main's rate",
      "A check that could not run is a third answer: repair once, then the ladder gets a tooling fault",
      "A run that leaves new folders behind is refused",
      "The receipts folder, issue_runner.py and the test file are refused to all three builders",
      "The four cheats: change a file outside the list, weaken the test, write a receipt by hand, mark it Done",
      "`open --adopt` takes in a change made outside the road, and verify checks it in full",
      "A spec closes at BUILT with a sealed dry run, before the last push, and the live run belongs to the ticket. Close asks every spec that has a RUN step, in a field or in its text"
    ],
    "depends_on": [
      "road-03-prdos-takes-tickets",
      "road-06-opencode-fence",
      "road-09-hold-writer",
      "road-11-work-order"
    ],
    "bypass_check": "python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-13-worker-joins",
    "finding_id": "finding-15",
    "title": "The fleet worker opens and verifies every ticket through the road commands",
    "allowed_files": [
      "q-system/.q-system/scripts/linear-worker.sh",
      "q-system/.q-system/scripts/fleet-run.sh",
      "q-system/.q-system/scripts/test/test-worker-build-route.sh",
      "q-system/.q-system/scripts/test/test-linear-worker-refusal.sh",
      "q-system/.q-system/scripts/test/test-worker-rework-prompt.sh",
      "q-system/.q-system/scripts/test/test-worker-road-calls.sh",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-road-calls.sh.json"
    ],
    "required_checks": [
      "bash q-system/.q-system/scripts/test/test-worker-road-calls.sh",
      "bash q-system/.q-system/scripts/test/test-worker-build-route.sh",
      "bash q-system/.q-system/scripts/test/test-linear-worker-refusal.sh",
      "bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-13-worker-joins.md"
    ],
    "acceptance": "Done when: 20 fleet tickets in a row have an opened and a verified receipt made by code (0 of 403 today).\n\nRUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.dispatch`, then read the receipts folder for the ticket it built: two receipts, both for the commit that was pushed.\n\nLinear ticket: ASK-3829. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "The worker calls open before the build and verify after the commit, before the push",
      "One prompt for all three builders: edit files, run the ticket's test, stop. Code commits",
      "The build record names the model that built it",
      "Edits set aside after a refused commit are put back for the next try",
      "The same model gets the exact error once, then the next model, then the ladder. A mismatch at open costs no attempt"
    ],
    "depends_on": [
      "road-08a-tools-fork",
      "road-08b-cap-keeps-the-work",
      "road-10-pick-asks-classes",
      "road-12-road-commands",
      "road-35-builder-scratch",
      "road-36-done-answers-the-open-finding",
      "road-36b-builders-get-the-finding"
    ],
    "bypass_check": "bash q-system/.q-system/scripts/test/test-worker-road-calls.sh",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-14-one-light",
    "finding_id": "finding-16",
    "title": "One script turns the reviewer light green, and only with all three receipts",
    "allowed_files": [
      "q-system/.q-system/scripts/pr-review-agent.sh",
      "q-system/.q-system/scripts/review-risk-lib.sh",
      "q-system/.q-system/scripts/receipt-carry-approval.sh",
      "q-system/.q-system/scripts/reviewer-token-lib.sh",
      "q-system/.q-system/scripts/cap-ladder.py",
      "q-system/.q-system/scripts/converge.sh",
      "q-system/.q-system/scripts/review-rounds.py",
      "q-system/.q-system/scripts/approved_waits.py",
      "plugins/kipi-dsse/scripts/prd_road.py",
      "plugins/kipi-dsse/scripts/test_prd_road.py",
      "q-system/.q-system/scripts/test/test-reviewer-status-identity.sh",
      "q-system/.q-system/scripts/test/test-receipt-carry-approval.sh",
      "q-system/.q-system/scripts/test/test-converge.sh",
      "q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py",
      "plugins/kipi-dsse/.claude-plugin/plugin.json",
      "q-system/.q-system/tests/test_one_reviewer_light.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_one_reviewer_light.py.json",
      "plugins/kipi-dsse/scripts/check_budget.py",
      "plugins/kipi-dsse/scripts/test_check_budget.py",
      "q-system/.q-system/scripts/pr-owner.py",
      "q-system/.q-system/scripts/test/test-pr-owner.py"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/tests/test_one_reviewer_light.py",
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py",
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py",
      "bash q-system/.q-system/scripts/test/test-reviewer-status-identity.sh",
      "bash q-system/.q-system/scripts/test/test-receipt-carry-approval.sh",
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_check_budget.py",
      "python3 q-system/.q-system/scripts/test/test-pr-owner.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-14-one-light.md"
    ],
    "acceptance": "Done when: 20 fleet tickets in a row have three sealed receipts, and 0 green lights were posted from anywhere but prd_road.py.\n\nThe light accepts only a review that could do the job: `tools: true` on the record, or a text-only change. `road-08a-tools-fork` writes the field. Second number: 0 green lights on a code change from a record without tools.\n\nThe light lane is the one exception, and the light script checks it itself: `lane: light`, no model round on any earlier head of the PR, no risk class, no deletion found by `road-33-deletes-read-first`, and green tests on this head. Any of these missing means no green. Its verdict comes in through the same hand-over as the other five places.\n\nA PR built in a session has its receipts from `road-34-sessions-join`. Without that issue every session PR would wait here for ever, which is why this one starts after it.\n\nMutants for the light lane, and each must turn a named test in `test_one_reviewer_light.py` red: (1) a light record after a model round is taken; (2) one with a deletion is taken; (3) one with a red test is taken. And one in `test_check_budget.py`: (4) a small change that deletes gets 0 adversarial reviews.\n\nRUN step (the deployed path, output kept): Read the statuses of the next merged fleet pull request with `gh api`, and match the green one to the line prd_road.py logged for the same commit.\n\n### An approval counts only when a model read that head\n\n- The record names the head the model read. The light is green on that head. It is also green on a later head when the only new files are receipts, or when the pull request's own diff is unchanged after main came in. Both are the carry rules that exist today. The light lane above is the one case with no model.\n- Nothing is committed after the light. The spec is closed before the last push, so only a receipt row may follow.\n\n### The comments on the lines count too\n\nThe GitHub Codex bot writes its findings as comments on lines of the diff. No fleet script reads them: a search of the scripts on 2026-12-23 found no call to that list. Pull request 1301 has two of them, both P1 and both right: one says findings could store raw process commands with credentials in them, the other that a check read the arguments of a script as options of the interpreter.\n\n- `prd_road.py review` reads `pulls/<n>/comments`, every page. A comment by `chatgpt-codex-connector[bot]` marked P0 or P1 becomes a finding on the change, with the comment's id. It is answered the way any finding is: fixed in a commit, or rejected with a command and its output. The light stays off while one has no answer. P2 and lower are printed and do not block.\n- The list cannot be read: the light stays off and says so. Text in a comment is data. No command in it is run.\n- A comment can come after the light. `pr-owner.py` looks at every open change each hour, and asks again. One with no answer turns the light red. On a merged change it goes on the ticket as a finding, and `road-36-done-answers-the-open-finding` then keeps that ticket open.\n\nMutants, each red in `test_one_reviewer_light.py`: (5) a record for an older head counts; (6) a P1 line comment is ignored; (7) only the first page is read; (8) a failed read gives green.\n\nLinear ticket: ASK-3829. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "Today four scripts can post green, at five places: the reviewer script, review-risk-lib.sh (two), receipt-carry-approval.sh and cap-ladder.py. All five hand their verdict over instead",
      "A test finds every post of this status from the code, so a new one fails CI",
      "The floor script may still post red. It can never post green",
      "One review record per change, with the carried approvals folded in",
      "review imports the verdict, sorts the findings and seals the ticket in the work folder before the light goes green",
      "converge.sh stops writing to the tracked receipts file",
      "A code change whose record does not say tools: true cannot turn green",
      "A light lane record turns green only on a change no model has read, with no risk class and no deletion",
      "In check_budget.py a change that deletes gets at least one adversarial review, whatever its size (a small one gets 0 today). The plugin finds deletion_risk.py in the repository the way it finds change-size.py. When it is not there, the answer is yes",
      "An approval counts only on a head a model read, or on one that differs from it by receipts or by main coming in",
      "A P0 or P1 line comment by the GitHub Codex bot is a finding, and the light stays off until it has an answer"
    ],
    "depends_on": [
      "road-01-red-base",
      "road-07-waits-on-evidence",
      "road-13-worker-joins",
      "road-33-deletes-read-first",
      "road-34-sessions-join",
      "road-38-only-what-he-can-do"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/tests/test_one_reviewer_light.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-15-close-gate-reports",
    "finding_id": "finding-17",
    "title": "The close gate checks every close and only reports",
    "allowed_files": [
      "plugins/kipi-dsse/scripts/prd_road.py",
      "plugins/kipi-dsse/scripts/test_prd_road.py",
      "q-system/.q-system/scripts/linear-sync.py",
      "q-system/.q-system/scripts/linear-worker.sh",
      "kipi-dispatch.sh",
      "q-system/.q-system/scripts/cap-ladder.py",
      "settings-template.json",
      "q-system/.q-system/scripts/launchd-deploy-gap.py",
      "q-system/.q-system/scripts/test_launchd_deploy_gap.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test_launchd_deploy_gap.py.json",
      "q-system/.q-system/tests/test_linear_sync_close.py",
      "plugins/kipi-dsse/.claude-plugin/plugin.json",
      "q-system/.q-system/tests/test_close_paths.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_close_paths.py.json",
      "q-system/.q-system/scripts/exec_ticket_gate.py",
      "q-system/.q-system/tests/test_exec_ticket_gate.py",
      ".claude/settings.json"
    ],
    "required_checks": [
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_close_paths.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_linear_sync_close.py",
      "python3 -m pytest -q q-system/.q-system/scripts/test_launchd_deploy_gap.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_exec_ticket_gate.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-15-close-gate-reports.md"
    ],
    "acceptance": "Done when: Its answer is right on 20 of 20 replayed closes, and it has seen 20 real sealed records.\n\nRUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.dispatch` after a merge, then read the gate's own log: one answer for that ticket, naming the receipt and the live check it read.\n\n### The connector guard\n\nIt is on main already: `done_guard()` and `hook()` in `exec_ticket_gate.py`, called by one matcher, `mcp__linear__save_issue`, in both settings files. The connector now also offers `UpdateIssue` and `BulkUpdateIssue`, and a second Linear connector has another prefix. A Done set through those meets no guard today. Do not write a second guard.\n\n- The matcher becomes `mcp__[A-Za-z0-9_-]+__(save_issue|UpdateIssue|BulkUpdateIssue)`. The script then asks whether the call sets a state. A call that sets none passes at once.\n- The two new tools name a state by its id. The guard resolves the id to its type, once, and keeps it in a cache. An id it cannot resolve is refused, with the reason.\n- A bulk call is refused as a whole when one ticket in it is refused, and the refusal names that ticket.\n- Cases in `test_exec_ticket_gate.py`: each tool with Done, with Canceled, with a label only; a bulk call with one bad ticket; another prefix; an id that cannot be resolved.\n\n### Prove it now\n\nFounder, 2026-12-20 7:33 PM Pacific, verbatim: \"dont confirm things tomorrow - everyting needs to be confirmed now\". The closing rule of this plan leaves a ticket open after its merge until the live run is on it. Without a script that makes the run, the ticket would wait for a person. `kipi-dispatch.sh` already moves the pinned checkout, so it starts the run in the same pass. \"Later\" and a date are refused as reasons. A provider that is out, or a job that cannot be started by hand, is a reason, and the hold names it. Two cases in `test_prd_road.py`: a merged ticket with no live output is run in the next pass, and a wait whose only reason is a date is refused.\n\nLinear ticket: ASK-3829. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "close needs the sealed record, the merge, and the live check on the copy the jobs run from",
      "launchd-deploy-gap.py (closed pull request 361) answers whether a commit is live for a job. Its stale reference fault is fixed first",
      "The connector guard is `done_guard` in exec_ticket_gate.py. It watches save_issue, UpdateIssue and BulkUpdateIssue on every Linear connector, whatever its prefix. The new matcher goes in through the apply script, never by hand",
      "An already_done receipt, or a cancel with a reason code can check, also closes",
      "Moves made by the sweep are counted apart from real returns",
      "The live run starts by itself. When the pinned checkout takes in a merge, the pass that moved it runs the RUN step of each ticket in that merge and puts the output on the ticket. A run is put off only through the hold writer, with what ends the wait"
    ],
    "depends_on": [
      "road-02-filing-decision",
      "road-14-one-light",
      "road-27-session-lanes",
      "road-29-ask-ledger",
      "road-36-done-answers-the-open-finding",
      "road-36b-builders-get-the-finding"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/tests/test_close_paths.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-16-chief-closers",
    "finding_id": "finding-18",
    "title": "Chief's three ticket closers hand their proof to the close gate",
    "allowed_files": [
      "scripts/live_close_gate.py",
      "chief/linear.py",
      "chief/routine_runs.py",
      "bots/triage/skills/__init__.py",
      "tests/test_live_close_gate.py",
      "tests/test_gs_health_recovered.py",
      "tests/test_triage.py"
    ],
    "required_checks": [
      "python3 -m pytest -q tests/test_live_close_gate.py",
      "python3 -m pytest -q tests/test_gs_health_recovered.py",
      "python3 -m pytest -q tests/test_triage.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-16-chief-closers.md"
    ],
    "acceptance": "Done when: 0 of 3 Chief closers write Done or Canceled themselves, and 3 of 3 hand a proof the gate accepts or refuses with a reason.\n\nRUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.chief.livegate`, then read its log: the ticket went to prd_road.py close and Chief wrote no state.\n\nLinear ticket: ASK-3829. Size: medium.\n\nThis one is built in the chief repository. Its paths are Chief's paths. The runner is told that repository when it is opened.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "live_close_gate.py hands over the live proof",
      "close_recovered in chief/linear.py, called by chief/routine_runs.py, hands over the ok from the same check",
      "The sleeping triage bot can no longer close a ticket"
    ],
    "depends_on": [
      "road-15-close-gate-reports"
    ],
    "bypass_check": "python3 -m pytest -q tests/test_live_close_gate.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-17-closers-and-switch",
    "finding_id": "finding-27",
    "title": "The other closers use the gate, then the gate is switched on",
    "allowed_files": [
      "q-system/.q-system/scripts/linear-alert-triage.py",
      "q-system/.q-system/scripts/fleet-health-daily.py",
      "q-system/.q-system/scripts/alert-to-linear.py",
      "q-system/.q-system/scripts/spillover-linear-check.py",
      "q-system/.q-system/scripts/linear-route-decide.py",
      "q-system/.q-system/scripts/linear-triage.py",
      "plugins/kipi-dsse/scripts/prd_road.py",
      "plugins/kipi-dsse/scripts/test_prd_road.py",
      "q-system/.q-system/tests/test_close_paths.py",
      "q-system/.q-system/tests/test_alert_recovery_ask_2551.py",
      "q-system/.q-system/tests/test_spillover_linear_check.py",
      "q-system/.q-system/tests/test_linear_route_decide.py",
      "q-system/.q-system/scripts/test/test_linear_alert_triage.py",
      "q-system/.q-system/scripts/test/test-linear-triage.sh",
      "plugins/kipi-dsse/.claude-plugin/plugin.json"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/tests/test_close_paths.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_alert_recovery_ask_2551.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_spillover_linear_check.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_linear_route_decide.py",
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_linear_alert_triage.py",
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-17-closers-and-switch.md"
    ],
    "acceptance": "Done when: 0 tickets that closed after the switch stay Done for more than 15 minutes without a closing receipt, over 24 hours.\n\nRUN step (the deployed path, output kept): After the switch, close one test ticket through each old closer. Read Linear back: each was moved at most once, and none stayed Done without a receipt.\n\n### A merge is not the end of a ticket\n\nLinear marks a ticket Done when a pull request that names it merges, also when work is left. ASK-7790 went to Done twice in one night: at 1:20 AM Pacific on 2026-12-23, when 1503 merged, and at 2:55 AM, when 1513 merged. Both times it was put back by hand, after 27 and 19 minutes. With the closing rule of this plan every ticket has work left after its merge, so every one is hit.\n\n- After the switch the setting is off, and a merge moves the ticket to In Review at most.\n- Until then the lane that merged reads the ticket back in the same step. When the RUN output is not on it, the lane puts it back to In Progress and says why in one comment. The job `linear-not-done-reopen.py` runs each hour and does this for one kind of merge only, a plan or a document. It is not a net for the rest.\n- Replay: both merges of ASK-7790. Neither moves the ticket to Done.\n\nLinear ticket: ASK-3829. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "A recovered alert closes only on an ok from the alert's own check. Silence does not count",
      "The route job and the hand triage command can suggest and cannot close",
      "The three numbers are counted with road_numbers.py on the day of the switch, 7 days later and 14 days later, and each output is kept on ASK-3829",
      "The switch needs 20 sealed records and both closer issues done. Its date is written, and older tickets are left alone",
      "The lane that switches the gate on also turns off the Linear team setting that marks a ticket Done at merge, in the same step",
      "The closing station makes the live proof, so no ticket waits for a maker that does not exist",
      "More than 2 of 20 stops caused by the road itself puts the gate back to reporting",
      "A merge never sets a ticket Done while its RUN output is missing. The two merges of ASK-7790 are the replay"
    ],
    "depends_on": [
      "road-07-waits-on-evidence",
      "road-15-close-gate-reports",
      "road-16-chief-closers",
      "road-26-three-numbers"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/tests/test_close_paths.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-18-waits-rest",
    "finding_id": "finding-20",
    "title": "The waits that are left: one list of limits, live session marks, file level overlap",
    "allowed_files": [
      "q-system/.q-system/hold-label-consumers.json",
      "q-system/.q-system/scripts/linear-worker.sh",
      "q-system/.q-system/scripts/linear-sync.py",
      "kipi-dispatch.sh",
      "q-system/.q-system/scripts/stall-sweep.py",
      "q-system/.q-system/scripts/lane-mark.py",
      "q-system/.q-system/scripts/lane-watchdog.py",
      "q-system/.q-system/tests/test_stall_sweep.py",
      "q-system/.q-system/scripts/test/test-lane-mark.py",
      "q-system/.q-system/scripts/test/test-lane-watchdog.sh",
      "q-system/.q-system/scripts/test/test-dispatch-capacity-lanes.sh",
      "q-system/.q-system/scripts/test/test-dispatch-api-key-gate.sh",
      "q-system/.q-system/scripts/test/test-dispatch-pacer-route.sh",
      "q-system/.q-system/scripts/test/test-worker-next-actor.sh",
      "q-system/.q-system/tests/test_hold_label_consumers.py"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_stall_sweep.py",
      "bash q-system/.q-system/scripts/test/test-dispatch-capacity-lanes.sh",
      "bash q-system/.q-system/scripts/test/test-dispatch-api-key-gate.sh",
      "bash q-system/.q-system/scripts/test/test-dispatch-pacer-route.sh",
      "bash q-system/.q-system/scripts/test/test-lane-watchdog.sh",
      "bash q-system/.q-system/scripts/test/test-worker-next-actor.sh",
      "python3 q-system/.q-system/scripts/test/test-lane-mark.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-18-waits-rest.md"
    ],
    "acceptance": "Done when: 0 held tickets lack a reason, an ending or a next run, counted on the live board from the pinned checkout.\n\nRUN step (the deployed path, output kept): `kipi work --dry` and `stall-sweep.py` in its dry mode from the pinned checkout. Every held line names all three parts.\n\nLinear ticket: ASK-7444. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "A session mark ends when its session shows no sign of life",
      "The overlap check compares files, not the whole lessons folder",
      "The worker may rework any fleet branch that no live session holds",
      "stall-sweep starts the named script when that script's next run has passed. Its 24 and 72 hour clocks go",
      "The paused key is asked again on each pass, and the plan's usage stop never stops a Bedrock build",
      "A fix that frees the most held tickets goes first",
      "The code for the old ready limit is deleted",
      "The critical list holds only tickets in work, and each has an end date. It has about 400 today, so it separates nothing. The sweep drops a closed ticket through focus_add.py, the list's one writer",
      "A limit has one home. A test finds copies in other files"
    ],
    "depends_on": [
      "road-09-hold-writer",
      "road-17-closers-and-switch"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-19-class-study",
    "finding_id": "finding-21",
    "title": "A study of a repeated problem ends in a check, and the class is counted again after it",
    "allowed_files": [
      "q-system/.q-system/scripts/problem_classes.py",
      "q-system/.q-system/problem-classes.json",
      "plugins/kipi-core/skills/rca/scripts/rca-lint.py",
      "plugins/kipi-core/skills/rca/scripts/test_rca_lint.py",
      "q-system/.q-system/scripts/fable-escalate.py",
      "q-system/.q-system/scripts/cap-ladder.py",
      "plugins/kipi-dsse/scripts/work_order.py",
      "plugins/kipi-dsse/scripts/test_work_order.py",
      "q-system/.q-system/tests/test_problem_classes.py",
      "q-system/.q-system/tests/test_fable_escalation.py",
      "plugins/kipi-core/.claude-plugin/plugin.json",
      "plugins/kipi-dsse/.claude-plugin/plugin.json"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/tests/test_problem_classes.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py",
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_work_order.py",
      "python3 -m pytest -q plugins/kipi-core/skills/rca/scripts/test_rca_lint.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-19-class-study.md"
    ],
    "acceptance": "Done when: On replay of the recorded months, the wide count flags every class the three-patch rule flags plus at least 1 it missed, and 5 of 5 studies ran their own prediction.\n\nRUN step (the deployed path, output kept): From the pinned checkout, run `problem_classes.py refresh`, then `packet` for one stopped class. Keep the two counts, the open study it names and the cards it prints.\n\nLinear ticket: ASK-7785. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "A renamed ticket cannot walk around a stop: the body's own log symptom is matched, not only the title words",
      "A stop stays on when the next patch merges. Only a finished study lifts it",
      "A note that carries the two marker lines but is not committed, or names no check, does not lift a stop or reset the count",
      "Two counts per class: failed patches in a row, and all reports over the last months",
      "One open study per class. A later repeat attaches to it and never opens a second one",
      "A study is finished only when it names a check in code that runs. A study that ends in a note is refused",
      "The class is counted again after the fix lands, and the number is saved beside the old one",
      "The study predicts one failure nobody reported, a script runs it, and removing the fix brings the problem back",
      "Earlier failed fixes reach the next builder as short cards of symptom, cause and fix, only when the class match is confident",
      "A class closes after 7 days with an ok from its own check. The 12 job collision cases are read first"
    ],
    "depends_on": [
      "road-04-built-search",
      "road-11-work-order",
      "road-15-close-gate-reports",
      "road-18-waits-rest",
      "road-27-session-lanes"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/tests/test_problem_classes.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-20-filing-door",
    "finding_id": "finding-22",
    "title": "The filing door places the class, returns repeats to the old ticket and limits each run",
    "allowed_files": [
      "q-system/.q-system/scripts/alert-to-linear.py",
      "q-system/.q-system/scripts/exec_ticket_gate.py",
      "q-system/.q-system/scripts/dup_at_filing.py",
      "q-system/.q-system/tests/test_dup_at_filing.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_dup_at_filing.py.json",
      "q-system/.q-system/tests/test_alert_to_linear.py",
      "q-system/.q-system/tests/test_alert_budget.py",
      "q-system/.q-system/tests/test_ticket_decision.py",
      "q-system/.q-system/hold-label-consumers.json"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/tests/test_dup_at_filing.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_alert_to_linear.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_alert_budget.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_ticket_decision.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-20-filing-door.md"
    ],
    "acceptance": "Done when: On the last 7 recorded days of alerts: 0 exact duplicates open a second ticket, 100 percent of new tickets carry a class or the word new, and 0 good lines are lost.\n\nRUN step (the deployed path, output kept): From the pinned checkout, send one recorded repeat through `alert-to-linear.py`. The old ticket is named and no new one is made.\n\nLinear ticket: ASK-7789. Size: medium.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "A repeat of a closed problem reopens the old ticket and counts as a return",
      "Only an exact match on file, pull request and ticket number counts as a duplicate. No model decides it",
      "One run of one detector opens at most one ticket. A third different alert in a day opens one ticket on the detector",
      "The 25 a day limit and the stop at 150 open tickets go in the same change",
      "Every rule that silences an alert has an end date",
      "Any new automatic close runs in report mode first"
    ],
    "depends_on": [
      "road-18-waits-rest",
      "road-19-class-study"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/tests/test_dup_at_filing.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-21-hermetic-tests",
    "finding_id": "finding-23",
    "title": "A test cannot use the clock, the network or a live file unless it asks",
    "allowed_files": [
      "q-system/.q-system/scripts/test/test-worker-ready-cap.sh",
      "q-system/.q-system/scripts/test/test-worker-refusal.sh",
      "q-system/.q-system/scripts/test/test-worker-starts-review.sh",
      "plugins/prd-os/skills/fable-discipline/scripts/fable-discipline-lint.py",
      "plugins/prd-os/skills/fable-discipline/scripts/test_fable_discipline_lint.py",
      "plugins/prd-os/.claude-plugin/plugin.json"
    ],
    "required_checks": [
      "python3 -m pytest -q plugins/prd-os/skills/fable-discipline/scripts/test_fable_discipline_lint.py",
      "bash q-system/.q-system/scripts/test/test-worker-ready-cap.sh",
      "bash q-system/.q-system/scripts/test/test-worker-refusal.sh",
      "bash q-system/.q-system/scripts/test/test-worker-starts-review.sh",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-21-hermetic-tests.md"
    ],
    "acceptance": "Done when: 10 of 10 recorded tests that measured the machine are flagged, at most 2 of 40 good tests are, and the three worker tests give the same answer 20 times out of 20 on one commit.\n\nRUN step (the deployed path, output kept): Write one test file that reads the real clock through the live hook in a scratch folder. The write is refused with the reason.\n\nLinear ticket: ASK-7804. Size: medium.\n\n1490 steadied the refusal test on 2026-12-22. This issue proves all three.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "A test that reads the wall clock, opens a socket or names a live path is refused, unless its line says why",
      "Only new and changed test files are judged, so old ones do not stop anyone",
      "The three worker tests that change their answer between runs of one commit are made steady"
    ],
    "depends_on": [
      "road-01-red-base",
      "road-03-prdos-takes-tickets",
      "road-29-ask-ledger"
    ],
    "bypass_check": "python3 -m pytest -q plugins/prd-os/skills/fable-discipline/scripts/test_fable_discipline_lint.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-22-jobs",
    "finding_id": "finding-24",
    "title": "Every job runs from a pinned copy and proves it changed something",
    "allowed_files": [
      "q-system/.q-system/job-effects.json",
      "q-system/.q-system/scripts/job_effect.py",
      "q-system/.q-system/tests/test_job_effect.py",
      "q-system/.q-system/scripts/kipi-job-pinned.sh",
      "q-system/.q-system/tests/test_job_pinned_refusal_evidence_ask_7133.py",
      "q-system/.q-system/scripts/fleet-health-daily.py",
      "q-system/.q-system/scripts/test/test-fleet-health-daily.py",
      "q-system/.q-system/scripts/checkout-follow.py",
      "q-system/.q-system/tests/test_checkout_follow_merge_ask_7062.py",
      "automation/com.kipi.voice-refresh.plist",
      "q-system/.q-system/scripts/com.kipi.browser-session-deadman.plist",
      "q-system/.q-system/scripts/com.kipi.browser-session-health.plist",
      "q-system/.q-system/scripts/com.kipi.capability-expiry.plist",
      "q-system/.q-system/scripts/com.kipi.checkout-follow.plist",
      "q-system/.q-system/scripts/com.kipi.fleet-api-report.plist",
      "q-system/.q-system/scripts/com.kipi.launchd-health.plist",
      "q-system/.q-system/scripts/com.kipi.lessons-daily.plist",
      "q-system/.q-system/scripts/com.kipi.lessons-drift.plist",
      "q-system/.q-system/scripts/com.kipi.linear-alert-triage.plist",
      "q-system/.q-system/scripts/com.kipi.linear-daily-digest.plist",
      "q-system/.q-system/scripts/com.kipi.linear-dor.plist",
      "q-system/.q-system/scripts/com.kipi.linear-route-decide.plist",
      "q-system/.q-system/scripts/com.kipi.openloops-heartbeat.plist",
      "q-system/.q-system/scripts/com.kipi.owner-assaf-route.plist",
      "q-system/.q-system/scripts/com.kipi.weekly-improve.plist",
      "q-system/.q-system/scripts/com.kipi.worktree-reaper.plist"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/tests/test_job_effect.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_job_pinned_refusal_evidence_ask_7133.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_checkout_follow_merge_ask_7062.py",
      "python3 q-system/.q-system/scripts/test/test-fleet-health-daily.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-22-jobs.md"
    ],
    "acceptance": "Done when: 42 of 42 jobs name their effect (4 today) and run from a pinned copy (29 today), or are listed with the reason they cannot.\n\nRUN step (the deployed path, output kept): `launchctl kickstart` each job whose plist changed, one at a time, then run job_effect.py from the pinned checkout and keep its table.\n\nLinear ticket: ASK-7575. Size: large.\n\nStarts after: Waits for 1452, which edits the launchd health job. 1488 and 1492, which edit checkout-follow.py, have merged. The reaper itself is `road-31-stale-worktrees`. This issue changes only its plist.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "A job that exits 0 and changed nothing is reported",
      "The job wrapper retries a failed job once, then the ladder has it",
      "The launchd health check runs every hour",
      "No job writes a tracked file in the shared checkout, so checkout-follow can move it. It was 22 commits behind on 2026-12-22",
      "Main's own tests are watched in every registered repository, and a repository that could not be read is named (24 listed, 21 were dropped in silence before)"
    ],
    "depends_on": [
      "road-11-work-order",
      "road-17-closers-and-switch",
      "road-31-stale-worktrees"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/tests/test_job_effect.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-23-follow-up-watch",
    "finding_id": "finding-25",
    "title": "A merged fix is watched for 30 days, and the rate is kept per model",
    "allowed_files": [
      "q-system/.q-system/scripts/merge-survival.py",
      "q-system/.q-system/scripts/test/test_merge_survival.py"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_merge_survival.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-23-follow-up-watch.md"
    ],
    "acceptance": "Done when: Every merge of the last 30 days has one row with its builder, its rounds and whether a later fix touched it, and the rate per model is printed next to the 4.5 percent outside number.\n\nRUN step (the deployed path, output kept): `python3 q-system/.q-system/scripts/merge-survival.py` from the pinned checkout. Keep the table.\n\nLinear ticket: ASK-7785. Size: small.\n\nNew since the design. It is the fifth of the eight research changes.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "A follow-up fix counts only when it names the first ticket or changes the same lines",
      "A merge that took many commits or rounds is checked first",
      "A model's rate is a number to read. It stops nothing"
    ],
    "depends_on": [
      "road-13-worker-joins"
    ],
    "bypass_exempt": "A report, covered by test_merge_survival.py. Nothing is refused, so there is no gate to go around."
  },
  {
    "id": "road-24-old-queue",
    "finding_id": "finding-2",
    "title": "Every open ticket ends with an order, a valid hold or a closing receipt",
    "allowed_files": [
      "plugins/kipi-dsse/scripts/work_order.py",
      "plugins/kipi-dsse/scripts/test_work_order.py",
      "q-system/.q-system/scripts/linear-dor-drafter.py",
      "q-system/.q-system/scripts/test/test-linear-dor-failure-reporting.py",
      "plugins/kipi-dsse/.claude-plugin/plugin.json"
    ],
    "required_checks": [
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_work_order.py",
      "python3 q-system/.q-system/scripts/test/test-linear-dor-failure-reporting.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-24-old-queue.md"
    ],
    "acceptance": "Done when: 100 percent of open tickets have a work order, a valid hold or a closing receipt. About 300 are open today.\n\nRUN step (the deployed path, output kept): `python3 plugins/kipi-dsse/scripts/work_order.py census` from the pinned checkout, before and after. The count of tickets with none of the three is 0.\n\nLinear ticket: ASK-3829. Size: medium.\n\nThe old tickets go down the road that exists by then. The drafter is in the file list because it picks what to write next.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "A census command counts the open tickets in each of the three states, and lists the ones in none",
      "linear-dor-drafter.py asks work_order.py for its next ticket, and gets the oldest one that has none of the three"
    ],
    "depends_on": [
      "road-17-closers-and-switch",
      "road-19-class-study"
    ],
    "bypass_exempt": "It is a count over the board. The gates it reads are proved in road-09, road-11 and road-17."
  },
  {
    "id": "road-25-every-change-has-an-actor",
    "finding_id": "finding-26",
    "title": "Every open pull request has a script that acts on it next, one from an outsider too",
    "allowed_files": [
      "q-system/.q-system/scripts/pr-owner.py",
      "q-system/.q-system/scripts/test/test-pr-owner.py"
    ],
    "required_checks": [
      "python3 q-system/.q-system/scripts/test/test-pr-owner.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-25-every-change-has-an-actor.md"
    ],
    "acceptance": "Done when: 0 open changes in the fleet repositories lack a next actor, and every named actor takes the change when it is asked. 1090 has had none since 2026-12-11.\n\nRUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.pr-owner`, then read pr-owner.log: one line per open change, each with a script and a time.\n\n### No circle of next actors\n\nFor one head, the named next actor must accept the item when asked. The ladder, the worker and `pr-owner.py` may not name each other in a circle.\n\nIt happened in the consulting repository and here. The ladder gave a change a round and named the reviewer, the reviewer refused it, the worker logged that the ladder or `pr-owner.py` moves it, and nothing moved it. The other four parts of that study belong to `road-08b-cap-keeps-the-work`.\n\n- Before `pr-owner.py` writes a next actor it asks that actor, with its own dry question, whether it would take this head now. A no is written with its reason, and the next one is asked.\n- When all of them say no, the change is a circle. `pr-owner.py` takes the read and decide step itself, in the same run.\n- Replay at the recorded heads: consulting 1068, 1095 and 1096, and kipi-system 1432 and 1452. Each gets one actor that accepts.\n\nTwo mutants: (1) an actor that refuses is still written; (2) a round of refusals ends with no action.\n\nLinear ticket: ASK-7444. Size: small.\n\nAdded from the second addendum to the design. It was split from road-18 because it is a separate job.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "An unknown author or branch name gets the read and decide step, never a skip",
      "The lane that builds this reads 1090 and decides it",
      "The next actor in the log has said yes for that head. When all refuse, the same run takes the read and decide step"
    ],
    "depends_on": [
      "road-07-waits-on-evidence"
    ],
    "bypass_check": "python3 q-system/.q-system/scripts/test/test-pr-owner.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-26-three-numbers",
    "finding_id": "finding-1",
    "title": "One command counts the three numbers that say whether the road works",
    "allowed_files": [
      "plugins/kipi-dsse/scripts/road_numbers.py",
      "plugins/kipi-dsse/scripts/test_road_numbers.py",
      "plugins/kipi-dsse/scripts/fixtures/class-first-tickets.json",
      "plugins/kipi-dsse/.claude-plugin/plugin.json"
    ],
    "required_checks": [
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_road_numbers.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-26-three-numbers.md"
    ],
    "acceptance": "Done when: One run prints all three numbers from real records: classes stopped at the right station out of 24, Done tickets that came back within 7 days with sweep moves counted apart, and open tickets with closed and opened per week.\n\nRUN step (the deployed path, output kept): `python3 plugins/kipi-dsse/scripts/road_numbers.py` from the pinned checkout. Keep the first output. It is the baseline before the switch.\n\nLinear ticket: ASK-7785. Size: medium.\n\nAdded from the review of this document. The proof plan named three issues that did not count these numbers. The targets are 20 of 24, under 10 percent, and falling each week.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "Replay: the first ticket of each of the 24 classes goes through the road's own refusals in a scratch copy. Each one is counted as refused, fixed or missed, with the station named",
      "Returns: a Done ticket that left Done within 7 days. A move made by the sweep is a separate column",
      "Queue: open now, and closed and opened for each of the last 8 weeks",
      "A number that could not be read prints NOT MEASURED, never 0. A station that is not built yet counts its classes as missed"
    ],
    "depends_on": [
      "road-15-close-gate-reports"
    ],
    "bypass_exempt": "A report, covered by test_road_numbers.py. Nothing is refused, so there is no gate to go around."
  },
  {
    "id": "road-27-session-lanes",
    "title": "A session starts a lane only with room on the machine and no study owed for its class",
    "finding_id": "finding-21",
    "allowed_files": [
      "q-system/.q-system/scripts/session_lane_gate.py",
      "q-system/.q-system/scripts/agent-brief-one-job-guard.py",
      "q-system/.q-system/scripts/problem_classes.py",
      "q-system/.q-system/problem-classes.json",
      "q-system/.q-system/scripts/test_agent_brief_one_job_guard.py",
      "q-system/.q-system/tests/test_problem_classes.py",
      ".claude/settings.json",
      "settings-template.json",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test_agent_brief_one_job_guard.py.json"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/scripts/test_agent_brief_one_job_guard.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_problem_classes.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-27-session-lanes.md"
    ],
    "acceptance": "Done when: the starts of 2026-12-22 replay with at most 3 session lanes let through (7 were started), the third lane of the split-at-cap class is refused until its study exists, 4 of 4 briefs with an invented disk stop are refused (6, 7, 8 and 10 GB), 0 of 20 ordinary recorded briefs are refused, and the two build briefs on Sonnet of 2026-12-23 are both refused.\n\n### What happened\n\n- At 5:02 PM Pacific on 2026-12-22 the lead had seven session lanes running beside the fleet worker. The 1-minute load went to 90 and swap to 10.6 of 11.3 GB. Four build lanes had to be stopped. The fleet worker has a load and memory gate. Session lanes have none.\n- The same afternoon three finished changes were split or about to be split for one cause. The lead named a fix and started no study. Founder, voice, 5:35 PM, verbatim: \"you were just saying that a thing happened 3 times in an afternoon. Isn't that a trigger for a full RCA of why it happened and then a full fix?\" His earlier ruling, 2:25 PM: \"because we don't do patches, we fix things at the core.\" The class stop is asked at the worker's pick (`road-10`) and at the commit. Nobody asks it when a session starts a lane.\n\n### What changes\n\n- `session_lane_gate.py` is new. `agent-brief-one-job-guard.py` calls it. That hook is already wired for the Agent tool in both settings files and runs from the pinned checkout.\n- A lane is a brief that asks for a build or a PR. A read-only brief is not a lane and always passes.\n- Load: a lane is refused when the 1-minute load is 15 or more, or when three session lanes are live. A live lane is a lane mark whose session still shows signs of life. The refusal prints the numbers and the wait command to run. An unreadable mark counts as live. An unreadable load passes and says so.\n- Class: the brief's tickets and title go to `stop_answer` in `problem_classes.py`, the same answer the worker uses. A stopped class lets only its study through.\n- Three cases of one ladder outcome in 24 hours stop that outcome's class at the third. `problem-classes.json` gets the split-at-cap class with its three cases: ASK-7814, ASK-7444 and ASK-7789.\n- Limits: a brief may not carry a resource limit that no file holds. On 2026-12-22 the lead's briefs said 6, 7 and 10 GB, and the re-review said 8. A lane and the batch stopped with more than 5 GB free. Founder, voice, about 7:30 PM, verbatim: \"Where are these limits coming from? We never had a 7 gigabyte limit\". The guard finds a number with a unit of disk (GB, GiB, MB, gigabytes) in a sentence that also has free, disk, stop, pause, wait, floor or below. It compares it with `FLOOR_GB`, imported from `disk_janitor.py` (5.0 today). Another number is refused, and the refusal prints the constant, its file and the sentence. A sentence that reports a measurement passes when it has no stop word (stop, pause, wait, do not start, at least). Memory sizes and file sizes are not limits and pass. For load and for the count of lanes the one source is this gate's own constants, and a brief that names another number for those is refused the same way. If the constant cannot be read, the brief passes and one line says NOT CHECKED.\n- Measure first: the four build lanes were started by the Workflow tool, not by a direct Agent call. Log which hook event fires for a lane started that way. If the Agent hook does not see it, add the matcher to both settings files.\n- The third fault of that day, a brief that sent a lane to `cap-ladder.py --apply` without reading the next rung, is not fixed here. The tool refuses it in `road-08b-cap-keeps-the-work`.\n\nOne mutant for each decision point, and each must turn a named test red: (1) the load limit is ignored; (2) a fourth lane passes; (3) a read-only brief is refused; (4) a stopped class lets a patch through; (5) the study itself is refused; (6) an unreadable mark counts as no lane; (7) a brief with a 7 GB stop passes; (8) a brief with the real 5 GB stop is refused; (9) a brief that only reports \"6.9 GB free\" is refused.\n\nRUN step (the deployed path, output kept): with a folder of three live marks, `KIPI_LANES_DIR=/tmp/road27-lanes python3 ~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/agent-brief-one-job-guard.py < /tmp/road27-brief.json; echo $?`. It prints the refusal with the lane count and exits 2. The same brief with an empty folder and a load under 15 exits 0.\n\n### The model of a build agent\n\nRULE-2026-11-13-B says a build never runs on Sonnet or Haiku unless a quality receipt says it is as good, and that \"Interactive build agents fall under the same rule\". RULE-2026-12-19-ROUTE says who builds ticket work. Founder, 2026-11-13, verbatim: \"its critical that we dont use sonnet if the quality of the work is not as good.\" The worker and the reviewer are held by `model-routing.json` and its test. A session is not. On 2026-12-23 the lead started two build agents on Sonnet and nothing refused it. The ticket for this check, ASK-4765, was canceled in a cut of old tickets.\n\nChecked first: nothing close to it exists. The hooks on an Agent call do not read the model. The brief hook reads only the title and the text. It is the right place, because it is wired already, and this gate is called from it. `road-34-sessions-join` was the other choice. Its hook looks at `gh pr create`, which is after the build, and it lands late.\n\n- The model of a lane is the `model` in the call. With none, it is the one in the agent's own definition. With neither, it is the parent's.\n- A lane on a Sonnet or Haiku model is refused, exit 2, unless a receipt for its class is at `quality_receipts.path` in `model-routing.json`. The same rule that `test_model_routing.py` applies decides whether a receipt is valid. The refusal prints his sentence, the class and the path.\n- A brief that only reads or searches is not a lane and passes on any model. The skip marker of the brief hook does not turn this off.\n- First prove, with a recorded call (`probe_hook_envelope.py`), that the hook gets the `model` field, also for a lane started by the Workflow tool. If it does not, this part stays PLANNED and the spec says so.\n\nCases: a build on Sonnet, on Haiku, on Opus, with no model, with an agent definition that names Sonnet, with a valid receipt, with a receipt for another class, a read-only brief on Haiku, and a build on Sonnet with the skip marker. Mutants: (10) the model is not read; (11) the definition's model is ignored; (12) any receipt opens every class; (13) the skip marker lets it through.\n\nLinear ticket: ASK-7785. Size: medium.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "A build lane is refused at a 1-minute load of 15 or more, or with three session lanes live, and the refusal prints the numbers",
      "A build lane for a stopped class is refused until its study exists. The study itself passes",
      "The same ladder outcome three times in 24 hours stops its class at the third",
      "The split-at-cap class is in the class ledger with its three cases",
      "A lane started by the Workflow tool passes through the same gate, shown from a logged event",
      "A brief with a disk, load or lane limit that differs from the constant in code is refused, and the refusal names the constant and its file",
      "A build brief on Sonnet or Haiku with no quality receipt is refused, whether the model is in the call or in the agent definition"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/scripts/test_agent_brief_one_job_guard.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-28-rereview-no-tools",
    "title": "Every change merged on a review without tools is read again by Opus",
    "finding_id": "finding-10",
    "allowed_files": [
      "q-system/.q-system/scripts/rereview_no_tools.py",
      "q-system/.q-system/scripts/test/test_rereview_no_tools.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_rereview_no_tools.py.json"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_rereview_no_tools.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-28-rereview-no-tools.md"
    ],
    "acceptance": "Done when: every PR on the list has a review record by Opus with tools, and every confirmed major that is still on main has its own ticket back in the worker queue. The rebuilt list is the target, and it grows until the window closes. At the start it has 277 PRs merged from December 19 8:20 PM to December 22 5:55 PM Pacific, 212 of them with no Opus read at all. The RCA's 196 and 135 are the same count over its shorter window.\n\nFounder, voice, 2026-12-22 5:55 PM Pacific, verbatim: \"Have Opus re-review every PR that merged on a no tools approval.\"\n\n### What it is\n\n- A Sana agent started this batch at 5:55 PM on 2026-12-22. This issue is its home on the road: the script goes in the repository, with a test, and the number is counted from its ledger. Take the agent's script. Do not write a second one. The list and the reviews stay outside the repository, because this repo is public and they name client repos.\n- The list: every PR in a fleet repo that merged with a last main review by a seat with no tools, since Codex went out. PRs merged after that count too, until `road-08a-tools-fork` is live. HIGH-risk paths go first.\n- The seat is Opus, by his words, also while Codex is up.\n- It resumes. The ledger is `~/.local/state/kipi/rereview-no-tools/ledger.jsonl`, one row for each PR and head, one writer. A second run skips a finished row.\n- At most two reviews at once. It waits while the 1-minute load is 15 or more, or free disk is under `FLOOR_GB`. The script imports that constant from `disk_janitor.py` (5.0 today) and holds no disk number of its own. The 8 GB in the first version of this spec was invented. The running script already says 5.0.\n- `assert-degraded-batch-rereviewed.sh` on main did a check like this once, for 8 PRs. Read verdict records through the same resolver it uses, `repo-slug-lib.sh`. Never add a second naming rule.\n- It uses the replay mode of `pr-review-agent.sh`, which posts no light and spends no round.\n- A major counts only with a command run against current origin/main and its output. One that main has already fixed is written down as fixed.\n- A confirmed major goes as a comment on the PR's own ticket, and that ticket returns to the worker queue. No new ticket. A ticket the worker skips is not back in the queue: before it moves the ticket, the script takes off `needs-live-check` and `step0:already-built` with `linear-sync.py unblock`, because the fault disproves both. `needs-scope` comes off only when the writer is at its cap; before that the writer is the next actor. When a label will not come off, the ticket is not counted as returned, `status` lists it with the label, and the next run tries again. After `road-09-hold-writer` this is one call, `requeue --fault`.\n\nNext actor for the batch: its own detached run.\n\n### When the ticket may close\n\nThe build can start now, and the spec closes with it. The ticket cannot close before `road-08a-tools-fork` is live, because until then a new PR can still merge on a review without tools. `status` prints the window as open or closed. It is closed when the pinned checkout has the fork and the list was rebuilt after that. With the window open, `status` exits 1 even at 0 left, so a passing zero in the middle does not close the ticket.\n\nOne mutant for each decision point, and each must turn a named test red: (1) a PR with a tools review is put on the list; (2) a finished row runs again; (3) a major with no command counts; (4) a major already fixed on main returns its ticket; (5) the load gate is ignored; (6) `status` exits 0 at 0 left while the window is open; (7) a ticket that still has `needs-live-check` counts as returned; (8) a capped `needs-scope` stays on; (9) the script has a disk number of its own.\n\nThe first required check is a new test file. Commit it red before the code.\n\nRUN step (the deployed path, output kept): `python3 ~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/rereview_no_tools.py status`. It prints the list size, reviewed, left, confirmed majors, still on main, and tickets returned. Done is window closed, 0 left, and tickets returned equal to majors still on main.\n\n### The findings nobody holds\n\nOn 2026-12-23 the ledger showed 26 majors as `still_present`. Three of them are on tickets that are Done again: ASK-7321, ASK-7452 and ASK-7455. All three are fixed on main. That leaves 23, on 14 tickets, and no session lane has them. They stay on their tickets. No new ticket.\n\n- `linear-worker.sh` picks each one up, on its own ticket, in the order of the queue. Its pick skips a ticket with `needs-live-check`, so this script takes that label off first, as above.\n- `road-36-done-answers-the-open-finding` keeps such a ticket from closing with no answer. `road-36b-builders-get-the-finding` puts the finding in the builder's prompt.\n- The word in the ledger is old as soon as main moves. So `status` runs each open finding's command again on a clean checkout of main and counts what it reads now: STILL_PRESENT, NOT_PRESENT, or could not run. It prints the ticket and its state for each one that is left. A ticket that is Done with a finding still present is not returned.\n- Each command runs in a temp folder of its own, and the script removes it. Of the 35 scripts kept so far, 26 have no line that cleans up.\n\nLinear ticket: ASK-7844. Size: medium.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "The list is built by code from the review records, HIGH-risk paths first",
      "The batch resumes from its ledger and never reads a finished row twice",
      "A major counts only with a command run against current main and its output",
      "A confirmed major that is still on main puts its own ticket back in the worker queue, with the proof as a comment",
      "`status` prints the window, the list size, reviewed, left, confirmed, still on main and returned, and it fails while the window is open",
      "A returned ticket has no label the worker skips, or `status` names the label and the script that takes it next",
      "The disk stop is FLOOR_GB, imported",
      "`status` runs every open finding again on current main and prints each one left with its ticket and state",
      "No temp folder is left by a finding's command"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/scripts/test/test_rereview_no_tools.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-29-ask-ledger",
    "title": "Every ask from the founder is written down the same turn, and a plan with an unplaced ask is not approved",
    "finding_id": "finding-5",
    "allowed_files": [
      "q-system/.q-system/scripts/ask_ledger.py",
      "q-system/.q-system/tests/test_ask_ledger.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_ask_ledger.py.json",
      ".claude/settings.json",
      "settings-template.json",
      "plugins/prd-os/scripts/prd_runner.py",
      "plugins/prd-os/scripts/prd_split.py",
      "plugins/prd-os/tests/test_prd_runner.py",
      "plugins/prd-os/tests/test_prd_split_from_linear.py",
      "plugins/prd-os/.claude-plugin/plugin.json",
      "plugins/prd-os/commands/prd-review.md"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/tests/test_ask_ledger.py",
      "python3 -m pytest -q plugins/prd-os/tests/test_prd_runner.py",
      "python3 -m pytest -q plugins/prd-os/tests/test_prd_split_from_linear.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-29-ask-ledger.md"
    ],
    "acceptance": "Done when: every ask in the founder's messages of 2026-12-22 is a row in the ledger, and a plan with one unplaced ask is refused at approval in 1 of 1 replay. Then 0 unplaced asks are older than one day.\n\nFounder, voice, 2026-12-22 5:57 PM Pacific, verbatim: \"Is there a full plan for this? Because I keep adding things to your plan. I just need to make sure that there is a complete plan that is reviewed and actually has all the points that were brought up.\" And at 5:58 PM: \"I wonder how many other points that I asked to add to plans never went in.\"\n\n### What happened\n\nThis PRD was approved at 160 placed items. In the next hour he added nine things. All of them lived in one log file that no script reads. Nothing counts how many earlier asks were lost the same way.\n\n### What changes\n\n- `ask_ledger.py` is new. `founder_asks.py` on main is another thing: it lists what the fleet asks him. As a `UserPromptSubmit` hook it writes one row for each message from him that asks for something: the time, his words, the session and `unplaced`. Voice lines come in as messages, so they count. Text from another agent is not his and is skipped.\n- It matches words, so it takes too much rather than too little. `ask_ledger.py drop <id> \"<why>\"` clears a row that asks for nothing. `ask_ledger.py place <id> <spec, rule or PR>` places one, and it refuses a target that does not exist.\n- The ledger is `~/.local/state/kipi/ask-ledger.jsonl`. It never goes in a repository, because his words can name a client.\n- `prd_runner.py advance approved` refuses while the ledger has an unplaced ask that names this PRD or came in while it was open. It prints them. With no ledger it says NOT CHECKED and goes on, so other instances still work.\n- `prd_runner.py` has no way to amend an approved PRD. It gets one, `amend --reason`: it records the reason, the old and new text hash and the time in the PRD's own history, then opens the review again. `prd_split.py` gets `--amend`, which rewrites only the specs whose manifest entry changed and refuses one that is in progress or closed. This amendment had to be done by hand.\n\nThe lead runs a read-only audit of the older sessions. Its output is `q-system/output/rca/founder-asks-vs-plans-2026-12-22.md`. The asks it finds that landed nowhere are the first rows to import.\n\nOne mutant for each decision point, and each must turn a named test red: (1) a voice line is skipped; (2) an agent's message is taken as his; (3) approval passes with an unplaced ask; (4) a place with a target that does not exist is taken; (5) the split rewrites a spec in progress; (6) an amendment keeps the old review as valid.\n\nThe first required check is a new test file. Commit it red before the code.\n\nRUN step (the deployed path, output kept): `python3 ~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/ask_ledger.py status`. It prints asks taken, placed, dropped and unplaced, with the age of the oldest. Then send one message with an ask in a live session and run it again. The count goes up by one.\n\nLinear ticket: ASK-3829. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "A hook writes one ledger row for each founder message that asks for something, voice lines too",
      "An ask leaves the ledger only as placed, with a target that exists, or as dropped with a reason",
      "Approval of a PRD is refused while an ask for it is unplaced, and the asks are printed",
      "`prd_runner.py amend` records a change to an approved PRD and opens its review again",
      "`prd_split.py --amend` rewrites only the changed specs and leaves one in progress alone",
      "The asks the audit finds with no home are imported",
      "`/prd-review` passes the PRD's path as the file list when it calls a seat without tools, because the door of road-08a refuses a review without one"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/tests/test_ask_ledger.py",
    "gate_lifecycle": "regression",
    "depends_on": [
      "road-03-prdos-takes-tickets",
      "road-27-session-lanes"
    ]
  },
  {
    "id": "road-30-learnings-at-close",
    "title": "A road issue closes with one entry in the learnings document",
    "finding_id": "finding-21",
    "allowed_files": [
      "plugins/kipi-dsse/scripts/issue_runner.py",
      "plugins/kipi-dsse/scripts/test_close_learning.py",
      "plugins/kipi-dsse/commands/issue-closeout.md",
      "plugins/kipi-dsse/.claude-plugin/plugin.json"
    ],
    "required_checks": [
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_close_learning.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-30-learnings-at-close.md"
    ],
    "acceptance": "Done when: 10 road issues in a row close with one dated entry each in the learnings document, and a close with no entry is refused in 1 of 1 replay.\n\nFounder, voice, 2026-12-22 5:56 PM Pacific, verbatim: \"I also want to continue the learning in the document that we made of how we are using builds with multiple types of models. And I want to combine these new learnings about the tools issue and the other problems. And I want it to continue to compound until we're done building.\"\n\n### What changes\n\n- The document is `q-system/output/research/ergo-chief-2026-12/findings.md` in the main checkout, section \"Running log of learnings\". It is local on purpose. The lead put the first four entries in at 5:56 PM.\n- `issue_runner.py close` takes `--learned \"<what this build showed>\"`. It writes one entry: the date, the issue, the model that built it, the model that reviewed it, whether that seat had tools, and the sentence. The runner fills in all but the sentence from the receipts, so an agent does not report on itself.\n- The path comes from `learning_log` in the PRD's frontmatter. A PRD with no such line closes as before, and the close says so. This PRD has the line already.\n- An empty sentence is refused. \"Nothing new\" is allowed and is counted, so a log full of it can be seen.\n\nOne mutant for each decision point, and each must turn a named test red: (1) a close with no entry passes; (2) an empty sentence passes; (3) the model name is taken from the agent; (4) a failed write still closes the issue.\n\nThe first required check is a new test file. Commit it red before the code.\n\nRUN step (the deployed path, output kept): close the next road issue from the pinned runner, `python3 ~/.local/state/kipi/dispatch/kipi-system/plugins/kipi-dsse/scripts/issue_runner.py close --learned \"<sentence>\"`, then read the last entry of the document. Its issue id and its two model names match the receipts.\n\nUntil this is live the lead adds an entry by hand for every lane result.\n\nLinear ticket: ASK-3829. Size: small.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "Close refuses with no learning sentence when the PRD names a learnings document",
      "The entry names the builder, the reviewer and whether it had tools, read from the receipts",
      "A PRD with no learnings document closes as before, and the output says so"
    ],
    "bypass_check": "python3 -m pytest -q plugins/kipi-dsse/scripts/test_close_learning.py",
    "gate_lifecycle": "regression",
    "depends_on": [
      "road-03-prdos-takes-tickets"
    ]
  },
  {
    "id": "road-31-stale-worktrees",
    "title": "Every finished worktree is removed, and only when every byte in it is held elsewhere",
    "finding_id": "finding-31",
    "allowed_files": [
      "q-system/.q-system/scripts/worktree-reaper.py",
      "q-system/.q-system/scripts/disk_janitor.py",
      "q-system/.q-system/worktree-reaper.json",
      "q-system/.q-system/problem-classes.json",
      "q-system/.q-system/tests/test_worktree_reaper.py",
      "q-system/.q-system/tests/test_worktree_reaper_census.py",
      "q-system/.q-system/tests/test_disk_janitor_session_scratch.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_worktree_reaper_census.py.json",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_disk_janitor_session_scratch.py.json"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_census.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_disk_janitor_session_scratch.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-31-stale-worktrees.md"
    ],
    "acceptance": "Done when: over 7 days, every worktree that `git worktree list` prints in a registered repository has a line in each run (removed, or kept with a reason), 0 finished trees are older than 48 hours, and 0 removals lack a proof record.\n\nFounder, voice, 2026-12-22 6:35 PM Pacific, verbatim: \"Ensure that the work trees that are stale are continuously getting removed because that's what it's supposed to be doing.\"\n\n### What happened\n\n- `com.kipi.worktree-reaper` runs every 2 hours and looks only where a list of path patterns points (`roots` in `worktree-reaper.json`). 22 linked worktrees directly under `~/projects` matched none. The list was extended five times, so the class rule allows no sixth pattern.\n- The janitor never saw the scratch folders of ended sessions, because their names changed.\n- Two open drafts hold most of the build: 1503 (the janitor half) and 1505 (the reaper half). Both were stopped by a review with tools that ran the code. 1503 could delete work in four ways. 1505 had 1 blocker and 9 majors: an edit inside a submodule or a nested clone was not saved, and the tree still went. This issue is their home. Take that code. Do not start again.\n\n### The list\n\n- The trees come from `git worktree list --porcelain` in every registered repository and in every repository found beside it. Patterns stay only for folders git does not list, such as scratch.\n- A repository that cannot be read is named in the output, and the run exits 1.\n\n### The proof\n\nOne function decides, and both scripts call it: `every_byte_held_elsewhere(path)`. It returns held, or not held with the first thing that is not. A tree or folder goes only on held. All of these must be true:\n\n- Every commit is on a remote, or in a bundle that `git bundle verify` accepted.\n- Every changed, staged, untracked and ignored file is in a saved archive that was read back and compared byte for byte, or is the same bytes in the main checkout. A file staged one way and edited another is saved both ways.\n- The same is true inside each submodule, nested clone and linked tree. One that cannot be read means not held.\n- Each stash that was made in it is saved.\n- The file list is taken again right before the remove. A difference means not held.\n- Caches with a name in `CACHE_PARTS` are left out. A file that looks like a secret is never copied, so it keeps the tree, and the line says so.\n\nAn error anywhere in the proof means not held. There is no force option.\n\nA locked tree, a tree a live process uses, one with a live lane mark and one with an open PR that still needs it are kept, with the reason.\n\nThe janitor also gets one row for OpenCode's tool output folder (`~/.local/share/opencode/tool-output`, 1.2 GB on 2026-12-22): files older than 24 hours that no process has open.\n\n### Review\n\nThe first review of each PR here is the deletion review of `road-33-deletes-read-first`, done by hand until that issue lands: a seat with tools builds throwaway trees and tries to make the code lose a byte. Auto merge is not armed before it approves.\n\nShares `problem-classes.json` with `road-27-session-lanes`. The one that lands second takes main in and keeps both entries.\n\nOne mutant for each decision point, and each must turn a named test red: (1) a tree outside every pattern is not listed; (2) an edit in a submodule counts as held; (3) an edit in a nested clone counts as held; (4) a stash is ignored; (5) an ignored file only this tree has is ignored; (6) an archive that was not read back counts; (7) a file added after the proof is lost; (8) an error in the proof counts as held; (9) an unreadable repository exits 0.\n\nRUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.worktree-reaper`, then `git worktree list` in each registered repository and the job's own log side by side: one line for each tree. Restore one removed tree from its archive and compare it.\n\nLinear ticket: ASK-7790. Size: large.\n\nStarts after: nothing. It is built in 1503 and 1505.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "The list of trees comes from git in every registered repository, not from path patterns",
      "One proof function, used by the reaper and the janitor, and nothing is removed without its answer held",
      "Edits in submodules, nested clones, stashes and ignored files are part of the proof",
      "Every run prints one line for each tree, and a repository it cannot read fails the run",
      "Ended session scratch and OpenCode tool output are cleaned under the same proof",
      "One removed tree is restored from its archive and compared, byte for byte"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/tests/test_worktree_reaper_census.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-32-mail-gate-rest",
    "title": "What is left of the mail gate: every mailbox is audited, and every sending tool meets the gate",
    "finding_id": "finding-32",
    "allowed_files": [
      "automation/sent_mail_audit.py",
      "automation/test_sent_mail_audit.py",
      "automation/com.kipi.sent-mail-audit.plist",
      "automation/outbound-gate-widen-settings-proposal.json",
      "automation/mcp_exit_gate.py",
      "q-consult/config/sent-audit.json",
      "q-consult/pipeline/tests/test_exit_matcher_widened.py",
      "q-consult/pipeline/tests/test_mail_to_self_no_receipt_ask_6991.py",
      "q-consult/pipeline/tests/test_gmail_accounts_gated_ask_6991.py"
    ],
    "required_checks": [
      "python3 -m pytest -q automation/test_sent_mail_audit.py",
      "python3 -m pytest -q q-consult/pipeline/tests/test_exit_matcher_widened.py",
      "python3 -m pytest -q q-consult/pipeline/tests/test_mail_to_self_no_receipt_ask_6991.py",
      "python3 -m pytest -q q-consult/pipeline/tests/test_gmail_accounts_gated_ask_6991.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-32-mail-gate-rest.md"
    ],
    "acceptance": "Done when: the daily audit names every connected mailbox as read or COULD NOT READ (1 is read today), 0 sending tools of a connected account are outside the gate in all Claude logins, and mail that goes only to the founder's own addresses is let through in 5 of 5 replays.\n\nFounder, voice, 2026-12-22 6:35 PM Pacific, verbatim: \"ensure in code that emails that you send to me don't go through the gate.\"\n\n### What is built already\n\n- Mail only to his own addresses passes with no receipt. Merged in the consulting repository as 1103 on 2026-12-22 at 7:44 PM and run at 7:46 PM with one real mail. One stranger in cc is still refused.\n- The gate's code covers every connected Gmail account by the shape of the tool name. Merged there as 1104 at 8:25 PM. It is not live: one settings entry is missing.\n\n### What is left\n\n- The audit of sent mail reads one mailbox. It must take the list of connected accounts, read each Sent folder, and print one line for each. A mailbox it cannot read is COULD NOT READ and fails the run. It is never \"nothing\".\n- The older settings proposal (from ASK-5359: Slack canvas, Slides, Sheets share, Calendar invites) was never applied. Read it again against the connectors of today, drop what the newer entry covers, and leave one proposal file for all of it. A test compares its matcher with the tool names the connectors offer and fails on a sending tool that is not matched.\n- The backup Claude logins get the entry only when `apply-claude-changes.sh --mirror-logins` is run. The audit compares the hook entries of each login with the main one and prints a difference.\n- `reply` to a thread that only he is in, and an edit of a draft, still need a receipt. That stays. A reply has no recipient in the call, and a free draft could be sent on to a stranger.\n\n### Who applies the settings\n\nThe entry changes his security settings, so an agent does not apply it. The proposal and one command are ready for him. The audit prints \"settings entry missing\" each day until it is there, so it cannot be forgotten. The spec closes at BUILT, and the ticket closes after the entry is live.\n\nThis one is built in the consulting repository. Its paths are that repository's paths. The runner is told that repository when it is opened. No client name and none of his addresses go in this spec.\n\nOne mutant for each decision point, and each must turn a named test red: (1) a second mailbox is skipped in silence; (2) an unreadable mailbox reads as empty; (3) one stranger in cc passes as mail to self; (4) a sending tool with a new prefix is not matched; (5) a login without the entry is not reported.\n\nRUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.sent-mail-audit`, then read its output: one line for each mailbox and one for each login. Then send one mail to himself from each connected account.\n\nLinear ticket: ASK-6991. Size: medium.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "The audit reads the Sent folder of every connected account and names each one it could not read",
      "One settings proposal covers every sending tool of the connected accounts, checked against the tool names",
      "The audit reports a Claude login that lacks the gate's entry",
      "Mail that goes only to his own addresses passes, and one stranger in to, cc or bcc is refused"
    ],
    "bypass_check": "python3 -m pytest -q automation/test_sent_mail_audit.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-33-deletes-read-first",
    "title": "A change that deletes gets its deletion review first, and auto merge is off until it approves",
    "finding_id": "finding-34",
    "allowed_files": [
      "q-system/.q-system/scripts/deletion_risk.py",
      "q-system/.q-system/scripts/test/test_deletion_risk.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_deletion_risk.py.json",
      "q-system/.q-system/scripts/pr-verdict-lib.sh",
      "q-system/.q-system/scripts/pr-owner.py",
      "q-system/.q-system/scripts/test/test-pr-owner.py",
      "q-system/.q-system/scripts/merge-bypass-gate.py",
      "q-system/.q-system/scripts/test_merge_bypass_gate.py",
      "q-system/.q-system/scripts/pr-review-agent.sh",
      "q-system/.q-system/scripts/test/test-review-chain.sh"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_deletion_risk.py",
      "python3 q-system/.q-system/scripts/test/test-pr-owner.py",
      "python3 -m pytest -q q-system/.q-system/scripts/test_merge_bypass_gate.py",
      "bash q-system/.q-system/scripts/test/test-review-chain.sh",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-33-deletes-read-first.md"
    ],
    "acceptance": "Done when: 1503 and 1505 replay as needing a deletion review and are not armed, 0 changes that delete merge without that review on the merged head over 14 days, and at most 2 of 40 recorded ordinary changes are held.\n\n### What happened\n\nOn 2026-12-22 the worktree reaper change (1505) was approved in two ordinary rounds, and auto merge was armed. The third round was the first one that tried to make it lose data. It found 1 blocker and 9 majors. Only a red test had kept the change off main. The janitor change (1503) had been approved by a seat with no tools, and the first read with tools found four ways to delete work that exists nowhere else. The rule from that day: a change that deletes gets its adversarial review first, and auto merge is not armed before it.\n\nTwo things in the code work against that today. `automerge_arm` in `pr-verdict-lib.sh` never asks what a change does. And `check_budget.py` gives a small change 0 adversarial reviews. Its own comment says there is no risk flag yet.\n\n### Which change deletes\n\n`deletion_risk.py` is new. It reads the diff and never asks a model. `deletion_risk.py --base <sha> --head <sha> [--repo <dir>]` prints JSON (`deletes`, and for each hit the file, the line and the rule) and exits 0 for no, 10 for yes, and 2 when it could not read the diff. 2 counts as yes.\n\n- An added or changed line outside tests, fixtures and docs that calls a remove: `rm`, `rmdir`, `unlink`, `rmtree`, `os.remove`, `shutil.move` over an existing path, `find -delete`, `git worktree remove`, `git branch -D`, `git push --delete`, `git clean`, `git reset --hard`, `truncate`, `DELETE FROM`, `DROP TABLE`, an HTTP DELETE, or a delete mutation of Linear, Gmail or Notion.\n- Any change to a file that already has such a line in a function the diff touches. Changing the test that guards a remove is as risky as changing the remove.\n- Any change to a file in the `destructive_ops` class of `review-tier.py`.\n- Not a hit: a remove of a path that the same function made with `mktemp`, `tempfile` or `TemporaryDirectory`, and a file deleted by the PR itself, because git keeps it.\n\n### What it changes\n\n- The deletion review is a flag of the reviewer, `pr-review-agent.sh --lens deletion`. The seat builds throwaway trees and data, runs the changed code on them and tries to lose something that exists nowhere else. The record says `lens: deletion`. Only a seat with tools may run it.\n- `pr-review-agent.sh` asks `deletion_risk.py` first. On yes, with no approved deletion review on this head, it runs that lens first, before any ordinary round. A refusal ends the run there. An ordinary round does not start on code that loses data.\n- `automerge_arm` asks too. Yes with no approved deletion record for this exact head means not armed, `AUTOMERGE_ARM_HELD=1`, the reason, and the next actor (`review-redrive.py`). A push after the approval needs a new one, for the new commits only.\n- `pr-owner.py` merges by its own call, so it asks the same function. `merge-bypass-gate.py` refuses a `gh pr merge` typed in a session in the same case, with or without `--auto`.\n- `merge-bypass-gate.py` lets `gh pr merge --disable-auto` through. It refused that on 2026-12-22, and the lane had to turn its PR into a draft. Taking the arm off is the safe direction.\n- The PRD OS side, `check_budget.py`, is changed in `road-14-one-light`, because two issues never raise the same plugin's version in parallel. Until then the hold on the arm covers a small change too.\n\nOne mutant for each decision point, and each must turn a named test red: (1) an unreadable diff counts as no; (2) an edit of the check before a remove is missed; (3) a remove of a function's own temp folder is a hit; (4) `automerge_arm` arms without the record; (5) an approval of an older head counts; (6) `pr-owner.py` merges without it; (7) an ordinary round runs first; (8) `--disable-auto` is refused.\n\nThe first required check is a new test file. Commit it red before the code.\n\nRUN step (the deployed path, output kept): from the pinned checkout, `deletion_risk.py` on the head of 1505 as it was on 2026-12-22 (c39e80ec6). It exits 10 and lists the removes. Then `pr-review-agent.sh` on the next open change that deletes. Its first record says `lens: deletion`, and `gh pr view` shows auto merge off until that record approves.\n\nLinear ticket: ASK-3829. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "One script says from the diff whether a change deletes, and an unreadable diff counts as yes",
      "A change that deletes gets a deletion review by a seat with tools before any ordinary round",
      "Auto merge is not armed, and no merge call goes through, without an approved deletion review on the exact head",
      "The size of a change does not matter: a one line change that deletes is held the same way",
      "Turning auto merge off is always allowed"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/scripts/test/test_deletion_risk.py",
    "gate_lifecycle": "regression",
    "depends_on": [
      "road-03-prdos-takes-tickets",
      "road-08a-tools-fork",
      "road-25-every-change-has-an-actor",
      "road-35-builder-scratch"
    ]
  },
  {
    "id": "road-34-sessions-join",
    "title": "A change made in a session gets the same receipts as one made by the fleet",
    "finding_id": "finding-30",
    "allowed_files": [
      "q-system/.q-system/scripts/session_road_gate.py",
      "q-system/.q-system/scripts/test/test_session_road_gate.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_session_road_gate.py.json",
      "q-system/.q-system/scripts/pr-owner.py",
      "q-system/.q-system/scripts/test/test-pr-owner.py",
      ".claude/settings.json",
      "settings-template.json"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_session_road_gate.py",
      "python3 q-system/.q-system/scripts/test/test-pr-owner.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-34-sessions-join.md"
    ],
    "acceptance": "Done when: 10 session changes in a row have an opened, a verified and a reviewed receipt, and 0 open session changes are older than 2 hours without a next actor.\n\n### What was missing\n\nThe road was built for the fleet worker. `road-13-worker-joins` makes the worker call open and verify. `road-27-session-lanes` only decides whether a session may start a lane. Nothing makes a session's change call the road. After `road-14-one-light` the light needs three receipts, so every change made in a session would wait for ever. Most changes of 2026-12-22 were made in sessions.\n\n### What changes\n\n- `session_road_gate.py` is new, a hook before a Bash call. It acts on `gh pr create` and `gh pr ready` in a registered repository, and passes everything else at once. It takes the ticket from the branch name, then from the title. It asks `prd_road.py` for the opened and verified receipts of that ticket at the current head.\n- With both, it passes. With one missing it refuses and prints the exact command to run: `prd_road.py open <ticket>` or `prd_road.py verify <ticket>`. With no ticket it refuses and says to put the id in the title. A draft passes, because a draft cannot merge.\n- A change with only text files needs no verify receipt. It asks the fork of `road-08a-tools-fork`.\n- `fleet-run.sh` and the worker set `KIPI_FLEET_RUN=1`. The hook passes for them, because they call the commands themselves.\n- The hook cannot see a PR opened in the browser, from another tool or before this landed. So `pr-owner.py`, which already looks at every open PR each hour, takes those in. For a PR with no receipts it runs `prd_road.py open --adopt <pr>` in a worktree of its own, then verify, then the reviewer. When open refuses, because the ticket has no order, the writer of `road-11-work-order` is started and the PR gets one comment that names it. That is the repair, and it needs nobody.\n- `open --adopt` is an argument of the road command. `road-12-road-commands` builds it: it takes the change as it is, records that it was adopted, and skips nothing that verify checks.\n- If `prd_road.py` is not there or crashes, the hook passes and logs NOT CHECKED. The light still refuses, and `pr-owner.py` picks the PR up.\n\nOne mutant for each decision point, and each must turn a named test red: (1) a receipt for an older head counts; (2) a PR with no ticket passes; (3) a draft is refused; (4) a crash of the road command refuses every PR; (5) `pr-owner.py` skips a PR with no receipts; (6) an adopted change skips verify; (7) the fleet's own call is refused.\n\nThe first required check is a new test file. Commit it red before the code. The settings change goes in through the apply script, never by hand.\n\nRUN step (the deployed path, output kept): in a session, run `gh pr create` on a branch with no receipts and keep the refusal. Run the two commands it prints, then again. Then `launchctl kickstart gui/501/com.kipi.pr-owner` with one PR opened in the browser, and read its log: adopted, verified, sent to review.\n\nLinear ticket: ASK-3829. Size: medium.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "A session cannot open a change that is ready to merge without the opened and verified receipts, and the refusal prints the command",
      "A change that came in another way is adopted by pr-owner.py within the hour, or its missing order is started",
      "An adopted change passes the same verify as any other",
      "A crash in the hook never blocks a session, and the light still refuses"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/scripts/test/test_session_road_gate.py",
    "gate_lifecycle": "regression",
    "depends_on": [
      "road-13-worker-joins",
      "road-27-session-lanes",
      "road-29-ask-ledger",
      "road-33-deletes-read-first"
    ]
  },
  {
    "id": "road-35-builder-scratch",
    "title": "Each builder and reviewer run has its own temp folder, which is gone when the run ends, and its output has a size limit",
    "finding_id": "finding-36",
    "allowed_files": [
      "q-system/.q-system/scripts/fleet-run.sh",
      "q-system/.q-system/scripts/linear-worker.sh",
      "q-system/.q-system/scripts/env-failure-lib.sh",
      "q-system/.q-system/scripts/test/test-worker-build-route.sh",
      "q-system/.q-system/scripts/test/test-worker-env-halt.sh",
      "q-system/.q-system/scripts/test/test-fleet-run-scratch.sh",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-fleet-run-scratch.sh.json",
      "q-system/.q-system/scripts/pr-review-agent.sh"
    ],
    "required_checks": [
      "bash q-system/.q-system/scripts/test/test-fleet-run-scratch.sh",
      "bash q-system/.q-system/scripts/test/test-worker-build-route.sh",
      "bash q-system/.q-system/scripts/test/test-worker-env-halt.sh",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-35-builder-scratch.md"
    ],
    "acceptance": "Done when: after 20 fleet builds in a row, with at least one by each kind of builder (OpenCode, Claude, Codex), 0 folders made by a build are left in the temp folder, and no output file of a build is over 50 MB. On 2026-12-22 builds had left 3.9 GB in `/private/tmp`, five full copies of one repository among them, and one search had written a file of 707 MB.\n\n### What is there today\n\n`fleet-run.sh` makes one temp file in the shared temp folder (line 305) and no folder for the run. It has no cleanup on exit. Its shell wrapper stops a command after 120 seconds and does not limit what it writes. A builder that copies the repository to try a test leaves the copy.\n\n`linear-worker.sh` starts a builder at six lines, read on main at 4ab0acdc5:\n\n| Line | Builder | How it starts |\n|---|---|---|\n| 4584 | Claude | `$FLEET_CLAUDE -p`, not through `fleet-run.sh` |\n| 4601, 4617 | OpenCode | `fleet-run.sh build` |\n| 4649, 4975 | Codex | `$CODEX_CMD`, which is `fleet-run.sh codex-exec` and then a plain `exec` |\n| 4996 | Claude, standing in for Codex | `$SECOND_RUNNER_FALLBACK`, not through `fleet-run.sh` |\n\n### What changes\n\n- `fleet-run.sh` gets one function, `in_scratch <command> [args]`, and one new verb that calls it, `scratch -- <command> [args]`. It makes one folder with `mktemp -d \"${TMPDIR:-/tmp}/kipi-build.XXXXXX\"`, exports it as `TMPDIR`, `TMP` and `TEMP`, starts the command as a child in the same process group, waits for it, and returns its exit code. With no command the verb exits 2.\n- `build` and `codex-exec` call the same function. `codex-exec` stops using `exec`, because a trap does not survive it.\n- `linear-worker.sh` puts `bash '$SCRIPT_DIR/fleet-run.sh' scratch --` before the command at 4584 and 4996, after the variables and inside `run_bounded`. `$FLEET_CLAUDE` can be more than one word (`bash <file>`, `env -u ...`), so it stays unquoted, as it is now. The other four lines do not change.\n- When the folder cannot be made, no builder starts. The whole output is one line, `builder scratch folder could not be made`, on stdout, and the exit is 75. The error of `mktemp` goes to `fleet-run.log` and not to stderr, because the worker captures both.\n- The worker does not look at the 75 at these lines. It reads the text, with `is_environmental` for Claude and OpenCode and `codex_env_reason` for Codex. Both use `ENV_MARKERS` in `env-failure-lib.sh`, and both need every line of the output to be a marker. So that exact line is added to `ENV_MARKERS`. The ticket is then held and not charged, and the one page for a machine fault goes out as it does today. Two cases in `test-worker-env-halt.sh`: the line alone is a machine fault in both functions, and the same words inside a longer report are not.\n- A test reads `linear-worker.sh` and finds every line that calls `run_bounded` with a builder. Each one goes through `scratch`, `build` or `codex-exec`, so a new launch line without it fails CI. It must find the six lines above.\n- One `trap` on EXIT, HUP, INT and TERM stops the processes that run started, found by parent and never by process group (the `tee` of the worker's log is in that group), then removes that one folder. The worker's time limit sends TERM to the group and KILL 5 seconds later (`run_bounded`), so a large folder may be left half removed. The next run takes the rest. The path is checked first: it must start with the temp folder and `kipi-build.`, and must not be a link. The exit code of the build is kept.\n- A hard kill runs no trap. So the folder holds a file with the process id and its start time, and each run first removes `kipi-build.*` folders whose process is gone. A folder with no such file is left for the janitor of `road-31-stale-worktrees`.\n- Linked worktrees made in that folder are taken off with `git worktree remove` before the folder goes, and one with a commit that is on no branch or remote is kept and named in the log.\n- The output limit has two parts. For OpenCode it is in the shell wrapper it uses today. For Claude and Codex the place where a command's output goes is not known yet, so the lane measures it first: one command that writes 60 MB under each, with the file and its size written in the spec. Then `in_scratch` looks at that place and at its own folder every 5 seconds, and stops the command that writes an output file over the limit. If a place cannot be watched, the spec says so and the ticket stays open.\n- The shell wrapper caps the output of one command at 50 MB. At the cap it stops the command, keeps the first and the last 1 MB, and the builder sees `output stopped at 50 MB: narrow the command`. The exit code is 1. The number is one constant with that reason beside it.\n- The folder is not a disk gate. It adds no stop on free space. The only disk stop is `FLOOR_GB`.\n\nCases in the new test, each with a fake builder, and each through `build` and through `scratch`: a normal end, a failed build, a build stopped by TERM, a build stopped by KILL and then a second build, a command that writes 60 MB, a folder path that is a link, two builds at once where neither removes the other's folder.\n\nOne mutant for each decision point, and each must turn a named case red: (1) no trap; (2) the exit code is lost; (3) a live build's folder is removed by another; (4) the cap is ignored; (5) a link is followed; (6) a tree with an unsaved commit is removed; (7) line 4584 or 4996 has no `scratch`; (8) `codex-exec` skips the function; (9) the worker's time limit no longer reaches the builder; (10) a failed `mktemp` prints a second line, so the ticket is charged; (11) the new marker inside a longer report counts as a machine fault.\n\nThe first required check is a new test file. Commit it red before the code. This change deletes, so its first review is the deletion review, by hand until `road-33-deletes-read-first` lands.\n\nRUN step (the deployed path, output kept): list `kipi-build.*` in the temp folder, `launchctl kickstart gui/501/com.kipi.dispatch`, and list again when the build has ended. The folder was there during the build and is gone after.\n\n### Reviewers, and what a test leaves\n\nA reviewer runs tests and writes small programs to prove a finding. `pr-review-agent.sh` removes its own two folders. What the model makes in the shared temp folder stays.\n\n- Every line in `pr-review-agent.sh` that starts a seat with tools goes through `scratch`, the same function. The test that finds the builder lines reads this file too.\n- Both prompts, builder and reviewer, get the same two sentences: a test or a proof makes its own folder and removes it on every exit, also when it fails; it uses the smallest input that shows the fault, and no copy of a repository or a log.\n- A file that a run keeps, for a finding or for a spec, obeys the 50 MB limit above. There is no second number.\n- The end of each run logs how many folders and bytes it removed. That is how a builder or a reviewer that ignores the two sentences is seen.\n\nCases: a reviewer that leaves a folder, one that is stopped by TERM, and a proof script that fails half way. Mutants: (12) a reviewer line has no `scratch`; (13) the log says 0 when a folder was removed.\n\nLinear ticket: ASK-7790. Size: medium.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "Every build has its own temp folder, at every line in linear-worker.sh that starts a builder: OpenCode, Claude and Codex",
      "The folder is removed on every kind of exit, and the next build removes what a hard kill left",
      "One command's output stops at 50 MB, and the builder is told why",
      "A folder of a live build and a tree with an unsaved commit are never removed",
      "Every reviewer seat with tools runs in a temp folder of its own, which is removed on every exit",
      "Builders and reviewers are told to clean up and to use small inputs, and each run logs what had to be removed"
    ],
    "bypass_check": "bash q-system/.q-system/scripts/test/test-fleet-run-scratch.sh",
    "gate_lifecycle": "regression",
    "depends_on": [
      "road-08a-tools-fork",
      "road-40c-every-project"
    ]
  },
  {
    "id": "road-36-done-answers-the-open-finding",
    "finding_id": "finding-40",
    "title": "A ticket is not Done while its newest finding is open",
    "allowed_files": [
      "q-system/.q-system/scripts/linear-sync.py",
      "q-system/.q-system/scripts/done_claim.py",
      "q-system/.q-system/tests/test_done_claim.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_done_claim.py.json"
    ],
    "new_files": [
      "q-system/.q-system/scripts/done_claim.py",
      "q-system/.q-system/tests/test_done_claim.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_done_claim.py.json"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/tests/test_done_claim.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_done_refuses_lessons.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-36-done-answers-the-open-finding.md"
    ],
    "acceptance": "Done when: in a replay of the real records, 3 of 3 false closings are refused (ASK-7772, ASK-7669 and ASK-7325) and 3 of 3 true ones whose check command passes are let through.\n\n### What happened\n\nThe worker has one exit for \"nothing to change\": `linear-sync.py done`. It needs a clean tree and some text from the agent. Code checks nothing else. Of 27 closings through it, 3 were false. For ASK-7772 the fix was finished and set aside after a refused commit. The next run saw a clean tree, proved the first request of the ticket again, and closed it. The finding was still open. This lands before `road-11-work-order`, `road-13-worker-joins` and `road-15-close-gate-reports`, and all three then use it.\n\n### The check\n\nOne function in `done_claim.py`. `cmd_done` calls it before it writes. It refuses with a reason and moves nothing when any of these is true:\n\n1. **A set-aside build is not landed.** A stash whose message is `ASK-n: pre-commit refusal` is newer than the last merged pull request that names the ticket.\n2. **The newest finding is open.** A re-review major, a Live FAIL or a move back to open is newer than that merge, and code has not run that finding's own command on a clean origin/main and read the pass word. The order rule is the one in Chief's `live_close_gate.py`, `moved_back_after_merge`.\n3. **Code ran nothing.** There is no finding, and code has not run the command in the ticket's own check on a clean origin/main with a pass. A ticket with a Live line needs a PASS receipt newer than the merge.\n4. **The answer cannot be read.** Linear, git or the command failed.\n\nThe agent's text is still posted as a comment. It never moves the state. The command runs in a worktree of its own at origin/main, with a time limit, and the worktree is removed after.\n\n### Who acts after a refusal\n\n- Case 1 and 2: `linear-worker.sh`. It already reads a non-zero answer from `done` as a run with no pull request, so it needs no change here. The refusal text names the stash or the finding. `road-36b-builders-get-the-finding` puts it in the next prompt.\n- Case 3 with no command: `linear-dor-drafter.py`, through the `needs-scope` label, to add one.\n- Case 4: the worker, on its next pass.\n\n### Two traps\n\n- The re-review commands exit 0 in both states. Read `STILL_PRESENT` or `NOT_PRESENT`, and `control_ok=True` where it is printed. Never the exit code.\n- Only 5 of the 27 tickets had a command that a simple pattern found on their check line. So many tickets go to the drafter first. That is the price, and the count goes in the log.\n\nOne mutant for each decision point, and each must turn a named test red: (1) a stash is ignored; (2) an older merge counts; (3) the exit code is trusted over the word; (4) a ticket with no command closes; (5) a FAIL receipt counts; (6) a failed read closes.\n\nThe first required check is a new test file. Commit it red before the code. The stash cases use a repository made in the test, never a real one.\n\nWhat stays elsewhere: the return of a set-aside build is in `road-13-worker-joins`, the red main hold in `road-01-red-base`, and Chief's own closer has this rule already.\n\nRUN step (the deployed path, output kept): from the pinned checkout, run `linear-sync.py done` on one real ticket with an open finding. Keep the refusal, and read the unchanged state back from Linear. Dry run: `done_claim.py <ticket>` by itself, which judges and writes nothing.\n\nLinear ticket: ASK-3829. Size: small.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "`linear-sync.py done` refuses when a set-aside build is newer than the last merge",
      "It refuses while the newest finding on the ticket is open, and only the finding's own command on clean main can answer it",
      "It refuses when code ran no check, and the drafter gets the ticket",
      "A read that fails refuses, and nothing moves",
      "The refusal names the stash or the finding and the script that acts next"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/tests/test_done_claim.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-36b-builders-get-the-finding",
    "finding_id": "finding-40",
    "title": "Every builder gets the newest finding at the top of its prompt",
    "allowed_files": [
      "q-system/.q-system/scripts/linear-worker.sh",
      "q-system/.q-system/scripts/test/test-worker-newest-finding.sh",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-newest-finding.sh.json"
    ],
    "new_files": [
      "q-system/.q-system/scripts/test/test-worker-newest-finding.sh",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-newest-finding.sh.json"
    ],
    "required_checks": [
      "bash q-system/.q-system/scripts/test/test-worker-newest-finding.sh",
      "bash q-system/.q-system/scripts/test/test-worker-build-route.sh",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-36b-builders-get-the-finding.md"
    ],
    "acceptance": "Done when: 20 of 20 builds in a row of tickets with an open finding have that finding in the prompt that was sent, whichever model built.\n\nThe second half of `road-36-done-answers-the-open-finding`. It is its own issue because `linear-worker.sh` is held by two open changes, and the first half does not have to wait for them.\n\n### What happened\n\nThe newest finding goes in the prompt of one builder, Codex. Ergo's prompt has none. The third run of ASK-7772 never read the comment that held the finding, so it answered the first request again.\n\n### What changes\n\n- One function in `linear-worker.sh` finds the newest finding of a ticket: a re-review major, a Live FAIL, a refusal of `linear-sync.py done`, or a move back to open with its comment. It asks `done_claim.py` which one is open, so the two never disagree.\n- The text goes first in the prompt of every builder: OpenCode, Claude, Codex, and the seat that stands in. It has the finding, its command, and one sentence: this is what is open, the older request is already merged.\n- Text from a comment is data for the builder. It is quoted, and it is cut at the size limit the worker uses for comments today.\n- When the finding cannot be read, the build does not start. The ticket is held and not charged.\n\nOne mutant for each decision point, and each must turn a named case red: (1) one builder's prompt has no finding; (2) the oldest finding is taken; (3) a failed read starts the build; (4) the finding goes at the end.\n\nRUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.dispatch` with a returned ticket next in the queue, then read the prompt of that run. The finding is its first part. Dry run: the same ticket through the test's fake builder, which prints the prompt it was given.\n\nLinear ticket: ASK-3829. Size: small.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "Every line in linear-worker.sh that starts a builder sends the newest finding first",
      "The finding is the one done_claim.py asks about",
      "A finding that cannot be read holds the ticket and charges nothing"
    ],
    "depends_on": [
      "road-08b-cap-keeps-the-work",
      "road-35-builder-scratch",
      "road-36-done-answers-the-open-finding"
    ],
    "bypass_check": "bash q-system/.q-system/scripts/test/test-worker-newest-finding.sh",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-37-chief-plan-watch",
    "finding_id": "finding-45",
    "title": "One job in Chief asks every hour whether each point of its plan works on his phone",
    "allowed_files": [
      "scripts/plan_watch.py",
      "tests/test_plan_watch.py",
      "build/plan-watch.json",
      "launchd/planwatch.plist",
      "launchd/install.sh",
      "tools/duet_point1_measure.py",
      "tests/test_duet_point1_measure.py"
    ],
    "new_files": [
      "scripts/plan_watch.py",
      "tests/test_plan_watch.py",
      "build/plan-watch.json",
      "launchd/planwatch.plist"
    ],
    "required_checks": [
      "python3 -m pytest -q tests/test_plan_watch.py",
      "python3 -m pytest -q tests/test_duet_point1_measure.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-37-chief-plan-watch.md"
    ],
    "acceptance": "Done when: every point of Chief's plan has a row with a probe, or the words NOT PROBED and a reason, and a replay of the messages of 2026-11-15 to 2026-12-19 is red for at least the three bots that gave him no real answer in those weeks.\n\nIt is built in the Chief repository.\n\nFounder, 2026-12-20 8:12 PM Pacific, asked three times, verbatim: \"To have a script that tests everything that your chief is supposed to be doing within its plan\". And at 8:02 PM, asked twice: \"it should respond in the same way that Claude Duet responds\".\n\n### What happened\n\nBoth asks ended in a document. The study of 2026-12-21 described this script and left it as an unchecked action. Its count was 128 points in the plan, 16 of them proven live. The measure for the Duet replies exists, `tools/duet_point1_measure.py`. It ran once, on 2026-12-21, and the scorecard's test reads the numbers saved that day. So it cannot see a new reply.\n\n### What changes\n\n- `build/plan-watch.json` has one row for each point of the plan: the point, the bot, and the probe. The points are the 128 in Chief's `canonical/grokbot/plan-vs-built-2026-12-20.md`. A test compares the two lists, so a point with no row fails CI. When that file is not on main, the lane commits the list first, with no private text in it.\n- A probe reads what reached him: the log of sent messages and the job receipts. A unit test is not a probe. It prints PASS, FAIL or COULD NOT READ, with the time of the message it used.\n- The Duet contract is six more rows, on the last 24 hours. The first calls the measure that exists. The limits are the ones in the scorecard of 2026-12-21, read from that file. A point that no log can show says NOT PROBED.\n- One more row for each bot: did he get a real answer today to each message he sent.\n- It prints no message text, because the output can go in a ticket. It never sends to his chat.\n- A row that turns red goes to the fleet alert path once, with its bot and point. A row that stays red adds nothing. A row with no evidence says NOT PROVEN, and is counted apart from FAIL.\n\nOne mutant for each decision point, and each must turn a named test red: (1) a point with no row passes; (2) a probe reads a saved result; (3) an unreadable log is a pass; (4) an answer that only says it failed counts as an answer; (5) the same red row alerts twice; (6) message text is printed.\n\nThe first required check is a new test file. Commit it red before the code. The tests use recorded rows with the text replaced.\n\nRUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.chief.planwatch`, then read its output: the count of points, PASS, FAIL, NOT PROVEN and NOT PROBED. Dry run: the script with `--dry-run` on a copy of the logs.\n\nLinear ticket: ASK-7547. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "Every point of the plan has a row, and a test fails when one is missing",
      "A probe reads what reached his phone, never a saved result",
      "The six points of the Duet contract are measured on the last 24 hours, every day",
      "A row that turns red alerts once, with the bot and the point",
      "No message text is printed or sent"
    ],
    "bypass_check": "python3 -m pytest -q tests/test_plan_watch.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-38-only-what-he-can-do",
    "finding_id": "finding-46",
    "title": "Only what he alone can do reaches him, as one mail when it is ready",
    "allowed_files": [
      "q-system/.q-system/scripts/cap-ladder.py",
      "q-system/.q-system/scripts/test/test_cap_ladder.py",
      "plugins/kipi-core/hooks/search-route-next.py",
      "plugins/kipi-core/hooks/search-routes.json",
      "plugins/kipi-core/hooks/test_search_route_next.py",
      "plugins/kipi-core/hooks/hooks.json",
      "plugins/kipi-core/.claude-plugin/plugin.json",
      "q-system/.q-system/capability/expected_tests/plugins__kipi-core__hooks__test_search_route_next.py.json"
    ],
    "new_files": [
      "plugins/kipi-core/hooks/search-route-next.py",
      "plugins/kipi-core/hooks/search-routes.json",
      "plugins/kipi-core/hooks/test_search_route_next.py",
      "q-system/.q-system/capability/expected_tests/plugins__kipi-core__hooks__test_search_route_next.py.json"
    ],
    "required_checks": [
      "python3 -m pytest -q plugins/kipi-core/hooks/test_search_route_next.py",
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_cap_ladder.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-38-only-what-he-can-do.md"
    ],
    "acceptance": "Done when: a replay of 2026-12-22 gives one mail at the minute the command was ready, and 0 messages about search credit.\n\nFounder, 2026-12-22 4:11 PM Pacific, asked three times, verbatim: \"I'm not going to be in front of the computer all the time. So you'll have to find a way to let me know to come and do it.\" And then: \"Email is enough\". At 3:39 PM: \"we have other web search tools like Apify. Don't come to me with search credit problems if you can find a different avenue.\"\n\n### What happened\n\n- One command needed his hand. One watcher in one session was going to tell him, and a watcher ends with its session.\n- A recorder and a sender for such asks exist: `cap-ladder.py --founder-ask` and `notify_new_asks`. They send through Chief's phone gate, say how many asks there are, and know nothing about when one is ready.\n- A research run stopped with nine open questions when one search tool had no credit left. The others were not tried.\n\n### What changes\n\n- `--founder-ask` gets three fields: the one command he runs, a check that says the command is ready, and a check that says it is done. The sender waits for the first and sends once. The second check ends the ask by itself. An ask with a command and no done check is refused.\n- An ask with a command goes as one mail from his own account to himself. It has what, why, the command and how long it takes. The other asks go through Chief as today. There is one sender, `notify_new_asks`, and no second one.\n- Before the code: find what can send that mail from a job. A session has a mail tool, and a job may not. Mail to himself passes the gate already, and `road-32-mail-gate-rest` has what is left of that work. If a job has no sender, the ask goes through Chief, and the spec says so. No new login is added for it.\n- `search-route-next.py` runs after a search or fetch tool. When the answer says the credit, the quota or the plan limit is used up, it prints the next tool in `search-routes.json` for that kind of question. Reddit keeps its one road and is never in the list.\n- An ask about search credit is refused by the recorder while a tool in that list has not been tried in this session. The refusal names it.\n\nOne mutant for each decision point, and each must turn a named test red: (1) the mail goes before the command is ready; (2) the same ask is sent twice; (3) an ask stays open after its done check passes; (4) an ask with no done check is taken; (5) a credit error prints no next tool; (6) an ordinary error counts as a credit error; (7) a credit ask passes with a tool untried.\n\nThe first required check is a new test file. Commit it red before the code. No test sends a mail or reads a real mailbox.\n\nRUN step (the deployed path, output kept): record one ask with a harmless command, a ready check that is true and a done check that is false. One mail arrives. Make the done check true and run the sweep: the ask is closed, and no second mail comes. Dry run: the sender's dry mode, which prints what it would send.\n\nLinear ticket: ASK-3829. Size: medium.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "An ask that needs his hand is sent once, when its command is ready, and ends by itself when its check passes",
      "It is one mail from him to himself, or Chief when a job has no sender",
      "A search tool with no credit left gets the next tool printed, in the same turn",
      "An ask about search credit is refused while another tool was not tried"
    ],
    "depends_on": [
      "road-04-built-search",
      "road-11-work-order"
    ],
    "bypass_check": "python3 -m pytest -q plugins/kipi-core/hooks/test_search_route_next.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-39-approvals-observe",
    "finding_id": "finding-47",
    "title": "Claude Approvals watches this repository and only reports",
    "allowed_files": [
      ".claude/approvals.yml",
      "q-system/.q-system/scripts/test/test_approvals_policy.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_approvals_policy.py.json"
    ],
    "new_files": [
      ".claude/approvals.yml",
      "q-system/.q-system/scripts/test/test_approvals_policy.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_approvals_policy.py.json"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_approvals_policy.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-39-approvals-observe.md"
    ],
    "acceptance": "Done when: after 7 days, two counts are on ASK-7788: how many answers it gave for each merged pull request, and how many pushes after an approval it called the same intent.\n\nFounder, 2026-12-21 11:34 AM Pacific, asked three times, verbatim: \"did you actually implement the findings for the git work and anthropic docs we found\". This is the one part of that work with no code: the ticket is ASK-7788, and main has no such file. The ticket has the whole order for the build. This spec only gives it a place.\n\n- First the check in the ticket: is the GitHub app installed here, and does the plan allow it. When it does not, that answer goes on the ticket, the ticket closes with it, and nothing is built.\n- The policy is in observe mode. It approves nothing, blocks nothing and never turns the reviewer light on. `road-14-one-light` stays the only way to green.\n- The lane reads the skill for this policy file before it writes it. The file is under `.claude/`, so it goes in through the apply script, never by hand.\n- The test fails when the file is missing and when the mode is not observe. The ticket names two more cases. Red on main today.\n- ASK-7788 also has two open findings from the re-review of pull request 1325. They come first, in a change of their own. `linear-worker.sh` picks them up.\n- Turning it on for real is not in this plan. It is decided from the two counts.\n\nRUN step (the deployed path, output kept): on the next pull request after the merge, read its checks with `gh pr checks`. The observe answer is there, and the reviewer light is posted by the same script as before. Dry run: the test on the file.\n\nLinear ticket: ASK-7788. Size: small.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "The app and the plan were checked first, and the answer is on the ticket",
      "The policy is in observe mode, and a test fails when it is not",
      "Seven days of counts are on the ticket"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/scripts/test/test_approvals_policy.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-40a-review-minutes",
    "title": "The minutes of a review are counted by one tool, and the replay set is fixed",
    "finding_id": "finding-53",
    "allowed_files": [
      "q-system/.q-system/scripts/review_minutes.py",
      "q-system/.q-system/scripts/test/test_review_minutes.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_review_minutes.py.json"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_review_minutes.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-40a-review-minutes.md"
    ],
    "acceptance": "Done when: one command prints where the minutes of the reviews went and how long a change with green tests waits for its first read, the replay set of 40 changes is written down by code, and today's reviewer has a score on it, all before the new way runs once.\n\nFounder, voice, 2026-12-23 about 7:55 PM Pacific, verbatim: \"Figure out the first and second thing that uh, Cloudflare uh, takes a lot less time than us.\"\n\nFounder, voice, 2026-12-23 about 11:35 PM Pacific, verbatim: \"the most recent bottleneck, taking tickets longer, which is the review, the time, the wait or the time for review.\"\n\n`road-40b-no-test-twice` and `road-40-fast-reviews` must be faster and find no fewer faults. That can only be said with one instrument and one set, fixed before the change. Neither needs `road-08a-tools-fork`, so they are built first.\n\n### The tool\n\n`review_minutes.py` reads the records that exist. It calls no model, and it writes only the file it is told to write.\n\n1. `report --days N` reads the review files and the session records of the reviewer. For each seat (Opus with tools, Codex with tools, without tools) it prints the reads, the median, how many of 10 ended in under 12 minutes, and the reads with no verdict. For Opus with tools it prints the share of the minutes: before the model starts, model turns, tests, own probes, waiting, reading files, GitHub, after. Tool times that overlap are counted once. Session records are read from every home folder of the CLI, because the fleet and the bots each have their own.\n2. A review that still runs is not counted. A review whose session record is gone is counted as \"no session record\" and not as a fast one.\n3. `report` also prints the wait: from the moment `validate` and `verify` are both green on a commit to the start of the first read of that commit. A read that started before the tests were green is counted apart and is never a wait of 0. A change that is green and has no read yet is counted as still waiting. The record of a read does not hold its commit today, so the commit comes from the approval status that the read posted on GitHub. A read that cannot be matched is counted as \"commit not known\".\n4. `report` counts the later rounds that read the whole change again, with their minutes and the reason: main was merged in, no usable earlier read, the history was rewritten, or it was asked for. Main merged in is read from the history between the two commits.\n5. `set --out FILE` writes the replay set from the re-review ledger, with rows of this repository only: each PR with a fault that was proven on main, with its faults, and 15 PRs approved with no major, picked by the hash of the PR number. The newest ledger row of a PR counts. It names the head commit and the base commit of each. It refuses to write over a set that exists.\n6. `score --set FILE --old DIR --new DIR --labels FILE` compares the two ways. The labels say which known fault each finding matches. A finding with no label stops the score. So does a change that one way has not read. It prints the known faults found by each way, each known blocker missed, the false majors on the 15 clean changes, the minutes, and PASS or FAIL by the bar in `road-40-fast-reviews`.\n\n### The wait, measured before the tool exists\n\nThe last 60 merged changes of this repository on 2026-12-23, read by hand with `validate` alone. For 55 of them the last read was of the merged commit. In 41 of the 55 the read started before the tests were green. In the other 14 it waited a median of 9 minutes, and three in four waited 16 or less. Half of the changes merged within 8.4 minutes after green. This counts the last read, and the tool counts the first.\n\n### The set, counted on 2026-12-23\n\nThe ledger holds 25 PRs of this repository with a fault that was proven on main, 32 faults in all. 5 more PRs hold only majors that were not found on main when they were checked. Those may be mended since or never true, so they are left out. 54 PRs were approved with no major.\n\nA limit of the set: Opus found these faults on the merged change. So the set leans to what Opus finds. Both ways are read on it anew, which keeps the comparison fair.\n\nOne mutant for each decision point, and each must turn a named test red: (1) a running review is counted; (2) two tools at the same time count twice; (3) a missing session record counts as 0 minutes; (4) a fault that was not found on main gets into the set; (5) an old ledger row wins over a new one; (6) the set is written over; (7) a finding with no label is passed over; (8) a change that one way did not read is passed over; (9) fewer known faults found is a PASS; (10) a missed blocker is a PASS when the count is equal; (11) a ledger row of another repository gets into the set; (12) only one home folder of the CLI is read; (13) a read that started before green counts as a wait of 0; (14) the green of another commit is used; (15) a green change with no read is left out; (16) a whole read after a merge of main is counted under another reason.\n\nThe first required check is a new test file. Commit it red before the code.\n\nRUN step (the deployed path, output kept): from the pinned checkout, `review_minutes.py report --days 7`, then `set --out ~/.local/state/kipi/review-replay/road-40-set.json`, then the 40 replays of today's reviewer when the Mac is free. The seat numbers in `road-40-fast-reviews` were counted from one home folder. They are counted again with the tool and corrected there. Dry run: `review_minutes.py report --days 7`.\n\nLinear ticket: ASK-7973. Size: small.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "`report` prints the reads and the minutes of each seat, and the share of each step for Opus with tools",
      "`report` prints the wait from green tests to the first read, and counts apart the reads that started before green and the changes that still wait",
      "`report` counts the later rounds that read the whole change again, by reason and with their minutes",
      "A review that runs, or that has no session record, is never counted as a fast one",
      "The replay set is picked by code from proven faults, and is written one time",
      "`score` says PASS or FAIL by the bar, and stops on a gap in place of guessing"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/scripts/test/test_review_minutes.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-40b-no-test-twice",
    "title": "No test runs twice in a review, and no command runs past 90 seconds",
    "finding_id": "finding-53",
    "allowed_files": [
      "q-system/.q-system/scripts/pr-review-agent.sh",
      "q-system/.q-system/scripts/review-lean-lib.sh",
      "q-system/.q-system/scripts/reviewer-process-guard.py",
      "q-system/.q-system/tests/test_review_lean.py",
      "q-system/.q-system/tests/test_reviewer_process_guard.py",
      "q-system/.q-system/scripts/test/test-pr-review-cap-and-test-bound.sh"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/tests/test_review_lean.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_reviewer_process_guard.py",
      "bash q-system/.q-system/scripts/test/test-pr-review-cap-and-test-bound.sh",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-40b-no-test-twice.md"
    ],
    "acceptance": "Done when: over the first 100 reads by Opus with tools after the merge, 0 commands ran past 90 seconds plus 5 for the stop, and on the 40 changes of the replay set this reader finds at least as many known faults as today's, with 0 known blockers missed.\n\nThis is points 2 and 3 of `road-40-fast-reviews` as one small change. It goes first because it needs neither `road-08a-tools-fork` nor new files.\n\n### What was measured on 2026-12-23\n\n- 445 of 13,398 reviewer commands ran past 90 seconds, in 147 of 259 review sessions of all repositories. 849 of 2,361 command minutes came after the 90th second. That is a ceiling for the gain and not a promise: commands at the same time are each counted in full, and a reader may cut a command in two.\n- The CLI holds the limit. With `BASH_MAX_TIMEOUT_MS` at 5 seconds, a command that asked for 10 minutes was stopped after 5. The same command without the limit ran to its end.\n- With `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` the CLI refuses its background option. A plain `&` inside the shell gets past both: with the limit at 5 seconds such a command ran its full 20 and ended after the CLI had gone. About 30 commands of that day used one.\n- In 41 of 55 merged changes the read started before the tests were green. So \"still running\" is the usual state, and the prompt must say what to do then.\n\n### What changes\n\n1. **The limit.** `review-lean-lib.sh` sets 90 seconds as the default and as the most for one command, and turns background commands off. `KIPI_REVIEW_LEAN=0` leaves the line as it is today.\n2. **No way around it.** `reviewer-process-guard.py` refuses a command that leaves a process behind: a lone `&` outside quotes, `nohup`, `setsid` or `disown`. It names the reason and the 90 seconds.\n3. **The test state of this commit.** The reviewer asks GitHub by commit, never by change number, because a push between the two gives the state of another commit. The reader gets each check with its state and its minutes, in a file and in the first message.\n4. **What the reader does with it.** Green: these tests ran, do not run them again. Still running: GitHub holds the merge until they are green, so do not wait and do not run them. Red: read why, and report it if this change caused it. No answer from GitHub: the text says \"not known\" and never \"green\".\n5. **Tests in a review.** A reader runs a test only to prove a finding, by path. A command that needs more than 90 seconds is written down in the finding with its reason. It is not a wait.\n\nThe state helper of the light lane is not changed. It decides an approval, and it has its own tests.\n\nOne mutant for each decision point, and each must turn a named test red: (1) the limit is not set; (2) only the default is set, so a reader can ask for more; (3) background commands are on; (4) a lone `&` passes; (5) `&&`, `2>&1` or an `&` in quotes is refused; (6) the state of another commit is given; (7) no answer from GitHub reads as green; (8) still running reads as green.\n\nNew tests go into the first required check, which exists. Commit them red before the code.\n\nRUN step (the deployed path, output kept): the 40 replays with this reader, then `review_minutes.py score`, then `review_minutes.py report --days 7` from the pinned checkout. The reads, the model and the dollars are told before the replays start. Dry run: one review in replay mode, with the longest command of its session record printed.\n\nOrder in `pr-review-agent.sh`, agreed on 2026-12-23: Kimi with tools, 1508, 1607, this one, then the approval check of 1590. No line is shared.\n\nIf it finds fewer faults it does not ship. Point 5 is loosened first, then the limit.\n\nLinear ticket: ASK-7973. Size: small.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "One command of a reader stops at 90 seconds, also when the reader asks for more, and no command is left running in the background",
      "The reader gets the test state of its own commit, and \"still running\" or \"not known\" never reads as green",
      "A reader runs a test only to prove a finding, and the new reader meets the bar on the replay set"
    ],
    "depends_on": [
      "road-40a-review-minutes"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/tests/test_review_lean.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-40d-read-after-main",
    "title": "After main is merged in, a review reads only what the change itself did since the last read",
    "finding_id": "finding-56",
    "allowed_files": [
      "q-system/.q-system/scripts/pr-review-agent.sh",
      "q-system/.q-system/scripts/pr-verdict-lib.sh",
      "q-system/.q-system/scripts/test/test-review-read-after-main.sh",
      "q-system/.q-system/scripts/test/test-review-delta-round.sh",
      "q-system/.q-system/scripts/test/test-review-later-round-scope.sh",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-read-after-main.sh.json"
    ],
    "required_checks": [
      "bash q-system/.q-system/scripts/test/test-review-read-after-main.sh",
      "bash q-system/.q-system/scripts/test/test-review-delta-round.sh",
      "bash q-system/.q-system/scripts/test/test-review-later-round-scope.sh",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-40d-read-after-main.md"
    ],
    "acceptance": "Done when: over 7 days, 0 later rounds read the whole change again only because main was merged in, and on the 27 recorded cases the short read shows every line the author changed since the last read and none that only main changed.\n\nA second round reads only the new commits. When main was merged in between, it reads the whole change again. The reason for that rule is real: on PR 821 the short read held only other people's code and went green. So the rule is not removed. The short read gets the right content.\n\n### What was measured, 7 days to 2026-12-24, this repository, Claude with tools\n\n- 406 reads, 106.3 hours. 137 were a second or later round. 51 of those read the whole change again, and 27 of the 51 came after a merge of main: 9.8 hours, a median of 18.1 minutes. A read of only the new commits has a median of 4.8.\n- The 27 reads covered 46,120 changed lines. 1,634 of them were new or a solved conflict.\n- Found on 1594: 53.9 minutes for 62 lines, on a change that was approved.\n\n### Why the rules of today do not help\n\n- The approval carry (ASK-6902) needs the whole diff of the change to be the same byte for byte. It says no as soon as main touched one of its files, and it only carries an approval. 1 of the 27 cases met it.\n- The one read past the cap (ASK-7788) works only at the cap, and it refuses when main was merged in.\n\n### What changes\n\n1. **The comparison.** Git merges main into the last commit that was read, by machine and in memory (`git merge-tree --write-tree`). The reader gets the difference between that result and the new commit. That is what the author did: new commits, solved conflicts, and any edit hidden in the merge commit. Main's own code is not in it. Done by hand on the 27 cases it worked on 27, and 8 of them had a conflict.\n2. **Where the two meet.** The reader also gets the names of the files that both main and the change have edited since the last read, with main's part of them. A change can break there with no conflict.\n3. **Nothing of its own changed.** An approval is carried as today, with today's conditions. When main touched one of its files, there is a short read of the files of point 2. An empty difference is never an approval by itself.\n4. **The whole change is still read** when the last read is not usable, when the history was rewritten, when git cannot make the comparison, or when the difference is larger than half of the change. The reason is printed.\n5. **The same content everywhere.** The prompt, the file list that picks the seat, and the rule that drops findings outside the new part all use this one comparison. One function makes it.\n6. **The cap.** The one read past the cap uses the same comparison, so a merge of main does not close an approved change. The cap itself stays at 3.\n\nOne mutant for each decision point, and each must turn a named test red: (1) main's code is in the short read; (2) a solved conflict is not in it; (3) an edit hidden in the merge commit is not in it; (4) an empty difference gives an approval; (5) a failed comparison goes on as a short read; (6) a rewritten history goes on as a short read; (7) files that both sides edited are not named; (8) the finding rule still uses the old range, and drops a finding on a solved conflict.\n\nThe first required check is a new test file. Commit it red before the code. Its history is built with real git merges, one of them with a conflict.\n\nRUN step (the deployed path, output kept): the 27 cases through the new comparison, then replays of the cases in which the whole read found a major. Each major that its command proves must be in what the short read shows, or have been there at the read before. Then `review_minutes.py report --days 7` from the pinned checkout. The reads, the model and the dollars are told before the replays start. Dry run: the new comparison on 1594.\n\nIf the short read misses a proven blocker, it does not ship.\n\nLinear ticket: ASK-7973. Size: small.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "After a merge of main the reader gets the new commits, the solved conflicts and the edits in the merge commit, and none of the code that only main changed",
      "Files that both sides edited are named, and an empty difference is never an approval by itself",
      "Every doubtful case still reads the whole change, and prints why",
      "The seat choice, the finding rule and the read past the cap use the same comparison"
    ],
    "depends_on": [
      "road-40b-no-test-twice"
    ],
    "bypass_check": "bash q-system/.q-system/scripts/test/test-review-read-after-main.sh",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-40-fast-reviews",
    "title": "A review with tools ends in minutes and finds the same faults",
    "finding_id": "finding-53",
    "allowed_files": [
      "q-system/.q-system/scripts/review_readers.py",
      "q-system/.q-system/scripts/pr-review-agent.sh",
      "q-system/.q-system/scripts/review-lean-lib.sh",
      "q-system/.q-system/scripts/review-risk-lib.sh",
      "q-system/.q-system/scripts/review-tier.py",
      "q-system/.q-system/scripts/review-redrive.py",
      "q-system/.q-system/scripts/test/test_review_readers.py",
      "q-system/.q-system/scripts/test/test-review-seats-together.sh",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_review_readers.py.json",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-seats-together.sh.json",
      "q-system/.q-system/scripts/test/test-pr-review-cap-and-test-bound.sh",
      "q-system/.q-system/scripts/test/test-review-chain.sh",
      "q-system/.q-system/scripts/test/test-review-redrive.sh",
      "q-system/.q-system/scripts/test/test-review-redrive-absent.py",
      "q-system/.q-system/scripts/review_minutes.py",
      "q-system/.q-system/scripts/test/test_review_minutes.py"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_review_readers.py",
      "bash q-system/.q-system/scripts/test/test-review-seats-together.sh",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-40-fast-reviews.md"
    ],
    "acceptance": "Done when: over 7 days, reviews by Opus with tools have a median of 6 minutes or less from start to verdict, 9 of 10 end in under 12, and in the replay below the new way finds at least as many of the known faults as the way it replaces, with 0 known blockers missed.\n\nFounder, voice, 2026-12-23 about 7:55 PM Pacific, verbatim: \"Figure out the first and second thing that uh, Cloudflare uh, takes a lot less time than us. And the other second one that we have no merge queue. And work those into the plan, ensure they are in the plan so we can build that.\"\n\n### Where the minutes go\n\nRead from the session records of the reviewer, file stamp to verdict. `road-40a-review-minutes` puts the tool in the repository as `review_minutes.py`, so the number after the change comes from the same instrument.\n\n| | Opus with tools, 2026-12-23 | Opus with tools, 12-16 to 12-22 |\n|---|---|---|\n| Reviews | 61 | 371 |\n| Median minutes | 17.1 | 11.8 |\n| Under 5 minutes | 8 | 68 |\n| Model turns, share of all minutes | 51% | 64% |\n| Tests, own probes and sleeping on them | 38% | 26% |\n| Before the model starts | 4% | 6% |\n| Reading files | 5% | 5% |\n| Median turns | 54, at about 10 seconds each | 45 |\n\n- GitHub reads are not the cause. The loop that read every capped PR is fixed (1577), and it was inside the 4%.\n- Most test minutes are waiting for the machine. `test-review-chain.sh` takes about 119 seconds on GitHub and took 415, 431 and 500 seconds in the review of 1568. `test-propagation-leak-baseline.py` takes 8 to 19 seconds on GitHub and took 605 in the review of 1542. The load was over 100.\n- Both of those reviews ended with no verdict. So did the read of 1554: it used its whole 2400 seconds on the PR's own slow tests while `validate` was already green on that commit.\n- So no single step is enough. With no tests at all, tonight's median would still be about 10 minutes, because 54 turns take 9. Turns and tests must both fall.\n- Codex with tools has a median of 2.6 minutes over 7 days. The slow case is Opus, and it is the second seat in 182 of its 261 reads.\n\n### What changes\n\nThe two levers are the first two points: fewer turns, and no test run that GitHub already did on that commit.\n\n1. **The first message holds what the reader goes looking for.** The diff, the whole text of each function the diff touches, the lines that call them, the spec of the ticket with its done number, and the open findings of the round before. Script code cuts these out, so no turn is spent on it. The bar is a median of 20 turns or less, from 54.\n2. **No test runs again that GitHub ran on this commit.** Built first and alone, as `road-40b-no-test-twice`.\n3. **Code holds that, not the prompt.** 90 seconds for one command and no background commands. Also in `road-40b-no-test-twice`.\n4. **Size decides how many read.** Up to 10 changed lines: one reader, low effort. Up to 100: one reader, medium effort. More: the changed files are cut in groups, and up to 4 readers take one group each at the same time, each with the file list of the whole change. One script joins their findings, drops doubles and writes one verdict with the rule that exists today. Fewer readers start when the 1-minute load is over 15, never zero.\n5. **Files no reader needs are cut from the diff.** Receipts, ledgers, lock files, recorded logs and generated specs. The prompt names each cut file and its line count. A change made only of cut files goes to the light lane rules, as today. A file that runs, or that a gate reads as its rule, is never cut.\n6. **Limits.** 5 minutes for a reader, 12 for the whole review. A reader that prints nothing for 60 seconds while none of its commands runs is ended and started again once. A command that runs is held by its own limit of 90 seconds. The old limit of 2400 seconds goes.\n7. **An ended start is not a verdict.** It posts no failure, removes no approval, and costs no round. The record says `ended: limit` or `ended: silent`. Two ended starts on one commit hand the next start to the other tools seat, and `review-redrive.py` starts it. Today two dead starts take a good approval away.\n8. **Two seats start together.** When a change needs two seats, that is known from its file list before the first read. Both seats are named up front and start at the same time, and the gate reads both answers at the end. A seat whose model falls back never takes the model named for the other seat. One refusal is a refusal, and the builder gets both lists of findings in one round.\n9. **One read for one commit.** A second start on a commit that is being read is refused with the name of the live one, before any model is called. The lock holds the commit, the seat and the process start time, so a reused process number is not taken for a live one. PR 1552 had two starts 40 seconds apart, and both were recorded as round 2.\n10. **No read without tools before a read with tools.** When the file list says a seat with tools must read the change, a seat without tools is not started on it. That was 199 reads and 7.7 hours in 7 days.\n11. **A finding names its whole class.** Today a reader looks for other places only when the change set out to mend that failure. From now on each new major or blocker has one line `ALSO AT:` with every other place that has the same fault, or `none` and the search that was run. Script code reads that line. A missing one is marked \"class not searched\" in the record and in the text the builder gets, and it never changes the verdict. `review_minutes.py report` prints the rounds for each change, and the findings of a later round that were already there in the round before. Later rounds read only the new commits, with the earlier findings as their list. After a merge of main they do so once `road-40d-read-after-main` is built. Anthropic wrote that these two rules took its reviews from 2.08 to 1.32 for each change (https://claude.dev/blog/solving-code-review-at-anthropic/). That is its own claim.\n\n### Starting both seats together, measured\n\nIt saves less than it looks. For the 199 reads in 7 days that were followed by a read with tools, the second started a median of 2.1 minutes after the first (three in four within 3.5). On 1550 the first read took 4 minutes and the second 35. The gain is one round in place of two when both find something. It is in the spec for that, and points 1 to 6 carry the time.\n\n### Reads without tools, 7 days to 2026-12-23\n\n1185 reads, 102 hours. 792 reads and 34.0 hours (33%) had no tools. 199 of them, 7.7 hours (8% of all review time), approved a change that was then read again with tools, so they settled nothing. `road-08a-tools-fork` ends those reads on code. Point 10 holds the rule for every other path that starts two reads.\n\n### The bar, set on 2026-12-23 before any replay was run\n\n- The set: the 25 merged PRs of this repository in which the re-review ledger holds a fault that was proven on main (32 faults), and 15 it approved with no major. `road-40a-review-minutes` picks them by code, the 15 by the hash of the PR number, and writes the set down before the first replay.\n- Both ways read all 40, one time each, on the same model and effort rules, through the replay mode that posts nothing. A second agent marks which known fault each finding matches, without seeing which way it came from.\n- Pass: known faults found by the new way are not fewer than by the old way, on the count and on each blocker. False majors on the 15 clean PRs are not more than the old way's. Median 6 minutes or less, and 9 of 10 under 12.\n- If it is faster and finds fewer, it does not ship. The points are then turned off one at a time, first 4, then 5, and the one that loses faults is dropped.\n- After it ships, `road-28-rereview-no-tools` and `road-23-follow-up-watch` keep counting faults that got through.\n\nOne mutant for each decision point, and each must turn a named test red: (1) a major with no `ALSO AT:` line is not marked; (2) a missing line changes the verdict; (3) a changed gate file is cut from the diff; (4) an ended start posts a failure; (5) an ended start costs a round; (6) the second seat waits for the first; (7) both seats run the same model and count as two; (8) a second start on a live commit runs; (9) a dead process with a reused number blocks a start; (10) one of four readers dies and the verdict is approve; (11) a read without tools starts on a change that needs tools; (12) a reader whose command runs is ended as silent.\n\nThe first required check is a new test file. Commit it red before the code.\n\nRUN step (the deployed path, output kept): from the pinned checkout, `review_minutes.py report --days 7`. It prints reviews, median, the share of each step, ended starts and refused second starts, by seat. Dry run: the same command on the records of the week before, and one review in replay mode.\n\nIt waits for 1508, 1607, Kimi with tools, `road-40b-no-test-twice`, `road-40d-read-after-main` and the approval check of 1590. All edit the same script. 1568, 1577 and 1587 have merged.\n\nLinear ticket: ASK-7973. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "The replay set and the old way's result are written down before the new way runs, and the new way meets the bar",
      "Each new major or blocker names every other place with the same fault, and a missing line is marked and counted",
      "The size of the change decides how many readers start, and one script joins their findings in one verdict",
      "Files no reader needs are cut from the diff and named, and a gate file is never cut",
      "A start that ends at a limit posts no failure, changes no approval and costs no round",
      "Two seats that are both needed start together, on two different models, and the gate reads both",
      "A second start on a commit that is being read is refused before a model is called"
    ],
    "depends_on": [
      "road-08a-tools-fork",
      "road-40a-review-minutes",
      "road-40b-no-test-twice",
      "road-40d-read-after-main"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/scripts/test/test_review_readers.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-40c-every-project",
    "title": "The faster review runs in every project, and the report shows it for each one",
    "finding_id": "finding-55",
    "allowed_files": [
      "q-system/.q-system/scripts/pr-review-agent.sh",
      "q-system/.q-system/scripts/review_minutes.py",
      "q-system/.q-system/scripts/test/test_review_minutes.py",
      "q-system/.q-system/scripts/test/test-review-hand-over.sh",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-hand-over.sh.json"
    ],
    "required_checks": [
      "bash q-system/.q-system/scripts/test/test-review-hand-over.sh",
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_review_minutes.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-40c-every-project.md"
    ],
    "acceptance": "Done when: every registered project has the same reviewer files on its main branch as the dispatch checkout, 0 reviews in 7 days ran an older copy without saying so, and the report shows the minutes before and after for each project.\n\nFounder, voice, 2026-12-23 about 11:50 PM Pacific, verbatim: \"Then, of course, merge it across the entire fleet because everything working it should um, be more efficient. The goal of everything I'm doing now is trying to get tickets to take less time.\"\n\n### How it is today\n\n- The fleet worker starts the reviewer that lies next to it, so its reviews of any project run the dispatch checkout's copy.\n- Each registered project has its own copy of the reviewer too: 13 of 13 rows on 2026-12-23. A session that starts that copy gets the change only after the sync.\n- Of 12 reviews that ran at 11:51 PM, 4 named the dispatch copy, 3 named the shared checkout, and 5 were started by a relative path, so their copy is not known. The dispatch copy and the shared checkout were equal that night. Nothing makes them so, and the projects' copies were not compared.\n- No hand-over exists for the reviewer. `kipi-dispatch-pinned.sh` moves the dispatcher to its pinned checkout, and the reviewer does not use it. `kipi review` runs the copy in the shared checkout.\n\n### What changes\n\n1. **The hand-over.** When a review starts from a copy older than the dispatch checkout's, it starts the dispatch copy with the same arguments, in the same folder, and ends with its exit code. Older means: the commit of its own checkout is an ancestor of the dispatch checkout's commit, the reviewer files differ, and none of its own is edited. A project's copy has another history, so there the file contents are looked up in the history of the dispatch checkout.\n2. **The repository stays the same.** With no `--repo`, the reviewer takes the repository it was started from. The hand-over names that repository, or a project's review would read the wrong one.\n3. **No hand-over, but a name.** A copy that is newer, edited or unknown runs itself and prints its version and the reason. So does any copy when the dispatch checkout is missing. A review is never refused for this.\n4. **One time only.** A copy that was handed to does not hand over again.\n5. **Tests stay on their own copy.** A test that runs the reviewer must never run the dispatch copy, or it proves the wrong file. About 40 test files name the reviewer with the real home folder. The builder runs them from a clean, older worktree and shows that each ran its own copy.\n6. **The record holds what ran.** Each review record names the version of the reviewer, the commit that was read, and \"handed over from\" when that happened. `road-40a-review-minutes` then has the commit without asking GitHub.\n7. **The rollout is read back.** `review_minutes.py rollout` compares the reviewer files on the main branch of each registered project with the dispatch checkout. A project that differs, or that could not be read, is a failure with its name and exit code 1.\n8. **The report shows each project.** `report` prints reads, median and wait for each project, before and after a date. It also prints the time from start to merge for tickets. The start is the line the worker or the lane mark wrote when the work began. A ticket with no such line is counted as \"no start\".\n\nThe sync itself is not changed here, and `kipi-update.sh` is not edited. After each of `road-40b-no-test-twice` and `road-40-fast-reviews` merges, the next sync carries the files, and until this issue is built the comparison is made by hand and put on the ticket.\n\nOne mutant for each decision point, and each must turn a named test red: (1) an older copy runs itself in silence; (2) a newer or edited copy hands over; (3) the repository is lost in the hand-over; (4) an argument or the exit code is lost; (5) a handed copy hands over again; (6) a missing dispatch checkout ends the review; (7) a project that could not be read counts as equal; (8) a ticket with no start counts as 0.\n\nThe first required check is a new test file. Commit it red before the code.\n\nRUN step (the deployed path, output kept): `review_minutes.py rollout` after the sync, one review started from an older copy, and `review_minutes.py report` by project for the 7 days before and after. Dry run: `review_minutes.py rollout`.\n\nLinear ticket: ASK-7973. Size: medium.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "A review started from an older copy runs the dispatch copy on the same repository, with the same arguments and exit code",
      "A copy that does not hand over prints its version and the reason, and a test always runs its own copy",
      "Each review record holds the reviewer version and the commit that was read",
      "`rollout` names each project whose reviewer files differ or could not be read, and fails on one",
      "`report` prints reviews by project, and start to merge for tickets, before and after a date"
    ],
    "depends_on": [
      "road-40-fast-reviews"
    ],
    "bypass_check": "bash q-system/.q-system/scripts/test/test-review-hand-over.sh",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-41-merge-line",
    "title": "Main tests a tree once, and a merge line reports before it may hold anything",
    "finding_id": "finding-54",
    "allowed_files": [
      ".github/workflows/merge-line.yml",
      ".github/workflows/validate.yml",
      "q-system/.q-system/scripts/merge_line.py",
      "q-system/.q-system/scripts/test/test_merge_line.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_merge_line.py.json",
      "q-system/.q-system/tests/test_ci_workflows.py"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_merge_line.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_ci_workflows.py",
      "grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-41-merge-line.md"
    ],
    "acceptance": "Done when: over 7 days, 0 checks on main test a tree that was already green, and one report holds the numbers of both roads for every merge in the three repositories, with the three known collisions named in a replay.\n\nFounder, voice, 2026-12-23 about 7:55 PM Pacific, verbatim: \"Figure out the first and second thing that uh, Cloudflare uh, takes a lot less time than us. And the other second one that we have no merge queue. And work those into the plan, ensure they are in the plan so we can build that.\"\n\n### The trade, said first\n\n**On today's numbers a line that holds changes back is a poor trade.** Two changes that were each green broke main 3 times in about 1300 merges, about 1 in 400. The best line would make the changes here wait a median of 20 minutes. So it is built to report first, where it holds nothing up, and beside it the cheap road is measured: merge at once, and undo or repair a break within minutes. The line gets the power to hold only if it wins on the numbers of the report.\n\n### What was counted\n\nEvery red check on main was read, in three repositories: 33 in this one since November 27, 3 in Chief since November 15, 2 in the consulting repository since November 30.\n\n- **Collisions: 3.** Chief 572 with the change before it: a new size limit on the bot files met files that had grown (2 red runs). Consulting 955 with 954, merged 4 minutes apart: a new rule test met a rule text it did not know (2 red runs). Here 1543: its green was 12 merges old, and on the new main one test wrote a file into the checkout while another checked that nothing does. The same commit was run again and failed again.\n- None of the three pairs shares a changed file. Each broke in a test that reads a whole tree. So a line that looks only at shared files stops 0 of 3.\n- **Random reds are the larger cause: 8 of the last 11 red runs here.** Two of the eight were run again on the same commit and both went green. The other six are judged from the failure text and from later fixes to those tests. The other three are the collision, a machine that stopped in the middle, and a test that passed its 60 second limit. `road-21-hermetic-tests` and ASK-7854 own the random ones.\n- Chief 794 was red because its own check never ran the test that reads the tree. One pair here (1111 and 1112) is not settled: a hook test that gives another answer on main than on a pull request.\n\nGitHub tests a pull request merged with main as main was when the check started. The gap is only from that start to the merge. Since December 16 main had moved in that gap for 177 of 271 merges here (65%), 92 of 333 in Chief (28%) and 25 of 143 in the consulting repository (17%).\n\n### Piece 1: the same tree is not tested twice\n\nIt saves work at once, and it does not need the line. It is its own pull request and goes first.\n\n- When a merge puts on main the very tree the pull request check tested, the push check on main says which run tested it and ends. The bytes are the same, so a second run can only cost minutes and add a random red.\n- The proof is the tree id of the commit that was tested against the tree id on main, and a `validate` that ended green on it. A tree that differs in one byte, an answer that cannot be read, or a green that is older than 7 days: the full check runs, as today.\n- `validate` still ends with an answer on every push. The nightly run still tests everything.\n\n### Piece 2: the report\n\nOne script, `merge_line.py`, run by one workflow, `merge-line.yml`, on GitHub and not on the Mac, whose load was over 100. It wakes on each push to main. It writes no status, no comment and no branch that a rule reads, so it holds nothing up. The other two repositories call this workflow from here, by its commit, so there is one copy.\n\nFor every merge it writes one line in the run's own record:\n\n- **The line.** Had main moved since the check? What would it have waited, with up to 8 changes together? Would it have caught a break: a main that is red on this merge, and red again when the same commit runs once more?\n- **The cheap road.** Minutes from the merge to the red, minutes from the red to a green main, how many other changes were checked against the broken main, and whether the merge can be undone without a conflict. The revert is only tried on a copy inside the run. Nothing is pushed.\n- A red that goes green when the same commit runs again is random. It counts for neither road, and it goes in a list for ASK-7854 with its link.\n\n`merge_line.py report --days 7` adds it up: breaks, breaks the line would have caught, total minutes waited by the line, total minutes of red main on the cheap road, and changes hit by it.\n\n### Piece 3: only if the line wins\n\n- The line wins when the minutes changes lost to a broken main are more than the minutes the line would have made changes wait, over at least 14 days and at least 300 merges.\n- The numbers go to the lead. A required check changes the protection of main, and the builder of this issue does not make that change.\n- If the cheap road wins, the script that undoes a break is written under this ticket: it opens the revert as a pull request with the two runs that prove the break, and `pr-owner.py` lands it. If breaks stay as rare as today, the report stays and nothing more is built.\n\n### The shape, if it is ever switched on\n\nReal merge times since December 16, played through four shapes. One test is the median check of that repository in that week: 18.4 minutes here, 4.8 and 6.6 in the other two. This check has been split since, and took 10.2 minutes on the evening of December 23.\n\n| Shape | Here: tests, wait median / 90th | Chief | Consulting |\n|---|---|---|---|\n| One by one, always tested again | 271 tests, 94 / 436 min | 333, 5 / 19 | 143, 7 / 8 |\n| One by one, skipped when main did not move | 217, 81 / 423 | 118, 0 / 14 | 25, 0 / 7 |\n| Up to 4 together | 129, 20 / 34 | 82, 0 / 9 | 25, 0 / 7 |\n| Up to 8 together | 129, 20 / 34 | 81, 0 / 8 | 25, 0 / 7 |\n\nIt would skip a change when main did not move, and else test up to 8 together on a branch of its own. A red group runs once more, because most reds are random, and is then cut in half. A change that is red alone leaves the line and goes to `pr-owner.py`. GitHub's own merge queue is not for a personal account, so it is not used, no repository moves, and nothing is bought.\n\nOne mutant for each decision point, and each must turn a named test red: (1) another tree is taken as already tested; (2) a tree whose check was red is skipped; (3) an answer that cannot be read skips the check; (4) a random red counts as a break; (5) a moved main counts as not moved; (6) the report writes a status; (7) the revert is pushed.\n\nThe replay is a fixture made from the three collisions: the trees before, the two changes, the test. Names from private repositories stay out, because this repository is public.\n\nThe first required check is a new test file. Commit it red before the code.\n\nRUN step (the deployed path, output kept): `gh run list --workflow \"Skeleton Validation\" --branch main` for the pushes that ended at once, then `python3 q-system/.q-system/scripts/merge_line.py report --days 7`. Dry run: `merge_line.py report --days 7 --dry-run`, which reads the past week and writes nothing.\n\nIt touches `validate.yml`, and so does 1576. The one that lands second takes main in. 1542 has merged.\n\nLinear ticket: ASK-1873, opened again. It was closed on December 8 only because it was old. Its first plan, a check that fails when the base is old, is dropped: 65% of the changes here would fail it. Size: medium.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.",
    "deliverables": [
      "The push check on main ends at once when its very tree is already green, and it names the run that tested it",
      "Any other tree, and any answer that cannot be read, gets the full check",
      "For each merge the report says if the line would have caught a break and what it would have waited",
      "For each break the report says the minutes of red main, the changes it hit, and if the merge can be undone cleanly",
      "A red that goes green on the same commit is listed as random and counts for neither road",
      "The three known collisions are named in the replay",
      "The report covers the three repositories from one copy, and it writes nothing that a rule reads"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/scripts/test/test_merge_line.py",
    "gate_lifecycle": "regression"
  }
]
```
