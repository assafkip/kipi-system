---
id: prd-and-issue-runner-operating-facts
kind: pattern
title: PRD and issue runner operating facts
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

Facts learned driving PRDs and DSSE issues end to end:

- `record-review <kind>` is the claim and goes before the reviewer launches; `complete-review` refuses a round that was never claimed. Each round needs its own claim; adversarial is capped at one.
- Make every scope amendment before the first `record-review`: an amend clears review landings, and a capped kind cannot land again without the repeat override.
- An active PRD blocks loading an issue: approve, split, clear the PRD state, work the issues, then load and archive.
- Severity is blocker, major, minor or nit; a reviewer's "medium" refuses the whole batch, so map it to major and keep the original word in the evidence.
- `spillover resolve` has three exits: a closed issue reference, a merged commit whose message names the item, or a proof command with the broken-at sha. Put the item id in the PR title so the squash commit carries it.
- The spillover ledger is append-only: count open items by collapsing on id, never by raw rows.
- `close` refuses until every changed allowed file is committed and every deliverable box is checked.
- `mutate.py` needs `--` before the test command, or argparse eats the pytest flags and every run exits 2.
- A codex exec that ran out of credits still exits 0; grep the tail for the credit error before taking the last block as a verdict.
- Only the splitter mints an issue spec; do not forge its marker. A fix outside a manifest ships as a plain PR resolved by its merged commit.
