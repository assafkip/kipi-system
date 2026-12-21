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


def _issue(ident, title, comment_at, state="unstarted"):
    return {"identifier": ident, "title": title, "createdAt": "2026-12-01T10:00:00.000Z",
            "state": {"type": state},
            "history": {"nodes": [{"createdAt": "2026-12-02T10:00:00.000Z", "toState": {"id": "s"}}]},
            "comments": {"nodes": [{"createdAt": comment_at}]},
            "attachments": {"nodes": []}}


@pytest.fixture
def linear():
    seen = {"vars": [], "updates": []}
    board = {}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            q, v = body.get("query", ""), body.get("variables") or {}
            seen["vars"].append(v)
            if "issueUpdate" in q:
                # ASK-7757: the Urgent raise on a second sighting.
                seen["updates"].append(v)
                out = json.dumps({"data": {"issueUpdate": {"success": True}}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
                return
            wanted = {int(n) for n in v.get("n") or []}
            nodes = [json.loads(json.dumps(i)) for i in board.values()
                     if int(i["identifier"].split("-")[1]) in wanted]
            for n in nodes:
                for field in ("history", "comments", "attachments", "createdAt", "title"):
                    if field not in q:
                        n.pop(field, None)
            out = json.dumps({"data": {"issues": {"nodes": nodes, "pageInfo": {
                "hasNextPage": False, "endCursor": None}}}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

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
               KIPI_CRITICAL_STALL_NOW=NOW, KIPI_ALERT_CAPTURE=str(tmp_path / "alerts.txt"))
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
    rows = (tmp_path / "state" / "escalations.jsonl").read_text().splitlines()
    assert len(rows) == 1 and json.loads(rows[0])["action"] == "urgent"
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
