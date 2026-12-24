#!/usr/bin/env python3
"""cap-ladder.py: holds and waits that end (ASK-7774): fleet groups, unchanged heads, closed caps.

Scars (2026-12-21):
- ASK-7494 was held on fleet ticket ASK-7774 after the linear-identity refusals stopped
  (last one ~04:29Z), and ASK-7574 / ASK-7741 on ASK-7814. The worker never builds a fleet
  alert ticket (is_fleet_alert), so those holds ended only by accident.
- The 24h verify group was ASK-7200, ASK-7542 and ASK-9. ASK-9 was a worker test fixture
  whose WARN said "(see /var/folders/.../tmp.cn4UPjLizT/worker.log)", leaked into the real log.
- The verify and pytest groups were tickets each failing its OWN test
  (test_subagent_report_recover.py, test_no_whatsapp.py, test_chief_updates.py ...).
- Successor PRs carry the old head: ASK-3678 took rungs 1-3 in 79 minutes with no commit.
- 18 of the "21 capped" were Done or Canceled tickets skipped with no line.

Fixture lines copy the real ~/.config/kipi/linear-worker.log shapes (lines 901949, 958109,
933939). Fixtures only: the fake gh and fake Linear of test_cap_ladder.py.
RED ON MAIN: CAP_LADDER_TEST_ROOT=<main scripts dir> python3 <this file>.

Run: python3 q-system/.q-system/scripts/test/test_cap_ladder_fleet_release.py
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEAKED = "/var/folders/th/ty0kb7r56dvfrkgkrcbx9fv00000gn/T/tmp.cn4UPjLizT/worker.log"


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def refusal(log: str, issue: str, check: str, minute: int, failed: str = "") -> str:
    """One refusal block in the worker log's real shape."""
    lines = []
    if failed:
        lines.append(f"  pytest:tests (17 selected) FAILED")
        lines.append(f"FAILED tests/{failed}::test_it - AssertionError")
    lines.append(f"🥊 {check}: verify.sh failed on the STAGED snapshot. (8.31 seconds)")
    warn = (f"2026-11-09T04:{minute:02d}:00Z WARN: {issue}: the commit of the runner's edits was refused "
            f"(see {log}); edits left in /tmp/worktrees/{issue.lower()}")
    lines += [warn, warn]       # the worker writes the WARN twice, as on line 901949-50
    return "\n".join(lines) + "\n"


def tickets_world(c, td: str, issues: list) -> dict:
    env = c.fleet_refusal_world(Path(td), [(i, "verify") for i in issues])
    Path(env["CAP_LADDER_WORKER_LOG"]).write_text("")
    return env


def state(env) -> dict:
    p = Path(env["CAP_LADDER_STATE"])
    return json.loads(p.read_text()) if p.exists() else {}


def case_leaked_fixture(c, script: Path) -> list:
    """2 real verify refusals + 1 WARN naming another log: not a fleet of 3."""
    with tempfile.TemporaryDirectory() as td:
        env = tickets_world(c, td, ["ASK-1", "ASK-2", "ASK-3"])
        log = env["CAP_LADDER_WORKER_LOG"]
        Path(log).write_text(refusal(log, "ASK-1", "verify", 10) + refusal(log, "ASK-2", "verify", 11)
                             + refusal(LEAKED, "ASK-3", "verify", 12))
        out = c.ladder(env, "--fixture", "--apply", script=script)
        if c.log(env, "fleet-alert"):
            return [("a WARN naming another log is not counted", c.log(env, "fleet-alert"), out[-500:])]
    return []


def case_own_tests(c, script: Path) -> list:
    """3 pytest refusals, each its own failing test: no fleet. The same test on 3: a fleet."""
    bad = []
    with tempfile.TemporaryDirectory() as td:
        env = tickets_world(c, td, ["ASK-1", "ASK-2", "ASK-3"])
        log = env["CAP_LADDER_WORKER_LOG"]
        Path(log).write_text(refusal(log, "ASK-1", "pytest", 10, "test_no_whatsapp.py")
                             + refusal(log, "ASK-2", "pytest", 11, "test_chief_updates.py")
                             + refusal(log, "ASK-3", "pytest", 12, "test_sana_bot_build.py"))
        out = c.ladder(env, "--fixture", "--apply", script=script)
        if c.log(env, "fleet-alert") or any((state(env).get(i) or {}).get("held") for i in ("ASK-1", "ASK-2", "ASK-3")):
            bad.append(("each ticket's own failing test is not a fleet", c.log(env, "fleet-alert"), out[-500:]))
    with tempfile.TemporaryDirectory() as td:
        env = tickets_world(c, td, ["ASK-1", "ASK-2", "ASK-3"])
        log = env["CAP_LADDER_WORKER_LOG"]
        Path(log).write_text("".join(refusal(log, i, "pytest", 10 + n, "test_shared.py")
                                     for n, i in enumerate(["ASK-1", "ASK-2", "ASK-3"])))
        out = c.ladder(env, "--fixture", "--apply", script=script)
        if len(c.log(env, "fleet-alert")) != 1:
            bad.append(("control: one test failing on 3 tickets is still a fleet", c.log(env, "fleet-alert"), out[-500:]))
    return bad


BANNER = "│ 🥊 lefthook v2.1.6  hook: pre-commit │"     # the real banner, linear-worker.log line 1038385


def own_run(log: str, issue: str, minute: int, own: str, earlier: str = "") -> str:
    """ASK-7784's real 10:37Z shape: its runner's earlier FAILED output, then one lefthook
    pre-commit run whose only FAILED line is the ticket's own test, then the pytest WARN."""
    lines = [f"FAILED tests/{earlier}::test_other - AssertionError"] if earlier else []
    lines += [BANNER, f"FAILED tests/{own}::test_it - AssertionError",
              "🥊 pytest: Tests red. The owning tests are the floor for a commit here. (0.74 seconds)"]
    warn = (f"2026-11-09T04:{minute:02d}:00Z WARN: {issue}: the commit of the runner's edits was refused "
            f"(see {log}); edits left in /tmp/worktrees/{issue.lower()}")
    return "\n".join(lines + [warn, warn]) + "\n"


def case_own_run_span(c, script: Path) -> list:
    """Three refusals, each red on its own test inside its own lefthook run. test_launchd.py
    failed earlier in each runner's output, not in the refused run: no fleet. Main counted it."""
    bad = []
    with tempfile.TemporaryDirectory() as td:
        env = tickets_world(c, td, ["ASK-1", "ASK-2", "ASK-3"])
        log = env["CAP_LADDER_WORKER_LOG"]
        Path(log).write_text(own_run(log, "ASK-1", 10, "test_no_whatsapp.py", "test_launchd.py")
                             + own_run(log, "ASK-2", 11, "test_chief_updates.py", "test_launchd.py")
                             + own_run(log, "ASK-3", 12, "test_sana_bot_build.py", "test_launchd.py"))
        out = c.ladder(env, "--fixture", "--apply", script=script)
        if c.log(env, "fleet-alert"):
            bad.append(("a test that failed before the refused run is not that run's", c.log(env, "fleet-alert"),
                        out[-500:]))
    with tempfile.TemporaryDirectory() as td:
        env = tickets_world(c, td, ["ASK-1", "ASK-2", "ASK-3"])
        log = env["CAP_LADDER_WORKER_LOG"]
        Path(log).write_text("".join(own_run(log, i, 10 + n, "test_shared.py", "test_launchd.py")
                                     for n, i in enumerate(["ASK-1", "ASK-2", "ASK-3"])))
        c.ladder(env, "--fixture", "--apply", script=script)
        if len(c.log(env, "fleet-alert")) != 1:
            bad.append(("control: one test red inside 3 refused runs is still a fleet", c.log(env, "fleet-alert")))
    return bad


def case_release_by_membership(c, script: Path) -> list:
    """ASK-60..62 held on one pytest group. ASK-60's refusal ages out while ASK-61, 62 and a new
    ASK-63 keep the group standing: ASK-60 re-enters, ASK-61 stays held."""
    with tempfile.TemporaryDirectory() as td:
        pairs = [(i, "pytest") for i in ("ASK-60", "ASK-61", "ASK-62", "ASK-63")]
        env = c.fleet_refusal_world(Path(td), pairs[:3])
        fx = Path(env["CAP_LADDER_LINEAR_FIXTURE"])
        tk = json.loads(fx.read_text())
        tk["ASK-63"] = dict(tk["ASK-60"], title="work ASK-63")
        fx.write_text(json.dumps(tk))
        log = env["CAP_LADDER_WORKER_LOG"]
        Path(log).write_text("".join(own_run(log, i, 10 + n, "test_shared.py") for n, (i, _) in enumerate(pairs[:3])))
        c.ladder(env, "--fixture", "--apply", script=script)
        if not (state(env).get("ASK-60") or {}).get("held"):
            return [("setup: ASK-60 held on the pytest group", state(env).get("ASK-60"))]
        Path(log).write_text("".join(own_run(log, i, 20 + n, "test_shared.py") for n, (i, _) in enumerate(pairs[1:])))
        out = c.ladder(env, "--apply", script=script)
        bad = []
        if "ASK-60: re-entered on (e) ASK-60 is no longer in the pytest refusal group" not in out:
            bad.append(("a ticket that left a standing group re-enters", out[-700:]))
        if not (state(env).get("ASK-61") or {}).get("held"):
            bad.append(("control: a member of the standing group stays held", state(env).get("ASK-61")))
        return bad


def case_release(c, script: Path) -> list:
    """Held on the linear-identity fleet ticket; the refusals stop; the next run releases."""
    bad = []
    with tempfile.TemporaryDirectory() as td:
        env = c.fleet_refusal_world(Path(td), [("ASK-1", "linear-identity"), ("ASK-2", "linear-identity"),
                                               ("ASK-3", "linear-identity")])
        c.ladder(env, "--fixture", "--apply", script=script)
        if (state(env).get("ASK-1") or {}).get("decision", {}).get("fleet_check") != "linear-identity":
            return [("setup: ASK-1 held on the linear-identity fleet ticket", state(env).get("ASK-1"))]
        out = c.ladder(env, "--apply", script=script)
        if "re-entered" in out or not (state(env).get("ASK-1") or {}).get("held"):
            bad.append(("control: while the group stands, the hold stays", out[-500:]))
        Path(env["CAP_LADDER_WORKER_LOG"]).write_text("")
        out = c.ladder(env, "--apply", script=script)
        if "ASK-1: re-entered on (e) the linear-identity refusal is no longer fleet-wide" not in out:
            bad.append(("the group gone, the hold is released with its reason", out[-700:]))
        if (state(env).get("ASK-1") or {}).get("held"):
            bad.append(("released row is not held", state(env).get("ASK-1")))
    # Missing, and present but unreadable (PR #1381 review, minor): neither releases.
    for breakage in ("missing", "unreadable"):
        with tempfile.TemporaryDirectory() as td:
            env = c.fleet_refusal_world(Path(td), [("ASK-1", "linear-identity"), ("ASK-2", "linear-identity"),
                                                   ("ASK-3", "linear-identity")])
            c.ladder(env, "--fixture", "--apply", script=script)
            log = Path(env["CAP_LADDER_WORKER_LOG"])
            if breakage == "missing":
                log.unlink()
            else:
                log.chmod(0)
            out = c.ladder(env, "--apply", script=script)
            log.exists() and log.chmod(0o644)
            if "re-entered" in out:
                bad.append((f"a {breakage} worker log releases nothing", out[-500:]))
    return bad


def case_unchanged_head(c, script: Path) -> list:
    """Rung 1 keeps PR #10. The cap it answered waits; a new cap at that head takes rung 2."""
    if script != c.LADDER:
        c.write_ladder_copy(script, script.read_text(), full=True)
    bad = []
    for new_cap in (False, True):
        with tempfile.TemporaryDirectory() as td:
            env = c.make_world(Path(td))
            env["CAP_TEST_NO_REWORK"] = "1"         # no commit after the rung: the head stays
            reviews = Path(env["CAP_LADDER_REVIEWS"])
            reviews.mkdir(parents=True, exist_ok=True)
            (reviews / ".round-cap-o_r-pr-10").write_text("")
            c.led(env, "record-capout", "ASK-1", "hit the 3-round cap still at 'REQUEST CHANGES' on PR #10")
            c.ladder(env, "--apply", script=script)
            if new_cap:
                c.led(env, "record-capout", "ASK-1", "hit the 3-round cap still at 'REQUEST CHANGES' on PR #10")
            c.at(env, 1)
            out = c.ladder(env, "--apply", script=script)
            rung = (state(env).get("ASK-1") or {}).get("rung")
            if new_cap and rung != 2:
                bad.append(("a new cap at the same head climbs to rung 2", rung, out[-500:]))
            if not new_cap and (rung != 1 or "waiting on rework" not in out):
                bad.append(("the cap the rung answered waits, with its line", rung, out[-500:]))
    return bad


def case_dead_caps(c, script: Path) -> list:
    """A Done ticket whose ledger row still caps is counted apart, with one line."""
    with tempfile.TemporaryDirectory() as td:
        env = c.make_world(Path(td))
        c.led(env, "record-capout", "ASK-1", "hit the 3-round cap still at 'REQUEST CHANGES' on PR #10")
        c.led(env, "record-capout", "ASK-3", "hit the 3-round cap")      # ASK-3 is completed, no PR
        out = c.ladder(env, "--apply", script=script)
        if "run complete: 1 capped," not in out or "1 closed ticket(s) skipped, not capped" not in out \
                or "(ASK-3)" not in out:
            return [("1 capped, ASK-3 named as closed and skipped", out[-600:])]
    return []


def main() -> int:
    c = load(HERE / "test_cap_ladder.py", "test_cap_ladder_cases")
    print("test_cap_ladder_fleet_release.py")
    cases = [("a WARN that names another log is a test's, not counted", case_leaked_fixture),
             ("only a test failing on 3 tickets makes a pytest fleet", case_own_tests),
             ("a fleet-refusal hold ends when its group ends", case_release),
             ("no rung on a successor still at the head its rung was taken on", case_unchanged_head),
             ("a closed ticket's stale cap is counted apart, with one line", case_dead_caps),
             ("a refusal's failing tests are its own lefthook run's (ASK-7814)", case_own_run_span),
             ("a held ticket that left a standing group re-enters (ASK-7814)", case_release_by_membership)]
    for name, fn in cases:
        bad = fn(c, c.LADDER)
        c.check(name, not bad, bad)
    mutants = [
        ("mutant 1: a scan that counts every WARN, whatever log it names",
         "        if said and not _same_log(said.group(1), path):\n",
         "        if False:\n", case_leaked_fixture),
        ("mutant 2: groups by check alone, ignoring the failing tests",
         "        if named and not any(len(per_test[(check, n)]) >= minimum for n in named):\n",
         "        if False:\n", case_own_tests),
        ("mutant 3: a held sweep that never reads the fleet groups",
         "    if check and fleet_groups is not None and check not in fleet_groups:\n",
         "    if False:\n", case_release),
        ("mutant 6: an existing but unreadable log counts as read",
         "    live_fleet = fleet_groups if refusal_tests is not None else None\n",
         "    live_fleet = fleet_groups if Path(worker_log).is_file() else None\n", case_release),
        ("mutant 4: a climb that ignores the recorded head",
         "    if head and successor and last.get(\"head\") == head and not attempted:\n",
         "    if False:\n", case_unchanged_head),
        ("mutant 9: a new cap at the same head is mistaken for the cap the rung answered",
         "        if round_spent or not worker_attempt or set(sigs) <= set(last.get(\"sigs\") or []):\n",
         "        if True:\n", case_unchanged_head),
        ("mutant 5: dead caps counted in the capped total",
         "    say(f\"run complete: {len(caps) - len(dead)} capped, {done} climbed, \"\n",
         "    say(f\"run complete: {len(caps)} capped, {done} climbed, \"\n", case_dead_caps),
        ("mutant 7: the tests span back to the previous WARN, not the run's banner",
         "        if LEFTHOOK_RUN_RE.search(line):\n",
         "        if False:\n", case_own_run_span),
        ("mutant 8: a hold ends only when its whole group ends",
         "    if check and fleet_groups is not None and issue not in fleet_groups.get(check, []):\n",
         "    if False:\n", case_release_by_membership),
    ]
    for name, old, new, fn in mutants:
        with tempfile.TemporaryDirectory() as td:
            mut = Path(td) / "cap-ladder.py"
            src = c.LADDER.read_text()
            c.write_ladder_copy(mut, src.replace(old, new, 1), full=name.startswith("mutant 9:"))
            c.check(f"{name}: the copy really differs", mut.read_text() != src)
            c.check(f"{name}: turns its case red", bool(fn(c, mut)))
    with tempfile.TemporaryDirectory() as td:
        control = Path(td) / "cap-ladder.py"
        src = c.LADDER.read_text()
        c.write_ladder_copy(control, src)
        c.check("mutant 4 control: the unmutated fast copy passes the unchanged-head case",
                not case_unchanged_head(c, control))
    with tempfile.TemporaryDirectory() as td:
        control = Path(td) / "cap-ladder.py"
        src = c.LADDER.read_text()
        c.write_ladder_copy(control, src, full=True)
        c.check("mutant 9 control: the unmutated copy passes the unchanged-head case",
                not case_unchanged_head(c, control))
    print(f"\n{'FAIL' if c.FAILS else 'PASS'}: {len(c.FAILS)} failed")
    return 1 if c.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
