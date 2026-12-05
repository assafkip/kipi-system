---
id: guard-checks-fail-to-unknown-never-to-refuse-and-verify-agai
kind: methodology
title: Guard checks: fail to 'unknown', never to 'refuse', and verify against every producer
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a guard or gate makes a refuse/allow decision from external state, three failure modes tend to compound and cause repeated review rounds that fix symptoms instead of the design.

1. Separate the questions a check is really answering. A single check often bundles two decisions, for example 'is this a repeat of a prior event?' and 'is this an expected follow-on that should be allowed?'. Write each question down separately and, for each one, name the single source of truth it relies on. If a question has no recorded, authoritative source and is instead inferred from side effects, that is an implicit contract and the root fragility. Fix it by recording the fact explicitly at the point where it is created, not by making the inference smarter.

2. Enumerate every producer of the state you read. Before writing logic that interprets leftover state (labels, markers, body text, metadata), find all code paths that create or modify that state. Different callers often leave different traces. A check written against what one caller produces will misfire on the others. Search for every call site of the creating function and confirm the check handles each one.

3. Define the decision shape before tuning signals. Make it explicit that a check has three outcomes: yes, no, and unknown. A failed or empty read of external state must map to unknown, and unknown must map to the safe non-destructive action (typically skip or allow with a warning), never to a hard refusal or other irreversible outcome. If the codebase already has a convention for this, such as a read-succeeded flag on another status read, reuse that same convention so all reads in the component behave consistently.

4. Recognize a recurring finding class as a design signal. If review keeps flagging the same category of problem (for example 'this signal is fragile') across multiple rounds, stop patching the specific signal. Step back and fix the shape of the decision: the source of truth, the outcome states, and the failure mapping. A second occurrence of the same class should trigger this reset.

5. Test the unknown path deliberately. Test fixtures that always return a successful, well-formed response silently exclude the failure branch. Add cases where the external read errors, times out, or returns empty, and assert that the check yields unknown and takes the safe action. Also add one case per producer identified in step 2.

Checklist before submitting a guard: each question has a named source of truth; all producers of the read state are enumerated and covered; read failures map to unknown and never to refuse; the convention matches sibling reads; tests exercise the failed-read path and every producer.
