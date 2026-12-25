---
id: delete-open-ended-questions-instead-of-patching-their-enumer
kind: methodology
title: Delete open-ended questions instead of patching their enumeration
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a feature keeps reopening the same class of defect across successive reviews, and each fix adds one more case. Treat that as a signal that the design is asking a question with no closed-form answer.

Typical trap: a component runs code it does not own (a hook, plugin, post-step, or user script) and then tries to detect and undo whatever that code changed. 'What did the step change, and should I revert it?' requires listing every way a process can mutate shared state: content, metadata, hidden or ignored entries, pointers and references, directory structure, and oddly encoded names. That list never ends. Every review round finds a new member, and every fix grows the snapshot-and-restore machinery.

How to apply:
1. Before you patch, ask whether the question itself is necessary. Look for a trust boundary that makes it unnecessary. If the extension point is the owner's own code, trust it the way you already trust that owner's other hooks. Do not police it, and do not undo what it writes. Document the contract explicitly so the boundary is not left implicit.
2. Watch the process as well as the code. When each review finding becomes the spec for the next commit, the work converges on fixing the enumeration instead of asking whether enumeration is the right tool. After about two rounds that find new members of the same class, stop and reassess the approach before writing more fixes. Expect that a redesign may throw away several commits of machinery, and accept that.
3. Test the invariant, not individual shapes. Tests that check one happy-path case (a single ordinary file, a plain ASCII name) cannot fail on the next hostile case. Write tests that state the invariant once and run it over a deliberately adversarial set: unusual or quoted names, ignored or hidden items, moved references, created or removed directories, and metadata-only changes. Ideally a reviewer's new edge case is already covered, or can be added as one more entry in the set.

Rule of thumb: if correctness depends on enumerating everything an arbitrary process might do, redesign so the component no longer needs to know.
