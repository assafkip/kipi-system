---
id: don-t-encode-a-three-state-judgment-as-presence-absence
kind: pattern
title: Don't Encode a Three-State Judgment as Presence/Absence
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem pattern: A checker reports only the items it judged to be problems, and a downstream step infers 'healthy' or 'recovered' from an item's absence. In reality each item is in one of three states: (1) judged and bad, (2) judged and healthy, (3) not judged this run (out of scope, data missing, guard clause skipped it, owned by another checker, outside a time window, etc.). Collapsing (2) and (3) into 'absent' creates a hidden contract: every rule that narrows what the checker evaluates silently becomes a rule that declares things recovered. Nobody writes or tests those scope rules as recovery rules, so false 'recovered' or 'resolved' signals leak out.

Symptom to recognize: Successive fixes oscillate. When a case is genuinely unknowable, a two-state output forces a choice between 'problem' (false alarm) and 'absent' (false recovery). One review round fixes false alarms by dropping unknowns, the next fixes false recoveries by flagging unknowns, and the bug class keeps coming back in a new form. If fixes ping-pong between two wrong answers, suspect the output type, not the individual rules.

How to fix:
1. Make the output carry all three states explicitly, e.g. return problems, healthy, and skipped (with a reason) as separate collections, or a per-item status enum including UNKNOWN/NOT_EVALUATED.
2. Make downstream consumers act only on positive evidence: mark something recovered only if it was explicitly judged healthy; leave not-evaluated items in their prior state.
3. Inventory every early return, filter, scope limit, ownership exclusion, and missing-data path in the checker. Each one must emit 'not evaluated', never silent omission.
4. Treat the result type as a contract shared with consumers; document what each state means for them.

How to test:
- Don't stop at asserting one run's problem list. An empty list passes whether items were judged healthy or skipped, so it cannot detect this bug.
- Write multi-run / state-transition tests: item is a problem on run N, then on run N+1 hits each skip path; assert the downstream state is unchanged rather than recovered.
- For each scope/skip rule, add a test asserting the item is reported as not-evaluated, not merely absent.
- Audit existing tests that assert an empty result for an item that was never actually evaluated; they may be pinning the defect as correct behavior.

General rule: If absence of a report is read as a positive fact, every reason for absence is part of the logic. Make 'I didn't look' distinct from 'I looked and it's fine'.
