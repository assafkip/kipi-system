---
id: a-dry-run-draws-its-own-counter-not-the-live-one
kind: pattern
title: A dry run draws its own counter, not the live one
date: 2026-12-21
held_by: q-system/.q-system/scripts/test/test-dispatch-pacer-route.sh
---

A proof run that shares a hard daily quota with live work can drain the quota and starve the real jobs. Worse, the refusal that follows looks like a live-side failure, so it hides its real cause. One proof run used almost all of a 400-call daily cap meant for the live engine.

How to apply: give proof, test and dry runs their own counter with its own cap, keyed apart from the live counter (a separate file or key, not a flag on the same one). Pin it with a test that runs the proof path through the real dispatcher and checks the live counter did not move. It only matters where a hard shared quota exists.
