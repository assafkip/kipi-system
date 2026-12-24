"""A passed test's temp folder goes at once, a failed one keeps it (ASK-7562).

pytest keeps the last three runs, and leaves the folder of a killed run for 3 days whatever
that count is: 911 MB in 45 folders on a full disk, 2026-12-23. Both doors are run here for
real: verify.sh, which every repo of the fleet has, and this repo's own pytest.ini.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TESTS = """
def test_passes(tmp_path):
    (tmp_path / "of-the-passed").write_text("x")

def test_fails(tmp_path):
    (tmp_path / "of-the-failed").write_text("x")
    assert %s
"""


def left(temp):
    return sorted(p.name for p in temp.rglob("of-the-*"))


def env_for(temp):
    temp.mkdir()
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("PYTEST_", "GIT_", "KIPI_VERIFY"))}
    return dict(env, TMPDIR=str(temp), PYTEST_DEBUG_TEMPROOT=str(temp))


def test_pytest_ini_keeps_only_what_failed(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    shutil.copy(ROOT / "pytest.ini", repo / "pytest.ini")
    (repo / "test_two.py").write_text(TESTS % "False")
    temp = tmp_path / "temp"
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_two.py"],
                       cwd=repo, env=env_for(temp), capture_output=True, text=True, timeout=120)
    assert "1 failed, 1 passed" in r.stdout, r.stdout + r.stderr
    assert left(temp) == ["of-the-failed"]


def test_verify_keeps_nothing_of_a_passed_test(tmp_path):
    repo = tmp_path / "repo"
    (repo / "suite").mkdir(parents=True)
    # Written where the run can be proven: the temp folder itself is gone afterwards.
    ran = tmp_path / "ran"
    (repo / "suite" / "test_two.py").write_text(TESTS % ("open(%r, 'w').write('yes')" % str(ran)))
    (repo / ".verify-suites").write_text("suite/test_two.py\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t.co",
                    "commit", "-qm", "x"], check=True)
    temp = tmp_path / "temp"
    # THROTTLED=1: this run never stands in line for the machine's one verify lock.
    env = dict(env_for(temp), KIPI_VERIFY_THROTTLED="1")
    r = subprocess.run(["bash", str(ROOT / "q-system/.q-system/verify.sh"), "--full"],
                       cwd=repo, env=env, capture_output=True, text=True, timeout=300)
    assert ran.exists(), r.stdout + r.stderr
    assert left(temp) == []
