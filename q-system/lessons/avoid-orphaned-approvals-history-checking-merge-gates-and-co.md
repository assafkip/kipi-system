---
id: avoid-orphaned-approvals-history-checking-merge-gates-and-co
kind: methodology
title: Avoid orphaned approvals, history-checking merge gates, and colliding pre-merge IDs
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Three failure modes tend to show up together when automated agents and merge gates work on long-lived branches. Each has a general fix.

1. Every review outcome needs a named consumer.
- When a review ends in 'approved with minor fixes', some actor must own those fixes. If the worker that produced the change has already stopped, nobody picks the item up and it stalls.
- Model each review verdict as a state with an explicit next owner: a fixer job, the author, or a merge bot. Do not leave it as a terminal comment.
- Watchdogs that detect stuck work must also scan items that were closed without being merged. They should not scan only open items. 'Closed' is not the same as 'done', and approved-but-unmerged work is a stuck state that needs alerting.
- Add an age alarm on any item that is approved but unmerged, whatever its open or closed status.

2. Merge gates should check what the change introduced, not the whole tree.
- A gate that asks 'is everything in this directory clean?' will block unrelated branches whenever bad content reaches the mainline by a path that skipped local hooks, such as a web-UI merge.
- Scope content gates to the diff. Ask 'did this commit add or modify an offending artifact?'
- Run the same gate server-side in CI, so nothing reaches the mainline unchecked. Hooks that only run locally are advisory.
- Periodically measure how much existing content would fail the gate, so you can see when history has drifted from policy.

3. IDs handed out on branches need reservation or late binding.
- If identifiers such as sequential rule or decision IDs are assigned on feature branches with no central reservation, two parallel branches can claim the same ID on the same day. The clash only shows up after merge.
- Options:
  - Reserve IDs from a shared registry before use.
  - Use collision-resistant IDs, such as ones that include the branch or ticket, or a random suffix.
  - Assign the final ID at merge time.
- Keep a binding or consistency test that runs on the merged tree and checks that every ID resolves to exactly one owner. Treat a failure there as the expected safety net, not a surprise.

General takeaway: for any automated pipeline, ask three questions.
- Who acts next on each possible outcome?
- Does each gate judge only the change under review?
- Which shared namespaces can parallel branches write to without coordination?
