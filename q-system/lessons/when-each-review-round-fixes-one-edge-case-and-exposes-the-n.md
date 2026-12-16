---
id: when-each-review-round-fixes-one-edge-case-and-exposes-the-n
kind: methodology
title: When each review round fixes one edge case and exposes the next, lower the precision target
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: A change goes through several review rounds. Each round fixes the specific case the last reviewer flagged, and the next review finds a new case of the same kind. The patches are correct on their own terms, but the set of failing inputs never shrinks to zero.

Root cause: The design requires an answer that only a complete interpreter of some input language can give. Examples include exactly which file, argument or resource a shell command will touch, what a query will resolve to, or what a template will expand into. Any partial evaluator, such as regexes, token splitting or a hand-rolled mini-parser, has an unbounded tail of constructs it misreads: quoting, escapes, variable expansion, substitution, globbing, redirection, aliases, config-file defaults, environment overrides. Patching one construct only reveals the next one. The defect is the precision target, not the latest patch.

How to recognize it:
1. Two or more consecutive fixes address different surface constructs that share one underlying cause: the code is trying to predict another program's interpretation of its input.
2. Each fix adds another special case to a parser or matcher that imitates a real interpreter.
3. You cannot write down a finite list of inputs that would make the logic complete.
If all three hold, stop patching. Another patch is a guess, not a fix.

How to redesign:
1. Restate the real goal. Usually it is 'never let X happen', not 'know exactly what X is'.
2. Pick a target that does not need full interpretation. Options:
   - Fail closed. If the input contains any construct you cannot analyze with certainty, such as expansion, substitution, indirection or unknown flags, block it or ask for confirmation instead of guessing.
   - Allowlist simple forms. Accept only a narrow, fully understood syntax and reject everything else with a clear message telling the caller to use that form.
   - Move the check to where the value is already resolved. Inspect the actual file, argument or payload at the point of use, after the real interpreter has run: a wrapper, a post-resolution hook, or validation of the content itself.
   - Check the content, not the reference. If the danger lies in what is inside the target, scan the candidate content directly instead of predicting which target will be chosen.
3. Accept and document the tradeoff. Some legitimate inputs will be rejected or need an extra step. That is better than silent bypasses.
4. Write tests for the conservative behavior: ambiguous constructs are rejected, and simple forms pass.

Process rule: When a review loop nears its round limit, do a root-cause pass before writing another patch. Compare what the findings from each round have in common. If they are siblings from an open-ended family, escalate the design question ('is this precision achievable?') instead of shipping a fourth special case.
