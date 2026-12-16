# RCA: PR #1201 (ASK-2551) used all 3 review rounds, validate was red under rounds 2 and 3, and two test runs wrote to real Linear

**Date:** 2026-12-15
**Trigger:** Skeleton Validation run 49594323824 failed on 18eed8b9, the head round 3 approved. The fix 4b0c470c has `kipi/reviewer-approved` = failure ("no reviewer verdict at this head") and the 3-round cap allows no round 4. Reviews: `~/.config/kipi/pr-reviews/assafkip_kipi-system__pr-1201-20261215-{081847,083958,085007}.md`
**Surface-fix commit:** 4b0c470c (CI), 33ec854e (test leak)
**Structural-fix commit:** none yet (see Action items)

## What happened

Branch `sana/ask-2551-alert-action`, 4 commits on origin/main (`git log --format='%h %ad %s' origin/main..HEAD`):

| Time (UTC) | Event |
|---|---|
| 16:11Z | A local test run reaches real Linear. It closes ASK-2551, ASK-3348 (moved from Duplicate to Done) and ASK-3369. Restored by hand at 16:13Z. |
| 16:17Z | 027a1c94 pushed, with a `PYTEST_CURRENT_TEST` / `KIPI_TEST` guard in `close_recovered_launchd`. validate: success. |
| 16:24Z | A second test run reaches real Linear, with that guard in place. It closes ASK-2551 and ASK-3369 again. Restored by hand at 16:39Z. |
| 16:36Z | Round 1: REQUEST CHANGES. Major 1 is this exact leak, reproduced with a probe. |
| 16:39Z | 33ec854e (round 1 fixes) pushed. It adds `_under_test()`, which spells `sys.argv`. |
| 16:46Z | Round 2: APPROVE WITH NITS on 33ec854e. One minor: a test fixture that could not fail. |
| 16:49Z | 18eed8b9 (round 2 nit) pushed. |
| 16:52Z | Round 3: APPROVE on 18eed8b9. |
| 17:02Z | validate on 33ec854e (run 49592118729) finishes: failure, single-writer test. |
| 17:08Z | validate on 18eed8b9 (run 49594323824) finishes: failure, same test. |
| 17:10Z | 4b0c470c pushed. Its reviewer status is failure. No round is left. |

Two separate defects follow, with one shared shape: the local check covered less than CI or than live, and nothing stopped the next step until the wider check reported.

## Surface symptom

CI, run 49594323824, capability gate:

```
RED: test-failed rc=1: q-system/.q-system/scripts/test/test-single-writer-agents-file.py
FAIL P1 SINGLE WRITER: expected exactly 1 shipped writer for com.kipi.voice-refresh, found 2: q-system/.q-system/scripts/fleet-health-daily.py, q-system/.q-system/scripts/install-plist.sh
```

Linear, ASK-2551 comments at 16:11:27Z and 16:24:05Z, both written by the test process:

```
Closed by launchd-health-check.py: `io.askconsulting.ask-problem-bank` last exit is now 0 (a clean run).
```

## Surface root cause

**CI red.** `find_writers()` in `test-single-writer-agents-file.py` (line 104) is a text heuristic. A file counts as a plist writer when its body matches `Library/LaunchAgents`, matches `launchctl ... load|bootstrap`, and contains `$LABEL` or the literal `sys.argv`. `fleet-health-daily.py` already matched the first two on origin/main. 33ec854e added the third:

```
027a1c94 argv=0
33ec854e argv=1      # _under_test(): os.path.basename(sys.argv[0] ...)
18eed8b9 argv=1
4b0c470c argv=0      # getattr(sys, "argv", None)
origin/main: LaunchAgents hits=11, load/bootstrap hits=1, sys.argv hits=0
```

**Linear leak.** 027a1c94 added a `close_recovered_tickets` call to `launchd-health-check.run()`. `test_launchd_health_check.py` stubs `run()` at `file_linear_findings`, not at the new call. That suite runs at module level, at import or pytest collection time, so the call went to the real `linear-sync.py` with `apply=True`. The first guard checked `PYTEST_CURRENT_TEST`. pytest does not set that variable during collection, so the guard let the 16:24Z run through. Round 1 reproduced this: `env -u PYTEST_CURRENT_TEST ... pytest test_launchd_health_check.py` printed "GUARD DID NOT FIRE, live close path entered".

## Structural root cause

### Root cause #1: review rounds run faster than CI and do not wait for it

type: process

The three rounds took 16 minutes (16:36Z to 16:52Z). One validate run takes about 20 to 23 minutes (16:39Z to 17:02Z on 33ec854e). The red that 33ec854e added was on the branch from 16:39Z. Rounds 2 and 3 both reviewed heads whose validate had not reported yet. Both runs then reported failure. So the PR spent its whole review budget before CI's first verdict on the round 1 fix. A red that arrives after the last round then needs a 4th round the cap refuses. Branch protection requires `validate`, `kipi/reviewer-approved` and `verify` on the head (`required_status_checks.contexts`, strict=false). Any push after round 3, even a 1-line CI fix, drops the reviewer status to failure. Nothing in the loop says "wait for validate before spending the next round".

### Root cause #2: the local test pick has no rule for tests that scan the whole tree

type: missing-test

`test-single-writer-agents-file.py` is a population test. It reads every tracked file, so any change to any file can turn it red. Its capability fragment (`capability/expected_tests/q-system__.q-system__scripts__test__test-single-writer-agents-file.py.json`) declares no `covers`, so CI runs it on the always-run floor. The local pick has no floor. It picks tests that relate to the changed file by name.

The brief's account was that the test does not name the changed file. The evidence does not support that. The test names `fleet-health-daily.py` at line 67, in a comment. `grep -rln fleet-health-daily` over the test directories returns 20 files, this test among them. The exact grep the agent ran is not on disk, so I could not check why the test was left out. What is certain: a name-based pick can select or skip a whole-tree scanner only by accident, because the scanner's coverage is every file. The CI floor exists for this reason, and no local command runs it.

### Root cause #3: the test seam was a guard on the caller's environment, not a required argument

type: implicit-contract

`close_recovered_launchd(linear=None)` reaches live Linear and launchd by default, and it is safe only if the caller injects a fake. The first fix protected that default by guessing whether the process was a test (`PYTEST_CURRENT_TEST`). The guess was wrong for module-level test code, and the result was the second leak. The 33ec854e fix widened the guess (`pytest in sys.modules`, argv basename `test*`) and also stubbed the seam in the suite. The widened guess is what then tripped the single-writer detector. The real contract is "a test must inject Linear". The code checks a proxy for it in two places that do not know about each other, and the detector's `sys.argv` heuristic is one more proxy.

### Root cause #4: the leak was "fixed" before it was reproduced

type: process

At 16:13Z the Linear correction on ASK-2551 said "Fixed in the same PR: close_recovered_launchd refuses a live call under pytest or KIPI_TEST=1", and "No other ticket was touched". 40 seconds later another comment corrected that: ASK-3348 and ASK-3369 had been touched too. Nobody re-ran the suite that had leaked, in the way it leaked, against the guard before pushing it. Round 1 did that run and found the guard did not fire. By then the second leak had already happened at 16:24Z.

## Verification

- Ran `git show <rev>:q-system/.q-system/scripts/fleet-health-daily.py | grep -c 'sys.argv'` per commit: got 0, 1, 1, 0 for 027a1c94, 33ec854e, 18eed8b9, 4b0c470c. origin/main: 0. The detector's other two patterns already matched on origin/main (11 and 1 hits).
- `gh run view 49592118729 --log-failed` (33ec854e) and `49594323824` (18eed8b9): both show the same `FAIL P1 SINGLE WRITER` line. So the red dates from the round 1 fix, not from round 3's head. Run 49592118729 also showed `test-kipi-update-source-provenance.sh` red. 49594323824 did not. That test was not traced here.
- `gh run list --branch sana/ask-2551-alert-action`: validate on 027a1c94 success at 16:37:35Z. validate on 4b0c470c was in progress at 17:10:56Z when I wrote this.
- `gh api .../commits/4b0c470c.../statuses`: `kipi/reviewer-approved` failure, "no reviewer verdict at this head (floor: absent is not approved)", 17:10:53Z.
- Linear comments read through the Linear MCP (read-only): close comments on ASK-2551 at 16:11:27Z and 16:24:05Z, on ASK-3369 at 16:11:27Z and 16:24:04Z, on ASK-3348 at 16:11:28Z. Restores at 16:13Z and 16:39Z.
- Round 1 review, major 1: a probe run with `PYTEST_CURRENT_TEST` unset printed "GUARD DID NOT FIRE", then "about to call REAL Linear fetch_remote_state; want=475 keys".
- Not run: any test (per brief). The fix 4b0c470c is not verified green here. It is waiting on run 49598963465.

## Contributing factors

- `fleet-health-daily.py` already met 2 of the detector's 3 conditions on main. Any later `sys.argv` in that file would trip it, and nothing records that.
- The `sys.argv` heuristic in `find_writers()` counts a string, not a behaviour. A test-detection helper reads the same as an installer that takes a label argument.
- Each round's fix was pushed within 3 to 10 minutes of the verdict, so CI never caught up.
- The 16:11Z run was a whole-repo pytest by accident. `pytest $(cat list)` received an empty list from an unquoted zsh glob, and pytest with no args collects everything. That widened the first leak from one suite to the full tree (per brief, not on disk to check).

## Fixes shipped

- Surface (leak): 33ec854e. `_under_test()` refuses in any test process, and `test_launchd_health_check.py` stubs `close_recovered_tickets` in both of its `run()` drivers (round 2 confirmed, with a removed-guard probe).
- Surface (CI): 4b0c470c. `getattr(sys, "argv", None)`, so the detector no longer counts the file. The why-comment names the detector.
- Structural: none shipped.

## Action items

- [ ] Decide whether a delta-only 4th reviewer run on 4b0c470c is allowed (diff 18eed8b9..4b0c470c is 1 file, +4/-1); owner: the coordinator agent that launched Sana on ASK-2551; type: process
- [ ] If not allowed, pr-owner.py takes PR #1201 at its 48h mark; owner: `pr-owner.py` (hourly); type: process
- [ ] Reviewer loop does not start round N+1 until validate on the current head has a conclusion, so a CI red cannot arrive after the last round; owner: Sana lane on a new ticket filed by the coordinator, in `review-then-merge.sh` / the reviewer driver; type: code
- [ ] A local "floor" command runs every expected_tests fragment with no `covers` (the whole-tree scanners such as `test-single-writer-agents-file.py`) before push; owner: same Sana lane; type: code
- [ ] `close_recovered_launchd` and any new live-writer seam take `linear` as a required argument at the production call site, so a test that does not inject one fails loudly instead of being guessed at; owner: same Sana lane; type: code
- [ ] `find_writers()` counts a label-generic writer by what it does with argv (passes it into a plist path or a `launchctl load/bootstrap` call), not by the bare string `sys.argv`, with a negative fixture of a test-detection helper; owner: same Sana lane; type: code
- [ ] Any wrapper that builds a test list from a glob refuses an empty list instead of calling pytest with no args; owner: same Sana lane; type: code

## Lessons

- A review round is only as good as the CI result it was read beside. Spending rounds faster than CI reports turns a cap of 3 into a cap of 1 for anything CI finds.
- A test that scans the whole tree covers every file. A name-based local pick cannot be trusted to include it. Run the floor.
- "Are we under test?" is a guess. "Did the caller inject a fake?" is a contract. Guard writes with the contract.
- Reproduce the leak in the way it leaked before calling the guard a fix. Round 1 needed one probe run to show the guard did not fire.

## Recurrence

The linter matched rca-pr-owner-update-branch-three-rounds-2026-11-09.md (PR #693, same 3-round cap). Per matched action:

- Failed update-branch never enters red, one alert through slack-notify.sh, linear-alert-triage.py nightly: did not fail here. It is a lexical match only. PR #1201 had no update-branch failure, and no alert path was involved in the round cap.
- Review the delta only (rule 11) with `pr-review-agent.sh <pr> --issue <id> --post --delta`, then merge on kipi/reviewer-approved success plus validate green: this is the same open question, not a failed action. The delta mode exists. What PR #693 left undecided, and PR #1201 hits again, is whether a delta run after the 3-round cap counts as a 4th round. Nothing in code answers that, so it falls to the coordinator again (Action items, item 1). The repeat is the missing rule, not a broken tool.
- Reinstall com.kipi.pr-owner after merge, dry run, kickstart, read pr-owner.log: did not fail here. It is a lexical match on pr-owner, which appears in this RCA only as the 48h fallback owner of PR #1201.

## Next step

The coordinator agent that launched Sana decides now whether a delta-only 4th reviewer run on 4b0c470c (diff 18eed8b9..4b0c470c) is allowed. If it is not, `pr-owner.py` takes PR #1201 at 48h.
