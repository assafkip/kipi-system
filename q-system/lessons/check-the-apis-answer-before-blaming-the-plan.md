---
id: check-the-apis-answer-before-blaming-the-plan
kind: pattern
title: Check the API's actual answer before blaming the account plan
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

The founder's GitHub account is on GitHub Pro. A fix that assumes a free plan (buy Pro, make the repo public to read branch protection) is wrong. When an API refuses, read the API's own answer and report it in its own words before naming a cause.
