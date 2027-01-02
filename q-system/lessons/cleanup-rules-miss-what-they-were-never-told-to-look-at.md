---
id: cleanup-rules-miss-what-they-were-never-told-to-look-at
kind: methodology
title: Cleanup rules miss what they were never told to look at
date: 2027-01-01
prose_accepted: 2027-01-01 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When automated cleanup or retention rules are written in response to a specific incident, each rule tends to encode only the locations and naming patterns observed that day. Later, one rule may be widened to cover a new location (for example a per-user temporary directory), while sibling rules that match the same kinds of items are left with their original scope. Because 'keep' is the safe default, anything outside a rule's scope is silently retained, and the gap produces no error or warning. The first symptom is often a full disk days or weeks later.

How to prevent and detect this:

1. Define scope separately from the rule. Keep the set of locations to scan (temp dirs, per-user dirs, cache roots, scratch areas) in one shared list that all related rules consume, instead of hard-coding paths inside each rule. Widening the scope then applies everywhere at once.

2. When changing one rule, review its siblings. If a rule is extended to a new location or name pattern, search for other rules that match the same item types and decide explicitly whether they need the same change. Add this as a checklist item in code review for cleanup logic.

3. Log and measure the unmatched. Logging only the items a rule kept or deleted leaves the unmatched items invisible. Have the scanner walk every configured location and report, for each one, the number and total size of items that matched no rule. Make that an explicit 'unclassified' bucket in the output.

4. Alert on the unclassified bucket, not only on disk usage. Set a threshold on the size or growth of unmatched items so you hear about a coverage gap long before the disk fills.

5. Test coverage against realistic layouts. Add tests that place representative items in every known location, including per-user and platform-specific temp directories, and assert that each item is claimed by exactly one rule or deliberately ignored.

6. Treat safe defaults as silent failure modes. Any default that errs toward inaction (keep, skip, allow) needs its own visibility, such as a counter, a report line, or a metric, because by design it will never complain on its own.
