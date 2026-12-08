# No Orphan Findings (ENFORCED)

Anything you find that is real but out of scope for the current work is CAPTURED,
never just mentioned. A mention in chat is a silent drop. The operator has ADHD
and will not revisit a backlog that lives only in a scrolled-past message.

## The rule

When you notice a real issue you are not fixing right now (adjacent bug, missing
filter, a `deferred` review finding, a "we should also..."), the next action is a
capture, not a sentence:

```bash
python3 plugins/prd-os/scripts/prd_runner.py spillover add \
  --source <prd-or-issue-id> --severity <medium|high|major|blocker> --desc "<what it is, concretely>"
```

Capture (medium and up) = a ledger row in `.prd-os/spillover.jsonl` AND one Linear issue for Sana
(via `alert-to-linear.py`, id on the row). A NEW minor is never queued: fix it now or reject it with a reason. A promise about the future is an orphan too: `named-emitter.md`. Exception, RULE-2026-12-08-A (ASK-6627): a finding whose cell (severity x text names a PR) is `ledger_only` in `q-system/.q-system/spillover-filing-rule.json` (generated from the verdict log; the filer ignores a listed cell whose counts miss the bar or differ from the table's measured `cells`) keeps its open ledger row and opens no NEW Linear issue (link `ledger-only`, re-decided each run; an append to an existing ticket still happens); `blocker` and `high` always file; no table files everything.

## How items leave the ledger (only two ways)

- **Fixed:** build it through the normal reproducer-first issue flow, close that
  issue, then `spillover resolve <id> --resolution-ref <closed-issue-id>`. Resolve
  refuses unless the referenced issue is actually closed.
- **Voided:** if it turns out not to be a real item, `spillover resolve <id>
  --void "<reason>"`. The reason is recorded; the item is not deleted.

There is no third way. You cannot hand-clear the gate.

## Deterministic backstops

Rule-ID: RULE-2026-11-25-BACKSTOP
Enforced by: q-system/.q-system/scripts/test_enforcement_claim_lint.py

- A `deferred` medium-and-up finding AUTO-creates the item + Linear issue in BOTH findings
  systems (findings_writer + issue_findings); `add` or defer of a minor/low/nit exits 2.
  held_by: plugins/prd-os/tests/test_spillover_minor_tier.py
- The fable-discipline lint blocks deferral language written into CODE without a
  capture (`# spillover-skip` acks an already-captured line).
  held_by: plugins/prd-os/skills/fable-discipline/scripts/test_fable_discipline_lint.py
- `prd_runner.py gates run` fails on an open `blocker`, `major` or `high` item
  that the run's scope opened (the active issue or PRD, or any item when no scope
  is active), and on an inherited item only when it is a `blocker`. Minor items and
  other inherited items are counted and printed, not blocking (the enforcement of
  last resort). held_by: plugins/prd-os/tests/test_spillover_combined_rule.py
- `spillover-linear-check.py` (daily launchd) retries failed Linear filings, alerts Sana once; never blocks.

## Reporting

At issue-closeout / prd-archive, report every spillover item the work touched:
the item, the issue that resolved it, the fix, and how it affected the system.
"Done" means the ledger is clean or every open item is named with its plan.

## Does NOT apply

- `rejected` findings (invalid / duplicate / won't-do): terminal with rationale,
  no spillover item. "Out of scope" means a real issue deferred, not a non-issue.
- Pure brainstorming / hypotheticals that are not a defect in real code or a real
  gap in shipped behavior.

<!-- enforcement -->
```json
[
  {
    "clause": "No Orphan Findings",
    "status": "ENFORCED",
    "exec": "plugins/prd-os/skills/fable-discipline/scripts/fable-discipline-lint.py",
    "config": "plugins/prd-os/hooks/hooks.json",
    "test": "plugins/prd-os/skills/fable-discipline/scripts/test_fable_discipline_lint.py",
    "note": "ENFORCED covers the blocking slices: deferral language in code without a capture (this lint), and the refusal of a NEW minor/low/nit by spillover add and by a deferred disposition (exit 2 in plugins/prd-os/scripts/prd_runner.py, findings_writer.py and plugins/kipi-dsse/scripts/issue_findings.py, pinned by plugins/prd-os/tests/test_spillover_files_linear.py; RULE-2026-09-12-A). Whether a finding is captured at all is a model decision no hook observes. DETECTED, not blocking: capture-time Linear filing in plugins/prd-os/scripts/prd_runner.py and the daily retry q-system/.q-system/scripts/spillover-linear-check.py, wired in automation/com.kipi.spillover-linear-check.plist, pinned by q-system/.q-system/tests/test_spillover_linear_check.py."
  }
]
```
