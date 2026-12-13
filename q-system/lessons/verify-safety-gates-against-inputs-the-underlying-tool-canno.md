---
id: verify-safety-gates-against-inputs-the-underlying-tool-canno
kind: methodology
title: Verify safety gates against inputs the underlying tool cannot fully read, and fix the gate when the same issue recurs
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a destructive operation (deleting, overwriting, purging) is guarded by a safety check that relies on an external tool's output, make the gate's real contract explicit and test it directly.

1. State the contract precisely. A check like "the tool reported no problems" is weaker than "the tool examined everything in scope and found no problems." Silence from a tool can mean it found nothing, or it could not see part of the input. Examples include unreadable entries, permission errors, partial traversal, timeouts, or errors sent to a stream you are not parsing. Write the stronger contract down next to the gate.

2. Make the gate enforce the full contract. Check the exit status and the error output, not only the standard output. Where possible, confirm coverage, such as the count or set of items the tool actually examined. If coverage cannot be confirmed, fail closed: treat the result as "not clean" and block the destructive action.

3. Test the gate with adversarial inputs, not only happy paths. Add cases the tool cannot fully process, such as unreadable items, permission-restricted subtrees, broken links, or very large or unusual entries. Assert that each one causes the gate to refuse. A gate that has only been tested on clean and obviously dirty inputs has an untested implicit contract.

4. In iterative review, fix the class of problem, not just the instance the reviewer pointed to. When review findings keep landing on downstream steps that trust a gate, the root cause is usually the gate. Track the category of each finding across rounds. If the same category appears twice, stop patching the step that was named. Move the fix upstream to the check everything else depends on, and add tests for that check. This prevents review rounds from running out while a major issue is still open.

Heuristic: for every "safe to proceed" signal, ask what the signal would look like if the checker silently saw less than everything. If that looks the same as "clean," the gate is not yet safe.
