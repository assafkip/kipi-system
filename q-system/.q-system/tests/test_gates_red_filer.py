#!/usr/bin/env python3
"""gates-red-filer.py files ONE issue per (check, breaking commit) (ASK-3828).

The DoR check, end to end with nothing real filed: a main branch whose third
commit injects an undeclared test, a red nightly whose log says so, and the
filer run twice against a fixture GitHub (a directory of JSON). Night one must
open exactly one issue naming that commit, found by bisecting with the real
capability gate in throwaway worktrees. Night two, same red, must open nothing
and comment once. Before this file the nightly kept one issue per red streak
that named no check and no commit (gates.yml report-red, ASK-2262).

Every repo here is built in tmp_path; the live repo is only read for the two
gate files copied into the fixture (fable-discipline: no test on a live path).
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

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "q-system" / ".q-system" / "scripts"
_spec = importlib.util.spec_from_file_location("gates_red_filer", SCRIPTS / "gates-red-filer.py")
F = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(F)
sys.path.insert(0, str(SCRIPTS))
import capability_manifest  # noqa: E402

CAP = F.CAPABILITY_STEP
INJECTED = "q-system/.q-system/scripts/test_injected.py"


# ---------------------------------------------------------------- parsing
@pytest.mark.parametrize("line,key", [
    ("test-failed rc=1: q/s/test-a.sh", "test-failed: q/s/test-a.sh"),
    ("test-failed rc=2: q/s/test-a.sh", "test-failed: q/s/test-a.sh"),
    ("test-timeout (60s): q/s/test_b.py", "test-timeout: q/s/test_b.py"),
    (f"present-but-undeclared: {INJECTED} — declare it by creating x.json containing {{}}",
     f"present-but-undeclared: {INJECTED}"),
    ("declared-but-missing (outside scan root): q/t/test_c.py",
     "declared-but-missing (outside scan root): q/t/test_c.py"),
    ("inert-engine: q/s/dead.py has no reference on any wiring surface", "inert-engine: q/s/dead.py"),
    ("zero tests executed: this gate ran no test artifact at all",
     "zero tests executed: this gate ran no test artifact at all"),
])
def test_one_failure_keeps_one_key_across_runs(line, key):
    assert F.normalize(line)[2] == key


def test_only_this_runs_top_level_red_lines_are_findings():
    log = "\n".join([
        "2026-11-06T09:19:30.0Z ##[group]Run python3 q-system/.q-system/scripts/covers-lint.py",
        "2026-11-06T09:19:30.1Z   RED: printed by an earlier step",
        "2026-11-06T09:19:31.0Z ##[group]Run python3 q-system/.q-system/scripts/capability-gate.py --repo-root .",
        "2026-11-06T10:06:11.0Z   RED: test-failed rc=1: q/s/test-a.sh",
        "2026-11-06T10:06:11.1Z       |   RED: present-but-undeclared: a nested gate inside test-a's tail",
        "2026-11-06T10:06:11.2Z   RED: inert-engine: q/s/dead.py has no reference",
        "2026-11-06T10:06:11.3Z capability-gate: RED (2)",
    ])
    keys = [f["key"] for f in F.findings_for(CAP, log)]
    assert keys == ["test-failed: q/s/test-a.sh", "inert-engine: q/s/dead.py"]


def test_a_red_gate_with_no_red_line_is_still_one_finding():
    assert [f["key"] for f in F.findings_for(CAP, "Traceback: boom")] == ["exited red with no RED line"]
    assert [f["key"] for f in F.findings_for("prd-os tests", "")] == ["step failed"]


QTESTS = "q-system tests, full directory"


def test_the_q_system_tests_step_files_one_finding_per_failing_file():
    """PR #1088 round 1, minor 1: a whole-directory probe (~790s) spent the
    bisect budget on head and base, so each failing file is its own finding."""
    log = "\n".join([
        "2026-12-10T10:00:00.0Z FAILED q-system/.q-system/tests/test_morning_brief_mail.py::test_x - AssertionError",
        "2026-12-10T10:00:00.1Z FAILED q-system/.q-system/tests/test_morning_brief_mail.py::test_y - boom",
        "2026-12-10T10:00:00.2Z ERROR q-system/.q-system/tests/separation/test_s.py - ImportError",
        "2026-12-10T10:00:00.3Z 2 failed, 1 error in 790.1s",
    ])
    got = [(f["kind"], f["path"]) for f in F.findings_for(QTESTS, log)]
    assert got == [("test-failed", "q-system/.q-system/tests/test_morning_brief_mail.py"),
                   ("test-failed", "q-system/.q-system/tests/separation/test_s.py")]
    assert [f["key"] for f in F.findings_for(QTESTS, "Traceback: no summary")] == ["step failed"]


def test_a_q_system_tests_probe_runs_only_the_failing_file(tmp_path):
    class P(F.Prober):
        def __init__(self, rc):
            self.calls, self.rc = [], rc

        def run(self, sha, argv, env):
            self.calls.append(argv)
            return self.rc, ""

        def tree(self, sha):
            return tmp_path / sha

    path = "q-system/.q-system/tests/test_morning_brief_mail.py"
    find = {"step": QTESTS, "kind": "test-failed", "path": path, "key": f"test-failed: {path}"}
    p = P(1)
    assert p.red(find, "c1") is True and p.calls == [["pytest", path, "-q"]]
    assert P(4).red(find, "c0") is False, "a file that did not exist yet is green at that commit"
    (tmp_path / "c2" / path).parent.mkdir(parents=True)
    (tmp_path / "c2" / path).write_text("")
    with pytest.raises(F.ProbeError):
        P(4).red(find, "c2")      # r2 minor 3: rc 4 with the file present is a conftest error, not green
    with pytest.raises(F.ProbeError):
        P(3).red(find, "c0")
    nofile = dict(find, path=None, kind="step", key="step failed")
    p = P(0)
    with pytest.raises(F.ProbeError):
        p.red(nofile, "c0")       # r2 minor 1: no file named, no whole-directory probe
    assert p.calls == []


# ---------------------------------------------------------------- bisect
class FakeProber:
    def __init__(self, red, broken=()):
        self.red_at, self.broken, self.count = set(red), set(broken), 0

    def red(self, finding, sha):
        self.count += 1
        if sha in self.broken:
            raise F.ProbeError(f"cannot run at {sha}")
        return sha in self.red_at


def test_a_mac_test_is_not_called_flaky_by_a_linux_probe(monkeypatch, main_branch):
    p = F.Prober(main_branch[0])
    monkeypatch.setattr(p, "run", lambda *a: (0, "  NOT RUN, needs macOS: a.sh (awk)\n"))
    with pytest.raises(F.ProbeError, match="needs a Mac"):
        p.red({"step": CAP, "kind": "test-failed", "path": "a.sh", "key": "test-failed: a.sh"}, main_branch[1]["A"])
    p.close()


COMMITS = [f"c{i}" for i in range(1, 9)]          # c1 oldest .. c8 head; base is c0
FIND = {"step": CAP, "kind": "test-failed", "path": "p", "key": "test-failed: p"}


@pytest.mark.parametrize("culprit", COMMITS)
def test_bisect_names_the_first_red_commit(culprit):
    pr = FakeProber(COMMITS[COMMITS.index(culprit):])
    a = F.attribute(pr, FIND, COMMITS, "c0", "c8")
    assert a == {"sha": culprit, "found": True, "why": "bisected"}
    assert pr.count <= 2 + 3, "head, base, then log2(8) probes, never one per commit"


def test_one_commit_in_range_is_that_commit():
    a = F.attribute(FakeProber(["c1"]), FIND, ["c1"], "c0", "c1")
    assert a["sha"] == "c1" and a["found"] and "only commit" in a["why"]


@pytest.mark.parametrize("red,broken,sha,why", [
    ([], (), "c8", "not reproduced"),                            # flaky: green when re-run
    (["c0", *COMMITS], (), "c0", "no commit in range caused it"),  # time or runner, not code
    (COMMITS, ("c4",), "c8", "not bisected: cannot run at c4"),
])
def test_an_unpinned_cause_says_why_and_names_no_culprit(red, broken, sha, why):
    a = F.attribute(FakeProber(red, broken), FIND, COMMITS, "c0", "c8")
    assert a["sha"] == sha and a["found"] is False and why in a["why"], a


def test_no_green_baseline_is_said_not_guessed():
    a = F.attribute(FakeProber(COMMITS), FIND, None, None, "c8")
    assert a["found"] is False and "no usable green nightly" in a["why"]


# ---------------------------------------------------------------- end to end
def _git(r, *a):
    env = {"PATH": os.environ["PATH"], "HOME": str(r.parent), "LC_ALL": "C"}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", *a],
                          cwd=r, env=env, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def main_branch(tmp_path):
    """A (green) -> B -> C (injects an undeclared test) -> D (head). Instance
    mode (no registry), so the copied gate scripts need no wiring surface."""
    r = tmp_path / "repo"
    s = r / "q-system/.q-system/scripts"
    s.mkdir(parents=True)
    for name in ("capability-gate.py", "capability_manifest.py"):
        shutil.copy2(SCRIPTS / name, s / name)
    capability_manifest.explode(r, {"schema_version": 1, "expected_tests": [], "required_data": [],
                                    "skeleton_only": [], "declared_inert": [], "uncovered_known": []})
    _git(r, "init", "-q", "-b", "main")
    shas = {}
    for name, path, body in (("A", "a.txt", "a\n"), ("B", "b.txt", "b\n"),
                             ("C", INJECTED, "import sys; sys.exit(0)\n"), ("D", "d.txt", "d\n")):
        (r / path).write_text(body)
        _git(r, "add", "-A")
        _git(r, "commit", "-q", "-m", f"commit {name}")
        shas[name] = _git(r, "rev-parse", "HEAD")
    return r, shas


def _night(tmp_path, r, run_id, steps, log):
    d = tmp_path / "gh"
    d.mkdir(exist_ok=True)
    (d / "jobs.json").write_text(json.dumps({"jobs": [
        {"id": 7, "name": "gates", "conclusion": "failure",
         "steps": [{"name": n, "conclusion": c} for n, c in steps]}]}))
    (d / "log-7.txt").write_text(log)
    gh = F.FixtureGitHub(d)
    return F.run(gh, r, run_id, f"https://ci/run/{run_id}", "gates.yml"), json.loads((d / "issues.json").read_text())


RED_LOG = ("2026-11-07T09:19:31.0Z ##[group]Run python3 q-system/.q-system/scripts/capability-gate.py --repo-root .\n"
           f"2026-11-07T10:06:11.0Z   RED: present-but-undeclared: {INJECTED} — declare it by creating x.json\n"
           "2026-11-07T10:06:11.1Z capability-gate: RED (1)\n")
CAP_RED = [("Coverage declarations are real", "success"), (CAP, "failure"),
           ("Skeleton separation, phase 1", "skipped"), ("prd-os tests", "skipped")]


def _per_check(issues, state="open"):
    return [i for i in issues if i["state"] == state and F.GROUP_RE.search(i["body"])]


def test_an_injected_undeclared_test_files_one_issue_naming_its_commit(tmp_path, main_branch):
    r, sha = main_branch
    d = tmp_path / "gh"
    d.mkdir()
    (d / "green_sha.txt").write_text(sha["A"])
    (d / "issues.json").write_text(json.dumps([{"number": 1, "title": "gates-red: nightly gates failed",
                                                "body": "old shape", "state": "open", "comments": []}]))

    acts, issues = _night(tmp_path, r, "101", CAP_RED, RED_LOG)
    filed = _per_check(issues)
    assert len(filed) == 1, f"night one must file exactly one issue: {acts}"
    assert sha["C"][:7] in filed[0]["title"] and "commit C" in filed[0]["title"], filed[0]["title"]
    assert f"gates-red-group: {CAP}@{sha['C']}" in filed[0]["body"]
    assert f"present-but-undeclared: {INJECTED}" in filed[0]["body"]
    assert "bisected" in filed[0]["body"]
    legacy = next(i for i in issues if i["number"] == 1)
    assert legacy["state"] == "closed" and "ASK-3828" in legacy["comments"][0]
    assert _git(r, "worktree", "list").count("\n") == 0, "a probe worktree outlived the run"

    acts, issues = _night(tmp_path, r, "102", CAP_RED, RED_LOG)
    assert len(_per_check(issues)) == 1, f"night two filed again: {acts}"
    assert _per_check(issues)[0]["comments"] == ["Still red: https://ci/run/102"]
    assert acts == [f"still-red #{filed[0]['number']}"]

    # A night where the gate never ran (an earlier step failed) proves nothing
    # about its findings, so the issue stays open.
    acts, issues = _night(tmp_path, r, "103", [("Install test dependencies", "failure"), (CAP, "skipped")], "")
    assert len([i for i in _per_check(issues) if CAP in i["title"]]) == 1, acts

    # The gate ran and its finding is gone: closed, with the run that showed it.
    acts, issues = _night(tmp_path, r, "104", [(CAP, "success"), ("prd-os tests", "failure")], "")
    closed = [i for i in _per_check(issues, "closed") if CAP in i["title"]]
    assert len(closed) == 1 and closed[0]["comments"][-1] == "Green for this check in https://ci/run/104"


def test_an_issue_extended_tonight_is_not_closed_for_what_it_lost(tmp_path, main_branch):
    """One open issue for (gate, C) whose old finding is gone tonight, while a new
    finding bisects to the same C: it is extended, and it stays open."""
    r, sha = main_branch
    d = tmp_path / "gh"
    d.mkdir()
    (d / "green_sha.txt").write_text(sha["A"])
    gone = "test-failed: q/s/test-fixed-since.sh"
    body = (f"<!-- gates-red-group: {CAP}@{sha['C']} -->\nx\n\nFindings:\n"
            f"- `{gone}` <!-- gates-red-finding: {F.finding_id(CAP, gone)} -->\n")
    (d / "issues.json").write_text(json.dumps([{"number": 5, "title": "gates-red: old", "body": body,
                                                "state": "open", "comments": []}]))
    acts, issues = _night(tmp_path, r, "301", CAP_RED, RED_LOG)
    five = next(i for i in issues if i["number"] == 5)
    assert acts == ["extended #5 +1"] and five["state"] == "open", acts
    assert f"present-but-undeclared: {INJECTED}" in five["body"] and gone in five["body"]


TWO_RED_LOG = RED_LOG.replace(
    "2026-11-07T10:06:11.1Z capability-gate: RED (1)\n",
    "2026-11-07T10:06:11.1Z   RED: test-failed rc=1: q/s/test-slow.sh\n"
    "2026-11-07T10:06:11.2Z capability-gate: RED (2)\n")


def test_a_cancelled_bisect_keeps_what_was_already_attributed(tmp_path, main_branch, monkeypatch):
    """#608 review, major: every create ran after every bisect, so a job cancelled
    at its cap during finding two filed nothing, finding one included."""
    r, sha = main_branch
    d = tmp_path / "gh"
    d.mkdir()
    (d / "green_sha.txt").write_text(sha["A"])
    calls = []

    def attribute(prober, f, commits, base, head):
        calls.append(f["key"])
        if len(calls) == 2:
            raise KeyboardInterrupt("job cancelled at its cap")
        return {"sha": sha["C"], "found": True, "why": "bisected"}
    monkeypatch.setattr(F, "attribute", attribute)
    with pytest.raises(KeyboardInterrupt):
        _night(tmp_path, r, "401", CAP_RED, TWO_RED_LOG)
    issues = json.loads((d / "issues.json").read_text())
    assert len(_per_check(issues)) == 1 and sha["C"][:7] in issues[0]["title"], issues
    assert _git(r, "worktree", "list").count("\n") == 0, "the cancelled run leaked a probe worktree"


def test_a_commit_that_cannot_be_checked_out_is_not_a_crash(tmp_path, main_branch):
    r, sha = main_branch
    pr = F.Prober(r)
    try:
        a = F.attribute(pr, FIND, ["0" * 40], sha["A"], "0" * 40)   # head probed first
    finally:
        pr.close()
    assert a["found"] is False and "not bisected" in a["why"], a


def test_a_spent_probe_budget_files_against_head_unbisected(tmp_path, main_branch):
    r, sha = main_branch
    pr = F.Prober(r, budget_s=0)
    try:
        a = F.attribute(pr, {"step": CAP, "kind": "present-but-undeclared", "path": INJECTED,
                             "key": f"present-but-undeclared: {INJECTED}"},
                        [sha["B"], sha["C"], sha["D"]], sha["A"], sha["D"])
    finally:
        pr.close()
    assert a == {"sha": sha["D"], "found": False,
                 "why": f"not bisected: this run's {F.PROBE_BUDGET_S // 60}-minute probe budget is spent"}


def test_the_one_issue_count_can_fail(tmp_path, main_branch):
    """Negative self-test: with the dedup markers stripped between nights, the
    same red files a second issue, and the count above would catch it."""
    r, sha = main_branch
    d = tmp_path / "gh"
    d.mkdir()
    (d / "green_sha.txt").write_text(sha["A"])
    _night(tmp_path, r, "201", CAP_RED, RED_LOG)
    issues = json.loads((d / "issues.json").read_text())
    for i in issues:
        i["body"] = F.FIND_RE.sub("", F.GROUP_RE.sub("<!-- gates-red-group: x@0000000 -->", i["body"]))
    (d / "issues.json").write_text(json.dumps(issues))
    _, issues = _night(tmp_path, r, "202", CAP_RED, RED_LOG)
    assert len([i for i in _per_check(issues) if sha["C"][:7] in i["title"]]) == 2


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", *sys.argv[1:]]))


# ---------------------------------------------------------------- a night on many machines (ASK-3829)
MORNING = "test-failed: q-system/.q-system/tests/test_morning_init.py"


@pytest.fixture
def nights(tmp_path, main_branch):
    """night(run id, {job: (conclusion, minutes, steps, log)}) over one open issue, as 1802 was."""
    r, sha = main_branch
    d = tmp_path / "gh"
    d.mkdir()
    (d / "issues.json").write_text(json.dumps([{
        "number": 1802, "title": "gates-red: old", "state": "open", "comments": [],
        "body": f"<!-- gates-red-group: {CAP}@{sha['C']} -->\n\nFindings:\n"
                f"- `{MORNING}` <!-- gates-red-finding: {F.finding_id(CAP, MORNING)} -->\n"}]))

    def night(run_id, **changed):
        jobs = {"plan": ("success", 2, {CAP: "success"}, ""), "tests 1": ("success", 8, {}, ""),
                "tests 2": ("success", 8, {}, ""), "gates": ("success", 2, {CAP: "success"}, ""),
                "trees 1": ("success", 9, {QTESTS: "success", "prd-os tests": "success"}, ""),
                "trees 2": ("success", 9, {QTESTS: "success", "prd-os tests": "success"}, "")}
        jobs.update({k.replace("_", " "): v for k, v in changed.items()})
        rows = [{"id": n, "name": name, "conclusion": c, "started_at": "2026-12-29T09:00:00Z",
                 "completed_at": f"2026-12-29T09:{m:02d}:00Z",
                 "steps": [{"name": s, "conclusion": x} for s, x in steps.items()]}
                for n, (name, (c, m, steps, _)) in enumerate(jobs.items(), 1)]
        rows += [{"id": 99, "name": "report-red", "conclusion": None, "steps": []},
                 {"id": 98, "name": "kipi/road-report", "conclusion": "neutral", "steps": []}]
        (d / "jobs.json").write_text(json.dumps({"jobs": rows}))
        for n, job in enumerate(jobs.values(), 1):
            (d / f"log-{n}.txt").write_text(job[3])
        F.run(F.FixtureGitHub(d), r, run_id, f"https://ci/run/{run_id}", "gates.yml", 30)
        return {i["number"]: i for i in json.loads((d / "issues.json").read_text())}
    return night


def _lost(count):
    return (f"  RED: part 2 of 2 left no result (cancelled, or never started): {count} tests did not run\n"
            "  RED: picked but ran in no part: a.sh\n  RED: picked but ran in no part: b.sh\n")


def test_a_night_that_lost_a_part_files_once_and_closes_nothing(nights):
    """2026-12-29: GitHub cancelled the night at its limit and nobody was told."""
    issues = nights("1", tests_2=("cancelled", 30, {}, ""), trees_1=("cancelled", 30, {QTESTS: "cancelled"}, ""),
                    gates=("failure", 2, {CAP: "failure"}, _lost(2)))
    assert sorted(issues) == [1802, 1803], "one issue per night, not one per lost test or per job"
    assert issues[1802]["state"] == "open", "a night that lost a part proves nothing about an open finding"
    assert "tests 2 (cancelled)" in issues[1803]["body"] and "trees 1 (cancelled)" in issues[1803]["body"]
    # Another part is lost the next night, by a machine that failed before it wrote.
    issues = nights("2", tests_2=("failure", 1, {"Install test dependencies": "failure"}, ""),
                    gates=("failure", 2, {CAP: "failure"}, _lost(5)))
    assert sorted(issues) == [1802, 1803] and issues[1803]["comments"] == ["Still red: https://ci/run/2"]
    assert issues[1802]["state"] == "open"
    issues = nights("3", plan=("success", 2, {}, ""), gates=("success", 2, {"Renamed": "success"}, ""))
    assert {i["state"] for i in issues.values()} == {"closed"}, "a whole green night closes both, renamed step or not"


def test_a_red_job_that_names_nothing_is_still_filed(nights):
    issues = nights("1", tests_1=("failure", 8, {"Run actions/upload-artifact@v7": "failure"}, ""))
    assert "tests 1 (failure)" in issues[1803]["body"] and issues[1802]["state"] == "open"


def test_a_job_whose_log_is_gone_is_told_and_closes_nothing(nights, monkeypatch):
    def gone(self, job_id):
        raise RuntimeError("gh api: HTTP 404")
    monkeypatch.setattr(F.FixtureGitHub, "job_log", gone)
    issues = nights("1", gates=("failure", 2, {CAP: "failure"}, ""))
    assert issues[1802]["state"] == "open", "the red it names may be tonight's red too"
    assert f"gates (red in {CAP}, its log could not be read)" in issues[1803]["body"]
    assert "is red on" not in issues[1803]["body"]


def test_a_night_whose_set_up_failed_does_not_end_the_streak(nights):
    nights("1", trees_1=("cancelled", 30, {}, ""))
    issues = nights("2", trees_1=("failure", 1, {"Install": "failure", QTESTS: "skipped"}, ""))
    assert issues[1803]["state"] == "open"
    issues = nights("3", trees_1=("failure", 9, {"prd-os tests": "failure", "Post Set up Python": "skipped"}, ""))
    assert issues[1803]["state"] == "closed", "red, but whole"


def test_a_job_near_its_limit_is_said_on_a_green_night(nights):
    issues = nights("1", trees_2=("success", 22, {QTESTS: "success"}, ""))
    assert sorted(issues) == [1802], "22 of 30 minutes is under 75 percent"
    issues = nights("2", trees_2=("success", 23, {QTESTS: "success"}, ""))
    assert "trees 2 took 23 of its 30 minutes" in issues[1803]["body"]
    assert nights("3")[1803]["state"] == "closed"


def test_two_machines_with_red_tests_file_each_file_once(nights):
    q, p = "q-system/.q-system/tests/test_a.py", "plugins/prd-os/tests/test_b.py"
    red = ("failure", 9, {QTESTS: "failure", "prd-os tests": "failure"}, f"FAILED {q}::test_x - boom\nFAILED {p}::test_y\n")
    issues = nights("1", trees_1=red, trees_2=red)
    bodies = "".join(i["body"] for i in issues.values())
    assert bodies.count(f"`test-failed: {q}`") == 1 and bodies.count(f"`test-failed: {p}`") == 1
    assert "tests/plugins/" not in bodies, "a file of one directory filed under the other"
    assert issues[1802]["state"] == "closed", "the capability gate was whole and its finding is gone"
