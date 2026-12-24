---
id: capture-requests-at-intake-and-keep-them-linked-to-verified-
kind: methodology
title: Capture Requests at Intake and Keep Them Linked to Verified Outcomes
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem: Requests from a stakeholder can vanish between being asked and being running, verified behavior. Usually no single step fails. The request is never recorded in a durable, machine-checked form, or it is recorded and the link back to it is lost before the work is done.

Failure modes to look for:
1. No capture at intake. Whether a request becomes a ticket, a note, a spec or nothing at all is left to whoever is handling it at that moment. Requests that arrive after a plan is approved tend to pile up in an unstructured log that no automated process reads.
2. A fix covers one path and skips its siblings. A rule or fix gets applied to one entry point, while equivalent paths (a second interface, a second account, an alternate execution mode) are left uncovered. The contract is implicit, so nobody notices the gap.
3. Closure is decoupled from the request. Work can be closed, auto-closed by a limit or housekeeping policy, or abandoned, and nothing sends it back to the original requester or request. Because an artifact like a ticket exists, the request looks handled.
4. Enforcement watches the wrong surfaces. A gate that only inspects certain configuration or rule files never sees requests that live in chat, voice notes, briefs, memory, plans, specs, tickets, postmortem action items or logs.
5. Enforcement checks linkage, not outcome. A check that a rule references some code does not prove the code does what was asked.
6. Legacy exemptions grow into debt. Grandfathered items with no backing implementation build up into a large blind spot.
7. Keyword detectors have poor recall. Spotting requests by trigger phrases (for example "from now on") catches only a tiny fraction of real requests, along with false positives. It also misses input that arrives while a process is busy.

Method:
- Make capture mandatory and mechanical. Every inbound request on every channel gets a durable record with a stable ID at the moment it arrives. Do not leave capture to per-turn judgment.
- Put every channel in scope. List all the surfaces where requests can live, and make sure capture or a sweep covers each one. Treat unread logs as a defect.
- Treat each fix as applying to a class of paths. When you fix one path, list its sibling paths (other interfaces, accounts, modes) and apply or explicitly waive the fix for each one.
- Tie closure to the request. A work item may close only once it shows evidence that the original request's acceptance criteria are met. Automated closures from limits, staleness or cleanup must reopen or re-queue the parent request and notify its owner, not silently drop it.
- Verify outcomes as well as links. Add a check that exercises the behavior the requester asked for, not only one that confirms a reference exists.
- Burn down exemptions. Track grandfathered items as debt with an owner and a deadline instead of letting them pass for good.
- Measure detector recall against ground truth. Sample real requests, label them, and run your detector over the sample. If recall is low, replace phrase matching with structured capture or a review pass that covers all inputs, including asynchronous or mid-process messages.
- Reconcile on a schedule. Periodically diff the request ledger against verified outcomes. Any request without verified running behavior gets surfaced and is not assumed done.
