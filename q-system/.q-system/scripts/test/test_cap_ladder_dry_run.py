#!/usr/bin/env python3
"""A cap-ladder.py dry run writes nothing and starts nothing (ASK-7814).

Scar, 2026-12-21: the ASK-7787 verifier removed the dry guard in new_head_round and a
dry run wrote a raise to raises.jsonl and started a review of PR 1500. All seven
cap-ladder test files stayed green. Every live proof in this fleet is "run the dry mode
from the pinned checkout first", so a dry run that writes is a proof that spends a round.

Each case builds one real shape (the ASK-7323 and ASK-7787 rows in
fixtures/ask7787-no-same-head/), hashes every file the run can reach, runs the ladder
WITHOUT --apply, and asserts:
  - every file is byte-identical and no file was added (the lock file included: a dry
    run that holds the run lock makes the scheduled run exit "another cap-ladder run
    holds the lock");
  - gh got read verbs only (pr list, pr view, api GET);
  - no review, RCA, drafter, armer, notify, alert or Linear-sync process was started.

RED ON MAIN: CAP_LADDER_TEST_ROOT=<main scripts dir> python3 <this file>.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("tcl_nsh", HERE / "test_cap_ladder_no_same_head.py")
N = importlib.util.module_from_spec(spec)
spec.loader.exec_module(N)
T = N.T
LADDER = T.LADDER
FAILS: list = []

# The stub processes' own call logs: written by the stub, not by the ladder.
STUB_LOGS = {"gh.log", "sync.log", "fable.log", "drafter.log", "armer.log", "reviewer.log",
             "notify.log", "alert.log", "fleet-alert.log", "arm.log"}
# Processes a dry run must never start (each stub logs its argv when it runs).
NEVER_STARTED = sorted(STUB_LOGS - {"gh.log"})
GH_WRITE_VERBS = {"create", "close", "comment", "edit", "merge", "ready", "reopen", "review"}


def check(name: str, ok: bool, detail=None) -> None:
    print(("  ok   " if ok else "  FAIL ") + name)
    if not ok:
        FAILS.append(name)
        print("      ", str(detail)[-900:])


def snapshot(td: str) -> dict:
    out = {}
    for p in sorted(Path(td).rglob("*")):
        if p.is_dir():
            out[str(p.relative_to(td)) + "/"] = "dir"      # a mkdir is a write too
        elif p.is_file() and p.name not in STUB_LOGS:
            out[str(p.relative_to(td))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def gh_writes(td: str) -> list:
    bad = []
    for c in N.lines(td, "gh"):
        if c[:1] == ["pr"] and len(c) > 1 and c[1] in GH_WRITE_VERBS:
            bad.append(c)
        elif c[:1] == ["api"] and any(x in ("-X", "--method", "-f", "-F", "--field", "--raw-field",
                                                "--input") for x in c):
            bad.append(c)
    return bad


def dry_clean(td: str, env: dict, script: Path, label: str) -> tuple[bool, str]:
    # The harness marks open heads read before every run (test_cap_ladder.ladder);
    # do it before the snapshot, so it is fixture setup, not a ladder write.
    T.mark_open_heads_read(env)
    before = snapshot(td)
    out = T.ladder(env, script=script)
    after = snapshot(td)
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    started = {n: N.lines(td, n[:-4]) for n in NEVER_STARTED if N.lines(td, n[:-4])}
    writes = gh_writes(td)
    ok = not changed and not started and not writes
    if script == LADDER:
        check(f"{label}: no file changed or added", not changed, (changed, out))
        check(f"{label}: no review, RCA, sync, armer or notify process started", not started, started)
        check(f"{label}: gh got read verbs only", not writes, writes)
    return ok, out


def _unsent_ask(td: str) -> None:
    p = Path(td) / "state" / "morning-status.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"id": "ask-1", "issue": "ASK-7323", "kind": "decide", "ask": "split or close?",
                             "at": "2026-11-09T04:00:00+00:00"}) + "\n")


def case_new_head_round(script: Path) -> bool:
    """B24: a worker-opened PR at a new head after a rung: dry says it would give a round, does nothing."""
    with tempfile.TemporaryDirectory() as td:
        env = N.setup(td, [N.pr(1356, "CLOSED"), N.pr(1387, "CLOSED"), N.pr(1420, "OPEN", head=N.NEW)],
                      N.real_row(2), cap_on=1420)
        T.world(env, branch_heads={N.BR: N.NEW})
        ok, out = dry_clean(td, env, script, "new-head round")
        said = "[dry]" in out and "would give it one ladder round" in out
        if script == LADDER:
            check("new-head round: the dry line names the round it would give", said, out)
        return ok and said


def case_kept_rung(script: Path) -> bool:
    """The 1387 shape: a rung on an open capped PR, dry."""
    with tempfile.TemporaryDirectory() as td:
        env = N.setup(td, [N.pr(1356, "CLOSED"), N.pr(1387, "OPEN")], N.real_row(1), cap_on=1387)
        _unsent_ask(td)
        ok, out = dry_clean(td, env, script, "kept-PR rung")
        said = "would take rung 2" in out
        if script == LADDER:
            check("kept-PR rung: the dry line names rung 2", said, out)
        return ok and said


def case_release(script: Path) -> bool:
    """The 1412 shape: a BLOCKED-ON re-entry, dry."""
    with tempfile.TemporaryDirectory() as td:
        row = json.loads((N.FIX / "state-ASK-7323.json").read_text())
        row["held"] = True
        row.pop("reentered_on", None)
        env = N.setup(td, [N.pr(1356, "CLOSED"), N.pr(1387, "CLOSED"), N.pr(1408, "CLOSED")], row)
        ok, out = dry_clean(td, env, script, "re-entry")
        said = "would re-enter" in out
        if script == LADDER:
            check("re-entry: the dry line names the re-entry", said, out)
        return ok and said


def case_carry(script: Path) -> bool:
    """A successor opened before ASK-7787 (carry_sweep), dry."""
    with tempfile.TemporaryDirectory() as td:
        body = "Ladder-successor: opened by cap-ladder.py\n\nResumes #1356. ASK-7323, rung 2."
        env = N.setup(td, [N.pr(1356, "CLOSED"), N.pr(1499, "OPEN", body=body)], N.real_row(2))
        env["CAP_LADDER_SEAT_STAMPS"] = str(Path(td) / "seat")
        ok, _ = dry_clean(td, env, script, "carry sweep")
        return ok


def case_first_cap(script: Path) -> bool:
    """A first review cap with no ladder row (rung 1 path, rung 0 check first), dry."""
    with tempfile.TemporaryDirectory() as td:
        env = T.make_world(Path(td))
        T.led(env, "record-capout", "ASK-1", "cap 0")
        ok, out = dry_clean(td, env, script, "first cap")
        said = "[dry]" in out
        if script == LADDER:
            check("first cap: a dry line is printed", said, out)
        return ok and said


def case_fleet_hold(script: Path) -> bool:
    """Three tickets refused by one check: the fleet ticket and the holds, dry."""
    with tempfile.TemporaryDirectory() as td:
        env = T.fleet_refusal_world(Path(td), [("ASK-60", "pytest"), ("ASK-61", "pytest"), ("ASK-62", "pytest")])
        for i in ("ASK-60", "ASK-61", "ASK-62"):
            T.led(env, "record-capout", i, "refused")
        ok, out = dry_clean(td, env, script, "fleet hold")
        return ok


def case_closed_ticket_pr(script: Path) -> bool:
    """A Done ticket whose open PR's work is already on main (close as superseded), dry."""
    with tempfile.TemporaryDirectory() as td:
        env = T.make_world(Path(td))
        T.led(env, "record-capout", "ASK-1", "hit the 3-round cap still at 'REQUEST CHANGES' on PR #10")
        T.edit_ticket(env, "ASK-1", state_type="completed")
        T.world(env, contents={f"{'a' * 40}:q-system/a.py": "s1", "main:q-system/a.py": "s1"})
        ok, out = dry_clean(td, env, script, "closed-ticket PR")
        said = "would close PR #10" in out
        if script == LADDER:
            check("closed-ticket PR: the dry line says what it would do", said, out)
        return ok and said


def case_moot_ask(script: Path) -> bool:
    """An open founder ask whose ticket is Done: dry says it would resolve it as moot."""
    with tempfile.TemporaryDirectory() as td:
        env = T.make_world(Path(td))
        p = Path(env["CAP_LADDER_STATUS"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"id": "a1", "issue": "ASK-3", "kind": "decide", "ask": "x",
                                 "at": "2026-11-09T04:00:00+00:00", "notified_at": "2026-11-09T04:01:00+00:00"}) + "\n")
        ok, out = dry_clean(td, env, script, "moot ask")
        said = "would resolve its founder ask a1" in out
        if script == LADDER:
            check("moot ask: the dry line says what it would do", said, out)
        return ok and said


def case_step0_label(script: Path) -> bool:
    """A first cap on a ticket that asks to build an existing file: rung 0 label, dry."""
    with tempfile.TemporaryDirectory() as td:
        env = T.make_world(Path(td))
        T.edit_ticket(env, "ASK-1", title="Build review-tier.py for risk-scored auto-merge")
        T.led(env, "record-capout", "ASK-1", "hit the 3-round cap on PR #10")
        ok, out = dry_clean(td, env, script, "step-0 label")
        said = "would label it step0:already-built" in out
        if script == LADDER:
            check("step-0 label: the dry line says what it would do", said, out)
        return ok and said


def case_step0_release(script: Path) -> bool:
    """A capout step 0 wrote itself that step 0 no longer stops: the release, dry."""
    with tempfile.TemporaryDirectory() as td:
        env = T.make_world(Path(td))
        T.led(env, "record-capout", "ASK-1", "step 0: looks already built")
        ok, out = dry_clean(td, env, script, "step-0 release")
        said = "would release its step-0 capout" in out
        if script == LADDER:
            check("step-0 release: the dry line says what it would do", said, out)
        return ok and said


def _delta_world(td: str) -> dict:
    spec_ = importlib.util.spec_from_file_location("tcl_da", HERE / "test_cap_ladder_delta_arm.py")
    da = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(da)
    return da.arm_world(td, "APPROVE", "a" * 40)


def case_delta_review(script: Path) -> bool:
    """Approved at the cap, then the head moved: the one delta review, dry."""
    with tempfile.TemporaryDirectory() as td:
        env = _delta_world(td)
        ok, out = dry_clean(td, env, script, "delta review")
        said = "approved at the cap, then moved; would" in out
        if script == LADDER:
            check("delta review: the dry line says what it would do", said, out)
        return ok and said


def case_arm_retry(script: Path) -> bool:
    """A delta-approved PR whose auto-merge arm did not land: the retry sweep, dry."""
    with tempfile.TemporaryDirectory() as td:
        env = _delta_world(td)
        st = Path(env["CAP_LADDER_STATE"])
        st.parent.mkdir(parents=True, exist_ok=True)
        st.write_text(json.dumps({"ASK-1": {"rung": 0, "delta_reviewed": {
            "o/r#10": {"head": "a" * 40, "arm": "unknown|0|502", "arm_tries": 1}}}}))
        ok, out = dry_clean(td, env, script, "arm retry")
        said = "would retry the auto-merge arm on o/r#10" in out
        if script == LADDER:
            check("arm retry: the dry line says what it would do", said, out)
        return ok and said


def case_lock_not_taken(script: Path) -> bool:
    """A dry run never contends for the run lock: the lock is non-blocking, so a dry run
    holding it makes the scheduled --apply run exit with "another cap-ladder run holds
    the lock". Here the test holds the lock, as a scheduled run would, and the dry run
    must still read and report."""
    import fcntl
    with tempfile.TemporaryDirectory() as td:
        env = N.setup(td, [N.pr(1356, "CLOSED"), N.pr(1387, "OPEN")], N.real_row(1), cap_on=1387)
        lock = Path(env["CAP_LADDER_STATE"]).with_suffix(".lock")
        with open(lock, "w") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            out = T.ladder(env, script=script)
        ok = "holds the lock" not in out and "would take rung 2" in out
        if script == LADDER:
            check("a dry run beside a running --apply run does not contend for its lock", ok, out)
        return ok


CASES = [case_lock_not_taken, case_new_head_round, case_kept_rung, case_release, case_carry, case_first_cap, case_fleet_hold,
         case_closed_ticket_pr, case_moot_ask, case_step0_label, case_step0_release, case_delta_review,
         case_arm_retry]


def main() -> int:
    root = os.environ.get("CAP_LADDER_TEST_ROOT")
    script = Path(root) / "cap-ladder.py" if root else LADDER
    if root:
        res = {c.__name__: c(script) for c in CASES}
        print(json.dumps(res))
        return 0 if all(res.values()) else 1
    for c in CASES:
        c(LADDER)
    print(("PASS" if not FAILS else "FAIL") + f": {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
