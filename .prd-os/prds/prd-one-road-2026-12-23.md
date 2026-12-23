---
id: prd-one-road-2026-12-23
title: One Road
status: approved
created_at: 2026-12-23T00:10:29Z
updated_at: 2026-12-23T00:34:07Z
owner: sana
reviewers: []
findings_path: .prd-os/findings/prd-one-road-2026-12-23-findings.jsonl
codex_reviewed_at: 2026-12-23T00:33:50Z
reviewed_by: kimi-review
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
- Any change to a client repository.
- New Linear tickets. Each issue sits under a ticket that exists.

## The four status words

Every report on this build uses these words and no others.

- **PLANNED.** It is in this PRD and in a spec. No code yet.
- **BUILT.** The code is merged and its tests pass.
- **RUN.** A command ran on the deployed path, and its output is kept. The deployed path is the copy the jobs use, not a worktree.
- **VERIFIED.** The done number was measured on real records after the RUN, and it was met.

An issue closes at VERIFIED only. "Done" without a RUN output is BUILT, and is reported as BUILT.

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
| Review | `prd_road.py review` | Three sealed receipts, then the green light | The reviewer is the builder's family, or a critical finding is open | Repair, three rounds, then the ladder |
| Merge | GitHub auto merge. `pr-owner.py` moves what is stuck | A merge commit | A conflict, a red test, no light | Main is brought in, twice at most, then the ladder |
| Close | `prd_road.py close` | Done or Canceled, with a closing receipt | No sealed record, or the live check fails | The station that owns the missing part starts |
| After close | `problem_classes.py` and `merge-survival.py` | A count per class. The ticket reopens when its problem returns | A class with no check | The class study |

### Who does what

The founder: "each of these tickets will go through Opus building the ticket and then an open weight [model] doing the work".

- **Opus writes the work order.** It holds the outcome, the files, the test, the live check, and the list of every reader, writer, caller and copy. Code collects that list first, so a missed one is refused by `work_order.py`.
- **An open weight seat builds.** Ergo first, then Kimi, both through OpenCode on Bedrock. Then the Claude seat. All three get one prompt: edit files, run the ticket's test, stop.
- **All three are fenced from the receipts.** `scope_hook.py` refuses the receipts folder, the runner and the test file for the Claude seat. The OpenCode plugin refuses the same for Ergo and Kimi.
- **Code commits, pushes and verifies.** It undoes each changed file in turn, and the test must go red. A model that says "tests pass" proves nothing.
- **A different family reviews.** Ergo is Amazon, Kimi is Moonshot, Codex is OpenAI, Opus is Anthropic. The builder's family is skipped.

### Closing: one gate and 17 paths

`prd_road.py close` is the one gate. It needs the sealed record, the merge, and the live check. An already_done receipt or a cancel with a checkable reason also passes. Before the switch it only reports. It switches on after 20 real sealed records, and after the other closers use it.

| Path | Who closes today | After the road | Issue |
|---|---|---|---|
| CP01 | Linear's own link to GitHub marks the ticket at merge | Removed. The team setting is turned off in the same step as the switch, and a sweep covers what is left | `road-15-close-gate-reports` |
| CP02 | linear-worker.sh, the already done exit | Through the gate, with the already_done receipt | `road-15-close-gate-reports` |
| CP03 | linear-sync.py done, by hand | Through the gate. It refuses without a receipt | `road-15-close-gate-reports` |
| CP04 | linear-sync.py close, by hand | Through the gate, as a cancel with a reason code can check | `road-15-close-gate-reports` |
| CP05 | A session that uses the Linear connector | Through the gate. The guard hook watches save_issue, UpdateIssue and BulkUpdateIssue | `road-15-close-gate-reports` |
| CP06 | Chief scripts/live_close_gate.py, hourly | Through the gate. It hands over its live proof and writes no state | `road-16-chief-closers` |
| CP07 | cap-ladder.py, split and close | Through the gate. A split parent is Canceled as split, never Done | `road-15-close-gate-reports` |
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
| 6 | A review ends on green checks with no critical finding. Later rounds read only new commits, in a fresh context | `road-08-review-seats` |
| 7 | The mutation tool runs on changed files and only reports | `road-12-road-commands` |
| 8 | A limit per run at the filing door, an end date on every silencing rule, and report mode before any automatic close | `road-20-filing-door` |

### Build order

The number in "After" is the issue number. An issue starts when those are merged and the open changes in the last column have landed.

| Issue | Change | Ticket | Size | After | Waits for |
|---|---|---|---|---|---|
| `road-01-red-base` | A commit refused by a test already red on clean main is held, not charged | ASK-7814 | medium | nothing | #1482 |
| `road-02-filing-decision` | One decision says whether an alert line may become a ticket | ASK-7789 | large | nothing | #1479 |
| `road-03-prdos-takes-tickets` | PRD OS accepts real worker tickets and closes them before the merge | ASK-3829 | large | nothing | nothing |
| `road-04-built-search` | The already-built search finds what the fleet already has | ASK-3829 | medium | nothing | nothing |
| `road-05-test-selection` | Every test can be chosen by the checks, and shell scripts are parsed by the Mac's own bash | ASK-7804 | medium | nothing | nothing |
| `road-06-opencode-fence` | The OpenCode safety plugin lives in the repository and the installed copy is checked against it | ASK-3829 | small | nothing | nothing |
| `road-07-waits-on-evidence` | Waits end on evidence, not on a clock | ASK-7444 | large | 01, 02 | #1489 |
| `road-08-review-seats` | The reviewer is never the builder's family, and a review ends on green checks with no critical finding | ASK-7844 | large | nothing | #1452, #1488 |
| `road-09-hold-writer` | One function writes a hold, and it needs a reason, an ending and a next run | ASK-7444 | medium | 03, 07 | nothing |
| `road-10-pick-asks-classes` | The pick asks the class ledger before it pays, and a stopped class gets its study in that slot | ASK-7785 | medium | 01 | #1432 |
| `road-11-work-order` | Opus writes a work order for every ticket, and code checks it before a build is paid for | ASK-7867 | large | 01, 02, 03, 04, 09 | nothing |
| `road-12-road-commands` | Four road commands run PRD OS for one ticket: open, verify, review, close | ASK-3829 | large | 03, 06, 09, 11 | nothing |
| `road-13-worker-joins` | The fleet worker opens and verifies every ticket through the road commands | ASK-3829 | large | 08, 10, 12 | nothing |
| `road-14-one-light` | One script turns the reviewer light green, and only with all three receipts | ASK-3829 | large | 01, 07, 13 | nothing |
| `road-15-close-gate-reports` | The close gate checks every close and only reports | ASK-3829 | large | 02, 14 | nothing |
| `road-16-chief-closers` | Chief's three ticket closers hand their proof to the close gate | ASK-3829 | medium | 15 | nothing |
| `road-17-closers-and-switch` | The other closers use the gate, then the gate is switched on | ASK-3829 | large | 07, 15, 16, 26 | nothing |
| `road-18-waits-rest` | The waits that are left: one list of limits, live session marks, file level overlap | ASK-7444 | large | 09, 17 | nothing |
| `road-19-class-study` | A study of a repeated problem ends in a check, and the class is counted again after it | ASK-7785 | large | 04, 11, 15, 18 | nothing |
| `road-20-filing-door` | The filing door places the class, returns repeats to the old ticket and limits each run | ASK-7789 | medium | 18, 19 | nothing |
| `road-21-hermetic-tests` | A test cannot use the clock, the network or a live file unless it asks | ASK-7804 | medium | 01, 03 | nothing |
| `road-22-jobs` | Every job runs from a pinned copy and proves it changed something | ASK-7575 | large | 11, 17 | #1452, #1488, #1492 |
| `road-23-follow-up-watch` | A merged fix is watched for 30 days, and the rate is kept per model | ASK-7785 | small | 13 | nothing |
| `road-24-old-queue` | Every open ticket ends with an order, a valid hold or a closing receipt | ASK-3829 | medium | 17, 19 | nothing |
| `road-25-every-change-has-an-actor` | Every open pull request has a script that acts on it next, one from an outsider too | ASK-7444 | small | 07 | nothing |
| `road-26-three-numbers` | One command counts the three numbers that say whether the road works | ASK-7785 | medium | 15 | nothing |

Four can start now, in parallel, with no shared file: `road-03`, `road-04`, `road-05` and `road-06`. `road-01` and `road-02` are open changes that already move in their own lanes.

A script checked this table. Two issues that can run at the same time share no file, and an issue that touches a file in an open change waits for it.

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
| P15 | limit review rounds | `road-08-review-seats` |
| P16 | planner, builder and judge are separate | `road-13-worker-joins` |
| P17 | two model families | `road-08-review-seats` |
| P18 | test the study by a prediction | `road-19-class-study` |
| P19 | prove the fix reaches the cause | `road-19-class-study` |
| C01 | no owner of the review state | `road-14-one-light` |
| C02 | a check that was already red | `road-01-red-base` |
| C03 | paying to learn what a ticket needs | `road-11-work-order` |
| C04 | callers disagree on which model answers | `road-08-review-seats` |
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
| M6 | the second reviewer never answers | `road-08-review-seats` |
| M7 | jobs that collide | `road-19-class-study` |
| G1 | list every place the problem lives | `road-03-prdos-takes-tickets` |
| G2 | a hold names what ends it | `road-09-hold-writer` |
| G3 | test red on main and run what can break | `road-05-test-selection` |
| G4 | one review record | `road-14-one-light` |
| G5 | one answer on which model responds | `road-08-review-seats` |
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
| NC4 | a high risk ticket with no second seat | `road-08-review-seats` |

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

- **A normal ticket.** An alert opens a ticket with a class. Opus writes the order. Ergo edits. Code commits and verifies. Kimi reviews. The light goes green, the merge lands, the pinned copy updates, the live check answers, and the ticket is Done with a receipt.
- **The builder cheats.** Ergo weakens the test. The OpenCode plugin refuses the edit. If the edit gets in another way, verify sees a different fingerprint and refuses the commit.
- **Main is red.** The commit fails on a test that is also red on clean main. The ticket is held, costs no attempt, and names the fix for main.
- **The third patch.** A ticket falls in a class with two failed patches. The pick does not build it. It starts one study for the class.
- **Closed by hand.** A session sets Done through the connector. The guard hook refuses, or the sweep puts it back within 15 minutes.
- **No reviewer answers.** A low risk ticket goes to the last seat and is marked degraded. A high risk one is held, with what ends it and the next run.
- **A finding is false.** The reviewer has no tools and claims a fault. A test drives the claim's own input. The next round reads the result.

## Resolved decisions

- **The code leads the change, not one large rewrite.** Decided: 26 issues. Rationale: each can be proved on real records, and each can be undone.
- **The road commands are built before anything calls them.** Decided: `road-12` changes no fleet script. Rationale: a fault there cannot stop the fleet.
- **The close gate reports first.** Decided: 20 sealed records before it refuses. Rationale: a gate nobody can pass freezes the fleet. That happened before.
- **The hold writer comes before anything that adds a hold.** Decided: `road-09` before `road-11` and `road-12`.
- **Four scripts can post the green light today, not one.** Decided: `road-14` covers `pr-review-agent.sh`, `review-risk-lib.sh`, `receipt-carry-approval.sh` and `cap-ladder.py`. Rationale: the design named one. Reading the code found the other three.
- **The plugin version files are treated as shared files.** Decided: two issues that bump the same plugin never run in parallel.
- **The 30 day watch is its own issue.** Decided: `road-23`. Rationale: it is a report, and it needs no gate to land first.
- **A finished Linear ticket is not reopened as a home.** Decided: the issue keeps the old number for history, and progress is posted on ASK-3829.
- **The review of this PRD came from Kimi.** Decided: Codex has no credit until 2026-12-26, and Opus wrote this text. Kimi is another family. Change 1491 lets the command record it.

### What the review changed

- finding-1, major, accepted. The proof plan named three issues that did not count the three numbers. `road-26-three-numbers` is new and counts all three.
- finding-2, major, accepted. `road-24-old-queue` had to change what the writer picks and could not edit the writer. `linear-dor-drafter.py` and its test are now in its files.
- finding-27, major, accepted. The counter was built after the switch it has to measure. `road-26-three-numbers` now comes before `road-17-closers-and-switch`, which runs it on day 0, 7 and 14.

## Risks and rollback

- **The road stops the fleet.** The worker's calls go in last, after five hand runs. Rollback: revert `road-13`. The worker goes back to today's path.
- **The close gate refuses real work.** It reports first. Rollback: one setting puts it back to reporting.
- **The light never goes green.** `road-14` moves five posting places at once. Rollback: revert that one merge. The old posts come back together.
- **Opus is slow or out.** A ticket waits for its order. The writer falls back to the plan login on a credit error, and the next pass tries again.
- **Ergo cannot be reached.** The ticket is held as today, and the next pass tries again.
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
      "bash q-system/.q-system/scripts/test/test-converge.sh"
    ],
    "acceptance": "Done when: 12 of 12 recorded red-main runs spend 0 attempts on replay, and one refusal caused by the ticket's own change still spends 1.\n\nRUN step (the deployed path, output kept): Read the pinned worker log after the next refusal on a red main: the line names base_red.py and the attempts ledger shows the same count before and after. Until one occurs, run `python3 q-system/.q-system/scripts/base_red.py` from the pinned checkout on one recorded refusal and keep the output.\n\nLinear ticket: ASK-7814. Size: medium.\n\nAlready moving: Is the open change 1482. Its own lane lands it.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "The 12 recorded runs replay with 0 attempts spent",
      "A test that is red because of the ticket's own change still counts as an attempt"
    ],
    "depends_on": [],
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
      "python3 -m pytest -q q-system/.q-system/tests/test_ticket_admission.py"
    ],
    "acceptance": "Done when: 0 of the 36 recorded bad lines file a ticket and 40 of the 40 recorded good lines do.\n\nRUN step (the deployed path, output kept): In the pinned checkout, send one recorded bad line and one recorded good line through `alert-to-linear.py` in its dry mode and keep both answers.\n\nLinear ticket: ASK-7789. Size: large.\n\nAlready moving: Is the open change 1479. Its own lane lands it.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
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
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_cap_ladder.py"
    ],
    "acceptance": "Done when: `problem_classes.py number C05` falls from 45 to 0 over the 24 hours after the deploy, and 0 durations in the hold files lack a row.\n\nRUN step (the deployed path, output kept): After the three plists are reinstalled, `launchctl kickstart gui/501/com.kipi.pr-owner` and read pr-owner.log: 0 fleet branches held only for their age.\n\nLinear ticket: ASK-7444. Size: large.\n\nAlready moving: Is the open change 1489. It shares terminal-states.json with 1482 and cap-ladder.py with 1479, so it lands after them.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "Each removed clock has a break that puts it back and goes red",
      "Every duration in a hold file has a reason and an ending"
    ],
    "depends_on": [
      "road-01-red-base",
      "road-02-filing-decision"
    ],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py",
    "gate_lifecycle": "regression"
  },
  {
    "id": "road-08-review-seats",
    "finding_id": "finding-10",
    "title": "The reviewer is never the builder's family, and a review ends on green checks with no critical finding",
    "allowed_files": [
      "q-system/.q-system/scripts/model_route.py",
      "q-system/.q-system/model-routing.json",
      "q-system/.q-system/scripts/pr-review-agent.sh",
      "q-system/.q-system/scripts/fleet-run.sh",
      "q-system/.q-system/tests/test_model_routing.py",
      "q-system/.q-system/scripts/test/test-review-chain.sh",
      "q-system/.q-system/scripts/test/test-review-later-round-scope.sh",
      "q-system/.q-system/tests/test_reviewer_family.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_reviewer_family.py.json"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/tests/test_model_routing.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_reviewer_family.py",
      "bash q-system/.q-system/scripts/test/test-review-chain.sh",
      "bash q-system/.q-system/scripts/test/test-review-later-round-scope.sh"
    ],
    "acceptance": "Done when: 0 of 20 replayed reviews use the builder's family, and a dead seat is skipped in under 60 seconds.\n\nRUN step (the deployed path, output kept): From the pinned checkout, run the reviewer in its dry mode on one merged Ergo build and one merged Kimi build. Keep the seat each one picked.\n\nLinear ticket: ASK-7844. Size: large.\n\nStarts after: Waits for 1452 (model-routing.json) and 1488 (pr-review-agent.sh).\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "Each seat has a family in the routing table, and the builder's name is read from the build record",
      "When every other family is out: low risk goes to the last seat and is marked degraded, high risk is held with a reason, an ending and a next run",
      "Every round starts in a fresh context. Rounds two and three read only the new commits",
      "The round ends as approved when the checks are green and no critical finding is open. Three rounds stays the limit",
      "A seat with no tools may not raise a major finding, because it cannot run its own claim",
      "A disputed finding has an exit: a test drives the finding's own input through the changed code, and the next round reads that result",
      "Cheap reviewers of another family are not counted as a safety measure"
    ],
    "depends_on": [],
    "bypass_check": "python3 -m pytest -q q-system/.q-system/tests/test_reviewer_family.py",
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
      "python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py"
    ],
    "acceptance": "Done when: 10 of 10 test holds missing one of the three parts are refused and 5 of 5 complete ones are written.\n\nRUN step (the deployed path, output kept): From the pinned checkout, ask `linear-sync.py label` in its dry mode for one hold with no next run. It must refuse and name the missing part.\n\nLinear ticket: ASK-7444. Size: medium.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "Every script that sets a hold label goes through this function, proved by a test that lists the callers from the code",
      "The named script is asked whether it will take this item at its next run, not only whether it exists",
      "A hold whose ending has already happened is not a hold"
    ],
    "depends_on": [
      "road-03-prdos-takes-tickets",
      "road-07-waits-on-evidence"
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
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_review_outcome_watch.py"
    ],
    "acceptance": "Done when: A third patch is refused at the pick in 5 of 5 replayed classes, and 0 of 20 tickets outside those classes are held.\n\nRUN step (the deployed path, output kept): `kipi work --dry` prints the study line for one class that is stopped today, and `launchctl kickstart gui/501/com.kipi.review-outcome-watch` exits 0.\n\nLinear ticket: ASK-7785. Size: medium.\n\nStarts after: Waits for 1432, which edits linear-worker.sh.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "The pick calls `problem_classes.py stop` after next_actor. Exit 1 stops the ticket and starts one study for that class",
      "One study at a time per fleet. Other stopped classes say which one they wait for",
      "Undoing the change that broke main is always allowed",
      "A missing Codex login moves the ticket to the next seat at once, with no 24 hour hold",
      "review-outcome-watch reads runs a day at a time, so no page is full"
    ],
    "depends_on": [
      "road-01-red-base"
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
      "python3 q-system/.q-system/scripts/test/test-linear-dor-failure-reporting.py"
    ],
    "acceptance": "Done when: 20 of 20 new tickets have a stamped order within 30 minutes, each with a test that is red on clean main or an already_done receipt with its proof.\n\nRUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.linear-dor`, then read one real ticket back from Linear and run `work_order.py check` on it. Keep the output and the seconds it took.\n\nLinear ticket: ASK-7867. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "The class is set when the order is written, not guessed later from title words",
      "The order holds: outcome, files, every reader, writer, caller and copy, the test, the class, the live check. Code collects the callers, so a missed one is refused",
      "The live check names the place a person or a job sees the result, and code reads that place back. A field that is stored and never shown fails it",
      "The test must be red on clean main. A test that passes is rewritten, never closed",
      "Already done needs proof: undoing the named lines turns the test red, or the alert's own check answers ok",
      "A ticket about a rule must show one bad case refused",
      "The files' fingerprints are saved, so a stale order is seen",
      "A refusal, a pick or a new ticket starts the writer. The 2 hour run is the backstop",
      "The writer falls back to the plan on a credit error"
    ],
    "depends_on": [
      "road-01-red-base",
      "road-02-filing-decision",
      "road-03-prdos-takes-tickets",
      "road-04-built-search",
      "road-09-hold-writer"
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
      "plugins/kipi-dsse/.claude-plugin/plugin.json"
    ],
    "required_checks": [
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py",
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_scope_hook_fails_closed.py",
      "python3 -m pytest -q gates/opencode-bridge/test_install_bridge.py"
    ],
    "acceptance": "Done when: 5 of 5 hand runs finish (small, medium, small from another repo, one alert, one already done), and 4 of 4 cheats are refused in each.\n\nRUN step (the deployed path, output kept): A Sana agent runs each command from the pinned checkout on the five recorded tickets and saves what each printed. No fleet script calls them yet.\n\nLinear ticket: ASK-3829. Size: large.\n\nBuilt and proved by hand before any caller changes, so a fault here cannot stop the fleet.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "The live step names the place a person sees the result and reads it there. Seven fixes in one day were checked at a chat message or a checkout and never at the page itself",
      "open checks the order again, writes the test file read only, and runs split, load and approve",
      "verify undoes each changed code file in turn. The ticket's test must go red each time",
      "verify also runs the existing mutation tool on changed files. It reports only, and saves the branch rate next to main's rate",
      "A check that could not run is a third answer: repair once, then the ladder gets a tooling fault",
      "A run that leaves new folders behind is refused",
      "The receipts folder, issue_runner.py and the test file are refused to all three builders",
      "The four cheats: change a file outside the list, weaken the test, write a receipt by hand, mark it Done"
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
      "bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh"
    ],
    "acceptance": "Done when: 20 fleet tickets in a row have an opened and a verified receipt made by code (0 of 403 today).\n\nRUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.dispatch`, then read the receipts folder for the ticket it built: two receipts, both for the commit that was pushed.\n\nLinear ticket: ASK-3829. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "The worker calls open before the build and verify after the commit, before the push",
      "One prompt for all three builders: edit files, run the ticket's test, stop. Code commits",
      "The build record names the model that built it",
      "Edits set aside after a refused commit are put back for the next try",
      "The same model gets the exact error once, then the next model, then the ladder. A mismatch at open costs no attempt"
    ],
    "depends_on": [
      "road-08-review-seats",
      "road-10-pick-asks-classes",
      "road-12-road-commands"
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
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_one_reviewer_light.py.json"
    ],
    "required_checks": [
      "python3 -m pytest -q q-system/.q-system/tests/test_one_reviewer_light.py",
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py",
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py",
      "bash q-system/.q-system/scripts/test/test-reviewer-status-identity.sh",
      "bash q-system/.q-system/scripts/test/test-receipt-carry-approval.sh"
    ],
    "acceptance": "Done when: 20 fleet tickets in a row have three sealed receipts, and 0 green lights were posted from anywhere but prd_road.py.\n\nRUN step (the deployed path, output kept): Read the statuses of the next merged fleet pull request with `gh api`, and match the green one to the line prd_road.py logged for the same commit.\n\nLinear ticket: ASK-3829. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "Today four scripts can post green, at five places: the reviewer script, review-risk-lib.sh (two), receipt-carry-approval.sh and cap-ladder.py. All five hand their verdict over instead",
      "A test finds every post of this status from the code, so a new one fails CI",
      "The floor script may still post red. It can never post green",
      "One review record per change, with the carried approvals folded in",
      "review imports the verdict, sorts the findings and seals the ticket in the work folder before the light goes green",
      "converge.sh stops writing to the tracked receipts file"
    ],
    "depends_on": [
      "road-01-red-base",
      "road-07-waits-on-evidence",
      "road-13-worker-joins"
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
      "q-system/.q-system/scripts/linear_done_guard.py",
      "q-system/.q-system/tests/test_linear_sync_close.py",
      "plugins/kipi-dsse/.claude-plugin/plugin.json",
      "q-system/.q-system/tests/test_close_paths.py",
      "q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_close_paths.py.json"
    ],
    "required_checks": [
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_close_paths.py",
      "python3 -m pytest -q q-system/.q-system/tests/test_linear_sync_close.py",
      "python3 -m pytest -q q-system/.q-system/scripts/test_launchd_deploy_gap.py"
    ],
    "acceptance": "Done when: Its answer is right on 20 of 20 replayed closes, and it has seen 20 real sealed records.\n\nRUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.dispatch` after a merge, then read the gate's own log: one answer for that ticket, naming the receipt and the live check it read.\n\nLinear ticket: ASK-3829. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "close needs the sealed record, the merge, and the live check on the copy the jobs run from",
      "launchd-deploy-gap.py (closed pull request 361) answers whether a commit is live for a job. Its stale reference fault is fixed first",
      "The connector guard watches save_issue, UpdateIssue and BulkUpdateIssue. A new setting goes in through the apply script, never by hand",
      "An already_done receipt, or a cancel with a reason code can check, also closes",
      "Moves made by the sweep are counted apart from real returns"
    ],
    "depends_on": [
      "road-02-filing-decision",
      "road-14-one-light"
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
      "python3 -m pytest -q tests/test_triage.py"
    ],
    "acceptance": "Done when: 0 of 3 Chief closers write Done or Canceled themselves, and 3 of 3 hand a proof the gate accepts or refuses with a reason.\n\nRUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.chief.livegate`, then read its log: the ticket went to prd_road.py close and Chief wrote no state.\n\nLinear ticket: ASK-3829. Size: medium.\n\nThis one is built in the chief repository. Its paths are Chief's paths. The runner is told that repository when it is opened.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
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
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py"
    ],
    "acceptance": "Done when: 0 tickets that closed after the switch stay Done for more than 15 minutes without a closing receipt, over 24 hours.\n\nRUN step (the deployed path, output kept): After the switch, close one test ticket through each old closer. Read Linear back: each was moved at most once, and none stayed Done without a receipt.\n\nLinear ticket: ASK-3829. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "A recovered alert closes only on an ok from the alert's own check. Silence does not count",
      "The route job and the hand triage command can suggest and cannot close",
      "The three numbers are counted with road_numbers.py on the day of the switch, 7 days later and 14 days later, and each output is kept on ASK-3829",
      "The switch needs 20 sealed records and both closer issues done. Its date is written, and older tickets are left alone",
      "The lane that switches the gate on also turns off the Linear team setting that marks a ticket Done at merge, in the same step",
      "The closing station makes the live proof, so no ticket waits for a maker that does not exist",
      "More than 2 of 20 stops caused by the road itself puts the gate back to reporting"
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
      "python3 q-system/.q-system/scripts/test/test-lane-mark.py"
    ],
    "acceptance": "Done when: 0 held tickets lack a reason, an ending or a next run, counted on the live board from the pinned checkout.\n\nRUN step (the deployed path, output kept): `kipi work --dry` and `stall-sweep.py` in its dry mode from the pinned checkout. Every held line names all three parts.\n\nLinear ticket: ASK-7444. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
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
      "python3 -m pytest -q plugins/kipi-core/skills/rca/scripts/test_rca_lint.py"
    ],
    "acceptance": "Done when: On replay of the recorded months, the wide count flags every class the three-patch rule flags plus at least 1 it missed, and 5 of 5 studies ran their own prediction.\n\nRUN step (the deployed path, output kept): From the pinned checkout, run `problem_classes.py refresh`, then `packet` for one stopped class. Keep the two counts, the open study it names and the cards it prints.\n\nLinear ticket: ASK-7785. Size: large.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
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
      "road-18-waits-rest"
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
      "python3 -m pytest -q q-system/.q-system/tests/test_ticket_decision.py"
    ],
    "acceptance": "Done when: On the last 7 recorded days of alerts: 0 exact duplicates open a second ticket, 100 percent of new tickets carry a class or the word new, and 0 good lines are lost.\n\nRUN step (the deployed path, output kept): From the pinned checkout, send one recorded repeat through `alert-to-linear.py`. The old ticket is named and no new one is made.\n\nLinear ticket: ASK-7789. Size: medium.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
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
      "bash q-system/.q-system/scripts/test/test-worker-starts-review.sh"
    ],
    "acceptance": "Done when: 10 of 10 recorded tests that measured the machine are flagged, at most 2 of 40 good tests are, and the three worker tests give the same answer 20 times out of 20 on one commit.\n\nRUN step (the deployed path, output kept): Write one test file that reads the real clock through the live hook in a scratch folder. The write is refused with the reason.\n\nLinear ticket: ASK-7804. Size: medium.\n\n1490 steadied the refusal test on 2026-12-22. This issue proves all three.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "A test that reads the wall clock, opens a socket or names a live path is refused, unless its line says why",
      "Only new and changed test files are judged, so old ones do not stop anyone",
      "The three worker tests that change their answer between runs of one commit are made steady"
    ],
    "depends_on": [
      "road-01-red-base",
      "road-03-prdos-takes-tickets"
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
      "python3 q-system/.q-system/scripts/test/test-fleet-health-daily.py"
    ],
    "acceptance": "Done when: 42 of 42 jobs name their effect (4 today) and run from a pinned copy (29 today), or are listed with the reason they cannot.\n\nRUN step (the deployed path, output kept): `launchctl kickstart` each job whose plist changed, one at a time, then run job_effect.py from the pinned checkout and keep its table.\n\nLinear ticket: ASK-7575. Size: large.\n\nStarts after: Waits for 1452, which edits the launchd health job, and for 1488 and 1492, which edit checkout-follow.py.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "A job that exits 0 and changed nothing is reported",
      "The job wrapper retries a failed job once, then the ladder has it",
      "The launchd health check runs every hour",
      "No job writes a tracked file in the shared checkout, so checkout-follow can move it. It was 22 commits behind on 2026-12-22",
      "Main's own tests are watched in every registered repository, and a repository that could not be read is named (24 listed, 21 were dropped in silence before)"
    ],
    "depends_on": [
      "road-11-work-order",
      "road-17-closers-and-switch"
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
      "python3 -m pytest -q q-system/.q-system/scripts/test/test_merge_survival.py"
    ],
    "acceptance": "Done when: Every merge of the last 30 days has one row with its builder, its rounds and whether a later fix touched it, and the rate per model is printed next to the 4.5 percent outside number.\n\nRUN step (the deployed path, output kept): `python3 q-system/.q-system/scripts/merge-survival.py` from the pinned checkout. Keep the table.\n\nLinear ticket: ASK-7785. Size: small.\n\nNew since the design. It is the fifth of the eight research changes.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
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
      "python3 q-system/.q-system/scripts/test/test-linear-dor-failure-reporting.py"
    ],
    "acceptance": "Done when: 100 percent of open tickets have a work order, a valid hold or a closing receipt. About 300 are open today.\n\nRUN step (the deployed path, output kept): `python3 plugins/kipi-dsse/scripts/work_order.py census` from the pinned checkout, before and after. The count of tickets with none of the three is 0.\n\nLinear ticket: ASK-3829. Size: medium.\n\nThe old tickets go down the road that exists by then. The drafter is in the file list because it picks what to write next.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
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
      "python3 q-system/.q-system/scripts/test/test-pr-owner.py"
    ],
    "acceptance": "Done when: 0 open changes in the fleet repositories lack a next actor. 1090 has had none since 2026-12-11.\n\nRUN step (the deployed path, output kept): `launchctl kickstart gui/501/com.kipi.pr-owner`, then read pr-owner.log: one line per open change, each with a script and a time.\n\nLinear ticket: ASK-7444. Size: small.\n\nAdded from the second addendum to the design. It was split from road-18 because it is a separate job.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
    "deliverables": [
      "An unknown author or branch name gets the read and decide step, never a skip",
      "The lane that builds this reads 1090 and decides it"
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
      "python3 -m pytest -q plugins/kipi-dsse/scripts/test_road_numbers.py"
    ],
    "acceptance": "Done when: One run prints all three numbers from real records: classes stopped at the right station out of 24, Done tickets that came back within 7 days with sweep moves counted apart, and open tickets with closed and opened per week.\n\nRUN step (the deployed path, output kept): `python3 plugins/kipi-dsse/scripts/road_numbers.py` from the pinned checkout. Keep the first output. It is the baseline before the switch.\n\nLinear ticket: ASK-7785. Size: medium.\n\nAdded from the review of this document. The proof plan named three issues that did not count these numbers. The targets are 20 of 24, under 10 percent, and falling each week.\n\nThe status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.",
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
  }
]
```
