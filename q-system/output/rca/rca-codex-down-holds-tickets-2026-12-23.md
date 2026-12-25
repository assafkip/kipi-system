# RCA: tickets are held for a day because Codex is down, against a rule that says never

**Date:** 2026-12-23
**Trigger:** founder, typed, 2026-12-23 4:00 PM PT: "if codex is down, you switch to opus. that is already in canon". Three critical tickets were being skipped.
**Surface-fix commit:** pending (ASK-3817)
**Structural-fix commit:** pending (ASK-3817)

Problem-class: C04
Whole fix: one chain row for the second runner in model-routing.json (Codex primary, Codex secondary, Claude seat), walked by one function, second_seat_run in linear-worker.sh, that both Codex launches of the worker call; the hold, its claim and its per-ticket flag are deleted, so "held while the second runner" stops printing in linear-worker.log.

## What happened

The worker skipped ASK-7200, ASK-6833 and ASK-6825 on every pass on 2026-12-23. Expected: Codex down means the next runner takes the ticket in the same pass (RULE-2026-11-06-C). Actual: one failed Codex call at 11:09 AM PT held every ticket that carried the outage note, for up to 24 hours.

## Surface symptom

`~/.config/kipi/linear-worker.log`, 2026-12-23T23:47:47Z:

```
skip ASK-6833: held while the second runner (Codex) is unavailable. No Sana run is spent on it until Codex answers or the outage claim is older than a day.
```

Unique hold lines in that log: 43 before the 2026-12-19 route, 959 after it, on 32 tickets.

## Surface root cause

`linear-worker.sh` read two flags before every pick: `codex_outage_noted` on the ticket and the machine-wide claim `~/.config/kipi/codex-outage`. Both live meant skip. Only a second-runner run could release the claim, and a held ticket never gets one, so the claim ended by age alone (24 hours).

## Structural root cause

### Root cause #1: the hold predates the rule, and the rule was never wired
type: process

The hold is commit d09454725 (2026-09-23, PR #421 round 9). The rule is dated 2026-11-06 and names "the worker's second runner" as a call site. Its "Held by" line reads "not yet wired. Ticket: ASK-3817. Expires: 2026-12-06". ASK-3817 went to the icebox and was canceled. The expiry date passed and no script read it.

### Root cause #2: a stand-in's real answer was filed as a Codex outage
type: code-defect

PR #425 added this on purpose: a stand-in that did not finish the work set the outage reason, "never parked, held for Codex". Measured since 2026-12-19: 54 stand-in runs, 21 continued the work, 33 answered with a reason of their own, and all 33 were filed as an outage. Cases where every runner refused: 0. So every hold in this period came from a runner that answered. The reasons were real ones, for example "this ticket needs a kipi-system checkout and I was given a chief one".

### Root cause #3: the worker's Codex call knows one login
type: implicit-contract

`fleet-run.sh review` takes `codex:primary` and `codex:secondary`. `fleet-run.sh codex-exec`, the worker's verb, took no login and used the default home. Measured 2026-12-23 about 4:35 PM PT with a one-word prompt: the primary login answers "Your workspace is out of credits", the secondary login answers "ok". Codex was available and the worker could not reach it.

### Root cause #4: the stand-in was the runner that had already stopped
type: code-defect

ASK-7393 (2026-12-19) routed the second runner's stand-in to Ergo, which is also the main build seat. The ticket went back to the same model that had refused it. The log and the Linear note still said "the Opus stand-in".

### Root cause #5: a second Codex call site had no fallback at all
type: missing-test

The cap ladder's rung 2 runs the ticket on Codex as the main run. With Codex down it charged the ticket. Measured: 52 of 88 rung-2 runs were charged as failed attempts on a Codex credit or usage-limit line. No test covered it.

### Root cause #6: a test pinned the hold
type: missing-test

`test-worker-env-halt-bounds.sh` asserted "Codex down, the Opus stand-in refuses too: held for Codex, never parked" and "5 ticks of one Codex outage: 1 paid Sana run". Any change toward the rule turned that suite red, and no test asserted the rule.

## Verification

Census script over the whole log, one count per unique line. Ran it, got: held 43 and 959, stand-in answered but filed as outage 33 since 2026-12-19, every runner refused 0.

Login probe. Ran `CODEX_HOME=<home> codex exec "Reply with the single word ok"` on both homes, got the credit error on the primary and "ok" on the secondary.

Is the whole fix already built? Searched origin/main for `codex:secondary`: it matches in `model-routing.json`, `fleet-run.sh`, `model_route.py` and the reviewer, and not in `linear-worker.sh`. Control term `codex-exec` matches in `linear-worker.sh`. So the reviewer half of the rule is built and the worker half is not.

The class symptom has a second half, `gave no usable review`. That line is the review chain moving on to its next runner, so it prints whenever a login is out and nothing is held by it. It will not reach 0 with this fix. The number that proves this fix is the count of `held while the second runner` lines after the merge.

Every place that waits on one model or account, kipi-system and consulting:

| Place | Codex or one account down means | Breaks the rule |
|---|---|---|
| worker, second runner | hold up to 24 h | yes, fixed here |
| worker, cap-ladder rung 2 | attempt charged to the ticket | yes, fixed here |
| `wip_move_why`, open PR of a held ticket | PR passed over as `codex` | yes, deleted here |
| worker, main build | Ergo, Kimi, then the Claude seat | no |
| `pr-review-agent.sh` | Codex, Codex, Kimi, then the Claude seat, stamped | no |
| `claude-failover.sh` | the other Claude login | no |
| consulting, own code | no match for a wait on a model outage | no |

## Contributing factors

- The rule's "Held by" line can say "not yet wired" with an expiry date, and no script acts on the date.
- The hold's log line blamed Codex, so 959 lines read as a machine fault.
- The stand-in label in the note was the word "Opus" typed by hand, not the runner that ran.

## Fixes shipped

- Surface fix: the hold, its claim, its flag and the matching PR hold are deleted (ASK-3817).
- Structural fix: one chain row, one walker, both call sites. A runner that answers is recorded as itself. Only all runners down leaves a ticket unworked: one log line, no attempt, and the other tickets go first for an hour (ASK-3817).

## Recurrence

<!-- rca-recurrence-skip -->
Of the three earlier RCAs the class packet lists, rca-chief-account-conflicts-2026-12-20 is the same class: it inventoried every login choice inside the chief repo and did not read kipi-system. The other two (rca-ask6798, rca-queue-does-not-drain) mention Codex or a dead seat in passing and have a different cause.

## Action items

- [ ] Second runner and rung 2 walk the route chain, hold deleted; owner: Sana, ASK-3817; type: code
- [ ] The scenario suite asserts the rule in place of the hold, one case per decision; owner: Sana, ASK-3817; type: test
- [ ] RULE-2026-11-06-C "Held by" names the code and the suite; owner: Sana, ASK-3817; type: doc

## Lessons

- A fallback runner's answer is an answer. Record who gave it, never the runner it replaced.
- A hold that only the held work can release ends by age and nothing else.
- When a rule names its call sites, a test has to walk that list.
