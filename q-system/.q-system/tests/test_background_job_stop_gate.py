"""ASK-7634: a Stop hook must block while a background job is still running.

The fixture is the captured JSONL shape of Claude Code background Bash records:
an assistant tool_use, the user tool_result carrying toolUseResult
.backgroundTaskId, and the later task-notification that ends it. Values are
sanitized. A live job is proved by a real child process holding the task output
file open, which is the liveness signal the hook reads.

Run only this file:
    python3 -m pytest q-system/.q-system/tests/test_background_job_stop_gate.py -q

Mutation loop: point BACKGROUND_JOB_STOP_GATE_UNDER_TEST at a mutant copy of
the hook and run this same file. Each decision point has one mutant.
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SCRIPT = Path(os.environ.get("BACKGROUND_JOB_STOP_GATE_UNDER_TEST") or
              ROOT / "plugins/kipi-core/hooks/background-job-stop-gate.py")
FIXTURE = HERE / "fixtures" / "background-job-stop-gate" / "events.jsonl.fixture"
RAW = [json.loads(line) for line in FIXTURE.read_text().splitlines() if line.strip()]


def records(*needles):
    return [r for r in RAW if any(n in json.dumps(r) for n in needles)]


def materialized(recs, out_dir):
    return json.loads(json.dumps(recs).replace("@OUT@", str(out_dir)))


def notification(task_id, tool_use_id, status="completed"):
    return {
        "type": "user",
        "message": {"role": "user", "content": (
            "<task-notification>\n"
            f"<task-id>{task_id}</task-id>\n"
            f"<tool-use-id>{tool_use_id}</tool-use-id>\n"
            f"<status>{status}</status>\n"
            "<summary>Background command finished</summary>\n"
            "</task-notification>"
        )},
        "origin": {"kind": "task-notification", "producer": "session-task", "runId": "run-x"},
    }


def run_hook(tmp_path, recs, live_task=False, stop_hook_active=False, transcript=True, event="Stop"):
    out_dir = tmp_path / "tasks"
    out_dir.mkdir(exist_ok=True)
    for name in ("live.output", "done.output", "failed.output"):
        (out_dir / name).write_text("output\n")
    holder = None
    if live_task:
        fh = open(out_dir / "live.output", "w")
        holder = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            stdout=fh, stderr=subprocess.STDOUT,
        )
        fh.close()
    try:
        tpath = tmp_path / "transcript.jsonl"
        if transcript:
            rows = materialized(recs, out_dir)
            tpath.write_text("".join(json.dumps(r) + "\n" for r in rows))
        payload = {
            "session_id": "test-session",
            "transcript_path": str(tpath),
            "hook_event_name": event,
            "stop_hook_active": stop_hook_active,
        }
        return subprocess.run(
            [sys.executable, str(SCRIPT)], input=json.dumps(payload),
            capture_output=True, text=True, timeout=20,
        )
    finally:
        if holder is not None:
            holder.terminate()
            try:
                holder.wait(timeout=5)
            except subprocess.TimeoutExpired:
                holder.kill()
                holder.wait(timeout=5)


LIVE = records("task_live", "toolu_bg_live")
DONE = records("task_done", "toolu_bg_done")
FAILED = records("task_failed", "toolu_bg_failed")
FOREGROUND = records("toolu_fg")


def test_a_live_background_task_blocks_the_turn_end(tmp_path):
    p = run_hook(tmp_path, LIVE + DONE + FAILED + FOREGROUND, live_task=True)
    assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)
    assert "task_live" in p.stderr
    assert "still running" in p.stderr
    assert "task_done" not in p.stderr
    assert "task_failed" not in p.stderr


def test_the_harness_loop_guard_does_not_bypass_a_live_task(tmp_path):
    p = run_hook(tmp_path, LIVE, live_task=True, stop_hook_active=True)
    assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)
    assert "task_live" in p.stderr


SUBAGENT = json.loads((FIXTURE.parent / "subagent-stop.json.fixture").read_text())
MOVED = "Command was moved to the background (ID: bown00001) so that a message can reach you. "


def stop_subagent(tmp_path, agent_records, main_records=(), hold=(), **event):
    """A captured SubagentStop event: the main session's transcript and the agent's own one."""
    for name in ("live.output", "bown00001.output"):
        (tmp_path / name).write_text("output\n")
    paths = {"@MAIN@": tmp_path / "main.jsonl", "@AGENT@": tmp_path / "agent.jsonl", "@OUT@": tmp_path}
    text = json.dumps(dict(SUBAGENT["event"], **event))
    for mark, path in paths.items():
        text = text.replace(mark, str(path))
    for path, recs in ((paths["@MAIN@"], main_records), (paths["@AGENT@"], agent_records)):
        path.write_text("".join(json.dumps(r) + "\n" for r in materialized(list(recs), tmp_path)))
    holders = []
    try:
        for name in hold:
            with open(tmp_path / name, "a") as fh:
                holders.append(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdout=fh))
        return subprocess.run([sys.executable, str(SCRIPT)], input=text, capture_output=True, text=True, timeout=20)
    finally:
        for holder in holders:
            holder.kill()
            holder.wait(timeout=5)


def test_a_subagent_is_not_held_for_a_job_of_the_main_session(tmp_path):
    p = stop_subagent(tmp_path, [], main_records=LIVE, hold=["live.output"])
    assert (p.returncode, p.stderr) == (0, "")


def test_a_subagent_is_held_for_its_own_job_only(tmp_path):
    p = stop_subagent(tmp_path, SUBAGENT["agent_records"][:2], main_records=LIVE,
                      hold=["live.output", "bown00001.output"])
    assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)
    assert "bown00001" in p.stderr and "task_live" not in p.stderr


def test_a_command_the_harness_moved_to_the_background_holds_its_agent(tmp_path):
    recs = json.loads(json.dumps(SUBAGENT["agent_records"][:2]))
    result = recs[1]["message"]["content"][0]
    result["content"] = MOVED + result["content"].split(". ", 1)[1]
    assert stop_subagent(tmp_path, recs, hold=["bown00001.output"]).returncode == 2


def test_a_finished_job_of_the_subagent_does_not_hold_it(tmp_path):
    own = SUBAGENT["agent_records"]
    assert stop_subagent(tmp_path, own, hold=["bown00001.output"]).returncode == 0
    assert stop_subagent(tmp_path, own[:2]).returncode == 0


def test_output_that_quotes_a_background_start_is_not_a_job(tmp_path):
    recs = json.loads(json.dumps(SUBAGENT["agent_records"][:2]))
    result = recs[1]["message"]["content"][0]
    result["content"] = "a log of another agent:\n" + result["content"]
    assert stop_subagent(tmp_path, recs, hold=["bown00001.output"]).returncode == 0


def test_a_subagent_with_no_transcript_of_its_own_is_not_judged_by_the_main_one(tmp_path):
    p = stop_subagent(tmp_path, [], main_records=LIVE, hold=["live.output"], agent_transcript_path="")
    assert p.returncode == 0, p.stderr


def test_a_completion_notification_releases_the_task(tmp_path):
    done_live = notification("task_live", "toolu_bg_live", "completed")
    p = run_hook(tmp_path, LIVE + [done_live], live_task=True)
    assert p.returncode == 0, (p.returncode, p.stdout, p.stderr)


def test_a_notification_can_release_by_tool_use_id_alone(tmp_path):
    done_live = notification("task_live", "toolu_bg_live")
    done_live["message"]["content"] = done_live["message"]["content"].replace(
        "<task-id>task_live</task-id>\n", "")
    p = run_hook(tmp_path, LIVE + [done_live], live_task=True)
    assert p.returncode == 0, (p.returncode, p.stdout, p.stderr)


def test_a_failed_task_is_finished_not_running(tmp_path):
    p = run_hook(tmp_path, FAILED)
    assert p.returncode == 0, (p.returncode, p.stdout, p.stderr)


def test_a_stale_output_file_does_not_block_after_the_process_is_gone(tmp_path):
    p = run_hook(tmp_path, LIVE)
    assert p.returncode == 0, (p.returncode, p.stdout, p.stderr)


def load_gate():
    spec = importlib.util.spec_from_file_location("background_job_stop_gate", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def live_transcript(tmp_path):
    rows = materialized(LIVE, tmp_path)
    path = tmp_path / "transcript.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return path


def running_live_task_ids(module, tmp_path):
    running = module.running_tasks(str(live_transcript(tmp_path)))
    return [task_id for task_id, _task in running]


@pytest.mark.parametrize("payload", [
    b"x\n[exited with code 0]\n",
    b"x\n\n[exited with code 137]\n",
    b"x\n[killed]\n",
    b"x" * 200_000 + b"\n[exited with code 0]\n",
], ids=["exit-0", "blank-line-exit-137", "killed", "long-output"])
def test_lsof_unknown_accepts_a_final_harness_end_mark(tmp_path, monkeypatch, payload):
    module = load_gate()
    monkeypatch.setattr(module, "_open_paths", lambda paths: None)
    (tmp_path / "live.output").write_bytes(payload)
    assert running_live_task_ids(module, tmp_path) == []


def test_lsof_unknown_without_an_end_mark_stays_running(tmp_path, monkeypatch):
    module = load_gate()
    monkeypatch.setattr(module, "_open_paths", lambda paths: None)
    (tmp_path / "live.output").write_bytes(b"x\nstill working\n")
    assert running_live_task_ids(module, tmp_path) == ["task_live"]


@pytest.mark.parametrize("payload", [
    b"x\n[exited with code 0]\nmore\n",
    b"x\nsaw [killed]\n",
], ids=["mark-not-last", "mark-in-longer-last-line"])
def test_lsof_unknown_ignores_an_end_mark_that_is_not_the_final_line(
        tmp_path, monkeypatch, payload):
    module = load_gate()
    monkeypatch.setattr(module, "_open_paths", lambda paths: None)
    (tmp_path / "live.output").write_bytes(payload)
    assert running_live_task_ids(module, tmp_path) == ["task_live"]


def test_lsof_open_wins_over_a_final_harness_end_mark(tmp_path, monkeypatch):
    module = load_gate()
    monkeypatch.setattr(
        module, "_open_paths", lambda paths: {module._norm(p) for p in paths})
    (tmp_path / "live.output").write_bytes(b"x\n[exited with code 0]\n")
    assert running_live_task_ids(module, tmp_path) == ["task_live"]


def test_lsof_unknown_with_a_missing_output_file_stays_running(tmp_path, monkeypatch):
    module = load_gate()
    monkeypatch.setattr(module, "_open_paths", lambda paths: None)
    assert running_live_task_ids(module, tmp_path) == ["task_live"]


def test_a_task_with_no_output_path_fails_closed(tmp_path):
    recs = json.loads(json.dumps(LIVE))
    for record in recs:
        result = record.get("toolUseResult")
        if isinstance(result, dict):
            result.pop("backgroundOutputPath", None)
    p = run_hook(tmp_path, recs)
    assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)
    assert "task_live" in p.stderr


def test_foreground_tools_and_missing_transcripts_pass(tmp_path):
    assert run_hook(tmp_path, FOREGROUND).returncode == 0
    assert run_hook(tmp_path, [], transcript=False).returncode == 0


def test_the_lesson_is_held_by_this_test_and_its_ledger_row():
    lesson_id = "do-not-end-a-turn-while-a-background-job-is-running"
    lesson = ROOT / "q-system" / "lessons" / f"{lesson_id}.md"
    text = lesson.read_text()
    assert f"id: {lesson_id}" in text
    assert "held_by: q-system/.q-system/tests/test_background_job_stop_gate.py" in text
    assert lesson_id in Path(__file__).read_text()
    ledger = json.loads((ROOT / "lesson-candidates/.processed.json").read_text())
    row = ledger[f"hand-{lesson_id}"]
    assert row == {
        "instance": "skeleton",
        "status": "hand-authored",
        "date": "2026-11-07",
        "lesson_id": lesson_id,
    }


def test_the_hook_is_wired_for_stop_and_subagent_stop():
    name = "background-job-stop-gate.py"
    hooks = json.loads((ROOT / "plugins/kipi-core/hooks/hooks.json").read_text())["hooks"]
    for event in ("Stop", "SubagentStop"):
        commands = [
            h.get("command", "")
            for group in hooks[event]
            for h in group.get("hooks", [])
        ]
        assert any(name in c for c in commands), event


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))