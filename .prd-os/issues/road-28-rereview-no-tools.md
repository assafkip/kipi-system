---
id: road-28-rereview-no-tools
title: Every change merged on a review without tools is read again by Opus
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/rereview_no_tools.py
  - q-system/.q-system/scripts/test/test_rereview_no_tools.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_rereview_no_tools.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_rereview_no_tools.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-28-rereview-no-tools.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/scripts/test/test_rereview_no_tools.py"
gate_lifecycle: regression
deliverables_count: 9
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-10 at=2026-12-23T11:58:48Z -->

# Every change merged on a review without tools is read again by Opus

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: every PR on the list has a review record by Opus with tools, and every confirmed major that is still on main has its own ticket back in the worker queue. The rebuilt list is the target, and it grows until the window closes. At the start it has 277 PRs merged from December 19 8:20 PM to December 22 5:55 PM Pacific, 212 of them with no Opus read at all. The RCA's 196 and 135 are the same count over its shorter window.

Founder, voice, 2026-12-22 5:55 PM Pacific, verbatim: "Have Opus re-review every PR that merged on a no tools approval."

### What it is

- A Sana agent started this batch at 5:55 PM on 2026-12-22. This issue is its home on the road: the script goes in the repository, with a test, and the number is counted from its ledger. Take the agent's script. Do not write a second one. The list and the reviews stay outside the repository, because this repo is public and they name client repos.
- The list: every PR in a fleet repo that merged with a last main review by a seat with no tools, since Codex went out. PRs merged after that count too, until `road-08a-tools-fork` is live. HIGH-risk paths go first.
- The seat is Opus, by his words, also while Codex is up.
- It resumes. The ledger is `~/.local/state/kipi/rereview-no-tools/ledger.jsonl`, one row for each PR and head, one writer. A second run skips a finished row.
- At most two reviews at once. It waits while the 1-minute load is 15 or more, or free disk is under `FLOOR_GB`. The script imports that constant from `disk_janitor.py` (5.0 today) and holds no disk number of its own. The 8 GB in the first version of this spec was invented. The running script already says 5.0.
- `assert-degraded-batch-rereviewed.sh` on main did a check like this once, for 8 PRs. Read verdict records through the same resolver it uses, `repo-slug-lib.sh`. Never add a second naming rule.
- It uses the replay mode of `pr-review-agent.sh`, which posts no light and spends no round.
- A major counts only with a command run against current origin/main and its output. One that main has already fixed is written down as fixed.
- A confirmed major goes as a comment on the PR's own ticket, and that ticket returns to the worker queue. No new ticket. A ticket the worker skips is not back in the queue: before it moves the ticket, the script takes off `needs-live-check` and `step0:already-built` with `linear-sync.py unblock`, because the fault disproves both. `needs-scope` comes off only when the writer is at its cap; before that the writer is the next actor. When a label will not come off, the ticket is not counted as returned, `status` lists it with the label, and the next run tries again. After `road-09-hold-writer` this is one call, `requeue --fault`.

Next actor for the batch: its own detached run.

### When the ticket may close

The build can start now, and the spec closes with it. The ticket cannot close before `road-08a-tools-fork` is live, because until then a new PR can still merge on a review without tools. `status` prints the window as open or closed. It is closed when the pinned checkout has the fork and the list was rebuilt after that. With the window open, `status` exits 1 even at 0 left, so a passing zero in the middle does not close the ticket.

One mutant for each decision point, and each must turn a named test red: (1) a PR with a tools review is put on the list; (2) a finished row runs again; (3) a major with no command counts; (4) a major already fixed on main returns its ticket; (5) the load gate is ignored; (6) `status` exits 0 at 0 left while the window is open; (7) a ticket that still has `needs-live-check` counts as returned; (8) a capped `needs-scope` stays on; (9) the script has a disk number of its own.

The first required check is a new test file. Commit it red before the code.

RUN step (the deployed path, output kept): `python3 ~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/rereview_no_tools.py status`. It prints the list size, reviewed, left, confirmed majors, still on main, and tickets returned. Done is window closed, 0 left, and tickets returned equal to majors still on main.

### The findings nobody holds

On 2026-12-23 the ledger showed 26 majors as `still_present`. Three of them are on tickets that are Done again: ASK-7321, ASK-7452 and ASK-7455. All three are fixed on main. That leaves 23, on 14 tickets, and no session lane has them. They stay on their tickets. No new ticket.

- `linear-worker.sh` picks each one up, on its own ticket, in the order of the queue. Its pick skips a ticket with `needs-live-check`, so this script takes that label off first, as above.
- `road-36-done-answers-the-open-finding` keeps such a ticket from closing with no answer. `road-36b-builders-get-the-finding` puts the finding in the builder's prompt.
- The word in the ledger is old as soon as main moves. So `status` runs each open finding's command again on a clean checkout of main and counts what it reads now: STILL_PRESENT, NOT_PRESENT, or could not run. It prints the ticket and its state for each one that is left. A ticket that is Done with a finding still present is not returned.
- Each command runs in a temp folder of its own, and the script removes it. Of the 35 scripts kept so far, 26 have no line that cleans up.

Linear ticket: ASK-7844. Size: medium.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] The list is built by code from the review records, HIGH-risk paths first
- [ ] The batch resumes from its ledger and never reads a finished row twice
- [ ] A major counts only with a command run against current main and its output
- [ ] A confirmed major that is still on main puts its own ticket back in the worker queue, with the proof as a comment
- [ ] `status` prints the window, the list size, reviewed, left, confirmed, still on main and returned, and it fails while the window is open
- [ ] A returned ticket has no label the worker skips, or `status` names the label and the script that takes it next
- [ ] The disk stop is FLOOR_GB, imported
- [ ] `status` runs every open finding again on current main and prints each one left with its ticket and state
- [ ] No temp folder is left by a finding's command
