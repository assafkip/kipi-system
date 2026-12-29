#!/usr/bin/env python3
"""One ticket per red nightly, keyed by repo and workflow (ASK-7789).

The lines are the ones fleet-full-suite-scan.py builds, from two real chief
nightly logs (fixtures/nightly-red-chief-run-*.log), with the "[chief] " prefix
slack-notify.sh adds from KIPI_NOTIFY_LABEL. Linear is a fake; state is tmp.
Holds:
  * two nights with different failing sets and the green line share one key;
    another workflow or repo does not
  * a red main is exempt from the queue-line digest
  * the first real run lands on ASK-7108, not on a new ticket
  * a changed set comments now and replaces the fenced message in place
  * the green line closes the ticket through --recovered
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mod = _load("alert_to_linear_key", "alert-to-linear.py")
scan = _load("fleet_full_suite_scan_key", "fleet-full-suite-scan.py")

_ID = re.compile(r"\b(?:FAILED|ERROR) ((?:[\w./-]+\.py)(?:::[^\s]+)?)")


def _ids(fixture):
    return sorted(set(_ID.findall((HERE / "fixtures" / fixture).read_text())))


def _red(run, fixture, repo="chief", door=".github/workflows/validate.yml"):
    r = {"repo": repo, "door": door, "run": run, "conclusion": "failure", "failed": _ids(fixture)}
    return "[" + repo + "] " + scan.red_line("acme", r)


NIGHT_1222 = _red(51035629510, "nightly-red-chief-run-51035629510.log")
NIGHT_1221 = _red(50781875247, "nightly-red-chief-run-50781875247.log")
GREEN = "[chief] " + scan.green_line("acme", {"repo": "chief", "door": ".github/workflows/validate.yml",
                                              "run": 51200000000})


def test_two_real_nights_and_the_green_line_share_one_key():
    assert NIGHT_1222 != NIGHT_1221
    assert mod.fingerprint(NIGHT_1222) == mod.fingerprint(NIGHT_1221) == mod.fingerprint(GREEN)


def test_another_workflow_or_repo_is_another_ticket():
    """The negative control: a cut that kept only "nightly red" would pass above."""
    other_wf = _red(1, "nightly-red-chief-run-51035629510.log", door=".github/workflows/gates.yml")
    other_repo = _red(1, "nightly-red-chief-run-51035629510.log", repo="kipi-system",
                      door=".github/workflows/gates.yml")
    prints = {mod.fingerprint(x) for x in (NIGHT_1222, other_wf, other_repo)}
    assert len(prints) == 3


def test_the_chief_nightly_key_takes_over_its_old_ticket():
    assert mod._SUCCEEDS == {mod.fingerprint(NIGHT_1222): "ASK-7108",
                             mod.fingerprint(CHIEF_MOVER): "ASK-8247"}


CHIEF_MOVER = "[kipi-system] launchd watchdog: com.kipi.cap-ladder.no-mover.chief (1 change(s): o/chief#1)"


def test_a_stuck_change_lands_on_the_old_combined_ticket(fake):
    code, line = mod.file_alert(CHIEF_MOVER, now=1000.0)
    assert code == mod.EXIT_OK and fake.created == 0 and fake.asked[0] == "ASK-8247", line


def test_a_retry_files_in_the_project_of_its_own_alert(fake, monkeypatch):
    """The retry runs in a later process, which states its own project or none."""
    monkeypatch.setenv("KIPI_ALERT_FALLBACK_PROJECT", "kipi-system")
    stuck = "[x] launchd watchdog: com.kipi.cap-ladder.no-mover.{} (1 change(s): o/c#1)"
    real, fake.graphql = fake.graphql, lambda q, v=None: {} if "issueCreate" in q else real(q, v)
    monkeypatch.setenv("KIPI_ALERT_PROJECT", "Chief")
    assert mod.file_alert(stuck.format("one"), now=1000.0)[0] == mod.EXIT_FAILED
    monkeypatch.delenv("KIPI_ALERT_PROJECT")
    assert mod.file_alert(stuck.format("two"), now=1001.0)[0] == mod.EXIT_FAILED
    filed = {}

    def graphql(q, v=None):
        if "issueCreate" in q:
            filed[v["input"]["title"].split("no-mover.")[1][:3]] = v["input"]["projectId"]
        return real(q, v)
    fake.graphql = graphql
    monkeypatch.setenv("KIPI_ALERT_PROJECT", "kipi-system")
    mod.drain_queued_alerts(limit=1, now=2000.0)
    monkeypatch.setenv("KIPI_ALERT_PROJECT", "Chief")
    mod.drain_queued_alerts(limit=5, now=2001.0)
    assert filed == {"one": "p-chief", "two": "p-kipi"} and os.environ["KIPI_ALERT_PROJECT"] == "Chief"


def _chief_row(tmp_path, monkeypatch):
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"instances": [
        {"name": "home", "linear_project": "kipi-system", "path": str(tmp_path)},
        {"name": "bot", "linear_project": "chief", "path": str(tmp_path / "bot")}]}))
    monkeypatch.setenv("KIPI_INSTANCE_REGISTRY", str(registry))
    monkeypatch.setenv("KIPI_ALERT_FALLBACK_PROJECT", "kipi-system")


@pytest.mark.parametrize("old_entry", [False, True])
def test_a_retry_does_not_take_the_repo_path_of_the_alert_that_runs_it(fake, monkeypatch, tmp_path, old_entry):
    _chief_row(tmp_path, monkeypatch)
    real, fake.graphql = fake.graphql, lambda q, v=None: {} if "issueCreate" in q else real(q, v)
    monkeypatch.setenv("KIPI_ALERT_REPO_PATH", str(tmp_path / "bot"))
    assert mod.file_alert("[x] launchd watchdog: com.kipi.one (exit 1)", now=1000.0)[0] == mod.EXIT_FAILED
    if old_entry:                       # queued before the entry kept these two
        queue = tmp_path / "linear-queue.jsonl"
        rows = [json.loads(x) for x in queue.read_text().splitlines()]
        queue.write_text("".join(json.dumps({k: v for k, v in r.items() if k not in ("project", "repo_path")}) + "\n"
                                 for r in rows))
    fake.graphql = real
    monkeypatch.setenv("KIPI_ALERT_REPO_PATH", str(tmp_path))
    mod.drain_queued_alerts(now=2000.0)
    assert fake.payload["projectId"] == "p-chief" and os.environ["KIPI_ALERT_REPO_PATH"] == str(tmp_path)


def test_the_alert_about_a_stuck_queue_is_not_filed_in_the_project_of_the_running_one(fake, monkeypatch, tmp_path):
    _chief_row(tmp_path, monkeypatch)
    monkeypatch.setattr(mod, "RETRY_CAP", 1)
    real = fake.graphql
    fake.graphql = lambda q, v=None: {} if "issueCreate" in q and "com.kipi.one" in v["input"]["title"][:60] else real(q, v)
    mod.file_alert("[x] launchd watchdog: com.kipi.one (exit 1)", now=1000.0)
    monkeypatch.setenv("KIPI_ALERT_PROJECT", "chief")
    mod.drain_queued_alerts(now=2000.0)
    assert "failed 1 retries" in fake.payload["title"] and fake.payload["projectId"] == "p-kipi"


def test_no_note_when_the_repo_of_the_alert_resolved(fake, monkeypatch, tmp_path):
    _chief_row(tmp_path, monkeypatch)
    monkeypatch.setenv("KIPI_ALERT_PROJECT", "bot")
    mod.file_alert("[bot] launchd watchdog: com.kipi.one (exit 1)", now=1000.0)
    assert fake.payload["projectId"] == "p-chief" and "did not resolve" not in fake.payload["description"]


@pytest.mark.parametrize("project, wants, note", [("Chief", "p-chief", False), ("Gone", "p-kipi", True)])
def test_a_stated_project_that_is_not_on_the_board_is_named(fake, monkeypatch, project, wants, note):
    monkeypatch.setenv("KIPI_ALERT_PROJECT", project)
    monkeypatch.setenv("KIPI_ALERT_FALLBACK_PROJECT", "kipi-system")
    message = f"[x] launchd watchdog: com.kipi.cap-ladder.no-mover.{project.lower()} (1 change(s): o/c#1)"
    code, line = mod.file_alert(message, now=1000.0)
    assert code == mod.EXIT_OK and fake.created == 1, line
    assert fake.payload["projectId"] == wants
    assert ("The Linear project 'Gone' did not resolve" in fake.payload["description"]) is note


def test_a_red_main_is_exempt_from_the_queue_line():
    assert mod.budget_class(NIGHT_1222) == "exempt"
    admit, why = mod.budget_admits({"global": 99}, mod.alert_detector(NIGHT_1222), "exempt",
                                   {"over_line": True, "open_non_held": 331, "line": 150})
    assert admit, why


class FakeLinear:
    ISSUE_UPDATE = "mutation issueUpdate"
    TEAM_STATES_QUERY = "query team states"

    def __init__(self, state_type="backlog"):
        self.state_type = state_type
        self.created = self.comments = 0
        self.description = ("Filed automatically by the fleet alert path.\n\n```\n[kipi-system] fleet "
                            "full-suite doors changed: 0 open (was 4)\n```\n\nRepeats ...\n\n"
                            "<!-- kipi-alert-fingerprint: 681ae47a2ac12829 -->")
        self.labels = [{"id": "l-owner", "name": "owner:sana"}, {"id": "l-triage", "name": "needs-triage"},
                       {"id": "l-held", "name": "triage:held"}]
        self.updates = []
        self.asked = []

    def linear_api_key(self):
        return "stub"

    def graphql(self, query, variables):
        if "issue(id" in query:
            self.asked.append(variables["id"])
            return {"issue": {"id": "uuid-7108", "identifier": "ASK-7108", "url": "u",
                              "description": self.description,
                              "team": {"id": "team-1"}, "labels": {"nodes": self.labels}, "state": {"type": self.state_type}}}
        if "commentCreate" in query:
            self.comments += 1
            self.last_comment = variables["input"]["body"]
            return {"commentCreate": {"success": True}}
        if query == self.ISSUE_UPDATE:
            self.updates.append(variables["input"])
            if "description" in variables["input"]:
                self.description = variables["input"]["description"]
            if "stateId" in variables["input"]:
                self.state_type = {"done": "completed"}.get(variables["input"]["stateId"],
                                                            variables["input"]["stateId"])
            return {"issueUpdate": {"success": True}}
        if query == self.TEAM_STATES_QUERY:
            return {"team": {"states": {"nodes": [{"id": "todo", "type": "unstarted", "position": 1},
                                                   {"id": "done", "type": "completed", "position": 3},
                                                   {"id": "backlog", "type": "backlog", "position": 0}]}}}
        if query == mod.PROJECTS_QUERY:
            return {"team": {"projects": {"nodes": [{"id": "p-kipi", "name": "kipi-system"},
                                                    {"id": "p-chief", "name": "chief"}]}}}
        if "teams(filter" in query:
            return {"teams": {"nodes": [{"id": "team-1", "key": "ASK"}]}}
        if "issueCreate" in query:
            self.created += 1
            self.payload = variables["input"]
            return {"issueCreate": {"issue": {"id": "new", "identifier": "ASK-9999"}}}
        return {}


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setenv("KIPI_LINEAR_QUEUE", str(tmp_path / "linear-queue.jsonl"))
    f = FakeLinear()
    monkeypatch.setattr(mod, "_load_linear", lambda: f)
    return f


def test_the_first_real_run_lands_on_ask_7108(fake):
    code, line = mod.file_alert(NIGHT_1222, now=1000.0)
    assert code == mod.EXIT_OK and fake.created == 0, line
    assert fake.asked[0] == "ASK-7108" and "on ASK-7108" in line
    assert "(description replaced)" in line and NIGHT_1222 in fake.description
    assert "doors changed" not in fake.description
    assert "681ae47a2ac12829" in fake.description and "Repeats ..." in fake.description, "the rest is kept"


def _worker_picks(description, labels):
    """linear-worker.sh's own is_fleet_alert() and Definition of Ready test."""
    src = (SCRIPTS / "linear-worker.sh").read_text()
    body = src[src.index("def is_fleet_alert(i):"):src.index("def in_this_repo(i):")]
    ns = {"ALERT_MARKER": "kipi-alert-fingerprint"}
    exec(body, ns)
    issue = {"description": description, "labels": {"nodes": [{"name": n} for n in labels]}}
    return not ns["is_fleet_alert"](issue) and "## Definition of Ready" in description


def test_the_old_ticket_becomes_one_a_worker_can_pick(fake):
    before = fake.description
    assert not _worker_picks(before, ["owner:sana"]), "negative control: ASK-7108 as filed is skipped"
    mod.file_alert(NIGHT_1222, now=1000.0)
    assert _worker_picks(fake.description, ["owner:sana"])
    assert fake.updates[0]["removedLabelIds"] == ["l-triage", "l-held"]
    assert fake.updates[0]["projectId"] == "p-chief"
    assert fake.updates[0]["title"] == "[chief] nightly red: chief validate full suite failed, main is red"
    mod.file_alert(NIGHT_1221, now=2000.0)
    assert set(fake.updates[1]) == {"description"}, "a later rewrite never re-routes the ticket"
    assert fake.description.count("## Definition of Ready") == 1


def test_a_fresh_nightly_ticket_is_filed_ready(fake, monkeypatch):
    monkeypatch.setattr(mod, "_SUCCEEDS", {})
    asked = []
    monkeypatch.setattr(mod, "_label_ids", lambda ln, t, wanted, missing=None: asked.append(wanted) or ["x"])
    code, line = mod.file_alert(NIGHT_1222, now=1000.0)
    assert fake.created == 1 and line.startswith("filed "), line
    assert _worker_picks(fake.payload["description"], ["owner:sana"])
    assert asked == [["owner:sana"]] and fake.payload["projectId"] == "p-chief"
    assert "python -m pytest tests/" in fake.payload["description"]


def test_an_ordinary_alert_still_goes_to_triage():
    body = mod._alert_description("[x] job.sh failed", "abc123")
    assert "kipi-alert-fingerprint: abc123" in body and "Definition of Ready" not in body


def test_the_next_night_with_a_new_set_updates_the_same_ticket_now(fake):
    mod.file_alert(NIGHT_1222, now=1000.0)
    code, line = mod.file_alert(NIGHT_1221, now=1000.0 + 60)
    assert code == mod.EXIT_OK and fake.created == 0
    assert fake.comments == 2, "a new failing set is news inside the quiet window"
    assert NIGHT_1221 in fake.description and NIGHT_1222 not in fake.description


def test_a_failed_rewrite_is_a_failure_and_the_retry_lands(fake, monkeypatch):
    """PR #1470 review r1: exit 0 here made the scan record the set as told, so
    the ticket kept last night's ids until the set changed again."""
    mod.file_alert(NIGHT_1222, now=1000.0)
    real = fake.graphql
    monkeypatch.setattr(fake, "graphql", lambda q, v: {"issueUpdate": {"success": False}}
                        if q == fake.ISSUE_UPDATE else real(q, v))
    code, line = mod.file_alert(NIGHT_1221, now=2000.0)
    assert code == mod.EXIT_FAILED and fake.comments == 1, line
    monkeypatch.setattr(fake, "graphql", real)
    code, line = mod.file_alert(NIGHT_1221, now=3000.0)
    assert code == mod.EXIT_OK and NIGHT_1221 in fake.description and fake.comments == 2


def test_a_body_without_its_block_gets_it_back(fake):
    fake.description = "Someone rewrote this.\n\n<!-- kipi-alert-fingerprint: 681ae47a2ac12829 -->"
    code, _ = mod.file_alert(NIGHT_1222, now=1000.0)
    assert code == mod.EXIT_OK and NIGHT_1222 in fake.description and "Someone rewrote" in fake.description


def test_the_same_set_again_inside_the_window_only_counts(fake):
    mod.file_alert(NIGHT_1222, now=1000.0)
    code, line = mod.file_alert(NIGHT_1222, now=1000.0 + 60)
    assert fake.comments == 1 and "(counted)" in line and len(fake.updates) == 1


def test_the_green_line_closes_the_ticket(fake):
    mod.file_alert(NIGHT_1222, now=1000.0)
    code, line = mod.recover_alert(GREEN, "scheduled run concluded success", now=2000.0)
    assert code == mod.EXIT_OK and "closed ASK-7108 on recovery" in line, line
    assert fake.state_type == "completed"
    assert "If it fires again, this ticket reopens." in fake.last_comment


def test_red_green_red_is_one_ticket_that_reopens(fake):
    """PR #1470 second seat: a flapping nightly filed one permanent ticket per red night."""
    for night in range(4):
        code, line = mod.file_alert(NIGHT_1222, now=1000.0 + night * 200000)
        assert code == mod.EXIT_OK and fake.created == 0 and fake.state_type == "backlog", line
        assert ("(reopened)" in line) == (night > 0), line
        mod.recover_alert(GREEN, "scheduled run concluded success", now=2000.0 + night * 200000)
        assert fake.state_type == "completed"


def test_a_red_after_a_builder_closed_it_is_a_fresh_ticket(fake, monkeypatch):
    """The control: only --recovered's own close is undone."""
    mod.file_alert(NIGHT_1222, now=1000.0)
    fake.state_type = "completed"
    monkeypatch.setattr(mod, "_create_own_ticket", lambda m, fp, ln, now: (mod.EXIT_OK, "filed ASK-9999"))
    assert mod.file_alert(NIGHT_1221, now=2000.0)[1] == "filed ASK-9999"


def test_the_reopen_is_spent_once(fake, monkeypatch):
    """Reopened, then closed by a builder: the next red is a fresh ticket again."""
    mod.file_alert(NIGHT_1222, now=1000.0)
    mod.recover_alert(GREEN, "ok", now=2000.0)
    mod.file_alert(NIGHT_1222, now=3000.0)
    fake.state_type = "completed"
    monkeypatch.setattr(mod, "_create_own_ticket", lambda m, fp, ln, now: (mod.EXIT_OK, "filed ASK-9999"))
    assert mod.file_alert(NIGHT_1222, now=4000.0)[1] == "filed ASK-9999"


def test_a_scheduled_workflow_with_no_suite_is_an_ordinary_alert():
    r = {"repo": "app", "door": ".github/workflows/heartbeat.yml", "run": 902,
         "conclusion": "failure", "failed": [], "suite": False}
    red, green = "[app] " + scan.red_line("acme", r), "[app] " + scan.green_line("acme", r)
    assert "main is red" not in red and mod.budget_class(red) == "budgeted"
    assert "Definition of Ready" not in mod._alert_description(red, "f")
    assert mod.fingerprint(red) == mod.fingerprint(green)
    assert mod.fingerprint(red) == mod.fingerprint("[app] " + scan.red_line("acme", {**r, "run": 903}))


def test_a_closed_successor_files_one_fresh_ticket_not_one_a_night(fake, monkeypatch):
    monkeypatch.setattr(mod, "no_consumer", lambda *a, **k: "")
    fake.state_type = "completed"
    monkeypatch.setattr(mod, "_create_own_ticket",
                        lambda m, fp, ln, now: (mod._write_state(fp, {"issue_id": "new", "identifier": "ASK-9999",
                                                                      "count": 1, "first_at": now,
                                                                      "last_comment_at": now, "last_message": m})
                                                or (mod.EXIT_OK, "filed ASK-9999")))
    _, line = mod.file_alert(NIGHT_1222, now=1000.0)
    assert line == "filed ASK-9999"
    assert mod._read_state(mod.fingerprint(NIGHT_1222))["issue_id"] == "new", \
        "the successor map is read only while the key has no ticket of its own"
    fake.state_type = "backlog"
    before = len(fake.asked)
    mod.file_alert(NIGHT_1221, now=2000.0)
    assert fake.asked[before] == "new", "the successor map is read only while the key has no ticket"
