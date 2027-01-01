---
id: bound-intake-by-backlog-depth-and-pace-dispatch-by-free-capa-2
kind: methodology
title: Bound intake by backlog depth, and pace dispatch by free capacity rather than a fixed timer
date: 2027-01-01
prose_accepted: 2027-01-01 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a work queue grows faster than workers can close it, and no alert fires because every guard is checking something other than total depth.

Pattern 1: intake limits must read queue depth, not just rate or shape.
- Per-day counters and format checks do not stop growth. Several producers, each with its own daily cap, can still add more than the system finishes in a day. Exempt categories make the total unbounded.
- Any rule like "every finding must become a ticket" needs a counterpart: what happens when the backlog is already longer than the workers can clear in a reasonable horizon.
- Add one global check that every producer reads before creating items: open-and-ready count against measured daily throughput. When depth passes a threshold (for example, N days of throughput), producers switch mode. They can append to an existing item, lower its priority, or batch into a digest instead of filing a new item.
- Dedupe at the point of creation, across all channels, including manual or connector-based ones. Unchecked side channels are usually where volume leaks in.
- Verify that a merged guard actually does something. A config or state file with placeholder values and no real detectors is a no-op. A guard that measures noise from one source does not control total volume. Audit guards for live inputs and for the right metric.

Pattern 2: the dispatch rate should come from free capacity, not from the scheduler's tick.
- Measure real ticks per hour, starts per hour, and idle workers over a full day. Compare them with the intended cadence. "Wait X seconds after exit" schedulers drift well below nominal frequency, and the wait can dominate wall-clock time.
- Keep re-dispatching within a cycle, or trigger immediately, while free lanes and ready work both exist. Reporting free capacity correctly is not enough if nothing acts on it.
- Don't spend passes on sources with nothing ready. Keep a cheap index of where ready work exists and skip empty sources.
- Recalibrate resource gates when the workload changes. A per-job reservation sized for an older, heavier runtime can block starts while real free memory sits far above the floor. Gate on measured headroom, or re-measure the per-job footprint.
- Require work items to declare their scope (files or areas touched). Without it, parallel-safety checks must refuse them, and the refusals use up the per-cycle pass budget. Either enforce declarations at intake, or don't count refusals against the pass limit.
- Don't abort a whole cycle because state changed mid-cycle. Re-read the affected state and continue.

Method: for each cap, gate, and wait in the pipeline, log how many cycles it ended or throttled, and add up the time spent. The largest bucket is usually a stale assumption, not a real capacity limit.
