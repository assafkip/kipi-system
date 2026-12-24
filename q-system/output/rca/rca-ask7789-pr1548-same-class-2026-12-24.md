# RCA: the alert rule grants a ticket and another judge takes it away

**Date:** 2026-12-24
**Trigger:** the review of PR 1548 refused it at 6:21 AM Pacific, the third time for one class of fault.
**Surface-fix commit:** the commit that adds this file
**Structural-fix commit:** the same commit

## What happened

The founder ruled that an alert opens no ticket. PR 1548 builds that as one function,
`ticket_decision()`. A few kinds still need a ticket because something depends on it. Three
times, one of those tickets was refused, canceled or put on a shared ticket. Each repair fixed
the kind that the review had named.

## Surface symptom

Real rule and real door, queue over its line, commit 76b8ebb24:

```
digested into ASK-101 (queue over the line: 574 open non-held, line 150): [consulting] kipi-web/node_modules is absent ...
digest write failed (alert, only logged (RULE-2026-12-23-ALERTLOG) ...); NOT filed, queued for retry
held 60 days: triage could not write it as work, and its nightly re-tests changed nothing   (a SECURITY ticket)
```

The new reproducer had 27 failures. Ten were alerts that lost their own ticket at the door.
Sixteen were must-file tickets that the hourly cleanup would cancel for their age. One was a
sample line of the test that did not match the registry; the line was corrected.

## Surface root cause

`alert-to-linear.py` asked the rule first. It then asked three older judges: a precision floor,
a repeat counter and a day budget with a queue line. All three send a line to a digest ticket.
The digest is an alert ticket itself, so the door refuses to open it and the cleanup cancels it.
`useless_tickets.py` had a second reason to cancel: seven days under the label `triage:held`.

## Structural root cause

### Root cause #1

type: implicit-contract

The older judges were built when every alert filed. Their job was to hold back a flood. The rule
changed the default to "no ticket", and nothing asked what was left for them to hold back. The
answer is: only the lines that the rule grants. A limiter behind a strict rule can only harm.

### Root cause #2

type: missing-test

The suites that knew the budget held the rule open with a stand-in (`every_alert_files`). The
suite that knew the rule never had a full queue. Each half was green, and no test ran both.

### Root cause #3

type: process

Each repair started from the kind in the finding. No repair listed every place that decides, or
every kind that must file. So the next place and the next kind were found by the next review.

## Every place that decides over a ticket

Opening, in the alert door (`alert-to-linear.py`):

- `is_noise()`: fixed noise words. A security line overrides them. Stays, runs before the rule.
- `no_consumer()`: asks `consumer_verdict()`, which holds the machine-condition routes and then
  the rule. Stays, it is the rule's own entry.
- The precision floor, the repeat counter, the day budget with the queue line. Ran after the
  rule. Deleted.
- `sustained_defers()`: one fixed fingerprint, a converge stall. The rule logs that line, so it
  can touch no must-file line. Stays.
- The fingerprint lock and the dedupe: a repeat is counted on the open ticket. Stays.

Opening, at the other doors:

- `exec_ticket_gate.ensure()` for every script door and the hand door: asks the rule.
- `fleet-health-daily.py` `_with_days()`: counts the days, then asks the rule.
- Chief's `ticket_rule.py`: asks the rule, then Chief's own cap of 25 a day. Work, security, data
  loss and a red main pass that cap. Only `health:mac-down` could meet it, and the cloud check
  that files it starts with an empty count. Not changed here.

Keeping or canceling:

- `useless_tickets.py` `cleanup_plan()`: asks the rule. Its seven-day limit on a hold was a
  second answer. On 2026-12-24 the only held ticket that the rule keeps was a security alert, so
  the limit had only must-file tickets left to cancel. Deleted. It also went against the
  founder's ruling of 2026-11-08, quoted in `linear-alert-triage.py`, that time alone is no event.
- `linear-alert-triage.py`: closes on evidence, such as an ended subject or a newer duplicate. Stays.
- `fleet-health-daily.py` closers and `alert-to-linear.py --recovered`: close when the check runs
  clean. Stays. This line was wrong for `close_quiet()`, see "The fifth finding" below.

## Who depends on each must-file ticket

- Security, data loss, a queued alert that spent its retries: Sana's queue. No other script acts on them.
- A red main and a red nightly run: the builder that repairs main. The fleet health job updates the ticket in place.
- A red reviewed workflow from `review-outcome-loop`: the builder that reads the failed step.
- Cap-ladder's broken shared check: `cap-ladder.py` holds the other tickets on it until it closes.
- A pull request from outside: its only owner, because no script may act on it. `pr-owner.py` records the number and never asks again.
- A file that a run checkout kept back: a person's lines wait there until a builder puts them in a
  pull request. `checkout-follow.py` waits a day before it asks, repeats every 20 hours and closes
  the ticket itself. Its other states also repeat, so they reach the three-day ticket.
- A finding that an agent wrote: the finding itself. The door is its only record in the queue.
- The Mac is silent: the cloud check. Nothing on the Mac can report it.
- The drafter's run failed: all drafting stops until it is repaired.
- A script or job seen on three days: `fleet-health-daily.py` updates it in place, and closes it after a proven quiet week.

What went through the budget, and what happens now: spillover and learned lessons do not depend
on it. Spillover is refused earlier by its own route (RULE-2026-12-13-SPILLCAP), and lessons go
through Chief's door. The exempt classes were never refused by it. Everything else was an alert
that the rule now logs, or a kind from the list above. So the budget protected nothing real.

## Verification

- Ran `test_alert_opens_no_ticket.py` with the new cases on the code of 76b8ebb24: 27 failed, 81 passed.
- Ran it after the repair: 109 passed, and 111 with the kept file added.
- The cases use the real rule, the real door and the real registry. Only Linear is a double. The
  queue file, the day's count and the low-precision list are real files in a test folder.
- `test_the_two_lists_above_name_every_kind_the_registry_files` fails when the registry gets a
  kind that no line drives through the door.
- The opposite holds too: six real alerts of 2026-12-23 over a full queue open no ticket and
  write no comment on a shared one.

## The fifth finding, 2026-12-24 9:23 AM: a closer that read "no answer" as "repaired"

The second reader found the class once more, on the closing side. `close_quiet()` was new in this
PR. It closed every ticket whose key was missing from today's findings. A detector that cannot look
does not fail. It returns a "blind" finding and none of its real ones. With `gh` down, the open
red-main tickets were closed as "no longer found".

The list above had the closers on it and marked them "stays" without running a must-file kind
through them. A list that is not run is the same fault as no list.

Every path in this PR that ends a ticket, and what each needs before it does:

- `close_recovered_launchd()`: a clean last exit and proof that the job ran. No status, no close.
- `close_recovered_sweep()`: the instance's own section in the log of the latest sweep. No log, no close.
- `close_quiet()`: rebuilt. It asks only `quiet_subjects()` of the alert ledger, which must prove
  four things: the ledger holds the days that earned the ticket, the last line is 7 days old, the
  door that wrote them wrote something on every day since, and no line of those days is cut off. It
  can reach no other check's ticket.
- `cleanup_plan()`: the rule's answer on the ticket's own text, so nothing has to be looked at. Lanes
  that cannot be read stop it. `hold_on()` now also keeps a ticket that triage gave to the worker.

Why `close_quiet()` stays: the order's acceptance says the standing ticket is "closed when it goes
quiet", and nothing else closes one. Why it is narrow: no other ticket kind in the order needs it. A
later version for another check needs the same form: the check says yes for one subject, after it
looked. A missing answer is never a yes, and neither is a subject whose name does not end in "-blind".

Proof: `test_no_closer_ends_a_ticket_on_a_run_that_could_not_look` puts a ticket of every daily
check on the board, the red main included, and runs all three closers with a lost ledger, an
unreadable one, a silent door, a cut-off line and a line six days old. None closes. After a proven quiet week one
ticket closes, the one of that script.

### Found before the push, by the two readers of the order

After that repair the order's own two reviews ran on the code before the push (Kimi, and Opus with an
adversarial brief). They found the class twice more. All six points below are repaired in this push.

- Major: `is_alert_ticket()` matched the bare words `kipi-alert-fingerprint:` and `kipi-key: fleet-health/`
  in any text, and any title that starts with `health:`. So a work ticket ABOUT alerts was refused at
  the hand door and canceled by the hourly cleanup. ASK-839 was this fault in two other readers. The
  marker now counts only on a line of its own inside an HTML comment, or as a machine key in the
  title. On the open board of 2026-12-24 all 63 real markers have that form.
- Major: a cut-off line in the ledger or in the door's log was skipped without a word, so a torn
  alert read as a quiet week.
- Minor: the promotion line was matched with the script's name. Linear stores that name as a link.
- Minor: a finding signed "Found by ASK-n" after a log excerpt was filed by the door and canceled by
  the cleanup, because the two read different text. Both read the full text now.
- Minor: a door that slept all week and wrote one line an hour ago passed as heard.
- Minor, the other direction: the red-main exemption also took `gates-red-blind`, so one failed `gh`
  call opened a ticket on the first day. It is a finding like the others now, and files on day 3.

What these share: a pattern was written from the text our script sends, not from the text Linear
gives back, and it was tested on alerts only. The new cases use the stored form and work tickets.

## Contributing factors

- The digest hid the loss. A line put on it counted as handled for every caller.
- The queue has been over its line for days, so the budget judged nearly every line.
- One must-file kind was missing from the registry until this change: the kept file above. Its own
  suite (ASK-7953) asks the real door and went red on GitHub at 85db146bb. That suite was on the
  list of suites that name the door and had not been run before the push.
- GitHub's verify stops at the first red test, so it showed one per push. The second, at 76b20f20f,
  was the routing test of the daily outside-state finding (ASK-7814). Nothing waits on that ticket and
  the check runs again each day, so it opens on day 3 like every daily finding. The test now says so.
- Two open road orders (road-02, road-20) name the deleted budget test. Editing an open order makes the
  merge gate wait for it, so they keep main's text. The road-20 check fails on the missing file when
  that order starts, and its builder names `test_alert_opens_no_ticket.py` there through `issue-amend`.
- The cleanup read the lanes folder without a guard and crashed where the folder does not exist.
  `critical-stall-alarm.py` already had that guard.

## Fixes shipped

- Surface fix: must-file kinds get their own ticket over a full queue, and an old hold is no reason to cancel.
- Structural fix: `ticket_decision()` is the only answer. The budget, the queue line, the repeat
  counter, the precision floor, the digests and the hold limit are deleted with their tests. The
  reproducer drives every kind in the registry through both halves together.

## Recurrence

- `rca-ask7789-pr1548-three-rounds-2026-12-23.md`: its repairs covered the kinds known that day.
  They failed because the second judges stayed in place and no list of kinds was held by a test.

## Action items

- [x] Delete every judge that runs after the rule: owner: sana, code
- [x] Drive every must-file kind through the rule, the door and the cleanup in one test: owner: sana, test
- [x] A missing lanes folder means no lanes, any other failure stops the cleanup: owner: sana, code
- [x] File the page of a kept file on its first day, as its producer asks: owner: sana, code
- [ ] After the merge, run the cleanup's dry list, read it, then run it: owner: sana, process

- [x] Close only on a yes for one subject, and run every kind through every closer: owner: sana, code and test

- [x] Read a ticket's origin from the marker's stored form, and test it on work tickets about alerts: owner: sana, code and test

## Lessons

- When a rule changes a default, list the judges behind it. A limiter behind a strict rule can only take away what the rule grants.
- A stand-in that holds one gate open must have one test beside it with both gates real.
- Do not repair the kind in the finding. List every place that decides, then repair the list.
