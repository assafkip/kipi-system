---
id: untracked-data-stores-make-fresh-checkouts-lie-about-capabil
kind: methodology
title: Untracked Data Stores Make Fresh Checkouts Lie About Capability
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Pattern: a feature fails in a fresh checkout (worktree, CI clone, sandbox), and the failure looks like a logic bug or a hard limit. The real cause is that runtime data the feature needs is excluded from version control and is missing from that tree.

How it shows up:
- A lookup returns nothing (an empty record, a null match), and a downstream gate refuses with a message that sounds like a policy decision rather than missing data.
- Every alternate entry path fails the same way, because each one rebuilds its inputs from the same missing store.
- Records that point at other data by relative path (for example, paths that climb out of the repo) resolve to empty content, and the gate reports a second, different-sounding reason.

Why it hides:
- Ignore rules (broad wildcards on data file types, whole ignored directories) mean a clean clone simply lacks the files. Nothing errors at load time. You just get empty collections.
- Store locations are derived from the source file's own location instead of a setting. A secondary checkout then has no supported way to point at the primary checkout's data.
- Someone measures the behaviour in the deficient tree, concludes "this path is unreachable," and writes that down as a standing fact in config, docs, or a tracking item. Later work trusts that recorded premise, so an environment gap hardens into a believed design constraint.

Method for diagnosing:
1. When a gate refuses because input is empty or missing, first ask whether the input store exists in this tree. Check before you debug matching or selection logic.
2. List every data source the feature reads. For each one, check whether version control tracks it and how its path is resolved: relative to source, relative to the repo, or from configuration.
3. Count how many records depend on out-of-tree references. This tells you how much breaks when sibling directories are absent.
4. Rerun the same scenario in an environment that has the stores. If it passes, the failure is environmental-trigger, not logic.
5. Look for recorded claims of impossibility or refusal that were produced in such trees. Re-verify each one, and mark which are false where the data exists.
6. Keep genuine behavioural properties separate from the environment gap. Example: a fuzzy-match threshold can also yield "no match" for weakly related input. Document such a property as intended, so nobody conflates it with the missing-data failure.

Preventive fixes:
- Resolve data-store locations through an overridable setting (an environment variable or config key), falling back to the source-relative default.
- Fail loudly at startup when a required store is absent or empty. Do not let empty collections flow into gates.
- Make refusal messages tell "input store missing" apart from "input exists but failed criteria."
- When recording a capability limit, also record the environment it was measured in. Re-validate it before acting on it.
