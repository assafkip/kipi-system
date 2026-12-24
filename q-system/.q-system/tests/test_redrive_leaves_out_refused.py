"""A redrive the parallel gate refused is not picked again in the same tick (ASK-7444).

dispatch.log, 2026-12-24T09:12:27Z to 09:15:00Z: four passes in a row picked ASK-7562 (reviewer
redrive, PR 1630), the gate refused it beside the live ASK-7920 each time, and the repo started
nothing while ASK-7570 waited. Both redrives, the exclusion list and the gate below are the shipped
ones; only gh, the process table and the worker's fresh pick are stand-ins.
"""
import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "q-system/.q-system/scripts"
DISPATCH = (ROOT / "kipi-dispatch.sh").read_text()
SHA = "a" * 40
FILES = {"ASK-7920": "linear-worker.sh", "ASK-7562": "q-system/.q-system/scripts/linear-worker.sh",
         "ASK-7570": "README.md", "ASK-7571": "docs/SECURITY.md"}


def cut(start, end):
    a = DISPATCH.index(start)
    return DISPATCH[a:DISPATCH.index(end, a)]


BLOCKS = "\n".join((
    cut("capacity_pick_exclude() {", "# --- CAPACITY-LANE:END ---"),
    cut("# --- PARALLEL-LANE GATE:BEGIN", "# --- PARALLEL-LANE GATE:END ---"),
))
REDRIVES = cut("# --- REPAIR FIRST (ASK-7444)", "# --- END REPAIR FIRST ---")


def pr(number, ticket, kind):
    red_ci = kind == "red-ci"
    return {"number": number, "headRefName": f"sana/{ticket.lower()}", "headRefOid": SHA, "isDraft": False,
            "isCrossRepository": False, "url": f"https://x/{number}", "title": f"t ({ticket})",
            "statusCheckRollup": [
                {"__typename": "StatusContext", "context": "kipi/reviewer-approved",
                 "state": "SUCCESS" if red_ci else "FAILURE"},
                {"__typename": "CheckRun", "name": "validate", "status": "COMPLETED", "workflowName": "Validation",
                 "conclusion": "FAILURE" if red_ci else "SUCCESS"}]}


@pytest.fixture(params=["red-ci", "reviewer"])
def tick(request, tmp_path):
    """One pass: pass_(live, skip) returns (ticket started or "", tickets the pass refused)."""
    (tmp_path / "records").mkdir()
    (tmp_path / "gh").write_text(f"#!/bin/sh\ncat '{tmp_path}/board.json'\n")
    (tmp_path / "notify.sh").write_text(f"echo \"$*\" >> '{tmp_path}/pages'\n")
    (tmp_path / "gh").chmod(0o755)
    (tmp_path / "tickets.json").write_text("{}")
    (tmp_path / "floor.json").write_text('{"refuse_worktree_below_gb": 0}')
    (tmp_path / "issues.json").write_text(json.dumps(
        {t: {"description": f"Fix `{f}`."} for t, f in FILES.items()}))

    def world(*tickets):
        (tmp_path / "board.json").write_text(json.dumps(
            [pr(1630 + n, t, request.param) for n, t in enumerate(tickets)]))
        for n, t in enumerate(tickets):
            (tmp_path / "records" / f"pr-{1630 + n}.verdict.json").write_text(json.dumps(
                {"pr": 1630 + n, "issue": t, "verdict": "REQUEST CHANGES", "stated": "REQUEST CHANGES", "derived": "",
                 "source": "findings", "engine": "claude", "round": 1, "review": "", "head_sha": SHA, "ts": "now",
                 "usable": True}))

    def pass_(live, skip=""):
        (tmp_path / "pass.sh").write_text(f"""
REPO='{ROOT}'; TARGET_PATH='{tmp_path}'; TARGET_NAME=kipi-system; LOG='{tmp_path}/log'; NOTIFY="$KIPI_NOTIFY"
SHARED_LANE=1; CAPACITY_LANE=1; WORK_OUT=""; READY_IDS_FILE='{tmp_path}/ready'; PARALLEL_ISSUES_JSON='{tmp_path}/issues.json'
PASS_REFUSED=""; PASS_ASK_ON=""; PASS_ENTERED=x
say() {{ echo "$*" >> "$LOG"; }}
live_issues_in() {{ echo '{live}'; }}
{BLOCKS}
PICK_EXCLUDE="$(capacity_pick_exclude "$BRANCH_EXCLUDE")"
echo ASK-7570 > "$READY_IDS_FILE"
{REDRIVES}
[ -n "$NEXT" ] || NEXT=ASK-7570   # the board's pick, read only when no repair waits
if parallel_lane_gate; then echo "$NEXT|"; else echo "|$PASS_REFUSED"; fi
""")
        out = subprocess.run(["bash", str(tmp_path / "pass.sh")], capture_output=True, text=True, timeout=120, env={
            "PATH": f"{tmp_path}:/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin", "HOME": str(tmp_path),
            "KIPI_GH": str(tmp_path / "gh"), "KIPI_STATE_DIR": str(tmp_path), "KIPI_ATTEMPTS": str(tmp_path / "att.json"),
            "KIPI_VERDICT_DIR": str(tmp_path / "records"), "KIPI_NOTIFY": str(tmp_path / "notify.sh"),
            "KIPI_PS": "true", "KIPI_LANE_TICKETS": str(tmp_path / "tickets.json"), "KIPI_LANES_DIR": str(tmp_path / "lanes"),
            "KIPI_WORKTREE_REAPER_CONFIG": str(tmp_path / "floor.json"),
            "KIPI_DISPATCH_LANE_SKIP_ISSUES": skip, "BRANCH_EXCLUDE": pass_.branch_holds})
        assert out.returncode == 0, out.stderr
        started, refused = out.stdout.strip().split("|")
        return started, re.sub(",", " ", refused)

    pass_.branch_holds = ""
    pass_.world, pass_.dir = world, tmp_path
    return pass_


def test_the_next_pass_starts_the_fresh_pick(tick):
    tick.world("ASK-7562")
    started, refused = tick("ASK-7920")
    assert (started, refused.split()[0]) == ("", "ASK-7562")
    assert "sequential: ASK-7562 and ASK-7920 share files" in (tick.dir / "log").read_text()
    assert tick("ASK-7920", refused)[0] == "ASK-7570"


def test_the_next_pass_offers_the_next_redrive(tick):
    tick.world("ASK-7562", "ASK-7571")
    assert tick("ASK-7920", "ASK-7562")[0] == "ASK-7571"


def test_the_refused_redrive_stays_owed_and_starts_when_the_repo_frees(tick):
    tick.world("ASK-7562")
    tick("ASK-7920", tick("ASK-7920")[1])
    assert not (tick.dir / "pages").exists()
    assert "redrive" not in ((tick.dir / "att.json").read_text() if (tick.dir / "att.json").exists() else "")
    assert tick("")[0] == "ASK-7562"


@pytest.mark.parametrize("name", ["ci-redrive", "review-redrive"])
def test_the_selector_offers_the_next_candidate(name, tmp_path, monkeypatch, capsys):
    """The two selectors called directly: with every candidate left out, neither offers one."""
    for var, value in {"KIPI_ATTEMPTS": tmp_path / "att.json", "KIPI_LANES_DIR": tmp_path / "lanes", "KIPI_PS": "true",
                       "KIPI_LANE_TICKETS": tmp_path / "tickets.json", "KIPI_NOTIFY": tmp_path / "none"}.items():
        monkeypatch.setenv(var, str(value))
    (tmp_path / "tickets.json").write_text("{}")
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    cands = [{"issue": t, "pr": n, "head_sha": SHA, "branch": f"sana/{t.lower()}", "action": "rework", "reason": "r",
              "signature": "s", "failing_checks": ["validate"], "agent": "sana"}
             for n, t in ((1630, "ASK-7562"), (1631, "ASK-7571"))]
    pick = mod.cmd_redrive if name == "ci-redrive" else lambda c: mod.cmd_select(c, False)
    monkeypatch.setenv("KIPI_PICK_EXCLUDE", "ASK-7920 ASK-7562")
    assert pick(cands) == 0
    out, err = capsys.readouterr()
    assert "ASK-7571" in out and "ASK-7562" not in out
    assert "ASK-7562 PR #1630 is left out of this pass" in err
    monkeypatch.setenv("KIPI_PICK_EXCLUDE", "ASK-7562 ASK-7571")
    assert pick(cands) == 1


def test_a_branch_hold_does_not_reach_the_redrive(tick):
    """That hold ends for a redrive with the PR's next head, by its spent attempt, not after a day."""
    tick.world("ASK-7571")
    tick.branch_holds = "ASK-7571"
    assert tick("ASK-7920")[0] == "ASK-7571"
