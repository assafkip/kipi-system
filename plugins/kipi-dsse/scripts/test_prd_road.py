"""ASK-3829: the road classifies ticket, machine and usage failures in real scratch repos."""
import json
import re
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

DSSE = Path(__file__).resolve().parent
sys.path.insert(0, str(DSSE))
import prd_road
from test_import_review import APPROVE_BODY, CHANGES_BODY, PR, REPO, _env, _verdict
from test_worker_ticket_road import CHANGE, TOOL, _commit, _git, _run, _ticket_repo
ROAD = DSSE / "prd_road.py"
ORDER = ".prd-os/issues/ASK-999.md"
GOOD = ("## Definition of Ready\n- **Files:** `scripts/tool.py`, `tests/test_tool.py`\n"
        "- **Check:** `python3 -m pytest -q tests/test_tool.py`\n- **Outcome:** it works\n")


def _setup(tmp_path, change, description=GOOD):
    repo = _ticket_repo(tmp_path, change or {"branch.txt": "x"})
    if not change: _git(repo, "reset", "-q", "--hard", "origin/main")
    payload = tmp_path / "linear.json"
    payload.write_text(json.dumps({"identifier": "ASK-999", "title": "Fix it", "description": description}))
    return repo, payload


def _road(repo, verb, payload=None, env=None, box=None, more=()):
    args = [verb, "ASK-999", "--repo-root", str(repo), *(["--state-dir", str(box)] if box else []), *more]
    if payload: args += ["--linear-json", str(payload)]
    if verb in ("seal", "tiny"): args += ["--pr", str(PR), "--repo", REPO]
    r = _run(repo, ROAD, *args, env_extra=env)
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


def _only_master(repo):
    """As a worker's fetch leaves it: no origin/main, and no origin/HEAD that says so."""
    _git(repo, "update-ref", "refs/remotes/origin/master", "refs/remotes/origin/main")
    _git(repo, "update-ref", "-d", "refs/remotes/origin/main")


def test_a_repo_whose_main_branch_has_another_name_takes_the_same_road(tmp_path):
    """8 fleet repos have no origin/main. There `verify` died on git's fatal every hour, and no script moved the PR (ASK-8339)."""
    repo, payload = _setup(tmp_path, CHANGE)
    _only_master(repo)
    for verb in ("open", "verify"):
        r, out = _road(repo, verb, payload if verb == "open" else None)
        assert r.returncode == 0 and out["result"] == "passed", r.stdout + r.stderr
    assert prd_road._next_order(repo, "ASK-999") == "ASK-999-again-2"
    assert ROAD.read_text().count('"origin/main"') == 1, "ask _main(tree), a name in the code is right in one repo only"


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
    assert out["next_order"] == "ASK-999-again-2", out


def test_a_good_change_is_verified_and_the_tree_is_left_alone(tmp_path):
    repo, payload = _setup(tmp_path, CHANGE)
    assert _road(repo, "open", payload)[0].returncode == 0
    r, out = _road(repo, "verify")
    assert r.returncode == 0 and out["verified"] and out["break"] == "red without the change", r.stdout + r.stderr
    assert {n: (repo / n).read_text() for n in CHANGE} == CHANGE
    assert len(_git(repo, "worktree", "list").splitlines()) == 1


def test_a_red_check_leaves_its_commit_for_the_push_check_until_that_commit_passes(tmp_path):
    repo, payload = _setup(tmp_path, {**CHANGE, "scripts/tool.py": "def answer():\n    return 0\n"})
    box, left = tmp_path / "box", repo / ".git/kipi-order-red"; box.mkdir()
    head = lambda: _git(repo, "rev-parse", "HEAD").strip()
    red = lambda: sorted(p.name for p in left.glob("*"))
    assert _road(repo, "open", payload, box=box)[0].returncode == 0
    assert _road(repo, "verify", box=box)[0].returncode == 3 and red() == [approved := head()]
    (repo / "scripts/tool.py").write_text(CHANGE["scripts/tool.py"])
    assert _road(repo, "verify", box=box)[0].returncode == 2 and red() == [approved], "an uncommitted edit answers nothing"
    _commit(repo, CHANGE)
    (left / head()).write_text("red before")
    # The repair is verified before its push: its own mark goes, the approved commit's stays.
    assert _road(repo, "verify", box=box)[0].returncode == 0 and red() == [approved]


@pytest.mark.parametrize("exc, kept", [
    (prd_road.Stop("verify: verify refused: green 1 of 2 runs: a check that fails some of the time is not a green."), True),
    (prd_road.Stop("verify: verify refused before running anything: a check already failed on this code"), False),
    (prd_road.Stop("verify: verify refused: the passes on GitHub are not a proof: 0 of 5 passes are green"), False),
    (prd_road.Stop("verify: verify refused: commit 1 is not pushed, so GitHub cannot run the 5 passes."), False),
    (prd_road.Machine("verify: check FAILED (rc=137)"), False)], ids=["repeats", "red there", "cancelled", "not pushed", "killed"])
def test_only_the_orders_own_no_is_kept(tmp_path, monkeypatch, exc, kept):
    repo, _ = _setup(tmp_path, CHANGE)
    def no(*a, **k): raise exc
    monkeypatch.setattr(prd_road, "_verify", no)
    with pytest.raises(prd_road.Stop): prd_road.verify_order(repo, "ASK-999")
    assert (repo / ".git/kipi-order-red" / _git(repo, "rev-parse", "HEAD").strip()).is_file() is kept


def test_a_red_runtime_receipt_leaves_its_commit_too(tmp_path, monkeypatch):
    """seal runs it after verify, so its no was the one an approved head could not repair."""
    repo, _ = _setup(tmp_path, CHANGE)
    (repo / ".prd-os/issues").mkdir(parents=True, exist_ok=True)
    (repo / ".prd-os/issues/ASK-999.md").write_text("---\nid: ASK-999\ntitle: x\n---\n")
    def no(*a, **k): raise exc
    monkeypatch.setattr(prd_road, "_step", lambda *a, **k: "{}")
    monkeypatch.setattr(prd_road, "_decide", lambda *a: None)
    monkeypatch.setattr(prd_road.runtime_receipt, "claims_runtime_control", lambda title: True)
    monkeypatch.setattr(prd_road, "_runtime_receipt", no)
    left = repo / ".git/kipi-order-red" / _git(repo, "rev-parse", "HEAD").strip()
    for exc, kept in ((prd_road.Machine("killed"), False), (prd_road.Stop("runtime receipt command failed, exit 1"), True)):
        with pytest.raises(prd_road.Stop): prd_road.close_order(repo, "ASK-999", [], 1, "a/b")
        assert left.is_file() is kept


def test_an_order_written_before_the_build_still_needs_a_break(tmp_path):
    repo, payload = _setup(tmp_path, {})
    r, _ = _road(repo, "open", payload)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "work_order:" not in (repo / ".prd-os/issues/ASK-999.md").read_text()
    _commit(repo, {**CHANGE, "tests/test_tool.py": "def test_ok():\n    assert 1 == 1\n"})
    r, out = _road(repo, "verify")
    assert r.returncode == 3 and "stays green" in out["why"], r.stdout + r.stderr


def test_a_page_whose_old_version_opened_too_is_verified(tmp_path, monkeypatch):
    monkeypatch.delenv("KIPI_SIZE_CLASSIFIER", raising=False)   # GitHub's verify job names main's copy
    q = Path("q-system/.q-system")
    own = {str(q / n): (DSSE.parents[2] / q / n).read_text()
           for n in ("scripts/change-size.py", "scripts/capability_manifest.py", "scripts/review-tier.py", "work-rules.json")}
    repo, payload = _setup(tmp_path, {}, "## Definition of Ready\n- **Outcome:** a page\n- **Files:** `site/a.html`\n"
                                         "- **Check:** it opens, no test\n")
    _commit(repo, {**own, "site/a.html": "<h1>old</h1>\n"})
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    r, _ = _road(repo, "open", payload)
    assert r.returncode == 0, r.stdout + r.stderr
    _commit(repo, {"site/a.html": "<h1>new</h1>\n"})
    r, out = _road(repo, "verify")
    assert r.returncode == 0 and "kind page" in r.stdout, r.stdout + r.stderr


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
    assert str(prd_road.Stop()) == ""   # road_walk raises it bare, after it has said why
    text = (DSSE / "road_walk.py").read_text()
    assert '"split"' not in text and '"mutant"' not in text


# --- seal and tiny ---------------------------------------------------------------------

# reviewer-floor.sh posts this red on every head that nobody has read.
FLOOR = re.search(r'^FLOOR_DESC="(.+)"', (DSSE.parents[2] / "q-system/.q-system/scripts/reviewer-floor.sh").read_text(), re.M)[1]
CLEAN = "## Verdict: APPROVE\n\nFindings: 0 (blocker 0, major 0, minor 0, nit 0).\n"


def _said(repo, tmp_path, state="success", body=CLEAN, **kw):
    """The environment in which GitHub holds this review of the commit the tree is at."""
    sha = _git(repo, "rev-parse", "HEAD")
    fixture = {"head": sha, **_verdict(sha, state, body, **{"desc": "APPROVE", **kw})}
    if kw.get("desc") == FLOOR:
        del fixture["statuses"][sha][0]["target_url"]   # the floor links no comment
    return _env(tmp_path, fixture)


def _verified(tmp_path):
    repo, payload = _setup(tmp_path, CHANGE)
    assert _road(repo, "open", payload)[0].returncode == 0
    r, _ = _road(repo, "verify")
    assert r.returncode == 0, r.stdout + r.stderr
    spec = repo / ".prd-os/issues/ASK-999.md"   # a later part's box is not this order's to tick
    spec.write_text(spec.read_text().replace("## Deliverables", "- [ ] Part 2\n\n## Deliverables"))
    return repo


def _is_sealed(repo, read):
    names = _git(repo, "show", "--name-only", "--format=", "HEAD").splitlines()
    spec = (repo / ".prd-os/issues/ASK-999.md").read_text()
    assert _git(repo, "rev-parse", "HEAD~1") == read, "more than one commit"
    assert names and all(n.startswith(".prd-os/") for n in names), names
    assert [n for n in names if "receipts" in n] and ".prd-os/reviews/ASK-999-standard-r1.md" in names, names
    assert "status: closed" in spec and "- [ ]" not in spec.split("## Deliverables")[1]
    return names


def test_seal_closes_an_approved_change_in_one_commit_of_its_own_records(tmp_path):
    repo = _verified(tmp_path)
    env, read = _said(repo, tmp_path), _git(repo, "rev-parse", "HEAD")
    gates = repo / ".prd-os/gates.d"   # close writes one for an order with a bypass_check
    gates.mkdir()
    for name, owner in (("mine", "ASK-999"), ("other", "ASK-999-part-2")):
        (gates / f"{name}.jsonl").write_text(json.dumps({"issue_id": owner}) + "\n")
    r, out = _road(repo, "seal", env=env)
    assert r.returncode == 0 and out["commit"] == _git(repo, "rev-parse", "HEAD"), r.stdout + r.stderr
    assert ".prd-os/gates.d/mine.jsonl" in _is_sealed(repo, read)
    assert "- [ ] Part 2" in (repo / ".prd-os/issues/ASK-999.md").read_text()
    assert _git(repo, "status", "--porcelain") == "?? .prd-os/gates.d/other.jsonl"
    r, out = _road(repo, "seal", env=env)
    assert r.returncode == 2 and "closed" in out["why"], r.stdout + r.stderr


def test_a_repo_whose_gitignore_names_every_jsonl_still_gets_its_receipt_committed(tmp_path):
    """The projects ignore *.jsonl (session transcripts), and the merge judge asks for the receipt file."""
    repo = _verified(tmp_path)
    (repo / ".git/info/exclude").write_text("*.jsonl\n")
    gates = repo / ".prd-os/gates.d"
    gates.mkdir()
    (gates / "other.jsonl").write_text(json.dumps({"issue_id": "ASK-999-part-2"}) + "\n")
    (repo / "session.jsonl").write_text("{}\n")
    env, read = _said(repo, tmp_path), _git(repo, "rev-parse", "HEAD")
    r, out = _road(repo, "seal", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    names = _is_sealed(repo, read)
    assert out["receipt"] in names and [n for n in names if n.endswith(".jsonl")] == [out["receipt"]], names


def test_a_review_of_an_older_commit_does_not_seal(tmp_path):
    repo = _verified(tmp_path)
    old = _git(repo, "rev-parse", "HEAD")
    _commit(repo, {"README.md": "newer\n"})
    head = _git(repo, "rev-parse", "HEAD")
    r, out = _road(repo, "seal", env=_env(tmp_path, {"head": head, **_verdict(old, "success", CLEAN)}))
    assert r.returncode == 2 and "no kipi/reviewer-approved verdict" in out["why"], r.stdout + r.stderr
    assert _git(repo, "rev-parse", "HEAD") == head


@pytest.mark.parametrize("said, code, why", [
    ({"state": "failure", "body": CHANGES_BODY}, 3, "was refused at"),
    ({"state": "pending", "body": CLEAN}, 2, "is pending"),
    ({"desc": "light lane, size S, no model review: APPROVE"}, 2, "no model review ran"),
    ({"state": "failure", "desc": FLOOR}, 2, "no reviewer verdict at this head"),
    (None, 75, "gh pr view")])
def test_what_the_review_says_decides_who_is_at_fault(tmp_path, said, code, why):
    repo = _verified(tmp_path)
    env, read = _said(repo, tmp_path, **(said or {})), _git(repo, "rev-parse", "HEAD")
    if said is None: (tmp_path / "bin/gh").write_text("#!/bin/sh\necho offline >&2\nexit 1\n")
    r, out = _road(repo, "seal", env=env)
    assert r.returncode == code and why in out["why"], r.stdout + r.stderr
    assert _git(repo, "rev-parse", "HEAD") == read
    if "no model review" in why:   # the worker runs this as it stands
        assert out["next"] == ("KIPI_REVIEW_LIGHT=0 bash q-system/.q-system/scripts/pr-review-agent.sh "
                               f"{PR} --repo {repo} --issue ASK-999 --post")


def test_a_sealed_order_is_followed_by_a_new_one_and_its_receipt_stays(tmp_path):
    repo = _verified(tmp_path)
    r, first = _road(repo, "seal", env=_said(repo, tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    _, out = _road(repo, "open", tmp_path / "linear.json")
    row = (repo / first["receipt"]).read_bytes()
    _commit(repo, {"tests/test_tool.py": CHANGE["tests/test_tool.py"] + "\n\ndef test_repair():\n    assert tool.answer() > 0\n"})
    named = ("--order", out["next_order"])
    assert _road(repo, "open", tmp_path / "linear.json", more=named)[0].returncode == 0
    r, _ = _road(repo, "verify", more=named)
    assert r.returncode == 0, r.stdout + r.stderr
    r, second = _road(repo, "seal", env=_said(repo, tmp_path), more=named)
    assert r.returncode == 0 and second["order"] == "ASK-999-again-2", r.stdout + r.stderr
    assert (repo / first["receipt"]).read_bytes() == row and second["receipt"] != first["receipt"]
    assert _road(repo, "open", tmp_path / "linear.json", more=named)[1]["next_order"] == "ASK-999-again-3"


def _found(tmp_path, *rows):
    """The reviewer's own record on this machine; a public pull request carries the counts alone."""
    (tmp_path / f"pr-reviews/{REPO.replace('/', '_')}__pr-{PR}-20261114-000000.md").write_text(
        "FINDINGS:\n" + "\n".join(rows) + "\nEND FINDINGS\n")


def _ledger(repo):
    r = _run(repo, DSSE / "issue_findings.py", "list", "ASK-999", env_extra={"CLAUDE_PROJECT_DIR": str(repo)})
    return {f["severity"]: f for f in json.loads(r.stdout)}


def test_minors_and_nits_of_an_approval_are_decided_by_rule_and_named(tmp_path):
    repo = _verified(tmp_path)
    env, read = _said(repo, tmp_path, body=APPROVE_BODY), _git(repo, "rev-parse", "HEAD")
    _found(tmp_path, "minor|no word on units|scripts/tool.py:1", "nit|name the constant|docs/far.md:4")
    r, out = _road(repo, "seal", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    _is_sealed(repo, read)
    for severity, row in _ledger(repo).items():   # the far one is outside the order's files
        assert row["disposition"] == "rejected" and "decided by rule" in row["rationale"], row
        assert f"{row['id']} ({severity})" in _git(repo, "log", "-1", "--format=%B")
        assert {"id": row["id"], "severity": severity, "path": row["affected_path"]} in out["decided"]
    assert len(out["decided"]) == 2
    assert not (repo / RECORD).exists(), "said after the approval, so no reviewer read it"


@pytest.mark.parametrize("row", ["major|breaks on empty input|scripts/tool.py:1", "blocker|loses data|docs/far.md:4"])
def test_a_blocker_or_major_without_a_decision_refuses_the_seal_until_it_has_one(tmp_path, row):
    repo = _verified(tmp_path)
    env, read = _said(repo, tmp_path, body=APPROVE_BODY), _git(repo, "rev-parse", "HEAD")
    _found(tmp_path, "nit|name the constant|scripts/tool.py:4", row)
    for _ in range(2):
        r, out = _road(repo, "seal", env=env)
        assert r.returncode == 3 and "finding-2" in out["why"], r.stdout + r.stderr
        assert _git(repo, "rev-parse", "HEAD") == read
        assert {f["disposition"] for f in _ledger(repo).values()} == {"pending"}
    r = _run(repo, DSSE / "issue_findings.py", "set-disposition", "ASK-999", "finding-2", "rejected",
             "--rationale", "the input is never empty", env_extra={"CLAUDE_PROJECT_DIR": str(repo)})
    assert r.returncode == 0, r.stderr
    r, out = _road(repo, "seal", env=env)
    assert r.returncode == 0 and [d["id"] for d in out["decided"]] == ["finding-1"], r.stdout + r.stderr
    _is_sealed(repo, read)


MOOD = ("\n\ndef test_mood():\n    import os\n    mood = os.environ.get('TOOL_IS')\n"
        "    if mood == 'dead':\n        os.kill(os.getpid(), 9)\n    assert mood is None\n")


def _claims(tmp_path, step=None):
    """A verified order whose title holds a word that makes close ask for a receipt of a real run."""
    repo, payload = _setup(tmp_path, {**CHANGE, "tests/test_tool.py": CHANGE["tests/test_tool.py"] + MOOD})
    payload.write_text(json.dumps({**json.loads(payload.read_text()), "title": "Raise the limit"}))
    assert _road(repo, "open", payload)[0].returncode == 0
    if step:
        spec = repo / ".prd-os/issues/ASK-999.md"
        spec.write_text(spec.read_text().replace("required_reviews:", f"run_step: {json.dumps(step)}\nrequired_reviews:", 1))
        assert _road(repo, "open", payload)[0].returncode == 0
    r, _ = _road(repo, "verify")
    assert r.returncode == 0, r.stdout + r.stderr
    return repo


def test_an_order_that_needs_a_runtime_receipt_gets_one_of_its_own_check(tmp_path):
    # The run step acts on the deployed checkout after the merge, so seal never runs it.
    repo = _claims(tmp_path, "python3 scripts/tool.py && touch $STEP_MARK")
    env, read = {**_said(repo, tmp_path), "STEP_MARK": str(tmp_path / "ran")}, _git(repo, "rev-parse", "HEAD")
    r, out = _road(repo, "seal", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    kept = ".prd-os/reviews/ASK-999-runtime-receipt.json"
    assert kept in _is_sealed(repo, read) and not (tmp_path / "ran").exists()
    receipt = json.loads((repo / kept).read_text())
    row = json.loads((repo / out["receipt"]).read_text())["runtime_receipt"]
    assert "python3 -m pytest -q tests/test_tool.py" in receipt["command"]
    assert "2 passed" in receipt["output"] and receipt["exit_code"] == 0
    assert row["path"] == kept and row["command"] == receipt["command"]


@pytest.mark.parametrize("now, code, why", [("red", 3, "exit 1"), ("dead", 75, "killed")])
def test_a_check_that_fails_now_is_no_receipt(tmp_path, now, code, why):
    repo = _claims(tmp_path)
    env, read = {**_said(repo, tmp_path), "TOOL_IS": now}, _git(repo, "rev-parse", "HEAD")
    r, out = _road(repo, "seal", env=env)
    assert r.returncode == code and why in out["why"], r.stdout + r.stderr
    assert _git(repo, "rev-parse", "HEAD") == read


def _boxed(tmp_path, repo, payload, box):
    """What linear-worker.sh leaves in report mode: state and order in the box, neither in the tree."""
    for verb, ticket in (("open", payload), ("verify", None)):
        r, _ = _road(repo, verb, ticket, box=box)
        assert r.returncode == 0, r.stdout + r.stderr
    spec = repo / ".prd-os/issues/ASK-999.md"
    (box / "order.md").write_text(spec.read_text())
    spec.unlink()


def test_seal_takes_the_order_from_the_workers_state_folder(tmp_path):
    repo, payload = _setup(tmp_path, CHANGE)
    box = tmp_path / "road/owner-name/ASK-999"
    _boxed(tmp_path, repo, payload, box)
    env, read = _said(repo, tmp_path, body=APPROVE_BODY), _git(repo, "rev-parse", "HEAD")
    r, out = _road(repo, "seal", env=env)
    assert r.returncode == 2 and "run open first" in out["why"], r.stdout + r.stderr
    _found(tmp_path, "major|breaks on empty input|scripts/tool.py:1")
    assert _road(repo, "seal", env=env, box=box)[0].returncode == 3
    r = _run(repo, DSSE / "issue_findings.py", "set-disposition", "ASK-999", "finding-1", "rejected",
             "--rationale", "the input is never empty", env_extra={"CLAUDE_PROJECT_DIR": str(repo)})
    assert r.returncode == 0, r.stderr
    assert _road(repo, "seal", env=_said(repo, tmp_path, "pending"), box=box)[0].returncode == 2   # stops
    env = _said(repo, tmp_path, body=APPROVE_BODY)
    _found(tmp_path, "major|breaks on empty input|scripts/tool.py:1")
    next(repo.glob(".prd-os/**/ASK-999-findings.jsonl")).unlink()
    for _ in range(2):   # the worker's tree was lost before the push: the folder still holds the order
        r, out = _road(repo, "seal", env=env, box=box)
        assert r.returncode == 0 and out["receipt"].startswith(".prd-os/receipts"), r.stdout + r.stderr
        _is_sealed(repo, read)
        _git(repo, "reset", "-q", "--hard", read)
        next(repo.glob(".prd-os/**/ASK-999-findings.jsonl")).unlink()   # its answer was in the tree alone


def test_a_newer_verify_in_the_state_folder_replaces_the_trees_old_state(tmp_path):
    repo, payload = _setup(tmp_path, CHANGE)
    box = tmp_path / "box"
    _boxed(tmp_path, repo, payload, box)
    state = repo / ".claude/state/active-issue.json"
    old = json.loads((box / "active-issue.json").read_text())
    old["receipts"]["verified"] = "2020-01-01T00:00:00Z"
    state.parent.mkdir(parents=True, exist_ok=True)
    env = _said(repo, tmp_path)
    for held, code in (({**old, "issue_id": "ASK-1"}, 2), (old, 0)):   # another order is never overwritten
        state.write_text(json.dumps(held))
        r, out = _road(repo, "seal", env=env, box=box)
        assert r.returncode == code, r.stdout + r.stderr
    row = json.loads((repo / out["receipt"]).read_text())
    assert row["verified_at"] == json.loads((box / "active-issue.json").read_text())["receipts"]["verified"]


def _no_commits(repo):
    hook = repo / ".git/hooks/pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    return hook


@pytest.mark.parametrize("verb", ["seal", "tiny"])
def test_a_close_whose_commit_failed_is_finished_by_the_same_command(tmp_path, verb):
    repo, payload = (_verified(tmp_path), None) if verb == "seal" else _ordered(tmp_path)[:2]
    env, read = _said(repo, tmp_path), _git(repo, "rev-parse", "HEAD")
    hook = _no_commits(repo)
    assert _road(repo, verb, payload, env)[0].returncode == 75
    hook.unlink()
    r, _ = _road(repo, verb, payload, env)
    assert r.returncode == 0, r.stdout + r.stderr
    _is_sealed(repo, read)


def test_an_order_that_was_not_verified_is_usage(tmp_path):
    repo, payload = _setup(tmp_path, CHANGE)
    assert _road(repo, "open", payload)[0].returncode == 0
    r, out = _road(repo, "seal", env=_said(repo, tmp_path))
    assert r.returncode == 2 and "run verify first" in out["why"], r.stdout + r.stderr


def _long(lines):   # one line of TOOL changes, and it takes one away: lines - 2 more make `lines`
    return {**CHANGE, "scripts/tool.py": TOOL + "X = 1\n" * (lines - 2)}


def _judged(repo, monkeypatch):
    """spec-merge-gate.py --road on this branch, with GitHub's answers taken from the repository."""
    gate = runpy.run_path(str(DSSE.parents[2] / "q-system/.q-system/scripts/spec-merge-gate.py"))
    git = lambda *args: _git(repo, *args)

    def compare(_, a, b):
        a, b = (git("rev-parse", "origin/main" if x == "HEAD" else x) for x in (a, b))
        fork, ahead = git("merge-base", a, b), int(git("rev-list", "--count", f"{a}..{b}"))
        files = [{"filename": f, "patch": git("diff", fork, b, "--", f).partition("\n@@")[2]}
                 for f in git("diff", "--no-renames", "--name-only", fork, b).splitlines()]
        return {"status": "ahead" if ahead else "identical", "ahead_by": ahead,
                "merge_base_commit": {"sha": fork}, "files": files}
    rows = lambda sha: (line.split(None, 3) for line in git("ls-tree", "-r", sha).splitlines())
    for name, answer in {"compare": compare, "text": lambda _, entry: git("cat-file", "blob", entry[1]) + "\n",
                         "tree": lambda _, sha: {path: (mode, blob) for mode, _k, blob, path in rows(sha)},
                         "ask": lambda *_: json.dumps({"headRefOid": git("rev-parse", "HEAD")})}.items():
        monkeypatch.setattr(gate["Hub"], name, answer)
    return gate["road"](str(PR), str(repo))


def _ordered(tmp_path, change=None):
    """A tiny change after the first call: its order is committed, and nobody has read that commit."""
    repo, payload = _setup(tmp_path, change or _long(18))
    env, code, hook = _said(repo, tmp_path), _git(repo, "rev-parse", "HEAD"), _no_commits(repo)
    r, _ = _road(repo, "tiny", payload, env)
    assert r.returncode == 75, "the same command finishes a failed commit too"
    assert 0 <= r.stdout.find("KIPI_REVIEW_LIGHT=0") < r.stdout.find("[split]"), "said after the long work"
    hook.unlink()
    r, out = _road(repo, "tiny", payload, env)
    assert r.returncode == 2 and "next" in out, r.stdout + r.stderr
    assert _git(repo, "rev-parse", "HEAD~1") == code and _git(repo, "status", "--porcelain") == ""
    assert _git(repo, "show", "--name-only", "--format=", "HEAD") == ORDER
    return repo, payload, env, out


def test_tiny_commits_the_order_before_the_review_and_seals_after_it(tmp_path, monkeypatch):
    repo, payload, old, first = _ordered(tmp_path)
    ordered = _git(repo, "rev-parse", "HEAD")
    assert first["next"] == (f"git -C {repo} push origin HEAD && KIPI_REVIEW_LIGHT=0 bash q-system/.q-system/scripts/"
                             f"pr-review-agent.sh {PR} --repo {repo} --issue ASK-999 --post")
    r, out = _road(repo, "tiny", payload, old)   # only the commit before the order was read
    assert r.returncode == 2 and out["next"] == first["next"], r.stdout + r.stderr
    r, out = _road(repo, "tiny", payload, _said(repo, tmp_path, "pending"))
    assert r.returncode == 2 and "next" not in out, "a review that runs is not started again"
    r, out = _road(repo, "tiny", payload, _said(repo, tmp_path, desc="light lane, size S, no model review: APPROVE"))
    assert r.returncode == 2 and "KIPI_REVIEW_LIGHT=0" in out["next"] and "[verify]" not in r.stdout, r.stdout
    assert _git(repo, "rev-parse", "HEAD") == ordered
    env = _said(repo, tmp_path)
    r, out = _road(repo, "tiny", payload, env)
    assert r.returncode == 0, r.stdout + r.stderr
    _is_sealed(repo, ordered)
    assert _judged(repo, monkeypatch)[0] == 0, _judged(repo, monkeypatch)
    sealed = _git(repo, "rev-parse", "HEAD")
    r, out = _road(repo, "tiny", payload, env)
    assert r.returncode == 2 and "closed" in out["why"], r.stdout + r.stderr
    assert _git(repo, "rev-parse", "HEAD") == sealed and _git(repo, "status", "--porcelain") == ""


def test_the_road_judge_does_not_take_an_order_written_after_the_review(tmp_path, monkeypatch):
    repo = _verified(tmp_path)
    assert _road(repo, "seal", env=_said(repo, tmp_path))[0].returncode == 0
    code, line = _judged(repo, monkeypatch)
    assert code == 2 and "changed after the review" in line, line


def test_tiny_checks_a_repair_again_before_it_asks_for_the_next_review(tmp_path):
    repo, payload, old, _ = _ordered(tmp_path)
    _commit(repo, {"scripts/tool.py": TOOL.replace("42", "41")})
    r, out = _road(repo, "tiny", payload, old)
    assert r.returncode == 3 and "verify" in out["why"], r.stdout + r.stderr
    _commit(repo, {"scripts/tool.py": TOOL + "X = 2\n"})
    r, out = _road(repo, "tiny", payload, old)
    assert r.returncode == 2 and "next" in out, r.stdout + r.stderr
    _commit(repo, {"scripts/helper.py": "A = 1\n"})
    r, out = _road(repo, "tiny", payload, old)
    assert r.returncode == 3 and "scripts/helper.py" in out["why"], "a review is asked for a file outside the order"


def test_tiny_goes_on_with_its_committed_order_in_a_new_tree(tmp_path):
    repo, payload, _, _ = _ordered(tmp_path)
    ordered = _git(repo, "rev-parse", "HEAD")
    prd_road.issue_runner.Paths(repo).state_path.unlink()
    r, _ = _road(repo, "tiny", payload, _said(repo, tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    _is_sealed(repo, ordered)


def test_tiny_does_not_seal_allowed_files_that_the_review_did_not_see(tmp_path):
    repo, payload, _, _ = _ordered(tmp_path)
    spec, ordered = repo / ORDER, _git(repo, "rev-parse", "HEAD")
    spec.write_text(spec.read_text().replace("allowed_files:\n", "allowed_files:\n  - README.md\n"))
    r, out = _road(repo, "tiny", payload, _said(repo, tmp_path))
    assert r.returncode == 2 and "next" in out, r.stdout + r.stderr
    assert _git(repo, "rev-parse", "HEAD~1") == ordered and "status: in-progress" in spec.read_text()


def test_a_change_that_grew_out_of_tiny_goes_on_as_a_normal_order(tmp_path):
    repo, payload, _, _ = _ordered(tmp_path)
    _commit(repo, _long(21))
    grown = _git(repo, "rev-parse", "HEAD")
    r, out = _road(repo, "tiny", payload, _said(repo, tmp_path))
    assert r.returncode == 3 and "21 changed lines" in out["why"], r.stdout + r.stderr
    assert "verify ASK-999 --order ASK-999" in out["next"] and _git(repo, "rev-parse", "HEAD") == grown
    assert "before the review" in out["why"] and _road(repo, "verify")[0].returncode == 0
    prd_road.issue_runner.Paths(repo).state_path.unlink()   # a new tree holds no loaded order
    r, out = _road(repo, "tiny", payload, _said(repo, tmp_path))
    assert "open ASK-999 --order ASK-999" in out["next"], out


def test_tiny_still_refuses_an_edit_of_the_checks_in_an_order_of_main(tmp_path):
    repo, payload, _, _ = _ordered(tmp_path)
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    spec = (repo / ORDER).read_text()
    _commit(repo, {ORDER: spec.replace("required_checks:\n", "required_checks: \n"), "scripts/tool.py": TOOL})
    r, out = _road(repo, "tiny", payload, _said(repo, tmp_path))
    assert r.returncode == 3 and "required_checks" in out["why"], r.stdout + r.stderr


@pytest.mark.parametrize("change, why", [
    (_long(21), "21 changed lines"),
    ({**CHANGE, "requirements.txt": "x\n"}, "requirements.txt"),                    # sizes as L
    ({**CHANGE, "scripts/billing.py": "A = 1\n"}, "billing"),                       # a risk class
    ({**CHANGE, ".prd-os/gates.jsonl": "{}\n"}, "required check"),                   # a trigger
    ({**CHANGE, "scripts/other.py": "# the scar of ASK-1\n"}, "scar comment"),
    (CHANGE, "is a revert"),
    (CHANGE, "could not classify"),
    ({}, "no change")])
def test_tiny_refuses_a_change_that_is_not_tiny_and_writes_no_order(tmp_path, change, why):
    repo, payload = _setup(tmp_path, change)
    if why == "is a revert":
        _git(repo, "commit", "-q", "--amend", "-m", 'Revert "the answer"')
    env = _said(repo, tmp_path)
    if why.startswith("could not"):   # no answer about the risk is not the ticket's fault
        env["KIPI_SIZE_CLASSIFIER"] = str(tmp_path / "change-size.py")
        (tmp_path / "change-size.py").write_text((DSSE.parents[2] / "q-system/.q-system/scripts/change-size.py").read_text())
    r, out = _road(repo, "tiny", payload, env)
    assert r.returncode == (75 if why.startswith("could not") else 3) and why in out["why"], r.stdout + r.stderr
    assert not (repo / ".prd-os/issues/ASK-999.md").exists()


# --- the answers travel with the branch (ASK-3829) ---------------------------------------
# PR 1894, 2026-12-29: refused twice, six findings answered, approved, and pr-owner.py closed it from its
# own tree, without one answer. The severities are the real ones, the texts are not: this repository is public.

RECORD = ".prd-os/reviews/ASK-999-answers.json"
ROUNDS = [["major|a sealed change is sealed again|scripts/tool.py:1", "major|a read that never ran counts|scripts/tool.py:2",
           "major|a young change crashes the wait|scripts/tool.py:1", "minor|a second read starts|scripts/tool.py:2"],
          ["major|a close by hand is not seen|scripts/tool.py:1", "minor|a stopped read counts|scripts/tool.py:2"]]


def _finding(repo, *args):
    return _run(repo, DSSE / "issue_findings.py", *args, env_extra={"CLAUDE_PROJECT_DIR": str(repo)})


def _answer(repo, n, how="rejected", order="ASK-999"):
    more = ["--search", r"return \d+", "--place", "scripts/tool.py:2=fixed: this is the repair"] if how == "accepted" else []
    r = _finding(repo, "set-disposition", order, f"finding-{n}", how, "--rationale", f"repaired in part {n}", *more)
    assert r.returncode == 0, r.stderr


def _keep(repo, message="the answers"):
    _git(repo, "add", "-A"); _git(repo, "commit", "-q", "-m", message)


def _reviewed(repo, tmp_path, rounds, state="success", body=CLEAN.replace("Findings: 0", "Findings: 1")):
    """GitHub holds the counts of this review, and this machine the texts of every round so far."""
    env = _said(repo, tmp_path, state, body)
    for old in (tmp_path / "pr-reviews").iterdir(): old.unlink()
    for n, rows in enumerate(ROUNDS[:rounds]):
        (tmp_path / f"pr-reviews/{REPO.replace('/', '_')}__pr-{PR}-2026111{n}-000000.md").write_text(
            "FINDINGS:\n" + "\n".join(rows) + "\nEND FINDINGS\n")
    return env


def _refuse(repo, tmp_path, rnd):
    """The reviewer refuses the head, and the repairing tree reads why."""
    env = _reviewed(repo, tmp_path, rnd + 1, "failure", CHANGES_BODY)
    r = _run(repo, DSSE / "issue_runner.py", "import-review", "--pr", str(PR), "--repo", REPO, env_extra=env)
    assert r.returncode == 2 and "answer each one" in r.stderr, r.stdout + r.stderr


def _repaired(tmp_path, rounds=1):
    repo = _verified(tmp_path)
    (box := tmp_path / "box").mkdir()
    (box / "active-issue.json").write_bytes((repo / ".claude/state/active-issue.json").read_bytes())
    with (repo / ".git/info/exclude").open("a") as f: f.write("*-findings.jsonl\n")   # the real repository ignores it
    _keep(repo, "the order")
    for rnd in range(rounds):
        _refuse(repo, tmp_path, rnd)
        _commit(repo, {"scripts/tool.py": TOOL + f"# repair {rnd}\n"})
        for n in range(1, 1 + sum(map(len, ROUNDS[:rnd + 1]))): _answer(repo, n, "accepted" if n == 1 else "rejected")
        _keep(repo)
    return repo, box


def _close(repo, box, tmp_path, rounds=1):
    """What pr-owner.py seal_an_order does: a fresh tree at the approved head, and its own box. No box: the repair's tree."""
    env, tree = _reviewed(repo, tmp_path, rounds), tmp_path / "second" if box else repo
    if box: _git(repo, "worktree", "add", "-q", "--detach", str(tree), "HEAD")
    assert _road(tree, "verify", box=box)[0].returncode == 0
    return tree, *_road(tree, "seal", env=env, box=box)


@pytest.mark.parametrize("rounds", [1, 2])
def test_an_answer_reaches_the_close_in_another_tree(tmp_path, rounds):
    repo, box = _repaired(tmp_path, rounds)
    tree, r, out = _close(repo, box, tmp_path, rounds)
    assert r.returncode == 0 and out["decided"] == [], r.stdout + r.stderr
    assert RECORD not in _is_sealed(tree, _git(repo, "rev-parse", "HEAD")), "the close may not write what the reviewer read"
    kept = json.loads(said := _git(repo, "show", f"HEAD:{RECORD}"))
    assert len([a for a in kept["answers"] if len(a["review"]) == 40]) == sum(map(len, ROUNDS[:rounds]))
    assert not [row for rnd in ROUNDS for row in rnd if row.split("|")[1] in said], "a finding's text is not public"


@pytest.mark.parametrize("changed", [False, True], ids=["its places are as they were", "a place changed"])
@pytest.mark.parametrize("kept", [True, False], ids=["same machine", "only the branch"])
def test_the_next_order_takes_the_answers_of_the_first_one_over(tmp_path, kept, changed):
    """Closed, then a repair opened -again-2, which asked for every old finding again: 10 builds, no merge (ASK-3829)."""
    repo, box = _repaired(tmp_path)
    tree, r, _ = _close(repo, None, tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    _commit(repo, {"tests/test_tool.py": CHANGE["tests/test_tool.py"] + "\n\ndef test_repair():\n    assert tool.answer() > 0\n",
                   **({"scripts/tool.py": TOOL + "# repair 0\n# and more\n"} if changed else {})})
    if not kept: next(repo.glob(".prd-os/**/ASK-999-findings.jsonl")).unlink()
    if kept and not changed:   # the first order's change is on main: the next part of the ticket owes it no answer
        main = _git(repo, "rev-parse", "origin/main")
        _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD~1")
        prd_road.issue_runner.issue_findings.take_over(repo, "ASK-999-again-2")
        assert not list(repo.glob(".prd-os/**/ASK-999-again-2-findings.jsonl"))
        _git(repo, "update-ref", "refs/remotes/origin/main", main)
    more = ("--order", "ASK-999-again-2")
    assert _road(repo, "open", tmp_path / "linear.json", more=more)[0].returncode == 0
    due = [f["id"] for f in json.loads(_finding(repo, "unready", "ASK-999-again-2").stdout)]
    assert due == (["finding-1"] if changed else []), "asked before the push, and only for what changed"
    if changed:
        _answer(repo, 1, "accepted", "ASK-999-again-2")
        _keep(repo)
    assert _road(repo, "verify", more=more)[0].returncode == 0
    r, _ = _road(repo, "seal", env=_reviewed(repo, tmp_path, 1), more=more)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("name", ["main", "master"])
def test_an_open_order_in_a_new_checkout_still_asks_for_its_answers(tmp_path, name):
    repo, _ = _repaired(tmp_path)
    if name != "main": _only_master(repo)
    next(repo.glob(".prd-os/**/ASK-999-findings.jsonl")).unlink()
    _commit(repo, {"scripts/tool.py": TOOL + "# repair again\n"})
    prd_road.issue_runner.issue_findings.take_over(repo, "ASK-999")
    ids = lambda verb: [f["id"] for f in json.loads(_finding(repo, verb, "ASK-999").stdout)]
    assert (ids("unready"), len(ids("list"))) == (["finding-1"], len(ROUNDS[0]))
    _refuse(repo, tmp_path, 1)
    assert len(ids("list")) == len(ROUNDS[0]) + len(ROUNDS[1]), "a finding that is there is not read in again"


@pytest.mark.parametrize("harm", ["missing", "another finding", "another review", "not json", "not committed"])
def test_a_finding_without_its_own_answer_refuses_the_close_and_is_named(tmp_path, harm):
    repo, box = _repaired(tmp_path)
    kept = json.loads((repo / RECORD).read_text())
    two = next(a for a in kept["answers"] if a["id"] == "finding-2")
    if harm == "missing": kept["answers"].remove(two)
    if harm == "another finding": two["finding"] = next(a["finding"] for a in kept["answers"] if a["id"] == "finding-3")
    if harm == "another review": two["review"] = "a" * 40
    (repo / RECORD).write_text("{" if harm == "not json" else json.dumps(kept))
    if harm == "not committed": (repo / RECORD).unlink()
    _keep(repo)
    _, r, out = _close(repo, box if harm != "not committed" else None, tmp_path)
    assert r.returncode == 3 and "finding-2 (major, scripts/tool.py)" in out["why"], r.stdout + r.stderr
    assert "next repair run" in out["why"] and RECORD in out["why"]
    assert ("finding-3" in out["why"]) is (harm in ("not json", "another finding", "not committed")), out["why"]


def test_an_answer_changed_after_the_approval_is_not_taken(tmp_path):
    repo, box = _repaired(tmp_path)
    read = _git(repo, "rev-parse", "HEAD")
    _finding(repo, "set-disposition", "ASK-999", "finding-2", "rejected", "--rationale", "said after the approval")
    _road(repo, "verify")   # the tree of the repair itself: its ledger holds the late answer
    r, _ = _road(repo, "seal", env=_reviewed(repo, tmp_path, 1))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "repaired in part 2" in _finding(repo, "list", "ASK-999").stdout
    delta = [sys.executable, str(DSSE.parents[2] / "q-system/.q-system/scripts/order-close-delta.py"), str(repo), read]
    assert subprocess.run([*delta, "HEAD"], capture_output=True, text=True).stdout == "order-close ASK-999\n"
    _keep(repo, "the late answer")   # committed, it is a change that nobody read
    assert "is not part of a close" in subprocess.run([*delta, "HEAD"], capture_output=True, text=True).stdout


def test_the_push_check_names_an_answer_that_is_not_committed_or_not_of_this_code(tmp_path):
    repo, _ = _repaired(tmp_path)
    ask = lambda: json.loads(_finding(repo, "unready", "ASK-999").stdout)
    _commit(repo, {"scripts/tool.py": TOOL + "# repair again\n"})
    assert [f["id"] for f in ask()] == ["finding-1"], "its line is in a file that changed"
    _answer(repo, 1, "accepted")
    assert [f["id"] for f in ask()] == ["finding-1"], "answered, and not committed"
    _keep(repo)
    with next(repo.glob(".prd-os/**/ASK-999-findings.jsonl")).open("a") as f:   # as /issue-review adds one
        f.write(json.dumps({**_ledger(repo)["minor"], "id": "finding-5", "body": "b", "review": None}) + "\n")
    _answer(repo, 5)
    assert ask() == [], "a finding from no review of the pull request is never asked for elsewhere"
