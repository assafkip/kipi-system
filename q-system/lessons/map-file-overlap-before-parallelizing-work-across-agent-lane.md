---
id: map-file-overlap-before-parallelizing-work-across-agent-lane
kind: methodology
title: Map file overlap before parallelizing work across agent lanes
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When distributing a large queue of tasks across parallel agent lanes, first build a quick map of which files or modules each task is likely to modify. Group tasks that share files into a single lane and run them sequentially within it; only tasks with disjoint file footprints should run concurrently. This avoids merge conflicts, clobbered edits, and wasted rework when lanes collide on the same code.

Also check machine resources before choosing the number of lanes: each parallel lane may need its own build, workspace copy, or dependency cache, so free disk space, memory, and CPU can cap useful parallelism well below the number of independent groups. Estimate the per-lane footprint and size the lane count to what the host can sustain.

Apply this mapping only when the queue is large enough to benefit; for a handful of tasks, the planning overhead outweighs the gain, so simply run them one after another.
