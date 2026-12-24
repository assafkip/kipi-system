#!/usr/bin/env python3
"""Stop/SubagentStop hook: do not end the turn while a background job runs.

A background Bash result carries the harness's own task id:

    toolUseResult.backgroundTaskId
    toolUseResult.backgroundOutputPath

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


_CLAUSE_START = r"(?:^|[.!?]\s+)(?:[-*+]\s+|\d+[.)]\s+)?"
_RULED_OUT = (
    r"\b(?:is|are|was|were|would|could|should|might|must"
    r"|seems?|appears?|looks?|sounds?)\s+"
    r"(?!(?:not|never|no\s+longer)\b)"
    r"(?:(?!not\b|never\b)\w+\s+){0,2}"
    r"(?:unnecessary|premature|pointless|unneeded|optional|waste"
    r"|complete|completed|done|finished|over)\b"
    r"|\b(?:not|never|no\s+longer|isn't|aren't|wasn't|weren't)\s+"
    r"(?:\w+\s+){0,2}(?:needed|required|necessary|planned)\b"
)
_RULING_SCOPE = (r"(?:(?!\b(?:because|since|but|although|though|while|when|if|unless|so)\b)"
                 r"[^.!?\n;])*")
_CONTINUATION_RE = re.compile(
    r"\bnext\b[\s,;:.\-–—]*i(?:['’]ll| will)\s+"
    r"(?!(?:not|no\s+longer|never)\b)"
    r"|\bi(?:['’]ll| will)\s+continue\b"
    r"|\b(?:i(?:'ll| will)|we(?:'ll| will))\s+be\s+continuing\b"
    r"|\b(?:i(?:'m| am)|we(?:'re| are))\s+"
    r"(?!(?:not|no\s+longer|never)\s+)(?:still\s+)?continuing\b"
    r"|" + _CLAUSE_START + r"continuing\s+"
    r"(?:with|on|by|to|from|into|in|after|until|as|the|this|that|these|those|my|our|next|now"
    r"|work\s+(?:on|with|in|for))\b"
    r"(?!" + _RULING_SCOPE + r"(?:" + _RULED_OUT + r"))"
    r"|" + _CLAUSE_START + r"continuing\s*[.!?]"
    r"|" + _CLAUSE_START +
    r"(?:i(?:'m| am)\s+|we(?:'re| are)\s+)?starting\b(?:(?!\.)[^\n]){0,80}?\bnow"
    r"(?=\s*[.!?](?:\s|$)|\s*$)",
    re.I | re.M)


_AVAILABILITY_RE = re.compile(
    r"\bi(?:['’]ll| will)\s+continue\s+to\s+be\s+(?:available|here|around)\b",
    re.I)
_SUPPORT_WORK_TAIL = (
    r"(?![^.!?\n;]*\b(?:and|or)\s+(?:(?:i|we)(?:['’]ll|\s+will)?\s+)?"
    r"(?:run|finish|continue|start|complete|do|make|write|test|check|fix|implement"
    r"|refactor|migrate|deploy|ship|build|land|commit|push|merge|update|add|remove"
    r"|delete|create)\b)"
    r"(?![^.!?\n;]*\b(?:and|or)\s+"
    r"(?:(?:(?:i|we)(?:['’]ll|['’]m|['’]re|\s+will|\s+am|\s+are)"
    r"(?:\s+be)?\s+(?:(?:still|now)\s+)?)"
    r"(?:finishing|continuing|starting|completing|running|working|implementing"
    r"|writing|testing|checking|fixing|deploying|shipping|refactoring|migrating"
    r"|building|landing|committing|pushing|merging|updating|adding|removing"
    r"|deleting|creating|doing|making)\b"
    r"|(?:finishing|continuing|starting|completing|running|working|implementing"
    r"|writing|testing|checking|fixing|deploying|shipping)\s+"
    r"(?:the|my|our|this|that|these|those|a|an|on|with|to|work)\b))"
)
_SUPPORT_TAIL_END = (
    r"(?![^.!?\n;]*\b(?:while|when|before|after|until|because|although|though|but|then|so)\b)"
    + _SUPPORT_WORK_TAIL +
    r"(?![^.!?\n;]*,\s*(?:finishing|continuing|starting|completing|running|working"
    r"|implementing|writing|testing|checking|fixing|deploying|shipping)\b)"
    r"[^.!?\n;]*"
)
_SUPPORT_TAIL_RE = re.compile(
    r"^(?:\s+(?:if\s+you\b|to\s+(?:help|assist|answer|discuss|chat)\b"
    r"|for\s+(?!(?:finishing|continuing|starting|completing|running|working"
    r"|implementing|writing|testing|checking|fixing|deploying|shipping)\b)\w+\b)"
    r"(?:\s+when\s+needed(?=[.!?]?\s*$))?"
    + _SUPPORT_TAIL_END + r")?[.!?]?\s*$",
    re.I)


def last_assistant_text(transcript_path):
    """The final assistant prose after the last user record, or "".

    A tool result is a user record: once the announced tool call has run, the
    prose before it is no longer the message ending the turn.
    """
    last = ""
    try:
        fh = open(transcript_path, encoding="utf-8", errors="replace")
    except OSError:
        return last
    with fh:
        for line in fh:
            try:
                record = json.loads(line)
            except (ValueError, TypeError):
                continue
            if record.get("type") == "user":
                last = ""
                continue
            if record.get("type") != "assistant":
                continue
            text = "\n".join(_texts(record)).strip()
            if text:
                last = text
    return last


_FINAL_STATEMENT_SPLIT_RE = re.compile(r"(?:[.!?]+[\"')\]]*\s+|\n+)")


def _final_statement(tail):
    """The last sentence or line: an earlier offer of support is not next work."""
    parts = _FINAL_STATEMENT_SPLIT_RE.split(tail)
    return next((part.strip() for part in reversed(parts) if part.strip()), "")


def _strip_availability_offer(statement):
    """Drop a support-only 'I will continue to be available ...' ending.

    The exemption stops at a clause boundary: 'available for questions while I
    finish the refactor' still announces work and must keep the turn open.
    """
    match = _AVAILABILITY_RE.search(statement)
    if match and _SUPPORT_TAIL_RE.match(statement[match.end():]):
        return statement[:match.start()]
    return statement


def continuation_without_trigger(text):
    """True when the turn ends by announcing more work with no pending trigger."""
    tail = (text or "").strip()[-600:]
    if not tail or tail.endswith("?"):
        return False
    statement = _strip_availability_offer(_final_statement(tail))
    return bool(_CONTINUATION_RE.search(statement))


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
            if ("backgroundTaskId" not in line and "background_task_id" not in line
                    and "<task-notification" not in line):
                continue
            try:
                record = json.loads(line)
            except (ValueError, TypeError):
                continue
            if record.get("type") != "user":
                continue
            result = record.get("toolUseResult")
            content = _message_content(record)
            if isinstance(result, dict) and isinstance(content, list):
                task_id = result.get("backgroundTaskId") or result.get("background_task_id")
                if task_id:
                    task_id = str(task_id)
                    for block in content:
                        if not isinstance(block, dict) or block.get("type") != "tool_result":
                            continue
                        tool_id = str(block.get("tool_use_id") or "")
                        if task_id in finished_tasks or tool_id in finished_tools:
                            continue
                        tasks[task_id] = {
                            "tool_use_id": tool_id,
                            "output_path": str(result.get("backgroundOutputPath")
                                               or result.get("background_output_path") or ""),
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
    transcript = str(payload.get("transcript_path") or "")
    running = running_tasks(transcript)
    if not running and not payload.get("stop_hook_active") and continuation_without_trigger(last_assistant_text(transcript)):
        print("CONTINUATION GATE: the turn ends by announcing more work, but no "
              "background task is pending to re-invoke the session. Make the next "
              "tool call now, or end on a direct question for the founder.", file=sys.stderr)
        return 2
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
