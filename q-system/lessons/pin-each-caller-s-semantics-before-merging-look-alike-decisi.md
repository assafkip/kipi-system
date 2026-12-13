---
id: pin-each-caller-s-semantics-before-merging-look-alike-decisi
kind: methodology
title: Pin each caller's semantics before merging look-alike decisions
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When two components ask questions that look the same, it is tempting to fold them into one shared function. Before doing that, check whether they are really asking the same thing. A common trap involves schedules. A dispatcher asks "which occurrence should I act on now?" and wants the most recent due one. A watchdog asks "which occurrence is overdue?" and wants the earliest one that has not been handled. These only give the same answer when there is at most one candidate in the window. If you merge them, the shared function tends to follow whichever caller drove the change, and the other caller silently loses its meaning.

How to avoid it:

1. Before any refactor that merges two decision paths, write characterization tests for each caller's current behavior. Do this separately for each caller and through that caller's own entry point. Only then change the code. A merge that breaks one caller should turn a test red, not pass quietly.

2. Name the question each caller is asking, in one sentence each. Examples: "latest due" and "earliest unhandled"; "first match" and "best match"; "any" and "all". If the sentences differ, keep the functions separate. Alternatively, make the policy an explicit parameter so that neither caller gets it by default.

3. Choose test fixtures that can actually tell the policies apart. If every test uses a configuration with a single candidate, the difference is hidden. For example, a once-per-period schedule, a list with one element, or a single tenant. Add cases with several candidates in the window: multiple occurrences per period, some handled and some not, and missed occurrences followed by newer ones. Assert that each caller picks the item its own policy requires.

4. During review, look at what the test suite covers, not just whether it passes. Ask: "Is there any fixture here where the two interpretations would give different answers?" If there isn't, the suite cannot catch this kind of regression.

5. When a regression like this does get through, the post-mortem should record two things. First, the missing guard test. Second, the blind spot in the fixtures. Fix both: add the characterization test, and widen the fixture matrix so it includes configurations with several candidates.
