---
id: check-for-an-existing-fix-before-writing-a-new-one
kind: methodology
title: Check for an existing fix before writing a new one
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When a failure comes back after it seemed resolved, don't start on a fresh fix right away. First check whether a fix for this exact failure has already been merged into the main line. If one has, find out why it isn't taking effect before you write anything new.

How to apply:
1. Search recent history (commits, merged changes, closed tickets) for earlier work on the same symptom.
2. If a fix exists, confirm that it is present in the build or environment where the failure still shows up.
3. If it is present but ineffective, look for what is overriding, reverting, disabling, or bypassing it. Common culprits are automated gates, quarantine or skip mechanisms, feature flags, config overrides, caching, and pipeline steps that conditionally exclude code or tests. For example, a gate may silently disable a section whenever its associated test is briefly absent from the changeset.
4. Fix that interfering mechanism, not the original symptom. Otherwise you end up with duplicate or conflicting fixes and the real cause stays in place.

When to use it: only when the same failure recurs after an apparent fix. For a genuinely new bug with no prior attempts, skip this check and debug directly.
