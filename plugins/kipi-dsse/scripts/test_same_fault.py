"""ASK-4617: every current same-fault line needs an answer for the committed file."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import issue_runner  # noqa: E402
import same_fault  # noqa: E402

FAULT = "BAD = 1\n"
PATTERN = "BAD = 1"
SAID = "the caller checks it"
ANSWERS = [f"{f}:1=fixed: {SAID}" for f in ("a.py", "b.py")]
MARKED_BODY = "(a.py:4); (a.py:12) [reviewer marked nonblocking]"


def _git(repo, *args):
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    command = ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.hooksPath=/dev/null"]
    subprocess.run(command + list(args), cwd=repo, check=True, capture_output=True, env=env)


def write(repo, files):
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text)


def _commit(repo):
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "change")


def _ledger(repo, issue="ASK-1"):
    return repo / "issues" / "findings" / f"{issue}-findings.jsonl"


def fixed(where):
    return f"{where}=fixed: {SAID}"


@pytest.fixture
def repo(tmp_path):
    _git(tmp_path, "init", "-q", "-b", "main")
    files = {"a.py": FAULT, "b.py": FAULT, ".prd-os/config.json": '{"issues_dir": "issues"}'}
    write(tmp_path, files)
    _commit(tmp_path)
    return tmp_path


def ask(repo, path="a.py:1", pattern=PATTERN, places=ANSWERS, said=SAID, root=None):
    rec = {
        "id": "finding-1", "affected_path": path, "body": "bad",
        "disposition": "accepted", "places_due": True,
    }
    root = repo if root is None else repo / root
    rec["places"] = same_fault.answer_places(root, rec, pattern, places, said, _ledger(repo))
    return rec


def answered(repo):
    rec = ask(repo)
    ledger = _ledger(repo)
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text(json.dumps(rec) + "\n")
    return rec


def gate(repo):
    return "\n".join(issue_runner._count_in_scope_pending(issue_runner.Paths(repo), "ASK-1")[1])


AROUND = "a1\na2\na3\nBAD = 1\nb1\nb2\nb3\n"


@pytest.mark.parametrize("now,open_place", [
    ("new\n" + AROUND + "more\n", ""),                     # only moved: the answer still says it
    (AROUND.replace("b2", "guard gone"), "a.py:4"),          # what the answer may rest on changed
    (AROUND + AROUND, "a.py:11"),                            # one answer is not good for a second place
], ids=["moved", "beside it", "copied"])
def test_an_answer_stays_while_its_place_only_moves(repo, now, open_place):
    write(repo, {"a.py": AROUND})
    _commit(repo)
    rec = ask(repo, path="a.py:4", places=[p.replace("a.py:1", "a.py:4") for p in ANSWERS])
    ledger = _ledger(repo)
    write(repo, {"a.py": now})
    _commit(repo)
    said = same_fault.unanswered(repo, rec, ledger) or ""
    assert (open_place in said) if open_place else said == "", said


GATE_REFUSALS = {
    "repaired-copy": ({"a.py": "ok = 1\n\nBAD = 1\n"}, True, [], "a.py:3"),
    "moved": ({"a.py": "x = 0\nBAD = 1\n"}, True, [], "a.py:2"),
    "other-edit": ({"a.py": FAULT + "x = 2\n"}, True, [], "a.py:1"),
    "dot-directory": ({".prd-os/tool.py": FAULT}, False, [], ".prd-os/tool.py"),
    "findings-name": ({"src/x-findings.jsonl": FAULT}, False, [], "src/x-findings"),
    "nul": ({"nul.py": b"\0\nBAD = 1\n"}, False, [], "nul.py:2"),
    "no-diff": ({".gitattributes": "hidden.py -diff\n", "hidden.py": FAULT}, False, [], "hidden.py"),
    "untracked": ({"new.py": FAULT}, False, [], "new.py"),
    "odd-name": ({"odd '=.py": FAULT}, False, [], "odd '=.py"),
    "newline-name": ({"line\nbreak.py": FAULT}, False, [], "line\nbreak.py"),
    "renamed": ({}, False, [["mv", "a.py", "renamed.py"]], "renamed.py"),
    "second-line": ({"a.py": FAULT * 2}, True, [], "a.py:2"),
    "skip-worktree": (
        {"lean.py": FAULT}, True, [["update-index", "--skip-worktree", "lean.py"]], "lean.py:1",
    ),
    "repaired on disk, not committed": ({"b.py": "ok = 1\n"}, False, [], "commit the repair first"),
    "assume-unchanged": (
        {"b.py": "ok = 1\n"}, False, [["update-index", "--assume-unchanged", "b.py"]],
        "commit the repair first",
    ),
    "deleted on disk, not committed": ({"c.py": FAULT}, True, [["rm", "-q", "c.py"]], "c.py:1"),
    "guard edited, not committed": ({"a.py": FAULT + "x = 2\n"}, False, [], "commit the repair first"),
    "another order": ({".prd-os/issues/ASK-1-b.md": FAULT}, True, [], ".prd-os/issues/ASK-1-b.md:1"),
    "a review of another order": (
        {".prd-os/reviews/ASK-1-b-standard-r1.md": FAULT}, True, [], "ASK-1-b-standard-r1.md:1"),
    "code beside the reviews": ({".prd-os/reviews/ASK-1-tool.py": FAULT}, True, [], "ASK-1-tool.py:1"),
    "the order's name in another folder": (
        {"sub/.prd-os/issues/ASK-1.md": FAULT}, True, [], "sub/.prd-os/issues/ASK-1.md:1"),
}


@pytest.mark.parametrize("files,commit,commands,words", GATE_REFUSALS.values(), ids=GATE_REFUSALS)
def test_after_an_answer_the_gate_refuses(repo, files, commit, commands, words):
    answered(repo)
    assert gate(repo) == ""
    write(repo, files)
    if commit:
        _commit(repo)
    for args in commands:
        _git(repo, *args)
        if args[:2] == ["update-index", "--skip-worktree"]:
            (repo / args[2]).unlink()
            assert not (repo / args[2]).exists()
    assert words in gate(repo)


def test_the_orders_own_records_are_no_place_of_the_fault(repo):
    """PR 1858, 2026-12-28: the order's text matched the search and seal ticks a box before the close, so
    the close was refused. The tick was committed, and the receipt named a commit no reviewer had approved."""
    order = ".prd-os/issues/ASK-1.md"
    write(repo, {order: "- [ ] " + FAULT})
    _commit(repo)
    answered(repo)
    assert gate(repo) == ""
    write(repo, {order: "- [x] " + FAULT})
    write(repo, {f".prd-os/reviews/ASK-1-{name}": FAULT
                 for name in ("standard-r1.md", "adversarial-r12.md", "runtime-receipt.json")})
    assert gate(repo) == ""


def test_after_an_answer_the_gate_refuses_unreadable(repo):
    if os.geteuid() == 0:
        pytest.skip("root can read mode-zero files")
    answered(repo)
    assert gate(repo) == ""
    path = repo / "blocked.py"
    path.write_text(FAULT)
    path.chmod(0)
    assert "could not run" in gate(repo)


def test_after_an_answer_the_gate_refuses_submodule(repo):
    answered(repo)
    assert gate(repo) == ""
    sub = repo / "sub"
    sub.mkdir()
    _git(sub, "init", "-q", "-b", "main")
    write(sub, {"a.py": FAULT})
    _commit(sub)
    _commit(repo)
    assert "could not run" in gate(repo)


@pytest.mark.parametrize("upstream", ["main", "master"])
@pytest.mark.parametrize("harm", [None, "moved", "added"])
def test_a_submodule_main_already_has_is_another_repos_code_and_a_new_one_is_refused(repo, upstream, harm):
    """A project with one submodule could never answer a finding, though no change of it can repair that code."""
    def sub(name):
        write(repo / name, {})
        (repo / name).mkdir(exist_ok=True)
        _git(repo / name, "init", "-q", "-b", "main")
        write(repo / name, {"a.py": FAULT})
        _commit(repo / name)
    sub("sub")
    _commit(repo)
    _git(repo, "update-ref", f"refs/remotes/origin/{upstream}", "HEAD")
    answered(repo)
    assert gate(repo) == ""
    if harm is None: return
    if harm == "added": sub("more")
    else: write(repo / "sub", {"b.py": FAULT}); _commit(repo / "sub")
    _commit(repo)
    assert "cannot look inside submodule" in gate(repo)


SET_REFUSALS = {
    "no-line": ({}, {"places": [fixed("a.py")]}, "path:line"),
    "folder-place": ({}, {"places": [fixed("sub/")]}, "path:line"),
    "bare-fixed": ({}, {"places": ["a.py:1=fixed"]}, "open: a.py:1"),
    "equal-lines": ({"a.py": FAULT + "x = 0\n" * 8 + FAULT}, {"places": [ANSWERS[0]] * 2}, "a.py:10"),
    "no-hit": (
        {"b.py": "ok = 1\n"}, {"places": ["b.py:1=not the same: unrelated"]}, "finds nothing at b.py:1",
    ),
    "miss": ({}, {"pattern": "OTHER", "places": []}, "does not find the place"),
    "untracked-miss": (
        {"new.py": "NEW = 1\n"}, {"path": "new.py:1", "pattern": "OTHER", "places": []}, "does not find",
    ),
    "bare-name": (
        {"sub/inner.py": "\n" * 8 + "INNER = 1\n"},
        {"path": "inner.py:9", "pattern": "OTHER", "places": []}, "inner.py:9",
    ),
    "bad-pattern": ({}, {"pattern": "(", "places": []}, "missing closing parenthesis"),
    "no-path": ({}, {"path": ""}, "names no path"),
    "no-sentence": ({}, {"said": ""}, "--rationale"),
    "short-sentence": ({}, {"said": "short"}, "--rationale"),
    "nested": (
        {"sub/inner.py": FAULT, "outside.py": FAULT},
        {"path": "sub/inner.py:1", "places": [fixed("sub/inner.py:1")], "root": "sub"}, "outside.py",
    ),
    "uncommitted repair": ({"a.py": "ok = 1\n"}, {}, "commit the repair first"),
}


@pytest.mark.parametrize("files,changes,words", SET_REFUSALS.values(), ids=SET_REFUSALS)
def test_set_disposition_refuses(repo, files, changes, words, request):
    write(repo, files)
    ident = request.node.callspec.id
    if files and ident not in {"untracked-miss", "uncommitted repair"}:
        _commit(repo)
    with pytest.raises(ValueError) as caught:
        ask(repo, **changes)
    message = str(caught.value)
    assert words in message
    if ident == "bare-fixed":
        assert message.endswith(same_fault._PLACE_HELP)
        assert message.count(same_fault._PLACE_HELP) == 1


ACCEPTED = {
    "repaired": ({"a.py": "ok = 1\n"}, {"places": [ANSWERS[1]]}),
    "ghost": ({}, {"path": "ghost.py:1", "pattern": "GHOST", "places": []}),
    "equals": (
        {"odd=.py": "BAD = 4\n"},
        {"path": "odd=.py:1", "pattern": "BAD = 4", "places": [fixed("odd=.py:1")]},
    ),
    "folder": (
        {"sub/inner.py": "BAD = 2\n"},
        {"path": "sub/", "pattern": "BAD = 2", "places": [fixed("sub/inner.py:1")]},
    ),
    "dot-dir": (
        {".prd-os/tool.py": "ok\nBAD = 3\n"},
        {"path": ".prd-os/tool.py:2", "pattern": "BAD = 3", "places": [fixed(".prd-os/tool.py:2")]},
    ),
    "dot-prefix": (
        {}, {"path": "./a.py:1", "places": ["./a.py:1=not the same, because " + SAID, ANSWERS[1]]},
    ),
    "bare-name": (
        {"sub/inner.py": "\n" * 8 + FAULT},
        {"path": "inner.py:9", "places": ANSWERS + [fixed("sub/inner.py:9")]},
    ),
}


@pytest.mark.parametrize("files,changes", ACCEPTED.values(), ids=ACCEPTED)
def test_accepted(repo, files, changes):
    write(repo, files)
    if files:
        _commit(repo)
    rec = ask(repo, **changes)
    assert same_fault.unanswered(repo, rec, _ledger(repo)) is None


DAMAGED = {
    "none": (lambda r: r.update(places=None), "no search"),
    "list": (lambda r: r.update(places=[]), "no search"),
    "blank": (lambda r: r.update(places={"search": " "}), "no search"),
    "answers-dict": (lambda r: r["places"].update(answers={}), "--rationale"),
    "no-sha": (lambda r: r["places"]["answers"][0].pop("sha"), "--rationale"),
    "bare-fixed": (lambda r: r["places"]["answers"][0].update(answer="fixed"), "--rationale"),
}


@pytest.mark.parametrize("change,words", DAMAGED.values(), ids=DAMAGED)
def test_damaged_records(repo, change, words):
    rec = answered(repo)
    change(rec)
    message = same_fault.unanswered(repo, rec, _ledger(repo))
    assert words in message
    if words == "--rationale":
        assert "open:" not in message
    assert same_fault.unanswered(repo, {"disposition": "accepted"}, _ledger(repo)) is None


def test_caller_environment(repo, monkeypatch):
    monkeypatch.setenv("GIT_LITERAL_PATHSPECS", "1")
    answered(repo)
    write(repo, {"new.py": FAULT})
    assert "new.py" in gate(repo)


def test_git_that_fails_is_a_refusal(repo, monkeypatch):
    real = same_fault._git

    def broken(root, *args):
        if args[0] == "rev-list":
            raise ValueError("rev-list broke")
        return real(root, *args)

    monkeypatch.setattr(same_fault, "_git", broken)
    write(repo, {"a.py": "ok = 1\n"})
    _commit(repo)
    with pytest.raises(ValueError, match="rev-list broke"):
        ask(repo, places=[])


def test_own_findings_file_is_not_a_place(repo):
    answered(repo)
    _git(repo, "add", "-f", "issues/findings/ASK-1-findings.jsonl")
    _git(repo, "commit", "-q", "-m", "ledger")
    assert gate(repo) == ""
    write(repo, {"issues/findings/ASK-2-findings.jsonl": json.dumps({"body": PATTERN}) + "\n"})
    assert "ASK-2-findings" in gate(repo)


def _run(repo, *args, stdin=""):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(repo)}
    command = [sys.executable, str(HERE / "issue_findings.py"), *args]
    return subprocess.run(command, cwd=repo, input=stdin, capture_output=True, text=True, env=env)


def _add(repo, issue="ASK-1", severity="major"):
    item = [{"severity": severity, "body": "bad", "affected_path": "a.py:1"}]
    out = _run(repo, "add", issue, "--source", "codex-review", stdin=json.dumps(item))
    assert out.returncode == 0, out.stderr


def set_to(repo, issue, *args):
    return _run(repo, "set-disposition", issue, "finding-1", *args)


def test_command_line(repo):
    _add(repo)
    before = _ledger(repo).read_bytes()
    out = set_to(repo, "ASK-1", "accepted")
    assert out.returncode == 2 and _ledger(repo).read_bytes() == before
    out = set_to(repo, "ASK-1", "accepted", "--search", "$(touch pwned)", "--rationale", SAID)
    assert out.returncode == 2
    assert not (repo / "pwned").exists()
    out = set_to(
        repo, "ASK-1", "accepted", "--search", PATTERN,
        "--place", ANSWERS[0], "--place", ANSWERS[1], "--rationale", SAID,
    )
    assert out.returncode == 0, out.stderr
    assert "2 line(s), 2 answered" in out.stderr
    rec = json.loads(_ledger(repo).read_text())
    assert set(rec["places"]["answers"][1]) == {"path", "text", "answer", "sha"}
    assert "rationale" not in rec
    out = set_to(repo, "ASK-1", "rejected", "--rationale", "misread")
    assert out.returncode == 0
    assert "places" not in json.loads(_ledger(repo).read_text())
    _add(repo, "ASK-NIT", "nit")
    assert set_to(repo, "ASK-NIT", "accepted").returncode == 0
    out = set_to(repo, "ASK-NIT", "accepted", "--place", ANSWERS[0])
    assert out.returncode == 2


@pytest.mark.parametrize(
    "rec,expected",
    [
        ({"affected_path": "a.py:12"}, ("a.py", 12)),
        ({"affected_path": "a.py:12-15"}, ("a.py", 12)),
        ({"affected_path": "./a.py:12,15"}, ("a.py", 12)),
        ({"affected_path": "a.py", "body": "see (a.py:12)"}, ("a.py", 12)),
        ({"affected_path": "a.py", "body": "see (a.py:12-15).  "}, ("a.py", 12)),
        ({"affected_path": "a.py", "body": MARKED_BODY}, ("a.py", 12)),
        ({"affected_path": "a.py", "body": "none"}, ("a.py", None)),
    ],
)
def test_named_place(rec, expected):
    assert same_fault.named_place(rec) == expected
