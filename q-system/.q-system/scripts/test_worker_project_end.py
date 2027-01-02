"""The ticket starter starts nothing in a project without a clear finish line (ASK-8352).

Founder, 2027-01-01: "it is not allowed to start a project that does not have a clear and defined
finish line". Drives the real picker of linear-worker.sh (dry, no model call) against a made-up
board. KIPI_WORKER_UNDER_TEST points at another copy of the worker, to see the cases red.
"""
import json
import os
import re
import socketserver
import subprocess
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest

WORKER = os.environ.get("KIPI_WORKER_UNDER_TEST") or str(Path(__file__).with_name("linear-worker.sh"))
HEAD = "## The work is finished when\n\n"
PROVEN = "- [x] The form works. Seen 2027-01-01: one entry sent.\n"
OPEN = HEAD + "- [ ] The page loads in two seconds.\n" + PROVEN
NO_LINE = {
    "none-known": HEAD + "No finish line known.\n",
    "empty": None,
    "only-outcome": "**Outcome:** the site gets better.\n",
    "all-struck": HEAD + '- [ ] ~~The page loads in two seconds.~~ Founder 2027-01-01: "drop that line"\n',
}


def issue(number, project):
    return {"id": f"u{number}", "identifier": f"ASK-{number}", "title": f"made-up {number}", "priority": 0,
            "description": "**Outcome:** it works.\n\n## Definition of Ready\n\n* **Files:** a.py\n",
            "state": {"name": "Backlog", "type": "backlog"}, "startedAt": None, "dueDate": None,
            "createdAt": "2026-08-01T10:00:00.000Z", "labels": {"nodes": [{"name": "owner:sana"}]},
            "project": {"name": project}}


def git(*args):
    subprocess.run(["git", *map(str, args)], check=True, capture_output=True)


@pytest.fixture
def start(tmp_path):
    """start(projects, *args) -> (tickets offered, what the worker said)."""
    board = {}

    class Linear(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"])).decode()
            if "teams(" in body:
                out = {"data": {"teams": {"nodes": [{"id": "t"}]}}}
            elif "projects(" in body:
                out = board["projects"]
            else:
                out = {"data": {"issues": {"nodes": [issue(901, "skel"), issue(902, "skel")],
                                           "pageInfo": {"hasNextPage": False, "endCursor": None}}}}
            raw = json.dumps(out).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    # Not HTTPServer: its start asks the name service who 127.0.0.1 is, 35 s on 2027-01-01.
    server = socketserver.TCPServer(("127.0.0.1", 0), Linear)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    skel, origin = tmp_path / "skel", tmp_path / "origin.git"
    git("init", "--quiet", "--bare", "-b", "main", origin)
    git("init", "--quiet", "-b", "main", skel)
    git("-C", skel, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "--quiet", "--allow-empty", "-m", "seed")
    git("-C", skel, "remote", "add", "origin", origin)
    git("-C", skel, "push", "--quiet", "-u", "origin", "main")

    def run(projects, *args, gh=None):
        board["projects"] = projects
        if gh is not None:   # a repo on GitHub, whose `gh pr list` prints this or fails
            stub = tmp_path / "bin" / "gh"
            stub.parent.mkdir(exist_ok=True)
            stub.write_text(f'#!/bin/sh\ncase "$*" in "pr list"*) {gh} ;; esac\n')
            stub.chmod(0o755)
        env = dict(os.environ, KIPI_SKEL=str(skel), KIPI_STATE_DIR=str(tmp_path / "state"), KIPI_NOTIFY="/usr/bin/true",
                   KIPI_LINEAR_API_URL=f"http://127.0.0.1:{server.server_address[1]}/graphql", KIPI_LINEAR_API_KEY="made-up")
        if gh is not None:
            env["PATH"] = f"{stub.parent}:{env['PATH']}"
            registry = tmp_path / "registry.json"
            registry.write_text(json.dumps({"instances": [{"name": "skel", "path": str(skel), "dispatch": {
                "enabled": True, "expected_remote": "https://github.com/made-up/skel.git"}}]}))
            env["KIPI_SLUG_REGISTRY"] = str(registry)
        done = subprocess.run(["bash", WORKER, "--limit", "99", *args], env=env, capture_output=True, text=True)
        said = done.stdout + done.stderr
        return sorted(set(re.findall(r"would work (ASK-\d+)", said))), said

    yield run
    server.shutdown()


def projects(content, name="skel", more=False):
    return {"data": {"projects": {"nodes": [{"name": name, "content": content}], "pageInfo": {"hasNextPage": more}}}}


def test_a_project_with_a_line_left_starts_as_before(start):
    offered, said = start(projects(OPEN))
    assert offered == ["ASK-901", "ASK-902"], said
    assert "are not started" not in said


@pytest.mark.parametrize("case", NO_LINE)
def test_a_project_without_a_finish_line_starts_nothing_and_is_named_once(start, case):
    offered, said = start(projects(NO_LINE[case]))
    assert offered == [], said
    assert said.count("project skel: it has no finish line, so its 2 ready ticket(s) are not started") == 1, said


def test_a_project_whose_lines_are_all_proven_starts_nothing(start):
    offered, said = start(projects(HEAD + PROVEN))
    assert offered == [] and "every line of its finish list is proven" in said, said


def test_a_ticket_named_by_hand_is_held_too(start):
    assert start(projects(OPEN), "--issue", "ASK-901")[0] == ["ASK-901"]
    offered, said = start(projects(NO_LINE["none-known"]), "--issue", "ASK-901")
    assert offered == [] and "its 1 ready ticket(s) are not started" in said, said


def test_a_named_ticket_with_an_open_pull_request_goes_on(start):
    """converge names its ticket on every round; the work was started before."""
    named = (projects(NO_LINE["none-known"]), "--issue", "ASK-901")
    assert start(*named, gh="echo sana/ask-901-made-up")[0] == ["ASK-901"]
    assert start(*named, gh="echo sana/ask-9012")[0] == []
    offered, said = start(*named, gh="exit 1")
    assert offered == [] and "did not say if ASK-901 has an open PR" in said, said


def test_a_project_missing_from_the_answer_starts_nothing(start):
    offered, said = start(projects(OPEN, name="another"))
    assert offered == [] and "its project was not in the list" in said, said


@pytest.mark.parametrize("answer", [{"errors": [{"message": "made-up outage"}]}, projects(OPEN, more=True)],
                         ids=["outage", "too-many"])
def test_an_unread_project_list_starts_nothing(start, answer):
    offered, said = start(answer)
    assert offered == [] and "project finish lines unread" in said, said
