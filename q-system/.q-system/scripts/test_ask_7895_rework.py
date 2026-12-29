#!/usr/bin/env python3
"""ASK-7895 rework: regression checks for the three PR #1656 findings.

Run: python3 test_ask_7895_rework.py   (exit 0 = pass, 1 = fail)
"""
import contextlib
import importlib.util
import inspect
import io
import json
import os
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
wd.ladder_problems = lambda problems, _state: problems   # it reads the live launchd and GitHub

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
    other = PLAIN.replace("job-1", "job-2")
    code, _line = atl.file_alert(PLAIN, now=1000.0)
    check("the per-job alert files", code, atl.EXIT_OK)
    check("one per-job alert does not retire the aggregate", fake.updates, [])
    check("the plain legacy state stays active after one job",
          bool(atl._read_state(legacy_plain).get("retired_at")), False)
    check("the NOT-filed legacy state stays active after one job",
          bool(atl._read_state(legacy_not_filed).get("retired_at")), False)

    _batch = getattr(atl, "retire_legacy_watchdog_batch", None)
    check("legacy retirement has a whole-batch entry point", callable(_batch), True)
    if _batch is not None:
        check("a batch with one unlanded job retires nothing",
              _batch([(PLAIN, True), (other, False)], ln=fake, now=1000.5), [])
        check("a partial batch leaves the aggregate open", fake.updates, [])
        second_code, _ = atl.file_alert(other, now=1000.75)
        check("the second per-job alert files", second_code, atl.EXIT_OK)
        check("independent per-alert calls do not migrate the aggregate",
              fake.updates, [])
        check("a complete batch retires both legacy aggregates",
              sorted(_batch([(PLAIN, True), (other, True)], ln=fake, now=1001.0)),
              ["old-not-filed", "old-plain"])
        check("both legacy aggregates are closed",
              sorted(u["id"] for u in fake.updates),
              ["old-not-filed", "old-plain"])
        check("each retired aggregate gets a visible reason",
              sorted(c["input"]["issueId"] for c in fake.comments),
              ["old-not-filed", "old-plain"])
        check("the retirement uses a canceled state",
              {u["input"]["stateId"] for u in fake.updates}, {"state-cancel"})
        first_updates = len(fake.updates)
        check("retirement is idempotent on the next batch",
              _batch([(PLAIN, True), (other, True)], ln=fake, now=1002.0), [])
        check("an idempotent batch writes no second close",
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

    def __init__(self, bundle_finding, fail_subject=None, tracked_findings=None,
                 can_reopen=True):
        self.bundle_key = bundle_finding["key"]
        self.bundle_description = fh.issue_description(
            self.bundle_key, bundle_finding, filer="fleet-health-daily.py")
        self.fail_subject = fail_subject
        self.created = []
        self.updates = []
        self.comments = []
        self.bundle_state = "unstarted"
        self.can_reopen = can_reopen
        self.extra = {}
        self.extra_states = {}
        for finding, state in tracked_findings or []:
            key = finding["key"]
            self.extra[key] = {
                "linear_id": f"per-job-{finding['subject']}",
                "identifier": f"ASK-{finding['subject']}",
                "description": fh.issue_description(
                    key, finding, filer="launchd-health-check.py"),
                "state_type": state, "team_id": "team-1",
            }
            self.extra_states[key] = state

    def fetch_remote_state(self, *_args, **_kwargs):
        remote = {self.bundle_key: {
            "linear_id": "old-bundle", "identifier": "ASK-BUNDLE",
            "description": self.bundle_description,
            "state_type": self.bundle_state, "team_id": "team-1",
        }}
        for key, tracked in self.extra.items():
            remote[key] = {**tracked, "state_type": self.extra_states[key]}
        return "team-1", None, remote

    def read_ledger(self):
        return {}

    def append_ledger(self, records):
        return len(records)

    def reopen_state_id(self, _team_id):
        return "state-reopen" if self.can_reopen else ""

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
            for key, tracked in self.extra.items():
                if variables["id"] == tracked["linear_id"] \
                        and variables["input"].get("stateId"):
                    self.extra_states[key] = "unstarted"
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


class _ScanLinear:
    """An empty Linear board for the 08:15 fleet-scan path."""

    ISSUE_CREATE = "issueCreate"

    def __init__(self):
        self.created = []

    def fetch_remote_state(self, *_args, **_kwargs):
        return "team-1", None, {}

    def read_ledger(self):
        return {}

    def append_ledger(self, records):
        return len(records)

    def graphql(self, query, variables):
        if query == self.ISSUE_CREATE:
            self.created.append(variables["input"])
            n = len(self.created)
            return {"issueCreate": {"success": True, "issue": {
                "id": f"scan-{n}", "identifier": f"ASK-SCAN-{n}"}}}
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

    _dup_members = [_finding(f"com.kipi.dup-{i}") for i in range(3)]
    _dup_bundle = fh.bundle_findings([dict(f) for f in _dup_members])[0]
    _dup_board = _BundleLinear(
        _dup_bundle, tracked_findings=[(_dup_members[0], "duplicate")])
    _dup_out = fh.file_findings(
        [dict(f) for f in _dup_members], apply=True,
        filer="launchd-health-check.py", linear=_dup_board, bundle=False)
    _dup_key = _dup_members[0]["key"]
    check("a closed-Duplicate per-job ticket is reopened",
          _dup_out["by_key"][_dup_key], "reopened")
    check("the replacement is reopened before the bundle retires",
          [u["input"].get("stateId") for u in _dup_board.updates
           if u["id"].startswith("per-job-")], ["state-reopen"])
    check("the reopened replacement is open",
          _dup_board.extra_states[_dup_key], "unstarted")
    check("bundle retires after the replacement is reopened",
          _dup_out.get("retired"), 1)

    _stuck_board = _BundleLinear(
        _dup_bundle, tracked_findings=[(_dup_members[0], "duplicate")],
        can_reopen=False)
    _stuck = fh.file_findings(
        [dict(f) for f in _dup_members], apply=True,
        filer="launchd-health-check.py", linear=_stuck_board, bundle=False)
    check("a closed replacement with no reopen path is not landed",
          _stuck["by_key"][_dup_key], "existing")
    check("the bundle stays open when the replacement stays closed",
          _stuck_board.updates, [])
    check("a closed replacement reports no retirement",
          _stuck.get("retired"), 0)

    _supports_recovery = (
        "recovery_check" in inspect.signature(fh.file_findings).parameters)
    check("bundle migration accepts explicit recovery evidence",
          _supports_recovery, True)
    if _supports_recovery:
        _unknown_board = _BundleLinear(_bundle)
        _unknown = fh.file_findings(
            [dict(_old_members[0])], apply=True,
            filer="launchd-health-check.py", linear=_unknown_board,
            bundle=False,
            recovery_check=lambda member: member == "com.kipi.job-2")
        check("an unknown absent member keeps the bundle open",
              _unknown_board.updates, [])
        check("an unknown absent member is not counted as retired",
              _unknown.get("retired"), 0)

        _no_evidence_board = _BundleLinear(_bundle)
        _no_evidence = fh.file_findings(
            [dict(_old_members[0])], apply=True,
            filer="launchd-health-check.py", linear=_no_evidence_board,
            bundle=False)
        check("absence alone is not recovery evidence",
              _no_evidence_board.updates, [])
        check("absence alone reports no retirement",
              _no_evidence.get("retired"), 0)

        _recovered_board = _BundleLinear(_bundle)
        _recovered = fh.file_findings(
            [dict(_old_members[0])], apply=True,
            filer="launchd-health-check.py", linear=_recovered_board,
            bundle=False,
            recovery_check=lambda member: member in (
                "com.kipi.job-1", "com.kipi.job-2"))
        check("positive recovery evidence lets the bundle retire",
              [u["id"] for u in _recovered_board.updates], ["old-bundle"])
        check("recovery evidence is reported",
              _recovered.get("retired"), 1)
    else:
        # Pre-fix behaviour: an absent member is equated with recovered.
        _unknown_board = _BundleLinear(_bundle)
        _unknown = fh.file_findings(
            [dict(_old_members[0])], apply=True,
            filer="launchd-health-check.py", linear=_unknown_board,
            bundle=False)
        check("an unknown absent member keeps the bundle open",
              _unknown_board.updates, [])
        check("an unknown absent member is not counted as retired",
              _unknown.get("retired"), 0)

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

    # codex review: the 08:15 fleet scan is the second producer of the same
    # launchd findings. It must not file a cause bundle that the 09:30
    # watchdog retires, or every multi-job failure is a create plus a cancel.
    _scan = _ScanLinear()
    _scan_launchd = [_finding(f"com.kipi.scan-{i}", "exit 2") for i in range(3)]
    _scan_other = [
        {"subject": f"dup-{i}",
         "title": f"double-scheduled: dup-{i} runs from both launchd and cron",
         "body": "x", "detector": "schedule-duplicate",
         "key": fh.finding_key("schedule-duplicate", f"dup-{i}")}
        for i in range(3)
    ]
    _scan_out = fh.file_findings(
        [dict(f) for f in _scan_launchd + _scan_other], apply=True,
        filer="fleet-health-daily.py", linear=_scan)
    _scan_titles = [c["title"] for c in _scan.created]
    check("the fleet scan files one launchd ticket per job",
          sorted(t for t in _scan_titles if t.startswith("launchd job failing")),
          sorted(f["title"] for f in _scan_launchd))
    check("the fleet scan files no launchd cause bundle",
          [t for t in _scan_titles
           if "launchd job failing" in t and "at once" in t], [])
    check("the fleet scan still bundles a non-launchd cause",
          sum("at once" in t for t in _scan_titles), 1)
    check("the fleet scan lands every finding",
          (_scan_out.get("created"), len(_scan.created)), (4, 4))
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
    def file_findings(findings, apply, filer=None, bundle=True, recovery_check=None):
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
              wd.publish_heartbeat_pauses, wd.close_recovered_tickets,
              wd.retire_legacy_alerts)
wd.discover_problems = lambda: _problems
wd.load_state = lambda: {}
wd.write_state = lambda _state: None
wd.send_ping = lambda message: (_pings.append(message), True)[1]
wd._FLEET_HEALTH = _PartialFiler
wd.run_intent_check = lambda *_a, **_k: None
wd.publish_heartbeat_pauses = lambda *_a, **_k: None
wd.close_recovered_tickets = lambda *_a, **_k: None
wd.retire_legacy_alerts = lambda _alerts: []
try:
    with contextlib.redirect_stdout(io.StringIO()), \
            contextlib.redirect_stderr(io.StringIO()):
        wd.run(False)
finally:
    (wd.discover_problems, wd.load_state, wd.write_state, wd.send_ping,
     wd._FLEET_HEALTH, wd.run_intent_check,
     wd.publish_heartbeat_pauses, wd.close_recovered_tickets,
     wd.retire_legacy_alerts) = _saved_run

_created_ping = [p for p in _pings if "com.kipi.created" in p]
_failed_ping = [p for p in _pings if "com.kipi.failed" in p]
check("a successfully filed job is not labelled NOT filed",
      [("NOT filed" in p) for p in _created_ping], [False])
check("the failed job is labelled NOT filed",
      [("NOT filed to Linear: 1" in p) for p in _failed_ping], [True])
check("per-job attribution still sends one alert per job", len(_pings), 2)


# The notifier prefixes every alert with "[label] " before alert-to-linear
# fingerprints it. Retirement must look up the old aggregate under that same
# identity, not under run()'s raw pre-notifier message.
_retire_tmp = tempfile.mkdtemp()
_retire_fake = _AlertLinear()
_saved_alert = (atl._state_dir, atl._load_linear)
_saved_retire_run = (wd.discover_problems, wd.load_state, wd.write_state,
                     wd.send_ping, wd.file_linear_findings,
                     wd.run_intent_check, wd.publish_heartbeat_pauses,
                     wd.close_recovered_tickets, wd._alert_to_linear)
_saved_label = os.environ.get("KIPI_NOTIFY_LABEL")
_saved_heartbeat_gh = os.environ.get("KIPI_HEARTBEAT_GH")
_heartbeat_marker = Path(_retire_tmp) / "heartbeat-published"
_fake_gh = Path(_retire_tmp) / "gh"
_fake_gh.write_text(
    f"#!/bin/sh\ntouch '{_heartbeat_marker}'\nexit 0\n")
_fake_gh.chmod(0o755)
os.environ["KIPI_NOTIFY_LABEL"] = "kipi-system"
os.environ["KIPI_HEARTBEAT_GH"] = str(_fake_gh)
atl._state_dir = lambda: _retire_tmp
atl._load_linear = lambda: _retire_fake
wd._alert_to_linear = lambda: atl
wd.discover_problems = lambda: [
    ("com.kipi.prefixed", "failing", "exit 1")]
wd.load_state = lambda: {}
wd.write_state = lambda _state: None
wd.send_ping = lambda _message: True
wd.file_linear_findings = lambda *_a, **_k: {
    "created": 1, "existing": 0, "skipped_no_key": 0, "updated": 0,
    "reopened": 0, "relisted": 0, "errors": 0, "owed": 1,
    "per_job": {"com.kipi.prefixed": "created"}}
wd.run_intent_check = lambda *_a, **_k: None
wd.publish_heartbeat_pauses = lambda *_a, **_k: None
wd.close_recovered_tickets = lambda *_a, **_k: None
try:
    _prefixed_legacy = atl.fingerprint(
        "[kipi-system] launchd watchdog: 23 job issue(s) -- "
        "com.kipi.job-1 (exit 1)")
    atl._write_state(_prefixed_legacy, {
        "issue_id": "old-prefixed", "identifier": "ASK-OLD-PREFIXED",
        "count": 1, "first_at": 1, "last_at": 1, "last_comment_at": 1})
    with contextlib.redirect_stdout(io.StringIO()), \
            contextlib.redirect_stderr(io.StringIO()):
        wd.run(False)
    check("run retires the aggregate under the notifier's prefix",
          [u["id"] for u in _retire_fake.updates], ["old-prefixed"])
    check("the prefixed aggregate is closed once",
          len(_retire_fake.comments), 1)
    check("the prefixed-alert regression never invokes the real heartbeat publisher",
          _heartbeat_marker.exists(), False)
finally:
    atl._state_dir, atl._load_linear = _saved_alert
    (wd.discover_problems, wd.load_state, wd.write_state,
     wd.send_ping, wd.file_linear_findings,
     wd.run_intent_check, wd.publish_heartbeat_pauses,
     wd.close_recovered_tickets, wd._alert_to_linear) = _saved_retire_run
    if _saved_label is None:
        os.environ.pop("KIPI_NOTIFY_LABEL", None)
    else:
        os.environ["KIPI_NOTIFY_LABEL"] = _saved_label
    if _saved_heartbeat_gh is None:
        os.environ.pop("KIPI_HEARTBEAT_GH", None)
    else:
        os.environ["KIPI_HEARTBEAT_GH"] = _saved_heartbeat_gh


_recovery_tmp = Path(tempfile.mkdtemp())
for _label in ("com.kipi.unknown", "com.kipi.ok", "com.kipi.failing"):
    (_recovery_tmp / f"{_label}.plist").write_text("<plist/>")
_recovery_saved = (wd.LAUNCH_AGENTS, wd.load_stopped_labels, wd.job_status)
wd.LAUNCH_AGENTS = _recovery_tmp
wd.load_stopped_labels = lambda: {"com.kipi.paused"}
_statuses = {
    "com.kipi.unknown": ("unknown", None),
    "com.kipi.ok": ("ok", 0),
    "com.kipi.failing": ("failing", 1),
    "com.kipi.paused": ("unknown", None),
    "com.kipi.removed-failing": ("failing", 1),
}
wd.job_status = lambda label: _statuses.get(label, ("not_loaded", None))
try:
    check("unknown launchctl state is not recovery evidence",
          wd.job_recovered("com.kipi.unknown"), False)
    check("status 0 with clean-run evidence is recovery",
          wd.job_recovered("com.kipi.ok", ran_clean=lambda _label: True), True)
    check("a loaded never-run job is not recovery evidence",
          wd.job_recovered("com.kipi.ok", ran_clean=lambda _label: False), False)
    check("a still-failing job is not recovery evidence",
          wd.job_recovered("com.kipi.failing"), False)
    check("a deliberate pause is recovery evidence",
          wd.job_recovered("com.kipi.paused"), True)
    check("a job whose plist is gone is recovery evidence",
          wd.job_recovered("com.kipi.removed"), True)
    check("a removed plist does not hide a loaded failure",
          wd.job_recovered("com.kipi.removed-failing"), False)
finally:
    (wd.LAUNCH_AGENTS, wd.load_stopped_labels, wd.job_status) = _recovery_saved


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