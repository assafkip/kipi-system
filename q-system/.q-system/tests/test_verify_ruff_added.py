"""verify.sh's ruff step refuses what a commit adds, not what the file already had (ASK-8083).

ruff is a stub on PATH, so this also runs on GitHub, which has no ruff. The stub reports one
finding for each comment `# F401` or `# E711` in the file. The commit check runs in a temp repo.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

Q = Path(__file__).resolve().parents[1]
# Like ruff, the stub names each file it read, and a ruff.toml in the folder it runs in can switch a
# code off. EXE001 is a script with a first line for a shell and no right to run. `# UP017` is found only in a file read by its path: ruff 0.17 resolves the target version so.
STUB = '''#!/usr/bin/env python3
import json, os, re, sys
files = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [sys.argv[-1]]
off = open("ruff.toml").read() if os.path.exists("ruff.toml") else ""
rows = []
for f in files:
    text = sys.stdin.read() if f == "-" else open("old.py" if f == "." else f).read()
    rows += [{"filename": os.path.abspath(f), "code": m[1], "location": {"row": n}, "message": "stub"}
             for n, line in enumerate(text.splitlines(), 1) for m in re.finditer("# ([EFU]P?[0-9]+)", line)
             if m[1] not in off and not (f == "-" and m[1] == "UP017")]
    if text.startswith("#!") and not os.access(f, os.X_OK):
        rows.append({"filename": os.path.abspath(f), "code": "EXE001", "location": {"row": 1}, "message": "stub"})
print(json.dumps(rows))
sys.exit(1 if rows else 0)
'''


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    (r / "scripts").mkdir(parents=True)
    shutil.copy(Q / "verify.sh", r / "verify.sh")
    shutil.copy(Q / "scripts/ruff_added.py", r / "scripts/ruff_added.py")
    (tmp_path / "bin").mkdir()
    (r / "old.py").write_text("a = 1  # F401\nb = 2  # F401\n")
    git(r, "init", "-q")
    git(r, "add", "-A")
    git(r, "commit", "-qm", "base")
    return r


def git(r, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", str(r), *args],
                   check=True, capture_output=True)


def verify(r, name, text, stub=STUB, mode="--staged"):
    ruff = r.parent / "bin/ruff"
    ruff.write_text(stub)
    ruff.chmod(0o755)
    (r / name).write_text(text)
    git(r, "add", "-A")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(PATH=f"{ruff.parent}{os.pathsep}{env['PATH']}", KIPI_VERIFY_THROTTLED="1")
    p = subprocess.run(["bash", str(r / "verify.sh"), mode], cwd=r, env=env,
                       capture_output=True, text=True, timeout=60, check=False)
    return p.returncode, p.stdout + p.stderr


def test_a_new_file_with_a_finding_is_refused(repo):
    rc, out = verify(repo, "new.py", "x = 1  # F401\n")
    assert rc == 1 and "new.py: F401 had 0, now 1" in out, out


def test_one_more_finding_in_an_old_file_is_refused(repo):
    rc, out = verify(repo, "old.py", "a = 1  # F401\nb = 2  # F401\nc = 3  # E711\n")
    assert rc == 1 and "old.py: E711 had 0, now 1" in out, out
    assert "F401 had" not in out, out


def test_old_findings_that_only_moved_pass(repo):
    rc, out = verify(repo, "old.py", "z = 0\n\na = 1  # F401\nb = 2  # F401\n")
    assert rc == 0, out


def test_both_versions_are_read_the_same_way(repo):
    (repo / "old.py").write_text("a = 1  # UP017\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "an old finding that only a read by path sees")
    rc, out = verify(repo, "old.py", "z = 0\na = 1  # UP017\n")
    assert rc == 0, out


def test_ruff_settings_that_are_not_staged_change_nothing(repo):
    (repo / ".git/info/exclude").write_text("ruff.toml\n")
    (repo / "ruff.toml").write_text('ignore = ["F401"]\n')
    rc, out = verify(repo, "old.py", "z = 0\na = 1  # F401\nb = 2  # F401\n")
    assert rc == 0, out


@pytest.mark.parametrize("before, after, want", [(None, 0o755, 0), (None, 0o644, 1), (0o755, 0o644, 1), (0o644, 0o644, 0)])
def test_the_right_to_run_a_script_is_read_from_each_version(repo, before, after, want):
    tool = repo / "tool.py"
    if before:
        tool.write_text("#!/usr/bin/env python3\n")
        tool.chmod(before)
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "the script as it was")
    tool.touch()
    tool.chmod(after)
    rc, out = verify(repo, "tool.py", "#!/usr/bin/env python3\nx = 1\n")
    assert rc == want and ("tool.py: EXE001 had 0, now 1" in out) == bool(want), out


@pytest.mark.parametrize("text, want", [("a = 1  # F401\n", 1), ("a = 1\n", 0)])
def test_without_the_helper_every_finding_still_fails(repo, text, want):
    (repo / "scripts/ruff_added.py").unlink()
    rc, out = verify(repo, "old.py", text)
    assert rc == want and "can't open file" not in out, out


@pytest.mark.parametrize("stub", [
    "#!/bin/sh\necho boom >&2\nexit 2\n",
    "#!/bin/sh\necho not json\n",
    "#!/bin/sh\necho '[{\"code\":\"F401\",\"location\":{\"row\":1},\"message\":\"stub\"}]'\n",
    "#!/bin/sh\nexit 1\n",
])
def test_a_ruff_that_cannot_answer_is_refused(repo, stub):
    rc, out = verify(repo, "old.py", "z = 0\n", stub)
    assert rc == 1 and "ruff could not check" in out, out


def test_the_full_run_prints_the_total(repo):
    rc, out = verify(repo, "old.py", "a = 1  # F401\nb = 2  # F401\n", mode="--full")
    assert rc == 1 and "2 ruff finding(s) in the whole tree" in out, out


def test_a_clean_full_run_passes(repo):
    rc, out = verify(repo, "old.py", "a = 1\n", mode="--full")
    assert rc == 0 and "0 ruff finding(s) in the whole tree" in out, out


def test_a_full_run_whose_ruff_cannot_answer_is_refused(repo):
    rc, out = verify(repo, "old.py", "z = 0\n", "#!/bin/sh\nexit 2\n", mode="--full")
    assert rc == 1 and "ruff could not check" in out, out


def test_a_base_commit_that_does_not_exist_is_refused(repo):
    ruff = repo.parent / "bin/ruff"
    ruff.write_text(STUB)
    ruff.chmod(0o755)
    p = subprocess.run([str(Q / "scripts/ruff_added.py"), str(repo), str(repo), "0" * 40], input="old.py\n",
                       env={**os.environ, "PATH": f"{ruff.parent}{os.pathsep}{os.environ['PATH']}"},
                       capture_output=True, text=True, timeout=60, check=False)
    assert p.returncode == 2 and "ruff could not check: cannot read 000" in p.stdout, p.stdout + p.stderr
