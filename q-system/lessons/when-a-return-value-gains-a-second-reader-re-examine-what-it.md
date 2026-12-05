---
id: when-a-return-value-gains-a-second-reader-re-examine-what-it
kind: methodology
title: When a Return Value Gains a Second Reader, Re-examine What It Means
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem shape: A function returns a simple value (often a boolean) that was designed for exactly one consumer, and its meaning was defined by that consumer's question. Later, a second consumer starts reading the same value but needs it to answer a different question. The producer is left unchanged, so one value now silently carries two meanings. In the common case both answers agree, so nothing looks wrong. In edge cases they diverge, and the single value can only hold one of the answers. Example: a step reports false meaning 'this run had a failure somewhere', and a new reader treats that same false as 'my specific write did not land', even though the write may have succeeded while a sibling operation failed.

Related modelling error: treating one logical action as one write. Many actions are really several independent side effects, such as posting a comment, changing a status, re-queuing work, and recording a note. Each can succeed or fail on its own, and some side effects also satisfy others implicitly. Collapsing them into one success flag, one alert key, or one documented guarantee hides real states. Typical symptoms are a status flag that conflates two writes, an alert deduplicated by the parent object instead of by the failing write, and documentation that claims a property, such as 'will be retried later', for every write when some code paths make that impossible because the object leaves the set that is reprocessed.

How to apply:
1. Whenever you add a new reader of an existing return value, write down in one sentence the exact question each reader needs answered. If the sentences differ, split the return value into separate named fields, or return a structured result, before wiring up the new reader.
2. For every user-visible action, list each underlying write it performs. Note which writes can partially succeed, which ones implicitly perform another write, and which code paths remove the object from any future retry loop.
3. Track state, alerts, and retry eligibility per write, not per action or per parent object. Key alerts by the specific write that failed.
4. Check every documented guarantee against each path separately. Do not assume a property holds for all writes because it holds for most.
5. Test per write, not per action. For N independent writes, cover the combinations of outcomes: success, transient failure, permanent failure, and recovery. Include mixed cases where one write fails and another succeeds. A single test where everything fails together covers only one point of the outcome space and will miss divergence bugs.
6. When a prior review lesson exists, such as 'test failure, permanent failure, and recovery for each write', confirm it was applied at the stated granularity. Applying it per action instead of per write is a frequent way the same class of bug recurs.
