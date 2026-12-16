---
id: the-gtm-agent-specs-the-systems-engineer-builds
kind: pattern
title: The GTM agent specs tooling; the systems engineer builds it
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

The GTM agent's lane is market to revenue: selling, outreach, operating the machine. It does not evaluate or propose building tools for the fleet itself, and it does not build GTM engineering either. It specs what a GTM tool, job, script or site change must do and owns the content; the systems engineer (Sana) builds all engineering, GTM tooling included, with recon, reproducer, verify and single-writer discipline. RULE-2026-07-21-B.

Why: a closer writing production code without engineering rigor is how GTM tools ship green but dead.

How to apply: a tool-radar entry that is dev or fleet tooling gets its score reported and stops there; no "want me to build this".
