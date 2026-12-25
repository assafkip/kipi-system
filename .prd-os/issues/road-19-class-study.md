---
id: road-19-class-study
title: A study of a repeated problem ends in a check, and the class is counted again after it
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/problem_classes.py
  - q-system/.q-system/problem-classes.json
  - plugins/kipi-core/skills/rca/scripts/rca-lint.py
  - plugins/kipi-core/skills/rca/scripts/test_rca_lint.py
  - q-system/.q-system/scripts/fable-escalate.py
  - q-system/.q-system/scripts/cap-ladder.py
  - plugins/kipi-dsse/scripts/work_order.py
  - plugins/kipi-dsse/scripts/test_work_order.py
  - q-system/.q-system/tests/test_problem_classes.py
  - q-system/.q-system/tests/test_fable_escalation.py
  - plugins/kipi-core/.claude-plugin/plugin.json
  - plugins/kipi-dsse/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_problem_classes.py
  - python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_work_order.py
  - python3 -m pytest -q plugins/kipi-core/skills/rca/scripts/test_rca_lint.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-19-class-study.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_problem_classes.py"
gate_lifecycle: regression
depends_on: [road-04-built-search, road-11-work-order, road-15-close-gate-reports, road-18-waits-rest, road-27-session-lanes]
deliverables_count: 10
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-21 at=2026-12-23T11:58:48Z -->

# A study of a repeated problem ends in a check, and the class is counted again after it

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: On replay of the recorded months, the wide count flags every class the three-patch rule flags plus at least 1 it missed, and 5 of 5 studies ran their own prediction.

RUN step (the deployed path, output kept): From the pinned checkout, run `problem_classes.py refresh`, then `packet` for one stopped class. Keep the two counts, the open study it names and the cards it prints.

Linear ticket: ASK-7785. Size: large.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] A renamed ticket cannot walk around a stop: the body's own log symptom is matched, not only the title words
- [ ] A stop stays on when the next patch merges. Only a finished study lifts it
- [ ] A note that carries the two marker lines but is not committed, or names no check, does not lift a stop or reset the count
- [ ] Two counts per class: failed patches in a row, and all reports over the last months
- [ ] One open study per class. A later repeat attaches to it and never opens a second one
- [ ] A study is finished only when it names a check in code that runs. A study that ends in a note is refused
- [ ] The class is counted again after the fix lands, and the number is saved beside the old one
- [ ] The study predicts one failure nobody reported, a script runs it, and removing the fix brings the problem back
- [ ] Earlier failed fixes reach the next builder as short cards of symptom, cause and fix, only when the class match is confident
- [ ] A class closes after 7 days with an ok from its own check. The 12 job collision cases are read first
