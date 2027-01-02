"""A PR branch is tested once, on GitHub; every other commit is tested here (ASK-7719).

Each case is a throwaway repo with the REAL verify.sh, throttle and tests_on_github.py,
and a fake `gh` that prints a recorded GitHub answer. The fixture suite holds one test
that is always red: a commit that goes through did not run it, a commit that is refused
with its name in the output did.

2026-12-23: a one-line PR waited 8 minutes at the commit, 5.5 at the push and 25 on GitHub.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
QS = "q-system/.q-system/"
SHIPPED = [QS + "verify.sh", QS + "verify_select.py", QS + "scripts/verify-throttle.sh",
           QS + "scripts/tests_on_github.py", QS + "scripts/blocked-paths-check.sh",
           QS + "scripts/prepush-capability-gate.sh"]
RED = "test_red.py::test_always_red"
# `gh api repos/OWNER/NAME/branches/main` on 2026-12-23, the fields the helper reads.
GUARDED = {"name": "main", "protected": True, "protection": {"enabled": True, "required_status_checks": {
    "enforcement_level": "everyone", "contexts": ["validate", "kipi/reviewer-approved", "verify"]}}}
# launchd hands fleet-health-daily.py PATH=/usr/bin:/bin:/usr/sbin:/sbin, while the
# Mac-only secret check needs Homebrew's lefthook and gitleaks.
MAC_TOOL_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local" / "bin"))


def _tool_path() -> str:
    return os.pathsep.join([os.environ.get("PATH", ""), *MAC_TOOL_DIRS])


def _env(d: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "KIPI_VERIFY"))}
    env.pop("CI", None)  # the throttle and the setup gate stand aside on CI; this is a Mac commit
    return {**env, "PATH": f"{d.parent / 'bin'}:{_tool_path()}", "KIPI_VERIFY_NO_XDIST": "1",
            "KIPI_VERIFY_LOCK_DIR": str(d.parent / "lock"), "KIPI_VERIFY_LOCK_WAIT": "1",
            "KIPI_VERIFY_LOCK_POLL": "0.2"}


def _git(d: Path, *args) -> str:
    return subprocess.run(["git", "-C", str(d), *args], env=_env(d), check=True,
                          capture_output=True, text=True).stdout.strip()


def _github(d: Path, answer) -> None:
    gh = d.parent / "bin" / "gh"
    (d.parent / "answer.json").write_text(json.dumps(answer))
    gh.write_text(f"#!/bin/sh\ncat '{d.parent / 'answer.json'}'\n" if answer else "#!/bin/sh\nexit 1\n")
    gh.chmod(0o755)


@pytest.fixture
def repo(tmp_path):
    d = tmp_path / "repo"
    (tmp_path / "bin").mkdir()
    for rel in SHIPPED:
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, d / rel)
    (d / "suite").mkdir()
    (d / ".verify-suites").write_text("suite\n")
    (d / ".tests-on-github").write_text("verify * mac_only\nvalidate capability-gate\n")
    (d / "suite/mod.py").write_text("VALUE = 1\n")
    (d / "link.py").symlink_to("suite/mod.py")
    (d / "suite/test_red.py").write_text("import mod\n\n\ndef test_always_red():\n    assert not mod.VALUE\n")
    subprocess.run(["git", "init", "-q", "-b", "main", str(d)], check=True)
    _git(d, "config", "user.email", "t@t.invalid")
    _git(d, "config", "user.name", "t")
    _git(d, "remote", "add", "origin", "https://github.com/some-owner/some-repo.git")
    _git(d, "add", "-A")
    _git(d, "commit", "-q", "-m", "fixture")
    _git(d, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(d, "checkout", "-q", "-b", "feature")
    _github(d, GUARDED)
    return d


def _stage(d: Path, rel="suite/mod.py", text="VALUE = 2\n"):
    (d / rel).parent.mkdir(parents=True, exist_ok=True)
    if (d / rel).is_symlink():
        (d / rel).unlink()
    (d / rel).write_text(text)
    _git(d, "add", "-f", rel)


def _verify(d: Path):
    r = subprocess.run(["bash", QS + "verify.sh", "--staged"], cwd=d, env=_env(d), capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def _ran_here(d: Path):
    rc, out = _verify(d)
    assert rc == 1 and RED in out, out


def test_a_pr_branch_leaves_its_tests_to_github(repo):
    _stage(repo)
    rc, out = _verify(repo)
    assert rc == 0, out
    assert "on GitHub (required check: verify)" in out, out


def test_the_shipped_script_reads_the_real_shape(repo):
    r = subprocess.run([sys.executable, str(ROOT / QS / "scripts/tests_on_github.py"), "--repo", str(repo)],
                       env=_env(repo), capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout == "*\tverify\tmac_only\ncapability-gate\tvalidate\t-\n", r.stderr


def test_a_pr_branch_does_not_wait_for_the_machine_lock(repo):
    """Another commit holds the lock for the whole test. Only a commit with tests waits."""
    (repo.parent / "lock").mkdir()
    with open(repo.parent / "lock" / "verify.flock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        _stage(repo, "suite/test_mac.py",
               "import mod\nimport pytest\n\n\n@pytest.mark.mac_only\ndef test_m():\n    assert mod.VALUE\n")
        _stage(repo)
        rc, out = _verify(repo)
        assert rc == 0 and re.search(r"mac_only only\) +ok", out), out
        _stage(repo, ".tests-on-github", "verify other-suite\n")  # a whole suite here still waits
        rc, out = _verify(repo)
        assert rc == 1 and "COLLISION" in out and RED not in out, out
        _github(repo, None)
        rc, out = _verify(repo)
        assert rc == 75 and "COLLISION" in out, out


def test_a_commit_on_main_runs_its_tests(repo):
    _git(repo, "checkout", "-q", "main")
    _stage(repo)
    _ran_here(repo)


@pytest.mark.parametrize("branch,early_red", [("main", False), ("feature", False), ("main", True)])
def test_a_run_ended_by_the_clock_is_no_verdict(repo, branch, early_red):
    """ASK-7444: a hung test holds the lock, a waiter ends it. The commit reads "nothing was checked",
    not a red suite. On main the whole run has the lock, on the feature branch only this suite.
    The run stops there: a suite that started after it was killed two minutes later, with no word why.
    A suite that was red before the clock is still a red."""
    started, after = repo.parent / "started", repo.parent / "after"
    _git(repo, "checkout", "-q", branch)
    _stage(repo, ".verify-suites", "early\nsuite\nlate\n")
    _stage(repo, "early/test_early.py", f"def test_early():\n    assert {not early_red}\n")
    _stage(repo, "late/test_late.py", "import pathlib\n\n\ndef test_late():\n"
           f"    pathlib.Path({str(after)!r}).touch()\n")
    _stage(repo, ".tests-on-github", "verify other-suite\n")
    _stage(repo, "suite/test_hang.py", "import pathlib, time\n\n\ndef test_h():\n"
           f"    pathlib.Path({str(started)!r}).touch()\n    time.sleep(60)\n")
    hung = subprocess.Popen(["bash", QS + "verify.sh", "--staged"], cwd=repo, env=_env(repo), text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    end = time.monotonic() + 40
    while not started.exists() and hung.poll() is None and time.monotonic() < end:
        time.sleep(0.1)
    assert started.exists(), "the suite never ran"
    (repo.parent / "next.sh").write_text("true\n")
    env = {**_env(repo), "KIPI_VERIFY_LOCK_WAIT": "50", "KIPI_VERIFY_HOLD_LIMIT": "0.1"}
    waited = subprocess.run(["bash", str(repo / QS / "scripts/verify-throttle.sh"), str(repo.parent / "next.sh")], env=env)
    out = hung.communicate(timeout=60)[0]
    assert waited.returncode == 0
    assert not after.exists(), out
    if early_red:
        assert hung.returncode == 1 and "COLLISION" not in out and "verify.sh FAILED (1/" in out, out
    else:
        assert hung.returncode == 75 and "verify.sh: COLLISION" in out, out


def test_a_detached_head_runs_its_tests(repo):
    _git(repo, "checkout", "-q", "--detach")
    _stage(repo)
    _ran_here(repo)


@pytest.mark.parametrize("answer", [
    None,                                                                   # gh failed, or no network
    {"name": "main", "protected": False},                                   # no protection at all
    {**GUARDED, "protection": {"required_status_checks": {                  # admins may merge past it
        "enforcement_level": "non_admins", "contexts": ["verify"]}}},
    {**GUARDED, "protection": {"required_status_checks": {                  # required, but not our check
        "enforcement_level": "everyone", "contexts": ["kipi/reviewer-approved"]}}},
    ["not", "an", "object"],
], ids=["unreadable", "unprotected", "not-everyone", "other-check", "garbage"])
def test_without_a_required_check_the_tests_run_here(repo, answer):
    _github(repo, answer)
    _stage(repo)
    _ran_here(repo)


def test_a_repo_that_declares_nothing_runs_its_tests(repo):
    _git(repo, "rm", "-q", "--cached", ".tests-on-github")  # still on disk: the commit decides
    _stage(repo)
    _ran_here(repo)


def test_a_suite_that_is_not_declared_runs_here(repo):
    _stage(repo, ".tests-on-github", "verify other-suite\n")
    _stage(repo)
    _ran_here(repo)


@pytest.mark.parametrize("rel,text,says", [
    ("suite/mod.py", "def broken(:\n", "python syntax"),
    ("run.sh", "if true; then\n", "shell syntax"),
    ("conf.json", "{\n", "json parse"),
    ("link.py", "def broken(:\n", "python syntax"),  # was a symlink: a type change
    ("notes.md", "<" * 7 + " HEAD\nmine\n", "conflict markers"),
])
def test_a_broken_file_is_refused_on_a_pr_branch(repo, rel, text, says):
    _stage(repo, rel, text)
    rc, out = _verify(repo)
    assert rc == 1 and re.search(rf"{says} +FAILED", out), out


def test_a_test_github_cannot_run_stays_with_the_commit_that_selects_it(repo):
    mac = "import pytest\nimport mod\n\n\n@pytest.mark.mac_only\ndef test_on_the_mac():\n    assert mod.VALUE == 1\n"
    _stage(repo, "suite/test_mac.py", mac + "\n\ndef test_plain():\n    assert False\n")
    _git(repo, "commit", "-q", "--no-verify", "-m", "a mac test")
    _stage(repo)
    rc, out = _verify(repo)
    assert rc == 1 and "test_mac.py::test_on_the_mac" in out and "test_plain" not in out and RED not in out, out
    _git(repo, "reset", "-q", "--", "suite/mod.py")
    _stage(repo, "suite/other.py", "X = 1\n")
    (repo / "suite/test_other.py").write_text("import other\n")
    _git(repo, "add", "suite/test_other.py")
    rc, out = _verify(repo)
    assert rc == 0, out
    _stage(repo, "suite/conftest.py", "X = 1\n")
    rc, out = _verify(repo)
    assert rc == 0 and "mac_only only" not in out, "a change that selects the whole suite runs none of them here: " + out


# --- a sync commit on a project's main -----------------------------------

A, B = QS + "shared/a.txt", QS + "shared/b.txt"


RULE = ".claude/rules/shared.md"


@pytest.fixture
def synced(repo, tmp_path):
    """A project on its main that holds version 1 of two shared files; kipi-system is at 2."""
    kipi = tmp_path / "home/.local/state/kipi/dispatch/kipi-system"
    (kipi / QS / "shared").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(kipi)], check=True)
    for v in ("1", "2"):
        for f in (A, B):
            (kipi / f).write_text(f"{f} {v}\n")
        (kipi / RULE).parent.mkdir(parents=True, exist_ok=True)
        (kipi / RULE).write_text(f"{RULE} {v}\n")
        _git(kipi, "add", "-A")
        _git(kipi, "-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-q", "-m", v)
    for f in ("kipi-update-shipped-blobs.py", QS + "scripts/skeleton_bytes.py", QS + "scripts/change-size.py",
              QS + "scripts/capability_manifest.py"):
        (kipi / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / f, kipi / f)
    _git(repo, "checkout", "-q", "main")
    _version(repo, "1", "1")
    _stage(repo, RULE, f"{RULE} 1\n")
    _git(repo, "commit", "-q", "--no-verify", "-m", "sync 1")
    _marker(repo).write_text(f"{os.getpid()} 2026-12-24T16:00:00Z\n")  # as kipi-update.sh writes it
    return repo


def _marker(d: Path) -> Path:
    return d / ".git/kipi-update.run"


def _version(d: Path, a, b):
    for f, v in ((A, a), (B, b)):
        _stage(d, f, f"{f} {v}\n")


def _here(d: Path, *args):
    """The reason the suites run on the Mac, or "" when they are left to GitHub."""
    r = subprocess.run([sys.executable, str(d / QS / "scripts/tests_on_github.py"), "--repo", str(d), *args],
                       env={**_env(d), "HOME": str(d.parent / "home")}, capture_output=True, text=True)
    assert r.returncode in (0, 1), r.stderr
    return "" if r.returncode == 0 else r.stdout + r.stderr


def test_a_whole_sync_on_main_leaves_its_tests_to_github(synced):
    _version(synced, "2", "2")
    assert _here(synced) == ""
    assert "it is a push" in _here(synced, "--branch", "main", "--rev", "HEAD")


def test_the_config_commit_of_a_sync_leaves_its_tests_to_github_too(synced):
    """PR #1634 review: the updater commits twice, and the second commit was still held up."""
    _stage(synced, RULE, f"{RULE} 2\n")
    _stage(synced, ".claude/settings.json", '{"made": "for this project"}\n')
    assert _here(synced) == ""
    _stage(synced, ".claude/rules/mine.md", "our own rule\n")
    assert "kipi-system's main never had" in _here(synced)


@pytest.mark.parametrize("marker", [None, "1 2026-12-24T16:00:00Z\n", ""], ids=["none", "another process", "empty"])
def test_the_same_bytes_without_the_updater_are_tested_here(synced, marker):
    """A rollback puts a whole older version back, and no PR carries it to GitHub."""
    _marker(synced).unlink()
    if marker is not None:
        _marker(synced).write_text(marker)
    _version(synced, "2", "2")
    assert "the fleet updater did not make it" in _here(synced)


def test_a_sync_leaves_the_projects_own_version_alone(synced):
    _version(synced, "1", "mine")
    _git(synced, "commit", "-q", "--no-verify", "-m", "our own b")
    _version(synced, "2", "mine")
    assert _here(synced) == ""
    _version(synced, "2", "2")
    assert "replaces a file the project edited" in _here(synced)


@pytest.mark.parametrize("a, b, own, says", [
    ("2", "1", False, "not one whole version"),
    ("2", "2", True, "not only shared files"),
    ("2", "3", False, "kipi-system's main never had"),
])
def test_any_other_commit_on_main_is_tested_here(synced, a, b, own, says):
    _version(synced, a, b)
    if own:
        _stage(synced)
    assert says in _here(synced)


def test_without_kipi_system_a_sync_on_main_is_tested_here(synced):
    _version(synced, "2", "2")
    (synced.parent / "home").rename(synced.parent / "gone")
    assert "could not be read" in _here(synced)


# --- the push ------------------------------------------------------------

def _push(d: Path, branch="feature"):
    (d / "instance-registry.json").write_text("{}")
    gate = d / QS / "scripts/capability-gate.py"
    gate.write_text("print('GATE RAN'); raise SystemExit(1)\n")
    _git(d, "add", "-A")
    _git(d, "commit", "-q", "--no-verify", "-m", "push me")
    sha = _git(d, "rev-parse", "HEAD")
    r = subprocess.run(["bash", QS + "scripts/prepush-capability-gate.sh"], cwd=d, env=_env(d), text=True,
                       input=f"refs/heads/{branch} {sha} refs/heads/{branch} {'0' * 40}\n", capture_output=True)
    return r.returncode, r.stdout + r.stderr


def test_a_pushed_pr_branch_leaves_the_capability_gate_to_github(repo):
    rc, out = _push(repo)
    assert rc == 0 and "graded on GitHub (required check: validate)" in out and "GATE RAN" not in out, out


def test_a_push_github_does_not_guard_is_graded_here(repo):
    _github(repo, None)
    rc, out = _push(repo)
    assert rc == 1 and "GATE RAN" in out, out


def test_a_push_that_changes_an_inert_pointer_is_graded_here(repo):
    """GitHub has no spillover ledger, so it passes a pointer to a resolved item."""
    pointer = repo / QS / "capability/declared_inert/x.json"
    pointer.parent.mkdir(parents=True)
    pointer.write_text("{}")
    rc, out = _push(repo)
    assert rc == 1 and "GATE RAN" in out, out


# --- what never moves ----------------------------------------------------

def _hook(name: str) -> str:
    text = (ROOT / "lefthook.yml").read_text()
    m = re.search(rf"^    {name}:\n((?:      .*\n|\s*\n)+)", text, re.M)
    assert m, f"lefthook.yml has no {name}"
    return m.group(1)


@pytest.mark.parametrize("answer", [GUARDED, None], ids=["pr-branch", "tests-here"])
def test_a_key_file_is_refused_in_both_modes(repo, answer):
    _github(repo, answer)
    _stage(repo, ".env", "A=1\n")
    r = subprocess.run(["bash", QS + "scripts/blocked-paths-check.sh", "--staged"], cwd=repo, env=_env(repo),
                       capture_output=True, text=True)
    assert r.returncode == 1 and ".env" in r.stdout + r.stderr


@pytest.mark.mac_only  # lefthook and gitleaks are on the Mac, not on the runner
@pytest.mark.skipif(not (shutil.which("lefthook", path=_tool_path())
                         and shutil.which("gitleaks", path=_tool_path())),
                    reason="needs lefthook and gitleaks")
@pytest.mark.parametrize("answer", [GUARDED, None], ids=["pr-branch", "tests-here"])
def test_a_secret_is_refused_in_both_modes(repo, answer):
    _github(repo, answer)
    shutil.copy2(ROOT / "lefthook.yml", repo / "lefthook.yml")
    cmd = ["lefthook", "run", "pre-commit", "--command", "gitleaks", "--force"]
    _stage(repo, "conf.py", "x = 1\n")
    clean = subprocess.run(cmd, cwd=repo, env=_env(repo), capture_output=True, text=True)
    assert clean.returncode == 0, clean.stdout + clean.stderr
    _stage(repo, "conf.py", 'token = "' + "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8" + '"\n')
    r = subprocess.run(cmd, cwd=repo, env=_env(repo), capture_output=True, text=True)
    assert r.returncode != 0 and "leaks found" in r.stdout + r.stderr, r.stdout + r.stderr


def test_no_safety_check_asks_github_first():
    for name in ("gitleaks", "large-files", "blocked-paths", "client-names-msg", "receipts-ledger"):
        assert not re.search(r"tests_on_github|\bskip:|\bonly:", _hook(name)), name


def test_each_declared_check_runs_what_it_is_declared_for():
    """The declaration is only as good as the workflow behind it."""
    rows = [line.split() for line in (ROOT / ".tests-on-github").read_text().splitlines()
            if line.strip() and not line.startswith("#")]
    runs = {"*": 'verify.sh --changed --base "$base"', "capability-gate": 'capability-gate.py --repo-root . --diff-base "$base"'}
    assert {r[1] for r in rows} == set(runs)
    marks = {mark for _, _, *rest in rows for mark in rest}
    assert marks == {"mac_only"}, "without the marker the Mac-only tests run nowhere"
    # verify.sh finds the marked files by this exact text, so a renamed import hides them.
    hidden = subprocess.run(["git", "-C", str(ROOT), "grep", "-nE", r"(^|[^.a-z])mark\.mac_only", "--", "*.py"],
                            capture_output=True, text=True).stdout
    assert not hidden, hidden
    for check, what, *_ in rows:
        flow = (ROOT / f".github/workflows/{check}.yml").read_text()
        trigger = flow.split("\njobs:", 1)[0]
        assert re.search(rf"^  {check}:$", flow, re.M), check
        assert "pull_request:" in trigger and "paths" not in trigger, f"{check} does not run on every PR"
        assert runs[what] in flow, f"{check} no longer runs {what}"
