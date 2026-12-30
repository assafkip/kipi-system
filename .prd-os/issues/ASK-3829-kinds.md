---
id: ASK-3829-kinds
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/work-rules.json
  - q-system/.q-system/scripts/change-size.py
  - q-system/.q-system/scripts/test_change_size.py
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
  - q-system/.q-system/road-files.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_change_size.py
  - bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/work-rules.json
run_step: "the real page change of the consulting site is kind page with its order beside it; 988 merged changes replayed, no code or steering change gets less"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T18:49:52Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

One script answers which kind of change this is, and the light lane asks it. Today a page change that carries its own order is read by a model, because the order's line required_checks counts as a risk. 1. New table q-system/.q-system/work-rules.json: the kinds of files, from strict to loose, and for each kind whether a ticket names a test and how many model reads it gets. 2. change-size.py is the one that reads it and answers (--kind). The strictest file wins, anything unknown is code, the risk list wins, a page whose own script changed is code, an unreadable table means that everything steers. The order's own records do not raise the kind. 3. The light lane of pr-review-agent.sh asks change-size.py once (--lane); its two inline programs for size and risk are deleted. Code and steering files get what they get today. Part 2 is the close that takes such an approval, and the ticket that asks for no test. Searched on origin/main: light lane, no model review, is_light, pr_uncounted, tiny_problem, size_class, doc_only, _is_code, risk_classes, page look; found: is_light in change-size.py decides what counts to 300 lines and nothing else, light_lane_why in the reviewer asks size and risk with two inline programs, tiny_problem in check_budget.py asks the same for tiny, _approval in issue_runner.py refuses every light approval, pr-owner.py then buys the full read. Missing: one answer to what kind a change is, and a close that asks it.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: One script answers which kind of change this is, and the light lane asks it. Today a page change that carries its own order is read by a model, because the order's line required_checks counts as a risk. 1. New table q-system/.q-system/work-rules.json: the kinds of files, from strict to loose, and for each kind whether a ticket names a test and how many model reads it gets. 2. change-size.py is the one that reads it and answers (--kind). The strictest file wins, anything unknown is code, the risk list wins, a page whose own script changed is code, an unreadable table means that everything steers. The order's own records do not raise the kind. 3. The light lane of pr-review-agent.sh asks change-size.py once (--lane); its two inline programs for size and risk are deleted. Code and steering files get what they get today. Part 2 is the close that takes such an approval, and the ticket that asks for no test. Searched on origin/main: light lane, no model review, is_light, pr_uncounted, tiny_problem, size_class, doc_only, _is_code, risk_classes, page look; found: is_light in change-size.py decides what counts to 300 lines and nothing else, light_lane_why in the reviewer asks size and risk with two inline programs, tiny_problem in check_budget.py asks the same for tiny, _approval in issue_runner.py refuses every light approval, pr-owner.py then buys the full read. Missing: one answer to what kind a change is, and a close that asks it.
Readers: change-size.py reads the table, pr-review-agent.sh reads its answer
Writers: work-rules.json is written by hand in a pull request
Callers: pr-review-agent.sh light lane
Copies: the jobs' copy ~/.local/state/kipi/dispatch/kipi-system, moved by its own job, every instance's q-system, written by the fleet updater
Deliberate break: A page whose own script changed is called a page again; the test for it has to go red.
Live check: the real page change of the consulting site is kind page with its order beside it; 988 merged changes replayed, no code or steering change gets less

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-30T19:16:31Z
Reason: cut in two: 337 lines, over the limit of 300. This part is the answer and the light lane; the close and the ticket are part 2

Before:
- allowed_files: ['q-system/.q-system/work-rules.json', 'q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/test_change_size.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/test/test-pr-review-light-lane.sh', 'q-system/.q-system/road-files.json', 'plugins/kipi-dsse/scripts/check_budget.py', 'plugins/kipi-dsse/scripts/issue_runner.py', 'plugins/kipi-dsse/scripts/prd_road.py', 'plugins/kipi-dsse/scripts/test_import_review.py', 'plugins/kipi-dsse/.claude-plugin/plugin.json']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_change_size.py', 'python3 -m pytest -q -p no:cacheprovider plugins/kipi-dsse/scripts/test_import_review.py', 'bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh']
- disallowed_files: []
- run_step: the two real page changes of the consulting site, without the test file, close an order on a copy without a model read; 988 merged changes replayed, no code or steering change gets less

After:
- allowed_files: ['q-system/.q-system/work-rules.json', 'q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/test_change_size.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/test/test-pr-review-light-lane.sh', 'q-system/.q-system/road-files.json']
- required_checks: ['python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_change_size.py', 'bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh']
- disallowed_files: []
- run_step: the real page change of the consulting site is kind page with its order beside it; 988 merged changes replayed, no code or steering change gets less
