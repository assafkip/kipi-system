---
id: stop-review-rounds-that-keep-finding-new-defects-enumerate-r
kind: methodology
title: Stop review rounds that keep finding new defects: enumerate readers, design before you push, derive mutants from the diff
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: each review round finds new problems on lines that are new or were just changed, and the PR reaches its review-round limit. Each defect is fixed when it is found, so the cause is how the change is being built, not the code itself. Three practices prevent this.

1. Implicit hand-offs need a complete reader list.
State passed through ambient channels can reach consumers the author never intended. Examples are environment variables, globals, thread-locals, and context objects. If you set a value for one path, every other code path in the same process that reads it will see it too.
- Before you add the hand-off, list every site that reads it. Include background, retry, queue-drain, and batch paths that share the process.
- Prefer explicit hand-offs. Pass the value as an argument, or bind it to the single operation it belongs to.
- If an ambient channel is unavoidable, make it consume-once. Read and clear it at one place, attach it to the intended unit of work, and let no later reader inherit it.
- Fixing a shared chokepoint has the same rule: enumerate all of its readers before you change what flows through it.

2. Do not design new components under review pressure.
A component added mid-review to meet a new requirement is often built in one rushed pass. Reviewers then see it in fragments, so each round finds the next missed decision. Example: round 2 finds the wrong category was chosen, and round 3 finds the round-2 fix made the user-facing wording overclaim.
- When requirements change mid-review, pause and go back to design. List every decision point the new component needs: classification and bucketing choices, wording and claims, limits, filters, and inputs.
- Settle those decisions before you push, so the next round reviews the component as a whole.
- Better still, do this reconnaissance before the first push, so the first review sees the complete design.
- After any fix, re-check the claims that depend on the changed logic, such as messages, labels, and docs. A fix can make them inaccurate.

3. Derive test coverage from the diff, not from memory.
"One mutant or test per decision point" fails if you list decision points from memory of what you wrote. You will miss constants, boundaries, and filters.
- Mechanically extract every decision point from the diff: each comparison operator and boundary (> vs >=), each constant and limit, each filter predicate, each branch, each choice between categories.
- Map each one to a test or mutant that fails if it changes. Check boundaries on both sides.
- Do not claim full coverage in the PR description until this list is complete. Re-derive it after every revision, because fixes add new decision points.

Rule of thumb: if two review rounds in a row find new defects in new code, stop fixing one finding at a time. Re-run all three checks before you push again: the reader enumeration, the design pass, and the diff-derived coverage list.
