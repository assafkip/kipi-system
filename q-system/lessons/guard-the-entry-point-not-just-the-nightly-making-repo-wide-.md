---
id: guard-the-entry-point-not-just-the-nightly-making-repo-wide-
kind: methodology
title: Guard the Entry Point, Not Just the Nightly: Making Repo-Wide Hygiene Checks Stick
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a scheduled repo-wide check (for example, a sweep that forbids a certain string, reference, or pattern) goes red again within a day of every cleanup.

How to diagnose and fix it:

1. Move the check to where violations enter. If a rule is enforced only by a scheduled job on the main branch, every violation merges green and is reported hours later, on a commit nobody is working on. Add a diff-scoped mode that checks only the files a change touches, and run it on every pull request. If your CI policy forbids full-tree gates on pull requests, the diff mode is what makes the check allowed there. Keep the full-tree run on a schedule as a backstop.

2. Treat a recurring cleanup as a process failure, not a data failure. When violations come from many independent changes, cleaning the files again buys about one cycle. Close the entry point first, or as part of the same change. Then clean the backlog once.

3. Make sure earlier failures cannot hide later checks. In a sequential pipeline, a failing step skips every step after it. A long-red upstream step can then mask a downstream check for weeks. Do one of the following:
   - run independent checks as separate jobs, or
   - mark them to run even when earlier steps fail.
   Then confirm each check actually executed, not just that the pipeline as a whole failed.

4. Scan exactly the set you intend, in the state CI leaves it. When a sweep walks the working tree after other steps have run, it can pick up generated artifacts that are absent in a clean checkout. Examples are compiled bytecode, caches, and build outputs. Build tools can also produce content that the sources do not literally contain. For instance, a string written in parts in source can be joined in the compiled output. Two practices help:
   - Limit the sweep to version-controlled files, or explicitly exclude generated and ignored paths.
   - Reproduce failures in the same environment and step order as the pipeline. A manual check over tracked files only will not see what CI sees.

5. Verify the fix on the real scheduled run, not just on the pull request. The first full post-merge run is what exposes ordering and environment interactions like the one above.

Checklist for any 'forbidden pattern' gate:
- Diff-mode check runs on pull requests.
- Full-tree check runs on a schedule as a backstop.
- The check runs isolated from unrelated failing steps.
- The scan scope is defined as tracked files or has explicit excludes.
- The fix is confirmed by the first post-merge scheduled run.
