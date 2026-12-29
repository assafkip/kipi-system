---
id: gates-should-fail-closed-treat-missing-or-ambiguous-answers-
kind: pattern
title: Gates should fail closed: treat missing or ambiguous answers as no
date: 2026-12-26
prose_accepted: 2026-12-26 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When building a check that decides whether something is safe to let through (a duplicate detector, a policy gate, a validation step), design it to require positive evidence for 'yes' rather than searching for a reason to say 'no'.

1. Default to deny. Structure the logic so the pass path is reached only when every required condition is affirmatively confirmed. Any branch that is not explicitly a confirmed pass should fall through to fail or to 'unknown, needs review'.

2. Distinguish 'checked and found nothing' from 'could not check'. Many tools reuse one exit status or empty result for both 'no match' and 'error, unreadable, skipped'. Never map a tool's non-success signal directly to a verdict. Inspect error output, require an explicit list of what was actually examined, and compare it against what should have been examined. Anything skipped, unreadable, or unaccounted for is unresolved, not clean.

3. Keep one owner for the decision. If discovery (what exists), matching (what is covered), and enforcement (what is accepted) live in separate components, each with its own rules, gaps open between them. Something rejected at one layer can re-enter through another path the gate never sees. Put the full decision in a single function, or make every layer use one shared predicate and one shared item inventory, so the gate is at least as strict as anything downstream.

4. Enumerate false-pass paths before fixing. When a gate wrongly lets something through, do not patch only the reported case. List every way the gate could return a wrong 'yes': tool errors, empty inputs, skipped items, partial reads, timeouts, encoding problems, items added after the check, disagreement between layers. Write a test for each, and fix them as a set. Fixing one reported case at a time leaves most paths open and invites repeated incidents.

5. Make unknowns visible. Report items that could not be evaluated by name, rather than silently dropping them, so humans can see coverage gaps.

Quick self-check: if every dependency of the gate failed silently right now, would it say yes? If so, it fails open and needs restructuring.
