#!/usr/bin/env python3
"""ASK-7149 rework: the continuation gate blocks announced work, not prose.

PR #1561 review finding: a negated or descriptive "continuing" in a valid
completed-work summary returned 2. These cases hold both sides of the narrowed
match: announced continuations still block, completed summaries do not.

Run: python3 test_ask_7149_continuation_gate.py [--mutants]
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOOK = HERE.parents[2] / "plugins" / "kipi-core" / "hooks" / "background-job-stop-gate.py"
FILES = (HOOK.name, Path(__file__).name)

BLOCKING = (
    "The edit is done. Next I'll run the check.",
    "Continuing with the next batch.",
    "Continuing work on the next batch.",
    "I'm continuing the refactor.",
    "I'll be continuing with the next batch.",
    "Starting the migration now.",
)

NONBLOCKING = (
    "Done. Which ticket should I take next?",
    "Done. No continuing work is needed.",
    "The continuing education note is filed.",
    "The migration is starting now.",
    "Starting the migration now would be premature.",
    "I am not continuing the refactor.",
)

MUTANTS = (
    ("bare continuing blocks a completed summary",
     "return bool(_CONTINUATION_RE.search(tail))",
     "return bool(re.search(r'\\bcontinuing\\b', tail, re.I) "
     "or _CONTINUATION_RE.search(tail))",
     HOOK.name),
)


def run_hook(text: str) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory(prefix="ask7149-continuation-") as d:
        transcript = Path(d) / "transcript.jsonl"
        transcript.write_text(json.dumps({
            "type": "assistant",
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
        }) + "\n")
        return subprocess.run(
            [sys.executable, str(HOOK)],
            input=json.dumps({"hook_event_name": "Stop", "transcript_path": str(transcript)}),
            capture_output=True, text=True, timeout=20)


def check_blocking() -> None:
    for text in BLOCKING:
        p = run_hook(text)
        assert p.returncode == 2, (text, p.returncode, p.stderr)
        assert "CONTINUATION GATE" in p.stderr, (text, p.stderr)


def check_nonblocking() -> None:
    for text in NONBLOCKING:
        p = run_hook(text)
        assert p.returncode == 0, (text, p.returncode, p.stderr)


def run_mutants() -> list[str]:
    failed = []
    for name, old, new, filename in MUTANTS:
        tmp = Path(tempfile.mkdtemp(prefix="ask7149-continuation-mutant-"))
        try:
            for f in FILES:
                src = HOOK if f == HOOK.name else HERE / f
                shutil.copy(src, tmp / f)
            target = tmp / filename
            src = target.read_text()
            if old not in src:
                failed.append(name)
                print(f"FAIL mutant target present: {name}")
                continue
            target.write_text(src.replace(old, new, 1))
            r = subprocess.run([sys.executable, str(tmp / FILES[1])],
                               capture_output=True, text=True, timeout=90)
            if r.returncode == 0:
                failed.append(name)
                print(f"FAIL mutant survived: {name}")
            else:
                print(f"PASS mutant killed: {name}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return failed


if __name__ == "__main__":
    bad = []
    for fn in (check_blocking, check_nonblocking):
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