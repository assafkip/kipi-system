---
id: dsse-verify-repeats-each-check-and-findings-take-four-severities
kind: pattern
title: DSSE verify repeats each check, and findings take four severities
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

Operating facts of the DSSE issue runner:

- `issue_runner.py verify` runs every required check 10 times and refuses a check that is green 9 of 10. A timing test that holds idle fails under load. Find the flake with a loop that stops at the first red; do not rerun verify hoping for green.
- In a repo whose pytest addopts carry `-q`, a check that adds `-q` prints no count and verify refuses it. Add `PYTEST_ADDOPTS=-v`.
- `issue_findings.py add` takes severity blocker, major, minor or nit only. Map a reviewer's medium to major, and keep the reviewer's own word in the body ("[reviewer severity: medium, mapped to major]").
- Evidence files that quote reviewer prose can trip a prompt-only-enforcement guard. Put the skip marker in your own header line, never inside the reviewer's text.
- A new keyword on a widely faked function breaks every stub. A context variable set by a `with` block keeps the signature, and the census must pin where each block opens.
