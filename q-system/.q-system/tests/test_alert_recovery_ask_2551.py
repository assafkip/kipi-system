#!/usr/bin/env python3
"""ASK-2551: an alert's emitter can report recovery, and the open ticket closes.

Red/green: a failure files, the recovery closes it WITH the evidence, a recovery
with no open ticket files nothing. Linear is a stub in every test; the real
module's PYTEST refusal is asserted too, so no test here can reach the board.
"""
import importlib.util
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ticket_decision_double import every_line_files  # noqa: E402

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")


def _load():
    spec = importlib.util.spec_from_file_location(
        "alert_to_linear_recovery", os.path.join(SCRIPTS, "alert-to-linear.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mod = _load()

FAILED = "[example-repo] Daily podcast failed (2026-12-15): Resend send failed"
FAILED_NEXT_DAY = "[example-repo] Daily podcast failed (2026-12-16): Resend send failed"
OTHER = "[example-repo] Daily podcast failed (2026-12-15): RSS publish failed"


class RecoveryLinear:
    """Stateful stub: issueUpdate really moves the issue, so a close that does
    not call it leaves the ticket open and the test sees it."""
    TEAM_STATES_QUERY = "query { team { states { nodes } } }"
    ISSUE_UPDATE = "mutation { issueUpdate }"

    def __init__(self, update_succeeds=True):
        self.created = 0
        self.updates = []
        self.comments = []
        self.state_type = "unstarted"
        self.update_succeeds = update_succeeds

    def linear_api_key(self):
        return "stub"

    def graphql(self, query, variables):
        if "teams(filter" in query:
            return {"teams": {"nodes": [{"id": "team-1", "key": "ASK"}]}}
        if "labels(first" in query:
            return {"team": {"labels": {"nodes": [
                {"id": "l1", "name": "owner:sana"}, {"id": "l2", "name": "needs-triage"}]}}}
        if "projects(first" in query:
            return {"team": {"projects": {"nodes": []}}}
        if "issueCreate" in query:
            self.created += 1
            self.state_type = "unstarted"
            return {"issueCreate": {"success": True, "issue": {
                "id": f"iss-{self.created}", "identifier": f"ASK-{900 + self.created}",
                "url": "https://linear.example/x"}}}
        if "issue(id" in query:
            return {"issue": {"id": "iss-1", "identifier": "ASK-901",
                              "state": {"type": self.state_type}}}
        if query == self.TEAM_STATES_QUERY:
            return {"team": {"states": {"nodes": [
                {"id": "st-todo", "type": "unstarted", "position": 1},
                {"id": "st-done", "type": "completed", "position": 2}]}}}
        if "commentCreate" in query:
            self.comments.append(variables["input"]["body"])
            return {"commentCreate": {"success": True}}
        if query == self.ISSUE_UPDATE:
            self.updates.append(variables["input"]["stateId"])
            if self.update_succeeds:
                self.state_type = "completed"
            return {"issueUpdate": {"success": self.update_succeeds}}
        return {}


@pytest.fixture
def env(tmp_path, monkeypatch):
    fake = RecoveryLinear()
    monkeypatch.setattr(mod, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setenv("KIPI_LINEAR_QUEUE", str(tmp_path / "linear-queue.jsonl"))
    monkeypatch.setattr(mod, "_load_linear", lambda: fake)
    monkeypatch.setattr(mod, "_noise_log_path", lambda: str(tmp_path / "noise.log"))
    # This suite tests failure and recovery pairing, not RULE-2026-12-21-NOUNBUILDABLE: so every line
    # files here. The real decision runs in test_ticket_decision.py.
    every_line_files(monkeypatch, mod)
    return fake


def test_failure_files_then_recovery_closes_with_evidence(env):
    code, line = mod.file_alert(FAILED, now=1000.0)
    assert code == mod.EXIT_OK and env.created == 1 and env.state_type == "unstarted"

    code, line = mod.recover_alert(FAILED, "delivered via Resend at 06:23", now=2000.0)
    assert code == mod.EXIT_OK and "closed ASK-901" in line
    assert env.updates == ["st-done"], "the ticket was not moved to the Done state"
    assert env.state_type == "completed"
    assert len(env.comments) == 1
    assert "delivered via Resend at 06:23" in env.comments[0], "evidence not on the ticket"
    assert "Resend send failed" in env.comments[0], "the original alert is not quoted"
    assert env.created == 1, "a recovery opened a ticket"


def test_recovery_with_no_open_ticket_files_nothing(env):
    code, line = mod.recover_alert(FAILED, "delivered", now=1000.0)
    assert code == mod.EXIT_OK and "no open ticket" in line
    assert env.created == 0 and env.updates == [] and env.comments == []


def test_recovery_of_an_already_closed_ticket_does_nothing(env):
    mod.file_alert(FAILED, now=1000.0)
    env.state_type = "canceled"
    code, line = mod.recover_alert(FAILED, "delivered", now=2000.0)
    assert code == mod.EXIT_OK and "already closed" in line
    assert env.updates == [] and env.comments == []


def test_the_volatile_date_does_not_hide_the_ticket(env):
    """The recovery names the same failure on a later day; the fingerprint
    strips the date, so it must still find the open ticket."""
    mod.file_alert(FAILED, now=1000.0)
    code, line = mod.recover_alert(FAILED_NEXT_DAY, "delivered", now=2000.0)
    assert "closed ASK-901" in line and env.updates == ["st-done"]


def test_a_different_alert_is_not_closed_by_this_recovery(env):
    """Negative control: a recovery that closed everything would pass every test
    above. A different failure shape keeps its ticket."""
    mod.file_alert(OTHER, now=1000.0)
    code, line = mod.recover_alert(FAILED, "delivered", now=2000.0)
    assert "no open ticket" in line and env.updates == [] and env.state_type == "unstarted"


def test_a_recurrence_after_recovery_opens_a_fresh_ticket(env):
    mod.file_alert(FAILED, now=1000.0)
    mod.recover_alert(FAILED, "delivered", now=2000.0)
    code, line = mod.file_alert(FAILED_NEXT_DAY, now=3000.0)
    assert env.created == 2, "the recurrence did not open a new ticket"


def test_a_refused_close_is_reported_failed_and_the_ticket_stays_open(env):
    mod.file_alert(FAILED, now=1000.0)
    env.update_succeeds = False
    code, line = mod.recover_alert(FAILED, "delivered", now=2000.0)
    assert code == mod.EXIT_FAILED and "NOT applied" in line
    assert env.state_type == "unstarted"


def test_no_linear_key_is_a_setup_state_not_a_close(env, monkeypatch):
    def nokey():
        raise RuntimeError("none")
    monkeypatch.setattr(env, "linear_api_key", nokey)
    code, _ = mod.recover_alert(FAILED, "delivered", now=1000.0)
    assert code == mod.EXIT_NO_KEY


def test_a_queued_offline_failure_is_dropped_by_the_recovery(env, tmp_path):
    """The failure never reached Linear (outage) and sits in the retry queue. If
    it stayed there, the drain would file it AFTER the recovery was reported."""
    key, _ = mod._queue_for_retry(FAILED, mod.fingerprint(FAILED), "linear down")
    assert key
    code, line = mod.recover_alert(FAILED, "delivered", now=2000.0)
    assert "dropped 1 queued retry" in line
    q = mod._load_queue()
    assert not [i for i in q.pending_items() if i.get("fingerprint") == mod.fingerprint(FAILED)]


def test_cli_recovered_is_refused_under_pytest():
    """The real entry point: the fixture guard covers --recovered too."""
    rc = mod.main(["alert-to-linear.py", "--recovered", "--evidence", "x", FAILED])
    assert rc == mod.EXIT_REFUSED_FIXTURE


def test_cli_recovered_capture_hatch_marks_the_line(tmp_path, monkeypatch):
    cap = tmp_path / "cap.txt"
    monkeypatch.setenv("KIPI_ALERT_CAPTURE", str(cap))
    rc = mod.main(["alert-to-linear.py", "--recovered", "--evidence", "x", FAILED])
    assert rc == mod.EXIT_OK
    assert cap.read_text().startswith("RECOVERED: ")


def test_slack_notify_recovered_refuses_a_fixture_run():
    """slack-notify.sh --recovered rides the same fixture guards as a filing."""
    r = subprocess.run(
        ["bash", os.path.join(SCRIPTS, "slack-notify.sh"), "--recovered", FAILED, "ev"],
        capture_output=True, text=True, timeout=60,
        env={k: v for k, v in os.environ.items() if k != "KIPI_LINEAR_API_URL"})
    assert r.returncode == 4, (r.returncode, r.stderr)
