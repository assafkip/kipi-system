---
id: a-new-anti-forgery-rule-can-silently-starve-an-older-legitim
kind: methodology
title: A new anti-forgery rule can silently starve an older legitimate exemption
date: 2026-12-29
prose_accepted: 2026-12-29 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Situation: an automated gate grades evidence records and only advances work items on a PASS. Most evidence carries a verifiable key, such as a reference to an interaction the gate can re-check. An earlier rule created an exemption for one class of evidence that has no key, such as local system observations like service status or log checks. Records in that class were marked with an explicit type and counted as PASS without a key. A later hardening rule tried to stop forged keyless passes. It did this by accepting keyless PASS records only if they appeared on a frozen allowlist of known historical records. The second rule ran before the first and never consulted the exemption. Every new legitimate keyless record was now graded as invalid, and only old records survived as grandfathered. Nothing errored, but work items that depended on that evidence class could never close, no matter how often they were correctly observed.

How to avoid it:

1. Before adding a tightening rule, list every existing exemption and special path that touches the same records. For each one, decide explicitly whether the new rule overrides it, defers to it, or replaces it. Write that precedence in code next to the check, not only in commit messages.

2. Do not tighten by freezing a set of past records unless you also give the legitimate future cases a new valid path. An allowlist of historical hashes only blocks forgery. Once it exists, the system can no longer accept any new instance of that evidence type.

3. Prefer making the exempt evidence verifiable over trusting a label. For example, require local observations to carry a command or probe the gate can re-run, plus a timestamp and host. The gate then re-executes or cross-checks them instead of believing a type field. This closes the forgery hole without banning the class.

4. Keep one end-to-end regression test per evidence class. Each test feeds a freshly produced, legitimate record through the full grader and asserts it can drive a work item to its done state. Unit tests of individual rules miss interactions like this one.

5. Distinguish 'invalid' from 'unverifiable but legitimate' in grader output. Alert when a class of evidence has produced zero passes over a window in which observations kept arriving. Starvation looks like normal rejections, so it needs its own signal.

6. Treat a 'grandfathered' message on old rows next to a rejection on new rows as a red flag. It usually means a rule change broke the forward path while preserving the past.

7. When you find this kind of conflict, fix the rule precedence or add the verification path. Do not hand-edit the allowlist to let specific new records through, because that reintroduces exactly the manual bypass the hardening rule was meant to prevent.
