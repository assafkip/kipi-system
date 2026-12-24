---
id: don-t-discard-stdout-on-non-zero-exit-capture-both-streams-w
kind: pattern
title: Don't Discard stdout on Non-Zero Exit: Capture Both Streams When a Subprocess Fails
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

**The implicit contract to question:** many process-invocation wrappers assume that a non-zero exit code means the callee produced no meaningful answer. Following that assumption, they keep stderr as the error message and throw away stdout. Some tools break this contract. They answer and fail in the same call: the real verdict (a refusal, a decision, a partial result) goes to stdout, and stderr carries unrelated noise such as warnings, misconfiguration chatter from an unrelated module, or deprecation notices.

**Why it is worse than recording nothing:** a generic failure record ("call refused") tells the next reader to go investigate. A specific but wrong message ("exit 1: credential X missing for subsystem Y") tells them where to look, and it points at the wrong place. Investigators trust specific messages and spend time on the named subsystem before doubting the message itself. Records like this can mislead for weeks, while the component that actually made the decision is logged nowhere.

**How to apply:**
1. On any non-zero exit, capture and persist stdout and stderr, each labeled separately, along with the exit code. Never pick one stream by convention.
2. For each tool you wrap, document and test where its verdict appears on failure. Don't infer this from POSIX conventions.
3. Prefer structured output (for example, a JSON verdict with a reason field and the name of the deciding component) over parsing free-text streams. Make the wrapper read the verdict field first and treat stderr as auxiliary.
4. Record which component made the decision as a first-class field. If the wrapper can't determine it, record "unknown" rather than letting an incidental message fill the slot.
5. Treat stderr from a failing call as untrusted for diagnosis. Before surfacing it as the cause, check that it relates to the operation that was attempted.
6. Add a test that has a stub callee write a verdict to stdout, write unrelated noise to stderr, and exit non-zero. Assert that the stored failure reason reflects the verdict.
7. When reviewing failure logs, check every recurring specific error message against the component it names at least once. A message that repeats for a long time without any fix in that component is a sign of misattribution.

**General principle:** a misleading diagnosis costs more than a vague one. When a wrapper narrows the information it keeps, it must narrow toward the source of truth, and if it can't tell which stream that is, it should keep everything.
