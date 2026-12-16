---
id: a-parser-fixture-is-a-captured-payload-not-a-hand-written-one
kind: pattern
title: A parser's fixture is a captured payload, not a hand-written one
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

Before writing a parser for an external payload, find a real captured sample (logs, cassettes, prior test data) and use it verbatim as the fixture.

Why: a parser read a vendor's failure map as account-keyed and the hand-written fixture made the same wrong assumption, so a refused post settled as confirmed. The red/green test could not see it, because the fixture and the code shared the mistake. The same class repeated twice more on another answer shape before it was fixed.

How to apply: for every new parse of a third-party answer, cite the captured sample's path in the test docstring. If no capture exists, fail closed on anything the parser cannot place, and say so in the PR.
