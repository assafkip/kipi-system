"""ASK-3829: PRD OS takes the tickets the fleet worker really gets.

Measured 2026-12-22: prd_split.py refused 86 of the last 96 merged worker tickets at the
first step, and no test walked a real ticket from split to close, so nobody saw it. The 96
are the fixture here (ids, file lines and check lines only; this repository is public).
"""
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

DSSE = Path(__file__).resolve().parent
PRDOS = DSSE.parents[1] / "prd-os/scripts"
_spec = importlib.util.spec_from_file_location("_road_fixtures", DSSE / "test_issue_runner_verifiable_green.py")
_fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fx)
_issue, _state, _run, _repo = _fx._issue, _fx._state, _fx._run, _fx._repo
FIXTURE = json.loads((DSSE / "fixtures/worker-tickets-2026-12-22.json").read_text())
sys.path.insert(0, str(PRDOS))
import prd_split  # noqa: E402

# The six that carry no code, no test and no linter: a note, or a file nothing runs. They are
# already-done records, not builds. Named, so one that starts passing or failing shows.
REFUSED = {"ASK-7582", "ASK-7462", "ASK-3097", "ASK-7525", "ASK-7503", "ASK-7207"}


@pytest.fixture(autouse=True)
def _no_worker_env(monkeypatch):
    for name in ("KIPI_SIZE_CLASSIFIER", "KIPI_VERIFY_BUDGET_S"):
        monkeypatch.delenv(name, raising=False)


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _commit(repo: Path, change: dict) -> None:
    for rel, text in change.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "change")


def _description(t: dict) -> str:
    if not t["dor"]:
        return "no ready section\n"
    return "\n".join(["## Definition of Ready", "", *t["lines"],
                      *[f"* **Outcome:** `{c}`" for c in t["other_commands"]]]) + "\n"


def _entry(t: dict) -> dict:
    present = {p for _, p in t["diff"]} | set(FIXTURE["main_has"][t["repo"]])
    e = prd_split._entry_from_dor(
        t["id"], "Fix it", _description(t),
        diff=[{"status": s, "path": p} for s, p in t["diff"]], exists=present.__contains__)
    return prd_split._validate_entry(e, 0, id_re=prd_split.LINEAR_ISSUE_ID_RE)


def test_the_96_recorded_tickets_are_accepted_or_refused_by_field():
    assert len(FIXTURE["tickets"]) == 96
    refused = {}
    for t in FIXTURE["tickets"]:
        try:
            _entry(t)
        except prd_split.LinearDoRError as exc:
            refused[t["id"]] = str(exc)
    assert set(refused) == REFUSED, refused
    for issue_id, why in refused.items():
        assert why.startswith(f"{issue_id}: missing field: test"), why


def test_an_accepted_ticket_covers_its_diff_and_its_checks_are_commands():
    head = re.compile(r"(cd \S+ && |echo '\{.*\}' \| )?(python3?|pytest|bash|sh|node|npm|npx) ")
    for t in FIXTURE["tickets"]:
        if t["id"] in REFUSED:
            continue
        e = _entry(t)
        changed = [(s, p) for s, p in t["diff"] if not p.startswith(".prd-os/") and s != "R"]
        assert {p for _, p in changed} <= set(e["allowed_files"]), t["id"]
        assert e["required_checks"], t["id"]
        for c in e["required_checks"]:
            assert head.match(c), (t["id"], c)
            assert "<" not in c and ">" not in c, (t["id"], c)
        assert e["new_files"] == [p for s, p in changed if s == "A"], t["id"]


def test_a_recorded_command_is_written_as_it_runs_from_the_repo_root():
    checks = {t["id"]: _entry(t)["required_checks"] for t in FIXTURE["tickets"] if t["id"] not in REFUSED}
    # Its file is q-consult/pipeline/tests/test_kb_migrate.py: from the root the words find nothing.
    assert checks["ASK-7537"][0].startswith("cd q-consult && python3 -m pytest pipeline/tests/")
    assert not [c for cs in checks.values() for c in cs if re.match(r"(cd \S+ && )?python ", c)]
    # Three tickets whose whole change is a root cause document get that document's linter.
    assert checks["ASK-7378"] == ["python3 plugins/kipi-core/skills/rca/scripts/rca-lint.py "
                                  "q-system/output/rca/ASK-7378-launchd-afternoon-clean-run.md"]


# --- the walk: split, load, approve, verify, seal, close, reopen ----------------------

TOOL = "def answer():\n    return 42\n"
TOOL_TEST = ("import sys\nfrom pathlib import Path\n"
             "sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))\n"
             "import tool\n\ndef test_answer():\n    assert tool.answer() == 42\n")
CHANGE = {"scripts/tool.py": TOOL, "tests/test_tool.py": TOOL_TEST}


def _ticket_repo(tmp_path: Path, change: dict) -> Path:
    """A repo with main, and a branch holding `change`: what the worker's tree looks like."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@t.co")
    _git(repo, "config", "user.name", "t")
    assert _run(repo, PRDOS / "prd_os_init.py").returncode == 0
    (repo / ".gitignore").write_text(".claude/\n__pycache__/\n.pytest_cache/\n")
    _commit(repo, {"scripts/tool.py": "def answer():\n    return 0\n"})
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "checkout", "-qb", "sana/ask-999")
    _commit(repo, change)
    return repo


def _start(repo: Path, tmp_path: Path, *state) -> dict:
    payload = tmp_path / "payload.json"
    payload.write_text(json.dumps({"identifier": "ASK-999", "title": "Fix it",
                                   "description": "no ready section\n"}))
    r = _run(repo, PRDOS / "prd_split.py", "--from-linear", "ASK-999", "--linear-json", str(payload))
    assert r.returncode == 0, r.stderr
    loaded = _issue(repo, *state, "load", "ASK-999")
    for r in (loaded, _issue(repo, *state, "approve")):
        assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(loaded.stdout)


WRONG = ("--file", "scripts/tool.py", "--anchor", "42", "--replacement", "41")


def _record_break(repo: Path, *state) -> None:
    r = _issue(repo, *state, "mutant", "wrong-answer", *WRONG)
    assert r.returncode == 0, r.stderr


def _seal(repo: Path, *state) -> None:
    r = _issue(repo, *state, "verify")
    assert r.returncode == 0, r.stdout + r.stderr
    dry = json.loads(_issue(repo, *state, "record-review", "standard", "--dry").stdout)
    for k in ["standard"] + (["adversarial"] if dry["caps"]["adversarial"] else []):
        assert _issue(repo, *state, "record-review", k).returncode == 0
        art = repo.parent / f"{k}.md"
        art.write_text("ran, found nothing\n")
        assert _issue(repo, *state, "complete-review", k, "--verdict", "approve",
                      "--evidence-file", str(art)).returncode == 0
    assert _issue(repo, *state, "triage").returncode == 0


def test_a_ticket_with_no_order_walks_from_its_diff_to_a_closed_receipt(tmp_path):
    repo = _ticket_repo(tmp_path, CHANGE)
    _start(repo, tmp_path)
    _record_break(repo)
    _seal(repo)
    r = _issue(repo, "close")
    assert r.returncode == 0, r.stdout + r.stderr
    out = json.loads(r.stdout)
    assert (repo / out["receipt"]).is_file()
    assert out["run"].startswith("not declared"), out


def test_an_order_without_its_deliberate_break_is_refused_at_verify(tmp_path):
    repo = _ticket_repo(tmp_path, CHANGE)
    _start(repo, tmp_path)
    r = _issue(repo, "verify")
    assert r.returncode == 2, r.stdout
    assert "deliberate break" in r.stderr and "not made" in r.stderr
    _record_break(repo)
    r = _issue(repo, "verify")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["break"] == "made: wrong-answer"


def test_taking_the_change_away_is_a_break_the_runner_can_make_itself(tmp_path):
    # P4: the ticket's test fails on main first. An unattended run has nobody to type a break.
    repo = _ticket_repo(tmp_path, CHANGE)
    _start(repo, tmp_path)
    r = _issue(repo, "mutant", "without-the-change", "--revert-change")
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(r.stdout)["reverted"] == ["scripts/tool.py"]
    assert (repo / "scripts/tool.py").read_text() == TOOL, "the change was not put back"
    assert _git(repo, "status", "--porcelain", "--", "scripts", "tests") == ""
    r = _issue(repo, "verify")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["break"] == "made: without-the-change"


def test_a_one_line_break_that_stops_a_shell_test_is_unread_not_silent(tmp_path):
    # `set -e` stops it before a FAIL line. The run went red, so "the tests were shown unable
    # to fail" was the opposite of what happened (PR #1511, second seat).
    sh = ("#!/bin/bash\nset -e\npython3 -c 'import sys; sys.path.insert(0, \"scripts\"); "
          "import tool; assert tool.answer() == 42'\necho 'PASS: a'\n")
    repo = _ticket_repo(tmp_path, {"scripts/tool.py": TOOL, "tests/test-tool.sh": sh})
    _start(repo, tmp_path)
    r = _issue(repo, "mutant", "wrong-answer", *WRONG)
    assert r.returncode == 0 and 1 in json.loads(r.stdout)["returncodes"], r.stdout + r.stderr
    r = _issue(repo, "verify")
    assert r.returncode == 2 and "unable to fail" not in r.stderr, r.stdout + r.stderr
    assert "none shown by its own runner output: wrong-answer" in r.stderr, r.stderr
    # The runner's own break reads that exit, and the ticket goes on.
    assert _issue(repo, "mutant", "without-the-change", "--revert-change").returncode == 0
    r = _issue(repo, "verify")
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_shell_test_that_fails_shows_its_break(tmp_path):
    # sys.path and not PYTHONPATH: the observer that sees which files ran is loaded from PYTHONPATH.
    sh = ("#!/bin/bash\nif python3 -c 'import sys; sys.path.insert(0, \"scripts\"); import tool; "
          "assert tool.answer() == 42'; then echo 'PASS: a'; else echo 'FAIL: a'; exit 1; fi\n")
    repo = _ticket_repo(tmp_path, {"scripts/tool.py": TOOL, "tests/test-tool.sh": sh})
    _start(repo, tmp_path)
    assert _issue(repo, "mutant", "without-the-change", "--revert-change").returncode == 0
    r = _issue(repo, "verify")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["break"] == "made: without-the-change"


@pytest.mark.parametrize("test, body", [
    ("tests/test_new.py", TOOL_TEST.replace("tool", "new")),
    ("tests/test-new.sh", "#!/bin/bash\nset -e\npython3 scripts/new.py\necho 'PASS: a'\n")])
def test_a_ticket_that_only_adds_files_shows_its_break_too(tmp_path, test, body):
    # 15 of the 96 only add files. Without the file the test stops before it prints a count.
    repo = _ticket_repo(tmp_path, {"scripts/new.py": TOOL, test: body})
    _start(repo, tmp_path)
    assert _issue(repo, "mutant", "without-the-change", "--revert-change").returncode == 0
    assert (repo / "scripts/new.py").read_text() == TOOL
    r = _issue(repo, "verify")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["break"] == "made: without-the-change"


def test_the_tree_keeps_the_change_while_the_break_runs(tmp_path):
    # Two commits of PR 1648 carried a break: it ran in the tree they were made from (ASK-7973).
    import signal
    import time
    repo = _ticket_repo(tmp_path, {**CHANGE, "tests/test_tool.py": TOOL_TEST +
                                   "\ndef test_slow():\n    import pathlib, time\n"
                                   f"    pathlib.Path({str(tmp_path / 'started')!r}).touch(); time.sleep(60)\n"})
    _start(repo, tmp_path)
    p = subprocess.Popen([sys.executable, str(DSSE / "issue_runner.py"), "--repo-root", str(repo),
                          "mutant", "without-the-change", "--revert-change"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(200):
        if (tmp_path / "started").exists():
            break
        time.sleep(0.1)
    assert (tmp_path / "started").exists()
    assert (repo / "scripts/tool.py").read_text() == TOOL
    p.send_signal(signal.SIGTERM)
    assert p.wait(timeout=30) == 128 + signal.SIGTERM
    assert (repo / "scripts/tool.py").read_text() == TOOL
    assert not _git(repo, "status", "--porcelain", "scripts", "tests")
    assert len(_git(repo, "worktree", "list").splitlines()) == 1, "the copy was left behind"


def test_a_one_line_break_never_touches_the_tree(tmp_path):
    repo = _ticket_repo(tmp_path, CHANGE)
    _start(repo, tmp_path)
    tool = repo / "scripts/tool.py"
    new = repo / "scripts/new.py"
    new.write_text("LIMIT = 42\n")  # not tracked yet: an order that only adds files
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in (tool, new)}
    r = _issue(repo, "mutant", "wrong-answer", *WRONG)
    assert r.returncode == 0 and 1 in json.loads(r.stdout)["returncodes"], r.stdout + r.stderr
    r = _issue(repo, "mutant", "wrong-limit", "--file", "scripts/new.py", "--anchor", "42", "--replacement", "1")
    assert r.returncode == 0, r.stderr
    assert before == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in (tool, new)}


@pytest.mark.parametrize("said, why", [
    ((), "say which break"),
    (("--revert-change", *WRONG), "say which break"),
    (WRONG[:4], "say which break"),
    (("--file", "../payload.json", *WRONG[2:]), "not a file of this tree"),
    (("--file", "scripts/tool.py", "--anchor", "nowhere", "--replacement", "x"), "0 times"),
    (("--file", "scripts/tool.py", "--anchor", "r", "--replacement", "x"), "must be there once"),
    (("--file", "scripts/tool.py", "--anchor", "42", "--replacement", "42"), "differ"),
], ids=["typed by hand", "both", "half", "outside", "no such text", "more than once", "no break"])
def test_a_break_the_runner_cannot_make_is_refused_and_not_recorded(tmp_path, said, why):
    repo = _ticket_repo(tmp_path, CHANGE)
    _start(repo, tmp_path)
    r = _issue(repo, "mutant", "wrong-answer", *said)
    assert r.returncode == 2 and why in r.stderr, r.stdout + r.stderr
    assert not list(repo.rglob("mutants/*/wrong-answer.json"))


def test_a_break_is_refused_over_uncommitted_work(tmp_path):
    repo = _ticket_repo(tmp_path, CHANGE)
    _start(repo, tmp_path)
    (repo / "scripts/tool.py").write_text(TOOL + "# not committed\n")
    r = _issue(repo, "mutant", "without-the-change", "--revert-change")
    assert r.returncode == 2 and "uncommitted" in r.stderr
    assert (repo / "scripts/tool.py").read_text().endswith("# not committed\n")


def test_an_order_with_no_code_to_break_says_so_and_verifies(tmp_path):
    # A change to a test alone has nothing to break. It is named, never called made.
    repo = _ticket_repo(tmp_path, {"tests/test_only.py": "def test_a():\n    assert 1 + 1 == 2\n"})
    _start(repo, tmp_path)
    r = _issue(repo, "verify")
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(r.stdout)["break"].startswith("none: ")


# The files of PR 1901 at 12870f488: a test, its helper and its new register entry, no code.
REGISTER = "q-system/.q-system/capability/expected_tests/"
ROAD = "q-system/.q-system/tests/test_road_three_runs.py"
HELPER = "q-system/.q-system/tests/fixtures/road_world.py"
ENTRY = REGISTER + ROAD.replace("/", "__") + ".json"
OLD = REGISTER + "tests__test_old.py.json"


def _register_entry(path, **more) -> str:
    return json.dumps({"path": path, "runner": "pytest", "timeout_s": 300, **more}, indent=1) + "\n"


def _register_repo(tmp_path, change, moved=(), scope=None) -> Path:
    """Main with a test and its entry, then `change` on the branch; a file given as None is deleted."""
    repo = _ticket_repo(tmp_path, {"notes.md": "a\n"})
    _git(repo, "checkout", "-q", "main")
    _commit(repo, {"tests/test_old.py": "def test_old():\n    assert True\n", OLD: _register_entry("tests/test_old.py")})
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "checkout", "-qB", "sana/ask-999")
    if moved:
        _git(repo, "mv", *moved)
    for gone in [p for p, text in change.items() if text is None]:
        _git(repo, "rm", "-q", gone)
    _commit(repo, {ROAD: "def test_a():\n    assert 1 + 1 == 2\n", HELPER: "ONE = 1\n",
                   **{p: text for p, text in change.items() if text is not None}})
    _start(repo, tmp_path)
    if scope:
        spec = repo / ".prd-os/issues/ASK-999.md"
        lines = "allowed_files:\n" + "".join(f"  - {p}\n" for p in scope)
        text = re.sub(r"^allowed_files:\n(  - .*\n)+", lines, spec.read_text(), flags=re.M)
        spec.write_text(re.sub(r"^new_files:\n(  - .*\n)+", "", text, flags=re.M))
        r = _issue(repo, "amend", "--reason", "a narrower order")
        assert r.returncode == 0, r.stderr
    return repo


def test_the_new_register_entry_of_an_orders_own_test_is_no_code(tmp_path):
    # PR 1901: two approvals, and verify refused, because taking the entry away turns no test red.
    repo = _register_repo(tmp_path, {ENTRY: _register_entry(ROAD)})
    r = _issue(repo, "mutant", "without-the-change", "--revert-change")
    assert r.returncode == 2 and "nothing to take away" in r.stderr, r.stdout + r.stderr


@pytest.mark.parametrize("change, more, named", [
    ({OLD: _register_entry("tests/test_old.py", timeout_s=9)}, {}, OLD),
    ({OLD: None}, {}, OLD),
    ({ENTRY: _register_entry(ROAD)}, {"moved": (OLD, ENTRY)}, ENTRY),
    ({ENTRY: _register_entry([ROAD, "tests/test_old.py"])}, {}, ENTRY),
    ({ENTRY: '{"path": "%s", "path": "tests/test_old.py"}' % ROAD}, {}, ENTRY),
    ({ENTRY: _register_entry("tests/test_old.py")}, {"scope": [ENTRY, "tests/*"]}, ENTRY),
    ({ENTRY: _register_entry(ROAD)}, {"scope": [ENTRY, HELPER]}, ENTRY),
    ({ENTRY: _register_entry("q-system/.q-system/tests/test_gone.py")}, {}, ENTRY),
    ({ENTRY: _register_entry("tests/test_old.py"), "tests/test_old.py": None}, {}, ENTRY),
    ({ENTRY: _register_entry("notes.md"), "notes.md": "b\n"}, {}, ENTRY),
    ({ENTRY: "{not json"}, {}, ENTRY),
    ({"q-system/other/test_road.json": _register_entry(ROAD).replace("pytest", "x"), "conf/road.json": _register_entry(ROAD)}, {}, "conf/road.json"),
], ids=["changed", "deleted", "renamed", "two names", "a name twice", "test not touched", "test outside the order",
        "no such test", "test deleted", "not a test", "unreadable", "another folder"])
def test_any_other_register_change_stays_code(tmp_path, change, more, named):
    repo = _register_repo(tmp_path, change, **more)
    r = _issue(repo, "mutant", "without-the-change", "--revert-change")
    assert r.returncode == 0 and named in json.loads(r.stdout)["reverted"], r.stdout + r.stderr


def test_a_register_entry_that_differs_from_its_commit_is_refused(tmp_path):
    repo = _register_repo(tmp_path, {ENTRY: _register_entry("tests/test_old.py")})
    (repo / ENTRY).write_text(_register_entry(ROAD))
    r = _issue(repo, "mutant", "without-the-change", "--revert-change")
    assert r.returncode == 2 and "uncommitted edits in " + ENTRY in r.stderr, r.stdout + r.stderr


def _edit_spec(repo: Path, old: str, new: str) -> None:
    spec = repo / ".prd-os/issues/ASK-999.md"
    text = spec.read_text()
    assert old in text, text
    spec.write_text(text.replace(old, new, 1))


@pytest.mark.parametrize("old, new, field", [
    ("\nallowed_files:\n", "\nallowed_files:\n  - scripts/more.py\n", "allowed_files"),
    ("\nrequired_checks:\n", "\nrequired_checks:\n  - python3 scripts/tool.py\n", "required_checks"),
    ("\ndisallowed_files: []\n", "\ndisallowed_files:\n  - notes.md\n", "disallowed_files"),
])
def test_no_step_runs_on_a_scope_the_order_no_longer_states(tmp_path, old, new, field):
    # Order ASK-3829-r4j-road-world, 2026-12-29: verify passed on the files and the check of an older text.
    repo = _ticket_repo(tmp_path, CHANGE)
    _start(repo, tmp_path)
    _record_break(repo)
    _edit_spec(repo, old, new)
    for step in (("mutant", "wrong-answer", *WRONG), ("verify",)):
        r = _issue(repo, *step)
        assert r.returncode == 2 and field in r.stderr and "issue_runner.py amend" in r.stderr, r.stdout + r.stderr
    assert not _state(repo)["receipts"]["verified"]
    _edit_spec(repo, new, old)
    _seal(repo)
    _edit_spec(repo, old, new)
    r = _issue(repo, "close")
    assert r.returncode == 2 and field in r.stderr, r.stdout + r.stderr


def test_a_ticked_box_is_no_new_scope(tmp_path):
    repo = _ticket_repo(tmp_path, CHANGE)
    _start(repo, tmp_path)
    _record_break(repo)
    _edit_spec(repo, "- [ ]", "- [x]")
    r = _issue(repo, "verify")
    assert r.returncode == 0, r.stderr


def test_state_and_receipts_live_in_the_folder_the_caller_passes(tmp_path):
    repo = _ticket_repo(tmp_path, CHANGE)
    box = tmp_path / "road/ASK-999"
    st = ("--state-dir", str(box))
    # The session hooks read the repo's own folder, so the caller is told they are off.
    assert _start(repo, tmp_path, *st)["session_hooks"].startswith("not gated")
    _record_break(repo, *st)
    _seal(repo, *st)
    r = _issue(repo, *st, "close")
    assert r.returncode == 0, r.stdout + r.stderr
    assert Path(json.loads(r.stdout)["receipt"]).is_file()
    assert list(box.glob("receipts.d/*.jsonl"))
    assert not (repo / ".claude/state/active-issue.json").exists()
    assert not (repo / ".prd-os/receipts.d").exists()


def test_a_state_folder_inside_the_repository_is_refused(tmp_path):
    repo = _ticket_repo(tmp_path, CHANGE)
    r = _issue(repo, "--state-dir", str(repo / "box"), "status")
    assert r.returncode == 2 and "outside the repository" in r.stderr


def test_a_sealed_ticket_reopens_on_a_new_commit_only(tmp_path):
    repo = _ticket_repo(tmp_path, CHANGE)
    _start(repo, tmp_path)
    _record_break(repo)
    _seal(repo)
    assert _issue(repo, "close").returncode == 0
    sealed = _git(repo, "rev-parse", "HEAD")
    r = _issue(repo, "reopen", "ASK-999", "--reason", "repair")
    assert r.returncode == 2 and "no new commit" in r.stderr, r.stdout + r.stderr
    _commit(repo, {"scripts/tool.py": TOOL + "\n# repaired\n"})
    r = _issue(repo, "reopen", "ASK-999", "--reason", "repair")
    assert r.returncode == 0, r.stderr
    row = json.loads((repo / json.loads(r.stdout)["receipt"]).read_text())
    assert row["reopened_at"] and not row.get("closed_at"), "closure readers still count it closed"
    st = _state(repo)
    assert st["reopened_from"] == sealed and st["scope_base"]["sha"] == sealed
    assert not any(st["receipts"].values()), "a receipt of the old commit was kept"
    assert "status: in-progress" in (repo / ".prd-os/issues/ASK-999.md").read_text()
    assert _issue(repo, "close").returncode == 2, "a reopened ticket closed on nothing"
    r = _issue(repo, "verify")
    assert r.returncode == 2 and "deliberate break" in r.stderr, "the old commit's break was reused"
    _record_break(repo)
    _seal(repo)
    r = _issue(repo, "close")
    assert r.returncode == 0, r.stdout + r.stderr
    row = json.loads((repo / json.loads(r.stdout)["receipt"]).read_text())
    assert row["reopened_from"] == sealed and row["commit_sha"] != sealed


def test_an_active_ticket_does_not_reopen(tmp_path):
    repo = _ticket_repo(tmp_path, CHANGE)
    _start(repo, tmp_path)
    r = _issue(repo, "reopen", "ASK-999", "--reason", "x")
    assert r.returncode == 2 and "still active" in r.stderr


# --- a shell test's cases are counted --------------------------------------------------


def _shell_repo(tmp_path, body):
    return _repo(tmp_path, {"tests/test-tool.sh": body}, ["tests/test-tool.sh"],
                 "bash tests/test-tool.sh")


@pytest.mark.parametrize("body,ran", [
    ("echo 'PASS: a'\necho '  ok - b'\necho 'not a case'\n", 2),
    ("echo '12 passed, 0 failed'\n", 12),
    ("printf '\\033[32mPASS\\033[0m c\\n'\n", 1),
])
def test_a_shell_tests_cases_are_counted(tmp_path, body, ran):
    r = _issue(_shell_repo(tmp_path, body), "verify")
    assert r.returncode == 0, r.stdout + r.stderr
    row = json.loads(r.stdout)["defined_vs_ran"][0]
    assert (row["ran"], row["status"]) == (ran, "ok")


@pytest.mark.parametrize("body", ["true\n", "echo '0 passed, 0 failed'\n", "echo all good\n"])
def test_a_shell_run_of_zero_cases_is_refused(tmp_path, body):
    r = _issue(_shell_repo(tmp_path, body), "verify")
    assert r.returncode == 2, r.stdout
    assert "0 cases" in r.stderr


def test_a_python_script_test_with_its_own_main_is_counted_the_same_way(tmp_path):
    repo = _repo(tmp_path, {"tests/test_script.py": "print('PASS: a')\nprint('PASS: b')\n"},
                 ["tests/test_script.py"], "python3 tests/test_script.py")
    r = _issue(repo, "verify")
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(r.stdout)["defined_vs_ran"][0]["ran"] == 2


def test_an_issue_loaded_under_contract_2_keeps_its_shell_rule(tmp_path):
    # Issues building while this merged were loaded under 2: held to what they were loaded under.
    repo = _shell_repo(tmp_path, "echo all good\n")
    p = repo / ".claude/state/active-issue.json"
    st = json.loads(p.read_text())
    assert st["verify_contract"] == 3
    p.write_text(json.dumps({**st, "verify_contract": 2}))
    r = _issue(repo, "verify")
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(r.stdout)["defined_vs_ran"][0]["status"] == "not counted"


# --- only the ticket's own test repeats ------------------------------------------------


def test_only_the_tickets_own_test_repeats(tmp_path):
    counts = tmp_path / "counts"
    counts.mkdir()

    def body(name):
        return f"echo x >> '{counts / name}'\necho 'PASS: a'\n"
    repo = _repo(tmp_path, {"tests/test-own.sh": body("own"), "tests/test-near.sh": body("near")},
                 ["tests/test-own.sh"], "bash tests/test-own.sh")
    spec = repo / ".prd-os/issues/probe-1.md"
    line = "  - bash tests/test-own.sh\n"
    spec.write_text(spec.read_text().replace(line, line + "  - bash tests/test-near.sh\n"))
    assert _issue(repo, "amend", "--reason", "add a neighbour").returncode == 0
    r = _issue(repo, "verify")
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(r.stdout)["repeats"] == "5 of 5"
    ran = {n: len((counts / n).read_text().split()) for n in ("own", "near")}
    assert ran == {"own": 5, "near": 1}
