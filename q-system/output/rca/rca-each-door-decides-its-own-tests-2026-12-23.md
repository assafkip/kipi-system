# RCA: The same tests run again and again, and most of the runs are on the founder's Mac

**Date:** 2026-12-23
**Trigger:** Founder, by voice, about 5:46 PM Pacific: "I want Sana to identify if we need to change the file or we need to do it differently, or do we just need to wait for the meta fix so we don't keep circling this."
**Surface-fix commit:** 588ec645d (the commit door, PR 1541)
**Structural-fix commit:** pending (the ticket door, this PR; the GitHub door, 71fc19b75 (PR 1557) and ASK-7804)

Problem-class: C21
Whole fix: A test run is proven once, by GitHub, and every door reads that proof: the commit (PR 1541), the ticket runner (this PR), and GitHub's own pick, which takes a test only when a derived declaration says the change can reach it (ASK-7804).

## What happened

Tests were made faster or fewer eleven times since September 19, and the waiting came back each time. On 2026-12-23 a one-line PR waited 8 minutes in the commit, 5.5 minutes in the push and 25 minutes on GitHub. A ticket then ran its own tests up to five more times on the Mac.

## Surface symptom

Repeats recorded in the live ticket state of the worktrees, read at 6:20 PM Pacific:

| Ticket | Size | One pass | Passes | Mac time |
|---|---|---|---|---|
| road-08b | L | 523 s | 2 tried, 0 counted, 5 needed | 17 min, then refused |
| ASK-7470 | M | 155 s | 5 | 13 min |
| ASK-3962 | L | 147 s | 5 | 12 min |
| ASK-7719, chief half | L | 134 s | 5, 4 green | 11 min, then refused |
| ASK-7719, commit door | M | 114 s | 5 | 9.5 min |
| ASK-7854 | M | 76 s | 5 | 6 min |

Each verify after a change pays that again. No log printed any of it: the times were only in state files that `close` empties.

On GitHub the same evening: `tier M, 53 app-code lines -- running 322 of 585 declared tests` (run 51486420819).

## Surface root cause

`issue_runner.py` `_verify_v2` proves a repeat in one way: `subprocess.run` in a loop on the machine it is on, inside `REPEAT_BUDGET_S` of 1200 s. A check slower than 240 s a pass cannot be proven at all at five passes, whatever its result.

## Structural root cause

The verdict that asked for this RCA gave one cause: each door decides alone which tests to run and where. That was tested and not copied. It holds for the commit and the ticket. It does not explain GitHub's part, which has a cause of its own.

### Root cause #1: a door cannot see that another door already ran the test

type: implicit-contract

Test of the claim, on ASK-7470 at commit cabf929e3. The ticket runner ran `test-dispatch-pinned.sh` and `test-dispatch-capacity-lanes.sh` five times on the Mac. GitHub's picker, asked about the same branch, selects both of those files too. GitHub's run on that commit was green. `issue_runner.py` calls GitHub for reviews (`_gh_json`) and nowhere in verify. So the same tests on the same code were run by two doors, and the second one had no way to use the first. The commit door had the same gap until PR 1541, and there the gap closed the moment the door asked GitHub.

### Root cause #2: on GitHub a test is in by default, and leaving is voluntary

type: code-defect

Measured by the agent that owns the GitHub side. The picker takes a test on every change when the test's text looks like it scans the tree. That set was 72 tests on September 20 and is 208 today, of 585. PR 385 gave a test a way out (`covers`), added by hand and required by nothing: 18 tests use it. File traces of 166 of the 208 show that 138 open at most 60 files of the repo. So the set is mostly wrong, and it grows with each new test.

### Root cause #3: every earlier fix changed the number, not who decides

type: process

| Fix | What it did | Why the wait came back |
|---|---|---|
| PRs 377, 500 | picked tests per change on GitHub | the default-in set always ran |
| PR 385 | gave a test a way out | voluntary |
| PRs 490, 491 | took the full suite off pushes and PRs | the default-in set stayed |
| PR 900 | ran 4 tests at a time | a one-time gain, the set kept growing |
| consulting 139 | carried the pick over by hand | one file that reaches every test still means the whole suite |
| consulting 866 | declared five more readers | made the pick right, not smaller |
| consulting 946, 1013 | raised the cap, then one run per machine | the runs stayed on the Mac and now wait in line |

### Root cause #4: no log line, so the three-patch stop was blind

type: missing-test

The class was not in `problem-classes.json`, and the ticket door printed nothing a reader could count. Eleven fixes were never seen as one problem.

<!-- rca-recurrence-skip -->
Not a recurrence of ASK-6627-review-cap-grants-round3: that one is about review caps and shares only the file name `issue_runner.py`.

## Verification

- Ran the reader over every worktree's `active-issue.json`: got the table above, 9 tickets with recorded repeats.
- Ran GitHub's own picker (`change-size.py`, `plan_for_repo`) on the ASK-7470 branch: got tier M, 322 tests selected, both ticket tests among them.
- Ran `gh run view 51486455688`: got 5 of 5 passes green, 2 min 32 s from start to end, for the tests that took 523 s a pass on the Mac. The Mac could not finish the proof in 20 minutes.
- Ran `gh run view 51479860236`: got 20 of 20 passes green in 13 min 23 s on 10 machines at a time.

The proof on a real ticket from start to close is an action item below. It cannot exist before the workflow is on main.

Commit and push, before and after the tests left them (2026-12-23, load 60 to 120 in both columns):

| Repo | Commit before | Commit after | Push before | Push after |
|---|---|---|---|---|
| kipi-system | 4 min 34 s and 8 min | 11 s, 21 s, 24 s, 37 s | 3.5 to 5.5 min | 1 to 4 s |
| chief | 68 to 72 min | 10 s, 15 s; 3 min for a file every test loads | not timed | 4 s |
| consulting | 37 to 50 min; one notes file 12,500 s | 20 s, 24 s, 37 s; 102 s with Mac-only tests in the change | not timed | 6 s |

The consulting notes file waited behind the one lock per machine. That commit runs no test now and does not take the lock: 37 s.

## Contributing factors

- Five passes on one busy Mac are not five independent answers. Load was 90 to 107 that day, so a slow pass measured the machine.
- Two tickets had to write their own GitHub reader the same day (ASK-7854 and road-08b). Each one is a script an agent wrote to judge its own proof.
- The rule that a repeat is needed is right and stays: a test that fails some of the time is caught by it.

## Fixes shipped

- Surface fix: the commit and the push leave their tests to a required GitHub check (588ec645d, PR 1541).
- Structural fix, ticket door: `issue_runner.py verify` starts the passes on GitHub and reads the answer from GitHub. The number of passes per size does not change.
  - Version 1 (PR 1569) merged 2026-12-23 7:15 PM PT and was taken out at 8:08 PM (PR 1578). A review with tools, run after the merge, found that the receipt supplied the rules it was judged by: left out, it was not checked, and a newer green run hid a red one. The two reviews before the merge had read the change without tools. Five runs had used it, all green on the first attempt.
  - Version 2: the pull request works out every rule itself and takes only the run's number from the receipt. Any red run on the code refuses it. Each finding has a test that is red on version 1's code.
- Structural fix, GitHub door (not this PR): PR 1557 split the run over four machines (71fc19b75). ASK-7804 replaces the text guess with one required declaration per test file, derived by a script.

## Action items

- [ ] The ticket runner accepts GitHub passes, with every way to fake one refused by a test — owner: Sana (this lane) — code
- [x] Version 1 undone and the five tickets that used it told (dc41b5388, PR 1578) — owner: Sana (this lane) — code
- [ ] A long repeat on the Mac writes one line to `ticket-repeats.jsonl`, and class C21 reads it — owner: Sana (this lane) — code
- [ ] One real ticket from start to close on the new path, minutes before and after — owner: Sana (this lane) — test
- [ ] The road-08b and ASK-7854 readers go, after those tickets close — owner: Sana (this lane) — code
- [x] PR 1557 landed (71fc19b75) — owner: Sana (GitHub lane) — code
- [ ] One required, derived declaration per test file replaces the default-in set (ASK-7804) — owner: Sana (GitHub lane) — gate
- [ ] The same workflow in chief and consulting, whose tickets repeat on the Mac until then — owner: Sana (this lane) — code

## Lessons

- A repeat is evidence about the code only when the passes are independent. Separate machines give that, one loaded Mac does not.
- When a second ticket writes the same private reader, the shared tool is missing the feature.
- "Fewer" and "faster" both wear off. Ask who decides, and whether the answer can be reused.
