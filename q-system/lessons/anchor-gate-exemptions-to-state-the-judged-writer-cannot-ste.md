---
id: anchor-gate-exemptions-to-state-the-judged-writer-cannot-ste
kind: pattern
title: Anchor gate exemptions to state the judged writer cannot steer
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated gate (a lint hook, a policy check, a review bot) exempts some content from its rules, the exemption key must not be derived from anything the gated actor itself produces. Common tempting keys include the artifact's name or embedded date, the current revision of the repository, and the artifact's previous content. All of these are written by the same actor the gate judges, so they quietly turn the exemption into something the actor controls.

Why this fails, especially with post-write checks: a check that runs after a write cannot undo the write. It can only report a refusal. The refused content stays on disk. If the exemption is keyed on 'the artifact as it is now, or as it was one write ago', the next write sees the refused content as legitimate prior state and exempts it. The exempt population grows precisely because the gate refused something. Similarly, a key like a date or filename inside the artifact can simply be chosen by the writer to fall on the exempt side.

How to build a key the writer cannot steer:
1. Fix the exempt set at a moment before the rules took effect, from a known-good snapshot (for example, a specific historical revision).
2. Make the key content-addressed and location-scoped: e.g., (relative path, hash of the exact flagged line) for each pre-existing violation in that snapshot. Edits, renames, or re-dating then fall outside the exemption automatically.
3. Store the set somewhere the gated actor's normal tool calls do not reach, such as checked-in configuration that changes only through human-reviewed changes.
4. Add a test that pins the set's size and only allows it to shrink, so the baseline acts as a ratchet rather than an allowlist that drifts upward.
5. Before trusting it, run a census: lint everything with no exemption, and confirm every remaining violation in old artifacts is byte-identical to a snapshot entry. Violations in newer artifacts show you how much refused content is leaking through.

Testing discipline that goes with it:
- Test each fix against the adversarial and normal-next-step cases, not only the case that prompted it. For a post-write gate the normal second write contains content the gate just refused; feed exactly that as 'prior state' in a test.
- When a check narrows behaviour for an external tool or command, derive the cases from the tool's documented contract (all argument forms, flags, and input channels it accepts), not from a list of strings you happened to observe. Enumerating observed strings misses flags and forms that reach the same behaviour.
- If a reviewer flags the same finding twice, treat the second occurrence as evidence that the fix was validated only on its originating example, and widen the test matrix before resubmitting.
