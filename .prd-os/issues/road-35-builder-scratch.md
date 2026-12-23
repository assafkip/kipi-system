---
id: road-35-builder-scratch
title: Each builder run has its own temp folder, which is gone when the run ends, and its output has a size limit
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/fleet-run.sh
  - q-system/.q-system/scripts/test/test-fleet-run-scratch.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-fleet-run-scratch.sh.json
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-fleet-run-scratch.sh
required_reviews: []
bypass_check: "bash q-system/.q-system/scripts/test/test-fleet-run-scratch.sh"
gate_lifecycle: regression
depends_on: [road-08a-tools-fork]
deliverables_count: 4
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-36 at=2026-12-23T07:07:34Z -->

# Each builder run has its own temp folder, which is gone when the run ends, and its output has a size limit

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: after 20 fleet builds in a row, 0 folders made by a build are left in the temp folder, and no output file of a build is over 50 MB. On 2026-12-22 builds had left 3.9 GB in `/private/tmp`, five full copies of one repository among them, and one search had written a file of 707 MB.

### What is there today

`fleet-run.sh` makes one temp file in the shared temp folder (line 305) and no folder for the run. It has no cleanup on exit. Its shell wrapper stops a command after 120 seconds and does not limit what it writes. A builder that copies the repository to try a test leaves the copy.

### What changes

- `build` makes one folder with `mktemp -d "${TMPDIR:-/tmp}/kipi-build.XXXXXX"` and exports it as `TMPDIR`, `TMP` and `TEMP` for the builder and all it starts. All three builders go through this door.
- One `trap` on EXIT, HUP, INT and TERM stops the processes that run started, then removes that one folder. The path is checked first: it must start with the temp folder and `kipi-build.`, and must not be a link. The exit code of the build is kept.
- A hard kill runs no trap. So the folder holds a file with the process id and its start time, and each `build` first removes `kipi-build.*` folders whose process is gone. A folder with no such file is left for the janitor of `road-31-stale-worktrees`.
- Linked worktrees made in that folder are taken off with `git worktree remove` before the folder goes, and one with a commit that is on no branch or remote is kept and named in the log.
- The shell wrapper caps the output of one command at 50 MB. At the cap it stops the command, keeps the first and the last 1 MB, and the builder sees `output stopped at 50 MB: narrow the command`. The exit code is 1. The number is one constant with that reason beside it.
- The folder is not a disk gate. It adds no stop on free space. The only disk stop is `FLOOR_GB`.

Cases in the new test, each with a fake builder: a normal end, a failed build, a build stopped by TERM, a build stopped by KILL and then a second build, a command that writes 60 MB, a folder path that is a link, two builds at once where neither removes the other's folder.

One mutant for each decision point, and each must turn a named case red: (1) no trap; (2) the exit code is lost; (3) a live build's folder is removed by another; (4) the cap is ignored; (5) a link is followed; (6) a tree with an unsaved commit is removed.

The first required check is a new test file. Commit it red before the code. This change deletes, so its first review is the deletion review, by hand until `road-33-deletes-read-first` lands.

RUN step (the deployed path, output kept): list `kipi-build.*` in the temp folder, `launchctl kickstart gui/501/com.kipi.dispatch`, and list again when the build has ended. The folder was there during the build and is gone after.

Linear ticket: ASK-7790. Size: medium.

The status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] Every build has its own temp folder, and all three builders use it
- [ ] The folder is removed on every kind of exit, and the next build removes what a hard kill left
- [ ] One command's output stops at 50 MB, and the builder is told why
- [ ] A folder of a live build and a tree with an unsaved commit are never removed
