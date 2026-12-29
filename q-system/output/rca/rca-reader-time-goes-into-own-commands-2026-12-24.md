# RCA: a reviewer spends its time limit on its own long commands and gives no verdict

**Date:** 2026-12-24
**Trigger:** four Opus reads of one day ended at 2400 s without a verdict (PR 1508 twice, 1718, 1720)
**Surface-fix commit:** PR 1721, a reader at its limit is asked once for its verdict
**Structural-fix commit:** this PR, `review-command-limit.py`

## What happened

A second reader has 40 minutes. In the four reads that were cut, 31, 22, 27 and 22 of them went into commands the reader had started: test files GitHub had already run, and one scan script of its own, called twice and cut at 10 minutes each time.

## Surface symptom

```
run_bounded: 2400s timeout expired; sending SIGTERM to pid ...
```

The review file is kept as `.no-verdict`, and the change waits for a new read of up to 40 minutes.

## Surface root cause

One command could take a quarter of the read. Nothing ended it before the CLI's own 10 minutes.

## Structural root cause

### Root cause #1

type: missing-gate

Kimi's commands have a limit of 180 s since ASK-7446, because we run them ourselves. Claude's commands run inside the CLI, and there the limit was a sentence in the prompt: do not run the whole suite. The two readers have the same job and only one had the limit in code.

### Root cause #2

type: implicit-contract

`BASH_MAX_TIMEOUT_MS` looks like the limit and is not one. Measured on Claude Code 2.1.358 with a command of 200 s and a limit of 130 s: at 130 s the CLI moved the command to the background and kept it running for up to 10 more minutes. The model then waited for it in a loop.

## Why the earlier fixes did not end it

- The prompt sentence of 2026-11-10 names the whole suite. A single slow test file or an own script is not the whole suite.
- ASK-7444 ends everything a review started, at the end of the review. That protects the Mac, not the verdict.
- PR 1721 gives the second reader GitHub's results and asks it for a verdict at the limit. That saves the verdict, not the 20 minutes.

## Is the whole fix already built?

Searched on origin/main 38f9409fd: `git grep -nE "COMMAND_SECONDS|BASH_MAX_TIMEOUT"` in the scripts. Only `bedrock_review.py` has a limit for one command. Open PRs by title: none.

## Verification

- Ran a count over the transcripts of 747 Claude reads since 2026-12-20 and got these numbers. Reads with a verdict: 35,154 commands, half under 1 s, 99 of 100 under 123 s. Past 180 s: 224 commands in 114 of 684 reads, 627 minutes over the limit. Reads without a verdict: 88 commands in 25 of 63, 305 minutes.
- So 180 s touches 6 of 1,000 commands of the reads that worked, and it is the limit Kimi has.
- Which process is a command was read from the live sessions of this Mac: `zsh`, in its own process group, below `claude`.

## The price

A test that needs more than 180 s cannot be run by the reader. On a slow Mac that also hits a test that takes one minute elsewhere. The prompt therefore says that an ended command is no finding: GitHub's result counts, or the reader names it as not run.

## Contributing factors

- The Mac runs several reviews and test runs at a time, so a test takes several times as long as on GitHub.

## Fixes shipped

- Surface fix: PR 1721.
- Structural fix: `review-command-limit.py` runs next to every review and ends a command after 180 s, for Claude, Codex and Kimi alike.

## Action items

- [ ] Merge this PR and read the first ended command in a real review log — owner: Sana lane ASK-7973 — type: gate
- [ ] Count in the first 10 reads after the deployment how often a reader ran a test GitHub had passed; more than one makes that rule code — owner: Sana lane ASK-7973 — type: process
- [ ] End a read whose PR got a new head, which cost 80 minutes on PR 1718 and 1720 — owner: Sana lane ASK-7973 — type: code

## Lessons

- When two tools do one job, a limit in the code of one and in the prompt of the other is one limit missing.
- Try a timeout setting once with a command that breaks it, before relying on its name.
