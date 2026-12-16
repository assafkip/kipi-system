---
id: probe-a-template-job-s-last-run-before-copying-it
kind: pattern
title: Probe a template job's last run before copying it
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

When told "job X is the template, copy its mechanisms", read X's most recent run output before copying. Correct code says nothing about the job being alive. A digest job once had delivered nothing for eleven days because the credential file it read was retired underneath it; copying it faithfully would have shipped the new job into the same hole.

How to apply:
- Before copying a scheduled job, tail its stdout log and check its last exit status in the scheduler.
- Check every credential file the template reads exists. A retired secret often leaves a dated `.retired-` sibling.
- A retired credential is fleet-wide: enumerate every reader, not only the one in front of you.
- Copy the habit that made the failure visible (recording the send result separately from the attempt), not the specific transport.
