---
id: independent-steps-run-as-concurrent-agents
kind: pattern
title: Independent steps run as concurrent agents, dependent steps in sequence
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

Before running a multi-step plan, check each step: it is independent when it needs no other step's output and touches no file another step touches. Give each independent step its own agent in its own worktree, all started in one message. Run steps in sequence only when one needs another's output, they share files, or they must land in one change.

Scar: one agent landed two PRs, routed a module through a gate and trimmed a workflow, one after another. The three touched different files, so the sequence only cost time.

How to apply: each brief names the files the sibling agents own and says to keep out of them.
