---
id: a-decoder-returning-none-for-every-field-is-a-wrong-decoder
kind: pattern
title: A decoder returning None for every field is a wrong decoder, not a corrupt record
date: 2026-08-19
---

Reading a stored record through guessed field names returns `None` for every field. That uniform emptiness looks exactly like a malformed, truncated, or corrupted record, and it invites an integrity alarm. The record is usually fine; the reader is wrong. The failure is attractive because a missing key and a null value are indistinguishable at the call site of most accessors, and because "the ledger is corrupt" is a more interesting hypothesis than "I spelled the key wrong."

Observed twice within one hour of a single session, on both sides of the same fence. First as an accepted review finding: a Notion property reader decoded title, rich_text, select, date, number, checkbox, email and url, and returned `None` for every other type — including `relation` and `last_edited_by`. Code built on it would have read a set relation as absent and silently fallen through to a guess, and a self-echo guard keyed on `last_edited_by` would never have fired. Both failures are silent `None`s, not errors. Then, an hour later, in diagnosis: a DSSE receipt was inspected with `r.get('kind')` and `r.get('receipt')`, neither of which exists in that schema. Every field printed `None`. That was reported upward as a receipt-integrity gap — a claim that a gate had been bypassed and that every issue in a 29-issue run was exposed. Reading the raw JSONL line showed all four receipts present with correct timestamps, and the gate had refused a premature close earlier exactly as designed. The alarm was retracted.

The asymmetry that makes this expensive: a wrong decoder costs one command to disprove, while an integrity alarm costs a retraction, and a retraction spends trust that a delay would not have.

How to apply:

1. Before concluding a record is malformed, print it RAW — the literal bytes or line, not a parse through accessors you wrote from memory. If the raw form has content, the decoder is the defect.
2. Treat uniform `None` across every field as a signal about the reader, never about the data. Real corruption is usually ragged: some fields survive, some do not.
3. When an accessor cannot distinguish "key absent" from "value is null", that ambiguity is itself a defect worth fixing at the accessor, not worked around at each call site.
4. Do not escalate a suspected integrity breach until the primary record has been read directly. An alarm is a claim, and a claim about a gate needs the same evidence standard as any other.
5. A gate that refuses you is not automatically the gate that failed. Check whether the refusal was correct before assuming the enforcement is broken.
