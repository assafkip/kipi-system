---
id: road-08a-tools-fork
title: A review that needs tools goes to a seat with tools, and a text-only review goes to Kimi or Ergo
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/model_route.py
  - q-system/.q-system/model-routing.json
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/fleet-run.sh
  - q-system/.q-system/scripts/bedrock_review.py
  - q-system/.q-system/scripts/review-risk-lib.sh
  - q-system/.q-system/scripts/review-tier.py
  - q-system/canonical/decisions.md
  - q-system/.q-system/tests/test_model_routing.py
  - q-system/.q-system/tests/test_ticket_route.py
  - q-system/.q-system/scripts/test_review_risk.py
  - q-system/.q-system/scripts/test/test-review-chain.sh
  - q-system/.q-system/scripts/test/test-review-later-round-scope.sh
  - q-system/.q-system/scripts/test/test-review-degraded-provenance.sh
  - q-system/.q-system/scripts/test/test-degraded-approval-gate.sh
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_model_routing.py
  - python3 -m pytest -q q-system/.q-system/tests/test_ticket_route.py
  - python3 q-system/.q-system/scripts/test_review_risk.py
  - bash q-system/.q-system/scripts/test/test-review-chain.sh
  - bash q-system/.q-system/scripts/test/test-review-later-round-scope.sh
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-08a-tools-fork.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_model_routing.py"
gate_lifecycle: regression
depends_on: [road-08b-cap-keeps-the-work]
deliverables_count: 12
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-10 at=2026-12-23T11:58:48Z -->

# A review that needs tools goes to a seat with tools, and a text-only review goes to Kimi or Ergo

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: reviews of code changes answered by a no-tools seat fall from 425 (December 21 4:41 AM to December 22 5:26 PM Pacific, 36.75 hours, three repos) to 0 over the first 36.75 hours after the deploy. The count reads `tools` and `needs_tools` on each review record. It does not read the model's name or family, so it is the same whether Codex or Opus answered. The 425 may include some text-only changes: the study did not split them. The replay runs the fork on them first and prints both parts.

Second number: 0 HIGH merges without two approvals from two different tools seats (or one and a live PASS receipt), and 0 HIGH changes held only because Codex is out.

### The rulings

Founder, voice, 2026-12-22 about 5:36 PM Pacific, verbatim: "If we need a model with tools, it should be Opus, and there should be a fork saying, 'Does this need tools? Go to Opus. Does this not need tools? Go to Kimi or the other one.'"

Founder, voice, 5:53 PM, verbatim: "Why would reviewer with no tools leave a note? What's the point of that?" Decided by the One Road lead the same minute: there is no note. The no-tools seat is not called on a job that needs tools. Reason: the fork already answers it, and a note costs a call and adds noise to the PR. This replaces changes 2 and 3 of the RCA where they give Kimi a text note or a first read on a code change.

Founder, voice, 5:54 PM, verbatim: "I just reset my usage on Codex. So you can use Codex. But also, I have two accounts. So ensure that you actually checked the other account." Measured by the lead: both logins answered "OK" with exit 0 through `fleet-run.sh review`. So the tools order is Codex primary, Codex second login, Opus. The RCA's cost, about 275 reviews a day moving to Opus, applies only while both Codex logins are out.

### The fork

One function in `model_route.py`, called by `pick`. It reads the changed file list. It never asks a model.

- A path is text when its suffix is in `DOC_SUFFIX` of `review-tier.py` (.md, .markdown, .txt, .rst) and it is not under a `test`, `tests` or `fixtures` folder. A text file there is test input.
- Every other path needs tools: code, tests, scripts, hooks, config, data, a plist, a file with no suffix, a suffix nobody listed. A rename counts both names. A deletion and a mode change count.
- One path that needs tools makes the job need tools. An empty or unreadable list needs tools.
- Needs tools: `codex:primary`, `codex:secondary`, `claude:seat` (Opus).
- Text only (a spec, a PRD, docs, an RCA): `bedrock:us.moonshotai.kimi-k3.1`, then `bedrock:us.amazon.ergo-1.0`. The verdict there is a full verdict, because nothing has to be run.
- Each job row gets `needs_tools`: true, false or `from-diff`. Each seat gets `tools` and `family`. A missing field means "needs tools" for a job and "has none" for a seat.
- The checks that hold this are `test_model_routing.py` (the fork and the table), `test_review_risk.py` (the second signal) and `test-review-chain.sh` (the door, the record and the wait).
- Builds do not move. `pick --job worker` still answers Ergo, then Kimi, then Opus. OpenCode gives the builder its tools.

`fleet-run.sh review` is the door every caller uses, so it checks too. With a `bedrock:` seat it reads the `diff --git` lines of the prompt and of `pr.diff` in the context folder, and refuses when one needs tools. That stops the Kimi row in `/issue-review` on a code diff with no edit to that command. The row's text stays there.

The door fails closed. For a `bedrock:` review the file list comes from three places: a new `--files-from <file>` argument, the `diff --git` lines of the prompt, the `diff --git` lines of `pr.diff` in the context folder. Every list that is there is joined with the others, so an argument that says text cannot hide a diff that has code. With no list, or an empty one, the door exits 2 before any call and prints: `no file list: pass --files-from <file>, or use codex:primary, codex:secondary or claude:seat`. A caller with a text job, such as `/prd-review`, passes the path of the PRD that way. `road-29-ask-ledger` puts the argument in that command's text. Until then the refusal line tells the caller what to pass, and Codex is first in that command's table anyway.

### The light lane is not a seat

`pr-review-agent.sh` has a light lane: a very small change with no risk class goes green on its tests, with no model read. The founder asked for that on 2026-12-02 ("File it, don't do a full review on a tiny change"), and it stays. It has its own record writer, and today it also answers a push that comes after a model has already read the PR. On PR 1325 a push at the review cap got a green light with 0 model reads, and each later push would too. The re-review proved it on main (ledger row 1325, `repro-1.sh`).

- The light lane runs only when the PR has no usable model round on any earlier head. With one, the push gets a delta review by a tools seat, also at the cap. A small push is a cheap delta.
- Its record says `lane: light`, `tools: false`, `needs_tools` from the fork, and 0 rounds. It is the one record without tools that stays usable on a code change, and only under the rule above. `second_signal` never takes it. The done number counts these apart from seat reviews and prints how many there were.
- The light lane's own record writer goes. It uses the one writer every other record uses, so it cannot leave out a field.

### When no tools seat answers

The PR waits. No light is posted, no round is spent, and a no-tools read is not a stand-in. The log line names the reason (each seat and its own error) and the next actor: `review-redrive.py`, which the dispatcher runs every 15 minutes and which already takes a head with no light. One health line a day goes to `~/.config/kipi/review-seats-health.log`, written by `pr-review-agent.sh`. It is a log line and never a ticket, because no builder can fix a spent limit.

### HIGH changes

Two reads, both from tools seats, each in a fresh context. The second seat is the next tools seat in the table whose `reviewed_by` differs from the first, another family first. With Codex up, that is Codex and Opus. With both Codex logins out, it is `claude-opus-5` and `claude-opus-5-5`, both in `known_models`, and the record says `same_family: true`. That keeps two reads without parking the PR. A plain hold parked 39 PRs before (gate 50, removed by ASK-3832). A live PASS receipt still counts as the second signal.

`second_signal` in `review-tier.py` today compares names only. It must also refuse a record without `tools: true`.

### The builder's family

Among the seats that can do the job, prefer another family than the builder's. When none is up, a seat with tools wins and the record says `same_family: true`. Claude sessions built all three cases below, so a rule on family alone would leave no reviewer when Codex is out. The done number of the old road-08, "0 of 20 reviews use the builder's family", is dropped for that reason.

### The record

`fleet-run.sh` says what the seat had, from the table. The model cannot claim it. `pr-review-agent.sh` writes `tools`, `needs_tools` and `same_family` on every record, in its one record writer. Opus on a tools job is no longer `degraded`. A record with `needs_tools: true` and `tools: false` is never usable. A blocker or major on a tools job carries the command that was run and its output. Without them it is a minor.

### Reproducer, from the real records

Red on main first. Add cases to `test_model_routing.py`, `test_review_risk.py` and `test-review-chain.sh`. Use the fields below and the real file lists of the PRs. Never copy review text: this repo is public.

- ASK-7814, PR 1482. Four main reviews, all by Kimi, three of them APPROVE. Last record: head `fce0a650e`, `degraded: false`. The diff has .py, .sh, .json and fixture .txt files. Main picks Kimi. The fork must not.
- ASK-7444, PR 1489. Four main reviews by Kimi. Last record: head `27b6b1535`. The diff has .py, .sh, .plist and .json files.
- ASK-7789, PR 1479. Six main reviews by Kimi. Last record: head `a7744954d`.
- The other side: this PRD and the road specs alone, all .md. The fork answers Kimi, then Ergo. Add one .json to the list: it answers Codex. Both are asserted.
- 20 recorded builds: 0 change seat.
- An empty context: a prompt that describes a code change, no `pr.diff`, no argument. Main calls Kimi. The door must exit 2 with 0 calls.
- PR 1325, from its rounds and file list: three model rounds, the last one an approval, then a small push. Main posts green with 0 reads. The new head must get a delta review.

One mutant for each decision point, and each must turn a named test red: (1) an unknown suffix reads as text; (2) an empty list reads as text; (3) one code file among text files is ignored; (4) a missing `tools` on a seat reads as true; (5) the door skips its check; (6) `second_signal` accepts a record without tools; (7) the no-seat wait falls through to Kimi; (8) the build job goes through the fork; (9) a bedrock review with no file list passes the door; (10) `--files-from` with a text path hides a code diff in the prompt; (11) the light lane answers a push after a model round.

### Order

After `road-08b-cap-keeps-the-work`, because both edit `pr-review-agent.sh`.

Ahead of open change 1452, not on top of it. 1452 changes one line of `model-routing.json`, the `why` text of `routes.bedrock`. This issue leaves that line alone. `git merge-tree` of 1452 on main at 62f2ab3d2 merges `model-routing.json` cleanly. GitHub shows 1452 as conflicting because it also appends to `.prd-os/receipts.jsonl`, and GitHub does not run the union driver. Nothing here needs 1452, and it has no date. The one that lands second takes main in. Change 1488 has merged, so it is no longer waited for.

`decisions.md` is also in `road-02` (open change 1479). Add the new ruling at the end of the file. The one that lands second takes main in and keeps both entries.

### RUN step (the deployed path, output kept)

After the merge, and once `git -C ~/.local/state/kipi/dispatch/kipi-system log -1` shows it:

1. `gh pr view 1489 -R assafkip/kipi-system --json files -q '.files[].path' > /tmp/road08a-code.txt`, then `python3 ~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/model_route.py pick --job review --files-from /tmp/road08a-code.txt`. It prints codex:primary, codex:secondary, claude:seat and no bedrock line.
2. `echo .prd-os/prds/prd-one-road-2026-12-23.md > /tmp/road08a-text.txt`, then the same command on that file. It prints the Kimi link, then the Ergo link.
3. `python3 ~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/model_route.py pick --job worker`. It prints Ergo, as before.
4. `bash ~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/pr-review-agent.sh <the next open code PR> --repo ~/projects/kipi-system --post`. Its record in `~/.config/kipi/pr-reviews/` says `tools: true` and `needs_tools: true`.

Then measure the done number 36.75 hours later.

### This PRD's own approval

Kimi approved this PRD. The fork calls a PRD review a text job, so that verdict is valid under the rule. The founder asked for a plan that is reviewed, and this one names files and commands that a text read cannot check. So the lead runs one Codex review of the amended PRD right after the amendment merges. That does not wait for this build. Its number: 1 Codex review of the amended PRD on record, and 0 of its findings pending.

### When it closes

The founder asked on 2026-12-22 at 5:33 PM to be told when the lead can move to Opus 5.6: "Okay, I want you to let me know when I should do that." The trigger is this issue and `road-03-prdos-takes-tickets` both VERIFIED on their tickets. The lead session that closes the second one tells him in its reply. Its number: 1 message sent, on that day.

Study, in the main checkout and not committed: `~/projects/kipi-system/q-system/output/rca/rca-finished-work-split-at-review-cap-2026-12-22.md`, changes 1 to 3, as changed by the lead's decision above.

Linear ticket: ASK-7844. Size: large.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] The fork reads the changed files in code, and every job and seat in the table says what it needs or has
- [ ] A review of a code change is never sent to a seat without tools, and the door refuses one that tries
- [ ] A text-only change gets a full verdict from Kimi, then Ergo
- [ ] Every review record carries tools, needs_tools and same_family, and Opus on a tools job is not marked degraded
- [ ] With no tools seat up, the change waits with a reason, a next actor and one health line a day
- [ ] A HIGH change needs two approvals from two different tools seats, or one and a live PASS receipt
- [ ] The builder's name is read from the build record, and another family is preferred among the seats that can do the job
- [ ] Every round starts in a fresh context. Rounds two and three read only the new commits. A seat that is down is skipped in under 60 seconds
- [ ] The round ends as approved when the checks are green and no critical finding is open. Three rounds is the limit
- [ ] The ruling is in decisions.md as [USER-DIRECTED] with the verbatim quote. It names the parts of RULE-2026-12-19-ROUTE it replaces for reviews that need tools: 'then us.moonshotai.kimi-k3.1 on Bedrock' and 'Opus only when Kimi cannot be reached, stamped as degraded'
- [ ] The door refuses a Bedrock review with no file list, before any call, and prints what to pass
- [ ] The light lane never answers a push on a change that a model has already reviewed, and its record says it is the light lane
