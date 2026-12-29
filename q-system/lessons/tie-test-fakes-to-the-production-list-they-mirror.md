---
id: tie-test-fakes-to-the-production-list-they-mirror
kind: pattern
title: Tie test fakes to the production list they mirror
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a test double or dry-run fake keeps its own list of the targets that production code talks to (integrations, channels, endpoints, providers), that list is a second copy of a production fact. It is an implicit contract, and nothing enforces it. When production adds, renames, or remaps a target, the fake keeps passing for the old set. Then a dry run or proof reports a missing target that really exists, or misses one that is actually broken.

How to prevent it:
1. Find duplicated truth. Look for any enumeration in fakes, fixtures, or dry-run harnesses that restates what production resolves at runtime.
2. Derive the copy instead of keeping it by hand. Where you can, build the fake's set from the same source production uses: call the real resolver or import the shared constant or registry. Then only one copy exists.
3. If the copy has to stay separate, add a parity test. For every target the production resolver can return, assert that the fake or dry-run setup has a matching entry. Also assert the reverse, so stale entries in the fake are caught. Run it in normal CI, not only when someone touches the fake.
4. Make missing entries fail loudly. A fake asked for a target it doesn't know should fail with a message naming the mismatch between the fake and production. It should not return a plausible 'not found' result that looks like a real-world condition.
5. Include the fake in change reviews. When production changes which targets it sends to, the checklist should cover the fakes, fixtures, and dry-run configs that mirror that mapping.
6. In root cause analysis, label this failure 'implicit contract plus missing test'. The fix is the parity check or single source of truth, not just updating the stale list.
