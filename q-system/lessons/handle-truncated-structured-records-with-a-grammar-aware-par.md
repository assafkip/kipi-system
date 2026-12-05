---
id: handle-truncated-structured-records-with-a-grammar-aware-par
kind: methodology
title: Handle Truncated Structured Records with a Grammar-Aware Parser and an Explicit Truncation Model
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a log or stream may have been cut off mid-write, the question of whether a given field was captured in full should be answered with the format's actual grammar, not with ad-hoc text patterns. Three practices keep this kind of fix from churning through repeated review rounds.

1. Answer structural questions with the grammar, not text patterns.
A cut record is a prefix of a structured object such as JSON. Whether a particular top-level field has been read completely is something an incremental or prefix-tolerant parser decides exactly, for every possible cut position at once. Text patterns such as regexes or substring checks only cover the cut positions someone thought of. The number of possible positions is as large as the record itself. If each review finds one more uncovered position and each patch adds one more pattern, the work cannot converge. Once a second pattern has to be added for a new cut position, switch approaches: walk the prefix with a tokenizer or streaming parser and report one of three states for the field: complete, partial, or not yet reached.

2. Test against the real producer's shape, and sweep every cut position.
- Before you write fixtures, look at real output from the actual producer. Check key order, whitespace and compactness, and typical record length. Real data that is already available often refutes assumptions baked into a hand-made fixture. One example is assuming the field of interest comes first when it actually appears after several other keys.
- Write truncation tests that cut the record at every offset from 1 to its full length. Do not start the sweep at a position derived from the patch under test. A sweep that begins where the fix begins only proves the fix covers what it covers. The uncovered positions will be exactly the ones the sweep skipped.
- Keep each test independent of its own patch. If a test's setup reuses the boundaries or assumptions of the code it is checking, treat that as a warning sign.
- Run the classifier over the real corpus once, and check that complete records are never reported as partial.

3. State the truncation model explicitly, and scope the recovery logic to it.
Write down where damage can physically occur. In a newline-delimited stream that was cut off, only the final unterminated line can be partial. Every earlier newline-terminated line was written whole. Encode this rule in the code, so that branches such as "this value may run to end of line and be cut" apply only to the final unterminated line. Without the model, truncation-recovery branches also fire on complete lines. That misclassifies valid but unusual records and can cause costly side effects, such as spurious errors or forced re-collection on every run.

4. Never let a truncated or unknown observation masquerade as a measured value.
If a field could not be read in full, the result should be an explicit "unknown/incomplete" state. It must not quietly fall through to a default that looks like a real measurement, such as reporting false when the true answer is "not determined". Make the incomplete state a distinct value that downstream consumers have to handle.

Checklist for any parser of possibly-truncated input:
- Is completeness decided by the grammar rather than by patterns?
- Is there a written rule saying which records can be partial?
- Is the recovery logic gated by that rule?
- Do the tests sweep every cut offset from the start of the record?
- Are the fixtures modeled on real producer output?
- Does incomplete data produce an explicit unknown rather than a plausible default?
