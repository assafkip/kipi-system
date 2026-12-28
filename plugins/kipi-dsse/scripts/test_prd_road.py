"""ASK-3829: the road classifies ticket, machine and usage failures in real scratch repos."""
import json
import sys
from pathlib import Path

import pytest

DSSE = Path(__file__).resolve().parent
sys.path.insert(0, str(DSSE))
import prd_road
from test_worker_ticket_road import CHANGE, _commit, _git, _run, _ticket_repo
ROAD = DSSE / "prd_road.py"
GOOD = ("## Definition of Ready\n- **Files:** `scripts/tool.py`, `tests/test_tool.py`\n"
        "- **Check:** `python3 -m pytest -q tests/test_tool.py`\n- **Outcome:** it works\n")


def _setup(tmp_path, change, description=GOOD):
    repo = _ticket_repo(tmp_path, change or {"branch.txt": "x"})
    if not change: _git(repo, "reset", "-q", "--hard", "origin/main")
    payload = tmp_path / "linear.json"
    payload.write_text(json.dumps({"identifier": "ASK-999", "title": "Fix it", "description": description}))
    return repo, payload


def _road(repo, verb, payload=None):
    args = [verb, "ASK-999", "--repo-root", str(repo)]
    if payload: args += ["--linear-json", str(payload)]
    r = _run(repo, ROAD, *args)
    assert r.stdout.splitlines(), r.stderr
    return r, json.loads(r.stdout.splitlines()[-1])


@pytest.mark.parametrize("description, why", [
    ("no plan", "Definition of Ready"),
    ("## Definition of Ready\n- **Files:** `scripts/tool.py`\n", "Check")])
def test_a_bad_ticket_is_refused(tmp_path, description, why):
    repo, payload = _setup(tmp_path, {}, description); _git(repo, "checkout", "-q", "main")
    r, out = _road(repo, "open", payload)
    assert r.returncode == 3 and out["result"] == "refused" and why in out["why"], r.stdout + r.stderr


def test_open_and_a_second_open_leave_the_real_tree_alone(tmp_path):
    repo, payload = _setup(tmp_path, CHANGE)
    before = {n: (repo / n).read_bytes() for n in CHANGE}
    for _ in range(2):
        r, out = _road(repo, "open", payload)
        assert r.returncode == 0 and out["order"] == "ASK-999", r.stdout + r.stderr
        # The test file is not on main yet, so the check is red there.
        assert out["red_on_main"] and [c["command"] for c in out["on_main"]]
    assert before == {n: (repo / n).read_bytes() for n in CHANGE}
    assert len(_git(repo, "worktree", "list").splitlines()) == 1


def test_a_check_that_is_green_on_main_is_reported_and_not_refused(tmp_path):
    repo, payload = _setup(tmp_path, CHANGE, GOOD.replace("python3 -m pytest -q tests/test_tool.py", "python3 scripts/tool.py"))
    _git(repo, "reset", "-q", "--hard", "origin/main")
    r, out = _road(repo, "open", payload)
    assert r.returncode == 0 and out["red_on_main"] is False, r.stdout + r.stderr


def test_a_base_git_does_not_know_is_no_order(tmp_path):
    repo, payload = _setup(tmp_path, CHANGE)
    r = _run(repo, ROAD, "open", "ASK-999", "--repo-root", str(repo), "--linear-json", str(payload),
             "--from-diff", "nowhere")
    assert r.returncode == 75, r.stdout + r.stderr
    assert not (repo / ".prd-os/issues/ASK-999.md").exists()


def test_an_active_prd_is_not_the_tickets_fault_and_leaves_no_order(tmp_path):
    repo, payload = _setup(tmp_path, {})
    state = repo / ".claude/state/active-prd.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"prd_id": "prd-x", "status": "draft"}))
    r, out = _road(repo, "open", payload)
    assert r.returncode == 2 and "is active" in out["why"], r.stdout + r.stderr
    assert not (repo / ".prd-os/issues/ASK-999.md").exists()


def test_a_refusal_about_other_work_is_not_the_tickets_fault(tmp_path):
    said = (DSSE / "issue_runner.py").read_text() + "PRD 'x' is active (status='draft')"
    tool = tmp_path / "runner.py"
    # Written out, not read from OTHER_WORK: a row that is dropped there has to turn this red.
    other = (" is active (status=", "oldest work comes first", "is not closed yet", "so GitHub cannot run")
    for text, kind in [*[(t, prd_road.Usage) for t in other], ("no marker", prd_road.Stop)]:
        assert kind is prd_road.Stop or text in said
        tool.write_text(f"import sys\nsys.stderr.write({text!r})\nsys.exit(2)\n")
        with pytest.raises(prd_road.Stop) as refused:
            prd_road._step("load", [str(tool)], tmp_path)
        assert type(refused.value) is kind, text


def test_an_unreachable_linear_is_a_machine_failure_and_writes_no_spec(tmp_path):
    repo, _ = _setup(tmp_path, {}); client = repo / "q-system/.q-system/scripts/linear-sync.py"
    client.parent.mkdir(parents=True); client.write_text("def graphql(*args):\n    raise RuntimeError('offline')\n")
    r, out = _road(repo, "open")
    assert r.returncode == 75 and out["result"] == "machine", r.stdout + r.stderr
    assert not (repo / ".prd-os/issues/ASK-999.md").exists()


def test_a_second_order_of_a_ticket_gets_its_own_name(tmp_path):
    repo, payload = _setup(tmp_path, CHANGE)
    base = ("open", "ASK-999", "--repo-root", str(repo), "--linear-json", str(payload), "--order")
    r = _run(repo, ROAD, *base, "ASK-999-part-2")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "id: ASK-999-part-2\n" in (repo / ".prd-os/issues/ASK-999-part-2.md").read_text()
    assert not (repo / ".prd-os/issues/ASK-999.md").exists()
    assert _run(repo, ROAD, *base, "ASK-1000-x").returncode == 2, "an order of another ticket"


def test_opening_a_closed_order_is_usage(tmp_path):
    repo, payload = _setup(tmp_path, {})
    spec = repo / ".prd-os/issues/ASK-999.md"
    spec.parent.mkdir(parents=True, exist_ok=True)
    spec.write_text("---\nstatus: closed\n---\n")
    r, out = _road(repo, "open", payload)
    assert r.returncode == 2 and "closed" in out["why"], r.stdout + r.stderr


def test_a_good_change_is_verified_and_the_tree_is_left_alone(tmp_path):
    repo, payload = _setup(tmp_path, CHANGE)
    assert _road(repo, "open", payload)[0].returncode == 0
    r, out = _road(repo, "verify")
    assert r.returncode == 0 and out["verified"] and out["break"] == "red without the change", r.stdout + r.stderr
    assert {n: (repo / n).read_text() for n in CHANGE} == CHANGE
    assert len(_git(repo, "worktree", "list").splitlines()) == 1


def test_an_order_written_before_the_build_still_needs_a_break(tmp_path):
    repo, payload = _setup(tmp_path, {})
    r, _ = _road(repo, "open", payload)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "work_order:" not in (repo / ".prd-os/issues/ASK-999.md").read_text()
    _commit(repo, {**CHANGE, "tests/test_tool.py": "def test_ok():\n    assert 1 == 1\n"})
    r, out = _road(repo, "verify")
    assert r.returncode == 3 and "stays green" in out["why"], r.stdout + r.stderr


def test_a_branch_with_no_change_is_refused(tmp_path):
    repo, payload = _setup(tmp_path, {})
    assert _road(repo, "open", payload)[0].returncode == 0
    r, out = _road(repo, "verify")
    assert r.returncode == 3 and "no change" in out["why"], r.stdout + r.stderr


KILL = "import os\n    os.kill(os.getpid(), 9)\n"


@pytest.mark.parametrize("dead", [
    {"tests/test_tool.py": "def test_dead():\n    " + KILL},      # killed with the change away too
    {"scripts/tool.py": "def answer():\n    " + KILL}])           # killed only in verify's own run
def test_a_killed_check_is_never_the_tickets_fault(tmp_path, dead):
    repo, payload = _setup(tmp_path, {**CHANGE, **dead})
    assert _road(repo, "open", payload)[0].returncode == 0
    r, out = _road(repo, "verify")
    assert r.returncode == 75 and out["result"] == "machine", r.stdout + r.stderr


def test_a_change_to_a_test_alone_passes_and_says_there_was_nothing_to_break(tmp_path):
    repo, payload = _setup(tmp_path, {"tests/test_tool.py": "def test_a():\n    assert 1 + 1 == 2\n"},
                           GOOD.replace("`scripts/tool.py`, ", ""))
    assert _road(repo, "open", payload)[0].returncode == 0
    r, out = _road(repo, "verify")
    assert r.returncode == 0 and out["break"] == "nothing to break", r.stdout + r.stderr


@pytest.mark.parametrize("edited", ["scripts/tool.py", "tests/test_tool.py", "tests/test_new.py"])
def test_an_uncommitted_edit_at_verify_is_usage(tmp_path, edited):
    repo, payload = _setup(tmp_path, CHANGE)
    assert _road(repo, "open", payload)[0].returncode == 0
    with (repo / edited).open("a") as f:
        f.write("# dirty\n")
    r, out = _road(repo, "verify")
    assert r.returncode == 2 and "uncommitted" in out["why"], r.stdout + r.stderr


def test_verify_without_an_open_order_is_usage(tmp_path):
    repo, _ = _setup(tmp_path, CHANGE)
    r, out = _road(repo, "verify")
    assert r.returncode == 2 and "run open first" in out["why"], r.stdout + r.stderr


def test_road_walk_holds_no_second_copy():
    import road_walk
    assert road_walk._step is prd_road._step
    text = (DSSE / "road_walk.py").read_text()
    assert '"split"' not in text and '"mutant"' not in text
