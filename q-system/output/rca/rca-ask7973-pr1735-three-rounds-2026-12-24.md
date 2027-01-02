# RCA: the limit on a reader's own commands was refused three times

**Date:** 2026-12-24
**Trigger:** PR 1735, three refusals, each with one major on the same line of `review-command-limit.py`
**Surface-fix commit:** the commit after this file's first version: the limit runs only when KIPI_REVIEW_LEAN is not 0
**Structural-fix commit:** none yet

## What happened

`review-command-limit.py` ends a reviewer's command after 180 seconds. To do that it must tell a command from the other processes below the reader. Three versions of that one rule were read, and each was refused.

| Round | Rule | What the reader found |
|---|---|---|
| 1 | a shell that leads its process group | `bash -c "sleep 300"` turns into `sleep`, so a lone command is missed |
| 2 | a shell, or any leader that began a minute after the reader | a lone command in the first minute is missed |
| 3 | every leader, except the CLI's own helper and the reader | with `KIPI_REVIEW_LEAN=0` a plugin's server is ended after 180 seconds |

## Surface symptom

```
major|The all-group-leader selector also kills long-lived sh/node plugin or MCP helpers in supported non-lean reviews after 180 seconds
```

## Surface root cause

The third rule holds for the default mode only, where a review starts no plugin and no MCP server. The mode with them is still supported, and the limit runs there too.

## Structural root cause

### Root cause #1

type: implicit-contract

The process table does not say which process is a command. Each version guessed it from something near it: the name, then the start time, then the group. A guess is right for the readers that were looked at, and the reviewer looks for the one that was not.

### Root cause #2

type: missing-gate

The two modes of a review were not on the list of cases when the rule was written. The first two rounds repaired the case the reader named, not the list. The list is: Claude, Codex and Kimi, each with a lone and a compound command, early and late, with plugins and without.

## Why the earlier fixes did not end it

- Round 1 to 2 added a time window for the lone command. The window left its own first minute open.
- Round 2 to 3 removed names and times after a look at live readers. All of those ran in the default mode.

## Is the whole fix already built?

No. `COMMAND_SECONDS` in `bedrock_review.py` holds Kimi's commands, because that script starts them itself and needs no guess.

## The fix that is left

In the default mode the third rule has no known miss. So the limit runs only there:

- In `run_bounded` of `pr-review-agent.sh`, start `review-command-limit.py` only when `KIPI_REVIEW_LEAN` is not `0`. With plugins loaded, a review keeps today's behaviour: the CLI's own limit and the 2400 seconds of the whole read.
- In `test-review-late-verdict.sh`, one case more: with `KIPI_REVIEW_LEAN=0` the long command is not ended.
- One break more: the condition is taken out, and that case turns red.

A read by the same reviewer should be asked with the table of cases above in the PR text.

## Verification

- Ran `python3 -m pytest -q q-system/.q-system/tests/test_review_command_limit.py` on the third version and got 7 passed.
- Looked at live reviews on 2026-12-24, six looks in one minute, and got no group leader below a Claude or Kimi reader that was not a command.
- Not run on the third version: `issue_runner.py verify` and its four breaks. They were stopped when the refusal came.

## Contributing factors

- The first version came from a handoff with its test never run, and was put up for a read after its own tests passed, without a list of cases.

## Fixes shipped

None. The third version is on the branch, refused, and not on main.

## Action items

- [ ] Build "The fix that is left", then verify and ask for the read past the cap through cap-ladder.py — owner: a fresh agent named by the lead, ticket ASK-7973 — type: code
- [ ] Put the table of cases into the PR text before that read — owner: the same agent — type: process

## Lessons

- A rule that sorts processes, files or lines needs its list of cases before the first read, with every mode the script supports.
- When a second finding hits the same line, write the list of cases first and the repair after it.
