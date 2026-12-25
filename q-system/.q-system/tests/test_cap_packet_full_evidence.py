"""ASK-7979: the cap packet carries the evidence that caused the cap.

Three holes the ASK-7149 RCA named: review bodies cut at RCA_SOURCE_CHARS,
`gh pr checks` exit 8 read as unreadable, and the rc=1 worker run's stderr absent.
The rework covers the layer above each fix: a cleared attempts row is not a
current failure, a shared worker log is not one issue's output, and preserving
one oversized source must not drop the sources after it.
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


def _frame(marker_ts, issue, *output):
    return [f"{marker_ts} run-output-start {issue}", *output,
            f"{marker_ts} run-output-end {issue}"]


def _failed_run(marker_ts, *output, issue="ASK-7979"):
    lines = [f"2026-12-24T06:25:42Z start {issue} on sana/ask-7979"]
    lines.extend(_frame(marker_ts, issue, *output))
    lines.append(
        f"{marker_ts} run-duration {issue} secs=8 limit=1800s "
        "outcome=fail rc=1")
    return "\n".join(lines) + "\n"


def _rc1_row(marker_ts):
    return {"ASK-7979": {"count": 3, "last": marker_ts,
                          "why": "claude run failed rc=1"}}


def _worker_block(packet):
    return packet.split("=== WORKER RUN STDERR (rc=1) ===\n", 1)[1].split("\n=== ", 1)[0]


def test_review_body_is_not_truncated(packet_env, monkeypatch):
    mod = _load()
    body = "FINDING-START " + ("x" * 4000) + " FINDING-END"
    packet = _packet(mod, packet_env, monkeypatch, body)
    assert "FINDING-END" in packet
    assert "COMMENT-END" in packet
    assert "UNREADABLE" not in packet.split("=== REVIEW THREADS", 1)[1].split("\n===", 1)[0]


def test_review_larger_than_the_packet_budget_keeps_later_sources(packet_env, monkeypatch):
    """ASK-7979 rework finding 5: `budget = -1` dropped every later source."""
    mod = _load()
    (packet_env / "linear-worker.log").write_text(
        _failed_run("2026-12-24T06:25:50Z",
                    "ERROR: worker exploded after the big review"))
    (packet_env / "attempts.json").write_text(
        json.dumps(_rc1_row("2026-12-24T06:25:50Z")))
    body = "BIG-FINDING-START " + ("y" * 45000) + " BIG-FINDING-END"
    packet = _packet(mod, packet_env, monkeypatch, body)
    assert "BIG-FINDING-END" in packet
    assert "ERROR: worker exploded after the big review" in _worker_block(packet)
    assert "fixture spec" in packet


def test_gh_checks_exit_8_is_pending_with_the_check_list(packet_env, monkeypatch):
    mod = _load()
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    block = packet.split("=== CI CHECKS ON PR #1561 ===\n", 1)[1].split("\n=== ", 1)[0]
    assert block.splitlines()[0] == "CI STATUS: checks pending (gh pr checks exit 8)"
    assert "pending\ttests\thttps://example.test/t" in block
    assert "UNREADABLE" not in block


def test_rc1_worker_stderr_is_attached(packet_env, monkeypatch):
    mod = _load()
    (packet_env / "linear-worker.log").write_text(
        _failed_run("2026-12-24T06:25:50Z",
                    "runner noise that is not the failure",
                    "ERROR: worker exploded before it could push"))
    (packet_env / "attempts.json").write_text(
        json.dumps(_rc1_row("2026-12-24T06:25:50Z")))
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    assert "ERROR: worker exploded before it could push" in _worker_block(packet)


def test_rc1_marker_is_matched_across_a_second_boundary(packet_env, monkeypatch):
    """ASK-7979 rework finding 4: the ledger stamps the later bump_attempt."""
    mod = _load()
    (packet_env / "linear-worker.log").write_text(
        _failed_run("2026-12-24T06:25:50Z", "ERROR: boundary failure"))
    (packet_env / "attempts.json").write_text(
        json.dumps(_rc1_row("2026-12-24T06:25:51Z")))
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    assert "ERROR: boundary failure" in _worker_block(packet)


def test_cleared_attempts_count_does_not_attach_an_old_failure(packet_env, monkeypatch):
    """ASK-7979 rework finding 1: clear_caps leaves `why` and `last` behind."""
    mod = _load()
    (packet_env / "linear-worker.log").write_text(
        _failed_run("2026-12-24T06:25:50Z", "ERROR: old failed build"))
    (packet_env / "attempts.json").write_text(json.dumps({
        "ASK-7979": {"last": "2026-12-24T06:25:50Z",
                     "why": "claude run failed rc=1"}}))
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    assert "WORKER RUN STDERR" not in packet


def test_attempts_below_the_cap_do_not_attach_a_failure(packet_env, monkeypatch):
    """A worker failure is not a review cap's evidence before the attempts cap."""
    mod = _load()
    (packet_env / "linear-worker.log").write_text(
        _failed_run("2026-12-24T06:25:50Z", "ERROR: one failed attempt"))
    (packet_env / "attempts.json").write_text(json.dumps({
        "ASK-7979": {"count": 2, "last": "2026-12-24T06:25:50Z",
                     "why": "claude run failed rc=1"}}))
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    assert "WORKER RUN STDERR" not in packet


def test_concurrent_worker_output_is_not_attached_to_this_issue(packet_env, monkeypatch):
    """ASK-7979 rework finding 2: the shared log has no per-line owner."""
    mod = _load()
    lines = ["2026-12-24T06:25:40Z start ASK-7979 on sana/ask-7979"]
    lines += _frame("2026-12-24T06:25:42Z", "ASK-7979",
                    "TARGET: useful failure context")
    lines += ["2026-12-24T06:25:45Z start ASK-1234 on sana/ask-1234"]
    lines += _frame("2026-12-24T06:25:46Z", "ASK-1234",
                    "ERROR: foreign worker failure")
    lines += [
        "2026-12-24T06:25:50Z run-duration ASK-7979 secs=10 limit=1800s "
        "outcome=fail rc=1"]
    (packet_env / "linear-worker.log").write_text("\n".join(lines) + "\n")
    (packet_env / "attempts.json").write_text(
        json.dumps(_rc1_row("2026-12-24T06:25:50Z")))
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    block = _worker_block(packet)
    assert "TARGET: useful failure context" in block
    assert "foreign worker failure" not in block


def test_worker_stderr_keeps_the_final_error_after_long_output(packet_env, monkeypatch):
    """ASK-7979 rework finding 3: the collector truncated the tail's head."""
    mod = _load()
    (packet_env / "linear-worker.log").write_text(
        _failed_run("2026-12-24T06:25:50Z",
                    "x" * 3000,
                    "ERROR: final failure after long output"))
    (packet_env / "attempts.json").write_text(
        json.dumps(_rc1_row("2026-12-24T06:25:50Z")))
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    assert "ERROR: final failure after long output" in _worker_block(packet)


def test_latest_failed_run_is_the_one_attached(packet_env, monkeypatch):
    """With no ledger timestamp to match, the last rc=1 marker wins."""
    mod = _load()
    (packet_env / "linear-worker.log").write_text(
        _failed_run("2026-12-24T06:25:40Z", "ERROR: old failed build")
        + _failed_run("2026-12-24T06:25:50Z", "ERROR: newest failed build"))
    (packet_env / "attempts.json").write_text(
        json.dumps(_rc1_row("2026-12-24T06:25:50Z")))
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    block = _worker_block(packet)
    assert "ERROR: newest failed build" in block
    assert "ERROR: old failed build" not in block

def test_other_worker_started_first_does_not_attach_its_interleaved_output(
        packet_env, monkeypatch):
    """Round 2 finding 1: the other run began before this issue's boundary."""
    mod = _load()
    lines = [
        "2026-12-24T06:25:40Z start ASK-1234 on sana/ask-1234",
        "2026-12-24T06:25:42Z start ASK-7979 on sana/ask-7979"]
    lines += _frame("2026-12-24T06:25:43Z", "ASK-1234",
                    "ERROR: foreign worker failure")
    lines += [
        "2026-12-24T06:25:50Z run-duration ASK-7979 secs=8 limit=1800s "
        "outcome=fail rc=1"]
    (packet_env / "linear-worker.log").write_text("\n".join(lines) + "\n")
    (packet_env / "attempts.json").write_text(
        json.dumps(_rc1_row("2026-12-24T06:25:50Z")))
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    block = _worker_block(packet)
    assert "ERROR: foreign worker failure" not in block
    assert "withheld" in block


def test_output_after_a_concurrent_worker_ends_is_still_attached(
        packet_env, monkeypatch):
    """Suppress only the ambiguous overlap, not this issue's whole run."""
    mod = _load()
    lines = [
        "2026-12-24T06:25:40Z start ASK-1234 on sana/ask-1234",
        "2026-12-24T06:25:42Z start ASK-7979 on sana/ask-7979"]
    lines += _frame("2026-12-24T06:25:43Z", "ASK-1234",
                    "ERROR: foreign output during the overlap")
    lines += [
        "2026-12-24T06:25:44Z run-duration ASK-1234 secs=4 limit=1800s "
        "outcome=ok"]
    lines += _frame("2026-12-24T06:25:45Z", "ASK-7979",
                    "ERROR: target failure after the other worker ended")
    lines += [
        "2026-12-24T06:25:50Z run-duration ASK-7979 secs=8 limit=1800s "
        "outcome=fail rc=1"]
    (packet_env / "linear-worker.log").write_text("\n".join(lines) + "\n")
    (packet_env / "attempts.json").write_text(
        json.dumps(_rc1_row("2026-12-24T06:25:50Z")))
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    block = _worker_block(packet)
    assert "ERROR: target failure after the other worker ended" in block
    assert "ERROR: foreign output during the overlap" not in block


def test_latest_failed_run_without_output_clears_an_earlier_failure(
        packet_env, monkeypatch):
    """Round 2 finding 2: an empty latest run must not reuse old stderr."""
    mod = _load()
    (packet_env / "linear-worker.log").write_text(
        _failed_run("2026-12-24T06:25:40Z", "ERROR: old failed build")
        + _failed_run("2026-12-24T06:25:50Z"))
    (packet_env / "attempts.json").write_text(
        json.dumps(_rc1_row("2026-12-24T06:25:50Z")))
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    block = _worker_block(packet)
    assert "ERROR: old failed build" not in block
    assert "captured no output" in block


def test_a_stale_worker_start_does_not_hide_this_runs_output(
        packet_env, monkeypatch):
    """A crashed worker's unmatched start must not silence later packets."""
    mod = _load()
    (packet_env / "linear-worker.log").write_text(
        "2026-12-20T06:25:40Z start ASK-1234 on sana/ask-1234 in "
        "/tmp/ASK-1234 (attempt 1/3)\n"
        + _failed_run("2026-12-24T06:25:50Z",
                      "ERROR: target failure after a stale start"))
    (packet_env / "attempts.json").write_text(
        json.dumps(_rc1_row("2026-12-24T06:25:50Z")))
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    assert "ERROR: target failure after a stale start" in _worker_block(packet)


def test_a_worker_in_its_second_bounded_rework_is_not_swept_as_stale(
        packet_env, monkeypatch):
    """One start covers the primary run and an in-process rework pass."""
    mod = _load()
    lines = [
        "2026-12-24T06:25:40Z start ASK-1234 on sana/ask-1234 in "
        "/tmp/ASK-1234 (attempt 1/3)",
        "2026-12-24T07:00:40Z start ASK-7979 on sana/ask-7979"]
    lines += _frame("2026-12-24T07:00:41Z", "ASK-1234",
                    "ERROR: foreign output from ASK-1234s still-live rework")
    lines += [
        "2026-12-24T07:00:50Z run-duration ASK-7979 secs=10 limit=1800s "
        "outcome=fail rc=1"]
    (packet_env / "linear-worker.log").write_text("\n".join(lines) + "\n")
    (packet_env / "attempts.json").write_text(
        json.dumps(_rc1_row("2026-12-24T07:00:50Z")))
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    block = _worker_block(packet)
    assert "ERROR: foreign output from ASK-1234s still-live rework" not in block
    assert "withheld" in block


def test_under_cap_review_keeps_worker_stderr_and_the_spec(
        packet_env, monkeypatch):
    """Round 5 minor: a 34k review starved the sources after it."""
    mod = _load()
    (packet_env / "linear-worker.log").write_text(
        _failed_run("2026-12-24T06:25:50Z",
                    "e" * 3900,
                    "ERROR: final failure after the large review"))
    (packet_env / "attempts.json").write_text(
        json.dumps(_rc1_row("2026-12-24T06:25:50Z")))
    body = "FINDING-START " + ("d" * 30000) + " FINDING-END"
    spec = "SPEC-START " + ("s" * 2400) + " SPEC-END"
    review_json = json.dumps({
        "reviews": [{"state": "CHANGES_REQUESTED", "body": body}],
        "comments": [{"body": "COMMENT-START " + ("z" * 4000) + " COMMENT-END"}],
        "title": "fixture PR",
        "mergeStateStatus": "BLOCKED",
    })
    _gh_stub(packet_env, review_json)
    monkeypatch.setenv(
        "PATH", str(packet_env) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setattr(mod, "_spec_for", lambda _issue: (spec, None))
    sources = mod.collect_rca_sources("ASK-7979", "1561", "-")
    packet = mod.build_rca_packet(
        "ASK-7979", "escalated", "1561", "-", "fixture cap", sources)
    assert "FINDING-END" in packet
    assert "ERROR: final failure after the large review" in _worker_block(packet)
    assert "SPEC-END" in packet


def test_unframed_second_runner_output_after_its_end_is_withheld(
        packet_env, monkeypatch):
    """Round 5 major: the producer writes the second runner after run-duration."""
    mod = _load()
    (packet_env / "linear-worker.log").write_text(
        "2026-12-24T06:00:00Z start ASK-1111 on sana/ask-1111 in "
        "/tmp/ASK-1111 (attempt 3/3)\n"
        "2026-12-24T06:30:00Z run-duration ASK-1111 secs=1800 limit=1800s "
        "edits_last_10m=0 session=none outcome=fail rc=1\n"
        "ASK-1111 SECOND RUNNER: reading the Definition of Ready\n"
        "2026-12-24T06:35:00Z start ASK-7979 on sana/ask-7979 in "
        "/tmp/ASK-7979 (attempt 3/3)\n"
        "ASK-1111 SECOND RUNNER: ERROR: bedrock is unreachable, giving up\n"
        "2026-12-24T07:05:00Z run-duration ASK-7979 secs=1800 limit=1800s "
        "edits_last_10m=0 session=none outcome=fail rc=1\n")
    (packet_env / "attempts.json").write_text(
        json.dumps(_rc1_row("2026-12-24T07:05:01Z")))
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    block = _worker_block(packet)
    assert "ASK-1111" not in block
    assert "bedrock is unreachable" not in block
    assert "withheld" in block
    assert "no run-output frame" in block


def test_second_runner_frame_after_the_end_marker_is_attached(
        packet_env, monkeypatch):
    """Framing must not make the packet quieter about the second runner."""
    mod = _load()
    lines = [
        "2026-12-24T06:00:00Z start ASK-7979 on sana/ask-7979 in "
        "/tmp/ASK-7979 (attempt 3/3)",
        "2026-12-24T06:30:00Z run-duration ASK-7979 secs=1800 limit=1800s "
        "edits_last_10m=0 session=none outcome=fail rc=1",
    ]
    lines += _frame("2026-12-24T06:31:00Z", "ASK-7979",
                    "SECOND RUNNER: ERROR: bedrock is unreachable, giving up")
    (packet_env / "linear-worker.log").write_text("\n".join(lines) + "\n")
    (packet_env / "attempts.json").write_text(
        json.dumps(_rc1_row("2026-12-24T06:30:01Z")))
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    block = _worker_block(packet)
    assert "SECOND RUNNER: ERROR: bedrock is unreachable, giving up" in block
    assert "withheld" not in block


def test_overlapping_run_output_frames_are_withheld(packet_env, monkeypatch):
    """Two open frames make a raw line ambiguous, even with owners named."""
    mod = _load()
    lines = [
        "2026-12-24T06:25:40Z start ASK-7979 on sana/ask-7979",
        "2026-12-24T06:25:41Z start ASK-1234 on sana/ask-1234",
        "2026-12-24T06:25:42Z run-output-start ASK-7979",
        "2026-12-24T06:25:43Z run-output-start ASK-1234",
        "ERROR: a line written while both frames were open",
        "2026-12-24T06:25:44Z run-output-end ASK-7979",
        "2026-12-24T06:25:45Z run-output-end ASK-1234",
        "2026-12-24T06:25:50Z run-duration ASK-7979 secs=8 limit=1800s "
        "outcome=fail rc=1",
    ]
    (packet_env / "linear-worker.log").write_text("\n".join(lines) + "\n")
    (packet_env / "attempts.json").write_text(
        json.dumps(_rc1_row("2026-12-24T06:25:50Z")))
    packet = _packet(mod, packet_env, monkeypatch, "short review")
    block = _worker_block(packet)
    assert "a line written while both frames were open" not in block
    assert "withheld" in block


def test_every_runner_transcript_is_framed_in_the_worker_log():
    """The producer half of round 5: a frame must name the runner's issue."""
    worker = SCRIPTS / "linear-worker.sh"
    lines = worker.read_text().splitlines()
    launches = [
        i for i, line in enumerate(lines)
        if 'run_bounded "$TIMEOUT_SECONDS"' in line
        and "tee -a '$LOG' > '$RUN_OUT_FILE'" in line
    ]
    assert len(launches) == 4
    for i in launches:
        before = "\n".join(lines[max(0, i - 5):i])
        after = "\n".join(lines[i + 1:i + 5])
        assert 'run-output-start %s' in before
        assert 'run-output-end %s' in after
