---
id: a-gate-verifies-the-tree-it-reads-not-the-door-it-sits-at
kind: pattern
title: A gate verifies the tree it reads, not the door it sits at
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

A gate has a door (when it fires) and an input (what it reads). They drift apart silently. A pre-push gate that read the working tree described the developer's tree, never the commits being pushed: a committed broken file fixed only in the working tree pushed green.

How to apply:
- Read the gate script for which tree, ref or sha it actually opens. The wiring comment is a claim.
- Check both directions before calling a gate over-strict. A false red is visible and self-correcting; the false green is the one nobody reports, so build the reproducer for it.
- The clean unblock with no bypass: add a detached worktree at the branch head and push from there. Its tree equals the pushed commit, every hook still fires, nobody's file is touched.
- Before extending a rule because a guard fired, measure whether the guard was a true positive.
