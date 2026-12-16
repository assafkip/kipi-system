---
id: pin-the-deliverable-s-intent-and-guard-scope-before-improvin
kind: methodology
title: Pin the deliverable's intent and guard scope before improving the pipeline
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a request is for a single artifact (one document, one post, one report) produced by an automated or semi-automated pipeline, protect the delivery from two common failure modes.

1. Confirm intent in the requester's own words before running the pipeline.
- Before any generation step, get a one-line statement of what the artifact is about, written or approved by the requester. Do not derive it yourself from background material.
- Offering a menu of options you wrote is not the same thing. Ask for their line, or have them edit a draft line until it is theirs.
- Do this at minute zero. A full pipeline run built on an assumed angle wastes the whole run if the angle is wrong. Each late correction then costs another full cycle.
- Treat the pinned line as the acceptance anchor. Check every output against it before showing it.

2. Keep "deliver the thing" separate from "fix the machine that makes the thing".
- If you find defects in the pipeline while producing the artifact, log them as separate work items. Do not start repairing them inline.
- When the requester asks for diagnosis only ("just tell me"), deliver the diagnosis and stop. If the scope later widens to code changes, confirm explicitly whether the artifact should wait for those changes or ship now with workarounds.
- Default to shipping the artifact with manual workarounds. Schedule tooling improvements afterward.
- Watch for scope creep signals: new branches or pull requests, CI and review cycles, long background waits. These all mean the artifact now depends on an infrastructure program it did not need.

3. Measure where the time actually went.
- After a slow delivery, classify every action into buckets. Typical buckets are: direct work on the artifact, tooling fixes, merge and CI overhead, waits, research and planning, external blockers, and unclassified.
- Report the share of total time spent on the artifact itself. A small share (for example, under 15%) is strong evidence of scope drift and should trigger a process change, not just more effort.

4. Check that quality gates fit the input.
- If an automated critic or checklist demands something the source material cannot supply, such as a personal anecdote when only secondary material exists, every run will fail regardless of effort.
- Before running the gates, check that each required criterion can be satisfied from the inputs available. If one cannot, ask the requester for the missing material up front, or waive or adapt that criterion for this case.

Checklist for single-artifact requests:
- Pin a one-line intent in the requester's words.
- Confirm that the inputs can satisfy every quality gate.
- Produce the artifact with the existing tooling and workarounds.
- Log tooling defects separately.
- Fix tooling only after delivery, or with explicit agreement to delay delivery.
