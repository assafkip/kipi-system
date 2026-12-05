---
id: every-computed-health-signal-needs-a-consumer-that-can-fail-
kind: pattern
title: Every Computed Health Signal Needs a Consumer That Can Fail the Run
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Pattern: a pipeline computes a quality metric such as coverage, completeness, or the success ratio. It logs that metric and maybe uses it for bookkeeping. Nothing that decides pass or fail ever reads it. The job reports success even when the metric shows it did a fraction of its work. Readers see the metric in the logs and assume it is being enforced. A metric with no consumer looks like a passing check, which makes it worse than having no metric.

How to detect it:
1. For each metric a job computes, trace every place it is read. Ask whether any of those reads can change the exit status, raise an alert, or block a downstream step. If the only consumers are logs, dashboards, or progress markers such as checkpoints, high-water marks, or 'last processed' stamps, the contract is only implied and nothing enforces it.
2. Watch for metrics that feed progress markers. Advancing a checkpoint after a partial run quietly treats the skipped work as done.
3. Check what each counter actually measures. Does it count items requested, or items fulfilled? A field named like 'items_with_X' that counts how many items asked for X will hide starvation.

How to fix it:
- Give each health metric an explicit threshold and wire it to the run outcome. Set a non-zero exit, a degraded status, or an alert when expected sources or partitions are missing or below the floor.
- Advance progress markers only for the units that met the bar.
- Count outcomes, not attempts. Record requested and fulfilled separately, and alert on the gap.

A related trap is budget starvation in batched calls. A batch call with a per-call spending or row ceiling can run out on its first few items and return nothing for the rest without any error. Do the arithmetic: ceiling divided by unit cost gives the maximum rows. Compare that with items per batch times the maximum results per item. If the ceiling is the binding limit, shrink the batch, raise the ceiling, or paginate per item.
- When a call reports a truncation or 'budget hit' signal, check it after every call type that can be truncated, not only the one where the signal was first added.
- Before widening a query or read path, measure the existing fulfilled-to-requested ratio. Widening a starved path makes the hidden loss bigger.

Review heuristic: when you add an observability signal, add its consumer in the same change. Then search the codebase for other call sites with the same failure mode. The bug that prompted the fix usually has older siblings.
