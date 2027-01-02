#!/usr/bin/env python3
"""A plain `gh pr merge --squash <n>` is allowed only on GitHub's own green (ASK-5997).

## The defect this pins

Consulting PR #701, 2026-11-30: `validate` and `kipi/reviewer-approved` both
success, mergeStateStatus CLEAN. GitHub refused `gh pr merge --auto` ("Pull
request is in clean status"), and merge-bypass-gate refused the plain merge. A
PR that went green before it was armed could never merge.

## How these run

Through the hook's stdin, with a FAKE `gh` first on PATH. The fake answers from
a scenario file and fails every call it does not recognise, so no case here can
reach GitHub, and an unrecognised call reads as "unknown", the deny direction.

REF HATCH: point KIPI_MBG_GATE at an older gate. Measured 2026-11-30:
  origin/main (pre-fix): 2 failed (the ALLOW case; the head-sha read), 7 passed.
  PR #974 round-1 build: 3 failed (status hiding a failed run, --merge/--rebase
  allowed, slow gh killed at the 5s hook timeout), 6 passed.
  PR #974 round-2 build: 3 failed (allow path at 0.9s/call, receipt path
  starved by the shared budget, --match-head-commit refused), 10 passed.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
GATE = Path(os.environ.get("KIPI_MBG_GATE")
            or (HERE.parent / "scripts" / "merge-bypass-gate.py"))

HEAD = "a" * 40
OLD = "b" * 40

FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
scen = json.load(open(os.environ["FAKE_GH_SCENARIO"]))
key = " ".join(sys.argv[1:])
with open(os.environ["FAKE_GH_SCENARIO"] + ".calls", "a") as fh:
    fh.write(key + "\n")
if scen.get("__sleep__"):
    import time
    time.sleep(scen["__sleep__"])
    with open(os.environ["FAKE_GH_SCENARIO"] + ".calls", "a") as fh:
        fh.write("done " + key + "\n")
for prefix, body in scen.items():
    if key.startswith(prefix):
        if isinstance(body, dict) and "__fail__" in body:
            sys.stderr.write(body["__fail__"])
            sys.exit(1)
        print(body if isinstance(body, str) else json.dumps(body))
        sys.exit(0)
sys.stderr.write("fake gh: no answer for " + key + "\n")
sys.exit(1)
'''


def _ok_status(sha):
    return {"sha": sha, "total_count": 1,
            "statuses": [{"context": "kipi/reviewer-approved", "state": "success"}]}


def _ok_runs(sha):
    return {"total_count": 1, "check_runs": [
        {"id": 7, "name": "validate", "head_sha": sha, "status": "completed",
         "conclusion": "success", "app": {"id": 15368}}]}


def _green_scenario():
    return {
        "pr view 701 --json": {"state": "OPEN", "headRefOid": HEAD,
                               "baseRefName": "main", "mergeStateStatus": "CLEAN"},
        "api repos/{owner}/{repo}/branches/main/protection/required_status_checks": {
            "contexts": ["validate", "kipi/reviewer-approved"],
            "checks": [{"context": "validate", "app_id": 15368},
                       {"context": "kipi/reviewer-approved", "app_id": None}]},
        f"api repos/{{owner}}/{{repo}}/commits/{HEAD}/status": _ok_status(HEAD),
        f"api repos/{{owner}}/{{repo}}/commits/{HEAD}/check-runs": _ok_runs(HEAD),
    }


def _with_clock(folder: Path, budget: float | None, answer: float) -> Path:
    """The hook beside its two helpers, with other limits. The shipped numbers are held by the
    settings test. On them every case here also asked how busy the Mac is: the file went red once
    in five runs at load 88, with nothing broken (PR #1688)."""
    folder.mkdir(exist_ok=True)
    for name in ("spec-merge-gate.py", "hook_fail_closed.py", "road-repair.py"):
        shutil.copy(GATE.parent / name, folder / name)
    text = GATE.read_text()
    for name, value in (("_GH_BUDGET_S", budget), ("_GREEN_LOOKUP_BUDGET_S", budget), ("_ANSWER_TIMEOUT_S", answer)):
        if value is not None:
            text, n = re.subn(rf"^{name} = [\d.]+", f"{name} = {value}", text, flags=re.M)
            assert n == 1, name
    (folder / GATE.name).write_text(text)
    return folder / GATE.name


def _run(tmp_path: Path, scenario: dict, command: str, gate: Path | None = None):
    gate = gate or _with_clock(tmp_path / "patient", 50, 55)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH, encoding="utf-8")
    gh.chmod(0o755)
    scen = tmp_path / "scenario.json"
    scen.write_text(json.dumps(scenario), encoding="utf-8")
    env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
               FAKE_GH_SCENARIO=str(scen))
    payload = json.dumps({"tool_name": "Bash", "cwd": str(tmp_path),
                          "tool_input": {"command": command}})
    proc = subprocess.run([sys.executable, str(gate)], input=payload, env=env,
                          capture_output=True, text=True, timeout=60)
    out = proc.stdout.strip()
    decision = json.loads(out)["hookSpecificOutput"].get("permissionDecision") if out else None
    calls_file = Path(str(scen) + ".calls")
    calls = calls_file.read_text().splitlines() if calls_file.exists() else []
    return decision, out, calls


PLAIN = "gh pr merge --squash 701"


def test_clean_and_all_required_success_on_head_is_allowed(tmp_path):
    decision, out, calls = _run(tmp_path, _green_scenario(), PLAIN)
    assert decision is None, out
    # The required list was READ from protection, not assumed.
    assert any("required_status_checks" in c for c in calls), calls


def test_one_required_check_pending_is_denied(tmp_path):
    s = _green_scenario()
    s[f"api repos/{{owner}}/{{repo}}/commits/{HEAD}/status"] = {
        "sha": HEAD, "total_count": 1,
        "statuses": [{"context": "kipi/reviewer-approved", "state": "pending"}]}
    decision, out, _ = _run(tmp_path, s, PLAIN)
    assert decision == "deny", out
    assert "may not outrank a required check" in out


def test_success_on_an_older_sha_but_not_on_head_is_denied(tmp_path):
    """Green on OLD, a real in-progress run on HEAD (a push after review).

    The fake answers OLD green on purpose, so a gate that looked up any sha but
    the current head would ALLOW here. The second assert pins that the head was
    the sha actually read (PR #974 r1: the old guard could not fail).
    """
    s = _green_scenario()
    s[f"api repos/{{owner}}/{{repo}}/commits/{OLD}/status"] = _ok_status(OLD)
    s[f"api repos/{{owner}}/{{repo}}/commits/{OLD}/check-runs"] = _ok_runs(OLD)
    s[f"api repos/{{owner}}/{{repo}}/commits/{HEAD}/check-runs"] = {
        "total_count": 1, "check_runs": [
            {"id": 9, "name": "validate", "head_sha": HEAD, "status": "in_progress",
             "conclusion": None, "app": {"id": 15368}}]}
    decision, out, calls = _run(tmp_path, s, PLAIN)
    assert decision == "deny", out
    assert any(HEAD in c and "/check-runs" in c for c in calls), calls


def _unpinned(s):
    s["api repos/{owner}/{repo}/branches/main/protection/required_status_checks"] = {
        "contexts": ["validate", "kipi/reviewer-approved"], "checks": []}
    return s


def test_unpinned_required_checks_all_success_is_allowed(tmp_path):
    """The legacy `contexts`-only protection shape, no app pins at all."""
    decision, out, _ = _run(tmp_path, _unpinned(_green_scenario()), PLAIN)
    assert decision is None, out


def test_a_success_status_does_not_hide_a_failed_same_name_run(tmp_path):
    """Unpinned `validate`: a success STATUS named validate next to a failed
    validate RUN. GitHub blocks this; the gate must not call it green."""
    s = _unpinned(_green_scenario())
    st = _ok_status(HEAD)
    st["statuses"].append({"context": "validate", "state": "success"})
    st["total_count"] = 2
    s[f"api repos/{{owner}}/{{repo}}/commits/{HEAD}/status"] = st
    runs = _ok_runs(HEAD)
    runs["check_runs"][0]["conclusion"] = "failure"
    s[f"api repos/{{owner}}/{{repo}}/commits/{HEAD}/check-runs"] = runs
    decision, out, _ = _run(tmp_path, s, PLAIN)
    assert decision == "deny", out


def test_match_head_commit_on_the_head_is_allowed_and_elsewhere_denied(tmp_path):
    ok, out, _ = _run(tmp_path, _green_scenario(),
                      f"gh pr merge --squash --match-head-commit {HEAD} 701")
    assert ok is None, out
    bad, out, _ = _run(tmp_path, _green_scenario(),
                       f"gh pr merge --squash --match-head-commit {OLD} 701")
    assert bad == "deny", out
    short, out, _ = _run(tmp_path, _green_scenario(),
                         "gh pr merge --squash --match-head-commit abc 701")
    assert short == "deny", out


def test_the_receipt_path_is_not_starved_by_the_green_lookup(tmp_path):
    """Unprotected base + a green receipt for the head. Round 2 asked GitHub twice for the
    protection and the head, and denied this on a spent budget. The answer to the required checks
    has to go: with it the merge passes as green and the receipt is never read (PR #1688)."""
    s = _green_scenario()
    del s["api repos/{owner}/{repo}/branches/main/protection/required_status_checks"]
    s["api repos/{owner}/{repo}/branches/main/protection"] = {
        "__fail__": "gh: Branch not protected (HTTP 404)"}
    rec = tmp_path / ".prd-os" / "pr-receipts"
    rec.mkdir(parents=True)
    (rec / "pr-701.json").write_text(json.dumps({"result": "green", "sha": HEAD}))
    decision, out, calls = _run(tmp_path, s, PLAIN)
    assert decision is None, out
    assert len(calls) == 5, calls   # the PR, then its four lists, and nothing after them


def test_merge_commit_and_rebase_stay_denied_even_when_green(tmp_path):
    for cmd in ("gh pr merge --merge 701", "gh pr merge --rebase 701",
                "gh pr merge 701"):
        decision, out, _ = _run(tmp_path, _green_scenario(), cmd)
        assert decision == "deny", (cmd, out)


# Longer than any limit here, and then the call answers. So only the hook's own clock can end a case
# that uses it. The bound itself is held by the settings test below, not by a stopwatch: this one
# took 4.82 s against 4.8 on a busy Mac, with nothing broken (PR #1688).
HANGS = 20


def test_a_slow_github_still_ends_in_a_deny(tmp_path):
    """The round-1 build was killed at 5s here and emitted nothing, taking a
    chained push to main with it (PR #974 r1)."""
    s = _green_scenario()
    s["__sleep__"] = HANGS
    decision, out, _ = _run(tmp_path, s, PLAIN + " && git push origin main", GATE)
    assert decision == "deny", out


def test_the_hook_answers_well_before_the_runner_ends_it():
    """A hook that is ended says nothing, and the command goes through. The room is for what the
    hook's clock cannot see: the shell and python's start took 0.61 s at most in 310 starts."""
    repo = HERE.parents[2]
    spec = importlib.util.spec_from_file_location("mbg_limits", GATE)
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    files = [p for p in (repo / ".claude/settings.json", repo / "settings-template.json") if p.is_file()]
    limits = [hook["timeout"] for p in files
              for group in json.loads(p.read_text())["hooks"]["PreToolUse"] for hook in group["hooks"]
              if GATE.name in hook.get("command", "")]
    assert files and len(limits) == len(files), (files, limits)
    assert gate._GH_BUDGET_S < gate._ANSWER_TIMEOUT_S <= min(limits) - 1.5


def test_a_test_of_the_wording_does_not_race_the_gates_clock():
    """A test that asks classify() in its own process wants the meaning of a command. On a busy machine
    the gate's 3.2 seconds ran out first and a safe merge read as refused (ASK-8300)."""
    asked = []
    for path in sorted([*(HERE.parent / "scripts").glob("test_*.py"), *HERE.glob("test_*.py")]):
        text = path.read_text(encoding="utf-8")
        if GATE.name not in text or not re.search(r"(?<!def _load_)\bclassify\(\w", text) or path == Path(__file__):
            continue
        spec = importlib.util.spec_from_file_location(f"clock_{path.stem}", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        classify = (mod._load_classify()[0] if hasattr(mod, "_load_classify")
                    else mod._load_gate().classify if hasattr(mod, "_load_gate") else getattr(mod, "classify", None))
        if classify is not None:
            asked.append((path.name, classify.__globals__["_GH_BUDGET_S"]))
    assert len(asked) >= 6, asked
    assert [a for a in asked if a[1] < 60] == []


@pytest.mark.parametrize("command, want", [("git push origin x", "deny"), ("ls -la", None)])
def test_a_decision_that_hangs_is_answered_at_the_deadline(tmp_path, command, want):
    """Whatever hangs: git has its own 3 s a call, and the budget for GitHub does not see it."""
    text = GATE.read_text()
    start = "    if not command or not command.strip():\n"
    assert text.count(start) == 1
    slow = tmp_path / GATE.name
    slow.write_text(text.replace(start, f"    time.sleep({HANGS})\n    return 'deny', 'too late'\n" + start))
    decision, out, _ = _run(tmp_path, {}, command, slow)
    assert decision == want and "too late" not in out, out
    assert ("the time for this check is up" in out) == (want == "deny"), out


def test_lookup_error_is_denied(tmp_path):
    s = _green_scenario()
    del s["api repos/{owner}/{repo}/branches/main/protection/required_status_checks"]
    decision, out, _ = _run(tmp_path, s, PLAIN)
    assert decision == "deny", out


def test_admin_is_denied_even_when_github_is_green(tmp_path):
    decision, out, calls = _run(tmp_path, _green_scenario(),
                                "gh pr merge --squash --admin 701")
    assert decision == "deny", out
    assert calls == [], "an --admin merge must be refused before any lookup"


def test_env_prefix_is_denied_even_when_github_is_green(tmp_path):
    decision, out, _ = _run(tmp_path, _green_scenario(),
                            "GH_REPO=x/y gh pr merge --squash 701")
    assert decision == "deny", out


def test_the_allow_path_asks_for_the_four_lists_at_once(tmp_path):
    """Round 2's serial four-call lookup denied a green PR on a slow GitHub,
    re-wedging the exact case ASK-5997 fixes (PR #974 r2)."""
    s = _green_scenario()
    s["__sleep__"] = 2
    decision, out, calls = _run(tmp_path, s, PLAIN)
    assert decision is None, out
    assert [c.startswith("done ") for c in calls] == [False, True] + [False] * 4 + [True] * 4, calls


# --- ASK-4947: the plain merge asks the work-order gate too ---------------------------------

ARM = "gh pr merge --auto --squash 701"


def _order(tmp_path, status, url="https://github.com/o/r.git"):
    """A checkout with work orders, and PR 701 that changes one of them."""
    (tmp_path / ".prd-os/issues").mkdir(parents=True)
    (tmp_path / ".prd-os/issues/ASK-9.md").write_text("x\n")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", url], check=True)
    s = _green_scenario()
    s["pr view 701 --json"].update(number=701, headRefName="b", title="t", body="")
    s["api repos/{owner}/{repo}/pulls/701/files?per_page=100&page=1"] = "modified\t.prd-os/issues/ASK-9.md"
    s["api repos/{owner}/{repo}/contents/.prd-os/issues?ref="] = "ASK-9.md"
    s["api -H Accept: application/vnd.github.raw repos/{owner}/{repo}/contents/.prd-os/issues/ASK-9.md"] = (
        f"---\nid: ASK-9\nstatus: {status}\n---\n")
    return s


@pytest.mark.parametrize("command", [ARM, PLAIN, "gh pr merge --auto --squash https://github.com/o/r/pull/701"])
def test_an_open_work_order_is_denied(tmp_path, command):
    """Six PRs merged like this on 2026-12-23."""
    decision, out, _ = _run(tmp_path, _order(tmp_path, "in-progress"), command)
    assert decision == "deny" and "ASK-9.md" in out and "in-progress" in out, out
    assert "gh pr merge" not in out, "it tells the reader to give the refused command again"


def test_an_open_order_is_denied_after_a_cd_into_the_checkout(tmp_path):
    """PR 1704 merged like this on 2026-12-24, while main's hook did not ask for the order."""
    lane = tmp_path / "lane"
    decision, out, _ = _run(tmp_path, _order(lane, "in-progress"), f"cd {lane} && {PLAIN}")
    assert decision == "deny" and "ASK-9.md" in out, out


def test_a_closed_work_order_is_allowed(tmp_path):
    decision, out, calls = _run(tmp_path, _order(tmp_path, "closed"), ARM)
    assert decision is None and not out, out
    assert any("ASK-9.md" in c for c in calls), calls


def test_an_order_that_another_pr_closed_does_not_cover_this_one(tmp_path):
    """PRs 1513 and 1558 merged like this. Only a session is asked, so the hook has to say it is one."""
    s = _order(tmp_path, "closed")
    s["pr view 701 --json"].update(title="Something else (ASK-9)")
    s["api repos/{owner}/{repo}/pulls/701/files?per_page=100&page=1"] = "modified\tq-system/x.py"
    decision, out, _ = _run(tmp_path, s, ARM)
    assert decision == "deny" and "another PR closed it" in out, out


def test_a_merge_that_names_no_pr_is_asked_for_the_branchs_own(tmp_path):
    """`gh pr merge --auto --squash` takes the current branch's PR. PR #1688 round 1: it went unasked."""
    s = _order(tmp_path, "in-progress")
    s["pr view --json number"] = {"number": 701}
    decision, out, _ = _run(tmp_path, s, "gh pr merge --auto --squash")
    assert decision == "deny" and "ASK-9.md" in out, out


def test_a_branch_whose_pr_github_does_not_name_goes_on_with_a_note(tmp_path):
    decision, out, _ = _run(tmp_path, _order(tmp_path, "in-progress"), "gh pr merge --auto --squash")
    assert decision is None
    _one_note(out)


@pytest.mark.parametrize("status, slow", [("closed", 0), ("in-progress", 0), ("closed", 3)],
                         ids=["another PR closed the order", "open order", "slow GitHub"])
def test_pr_owner_gets_no_word_from_the_hook_about_an_order(tmp_path, monkeypatch, status, slow):
    """It asks the order gate itself, and it takes any word on an allow for no allow. The real call."""
    spec = importlib.util.spec_from_file_location("pr_owner", GATE.parent / "pr-owner.py")
    po = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(po)
    s = _order(tmp_path, status)
    s["pr view 701 --json"].update(title="Something else (ASK-9)")
    s["api repos/{owner}/{repo}/pulls/701/files?per_page=100&page=1"] = "modified\tq-system/x.py"
    s["__sleep__"] = slow
    _run(tmp_path, s, "true")   # writes the fake gh and its scenario
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_GH_SCENARIO", str(tmp_path / "scenario.json"))
    monkeypatch.setattr(po, "MERGE_GATE", GATE)
    monkeypatch.setattr(po, "gh_env", lambda: dict(os.environ))
    assert po.merge_gate_verdict(ARM.split()[1:], str(tmp_path)) == ""


def test_an_order_gate_that_cannot_tell_does_not_block_a_merge(tmp_path):
    s = _order(tmp_path, "in-progress")
    s["pr view 701 --json"] = {"__fail__": "HTTP 502"}
    decision, out, _ = _run(tmp_path, s, ARM)
    assert decision is None
    _one_note(out)


def _one_note(out):
    note = json.loads(out)["hookSpecificOutput"]
    assert set(note) == {"hookEventName", "additionalContext"}, note
    assert "was not checked, and the merge goes on" in note["additionalContext"], note
    assert "\n" not in note["additionalContext"], note


@pytest.mark.parametrize("body", [None, "raise RuntimeError('boom')\n", "import sys; sys.exit(2)\n"],
                         ids=["not there", "crashes", "refuses with no reason"])
def test_a_broken_order_gate_lets_the_merge_through_and_says_so(tmp_path, body):
    """This hook stands in front of every merge, so a fault in the gate it asks may not stop one."""
    alone = tmp_path / "alone"
    alone.mkdir()
    gate = alone / GATE.name
    gate.write_text(_with_clock(tmp_path / "patient", 50, 55).read_text())
    if body is not None:
        (alone / "spec-merge-gate.py").write_text(body)
    decision, out, _ = _run(tmp_path, _order(tmp_path, "in-progress"), ARM, gate)
    assert decision is None, out
    _one_note(out)


def test_another_repos_pr_is_not_judged_by_this_checkouts_orders(tmp_path):
    s = _order(tmp_path, "in-progress", url="git@github.com:o/other.git")
    assert _run(tmp_path, s, "gh pr merge --auto --squash https://github.com/o/r/pull/701")[0] is None


def test_a_plain_merge_reads_the_order_beside_the_checks(tmp_path):
    """One after the other, 3 of 10 plain merges of a green PR ran out of time on 2026-12-24."""
    s = _order(tmp_path, "closed")
    s["__sleep__"] = 2
    _, _, calls = _run(tmp_path, s, PLAIN)
    first = {word: next(i for i, c in enumerate(calls) if word in c) for word in ("/files", "/check-runs")}
    assert first["/files"] < first["/check-runs"], calls


def test_an_order_that_github_is_too_slow_to_show_is_refused(tmp_path):
    """Silence and a note both let the merge go on unasked. The text may not send the reader round."""
    s = _order(tmp_path, "in-progress")
    s["__sleep__"] = HANGS
    # The shipped budget. The watch is held back: on a busy Mac it may speak first, in its own words.
    decision, out, _ = _run(tmp_path, s, ARM, _with_clock(tmp_path / "budget", None, 55))
    assert decision == "deny" and "the work order of 701 was not read" in out, out
    assert "gh pr merge" not in out, out


URL, WHEN = "https://github.com/o/r/actions/runs/5", "2026-12-29T07:32:20Z"
JUDGED = {"path": ".github/workflows/road.yml", "event": "workflow_run", "head_branch": "main", "head_sha": OLD}


def _judged(s, run=JUDGED, said="success"):
    """GitHub's own record of the run that a green kipi/road names."""
    at = "api repos/{owner}/{repo}/actions/runs/5"
    job = {"name": f"road {HEAD}", "status": "completed", "started_at": WHEN, "completed_at": WHEN,
           "steps": [{"name": "kipi/road is green", "conclusion": said}]}
    return {at + "/jobs": {"total_count": 1, "jobs": [job]}, at: run, **s}


DONE, OPEN = ({"status": a, "conclusion": b, "app": {"id": 15368}} for a, b in (("completed", "success"), ("in_progress", None)))
BOT, MAC = "github-actions[bot]", "assafkip"


@pytest.mark.parametrize("run, history, app, want", [
    (DONE, [], 15368, "deny"), (DONE, [("success", BOT)], 15368, None), (OPEN, [], 15368, "deny"), (None, [], 15368, "deny"),
    (None, [("success", BOT)], 15368, None), (None, [("success", BOT), ("pending", BOT)], 15368, None),
    (None, [("success", BOT), ("success", MAC)], 15368, None),
    (None, [("success", MAC)], 15368, "deny"), (None, [("success", MAC), ("success", BOT)], 15368, "deny"),
    (None, [("pending", BOT), ("success", BOT)], 15368, "deny"), (None, [("success", None)], 15368, "deny"),
    (None, [("success", BOT)], 999, "deny"), (None, None, 15368, "deny"),
    (OPEN, [("success", BOT)], 15368, "deny"), (DONE, [("success", MAC)], 15368, "deny")])
@pytest.mark.parametrize("turned", [False, True], ids=["newest first", "the list turned round"])
def test_a_pinned_check_counts_only_from_github_actions_and_only_its_newest_word(tmp_path, run, history, app, want, turned):
    """The switch of ASK-3829, step C4. `history`: the statuses of kipi/road, newest first; None: GitHub shows no list.
    `gh` with the Mac's login can post a status of that name on any commit, also on top of the real one."""
    s = _green_scenario()
    s["api repos/{owner}/{repo}/branches/main/protection/required_status_checks"]["checks"].append(
        {"context": "kipi/road", "app_id": app})
    if run:
        runs = s[f"api repos/{{owner}}/{{repo}}/commits/{HEAD}/check-runs"]
        runs["check_runs"].append({"id": 8, "name": "kipi/road", "head_sha": HEAD, **run})
        runs["total_count"] = 2
    if history or history is None:
        said = s[f"api repos/{{owner}}/{{repo}}/commits/{HEAD}/status"]
        said["statuses"].append({"context": "kipi/road", "state": history[0][0] if history else "success"})
        said["total_count"] = 2
    rows = [{"id": 90 - i, "context": "kipi/road", "state": state, "creator": who and {"login": who},
             "target_url": URL, "created_at": WHEN}
            for i, (state, who) in enumerate(history or [])]
    listed = {"__fail__": "HTTP 502"} if history is None else rows[::-1] if turned else rows
    s = _judged({f"api repos/{{owner}}/{{repo}}/commits/{HEAD}/statuses": listed, **s})   # before /status, which it starts with
    decision, out, _ = _run(tmp_path, s, PLAIN)
    assert decision == want, out


@pytest.mark.parametrize("url, record, want", [
    (URL, {}, None), (None, {}, "deny"), (URL, {"run": {**JUDGED, "path": ".github/workflows/mine.yml"}}, "deny"),
    (URL, {"said": "skipped"}, "deny"), (URL, {"run": {"__fail__": "HTTP 502"}}, "deny")],
    ids=["the judge's", "names no run", "another workflow", "that run said waiting", "no answer"])
def test_a_green_from_a_pushed_workflow_does_not_open_the_plain_merge(tmp_path, url, record, want):
    """Same app, same creator as the real one: only GitHub's record of the run tells them apart (sp-14f2ae1c)."""
    s = _green_scenario()
    s["api repos/{owner}/{repo}/branches/main/protection/required_status_checks"]["checks"].append(
        {"context": "kipi/road", "app_id": 15368})
    s = {f"api repos/{{owner}}/{{repo}}/commits/{HEAD}/statuses": [
        {"id": 9, "context": "kipi/road", "state": "success", "creator": {"login": BOT}, "target_url": url, "created_at": WHEN}], **s}
    decision, out, _ = _run(tmp_path, _judged(s, **record), PLAIN)
    assert decision == want, out
    if want:   # the refusal names the cause, not a protection state that was read well
        assert "kipi/road" in out and ("no answer" in out) == ("__fail__" in str(record)), out


def test_the_run_and_its_jobs_are_asked_at_the_same_time(monkeypatch):
    """One after the other they spent the lookup's 3 seconds, and a real green was refused (PR #1888 r1)."""
    spec = importlib.util.spec_from_file_location("gate", GATE)
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    asked, github = [], _judged({})
    def parallel(calls, cwd, deadline):
        asked.append(len(calls))
        return [(0, json.dumps(github[" ".join(c).split("?")[0]]), "") for c in calls]
    monkeypatch.setattr(gate, "_gh_parallel", parallel)
    assert gate._the_judge_wrote({"target_url": URL, "created_at": WHEN}, HEAD, "main", ".", 0)
    assert asked == [2]
