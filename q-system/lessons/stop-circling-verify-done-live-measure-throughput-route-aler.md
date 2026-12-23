---
id: stop-circling-verify-done-live-measure-throughput-route-aler
kind: methodology
title: Stop Circling: Verify Done Live, Measure Throughput, Route Alerts Outside the Broken Path
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a system keeps breaking in new ways after every fix, the cause is usually in the process around the fixes, not in any single bug. Look for three structural failures.

1. Completion is decided by the merge, not by the live system.
- Symptom: nearly every ticket marked done has no record of a live check. Tickets close automatically when code merges, or an agent closes them, and nothing in that path reads evidence from production.
- Check: count closed items that have a matching pass record from a live verification, and work out what share of closures any live gate actually covers. If the gate covers only items that opted in, its coverage is close to zero.
- Fix: make closure depend on a live receipt. That receipt is a check against the running system, written to an append-only log and tied to the ticket ID. Auto-close on merge should move the item to a 'merged, awaiting verification' state, not to done. Apply the gate to every repo and queue, not only to items that declare a live criterion. Treat 'fixed' in any report as 'merged' unless a receipt exists.

2. No instrument measures the pipeline's output.
- Symptom: each detector judges individual items (is this ticket stale, is it well formed), and each unblock fix passes its own test. Meanwhile the queue stays stuck at the next stage, and the stall is noticed only when a human looks.
- Check: can you produce a daily count of items moving from intake to verified-live, and of requests answered with real content? If not, you are blind to throughput.
- Fix: add end-to-end output metrics with an alert on a drop to zero or below a floor. Health checks must look at worker outcomes (items completed), not liveness (process running, job loaded). Watch for alerts that suppress or dedupe themselves for days. A dedupe counter that keeps climbing should itself trigger an escalation.

3. Every detector's action is a ticket in the queue the broken worker drains.
- Symptom: detectors log thousands of 'already filed', 'repeat #N', or 'budget refused' lines while very few actions result. The consumers of those alerts are paused (for cost, quota, or maintenance), and the health monitor treats 'paused' as healthy.
- Check: for each detector, trace who reads its output. If the reader is the same pipeline being monitored, the alert has no reader at exactly the moment it matters.
- Fix: route stall and failure alerts through a channel that is independent of the worker pipeline, such as a direct notification to a human or a separate minimal process. Treat a paused consumer as degraded, not healthy. Cap repeat suppression so that persistent conditions escalate instead of going quiet. Never let bulk cancellation of alerts happen without a recorded reason.

General method: when fixes keep 'working' but the system doesn't, stop fixing items. Audit three things: (a) what evidence actually defines done, (b) whether anything measures end-to-end output, and (c) whether each alarm has a live reader outside the failing path.
