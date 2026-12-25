"""ASK-7979 round 6: frame ownership in the shared worker log.

A frame is only evidence while it is open, and a raw line written while two
frames are open belongs to neither. These tests cover the crashed second
runner that used to leave a frame open forever, the partial transcript that
used to hide its own warning, and the commit-hook output the producer used to
write without a frame.
"""
import importlib.util
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
ESCALATE = SCRIPTS / "fable-escalate.py"
WORKER = SCRIPTS / "linear-worker.sh"


def _load():
    spec = importlib.util.spec_from_file_location("fable_escalate_frame_ownership", ESCALATE)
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


def _gh_stub(tmp_path):
    gh = tmp_path / "gh"
    gh.write_text("""#!/usr/bin/env python3
import sys
if sys.argv[1:3] == ["pr", "view"]:
    sys.stdout.write('{"reviews": [], "comments": [], "title": "fixture", "mergeStateStatus": "BLOCKED"}')
    raise SystemExit(0)
if sys.argv[1:3] == ["pr", "checks"]:
    raise SystemExit(0)
raise SystemExit(0)
""")
    gh.chmod(0o755)
    return gh


def _worker_block(mod, tmp_path, monkeypatch):
    _gh_stub(tmp_path)
    monkeypatch.setenv(
        "PATH", str(tmp_path) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setattr(mod, "_spec_for", lambda _issue: ("fixture spec", None))
    sources = mod.collect_rca_sources("ASK-7979", "1561", "-")
    packet = mod.build_rca_packet(
        "ASK-7979", "escalated", "1561", "-", "fixture cap", sources)
    return packet.split("=== WORKER RUN STDERR (rc=1) ===\n", 1)[1].split("\n=== ", 1)[0]


def _rc1_row(marker_ts):
    return {"ASK-7979": {"count": 3, "last": marker_ts,
                          "why": "claude run failed rc=1"}}


def _frame(marker_ts, issue, *output):
    return [f"{marker_ts} run-output-start {issue}", *output,
            f"{marker_ts} run-output-end {issue}"]


def test_a_crashed_second_runner_frame_expires(packet_env, monkeypatch):
    """Round 6 finding 2: an orphan frame must not silence later issues."""
    mod = _load()
    lines = [
        "2026-12-19T06:00:00Z start ASK-1111 on sana/ask-1111",
        "2026-12-19T06:30:00Z run-duration ASK-1111 secs=1800 limit=1800s "
        "outcome=fail rc=1",
        "2026-12-19T06:31:00Z run-output-start ASK-1111",
        "ASK-1111 second runner stopped mid-transcript",
        "2026-12-24T06:00:00Z start ASK-7979 on sana/ask-7979",
        "2026-12-24T06:00:01Z run-output-start ASK-7979",
        "ERROR: target failure five days after the orphan",
        "2026-12-24T06:00:02Z run-output-end ASK-7979",
        "2026-12-24T06:25:50Z run-duration ASK-7979 secs=1800 limit=1800s "
        "outcome=fail rc=1",
    ]
    (packet_env / "linear-worker.log").write_text("\n".join(lines) + "\n")
    (packet_env / "attempts.json").write_text(
        json.dumps(_rc1_row("2026-12-24T06:25:50Z")))
    block = _worker_block(mod, packet_env, monkeypatch)
    assert "ERROR: target failure five days after the orphan" in block
    assert "ASK-1111 second runner" not in block


def test_partial_frame_overlap_keeps_captured_text_and_warns(
        packet_env, monkeypatch):
    """Round 6 finding 3: safe text must not hide dropped failure lines."""
    mod = _load()
    lines = [
        "2026-12-24T06:25:40Z start ASK-7979 on sana/ask-7979",
        "2026-12-24T06:25:41Z run-output-start ASK-7979",
        "TARGET: runner started normally",
        "2026-12-24T06:25:42Z start ASK-1234 on sana/ask-1234",
        "2026-12-24T06:25:43Z run-output-start ASK-1234",
        "ERROR: target final failure during overlap",
        "2026-12-24T06:25:44Z run-output-end ASK-1234",
        "2026-12-24T06:25:45Z run-output-end ASK-7979",
        "2026-12-24T06:25:50Z run-duration ASK-7979 secs=10 limit=1800s "
        "outcome=fail rc=1",
    ]
    (packet_env / "linear-worker.log").write_text("\n".join(lines) + "\n")
    (packet_env / "attempts.json").write_text(
        json.dumps(_rc1_row("2026-12-24T06:25:50Z")))
    block = _worker_block(mod, packet_env, monkeypatch)
    assert "TARGET: runner started normally" in block
    assert "ERROR: target final failure during overlap" not in block
    assert "withheld" in block
    assert "concurrent run-output frames shared" in block


def test_an_unframed_line_from_an_active_worker_is_not_attributed_to_the_target(
        packet_env, monkeypatch):
    """Round 6 finding 1: a sole frame is not proof while another run is active."""
    mod = _load()
    lines = [
        "2026-12-24T06:25:40Z start ASK-1234 on sana/ask-1234",
        "2026-12-24T06:25:41Z run-output-start ASK-1234",
        "B: runner output",
        "2026-12-24T06:25:42Z run-output-end ASK-1234",
        "2026-12-24T06:25:43Z start ASK-7979 on sana/ask-7979",
        "2026-12-24T06:25:44Z run-output-start ASK-7979",
        "TARGET: own runner output",
        "🥊 linear-identity: refusing the commit",
        "2026-12-24T06:25:45Z run-duration ASK-1234 secs=5 limit=1800s "
        "outcome=ok",
        "2026-12-24T06:25:46Z run-output-end ASK-7979",
        "2026-12-24T06:25:50Z run-duration ASK-7979 secs=7 limit=1800s "
        "outcome=fail rc=1",
    ]
    (packet_env / "linear-worker.log").write_text("\n".join(lines) + "\n")
    (packet_env / "attempts.json").write_text(
        json.dumps(_rc1_row("2026-12-24T06:25:50Z")))
    block = _worker_block(mod, packet_env, monkeypatch)
    assert "TARGET: own runner output" not in block
    assert "linear-identity" not in block
    assert "withheld" in block


def test_post_run_linear_label_output_is_framed_in_the_worker_log():
    """Round 7 finding 1: the label runs after run-duration, so it needs a frame."""
    lines = WORKER.read_text().splitlines()
    calls = [line for line in lines if '"$SYNC" label "$ISSUE"' in line]
    assert len(calls) == 1, "expected the post-run label call"
    for call in calls:
        assert 'log_framed_output "$ISSUE" python3 "$SYNC" label' in call
        assert '>>"$LOG" 2>&1' in call


def test_commit_runner_output_is_framed_in_the_worker_log():
    """Round 6 finding 1, producer half: no raw commit-hook write."""
    lines = WORKER.read_text().splitlines()
    writes = [
        i for i, line in enumerate(lines)
        if "printf '%s\\n' \"$commit_out\" >>\"$LOG\"" in line
    ]
    assert writes, "commit_runner_edits no longer logs commit output"
    assert len(writes) == 1
    for i in writes:
        assert 'log_framed_output "$issue" printf' in lines[i]


def test_reviewer_transcripts_are_framed_in_the_worker_log():
    """Reviewer output is raw shared-log text and needs an issue frame too."""
    lines = WORKER.read_text().splitlines()
    calls = [
        line for line in lines
        if "$REVIEWER_CMD" in line and "--post" in line
    ]
    assert len(calls) == 3, "expected both reviewer call sites and the tree fallback"
    for call in calls:
        assert "log_framed_output" in call
        assert '>>"$LOG" 2>&1' in call


def test_commit_path_git_plumbing_is_not_written_raw():
    """Git diagnostics between a runner and its run-duration need a frame."""
    text = WORKER.read_text()
    commit_path = text.split("stage_runner_edits() {", 1)[1].split(
        "tree_fingerprint() {", 1)[0]
    raw_git = [
        line for line in commit_path.splitlines()
        if "git " in line and ('>>"$LOG"' in line or '2>>"$LOG"' in line)
    ]
    assert raw_git, "the commit path no longer logs git plumbing"
    for line in raw_git:
        assert 'log_framed_output "$issue" git ' in line, line
    assert commit_path.count('stage_runner_edits "$tree" "$issue"') == 2
    assert 'log_framed_output "$issue" printf' in commit_path


def test_frame_markers_do_not_add_a_blank_raw_line(tmp_path):
    """A marker starts at column 0, with a newline only when the log needs it."""
    text = WORKER.read_text()
    helpers = []
    for name in ("frame_log", "log_framed_output"):
        match = re.search(rf"^{name}\(\) \{{.*?^\}}", text, re.M | re.S)
        assert match, f"{name} is not defined"
        helpers.append(match.group(0))
    log = tmp_path / "worker.log"
    log.write_text("already terminated\n")
    script = """TS() { printf '%s' '2026-12-24T06:25:50Z'; }
LOG="$1"
__HELPERS__
frame_log start ASK-7979
printf 'unterminated' >>"$LOG"
frame_log end ASK-7979
log_framed_output ASK-7979 bash -c 'printf framed; exit 7' >>"$LOG" 2>&1
rc=$?
captured="$(log_framed_output ASK-7979 printf 'tree-hash' 2>>"$LOG")"
printf 'rc=%s captured=%s\n' "$rc" "$captured"
""".replace("__HELPERS__", "\n\n".join(helpers))
    run = subprocess.run(
        ["bash", "-c", script, "_", str(log)],
        text=True, capture_output=True, check=False,
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout == "rc=7 captured=tree-hash\n"
    assert log.read_text() == (
        "already terminated\n"
        "2026-12-24T06:25:50Z run-output-start ASK-7979\n"
        "unterminated\n"
        "2026-12-24T06:25:50Z run-output-end ASK-7979\n"
        "2026-12-24T06:25:50Z run-output-start ASK-7979\n"
        "framed\n"
        "2026-12-24T06:25:50Z run-output-end ASK-7979\n"
        "2026-12-24T06:25:50Z run-output-start ASK-7979\n"
        "2026-12-24T06:25:50Z run-output-end ASK-7979\n"
    )
