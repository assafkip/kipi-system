---
id: decide-success-by-positive-reconciliation-not-by-absence-of-
kind: pattern
title: Decide Success by Positive Reconciliation, Not by Absence of Known Failures
date: 2026-12-25
prose_accepted: 2026-12-25 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: each review round of a change that distributes work to many targets (machines, tenants, replicas) finds one more case where the run reported success but some targets were never reached. Every fix adds one more failure flag, and the next review finds yet another gap.

Root cause 1: success is defined by exclusion. When the overall verdict is 'no failure flag was raised,' every new way of falling short needs its own flag, and any case nobody has named yet passes as success. Nothing ever compares the set of targets that should have been reached with the set that actually was.

How to fix:
- Make success a positive claim. Success means: every target in the authoritative list either received the change or is explicitly declared out of scope. Compute it as a set comparison (expected minus delivered minus excluded must be empty), not as an absence of errors.
- Put the verdict in exactly one place: the component that holds both the expected set and the delivered set. Downstream consumers (reporters, schedulers, alerters) read that verdict. They do not re-derive their own from partial signals.
- Keep specific failure flags for diagnosis, but never let a missing flag mean success. Unknown outcomes default to failure.

Root cause 2: the authoritative list has an implicit default location. Code often falls back to 'the list file next to me.' That stays correct until something separates the running code from the canonical data, for example pinning a version, vendoring, a sandboxed checkout, or a staged deploy. After that, the fallback silently reads a stale or partial list and everything still appears to work.

How to fix:
- Pass the source of truth explicitly to every consumer. Fail loudly if it is missing instead of falling back to a local default.
- Record which list was used and its size, and assert it matches the canonical one in the normal path.
- Audit error branches too. If a degraded path deliberately substitutes a shorter list, make sure no step that needs the complete set (for example a redaction or allow-list check) receives it. Otherwise fail the run.

Root cause 3: local diagnostics and outbound messages are built from the same raw variables. Log lines stay on the host. Alerts, tickets, and notifications leave it and persist. When both are filled from the same strings, every improvement to log wording also changes what gets exported. Tests that assert the alert contains a specific detail can lock in a data leak as intended behavior.

How to fix:
- Build outbound messages through a separate, deliberately minimal template, such as counts, opaque IDs, and a pointer to local logs. Never pass through raw log text.
- Run outbound content through the same privacy or redaction check, with the full set of sensitive names as input.
- Write tests that assert what must not appear in outbound messages, not only what must appear.

Review heuristic: if successive reviews keep finding one more unflagged failure mode, stop adding flags. Look for the verdict that is defined by exclusion and replace it with a positive reconciliation against the authoritative set.
