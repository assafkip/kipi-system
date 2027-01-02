---
id: audit-claimed-practices-against-enforcing-code-not-docs
kind: methodology
title: Audit Claimed Practices Against Enforcing Code, Not Docs
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Use this method to check whether a set of recommended practices is really present in a system. It tests the claim against the code, not the documentation.

1. Fix the question and the hypothesis first. Write down the exact claim, for example 'most of these practices are already covered'. That gives you something concrete to confirm or reject.

2. Pin the code you inspect. Read a specific commit or version, and record which one. The findings stay reproducible and don't drift as the code changes.

3. Set a strict bar for evidence before you start. A practice counts only if a function, hook, gate, or test actually enforces it. Prose in a README, guide, prompt, or skill description does not count, and neither do comments or naming conventions. Without this rule, an audit tends to confirm the hypothesis.

4. Enumerate the practices one at a time. Split broad recommendations into separate, checkable items so each gets its own verdict.

5. Give each practice exactly one category:
   - fully enforced in the target system
   - partly enforced (some paths are guarded, others are not)
   - present as text only
   - enforced elsewhere in the wider codebase but not in the target system
   - absent everywhere
   For each verdict, cite the function, hook, or test that enforces it, or name the gap.

6. Report the counts per category and two headline ratios: fully enforced out of total, and fully plus partly enforced out of total. If a priority subset exists, such as practices named in the original brief, give its breakdown separately.

7. State plainly whether the hypothesis holds.

8. Summarize the pattern behind the gaps, not just the list. Say what the system does well, for example status values like 'verified' or 'reviewed' being computed by code rather than typed by an agent or person. Then name the missing capability cluster. A common one is anything that tracks repetition over time: counting recurring failure classes, matching new failures to earlier root causes, stopping after N patches to the same area, and keeping the test author separate from the fixer.

9. Turn the 'elsewhere' items into reuse candidates and the 'nowhere' items into build candidates. Ordering them by the priority subset gives a direct backlog.

10. Label the document as a comparison, not an incident analysis, so incident-report templates and linters don't misapply.
