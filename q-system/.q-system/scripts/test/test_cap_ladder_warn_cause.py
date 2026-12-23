#!/usr/bin/env python3
"""worker_refusal_scan takes the refusing check from the WARN itself (ASK-7555).

The worker's tee'd log is agent transcript plus a few structured lines. A 🥊 in
prose 52,004 lines above a refusal is not that refusal's cause: the WARN names
it as "(commit refused by <check>[,<check>]; see <log>)". Every check in that
list is a cause, so a later-listed check that refused three commits is not
missed by the fleet hold. A WARN naming another worker log is a test fixture
and is not counted.

Run: python3 q-system/.q-system/scripts/test/test_cap_ladder_warn_cause.py
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(os.environ.get("CAP_LADDER_TEST_ROOT") or Path(__file__).resolve().parent.parent)
MULTI_CHECK_CASES = [("ASK-1", "linear-identity,verify"),
                     ("ASK-2", "linear-identity,verify"),
                     ("ASK-3", "client-names-msg,verify")]


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ladder = load(SCRIPTS / "cap-ladder.py", "cap_ladder_warn_cause")

FAILS: list = []


def check(name: str, ok: bool, detail="") -> None:
    print(("  ok   " if ok else "  FAIL ") + name + ("" if ok else f"\n       {str(detail)[:600]}"))
    if not ok:
        FAILS.append(name)


def scan_multi_check(module, at: datetime) -> tuple:
    with tempfile.TemporaryDirectory() as td:
        log = Path(td) / "linear-worker.log"
        lines = []
        for n, (issue, checks) in enumerate(MULTI_CHECK_CASES):
            lines.append(f"2026-12-22T12:{10 + n:02d}:03Z WARN: {issue}: the commit of the runner's "
                         f"edits was refused (commit refused by {checks}; see {log}); "
                         f"uncommitted edits await closeout in /tmp/w/{issue.lower()}")
        log.write_text("\n".join(lines) + "\n")
        causes, counts, tests = module.worker_refusal_scan(log, at=at)
        groups = module.fleet_refusal_groups(causes, tests=tests)
        return causes, counts, groups


def multi_check_case(module, at: datetime) -> bool:
    causes, _, groups = scan_multi_check(module, at)
    return (causes == {issue: checks for issue, checks in MULTI_CHECK_CASES}
            and groups.get("verify") == ["ASK-1", "ASK-2", "ASK-3"])


def main() -> int:
    at = datetime(2026, 12, 22, 13, 0, 0, tzinfo=timezone.utc)
    with tempfile.TemporaryDirectory() as td:
        log = Path(td) / "linear-worker.log"
        fixture_log = Path(td) / "fixture-worker.log"
        lines = ["🥊 linear-identity: an old 🥊 in agent prose, not this refusal"]
        lines += [f"   {i}: ordinary transcript prose and source, no refusal summary" for i in range(52_003)]
        lines.append("2026-12-22T12:11:03Z WARN: ASK-7490: the commit of the runner's edits was refused "
                     f"(commit refused by client-names-msg; see {log}); uncommitted edits await "
                     "closeout in /tmp/w/ask-7490")
        lines.append("2026-12-22T07:13:35Z WARN: ASK-811: the commit of the runner's edits was refused "
                     f"(commit refused by linear-identity; see {fixture_log}); uncommitted edits "
                     "await closeout in /tmp/w/ask-811")
        log.write_text("\n".join(lines) + "\n")
        causes, counts, _ = ladder.worker_refusal_scan(log, at=at)
        check("the WARN's own named check is the cause, not a 🥊 52,004 lines above it",
              causes.get("ASK-7490") == "client-names-msg", causes)
        check("a WARN naming another worker log is not a production refusal",
              "ASK-811" not in causes and "ASK-811" not in counts, (causes, counts))
        check("the one real refusal is counted once", counts == {"ASK-7490": 1}, counts)
    with tempfile.TemporaryDirectory() as td:
        log = Path(td) / "linear-worker.log"
        lines = []
        for n, issue in enumerate(("ASK-1", "ASK-2", "ASK-3")):
            lines.append(f"2026-12-22T12:{10 + n:02d}:03Z WARN: {issue}: the commit of the runner's "
                         f"edits was refused (commit refused by client-names-msg; see {log}); "
                         f"uncommitted edits await closeout in /tmp/w/{issue.lower()}")
        log.write_text("\n".join(lines) + "\n")
        causes, counts, _ = ladder.worker_refusal_scan(log, at=at)
        check("three WARNs with no 🥊 between them each keep the check they name",
              causes == {"ASK-1": "client-names-msg", "ASK-2": "client-names-msg",
                         "ASK-3": "client-names-msg"}
              and counts == {"ASK-1": 1, "ASK-2": 1, "ASK-3": 1}, (causes, counts))
    with tempfile.TemporaryDirectory() as td:
        log = Path(td) / "linear-worker.log"
        log.write_text("🥊 verify: refusing the commit\n"
                       "2026-12-22T12:11:03Z WARN: ASK-1: the commit of the runner's edits was refused "
                       f"(see {log}); edits left in /tmp/w/ask-1\n")
        causes, _, _ = ladder.worker_refusal_scan(log, at=at)
        check("control: a WARN from before the reason line falls back to the local 🥊 summary",
              causes.get("ASK-1") == "verify", causes)
    causes, counts, groups = scan_multi_check(ladder, at)
    check("every check named by a multi-check WARN is preserved",
          causes == {issue: checks for issue, checks in MULTI_CHECK_CASES}, (causes, counts))
    check("a later-listed check that refused all 3 commits is the fleet group",
          groups.get("verify") == ["ASK-1", "ASK-2", "ASK-3"], groups)
    mutants = [
        ("mutant 6: keep only the first check named by a WARN",
         '            check_name = named.group(1) if named else pending\n',
         '            check_name = named.group(1).split(",", 1)[0] if named else pending\n'),
        ("mutant 7: group only the first check named by a WARN",
         '        for check in _cause_checks(cause):\n',
         '        for check in _cause_checks(cause)[:1]:\n'),
    ]
    for name, old, new in mutants:
        with tempfile.TemporaryDirectory() as td:
            mut = Path(td) / "cap-ladder.py"
            src = (SCRIPTS / "cap-ladder.py").read_text()
            mut.write_text(src.replace(old, new))
            for dep in ("linear_registry.py", "merge-survival.py"):
                shutil.copy(SCRIPTS / dep, Path(td) / dep)
            check(f"{name}: the copy really differs", mut.read_text() != src)
            check(f"{name}: it turns the multi-check case red",
                  multi_check_case(load(mut, f"mutant_{len(FAILS)}"), at) is False)
    cases = load(SCRIPTS / "test" / "test_cap_ladder.py", "cap_ladder_cases_for_digest")
    with tempfile.TemporaryDirectory() as td:
        src = (SCRIPTS / "cap-ladder.py").read_text()
        anchor = ("    if digested_checks:\n"
                  "        kept = {issue: check for check, issues in active.items()\n"
                  "                if check not in digested_checks for issue in issues}\n"
                  "        for issue, check in kept.items():\n"
                  "            fleet_checks.setdefault(issue, check)\n")
        control = Path(td) / "control" / "cap-ladder.py"
        mut = Path(td) / "mutant" / "cap-ladder.py"
        control.parent.mkdir()
        mut.parent.mkdir()
        for path, text in ((control, src), (mut, src.replace(anchor, "", 1))):
            cases.write_ladder_copy(path, text)
            for dep in ("attempts-ledger.py", "linear-sync.py"):
                shutil.copy(SCRIPTS / dep, path.parent / dep)
        check("mutant 8: the digest-restore copy really differs", mut.read_text() != src)
        check("mutant 8 control: an unmutated copy keeps the case green",
              cases.case_multi_check_digest_keeps_real_fleet_hold(script=control) is True)
        check("mutant 8: dropping a real hold behind a digested check turns the case red",
              cases.case_multi_check_digest_keeps_real_fleet_hold(script=mut) is False)
    print(f"\n{'FAIL' if FAILS else 'PASS'}: {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
