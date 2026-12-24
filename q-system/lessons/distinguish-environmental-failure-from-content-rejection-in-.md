---
id: distinguish-environmental-failure-from-content-rejection-in-
kind: pattern
title: Distinguish environmental failure from content rejection in quality gates
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a pipeline uses an automated checker (a model, service, or validator) to accept or reject generated work, keep 'the checker refused this item' separate from 'the checker could not run' all the way up the call chain. If the two collapse into one error type, an outage, rate limit, or exhausted quota looks like a run of bad output, and the system reacts the wrong way: it throws away good candidates, burns retry or rejection budgets meant for real quality problems, leaves output slots empty, and writes misleading diagnoses.

How to apply:
1. Classify checker outcomes at the source into at least three states: verdict given (pass or fail), checker unavailable (gated, rate-limited, quota exhausted, timed out), and checker output unusable (unparseable or malformed). Many engines already make this distinction internally. Audit every layer that summarizes or re-raises the result to confirm the distinction survives. A single catch-all message like 'no verdict returned' is a warning sign.
2. Give environmental failure its own exception or result type, separate from the rejection error. If you already have an 'environment unavailable' signal for one dependency, such as the generator, extend it to every external dependency in the path, including validators that sit behind a verification step. Make sure the verification interface can actually report it.
3. In the orchestration loop, route the two cases differently. Count rejections against the quality or rejection budget. On environmental failure, stop or pause, keep the candidates for later, and report the outage rather than a content or supply problem. Never let fixed diagnostic text such as 'upstream material problem' fire without checking which failure class occurred.
4. Isolate shared quotas. Dry runs, proofs, and tests that call the same rate-limited or budgeted dependency as production can quietly use up the live allowance. Give non-production runs a separate budget, a stub, or a hard cap.
5. Add a test that simulates the checker being unavailable and asserts three things: no items are recorded as refused, the rejection budget is untouched, and the reported cause names the environment.

Rule of thumb: silence from a judge is not a verdict. Treat 'couldn't evaluate' as an operational event, not a quality signal.
