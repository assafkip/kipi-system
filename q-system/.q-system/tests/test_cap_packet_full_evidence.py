"""ASK-7979: the cap packet carries the evidence that caused the cap.

Three holes the ASK-7149 RCA named: review bodies cut at RCA_SOURCE_CHARS,
`gh pr checks` exit 8 read as unreadable, and the rc=1 worker run's stderr absent.
"""
import importlib.util
import json
import os
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
ESCALATE = SCRIPTS / "fable-escalate.py"


def _load():
    spec = importlib.util.spec_from_file_location("fable_escalate_full_evidence", ESCALATE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def packet_env(tmp_path, monkeypatch):
    attempts = tmp_path / "attempts.json"
    attempts.write_text("{}")
    monkeypatch.setenv("CAP_ATTEMPTS", str(attempts))
    monkeypatch.setenv("CAP_WORKER_LOG", str(tmp_path / "linear-worker.log"))
    return tmp_path


def _gh_stub(tmp_path, review_json, checks_out="pending\ttests\thttps://example.test/t\n",
             checks_rc=8):
    gh = tmp_path / "gh"
    gh.write_text(f"""#!/usr/bin/env python3
import sys
if sys.argv[1:3] == ["pr", "view"]:
    sys.stdout.write({review_json!r})
    raise SystemExit(0)
if sys.argv[1:3] == ["pr", "checks"]:
    sys.stdout.write({checks_out!r})
    raise SystemExit({checks_rc})
raise SystemExit(0)
""")
    gh.chmod(0o755)
    return gh


def _packet(mod, tmp_path, monkeypatch, review_body):
    review_json = json.dumps({
        "reviews": [{"state": "CHANGES_REQUESTED", "body": review_body}],
        "comments": [{"body": "COMMENT-START " + ("z" * 4000) + " COMMENT-END"}],
        "title": "fixture PR",
        "mergeStateStatus": "BLOCKED",
    })
    _gh_stub(tmp_path, review_json)
    monkeypatch.setenv(
        "PATH", str(tmp_path) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setattr(mod, "_spec_for", lambda _issue: ("fixture spec", None))
    sources = mod.collect_rca_sources("ASK-7979", "1561", "-")
    return mod.build_rca_packet(
        "ASK-7979", "escalated", "1561", "-", "fixture cap", sources)


def test_review_body_is_not_truncated(packet_env, monkeypatch):
    mod = _load()
    body = "FINDING-START " + ("x" * 4000) + " FINDING-END"
    packet = _packet(mod, packet_env, monkeypatch, body)
    assert "FINDING-END" in packet
    assert "COMMENT-END" in packet
    assert "UNREADABLE" not in packet.split("=== REVIEW THREADS", 1)[1].split("\n===", 1)[0]


def test_review_larger_than_the_packet_budget_is_still_whole(packet_env, monkeypatch):
    mod = _load()
    body = "BIG-FINDING-START " + ("y" * 45000) + " BIG-FINDING-END"
    packet = _packet(mod, packet_env, monkeypatch, body)
    assert "BIG-FINDING-END" in packet


def test_gh_checks_exit_8_is_pending_with_the_check_list(packet_env, monkeypatch):
    mod = _load()
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    block = packet.split("=== CI CHECKS ON PR #1561 ===\n", 1)[1].split("\n=== ", 1)[0]
    assert block.splitlines()[0] == "CI STATUS: checks pending (gh pr checks exit 8)"
    assert "pending\ttests\thttps://example.test/t" in block
    assert "UNREADABLE" not in block


def test_rc1_worker_stderr_is_attached(packet_env, monkeypatch):
    mod = _load()
    log = packet_env / "linear-worker.log"
    log.write_text(
        "2026-12-24T06:25:42Z start ASK-7979 on sana/ask-7979\n"
        "runner noise that is not the failure\n"
        "ERROR: worker exploded before it could push\n"
        "2026-12-24T06:25:50Z run-duration ASK-7979 secs=8 limit=1800s "
        "outcome=fail rc=1\n")
    (packet_env / "attempts.json").write_text(json.dumps({
        "ASK-7979": {"last": "2026-12-24T06:25:50Z",
                     "why": "claude run failed rc=1"}}))
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    block = packet.split("=== WORKER RUN STDERR (rc=1) ===\n", 1)[1].split("\n=== ", 1)[0]
    assert "ERROR: worker exploded before it could push" in block


def test_no_rc1_worker_stderr_source_without_a_failed_run(packet_env, monkeypatch):
    mod = _load()
    (packet_env / "attempts.json").write_text(json.dumps({
        "ASK-7979": {"last": "2026-12-24T06:25:50Z", "why": "review cap"}}))
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    assert "WORKER RUN STDERR" not in packet