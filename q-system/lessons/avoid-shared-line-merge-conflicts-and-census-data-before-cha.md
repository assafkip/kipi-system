---
id: avoid-shared-line-merge-conflicts-and-census-data-before-cha
kind: methodology
title: Avoid Shared-Line Merge Conflicts and Census Data Before Changing Matching Rules
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Two separate failure modes can each cost a full review cycle. Both can be prevented early.

1. Implicit contracts that force every change to touch the same line.
Sometimes a convention requires every change in an area to edit one shared spot, such as bumping a version string in a manifest. Any two changes open at the same time will then conflict. The later one has to rebase or merge, which gives it a new head commit. If your review or approval gate is tied to the exact head commit, that one-line merge throws away the approval. This hurts most for a change that has already used up its limited review rounds. It loses its approval to a conflict it did not cause.
Mitigations:
- Do not make each change edit a shared line. Generate the value at release or merge time instead, for example from tags, a changelog fragment per change, or a bot that bumps the version after merge.
- If the shared edit cannot be avoided, apply it in a final step just before merging, not early in the branch.
- Let approval gates survive trivial merges. One option is to re-validate automatically when the only diff since approval is a clean merge from the base branch, or touches only an allow-listed file.
- Watch for concurrent changes in the same area and land them in sequence, so an approved change merges before another one makes it stale.

2. Changing a matching or classification rule without first measuring it against real data.
When review feedback asks you to tighten or loosen a rule, check the rule against the actual inputs before you commit to it. The rule might decide which lines, functions, or entries count as a match, using a keyword or a pattern. Run a quick census. Count how many real items each candidate rule matches. Then list the false positives and false negatives. A census often shows that no single simple rule is exact. A naive rule might catch only a small share of the intended items, or a broad one might sweep in unrelated entry points and helpers. Knowing that early lets you choose the right approach in one round. Options include an explicit allow-list, a combination of signals, or documenting the rule's known limits. Otherwise you ship a guess and find the gap in the next review round.
Practice:
- Before changing a heuristic, write a throwaway script that applies each candidate rule to the real corpus. Print the matches and the misses.
- Put the census numbers in the change description, so reviewers can see the tradeoff without asking.
- If no rule is exact, say so. Choose an approach that is explicit about what it includes, rather than a pattern that only looks precise.
