"""ASK-3829: the fourth receipt, `ran`. A spec that declares a run step cannot close on a merge.

verify, review and triage prove the build. Nothing in code proved the merged thing was ever
run where it is used, so BUILT was read as done. The receipt is written only by the verb that
ran the declared command, and the proof of the deployed path is computed, never typed: the
checkout's HEAD contains the PR's merge commit and is itself on origin/main.
"""
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

DSSE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("_run_fixtures", DSSE / "test_worker_ticket_road.py")
_rd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_rd)
_issue, _state, _git, _commit, _repo = _rd._issue, _rd._state, _rd._git, _rd._commit, _rd._repo

STEP = "python3 -c \"print('walked 1 of 1')\""
FAKE_GH = '''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
if a[:2] == ["pr", "view"]:
    print(json.dumps(json.load(open(os.environ["GH_FIXTURE"]))))
    sys.exit(0)
sys.exit("fake gh: unexpected " + " ".join(a))
'''


@pytest.fixture(autouse=True)
def _no_worker_env(monkeypatch):
    for name in ("KIPI_SIZE_CLASSIFIER", "KIPI_VERIFY_BUDGET_S"):
        monkeypatch.delenv(name, raising=False)


def _declare(repo: Path, step: str) -> None:
    spec = repo / ".prd-os/issues/probe-1.md"
    spec.write_text(spec.read_text().replace(
        "disallowed_files:", f"run_step: {json.dumps(step)}\ndisallowed_files:", 1))
    assert "run_step:" in spec.read_text()
    assert _issue(repo, "amend", "--reason", "declare the run step").returncode == 0


def _world(tmp_path: Path, step=STEP, merged=True):
    """An issue repo whose change is squash-merged to main, and a second checkout of main."""
    repo = _repo(tmp_path, {"README.md": "hi\n", ".gitignore": ".claude/\n"}, ["README.md"],
                 "python3 -c \"print('ok')\"")
    if step:
        _declare(repo, step)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "issue change")
    head = _git(repo, "rev-parse", "HEAD")
    deployed = tmp_path / "deployed"
    _git(tmp_path, "clone", "-q", str(repo), str(deployed))
    for k, v in (("user.email", "t@t.co"), ("user.name", "t")):
        _git(deployed, "config", k, v)
    if merged:
        _git(deployed, "commit", "-q", "--allow-empty", "-m", "squash of the issue")
    merge = _git(deployed, "rev-parse", "HEAD")
    _git(deployed, "update-ref", "refs/remotes/origin/main", "HEAD")
    # The real remote's default is main; a clone of a scratch repo inherits this machine's.
    _git(deployed, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    fixture = tmp_path / "gh.json"
    fixture.write_text(json.dumps({"state": "MERGED", "headRefOid": head,
                                   "mergeCommit": {"oid": merge}}))
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "gh").write_text(FAKE_GH)
    (bindir / "gh").chmod(0o755)
    import os
    env = {"GH_FIXTURE": str(fixture), "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}"}
    return repo, deployed, fixture, env


def _step(repo, deployed, env):
    return _issue(repo, "run-step", "--pr", "7", "--repo", "owner/name",
                  "--checkout", str(deployed), env_extra=env)


def _ready(repo: Path) -> None:
    assert _issue(repo, "verify").returncode == 0
    for k in ("standard", "adversarial"):
        assert _issue(repo, "record-review", k).returncode == 0
        art = repo.parent / f"{k}.md"
        art.write_text("ran, found nothing\n")
        assert _issue(repo, "complete-review", k, "--verdict", "approve",
                      "--evidence-file", str(art)).returncode == 0
    assert _issue(repo, "triage").returncode == 0
    spec = repo / ".prd-os/issues/probe-1.md"
    spec.write_text(spec.read_text().replace("- [ ]", "- [x]"))


def test_close_refuses_a_declared_step_nobody_ran_then_closes_on_the_receipt(tmp_path):
    repo, deployed, _, env = _world(tmp_path)
    _ready(repo)
    r = _issue(repo, "close")
    assert r.returncode == 2 and "ran receipt missing" in r.stderr, r.stdout + r.stderr
    r = _step(repo, deployed, env)
    assert r.returncode == 0, r.stdout + r.stderr
    out = json.loads(r.stdout)
    assert Path(out["output_path"]).read_text().strip() == "walked 1 of 1"
    r = _issue(repo, "close")
    assert r.returncode == 0, r.stdout + r.stderr
    closed = json.loads(r.stdout)
    assert closed["run"].startswith("exit 0 in ")
    row = json.loads((repo / closed["receipt"]).read_text())["ran_evidence"]
    assert row["command"] == STEP and row["exit_code"] == 0
    # The row is committed to a public repo, whose gate refuses an absolute path.
    assert row["checkout"] == "/".join(deployed.resolve().parts[-2:])
    assert "output_path" not in row
    assert _state(repo).get("issue_id") is None
    assert row["checkout_head"] == _git(deployed, "rev-parse", "HEAD")
    assert len(row["output_sha256"]) == 64


def test_a_failing_step_writes_no_receipt_and_keeps_its_output(tmp_path):
    repo, deployed, _, env = _world(tmp_path, step="python3 -c \"import sys; print('3 of 9'); sys.exit(4)\"")
    r = _step(repo, deployed, env)
    assert r.returncode == 2 and "exit 4" in r.stderr and "3 of 9" in r.stderr
    assert not _state(repo)["receipts"].get("ran")


def test_the_deployed_path_is_proved_not_named(tmp_path):
    repo, deployed, fixture, env = _world(tmp_path)
    good = json.loads(fixture.read_text())

    def refused(why):
        r = _step(repo, deployed, env)
        assert r.returncode == 2 and why in r.stderr, (why, r.stdout + r.stderr)
        assert not _state(repo)["receipts"].get("ran")
    fixture.write_text(json.dumps({**good, "state": "OPEN", "mergeCommit": None}))
    refused("not merged")
    fixture.write_text(json.dumps({**good, "mergeCommit": {"oid": "f" * 40}}))
    refused("does not hold the merge commit")
    fixture.write_text(json.dumps({**good, "headRefOid": "e" * 40}))
    refused("not this issue's commit")
    fixture.write_text(json.dumps(good))
    _git(deployed, "commit", "-q", "--allow-empty", "-m", "local only")
    refused("not on origin/main")
    _git(deployed, "update-ref", "refs/remotes/origin/main", "HEAD")
    (deployed / "README.md").write_text("edited\n")
    refused("modified tracked files")
    r = _step(repo, repo, env)
    assert r.returncode == 2 and "issue's own tree" in r.stderr


def test_an_edited_run_receipt_does_not_close(tmp_path):
    repo, deployed, _, env = _world(tmp_path)
    _ready(repo)
    assert _step(repo, deployed, env).returncode == 0
    p = repo / ".claude/state/active-issue.json"
    st = json.loads(p.read_text())
    st["ran_evidence"]["output_sha256"] = "0" * 64
    p.write_text(json.dumps(st))
    r = _issue(repo, "close")
    assert r.returncode == 2 and "ran" in r.stderr and "run-step" in r.stderr


def test_code_committed_after_the_run_needs_a_new_run(tmp_path):
    repo, deployed, _, env = _world(tmp_path)
    assert _step(repo, deployed, env).returncode == 0
    (repo / "README.md").write_text("changed after the run\n")
    _git(repo, "commit", "-qam", "late change")
    _ready(repo)
    r = _issue(repo, "close")
    assert r.returncode == 2 and "after the run step" in r.stderr, r.stdout + r.stderr


def test_mark_cannot_write_the_run_receipt_and_amend_clears_it(tmp_path):
    repo, deployed, _, env = _world(tmp_path)
    r = _issue(repo, "mark", "ran")
    assert r.returncode != 0 and not _state(repo)["receipts"].get("ran")
    assert _step(repo, deployed, env).returncode == 0
    assert _state(repo)["receipts"]["ran"]
    assert _issue(repo, "amend", "--reason", "scope").returncode == 0
    assert not _state(repo)["receipts"].get("ran")


def test_a_spec_with_no_run_step_closes_as_before_and_says_so(tmp_path):
    repo, _, _, env = _world(tmp_path, step=None)
    r = _issue(repo, "run-step", "--pr", "7", "--repo", "owner/name", env_extra=env)
    assert r.returncode == 2 and "declares no run_step" in r.stderr
    _ready(repo)
    r = _issue(repo, "close")
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(r.stdout)["run"].startswith("not declared")


# --- new_files: a new file and a typo are told apart ------------------------------------


def _new_files(repo: Path, allowed: str, new: str) -> None:
    spec = repo / ".prd-os/issues/probe-1.md"
    spec.write_text(spec.read_text().replace(
        "  - README.md\n", f"  - README.md\n  - {allowed}\n", 1).replace(
        "disallowed_files:", f"new_files:\n  - {new}\ndisallowed_files:", 1))


def test_scope_refuses_an_unmarked_missing_file_and_takes_a_marked_one(tmp_path):
    repo, *_ = _world(tmp_path, step=None)
    _new_files(repo, "scripts/tol.py", "scripts/tool.py")
    r = _issue(repo, "amend", "--reason", "typo")
    assert r.returncode == 2
    assert "scripts/tol.py" in r.stderr and "new_files" in r.stderr
    spec = repo / ".prd-os/issues/probe-1.md"
    spec.write_text(spec.read_text().replace("scripts/tol.py", "scripts/tool.py"))
    assert _issue(repo, "amend", "--reason", "fixed").returncode == 0
    assert _state(repo)["new_files"] == ["scripts/tool.py"]


def test_a_new_file_outside_allowed_files_is_refused(tmp_path):
    repo, *_ = _world(tmp_path, step=None)
    _new_files(repo, "README.md", "scripts/other.py")
    r = _issue(repo, "amend", "--reason", "x")
    assert r.returncode == 2 and "scripts/other.py" in r.stderr


def test_a_spec_without_the_key_keeps_todays_scope_rule(tmp_path):
    repo, *_ = _world(tmp_path, step=None)
    spec = repo / ".prd-os/issues/probe-1.md"
    spec.write_text(spec.read_text().replace("  - README.md\n", "  - README.md\n  - not/there.py\n", 1))
    assert _issue(repo, "amend", "--reason", "x").returncode == 0
