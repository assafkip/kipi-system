---
id: group-related-small-fixes-into-a-single-change-request
kind: pattern
title: Group related small fixes into a single change request
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When a body of work breaks down into many small, related fixes, ship them together in one change request instead of opening a separate one for every item.

Why: every change request has a fixed overhead that doesn't depend on how big it is. Someone has to switch context to review it, a full CI run has to finish, merge conflicts and rebases need handling, and someone has to watch it until it lands. With one request per tiny fix, that overhead is paid again for each item, so total wall-clock time and reviewer attention go up roughly in proportion to the number of requests, not the amount of change. Batching pays the fixed cost once.

How to apply:
1. Before you start, sort the pending fixes into groups that share a theme, area, or purpose. For example: cleanup in one module, follow-ups from a single review, or the same fix applied in several places.
2. Open one change request per group. Give each fix its own clear commit, or its own section in the description, so reviewers can follow each change on its own and individual commits can be reverted if needed.
3. Write a short summary listing every item in the batch, so a reviewer can check them off.
4. When delegating work to other contributors or automated agents, say explicitly that you want one change request per batch of related fixes. Otherwise the default is often one per item.
5. Keep batches reviewable. If a group becomes large enough that review quality would drop, split it along natural seams instead of into single items.

When not to batch:
- The items are unrelated. Bundling them makes review harder and muddies history.
- An item needs separate review timing, a different reviewer or approver, or its own release or rollback path. Examples are a risky change, a security-sensitive fix, or anything that must ship urgently while the rest can wait.
- One item is blocked or contentious and would hold up the others.

Rule of thumb: batch by relatedness and shared review needs, and split by risk, urgency, or ownership.
