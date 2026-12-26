"""ASK-4617: an accepted finding carries a search for the same fault everywhere."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
FINDINGS = HERE / "issue_findings.py"
sys.path.insert(0, str(HERE))
import issue_runner  # noqa: E402
import same_fault  # noqa: E402


def _git(repo, *args):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                    "-c", "core.hooksPath=/dev/null", *args], cwd=repo, check=True,
                   capture_output=True, env=dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull,
                                                 GIT_CONFIG_SYSTEM=os.devnull))


def _write(repo, files):
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def _commit(repo, message, force=False):
    _git(repo, "add", "-A", "-f" if force else "-A")
    _git(repo, "commit", "-q", "-m", message)


@pytest.fixture
def repo(tmp_path):
    _git(tmp_path, "init", "-q", "-b", "main")
    _write(tmp_path, {"a.py": "BAD = 1\n", "b.py": "ok = 1\n", "c.py": "ok = 1\n",
                      ".prd-os/config.json": '{"issues_dir": "issues"}'})
    _commit(tmp_path, "init")
    return tmp_path


def _answer(repo, search="BAD = 1", places=(), path="a.py:1", root=None):
    rec = {"affected_path": path, "body": "bad"}
    return same_fault.answer_places(root or repo, rec, search, list(places))


def _refusal(repo, search="BAD = 1", places=(), path="a.py:1", root=None):
    with pytest.raises(ValueError) as caught:
        _answer(repo, search, places, path, root)
    return str(caught.value)


def _run(repo, *args, stdin=""):
    return subprocess.run([sys.executable, str(FINDINGS), *args], cwd=repo, input=stdin,
                          capture_output=True, text=True,
                          env={**os.environ, "CLAUDE_PROJECT_DIR": str(repo)})


def _add(repo, issue="ASK-1", severity="major", path="a.py:1"):
    item = [{"severity": severity, "body": "bad", "affected_path": path}]
    out = _run(repo, "add", issue, "--source", "codex-review", stdin=json.dumps(item))
    assert out.returncode == 0, out.stderr


def _set(repo, *args, issue="ASK-1"):
    return _run(repo, "set-disposition", issue, "finding-1", "accepted", *args)


def _ledger(repo, issue="ASK-1"):
    return repo / "issues" / "findings" / f"{issue}-findings.jsonl"


def _record(repo, **fields):
    rec = {"id": "finding-1", "disposition": "accepted", "places_due": True,
           "out_of_scope": False, **fields}
    path = _ledger(repo)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rec) + "\n")


@pytest.mark.parametrize("where", ["a.py", "sub/"])
def test_place_without_a_line_is_refused(repo, where):
    assert "path:line" in _refusal(repo, places=[f"{where}=fixed: caller checks it"])


def test_one_answer_covers_one_line(repo):
    (repo / "a.py").write_text("BAD = 1\n" + "x = 0\n" * 8 + "BAD = 1\n")
    first = "a.py:1=fixed: caller now checks this first"
    assert "a.py:10" in _refusal(repo, places=[first, first])
    assert _answer(repo, places=[first, "a.py:10=not the same: another constant"])


def test_untracked_named_file(repo):
    (repo / "new.py").write_text("NEWBAD = 1\n")
    assert _refusal(repo, search="OTHER = 2", path="new.py:1")
    places = _answer(repo, "NEWBAD = 1", ["new.py:1=fixed: caller checks it"], "new.py:1")
    _record(repo, places=places)
    _commit(repo, "add new")
    assert issue_runner._count_in_scope_pending(issue_runner.Paths(repo), "ASK-1") == (0, [])


def test_uncommitted_edit_of_tracked_file(repo):
    (repo / "a.py").write_text("BAD = 1  # reviewed edit\n")
    assert _answer(repo, "BAD = 1  # reviewed edit", ["a.py:1=fixed: caller checks it"])


def test_repo_without_a_commit_refuses_a_miss(tmp_path):
    _git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "a.py").write_text("ok = 1\n")
    assert "does not find the place" in _refusal(tmp_path)


def test_a_path_that_never_existed_needs_its_own_sentence(repo):
    message = _refusal(repo, "GHOST = 1", path="ghost.py:1")
    assert "--place 'ghost.py:1=fixed: <sentence>'" in message
    places = _answer(repo, "GHOST = 1", ["ghost.py:1=fixed: about the PR text"], "ghost.py:1")
    assert places["answers"][0]["text"] == ""


def test_fixed_without_a_current_hit_needs_history(repo):
    for answer in ("fixed", "not the same: a different constant entirely"):
        assert "the search finds nothing at b.py:1" in _refusal(
            repo, places=[f"b.py:1={answer}"])
    (repo / "a.py").write_text("GOOD = 1\n")
    _git(repo, "commit", "-q", "-am", "repair")
    answers = _answer(repo, places=["a.py:1=fixed"])["answers"]
    assert answers[0]["text"] == "" and same_fault._missing([("a.py", 1, "BAD = 1")], answers)


def test_root_inside_repo_still_searches_the_whole_repo(repo):
    _write(repo, {"sub/inner.py": "BAD = 1\n", "outside.py": "BAD = 1\n"})
    message = _refusal(repo, places=["sub/inner.py:1=fixed: caller checks it"],
                       path="sub/inner.py:1", root=repo / "sub")
    assert "outside.py" in message


def test_gate_sees_untracked_copy_but_not_committed_ledger(repo):
    places = _answer(repo, places=["a.py:1=fixed: caller checks it"])
    _record(repo, places=places)
    _commit(repo, "ledger", force=True)
    assert all(not p.endswith("-findings.jsonl") for p, _, _ in same_fault.search(repo, "BAD = 1"))
    (repo / "b.py").write_text("BAD = 1\n")
    assert "b.py" in _refusal(repo, places=["a.py:1=fixed: caller checks it"])
    assert any("b.py" in row for row in issue_runner._count_in_scope_pending(issue_runner.Paths(repo), "ASK-1")[1])


def test_search_and_place_apply_without_places_due(repo):
    _add(repo, issue="ASK-NIT", severity="nit")
    assert _set(repo, "--place", "a.py:1=fixed: caller checks it",
                issue="ASK-NIT").returncode == 2
    _add(repo, issue="ASK-OLD", severity="nit")
    (repo / "a.py").write_text("GOOD = 1\n")
    _git(repo, "commit", "-q", "-am", "repair")
    assert _set(repo, "--search", "BAD = 1", issue="ASK-OLD").returncode == 0
    rec = json.loads(_ledger(repo, "ASK-OLD").read_text().splitlines()[0])
    assert rec["places"]["search"] == "BAD = 1"


def test_unanswered_places(repo):
    cases = [(None, "no search recorded"), ([], "no search recorded"),
             ({"search": " "}, "no search recorded"),
             ({"search": "BAD = 1", "answers": {}},
              "same fault with no answer: a.py:1: BAD = 1")]
    for places, expected in cases:
        rec = {"disposition": "accepted", "places_due": True, "places": places}
        assert same_fault.unanswered(repo, rec) == expected
    assert same_fault.unanswered(repo, {"disposition": "accepted", "places_due": True}) \
        == "no search recorded"
    assert same_fault.unanswered(repo, {"disposition": "accepted"}) is None


def test_search_required_broken_pattern_and_no_shell(repo):
    _add(repo)
    assert "--search" in _set(repo).stderr
    _add(repo, issue="ASK-NIT", severity="nit")
    assert _set(repo, issue="ASK-NIT").returncode == 0
    before = _ledger(repo).read_bytes()
    out = _set(repo, "--search", "(")
    assert _ledger(repo).read_bytes() == before   # a refusal writes nothing
    assert out.returncode == 2 and "missing closing parenthesis" in out.stderr
    assert _set(repo, "--search", "$(touch pwned)").returncode == 2
    assert not (repo / "pwned").exists()


def test_a_rejected_finding_keeps_no_search(repo):
    _add(repo)
    assert _set(repo, "--search", "BAD = 1", "--place", "a.py:1=fixed: caller checks it").returncode == 0
    assert "places" in _ledger(repo).read_text()
    out = _run(repo, "set-disposition", "ASK-1", "finding-1", "rejected", "--rationale", "the review misread it")
    assert out.returncode == 0 and '"places":' not in _ledger(repo).read_text()


def test_a_finding_that_names_a_folder(repo):
    _write(repo, {"sub/inner.py": "BAD = 2\n"})
    _commit(repo, "sub")
    assert "does not find the place" in _refusal(repo, "GHOST", path="sub/")
    assert _answer(repo, "BAD = 2", ["sub/inner.py:1=fixed: caller checks it"], "sub/")


def test_a_named_place_the_wide_search_leaves_out(repo):
    _write(repo, {".prd-os/tool.py": "GOOD\nBAD = 3\n"})
    _commit(repo, "tool")
    assert ".prd-os/tool.py:2" in _refusal(repo, "BAD = 3", path=".prd-os/tool.py:2")
    places = _answer(repo, "BAD = 3", [".prd-os/tool.py:2=fixed: caller checks it"], ".prd-os/tool.py:2")
    rec = {"disposition": "accepted", "places": places, "affected_path": ".prd-os/tool.py:2"}
    assert same_fault.unanswered(repo, rec) is None
    assert ".prd-os/tool.py:2" in same_fault.unanswered(repo, {**rec, "places": {"search": "BAD = 3"}})


def test_a_finding_without_a_path_is_refused(repo):
    assert "names no path" in _refusal(repo, path="")


def test_git_that_cannot_answer_is_not_an_unknown_path(repo, monkeypatch):
    real = same_fault._git
    broken = subprocess.CompletedProcess([], 128, "", "fatal: broken")
    monkeypatch.setattr(same_fault, "_git", lambda root, args, timeout=20:
                        broken if args[0] == "rev-list" else real(root, args, timeout))
    assert "cannot say" in _refusal(repo, "GHOST", ["ghost.py:1=fixed: about the PR text"], "ghost.py:1")
