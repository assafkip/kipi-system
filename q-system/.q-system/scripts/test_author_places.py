"""ASK-4617: the reviewer gets the author's list from where the writer puts it, or is told why not."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "author-places.py"
WRITER = HERE.parents[2] / "plugins/kipi-dsse/scripts/issue_findings.py"
LAYOUTS = {"default": (None, ".prd-os/issues/findings"),
           "findings_dir": ({"findings_dir": "shared/found"}, "shared/found/issue"),
           "issues_dir": ({"issues_dir": "tickets"}, "tickets/findings"),
           "prd-os": ({"findings_dir": ".prd-os/findings"}, ".prd-os/findings/issue")}


def _git(repo, *args):
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    return subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                          check=True, capture_output=True, text=True, env=env).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "commit", "-q", "--allow-empty", "-m", "base")
    return root


def _row(body="FOUND", answers=(("a.py:3", "x = 1", "not the same: other unit"), ("b.py:7", "", "fixed"))):
    return {"severity": "major", "body": body, "disposition": "accepted", "places": {
        "search": "SEARCHED", "answers": [dict(zip(("path", "text", "answer"), a)) for a in answers]}}


def _put(root, *rows, folder=".prd-os/issues/findings", name="ASK-1-part-findings.jsonl"):
    path = root / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in rows))


def _run(repo, issue="ASK-1", tree=None, sha=None, script=SCRIPT):
    out = subprocess.run([sys.executable, str(script), issue, str(tree or repo), str(repo),
                          sha or _git(repo, "rev-parse", "HEAD")], capture_output=True, text=True,
                         env=dict(os.environ, HOME=str(repo.parent)))
    assert out.returncode == 0, out.stderr
    assert out.stdout.startswith("\n--- The author's own list")
    assert str(repo.parent) not in out.stdout   # no local path in a text that can become public
    return out.stdout


@pytest.mark.parametrize("layout", LAYOUTS)
def test_the_file_the_writer_wrote_is_found_in_every_layout(repo, layout):
    config, folder = LAYOUTS[layout]
    if config:
        _put(repo, config, folder=".prd-os", name="config.json")
    item = [{"severity": "major", "body": "WRITTEN", "affected_path": "a.py:1"}]
    subprocess.run([sys.executable, str(WRITER), "add", "ASK-1", "--source", "codex-review"], check=True,
                   input=json.dumps(item), text=True, capture_output=True, cwd=repo,
                   env=dict(os.environ, CLAUDE_PROJECT_DIR=str(repo)))
    assert (repo / folder / "ASK-1-findings.jsonl").is_file()
    assert "NOTE: 1 finding(s) of ASK-1 carry no search." in _run(repo)
    _put(repo, _row(), folder=folder)
    out = _run(repo)
    for line in ("  - major FOUND", "    searched: SEARCHED", "    a.py:3: x = 1 -> not the same: other unit",
                 "    b.py:7: the named place -> fixed"):
        assert line + "\n" in out


def test_only_this_ticket_and_a_tree_at_the_reviewed_commit_count(repo, tmp_path):
    sha = _git(repo, "rev-parse", "HEAD")
    _git(repo, "worktree", "add", "-q", "--detach", str(tmp_path / "author"), sha)
    _put(tmp_path / "author", _row())
    _put(tmp_path / "author", _row("WRONG"), name="ASK-11-findings.jsonl")
    out = _run(repo)
    assert "FOUND" in out and "WRONG" not in out
    _git(repo, "commit", "-q", "--allow-empty", "-m", "next")
    out = _run(repo)
    assert "FOUND" not in out
    assert "NOTE: No list from the author for ASK-1. Looked in: .prd-os/issues/findings of 1 tree(s)" in out


@pytest.mark.parametrize("row, said", [
    ({"severity": "minor", "body": "OLD", "disposition": "accepted"}, "1 finding(s) of ASK-1 carry no search."),
    ("not json", "1 row(s) or file(s) could not be read, the first in ASK-1-part-findings.jsonl."),
    ("[]", "1 row(s) or file(s) could not be read"),
    ({"severity": "major", "body": "NO", "disposition": "rejected"}, "holds no finding that was repaired."),
    (_row(answers=[(f"p{i}.py:1", "x", "fixed: checked") for i in range(100)]), "22 line(s) of the list were cut."),
])
def test_what_a_file_does_not_give_is_said(repo, row, said):
    _put(repo, row)
    out = _run(repo)
    assert "NOTE: " in out and said in out


def test_what_the_real_writer_stored_is_never_called_gone(repo):
    """It stores no text for the place the review named, still found or not, and for a blank line."""
    (repo / "a.py").write_text("x = 1\n\n")
    _git(repo, "add", "a.py")
    _git(repo, "commit", "-q", "-m", "a")
    said = "not the same: another unit"
    for args, given in ((["add", "ASK-1", "--source", "codex-review"],
                         [{"severity": "major", "body": "WRITTEN", "affected_path": "a.py:1"}]),
                        (["set-disposition", "ASK-1", "finding-1", "accepted", "--search", "x = 1|^$",
                          "--rationale", "guarded at the caller", "--place", f"a.py:1={said}",
                          "--place", f"a.py:2={said}"], "")):
        subprocess.run([sys.executable, str(WRITER), *args], input=json.dumps(given), text=True, check=True,
                       capture_output=True, cwd=repo, env=dict(os.environ, CLAUDE_PROJECT_DIR=str(repo)))
    assert (f"    a.py:1: the named place -> fixed: guarded at the caller\n    a.py:1: x = 1 -> {said}\n"
            f"    a.py:2: a blank line -> {said}\n") in _run(repo)


def test_an_unreadable_file_config_or_ticket_is_said(repo):
    (repo / ".prd-os/issues/findings/ASK-1-findings.jsonl").mkdir(parents=True)
    _put(repo, "{not json", folder=".prd-os", name="config.json")
    out = _run(repo)
    assert "NOTE: 1 row(s) or file(s) could not be read" in out
    assert "NOTE: .prd-os/config.json cannot be read" in out
    assert "NOTE: No ticket id is known" in _run(repo, issue="")


def test_a_repo_that_git_cannot_read_is_said(tmp_path):
    _put(tmp_path / "plain", _row())
    out = _run(tmp_path / "plain", sha="0" * 40)
    assert "NOTE: git worktree list failed" in out and "FOUND" in out


def test_a_missing_writer_is_said(repo, tmp_path):
    copy = tmp_path / "bare/q-system/.q-system/scripts/author-places.py"
    copy.parent.mkdir(parents=True)
    copy.write_text(SCRIPT.read_text())
    assert "issue_findings.py could not be loaded (FileNotFoundError)" in _run(repo, script=copy)
