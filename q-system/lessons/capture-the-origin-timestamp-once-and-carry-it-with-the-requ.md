---
id: capture-the-origin-timestamp-once-and-carry-it-with-the-requ
kind: pattern
title: Capture the origin timestamp once and carry it with the request
date: 2026-12-26
prose_accepted: 2026-12-26 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem pattern: a request passes through several stages (intake, queue or handoff, worker or listener, approval) and you later need to measure elapsed time from when the request was first made, e.g. for SLAs, response-latency metrics or 'late answer' detection. Each stage records its own timestamp from its local clock at the moment it processes the item. None of them is explicitly 'when the requester asked'. Every delayed stage then silently shifts the measured span, and the metric ends up measuring from the last hop instead of from the origin.

How to do it right:

1. Make the origin time part of the payload contract. Capture the timestamp at the earliest trustworthy point, ideally the source event's own timestamp rather than receipt time. Give it an unambiguous name (e.g. requested_at) and pass it unchanged through every stage. Stages may add their own timestamps (received_at, handled_at, approved_at), but they must never overwrite or substitute for the origin field.

2. Store full-precision instants, not truncated values. Keep a full timestamp with timezone, preferably UTC. Do not keep only the date and later rebuild a time such as midnight or noon of that day. Truncation is harmless when processing is instant. It breaks as soon as handling is delayed by lock contention, restarts, retries, slow media processing or backlog, especially across a day boundary.

3. Never derive the origin from 'now' in a downstream stage. If a stage lacks the origin timestamp, treat it as an error or an explicit unknown. Do not fill in the current time as a fallback, because that hides the bug.

4. Compute spans from named endpoints. Write elapsed-time logic as end_field minus origin_field, with both fields named in the code. Do not write 'now minus whatever timestamp this record has'. Review every place a span is computed and ask which real-world moment each endpoint stands for.

5. Test with a controllable clock and real delays. Inject the clock. Write tests that advance it between each stage: request, handoff, processing and response. Include delays of several hours and delays that cross midnight and timezone or DST boundaries. Assert that the measured span equals the true origin-to-answer interval. Tests where the question and the answer happen at the same instant cannot catch this class of bug, no matter how many review rounds or replays you run.

6. Audit multi-hop timing contracts explicitly. For each stage, document which timestamps it receives, which it sets and which it must preserve. Implicit contracts such as 'the timestamp on this row is probably the request time' are where the drift comes from.
