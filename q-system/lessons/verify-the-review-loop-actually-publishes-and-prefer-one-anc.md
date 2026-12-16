---
id: verify-the-review-loop-actually-publishes-and-prefer-one-anc
kind: methodology
title: Verify the review loop actually publishes, and prefer one anchored check over layered heuristics
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated or semi-automated review loop keeps hitting its iteration cap, check the process before the code.

1. Confirm the review step actually publishes its verdict. If the documented command or template for running a review omits the flag or step that posts the result, every run can produce a local 'approve' that the gate never sees. The loop then cycles until the cap even though the work was accepted. Fix the template or instructions at the source, not per run. After any review, check that the verdict shows up where the gate reads it.

2. Prefer a single anchored invariant over stacked partial safeguards. Suppose you need to detect or ensure that something (for example a config line or managed entry) is present exactly once. Don't build it in layers, such as a hash over part of the content, then an idempotency marker, then special-case comment handling. Each layer leaves its own gaps, and each fix tends to surface a new reviewer finding. Use one rule that covers the whole case, such as an exact whole-line match anchored at both ends. It is easier to reason about, easier to review, and closes off spoofing through comments, prefixes or suffixes in one step.

3. Prove that your negative tests can fail. When you add a fixture for an attack or edge case (such as a commented-out or look-alike line that should not count), run it against the old or naive implementation first and confirm it fails there. A fixture that passes on both the buggy and fixed code tests nothing and gives false confidence.

4. When a fix-and-review cycle keeps producing new findings, stop and redesign. Repeated findings on the same component usually mean the approach is too complex, not that one more patch is missing.
