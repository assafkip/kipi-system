---
id: gate-review-rounds-on-ci-verdicts-and-always-run-whole-tree-
kind: methodology
title: Gate review rounds on CI verdicts and always run whole-tree tests locally
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Two failure modes tend to show up together when an automated or capped review loop works on a change.

1. Review rounds that outrun CI. Suppose a review round takes a few minutes and the full validation pipeline takes twenty or more. The loop can then use up its whole round budget before CI reports on any fix. The reviewers approve heads whose validation is still pending. A failure that lands after the last round needs another push. Under branch protection, that push usually resets reviewer approval, and the round cap forbids a new round. The change gets stuck.
How to apply:
- Treat a pending required check as a blocking state. Do not start the next review round on a head until its required CI checks have reported. Either wait or poll with a timeout.
- Count a round only once CI has a verdict on the head it reviewed.
- Plan the round cap and the timeouts around the slowest required check, not around how fast reviews are.
- Before the final round, require green CI on the exact head being approved. Any later push, however small, invalidates the approval.
- Write down what happens when CI fails after the cap is reached: an escalation path or a human override. Don't let the change sit silently.

2. Local test selection that skips population tests. Some tests scan every tracked file, for example to enforce lint-like rules, single-writer rules or naming rules. Any change anywhere can break them. CI often runs them on an always-run floor because they declare no specific coverage. A local pre-push selector that picks tests by matching the changed file's name or path against test contents is unreliable for these tests. It may pick one or skip it by accident, for example when a filename happens to appear in a comment.
How to apply:
- Keep the local selector in line with CI. Any test that CI runs unconditionally, such as one with no coverage declaration or one marked always-run, must also run locally on every change.
- Have the selector read the same metadata CI uses. Don't rebuild relevance with text search.
- Log which tests the selector picked and why, so a skipped test can be explained later.
- Look for tests that write to real external services. Point them at sandboxes or mocks by default, so local and CI runs never change production data.

General principle: a gate that runs faster or with less coverage than the gate after it will approve work that the later gate rejects. Order the gates and match their coverage so that cheap gates never move ahead of the verdicts they depend on.
