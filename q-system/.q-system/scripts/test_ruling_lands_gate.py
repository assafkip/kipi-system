#!/usr/bin/env python3
"""Test for the ruling_lands_gate.py Stop hook (ASK-6627).

The founder's 2026-12-15 message about memory notes is the first RULINGS case.
RED CASE for this hook (replayed on that day's transcripts): 10 founder prompts
set a standing rule; in 8 of those turns no script, test or config was written.
The Stop hook script refuses that turn end unless the turn wrote a code-read
file or named an existing enforcer script by path.

Transcripts are synthetic JSONL in temp dirs; the log goes to a temp file. The
marker cases are the founder's own sentences from 2026-12-15 (hits) and ordinary
prompts from the same days (misses).
Mutation: each mutant breaks one clause in a COPY and the suite must go red.
Run: python3 test_ruling_lands_gate.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
GATE = "ruling_lands_gate.py"
FAILS: list[str] = []

RULINGS = [
    "Memory notes are useless. They should be enforced in code.",
    "Did you set up a way that from now on rules must be enforced in code because that was supposed to be the standard",
    "And this can't be only enforced in prose. Must be code",
    "Okay. Uh, just make sure that this is how we're working in the future. Sequential when we have to.",
    "Yes, I want to move the fleet to the Ultra plan. and take it off the API um, until I say so.",
    "Yeah do it but you need to remember that nothing needs to be waiting on me to do anything.",
    "We should not wait for tomorrow for anything",
    "From now on the podcast goes out on Tuesdays.",
    "Agents never need to ask me before a merge.",
    "You are never allowed to push without review.",
    "I want to make sure that we're only doing a full rewrite if the post itself is not doing what we need.",
    "have her review be enforced in some way that PRs are not just getting done with no reason.",
]
NOT_RULINGS = [
    "did you stop?",
    "Change the stop % to 95",
    "how long will this take?",
    "I never said that, check the log",
    "Never mind, go ahead",
    "Is there still a way an agent could bypass this and run more PRs?",
    "approved",
    'He told the client "you should always enforce this in code" last week',
    "> From now on everything is enforced in code\nwhat does this quote mean?",
    "This session is being continued from a previous conversation. From now on rules must be enforced in code.",
    "<task-notification>from now on enforce in code</task-notification>",
    # The real paste producer closes with the id it opened with (51 of 54 pastes
    # measured in the PR #1228 review); a bare-close fixture hid that.
    'run this brief\n<pasted_content id="196c">\nNever reopen a finding that was fixed.\n</pasted_content id="196c">\nok',
    "The change list is written there. You never gave me the change list. How would I approve it?",
    "They never told me about it",
    "You never asked me first.",
]


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def prompt(text, ep="cli"):
    return {"type": "user", "entrypoint": ep, "cwd": "/nowhere",
            "message": {"role": "user", "content": text}}


def tool(name, inp, tid, err=False):
    return [{"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": tid, "name": name, "input": inp}]}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": tid, "is_error": err, "content": "x"}]}}]


def say(text):
    return [{"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}]


def run(d: Path, records: list, tmp: Path) -> tuple:
    tp = tmp / f"t{len(list(tmp.iterdir()))}.jsonl"
    tp.write_text("\n".join(json.dumps(r) for r in records) + "\n")
    r = subprocess.run([sys.executable, str(d / GATE), "--stop-hook"],
                       input=json.dumps({"transcript_path": str(tp), "cwd": str(tmp)}),
                       capture_output=True, text=True, check=False,
                       env=dict(os.environ, KIPI_RULING_GATE_LOG=str(tmp / "log.jsonl"), HOME=str(tmp)))
    return r.returncode, r.stderr


def cases(d: Path) -> list[str]:
    bad: list[str] = []
    tmp = Path(tempfile.mkdtemp(prefix="rlg-"))
    work = tmp / "work"
    work.mkdir()
    gate = tmp / "gate.py"
    gate.write_text("# enforces it\n")
    R = "Memory notes are useless. They should be enforced in code."

    def expect(name, want, records):
        rc, err = run(d, records, work)
        if rc != want:
            bad.append(f"{name}: rc {rc} != {want} {err[-200:]}")
        if want == 2 and "ruling-lands-gate" not in err:
            bad.append(f"{name}: refusal names the gate")

    for t in RULINGS:
        expect(f"ruling blocks bare: {t[:30]}", 2, [prompt(t)] + say("ok"))
    for t in NOT_RULINGS:
        expect(f"not a ruling: {t[:30]}", 0, [prompt(t)] + say("ok"))
    expect("sdk-cli prompt is not the founder", 0, [prompt(R, ep="sdk-cli")] + say("ok"))
    expect("desktop prompt is the founder", 2, [prompt(R, ep="claude-desktop")] + say("ok"))
    expect("Write of a JSON config lands", 0, [prompt(R)] + tool("Write", {"file_path": "/r/config/rules.json"}, "a"))
    expect("Edit of a gate lands", 0, [prompt(R)] + tool("Edit", {"file_path": "/r/scripts/gate.py"}, "a"))
    expect("rule file lands", 0, [prompt(R)] + tool("Write", {"file_path": "/r/.claude/rules/x.md"}, "a"))
    expect("memory note does not land", 2, [prompt(R)] + tool(
        "Write", {"file_path": "/h/.claude/projects/p/memory/feedback_x.md"}, "a"))
    expect("agent-memory JSON does not land", 2, [prompt(R)] + tool(
        "Write", {"file_path": "/h/.claude/agent-memory/sana/x.json"}, "a"))
    expect("scratchpad JSON does not land", 2, [prompt(R)] + tool(
        "Write", {"file_path": "/private/tmp/claude-1000/s/1/scratchpad/x.json"}, "a"))
    expect("plain markdown does not land", 2, [prompt(R)] + tool("Write", {"file_path": "/r/notes.md"}, "a"))
    expect("a refused Write does not land", 2, [prompt(R)] + tool(
        "Write", {"file_path": "/r/scripts/gate.py"}, "a", err=True))
    expect("bash redirect to JSON lands", 0, [prompt(R)] + tool(
        "Bash", {"command": "echo '{}' >> /r/config/rules.json"}, "a"))
    expect("bash launchctl setenv lands", 0, [prompt(R)] + tool(
        "Bash", {"command": "launchctl setenv KIPI_X 0"}, "a"))
    expect("bash read-only does not land", 2, [prompt(R)] + tool("Bash", {"command": "cat /r/x.json"}, "a"))
    expect("a write before the prompt does not count", 2,
           tool("Write", {"file_path": "/r/scripts/gate.py"}, "z") + [prompt(R)] + say("ok"))
    expect("named existing enforcer passes", 0, [prompt(R)] + say(f"Already enforced by {gate}."))
    expect("named missing enforcer blocks", 2, [prompt(R)] + say(f"Already enforced by {tmp}/nope.py."))
    expect("existing path without enforce words blocks", 2, [prompt(R)] + say(f"See {gate}."))
    feedback = {"type": "user", "message": {"content": "Stop hook feedback: ruling-lands-gate: BLOCKED."}}
    expect("second stop after one block passes (no loop)", 0, [prompt(R)] + say("ok") + [feedback] + say("ok"))
    return bad


MUTANTS = [
    ("sdk-cli judged", "    if ep is not None and ep not in FOUNDER_ENTRYPOINTS:\n        return 0, \"\"\n", ""),
    ("quotes not stripped", "    return _QUOTE.sub(\" \", t)", "    return t"),
    ("blockquotes not stripped", "if not l.lstrip().startswith(\">\")", "if True"),
    ("automated prompts judged", "    if _AUTOMATED.search(text):\n        return []\n", ""),
    ("memory notes land", "    if _NOT_LANDING.search(p):\n        return False\n", ""),
    ("any suffix lands", "    return p.endswith(CODE_SUFFIXES) or bool(_RULE_FILE.search(p))", "    return True"),
    ("rule files do not land", " or bool(_RULE_FILE.search(p))", ""),
    ("failed writes land", "        if tid in failed:\n            continue\n", ""),
    ("bash writes ignored", "        elif name == \"Bash\":", "        elif False:"),
    ("setenv not a writer", r"|\blaunchctl\s+setenv\b", ""),
    ("enforcer need not exist", "                if c.is_file() and c.suffix in ENFORCER_SUFFIXES:",
     "                if c.suffix in ENFORCER_SUFFIXES:"),
    ("enforcer line needs no enforce word", "        if not _ENF_LINE.search(_PATH_TOKEN.sub(\" \", line)):\n            continue\n", ""),
    ("path words count as enforce words", "_ENF_LINE.search(_PATH_TOKEN.sub(\" \", line))", "_ENF_LINE.search(line)"),
    ("block cap removed", "    if _blocks_this_turn(turn) >= MAX_BLOCKS_PER_TURN:", "    if False:"),
    ("never-mind not excluded", r"(?!mind\b|", r"(?!"),
    ("attributed paste close not stripped", r"</\1\b[^>]*>", r"</\1>"),
    ("past tense after never judged",
     r"(?!(?!\w*eed\b|allowed\b|required\b|permitted\b|supposed\b)\w+ed\b|gave\b|", r"(?!gave\b|"),
    ("-eed carve-out dropped", r"(?!(?!\w*eed\b|", r"(?!(?!"),
    ("modal carve-out dropped", r"|allowed\b|required\b|permitted\b|supposed\b)\w+ed", r")\w+ed"),
    ("from-now-on marker dropped", r"\bfrom now on\b|", ""),
    ("until-I-say-so dropped", r"|until I say (?:so|otherwise)", ""),
    ("turn start ignored", "            start, prompt = i + 1, rec", "            prompt = rec"),
]


def copy_dir() -> Path:
    d = Path(tempfile.mkdtemp(prefix="rlg-code-"))
    shutil.copy(HERE / GATE, d / GATE)
    return d


if __name__ == "__main__":
    wrong = cases(copy_dir())
    check("real gate: every case behaves", not wrong, wrong)
    for name, old, new in MUTANTS:
        d = copy_dir()
        src = (d / GATE).read_text()
        if old not in src:  # a no-op mutant proves nothing
            check(f"mutant target present: {name}", False)
            continue
        (d / GATE).write_text(src.replace(old, new, 1))
        check(f"mutant killed: {name}", bool(cases(d)))
    print(f"{len(FAILS)} failed")
    sys.exit(1 if FAILS else 0)
