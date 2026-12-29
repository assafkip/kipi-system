# RCA: the seal step of the fleet worker used its three review rounds on retry accounting
**Date:** 2026-12-28
**Trigger:** third round on kipi-system PR 1839: Opus APPROVE WITH NITS, Codex REQUEST CHANGES, both on the same line
**Surface-fix commit:** 2168516ed (branch sana/ask-3829-r4-seal)
**Structural-fix commit:** none yet, see the open action items
## What happened
PR 1839 makes the worker close an approved PR's order before auto merge. The path from approval to seal to merge held in all three rounds. The findings were about what happens on the next run, when the seal did not go through.
## Surface symptom
- Round 1: a moved branch or a carried approval was never sealed. A refused seal gave free builds without end.
- Round 2: the repair of the carried approval skipped the merge state, so a conflicting PR was armed and left. The new attempt mark was written before the build.
- Round 3: the mark was also written after a crashed build, which had already been charged. One crash cost two attempts.
## Surface root cause
The mark `rebuilt` was written without a look at the builder's exit code. The failed-build branch above it charges an attempt itself.
## Structural root cause
### Root cause #1
type: missing-test
The four-ticket proof covers runs that end well. No case covered the second and third run after a held seal. Each round the readers wrote one such run and found the next hole.
### Root cause #2
type: code-defect
The worker charges attempts in several places, and nothing says that one run may charge once. A new charge has to know every older one.
### Root cause #3
type: process
Rounds 2 and 3 judged code written to repair the round before. Those repairs were tested against the named case only.
## Verification
Ran the crash case with the mark's exit-code check and without it:
```
with:    ok   a refused seal goes back to the builder with the reason, and a crashed build is charged once
without: FAIL a refused seal goes back to the builder with the reason, and a crashed build is charged once
```
Full file at 2168516ed: `test-worker-road.sh` rc=0, 39 ok. The four-ticket proof: rc=0, all four merged.
## Contributing factors
- Three required tests went red in round 1, because only the road test had been run before the first review.
- The raise of a spent cap belongs to cap-ladder.py. Its job is disabled in launchd, so the PR has no script that takes it on before pr-owner.py's 48 hours.
## Fixes shipped
- Surface fix: only a build that ended with 0 is marked. A crashing builder is a test case now.
- Structural fix: not shipped. It is the first open item below.
## Action items
- [x] Repair the round 3 finding, with a case that goes red without it. Owner: sana, PR 1839 (code)
- [ ] One attempt charge per worker run, held by `bump_attempt` itself and not by its callers. Owner: sana, ASK-3829 (code)
- [ ] Give a capped PR an owner that runs: cap-ladder.py on again, or another job. Owner: the lead session, spillover of ASK-3829 (process)
- [ ] One shared answer to "is this head sealed or carried", used by converge.sh and by every caller of `rework_gate` in linear-worker.sh. Owner: sana, ASK-3829 (code)
- [ ] In report mode a seal is not pushed and the tree stays as it was. Owner: sana, ASK-3829 (code)
- [ ] A test that runs the real converge.sh around the real worker through a seal, in `on` and in `report`, with the real carry rule and not a stub. Owner: sana, ASK-3829 (code)
## Round 4, the raised round (2026-12-29)
Read of 8c1b0bc65 by claude-opus-5-6: REQUEST CHANGES, two majors. Both come after a seal that succeeds. The round 3 repair held.
- Finding 1: a carried approval leaves the verdict record at the old head. The round 1 repair taught that to two gates of the worker. converge.sh asks the same `rework_gate` with the same record (line 1396 on) and has no such lookup, so it gets 40, runs a second round, exits 5 and pages "unreviewed code" for a PR that is sealed and armed. Four more readers in linear-worker.sh have the same shape: 3739, 3764, 3866, 3963.
- Finding 2: in `report`, the default, the order stays out of the branch. The seal then adds the order file, and `close_of` in order-close-delta.py takes only a modified one (status M). `road_seal_pr` pushes at line 3426 without a look at the mode, so an approved head is replaced by one without approval.
- Checked by reading the code at that head: both hold. The reviewer's reproducers were not run again.
- Cause: root cause #1 again, one layer out. The repair went to the places the finding named, not to every reader of the record, and the worker's tests stub the carry and never run converge.sh.
- No second model read this head, because the first one did not approve.
## Lessons
- A repair of a wrong read has to list every reader of that record first.
- A step that can be held needs tests for the second and the third run, not only for the first.
- A new place that charges a counter has to be tested together with every older place that charges it.
