---
id: check-for-an-existing-fix-before-writing-a-new-one
kind: methodology
title: Check for an existing fix before writing a new one
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When a failure recurs after it appears to have been fixed, do not start by writing another fix. First confirm whether a fix for the same failure already exists in the main line of development. If one does, investigate why it is not taking effect before changing any code.

Steps:
1. Search recent history, merged changes, and open work for anything that targets the same symptom or root cause.
2. If you find a fix, verify that it is actually present and active in the environment where the failure occurs. Check the deployed version, build artifacts, configuration, and feature flags.
3. Trace what neutralizes it. Common causes are automated gates, validation steps, or pipeline rules that silently disable, revert, quarantine, or skip the change. These often trigger on incidental conditions, such as an associated test or file being temporarily absent from a changeset, rather than on anything wrong with the fix itself.
4. Fix the mechanism that undermines the existing fix, not the original bug a second time. Then add a check or alert so that the same silent suppression becomes visible next time.

Why: writing a duplicate fix wastes effort and can conflict with the existing one. It also leaves the real problem in place, so the new fix may be suppressed the same way.

When to apply: use this check when the same failure shows up again after an apparent resolution. Skip it for a genuinely new bug with no prior fix attempt, where the extra investigation adds little.
