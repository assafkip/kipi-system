"""A refusal for disk names the scratch folder that grew, from the cleaner's own data (ASK-7562)."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
SESSION = "123456789012"


@pytest.fixture
def mac(tmp_path):
    """A home and a Claude temp root with two scratch folders: old.big is larger, new grew."""
    home, temp = tmp_path / "home", tmp_path / "ctmp"
    (home / ".config" / "kipi").mkdir(parents=True)
    pad = temp / "s" / SESSION / "scratchpad"
    for name, mb in (("small", 1), ("new", 6)):
        (pad / name / "deep").mkdir(parents=True)
        (pad / name / "deep" / "f").write_bytes(os.urandom(mb << 20))
    os.utime(pad / "new" / "deep" / "f", (1577836800, 1577836800))   # a copy that kept its dates
    config = tmp_path / "reaper.json"
    config.write_text(json.dumps({"refuse_worktree_below_gb": 10 ** 6}))
    # Not a copy of os.environ: pytest prints a fixture when its test fails (PR 1787).
    env = dict(PATH=os.environ["PATH"], HOME=str(home), JANITOR_HOME=str(home), JANITOR_CLAUDETMP=str(temp),
               JANITOR_TMPBASE=str(tmp_path / "t"), JANITOR_SYSTMP=str(tmp_path / "st"), JANITOR_LIVE="[]",
               JANITOR_NO_NOTIFY="1", JANITOR_NO_OPENFILES="1", JANITOR_NO_UV="1", JANITOR_PROCS="[]",
               JANITOR_FREE_GB="5.5", KIPI_WORKTREE_REAPER_CONFIG=str(config))
    return home, pad, env


def look(env):
    r = subprocess.run([sys.executable, str(SCRIPTS / "disk_janitor.py"), "--floor-check", "--floor-gb", "5"],
                       env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr


def answers(env):
    """What a script's --check and the hook on a new tree, a test run and a commit say."""
    guard = [sys.executable, str(SCRIPTS / "worktree-disk-floor.py")]
    out = [subprocess.run([*guard, "--check"], env=env, capture_output=True, text=True, timeout=60).stdout]
    for command in ("git worktree add ../x", "pytest -q", "git commit -m x"):
        out.append(subprocess.run(guard, env=env, capture_output=True, text=True, timeout=60, input=json.dumps(
            {"tool_name": "Bash", "tool_input": {"command": command}})).stdout)
    return out


def test_the_refusal_names_the_folder_its_size_and_its_session(mac):
    home, pad, env = mac
    look(env)
    check, tree, test, commit = answers(env)
    for text in (tree, test):
        assert "%s, 6 MB, session %s." % (pad / "new", SESSION) in text and "to your lead" in text, text
    # The worker and the dispatcher put more words behind this line, and their tests read it whole.
    assert check.rstrip().endswith("-> UNDER"), check
    assert '"deny"' in tree and '"deny"' in test
    assert "scratch folder" not in commit      # a commit is not refused


def test_an_old_look_names_nothing_and_the_refusal_stands(mac):
    home, _pad, env = mac
    look(env)
    state = home / ".config" / "kipi" / "disk-janitor-floor.json"
    data = json.loads(state.read_text())
    data["grew"]["at"] = time.time() - 1900
    for text in (json.dumps(data), "not json", None):
        state.unlink() if text is None else state.write_text(text)
        check, tree, _test, _commit = answers(env)
        assert "scratch folder" not in check + tree
        assert "UNDER" in check and '"deny"' in tree


def test_less_than_a_megabyte_is_no_name(mac):
    home, pad, env = mac
    for name in ("small", "new"):
        (pad / name / "deep" / "f").write_bytes(b"a log line\n")
    look(env)
    assert json.loads((home / ".config" / "kipi" / "disk-janitor-floor.json").read_text())["grew"] is None
