#!/usr/bin/env python3
"""ASK-7149 rework: the continuation gate blocks announced work, not prose.

PR #1561 review finding: a negated or descriptive "continuing" in a valid
completed-work summary returned 2. These cases hold both sides of the narrowed
match: announced continuations in the final statement still block, and
completed summaries with earlier support or continuation language do not.

Run: python3 test_ask_7149_continuation_gate.py [--mutants]
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOOK = HERE.parents[2] / "plugins" / "kipi-core" / "hooks" / "background-job-stop-gate.py"
CHILD_ENV = "ASK7149_CONTINUATION_MUTANT_CHILD"

BLOCKING = (
    "The edit is done. Next I'll run the check.",
    "Next, I'll run the check.",
    "Next I’ll run the check.",
    "Continuing with the next batch.",
    "Continuing work on the next batch.",
    "Continuing the refactor is not done.",
    "Continuing the refactor would not be premature.",
    "Continuing the refactor because the old code is unnecessary.",
    "I'm continuing the refactor.",
    "I'll be continuing with the next batch.",
    "Starting the migration now.",
    "I will continue to be available and run the check.",
    "I will continue to be available to run the check.",
    "I'll continue to be available for questions while I finish the refactor.",
    "I'll continue to be available for questions, finishing the refactor now.",
    "I'll continue to be available for questions and run the check.",
    "I'll continue to be available for questions and finishing the refactor.",
    "I'll continue to be available to help and run the check.",
    "I'll continue to be available for questions and I'll finish the refactor.",
    "The requested edit is complete. I will continue to be available to help and I am continuing the refactor.",
    "I'll continue to be available for questions and I'm finishing the refactor.",
    "I'll continue to be available and we will be continuing the migration.",
    "I'll continue to be available and I am refactoring the login flow.",
    "I'll continue to be available to help and I am writing tests.",
)

NONBLOCKING = (
    "Done. Which ticket should I take next?",
    "Done. No continuing work is needed.",
    "The continuing education note is filed.",
    "Continuing the refactor is unnecessary; the requested fix is complete.",
    "Continuing the refactor would be premature.",
    "Continuing the migration is not required.",
    "Continuing this is pointless.",
    "Continuing the refactor is not necessary.",
    "Continuing the refactor is not really necessary.",
    "Continuing the migration is no longer planned; the requested fix is complete.",
    "Continuing the migration is not planned.",
    "Continuing with the next batch is unnecessary.",
    "The migration is starting now.",
    "Starting the migration now would be premature.",
    "I am not continuing the refactor.",
    "I will continue to be available if you want changes. The requested edit is complete.",
    "The requested edit is complete. I will continue to be available if you want changes.",
    "The requested edit is complete. I will continue to be available to help.",
    "The requested edit is complete. I will continue to be available to help when needed.",
    "The requested edit is complete. I'll continue to be available for questions when needed.",
    "I will continue to be available for questions and answers.",
    "I will continue to be available to help with the refactor.",
    "We will be continuing to support the released version. No further work is planned.",
)

MUTANTS = (
    ("bare continuing blocks a completed summary",
     "return bool(_CONTINUATION_RE.search(statement))",
     "return bool(re.search(r'\\bcontinuing\\b', tail, re.I) "
     "or _CONTINUATION_RE.search(tail))",
     HOOK.name),
    ("be counts as a ruling verb",
     'r"|seems?|appears?|looks?|sounds?)\\s+"',
     'r"|seems?|appears?|looks?|sounds?|be)\\s+"',
     HOOK.name),
    ("negation requires immediate necessity",
     'r"(?:\\w+\\s+){0,2}(?:needed|required|necessary|planned)\\b"',
     'r"(?:needed|required|necessary|planned)\\b"',
     HOOK.name),
    ("no longer planned is not ruled out",
     '(?:needed|required|necessary|planned)\\b',
     '(?:needed|required|necessary)\\b',
     HOOK.name),
    ("continuation matched outside the final statement",
     "statement = _strip_availability_offer(_final_statement(tail))",
     "statement = _strip_availability_offer(tail)",
     HOOK.name),
    ("support offer exemption drops the clause-boundary guard",
     'r"(?![^.!?\\n;]*\\b(?:while|when|before|after|until|because|although|though|but|then|so)\\b)"',
     'r""',
     HOOK.name),
    ("support offer exemption accepts any purpose verb",
     'to\\s+(?:help|assist|answer|discuss|chat)\\b"',
     'to\\s+\\w+\\b"',
     HOOK.name),
    ("support offer exemption allows coordinated work",
     "+ _SUPPORT_WORK_TAIL +",
     '+ r"" +',
     HOOK.name),
    ("support offer exemption drops explicit-subject -ing work",
     '''r"(?:(?:(?:i|we)(?:['’]ll|['’]m|['’]re|\\s+will|\\s+am|\\s+are)"''',
     '''r"(?:(?!i|we)(?:(?:i|we)(?:['’]ll|['’]m|['’]re|\\s+will|\\s+am|\\s+are)"''',
     HOOK.name),
    ("support offer exemption drops the when-needed close",
     'r"(?:\\s+when\\s+needed(?=[.!?]?\\s*$))?"',
     'r""',
     HOOK.name),
    ("availability offer exemption removed",
     "statement = _strip_availability_offer(_final_statement(tail))",
     "statement = _final_statement(tail)",
     HOOK.name),
    ("tool result leaves the earlier announcement readable",
     '            if record.get("type") == "user":\n                last = ""\n                continue\n',
     "",
     HOOK.name),
    ("stop_hook_active does not bound continuation re-blocks",
     'if not running and not payload.get("stop_hook_active") and continuation_without_trigger(',
     'if not running and continuation_without_trigger(',
     HOOK.name),
)


def run_transcript(records: list[dict], stop_hook_active: bool = False) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory(prefix="ask7149-continuation-") as d:
        transcript = Path(d) / "transcript.jsonl"
        transcript.write_text("".join(json.dumps(r) + "\n" for r in records))
        return subprocess.run(
            [sys.executable, str(HOOK)],
            input=json.dumps({"hook_event_name": "Stop",
                              "transcript_path": str(transcript),
                              "stop_hook_active": stop_hook_active}),
            capture_output=True, text=True, timeout=20)


def run_hook(text: str) -> subprocess.CompletedProcess:
    record = {
        "type": "assistant",
        "message": {
            "role": "assistant",
            "content": [{"type": "text", "text": text}],
        },
    }
    return run_transcript([record])


def check_blocking() -> None:
    for text in BLOCKING:
        p = run_hook(text)
        assert p.returncode == 2, (text, p.returncode, p.stderr)
        assert "CONTINUATION GATE" in p.stderr, (text, p.stderr)


def check_nonblocking() -> None:
    for text in NONBLOCKING:
        p = run_hook(text)
        assert p.returncode == 0, (text, p.returncode, p.stderr)


def check_tool_call_and_loop_guard() -> None:
    announcement = {
        "type": "assistant",
        "message": {"role": "assistant", "content": [
            {"type": "text", "text": "Next I'll run the check."},
            {"type": "tool_use", "id": "toolu_check", "name": "Bash",
             "input": {"command": "true"}},
        ]},
    }
    tool_result = {
        "type": "user",
        "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "toolu_check", "content": "ok"},
        ]},
    }
    p = run_transcript([announcement, tool_result])
    assert p.returncode == 0, (p.returncode, p.stderr)

    p = run_transcript([announcement], stop_hook_active=True)
    assert p.returncode == 0, (p.returncode, p.stderr)


def stage_copy(tmp: Path) -> tuple[Path, Path]:
    scripts = tmp / "q-system" / ".q-system" / "scripts"
    hooks = tmp / "plugins" / "kipi-core" / "hooks"
    scripts.mkdir(parents=True)
    hooks.mkdir(parents=True)
    test_copy = scripts / Path(__file__).name
    hook_copy = hooks / HOOK.name
    shutil.copy(HERE / Path(__file__).name, test_copy)
    shutil.copy(HOOK, hook_copy)
    return test_copy, hook_copy


def run_mutant(name: str, old: str, new: str, filename: str) -> str:
    tmp = Path(tempfile.mkdtemp(prefix="ask7149-continuation-mutant-"))
    try:
        test_copy, hook_copy = stage_copy(tmp)
        target = hook_copy if filename == HOOK.name else test_copy
        src = target.read_text()
        if old not in src:
            return "target missing"
        target.write_text(src.replace(old, new, 1))
        env = dict(os.environ, **{CHILD_ENV: "1"})
        r = subprocess.run([sys.executable, str(test_copy)],
                           capture_output=True, text=True, timeout=90, env=env)
        if len(re.findall(r"^(?:PASS|FAIL) check_", r.stdout, re.M)) < 2:
            return "did not run"
        return "survived" if r.returncode == 0 else "killed"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_mutant_harness_executes() -> None:
    old = "statement = _strip_availability_offer(_final_statement(tail))"
    outcome = run_mutant("no-op control", old, old, HOOK.name)
    assert outcome == "survived", f"no-op control was {outcome}, not executed"


def run_mutants() -> list[str]:
    failed = []
    for name, old, new, filename in MUTANTS:
        outcome = run_mutant(name, old, new, filename)
        if outcome == "killed":
            print(f"PASS mutant killed: {name}")
        elif outcome == "survived":
            failed.append(name)
            print(f"FAIL mutant survived: {name}")
        elif outcome == "target missing":
            failed.append(name)
            print(f"FAIL mutant target present: {name}")
        else:
            failed.append(name)
            print(f"FAIL mutant did not run: {name}")
    return failed


if __name__ == "__main__":
    checks = [check_blocking, check_nonblocking, check_tool_call_and_loop_guard]
    if not os.environ.get(CHILD_ENV):
        checks.append(check_mutant_harness_executes)
    bad = []
    for fn in checks:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except Exception as exc:  # noqa: BLE001
            bad.append(fn.__name__)
            print(f"FAIL {fn.__name__}: {type(exc).__name__}: {exc}")
    if "--mutants" in sys.argv:
        bad += run_mutants()
    print(f"{len(bad)} failed")
    sys.exit(1 if bad else 0)
