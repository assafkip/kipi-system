"""critical-stall-alarm.py: a critical ticket idle 60 minutes files ONE alert a day (ASK-7452).

The scar: ASK-7444 sat on kipi-system's critical list 5.5 hours, Todo with no run,
and nothing noticed. The seam is the real script against a loopback fixture Linear
server (KIPI_LINEAR_API_URL) and alert-to-linear.py's own capture hatch
(KIPI_ALERT_CAPTURE), so nothing here reaches live Linear or the live focus gate.
The fixture strips fields the query does not select, as real Linear does: an alarm
that read a field it never asked for would pass here and see nothing live.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "scripts"
ALARM = SCRIPTS / "critical-stall-alarm.py"
NOW = "2026-12-19T22:00:00Z"


LABEL_NAMES = {"lbl-sana": "owner:sana", "lbl-bug": "bug", "lbl-assaf": "owner:assaf"}


def _issue(ident, title, comment_at, state="unstarted", labels=(), description="Fix it."):
    by_name = {n: k for k, n in LABEL_NAMES.items()}
    return {"id": f"uuid-{ident}", "identifier": ident, "title": title,
            "createdAt": "2026-12-01T10:00:00.000Z", "description": description,
            "labels": {"nodes": [{"id": by_name[n], "name": n} for n in labels]},
            "state": {"type": state},
            "history": {"nodes": [{"createdAt": "2026-12-02T10:00:00.000Z", "toState": {"id": "s"}}]},
            "comments": {"nodes": [{"createdAt": comment_at}]},
            "attachments": {"nodes": []}}


@pytest.fixture
def linear():
    seen = {"vars": [], "updates": [], "handoff": []}
    board = {}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            q, v = body.get("query", ""), body.get("variables") or {}
            seen["vars"].append(v)
            if "issueUpdate" in q:
                # ASK-7757: the Urgent raise on a second sighting. ASK-7836: the
                # fleet hand-off's label and DoR writes land here too, and are
                # applied to the board so the next read sees them, as Linear would.
                inp = v.get("input") or {}
                if "labelIds" in inp or "description" in inp:
                    seen["handoff"].append(v)
                    node = board.get(v.get("id")) or next(
                        (b for b in board.values() if b.get("id") == v.get("id")), None)
                    if node is not None and "labelIds" in inp:
                        node["labels"]["nodes"] = [{"id": l, "name": LABEL_NAMES[l]}
                                                   for l in inp["labelIds"]]
                    if node is not None and "description" in inp:
                        node["description"] = inp["description"]
                else:
                    seen["updates"].append(v)
                out = json.dumps({"data": {"issueUpdate": {"success": True}}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
                return
            if "team(id" in q:
                self._send({"team": {"labels": {"nodes": [
                    {"id": k, "name": n} for k, n in LABEL_NAMES.items()]}}})
                return
            if "issue(id" in q:
                node = board.get(v.get("id"))
                self._send({"issue": None if node is None else {
                    "id": node["id"], "identifier": node["identifier"], "team": {"id": "team-1"},
                    "labels": {"nodes": [dict(l) for l in node["labels"]["nodes"]]}}})
                return
            wanted = {int(n) for n in v.get("n") or []}
            nodes = [json.loads(json.dumps(i)) for i in board.values()
                     if int(i["identifier"].split("-")[1]) in wanted]
            for n in nodes:
                for field in ("history", "comments", "attachments", "createdAt", "title",
                              "labels", "description"):
                    if field not in q:
                        n.pop(field, None)
            out = json.dumps({"data": {"issues": {"nodes": nodes, "pageInfo": {
                "hasNextPage": False, "endCursor": None}}}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    def _send(self, data):
        out = json.dumps({"data": data}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    H._send = _send
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_port, board, seen
    srv.shutdown()


def _gate(tmp_path, ids, active=True):
    g = tmp_path / "focus.json"
    g.write_text(json.dumps({"active": active, "critical": ids}))
    return g


def _run(tmp_path, port, gate, *args):
    env = dict(os.environ, KIPI_LINEAR_API_URL=f"http://127.0.0.1:{port}/graphql",
               KIPI_LINEAR_API_KEY="fixture-key-not-a-secret", KIPI_FOCUS_GATE=str(gate),
               KIPI_CRITICAL_STALL_STATE=str(tmp_path / "state"),
               KIPI_CRITICAL_STALL_NOW=NOW, KIPI_ALERT_CAPTURE=str(tmp_path / "alerts.txt"),
               KIPI_LANES_DIR=str(tmp_path / "lanes"))
    env.pop("PYTEST_CURRENT_TEST", None)
    return subprocess.run([sys.executable, str(ALARM), *args], env=env,
                          capture_output=True, text=True, timeout=60)


def _alerts(tmp_path):
    f = tmp_path / "alerts.txt"
    return [l for l in f.read_text().splitlines() if l] if f.exists() else []


def test_idle_61_minutes_files_one_alert_and_a_second_run_files_none(tmp_path, linear):
    """ASK-7757: the second sighting escalates ONCE (Urgent) and files nothing; the
    third sighting does neither. No per-ticket "already filed" counter line."""
    port, board, seen = linear
    board["ASK-7444"] = _issue("ASK-7444", "Dispatcher starts more than one run", "2026-12-19T20:59:00.000Z")
    gate = _gate(tmp_path, ["ASK-7444"])
    first = _run(tmp_path, port, gate, "--apply")
    assert first.returncode == 0, first.stderr
    got = _alerts(tmp_path)
    assert len(got) == 1 and "ASK-7444" in got[0] and "Dispatcher starts" in got[0], got
    assert seen["updates"] == []
    second = _run(tmp_path, port, gate, "--apply")
    assert second.returncode == 0, second.stderr
    assert len(_alerts(tmp_path)) == 1, "a second sighting filed again"
    assert seen["updates"] == [{"id": "ASK-7444"}], seen["updates"]
    assert "ESCALATED priority Urgent" in second.stdout
    rows = [json.loads(l) for l in
            (tmp_path / "state" / "escalations.jsonl").read_text().splitlines()]
    # ASK-7836: the first sighting also handed it to the fleet, once.
    assert [r["action"] for r in rows] == ["fleet", "urgent"], rows
    third = _run(tmp_path, port, gate, "--apply")
    assert third.returncode == 0, third.stderr
    assert len(_alerts(tmp_path)) == 1, "a third sighting filed again"
    assert len(seen["updates"]) == 1, "a third sighting escalated again"
    assert "already filed" not in second.stdout + third.stdout
    assert "1 escalated earlier" in third.stdout


def test_a_ticket_that_moved_is_filed_fresh_when_it_stalls_again(tmp_path, linear):
    """A stall's row lives only while it stays stalled: moving clears it."""
    port, board, seen = linear
    board["ASK-7444"] = _issue("ASK-7444", "Dispatcher starts more than one run", "2026-12-19T20:59:00.000Z")
    gate = _gate(tmp_path, ["ASK-7444"])
    assert _run(tmp_path, port, gate, "--apply").returncode == 0
    board["ASK-7444"]["comments"]["nodes"][0]["createdAt"] = "2026-12-19T21:59:00.000Z"
    assert _run(tmp_path, port, gate, "--apply").returncode == 0
    rec = json.loads((tmp_path / "state" / "alerted.json").read_text())
    assert rec == {}, rec
    assert seen["updates"] == []


def test_idle_59_minutes_files_nothing(tmp_path, linear):
    port, board, _ = linear
    board["ASK-7444"] = _issue("ASK-7444", "x", "2026-12-19T21:01:00.000Z")
    r = _run(tmp_path, port, _gate(tmp_path, ["ASK-7444"]), "--apply")
    assert r.returncode == 0, r.stderr
    assert _alerts(tmp_path) == []


def test_only_critical_tickets_are_asked_for_and_an_inactive_gate_asks_nothing(tmp_path, linear):
    port, board, seen = linear
    board["ASK-7444"] = _issue("ASK-7444", "x", "2026-12-19T10:00:00.000Z")
    _run(tmp_path, port, _gate(tmp_path, ["ASK-7444", "ask-12"]))
    assert sorted(int(n) for n in seen["vars"][-1]["n"]) == [12, 7444]
    calls = len(seen["vars"])
    r = _run(tmp_path, port, _gate(tmp_path, ["ASK-7444"], active=False), "--apply")
    assert r.returncode == 0 and len(seen["vars"]) == calls and _alerts(tmp_path) == []


def test_without_apply_it_reports_and_files_nothing(tmp_path, linear):
    port, board, _ = linear
    board["ASK-7444"] = _issue("ASK-7444", "x", "2026-12-19T10:00:00.000Z")
    r = _run(tmp_path, port, _gate(tmp_path, ["ASK-7444"]))
    assert r.returncode == 1 and "STALLED ASK-7444" in r.stdout
    assert _alerts(tmp_path) == []


@pytest.mark.parametrize("content", ["{", "[]"])
def test_an_unreadable_gate_is_incomplete_not_clean(tmp_path, linear, content):
    port, _, seen = linear
    gate = tmp_path / "focus.json"
    gate.write_text(content)
    r = _run(tmp_path, port, gate, "--apply")
    assert r.returncode == 9 and "INCOMPLETE" in r.stderr, (r.returncode, r.stderr)
    assert seen["vars"] == []


# ---------------------------------------------------------------------------
# ASK-7836: a stalled critical ticket is handed to the fleet, not only alerted.
# 2026-12-21: 85 critical tickets sat idle, every one alerted and raised to
# Urgent, because the worker takes only owner:sana tickets with a DoR and nothing
# gave them either.
# ---------------------------------------------------------------------------

def _labels(board, ident):
    return sorted(l["name"] for l in board[ident]["labels"]["nodes"])


def test_idle_61_minutes_without_owner_sana_gets_the_label_and_a_dor_stub(tmp_path, linear):
    port, board, seen = linear
    board["ASK-7808"] = _issue("ASK-7808", "Nightly gates red", "2026-12-19T20:59:00.000Z",
                               labels=("bug",))
    r = _run(tmp_path, port, _gate(tmp_path, ["ASK-7808"]), "--apply")
    assert r.returncode == 0, r.stderr
    assert _labels(board, "ASK-7808") == ["bug", "owner:sana"]
    d = board["ASK-7808"]["description"]
    assert d.startswith("Fix it.") and "\n## Definition of Ready" in d, d
    assert "1 handed to the fleet" in r.stdout, r.stdout
    rows = [json.loads(l) for l in (tmp_path / "state" / "escalations.jsonl").read_text().splitlines()]
    assert [x["action"] for x in rows] == ["fleet"], rows
    # The alert is still filed once, as before.
    assert len(_alerts(tmp_path)) == 1


def test_a_dor_already_present_is_not_stubbed_again(tmp_path, linear):
    port, board, seen = linear
    desc = "Spec.\n\n## Definition of Ready\n\n- **Files:** a.py"
    board["ASK-7808"] = _issue("ASK-7808", "x", "2026-12-19T20:59:00.000Z", description=desc)
    assert _run(tmp_path, port, _gate(tmp_path, ["ASK-7808"]), "--apply").returncode == 0
    assert board["ASK-7808"]["description"] == desc
    assert _labels(board, "ASK-7808") == ["owner:sana"]


def test_a_ticket_already_ready_for_the_fleet_is_not_written(tmp_path, linear):
    port, board, seen = linear
    board["ASK-7808"] = _issue("ASK-7808", "x", "2026-12-19T20:59:00.000Z", labels=("owner:sana",),
                               description="S.\n## Definition of Ready\n- x")
    r = _run(tmp_path, port, _gate(tmp_path, ["ASK-7808"]), "--apply")
    assert r.returncode == 0 and seen["handoff"] == [], seen["handoff"]
    assert "0 handed to the fleet" in r.stdout


def test_a_live_lane_mark_is_left_alone(tmp_path, linear):
    port, board, seen = linear
    board["ASK-7808"] = _issue("ASK-7808", "x", "2026-12-19T20:59:00.000Z")
    lanes = tmp_path / "lanes"
    lanes.mkdir()
    (lanes / "ASK-7808.json").write_text(json.dumps({
        "issue": "ASK-7808", "agent": "sana", "since": "2026-12-19T20:00:00Z",
        "until": "2026-12-20T20:00:00Z"}))
    r = _run(tmp_path, port, _gate(tmp_path, ["ASK-7808"]), "--apply")
    assert r.returncode == 0, r.stderr
    assert seen["handoff"] == [] and _labels(board, "ASK-7808") == []
    assert "1 lane-held" in r.stdout, r.stdout


def test_an_expired_lane_mark_does_not_hold_the_ticket(tmp_path, linear):
    port, board, seen = linear
    board["ASK-7808"] = _issue("ASK-7808", "x", "2026-12-19T20:59:00.000Z")
    lanes = tmp_path / "lanes"
    lanes.mkdir()
    (lanes / "ASK-7808.json").write_text(json.dumps({
        "issue": "ASK-7808", "agent": "sana", "until": "2026-12-19T21:00:00Z"}))
    assert _run(tmp_path, port, _gate(tmp_path, ["ASK-7808"]), "--apply").returncode == 0
    assert _labels(board, "ASK-7808") == ["owner:sana"]


def test_a_founder_routed_ticket_is_not_relabelled(tmp_path, linear):
    port, board, seen = linear
    board["ASK-7808"] = _issue("ASK-7808", "x", "2026-12-19T20:59:00.000Z", labels=("owner:assaf",))
    assert _run(tmp_path, port, _gate(tmp_path, ["ASK-7808"]), "--apply").returncode == 0
    assert seen["handoff"] == []


def test_idle_59_minutes_is_not_handed_off_and_report_mode_writes_nothing(tmp_path, linear):
    port, board, seen = linear
    board["ASK-7808"] = _issue("ASK-7808", "x", "2026-12-19T21:01:00.000Z")
    assert _run(tmp_path, port, _gate(tmp_path, ["ASK-7808"]), "--apply").returncode == 0
    board["ASK-7809"] = _issue("ASK-7809", "y", "2026-12-19T10:00:00.000Z")
    assert _run(tmp_path, port, _gate(tmp_path, ["ASK-7809"])).returncode == 1
    assert seen["handoff"] == []


def test_unreadable_lanes_hand_off_nothing_and_the_run_fails(tmp_path, linear):
    """PR #1338 r1: a lanes reader that cannot look must not pass as 0 failed."""
    port, board, seen = linear
    board["ASK-7808"] = _issue("ASK-7808", "x", "2026-12-19T20:59:00.000Z")
    (tmp_path / "lanes").write_text("not a directory")
    r = _run(tmp_path, port, _gate(tmp_path, ["ASK-7808"]), "--apply")
    assert r.returncode == 6, (r.returncode, r.stdout, r.stderr)
    assert seen["handoff"] == [] and "lanes unreadable" in r.stderr
    assert len(_alerts(tmp_path)) == 1, "the alert must still be filed"
