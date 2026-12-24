#!/usr/bin/env python3
"""A ticket is created only for a named consumer with a concrete action.

Rule-ID: RULE-2026-12-24-CONSUMER, before that RULE-2026-12-13-CONSUMER (ASK-7043).
Founder, 2026-12-13: "if that reason shows that there isn't an agent that will
work on it or there isn't anything that they would actually do ... the ticket
should not have been created at all."

The red case is real: ASK-7043, ASK-7045 and ASK-7055 were disk-low alerts that
alert-to-linear.py filed on 2026-12-13 with owner:sana and nobody to work them.
Their message text below is copied from those tickets. On origin/main before
this change, the first test files a ticket (fake.created == 1).
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
GATE_PATH = os.path.join(SCRIPTS, "exec_ticket_gate.py")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


a2l = _load("alert_to_linear_cg", os.path.join(SCRIPTS, "alert-to-linear.py"))
gate = _load("exec_ticket_gate_cg", GATE_PATH)
FakeLinear = _load("t_a2l_cg", os.path.join(HERE, "test_alert_to_linear.py")).FakeLinear

# Copied from the three tickets (titles and alert bodies), 2026-12-13.
# The reaper's [disk-floor] alarm and dispatch's disk hold are pinned in
# test_disk_alarm_consumer.py: founder 2026-12-21, ASK-7790, "Never open a
# ticket on that stop".
DISK_LOW = {
    "ASK-7045": ("[consulting] Disk low on the fleet host: 3992 MB free and falling during the "
                 "2026-12-13 lanes (8.8 GB at 21:30"),
    "ASK-7055": ("[consulting] disk floor stalls the 2026-12-13 lanes: free disk swings 4.1-5.6 GB "
                 "with parallel lanes; worktree add, pr-review-agent.sh (exit 9) and Agent launches "
                 "all refuse under 5 GB."),
    # The janitor's escalation from PR #1169 (ASK-5453), not deployed yet.
    "disk-janitor": ("disk-janitor: PAGE internal disk at 3.10 GB free after cleanup, under the 5 GB "
                     "floor; largest dirs: ~/projects 40 GB"),
}
# A real defect with a code path: it still files.
WORKED = "launchd watchdog: com.kipi.linear-worker exited 1; see q-system/.q-system/scripts/linear-worker.sh log"
SPILLOVER = "spillover sp-abc123 (major) from ASK-12: foo.py crashes on an empty list"


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setattr(a2l, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setenv("KIPI_LINEAR_QUEUE", str(tmp_path / "linear-queue.jsonl"))
    f = FakeLinear()
    monkeypatch.setattr(a2l, "_load_linear", lambda: f)
    return f


@pytest.mark.parametrize("ident", sorted(DISK_LOW))
def test_red_a_disk_low_alert_files_no_ticket(ident, fake, tmp_path):
    code, line = a2l.file_alert(DISK_LOW[ident], now=1000.0)
    assert fake.created == 0, f"{ident}: a disk-low alert with no consumer opened a ticket"
    assert code == a2l.EXIT_OK and "no consumer" in line
    # Never dropped silently: the alert is in the local log.
    log = (tmp_path / "noise.log").read_text()
    assert "[no-consumer]" in log and DISK_LOW[ident][:40] in log


def test_a_run_time_spillover_split_files_no_ticket(fake, tmp_path):
    code, line = a2l.file_alert(SPILLOVER, now=1000.0)
    assert fake.created == 0 and "no consumer" in line
    assert "RULE-2026-12-13-SPILLCAP" in (tmp_path / "noise.log").read_text()


def test_a_refused_spillover_is_a_terminal_link_not_a_retry(fake):
    """PR #1177 review, major: exit 0 with no identifier read as `failed`, so the
    daily spillover check retried the row and alerted about it forever."""
    slc = _load("spillover_linear_check_cg", os.path.join(SCRIPTS, "spillover-linear-check.py"))
    code, line = a2l.file_alert(SPILLOVER, now=1000.0)
    link = slc.parse_filer_output(code, f"alert-to-linear: {line}\n", "")
    assert link["state"] == slc.NO_CONSUMER
    assert slc.is_linked({"linear": link}), "a refused row is retried forever"
    # Negative control: a real noise suppression still reads as failed.
    assert slc.parse_filer_output(0, "alert-to-linear: suppressed (noise)\n", "")["state"] == "failed"


def test_green_an_alert_with_a_consumer_and_action_still_files(fake):
    code, line = a2l.file_alert(WORKED, now=1000.0)
    assert code == a2l.EXIT_OK and fake.created == 1, line
    body = fake.create_input["description"]
    assert "Consumer: q-system/.q-system/scripts/linear-alert-triage.py" in body
    assert "Action: promotes it to linear-worker.sh" in body


@pytest.mark.parametrize("msg", [
    # Code defects that only MENTION disk: they have a fix, so they file.
    "disk-janitor: floor read FAILED (no worktree-disk-floor.py beside the copy); fallback 5 GB",
    "disk-janitor: 3 delete errors on run 123; see ~/.config/kipi/disk-janitor.log",
])
def test_a_disk_word_in_a_code_defect_still_files(msg, fake):
    code, line = a2l.file_alert(msg, now=1000.0)
    assert fake.created == 1, line


# --- the reopen door: fleet-health-daily.py ------------------------------------

fhd = _load("fleet_health_daily_cg", os.path.join(SCRIPTS, "fleet-health-daily.py"))


class ReopenLinear:
    ISSUE_UPDATE = "mutation issueUpdate"

    def __init__(self):
        self.updates = []

    def reopen_state_id(self, team_id):
        return "state-todo"

    def graphql(self, query, variables):
        self.updates.append(variables)
        return {"issueUpdate": {"success": True}}


def _closed(finding):
    return {"linear_id": "iss-1", "identifier": "ASK-1", "state_type": "completed",
            "team_id": "t", "description": "old body"}


def test_health_check_does_not_reopen_a_disk_low_finding():
    # The key shape finding_key() builds. No detector here measures disk today;
    # heartbeat-red mirrors heartbeat.py's GitHub issues, which is where a disk
    # condition would arrive. The gate is shape-based, so it holds for any row.
    finding = {"key": "fleet-health/heartbeat-red/disk-floor",
               "title": "Free disk is under the 10 GB floor",
               "body": "4.1 GB free on the Mac after the reaper ran."}
    ls = ReopenLinear()
    out = fhd._refresh_one(ls, finding, True, _closed(finding), "t", "fleet-health-daily.py")
    assert out == "existing" and ls.updates == [], "a disk-low ticket was reopened"


def test_health_check_still_reopens_a_finding_with_a_consumer():
    finding = {"key": "fleet-health/job", "title": "com.kipi.linear-worker exits 1",
               "body": "q-system/.q-system/scripts/linear-worker.sh exits 1 on every run."}
    ls = ReopenLinear()
    out = fhd._refresh_one(ls, finding, True, _closed(finding), "t", "fleet-health-daily.py")
    assert out == "reopened" and ls.updates[0]["input"]["stateId"] == "state-todo"


# --- the one judge -----------------------------------------------------------

@pytest.mark.parametrize("consumer,action", [
    ("sana", "fixes the retry loop in q-system/.q-system/scripts/foo.py and merges the PR"),
    ("q-system/.q-system/scripts/linear-worker.sh", "builds the named change and merges it"),
])
def test_consumer_problems_passes_a_real_consumer(consumer, action):
    assert gate.consumer_problems(consumer, action) == []


@pytest.mark.parametrize("consumer,action", [
    (None, "fixes the code and merges the PR"),
    ("nobody", "fixes the code and merges the PR"),
    ("the founder", "frees disk space on the Mac"),
    ("owner:sana", "fixes the code and merges the PR"),
    ("sana", None),
    ("sana", "owner: sana"),
    ("sana", "triage it later on"),
    ("sana", "investigate the disk usage"),
    ("sana", "fix it"),
])
def test_consumer_problems_refuses_nobody_or_no_action(consumer, action):
    assert gate.consumer_problems(consumer, action), (consumer, action)


def test_consumer_problems_leaves_a_runtime_pause_to_the_routing_layer(tmp_path, monkeypatch):
    paused = tmp_path / "launchd-paused.txt"
    paused.write_text("com.kipi.linear-route-decide  # paused for credit\n")
    monkeypatch.setattr(gate, "PAUSED_LABEL_FILES", (str(paused),))
    consumer = "q-system/.q-system/scripts/linear-route-decide.py"
    action = "routes it to the agent that fixes the chief code path it names"
    # A pause is a runtime fact, not a registry defect. Judging it here makes
    # the same shipped registry lint red on a paused Mac and green in CI.
    assert gate.consumer_problems(consumer, action) == []
    # The pause is not deleted: the routing layer still sees the dead label.
    assert gate.paused_consumer_labels(consumer) == {"com.kipi.linear-route-decide"}


def test_the_registry_lint_and_create_door_do_not_read_the_host_pause_ledger(tmp_path, monkeypatch):
    paused = tmp_path / ".config" / "kipi" / "launchd-paused.txt"
    paused.parent.mkdir(parents=True)
    paused.write_text("com.kipi.linear-route-decide  # paused for credit until 2027-01-11\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    tp = _load("ticket_producers_cg", os.path.join(SCRIPTS, "ticket_producers.py"))
    root = os.path.abspath(os.path.join(SCRIPTS, "..", "..", ".."))
    reg = tp.load(os.path.join(root, tp.REGISTRY_REL))
    assert tp.lint(reg, root) == []
    for row in reg["producers"]:
        why = tp.refusal(row["id"], row["create_paths"][0], root)
        assert why is None, f"{row['id']}: {why}"


def _paused_registry(tmp_path, routes=None):
    reg = {"producers": [{
        "id": "chief-routine-runs",
        "admission": "work",
        "signature": "daily routine-run check",
        "create_paths": ["chief:chief/linear.py"],
        "consumer": "q-system/.q-system/scripts/linear-route-decide.py",
        "action": "routes it to the agent that fixes the chief code path it names",
    }]}
    if routes is not None:
        reg["producers"][0]["routes"] = routes
    path = tmp_path / "ticket-producers.json"
    path.write_text(json.dumps(reg))
    return path


def test_a_paused_route_consumer_falls_back_to_the_next_route_consumer(tmp_path, monkeypatch):
    paused = tmp_path / "launchd-paused.txt"
    paused.write_text("com.kipi.linear-route-decide\n")
    monkeypatch.setattr(gate, "PAUSED_LABEL_FILES", (str(paused),))
    reg = _paused_registry(tmp_path, routes=[
        {"id": "chief-alert", "match": "chief-alert",
         "consumer": "q-system/.q-system/scripts/linear-route-decide.py",
         "action": "routes it to the agent that fixes the chief code path it names"},
        {"id": "chief-live", "match": "chief",
         "consumer": "sana",
         "action": "repairs the paused route in exec_ticket_gate.py and merges the PR"},
    ])
    v = gate.consumer_verdict(
        "chief-alert: run_failed", "daily routine-run check",
        "chief:chief/linear.py", path=str(reg))
    assert v["ok"], v
    assert v["consumer"] == "sana", v
    assert "exec_ticket_gate.py" in v["action"], v


def test_a_paused_route_consumer_falls_back_to_the_fleet_worker(tmp_path, monkeypatch):
    paused = tmp_path / "launchd-paused.txt"
    paused.write_text("com.kipi.linear-route-decide\n")
    monkeypatch.setattr(gate, "PAUSED_LABEL_FILES", (str(paused),))
    reg = _paused_registry(tmp_path)
    desc = ("daily routine-run check\n\n"
            "Consumer: q-system/.q-system/scripts/linear-route-decide.py\n"
            "Action: routes it to the agent that fixes the chief code path it names")
    v = gate.consumer_verdict("chief run_failed", desc,
                              "chief:chief/linear.py", path=str(reg))
    assert v["ok"], v
    assert v["consumer"] == gate.FLEET_WORKER, v
    # The rewrite must replace the stale declaration, not append a second one
    # that declared() would still read as the paused script.
    out = gate._with_declaration(desc, v)
    assert gate.declared(out)[0] == gate.FLEET_WORKER, out
    assert "linear-route-decide.py" not in out, out


def test_with_every_consumer_paused_the_ticket_waits_in_the_fleet_queue(tmp_path, monkeypatch):
    # Refused until 2026-12-24 (ASK-3962): the pause ended and nothing filed the ticket again.
    paused = tmp_path / "launchd-paused.txt"
    paused.write_text("com.kipi.linear-route-decide\ncom.kipi.linear-worker\n")
    monkeypatch.setattr(gate, "PAUSED_LABEL_FILES", (str(paused),))
    reg = _paused_registry(tmp_path)
    v = gate.consumer_verdict("chief run_failed", "daily routine-run check",
                              "chief:chief/linear.py", path=str(reg))
    assert (v["ok"], v["consumer"], v["action"]) == (True, gate.FLEET_WORKER, gate.FLEET_WORKER_ACTION), v
    assert "com.kipi.linear-worker" in v["waits"], v
    own = "Consumer: q-system/.q-system/scripts/linear-worker.sh\nAction: fixes the off-by-one in foo.py"
    v = gate.consumer_verdict("foo.py drops a row", own, gate.HOOK_CALLER)
    assert (v["ok"], v["action"], v["rewritten"]) == (True, "fixes the off-by-one in foo.py", False), v


def test_a_correct_hand_filed_ticket_is_not_refused_for_a_pause(tmp_path, monkeypatch):
    # The shipped registry: its hand-filed row names the worker with no action, and that row
    # is the first fallback.
    paused = tmp_path / "launchd-paused.txt"
    paused.write_text("com.kipi.linear-dor\n")
    monkeypatch.setattr(gate, "PAUSED_LABEL_FILES", (str(paused),))
    who = "Consumer: q-system/.q-system/scripts/linear-dor-drafter.py\nAction: "
    v = gate.consumer_verdict("foo.py drops a row", who + "adds the missing check to foo.py", gate.HOOK_CALLER)
    assert (v["ok"], v["consumer"], v["waits"]) == (True, gate.FLEET_WORKER, ""), v
    v = gate.consumer_verdict("foo.py drops a row", "Consumer: nobody\nAction: adds a check to foo.py", gate.HOOK_CALLER)
    assert v["ok"] is False, v


def test_a_paused_consumer_uses_the_declared_launchd_map(tmp_path, monkeypatch):
    paused = tmp_path / "launchd-paused.txt"
    paused.write_text("com.kipi.linear-dor\ncom.kipi.fleet-health\n")
    monkeypatch.setattr(gate, "PAUSED_LABEL_FILES", (str(paused),))
    assert gate.paused_consumer_labels(
        "q-system/.q-system/scripts/linear-dor-drafter.py") == {"com.kipi.linear-dor"}
    assert gate.paused_consumer_labels(
        "q-system/.q-system/scripts/fleet-health-daily.py") == {"com.kipi.fleet-health"}


def test_a_paused_alias_consumer_reroutes_to_a_live_consumer(tmp_path, monkeypatch):
    paused = tmp_path / "launchd-paused.txt"
    paused.write_text("com.kipi.linear-dor\n")
    monkeypatch.setattr(gate, "PAUSED_LABEL_FILES", (str(paused),))
    v = gate.consumer_verdict(
        "DoR drafter run failure",
        "<!-- kipi-key: linear-dor/run-failure -->\nThe nightly DoR draft failed",
        "q-system/.q-system/scripts/linear-dor-drafter.py")
    assert v["ok"], v
    assert v["consumer"] == gate.FLEET_WORKER, v


def test_ensure_refuses_a_stopped_route_and_declares_a_real_one():
    caller = os.path.join(SCRIPTS, "alert-to-linear.py")
    desc = a2l._alert_description(DISK_LOW["ASK-7045"], "fp")
    with pytest.raises(gate.NoConsumerRefused):
        gate.ensure("disk floor", desc, check_hint="x passes", defect=True, caller=caller)
    out = gate.ensure("watchdog", a2l._alert_description(WORKED, "fp"),
                      check_hint="a test passes", defect=True, caller=caller)
    assert "\nConsumer: " in out and "\nAction: " in out


def test_a_declaration_never_overrides_a_stopped_route():
    caller = os.path.join(SCRIPTS, "alert-to-linear.py")
    desc = a2l._alert_description(DISK_LOW["ASK-7045"], "fp") + "\nConsumer: sana\nAction: deletes caches under ~/.cache and merges nothing"
    assert gate.consumer_verdict("disk", desc, caller)["ok"] is False


def test_a_script_that_is_no_create_path_is_judged_on_shape_only():
    # prd_runner.py spillover add records a ledger row, not a ticket.
    v = gate.consumer_verdict("x", "y", "/somewhere/plugins/prd-os/scripts/prd_runner.py")
    assert v["ok"] and v.get("skipped")


# --- the hook door (mcp__linear__save_issue) ----------------------------------

BODY = ("Fix the off-by-one in q-system/.q-system/scripts/foo.py; "
        "test_foo.py red/green proves it.")


def run_hook(description, tmp_path):
    payload = {"hook_event_name": "PreToolUse", "tool_name": "mcp__linear__save_issue",
               "tool_input": {"team": "ASK", "project": "kipi-system",
                              "title": "foo.py drops the last row", "description": description}}
    env = {**os.environ, "KIPI_EXEC_TICKET_LOG": str(tmp_path / "hook.jsonl")}
    res = subprocess.run([sys.executable, "-I", GATE_PATH, "--hook"], input=json.dumps(payload),
                         capture_output=True, text=True, env=env, timeout=30)
    assert res.returncode == 0, res.stderr
    return res.stdout.strip()


def test_hook_denies_a_hand_filed_ticket_with_no_consumer(tmp_path):
    out = run_hook(BODY, tmp_path)
    reason = json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]
    assert "RULE-2026-12-13-CONSUMER" in reason and "no consumer" in reason


@pytest.mark.parametrize("decl", [
    "Consumer: nobody\nAction: fixes the off-by-one and merges the PR",
    "Consumer: sana\nAction: owner: sana",
])
def test_hook_denies_a_nobody_or_label_only_declaration(decl, tmp_path):
    assert "deny" in run_hook(f"{BODY}\n\n{decl}", tmp_path)


def test_hook_allows_a_ticket_with_consumer_and_action(tmp_path):
    decl = "Consumer: sana\nAction: fixes the off-by-one in foo.py and merges the PR"
    assert run_hook(f"{BODY}\n\n{decl}", tmp_path) == ""
