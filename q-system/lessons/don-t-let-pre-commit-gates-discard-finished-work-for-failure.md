---
id: don-t-let-pre-commit-gates-discard-finished-work-for-failure
kind: methodology
title: Don't let pre-commit gates discard finished work for failures the change didn't cause
date: 2027-01-01
prose_accepted: 2027-01-01 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Context: an automated pipeline where workers produce changes and a pre-commit check can refuse them. When the check is red for reasons unrelated to the change, finished work gets thrown away and rebuilt at full cost, repeatedly.

1. Answer "is this also red without the change?" before refusing.
- When a gating check fails, rerun the same failing tests on the clean base branch, in the same way and the same environment.
- If they also fail on base, classify the failure as pre-existing. Do not count it against the change. Record it and route it to whoever owns the base.
- Make this comparison part of the gate itself. Do not leave it to humans. If builders are already writing "this failure isn't mine, reproduced on base" in free-text comments, that is a sign the check is missing. Free text that no automation reads does not change any outcome.
- Cache base-branch results per base commit, so the comparison stays cheap.

2. Gate only on things the commit can change.
- Audit every gating check for dependencies outside the repository under test: sibling checkouts, files owned by other projects, live network calls, external services.
- A check like that can go red because something elsewhere changed, and then it blocks unrelated work.
- Fix such checks in one of three ways: pin or vendor the dependency, replace it with a fixture or stub, or move the check out of the blocking gate into a separate non-blocking or scheduled job with its own owner.
- Rule: a blocking check's result should be a function of the commit plus pinned inputs only.

3. Never discard finished work on refusal. Preserve it and resume it.
- If a refusal sets the work aside (stash, branch, patch file, artifact), build the matching restore path too. Save and restore are a pair. If the save exists without the restore, that is a defect.
- Use a durable, addressable form such as a named branch or a patch keyed by task ID. Anonymous stacks are easy to lose.
- The next attempt should first look for preserved work for the same task, reapply it, and recheck it before starting from scratch.
- Add a metric: count the finished-but-unlanded builds per task. More than one for the same task means work is being paid for again.

4. Make sure the full suite and the gate agree.
- A green full-suite run does not prove the gate's subset is green. Tests can depend on which other tests run in the same process: shared global state, ordering, fixtures set up by neighboring files, import side effects.
- In CI, also run the gate exactly as the gate runs it: the same file selection and the same invocation. Alternatively, run each test file in isolation on a schedule.
- When a test passes in the full suite but fails in the subset (or the reverse), treat it as a test-isolation bug. Fix it with proper per-test setup and teardown.

Checklist for any blocking gate:
(a) it compares against base before refusing;
(b) it has no unpinned external inputs;
(c) refused work is preserved and automatically resumed;
(d) the exact gate invocation is itself exercised in CI.
