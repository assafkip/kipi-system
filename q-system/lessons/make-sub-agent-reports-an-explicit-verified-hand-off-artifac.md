---
id: make-sub-agent-reports-an-explicit-verified-hand-off-artifac
kind: pattern
title: Make sub-agent reports an explicit, verified hand-off artifact
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a coordinator delegates work to sub-agents, do not assume the completion signal carries the agent's actual findings. A completion notice often contains only the agent's last message, which may be a trivial follow-up ("done", "findings stand as above") rather than the substantive report produced earlier.

How to apply:

1. Define where the report lives. In every delegation brief, state the delivery location explicitly. Either require the report to be the agent's final message with nothing after it, or require it to be written to a named artifact (file, record, or field) that the coordinator reads. Prefer the artifact, because it survives extra steps the agent takes after reporting.

2. Make the coordinator extract, not trust. Have the coordinator pull the report from the defined location, or from the agent's full transcript, instead of treating the completion notice as the report. Treat the notice as a pointer, not as content.

3. Add a mechanical hand-off check. Before accepting a result, compare the notice against the agent's record and flag it when:
   - the notice is much shorter than the agent's longest substantive message;
   - the notice uses back-references such as "above", "as stated", "stands", "see previous";
   - the required report artifact is missing or empty.
   On a flag, recover the full report from the transcript or ask the agent to restate it in full.

4. Escalate hand-off gaps visibly. If a report could not be recovered, put that at the top of the coordinator's output as a blocking issue, not in a footnote. Missing input changes how much the conclusions can be trusted.

5. Keep length limits compatible with the contract. A brief like "report in under N words" should be paired with "as your final message" or "in the report artifact". Otherwise agents can follow the length rule and still break delivery.

Why: implicit contracts between orchestrators and workers fail without any error. Each side behaves reasonably, and the substantive work is still lost. An explicit location, active extraction, and a cheap consistency check together close that gap.
