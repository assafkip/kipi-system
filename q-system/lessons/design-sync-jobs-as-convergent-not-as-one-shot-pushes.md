---
id: design-sync-jobs-as-convergent-not-as-one-shot-pushes
kind: methodology
title: Design sync jobs as convergent, not as one-shot pushes
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When building an automated job that mirrors or syncs state to another location (pushing refs, copying artifacts, replicating records), treat it as a convergent reconciler with an explicitly stated invariant, not as a script that performs one action.

1. State the invariant before writing code. Example: 'After any ordinary local operation (create, amend, rewrite history, delete), the next run exits successfully and the destination reflects the current source state.' Write it down. It is the contract that reviewers and tests check against.

2. Run a short premortem before the first review. Spend five minutes listing every ordinary operation a user or another process can perform on the source that might make the sync fail or do the wrong thing: rewinds, force-rewrites, deletions, renames, concurrent runs, an empty or missing source. Decide what the job should do in each case. Design questions answered here do not use up review rounds later.

3. Test the invariant, not just the happy path. A test showing that 'new state gets mirrored once' proves very little. Write tests that perform each premortem operation between runs and assert convergence: success exit and the correct final state. If nothing in the suite produces a rewind or a deletion, the dangerous paths are untested.

4. Never trust subprocess output without checking the exit status. When a command's stdout feeds into another command as an identifier (ref name, path, ID), a failed command often returns an empty string. That still looks valid, and in some syntaxes it silently changes the meaning of the operation. In refspec-style syntax, for instance, an empty source side turns a write into a delete. Wrap such calls in a helper that raises on non-zero exit and rejects empty output where a value is required. Make the helper the only sanctioned way to call it, so rushed fixes don't add new unchecked call sites.

5. Find coupled contracts before pushing. Some artifacts carry obligations that live in other files and are checked by other tests: registering a scheduled job in a manifest, adding a config entry, updating an allowlist. Running only the new component's own tests is the right scope for fast iteration and the wrong scope for these. Either (a) make the local pre-push gate run the tests that enforce cross-file contracts, not just structural checks, or (b) keep a checklist that maps each artifact type to its coupled files and tests, and run those before pushing. Relying on CI to find them costs a full CI cycle per discovery.

6. Treat repeated review rounds as a signal. If reviewers keep asking 'what happens when X?', the invariant and premortem were skipped. Stop, write them, and fix the design once, rather than patching one case per round.
