---
id: guard-shared-state-writes-with-one-re-verify-under-lock-inva
kind: pattern
title: Guard shared-state writes with one re-verify-under-lock invariant, and put each check where its question is owned
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a tool writes into a shared, live workspace (a working tree, a directory, a config store) that other actors may also modify without coordination, do not defend it with one guard per known writer or per path category. That approach is whack-a-mole: each review round or incident uncovers the next unguarded writer or file class, and fixes pile up without convergence.

Instead, establish a single universal invariant at the write boundary:
1. When planning, record exactly what you read for every target you intend to overwrite or delete (content hash, or an explicit marker that it was absent).
2. Acquire the lock that serializes writers.
3. Under that lock, re-read every target and compare it to the recorded snapshot.
4. If anything differs, abort or re-plan. Never overwrite bytes you did not observe.

This covers every writer, including ones you haven't identified yet, because it checks the state itself rather than anticipating who changed it. As a signal: if successive fixes keep adding 'also guard against X', the real missing piece is an invariant, not another case.

Second lesson, about placing checks: put a detection or alarm in the component that already owns the question it answers, and reuse that component's own classification logic. A component that tracks one direction of divergence (e.g. 'we are behind the source') should not be extended to judge a different question (e.g. 'local work is ahead and unlanded') with an ad-hoc metric such as a raw count. Doing so measures a proxy, disagrees with the authoritative logic, and produces false or missed alarms. Before adding a check, ask which module already defines the concept, and extend or call that module rather than reimplementing a rough version elsewhere.
