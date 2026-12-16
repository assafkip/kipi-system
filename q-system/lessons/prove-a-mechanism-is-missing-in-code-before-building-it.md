---
id: prove-a-mechanism-is-missing-in-code-before-building-it
kind: pattern
title: Prove a mechanism is missing in code before proposing to build it
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

Before proposing to build any mechanism, grep the code for the function, the writer, the scheduled job and the launchd plist, and cite file:line. A built thing may be OFF (plist never loaded), WORKING but silently broken (a parse that fails closed), or CODED but not followed (the agent narrates past it).

Scar: asked to make a DM loop sustainable, four mechanisms were proposed; two already existed, one built but never installed.

How to apply: name one of four states per mechanism before proposing work: missing (build), built but not wired (activate), built but broken (fix), built and correct but not followed (enforce, do not rebuild).
