---
id: verify-review-fixes-against-the-code-not-the-reviewer-s-summ
kind: methodology
title: Verify Review Fixes Against the Code, Not the Reviewer's Summary
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem: A change passes review with only minor findings, but the next round turns up new defects. They are not leftovers from the first round. They sit in the text written to fix the first round. This is most likely when a fix adds new claims about how a system behaves, such as deploy rules, build checks, or which guard enforces what.

Root cause: The fix was written from the reviewer's description of the code, not from the code. A reviewer's comment, even one that quotes specific lines, is a partial view. When that quote gets turned straight into instructions ("add an entry", "remove an entry", "this check covers it"), each instruction tends to stop one step short of what the system actually requires. Typical gaps:
- A removal instruction that leaves out a second artifact the build also checks, so the build refuses or the result is inconsistent.
- An 'add this record' instruction that ignores where a field really comes from. For example, a value derived from version-control history means adding the record early breaks the build.
- A claim that some process or guard 'covers' an artifact when no enforcement exists for that path. The artifact may ship through a separate channel the guard never inspects.

Method:
1. Treat every review fix that makes a claim about system behavior as new code that needs its own verification. Do not treat it as a transcription of the reviewer's words.
2. For each such claim, open the actual entry point and trace the path end to end. Read the main build or deploy function and the helpers that compute derived values.
3. Ask three questions of each instruction:
   - What else does the system check that this step must also satisfy?
   - Where does each referenced value originate, and when does it exist?
   - Which code path enforces this claim, and does that path actually see the artifact in question?
4. Prefer phrasing grounded in the code: name the check that enforces the rule and describe exactly what it inspects. Avoid policy-style statements that imply enforcement.
5. If a claim cannot be verified against code, mark it explicitly as convention, not as enforced behavior.
6. Before requesting re-review, re-read the fix delta as if you were the reviewer, looking only at the newly introduced claims.

Process guardrails:
- Use a review-round cap. When a further round is needed, write a short root-cause note before starting it, separating the surface cause from the root cause.
- Expect fix commits that add explanatory or instructional text to carry their own defect risk. Budget verification time for them, even when the first round's findings were small.

Signal to watch for: second-round findings that all trace back to your own fix text. That means fixes are being derived from summaries instead of from the source.
