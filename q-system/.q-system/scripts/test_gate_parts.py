#!/usr/bin/env python3
"""The parts of the capability gate and the job that joins them (ASK-7719).

The risk of running the picked tests on several machines is a test that runs on none
of them while the required check is green. So most cases here break one thing the
join has to notice, and the first case shows the same input unbroken is green.
"""
from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import capability_manifest  # noqa: E402
import gate_parts  # noqa: E402

OK = {"plan": "success", "tests": "success"}


def _plan(*parts):
    parts = [list(p) for p in parts]
    return {"base": "b", "digest": gate_parts.digest(parts), "parts": parts, "gate_notes": [],
            "selected": sorted(t for p in parts for t in p)}


def _results(plan):
    return [{"part": k, "digest": plan["digest"], "errors": [], "notes": [],
             "rows": [{"path": t, "state": "ran", "seconds": 1.0, "limit": 60} for t in p]}
            for k, p in enumerate(plan["parts"], 1)]


def _errors(plan, results, jobs=OK):
    return gate_parts.join(plan, results, jobs)[0]


def test_the_join_is_green_when_every_picked_test_ran_once():
    plan = _plan(["a", "b"], ["c"])
    errors, notes, rows = gate_parts.join(plan, _results(plan), OK)
    assert errors == []
    assert "3 picked, 3 accounted for in 2 part(s)" in notes
    assert [r["path"] for r in rows] == ["a", "b", "c"]


def test_a_part_that_never_started_is_red():
    plan = _plan(["a", "b"], ["c"])
    # GitHub's own word is "success" here on purpose: the absent file alone is enough.
    errors = _errors(plan, _results(plan)[:1])
    assert any("part 2 of 2 left no result" in e for e in errors), errors
    assert "picked but ran in no part: c" in errors


@pytest.mark.parametrize("job", ["plan", "tests"])
@pytest.mark.parametrize("result", ["failure", "cancelled", "skipped", ""])
def test_a_job_that_did_not_succeed_is_red_even_with_every_result_present(job, result):
    plan = _plan(["a"])
    assert any(e.startswith(f"job {job} ended") for e in _errors(plan, _results(plan), {**OK, job: result}))


def test_no_plan_is_red():
    assert "no plan: nothing says which tests this change needs" in _errors(None, [])


def test_a_red_test_in_a_part_is_red_and_its_line_is_repeated():
    plan = _plan(["a"], ["b"])
    res = _results(plan)
    res[1]["errors"] = ["test-failed rc=1: b\nthe cause"]
    assert "test-failed rc=1: b\nthe cause" in _errors(plan, res)


def test_a_picked_test_the_division_dropped_is_red():
    # The parts agree with each other; only the picker's list knows about "lost".
    plan = _plan(["a"], ["b"])
    plan["selected"].append("lost")
    assert _errors(plan, _results(plan)) == ["picked but ran in no part: lost"]


def test_a_test_in_two_parts_is_red():
    plan = _plan(["a"], ["a", "b"])
    plan["selected"] = ["a", "b"]
    assert _errors(plan, _results(plan)) == ["ran 2 times, in parts [1, 2]: a"]


def test_a_test_nobody_picked_is_red():
    plan = _plan(["a"], ["b"])
    plan["selected"] = ["a"]
    assert _errors(plan, _results(plan)) == ["ran but was not picked: b"]


def test_a_result_of_another_plan_is_red():
    plan = _plan(["a"])
    res = copy.deepcopy(_results(plan))
    res[0]["digest"] = "other"
    assert any("ran another plan" in e for e in _errors(plan, res))


def test_a_test_whose_file_is_gone_does_not_count_as_run():
    plan = _plan(["a"])
    res = _results(plan)
    res[0]["rows"] = [{"path": "a", "state": "no-file"}]
    assert _errors(plan, res) == ["picked but ran in no part: a"]


def _entries(n, **kw):
    return [{"path": f"t{i:03}", **kw} for i in range(n)]


def test_every_test_lands_in_exactly_one_part_and_the_longest_starts_first():
    entries = _entries(50)
    seconds = {e["path"]: 5.0 * i for i, e in enumerate(entries)}
    parts = gate_parts.divide(entries, seconds, 4)
    assert len(parts) == gate_parts.MAX_PARTS
    assert sorted(t for p in parts for t in p) == [e["path"] for e in entries]
    assert all(p == sorted(p, key=lambda t: -seconds[t]) for p in parts)
    loads = [sum(seconds[t] for t in p) for p in parts]
    assert max(loads) - min(loads) <= max(seconds.values()), loads


def test_a_small_pick_takes_one_machine():
    entries = _entries(20)
    assert len(gate_parts.divide(entries, {e["path"]: 2.0 for e in entries}, 4)) == 1
    assert gate_parts.divide([], {}, 4) == [[]]


def test_a_serial_test_counts_for_the_whole_machine():
    # 300 s that hold all four workers are 1200 worker-seconds: more than one machine's share.
    pair = _entries(1, serial=True) + [{"path": "z"}]
    seconds = {"t000": 300.0, "z": 1.0}
    assert len(gate_parts.divide(pair, seconds, 4)) == 2
    assert len(gate_parts.divide([{"path": "t000"}, {"path": "z"}], seconds, 4)) == 1



def test_a_limit_stays_well_above_the_recorded_time():
    gate = gate_parts.load_gate()
    rec = {"a": 48.0, "b": 3.0, "c": 281.0}
    assert gate.limit_for({"path": "a"}, rec) == 192
    assert gate.limit_for({"path": "b"}, rec) == 60, "a short test keeps the default"
    assert gate.limit_for({"path": "b", "timeout_s": 300}, rec) == 300, "a declared limit is never lowered"
    assert gate.limit_for({"path": "c"}, rec) == gate.TIMEOUT_MAX_S
    assert gate.limit_for({"path": "never timed"}, rec) == 60


@pytest.fixture
def repo(tmp_path):
    """A small repo with two declared tests, on a commit after `base`."""
    r = tmp_path / "repo"
    scripts = r / "q-system/.q-system/scripts"
    scripts.mkdir(parents=True)
    names = ["test-one.sh", "test-two.sh"]
    capability_manifest.explode(r, {
        "schema_version": 1, "required_data": [], "skeleton_only": [], "declared_inert": [],
        "uncovered_known": [],
        "expected_tests": [{"path": f"q-system/.q-system/scripts/{n}", "runner": "bash"} for n in names]})
    for n in names:
        (scripts / n).write_text("for f in $(find . -name nothing); do :; done; echo ran\n")
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "LC_ALL": "C"}

    def git(*a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", *a],
                       cwd=r, env=env, check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    git("add", "-A")
    git("commit", "-q", "-m", "main")
    git("branch", "base")
    (r / "README.md").write_text("a change\n")
    git("add", "-A")
    git("commit", "-q", "-m", "change")
    return r, git, env


def test_a_mac_test_gets_a_mac_machine_and_never_counts_as_run_on_linux(tmp_path, monkeypatch):
    manifest = {"expected_tests": [
        {"path": "a.sh", "runner": "bash"},
        {"path": "m.sh", "runner": "bash", "os": "mac", "os_reason": "bash 3.2"},
        {"path": gate_parts.MCP_TESTS + "test_x.py", "runner": "pytest"}]}
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "o"))
    gate_parts.write_plan(tmp_path, manifest, None, "b", str(tmp_path / "p.json"), [], 4)
    assert json.loads((tmp_path / "o").read_text()[len("parts="):]) == [
        {"n": 1, "os": "ubuntu-latest", "mcp": True, "browser": False},
        {"n": 2, "os": "macos-latest", "mcp": False, "browser": False}]
    assert json.loads((tmp_path / "p.json").read_text())["parts"][1] == ["m.sh"]
    gate = gate_parts.load_gate()
    monkeypatch.setattr(gate.sys, "platform", "linux")
    rows = gate.run_tests(tmp_path, {"expected_tests": manifest["expected_tests"][1:2]}, "skeleton", [], [])
    assert rows == [{"path": "m.sh", "state": "needs-mac"}]
    assert not {r["state"] for r in rows} & gate_parts.ACCOUNTED


def test_the_machine_of_a_test_that_opens_a_browser_gets_one(tmp_path, monkeypatch):
    for name, text in (("test_dc_x.py", ""), ("test_shot.py", "from playwright.sync_api import x\n"),
                       ("test_loud.py", 'if os.environ.get("DC_REQUIRE_REAL_PRODUCERS"):\n'),
                       ("test_words.py", '"""reads design-chain-gate.py, which starts playwright"""\n')):
        (tmp_path / name).write_text(text)
    assert [n for n in ("test_dc_x.py", "test_shot.py", "test_loud.py", "test_words.py", "gone.py")
            if gate_parts.needs_browser(tmp_path, n)] == ["test_dc_x.py", "test_shot.py", "test_loud.py"]
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "o"))
    gate_parts.write_plan(tmp_path, {"expected_tests": [{"path": "test_shot.py", "runner": "pytest"}]},
                          None, "b", str(tmp_path / "p.json"), [], 4)
    assert json.loads((tmp_path / "o").read_text()[len("parts="):])[0]["browser"] is True
    assert "if: matrix.part.browser\n" in _job("tests")


def test_an_os_needs_its_reason():
    gate = gate_parts.load_gate()
    for extra, bad in (({"os": "mac", "os_reason": "awk"}, 0), ({"os": "mac"}, 1), ({"os": "linux", "os_reason": "x"}, 1)):
        errors = []
        gate.validate_test_entry({"path": "a.sh", "runner": "bash", **extra}, set(), errors)
        assert len(errors) == bad, errors


def _run(repo_dir, env, script, *args, **extra):
    p = subprocess.run([sys.executable, str(HERE / script), *map(str, args)], cwd=repo_dir,
                       env={**env, **extra}, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def _plan_run(r, env, tmp_path):
    plan, output = tmp_path / "plan.json", tmp_path / "gh-output"
    rc, out = _run(r, env, "capability-gate.py", "--repo-root", ".", "--diff-base", "base",
                   "--plan-out", plan, GITHUB_OUTPUT=str(output))
    return rc, out, plan, output


def test_plan_run_and_join_end_to_end(repo, tmp_path):
    r, git, env = repo
    rc, out, plan, output = _plan_run(r, env, tmp_path)
    assert rc == 0, out
    assert "tests: ran=" not in out, "the plan step ran a test"
    assert output.read_text() == 'parts=[{"n": 1, "os": "ubuntu-latest", "mcp": false, "browser": false}]\n'
    rc, out = _run(r, env, "gate_parts.py", "run", "--plan", plan, "--part", 1, "--out", tmp_path / "res")
    assert rc == 0, out
    assert re.search(r"ran q-system/\.q-system/scripts/test-one\.sh \d+\.\ds of 60s", out), out
    jobs = ["--job", "plan=success", "--job", "tests=success"]
    rc, out = _run(r, env, "gate_parts.py", "join", "--plan", plan, "--results", tmp_path / "res", *jobs,
                   "--record", tmp_path / "ran.json")
    assert rc == 0 and "test-two.sh" in out, out
    assert len(json.loads((tmp_path / "ran.json").read_text())["rows"]) == 2
    rc, out = _run(r, env, "gate_parts.py", "join", "--plan", plan, "--results", tmp_path / "none", *jobs)
    assert rc == 1 and "  RED: part 1 of 1 left no result" in out, out


def test_the_gate_runs_a_test_under_its_raised_limit(repo, tmp_path):
    r, git, env = repo
    (r / "q-system/.q-system/test-seconds.json").write_text(
        json.dumps({"seconds": {"q-system/.q-system/scripts/test-one.sh": 48}}))
    rc, out = _run(r, env, "capability-gate.py", "--repo-root", ".", "--diff-base", "base")
    assert re.search(r"test-one\.sh \d+\.\ds of 192s", out), out
    assert re.search(r"test-two\.sh \d+\.\ds of 60s", out), out


def test_a_red_test_reaches_the_join_with_its_own_line(repo, tmp_path):
    r, git, env = repo
    (r / "q-system/.q-system/scripts/test-two.sh").write_text("ls ./; echo '  FAIL: the cause'; exit 1\n")
    git("commit", "-q", "-am", "break it")
    rc, out, plan, _ = _plan_run(r, env, tmp_path)
    assert rc == 0, out
    rc, out = _run(r, env, "gate_parts.py", "run", "--plan", plan, "--part", 1, "--out", tmp_path / "res")
    assert rc == 1, out
    rc, out = _run(r, env, "gate_parts.py", "join", "--plan", plan, "--results", tmp_path / "res",
                   "--job", "plan=success", "--job", "tests=failure")
    assert rc == 1 and "  RED: test-failed rc=1: q-system/.q-system/scripts/test-two.sh" in out, out
    assert "FAIL: the cause" in out


def test_a_structure_finding_writes_no_plan(repo, tmp_path):
    r, git, env = repo
    (r / "q-system/.q-system/scripts/test-undeclared.sh").write_text("exit 0\n")
    git("add", "-A")
    git("commit", "-q", "-m", "undeclared")
    rc, out, plan, output = _plan_run(r, env, tmp_path)
    assert rc == 1 and "present-but-undeclared" in out, out
    assert not plan.exists() and not output.exists()


def _job(name):
    text = (ROOT / ".github/workflows/validate.yml").read_text()
    m = re.search(rf"(?ms)^  {name}:\n(.*?)(?=^  \w[\w-]*:\n|\Z)", text)
    assert m, f"validate.yml has no job {name}"
    return "\n".join(l for l in m.group(1).splitlines() if not l.lstrip().startswith("#"))


def test_the_required_job_runs_whatever_happened_before_it():
    """GitHub reports a skipped required job as passed, so without always() a red part
    would leave `validate` skipped and the pull request mergeable."""
    job = _job("validate")
    assert re.search(r"(?m)^    if: always\(\)$", job), job
    assert re.search(r"(?m)^    needs: \[plan, tests\]$", job)
    for var, name in (("PLAN_RESULT", "plan"), ("TESTS_RESULT", "tests")):
        assert f"{var}: ${{{{ needs.{name}.result }}}}" in job
        assert f'--job "{name}=${var}"' in job
    join_step = job[job.index("gate_parts.py join") - 400:job.index("gate_parts.py join") + 400]
    assert "continue-on-error" not in join_step.split("- name: Every picked test")[1]


def test_the_matrix_is_the_plan_and_no_part_stops_another():
    job = _job("tests")
    assert "part: ${{ fromJSON(needs.plan.outputs.parts) }}" in job
    assert "fail-fast: false" in job and "continue-on-error" not in job


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
