"""ASK-3829: the fourth receipt, `ran`. A spec that declares a run step cannot close on a merge.

verify, review and triage prove the build. Nothing in code proved the merged thing was ever
run where it is used, so BUILT was read as done. The receipt is written only by the verb that
ran the declared command, and the proof of the deployed path is computed, never typed: the
checkout's HEAD contains the PR's merge commit and is itself on origin/main.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

DSSE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("_run_fixtures", DSSE / "test_worker_ticket_road.py")
_rd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_rd)
_issue, _state, _git, _commit, _repo = _rd._issue, _rd._state, _rd._git, _rd._commit, _rd._repo

_ir = importlib.util.spec_from_file_location("_runner_under_test", DSSE / "issue_runner.py")
ir = importlib.util.module_from_spec(_ir)
_ir.loader.exec_module(ir)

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


_BUILT: dict = {}
# A copy must not meet git's background maintenance and its lock file (ASK-8288).
os.environ.update(GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="maintenance.auto", GIT_CONFIG_VALUE_0="false",
                  GIT_CONFIG_KEY_1="gc.auto", GIT_CONFIG_VALUE_1="0")


def _built(key, make) -> Path:
    """The one repo of this key. `make(folder)` builds it; the folder goes when the run ends."""
    if key not in _BUILT:
        home = tempfile.TemporaryDirectory()
        repo = make(Path(home.name).resolve())
        # A path of the shared repo in its own files would let a test work on it by accident.
        assert not [f for f in repo.rglob("*") if f.is_file() and str(repo).encode() in f.read_bytes()]
        _BUILT[key] = (home, repo)
    return _BUILT[key][1]


def _copy(repo: Path, folder: Path) -> Path:
    return Path(shutil.copytree(repo, folder / "repo", symlinks=True))


def test_git_keeps_no_background_lock_in_a_folder_these_tests_copy(tmp_path):
    """A copy is red when git's own upkeep takes its lock file away halfway (ASK-8288)."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    got = [subprocess.run(["git", "-C", str(tmp_path), "config", "--get", key], capture_output=True,
                          text=True).stdout.strip() for key in ("maintenance.auto", "gc.auto")]
    assert got == ["false", "0"]


def _order(tmp_path: Path, step) -> Path:
    """A private copy of the approved order with this run step.

    Built once, and once more per step. Each test built its own, 13 of its 22 seconds, and at load
    70 this file took 504 s: five passes no longer fit verify's budget (2026-12-23).
    """
    def approved(folder: Path) -> Path:
        return _repo(folder, {"README.md": "hi\n", ".gitignore": ".claude/\n"}, ["README.md"],
                     "python3 -c \"print('ok')\"")

    def with_step(folder: Path) -> Path:
        repo = _copy(_built("approved", approved), folder)
        if step:
            _declare(repo, step)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "--allow-empty", "-m", "issue change")
        return repo

    return _copy(_built(("step", step), with_step), tmp_path)


def _world(tmp_path: Path, step=STEP, merged=True):
    """An issue repo whose change is squash-merged to main, and a second checkout of main."""
    repo = _order(tmp_path, step)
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


def test_close_on_the_ran_receipt_names_the_run(tmp_path):
    repo, deployed, _, env = _world(tmp_path)
    _ready(repo)
    r = _step(repo, deployed, env)
    assert r.returncode == 0, r.stdout + r.stderr
    out = json.loads(r.stdout)
    assert Path(out["output_path"]).read_text().strip() == "walked 1 of 1"
    r = _issue(repo, "close")
    assert r.returncode == 0, r.stdout + r.stderr
    closed = json.loads(r.stdout)
    assert closed["run"].startswith("exit 0 in ")
    row = json.loads((repo / closed["receipt"]).read_text())
    assert "after_the_merge" not in row
    row = row["ran_evidence"]
    assert row["command"] == STEP and row["exit_code"] == 0
    # The row is committed to a public repo, whose gate refuses an absolute path.
    assert row["checkout"] == "/".join(deployed.resolve().parts[-2:])
    assert "output_path" not in row
    assert _state(repo).get("issue_id") is None
    assert row["checkout_head"] == _git(deployed, "rev-parse", "HEAD")
    assert len(row["output_sha256"]) == 64


# The run steps of the four orders that were open on 2026-12-23, word for word. None can run before
# its merge, and the merge gate refused each PR until it had run (ASK-4947).
REAL_STEPS = json.loads(r"""
{
 "ASK-7444": "grep -c 'pullRequest(number:$_n){number headRefName state title}' q-system/.q-system/scripts/pr-review-agent.sh",
 "ASK-7719": "gh run list --workflow validate.yml --branch main --limit 1 --json conclusion,databaseId",
 "ASK-7854": "python3 q-system/.q-system/scripts/pipefail-grep-lint.py --repo-root . && for i in $(seq 20); do bash q-system/.q-system/scripts/test/test-kipi-update-safety.sh >/dev/null || exit 1; echo \"run $i ok\"; done",
 "ASK-7886": "gh api \"repos/assafkip/kipi-system/actions/runs/$(gh run list --repo assafkip/kipi-system --workflow gates.yml --branch main --status completed --limit 1 --json databaseId -q '.[0].databaseId')/jobs\" --jq '[.jobs[]|select(.name==\"gates\").steps[]|select(.name|test(\"^(Coverage|Capability|q-system|Skeleton|prd-os)\"))|.conclusion]|if length==5 and all(.==\"success\") then \"PASS\" else error(\"not green in all 5\") end'"
}
""")


def _declared(repo: Path, step: str) -> Path:
    spec = repo / ".prd-os/issues/probe-1.md"
    spec.write_text(spec.read_text().replace(
        "disallowed_files:", f"run_step: {json.dumps(step)}\ndisallowed_files:", 1))
    return spec


def _edit_state(repo: Path, change) -> None:
    p = repo / ".claude/state/active-issue.json"
    st = json.loads(p.read_text())
    change(st)
    p.write_text(json.dumps(st))


def test_the_four_open_orders_have_a_step_the_runner_takes():
    assert len(REAL_STEPS) == 4
    for step in REAL_STEPS.values():
        assert ir._run_step_problem({"run_step": json.dumps(step)}) is None, step
        assert ir._run_step({"run_step": json.dumps(step)}) == step
    for step in ("grep -c 'x' ~/.config/kipi/dispatch.log", "python3 /Users/someone/x.py", "cat '/tmp/x'"):
        assert "absolute or home path" in ir._run_step_problem({"run_step": json.dumps(step)}), step


def test_an_order_whose_run_needs_the_merge_closes_and_says_so(tmp_path):
    """The step with the most quotes of the four. No other receipt may be missing: PR 1550 on
    2026-12-23 had a run step and none of the three."""
    repo, *_ = _world(tmp_path, step=REAL_STEPS["ASK-7886"], merged=False)
    _ready(repo)
    for missing in ("verified", "reviewed", "findings_triaged"):
        had = _state(repo)["receipts"][missing]
        _edit_state(repo, lambda st: st["receipts"].update({missing: None}))
        r = _issue(repo, "close")
        assert r.returncode == 2 and missing in r.stderr, r.stdout + r.stderr
        assert "status: closed" not in (repo / ".prd-os/issues/probe-1.md").read_text()
        _edit_state(repo, lambda st: st["receipts"].update({missing: had}))
    r = _issue(repo, "close")
    assert r.returncode == 0, r.stdout + r.stderr
    closed = json.loads(r.stdout)
    assert closed["run"] == "after the merge: pending"
    row = json.loads((repo / closed["receipt"]).read_text())
    assert row["after_the_merge"] == "pending" and "ran_evidence" not in row
    assert "status: closed" in (repo / ".prd-os/issues/probe-1.md").read_text()


def test_a_run_that_was_red_is_not_pending(tmp_path):
    repo, deployed, _, env = _world(tmp_path, step="python3 -c \"import sys; sys.exit(4)\"")
    assert _step(repo, deployed, env).returncode == 2
    _ready(repo)
    r = _issue(repo, "close")
    assert r.returncode == 2 and "the run step failed" in r.stderr, r.stdout + r.stderr


def test_a_run_step_with_a_home_path_is_refused_before_the_merge(tmp_path):
    """ASK-7444 and ASK-7470 named ~/.config. The ledger's gate refuses such a command, so the
    proof could never be committed, and that showed only after the merge."""
    repo, *_ = _world(tmp_path, step=None)
    _ready(repo)
    step = "grep -c x ~/.config/kipi/dispatch.log"
    _declared(repo, step)
    r = _issue(repo, "amend", "--reason", "declare the run step")
    assert r.returncode == 2 and "absolute or home path" in r.stderr, r.stdout + r.stderr
    # An order loaded before this rule already holds the step. With a run on record the close would
    # write the command into the public ledger.
    _edit_state(repo, lambda st: st.update({"run_step_snapshot": step}))
    _edit_state(repo, lambda st: st["receipts"].update({"ran": "2026-12-23T00:00:00Z"}))
    r = _issue(repo, "close")
    assert r.returncode == 2 and "absolute or home path" in r.stderr, r.stdout + r.stderr


@pytest.mark.parametrize("step", [
    # ASK-7844 and ASK-7822, in progress on 2026-12-24, word for word up to their first command.
    "printf 'a/b.py\\n' > /tmp/road08a-code.txt && python3 tool.py",
    "python3 q-system/.q-system/scripts/weekly-improve.py > /tmp/kipi-weekly-improve-check.txt; echo PASS",
], ids=["ASK-7844", "ASK-7822"])
def test_an_order_in_progress_keeps_its_step(tmp_path, step):
    """PR 1595 round 5: `load` refused both, and neither lane could go on."""
    repo, *_ = _world(tmp_path, step=None)
    _declared(repo, step)
    spec = repo / ".prd-os/issues/probe-1.md"
    fresh = ("--state-dir", str(tmp_path / "fresh"), "load", "probe-1")
    assert "status: in-progress" in spec.read_text()
    r = _issue(repo, *fresh)
    assert r.returncode == 0, r.stdout + r.stderr
    text = spec.read_text()
    spec.write_text(text.replace("status: in-progress", "status: open", 1))
    r = _issue(repo, "--state-dir", str(tmp_path / "new"), "load", "probe-1")
    assert r.returncode == 2 and "absolute or home path" in r.stderr, r.stdout + r.stderr
    spec.write_text(text)
    # Amended for another reason it stays. Changed to another such path it is a new step.
    _edit_state(repo, lambda st: st.update({"run_step_snapshot": step}))
    r = _issue(repo, "amend", "--reason", "another file")
    assert r.returncode == 0, r.stdout + r.stderr
    _declared(repo, step + " > ~/out")
    r = _issue(repo, "amend", "--reason", "another step")
    assert r.returncode == 2 and "absolute or home path" in r.stderr, r.stdout + r.stderr
    _declared(repo, step)
    _ready(repo)
    r = _issue(repo, "close")
    assert r.returncode == 0 and json.loads(r.stdout)["run"] == "after the merge: pending", r.stdout + r.stderr


def test_the_home_path_rule_is_the_ledger_gates_rule():
    """Two copies on purpose: the gate runs at commit time without the plugin on its path."""
    gate = DSSE.parents[2] / "q-system/.q-system/scripts/receipts-ledger-check.py"
    rules = [[l for l in f.read_text().splitlines() if l.startswith("ABS_PATH_RE = ")]
             for f in (gate, DSSE / "issue_runner.py")]
    assert rules[0] and rules[0] == rules[1]


def test_a_failing_step_writes_no_receipt_and_keeps_its_output(tmp_path):
    repo, deployed, _, env = _world(tmp_path, step="python3 -c \"import sys; print('3 of 9'); sys.exit(4)\"")
    r = _step(repo, deployed, env)
    assert r.returncode == 2 and "exit 4" in r.stderr and "3 of 9" in r.stderr
    assert not _state(repo)["receipts"].get("ran")


def test_a_step_that_prints_fail_and_exits_zero_writes_no_receipt(tmp_path):
    """ASK-4947: three run steps printed FAIL and exited 0, and the `ran` receipt was written
    for a step that had failed. The exit code is not the verdict."""
    repo, deployed, _, env = _world(
        tmp_path, step="python3 -c \"print('FAIL: 3 of 9'); raise SystemExit(0)\"")
    r = _step(repo, deployed, env)
    assert r.returncode == 2 and "printed FAIL" in r.stderr, r.stdout + r.stderr
    assert "FAIL: 3 of 9" in r.stderr
    assert not _state(repo)["receipts"].get("ran")
    assert _state(repo).get("run_failed_at")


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
    r = _issue(repo, "run-step", "--pr", "7", "--repo", "owner/name", env_extra=env)
    assert r.returncode == 2 and "load <order>" in r.stderr
    assert _issue(repo, "load", "probe-1").returncode == 0   # what the message says to do
    r = _issue(repo, "run-step", "--pr", "7", "--repo", "owner/name", env_extra=env)
    assert r.returncode == 2 and "declares no run_step" in r.stderr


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


# --- ASK-4947 point 3: code outside allowed_files is still code to break -------------------


def test_a_break_outside_allowed_files_is_not_no_code_to_break(tmp_path):
    repo, *_ = _world(tmp_path, step=None)
    _edit_state(repo, lambda st: st.update({"allowed_files_snapshot": ["README.md"]}))
    # _world's change is README only, so put a real code file in the branch's diff.
    (repo / "scripts").mkdir(exist_ok=True)
    (repo / "scripts/other.py").write_text("def other():\n    return 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "code the order does not name")
    line, refusal = ir._break_line(ir.Paths(repo), _state(repo), {"rows": [], "reason": "no mutant run"})
    assert line == "not made"
    assert "scripts/other.py" in refusal
    assert "no code to break" not in refusal


def test_verify_refuses_code_only_outside_the_orders_file_list(tmp_path):
    repo = _repo(tmp_path, {"README.md": "# t\n"}, ["README.md"], "true")
    # Code that is already changed at approve is not the scope check's stray. It is still code
    # that no deliberate break ever exercises.
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    (repo / "scripts").mkdir(exist_ok=True)
    (repo / "scripts/other.py").write_text("def other():\n    return 1\n")
    assert _issue(repo, "load", "probe-1").returncode == 0
    assert _issue(repo, "approve").returncode == 0
    _edit_state(repo, lambda st: st.update({"work_order": "stated"}))
    r = _issue(repo, "verify")
    assert r.returncode == 2
    assert "scripts/other.py" in r.stderr
    assert "no code to break" not in r.stderr
