---
id: gate-auto-filed-work-items-on-actionability-and-dedup-not-on
kind: methodology
title: Gate auto-filed work items on actionability and dedup, not on source or wording
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated pipeline turns alerts, log lines, or messages into work items, repeated tuning of filters often fails because the rule asks the wrong question. Apply these practices together.

1. Decide admission by what change would clear the item, not by who raised it. Each work item should state the concrete target a worker would modify. Make the producer of the signal declare that target in a structured field at emit time, since the producer knows it. Do not infer it from free text. If no target can be named, do not open an item. Route it elsewhere, such as an inbox, a digest, or a human owner.

2. Make 'is this already tracked?' part of the rule itself. Before opening anything, check for an existing open item about the same underlying cause. Key deduplication on cause identity, such as the declared target, the component, or a referenced item ID. Do not key it on message wording, because one cause phrased many ways will otherwise become many items. When a signal references an existing item (for example a stall or status notice), append it as a comment or update to that item. Never open a new one for it.

3. Measure the failure mix before tuning. Classify a sample of the bad items by reason: duplicate, already tracked, not actionable, wrong audience. Spend effort on the largest class. Pattern filters for a minority class can absorb several iterations while the dominant class goes untouched.

4. Make sure every check sees the same text a human will see. If a check skips quoted or fenced regions, or truncates titles, then wrapping raw signal text in a quote or code block can silently hide it. Run the check on the final rendered item, not only on the raw input. Test it with a known-bad example in both forms and confirm both are rejected.

5. A refusal must have a destination. When a check rejects an item because it belongs to a specific person or channel, deliver it there. Otherwise the information is lost and people work around the gate.

6. Keep the rule in one place and run it at every entry point. If admission logic is spread over registry fields, shape checks, routing tables, and several helper functions, no single door applies all of it. Consolidate it into one function or module that every producer calls. Check deployed and installed copies (scheduled jobs, runner directories, vendored forks) for drift, and tag filed items with the emitting runner's version so stale copies show up quickly.
