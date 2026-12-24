---
id: road-35-builder-scratch
title: Each builder and reviewer run has its own temp folder, which is gone when the run ends, and its output has a size limit
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/fleet-run.sh
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/env-failure-lib.sh
  - q-system/.q-system/scripts/test/test-worker-build-route.sh
  - q-system/.q-system/scripts/test/test-worker-env-halt.sh
  - q-system/.q-system/scripts/test/test-fleet-run-scratch.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-fleet-run-scratch.sh.json
  - q-system/.q-system/scripts/pr-review-agent.sh
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-fleet-run-scratch.sh
  - bash q-system/.q-system/scripts/test/test-worker-build-route.sh
  - bash q-system/.q-system/scripts/test/test-worker-env-halt.sh
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-35-builder-scratch.md
required_reviews: []
bypass_check: "bash q-system/.q-system/scripts/test/test-fleet-run-scratch.sh"
gate_lifecycle: regression
depends_on: [road-08a-tools-fork, road-40c-every-project]
deliverables_count: 6
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-36 at=2026-12-24T08:30:39Z -->

# Each builder and reviewer run has its own temp folder, which is gone when the run ends, and its output has a size limit

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: after 20 fleet builds in a row, with at least one by each kind of builder (OpenCode, Claude, Codex), 0 folders made by a build are left in the temp folder, and no output file of a build is over 50 MB. On 2026-12-22 builds had left 3.9 GB in `/private/tmp`, five full copies of one repository among them, and one search had written a file of 707 MB.

### What is there today

`fleet-run.sh` makes one temp file in the shared temp folder (line 305) and no folder for the run. It has no cleanup on exit. Its shell wrapper stops a command after 120 seconds and does not limit what it writes. A builder that copies the repository to try a test leaves the copy.

`linear-worker.sh` starts a builder at six lines, read on main at 4ab0acdc5:

| Line | Builder | How it starts |
|---|---|---|
| 4584 | Claude | `$FLEET_CLAUDE -p`, not through `fleet-run.sh` |
| 4601, 4617 | OpenCode | `fleet-run.sh build` |
| 4649, 4975 | Codex | `$CODEX_CMD`, which is `fleet-run.sh codex-exec` and then a plain `exec` |
| 4996 | Claude, standing in for Codex | `$SECOND_RUNNER_FALLBACK`, not through `fleet-run.sh` |

### What changes

- `fleet-run.sh` gets one function, `in_scratch <command> [args]`, and one new verb that calls it, `scratch -- <command> [args]`. It makes one folder with `mktemp -d "${TMPDIR:-/tmp}/kipi-build.XXXXXX"`, exports it as `TMPDIR`, `TMP` and `TEMP`, starts the command as a child in the same process group, waits for it, and returns its exit code. With no command the verb exits 2.
- `build` and `codex-exec` call the same function. `codex-exec` stops using `exec`, because a trap does not survive it.
- `linear-worker.sh` puts `bash '$SCRIPT_DIR/fleet-run.sh' scratch --` before the command at 4584 and 4996, after the variables and inside `run_bounded`. `$FLEET_CLAUDE` can be more than one word (`bash <file>`, `env -u ...`), so it stays unquoted, as it is now. The other four lines do not change.
- When the folder cannot be made, no builder starts. The whole output is one line, `builder scratch folder could not be made`, on stdout, and the exit is 75. The error of `mktemp` goes to `fleet-run.log` and not to stderr, because the worker captures both.
- The worker does not look at the 75 at these lines. It reads the text, with `is_environmental` for Claude and OpenCode and `codex_env_reason` for Codex. Both use `ENV_MARKERS` in `env-failure-lib.sh`, and both need every line of the output to be a marker. So that exact line is added to `ENV_MARKERS`. The ticket is then held and not charged, and the one page for a machine fault goes out as it does today. Two cases in `test-worker-env-halt.sh`: the line alone is a machine fault in both functions, and the same words inside a longer report are not.
- A test reads `linear-worker.sh` and finds every line that calls `run_bounded` with a builder. Each one goes through `scratch`, `build` or `codex-exec`, so a new launch line without it fails CI. It must find the six lines above.
- One `trap` on EXIT, HUP, INT and TERM stops the processes that run started, found by parent and never by process group (the `tee` of the worker's log is in that group), then removes that one folder. The worker's time limit sends TERM to the group and KILL 5 seconds later (`run_bounded`), so a large folder may be left half removed. The next run takes the rest. The path is checked first: it must start with the temp folder and `kipi-build.`, and must not be a link. The exit code of the build is kept.
- A hard kill runs no trap. So the folder holds a file with the process id and its start time, and each run first removes `kipi-build.*` folders whose process is gone. A folder with no such file is left for the janitor of `road-31-stale-worktrees`.
- Linked worktrees made in that folder are taken off with `git worktree remove` before the folder goes, and one with a commit that is on no branch or remote is kept and named in the log.
- The output limit has two parts. For OpenCode it is in the shell wrapper it uses today. For Claude and Codex the place where a command's output goes is not known yet, so the lane measures it first: one command that writes 60 MB under each, with the file and its size written in the spec. Then `in_scratch` looks at that place and at its own folder every 5 seconds, and stops the command that writes an output file over the limit. If a place cannot be watched, the spec says so and the ticket stays open.
- The shell wrapper caps the output of one command at 50 MB. At the cap it stops the command, keeps the first and the last 1 MB, and the builder sees `output stopped at 50 MB: narrow the command`. The exit code is 1. The number is one constant with that reason beside it.
- The folder is not a disk gate. It adds no stop on free space. The only disk stop is `FLOOR_GB`.

Cases in the new test, each with a fake builder, and each through `build` and through `scratch`: a normal end, a failed build, a build stopped by TERM, a build stopped by KILL and then a second build, a command that writes 60 MB, a folder path that is a link, two builds at once where neither removes the other's folder.

One mutant for each decision point, and each must turn a named case red: (1) no trap; (2) the exit code is lost; (3) a live build's folder is removed by another; (4) the cap is ignored; (5) a link is followed; (6) a tree with an unsaved commit is removed; (7) line 4584 or 4996 has no `scratch`; (8) `codex-exec` skips the function; (9) the worker's time limit no longer reaches the builder; (10) a failed `mktemp` prints a second line, so the ticket is charged; (11) the new marker inside a longer report counts as a machine fault.

The first required check is a new test file. Commit it red before the code. This change deletes, so its first review is the deletion review, by hand until `road-33-deletes-read-first` lands.

RUN step (the deployed path, output kept): list `kipi-build.*` in the temp folder, `launchctl kickstart gui/501/com.kipi.dispatch`, and list again when the build has ended. The folder was there during the build and is gone after.

### Reviewers, and what a test leaves

A reviewer runs tests and writes small programs to prove a finding. `pr-review-agent.sh` removes its own two folders. What the model makes in the shared temp folder stays.

- Every line in `pr-review-agent.sh` that starts a seat with tools goes through `scratch`, the same function. The test that finds the builder lines reads this file too.
- Both prompts, builder and reviewer, get the same two sentences: a test or a proof makes its own folder and removes it on every exit, also when it fails; it uses the smallest input that shows the fault, and no copy of a repository or a log.
- A file that a run keeps, for a finding or for a spec, obeys the 50 MB limit above. There is no second number.
- The end of each run logs how many folders and bytes it removed. That is how a builder or a reviewer that ignores the two sentences is seen.

Cases: a reviewer that leaves a folder, one that is stopped by TERM, and a proof script that fails half way. Mutants: (12) a reviewer line has no `scratch`; (13) the log says 0 when a folder was removed.

Linear ticket: ASK-7790. Size: medium.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] Every build has its own temp folder, at every line in linear-worker.sh that starts a builder: OpenCode, Claude and Codex
- [ ] The folder is removed on every kind of exit, and the next build removes what a hard kill left
- [ ] One command's output stops at 50 MB, and the builder is told why
- [ ] A folder of a live build and a tree with an unsaved commit are never removed
- [ ] Every reviewer seat with tools runs in a temp folder of its own, which is removed on every exit
- [ ] Builders and reviewers are told to clean up and to use small inputs, and each run logs what had to be removed
