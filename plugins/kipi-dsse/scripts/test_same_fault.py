"""ASK-4617: an accepted finding carries a search for the same fault everywhere."""
import json, os, subprocess, sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
FINDINGS = HERE / "issue_findings.py"
sys.path.insert(0, str(HERE))
import issue_runner  # noqa: E402


def _git(repo, *args):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                    "-c", "core.hooksPath=/dev/null", *args], cwd=repo, check=True,
                   capture_output=True, env=dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull,
                                                 GIT_CONFIG_SYSTEM=os.devnull))


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    for name in "abc":
        (repo / f"{name}.py").write_text("BAD = 1\n" if name == "a" else "ok = 1\n")
    (repo / ".prd-os").mkdir()
    (repo / ".prd-os" / "config.json").write_text('{"issues_dir": "issues"}')
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")
    return repo


def _run(repo, *args, stdin=""):
    return subprocess.run([sys.executable, str(FINDINGS), *args], cwd=repo, input=stdin,
                          capture_output=True, text=True,
                          env={**os.environ, "CLAUDE_PROJECT_DIR": str(repo)})


def _add(repo, issue="ASK-1", severity="major"):
    item = [{"severity": severity, "body": "bad", "affected_path": "a.py:1"}]
    out = _run(repo, "add", issue, "--source", "codex-review", stdin=json.dumps(item))
    assert out.returncode == 0, out.stderr


def _set(repo, *args, issue="ASK-1", disp="accepted"):
    return _run(repo, "set-disposition", issue, "finding-1", disp, *args)


def test_search_answers_and_named_place_history(repo):
    _add(repo)
    _add(repo, issue="ASK-H")
    named = ("--place", "a.py:1=fixed: the caller now checks it first")
    assert _set(repo, "--search", "BAD = 1").returncode == 2
    assert _set(repo, "--search", "BAD = 1", "--place", "a.py:1=fixed").returncode == 2
    assert _set(repo, "--search", "BAD = 1", *named).returncode == 0
    (repo / "b.py").write_text("BAD = 1\n")
    path = repo / "issues" / "findings" / "ASK-1-findings.jsonl"
    before = path.read_bytes()
    out = _set(repo, "--search", "BAD = 1", *named)
    assert out.returncode == 2 and "b.py" in out.stderr
    assert path.read_bytes() == before
    (repo / "c.py").write_text("BAD = 1\n")
    assert _set(repo, "--search", "BAD", *named, "--place", "b.py:1=not the same: short", "--place", "c.py:1=fixed: the caller now checks it first").returncode == 2
    out = _set(repo, "--search", "BAD", *named, "--place", "b.py:1=fixed: the caller now checks it first", "--place",
               "c.py:1=not the same, because it is a different constant")
    assert out.returncode == 0, out.stderr
    assert _set(repo, "--search", "BAD", "--place", "./=fixed: the caller now checks it first").returncode == 2
    (repo / "b.py").write_text("OTHER = 2\n")
    out = _set(repo, "--search", "OTHER = 2", issue="ASK-H")
    assert out.returncode == 2 and "does not find the place" in out.stderr
    (repo / "a.py").write_text("GOOD = 1\n")
    (repo / "b.py").write_text("ok = 1\n")
    (repo / "c.py").write_text("ok = 1\n")
    _git(repo, "commit", "-q", "-am", "repair")
    out = _set(repo, "--search", "BAD = 1", "--place", "b.py:1=fixed", issue="ASK-H")
    assert out.returncode == 0, out.stderr
    (repo / "b.py").write_text("BAD = 1\n")   # a bare "fixed" covers nothing that comes back
    assert issue_runner._count_in_scope_pending(issue_runner.Paths(repo), "ASK-H")[1]


def test_unanswered_new_copy_rows_and_rejected(repo):
    _add(repo)
    assert _set(repo, "--search", "BAD", "--place", "a.py:1=fixed: the caller now checks it first").returncode == 0
    path = repo / "a.py"
    path.write_text("\n\n\n" + path.read_text())
    assert issue_runner._count_in_scope_pending(issue_runner.Paths(repo), "ASK-1") == (0, [])
    (repo / "b.py").write_text("BAD = 1\n")
    assert any("b.py" in bad for bad in issue_runner._count_in_scope_pending(issue_runner.Paths(repo), "ASK-1")[1])
    assert _set(repo, "--rationale", "wrong", disp="rejected").returncode == 0
    path = repo / "issues" / "findings" / "ASK-1-findings.jsonl"
    assert "places" not in json.loads(path.read_text().splitlines()[0])
    rows = [{"id": "finding-1", "disposition": "accepted", "places_due": True,
             "out_of_scope": False},
            {"id": "finding-2", "disposition": "accepted", "out_of_scope": False}]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    assert issue_runner._count_in_scope_pending(issue_runner.Paths(repo), "ASK-1") == (0, ["finding-1: no search recorded"])


def test_search_required_nit_broken_pattern_and_no_shell(repo):
    _add(repo)
    assert "--search" in _set(repo).stderr
    _add(repo, issue="ASK-NIT", severity="nit")
    assert _set(repo, issue="ASK-NIT").returncode == 0
    _add(repo, issue="ASK-BAD")
    out = _set(repo, "--search", "(", issue="ASK-BAD")
    assert out.returncode == 2 and "missing closing parenthesis" in out.stderr
    assert _set(repo, "--search", "$(touch pwned)", issue="ASK-BAD").returncode == 2
    assert not (repo / "pwned").exists()


def test_the_same_line_twice_in_one_file_is_two_places(repo):
    (repo / "a.py").write_text("BAD = 1\n" + "x = 0\n" * 8 + "BAD = 1\n")
    _git(repo, "commit", "-q", "-am", "twice")
    _add(repo)
    first, second = ("--place", "a.py:1=fixed: the caller now checks it first"), ("--place", "a.py:10=fixed: the caller now checks it first")
    out = _set(repo, "--search", "BAD = 1", *first, *first)
    assert out.returncode == 2 and "a.py:10" in out.stderr
    assert _set(repo, "--search", "BAD = 1", *first, *second).returncode == 0
    with (repo / "a.py").open("a") as fh:
        fh.write("BAD = 1\n")
    assert issue_runner._count_in_scope_pending(issue_runner.Paths(repo), "ASK-1")[1]
