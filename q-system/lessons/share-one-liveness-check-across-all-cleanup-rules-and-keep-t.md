---
id: share-one-liveness-check-across-all-cleanup-rules-and-keep-t
kind: methodology
title: Share one liveness check across all cleanup rules, and keep tests isolated from the host
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When several cleanup rules each decide on their own whether a resource is still in use, they drift apart. One rule checks the resource alone. Another also checks its children. A third walks up through its parents. A fix added to one rule never reaches the others, especially when the logic is written inside that rule's gate and not in a shared function. Pull the 'is this still wanted?' question into one function. It should look at the resource, its descendants and its ancestors, and every rule should call it. When you review the rules, list each one beside the scopes it checks. Any rule with a gap is a bug.

Don't let an unstable test reshape production logic. Suppose a test reads machine-wide state, such as the full process list, and assumes no other process mentions a short, common token. It will fail for reasons that have nothing to do with the code. If you 'fix' that by narrowing the check, for example by matching only one textual form of a name, the check gets weaker and the test goes green. Fix the test instead. Use unique, unlikely names for fixtures. Isolate or stub the global state. Add explicit test cases for every syntax a real reference can take, including bare names, trailing separators and flag-prefixed forms. Also give each parallel test worker its own unique identifiers, such as session IDs, ports or temp roots. A fixed shared value lets one worker's activity make another worker's fixture look live, which causes intermittent failures.

Base limits and behaviors on the actual code, not on notes about it. Before you add or keep a cap, threshold or config default because a note says another change leaves it in place, read that change itself. A default value written into new code can quietly bring back a limit that a parallel change removes on purpose. Then check the impact with a dry run. A big shift in measured output, such as how much space a cleanup would reclaim, is a sign that an assumption is wrong.
