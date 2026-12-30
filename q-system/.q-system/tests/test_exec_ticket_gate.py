"""RULE-2026-12-11-EXECTICKET: a ticket is for executing code, never a ticket of a plan (ASK-6861).

Rule-ID: RULE-2026-12-11-EXECTICKET

Every fixture under fixtures/exec_ticket/ was captured from Linear by
`exec-ticket-sweep.py --capture` (title, description and updatedAt verbatim, plus
the merged PR file lists GitHub returned). None is typed by hand. Three
fixtures that carried a client token were dropped before commit: this repo is
public (client-name-guard.py), and three more that named a case, a press outlet or
pricing research were swapped for engineering-only tickets for the same reason.

What each group pins:
  * RED, plan:       real plan tickets (Decide..., Plan for..., Decision:...) refuse.
  * RED, no code:    a research ticket with a check but no code path refuses.
  * GREEN:           real execution tickets pass, including the four titles that
                     tripped an earlier draft of the pattern (false positives).
  * DEFECT:          spillover and alert texts are never refused by a filer.
  * HOOK:            the real hook script, fed a captured payload, denies the plan
                     create and stays silent on the execution create.
  * CLOSE GUARD:     a ticket closed on a doc-only merge with unchecked items is
                     reopened; one closed by a code PR is not.
  * EVERY FILER:     each create path in ticket-producers.json runs the check.
"""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
QDIR = HERE.parent
ROOT = QDIR.parent.parent
SCRIPTS = QDIR / "scripts"
FIX = HERE / "fixtures" / "exec_ticket"
GATE_PATH = SCRIPTS / "exec_ticket_gate.py"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gate = _load("exec_ticket_gate", GATE_PATH)


# Named file by file so verify_select.py ties each captured fixture to this test.
# Loaded by id alone, a staged fixture had no owner and pulled the whole suite
# into the commit door (ASK-6861 first commit).
# ASK-3280.json was dropped in PR #1093 round 1: it carried a third party's given
# name. exec-ticket-sweep.py --capture now refuses that class (test below).
FIXTURE_FILES = (
    "ASK-3067.json",
    "ASK-3359.json",
    "ASK-4210.json",
    "ASK-4546.json",
    "ASK-4803.json",
    "ASK-5396.json",
    "ASK-5593.json",
    "ASK-5961.json",
    "ASK-6025.json",
    "ASK-6059.json",
    "ASK-6477.json",
    "ASK-6640.json",
    "ASK-6861.json",
    "ASK-834.json",
)


def test_fixture_list_matches_the_directory():
    assert sorted(p.name for p in FIX.glob("*.json")) == sorted(FIXTURE_FILES)


def fx(ident):
    return json.loads((FIX / f"{ident}.json").read_text())


def files_of(d):
    return list(d["merged_pr_files"].values())


def test_fixtures_are_captured_not_typed():
    for p in sorted(FIX.glob("*.json")):
        d = json.loads(p.read_text())
        assert d["captured_from"] == "linear-graphql", p.name
        assert re.match(r"^\d{4}-\d\d-\d\dT", d["updatedAt"]), p.name
        assert d["identifier"] == p.stem, p.name


@pytest.mark.parametrize("ident", ["ASK-6025", "ASK-5396"])
def test_red_plan_titles_refuse(ident):
    d = fx(ident)
    v = gate.check(d["title"], d["description"])
    assert v["plan"] and not v["ok"]
    assert any(r.startswith("plan:") for r in v["reasons"])


def test_red_no_code_path_refuses():
    d = fx("ASK-6059")
    v = gate.check(d["title"], d["description"])
    assert not v["ok"] and not v["plan"]
    assert any(r.startswith("no code path") for r in v["reasons"])


@pytest.mark.parametrize("ident", ["ASK-6861", "ASK-6477", "ASK-4546", "ASK-5593",
                                   "ASK-4803", "ASK-3067", "ASK-834"])
def test_green_execution_tickets_pass(ident):
    d = fx(ident)
    v = gate.check(d["title"], d["description"])
    assert v["ok"], (ident, v["reasons"])


@pytest.mark.parametrize("ident", ["ASK-5593", "ASK-4803", "ASK-3359", "ASK-3067", "ASK-4546"])
def test_code_titles_that_mention_plan_or_review_are_not_plans(ident):
    # Each one tripped an earlier draft of the pattern on the 2026-12-11 board.
    d = fx(ident)
    assert not gate.check(d["title"], d["description"])["plan"], ident


@pytest.mark.parametrize("ident", ["ASK-6640", "ASK-5961"])
def test_defect_reports_are_filed_never_refused(ident):
    d = fx(ident)
    out = gate.ensure(d["title"], d["description"], check_hint="a regression test passes",
                      defect=True)
    assert out.startswith(d["description"].rstrip()[:200])
    assert "Done when: a regression test passes" in out


@pytest.mark.parametrize("ident", ["ASK-6025", "ASK-5396"])
def test_a_hint_never_launders_a_plan(ident):
    d = fx(ident)
    with pytest.raises(gate.PlanTicketRefused):
        gate.ensure(d["title"], d["description"], check_hint="tests pass", defect=True)


def test_strict_ensure_refuses_no_code():
    d = fx("ASK-6059")
    with pytest.raises(gate.PlanTicketRefused) as exc:
        gate.ensure(d["title"], d["description"])
    assert "no code path" in str(exc.value)


# ---------------------------------------------------------------------------
# The real hook script, with a captured payload. No network on these paths.
# ---------------------------------------------------------------------------

def run_hook(tool_input, tmp_path):
    payload = {"hook_event_name": "PreToolUse", "tool_name": "mcp__linear__save_issue",
               "tool_input": tool_input}
    env = {**os.environ, "KIPI_EXEC_TICKET_LOG": str(tmp_path / "hook.jsonl")}
    res = subprocess.run([sys.executable, "-I", str(GATE_PATH), "--hook"],
                         input=json.dumps(payload), capture_output=True, text=True,
                         env=env, timeout=30)
    assert res.returncode == 0, res.stderr
    return res.stdout.strip()


def create_input(d):
    return {"team": "ASK", "project": "kipi-system", "title": d["title"],
            # RULE-2026-12-13-CONSUMER: a hand-filed create also declares who
            # works it; these cases test the shape rule, so they carry one.
            "description": d["description"] + DECLARATION}


DECLARATION = "\n\nConsumer: sana\nAction: fixes the named code path and merges the PR"


def test_hook_denies_a_plan_create(tmp_path):
    out = run_hook(create_input(fx("ASK-6025")), tmp_path)
    decision = json.loads(out)["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny"
    assert "RULE-2026-12-11-EXECTICKET" in decision["permissionDecisionReason"]
    assert "plan:" in decision["permissionDecisionReason"]
    row = json.loads((tmp_path / "hook.jsonl").read_text().splitlines()[-1])
    assert row["verdict"] == "deny"


def test_hook_allows_an_execution_create(tmp_path):
    assert run_hook(create_input(fx("ASK-6861")), tmp_path) == ""
    row = json.loads((tmp_path / "hook.jsonl").read_text().splitlines()[-1])
    assert row["verdict"] == "allow"


def test_hook_ignores_an_update_that_sets_no_state(tmp_path):
    assert run_hook({"id": "ASK-6861", "description": "Plan the thing"}, tmp_path) == ""


def test_hook_fails_open_on_garbage(tmp_path):
    res = subprocess.run([sys.executable, "-I", str(GATE_PATH), "--hook"], input="not json",
                         capture_output=True, text=True, timeout=30)
    assert res.returncode == 0 and res.stdout == ""


# ---------------------------------------------------------------------------
# Close guard
# ---------------------------------------------------------------------------

def test_plan_merge_close_flags_a_doc_only_close_with_work_left():
    d = fx("ASK-834")
    assert gate.plan_merge_close(d["description"], files_of(d))


def test_plan_merge_close_spares_a_code_pr_close():
    d = fx("ASK-6477")  # unchecked boxes, but its merged PR changed code
    assert gate.unchecked_items(d["description"])
    assert gate.plan_merge_close(d["description"], files_of(d)) == ""


def test_an_unreadable_pr_is_never_read_as_doc_only():
    d = fx("ASK-834")
    assert gate.plan_merge_close(d["description"], [None]) == ""


def test_done_guard_refuses_unchecked_and_plan_only(monkeypatch):
    d_doc = fx("ASK-4210")  # closed on a PRD-only merge, no boxes
    states = {"nodes": [{"id": "s-done", "name": "Done", "type": "completed"},
                        {"id": "s-bl", "name": "Backlog", "type": "backlog"}]}

    def fake_linear(query, variables):
        return {"issue": {"description": d_doc["description"], "team": {"states": states},
                          "attachments": {"nodes": [{"url": u, "metadata": {"status": "merged"}}
                                                    for u in d_doc["merged_pr_files"]]}}}

    monkeypatch.setattr(gate, "_linear", fake_linear)
    monkeypatch.setattr(gate, "pr_files", lambda u: d_doc["merged_pr_files"][u])
    why, _ = gate.done_guard({"id": "ASK-4210", "state": "Done"})
    assert "plan or doc files" in why
    why, detail = gate.done_guard({"id": "ASK-4210", "state": "Backlog"})
    assert why == "" and detail == "not a completed state"
    d834 = fx("ASK-834")
    monkeypatch.setattr(gate, "pr_files", lambda u: [])
    why, _ = gate.done_guard({"id": "ASK-834", "state": "s-done",
                              "description": d834["description"]})
    assert "unchecked" in why


def test_reopen_job_reopens_a_plan_merge(tmp_path):
    reopen = _load("linear_not_done_reopen", SCRIPTS / "linear-not-done-reopen.py")
    d = fx("ASK-834")
    url = next(iter(d["merged_pr_files"]))
    issue = {"id": "u1", "identifier": "ASK-834", "state": {"type": "completed"},
             "description": d["description"], "labels": {"nodes": []},
             "attachments": {"nodes": [{"url": url, "createdAt": "2026-11-08T10:00:00Z",
                                        "metadata": {"status": "merged",
                                                     "mergedAt": "2026-11-08T11:00:00Z"}}]},
             "history": {"nodes": []}, "comments": {"nodes": []}}
    files = reopen.read_pr_files([issue], tmp_path / "pr-files.json",
                                 fetch=lambda u: d["merged_pr_files"][u])
    got = reopen.decide(issue, {}, {}, files)
    assert got["reopen"] and got["label"] == reopen.PLAN_MERGE
    assert "plan-merge" in reopen.NEXT
    # Without the file lists, the pre-ASK-6861 rule holds: no hold label, no reopen.
    assert not reopen.decide(issue, {}, {}, None)["reopen"]
    # A marker from an earlier reopen of this merge is respected.
    issue["comments"]["nodes"].append({"body": f"<!-- {reopen.MARKER}: {url} -->"})
    assert not reopen.decide(issue, {}, {}, files)["reopen"]


# ---------------------------------------------------------------------------
# Every create path in the producer registry runs the check.
# ---------------------------------------------------------------------------

def unguarded(paths):
    """Create-path files that never call the exec-ticket check."""
    out = []
    for rel in paths:
        text = (ROOT / rel).read_text()
        if "exec_ticket_gate" not in text or ".ensure(" not in text and "_exec_shape(" not in text \
                and "plan_refusal" not in text and "exec_shape_reason" not in text:
            out.append(rel)
    return out


def registry_create_paths():
    reg = json.loads((QDIR / "ticket-producers.json").read_text())
    paths = set()
    for row in reg["producers"]:
        for p in row.get("create_paths") or []:
            if ":" not in p.split("/")[0]:
                paths.add(p)
    return sorted(paths)


def test_every_registered_create_path_runs_the_check():
    paths = registry_create_paths()
    # 7, not 8: cap-ladder.py stopped creating tickets when SPLIT was removed (road-08b).
    assert len(paths) >= 7, paths
    assert unguarded(paths) == []


def test_prd_runner_spillover_add_runs_the_check():
    assert unguarded(["plugins/prd-os/scripts/prd_runner.py"]) == []


def test_unguarded_detects_a_filer_without_the_check(tmp_path, monkeypatch):
    # Negative self-test: the scan must fail on a filer that skips the check.
    bad = tmp_path / "bad-filer.py"
    bad.write_text('ISSUE_CREATE = "mutation { issueCreate(input: $i) { success } }"\n')
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    assert unguarded(["bad-filer.py"]) == ["bad-filer.py"]


# --- PR #1093 round 1 ------------------------------------------------------------

@pytest.mark.parametrize("ident", ["ASK-5961", "ASK-6640"])
def test_hook_files_a_machine_defect_report_that_ensure_files(ident, tmp_path):
    """Major: the hook denied a drained alert that ensure(defect=True) had filed."""
    d = fx(ident)
    assert gate.check(d["title"], d["description"])["ok"] is False  # strict check refuses
    assert gate.is_machine_report(d["title"], d["description"])
    assert run_hook(create_input(d), tmp_path) == ""
    row = json.loads((tmp_path / "hook.jsonl").read_text().splitlines()[-1])
    assert row["verdict"] == "allow-defect"


def test_a_machine_marker_never_launders_a_plan(tmp_path):
    d = fx("ASK-6025")
    tin = {**create_input(d), "description": d["description"] + "\n<!-- kipi-alert-fingerprint: x -->"}
    assert json.loads(run_hook(tin, tmp_path))["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_drafter_plan_verdict_needs_no_draft():
    """Minor: the plan verdict reads the title only, so the drafter judges it
    before the model call. A draft must never be needed to reach it."""
    drafter = _load("linear_dor_drafter_x", SCRIPTS / "linear-dor-drafter.py")
    assert drafter.exec_shape_reason(fx("ASK-5396")["title"], "").startswith("draft not written")
    assert drafter.exec_shape_reason(fx("ASK-6861")["title"], "") == ""
    src = (SCRIPTS / "linear-dor-drafter.py").read_text()
    loop = src[src.index("def main"):]
    assert loop.index("exec_shape_reason(") < loop.index("draft_one(issue, args.timeout")


def test_capture_refuses_a_word_no_tracked_file_carries():
    """Blocker: a captured ticket carried a person's given name into this public repo."""
    sweep = _load("exec_ticket_sweep_x", SCRIPTS / "exec-ticket-sweep.py")
    assert sweep.unknown_names("Zorvath approved the plan in Linear", {"Linear"}) == ["Zorvath"]
    assert sweep.unknown_names("Linear ticket", {"Linear"}) == []


def test_an_already_done_run_proves_the_lines_it_names():
    text = "## The work is finished when\n1. The gate refuses it.\n- [ ] The report prints it.\n"
    assert "[x] A. Seen d: ok" in gate.land_seen("## The work is finished when\n\n- [ ] A.", "Line 1: ok", "d")
    one = gate.land_seen(text, "Line 1: hook exit 2\nLine 9: none", "2026-12-31")
    assert "1. The gate refuses it. Seen 2026-12-31: hook exit 2\n- [ ] The report" in one
    assert "1 line(s)" in gate.close_refusal(one, [], {}, ran="Line 1: hook exit 2")
    both = gate.land_seen(one, "Line 2: 24 of 24", "2026-12-31")
    assert "- [x] The report prints it. Seen 2026-12-31: 24 of 24" in both
    assert gate.close_refusal(both, [], {}) == "" == gate.close_refusal("Why.", [], {}, ran="$ x\nok")
    assert "proof" in gate.close_refusal("Why.", [], {})


def test_done_by_hand_reads_the_newest_merge(monkeypatch):
    prs = [{"url": f"https://github.com/o/r/pull/{n}", "metadata": {"status": "merged", "mergedAt": f"2026-12-{n}"}}
           for n in range(10, 18)]
    monkeypatch.setattr(gate, "pr_files", lambda url: [".prd-os/issues/x.md"] if url.endswith("17") else ["a.py"])
    issue = {"description": "Why.", "attachments": {"nodes": prs}, "team": {"states": {"nodes": []}}}
    assert "/17 merged with an order" in gate.done_guard({"id": "ASK-1", "state": "completed"}, issue)[0]
    monkeypatch.setattr(gate, "pr_files", lambda url: None)   # GitHub is away: the hourly job reads it again
    assert gate.done_guard({"id": "ASK-1", "state": "completed"}, issue)[0] == ""


def test_done_state_needs_a_proof_and_every_writer_of_done_asks_it():
    """Five scripts each picked the Done state by themselves, so no rule reached them all (ASK-8277)."""
    states = [{"id": "d2", "type": "completed", "position": 9}, {"id": "d1", "type": "completed", "position": 3}]
    assert gate.done_state(states, "the job ran clean") == "d1"
    assert gate.done_state(states, " ") == "" == gate.done_state([], "ran")
    own = re.compile(r"""get\("type"\) == (?:"completed"|target)""")
    assert own.search('n.get("type") == "completed"')
    assert [p.name for p in SCRIPTS.glob("*.py") if "issueUpdate" in p.read_text() and own.search(p.read_text())] == []
