#!/usr/bin/env python3
"""The ladder tests never resolve their run record under the caller's home.

The import-time touch in the copied ladder makes a leaked default path visible
without changing a production script or waiting for a particular ladder case to
write a run. Subprocess runs exit before reaching that probe; direct imports do
not. Every tested file still runs its complete, ordinary set of cases.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
REPO = SCRIPTS.parents[2]
TEST_FILES = ("test_cap_ladder.py", "test_cap_ladder_cap_rate.py")


def _probe_scripts(root: Path) -> Path:
    """A real script tree, except for an import-only RUNS-path tripwire."""
    scripts = root / "q-system/.q-system/scripts"
    scripts.mkdir(parents=True)
    for source in SCRIPTS.iterdir():
        (scripts / source.name).symlink_to(source)
    ladder = scripts / "cap-ladder.py"
    ladder.unlink()
    ladder.write_text((SCRIPTS / "cap-ladder.py").read_text() + """
# Isolation probe: imports must never resolve RUNS under the caller's home.
RUNS.parent.mkdir(parents=True, exist_ok=True)
RUNS.touch()
""")
    (scripts.parent / "cap-states.json").symlink_to(SCRIPTS.parent / "cap-states.json")
    (root / "plugins").symlink_to(REPO / "plugins", target_is_directory=True)
    return scripts


@pytest.mark.parametrize("test_file", TEST_FILES)
def test_ladder_tests_have_their_own_state_home(test_file, tmp_path):
    home = tmp_path / "home"
    xdg = tmp_path / "xdg"
    home.mkdir()
    xdg.mkdir()
    probe = _probe_scripts(tmp_path / "probe-tree")
    env = dict(os.environ)
    for name in ("CAP_LADDER_STATE", "CAP_LADDER_RUNS", "CAP_LADDER_FINISH_RUNS"):
        env.pop(name, None)
    env.update(HOME=str(home), XDG_STATE_HOME=str(xdg),
               CAP_LADDER_TEST_ROOT=str(probe), PYTHONDONTWRITEBYTECODE="1")
    run = subprocess.run([sys.executable, str(HERE / test_file)], env=env,
                         capture_output=True, text=True, stdin=subprocess.DEVNULL,
                         timeout=180)
    output = run.stdout + run.stderr
    assert run.returncode == 0, output[-5000:]
    leaked = [*home.rglob("cap-ladder/runs.jsonl"),
              *xdg.rglob("cap-ladder/runs.jsonl")]
    assert not leaked, f"{test_file} resolved a run record outside its own state home: {leaked}"


def test_worker_refusal_prologue_redirects_ladder_records(tmp_path):
    """Execute the real test setup, then make the same run-record write.

    The full worker-refusal suite needs a loopback fixture server.  This probe
    stops immediately before that server and exercises the environment every
    one of its worker invocations inherits, so it also runs where sockets are
    unavailable.
    """
    source = (HERE / "test-worker-refusal.sh").read_text()
    marker = "# --- fixture Linear: two ready in-repo issues"
    prologue, separator, _ = source.partition(marker)
    assert separator, "worker-refusal fixture boundary moved"
    home = tmp_path / "caller-home"
    home.mkdir()
    probe = tmp_path / "worker-refusal-isolation-probe.sh"
    probe.write_text(prologue + f'''
# The temporary prologue file is not in the real test directory.
REPO_SCRIPTS={str(SCRIPTS)!r}
python3 "$REPO_SCRIPTS/cap-ladder.py" run-record \\
  --issue ASK-8300 --slug example/repo --pr 8300 \\
  --branch sana/ask-8300 --run-id isolation-probe --kind rework \\
  --outcome ran --head-before before --head-after after
record="${{CAP_LADDER_RUNS:-$HOME/.local/state/kipi/cap-ladder/runs.jsonl}}"
[ -s "$record" ] || {{ echo "FAIL: probe wrote no run record"; exit 1; }}
for name in CAP_LADDER_STATE CAP_LADDER_RUNS CAP_LADDER_FINISH_RUNS; do
  eval "value=\\${{$name:-}}"
  case "$value" in
    "$WORK"/*) ;;
    *) echo "FAIL: $name escapes the test temporary directory: ${{value:-unset}}"; exit 1 ;;
  esac
done
''')
    # A caller's explicit paths win over HOME, so make those the fake live
    # record too.  The setup under test must replace them, not merely inherit.
    live = home / ".local/state/kipi/cap-ladder"
    env = dict(os.environ, HOME=str(home), XDG_STATE_HOME=str(tmp_path / "caller-xdg"),
               CAP_LADDER_STATE=str(live / "state.json"),
               CAP_LADDER_RUNS=str(live / "runs.jsonl"),
               CAP_LADDER_FINISH_RUNS=str(live / "finish-runs.jsonl"))
    run = subprocess.run(["bash", str(probe)], env=env, capture_output=True,
                         text=True, stdin=subprocess.DEVNULL, timeout=30)
    output = run.stdout + run.stderr
    leaked = list(home.rglob("cap-ladder/runs.jsonl"))
    assert run.returncode == 0 and not leaked, f"{output}\nleaked: {leaked}"
