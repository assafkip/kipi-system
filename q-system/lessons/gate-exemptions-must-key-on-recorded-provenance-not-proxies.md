---
id: gate-exemptions-must-key-on-recorded-provenance-not-proxies
kind: pattern
title: Gate exemptions must key on recorded provenance, not proxies
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a validation gate (content check, policy filter, fact-verifier) treats some inputs differently based on who or what produced them, decide that from an explicit provenance record, never from a proxy such as which storage field holds the data, where it appears in the layout, or its formatting.

How to apply:

1. Find the real record first. Before adding a branch like 'if it is in field X, treat it as human-written', check whether the system already stores an author, origin, or writer identity. It often does, written at creation time and read by nothing. Read that value. Treat existing comments that call a label misleading as a defect report, not background.

2. Make the check the default and the exemption opt-in. An exemption needs a positive, trusted record that the input qualifies. Missing, unknown, or unrecognized provenance gets the full check. Code shaped like `exempt if field_present else checked` is a defect: anything that writes into that field inherits the exemption, machine writers included.

3. Decide what counts as evidence by meaning, not position. When building the reference set a gate compares against, include items because they are authoritative sources. Do not include them because they sit near the content, such as titles, dates, or headers. Adding non-evidence to the reference set quietly whitelists whatever it contains, such as the digits in a date.

4. When review finds a false positive, remove the proxy instead of adding a carve-out. Each narrow exemption that silences one false block widens what passes, and the next review finds a hole inside it. If you fix one false positive with a new exception, stop. Ask what real signal the exception stands in for, and switch the gate to that signal. Watch for this across reviews: repeated change requests that each add an exception mean the design is wrong, not unfinished.

5. Test through every real writer. Fixtures should create inputs the way each producer does, including automated or machine writers with their actual identity strings, not only the hand-authored and canonical-source cases. Include an adversarial case where a machine writes into the location that the old proxy assumed was human. Include an unknown-provenance case and assert that it is checked.

Checklist before merging a gate change: Does the exemption read a stored provenance field? Does unknown provenance get checked? Is every item in the reference set actual evidence? Did this change remove an exception rather than add one? Is there a test for each writer type, including machine-authored input in the human-looking slot?
