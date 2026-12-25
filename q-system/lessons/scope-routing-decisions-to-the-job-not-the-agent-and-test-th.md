---
id: scope-routing-decisions-to-the-job-not-the-agent-and-test-th
kind: methodology
title: Scope routing decisions to the job, not the agent, and test the real exit path
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a multi-purpose agent or service sends output to different audiences, model the audience (who receives this, through which channel) as a property of each individual job or output type, not of the agent as a whole. If every gate, writer and policy check asks only 'which agent is this?', none of them can express a rule like 'this one job of this agent goes directly to this person', and outputs get misrouted to a default sink such as a ticket tracker. Watch for paths that seem to work only because they bypass the gate. That is evidence the gate's model is wrong, not that it is fine.

How to apply:
1. List every decision point that routes or filters output: delivery gates, formatters in front of them, and provenance or trust checks. For each one, confirm it can key on (agent, job) and not just the agent.
2. Make output types carry an explicit, structured marker that says what the content is (draft for a human, failure report, status note). Do not let gates infer meaning from free text. A draft that mentions 'the control failed' must not be classified as a failure report. Writers should always emit the structured delimiter or field the gate depends on, and the gate should refuse rather than guess when it is missing.
3. When fixing a routing bug, look for a second fault behind the first. Check that once the audience is corrected, the content is still recognised correctly downstream.

Testing:
- Do not stub the component that actually failed. If tests inject their own sender that returns success, they prove nothing about the real sender. Use the production poster against a fake transport at the lowest boundary, such as the network or outbox, and assert on what arrives there.
- Audit test-mode bypasses. If safety or provenance checks auto-pass under the test runner unless explicitly armed, the tests skip the very layers that cause routing failures. Arm them by default in tests of delivery paths, and disarm them only where a test explicitly needs it.

Verification process:
- A replay or dry run must exercise the exit the human actually reads, not just the entry step. 'N of N reached pending' proves intake, not delivery. Run the send step end to end, against a sandbox if needed, and confirm the output lands in the intended channel in the intended form before declaring the fix proven.
