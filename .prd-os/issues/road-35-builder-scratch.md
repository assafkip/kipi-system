---
id: road-35-builder-scratch
title: Each builder run has its own temp folder, which is gone when the run ends, and its output has a size limit
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/fleet-run.sh
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/test/test-worker-build-route.sh
  - q-system/.q-system/scripts/test/test-fleet-run-scratch.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-fleet-run-scratch.sh.json
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-fleet-run-scratch.sh
  - bash q-system/.q-system/scripts/test/test-worker-build-route.sh
required_reviews: []
bypass_check: "bash q-system/.q-system/scripts/test/test-fleet-run-scratch.sh"
gate_lifecycle: regression
depends_on: [road-08a-tools-fork]
deliverables_count: 4
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-36 at=2026-12-23T07:17:16Z -->

# Each builder run has its own temp folder, which is gone when the run ends, and its output has a size limit

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: after 20 fleet builds in a row, with at least one by each kind of builder (OpenCode, Claude, Codex), 0 folders made by a build are left in the temp folder, and no output file of a build is over 50 MB. On 2026-12-22 builds had left 3.9 GB in `/private/tmp`, five full copies of one repository among them, and one search had written a file of 707 MB.

### What is there today

`fleet-run.sh` makes one temp file in the shared temp folder (line 305) and no folder for the run. It has no cleanup on exit. Its shell wrapper stops a command after 120 seconds and does not limit what it writes. A builder that copies the repository to try a test leaves the copy.

Only the OpenCode builds go through `fleet-run.sh build`. `linear-worker.sh` starts Claude itself (line 4584, `$FLEET_CLAUDE -p`) and Codex itself (lines 4649 and 4975, `$CODEX_CMD`). A fix in `fleet-run.sh build` alone leaves those two as they are.

### What changes

- `fleet-run.sh` gets one new verb, `scratch -- <command> [args]`. It makes one folder with `mktemp -d "${TMPDIR:-/tmp}/kipi-build.XXXXXX"`, exports it as `TMPDIR`, `TMP`, `TEMP` and `CLAUDE_CODE_TMPDIR`, runs the command in the same process group, and returns its exit code. Input and output pass through. With no command it exits 2. If the folder cannot be made, it says so and exits 75, which the worker already reads as a hold. `build` runs its own OpenCode command through the same function.
- `linear-worker.sh` puts `fleet-run.sh scratch --` before the Claude and the Codex command at all three places, inside its `run_bounded`, so its time limit still reaches the builder. Nothing else in those lines changes.
- A test reads `linear-worker.sh` and finds every line that starts a builder (`$FLEET_CLAUDE -p`, `$CODEX_CMD`, `fleet-run.sh build`). Each one goes through `scratch` or `build`, so a new launch line without it fails CI.
- One `trap` on EXIT, HUP, INT and TERM stops the processes that run started, found by parent and never by process group (the worker is in that group), then removes that one folder. The path is checked first: it must start with the temp folder and `kipi-build.`, and must not be a link. The exit code of the build is kept.
- A hard kill runs no trap. So the folder holds a file with the process id and its start time, and each run first removes `kipi-build.*` folders whose process is gone. A folder with no such file is left for the janitor of `road-31-stale-worktrees`.
- Linked worktrees made in that folder are taken off with `git worktree remove` before the folder goes, and one with a commit that is on no branch or remote is kept and named in the log.
- The output limit holds for all three. For OpenCode it is in the shell wrapper it uses today. Claude and Codex write a command's output to a file in the run's folder or to the run's own output, so `scratch` looks at both every 5 seconds and applies the same limit to one output file and to the run's output stream. The lane first runs one command that writes 60 MB under each builder and writes down where the bytes went. A builder that writes them somewhere else gets that place added to the check.
- The shell wrapper caps the output of one command at 50 MB. At the cap it stops the command, keeps the first and the last 1 MB, and the builder sees `output stopped at 50 MB: narrow the command`. The exit code is 1. The number is one constant with that reason beside it.
- The folder is not a disk gate. It adds no stop on free space. The only disk stop is `FLOOR_GB`.

Cases in the new test, each with a fake builder, and each through `build` and through `scratch`: a normal end, a failed build, a build stopped by TERM, a build stopped by KILL and then a second build, a command that writes 60 MB, a folder path that is a link, two builds at once where neither removes the other's folder.

One mutant for each decision point, and each must turn a named case red: (1) no trap; (2) the exit code is lost; (3) a live build's folder is removed by another; (4) the cap is ignored; (5) a link is followed; (6) a tree with an unsaved commit is removed; (7) the Claude launch line has no `scratch`; (8) the Codex launch line has none; (9) the worker's time limit no longer reaches the builder.

The first required check is a new test file. Commit it red before the code. This change deletes, so its first review is the deletion review, by hand until `road-33-deletes-read-first` lands.

RUN step (the deployed path, output kept): list `kipi-build.*` in the temp folder, `launchctl kickstart gui/501/com.kipi.dispatch`, and list again when the build has ended. The folder was there during the build and is gone after.

Linear ticket: ASK-7790. Size: medium.

The status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] Every build has its own temp folder, at every line in linear-worker.sh that starts a builder: OpenCode, Claude and Codex
- [ ] The folder is removed on every kind of exit, and the next build removes what a hard kill left
- [ ] One command's output stops at 50 MB, and the builder is told why
- [ ] A folder of a live build and a tree with an unsaved commit are never removed
