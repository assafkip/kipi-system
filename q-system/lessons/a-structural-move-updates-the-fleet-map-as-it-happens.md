---
id: a-structural-move-updates-the-fleet-map-as-it-happens
kind: pattern
title: A structural move updates the fleet map as it happens
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

Moves, renames and persona reorganizations change where everything lives. After each structural change, update the canonical fleet map (new paths, tags, phase notes) and log the decision in the decision log with an origin tag, during the change, not batched to the end.

Why: the canonical index is the fleet's map of itself; a reorg that skips it leaves every later session reading stale paths.
