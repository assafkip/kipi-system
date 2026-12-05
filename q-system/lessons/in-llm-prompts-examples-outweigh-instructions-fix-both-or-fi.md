---
id: in-llm-prompts-examples-outweigh-instructions-fix-both-or-fi
kind: pattern
title: In LLM prompts, examples outweigh instructions: fix both or fix neither
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Context: You use an LLM as a judge or classifier, and its prompt states the decision criterion in two places. One is an explicit instruction, such as a rubric question that defines what is in scope. The other is a set of worked examples that serve as the calibration standard. If the examples were collected under an older or broader scope, they quietly contradict the instruction. The model tends to follow the examples.

Failure pattern: You change the instruction, or add a caveat to the examples (e.g. 'these illustrate format, not topic'), but leave the examples' content alone. Calibration stays wrong across several fix rounds. A short label or meta-comment cannot outweigh several complete, concrete examples. The model generalises from the examples' subject matter, not from your note about them.

How to apply:
1. List every source of truth in the prompt. Include instructions, rubric items, examples, few-shot pairs, system notes and any retrieved context. For each one, write down what it implies the target looks like.
2. Check that they agree. Treat a mismatch between the instructions and the examples as the leading hypothesis whenever a prompt fix does not change behaviour.
3. When the criterion changes, change every source in the same edit. Replace off-target examples. Do not relabel them.
4. If no approved on-target examples exist yet, do not keep the off-target ones as a stand-in. Pick one of these options:
   - Remove the examples and rely on a sharper written criterion.
   - Use clearly marked synthetic examples that are on-target and reviewed by whoever owns the standard.
   - Add explicit negative examples showing off-target cases being rejected.
   - Block the calibration work until the owner approves real on-target examples.
   Record this as a dependency, not as a prompt bug.
5. Verify with held-out cases that sit on the boundary between the old and new scope. These cases are the ones where the two sources disagree.
6. After two unsuccessful prompt-fix rounds, stop tuning wording. Audit the prompt for a contradiction between its explicit and implicit contracts.

Rule of thumb: in a prompt, show beats tell. Whatever the examples show is the real specification.
