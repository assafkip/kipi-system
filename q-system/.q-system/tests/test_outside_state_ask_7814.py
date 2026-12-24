"""A test on state no commit can change is kept out of the commit door and run daily (ASK-7814).

The scar, 2026-12-22: test_model_call_sites.py read other repos' checkouts. One of them had
new call sites, so three finished kipi-system builds were refused for files their diffs
could not touch. Every tree here is a throwaway repo under tmp_path.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SYS = Path(__file__).resolve().parents[1]
OUTSIDE = '''import os
from pathlib import Path
import pytest
import mod_a


def test_own():
    assert mod_a.VALUE == 1


@pytest.mark.outside_state("reads a file outside the repo")
def test_other_repo():
    assert Path(__file__).resolve().parents[2].joinpath("other.txt").read_text() == "in step"
'''


def _git(repo, *a):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *a],
                   check=True, capture_output=True, env=env)


@pytest.fixture
def tree(tmp_path):
    repo = tmp_path / "repo"
    (repo / "q-system" / ".q-system").mkdir(parents=True)
    (repo / "suite").mkdir()
    for f in ("verify.sh", "verify_select.py"):
        shutil.copy(SYS / f, repo / "q-system" / ".q-system" / f)
    (repo / ".verify-suites").write_text("suite\n")
    (repo / "suite" / "mod_a.py").write_text("VALUE = 1\n")
    (repo / "suite" / "test_mod_a.py").write_text(OUTSIDE)
    (tmp_path / "other.txt").write_text("drifted")
    _git(tmp_path, "init", "-q", "-b", "main", str(repo))
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "fixture")
    return repo


def _commit_door(repo, value):
    (repo / "suite" / "mod_a.py").write_text(f"VALUE = {value}\n# touched\n")
    _git(repo, "add", "-A")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "KIPI_"))}
    env["KIPI_VERIFY_PYTHON"] = sys.executable
    return subprocess.run(["bash", "q-system/.q-system/verify.sh", "--staged"], cwd=repo,
                          env=env, capture_output=True, text=True, timeout=300)


def test_the_commit_door_does_not_grade_outside_state(tree):
    r = _commit_door(tree, 1)
    assert r.returncode == 0, r.stdout[-1500:]
    assert "1 selected" in r.stdout  # its own test file did run


def test_the_full_suite_fallback_does_not_grade_it_either(tree):
    # A selector that is missing sends the door to its other pytest line.
    (tree / "q-system" / ".q-system" / "verify_select.py").write_text("raise SystemExit(3)\n")
    r = _commit_door(tree, 1)
    assert r.returncode == 0, r.stdout[-1500:]
    assert "full suite" in r.stdout


def test_the_commit_door_still_refuses_the_repos_own_red_test(tree):
    r = _commit_door(tree, 2)
    assert r.returncode == 1 and "test_own" in r.stdout


@pytest.fixture
def fhd(monkeypatch):
    monkeypatch.setenv("KIPI_VERIFY_PYTHON", sys.executable)
    spec = importlib.util.spec_from_file_location("fhd_7814", SYS / "scripts" / "fleet-health-daily.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_daily_run_names_the_red_one_and_clears_when_it_is_in_step(tree, fhd):
    [f] = fhd.outside_state_findings([("repo", tree)])
    assert "suite/test_mod_a.py::test_other_repo" in f["body"] and "test_own" not in f["body"]
    (tree.parent / "other.txt").write_text("in step")
    assert fhd.outside_state_findings([("repo", tree)]) == []


def test_the_daily_run_also_runs_what_github_cannot(tree, fhd):
    (tree.parent / "other.txt").write_text("in step")
    (tree / "suite" / "test_mac.py").write_text(
        "import pytest\n\nneeds_mac = pytest.mark.mac_only('needs the Mac')\n\n\n"
        "@needs_mac\ndef test_on_the_mac():\n    assert False\n\n\ndef test_plain():\n    assert False\n")
    _git(tree, "add", "-A")
    assert fhd.outside_state_findings([("repo", tree)]) == [], "a tree that names no mark"
    (tree / ".tests-on-github").write_text("# check  suite  mark\nvalidate  suite  mac_only\n")
    [f] = fhd.outside_state_findings([("repo", tree)])
    assert "suite/test_mac.py::test_on_the_mac" in f["body"] and "test_plain" not in f["body"]


def test_a_daily_run_that_cannot_finish_is_never_clean(tree, fhd):
    (tree / "suite" / "mod_a.py").write_text("raise ValueError('broken import')\n")
    [f] = fhd.outside_state_findings([("repo", tree)])
    assert "did not finish: `suite/test_mod_a.py exit 2" in f["body"]


def test_a_tree_whose_tests_load_a_module_from_its_root_runs(tree, fhd):
    """Chief's plugin is `tests.chief_isolation`: run from the suite folder, all 19 files died at start."""
    (tree / "suite" / "plug.py").write_text("")
    (tree / "suite" / "pytest.ini").write_text("[pytest]\naddopts = -p suite.plug\n")
    (tree.parent / "other.txt").write_text("in step")
    assert fhd.outside_state_findings([("repo", tree)]) == []


def test_a_file_that_writes_no_report_does_not_end_the_run(tree, fhd):
    (tree.parent / "other.txt").write_text("in step")
    (tree / "suite" / "test_dies.py").write_text(
        "import os\nimport pytest\n\n\n@pytest.mark.outside_state('x')\ndef test_dies():\n    os._exit(1)\n")
    _git(tree, "add", "-A")
    [f] = fhd.outside_state_findings([("repo", tree)])
    assert "1 ran, 0 red" in f["body"] and "did not finish: `suite/test_dies.py exit 1" in f["body"]


def test_a_repo_runs_where_main_is_and_a_missing_checkout_is_a_finding(tree, fhd, tmp_path, monkeypatch):
    """Consulting's registered checkout was 153 commits behind and had no marks: 0 tests, clean report."""
    old = tmp_path / "old"
    (old / ".git").mkdir(parents=True)
    reg = tmp_path / "registry.json"
    reg.write_text(json.dumps({"instances": [{"name": "repo", "path": str(old)}, {"name": "other", "path": str(old)}]}))
    monkeypatch.setenv("KIPI_INSTANCE_REGISTRY", str(reg))
    monkeypatch.setattr(fhd, "RUN_TREES", {"repo": (str(tree), "", ""), "gone": (str(tmp_path / "gone"), "", "")})
    trees = dict(fhd._outside_state_trees())
    assert trees["repo"] == tree.resolve() and trees["other"] == old
    [f] = fhd.outside_state_findings([("gone", trees["gone"])])
    assert f["subject"] == "outside-state-gone" and "no Mac-only test of gone ran" in f["body"]
    assert f["linear"] == {"priority": 2, "labels": ["owner:sana"]} and "## Definition of Ready" in f["body"]


def test_a_repo_with_no_registry_row_gets_its_own_board_project(tree, fhd, tmp_path, monkeypatch):
    """With none, chief's ticket sent the worker to this repo's checkout (review of #1571)."""
    reg = tmp_path / "registry.json"
    reg.write_text('{"instances": [{"name": "ASK_AI_consultant", "path": "/x", "linear_project": "Board"}]}')
    monkeypatch.setenv("KIPI_INSTANCE_REGISTRY", str(reg))
    [f] = fhd.outside_state_findings([("chief", tree)])
    assert f["linear"]["project"] == "Chief"
    assert all(fhd._board_project(name) for name in fhd.RUN_TREES), "a tree whose ticket has no board"


def test_the_detector_is_registered(fhd):
    assert [d["detect"] for d in fhd.DETECTORS if d["id"] == "outside-state"] == [fhd.detect_outside_state]


def test_a_skip_on_this_mac_is_named_and_counted(tree, fhd, capsys):
    """A folder that went missing turned a marked test into a skip, and a skip read as green (ASK-7719)."""
    (tree.parent / "other.txt").write_text("in step")
    (tree / "suite" / "test_gone.py").write_text(
        "import pytest\n\n\n@pytest.mark.outside_state('x')\nclass TestGone:\n"
        "    def test_needs_it(self):\n        pytest.skip('no vault here')\n")
    _git(tree, "add", "-A")
    [f] = fhd.outside_state_findings([("repo", tree)])
    assert "suite/test_gone.py::TestGone::test_needs_it: no vault here" in f["body"]
    assert "1 ran, 0 red, 1 skipped" in f["body"] and "1 ran, 0 red, 1 skipped" in capsys.readouterr().out


def test_one_slow_file_does_not_hide_a_red_one(tree, fhd, monkeypatch):
    """2026-12-23: one file over the limit ended the whole run with no result (ASK-7719)."""
    (tree / "suite" / "test_a_slow.py").write_text(
        "import pytest\n\n\n@pytest.mark.outside_state('x')\ndef test_slow():\n    pass\n")
    _git(tree, "add", "-A")
    real = subprocess.run

    def run(cmd, **kw):  # no real wait: this Mac runs at load 100, so a short limit ends every file
        if str(cmd[-1]).endswith("test_a_slow.py"):
            raise subprocess.TimeoutExpired(cmd, kw["timeout"])
        return real(cmd, **kw)

    monkeypatch.setattr(fhd.subprocess, "run", run)
    [f] = fhd.outside_state_findings([("repo", tree)])
    assert "red: `suite/test_mod_a.py::test_other_repo`" in f["body"]
    assert "did not finish: `suite/test_a_slow.py" in f["body"]
    (tree.parent / "other.txt").write_text("in step")
    [f] = fhd.outside_state_findings([("repo", tree)])  # nothing red: the unfinished file is the finding
    assert "did not finish: `suite/test_a_slow.py still ran after 1800 s" in f["body"]


def test_an_unfinished_file_is_named_next_to_another_repos_red_one(tree, fhd, tmp_path):
    """Review of #1571: the red ticket of one tree hid the unfinished file of another."""
    other = tmp_path / "second"
    (other / "suite").mkdir(parents=True)
    (other / "suite" / "test_broken.py").write_text(
        "import pytest\nimport no_such_module\n\n\n@pytest.mark.outside_state\ndef test_x():\n    pass\n")
    _git(other, "init", "-q")
    _git(other, "add", "-A")
    found = {f["subject"]: f["body"] for f in fhd.outside_state_findings([("repo", tree), ("second", other)])}
    assert "red: `suite/test_mod_a.py" in found["outside-state-repo"]
    assert "did not finish: `suite/test_broken.py exit 2" in found["outside-state-second"]


class _Linear:
    ISSUE_CREATE, ISSUE_UPDATE, TEAM_LABELS = "create", "update", "labels"
    priority = 0

    def __init__(self):
        self.sent = []

    def fetch_remote_state(self, team, project):
        return "team", {"id": f"id of {project}"}, {}

    def graphql(self, query, variables):
        if query == "labels":
            return {"team": {"labels": {"nodes": [{"id": "L1", "name": "owner:sana"}, {"id": "L2", "name": "x"}]}}}
        if "priority }" in query:
            return {"issue": {"priority": self.priority}}
        self.sent.append(variables["input"])
        return {"issueCreate": {"issue": {"id": "i", "identifier": "ASK-0"}}, "issueUpdate": {"success": True}}

    def append_ledger(self, rows):
        pass


def test_the_ticket_is_one_the_worker_can_take_in_the_right_repo(tree, fhd, tmp_path, monkeypatch):
    reg = tmp_path / "registry.json"
    reg.write_text('{"instances": [{"name": "repo", "path": "/x", "linear_project": "Board Name"}]}')
    monkeypatch.setenv("KIPI_INSTANCE_REGISTRY", str(reg))
    [f] = fhd.outside_state_findings([("repo", tree)])
    ls = _Linear()
    # Day 3: a daily finding opens its ticket then (RULE-2026-12-23-ALERTLOG). Before that it is a row.
    early = dict(f, key="fleet-health/outside-state/repo", days=2)
    assert fhd._create_one(ls, fhd._with_days(early), True, "team", {"id": "own"}, "t") == "waiting" and ls.sent == []
    f = dict(f, days=3)
    assert fhd._create_one(ls, fhd._with_days(dict(early, days=3)), True, "team", {"id": "own"}, "t") == "created"
    [sent] = ls.sent
    assert (sent["priority"], sent["labelIds"], sent["projectId"]) == (2, ["L1"], "id of Board Name")
    assert "## Definition of Ready" in sent["description"]
    plain = {k: v for k, v in f.items() if k != "linear"}
    fhd._create_one(ls, fhd._with_days(dict(plain, key="fleet-health/other/x")), True, "team", {"id": "own"}, "t")
    assert "priority" not in ls.sent[1] and "labelIds" not in ls.sent[1] and ls.sent[1]["projectId"] == "own"


@pytest.mark.parametrize("priority,unmoved,extra", [
    (0, True, {"priority": 2, "projectId": "id of Board Name"}),  # as it was filed: routed
    (3, False, {}),  # triaged and moved: both stay
])
def test_a_ticket_already_open_gets_the_routing_it_lacks(tree, fhd, tmp_path, monkeypatch, priority, unmoved, extra):
    """Review of #1571: only a new ticket was routed, and the live one is reused every night."""
    reg = tmp_path / "registry.json"
    reg.write_text('{"instances": [{"name": "repo", "path": "/x", "linear_project": "Board Name"}]}')
    monkeypatch.setenv("KIPI_INSTANCE_REGISTRY", str(reg))
    [f] = fhd.outside_state_findings([("repo", tree)])
    ls = _Linear()
    ls.priority = priority
    old = {"linear_id": "i", "identifier": "ASK-0", "description": "last night", "state_type": "unstarted"}
    assert fhd._refresh_one(ls, dict(f, key="fleet-health/outside-state/repo"), True, old, "team", "t",
                            unmoved=unmoved) == "updated"
    [sent] = ls.sent
    assert sent["addedLabelIds"] == ["L1"]
    assert {k: sent[k] for k in ("priority", "projectId") if k in sent} == extra
