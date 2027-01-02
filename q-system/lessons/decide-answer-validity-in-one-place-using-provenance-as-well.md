---
id: decide-answer-validity-in-one-place-using-provenance-as-well
kind: pattern
title: Decide answer validity in one place, using provenance as well as content
date: 2026-12-29
prose_accepted: 2026-12-29 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem: A system sends a prompt to a model or agent. The run may be retried, resumed, or moved to a fallback account or session. Whether the returned text counts as the answer to the original request is decided partly by a content check (does it parse, does it carry a meaningful status) and partly by provenance conditions that someone wrote by hand at one call site, often for the first attempt only. Later attempts take a different path, skip those conditions, and accept text that parses fine but answers nothing. Fixes that only tighten the content check keep failing, because content alone cannot tell a real answer from a well-formed non-answer.

The unwritten contract: Prompts come in two kinds.
- Self-contained prompts carry the full original request. They are valid on any account, session, or fork.
- Context-dependent prompts, such as 'repeat your last reply' or 'continue', only mean something in the exact session that already holds the original request.
If the spawner or retry logic treats both kinds the same, a context-dependent prompt can run on a fresh or forked session. It then produces plausible output that is disconnected from the question.

How to fix it:
1. Make one function the single authority for 'this output is the answer to request X'. Every attempt goes through it: first run, retries, resumes, and fallbacks. No call site keeps its own partial version of the rule.
2. Pass that function every fact it needs, not only the text:
   - which identity or credential produced the output (primary or fallback)
   - which session produced it (the original session or a new or forked one)
   - which attempt it was (first or later)
   - whether the content is well-formed and carries a meaningful status
3. Tag each prompt as self-contained or context-dependent when you build it. Have the decision function reject output from a context-dependent prompt unless the session is the original one. Better still, never send a context-dependent prompt to a different session or identity. Rebuild a self-contained prompt instead.
4. Write the contract down next to the function and in its tests. State which combinations of identity, session, attempt, and content are accepted.
5. Test the full matrix: each identity × same or forked session × first or later attempt × valid, empty, or meaningless content. Pay special attention to the paths a hand-written check covers on the first attempt but not on later ones.

Review heuristic: If a reviewer rejects a fix more than once for accepting wrong answers, stop tightening the content check. Look for an acceptance decision that is spread across call sites and missing provenance inputs. Pull it into one place before patching further.
