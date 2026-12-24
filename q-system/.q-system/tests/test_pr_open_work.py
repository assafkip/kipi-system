"""pr_open_work.py: the one answer the worker and pr-owner use before a Done ticket's PR closes.

Real git repositories with a bare origin and refs/pull/<n>/head. No network.
"""
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "pr_open_work.py"
sys.path.insert(0, str(SCRIPT.parent))
import pr_open_work  # noqa: E402


def git(repo, *args):
    p = subprocess.run(["git", "-C", str(repo)] + list(args),
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert p.returncode == 0, (args, p.stdout, p.stderr)
    return p.stdout.strip()


def make_repo(tmp_path):
    origin = tmp_path / "origin.git"
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    subprocess.run(["git", "-C", str(origin), "symbolic-ref", "HEAD", "refs/heads/main"], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    git(repo, "config", "user.email", "t@e")
    git(repo, "config", "user.name", "t")
    (repo / "base.txt").write_text("base\n")
    git(repo, "add", "base.txt")
    git(repo, "commit", "-q", "-m", "base")
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "push", "-q", "origin", "main")
    return repo, origin


def publish(repo, number, branch="work"):
    git(repo, "push", "-q", "origin", f"{branch}:refs/pull/{number}/head")


def test_holds_work_when_the_pr_has_a_commit_main_does_not(tmp_path):
    repo, _ = make_repo(tmp_path)
    git(repo, "checkout", "-q", "-b", "work")
    (repo / "work.txt").write_text("work\n")
    git(repo, "add", "work.txt")
    git(repo, "commit", "-q", "-m", "work")
    publish(repo, 7)
    assert pr_open_work.holds_work(str(repo), 7, "main") is True
    assert pr_open_work.holds_work(str(repo), 7, "main", git(repo, "rev-parse", "HEAD")) is True


def test_nothing_new_when_main_already_has_the_pr_head(tmp_path):
    repo, _ = make_repo(tmp_path)
    git(repo, "checkout", "-q", "-b", "work")
    (repo / "work.txt").write_text("work\n")
    git(repo, "add", "work.txt")
    git(repo, "commit", "-q", "-m", "work")
    publish(repo, 7)
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--ff-only", "work")
    git(repo, "push", "-q", "origin", "main")
    assert pr_open_work.holds_work(str(repo), 7, "main") is False


def test_conflict_means_true(tmp_path):
    repo, _ = make_repo(tmp_path)
    git(repo, "checkout", "-q", "-b", "work")
    (repo / "base.txt").write_text("from the PR\n")
    git(repo, "commit", "-q", "-am", "PR side")
    publish(repo, 7)
    git(repo, "checkout", "-q", "main")
    (repo / "base.txt").write_text("from main\n")
    git(repo, "commit", "-q", "-am", "main side")
    git(repo, "push", "-q", "origin", "main")
    assert pr_open_work.holds_work(str(repo), 7, "main") is True


def test_unknown_pull_number_means_true(tmp_path):
    repo, _ = make_repo(tmp_path)
    assert pr_open_work.holds_work(str(repo), 999, "main") is True


def test_missing_repo_means_true(tmp_path):
    assert pr_open_work.holds_work(str(tmp_path / "nope"), 7, "main") is True


@pytest.mark.parametrize("title,ticket,want", [
    ("Fix it (ASK-7562)", "ASK-7854", ["ASK-7562"]),
    ("Fix it (ASK-7562, ASK-7854)", "ASK-9999", ["ASK-7562", "ASK-7854"]),
    ("Fix it (ASK-7562, ASK-7854)", "ASK-7854", []),
    ("Fix it", "ASK-7854", []),
    ("Fix ASK-7854", "ASK-78", ["ASK-7854"]),
])
def test_other_tickets(title, ticket, want):
    assert pr_open_work.other_tickets(title, ticket) == want


def test_cli_exit_codes(tmp_path):
    repo, origin = make_repo(tmp_path)
    git(repo, "checkout", "-q", "-b", "work")
    (repo / "work.txt").write_text("work\n")
    git(repo, "add", "work.txt")
    git(repo, "commit", "-q", "-m", "work")
    publish(repo, 7)
    main_sha = git(repo, "rev-parse", "main")
    subprocess.run(["git", "-C", str(origin), "update-ref", "refs/pull/8/head", main_sha], check=True)

    def cli(*args):
        return subprocess.run([sys.executable, str(SCRIPT)] + list(args),
                              capture_output=True, text=True, stdin=subprocess.DEVNULL)

    held = cli("work", str(repo), "7", "main")
    assert (held.returncode, held.stdout) == (0, "")
    landed = cli("work", str(repo), "8", "main")
    assert (landed.returncode, landed.stdout) == (1, "")
    unknown = cli("work", str(repo), "999", "main")
    assert unknown.returncode == 0
    missing = cli("work", str(tmp_path / "nope"), "7", "main")
    assert missing.returncode == 0

    other = cli("other", "ASK-7854", "Fix it (ASK-7562)")
    assert (other.returncode, other.stdout) == (0, "ASK-7562\n")
    own = cli("other", "ASK-7562", "Fix it (ASK-7562)")
    assert (own.returncode, own.stdout) == (1, "")


def test_a_crash_in_the_work_cli_never_exits_one(monkeypatch, capsys):
    def boom(*args):
        raise RuntimeError("boom")

    monkeypatch.setattr(pr_open_work, "holds_work", boom)
    assert pr_open_work.main(["work", "repo", "7", "main"]) == 0
    assert "WARN" in capsys.readouterr().err