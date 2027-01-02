---
id: keeping-an-auto-following-local-checkout-from-silently-drift
kind: methodology
title: Keeping an auto-following local checkout from silently drifting behind upstream
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a long-lived local checkout is supposed to track upstream automatically, and it instead falls far behind while the follow job keeps running, look for four kinds of failure. They often happen together.

1. Local commits that have no reliable path upstream.
A tool may commit to the local main branch and rely on a later pull request to carry the same change upstream. Until that pull request merges, local and upstream diverge. Meanwhile, other contributors keep editing the same files upstream. Each file then has two writers, and every follow attempt conflicts.
How to prevent it:
- Make sure the carrier change can pass every gate it will face: ticket-reference rules, auto-close bots, review latency, and minimum-age bars.
- Exempt the carrier from gates it cannot satisfy, or have it generate what those gates require.
- Alert on the age of the carrier change and on the count of unpushed local commits.
- Better still, give each file a single writer. Either sync only through upstream, or stop others from editing files the sync owns.

2. Merge logic that lacks configuration a sibling tool already has.
When several jobs perform the same kind of merge, they must share the same inputs. Examples are merge-strategy attributes that mark append-only or union-merge files, especially when those attributes come from a template or base layer rather than the working repo.
How to prevent it:
- When you fix one merge path, search for every other job that merges or rebases. Give them the same layered configuration through one shared helper, not copied code.
- Add a test that every merge entry point resolves attributes identically.

3. Alert triage that misreads state-based alerts.
Some alerts fire once per state change and then stay silent until the state recovers. With those alerts, silence means "still broken," not "resolved." An automated triager that treats "no new firings" as recovery will close live incidents. A triager that only accepts code-change tickets will drop operational-state tickets because no worker can act on them.
How to prevent it:
- Close an alert only on an explicit recovery signal, never on quiet.
- Record each alert's firing semantics, such as edge-triggered versus repeating, where the triager can read them.
- Make sure every alert category has a designated handler that can act on it, human or automated. If none exists, escalate rather than cancel.

4. Health checks that measure the wrong tree.
A test that asks "is the running checkout current?" but inspects the tree the test file lives in measures the wrong thing. Run inside a builder's snapshot, it grades the builder's own commit, not the deployed checkout. It fails whenever upstream moves after the snapshot was cut, and it never sees the real drift.
How to prevent it:
- Point environment checks at the actual deployed path, passed in through configuration.
- Keep checks of the runtime environment separate from unit tests that run in arbitrary worktrees.

General method for this kind of root-cause analysis:
- Trace the full lifecycle of each change: where it is created, how it is meant to propagate, and every gate on the way.
- Check every consumer of a signal (alerts, test results) for whether it interprets that signal correctly.
- When one component was already fixed for a class of problem, audit its siblings for the same gap.
