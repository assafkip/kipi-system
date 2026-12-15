---
id: the-mode-production-runs-in-is-the-mode-nothing-tests
kind: pattern
title: The mode production runs in is the mode nothing tests
date: 2026-08-20
---

Code is usually exercised by tests in one invocation mode and by production in another. The test mode is chosen for convenience — importable, injectable, fast — and the production mode is chosen by whatever the runner already did. When the two differ, every defect that lives only in the production mode is invisible to a green suite, and the suite's greenness actively argues against looking.

Observed twice in one session, at two different depths.

The shallow one: a whole increment was merged to `origin/main`, verified by checking out `origin/main` fresh and running it there. Real proof, wrong copy. The founder's scheduled jobs executed from a working checkout on a long-lived feature branch of which `main` was not even an ancestor, so seven merged pull requests — including the one feature he had been told was live — were not running at all. `capture_confirm.py` was absent from the executing tree and the executing `state_card.py` contained zero references to it.

The deep one: a module gained `from . import locking`. Correct, and correct under test, because the suite imports it as `pipeline.thread_refresh`. Both production runners invoke it as a *script* (`python3 q-consult/pipeline/thread_refresh.py`), where a relative import has no parent package. `ImportError`, on every real run, while the suite stayed green. It was found by the first live fire on the founder's machine, not by any test.

Both share a shape: the thing verified was a faithful copy of the code, exercised the way the verifier found convenient.

How to apply:

1. Name the invocation mode production uses, in words, before trusting a green suite. Script or module. Which branch. Which checkout. Which user. If the test mode differs on any axis, that axis is untested.
2. Verify the executing artifact, not an equivalent one. For a merge, that means the checkout the scheduler actually runs from: `git merge-base --is-ancestor origin/main HEAD` must succeed there, and the symbol must be greppable in the file that must call it. A fresh clone of the merge target is not the running system.
3. Prefer a structural check over a remembered rule. The relative-import defect is now caught by a test that derives the script-invoked module list *from the runner scripts themselves* and refuses relative imports in those modules, so a module that becomes script-invoked later is covered the moment its invocation is written. A hand-maintained list would have gone stale exactly like the assumption it replaced.
4. Treat "it works when I run it" as a statement about your invocation, not about the job. The runner is the only authority on how the job starts.

Related: `a-check-must-be-able-to-fail-for-the-reason-you-care-abou`. Decision record: DEC-28 in `q-consult/my-project/crm-working.md` ("merged-to-main is not deployed-here"), which carries the runbook line and why a deployment checkout pinned to main is the wrong fix — it would split the data plane, since the ledgers and registry are repo-relative files inside the checkout.
