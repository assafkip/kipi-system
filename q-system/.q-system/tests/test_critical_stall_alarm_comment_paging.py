"""critical-stall-alarm.py must see the newest comment on either page order (ASK-7452).

PR #1296's re-review: a critical ticket with more than 100 comments read as idle
for weeks because the alarm only looked at comments(first:100). Live Linear pages
that connection newest first, but the alarm must not depend on which end holds
the newest comment. This fixture serves exactly 100 comments per page from the
requested end, in either order, and drives the real script.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

HERE = pathlib.Path(__file__).resolve().parent
BASE = HERE / "test_critical_stall_alarm.py"
spec = importlib.util.spec_from_file_location("critical_stall_alarm_base", BASE)
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)


@pytest.fixture
def paged_linear():
    board = {}
    order = {"value": "desc"}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            q, v = body.get("query", ""), body.get("variables") or {}
            wanted = {int(n) for n in v.get("n") or []}
            nodes = [json.loads(json.dumps(i)) for i in board.values()
                     if int(i["identifier"].split("-")[1]) in wanted]
            for n in nodes:
                for field in ("history", "comments", "attachments", "createdAt",
                              "title", "labels", "description"):
                    if field not in q:
                        n.pop(field, None)
                if "comments" in n:
                    ordered = sorted(n["comments"]["nodes"],
                                     key=lambda c: c["createdAt"],
                                     reverse=order["value"] == "desc")
                    if "comments(first:100)" in q:
                        n["comments"]["nodes"] = ordered[:100]
                    elif "comments(last:100)" in q:
                        n["comments"]["nodes"] = ordered[-100:]
            out = json.dumps({"data": {"issues": {"nodes": nodes, "pageInfo": {
                "hasNextPage": False, "endCursor": None}}}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_port, board, order
    srv.shutdown()


@pytest.mark.parametrize("order", ["desc", "asc"])
def test_the_newest_comment_counts_past_the_first_hundred(tmp_path, paged_linear, order):
    port, board, ordering = paged_linear
    ordering["value"] = order
    board["ASK-7444"] = base._issue(
        "ASK-7444", "a critical ticket in an active converge loop",
        "2026-11-01T00:00:00.000Z", labels=("owner:sana",),
        description="S.\n## Definition of Ready\n- x")
    comments = [{"createdAt": "2026-11-%02dT%02d:00:00.000Z" % (1 + i // 20, i % 20)}
                for i in range(149)]
    comments.append({"createdAt": "2026-12-19T21:55:00.000Z"})
    board["ASK-7444"]["comments"]["nodes"] = comments
    r = base._run(tmp_path, port, base._gate(tmp_path, ["ASK-7444"]), "--apply")
    assert r.returncode == 0, r.stderr
    assert base._alerts(tmp_path) == [], r.stdout
    assert "none idle 60+ min" in r.stdout