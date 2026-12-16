---
id: read-the-janitor-dry-run-before-adding-a-cleanup-rule
kind: pattern
title: Read the disk janitor's dry run before adding a cleanup rule
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

The disk janitor runs daily from launchd with --apply. When disk space comes up again, run it with --dry first and read its log before adding a rule. Never add a rule whose parent is outside HOME or the temp base: the allowlist refuses it, by design.

What it does not solve: an encrypted backup drive that only the founder can unlock, an unknown producer of temp-dir bursts (the janitor sweeps the symptom daily), and RAM pressure, which is a browser-process problem, not disk.
