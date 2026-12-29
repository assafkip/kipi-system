#!/usr/bin/env python3
"""Reproducer + acceptance criterion for the attempts-ledger lock (ASK-286).

WHY THIS SUITE EXISTS
---------------------
`attempts-ledger.py` `_mutate` shipped a lock with two defects: it PROCEEDED on
timeout (returned success while holding nothing) and its release removed the
lock BY PATH (whichever run happened to hold it). Together they are worse than
no lock: a run that times out believes it is serialized, enters the critical
section, and its release then deletes the live lock of the run that actually
holds it -- so both runs are inside one read-decide-write.

The ledger guards the attempts counter. A lost increment means an issue exceeds
MAX_ATTEMPTS and keeps being dispatched, burning budget on work that already
failed three times and never reaching the STUCK state where a human is told.
That failure is silent and self-perpetuating.

THE TRAP THIS SUITE IS BUILT AROUND (learned on PR #42)
-------------------------------------------------------
The release is only reached AFTER a successful acquisition, so there is no
ORDINARY path into it holding someone else's lock. A mutant that reverts the
release to an unconditional unlink therefore passes an entire suite that never
makes the lock change hands mid-transaction. Case 3 exists for exactly that.

WHAT CHANGED IN ROUND 2 (codex round 1 on PR #67)
-------------------------------------------------
The first fix hand-rolled the lock: a token file, published with os.link,
released by token, broken when the pid it named was not running. Codex found
that pid liveness answers the wrong question -- pids wrap, so a leftover lock
eventually names a live process that never held it and is then honoured forever
(case 7). The mechanism is now `fcntl.flock`, which the kernel releases on close
AND on process death, so a corpse lock cannot exist (case 8).

That moves where the fixtures have to bite. A lock is now HELD, not DESCRIBED,
so the contention cases hold a real flock from a live subprocess instead of
writing a pid into a file. Two contracts inverted with the mechanism and are
asserted in their new form rather than dropped:

  * the lock FILE is never unlinked (case 6). Unlinking is what lets two runs
    hold locks on two different inodes at one path.
  * a leftover lock file is inert. It carries no state, so nothing about its
    contents can wedge a write (cases 4, 5, 7).

ISOLATION: every case runs in its own tempdir against its own ledger file. This
suite never touches the live linear-worker-attempts.json.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
LEDGER = ROOT / "q-system/.q-system/scripts/attempts-ledger.py"

PASSED = 0


def ok(msg: str) -> None:
    global PASSED
    PASSED += 1
    print(f"  ok: {msg}")


def fail(msg: str) -> None:
    print(f"FAIL: {msg}", file=sys.stderr)
    sys.exit(1)


def load_module():
    """Import attempts-ledger.py by path -- its name is not an identifier."""
    spec = importlib.util.spec_from_file_location("attempts_ledger", LEDGER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run(path: str, *args: str, tries: str = "3") -> subprocess.CompletedProcess:
    """One CLI invocation. `tries` keeps a contended case sub-second.

    Production leaves both KIPI_ATTEMPTS_LOCK_* unset, same posture as
    converge.sh's KIPI_RECEIPT_LOCK_TRIES. This comment used to claim a
    "production 10s timeout" while a blocked mutation really took 22.1s
    (measured 2026-08-02, codex round 1 on PR #67, finding 4). The budget was a
    COUNT -- 100 tries x 0.1s -- and `time.sleep(0.1)` costs 212ms on this
    kernel, so the sleeps alone were 21.2s of it. It is a wall-clock deadline
    now, so the documented number is the measured one. Verified below.
    """
    env = dict(os.environ)
    env["KIPI_ATTEMPTS_LOCK_TRIES"] = tries
    return subprocess.run(
        [sys.executable, str(LEDGER), path, *args],
        capture_output=True, text=True, env=env,
    )


def read_ledger(path: str) -> dict:
    try:
        with open(path) as fh:
            return json.load(fh)
    except Exception:
        return {}


@contextlib.contextmanager
def lock_held_by_live_process(lock: str):
    """Hold a real flock on `lock` from a separate live process.

    The lock is now the open file description, so contention has to be produced
    by actually holding it. Writing a pid into the file would describe a holder
    without being one, which is precisely the confusion case 7 exists to kill.
    """
    holder = subprocess.Popen(
        [sys.executable, "-c",
         "import fcntl,sys,time\n"
         "fh=open(sys.argv[1],'a')\n"
         "fcntl.flock(fh.fileno(), fcntl.LOCK_EX)\n"
         "sys.stdout.write('held\\n'); sys.stdout.flush()\n"
         "time.sleep(300)\n",
         lock],
        stdout=subprocess.PIPE, text=True,
    )
    try:
        if holder.stdout.readline().strip() != "held":
            fail("the holder subprocess never reported taking the lock")
        yield holder
    finally:
        holder.kill()
        holder.wait()


# --- 1. A TIMEOUT MUST NOT PROCEED -------------------------------------------
# The lock is held by a live process, so the only correct outcome is to write
# nothing and say so. The old code broke out of the retry loop and entered the
# transaction holding nothing.
def case_timeout_does_not_proceed(tmp: str) -> None:
    path = os.path.join(tmp, "attempts-timeout.json")
    with open(path, "w") as fh:
        json.dump({"ASK-1": {"count": 1}}, fh)

    with lock_held_by_live_process(path + ".lock"):
        proc = run(path, "bump-attempt", "ASK-1", "because")

        if proc.returncode == 0:
            fail("THE DEFECT: the lock is held by a live process and bump-attempt reported "
                 "success. A run that cannot take the lock must do no work and say so -- "
                 f"entering the transaction here is two runs inside one read-decide-write. "
                 f"stdout={proc.stdout!r} stderr={proc.stderr!r}")
        got = read_ledger(path).get("ASK-1", {}).get("count")
        if got != 1:
            fail("THE DEFECT: bump-attempt could not take the lock and mutated the ledger "
                 f"anyway (count went 1 -> {got})")
        if "lock" not in (proc.stderr or "").lower():
            fail("the bump was skipped for lock contention and nothing said so, so a dropped "
                 f"increment is invisible: stderr={proc.stderr!r}")
    ok("a timeout writes nothing and says so, leaving the live holder undisturbed")


# --- 2. THE SAME, FOR THE ONCE-ONLY PAGE FLAG --------------------------------
# claim-flag's exit code IS the decision ("page or stay quiet"), so a lock
# failure must land on neither 0 nor 1. Exit 0 fires a page for a flag that was
# never claimed; exit 1 retires a page that never fired.
def case_claim_flag_timeout(tmp: str) -> None:
    path = os.path.join(tmp, "attempts-claim.json")
    with open(path, "w") as fh:
        json.dump({}, fh)

    with lock_held_by_live_process(path + ".lock"):
        proc = run(path, "claim-flag", "ASK-2", "stuck_paged")

        if proc.returncode == 0:
            fail("THE DEFECT: claim-flag could not take the lock and answered 'claimed'. The "
                 "caller pages on exit 0, so this is a page for a flag nothing recorded -- it "
                 "fires again on every run after")
        if proc.returncode == 1:
            fail("THE DEFECT: claim-flag could not take the lock and answered 1, which is the "
                 "code for 'already claimed on an earlier run'. The caller stays quiet, so a "
                 "page is dropped for a state no file records and no later run will retire")
        if read_ledger(path).get("ASK-2", {}).get("stuck_paged"):
            fail("claim-flag could not take the lock and set the flag anyway")
    ok("claim-flag under contention neither claims, nor reports a claim, nor reads as claimed")


# --- 3. THE RELEASE NEVER DISTURBS A LOCK THIS RUN DOES NOT OWN --------------
# The mutation-killer. Reached only after a SUCCESSFUL acquisition, so nothing
# ordinary walks into the release holding a foreign lock: the case has to build
# that state on purpose. It stamps a foreign token over the lock file from INSIDE
# the critical section. A release that trusts the path unlinks it; the flock
# release closes a file descriptor and touches no name at all.
def case_release_checks_ownership(tmp: str) -> None:
    mod = load_module()
    path = os.path.join(tmp, "attempts-own.json")
    lock = path + ".lock"

    def steal(d: dict) -> bool:
        with open(lock, "w") as fh:
            fh.write("foreign:0:0\n")
        d["ASK-3"] = {"count": 1}
        return True

    wrote = mod._mutate(path, steal)

    if not wrote:
        fail("the transaction itself did not complete; this case can only judge the RELEASE "
             "if the mutation ran")
    if not os.path.exists(lock):
        fail("THE DEFECT: the lock changed hands during the transaction and the release "
             "removed it anyway. Releasing by path means whichever run finishes first unlocks "
             "the run that is still inside its own transaction")
    ok("a release removes no name, so it cannot take away a lock another run holds")


# --- 4. A LOCK LEFT BY A DEAD RUN DOES NOT WEDGE FUTURE WRITES ---------------
# The other side of refusing to force. A leftover lock file naming pid
# 2147483647 is inert: it holds no flock, so nothing has to reason about it.
def case_corpse_lock(tmp: str) -> None:
    path = os.path.join(tmp, "attempts-corpse.json")
    with open(path, "w") as fh:
        json.dump({}, fh)
    lock = path + ".lock"
    with open(lock, "w") as fh:
        fh.write("2147483647:0:0\n")

    proc = run(path, "bump-attempt", "ASK-4", "because")

    if proc.returncode != 0:
        fail("a lock left behind by a dead run blocked the increment permanently. Refusing to "
             "force a LIVE lock is right; honouring a corpse means the attempts counter "
             f"freezes and no issue ever reaches STUCK. stderr={proc.stderr!r}")
    if read_ledger(path).get("ASK-4", {}).get("count") != 1:
        fail(f"the corpse lock was broken but the bump never landed: {read_ledger(path)!r}")
    ok("a lock file left by a dead run holds nothing and blocks nothing")


# --- 5. THE PRE-FLOCK LEFTOVERS ARE BOTH SURVIVED ----------------------------
# Two shapes a pre-ASK-286 worker leaves at this path. A DIRECTORY is what the
# original os.mkdir lock leaves when its run is killed, and an EMPTY file is the
# window the token lock left between create and stamp. Neither can be opened-and-
# locked as-is, so the first fleet upgrade would wedge every ledger that has one.
def case_pre_flock_leftovers(tmp: str) -> None:
    for name, make in (("directory", os.mkdir), ("empty file", lambda p: open(p, "w").close())):
        path = os.path.join(tmp, "attempts-leftover-%s.json" % name.split()[0])
        with open(path, "w") as fh:
            json.dump({}, fh)
        make(path + ".lock")

        proc = run(path, "bump-attempt", "ASK-5", "because")

        if proc.returncode != 0:
            fail(f"a leftover lock {name} from a pre-flock worker wedged the ledger. The first "
                 "instance to take this upgrade with one on disk never counts an attempt "
                 f"again. stderr={proc.stderr!r}")
        if read_ledger(path).get("ASK-5", {}).get("count") != 1:
            fail(f"the leftover lock {name} was cleared but the bump never landed")
    ok("a pre-flock leftover (mkdir directory, empty token file) does not wedge the upgrade")


# --- 6. THE LOCK FILE IS NEVER UNLINKED --------------------------------------
# Inverted contract, asserted rather than dropped. The old lock deleted its file
# on release; this one must not. Unlinking is the ONE way a file lock is
# defeated: run A holds the inode, someone unlinks the name, run B creates a
# fresh inode at that path and locks it, and both are inside the transaction.
def case_lock_file_is_never_unlinked(tmp: str) -> None:
    path = os.path.join(tmp, "attempts-persist.json")
    lock = path + ".lock"

    if run(path, "bump-attempt", "ASK-10", "why").returncode != 0:
        fail("the ordinary bump did not succeed, so this case cannot judge the release")
    if not os.path.exists(lock):
        fail("THE DEFECT: the release unlinked the lock file. A later run then creates a NEW "
             "inode at that path while a live run holds the old one, and both believe they "
             "are alone -- the two-inodes-one-path race a file lock exists to prevent")
    first = os.stat(lock).st_ino

    if run(path, "bump-attempt", "ASK-10", "why").returncode != 0:
        fail("the second bump did not succeed against the surviving lock file")
    if os.stat(lock).st_ino != first:
        fail("the second run replaced the lock inode instead of locking the one already there")
    if os.path.getsize(lock) != 0:
        fail(f"the lock file carries state ({os.path.getsize(lock)} bytes); it must be inert, "
             "or something will start reasoning about its contents again")
    ok("the lock file survives the release, is re-locked in place, and carries no state")


# --- 7. A LOCK NAMING A LIVE PID THAT IS NOT THE HOLDER MUST NOT WEDGE -------
# Codex round 1 on PR #67, MAJOR. Liveness-by-pid answers the wrong question: it
# asks "is some process with this number running", not "is that process holding
# this lock". Pids wrap, so a leftover lock file eventually names a pid that some
# unrelated live process now has -- and then it is honoured forever. The attempts
# counter freezes, no issue reaches MAX_ATTEMPTS, no issue reaches STUCK, and no
# human is ever paged. Silent and permanent, which is the exact failure class
# this ledger exists to kill.
#
# pid 1 makes it deterministic rather than probabilistic: launchd/init is always
# alive and is never the holder of this lock.
def case_live_pid_that_never_held_it(tmp: str) -> None:
    path = os.path.join(tmp, "attempts-pidreuse.json")
    with open(path, "w") as fh:
        json.dump({}, fh)
    lock = path + ".lock"
    with open(lock, "w") as fh:
        fh.write("1:0:0\n")          # pid 1 is alive and never held this lock

    proc = run(path, "bump-attempt", "ASK-7", "because")

    if proc.returncode != 0:
        fail("THE DEFECT: a leftover lock naming a LIVE pid that never held it froze the "
             "ledger. Nothing releases that lock, so every future write is refused: the "
             "attempts counter stops, no issue reaches STUCK, and no human is paged. "
             f"stderr={proc.stderr!r}")
    if read_ledger(path).get("ASK-7", {}).get("count") != 1:
        fail(f"the stale lock was cleared but the bump never landed: {read_ledger(path)!r}")
    ok("a leftover lock naming a live pid that never held it does not freeze the ledger")


# --- 8. THE HOLDER'S DEATH RELEASES THE LOCK, WITH NO HEURISTIC --------------
# The positive form of case 7, and the reason case 7 is unreachable by
# construction rather than merely unlikely. A real holder blocks; the moment that
# holder dies the next run proceeds -- not after a timer, not after guessing at a
# pid, but because the kernel drops the lock with the process.
def case_holder_death_releases(tmp: str) -> None:
    path = os.path.join(tmp, "attempts-death.json")
    with open(path, "w") as fh:
        json.dump({}, fh)

    with lock_held_by_live_process(path + ".lock"):
        proc = run(path, "bump-attempt", "ASK-8", "because")
        if proc.returncode == 0:
            fail("THE DEFECT: a run wrote the ledger while another process held the lock. "
                 f"stderr={proc.stderr!r}")

    proc = run(path, "bump-attempt", "ASK-8", "because")
    if proc.returncode != 0:
        fail("the holder is dead and its lock was still honoured, so the ledger is wedged "
             f"until something outside this program intervenes. stderr={proc.stderr!r}")
    if read_ledger(path).get("ASK-8", {}).get("count") != 1:
        fail(f"the dead holder's lock was released but the bump never landed: {read_ledger(path)!r}")
    ok("a live holder blocks the write and its death releases the lock with no heuristic")


# --- 9. THE LOCK TAKEN IS THE LOCK AT THE PATH -------------------------------
# A pre-ASK-286 worker breaks a lock by UNLINKING it, so during a fleet rollout
# one can replace the file this run is taking. A handle locked on an orphaned
# inode guards nothing: nobody else will ever contend on it. Acquiring is
# therefore not enough -- the inode locked has to still be the inode at the path.
def case_lock_taken_is_the_lock_at_the_path(tmp: str) -> None:
    mod = load_module()
    lock = os.path.join(tmp, "attempts-replaced.json.lock")

    # The replacement has to happen DURING acquisition, in the window between
    # opening the file and deciding we hold it. Replacing it beforehand proves
    # nothing -- the open lands on the live inode and an implementation with NO
    # guard at all looks correct, which is exactly how this case first shipped
    # decorative (its mutant survived).
    #
    # `mod.open` shadows the builtin inside that module, so this wraps the exact
    # call `_take_lock` makes: once, then it gets out of the way.
    real_open = open
    state = {"swapped": False}

    def open_then_replace(path, *a, **kw):
        fh = real_open(path, *a, **kw)
        if path == lock and not state["swapped"]:
            state["swapped"] = True
            orphan = os.fstat(fh.fileno()).st_ino
            os.unlink(lock)                                   # what an old worker does
            os.close(os.open(lock, os.O_CREAT | os.O_WRONLY, 0o644))
            if os.stat(lock).st_ino == orphan:
                fail("the fixture could not produce a second inode at the lock path")
        return fh

    mod.open = open_then_replace
    try:
        fh = mod._take_lock(lock)
    finally:
        del mod.open
    if fh is None:
        fail("the lock at a replaced path could not be taken at all")
    try:
        if not state["swapped"]:
            fail("the fixture never fired, so this case asserted nothing")
        if os.fstat(fh.fileno()).st_ino != os.stat(lock).st_ino:
            fail("THE DEFECT: the handle holds an inode that was unlinked out from under it "
                 "while the lock was being taken. Nobody will ever contend on that orphan, so "
                 "the next run locks the live inode and both are inside the transaction at "
                 "once -- two locks at one path is how a file lock is beaten")
    finally:
        mod._drop_lock(fh)
    ok("a lock file replaced mid-acquire is re-taken on the live inode, not held as an orphan")


# --- 10. THE ORDINARY PATH STILL WORKS ---------------------------------------
# The guard is only worth having if every op still round-trips. clear-automerge
# is called out by name because it once existed only in the shell caller and
# exited 2 here, which made a once-only page permanently silent.
def case_ops_round_trip(tmp: str) -> None:
    path = os.path.join(tmp, "attempts-ops.json")

    for args, want in (
        (("bump-attempt", "ASK-6", "why"), 0),
        (("bump-conflict", "ASK-6"), 0),
        (("bump-drift", "ASK-6"), 0),
        (("claim-flag", "ASK-6", "stuck_paged"), 0),
        (("claim-flag", "ASK-6", "stuck_paged"), 1),   # second claim is refused
        (("clear-conflict", "ASK-6"), 0),
        (("clear-drift", "ASK-6"), 0),
        (("clear-automerge", "ASK-6"), 0),
    ):
        proc = run(path, *args)
        if proc.returncode != want:
            fail(f"{' '.join(args)} exited {proc.returncode}, wanted {want}: "
                 f"stdout={proc.stdout!r} stderr={proc.stderr!r}")

    entry = read_ledger(path).get("ASK-6", {})
    if entry.get("count") != 1 or entry.get("why") != "why":
        fail(f"bump-attempt did not record the count and reason: {entry!r}")
    if entry.get("conflict_rounds") is not None or entry.get("drift_rounds") is not None:
        fail(f"the clear ops left their counters behind: {entry!r}")
    if not entry.get("stuck_paged"):
        fail(f"the claimed page flag did not survive the clears: {entry!r}")

    proc = run(path, "get", "ASK-6", "count", "0")
    if proc.stdout.strip() != "1":
        fail(f"get read back {proc.stdout!r}, wanted 1")
    ok("every op round-trips through the guarded writer")


# --- ONE CHARGE PER WORKER RUN (ASK-3829) -------------------------------------
# PR 1839 needed three review rounds because each new charge in linear-worker.sh
# had to know every older one: a crashed build was charged twice in one run. The
# worker's own bump_attempt is run here, so the rule cannot live in its callers.
def case_one_charge_per_worker_run(tmp: str) -> None:
    path = os.path.join(tmp, "attempts-one-run.json")
    worker = (ROOT / "q-system/.q-system/scripts/linear-worker.sh").read_text()
    lines = [x for x in worker.splitlines() if x.startswith(("ATTEMPT_RUN=", "bump_attempt()"))]
    script = f'LEDGER="{LEDGER}"; ATTEMPTS="{path}"\n' + "\n".join(lines) + "\n"

    def worker_run(*charges: str) -> dict:
        proc = subprocess.run(["bash", "-c", script + "\n".join(f"( bump_attempt {c} )" for c in charges)],
                              capture_output=True, text=True, timeout=60)
        if proc.returncode or proc.stderr:
            fail(f"bump_attempt exited {proc.returncode}: {proc.stderr!r}")
        return read_ledger(path)

    got = worker_run("ASK-20 'the first reason'", "ASK-20 'the last reason'", "ASK-21 other")
    if got["ASK-20"]["count"] != 1 or got["ASK-21"]["count"] != 1:
        fail(f"one worker run charged a ticket more than once: {got!r}")
    if got["ASK-20"]["why"] != "the last reason":
        fail(f"converge.sh routes on the newest reason, and it was lost: {got!r}")
    for want in (2, 3):
        got = worker_run("ASK-20 again")
        if got["ASK-20"]["count"] != want:
            fail(f"the next worker run has to charge again, wanted {want}: {got!r}")
    run(path, "bump-attempt", "ASK-20", "converge")
    run(path, "bump-attempt", "ASK-20", "converge")
    if read_ledger(path)["ASK-20"]["count"] != 5:
        fail(f"a caller that names no run is charged every time: {read_ledger(path)!r}")
    ok("one worker run charges a ticket once, with the newest reason; the next run charges again")


# --- 11. A BAD INVOCATION EXITS 2, NEVER 1 -----------------------------------
# Codex round 1 on PR #67, finding 2, and the shape it does not name. Exit 1 is
# claim-flag's "already claimed on an earlier run, stay quiet". `claim-flag ASK-1`
# with the flag omitted used to raise IndexError, and an uncaught Python exception
# exits 1 -- so a typo in a call site read as "already paged" and the page was
# dropped for good. Each exit code has to mean exactly one thing.
def case_usage_errors_exit_two(tmp: str) -> None:
    path = os.path.join(tmp, "attempts-usage.json")
    with open(path, "w") as fh:
        json.dump({}, fh)

    for args in (
        ("claim-flag", "ASK-11"),                       # flag omitted
        ("bump-attempt", "ASK-11"),                     # why omitted
        ("bump-attempt", "ASK-11", "why", "run", "extra"),
        ("bump-conflict",),                             # issue omitted
        ("clear-automerge", "ASK-11", "extra"),         # one too many
        ("not-an-op", "ASK-11"),                        # unknown op
    ):
        proc = run(path, *args)
        if proc.returncode == 1:
            fail("THE DEFECT: `%s` exited 1, which is the code for 'already claimed, stay "
                 "quiet'. Six call sites in linear-worker.sh read that as a page already "
                 "sent, so a bad invocation silently drops the page. stderr=%r"
                 % (" ".join(args), proc.stderr))
        if proc.returncode != 2:
            fail(f"`{' '.join(args)}` exited {proc.returncode}, wanted 2 (usage): "
                 f"stderr={proc.stderr!r}")
    if read_ledger(path):
        fail(f"a usage error wrote to the ledger: {read_ledger(path)!r}")
    ok("a bad invocation exits 2 and writes nothing, never 1")


# --- 12. THE DOCUMENTED TIMEOUT IS THE MEASURED ONE --------------------------
# Codex round 1 on PR #67, finding 4. The old budget was a COUNT that everything
# described as a duration, and the two differed by 2.2x. A number in a comment
# that nothing checks drifts from the code the moment either changes; this asserts
# the refusal actually lands inside the budget it advertises.
def case_timeout_is_the_documented_budget(tmp: str) -> None:
    path = os.path.join(tmp, "attempts-budget.json")
    with open(path, "w") as fh:
        json.dump({}, fh)

    budget = 2.0
    env = dict(os.environ)
    env["KIPI_ATTEMPTS_LOCK_TIMEOUT"] = str(budget)
    env.pop("KIPI_ATTEMPTS_LOCK_TRIES", None)

    with lock_held_by_live_process(path + ".lock"):
        started = time.monotonic()
        proc = subprocess.run(
            [sys.executable, str(LEDGER), path, "bump-attempt", "ASK-12", "why"],
            capture_output=True, text=True, env=env,
        )
        elapsed = time.monotonic() - started

    if proc.returncode != 3:
        fail(f"the contended bump exited {proc.returncode}, wanted 3: stderr={proc.stderr!r}")
    if elapsed < budget:
        fail(f"the refusal came back in {elapsed:.1f}s, inside its own {budget}s budget -- it "
             "gave up early, so a holder that was about to finish is not waited out")
    # Generous headroom: one sleep of slop plus interpreter startup. The defect
    # this catches is a budget that is off by a MULTIPLE, which is what a count
    # standing in for a clock produces.
    if elapsed > budget * 2:
        fail(f"THE DEFECT: the documented {budget}s budget took {elapsed:.1f}s. A retry budget "
             "expressed as a count is not a duration -- time.sleep(0.1) costs 212ms on this "
             "kernel, so 100 tries advertised as 10s really took 22.1s")
    ok(f"a contended refusal lands inside the budget it documents ({elapsed:.1f}s of {budget}s)")


# --- 13. AN OS ERROR ON THE WRITE PATH MUST NOT ANSWER 1 ---------------------
# Codex round 2 on PR #67, minor 3. `main` caught `Usage` and `LockUnavailable`
# and nothing else, so an OSError from mkstemp / os.replace / json.dump escaped
# as an uncaught exception -- and Python exits 1 on those. For claim-flag, 1 is
# the ONE code that means "already claimed on a prior run, stay quiet". So a
# write that failed hard read as a page already sent, for a flag no file records,
# which means no later run retires it either. Same silent-drop class as findings
# 2 and 3, arriving through the one door still left open.
#
# The trigger here is constructed (a read-only ledger directory); the natural
# producer is a full disk. That is why the exit code is what gets asserted rather
# than the specific errno -- the point is that EVERY unexpected failure lands on
# 2, not that this one does.
def case_write_failure_is_not_already_claimed(tmp: str) -> None:
    ro_dir = os.path.join(tmp, "readonly-ledger")
    os.mkdir(ro_dir)
    path = os.path.join(ro_dir, "attempts.json")
    with open(path, "w") as fh:
        json.dump({}, fh)
    # PRE-CREATE THE LOCK FILE. Without it the read-only directory stops the run
    # at lock CREATION, which already answers 3 -- so the fixture would pass
    # against an implementation that has none of this handling, testing the lock
    # path instead of the write path. The defect lives after acquisition: flock
    # opens an existing file fine, and `mkstemp` in the same directory is the
    # first thing that cannot proceed.
    open(path + ".lock", "a").close()
    os.chmod(ro_dir, 0o555)          # writable files, unwritable directory
    try:
        proc = subprocess.run(
            [sys.executable, str(LEDGER), path, "claim-flag", "ASK-13", "stuck_paged"],
            capture_output=True, text=True,
        )
    finally:
        os.chmod(ro_dir, 0o755)

    if proc.returncode == 0:
        fail("the failed write answered 0, so the caller pages off a flag no file records")
    if proc.returncode == 1:
        fail("THE DEFECT: the ledger write failed with an OSError and the process exited 1 -- "
             "the same answer as 'already claimed on a prior run'. page_once routes 1 to "
             "'stay quiet', so the page is dropped for a state nothing recorded and no later "
             f"run will retire. stderr tail={proc.stderr.strip().splitlines()[-1:]!r}")

    # And the flag really was not written, which is what makes 1 a lie.
    with open(path) as fh:
        after = json.load(fh)
    if after:
        fail(f"the ledger recorded {after!r} despite the write failing")
    ok(f"a hard write failure exits {proc.returncode}, not 1 ('already claimed'), and records nothing")


# CASES 14 TO 23. A LEDGER THAT CANNOT BE READ IS NEVER OVERWRITTEN (ASK-4143)
# `_mutate` used to set d = {} on ANY read failure, apply the one change, and
# os.replace the result over the file. One unreadable read therefore replaced
# every row with a single row: every attempt count, codex_outage_noted,
# wip_released_pr* and why, for every issue. MAX_ATTEMPTS restarted at 0 and
# linear-sync.py worker_history read every fleet-run ticket as "no history".
# Found in the PR #692 round 2 review (ASK-4111 finding 1).
THREE_ROWS = {
    "ASK-1": {"count": 2, "why": "first two runs failed"},
    "ASK-2": {"count": 1, "codex_outage_noted": True},
    "ASK-3": {"wip_released_pr7": True},
}


def notify_stub(tmp: str) -> tuple:
    """A KIPI_NOTIFY stand-in that records each alert, one line per call.

    Never the real slack-notify.sh: that files a live Linear ticket."""
    log = os.path.join(tmp, "notified.log")
    stub = os.path.join(tmp, "notify-stub.sh")
    # Exits with the code in notify-rc (0 when absent), so a case can make the
    # filing fail and then succeed.
    rcfile = os.path.join(tmp, "notify-rc")
    with open(stub, "w") as fh:
        fh.write('#!/bin/sh\nprintf "%%s\\n" "$1" >> "%s"\nexit "$(cat "%s" 2>/dev/null || echo 0)"\n'
                 % (log, rcfile))
    os.chmod(stub, 0o755)
    return stub, log


def alerts(log: str) -> list:
    try:
        with open(log) as fh:
            return [ln for ln in fh.read().splitlines() if ln]
    except FileNotFoundError:
        return []


def corrupt_copies(path: str) -> list:
    folder = os.path.dirname(path)
    stem = os.path.basename(path) + ".corrupt-"
    return sorted(os.path.join(folder, n) for n in os.listdir(folder)
                  if n.startswith(stem))


def record_of(path: str) -> str:
    """The state held in <ledger>.alerted, "" when there is no record."""
    try:
        with open(path + ".alerted") as fh:
            return fh.read().strip()
    except FileNotFoundError:
        return ""


def rows_in(path: str) -> str:
    """What the ledger holds now, for a failure message."""
    try:
        with open(path) as fh:
            d = json.load(fh)
    except Exception as exc:
        return "unparseable (%s)" % type(exc).__name__
    return "%d row(s): %s" % (len(d), sorted(d)) if isinstance(d, dict) else "a %s" % type(d).__name__


def run_env(path: str, extra: dict, *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["KIPI_ATTEMPTS_LOCK_TRIES"] = "3"
    env.update(extra)
    return subprocess.run([sys.executable, str(LEDGER), path, *args],
                          capture_output=True, text=True, env=env)


def case_corrupt_ledger_is_never_overwritten(tmp: str) -> None:
    folder = os.path.join(tmp, "corrupt")
    os.mkdir(folder)
    path = os.path.join(folder, "attempts.json")
    with open(path, "w") as fh:
        json.dump(THREE_ROWS, fh)
    with open(path, "w") as fh:
        fh.write("{not json")
    stub, log = notify_stub(folder)

    proc = run_env(path, {"KIPI_NOTIFY": stub}, "bump-attempt", "ASK-1", "why")

    with open(path, "rb") as fh:
        raw = fh.read()
    if raw != b"{not json":
        fail("THE DEFECT: bump-attempt read a ledger it could not parse and wrote over it. "
             f"The file now holds {rows_in(path)}; every other row is gone (ASK-4143). "
             f"rc={proc.returncode} stderr={proc.stderr.strip()[-200:]!r}")
    if proc.returncode in (0, 1):
        fail(f"the refused write exited {proc.returncode}, which the caller reads as success "
             "('recorded' or 'already claimed'). Nothing was written, so it must be 2")
    if proc.returncode != 2:
        fail(f"the refused write exited {proc.returncode}, wanted 2 (nothing written, not "
             f"contention): stderr={proc.stderr!r}")
    copies = corrupt_copies(path)
    if len(copies) != 1:
        fail(f"wanted exactly one {os.path.basename(path)}.corrupt-<stamp> copy, found {copies}")
    with open(copies[0], "rb") as fh:
        if fh.read() != b"{not json":
            fail(f"the copy at {copies[0]} does not hold the bad bytes it was made to keep")
    if "cannot be parsed" not in proc.stderr or copies[0] not in proc.stderr:
        fail("the refusal must say why and where the bad bytes are kept, so the caller's log "
             f"carries the reason: stderr={proc.stderr!r}")
    sent = alerts(log)
    if len(sent) != 1 or path not in sent[0] or copies[0] not in sent[0]:
        fail(f"wanted one alert naming the ledger and its copy, got {sent!r}")
    if record_of(path) != "corrupt " + copies[0]:
        fail(f"the alert filed (stub exit 0) and its record reads {record_of(path)!r}")

    # ONCE. The worker runs every 15 minutes; a copy and an alert per run would
    # fill the folder and the alert lane with one fact.
    again = run_env(path, {"KIPI_NOTIFY": stub}, "claim-flag", "ASK-2", "stuck_paged")
    if again.returncode != 2:
        fail(f"the second refused write exited {again.returncode}, wanted 2: {again.stderr!r}")
    if corrupt_copies(path) != copies:
        fail(f"the same bad bytes were copied aside twice: {corrupt_copies(path)}")
    if len(alerts(log)) != 1:
        fail(f"the same corruption alerted twice: {alerts(log)!r}")
    if copies[0] not in again.stderr:
        fail(f"a repeat refusal must still name the kept copy: {again.stderr!r}")
    with open(path, "rb") as fh:
        if fh.read() != b"{not json":
            fail("the second write overwrote the corrupt ledger")
    ok("a ledger that cannot be parsed is left as it is, copied aside once, alerted once, exit 2")


def case_non_object_ledger_is_refused(tmp: str) -> None:
    folder = os.path.join(tmp, "non-object")
    os.mkdir(folder)
    path = os.path.join(folder, "attempts.json")
    with open(path, "w") as fh:
        fh.write("[1, 2]")
    stub, log = notify_stub(folder)

    proc = run_env(path, {"KIPI_NOTIFY": stub}, "bump-drift", "ASK-4")

    with open(path) as fh:
        if fh.read() != "[1, 2]":
            fail(f"THE DEFECT: a ledger that is valid JSON but not an object was overwritten; "
                 f"it now holds {rows_in(path)}")
    if proc.returncode != 2:
        fail(f"wanted exit 2, got {proc.returncode}: {proc.stderr!r}")
    if len(corrupt_copies(path)) != 1 or len(alerts(log)) != 1:
        fail(f"wanted one copy and one alert, got {corrupt_copies(path)} and {alerts(log)!r}")
    ok("a ledger that parses to a non-object is refused the same way")


def case_unreadable_ledger_is_never_overwritten(tmp: str) -> None:
    """The literal title of ASK-4143: ONE READ FAILS. No parse error at all.

    A ledger the process may not read is replaced the same way an unparseable one
    is. Nothing can be copied (the bytes cannot be read), so nothing is. It is
    alerted once per episode (PR #709 round 1, minor 2): a permission fault
    persists, and silence would be a permanent refusal with nothing filed.
    """
    if os.geteuid() == 0:
        ok("unreadable-ledger case skipped: root reads a 000 file")
        return
    folder = os.path.join(tmp, "unreadable")
    os.mkdir(folder)
    path = os.path.join(folder, "attempts.json")
    key = path + ".alerted"
    with open(path, "w") as fh:
        json.dump(THREE_ROWS, fh)
    stub, log = notify_stub(folder)

    def refused_twice() -> subprocess.CompletedProcess:
        os.chmod(path, 0o000)
        try:
            first = run_env(path, {"KIPI_NOTIFY": stub}, "bump-attempt", "ASK-1", "why")
            run_env(path, {"KIPI_NOTIFY": stub}, "claim-flag", "ASK-2", "stuck_paged")
        finally:
            os.chmod(path, 0o600)
        return first

    proc = refused_twice()
    if rows_in(path) != rows_in_dict(THREE_ROWS):
        fail("THE DEFECT: one failed read of the ledger replaced it. It now holds "
             f"{rows_in(path)}, it held {rows_in_dict(THREE_ROWS)}. rc={proc.returncode}")
    if proc.returncode != 2:
        fail(f"wanted exit 2, got {proc.returncode}: {proc.stderr!r}")
    if "could not be read" not in proc.stderr:
        fail(f"the refusal must say the read failed: {proc.stderr!r}")
    if corrupt_copies(path):
        fail(f"an unreadable file has no bytes to keep; got {corrupt_copies(path)}")
    sent = alerts(log)
    if len(sent) != 1 or path not in sent[0] or "unreadable" not in sent[0]:
        fail(f"two refused writes on an unreadable ledger wanted ONE alert naming it, got {sent!r}")
    if not os.path.exists(key):
        fail(f"the filed alert left no record at {key}")
    # And it is not a wedge: once the file reads again, the write goes through,
    # and the record is cleared so the next episode is heard.
    after = run_env(path, {"KIPI_NOTIFY": stub}, "bump-attempt", "ASK-1", "why")
    if after.returncode != 0 or read_ledger(path).get("ASK-1", {}).get("count") != 3:
        fail(f"the next readable run must count: rc={after.returncode} {rows_in(path)}")
    if set(read_ledger(path)) != set(THREE_ROWS):
        fail(f"the recovered write lost rows: {rows_in(path)}")
    if os.path.exists(key):
        fail("a good read did not clear the unreadable record, so the next episode is silent")
    refused_twice()
    if len(alerts(log)) != 2:
        fail(f"a second unreadable episode must alert again, once: {alerts(log)!r}")
    ok("an unreadable ledger keeps every row, alerts once per episode, and the next readable run counts")


def case_failed_alert_is_retried(tmp: str) -> None:
    """PR #709 round 1, major: ONCE means FILED, not attempted.

    The first cut keyed the alert on the copy existing. One failed filing then
    suppressed every later try, so a corrupt ledger could block every cap with
    nothing filed. slack-notify.sh exits 3 with no Linear key, which persists.
    """
    folder = os.path.join(tmp, "alert-retry")
    os.mkdir(folder)
    path = os.path.join(folder, "attempts.json")
    with open(path, "w") as fh:
        fh.write("{not json")
    stub, log = notify_stub(folder)
    rcfile = os.path.join(folder, "notify-rc")
    with open(rcfile, "w") as fh:
        fh.write("3")
    env = {"KIPI_NOTIFY": stub}

    one = run_env(path, env, "bump-attempt", "ASK-1", "why")
    two = run_env(path, env, "bump-attempt", "ASK-1", "why")
    if len(alerts(log)) != 2:
        fail(f"THE DEFECT: the alert failed once and was never tried again: {len(alerts(log))} "
             "attempt(s) over two refused writes")
    if "did not file (3)" not in one.stderr or "did not file (3)" not in two.stderr:
        fail(f"a failed filing must say so: {one.stderr!r} {two.stderr!r}")
    copies = corrupt_copies(path)
    if len(copies) != 1 or record_of(path):
        fail(f"a failed filing must leave one copy and no alerted record: {os.listdir(folder)}")

    with open(rcfile, "w") as fh:
        fh.write("0")
    run_env(path, env, "bump-attempt", "ASK-1", "why")
    run_env(path, env, "bump-attempt", "ASK-1", "why")
    if len(alerts(log)) != 3:
        fail(f"once it files, it must stop: wanted 3 attempts in all, got {len(alerts(log))}")
    if record_of(path) != "corrupt " + copies[0]:
        fail(f"the alert filed and its record reads {record_of(path)!r}")
    ok("a failed alert is tried again on the next refused write, and stops once it files")


def case_bare_binary_stub_works(tmp: str) -> None:
    """PR #709 round 1, minor 3: KIPI_NOTIFY=/usr/bin/true is the fleet's stub.

    `bash /usr/bin/true` exits 126, so a stubbed suite printed a lost alert."""
    folder = os.path.join(tmp, "true-stub")
    os.mkdir(folder)
    path = os.path.join(folder, "attempts.json")
    with open(path, "w") as fh:
        fh.write("{not json")
    proc = run_env(path, {"KIPI_NOTIFY": "/usr/bin/true"}, "bump-attempt", "ASK-1", "why")
    if proc.returncode != 2:
        fail(f"wanted exit 2, got {proc.returncode}: {proc.stderr!r}")
    if "did not file" in proc.stderr:
        fail(f"KIPI_NOTIFY=/usr/bin/true must file cleanly: {proc.stderr!r}")
    copies = corrupt_copies(path)
    if len(copies) != 1 or record_of(path) != "corrupt " + copies[0]:
        fail(f"wanted one copy with an alerted record: {os.listdir(folder)}")
    ok("KIPI_NOTIFY=/usr/bin/true files the alert cleanly")


def case_recovery_during_filing_is_not_overwritten(tmp: str) -> None:
    """PR #709 round 2, major: a recovery that lands mid-filing must stick.

    The notifier stub plays the second worker. While run A is still "filing",
    the fault is fixed and worker B writes through the ledger fine, which
    clears the record. Round 2 wrote A's record after that anyway, so the NEXT
    episode of the same fault filed nothing.
    """
    if os.geteuid() == 0:
        ok("recovery-during-filing case skipped: root reads a 000 file")
        return
    folder = os.path.join(tmp, "mid-filing")
    os.mkdir(folder)
    path = os.path.join(folder, "attempts.json")
    with open(path, "w") as fh:
        json.dump(THREE_ROWS, fh)
    log = os.path.join(folder, "notified.log")
    stub = os.path.join(folder, "notify-fixes-then-b-writes.sh")
    with open(stub, "w") as fh:
        fh.write('#!/bin/sh\nprintf "%%s\\n" "$1" >> "%s"\n'
                 'chmod 600 "%s"\n'
                 '"%s" "%s" "%s" claim-flag ASK-9 b_wrote >/dev/null 2>&1\n'
                 'exit 0\n' % (log, path, sys.executable, LEDGER, path))
    os.chmod(stub, 0o755)

    os.chmod(path, 0o000)
    try:
        run_env(path, {"KIPI_NOTIFY": stub}, "bump-attempt", "ASK-1", "why")
    finally:
        os.chmod(path, 0o600)
    if not read_ledger(path).get("ASK-9", {}).get("b_wrote"):
        fail(f"fixture: worker B's write inside the filing did not land: {rows_in(path)}")
    if record_of(path):
        fail(f"THE DEFECT: the episode ended during the filing and its record was written "
             f"anyway ({record_of(path)!r}), so the next episode is silent")

    os.chmod(path, 0o000)
    try:
        run_env(path, {"KIPI_NOTIFY": stub}, "bump-attempt", "ASK-1", "why")
    finally:
        os.chmod(path, 0o600)
    if len(alerts(log)) != 2:
        fail(f"a second episode after a mid-filing recovery must alert: {alerts(log)!r}")
    ok("a recovery that lands while an alert is filing is not overwritten; the next episode alerts")


def case_repeat_corruption_after_repair_alerts_again(tmp: str) -> None:
    """PR #709 round 2, minor: the same bytes landing again after a repair.

    They match the kept copy, so round 2 found that copy's old record and filed
    nothing. A restore or a sync-conflict copy can re-land identical bytes."""
    folder = os.path.join(tmp, "repeat-bytes")
    os.mkdir(folder)
    path = os.path.join(folder, "attempts.json")
    stub, log = notify_stub(folder)
    env = {"KIPI_NOTIFY": stub}
    with open(path, "w") as fh:
        fh.write("[]")
    run_env(path, env, "bump-attempt", "ASK-1", "why")
    with open(path, "w") as fh:
        json.dump(THREE_ROWS, fh)
    fixed = run_env(path, env, "bump-attempt", "ASK-1", "why")
    if fixed.returncode != 0 or record_of(path):
        fail(f"a good write must succeed and clear the record: rc={fixed.returncode} "
             f"record={record_of(path)!r}")
    with open(path, "w") as fh:
        fh.write("[]")
    run_env(path, env, "bump-attempt", "ASK-1", "why")
    run_env(path, env, "bump-attempt", "ASK-1", "why")
    if len(alerts(log)) != 2:
        fail(f"THE DEFECT: the same corruption after a repair is a new episode and must alert "
             f"once more: {len(alerts(log))} alert(s) in all")
    if len(corrupt_copies(path)) != 1:
        fail(f"identical bytes must still be kept once: {corrupt_copies(path)}")
    ok("the same corrupt bytes after a repair alert again, and are still kept once")


def case_uncopyable_corruption_alerts(tmp: str) -> None:
    """PR #709 round 2, minor: no copy is still an alert.

    A folder that takes no new file (a full disk in production) made the copy
    fail, and that branch carried no alert identity, so every write was refused
    with nothing filed. The lock file is pre-created, as it always is live."""
    if os.geteuid() == 0:
        ok("uncopyable case skipped: root writes a 555 folder")
        return
    folder = os.path.join(tmp, "uncopyable")
    os.mkdir(folder)
    path = os.path.join(folder, "attempts.json")
    with open(path, "w") as fh:
        fh.write("[]")
    open(path + ".lock", "a").close()
    side = os.path.join(tmp, "uncopyable-notify")  # the log lives outside the 555 folder
    os.mkdir(side)
    stub, log = notify_stub(side)
    os.chmod(folder, 0o555)
    try:
        procs = [run_env(path, {"KIPI_NOTIFY": stub}, "bump-attempt", "ASK-1", "why")
                 for _ in range(2)]
    finally:
        os.chmod(folder, 0o755)
    with open(path) as fh:
        if fh.read() != "[]":
            fail("the uncopyable corrupt ledger was overwritten")
    if any(p.returncode != 2 for p in procs):
        fail(f"wanted exit 2 twice: {[p.returncode for p in procs]}")
    sent = alerts(log)
    if not sent:
        fail("THE DEFECT: a corrupt ledger that could not be copied refused every write "
             "and filed nothing")
    if path not in sent[0] or "corrupt-uncopied" not in sent[0]:
        fail(f"the alert must name the ledger and the uncopied state: {sent[0]!r}")
    ok("a corrupt ledger that cannot be copied aside still files its alert")


def rows_in_dict(d: dict) -> str:
    return "%d row(s): %s" % (len(d), sorted(d))


def case_absent_ledger_is_a_first_run(tmp: str) -> None:
    """The guard against an over-strict fix: no file is a first run, not a fault."""
    folder = os.path.join(tmp, "absent")
    os.mkdir(folder)
    path = os.path.join(folder, "attempts.json")
    stub, log = notify_stub(folder)
    proc = run_env(path, {"KIPI_NOTIFY": stub}, "bump-attempt", "ASK-5", "first")
    if proc.returncode != 0:
        fail(f"a first run with no ledger must write: rc={proc.returncode} {proc.stderr!r}")
    if read_ledger(path).get("ASK-5", {}).get("count") != 1:
        fail(f"the first-run write did not land: {rows_in(path)}")
    if corrupt_copies(path) or alerts(log):
        fail(f"an absent ledger is not corrupt: {corrupt_copies(path)} {alerts(log)!r}")
    ok("an absent ledger is a first run: the write goes on, nothing is copied or alerted")


def case_no_live_alert_under_test(tmp: str) -> None:
    """A test that forgets KIPI_NOTIFY never reaches the live alert path.

    Same class as ASK-4052 and the 2026-08-01 slack-notify scar: a guard that
    lives in each test protects only the tests someone remembered. The loopback
    Linear URL is a second fence: if this guard ever broke, slack-notify.sh
    would refuse the call as a fixture run rather than file a live ticket.
    """
    folder = os.path.join(tmp, "under-test")
    os.mkdir(folder)
    path = os.path.join(folder, "attempts.json")
    with open(path, "w") as fh:
        fh.write("{not json")
    extra = {"KIPI_TEST": "1", "KIPI_NOTIFY": "",
             "KIPI_LINEAR_API_URL": "http://127.0.0.1:9/graphql"}
    proc = run_env(path, extra, "bump-attempt", "ASK-6", "why")
    if proc.returncode != 2:
        fail(f"wanted exit 2, got {proc.returncode}: {proc.stderr!r}")
    if "not sent under a test" not in proc.stderr:
        fail(f"under a test with no KIPI_NOTIFY the alert must be skipped and say so: "
             f"{proc.stderr!r}")
    ok("under a test with no KIPI_NOTIFY stub, the corrupt-ledger alert is skipped, not sent")


def main() -> int:
    print("test-attempts-ledger: the lock around the attempts counter (ASK-286)")
    with tempfile.TemporaryDirectory() as tmp:
        case_timeout_does_not_proceed(tmp)
        case_claim_flag_timeout(tmp)
        case_release_checks_ownership(tmp)
        case_corpse_lock(tmp)
        case_pre_flock_leftovers(tmp)
        case_lock_file_is_never_unlinked(tmp)
        case_live_pid_that_never_held_it(tmp)
        case_holder_death_releases(tmp)
        case_lock_taken_is_the_lock_at_the_path(tmp)
        case_ops_round_trip(tmp)
        case_one_charge_per_worker_run(tmp)
        case_usage_errors_exit_two(tmp)
        case_timeout_is_the_documented_budget(tmp)
        case_write_failure_is_not_already_claimed(tmp)
        case_corrupt_ledger_is_never_overwritten(tmp)
        case_non_object_ledger_is_refused(tmp)
        case_unreadable_ledger_is_never_overwritten(tmp)
        case_absent_ledger_is_a_first_run(tmp)
        case_no_live_alert_under_test(tmp)
        case_failed_alert_is_retried(tmp)
        case_bare_binary_stub_works(tmp)
        case_recovery_during_filing_is_not_overwritten(tmp)
        case_repeat_corruption_after_repair_alerts_again(tmp)
        case_uncopyable_corruption_alerts(tmp)
    print(f"PASS ({PASSED} cases)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
