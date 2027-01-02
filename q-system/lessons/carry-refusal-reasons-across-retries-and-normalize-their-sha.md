---
id: carry-refusal-reasons-across-retries-and-normalize-their-sha
kind: pattern
title: Carry refusal reasons across retries and normalize their shape
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a multi-stage pipeline can reject an output and try again, two failures tend to show up together. First, the reason for a rejection gets lost or shows up as a generic 'failed' message. Second, the next attempt repeats the same mistake because it was never told what went wrong.

1. Normalize the refusal record. Stages often report rejections in different shapes: one writes a list of reasons, another writes a single string, a newer one uses its own field. A reader written against whatever shape appeared in the last live run will silently miss the others. Define one canonical refusal structure (stage name, list of reasons, optional detail) and make every refusing stage emit it, or put a single adapter at the boundary that converts every known shape into it. Never let a refusal fall through to a default label such as 'generation failed'. If the reader sees a refusal it cannot interpret, it should say so loudly and include the raw payload.

2. Pin the contract with a coverage test. Keep a registry of every stage that can refuse. Add a test that, for each registered stage, produces a refusal and checks that the downstream reader shows a specific, non-generic reason. Adding a new refusing stage should then require registering it, and the test fails until the reader handles it. This prevents the case where a fix is deployed but a different, unread path is the one that actually fires.

3. Feed rejections forward across every retry boundary, not just the innermost loop. A common gap is that retries inside one attempt get labeled feedback ('previous draft was rejected because...'), while the outer loop just collects discarded candidates and starts the next one fresh. Treat the accumulated discards as input. Pass a summary of earlier refusals (stage plus reasons, deduplicated, capped in size) into the preparation of the next attempt, under a clearly labeled block the generator is told to respect.

4. Test what the next attempt actually receives. Write a test that forces attempt 1 to be refused and then asserts on the exact input built for attempt 2: the earlier reasons are present, correctly labeled, and attributed to the right stage. Tests that only check the final outcome will not catch feedback that was dropped.

5. In root-cause analysis, classify each gap precisely. 'Fix deployed but a different path fired' calls for a coverage test across all paths. 'Never built' calls for a new capability plus a test that asks the question nobody asked before. Naming the class tells you which kind of guard prevents it from happening again.
