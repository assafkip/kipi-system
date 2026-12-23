---
id: enumerate-cleanup-targets-from-the-system-of-record-not-name
kind: pattern
title: Enumerate cleanup targets from the system of record, not name patterns
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a cleanup job removes resources (worktrees, branches, containers, temp dirs, cloud objects), do not decide what to inspect by matching hand-maintained name patterns. Whatever tool creates the resources usually keeps an authoritative registry of them (e.g. `git worktree list --porcelain`, a container runtime's list command, a cloud API listing). Enumerate from that registry so new creators and new naming conventions are covered automatically.

Separate discovery from eligibility from protection:
1. Discovery: list everything the authoritative source knows about. No filtering by name.
2. Eligibility: apply the removal rule (e.g. 'already merged into the main branch', 'idle longer than N days').
3. Protection: keep an explicit, positive allowlist of resources that must never be removed (pinned checkouts used by scheduled jobs, long-lived environments), matched by stable identity such as absolute path or ID. Better still, have those resources carry a marker the reaper checks (a lock file, label, or tag).

Never let a narrow discovery filter be the safety mechanism. If the only thing protecting a critical resource is that no pattern happens to match it, widening coverage becomes risky. Then fixes stay minimal and the job slowly drifts out of date. Make protection explicit so discovery can be broad.

Make coverage observable. On each run, report three counts: total known to the source, inspected, and skipped-unseen. Also report removed, kept-by-rule, and kept-by-protection. Alert or fail when 'known but not inspected' is non-zero. Add a test that creates a resource with an unexpected name and location and asserts that the job inspects it. Add another test that asserts a protected resource that meets the removal rule is still kept.

Start new reapers in dry-run mode and diff their decisions against the registry before allowing deletion.
