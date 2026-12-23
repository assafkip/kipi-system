"""base_red.py reads every suite verify.sh can print (ASK-7814).

The scar, PR #1482: the reader was written from three saved refusals, all with long suite
names. Two review rounds each found one more shape verify.sh prints and it did not read. So
nothing here is a saved sample: the real verify.sh runs on a small repo with a red test in
every suite this repo's own .verify-suites names, and base_red.py reads what came out. A new
suite or a new print format turns this red. Every repo is a throwaway under tmp_path.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SYS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYS / "scripts"))
import base_red  # noqa: E402

SUITES = [x for x in (SYS.parents[1] / ".verify-suites").read_text().splitlines()
          if x.strip() and not x.startswith("#")]
RED = "def test_red():\n    assert False\n"


def _git(repo, *a):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *a],
                          check=True, capture_output=True, text=True, env=env).stdout


def _red_file(suite):
    return suite if suite.endswith(".py") else f"{suite}/test_red_{SUITES.index(suite)}.py"


def _verify(repo, mode):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "KIPI_"))}
    env.update(KIPI_VERIFY_PYTHON=sys.executable, KIPI_VERIFY_THROTTLED="1", KIPI_VERIFY_NO_XDIST="1")
    r = subprocess.run(["bash", "q-system/.q-system/verify.sh", mode], cwd=repo, env=env,
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 1, r.stdout[-1500:] + r.stderr[-500:]
    return r.stdout + r.stderr + "\N{BOXING GLOVE} verify: refused (1.00 seconds)\n"


def _make(tmp_path, files):
    """A clone whose origin/main holds `files` and the real verify.sh."""
    seed = tmp_path / "seed"
    (seed / "q-system" / ".q-system").mkdir(parents=True)
    for f in ("verify.sh", "verify_select.py"):
        shutil.copy(SYS / f, seed / "q-system" / ".q-system" / f)
    for rel, text in files.items():
        (seed / rel).parent.mkdir(parents=True, exist_ok=True)
        (seed / rel).write_text(text)
    _git(tmp_path, "init", "-q", "-b", "main", str(seed))
    _git(seed, "add", "-A")
    _git(seed, "commit", "-qm", "seed")
    _git(tmp_path, "clone", "-q", str(seed), str(tmp_path / "repo"))
    return tmp_path / "repo"


@pytest.fixture(autouse=True)
def _own_ledger(tmp_path, monkeypatch):
    monkeypatch.setenv("KIPI_BASE_RED_LEDGER", str(tmp_path / "base-red.json"))
    monkeypatch.setenv("KIPI_VERIFY_PYTHON", sys.executable)


@pytest.fixture
def every_suite(tmp_path):
    return _make(tmp_path, {".verify-suites": "\n".join(SUITES) + "\n",
                            **{_red_file(s): RED for s in SUITES}})


def _build(repo, issue="ASK-1"):
    _git(repo, "switch", "-qc", f"sana/{issue.lower()}")
    (repo / "note.md").write_text("the build\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "build")


def _paths(groups):
    return {os.path.normpath(os.path.join(g["suite"], n.split("::")[0])) for g in groups for n in g["failed"]}


def test_every_suite_verify_prints_is_read_and_replayed(every_suite):
    text = _verify(every_suite, "--full")
    groups = base_red.parse_refusal(text)
    assert groups and len(groups) == len(SUITES), text
    assert _paths(groups) == {_red_file(s) for s in SUITES}, groups
    _build(every_suite)
    rc, line = base_red.refusal("ASK-1", str(every_suite), text)
    assert rc == base_red.NEW, line


def test_the_commit_door_prints_a_count_and_is_read_too(every_suite):
    for s in SUITES:
        (every_suite / _red_file(s)).write_text(RED + "# touched\n")
    _git(every_suite, "add", "-A")
    text = _verify(every_suite, "--staged")
    assert "(1 selected)" in text
    groups = base_red.parse_refusal(text)
    assert groups and _paths(groups) == {_red_file(s) for s in SUITES}, (groups, text)


def test_a_long_commit_never_skips_a_suite_that_owns_a_file(tmp_path):
    # A list longer than the pipe buffer makes the 1-in-20 skip happen every time.
    repo = _make(tmp_path, {".verify-suites": "a_dir\na_test_file.py\n", "a_dir/test_red.py": "\n",
                            "a_test_file.py": "\n"})
    for rel in ("a_dir/test_red.py", "a_test_file.py"):
        (repo / rel).write_text(RED)
    (repo / "z").mkdir()
    for n in range(1200):
        (repo / "z" / f"{'long-name-' * 12}{n}.txt").touch()
    _git(repo, "add", "-A")
    text = _verify(repo, "--staged")
    groups = base_red.parse_refusal(text)
    assert groups and _paths(groups) == {"a_dir/test_red.py", "a_test_file.py"}, text


def test_a_repo_with_no_manifest_is_read_and_replayed(tmp_path):
    repo = _make(tmp_path, {"tests/test_red.py": RED})
    text = _verify(repo, "--full")
    _build(repo)
    rc, line = base_red.refusal("ASK-1", str(repo), text)
    assert rc == base_red.NEW and "tests/test_red.py::test_red" in line, (line, text)


def test_a_failure_the_replay_would_not_cover_is_never_excused(tmp_path):
    # The red test is main's; the fixture error beside it is the build's own.
    repo = _make(tmp_path, {"tests/test_red.py": RED, "tests/test_ok.py": "def test_ok():\n    pass\n"})
    _build(repo)
    (repo / "tests" / "test_ok.py").write_text(
        "import pytest\n\n\n@pytest.fixture\ndef f():\n    raise ValueError\n\n\ndef test_ok(f):\n    pass\n")
    text = _verify(repo, "--full")
    assert "ERROR tests/test_ok.py::test_ok" in text
    rc, line = base_red.refusal("ASK-1", str(repo), text)
    assert rc == base_red.NOT_BASE_RED, line
    (repo / "tests" / "test_ok.py").write_text(
        "import pytest\n\n\n@pytest.mark.parametrize('n', range(201))\ndef test_ok(n):\n    assert False\n")
    text = _verify(repo, "--full")
    assert "more failure lines (capped)" in text
    assert base_red.parse_refusal(text) is None


def test_a_test_that_could_not_be_replayed_is_not_called_the_builds_fault(tmp_path):
    repo = _make(tmp_path, {"tests/test_red.py": RED})
    text = _verify(repo, "--full")
    _build(repo)
    rc, line = base_red.refusal("ASK-1", str(repo), text.replace("test_red.py", "test_gone.py"))
    assert rc == base_red.NOT_BASE_RED and "could not be replayed" in line, line
