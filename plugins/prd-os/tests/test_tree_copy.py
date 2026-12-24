"""A deliberate break never sits in a tree somebody commits or reads from (ASK-7973).

Two commits of PR 1648 carried one on 2026-12-24. Real git repos in tmp_path; the check under
mutate.py is a real command that reads the real tree while the break is in the copy.
"""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

PLUGINS = Path(__file__).resolve().parents[2]
SCRIPTS = PLUGINS / "prd-os" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import tree_copy  # noqa: E402

GOOD = "VALUE = 1\n"
BROKEN = "VALUE = 2\n"


def git(at, *args):
    return subprocess.run(["git", "-C", str(at), "-c", "user.name=t", "-c", "user.email=t@example.com",
                           *args], check=True, capture_output=True, text=True).stdout


@pytest.fixture
def tree(tmp_path):
    top = tmp_path.resolve() / "tree"
    (top / "src").mkdir(parents=True)
    (top / "src/subject.py").write_text(GOOD)
    (top / "check.py").write_text(
        "import pathlib, sys\n"
        "at = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path('src/subject.py')\n"
        "sys.exit(0 if at.read_text().startswith('VALUE = 1') else 1)\n")
    (top / ".gitignore").write_text("*.local\n")
    git(top, "init", "-q")
    git(top, "add", ".")
    git(top, "commit", "-q", "-m", "one")
    return top


def mutate(tree, *cmd, cwd=None, spelled=None):
    return subprocess.run(
        [sys.executable, str(SCRIPTS / "mutate.py"), "--json", "--file", str(spelled or "src/subject.py"),
         "--anchor", "VALUE = 1", "--replacement", "VALUE = 2", "--", *cmd],
        cwd=str(cwd or tree), capture_output=True, text=True)


def verdict(result):
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_the_real_file_never_changes_while_the_break_runs(tree, tmp_path):
    seen, real = tmp_path / "seen", tmp_path / "link"
    real.symlink_to(tree)  # a second name for the real tree, which the tool does not translate
    r = mutate(tree, "bash", "-c", f"cat '{real}/src/subject.py' >> '{seen}'; pwd >> '{seen}'; python3 check.py")
    assert verdict(r)["verdict"] == "KILLED", r.stdout + r.stderr
    lines = seen.read_text().splitlines()
    assert lines[::2] == [GOOD.strip()] * 3, "the break was in the real tree"
    assert str(tree) not in lines[1::2]


@pytest.mark.parametrize("how", ["relative", "absolute", "through a link", "from a folder below"])
def test_the_check_reads_the_break_however_the_tree_is_spelled(tree, tmp_path, how):
    (tmp_path / "link").symlink_to(tree)
    top = {"absolute": tree, "through a link": tmp_path / "link"}.get(how)
    if top:
        r = mutate(tree, sys.executable, f"{top}/check.py", f"{top}/src/subject.py", spelled=f"{top}/src/subject.py")
    elif how == "relative":
        r = mutate(tree, sys.executable, "check.py")
    else:
        r = mutate(tree, sys.executable, "../check.py", "subject.py", cwd=tree / "src", spelled="subject.py")
    assert verdict(r)["verdict"] == "KILLED", r.stdout + r.stderr
    assert verdict(r)["file"].endswith("subject.py") and "kipi-break-" not in verdict(r)["file"]


def test_a_run_from_outside_the_tree_is_refused(tree, tmp_path):
    r = mutate(tree, sys.executable, "tree/check.py", "tree/src/subject.py", cwd=tmp_path,
               spelled="tree/src/subject.py")
    assert r.returncode == 2 and "from inside" in r.stderr


def test_the_copy_holds_what_the_tree_holds_and_shares_no_index(tree):
    (tree / "src/subject.py").write_text(GOOD + "# not committed\n")
    (tree / "new.py").write_text("new\n")
    (tree / "mine.local").write_text("ignored\n")
    (tree / ".claude/worktrees/other").mkdir(parents=True)
    (tree / ".claude/state").mkdir()
    git(tree, "add", "new.py")
    before = git(tree, "status", "--porcelain")
    with tree_copy.tree_copy(tree) as copy:
        at = Path(copy)
        assert (at / "src/subject.py").read_text().endswith("# not committed\n")
        assert (at / "mine.local").exists() and (at / ".claude/state").is_dir()
        assert not (at / ".claude/worktrees").exists()
        assert "A  new.py" in git(at, "status", "--porcelain")
        git(at, "add", "-A")
        git(at, "commit", "-q", "-m", "in the copy")
    assert git(tree, "status", "--porcelain") == before
    assert git(tree, "log", "--format=%s").split() == ["one"]
    assert not at.exists() and len(git(tree, "worktree", "list").splitlines()) == 1


def test_a_stopped_run_leaves_no_copy(tree, tmp_path):
    started = tmp_path / "started"
    p = subprocess.Popen([sys.executable, str(SCRIPTS / "mutate.py"), "--file", "src/subject.py", "--anchor",
                          "VALUE = 1", "--replacement", "VALUE = 2", "--", "bash", "-c",
                          f"touch {str(started)!r}; exec sleep 60"], cwd=str(tree),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(300):
        if started.exists():
            break
        time.sleep(0.1)
    p.send_signal(signal.SIGTERM)
    p.wait(timeout=30)
    assert len(git(tree, "worktree", "list").splitlines()) == 1


def commit_step(tree):
    return subprocess.run([sys.executable, str(SCRIPTS / "tree_copy.py")], cwd=str(tree),
                          capture_output=True, text=True)


def test_a_commit_is_refused_until_the_typed_break_is_put_back(tree):
    assert commit_step(tree).returncode == 0
    (tree / "check.py").write_text((tree / "check.py").read_text() + "# a real edit\n")
    (tree / "src/subject.py").write_text(BROKEN)
    tree_copy.mark(tree, "wrong-value")
    r = commit_step(tree)
    assert r.returncode == 1 and "wrong-value" in r.stderr and "src/subject.py" in r.stderr
    (tree / "src/subject.py").write_text(GOOD)
    assert commit_step(tree).returncode == 0, "the break is back; the real edit may be committed"


def test_the_kipi_dsse_twin_is_byte_identical():
    assert (PLUGINS / "kipi-dsse/scripts/tree_copy.py").read_bytes() == (SCRIPTS / "tree_copy.py").read_bytes()


def test_the_commit_hook_runs_it():
    hook = PLUGINS.parent / "lefthook.yml"
    if not hook.exists():
        pytest.skip("not the skeleton")
    before_push = hook.read_text().split("\npre-push:")[0]
    assert "run: python3 plugins/kipi-dsse/scripts/tree_copy.py" in before_push
    assert os.path.exists(PLUGINS / "kipi-dsse/scripts/tree_copy.py")
