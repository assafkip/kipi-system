"""ASK-6957: no test can consume a live alert, write the live Notion board, or
file a real Linear ticket.

Three leaks, one root cause: each guard keyed on PYTEST_CURRENT_TEST alone.
  1. voice-stop-gate --drain-only drained the reporter's pending page with
     `--drain-page` (which deletes what it returns) and handed it to
     slack-notify.sh, which refuses under pytest. The page was lost.
  2. board_rows.collect refused only under PYTEST_CURRENT_TEST, so a scrubbed
     subprocess or a bash suite reached the real token file and DEFAULT_DB.
  3. alert-to-linear.py, called directly from a bash suite with no
     KIPI_LINEAR_API_URL, filed for real.

Nothing here touches a live path: the drain runs in a throwaway instance tree
with a stub reporter, the board and Linear writers are stubbed in-process.
Each fix has a control that proves the test can see the bad outcome.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))


# ---------------------------------------------------------------- 1. drain page
def _instance_with_pending_page(tmp_path):
    root = tmp_path / "instance"
    scripts = root / "q-system" / ".q-system" / "scripts"
    data = root / "q-system" / ".q-system" / "data"
    scripts.mkdir(parents=True)
    data.mkdir(parents=True)
    shutil.copy(SCRIPTS / "voice-stop-gate.py", scripts / "voice-stop-gate.py")
    # The gate returns before draining when the alert script is missing, so a
    # stub must exist for the drain to be reachable at all.
    (scripts / "slack-notify.sh").write_text("#!/bin/sh\nexit 0\n")
    page = tmp_path / "page.pending"
    page.write_text("drift: 3 posts unscored\n")
    stub = tmp_path / "stub_reporter.py"
    stub.write_text(
        "import os, sys\n"
        f"page = {str(page)!r}\n"
        "if '--drain-page' in sys.argv and os.path.exists(page):\n"
        "    print(open(page).read().strip())\n"
        "    os.unlink(page)\n"
    )
    (data / "authorship-reporter.path").write_text(str(stub) + "\n")
    return scripts / "voice-stop-gate.py", page


def _drain(gate, env):
    full = {k: v for k, v in os.environ.items() if k != "KIPI_ALERT_CAPTURE"}
    full.update(env)
    return subprocess.run([sys.executable, str(gate), "--drain-only"], input="",
                          capture_output=True, text=True, timeout=30, env=full)


def test_drain_under_pytest_leaves_the_pending_page(tmp_path):
    gate, page = _instance_with_pending_page(tmp_path)
    r = _drain(gate, {"PYTEST_CURRENT_TEST": "test_live_state_guards.py::x"})
    assert r.returncode == 0, r.stderr
    assert page.exists(), "the drain consumed a page that slack-notify would refuse to file"


def test_control_drain_with_capture_does_consume_the_page(tmp_path):
    """Proves the stub path is reachable: with a capture sink the page can be
    delivered, so it is drained. Without this the test above could pass on a
    stub that never runs."""
    gate, page = _instance_with_pending_page(tmp_path)
    r = _drain(gate, {"PYTEST_CURRENT_TEST": "x",
                      "KIPI_ALERT_CAPTURE": str(tmp_path / "cap.txt")})
    assert r.returncode == 0, r.stderr
    assert not page.exists(), "the stub reporter was never reached"


# --------------------------------------------------------------- 2. board_rows
class _ReachedTheBoard(Exception):
    pass


def _arm_board(monkeypatch):
    import board_rows
    import consulting_board
    seen = []
    monkeypatch.setattr(board_rows, "_credentials",
                        lambda tf=None, df=None: (seen.append("live-credentials") or ("tok", "db")))

    def _reached(*_a, **_k):
        raise _ReachedTheBoard()
    monkeypatch.setattr(consulting_board, "buckets", _reached)
    # Outside pytest's own marker, as in a scrubbed subprocess or a bash suite.
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("KIPI_BRIEF_DRY_RUN", raising=False)
    return board_rows


def test_board_write_without_live_flag_is_refused(monkeypatch):
    board_rows = _arm_board(monkeypatch)
    monkeypatch.delenv("KIPI_BOARD_LIVE", raising=False)
    rows, err = board_rows.collect(None, {})
    assert rows == [] and "no explicit live flag" in (err or ""), err


def test_control_board_write_with_live_flag_reaches_the_board(monkeypatch):
    board_rows = _arm_board(monkeypatch)
    monkeypatch.setenv("KIPI_BOARD_LIVE", "1")
    with pytest.raises(_ReachedTheBoard):
        board_rows.collect(None, {})


def test_morning_brief_sets_the_live_flag():
    src = (SCRIPTS / "morning-brief.py").read_text(encoding="utf-8")
    assert 'os.environ["KIPI_BOARD_LIVE"] = "1"' in src


# ---------------------------------------------------------- 3. alert-to-linear
def _load_writer():
    spec = importlib.util.spec_from_file_location("_a2l_6957", SCRIPTS / "alert-to-linear.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_CHILD = (
    "import importlib.util, sys\n"
    "s = importlib.util.spec_from_file_location('a2l', sys.argv[1])\n"
    "m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
    "filed = []\n"
    "m.file_and_drain = lambda msg: (filed.append(msg) or (0, []))\n"
    "rc = m.main(['alert-to-linear.py', 'fixture alert ASK-6957'])\n"
    "print('FILED' if filed else 'NOT-FILED', rc)\n"
)


def test_writer_refuses_when_an_ancestor_runs_a_test():
    """A child of this pytest process, as a bash suite's call would be. With
    PYTEST_CURRENT_TEST and the API URL both scrubbed, only the ancestor walk
    stands between the call and a real filing. The child stubs file_and_drain,
    so even the red run on main files nothing."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTEST_CURRENT_TEST", "KIPI_LINEAR_API_URL",
                        "KIPI_ALERT_CAPTURE", "KIPI_NOTIFY_TEST_ISOLATED")}
    r = subprocess.run([sys.executable, "-c", _CHILD, str(SCRIPTS / "alert-to-linear.py")],
                       capture_output=True, text=True, timeout=60, env=env)
    assert r.stdout.split() == ["NOT-FILED", "4"], (r.stdout, r.stderr[-400:])


def test_control_isolated_suite_still_reaches_the_writer(monkeypatch):
    a2l = _load_writer()
    filed = []
    monkeypatch.setattr(a2l, "file_and_drain", lambda m: (filed.append(m) or (0, [])))
    for var in ("PYTEST_CURRENT_TEST", "KIPI_LINEAR_API_URL", "KIPI_ALERT_CAPTURE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("KIPI_NOTIFY_TEST_ISOLATED", "1")
    a2l.main(["alert-to-linear.py", "isolated alert"])
    assert filed == ["isolated alert"]


@pytest.mark.parametrize("cmd,want", [
    ("bash /tmp/x/test-notify.sh", True),
    ("/bin/bash q-system/.q-system/scripts/test/test_thing.py", True),
    ("python3 -m pytest -q", True),
    ("/opt/homebrew/bin/pytest -q", True),
    ("bash -lc test-notify.sh", False),
    ("python3 morning-brief.py --inbox-only", False),
    ("/usr/sbin/cron", False),
    ("claude -p", False),
])
def test_ancestor_command_classifier(cmd, want):
    assert _load_writer()._is_test_cmd(cmd) is want


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
