---
id: execute-every-layer-you-ship-avoiding-repeated-review-failur
kind: methodology
title: Execute Every Layer You Ship: Avoiding Repeated Review Failures in Scheduled Job Wrappers
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change spans a well-tested core (e.g. a scripting-language module) and a thin glue layer (e.g. a shell wrapper, scheduler config, or launcher script), review rounds tend to keep failing on the glue layer. Three recurring causes, and how to counter each:

1. Glue code that is only inspected, never run.
Tests that grep a wrapper or config for expected substrings prove that text exists, not that it works. Defects like broken error-propagation settings, unexpected state in the pinned or deployed copy, or retry/refusal loops only show up when the script actually runs.
How:
- Add at least one test that executes the wrapper end to end against a realistic fixture. For example, create a temporary repository or checkout at a pinned revision and run the real script against it.
- Assert on exit codes, side effects, and the state left behind, not on the script's source text.
- Cover the failure paths: a missing pin, a dirty pin, a failing inner command, and a second invocation after a refusal.
- Treat "found by reading" as a sign that a harness is missing. Each review finding in an unexecuted layer should become an executable test case.

2. Reused modules carry implicit contracts that conflict with newer rules.
Older code can predate a convention such as "runtime/job state lives outside the source checkout." When it is reused from a context that depends on that convention, like a job running from a pinned, read-only, or must-stay-clean checkout, its hidden writes (ledgers, caches, rate-limit records, lockfiles) break the new context.
How:
- Before reusing a module in a new execution context, inventory everything it writes: files, directories, environment, and network side effects.
- Make state locations injectable (a parameter or environment variable) and default them to the sanctioned state directory, not the code tree.
- Add a test that runs the job and asserts the checkout is still clean afterward, for example with a status check showing no modifications or untracked files.
- Write the convention down as an explicit check, not tribal knowledge, so legacy code that violates it is flagged automatically.

3. Review fixes that add new logic in the same round.
If each round's fixes introduce new state handling (windows, watermarks, guards, refusal conditions), each new branch becomes the next round's finding. This is worst in whichever half of the system has no test harness.
How:
- Respond to review findings with the smallest change that resolves them. Defer new state machinery to a separate change unless it is strictly required.
- If new state logic is unavoidable, add an executable test for every new branch in the same commit, in the layer where the branch lives. A test in the core does not cover the logic in the wrapper.
- After two review rounds on the same component, stop patching. Build the missing harness first, then continue fixing.
- Track where findings land by layer. Repeated findings in one layer point to missing tests there, not to careless fixes.

General principle: every layer that ships needs at least one test that runs it for real. Review is a poor substitute for execution, especially for shell and scheduler glue where small semantic details decide behavior.
