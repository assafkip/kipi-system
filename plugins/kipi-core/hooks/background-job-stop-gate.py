#!/usr/bin/env python3
"""Stop/SubagentStop hook: do not end the turn while a background job runs.

A background Bash result carries the harness's own task id:

    toolUseResult.backgroundTaskId
    toolUseResult.backgroundOutputPath

A subagent's own transcript has no toolUseResult (captured 2026-12-24). There the id and
the path are only in the text of the result, so both are read from its first words.

Its later <task-notification> says the job ended. Match the two by task id or
tool-use-id. A transcript outlives the process that ran the job, so an unmatched
id alone is not proof it is still running: a resumed or compacted session would
block forever on a dead job. The job's output file must still be held open by a
live process. This reads no model prose and runs no shell. When lsof is
silent, the harness's end mark on the output's last line is a second proof
that the job finished.

Exit 0 = end the turn. Exit 2 = keep the turn open; stderr is the reason the
harness feeds back to the agent.
"""
import json
import os
import re
import shutil
import subprocess
import sys

_NOTIFICATION_RE = re.compile(r"<task-notification\b[^>]*>(.*?)</task-notification>", re.I | re.S)
_END_MARK_RE = re.compile(rb"\n\[(?:exited with code \d+|killed)\]\n\Z")
_STARTED_RE = re.compile(r"\ACommand (?:running in|was moved to the) background\b[^\n]{0,20}?\bID: (\w+)")
_OUTPUT_RE = re.compile(r"Output is being written to: (\S+\.output)\b")
_TERMINAL = {"completed", "failed", "killed", "stopped", "cancelled", "canceled",
             "timed_out", "timeout", "error", "success", "succeeded"}


def _tag(block, name):
    m = re.search(r"<%s\b[^>]*>(.*?)</%s>" % (re.escape(name), re.escape(name)), block, re.I | re.S)
    return m.group(1).strip() if m else ""


def _message_content(record):
    msg = record.get("message")
    return msg.get("content") if isinstance(msg, dict) else None


def _texts(record):
    """User-message text only. Assistant prose may quote a notification."""
    content = _message_content(record)
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        return [b.get("text", "") for b in content
                if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)]
    return []


def _started(record, content):
    """(task id, output path) of the background job this result started, else ("", "")."""
    result = record.get("toolUseResult")
    if isinstance(result, dict):
        return (str(result.get("backgroundTaskId") or result.get("background_task_id") or ""),
                str(result.get("backgroundOutputPath") or result.get("background_output_path") or ""))
    for block in content:
        text = block.get("content") if isinstance(block, dict) and block.get("type") == "tool_result" else None
        if isinstance(text, list):
            text = "".join(str(b.get("text") or "") for b in text if isinstance(b, dict))
        # Anchored at the first word: a command that prints another agent's log quotes the
        # same sentence further down, and that is not a job of this agent.
        start = _STARTED_RE.match(text) if isinstance(text, str) else None
        if start:
            path = _OUTPUT_RE.search(text)
            return start.group(1), path.group(1) if path else ""
    return "", ""


def _own_transcript(payload):
    """The transcript of the agent that stops.

    For a SubagentStop `transcript_path` is the MAIN session's. Read here, it held every
    agent for a job of the main session, and never saw the agent's own (ASK-7634).
    """
    key = "agent_transcript_path" if payload.get("hook_event_name") == "SubagentStop" else "transcript_path"
    return str(payload.get(key) or "")


def read_tasks(transcript_path):
    """task id -> {tool_use_id, output_path}, for jobs with no terminal notice."""
    tasks = {}
    finished_tasks = set()
    finished_tools = set()
    try:
        fh = open(transcript_path, encoding="utf-8", errors="replace")
    except OSError:
        return tasks
    with fh:
        for line in fh:
            if "background" not in line and "<task-notification" not in line:
                continue
            try:
                record = json.loads(line)
            except (ValueError, TypeError):
                continue
            if record.get("type") != "user":
                continue
            content = _message_content(record)
            if isinstance(content, list):
                task_id, output_path = _started(record, content)
                if task_id:
                    for block in content:
                        if not isinstance(block, dict) or block.get("type") != "tool_result":
                            continue
                        tool_id = str(block.get("tool_use_id") or "")
                        if task_id in finished_tasks or tool_id in finished_tools:
                            continue
                        tasks[task_id] = {
                            "tool_use_id": tool_id,
                            "output_path": output_path,
                        }
            for text in _texts(record):
                for block in _NOTIFICATION_RE.findall(text):
                    status = _tag(block, "status").lower()
                    if status not in _TERMINAL:
                        continue
                    task_id = _tag(block, "task-id")
                    tool_id = _tag(block, "tool-use-id")
                    if task_id:
                        finished_tasks.add(task_id)
                        tasks.pop(task_id, None)
                    if tool_id:
                        finished_tools.add(tool_id)
                        for key, task in list(tasks.items()):
                            if task["tool_use_id"] == tool_id:
                                tasks.pop(key, None)
    return tasks


def _norm(path):
    try:
        return os.path.realpath(path)
    except OSError:
        return os.path.abspath(path)


def _has_end_mark(path):
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - 64), os.SEEK_SET)
            return _END_MARK_RE.search(fh.read()) is not None
    except OSError:
        return False


def _open_paths(paths):
    """Which of paths are held open by a live process, or None if unknowable."""
    targets = {_norm(p) for p in paths if p}
    if not targets:
        return set()
    if sys.platform.startswith("linux"):
        return _proc_open(targets)
    return _lsof_open(targets)


def _lsof_open(targets):
    binary = next((p for p in ("/usr/sbin/lsof", "/usr/bin/lsof") if os.path.exists(p)), None)
    binary = binary or shutil.which("lsof")
    if not binary:
        return None
    try:
        proc = subprocess.run([binary, "-F", "n", "--", *sorted(targets)],
                              capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode not in (0, 1):
        return None
    live = set()
    for line in proc.stdout.splitlines():
        if line.startswith("n"):
            live.add(_norm(line[1:]))
    return live & targets


def _proc_open(targets):
    live = set()
    try:
        pids = os.listdir("/proc")
    except OSError:
        return None
    for pid in pids:
        if not pid.isdigit():
            continue
        fd_dir = f"/proc/{pid}/fd"
        try:
            fds = os.listdir(fd_dir)
        except OSError:
            continue
        for fd in fds:
            try:
                target = os.readlink(f"{fd_dir}/{fd}")
            except OSError:
                continue
            if target.endswith(" (deleted)"):
                target = target[:-len(" (deleted)")]
            if _norm(target) in targets:
                live.add(_norm(target))
                break
    return live


def running_tasks(transcript_path):
    pending = read_tasks(transcript_path)
    if not pending:
        return []
    with_output = [t for t in pending.values() if t["output_path"]]
    live = _open_paths([t["output_path"] for t in with_output])
    running = []
    for task_id, task in pending.items():
        output_path = task["output_path"]
        # 2026-12-23: an lsof timeout made 29 finished jobs look running and
        # blocked turn end. While lsof is silent, the last-line end mark is
        # only a second proof: a running job whose own last line so far is a
        # copied mark is taken as finished. Any answer from lsof wins.
        if not output_path:
            running.append((task_id, task))
        elif live is not None:
            if _norm(output_path) in live:
                running.append((task_id, task))
        elif not _has_end_mark(output_path):
            running.append((task_id, task))
    return running


def main():
    try:
        payload = json.load(sys.stdin)
    except (ValueError, TypeError):
        return 0
    if not isinstance(payload, dict):
        return 0
    event = payload.get("hook_event_name")
    if event not in (None, "Stop", "SubagentStop"):
        return 0
    running = running_tasks(_own_transcript(payload))
    if not running:
        return 0
    names = ", ".join(task_id for task_id, _task in running[:8])
    more = "" if len(running) <= 8 else f" (+{len(running) - 8} more)"
    print(f"BACKGROUND JOB GATE: {len(running)} background task(s) still running: "
          f"{names}{more}. Wait for the task to finish and act on its result before "
          "ending the turn; do not trust a wake-up alert.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        # A Stop hook must not wedge the session when its own read breaks.
        print(f"background-job-stop-gate: {exc!r}", file=sys.stderr)
        sys.exit(0)
