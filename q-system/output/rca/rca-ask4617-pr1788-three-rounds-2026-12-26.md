# RCA: the drafter told the model to narrow a ticket, then refused every narrowed answer

**Date:** 2026-12-26
**Trigger:** second seat (claude-opus-5) on PR 1788 at 4f218df3, after the first seat had approved it
**Surface-fix commit:** 201898509
**Structural-fix commit:** 201898509

## What happened

PR 1788 added a check on the drafter's answer: a ticket that was too big for one PR must come back with part lines. The redraft prompt in the same file still said that narrowing without parts is correct. A model that followed the prompt was refused three times, nothing was written, and the ticket got an end note that blamed the worker, which had seen none of the three drafts. The same review found that an unreadable file list of a merged PR was read as "no code merged", which reopened a finished ticket.

## Surface symptom

The reviewer ran the real `main()` with an obedient model: 3 model calls, 4 Linear writes, `narrowed DoR ever stored: False`, and the note `got no version that the autonomous worker could run`.

## Surface root cause

`linear-dor-drafter.py:334` (prompt) and `parts_problem` at `:1033` (guard) each held their own rule for when parts are required. `linear-not-done-reopen.py:251` used `not files`, which is true for `None` (unknown) and for `[]` (known, empty).

## Structural root cause

### Root cause #1: no test joined a prompt to the guard that judges its answer

type: missing-test

Every drafter test replaces the model with a fixed answer. The prompt text that the drafter built was never read by a test of the guard. My command line proof did the same: its stand-in model ignored its prompt, so three refusals looked like the wanted end.

### Root cause #2: the order named the guard and not the prompt

type: process

Order point 6 asked for a check on the answer. Neither the order nor the build brief said that a new refusal must be stated in the prompt that asks for the answer.

### Root cause #3: a green test pinned the wrong sentence

type: implicit-contract

`CLASHES` in `test_small_change_rule.py` holds "narrowing the outcome is correct" beside "Without parts,". It was written before the guard existed, and it made the sentence look checked.

### Root cause #4: the same-fault search covered code only

type: process

Rounds 1 and 2 searched for readers of part lines by regex and by label. A prompt sentence is neither, so no search could hit it. The end note was edited in round 1 without asking whether its sentence was true in this run.

### Root cause #5: the order itself asked for the unknown case to act

type: process

Order point 4 says that a PR "whose files cannot be read, brings the ticket back". Two older readers of the same value (`plan_merge_close`, `done_refusal`) do the opposite on purpose. The effect of a GitHub outage was seen in the build and accepted, not compared with those two.

## Verification

Written before the repair, filled in after it. Ran `obedient.py` (the real drafter command line, a model that does what its prompt says):

```
4f218df3, too big:        3 drafts refused, run 4 marked terminal
d25436fa, too big:        run 1 written with Part 1 and Part 2
d25436fa, judgment call:  run 1 written, narrowed
d25436fa, model ignores its prompt: terminal, "Never written: 3 of the 3 drafts, refused by the drafter"
```

`issue_runner.py verify` exit 0, every deliberate break caught, repeats 5 of 5. Not observed: a draft of a real model.

## Contributing factors

- The first seat approved the same head, so an approval did not show that the pair had been compared.
- The marker on the ticket held only a count. Why a draft was not written was lost, so the end note could not say it.

## Fixes shipped

- Surface fix: the redraft prompt no longer offers to narrow a ticket cut as too big; None is no action (201898509)
- Structural fix: `parts_route` decides for both prompts and the guard; the test runs `main()` and reads the prompt it sends (201898509)

## Action items

- [x] One function decides whether parts are required; the prompt and the guard both call it. owner: sana. type: code
- [x] A test takes the prompt that `main()` sends and proves that it states the guard's rule, in both cases. owner: sana. type: test
- [x] The ticket keeps how many drafts the drafter refused itself, and the end note says it. owner: sana. type: code
- [x] An unreadable file list means no action this run, for every reader. owner: sana. type: code
- [ ] A build brief that adds a check on a model's answer names the prompt that asks for it. owner: coordinator of the ASK-4617 lanes. type: process

## Lessons

- A new refusal of a model's answer is a change of the prompt too.
- A stand-in model that ignores its prompt proves the loop, not the pair.
- `None` and an empty list are two answers. `not files` joins them.
