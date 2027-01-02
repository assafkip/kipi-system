---
id: let-the-producer-declare-completion-don-t-infer-it-from-cont
kind: pattern
title: Let the producer declare completion; don't infer it from content
date: 2026-12-29
prose_accepted: 2026-12-29 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a downstream component has to decide whether an upstream agent (a model, a service, a worker) actually finished its task, don't make that decision by inspecting the output text for signs of completion. Natural-language output is ambiguous. A finished answer, a promise to do the work later, and a status note about the process often use the same words. Any classifier, keyword list, or heuristic you write will misread some of them, and each patch that adds another rule leaves the next unhandled case.

The component that did the work is the only one that knows whether it finished. Make that knowledge an explicit part of the contract:

1. Define a structured completion field in the producer's output (for example a status enum such as done / in_progress / needs_input / failed). Require the producer to set it every time.
2. Have consumers trust and act on that field only. Never infer or overwrite it from the free-text content.
3. If the field is missing or invalid, treat it as a contract violation. Fail loudly, retry, or ask the producer to restate. Never default it to 'done'.
4. If the producer is unreliable at setting the field, fix that at the source with clearer instructions, a schema, or validation at generation time. Don't add downstream guessing.

Review heuristic: if a fix answers the question 'does this output look finished?' with code, it is probably filling in a decision on the producer's behalf. When the same class of bug is rejected or reopened twice, check whether both fixes made this move. If so, the real defect is a missing or bypassed explicit contract, not an incomplete pattern list.
