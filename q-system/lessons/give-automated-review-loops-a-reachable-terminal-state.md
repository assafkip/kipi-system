---
id: give-automated-review-loops-a-reachable-terminal-state
kind: methodology
title: Give automated review loops a reachable terminal state
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem: An automated (or AI-driven) code review loop is set up with a demanding bar, a cap on rounds, and a merge gate that requires zero open findings. Changes use every round and still don't merge. When they do merge, it's because the gate was absent or the rule was bypassed, not because the code got better.

Root cause 1: the loop has no fixed point.
A reviewer tuned to a high bar will always find something. Many review designs depend on a terminal verdict such as 'approve with minor notes' to end the loop. If a policy change removes that state (for example, 'no findings may spill over'), the reviewer can never reach any outcome that stops the loop.

Warning signs:
- Essentially no reviews come back with zero findings.
- Finding counts drop each round but level off above zero.
- Merges only happen through exceptions, missing gates, or unreviewed final pushes.

Root cause 2: fixes create new review surface.
Each round's fix is new design, written quickly under pressure, and the next round reviews it. Many later-round findings land inside the previous fix's own diff rather than in code the reviewer missed earlier. The loop partly feeds itself.

How to diagnose:
1. Measure the review outcome distribution. Count reviews that returned zero findings, and track findings per round by severity. Zero clean reviews plus a non-zero floor means the loop has no reachable exit.
2. Classify each finding in round 2 and later against the diff between the previously reviewed head and the current head:
   - 'Fix-induced' if it falls within a few lines of a hunk the last fix wrote.
   - 'Missed' if the code already existed at the prior reviewed head.
   A high fix-induced share means rework is generating the findings.
3. Audit the 'successful' merges. Check whether the gate actually applied and whether the rule was followed before treating them as evidence of a better process.

How to fix:
- Define an explicit, reachable terminal state. Block only on findings above a severity threshold. Record lower-severity items as tracked follow-ups with a written disposition instead of blocking.
- When the round cap is hit, end with a defined decision (approve, escalate to a human, or reject), not an unreviewed push.
- After round 1, review only the delta and hold fixes to the same bar as the original change. Prefer small, minimal fixes over redesigns.
- Make the merge gate the same everywhere, so loops don't 'succeed' only where enforcement is missing.
- Before changing review policy, check which states the reviewer prompt or tooling treats as terminal. Replace any state you remove.

General principle: any iterative quality gate needs a convergence condition the evaluator can actually satisfy. A perfectionist evaluator combined with a zero-tolerance exit rule guarantees non-termination.
