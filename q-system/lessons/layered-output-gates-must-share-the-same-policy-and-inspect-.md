---
id: layered-output-gates-must-share-the-same-policy-and-inspect-
kind: methodology
title: Layered output gates must share the same policy and inspect the same text
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom pattern: a message meant to be delivered no matter what is silently dropped in full because of a cosmetic or style fault in a single line.

How it happens:
1. Two checks sit in series on the output path. The first holds the policy (for example, "never drop for style"). The second was added later at the final send step and enforces its own refusal rule.
2. The two checks inspect different representations. The first sees the structured data used to build the message. The second sees the final rendered text. A fault that appears only after rendering, or appears in both, passes the first check and is caught by the second, which then discards the whole message.
3. A soft preference ("write in a readable, accessible way") was turned into a hard reject at the exit. The preference concerns how text is produced. A gate that drops output is the wrong tool for it.

Method:
- Find every check that can block an outbound message, from generation to transport. Write down what each one reads (raw data, intermediate model, or final bytes) and what it does on failure (log, repair, or drop).
- Put each delivery policy in one place that every gate consults. Better still, make the gate nearest the transport the single enforcer and have it read the final text.
- Sort checks by severity. Safety and correctness may block. Style and formatting may only warn, repair, or degrade (strip the bad character, split the long line, fall back to plain text). They must never drop the message.
- Put writing preferences upstream, in the instructions or templates of whatever generates the text. Do not put them in an exit filter.
- Trace any hard rule back to an explicit requirement. If nobody asked for a refusal, treat it as a defect, not a guardrail.

Fix the class, not the instance:
- Patching one text source at a time (sanitize one field, wrap one kind of long line) leaves the dropping gate in place. The next new source of raw text brings the failure back. Change the gate's failure mode for the whole category.
- Whenever a new source of unsanitized text joins the output path, check how the downstream gates will treat it.

Test the policy end to end:
- A unit test showing that one gate cannot refuse for style proves nothing about the pipeline.
- For every producer or scheduled job, add an integration test that injects a known style fault (a forbidden character, an overlong line, odd formatting) and runs it through the full chain to the transport stub. Assert that a message was delivered, possibly altered, and not dropped.
- Close policy tickets only on evidence from the whole path, not on a property of one component.
