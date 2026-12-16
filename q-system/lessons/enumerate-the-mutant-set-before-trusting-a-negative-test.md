---
id: enumerate-the-mutant-set-before-trusting-a-negative-test
kind: methodology
title: Enumerate the Mutant Set Before Trusting a Negative Test
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When you verify that a new check or test actually guards a change, a single failing mutant only proves the check *can* fail. It says nothing about whether the check catches the other plausible ways the change could regress. If you test only the one breakage that comes to mind first, reviewers (or production) will find the rest one at a time, and each costs a full review round.

How to apply:
1. Before pushing, write down every way the guarded line or value could plausibly regress, not just the obvious revert. Use a fixed checklist of mutation operators so the list doesn't depend on what you happen to think of:
   - Delete or revert the change entirely.
   - Hard-code the value (replace a parameter or variable with a literal default).
   - Move it: put the right code in the wrong place, scope, branch, or order.
   - Change quoting, escaping, or types (unquoted expansion, string vs. number, empty vs. missing).
   - Invert the condition or swap the boolean.
   - Apply the change on one branch or code path but not its siblings (other branches, other call sites, other entry points).
   - Off-by-one or boundary variants of any threshold.
2. For each mutant, apply it, run the check, confirm it fails for the expected reason, then revert. Keep a short table: mutant, expected failure, observed result.
3. Any mutant that survives (the check still passes) is a gap. Strengthen the check, or record explicitly why that regression is out of scope.
4. Put the mutant table in the change description so reviewers can see what has already been ruled out and focus on what's missing.
5. When a reviewer finds a regression you didn't list, add its category to your personal checklist so the next change covers it up front.

Principle: confidence in a guard comes from how many distinct likely failures it rejects, not from showing it can fail once. Enumerating mutants before review turns several serial review rounds into one pass.
