---
id: destructive-cleanup-tools-default-to-keep-and-review-the-del
kind: methodology
title: Destructive cleanup tools: default to keep, and review the delete path directly
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When building any automated cleanup tool that deletes files, directories, branches, or other work artifacts, apply these practices.

1. Invert the default: allowlist what is safe to delete, never denylist what is unsafe.
- A tool that deletes everything except what a rule recognises as valuable has an open-ended failure set. Every new kind of unpushed, uncommitted, or local-only content is lost until someone writes a rule for it. Reviewers will keep finding 'one more case' indefinitely, because the design guarantees there is always one more.
- Instead, delete an item only when you can positively prove it is recoverable. For example: its content exists verbatim on a remote, it matches a known disposable pattern, or it is a reproducible build artifact. Anything not proven safe is kept and reported.
- Before enabling deletion, run the tool in dry-run mode against real data. Measure what fraction of the would-be-deleted items contain content that exists nowhere else. A high fraction means the safety predicate is wrong, not that a few rules are missing.

2. Make sure some reviewer actually exercises the delete path of every destructive component.
- Track review coverage per component, not per pull request. An approval only covers code that a reviewer read and, ideally, executed.
- Incremental review rounds (reviewing only the diff since the last round) silently exclude any component that did not change between rounds. If round 1 found nothing on component A, later rounds will never look at A again, and the final approval can effectively be about a small change to component B.
- Treat a reviewer that states it could not execute anything as unable to sign off on deletion logic. Require at least one review pass that runs the tool against fixtures containing at-risk content: uncommitted changes, unpushed commits, untracked files, stashes, and local-only branches. Confirm that the tool keeps them.
- When a root-cause hypothesis seems to explain why reviews didn't converge, check it against the record. Look at which files each round's findings touched and which files changed between rounds. Don't assume one root cause explains everything.

3. Ship one destructive tool per change.
- Bundling two scripts that delete things into one pull request lets the noisier one absorb all of the review attention. Findings on one tool consume the review rounds, and the other is approved by association.
- Split destructive tools into separate changes, each with its own review, its own dry-run evidence, and its own explicit sign-off on the deletion predicate.

Checklist before merging a cleanup tool:
- Is the default action 'keep'?
- Is there dry-run output against real data showing nothing irrecoverable would be deleted?
- Did a reviewer with execution capability test the delete path on at-risk fixtures?
- Is this the only destructive component in the change?
