#!/usr/bin/env python3
"""ASK-7895 rework: regression checks for the three PR #1656 findings.

Run: python3 test_ask_7895_rework.py   (exit 0 = pass, 1 = fail)
"""
import contextlib
import importlib.util
import io
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


atl = _load("atl_rework", "alert-to-linear.py")
fh = _load("fh_rework", "fleet-health-daily.py")
wd = _load("wd_rework", "launchd-health-check.py")

failures = []


def check(name, got, want):
    if got != want:
        failures.append(f"{name}: got {got!r}, want {want!r}")


PLAIN = "[kipi-system] launchd watchdog: com.kipi.job-1 (exit 1)"
NOT_FILED = PLAIN + " [NOT filed to Linear: 1]"
check("a filing failure does not share the plain job fingerprint",
      atl.fingerprint(PLAIN) != atl.fingerprint(NOT_FILED), True)
check("the per-job NOT-filed condition keeps one fingerprint across counts",
      atl.fingerprint(NOT_FILED),
      atl.fingerprint(PLAIN + " [NOT filed to Linear: 2]"))
check("exit changes still do not fork the plain job fingerprint",
      atl.fingerprint(PLAIN),
      atl.fingerprint("[kipi-system] launchd watchdog: com.kipi.job-1 (exit 2)"))


class _AlertLinear:
    ISSUE_UPDATE = "issueUpdate"
    TEAM_STATES_QUERY = "teamStates"

    def __init__(self):
        self.state_type = "unstarted"
        self.created = []
        self.comments = []
        self.updates = []

    def linear_api_key(self):
        return "stub"

    def graphql(self, query, variables):
        if "teams(filter" in query:
            return {"teams": {"nodes": [{"id": "team-1", "key": "ASK"}]}}
        if "labels(first" in query:
            return {"team": {"labels": {"nodes": [
                {"id": "lab-1", "name": "owner:sana"}]}}}
        if "issueLabelCreate" in query:
            return {"issueLabelCreate": {"issueLabel": {
                "id": "lab-2", "name": variables["input"]["name"]}}}
        if "projects(first" in query:
            return {"team": {"projects": {"nodes": []}}}
        if query == self.TEAM_STATES_QUERY or "states(first" in query:
            return {"team": {"states": {"nodes": [
                {"id": "state-cancel", "name": "Canceled", "type": "canceled",
                 "position": 0},
                {"id": "state-done", "name": "Done", "type": "completed",
                 "position": 1},
            ]}}}
        if "issue(id" in query:
            ident = variables["id"]
            return {"issue": {"id": ident, "identifier": ident,
                              "url": "https://example.invalid/" + ident,
                              "state": {"type": self.state_type},
                              "team": {"id": "team-1"}}}
        if "commentCreate" in query:
            self.comments.append(variables)
            return {"commentCreate": {"success": True}}
        if query == self.ISSUE_UPDATE:
            self.updates.append(variables)
            return {"issueUpdate": {"success": True}}
        if "issueCreate" in query:
            self.created.append(variables)
            return {"issueCreate": {"success": True, "issue": {
                "id": "new-uuid", "identifier": "ASK-NEW",
                "url": "https://example.invalid/ASK-NEW"}}}
        return {}


_state_tmp = tempfile.mkdtemp()
_saved = (atl._state_dir, atl._load_linear, atl.no_consumer)
atl._state_dir = lambda: _state_tmp
_alert_fake = _AlertLinear()
atl._load_linear = lambda: _alert_fake
atl.no_consumer = lambda *a, **k: ""
try:
    legacy_plain = atl.fingerprint(
        "[kipi-system] launchd watchdog: 23 job issue(s) -- "
        "com.kipi.job-1 (exit 1)")
    legacy_not_filed = atl.fingerprint(
        "[kipi-system] launchd watchdog: 23 job issue(s) -- "
        "com.kipi.job-1 (exit 1) [NOT filed to Linear: 8]")
    atl._write_state(legacy_plain, {
        "issue_id": "old-plain", "identifier": "ASK-OLD-PLAIN",
        "count": 1, "first_at": 1, "last_at": 1, "last_comment_at": 1})
    atl._write_state(legacy_not_filed, {
        "issue_id": "old-not-filed", "identifier": "ASK-OLD-NOT-FILED",
        "count": 1, "first_at": 1, "last_at": 1, "last_comment_at": 1})
    fake = _alert_fake
    code, _line = atl.file_alert(PLAIN, now=1000.0)
    check("the per-job alert files", code, atl.EXIT_OK)
    check("both legacy aggregates are retired",
          sorted(u["id"] for u in fake.updates),
          ["old-not-filed", "old-plain"])
    check("each retired aggregate gets a visible reason",
          sorted(c["input"]["issueId"] for c in fake.comments),
          ["old-not-filed", "old-plain"])
    check("the retirement uses a canceled state",
          {u["input"]["stateId"] for u in fake.updates}, {"state-cancel"})
    first_updates = len(fake.updates)
    atl.file_alert(PLAIN, now=1001.0)
    check("retirement is idempotent on the next per-job repeat",
          len(fake.updates), first_updates)
    check("the plain legacy state records the migration",
          bool(atl._read_state(legacy_plain).get("retired_at")), True)
    check("the NOT-filed legacy state records the migration",
          bool(atl._read_state(legacy_not_filed).get("retired_at")), True)
finally:
    atl._state_dir, atl._load_linear, atl.no_consumer = _saved


_alert_tmp = tempfile.mkdtemp()
_alert_fake2 = _AlertLinear()
_saved = (atl._state_dir, atl._load_linear, atl.no_consumer)
atl._state_dir = lambda: _alert_tmp
atl._load_linear = lambda: _alert_fake2
atl.no_consumer = lambda *a, **k: ""
try:
    _plain_code, _ = atl.file_alert(PLAIN, now=2000.0)
    _failed_code, _failed_line = atl.file_alert(NOT_FILED, now=2001.0)
    check("the plain per-job alert files",
          _plain_code, atl.EXIT_OK)
    check("a filing failure is a new condition, not a quiet repeat",
          len(_alert_fake2.created), 2)
    check("the filing-failure alert gets its own ticket",
          _failed_line.startswith("filed "), True)
    check("the filing-failure alert does not comment on the plain ticket",
          _alert_fake2.comments, [])
finally:
    atl._state_dir, atl._load_linear, atl.no_consumer = _saved


def _finding(label, detail="exit 2"):
    found = fh.launchd_finding("launchd-failing", label, detail)
    found["key"] = fh.finding_key("launchd-failing", label)
    found["detector"] = "launchd-failing"
    return found


class _NoGate:
    @staticmethod
    def ensure(title, description, **_kwargs):
        return description

    @staticmethod
    def consumer_verdict(*_args, **_kwargs):
        return {"ok": True, "reasons": []}


class _BundleLinear:
    ISSUE_CREATE = "issueCreate"
    ISSUE_UPDATE = "issueUpdate"
    COMMENT_CREATE = "commentCreate"
    TEAM_STATES_QUERY = "teamStates"

    def __init__(self, bundle_finding, fail_subject=None):
        self.bundle_key = bundle_finding["key"]
        self.bundle_description = fh.issue_description(
            self.bundle_key, bundle_finding, filer="fleet-health-daily.py")
        self.fail_subject = fail_subject
        self.created = []
        self.updates = []
        self.comments = []
        self.bundle_state = "unstarted"

    def fetch_remote_state(self, *_args, **_kwargs):
        return "team-1", None, {self.bundle_key: {
            "linear_id": "old-bundle", "identifier": "ASK-BUNDLE",
            "description": self.bundle_description,
            "state_type": self.bundle_state, "team_id": "team-1",
        }}

    def read_ledger(self):
        return {}

    def append_ledger(self, records):
        return len(records)

    def graphql(self, query, variables):
        if query == self.ISSUE_CREATE:
            if self.fail_subject and self.fail_subject in variables["input"]["title"]:
                return {"issueCreate": {"success": False, "issue": {}}}
            self.created.append(variables)
            n = len(self.created)
            return {"issueCreate": {"success": True, "issue": {
                "id": f"new-{n}", "identifier": f"ASK-N{n}"}}}
        if query == self.ISSUE_UPDATE:
            self.updates.append(variables)
            if variables["id"] == "old-bundle":
                self.bundle_state = "canceled"
            return {"issueUpdate": {"success": True}}
        if query == self.COMMENT_CREATE:
            self.comments.append(variables)
            return {"commentCreate": {"success": True}}
        if query == self.TEAM_STATES_QUERY or "states(first" in query:
            return {"team": {"states": {"nodes": [
                {"id": "state-cancel", "name": "Canceled", "type": "canceled",
                 "position": 0},
                {"id": "state-done", "name": "Done", "type": "completed",
                 "position": 1},
            ]}}}
        return {}


_old_members = [_finding(f"com.kipi.job-{i}") for i in range(3)]
_bundle = fh.bundle_findings([dict(f) for f in _old_members])[0]
_saved_gate = fh._exec_ticket_gate
fh._exec_ticket_gate = lambda: _NoGate
try:
    _board = _BundleLinear(_bundle)
    _outcome = fh.file_findings(
        [dict(f) for f in _old_members], apply=True,
        filer="launchd-health-check.py", linear=_board, bundle=False)
    check("bundle migration creates one ticket per job", len(_board.created), 3)
    check("bundle migration retires the open cause bundle",
          [u["id"] for u in _board.updates], ["old-bundle"])
    check("bundle migration closes into a canceled state",
          [u["input"]["stateId"] for u in _board.updates], ["state-cancel"])
    check("the retired bundle gets a visible reason",
          [c["input"]["issueId"] for c in _board.comments], ["old-bundle"])
    check("the retirement is reported",
          _outcome.get("retired"), 1)

    _pending_board = _BundleLinear(_bundle, fail_subject="job-1")
    _pending = fh.file_findings(
        [dict(f) for f in _old_members], apply=True,
        filer="launchd-health-check.py", linear=_pending_board, bundle=False)
    check("a failed per-job write keeps the bundle open",
          _pending_board.updates, [])
    check("the failed per-job write is still counted",
          _pending.get("errors"), 1)

    _saved_retire = fh._retire_legacy_bundles
    fh._retire_legacy_bundles = lambda *_a, **_k: (
        _ for _ in ()).throw(RuntimeError("migration exploded"))
    try:
        _isolated = fh.file_findings(
            [dict(f) for f in _old_members], apply=True,
            filer="launchd-health-check.py",
            linear=_BundleLinear(_bundle), bundle=False)
    finally:
        fh._retire_legacy_bundles = _saved_retire
    check("a migration crash does not undo the per-job filings",
          _isolated.get("created"), 3)
    check("a migration crash is counted apart from filing errors",
          (_isolated.get("retire_errors"), _isolated.get("errors")), (1, 0))
finally:
    fh._exec_ticket_gate = _saved_gate


class _PartialFiler:
    @staticmethod
    def finding_key(detector, subject):
        return fh.finding_key(detector, subject)

    @staticmethod
    def launchd_finding(detector, label, detail=""):
        return fh.launchd_finding(detector, label, detail)

    @staticmethod
    def file_findings(findings, apply, filer=None, bundle=True):
        by_key = {}
        for finding in findings:
            by_key[finding["key"]] = (
                "errors" if finding["subject"] == "com.kipi.failed" else "created")
        return {"created": 1, "existing": 0, "skipped_no_key": 0,
                "updated": 0, "reopened": 0, "relisted": 0, "errors": 1,
                "by_key": by_key}


_problems = [("com.kipi.created", "failing", "exit 1"),
             ("com.kipi.failed", "failing", "exit 1")]
_pings = []
_saved_run = (wd.discover_problems, wd.load_state, wd.write_state, wd.send_ping,
              wd._FLEET_HEALTH, wd.run_intent_check,
              wd.publish_heartbeat_pauses, wd.close_recovered_tickets)
wd.discover_problems = lambda: _problems
wd.load_state = lambda: {}
wd.write_state = lambda _state: None
wd.send_ping = lambda message: (_pings.append(message), True)[1]
wd._FLEET_HEALTH = _PartialFiler
wd.run_intent_check = lambda *_a, **_k: None
wd.publish_heartbeat_pauses = lambda *_a, **_k: None
wd.close_recovered_tickets = lambda *_a, **_k: None
try:
    with contextlib.redirect_stdout(io.StringIO()), \
            contextlib.redirect_stderr(io.StringIO()):
        wd.run(False)
finally:
    (wd.discover_problems, wd.load_state, wd.write_state, wd.send_ping,
     wd._FLEET_HEALTH, wd.run_intent_check,
     wd.publish_heartbeat_pauses, wd.close_recovered_tickets) = _saved_run

_created_ping = [p for p in _pings if "com.kipi.created" in p]
_failed_ping = [p for p in _pings if "com.kipi.failed" in p]
check("a successfully filed job is not labelled NOT filed",
      [("NOT filed" in p) for p in _created_ping], [False])
check("the failed job is labelled NOT filed",
      [("NOT filed to Linear: 1" in p) for p in _failed_ping], [True])
check("per-job attribution still sends one alert per job", len(_pings), 2)


def _report():
    if failures:
        print("FAIL:")
        for line in failures:
            print(f"  - {line}")
        return 1
    print("PASS: ASK-7895 rework checks green")
    return 0


def test_ask_7895_rework():
    assert not failures, "ASK-7895 rework failures:\n  - " + "\n  - ".join(failures)


if __name__ == "__main__":
    sys.exit(_report())