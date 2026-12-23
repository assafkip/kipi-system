---
id: road-30-learnings-at-close
title: A road issue closes with one entry in the learnings document
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - plugins/kipi-dsse/scripts/issue_runner.py
  - plugins/kipi-dsse/scripts/test_close_learning.py
  - plugins/kipi-dsse/commands/issue-closeout.md
  - plugins/kipi-dsse/.claude-plugin/plugin.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_close_learning.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-30-learnings-at-close.md
required_reviews: []
bypass_check: "python3 -m pytest -q plugins/kipi-dsse/scripts/test_close_learning.py"
gate_lifecycle: regression
depends_on: [road-03-prdos-takes-tickets]
deliverables_count: 3
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-21 at=2026-12-23T11:58:48Z -->

# A road issue closes with one entry in the learnings document

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 10 road issues in a row close with one dated entry each in the learnings document, and a close with no entry is refused in 1 of 1 replay.

Founder, voice, 2026-12-22 5:56 PM Pacific, verbatim: "I also want to continue the learning in the document that we made of how we are using builds with multiple types of models. And I want to combine these new learnings about the tools issue and the other problems. And I want it to continue to compound until we're done building."

### What changes

- The document is `q-system/output/research/ergo-chief-2026-12/findings.md` in the main checkout, section "Running log of learnings". It is local on purpose. The lead put the first four entries in at 5:56 PM.
- `issue_runner.py close` takes `--learned "<what this build showed>"`. It writes one entry: the date, the issue, the model that built it, the model that reviewed it, whether that seat had tools, and the sentence. The runner fills in all but the sentence from the receipts, so an agent does not report on itself.
- The path comes from `learning_log` in the PRD's frontmatter. A PRD with no such line closes as before, and the close says so. This PRD has the line already.
- An empty sentence is refused. "Nothing new" is allowed and is counted, so a log full of it can be seen.

One mutant for each decision point, and each must turn a named test red: (1) a close with no entry passes; (2) an empty sentence passes; (3) the model name is taken from the agent; (4) a failed write still closes the issue.

The first required check is a new test file. Commit it red before the code.

RUN step (the deployed path, output kept): close the next road issue from the pinned runner, `python3 ~/.local/state/kipi/dispatch/kipi-system/plugins/kipi-dsse/scripts/issue_runner.py close --learned "<sentence>"`, then read the last entry of the document. Its issue id and its two model names match the receipts.

Until this is live the lead adds an entry by hand for every lane result.

Linear ticket: ASK-3829. Size: small.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] Close refuses with no learning sentence when the PRD names a learnings document
- [ ] The entry names the builder, the reviewer and whether it had tools, read from the receipts
- [ ] A PRD with no learnings document closes as before, and the output says so
