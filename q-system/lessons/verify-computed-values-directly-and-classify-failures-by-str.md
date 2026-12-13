---
id: verify-computed-values-directly-and-classify-failures-by-str
kind: pattern
title: Verify Computed Values Directly and Classify Failures by Structured Codes, Not Text
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Two related defects tend to show up in pipelines that check generated content and then decide what to do with the result.

1. Vouch for the values you compute, not the text that contains them.
When a verifier has to confirm that the numbers in some output are legitimate, it is tempting to allowlist whole source lines or text fragments that are known to be trustworthy. That is too coarse. A line of text carries every digit in it, so approving the line approves every number it contains. Those numbers then count as verified even in parts of the output where that line never appears. The result is false confidence: a figure can pass because some unrelated trusted string happened to contain the same digits.

How to do it instead:
- Build the allowlist from the actual figures the code computes, each tied to the place it is allowed to appear: the section, field, or render target.
- Check each number against the specific values legitimately produced for that location. Do not check against a global pool of digits collected from trusted text.
- Add a test where a number is legal in one part of the output and illegal in another. Assert that it is rejected in the wrong place.

2. Never infer failure type by parsing a human-readable error message.
Pipelines often need to tell "the check could not run" (an outage or infrastructure error, which should be retried or escalated) apart from "the check ran and rejected the content" (a refusal, which should be fixed or blocked). If that decision depends on matching substrings in an error message, it relies on an implicit contract nobody enforces. A common failure: an aggregation step merges every hard failure into one string, and the single failure that really means "could not run" gets buried among the others or is phrased differently. The classifier then quietly misroutes it.

How to do it instead:
- Give every failure a stable, machine-readable code or rule ID. Keep it as structured data all the way to the decision point.
- Aggregate failures as a list of records, never as one concatenated message.
- Keep one authoritative set of codes that mean "could not run". Have every consumer, including the notification logic and the go/no-go logic, import that set rather than restating it.
- Classify by set membership over the structured codes, not by searching message text.
- Test it: inject each "could not run" code, alone and mixed with ordinary rejections, and assert it is classified as an outage every time.

General principle: verification and routing decisions should operate on the most precise structured data available. Proxies such as surrounding text or formatted messages over-approve or misclassify in ways reviewers rarely catch.
