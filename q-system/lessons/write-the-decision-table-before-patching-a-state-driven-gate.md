---
id: write-the-decision-table-before-patching-a-state-driven-gate
kind: methodology
title: Write the decision table before patching a state-driven gate
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated gate maps the state of work items to actions (reopen, close, skip, flag), repeated fix rounds that each introduce a new wrong action are a sign that the gate's real contract was never written down. Each fix can only be tested against the case that just failed, so it shifts neighbouring cases unseen.

How to handle it:

1. Make the contract explicit as one table. Enumerate every input dimension the gate reads (item type, state of the linked change, presence of proof, current tracker state, ownership) and write the intended action for every combination. Keep it in one place in the code, as a single function or data table. Logic split across a planner, a refusal check, and a later override is the usual cause of cells contradicting each other.

2. Run a census before and after every change. Write a script that replays the gate's decision logic over the full real population of items, not a handful of examples, and buckets items by (table cell, action taken). Diff the buckets between the old and new code. Any item whose action changed outside the cell you meant to fix is a regression. Pay special attention to items where an early decision is silently cancelled by a later override. Those mark places where the rule lives in more than one place.

3. Check that paired verbs are consistent. If the gate has an action and its inverse, for example reopening items that lack proof and closing items that have it, verify every class each verb can act on. For every class the gate can push into a state, confirm there is a reachable path out of that state: some worker picks it up and some rule allows it to finish. A class that can be reopened but never closed, or that receives a label every downstream worker skips, is a trap by construction. Add an automated check that fails when any cell has no exit path.

4. Give each derived fact one definition. Facts like "merged", "done" or "proven" must be computed by a single canonical function with a precise source of truth, such as an authoritative merge timestamp on the linked change. Do not let several code paths each compute their own version, such as text search over commit messages, any-link versus closing-link lookups, or cached population fields. Loose matching, such as a mere mention in a message body, will produce false positives. Route every caller through the canonical definition and delete the alternates.

5. Only after the table, census and exit-path check exist should you make the fix, and do it as an edit to the table. Re-run the census and confirm that only the intended cells moved.
