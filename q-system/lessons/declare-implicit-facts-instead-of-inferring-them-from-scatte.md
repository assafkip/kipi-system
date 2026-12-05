---
id: declare-implicit-facts-instead-of-inferring-them-from-scatte
kind: pattern
title: Declare implicit facts instead of inferring them from scattered configuration
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a check that decides whether some condition holds (for example, "a safety mechanism is active for this context") fails review repeatedly. Each round names a different input it overlooked. Each fix patches only that input.

Why it happens: the condition is never stated anywhere. It only emerges from many sources, such as layered config files, environment variables, alternate identities or accounts, fallback paths, and registration details. Code that rebuilds the fact from those sources is a classifier with no ground truth. There is no authoritative list of correct answers to test against, so any reviewer can find one more input it never considered. A run of different missed inputs is the signature of this problem class, not a set of unrelated bugs.

How to recognize it:
- The same high-level finding returns across reviews ("the check applies where the condition doesn't actually hold"), each time pinned on a new input.
- The predicate's input list keeps growing.
- Nobody can point to the place where the fact is defined.

What to do instead:
1. Make the fact explicit. Have the component that establishes the condition declare it directly, for example by writing a marker, registering a flag, or exporting an explicit setting. Consumers read that declaration and do not infer the fact.
2. If a declaration is truly impossible, fail safe. Choose the default whose error is cheap, and narrow behavior only when the evidence is positive and unambiguous.
3. Test against reality, not your model of it. If every test stubs all the inputs the predicate probes and builds fixtures by hand, the tests can only confirm the author's assumptions. Add at least one test or check that runs against a real, unstubbed environment or a recorded real configuration. Add cases for the configurations reviewers found (shared or imported setups, multiple instances, alternate identities).
4. Apply a repeat-failure rule. When the same class of finding appears twice, stop fixing the reported instance. Ask why another such input would exist, and whether probing is the wrong approach altogether. Do a root-cause analysis before writing the next patch.

General lesson: when correctness depends on a fact that is never declared, the fix is to create the declaration, not to make the inference smarter.
