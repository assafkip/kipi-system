# RCA: PR 1687, the guard on the shared checkout, used its three review rounds

**Date:** 2026-12-24
**Ticket:** ASK-7719
**Trigger:** review cap reached with REQUEST CHANGES at f5e8cabba

## What happened

On 2026-12-23 at 9:41 PM PT and on 2026-12-24 at 7:07 AM PT, a `cd` into a folder that was gone failed, and the
`git switch` behind it ran in the shared checkout. PR 1687 teaches `merge-bypass-gate.py` to refuse that. It refuses
both real commands. Three review rounds each found new shell forms that it still lets through.

## Surface symptom

Two majors are open at f5e8cabba:

- `git --work-tree=<other> switch topic`, typed in the shared checkout, is allowed. Only `<other>` is looked at.
- `cd <gone> |` followed on the next line by `git commit` is allowed. The commit lands in the shared checkout.

## Surface root cause

- A folder named to git replaces the current folder in the check. Git still uses the `.git` of the current one.
- `|` is treated like `&&`. With `&&` a failed `cd` skips the next command. With `|` both sides run.

## Structural root cause

### Root cause #1: the guard proves safety by simulating bash

type: code-defect

`classify()` walks the command and keeps `cd`, `held` and `left` to decide whether bash would still run the git
command, and where. Whenever the walk says "skipped" or "somewhere else", the command is allowed. So each shell form
that the walk models wrongly is a hole. The findings of the rounds, sorted by that:

| Round | Finding | What the walk assumed |
|---|---|---|
| 1 | `git checkout master`, a branch from another remote | not a switch |
| 1 | `--git-dir`, `--work-tree`, `--config-env` | another folder, or no command |
| 1 | a second `cd` behind a failed `&&` | that `cd` ran |
| 1 | `bash -c` behind a failed `cd` | a fresh start |
| 2 | git dir and work tree both named | the last one counts |
| 2 | <code>cd x &#124;&#124; return</code> outside a function | the shell stops |
| 3 | only the work tree named | the current folder does not count |
| 3 | `cd x` piped into the next line | the next command is skipped |

`git add` in round 2 is the one finding of another kind: a missing word in a list.

### Root cause #2: the exemptions were not needed

type: process

`held` and `left` exist so that `cd <gone> && git commit` stays allowed. That command does nothing when the folder is
gone, so refusing it costs nothing and tells the caller about the missing folder. The two states were built to avoid a
refusal that hurts nobody, and they carry five of the eight findings.

## Verification

Observed at f5e8cabba:

- ran the exact command of 7:07 AM through `classify()`, got `deny`.
- ran the gate's own tests, got 82 passed.
- ran one break per decision, 28 in all, got 28 red.
- ran the reviewer's two probes of round 3, got `allow` where bash moved or changed the shared checkout. Not fixed.

## Contributing factors

- The tests listed forms that had been thought of. None compared the verdict with what bash really does.
- Each round fixed the form that was named, and round 2's repair added the pipe hole of round 3.

## Fixes shipped

- Surface fix: none after round 3. The cap was reached and no fourth round was started.
- Structural fix: not built. The design is below.

## Recurrence

- rca-ask7790-reaper-three-rounds-2026-12-22.md: action "Replace the hazard list with one proof" did not reach this
  tool. It was built in the worktree janitor only, and nothing asks for it when another guard is written.
- rca-ask7790-reaper-three-rounds-2026-12-22.md: action "Held by a remote counts GitHub only" is about remotes and has
  no part in this. The lint matched it by its words.

## Action items

The rule to build, in place of the walk:

1. The folders of a git command are the current one and every one named to it. One shared folder among them is enough
   to refuse a switch away from main.
2. A `cd` or `pushd` whose folder is not there refuses every later git command that changes a checkout, whatever joins
   them, unless an earlier part of the same command names that folder (`git worktree add X && cd X && git commit`).
   A git command that names its own folder with `-C` is judged by that folder.
3. `held` and `left` go away.

- [ ] Replace the walk's `held` and `left` states with rules 1 and 2 on this branch. Owner: the next Sana agent on PR 1687. Type: code
- [ ] Add a test that runs every listed form in bash on a throwaway repository and refuses an `allow` where the shared one changed. Owner: the next Sana agent on PR 1687. Type: test

## Lessons

- A guard that refuses by default may be crude. A guard that allows by simulating must be exact.
- Compare a shell guard with the shell, not with a list of forms.
