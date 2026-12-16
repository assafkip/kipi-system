---
id: enumerate-every-state-before-placing-a-dual-purpose-check-an
kind: methodology
title: Enumerate every state before placing a dual-purpose check, and regression-test old paths on each fix
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When one check serves two roles (for example, detecting tampering with a managed artifact AND allowing a sanctioned process to modify that same artifact), write down every state the artifact can be in at the moment the check runs before deciding where the check goes. Typical states are: known-good and clean; externally modified (tampered); and mid-update by the sanctioned writer itself (partially written, interrupted, or awaiting retry). A design that only distinguishes 'clean' from 'tampered' will misread an in-progress or interrupted legitimate update as tampering, or let tampering hide behind it.

How to apply:
1. Before implementing, list the roles the check plays and the full state table of the guarded resource at check time, including states created by your own process (in-flight writes, crashed or unfinished updates, retries).
2. For each state, specify the expected outcome (pass, block, repair, retry) and make sure the check can actually tell the states apart, e.g. with a marker or journal that records a sanctioned update in progress.
3. When review feedback names a single failing case, do not just move or patch the check for that case. Go back to the state table, re-derive the behaviour for every state, and confirm the change does not break a state nobody mentioned this round.
4. Validate each fix in two directions. Add a test that fails without the fix (proves the new branch matters). Also re-run or add tests for every previously handled state, especially recovery paths like 'an interrupted update is completed by the next run' (proves the old branches still pass). Mutation-style checks on new code show the new branches can fail; they do not show that existing behaviour survived.
5. Keep one test per row of the state table so later changes are automatically checked against all states rather than only the most recently reported one.

Signal to watch for: repeated review rounds where each round fixes the named case and a different previously working case breaks. That usually means the state space was never fully enumerated.
