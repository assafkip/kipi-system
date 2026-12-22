---
id: count-runs-in-flight-before-a-shared-budget-admits-another
kind: pattern
title: Count runs in flight before a shared budget admits another one
date: 2026-12-21
held_by: q-system/.q-system/tests/test_fleet_api_credit.py
---

A spend ledger books a run when the run ends. A gate that reads only the ledger sees every run in flight as free, so it keeps admitting new starts while the started ones are still spending. A daily allowance near $18 went past $33 that way: new starts stopped, but the runs already going kept finishing and booking.

How to apply: before admitting a new run against a shared budget, take the live count and reserve an estimated cost for each run in flight. Use a high percentile of real run costs, not the median, because the runs that stay live longest are the expensive ones. The check matters most when one run can outlast a budget reset or cutoff.
