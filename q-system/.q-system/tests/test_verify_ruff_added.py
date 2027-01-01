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
STUB = '''#!/usr/bin/env python3
import json, re, sys
last = sys.argv[-1]
text = sys.stdin.read() if last == "-" else open("old.py" if last == "." else last).read()
rows = [{"code": m[1], "location": {"row": n}, "message": "stub"}
        for n, line in enumerate(text.splitlines(), 1) for m in re.finditer("# ([EF][0-9]+)", line)]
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
