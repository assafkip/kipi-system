---
id: declare-caller-dependent-properties-before-adding-a-check-at
kind: methodology
title: Declare caller-dependent properties before adding a check at a shared entry point
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When you add a validation or refusal at a single shared entry point (a common constructor, publisher, or commit function), first ask whether the condition it enforces depends on what the caller did beforehand rather than on the data passed in. If it does, the data alone cannot answer it, and any rule that tries to guess it from the data's shape or type will be right for some callers and wrong for others.

Symptom: each fix makes one caller pass and a different one fail on the next run. You keep adding exemptions or heuristics, and the failures move around without going away. This loop cannot converge. Each guess covers one caller, and you are finding the callers one at a time.

How to do it instead:
1. Enumerate every caller statically before editing. Search the codebase for every call site of the shared entry point and build a table with these columns: caller, whether it performs the precondition, and how you know. Do not discover callers by running the system and waiting to see what breaks. A run only exercises the paths it happens to select, so it reveals about one caller per iteration. A static search finds all of them at once.
2. Make the property explicit. Have each caller declare the fact, for example with a required parameter, a flag, a distinct type or token produced only by the precondition step, or separate entry points for the two cases. Then the shared check reads a declared fact instead of inferring it.
3. Prefer making the declaration mandatory. A missing declaration should fail loudly at compile time or at the call, not default silently to one side.
4. Migrate callers using the table. Every row gets an explicit value, so the change is complete by construction rather than by observed absence of failures.
5. Verify with the table plus a targeted test per category of caller, not with a single end-to-end run.

General rule: if a rule needs to know something about the caller's history, that knowledge has to travel with the call. If it is not declared anywhere, it is an implicit contract, and enforcing it centrally will break callers in a different place on every attempt.
