---
id: guard-the-outcome-not-the-spelling-of-the-command
kind: methodology
title: Guard the outcome, not the spelling of the command
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem shape: you need to enforce a rule that is really a property of the world after an action. For example: sensitive content must not land outside an approved working area, and must not leave the machine without a delivery record. A common first attempt is a pre-execution guard that inspects the command or tool-call text before it runs and decides allow or deny.

Why that fails: the text that produces a file or moves data is an open language. It includes pipes, redirects, argument fan-out tools, variables, globs, brace expansion, directory changes, symlinks, tool-specific global flags, and any embedded interpreter. A classifier over an open language has only two settings.
- Default-allow misses every spelling it doesn't recognize.
- Default-deny refuses every legitimate program it doesn't recognize.
Tightening the rules after a failed review only moves the line from one setting to the other. The next review then finds the mirror-image holes: false negatives become false positives, or the reverse. If two review rounds fail in opposite directions, the problem is the instrument, not the rule set.

How to diagnose:
1. Write the rule as a predicate over observable post-conditions, not over actions. For example: "a file containing X exists in location L" or "content X crossed the machine boundary."
2. Collect the bypass inputs that got past the guard. Group them by their outcome, not by their syntax. You will usually find that many distinct spellings produce a handful of identical outcomes.
3. For each outcome group, ask whether one check on the resulting state could catch all of them. A check on the landed artifact (scan the destination for content that matches the sensitive signature) sees every spelling with one rule.
4. Separate out the residual outcomes that leave no local artifact. These include network sends, remote shells, clipboard, handing content to another application, pushes to remotes, and calls through tool/plugin channels not on your outbound list. These need control at the boundary itself, such as an allowlist of egress channels or a required delivery record, not more text patterns.

How to fix:
- Move enforcement to the outcome. After each action, or on a filesystem event, inspect the guarded locations and identify sensitive artifacts by name and content. Act right away: quarantine, revert, or block the next step.
- If an outcome detector already exists, check how it is wired. A detector that only alerts, runs once per session at the end, and looks back over a long window is evidence-gathering, not enforcement. Promote it to run synchronously after each action, scoped to what changed. Give it the authority to block or remediate.
- Keep any text-based pre-check only as a cheap early hint, never as the guarantee. Measure it in both directions: bypasses that pass, and benign commands refused.
- For channels with no local residue, enumerate the egress mechanisms explicitly. Treat any unlisted outbound tool as denied by default at the channel level, which is a closed set, rather than at the command-text level, which is open.

Review checklist for any guard: Is the rule about the action or the outcome? Is the input language open or closed? Does the detector run before, right after, or long after the effect? Does it block or just report? Was it tested with adversarial spellings and with a benign corpus?
