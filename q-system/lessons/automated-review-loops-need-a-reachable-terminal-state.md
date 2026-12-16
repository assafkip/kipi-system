---
id: automated-review-loops-need-a-reachable-terminal-state
kind: methodology
title: Automated review loops need a reachable terminal state
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem: an iterative review-and-fix loop (an automated or human reviewer, a fix pass, then review again) uses every allowed round and still fails to converge. Code gets merged only when someone bypasses the gate.

Root cause 1: the loop has no fixed point. A reviewer tuned to a high bar will nearly always find something. Such a reviewer only works if the loop has a terminal state that accepts residual low-severity findings, such as 'approve with nits'. If a policy change removes that state (for example, 'every finding must be fixed before merge') and nothing replaces it, the reviewer no longer has any outcome it can actually reach. Symptoms:
- Almost no reviews return zero findings.
- Finding counts and the share of major findings fall each round but never reach zero.
- Every merge that happens comes from breaking or skipping the rule.

If some repos or teams appear to 'merge fast', check whether they have better code or just a weaker gate, for example one that does not require a fresh review of the final head.

Root cause 2: each fix is new, unreviewed design written under pressure. Later rounds review code that earlier rounds created, so the fixes themselves produce new findings.

How to diagnose:
1. Measure how often reviews return zero findings, and track findings per round by severity. A curve that approaches but never reaches zero means the loop has no fixed point.
2. For every finding in round 2 and later, take the line it cites and compare it to the diff between the previous reviewed head and the current head. Classify it as:
   - fix-induced: the line falls inside a hunk the previous fix wrote, within a few lines;
   - missed: the line existed unchanged at the previous reviewed head;
   - other.
   A high fix-induced share means the rework is generating the findings.
3. Audit the merges that did happen. Check whether each one followed the gate or bypassed it, for example unfixed nits, missing disposition notes, or unreviewed final pushes.

How to fix:
- Define an explicit, reachable terminal state. Either allow approval with low-severity findings that are logged or ticketed, or require zero major findings with minors disposed by a recorded decision.
- Make severity thresholds part of the exit contract, not left to the reviewer's judgment.
- On later rounds, review only the delta, and hold fixes to the same bar as the original code. Fixes that need substantial new design should go to a follow-up change instead of growing the current one.
- Apply the gate the same way everywhere, so that 'fast merges' cannot come from a missing gate.
- Whenever you tighten a policy, check that every state machine that depended on the removed state still has a reachable exit.
