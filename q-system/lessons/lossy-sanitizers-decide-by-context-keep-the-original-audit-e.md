---
id: lossy-sanitizers-decide-by-context-keep-the-original-audit-e
kind: methodology
title: Lossy sanitizers: decide by context, keep the original, audit every removal
date: 2026-12-26
prose_accepted: 2026-12-26 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a pipeline strips, redacts or drops content (secret scrubbing, PII masking, noise filtering, spam/footer removal), treat it as a lossy transform and harden it on four fronts.

1. Classify by context, not by shape. A pattern like 'short token with digits' or 'long hex string' matches secrets and ordinary facts alike: times, reference numbers, phone numbers, addresses, amounts. An allow-list of exceptions to a shape rule is never complete. Each review finds the next missing case. Detect sensitive values by where they appear: an anchoring phrase right before or after the value, the value standing alone on its own line, or the surrounding document type. Remove only when that context is present. If the signal is weak, keep the content and flag it.

2. Make the transform reversible and versioned. Do not let the first cleaned output become the only truth. Keep a pointer to the source (or keep the raw original if policy allows). Record which version of the rules produced each cleaned record. Re-run cleaning when the rules improve. Without a version stamp, a wrong removal cannot be found and repaired later, even while the original still exists upstream.

3. Audit removals one by one, not in aggregate. Counts, sizes and a sample of the first N removals hide the false positives. On a real corpus, list every distinct removed string and require each one to be judged as either 'truly sensitive' or 'legitimate content'. Make that list a gate before release. In tests, cover each realistic format of a fact you must keep: several time formats, international phone formats, address variants. Do not test only the one format the exception list already handles. A test name that promises coverage ('keeps times') must actually cover the format variety.

4. Fix the class, not the reported line. When several bug reports share a shape, name the class. Here the class is 'content is removed, dropped, downgraded or relabeled on a weak signal, and the record does not say so honestly'. Examples: an image-only item counted as fully read, a boilerplate footer outweighing the real body and causing the item to be discarded, a deleted span later reported as 'unreadable'. Then sweep the whole pipeline with one question: where else do we lose or rename content on a weak sign? Every such step should do two things. It should record what it removed and why, and it should mark the record as partial or lossy, so it never silently claims to be complete.
