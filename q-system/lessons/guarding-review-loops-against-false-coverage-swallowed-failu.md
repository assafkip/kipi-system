---
id: guarding-review-loops-against-false-coverage-swallowed-failu
kind: methodology
title: Guarding review loops against false coverage, swallowed failures, and hidden reviewer sameness
date: 2027-01-01
prose_accepted: 2027-01-01 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated or semi-automated review process runs in bounded rounds, a real defect can survive to the cap because of three independent, quiet failures. Each has a general fix.

1. Search for the behavior, not the syntax that usually accompanies it.
When you look for other places that share a fault, write the query to match the faulty behavior. Do not match the surface text that the first instance happened to contain. For example, if the bug is that a result is silently discarded, searching for the error-handling keyword finds every place errors are caught. It misses every place a value is dropped. A checker that confirms every hit was addressed proves completeness relative to the query only. It cannot tell you that the query was wrong.
- State the fault as a behavior first, then derive the query from that statement.
- Seed the query with the original instance and confirm it matches. Then try at least one variant that is expressed differently but is semantically the same, and confirm it matches too.
- Treat a "nothing else found" result from a narrow pattern as unverified. Have the reviewer sign off on the query itself, not just the hits.

2. Never chain dependent steps with unconditional sequencing.
Don't join steps like commit, push, verify, and run reviewers with a separator that ignores failure. If you do, a rejected step lets later steps run against stale state. Piping a command's output through a filter also hides its exit status unless you preserve it on purpose.
- Chain dependent steps so that any failure stops the sequence. Enable the shell options that fail on errors and on pipeline failures.
- Don't filter the output of a step whose exit code matters, or capture the status explicitly first.
- Before downstream consumers run, assert the precondition they assume. For example, check that the remote revision equals the local revision you intended to publish. Abort loudly if it doesn't.
- Remember that gates such as pre-push hooks can legitimately refuse. The pipeline must treat refusal as a stop, not as noise.

3. Verify reviewer independence. Don't infer it from labels.
Asking for two different reviewers through different flags or names does not guarantee two different underlying models. If both names resolve through a shared fallback chain and an upstream option is unavailable, both can silently land on the same backend. You then get two reads with one perspective, which defeats the point of a second opinion on risky changes.
- Resolve each reviewer to its actual backend identity before running.
- Fail or warn when the required-distinct reviewers resolve to the same identity.
- Surface fallback events in logs and status, not only deep in per-run output.
- Monitor the capacity and quota of preferred backends, so that degradation is noticed before it collapses diversity.

General takeaway: validators that check completeness against their own inputs, with the query, the exit code, or the reviewer label as examples, can pass while the real property fails. For each gate, ask what it cannot see. Then add a cheap check that verifies the underlying assumption directly.
