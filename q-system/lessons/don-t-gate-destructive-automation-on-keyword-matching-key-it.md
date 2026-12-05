---
id: don-t-gate-destructive-automation-on-keyword-matching-key-it
kind: pattern
title: Don't Gate Destructive Automation on Keyword Matching; Key It on a Structured Signal
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem shape: an automated, unattended action that is destructive or hard to reverse (closing, cancelling, deleting, or archiving work items) is triggered by a classifier that scans free text for keywords or phrases. Each review round finds a new phrasing that the list either misses or wrongly matches. The team adds that phrase and the next round finds another one. This is the 'N patches, one authority' anti-pattern. The real decision-maker is the phrase list, so fixes arrive one phrase at a time and never converge.

How to recognize it:
- Review findings in the same class keep recurring across rounds (false positives or false negatives on the trigger), and each fix is a small edit to a word list or regex.
- The action has no human in the loop, so precision errors cause real damage rather than a mild inconvenience.
- You cannot state a closed set of inputs for which the trigger is guaranteed correct.

How to fix it:
1. Change what the action keys on. Replace free-text inference with an explicit, structured signal: a state field, a label, a typed command, a status transition, or a machine-emitted marker that only a deliberate actor produces. The trigger should check one authoritative fact, not interpret prose.
2. If free text must stay involved, demote it to a suggestion. It can propose the action, and a human or a structured confirmation authorizes it.
3. Make the destructive step reversible or softened where possible. For example, mark the item as pending or flag it for review instead of terminating it, and log the reason.
4. Fail closed. When the signal is ambiguous or missing, do nothing destructive.
5. Add tests that assert the trigger fires only on the structured signal. Do not test a growing catalog of phrasings.

Process lessons:
- Scoping a concern out of a task does not make it non-blocking. If a reviewer still rates a finding as blocking, deferring it to a follow-up costs a full review round and the finding comes back. Before deferring, confirm the reviewer accepts the deferral. If they don't, fix it now.
- When the same finding class reappears in a second round, stop patching locally. Treat recurrence as evidence that the decision's source of authority is wrong, and redesign the trigger instead of extending it.
- Set a rule for yourself: if a fix is 'add another case to the list' for the second time on a safety-relevant trigger, escalate to a structural change.
