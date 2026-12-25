---
id: cleanup-gates-should-check-facts-not-lists-of-known-names
kind: pattern
title: Cleanup gates should check facts, not lists of known names
date: 2026-12-25
prose_accepted: 2026-12-25 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Context: an automated cleanup job (a janitor) deletes leftover temporary directories. To stay safe, it keeps anything it cannot positively identify as disposable.

Failure mode: the gate that decides what to delete was an allowlist of the directory layouts that existed when the rule was written. Every new layout misses the list. Because the safe default is to keep, each miss turns into a directory that is never removed. Disk use climbs slowly, and nothing reports an error.

Lessons:

1. Prefer intrinsic evidence over enumerated names. If an artifact already carries data that tells you who or what made it, read that data. Examples are authorship or committer metadata, a marker file, or an origin tag. A list of known shapes is a snapshot, and it goes stale as soon as someone adds a new test or fixture. A fact check covers future cases without edits.

2. Fix the producer, not only the sweeper. A last-resort cleanup job should rarely have work to do. If tests create scratch directories (for example with mktemp -d), they should remove them themselves using a trap or teardown that runs on success and on failure. When producers leak, resource usage ends up depending on the sweeper's rules, and every gap in those rules becomes a leak. Look at review history to find when leaking producers were introduced, and add a check (lint, CI assertion, or post-test scan for leftovers) so new ones get caught.

3. When no intrinsic evidence exists, use a deliberate allowlist and treat it as a contract. Some artifacts carry no provenance metadata at all. For these, an explicit allowlist is the right design, not a stopgap. Make it strict:
   - Match exact required shapes: the set of required files and subdirectories for each known fixture type, plus trivially safe cases such as an empty directory.
   - Default to keep for anything that does not match.
   - Require that any new artifact type get a named, documented shape before it can be deleted automatically.
   - Write down why this list exists, so nobody later mistakes it for the stale-snapshot anti-pattern and loosens it.

4. Watch out for silently safe defaults. Keep-on-unknown avoids data loss but hides gate failures. Add visibility, such as counting and logging items kept because they were unrecognized, or alerting when that count grows, so allowlist misses show up before they become a disk problem.

Checklist for any cleanup or retention gate:
- Can the artifact tell me where it came from? If yes, read that instead of matching names.
- Do the producers clean up after themselves, including on failure?
- Where provenance is missing, is the allowlist exact, documented, and intentionally strict?
- Are unrecognized-and-kept items measured and reported?
