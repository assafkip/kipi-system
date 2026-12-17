# RCA: verify-throttle took three review rounds and each fix opened the next finding

**Date:** 2026-12-16
**Trigger:** PR #1261 (ASK-7208) review rounds r1, r2 and r3 all came back REQUEST CHANGES; rule 6 of iteration-speed.md (three failed rounds) hands the work to a fresh agent with an RCA first.
**Surface-fix commit:** pending
**Structural-fix commit:** pending

## What happened

verify-throttle.sh was meant to let one verify.sh run per machine, niced, after four
parallel runs held load at 430 to 490. Each review round found that the lock could be
free while a verify was still running, or that the fix for that broke something else.
r3 measured the worst one: the fleet's own kill path (linear-worker.sh run_bounded:
TERM to the job's group, 5s, KILL to the group) left verify.sh running outside the
job's group, with the machine lock released and reap_group reporting the run over.

## Surface symptom

r3 reproducer, against HEAD 0ad2a298
(`~/.config/kipi/pr-reviews/assafkip_kipi-system__pr-1261-20261216-154943.md`):

```
job rc=137
reap_group: group empty -> worker says the previous run is over
--- survivors:
51987 51987 bash /tmp/.../slowverify.sh /tmp/.../out
new run rc=0
got-lock
```

Same shape in the new test 10 on 0ad2a298: `not ok - verify survived the group TERM+KILL`.

## Surface root cause

`verify-throttle.sh` r3 starts the child with `subprocess.Popen(..., start_new_session=True)`
and installs a SIGTERM handler that does `killpg(child)` then `child.wait(timeout=10)`.
The main thread is already inside `child.wait()` holding subprocess's `_waitpid_lock`,
so the handler's wait can never return (measured 10.06s every time). The worker
SIGKILLs the python at +5s, before the handler's own SIGKILL escalation at +10s, and
the group KILL misses the child because the child is in a different session.

## Structural root cause

### Root cause #1
type: code-defect

The lock holder and the work were two different processes. A kernel flock held by
the python wrapper frees when the wrapper dies, not when the verify dies. Every round
tried to keep the two lifetimes equal by hand:

- r1 (mkdir lock, bash EXIT trap): the wrapper's trap freed the lock; a TERMed wrapper
  freed it while the child ran on. A stale-lock takeover then raced.
- r2 (flock in python, fd O_CLOEXEC, `subprocess.call`): the kernel dropped the lock
  when python died, and the child, which did not hold the fd, kept running (r2 major).
- r3 (new session plus a signal handler that kills the child's group and waits):
  decoupling the child from the caller's process group took it out of reach of the
  caller's group KILL, and the handler could not finish inside the caller's 5s grace.

Each fix added a mechanism to resynchronise two lifetimes, and each mechanism fought
the one contract the caller relies on: everything a job starts dies with the job's
process group (linear-worker.sh:512-532, the `set -m` comment). The class goes away
only when there is one lifetime: the lock is held by the verify itself.

### Root cause #2
type: missing-test

No test drove the throttle the way the fleet kills it. Test 8 sent TERM to the
holder pid alone, which r3's handler passes, so the round looked fixed. The r3
finding came from the reviewer rebuilding run_bounded by hand. A second test written
in this round (test 11, TERM to the holder alone) at first passed against the pre-r2
throttle too, because it asserted before the orphan wrote its end line; it was a test
that could not fail until a bounded wait for the orphan was added.

### Root cause #3
type: process

Each round fixed the reviewer's reproducer, not the invariant behind it. The invariant
("the lock is free only when no process of that verify is alive") was never written
down as a test, so each round proved the last case and not the class.

## Verification

Ran `bash q-system/.q-system/scripts/test/test-verify-throttle.sh` on the fix: 15 of
15 `ok`, twice, 23.9s.

Negative controls, the same test file against old copies of the throttle:

- On 0ad2a298 (r3): `not ok - verify survived the group TERM+KILL` (test 10).
- On feeeb9d1 (pre-r2): `not ok - verify child outlived the SIGTERMed holder` and
  `not ok - next run started while the TERMed verify ran on` (test 11).

Design checked against the caller: the throttle now ends in `os.execvp`, so the verify
keeps the pid and the process group of whoever started it. run_bounded's
`kill -TERM -$job; sleep 5; kill -KILL -$job` reaches it, and reap_group's
`kill -0 -- -$pgid` sees it until it is gone. The lock fd is inherited, so a verify
child that outlives a TERM to the verify alone keeps the lock until it ends (test 11).

The r1 fixture suites rerun on the fix:

```
$ env -u KIPI_VERIFY_THROTTLED CI=true bash q-system/.q-system/test_verify_adversarial.sh q-system/.q-system/verify.sh
adversarial: 64 passed, 0 failed
$ env -u KIPI_VERIFY_THROTTLED CI=true bash q-system/.q-system/test_verify_concurrent.sh q-system/.q-system/verify.sh
concurrent: 17 passed, 0 failed
$ env -u KIPI_VERIFY_THROTTLED -u CI python3 -m pytest q-system/.q-system/tests/test_new_setup_check.py -q -k verify
3 passed, 38 deselected in 1.84s
```

## Contributing factors

- Python's `os.open` returns a non-inheritable fd (PEP 446), so the child never held
  the lock unless the code said so. The default hid the design choice.
- `subprocess.Popen.wait()` inside a signal handler deadlocks on `_waitpid_lock` when
  the main thread is in `wait()` too. Nothing in the code or the tests showed that.
- The worker's kill contract (group TERM, 5s, group KILL) lives in a comment in
  linear-worker.sh, not in a fixture the throttle's test could reuse.

## Fixes shipped

- Surface fix: the new-session Popen and the signal handler are gone (this round's commit on #1261).
- Structural fix: one process. The python takes the flock, marks the fd inheritable and
  execs `nice bash verify.sh` in place. Tests 10 (fleet group kill) and 11 (TERM to the
  holder alone) pin the invariant, not one reproducer.

Residual, accepted: a verify descendant that daemonises and keeps the fd would hold the
machine lock until it dies, and later runs would wait, then refuse with 75. verify.sh
starts no background jobs today (no `&`, `nohup`, `setsid` or `disown` in it), and
python-spawned children close the fd by default.

## Action items

- [x] Sana: make the lock holder and the verify one process (flock fd inherited, exec in place, no new session, no handler, no wait), with tests 10 and 11. Owner: Sana, this round of #1261.
- [x] Sana: rerun the r1 fixture suites (adversarial, concurrent, test_new_setup_check -k verify) on the fix. Owner: Sana, this round of #1261.

## Lessons

- A lock that must outlive a worker's death belongs to the worker. Do not wrap the
  worker in a second process and try to keep the two lifetimes equal.
- When a caller kills by process group, never move work out of the caller's group to
  make your own cleanup easier. The caller's kill is the contract.
- A new test for an ordering bug must wait for the late event before asserting, or it
  passes on the broken code.
