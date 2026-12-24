#!/usr/bin/env python3
"""THE single writer of linear-worker-attempts.json.

WHY THIS FILE EXISTS (codex round 5 on PR #47, major).

The ledger holds four independent budgets keyed per issue -- `count` (failed
attempts), `conflict_rounds`, `drift_rounds`, and the one-shot `*_paged` flags.
Six shell functions each shelled out to their own inline python doing an
unsynchronised read-modify-write. Two workers finishing together both read the
same dict and one update vanished, so an issue could exceed a cap and keep being
dispatched -- the exact runaway the caps exist to stop. sp-53b02cc4 recorded the
shape; nothing had fixed it.

Round 4 put a lock inside `bump_attempt` only, and I claimed in the commit
message that fixing "the shared helper" fixed all of them. That was wrong:
bump_attempt is one of six, and the other five kept racing on the same file.
Codex caught the claim. Hence ONE writer, here, rather than six copies of a lock
-- six copies of a lock is just the original defect with more places to drift.

THE LOCK WAS WORSE THAN NO LOCK (ASK-286, sp-626e9452). It used to PROCEED on
timeout -- break out of the retry loop and enter the transaction holding nothing
-- and its release removed the lock BY PATH. Together: a run that times out
believes it is serialized, walks in, and on the way out deletes the live lock of
the run that actually holds it. Both runs are then inside one read-decide-write,
which is precisely what this file exists to stop. It also propagated: on
2026-08-02 an agent was told to reuse an in-repo lock rather than invent a
fourth, copied THIS one including both defects, and cited the source as
justification. Citing a pattern is not verifying it.

WHY fcntl.flock AND NOT A TOKEN FILE (codex round 1 on PR #67, findings 1 + 3).
The first fix here back-ported converge.sh `receipt_transaction`: a token written
into a file, published with os.link, released only if it still carried this run's
token, and broken when the pid it named was not running. That is the right shape
FOR BASH, where converge.sh lives -- macOS ships no flock(1) BINARY, so a shell
script genuinely has to hand-roll one. It is the wrong shape here, and the
docstring that justified it with a flat "macOS ships no flock" was simply false:
this is Python, `fcntl.flock` works on both kernels this fleet runs on, and
`session_recall.py` was already using it a few files away.

Keeping the hand-rolled version cost three separate defects, all of them the
mechanism rather than the tuning:

  1. LIVENESS BY PID ANSWERS THE WRONG QUESTION. It asks "is some process with
     this number running", not "is that process holding this lock". Pids wrap, so
     a leftover lock eventually names a pid an unrelated live process now has --
     and is then honoured forever. The attempts counter freezes, no issue reaches
     MAX_ATTEMPTS, no issue reaches STUCK, and no human is paged. Silent and
     permanent, which is the failure class this ledger exists to kill. Every
     alternative is another heuristic with its own hole: an age cap breaks a slow
     holder and trusts the clock.
  2. RELEASE-BY-OWNER, ATOMIC PUBLISH, AND CORPSE-BREAKING ARE ~90 LINES OF
     HEURISTIC standing in for something the kernel already guarantees.

flock erases both. The lock is the open file description, so the kernel releases
it on close AND on process death: a dead holder blocks nothing, with no pid to
guess at and no timer to trust.

FINDING 4 IS A THIRD DEFECT AND IT IS NOT THE MECHANISM -- the retry budget was a
COUNT PRETENDING TO BE A CLOCK. `LOCK_TRIES=100` x `LOCK_SLEEP=0.1` was
documented as "the production 10s timeout" and measured 22.1s. The first guess,
that the 100 mkstemp/link/unlink publish attempts were the overhead, was wrong:

  $ python3 -c "import time; t=time.time()
  > [time.sleep(0.1) for _ in range(100)]; print(time.time()-t)"
  21.2

`time.sleep(0.1)` costs 212ms on this kernel, so the sleeps alone were 21.2s of
the 22.1. A count cannot express a duration on a kernel whose sleeps do not keep
to their argument, and switching mechanism would not have changed that by one
second. So the budget is a wall-clock DEADLINE now, and the number in the comment
is enforced rather than asserted. LOCK_TRIES survives as a second cap, because
the suite needs a way to make the contended path sub-second.

THE INVARIANTS, and where each now lives:

  1. A TIMEOUT RETURNS FAILURE -- still enforced here, in `_mutate`. The caller
     does no work and says so. A skipped increment is recoverable: the next
     scheduled run retries, and the run that DID hold the lock is counting. Two
     runs inside one read-decide-write is not recoverable.
  2. A RELEASE ONLY EVER DROPS THIS RUN'S OWN HOLD -- the kernel's, by
     construction. There is no path to release someone else's.
  3. THE LOCK NEVER EXISTS UN-ATTRIBUTABLE -- the kernel's. The lock IS the open
     file description; an empty or leftover lock FILE holds nothing.
  4. A DEAD OWNER NEVER WEDGES A WRITE -- the kernel's. No corpse can exist.

THE ONE WAY A FILE LOCK CAN STILL BE DEFEATED is two runs holding locks on two
different inodes at the same path, which is why this file NEVER UNLINKS THE LOCK.
A leftover zero-byte `.lock` is inert -- it carries no state, and the next run
locks the same inode. A pre-ASK-286 worker still breaks locks by unlinking, so
during a fleet rollout one can replace the file this run is holding; `_take_lock`
therefore re-checks that the inode it locked is still the inode at the path, and
retries on the live one if not.

CONCURRENCY, the other half. The write is temp-then-os.replace so a crash
mid-write cannot leave a truncated ledger, which would read as `{}` and silently
reset every budget in the file.

EXIT CODES, one meaning each (codex round 1 on PR #67, finding 2). Six call sites
in linear-worker.sh route on these, so an exit that means two things silently
drops a page:

  0  the op succeeded. For claim-flag: claimed HERE, first time -- go page.
  1  claim-flag ONLY: already claimed on an earlier run -- stay quiet.
  2  NOTHING WAS WRITTEN, and the cause is not contention. Three populations:
     a usage error (unknown op, wrong arity); a ledger that exists but cannot
     be read, parsed, or used as an object, which is never written over
     (ASK-4143, see _read_for_write); and, since the round-3
     catch-all in main(), ANY unanticipated failure, e.g. an OSError from
     mkstemp / os.replace / json.dump on a full or read-only filesystem.
  3  NOTHING WAS WRITTEN because the lock could not be taken.
  4  claim-flag-uncapped ONLY: converge already gave up on this issue (parked).
  5  NOTHING WAS WRITTEN because a test aimed the write at the live ledger
     (PYTEST_CURRENT_TEST or KIPI_TEST=1 set, ASK-4052). The fix is in the test:
     set KIPI_STATE_DIR. Production sets neither variable, so it never sees 5.

READ 2 AS OPEN-ENDED, NOT AS "a typo in a call site" (codex round 4, minor).
This line used to say only "usage error", which reads as a bounded, transient,
fix-the-invocation class -- and linear-worker.sh's page_once cited that reading
to justify paging anyway on 2 and 3, calling it "bounded". It is not bounded.
A read-only filesystem exits 2 on every run forever, so the caller's page fired
on every run forever, and at the stuck call site that page is a permanent Linear
comment. The catch-all is still right (see main(): the safe default for the
unanticipated is the code that says NOTHING WAS WRITTEN, never 1). What was
wrong was a doc that undersold what it covers, so keep this description as wide
as the except clause actually is.

The difference callers act on is not 2-vs-3 but WHETHER A LATER RUN RECOVERS:
3 leaves the flag unclaimed and the lock frees in milliseconds, so the next run
claims and pages. 2 can persist indefinitely, so no later run claims or pages
either.

Arity is validated up front for exactly this reason: `claim-flag ASK-1` with the
flag omitted used to raise IndexError and exit 1, and 1 is the one code that
tells the caller to stay quiet. A crash that reads as "already paged" is the
silent stall wearing the mechanism built to prevent it.
"""
import fcntl
import hashlib
import json
import os
import pwd
import subprocess
import sys
import tempfile
import time
import traceback

# TWO CAPS, whichever comes first. LOCK_TIMEOUT is what a caller actually cares
# about -- "how long before this refuses" -- and it is measured, so it stays true
# no matter what a sleep really costs. LOCK_TRIES only bounds the iteration count
# so a wedged clock cannot spin; it is overridable ONLY so the suite can make the
# contended path sub-second. Production sets neither, same posture as converge.sh's
# KIPI_RECEIPT_LOCK_TRIES.
LOCK_TIMEOUT = float(os.environ.get("KIPI_ATTEMPTS_LOCK_TIMEOUT") or 10.0)
LOCK_TRIES = int(os.environ.get("KIPI_ATTEMPTS_LOCK_TRIES") or 1000)
LOCK_SLEEP = 0.1


class LockUnavailable(Exception):
    """The lock could not be taken. NEVER swallowed: the caller writes nothing."""


class RefusedUnderTest(Exception):
    """A test aimed a write at the live ledger. Exit 5, nothing written."""


# A TEST NEVER WRITES THE LIVE LEDGER (ASK-4052). Measured 2026-11-08: a ported
# probe suite (PR #668) forgot KIPI_STATE_DIR and wrote real capouts for ASK-903
# and ASK-908 into ~/.config/kipi/linear-worker-attempts.json; they would have
# climbed the cap ladder that night. The class is any test that forgets the
# variable, so the refusal is here, in the one writer, not in each test.
#
# "Under a test" is PYTEST_CURRENT_TEST (pytest sets it) or KIPI_TEST=1 (the shell
# suites get it from capability-gate.py run_tests). "Live" is the ledger under this
# process's HOME AND the one under the account's real home: a test that points HOME
# at a temp folder and still forgets KIPI_STATE_DIR is refused too, so the fix it
# is told to make is the one that holds (set KIPI_STATE_DIR). Reads stay allowed.
LEDGER_NAME = "linear-worker-attempts.json"


def _under_test():
    return bool(os.environ.get("PYTEST_CURRENT_TEST")) or os.environ.get("KIPI_TEST") == "1"


def _live_paths():
    homes = {os.path.expanduser("~")}
    try:
        homes.add(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        pass
    return {os.path.realpath(os.path.join(h, ".config", "kipi", LEDGER_NAME)) for h in homes}


def refuse_live_write_under_test(path):
    if _under_test() and os.path.realpath(path) in _live_paths():
        raise RefusedUnderTest(
            "refused: %s is the live ledger and this process runs under a test "
            "(PYTEST_CURRENT_TEST or KIPI_TEST=1). Set KIPI_STATE_DIR to a temp folder "
            "in the test. Nothing was written." % path)


class Usage(Exception):
    """Wrong op or wrong arity. Exits 2, never 1: see the exit-code table above."""


class LedgerUnusable(Exception):
    """The ledger exists and cannot be used as a dict. Exit 2, nothing written.

    `copy` is where its bytes are kept (None when they could not be read or
    copied). `state` names the fault for the alert record: two refusals with the
    same state are one episode, owed one alert.
    """

    def __init__(self, msg, state, copy=None):
        Exception.__init__(self, msg)
        self.state = state
        self.copy = copy


def _alert_record(path):
    """<ledger>.alerted: holds the state of the episode whose alert was FILED.

    ONE RECORD PER LEDGER, cleared by any good read (PR #709 round 2). Round 2
    kept a record per corrupt copy plus one for unreadable, and only the
    unreadable one was ever cleared, so the same bytes landing again after a
    repair matched the old copy, found its old record, and filed nothing.
    """
    return path + ".alerted"


def _clear_alert_record(path):
    """The ledger reads again: the episode is over, and the next one is heard."""
    record = _alert_record(path)
    if os.path.exists(record):
        try:
            os.unlink(record)
        except OSError:
            pass


def _keep_corrupt_copy(path, raw):
    """Copy the bad bytes to <ledger>.corrupt-<UTC stamp> ONCE; return its path.

    ONCE PER DISTINCT CONTENT. The worker writes every 15 minutes and every write
    is refused while the file stays bad, so a copy per refusal would fill the
    folder with one fact. A sibling copy holding the same bytes means this
    corruption is already kept. Runs under the ledger lock, and nothing else
    writes these names, so the check and the create cannot race.
    """
    parent = os.path.dirname(path) or "."
    stem = os.path.basename(path) + ".corrupt-"
    for name in sorted(os.listdir(parent)):
        if not name.startswith(stem):
            continue
        kept = os.path.join(parent, name)
        try:
            with open(kept, "rb") as fh:
                if fh.read() == raw:
                    return kept
        except OSError:
            continue
    base = os.path.join(parent, stem + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
    for n in range(100):
        target = base if n == 0 else "%s-%d" % (base, n)
        try:
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(raw)
        except Exception:
            try:
                os.unlink(target)
            except OSError:
                pass
            raise
        return target
    raise OSError("no free %s.corrupt-* name after 100 tries" % path)


def _read_for_write(path):
    """The ledger as a dict, {} when absent, else LedgerUnusable. NEVER {} on a fault.

    THE WIPE (ASK-4143, PR #692 round 2 review). This read used to end in
    `except Exception: d = {}` plus `if not isinstance(d, dict): d = {}`. The
    caller then applied ONE change and os.replace'd the result over the file, so a
    single failed read replaced every row with one row: each issue's attempt
    count, codex_outage_noted, wip_released_pr* and why. MAX_ATTEMPTS restarted
    at 0 for the whole fleet, and linear-sync.py worker_history read every
    fleet-run ticket as "no worker history". Measured on main with a 3-row
    fixture: one bump-attempt over `{not json` exited 0 and left 1 row.

    Only an ABSENT file is a first run. A file that exists and cannot be read,
    parsed, or used as an object is never written over: the write is refused,
    and the bad bytes are copied aside once so the recovery needs no one to
    find them.
    """
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except FileNotFoundError:
        _clear_alert_record(path)
        return {}
    except OSError as exc:
        # A failed READ, not bad content: there are no bytes to keep. A one-off
        # read error clears on the next run, but a permission or ownership fault
        # refuses every write until it is fixed, so it is alerted too (PR #709
        # round 1, minor 2).
        raise LedgerUnusable(
            "the ledger at %s could not be read (%s: %s). It is never written over "
            "on a failed read (ASK-4143); nothing was written. A one-off read error "
            "clears on the next run; a permission or ownership fault refuses every "
            "write until it is fixed." % (path, type(exc).__name__, exc),
            state="unreadable")
    try:
        d = json.loads(raw)
        why = None if isinstance(d, dict) else "it is a JSON %s, not an object" % type(d).__name__
    except ValueError as exc:
        why = "%s: %s" % (type(exc).__name__, str(exc)[:120])
    if why is None:
        _clear_alert_record(path)
        return d
    try:
        copy = _keep_corrupt_copy(path, raw)
    except OSError as exc:
        # NO COPY IS STILL AN ALERT (PR #709 round 2, minor): this branch used to
        # carry no alert identity, so a full disk refused every write forever
        # and filed nothing. Keyed on the bytes, so a different corruption that
        # also cannot be copied is a new episode.
        raise LedgerUnusable(
            "the ledger at %s cannot be parsed (%s), and copying it aside failed (%s). "
            "It is left as it is; nothing was written, and the next run tries the copy "
            "again." % (path, why, exc),
            state="corrupt-uncopied %s" % hashlib.sha256(raw).hexdigest()[:16])
    raise LedgerUnusable(
        "the ledger at %s cannot be parsed (%s). It is never overwritten (ASK-4143); "
        "nothing was written. Its bytes are kept at %s. Writes resume once %s parses "
        "again, or once it is moved out of the way (a fresh ledger then starts)."
        % (path, why, copy, path), state="corrupt %s" % copy, copy=copy)


def _record_alert(path, state):
    """Write the record that `state`'s alert filed, UNDER THE LEDGER LOCK.

    WHY THE LOCK AND THE RE-READ (PR #709 round 2, major). The filing runs
    outside the lock, because a 120s subprocess inside the transaction would
    stall every writer. Round 2 then wrote the record outside it too, while a
    good read cleared it inside. A recovery that landed during the filing
    (another worker writing fine) cleared nothing, the record was written after,
    and the NEXT episode of the same fault was silent: every cap reading 0 and
    nothing in Sana's queue. Now the record is written only by a run that holds
    the lock and still sees the same fault, so clear and write are serialized
    like every other state change in this file.
    """
    fh = _take_lock(path + ".lock")
    if fh is None:
        sys.stderr.write("attempts-ledger: the alert filed, but the lock was busy so it is "
                         "not recorded; the next refused write files again\n")
        return
    try:
        try:
            _read_for_write(path)
            return                  # it reads again: the episode ended mid-filing
        except LedgerUnusable as now:
            if now.state != state:
                return              # a different fault: its own refusal alerts
        record = _alert_record(path)
        parent = os.path.dirname(path) or "."
        fd, tmp = tempfile.mkstemp(dir=parent)
        try:
            with os.fdopen(fd, "w") as out:
                out.write(state + "\n")
            os.replace(tmp, record)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except Exception as err:
        sys.stderr.write("attempts-ledger: the alert filed, but its record could not be "
                         "written (%s); the next refused write files again\n" % err)
    finally:
        _drop_lock(fh)


def _alert_unusable(path, exc):
    """File the ONE alert a refused ledger episode is owed. Outside the lock.

    THE CONSUMER, because the callers do not all have one. linear-worker.sh
    bump_attempt ignores the exit code and only page_once routes 2 to an alert,
    so a refused ledger could block every attempt count with nothing filed.
    The refusal is decided here, so the alert is sent here: slack-notify.sh files
    a Sana ticket and linear-alert-triage.py takes it.

    ONCE MEANS FILED, NOT ATTEMPTED (PR #709 round 1, major). The first cut keyed
    "once" on the corrupt copy existing, and the copy is made before the alert
    runs. One failed filing (slack-notify.sh exits 3 when no Linear key is set,
    a setup state that persists) then suppressed every later try. The record is
    written only after the notifier exits 0; until then each refused write tries
    again. Two refusals racing past the missing record can both file:
    alert-to-linear.py strips paths before it fingerprints, so the repeat folds
    into the open ticket.

    A test never reaches the live alert path (same class as ASK-4052): under
    KIPI_TEST=1 or pytest, only an explicit KIPI_NOTIFY stub is called.
    """
    try:
        with open(_alert_record(path)) as fh:
            if fh.read().strip() == exc.state:
                return
    except OSError:
        pass
    notify = os.environ.get("KIPI_NOTIFY") or ""
    if not notify:
        if _under_test():
            sys.stderr.write("attempts-ledger: refused-ledger alert not sent under a test "
                             "(set KIPI_NOTIFY to a stub to see it)\n")
            return
        notify = os.path.join(os.path.dirname(os.path.abspath(__file__)), "slack-notify.sh")
    fix = ("restore read and write access for the account the fleet runs as"
           if exc.state == "unreadable" else
           "repair the JSON in place%s, or move %s out of the way so the next write "
           "starts a fresh ledger" % (" from %s" % exc.copy if exc.copy else "", path))
    msg = ("attempts ledger refused (%s): every attempt count, cap and once-only flag "
           "write to %s is refused until it is fixed (ASK-4143). %s "
           "linear-alert-triage.py takes this ticket. Fix: %s."
           % (exc.state.split(" ")[0], path, exc, fix))
    # EXEC THE NOTIFIER, never `bash <notify>` (PR #709 round 1, minor 3): the
    # fleet's stub value is /usr/bin/true, which bash cannot run (exit 126), so a
    # stubbed suite read as a lost alert. slack-notify.sh has a shebang.
    try:
        rc = subprocess.run([notify, msg], capture_output=True, text=True,
                            timeout=120).returncode
    except Exception as err:
        rc = "%s" % type(err).__name__
    if rc != 0:
        sys.stderr.write("attempts-ledger: the refused-ledger alert did not file (%s); the "
                         "next refused write tries again\n" % rc)
        return
    _record_alert(path, exc.state)


def _same_file(fh, lock):
    """True when the handle we locked is still the file at `lock`.

    Holding a lock on an inode that has been unlinked out from under us means
    holding nothing anyone else can see -- the exact two-inodes-one-path race
    that makes a file lock useless.
    """
    try:
        live = os.stat(lock)
    except OSError:
        return False
    held = os.fstat(fh.fileno())
    return (live.st_ino, live.st_dev) == (held.st_ino, held.st_dev)


def _take_lock(lock):
    """Return an open handle holding an exclusive flock, or None if it timed out.

    Opened "a": never truncates, so a concurrent holder's file is untouched, and
    creates the file when it is absent.
    """
    parent = os.path.dirname(lock) or "."
    os.makedirs(parent, exist_ok=True)
    deadline = time.monotonic() + LOCK_TIMEOUT
    for attempt in range(LOCK_TRIES):
        if attempt and time.monotonic() >= deadline:
            return None
        # A DIRECTORY here is what the original `os.mkdir` lock leaves when its
        # run is killed. It cannot be opened, so the first instance to take this
        # upgrade with one on disk would never count an attempt again. It also
        # cannot be held by anything: no flock lives on it, and the writer that
        # made it released by path, so it was never a reliable claim to begin
        # with. Clearing it is the only outcome that is not a permanent wedge.
        if os.path.isdir(lock):
            try:
                os.rmdir(lock)
                sys.stderr.write(
                    "attempts-ledger: cleared the leftover pre-flock lock DIRECTORY at %s\n"
                    % lock)
            except OSError:
                pass
        try:
            fh = open(lock, "a")
        except OSError as exc:
            raise LockUnavailable(
                "the lock at %s cannot be opened (%s)" % (lock, exc))
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            time.sleep(LOCK_SLEEP)
            continue
        if _same_file(fh, lock):
            return fh
        # Someone replaced the path while we were taking it. What we hold is an
        # orphan inode nobody else will ever contend on, so it guards nothing.
        fh.close()
        if attempt + 1 < LOCK_TRIES:
            time.sleep(LOCK_SLEEP)
    return None


def _drop_lock(fh):
    """Close the handle. The kernel drops the flock with it -- and would drop it
    anyway if this process died, which is what makes a corpse lock impossible.
    The lock FILE is deliberately left in place: unlinking it is what lets two
    runs end up holding two different inodes at one path."""
    try:
        fh.close()
    except OSError:
        pass


def _mutate(path, fn):
    """Take the lock, apply fn(d) -> bool(changed), write atomically.

    Raises LockUnavailable rather than proceeding: see invariant 1 above.
    """
    refuse_live_write_under_test(path)
    lock = path + ".lock"
    fh = _take_lock(lock)
    if fh is None:
        raise LockUnavailable(
            "another run still holds the lock at %s. NOT entering the transaction -- "
            "a run that cannot take the lock writes nothing rather than racing the "
            "run that can." % lock)
    try:
        d = _read_for_write(path)
        if not fn(d):
            return False
        parent = os.path.dirname(path) or "."
        os.makedirs(parent, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=parent)
        try:
            with os.fdopen(fd, "w") as fp:
                json.dump(d, fp, indent=2)
            os.replace(tmp, path)
        except Exception:
            try:
                os.unlink(tmp)
            except Exception:
                pass
            raise
        return True
    finally:
        _drop_lock(fh)


def op_bump(d, issue, counter, ts_key, ts, why=None):
    e = d.setdefault(issue, {})
    e[counter] = e.get(counter, 0) + 1
    if ts_key:
        e[ts_key] = ts
    if why is not None:
        e["why"] = why
    return True


def op_clear(d, issue, keys):
    e = d.get(issue)
    # Nothing to clear is NOT a write. Rewriting the file for a no-op would touch
    # mtime on every scheduled run and make "when did this last change" useless.
    if e and e.get("count") and "count" in keys:
        # A cleared budget is a decision to try again, and pick_reason.py must not
        # hold the ticket on what its last run looked like (cap-ladder.py release).
        e["last_start"] = {"cleared": True}
    if not e or not any(e.get(k) for k in keys):
        return False
    for k in keys:
        e.pop(k, None)
    return True


def op_capout(d, issue, why, ts):
    """Record that converge stopped this issue at its round cap.

    KEYED PER ISSUE, and that is the whole point (ASK-871). Every other bound in
    this loop keys on a PR and a head sha -- deliberately, so a PR that pushes a
    real fix earns a fresh attempt. Nothing bounded DISPATCHES PER ISSUE, so on
    2026-08-16 ASK-830 spent six converge rounds and five Opus reviews in one
    morning: converge capped out at 15:59, the redrive handed the same issue back
    at 16:14, and each round moved the head, so every per-sha cap read as fresh.

    ALWAYS A WRITE, never a claim. `op_claim` answers False the second time, and
    a caller reading that as "nothing to do" would leave a stale `capout_why`
    from an older cap-out sitting next to a newer one. A cap-out that happens
    twice is two facts, and the later one is the true one.
    """
    e = d.setdefault(issue, {})
    e["capout"] = True
    e["capout_at"] = ts
    e["capout_why"] = why
    # A new cap event owes one new announcement (ASK-1172). Dropped here and not
    # only compared by timestamp, because two cap-outs in one second share a ts.
    e.pop("capout_noticed", None)
    return True


def op_capout_notice(d, issue, outcome):
    """Claim the ONE announcement a cap event is owed (ASK-1172).

    Measured 2026-08-30: the redrives wrote "not re-entering it until a human
    clears the cap-out" on every heartbeat, 132 lines a day for three parks, 99
    for one issue. The park was right; re-announcing an unchanged fact every 15
    minutes was a channel teaching its reader to skim.

    BOUND TO THE EVENT, not to the issue: the value stored is the `capout_at` it
    announced, so a later cap-out (a different `capout_at`, or op_capout's pop)
    is heard again. Not parked is "nothing to announce", never an announcement.
    """
    e = d.get(issue)
    if not isinstance(e, dict) or not e.get("capout"):
        outcome["result"] = "not-capped"
        return False
    event = e.get("capout_at") or "unknown"
    if e.get("capout_noticed") == event:
        outcome["result"] = "already"
        return False
    e["capout_noticed"] = event
    outcome["result"] = "claimed"
    return True


def op_claim(d, issue, flag):
    """True the FIRST time this flag is claimed, False every time after."""
    e = d.setdefault(issue, {})
    if e.get(flag):
        return False
    e[flag] = True
    # HOW THE LAST START ENDED, for pick_reason.py (ASK-7444-no-repeat). Told here because
    # every place that ends a run uncharged already claims env_halt, and converge.sh clears
    # that flag before the next run, so it cannot be the memory itself. A refusal claims
    # env_halt too while the second runner is down, but there the first runner DID answer:
    # its refusal is claimed after, and it takes the mark off again.
    start = e.get("last_start")
    if isinstance(start, dict):
        if flag == "env_halt" and not e.get("codex_outage_noted"):
            start["halted"] = True
        elif flag in ("refused_no_pr", "codex_outage_noted"):
            start.pop("halted", None)
            if flag == "codex_outage_noted":
                start["waited"] = True
    return True


def op_start(d, issue, state):
    """The state a run was started on. It also ends the previous run's env_halt, so a halt
    of THIS run is a first claim and reaches the mark above."""
    e = d.setdefault(issue, {})
    e["last_start"] = state
    e.pop("env_halt", None)
    return True


def op_claim_uncapped(d, issue, flag, outcome):
    """`op_claim`, refusing outright if this issue is parked (codex on PR #210).

    ONE TRANSACTION, and that is the entire reason this op exists rather than a
    capout read in front of a claim-flag call. The redrives' cap-out gates sat in
    the read-only OFFER; the atomic claim that actually spends the attempt asked
    only whether the flag was free. kipi-dispatch.sh runs a ps snapshot, a
    converge-live probe and a budget read between those two calls, so a cap-out
    landing in that window authorized the very dispatch it was written to stop.

    A caller-side check would only narrow the window: two subprocesses cannot be
    atomic against a third writer. The question is answered here, under the same
    flock that sets the flag, so there is no interval to lose the race in.

    REFUSING WRITES NOTHING, which is load-bearing. Claiming first and reporting
    the park afterwards would spend the issue's one attempt on a dispatch that
    never happened, and `clear-capout` would then release an issue no redrive can
    pick up -- a permanent stall wearing a cleared park's clothes.

    `outcome` carries the verdict out because _mutate answers only bool(changed),
    and "already claimed" and "refused, parked" are both False with different
    exit codes owed to the caller.
    """
    e = d.setdefault(issue, {})
    if e.get("capout"):
        outcome["result"] = "capped"
        outcome["why"] = e.get("capout_why") or "no reason recorded"
        return False
    if e.get(flag):
        outcome["result"] = "already"
        return False
    e[flag] = True
    outcome["result"] = "claimed"
    return True


def main(argv):
    if len(argv) < 3:
        print("usage: attempts-ledger.py <ledger-path> <op> [args...]", file=sys.stderr)
        return 2
    path, op, rest = argv[1], argv[2], argv[3:]
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        return _run(path, op, rest, ts)
    except Usage as exc:
        # 2, never 1. For claim-flag, 1 means "already claimed, stay quiet", so a
        # bad invocation answering 1 would suppress a page nothing recorded.
        sys.stderr.write("attempts-ledger: %s\n" % exc)
        return 2
    except LockUnavailable as exc:
        # 3, deliberately not 1 and never 0. For claim-flag, 1 already means
        # "already claimed, stay quiet" and 0 means "claimed, go page" -- a lock
        # failure is neither. Nothing was claimed, so the next run can still
        # claim it; answering 0 would page off a flag no file records, and
        # answering 1 would retire a page that never fired.
        sys.stderr.write("attempts-ledger: `%s` wrote nothing -- %s\n" % (op, exc))
        return 3
    except RefusedUnderTest as exc:
        # 5, its own code: 4 already means "parked" for claim-flag-uncapped.
        sys.stderr.write("attempts-ledger: `%s` %s\n" % (op, exc))
        return 5
    except LedgerUnusable as exc:
        # 2 and not a new code (ASK-4143). 2 already means "nothing was written,
        # not contention, may persist", which is exactly a corrupt ledger, and
        # every write caller (seven scripts) already routes 2 as a fault. A new
        # code would need a new branch in each of them; 2 needs none.
        sys.stderr.write("attempts-ledger: `%s` wrote nothing: %s\n" % (op, exc))
        _alert_unusable(path, exc)
        return 2
    except Exception:
        # 2, and the catch-all is the point (codex round 2 on PR #67, minor 3).
        # This block used to name only the two exceptions above, so an OSError
        # from mkstemp / os.replace / json.dump on a full or read-only filesystem
        # escaped as an uncaught exception -- and Python exits 1 on those. For
        # claim-flag, 1 is the ONE code that means "already claimed on a prior
        # run, stay quiet". So a write that failed hard read as a page already
        # sent, for a flag no file records, which means no later run retires it
        # either. That is the same silent drop findings 2 and 3 closed, arriving
        # through the one door still left open.
        #
        # Enumerating OSError instead would leave the next unnamed exception on
        # 1. The safe default for "something we did not anticipate" is the code
        # that says NOTHING WAS WRITTEN, so the caller pages and says so.
        # The traceback still goes to stderr, because a swallowed error here is
        # how a real bug becomes a shrug.
        traceback.print_exc()
        sys.stderr.write(
            "attempts-ledger: `%s` failed unexpectedly and wrote nothing (exit 2)\n" % op)
        return 2


def _args(op, rest, want):
    """Exactly `want` arguments, or exit 2. An IndexError here would exit 1, and
    1 is the code that tells six call sites to stay quiet."""
    if len(rest) != want:
        raise Usage(
            "`%s` takes %d argument(s), got %d (%r). Nothing was written."
            % (op, want, len(rest), rest))
    return rest


def _run(path, op, rest, ts):
    if op == "get":                       # get <issue> <key> [default]
        if len(rest) not in (2, 3):
            raise Usage("`get` takes <issue> <key> [default], got %r" % (rest,))
        issue, key = rest[0], rest[1]
        default = rest[2] if len(rest) > 2 else "0"
        try:
            with open(path) as fh:
                d = json.load(fh)
        except Exception:
            d = {}
        print(d.get(issue, {}).get(key, default))
        return 0

    if op == "list-flagged":              # list-flagged <flag> -> one issue id per line
        # THE READ THAT MAKES A CLAIMED FLAG RELEASABLE (codex PR #215, major).
        #
        # `claim-flag` announces once per issue and `clear-flag` gives one back,
        # but nothing could ask WHICH ids are holding a flag. So a caller could
        # only release an id it already had in hand -- and the id it needs to
        # release is by definition one that has LEFT the population it is
        # watching. linear-worker.sh's founder-routed flag was set on the first
        # page and never cleared on recovery: relabel the issue, and the flag it
        # left behind suppressed every later recurrence for that same id. A
        # detector that stops detecting, silently, which is the exact shape the
        # owner:assaf block exists to end.
        #
        # A READ, not a write, and it takes no lock -- same posture as `get`
        # above. A torn read is impossible because every write goes through
        # _mutate's temp-then-os.replace, so the path is always a whole file.
        # Exit 0 with NO output when the flag is held by nobody: an empty
        # population is an answer, not an error, and a caller sweeping stale
        # flags must be able to tell "none held" from "the read failed".
        (flag,) = _args(op, rest, 1)
        try:
            with open(path) as fh:
                d = json.load(fh)
        except FileNotFoundError:
            d = {}
        # A CORRUPT LEDGER IS NOT AN EMPTY ONE. `get` above swallows every
        # exception and prints a default, which is right for a single scalar with
        # a caller-supplied fallback. Here a swallowed parse error would print
        # nothing, and nothing means "no id holds this flag" -- so a sweep would
        # conclude every announcement is already released and the next run would
        # re-page the whole population. Fail loudly through the exit-2 catch-all
        # instead: nothing was written and nothing can be concluded.
        if not isinstance(d, dict):
            raise Usage("ledger at %s is not a JSON object (%s); cannot list flags"
                        % (path, type(d).__name__))
        for issue in sorted(d):
            e = d.get(issue)
            if isinstance(e, dict) and e.get(flag):
                print(issue)
        return 0

    if op == "bump-attempt":              # bump-attempt <issue> <why>
        issue, why = _args(op, rest, 2)
        _mutate(path, lambda d: op_bump(d, issue, "count", "last", ts, why))
        return 0
    if op == "bump-conflict":             # bump-conflict <issue>
        (issue,) = _args(op, rest, 1)
        _mutate(path, lambda d: op_bump(d, issue, "conflict_rounds", "last_conflict", ts))
        return 0
    if op == "bump-drift":                # bump-drift <issue>
        (issue,) = _args(op, rest, 1)
        _mutate(path, lambda d: op_bump(d, issue, "drift_rounds", "last_drift", ts))
        return 0
    if op == "clear-conflict":            # clear-conflict <issue>
        (issue,) = _args(op, rest, 1)
        _mutate(path, lambda d: op_clear(d, issue, ("conflict_rounds", "conflict_paged", "last_conflict")))
        return 0
    if op == "clear-automerge":           # clear-automerge <issue>
        # The op my previous edit claimed to add and did not. The shell side was
        # rewritten to call it, the direct-write count went to 0, and I reported
        # "routed" -- but nothing here answered the call, so clear_automerge_pages
        # became a no-op exiting 2. Consequence: the once-only auto-merge page
        # could never be cleared, so a PR that was armed, unarmed, then armed again
        # went PERMANENTLY SILENT. Caught by test-severity-floor, not by me: I had
        # verified the caller and the write count, never the round trip.
        (issue,) = _args(op, rest, 1)
        _mutate(path, lambda d: op_clear(
            d, issue, ("automerge_unarmed_paged", "automerge_unknown_paged")))
        return 0
    if op == "clear-drift":               # clear-drift <issue>
        (issue,) = _args(op, rest, 1)
        _mutate(path, lambda d: op_clear(d, issue, ("drift_rounds", "drift_paged", "last_drift")))
        return 0
    if op == "clear-flag":                # clear-flag <issue> <flag>
        # THE UNDO FOR A FLAG CLAIMED BY MISTAKE, and it exists because one was
        # (ASK-352). review-redrive.py's `select` was documented read-only and
        # called ci-redrive's `ledger_recorded`, which is a WRITE wearing a
        # reader's name -- it runs claim-flag and answers True on rc 0 (just
        # claimed) as well as rc 1 (already claimed). One read-only invocation
        # claimed 14 flags, and a claimed flag suppresses the dispatch it stands
        # for, so 13 PRs were silently made ineligible for a redrive that had
        # never happened.
        #
        # Without this op the only remedies were hand-editing the ledger --
        # around the single writer and the lock, which is how two runs corrupt it
        # -- or renaming the flag scheme to strand the bad rows as permanent
        # garbage. Both are worse than an op that goes through _mutate like
        # every other write. Same family as clear-conflict / clear-drift /
        # clear-automerge above.
        #
        # Idempotent: clearing an unset flag is 0 and writes nothing meaningful,
        # so a caller does not have to know the current state to be correct.
        issue, flag = _args(op, rest, 2)
        _mutate(path, lambda d: op_clear(d, issue, (flag,)))
        return 0

    if op == "record-capout":             # record-capout <issue> <why>
        # THE MACHINE-READABLE HALF OF A CAP-OUT (ASK-871). converge.sh's exit-2
        # path used to `say` a log line and Slack the founder and stop, so the
        # only two consumers that could re-enter the issue -- ci-redrive.py and
        # review-redrive.py -- had no way to learn its rounds were spent. This
        # is deliberately the SAME ledger those two already read rather than a
        # new state file: a second store for one issue's budget is how the four
        # budgets above ended up racing in the first place.
        issue, why = _args(op, rest, 2)
        _mutate(path, lambda d: op_capout(d, issue, why, ts))
        return 0
    if op == "clear-capout":              # clear-capout <issue>
        # THE HUMAN'S WAY OUT, and it ships in the same change as the park on
        # purpose. A cap-out nobody can clear is a permanent park, and a park
        # with no exit is a quieter version of the 29-hour outage the redrives
        # were built to end. The cap-out page names this command.
        (issue,) = _args(op, rest, 1)
        _mutate(path, lambda d: op_clear(
            d, issue, ("capout", "capout_at", "capout_why", "capout_noticed")))
        return 0
    if op == "claim-capout-notice":       # -> 0 announce now, 1 stay quiet
        # 1 covers "already announced for this cap event" AND "not parked": in
        # both the caller has nothing to say. 2/3 mean nothing was recorded, and
        # the caller announces anyway -- quiet is earned only by a written notice.
        (issue,) = _args(op, rest, 1)
        outcome = {}
        _mutate(path, lambda d: op_capout_notice(d, issue, outcome))
        return 0 if outcome.get("result") == "claimed" else 1
    if op == "list-capouts":              # -> issue\tcapout_at\twhy\tclear command
        # THE ONE PLACE a parked issue stays visible (ASK-1172). The redrives now
        # announce a cap-out once and then go quiet, so the log line scrolls away
        # while the park does not. A read, no lock, same posture as list-flagged,
        # and a corrupt ledger fails through the exit-2 catch-all rather than
        # printing nothing, which would read as "nothing is parked".
        _args(op, rest, 0)
        try:
            with open(path) as fh:
                d = json.load(fh)
        except FileNotFoundError:
            d = {}
        if not isinstance(d, dict):
            raise Usage("ledger at %s is not a JSON object (%s); cannot list cap-outs"
                        % (path, type(d).__name__))
        for issue in sorted(d):
            e = d.get(issue)
            if isinstance(e, dict) and e.get("capout"):
                print("%s\t%s\t%s\tpython3 q-system/.q-system/scripts/attempts-ledger.py "
                      "%s clear-capout %s" % (
                          issue, e.get("capout_at") or "?",
                          e.get("capout_why") or "no reason recorded", path, issue))
        return 0

    if op == "record-start":              # record-start <issue> <state as JSON>
        issue, raw = _args(op, rest, 2)
        state = json.loads(raw)
        if not isinstance(state, dict):
            raise Usage("`record-start` takes a JSON object, got %s" % type(state).__name__)
        _mutate(path, lambda d: op_start(d, issue, state))
        return 0

    if op == "claim-flag":                # claim-flag <issue> <flag> -> 0 first time, 1 after
        issue, flag = _args(op, rest, 2)
        claimed = _mutate(path, lambda d: op_claim(d, issue, flag))
        return 0 if claimed else 1

    if op == "claim-flag-uncapped":       # -> 0 claimed, 1 already, 4 parked
        # 4, and it has to be its OWN code. 1 already means "already claimed,
        # stay quiet" for six call sites, and 2/3 already mean "nothing was
        # written" -- a park is neither: nothing was written AND the caller must
        # say so out loud, because a silently skipped dispatch is the 29-hour
        # outage the redrives exist to end. See op_claim_uncapped for why the
        # check cannot live in the caller.
        issue, flag = _args(op, rest, 2)
        outcome = {}
        _mutate(path, lambda d: op_claim_uncapped(d, issue, flag, outcome))
        if outcome.get("result") == "capped":
            sys.stderr.write(
                "attempts-ledger: `%s` refused for %s -- converge already gave up "
                "on this issue (%s). Nothing was claimed.\n"
                % (op, issue, outcome.get("why", "no reason recorded")))
            return 4
        return 0 if outcome.get("result") == "claimed" else 1

    print("unknown op: %s" % op, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
