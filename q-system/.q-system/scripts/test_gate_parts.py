#!/usr/bin/env python3
"""The parts of the capability gate and the job that joins them (ASK-7719).

The risk of running the picked tests on several machines is a test that runs on none
of them while the required check is green. So most cases here break one thing the
join has to notice, and the first case shows the same input unbroken is green.
"""
from __future__ import annotations

import copy
import io
import json
import os
import re
import subprocess
import sys
import zipfile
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
    # 45 minutes of work on a machine with four workers, about a full pick on 2026-12-28.
    # The twelve is written out: compared with MAX_PARTS it was green at four machines too.
    entries = _entries(50)
    seconds = {e["path"]: 45 * 60 * 4 * i / 1225 for i, e in enumerate(entries)}
    parts = gate_parts.divide(entries, seconds, 4)
    assert len(parts) == 12
    assert sorted(t for p in parts for t in p) == [e["path"] for e in entries]
    assert all(p == sorted(p, key=lambda t: -seconds[t]) for p in parts)
    loads = [sum(seconds[t] for t in p) for p in parts]
    assert max(loads) - min(loads) <= max(seconds.values()), loads


def test_a_small_pick_takes_one_machine():
    entries = _entries(20)
    assert len(gate_parts.divide(entries, {e["path"]: 2.0 for e in entries}, 4)) == 1
    assert gate_parts.divide([], {}, 4) == [[]]


def test_a_middle_pick_takes_only_the_machines_it_needs():
    # Three machines' shares of 240 s with four workers each.
    entries = _entries(48)
    assert len(gate_parts.divide(entries, {e["path"]: 60.0 for e in entries}, 4)) == 3


def test_a_serial_test_counts_for_the_whole_machine():
    # 300 s that hold all four workers are 1200 worker-seconds: more than one machine's share.
    pair = _entries(1, serial=True) + [{"path": "z"}]
    seconds = {"t000": 300.0, "z": 1.0}
    assert len(gate_parts.divide(pair, seconds, 4)) == 2
    assert len(gate_parts.divide([{"path": "t000"}, {"path": "z"}], seconds, 4)) == 1


def test_a_serial_test_does_not_stand_behind_the_longest_file():
    # It starts after the last test of the pool. Two machines, and the serial one fits beside the short ones.
    entries = [{"path": "long0"}, {"path": "long1"}, {"path": "alone", "serial": True}, {"path": "t0"}, {"path": "t1"}]
    seconds = {"long0": 400, "long1": 400, "alone": 100, "t0": 60, "t1": 60}
    parts = gate_parts.divide(entries, seconds, 4)
    assert len(parts) == 2 and sorted(sum(parts, [])) == sorted(seconds)
    assert not {"long0", "long1"} & set(next(p for p in parts if "alone" in p)), parts


def test_five_long_tests_need_two_rounds_of_four_workers():
    # Shared evenly they look like 250 s. The fifth waits for a worker, so one machine needs 400 s (PR 1995, round 1).
    seconds = {"alone": 60.0, **{f"t{i}": 200.0 for i in range(5)}}
    parts = gate_parts.divide([{"path": p, "serial": p == "alone"} for p in seconds], seconds, 4)
    assert gate_parts.ends([f"t{i}" for i in range(5)], seconds, {"alone"}, 4) == 400
    assert len(parts) == 2 and max(gate_parts.ends(p, seconds, {"alone"}, 4) for p in parts) <= 260, parts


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
        {"n": 1, "os": "ubuntu-latest", "mcp": True}, {"n": 2, "os": "macos-latest", "mcp": False}]
    assert json.loads((tmp_path / "p.json").read_text())["parts"][1] == ["m.sh"]
    gate = gate_parts.load_gate()
    monkeypatch.setattr(gate.sys, "platform", "linux")
    rows = gate.run_tests(tmp_path, {"expected_tests": manifest["expected_tests"][1:2]}, "skeleton", [], [])
    assert rows == [{"path": "m.sh", "state": "needs-mac"}]
    assert not {r["state"] for r in rows} & gate_parts.ACCOUNTED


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
    assert output.read_text() == 'parts=[{"n": 1, "os": "ubuntu-latest", "mcp": false}]\n'
    rc, out = _run(r, env, "gate_parts.py", "run", "--plan", plan, "--part", 1, "--out", tmp_path / "res")
    assert rc == 0, out
    assert re.search(r"ran q-system/\.q-system/scripts/test-one\.sh \d+\.\ds of 60s", out), out
    jobs = ["--job", "plan=success", "--job", "tests=success"]
    rc, out = _run(r, env, "gate_parts.py", "join", "--plan", plan, "--results", tmp_path / "res", *jobs,
                   "--record", tmp_path / "ran.json")
    assert rc == 0 and "test-two.sh" in out and "::warning::no recorded time for ran tests:" in out, out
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


def test_without_a_base_every_declared_test_is_planned_and_a_structure_finding_hides_none(repo, tmp_path):
    """The nightly (ASK-3829): the full pick, and one red never hides the tests (ASK-7886)."""
    r, git, env = repo
    (r / "q-system/.q-system/scripts/test-undeclared.sh").write_text("exit 0\n")
    git("add", "-A")
    git("commit", "-q", "-m", "undeclared")
    plan = tmp_path / "plan.json"
    rc, out = _run(r, env, "capability-gate.py", "--repo-root", ".", "--plan-out", plan)
    assert rc == 1 and "present-but-undeclared" in out and "tests: ran=" not in out, out
    assert len(json.loads(plan.read_text())["selected"]) == 2


def test_the_tree_parts_hold_every_test_file_once(repo, tmp_path, monkeypatch):
    r, git, env = repo
    names = ["test_a.py", "sub/test_b.py", "c_test.py", "sub/fixtures/test_d.py", "test_e.py"]
    for n in names:
        (r / "tree" / n).parent.mkdir(parents=True, exist_ok=True)
        (r / "tree" / n).write_text(f"def test_x():\n    assert {n != 'test_e.py'}\n")
    (r / "tree/helper.py").write_text("raise SystemExit('collected')\n")
    parts = gate_parts.tree_parts(r, "tree/", 3)
    assert sorted(sum(parts, [])) == sorted(f"tree/{n}" for n in names)
    (tmp_path / "times.json").write_text(json.dumps({"seconds": {"tree/test_e.py": 0, "tree/c_test.py": 99}}))
    monkeypatch.setenv("KIPI_TEST_SECONDS", str(tmp_path / "times.json"))
    assert gate_parts.tree_parts(r, "tree/", 3) == parts, "one machine's times may not move a file"
    seen = [_run(r, env, "gate_parts.py", "tree", "tree/", "--part", k, "--of", 3) for k in (1, 2, 3)]
    assert sorted(rc for rc, _ in seen) == [0, 0, 1], seen
    assert sum("FAILED tree/test_e.py" in out for _, out in seen) == 1, seen
    for bad in (["none/", "--part", 1, "--of", 3], ["tree/", "--part", 4, "--of", 3], ["tree/", "--part", 0, "--of", 3]):
        assert _run(r, env, "gate_parts.py", "tree", *bad)[0] == 2, bad
    assert _run(r, env, "gate_parts.py", "tree", "tree/", "--part", 6, "--of", 6)[0] == 0, "no file left for it"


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


def _artifact(n, day, branch="main", head=1, expired=False):
    return {"id": n, "created_at": f"2026-12-{day:02}T00:00:00Z", "expired": expired,
            "workflow_run": {"head_branch": branch, "head_repository_id": head, "repository_id": 1}}


def _zip(rows):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("tests-ran.json", json.dumps({"rows": rows}))
    return out.getvalue()


def _fake_gh(artifacts, zips):
    calls = []
    def gh(path):
        if path.endswith("artifacts?name=tests-ran&per_page=100"):
            return json.dumps({"artifacts": artifacts}).encode()
        n = int(path.split("/")[-2])
        calls.append(n)
        return zips[n]
    return gh, calls


def test_measured_seconds_ignores_other_branches_forks_and_unfinished_rows():
    artifacts = [_artifact(1, 1), _artifact(2, 2, branch="pr"),
                 _artifact(3, 3, head=2), _artifact(4, 4, expired=True)]
    rows = [{"path": "ok", "seconds": 5, "state": "ran"},
            {"path": "slow", "seconds": 99, "state": "timeout"},
            {"path": "bad", "seconds": 88, "state": "failed"},
            {"path": "odd", "seconds": "no", "state": "ran"}]
    zips = {n: _zip(rows if n == 1 else [{"path": "wrong", "seconds": 100, "state": "ran"}])
            for n in range(1, 5)}
    gh, calls = _fake_gh(artifacts, zips)
    assert gate_parts.measured_seconds("o/n", 8, gh) == ({"ok": 5.0}, 1)
    assert calls == [1] and gate_parts.measured_seconds("o/n", 8, lambda path: None) == ({}, 0)


def test_measured_seconds_reads_newest_n_skips_bad_zips_and_takes_longest():
    artifacts = [_artifact(1, 1), _artifact(2, 3), _artifact(3, 2)]
    zips = {1: _zip([{"path": "a", "seconds": 4, "state": "ran"}]),
            2: _zip([{"path": "a", "seconds": 9, "state": "ran"}]), 3: b"not a zip"}
    gh, calls = _fake_gh(artifacts, zips)
    assert gate_parts.measured_seconds("o/n", 2, gh) == ({"a": 9.0}, 1)
    assert calls == [2, 3]
    gh, calls = _fake_gh(artifacts, zips)
    assert gate_parts.measured_seconds("o/n", 3, gh) == ({"a": 9.0}, 2)
    assert calls == [2, 3, 1]


def test_times_write_merges_and_no_records_leave_the_store_alone(tmp_path, monkeypatch, capsys):
    target = tmp_path / gate_parts.SECONDS_FILE
    target.parent.mkdir(parents=True); target.write_text(
        json.dumps({"measured": "old", "seconds": {"old.py": 4, "new.py": 3, "gone.py": 5}}) + "\n")
    before, out = target.read_bytes(), tmp_path / "out.json"; args = [
        "times", "--repo", "o/n", "--write", "--repo-root", str(tmp_path), "--out", str(out)]
    with pytest.raises(SystemExit): gate_parts.main(["times", "--repo", "bad"])
    monkeypatch.setattr(gate_parts, "measured_seconds",
                        lambda repo, records: ({}, 0) if (repo, records) == ("o/n", 8) else ({"bad": 1}, 1))
    rc = gate_parts.main(args)
    assert rc == 0 and target.read_bytes() == before
    assert "::warning::no measured test times from GitHub; the stored test-seconds.json is used" in capsys.readouterr().out
    assert json.loads(out.read_text())["seconds"] == {}
    for name in ("new.py", "old.py"): (tmp_path / name).write_text("")
    monkeypatch.setattr(gate_parts, "measured_seconds", lambda repo, records: ({"new.py": 12.0}, 1))
    target.chmod(0o640); rc = gate_parts.main(args)
    data = json.loads(target.read_text())
    assert rc == 0 and data["seconds"] == {"new.py": 12.0, "old.py": 4.0} and target.stat().st_mode & 0o777 == 0o640
    assert list(data["seconds"]) == ["new.py", "old.py"] and target.read_text().endswith("\n")
    assert re.match(r"\d{4}-\d{2}-\d{2}, 1 tests-ran records", data["measured"])
    assert json.loads(out.read_text())["seconds"] == {"new.py": 12.0} and out.read_text().endswith("\n")
    target.unlink(); gate_parts.main(args)
    assert target.stat().st_mode & 0o777 == 0o644


def test_the_environment_seconds_file_wins_and_a_bad_one_is_ignored(tmp_path, monkeypatch):
    stored = tmp_path / gate_parts.SECONDS_FILE
    stored.parent.mkdir(parents=True)
    stored.write_text(json.dumps({"seconds": {"a": 1, "b": 2}}))
    override = tmp_path / "override.json"
    override.write_text(json.dumps({"seconds": {"a": 9}}))
    monkeypatch.setenv("KIPI_TEST_SECONDS", str(override))
    assert gate_parts.read_seconds(tmp_path) == {"a": 9.0, "b": 2.0}
    monkeypatch.setenv("KIPI_TEST_SECONDS", str(tmp_path / "missing"))
    assert gate_parts.read_seconds(tmp_path) == {"a": 1.0, "b": 2.0}


def test_the_plan_seconds_drive_the_limit_not_later_stored_values(repo, tmp_path):
    r, git, env = repo
    one = "q-system/.q-system/scripts/test-one.sh"
    stored = r / gate_parts.SECONDS_FILE; stored.write_text(json.dumps({"seconds": {one: 1}}))
    override = tmp_path / "seconds.json"
    override.write_text(json.dumps({"seconds": {one: 48}}))
    env["KIPI_TEST_SECONDS"] = str(override)
    rc, out, plan, _ = _plan_run(r, env, tmp_path)
    assert rc == 0 and json.loads(plan.read_text())["seconds"] == {one: 48.0}, out
    env.pop("KIPI_TEST_SECONDS")
    rc, out = _run(r, env, "gate_parts.py", "run", "--plan", plan, "--part", 1, "--out", tmp_path / "res")
    assert rc == 0 and re.search(r"test-one\.sh \d+\.\ds of 192s", out), out
    data = json.loads(plan.read_text()); data.pop("seconds"); plan.write_text(json.dumps(data))
    stored.write_text(json.dumps({"seconds": {one: 48}}))
    rc, out = _run(r, env, "gate_parts.py", "run", "--plan", plan, "--part", 1, "--out", tmp_path / "old")
    assert rc == 0 and re.search(r"test-one\.sh \d+\.\ds of 192s", out), out


def test_time_warnings_cover_missing_times_and_over_70_percent_only():
    plan = {"seconds": {"b": 1, "c": 1}}
    rows = [{"path": "a\n::error::bad", "state": "ran", "seconds": 1, "limit": 60},
            {"path": "b", "state": "ran", "seconds": 53.6, "limit": 60},
            {"path": "c", "state": "ran", "seconds": 42, "limit": 60},
            {"path": "d", "state": "failed", "seconds": 1, "limit": 60}]
    lines = gate_parts.time_warnings(plan, rows)
    assert len(lines) == 2 and gate_parts.time_warnings(None, rows) == []
    assert lines == ["no recorded time for ran tests: a::error::bad; each had only its declared limit", "b took 53.6 s of its 60 s"]


def test_the_workflow_refreshes_times_without_giving_the_gate_a_token():
    job = _job("plan")
    times, gate = job.split("      - name: Capability gate", 1)
    assert "contents: read" in times and "actions: read" in times
    assert 'gate_parts.py times --repo "$REPO" --out "$RUNNER_TEMP/seconds.json"' in times
    assert job.count("github.token") == 1 and "GH_TOKEN: ${{ github.token }}" in times
    assert "REPO: ${{ github.repository }}" in times and "GH_TOKEN" not in gate and "KIPI_TEST_SECONDS: ${{ runner.temp }}/seconds.json" in gate


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
