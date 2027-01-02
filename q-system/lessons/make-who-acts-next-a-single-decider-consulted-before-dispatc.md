---
id: make-who-acts-next-a-single-decider-consulted-before-dispatc
kind: methodology
title: Make "who acts next" a single decider, consulted before dispatch
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: an automated worker keeps picking up items (tickets, PRs, jobs) whose next step actually belongs to a different actor, such as a reviewer, an escalation process, a merge bot or a human. Each incident gets patched with a guard that covers that one shape. A few rounds later the same class of bug shows up again in a new shape.

Root cause pattern: the question "who takes the next step on this item?" has no single owner. It is answered piecemeal in many places. These include a severity gate in one code path, a check during a work-in-progress walk, a special case for one retry shape, a post-build check, an escalation-ladder check and a sync-layer hold that applies only to started items. Each was added after one incident. Only some of them run before the dispatcher commits to a pick, and the dispatcher takes the first candidate that a dry-run says it would work. New item shapes appear on their own as the system evolves, while each guard is written by hand, so coverage always lags. If the same failure class recurs two rounds in a row, the fix shape (one guard per shape) is wrong. Stop adding guards.

A second, related smell is an implicit contract between components. One component (for example, close-and-requeue) promises that work will resume from a certain point, but the component that starts the work does not honor that promise. Two deciders answering one question will drift apart.

How to fix:
1. Take a census before changing code. Write a read-only script that lists every open item and joins the external state (code host, review records, lane or ownership markers). Classify each item by state, and for each state record who moves it today. Count states per item, not per event, and note where the count keys differ. The resulting table shows every shape at once instead of one per incident, and gaps become visible: states with no mover, or with two.
2. Turn that table into one pure function, owner(item_state) -> actor plus reason. Make it total: every state maps to exactly one actor, and unknown states map to an explicit 'nobody/hold' with a logged reason, never to 'worker' by default.
3. Call that function in the dispatcher before any candidate is chosen, and filter candidates to those where owner == this worker. Every other component that currently answers the question (gates, walks, sync holds, post-build checks) should call the same function rather than reimplementing a fragment of it.
4. Make cross-component promises explicit. If one step promises a resume, the start path must read the same state and honor it, and a test should assert the round trip.
5. Guard the inflow. Add a test or assertion that fails when a new state appears that the owner function does not classify, so new shapes become a loud failure instead of a silent mis-pick.
6. Rerun the census after the change. Every row should map to exactly one actor, and the worker's picks should be a subset of its rows.

Heuristic: when bug fixes take the form 'add a check for this case' and the cases keep coming, look for the question all those checks are answering. Give that question one home, and make it run before the decision it governs.
