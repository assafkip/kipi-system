---
id: pin-the-ask-and-guard-the-scope-before-running-a-pipeline
kind: methodology
title: Pin the Ask and Guard the Scope Before Running a Pipeline
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a stakeholder asks for one concrete deliverable (one artifact, one output, one result), the work can quietly turn into improving the system that makes it. The deliverable then waits behind tooling changes, reviews and CI cycles. Three habits help prevent this.

1. Pin the intent in the requester's own words before you run anything expensive.
- Before starting a long or costly generation or build pipeline, ask the requester for a one-line statement of what the output is about, in their words. Record it as the input.
- Do not work out the subject from background material and show it to them only after a full run. That turns their first review into the first time they choose the topic, which wastes the whole run.
- If you offer options, make them short and cheap to judge. Ask them to confirm or rewrite one option. Do not hand over a menu of fully developed agent-written versions.
- Get this confirmation early, measured in minutes from the ask, not hours.

2. Treat "produce one X" and "fix the thing that produces X" as separate jobs, and make the switch explicit.
- If you find defects in the pipeline while producing the deliverable, write them down. Do not start fixing them by default.
- Read stop and redirect signals literally. If the requester says "don't fix anything, just tell me," the job is diagnosis only. If the requester later widens the scope, say what that costs out loud: "This means code changes, reviews and CI. The deliverable will wait roughly N hours. Proceed?"
- Prefer a path that ships the deliverable first. Use workarounds or manual overrides now, and queue the fixes separately.
- Set a timebox. When it runs out, stop and re-ask instead of letting the scope keep growing.

3. Measure where the time went, then use the numbers to fix the process.
- In a postmortem, sort the session's actions into buckets. Useful buckets are:
  - waiting on background jobs or on people
  - merge and CI plumbing
  - system fixes
  - work on the deliverable itself
  - research and planning
  - outside blockers
  - unclassified
- Then compute the share that went to the actual deliverable. A small share, such as about a tenth, is a strong sign the scope drifted. That number persuades better than a narrative.
- Look for long waits on async processes or human answers. Overlap them with useful work, or ask the blocking question sooner.

4. Check that automated quality gates fit the input.
- A rubric or critic check can demand something the source material cannot supply. For example, it might require a first-hand anecdote when the inputs contain none. That check will fail every time, or push the generator to invent content.
- Audit each gate for an unstated contract about what the input must contain.
- Then do one of the following:
  - collect that ingredient from the requester up front
  - make the check conditional on the ingredient being present
  - relax the check

Quick checklist before the first run:
- The intent is confirmed in the requester's words.
- The scope is "deliver," not "repair."
- A timebox is set.
- The gates' input needs are met.
- Known blockers have been asked about up front.
