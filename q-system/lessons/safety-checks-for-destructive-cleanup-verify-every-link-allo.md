---
id: safety-checks-for-destructive-cleanup-verify-every-link-allo
kind: methodology
title: Safety Checks for Destructive Cleanup: Verify Every Link, Allowlist Over Denylist, and Rank Failures Asymmetrically
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated cleanup job may delete data only if it is "safely stored elsewhere", design the safety check with three disciplines.

1. Map the full proof chain before writing the rule. Proving that a single blob is stored elsewhere can be one step: hash it and look up the hash at the destination. Composite artifacts (bundles, archives, packed object stores, directories) usually have no such single identity at the destination. Proving they are held there takes a chain of claims, for example: a manifest says what the artifact contains; an independent tool confirms the manifest matches the bytes; the destination's references show which contents it holds; the configured address shows where those references came from; and special cases (such as objects reachable only through secondary references) are handled explicitly. Before implementation, write down every link. For each one, ask: who makes this claim, and could the thing being judged forge or skew it? Do not trust self-reported metadata from the artifact under evaluation. If reviews keep finding a new broken link each round, stop patching one link at a time and redesign around the whole chain.

2. Rank outcomes asymmetrically. For destructive operations, a false "keep" (data stays, costs some disk) is a minor inefficiency. A false "delete" (the only copy is lost) is critical and irreversible. Reviewers must not rate a conservative outcome as a major defect and then trade it for an unsafe one. Before changing a rule to delete more, measure how many real cases the change affects. Run a dry run against real data and count how often the new rule actually fires. If the benefit is near zero, the added risk is not justified.

3. Use allowlists, never denylists, for safety predicates. A check like "is this destination off this machine?" written as "reject addresses known to be local, accept everything else" will miss aliases: short host names, LAN addresses, unspecified or wildcard addresses, alternate loopback forms, symlinked or mounted paths. Write the predicate to accept only addresses positively proven remote and refuse anything unrecognized. When a fix for a past incident introduces a new check, review that check against the same root cause as the original incident. Fixes often repeat the flaw they were meant to remove.

Checklist: enumerate the proof chain; identify who asserts each link; default to keep on any uncertainty; weight lost-data errors far above retained-data errors; validate rule changes with a dry-run count on real data; build safety predicates as allowlists.
