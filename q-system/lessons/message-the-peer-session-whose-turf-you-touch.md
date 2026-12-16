---
id: message-the-peer-session-whose-turf-you-touch
kind: pattern
title: Message the peer session whose repo, file or PR queue you touch
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

Before touching a repo, a file or a shared resource (the PR reviewer, the fleet updater) that another live session is using, list the agents and message the session whose turf it is: one line of fact per item plus the pointer. Do not only work around their traces.

Scar: a build rewrote a module whose README a docs session was rewriting, waited on another session's git lock and committed into a third session's checkout, and told none of them.

How to apply: list agents at the start of any build that edits shared code, and again before running the PR reviewer when memory is tight. Skip reviewer runs named like a PR review.
