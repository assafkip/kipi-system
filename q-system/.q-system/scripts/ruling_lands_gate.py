#!/usr/bin/env python3
"""ruling_lands_gate: a founder ruling given in chat lands in a code-read file the same turn.

Founder, 2026-12-15: "Memory notes are useless. They should be enforced in code."
and "Did you set up a way that from now on rules must be enforced in code because
that was supposed to be the standard". iteration-speed.md rule 3 already said every
ruling goes into a file the code reads in the same turn; nothing checked it, and
rulings went into memory notes, which no code reads.

Stop hook. When the founder's prompt for this turn carries a ruling marker, the
turn may end only if it also did one of these:
  - wrote a code-read file (Write/Edit, or a Bash redirect/tee, or a known writer
    such as focus_add.py or apply-claude-changes.sh): a .py/.sh/.js/.ts, a JSON,
    JSONL, YAML or TOML file the code loads, or a rule file (.claude/rules/*.md,
    CLAUDE.md, ~/.claude/agents/*.md), whose own gate (rule_gate.py) demands an
    enforcer. Memory notes, scratchpad and temp files do not count.
  - named the existing enforcer in its final message: "enforced by", "enforcer",
    "held by" or "gate" on the same line as a path to a code file that exists.

What it judges: only a prompt the founder typed (entrypoint cli or
claude-desktop). Automated prompts (sdk-cli workers, task notifications,
compaction summaries, PR-review briefs) are skipped: on 2026-12-15 780 of 1,075
prompts were sdk-cli, and every holdout false positive came from a compaction
summary. Quoted text, code, blockquotes and system reminders are stripped first,
so a pasted rule is not his ruling.

Calibrated 2026-12-15: 10 of 86 distinct founder prompts that day carried a
marker, all ten rulings by hand label; 0 hits in 237 distinct prompts on the three
days before (holdout). The PR #1228 review replayed 10 days and found two false
hits (a paste closed as `</pasted_content id=...>`, and "You never gave me X");
both are fixed, and the replay of 2026-12-08..15 then gives 11 hits, all rulings
by hand label. Recall is not complete: "no tickets for chief should run"
carries no marker and passes unjudged.

Blocks at most MAX_BLOCKS_PER_TURN times per turn, then lets the turn end and logs
it, so a turn can never loop. Log: ~/.local/state/kipi/ruling-lands-gate.jsonl
(KIPI_RULING_GATE_LOG overrides).
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

RULE_ID = "RULE-2026-12-15-RULING-LANDS"
TAG = "ruling-lands-gate"
MAX_BLOCKS_PER_TURN = 1
FOUNDER_ENTRYPOINTS = {"cli", "claude-desktop"}

_I = re.I
MARKERS = (
    ("from now on", re.compile(r"\bfrom now on\b|\bgoing forward\b|\bfrom here on\b|\bmoving forward\b", _I)),
    ("standing rule", re.compile(
        r"\b(?:make|set|add|turn)\s+(?:this|that|it)\s+(?:in)?to\s+(?:a\s+|the\s+)?(?:standing\s+)?(?:rule|standard|policy)\b"
        r"|\b(?:make|set)\s+(?:this|that|it)\s+(?:a\s+|the\s+)?(?:standing\s+)?(?:rule|standard|policy)\b"
        r"|\bthat(?:'s| is) the (?:rule|ruling|standard)\b|\bthe (?:rule|ruling) (?:is|from now)\b"
        r"|\b(?:should|must|needs? to) be (?:the )?(?:a )?(?:standing )?(?:rule|standard)\b", _I)),
    ("enforced", re.compile(
        r"\b(?:should|must|needs? to|has to|have to)\s+be\s+enforced\b|\benforced? (?:it )?in code\b"
        r"|\bi want\b[^.?!\n]{0,80}\benforc", _I)),
    ("in the future", re.compile(
        r"\b(?:in the future|for the future|until I say (?:so|otherwise))\b|\bthis is how we(?:'re| are)? (?:work|do)", _I)),
    ("code not prose", re.compile(
        r"\benforc\w*\b[^.?!\n]{0,30}\b(?:in|by) (?:code|prose|some way)\b|\bmust be (?:in )?code\b"
        r"|\benforced in some way\b", _I)),
    ("remember standing", re.compile(
        r"\b(?:you need to remember|remember that|keep in mind that)\b[^.?!\n]{0,40}"
        r"\b(?:nothing|everything|always|never|every|no one|nobody)\b"
        r"|\bmake sure (?:that )?(?:we|you|it|this|they)(?:'re| are)? (?:only|always|never)\b", _I)),
    ("always/never", re.compile(
        r"(?:^|[.!?\n]\s*)(?:(?:you|agents?|sana|cole|we|claude|the\s+\w+)\s+(?:should\s+|must\s+|are\s+|is\s+)?)?"
        r"(?:always|never|(?:should|must)\s+(?:not|never))\s+"
        r"(?!mind\b|again\b|seen\b|before\b|heard\b|been\b|had\b|did\b|was\b|were\b)"
        # A past-tense verb after it is a complaint, not a rule: "You never gave me
        # the change list" blocked a turn on 2026-12-14 (PR #1228 review). The carve-out
        # keeps "never need/proceed/exceed" and "never allowed/required/permitted/supposed
        # to" judged: those are rules, not complaints (round 2 of the same review).
        r"(?!(?!\w*eed\b|allowed\b|required\b|permitted\b|supposed\b)\w+ed\b|gave\b|got\b|told\b|said\b|sent\b|made\b|wrote\b|ran\b|saw\b|knew\b|"
        r"came\b|went\b|took\b|found\b|thought\b|meant\b|left\b|kept\b|built\b|heard\b|let\b)[a-z]", _I)),
)

_REM = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
_TAGS = re.compile(r"<(task-notification|command-[a-z-]+|local-command-[a-z-]+|bash-[a-z-]+|pasted_content)\b[^>]*>.*?</\1\b[^>]*>", re.S)
_PASTE = re.compile(r"<pasted_content\b[^>]*/?>", re.S)
_FENCE = re.compile(r"```.*?```", re.S)
_QUOTE = re.compile(r"\"[^\"\n]{12,}\"|“[^”\n]{12,}”")
# Prompts that are machine-written even under an interactive entrypoint.
_AUTOMATED = re.compile(r"^\s*(?:You are reviewing pull request|This session is being continued|"
                        r"<task-notification>|Caveat:|\[Request interrupted)", _I)


def clean(text: str) -> str:
    t = _REM.sub(" ", text)
    t = _TAGS.sub(" ", t)
    t = _PASTE.sub(" ", t)
    t = _FENCE.sub(" ", t)
    t = "\n".join(l for l in t.splitlines() if not l.lstrip().startswith(">"))
    return _QUOTE.sub(" ", t)


def scan(text: str) -> list:
    """[(marker kind, snippet)] for a founder prompt; [] when it sets no ruling."""
    if _AUTOMATED.search(text):
        return []
    c = clean(text)
    out = []
    for kind, rx in MARKERS:
        m = rx.search(c)
        if m:
            out.append((kind, " ".join(c[max(0, m.start() - 40):m.end() + 40].split())))
    return out


# ------------------------------------------------------------ the transcript
def load_records(path) -> list:
    p = Path(path) if path else None
    if not p or not p.is_file():
        return []
    out = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def _content(rec: dict):
    return (rec.get("message") or {}).get("content")


def _text(rec: dict) -> str:
    c = _content(rec)
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _is_human_prompt(rec: dict) -> bool:
    if rec.get("type") != "user" or rec.get("isMeta") or rec.get("isCompactSummary"):
        return False
    c = _content(rec)
    if isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
        return False
    t = _text(rec)
    return bool(t) and not t.startswith("Stop hook feedback")


def split_turn(records: list) -> tuple:
    """(the prompt record, the records after it)."""
    start, prompt = 0, None
    for i, rec in enumerate(records):
        if _is_human_prompt(rec):
            start, prompt = i + 1, rec
    return prompt, records[start:]


CODE_SUFFIXES = (".py", ".sh", ".js", ".mjs", ".ts", ".json", ".jsonl", ".yaml", ".yml", ".toml")
ENFORCER_SUFFIXES = (".py", ".sh", ".js", ".mjs", ".ts")
_NOT_LANDING = re.compile(r"/\.claude/projects/[^/]+/memory/|/\.claude/agent-memory/|/scratchpad/|"
                          r"^/tmp/|^/private/tmp/|^/var/folders/")
_RULE_FILE = re.compile(r"(?:^|/)\.claude/rules/[^/]+\.md$|(?:^|/)CLAUDE\.md$|(?:^|/)\.claude/agents/[^/]+\.md$")
_BASH_TARGET = re.compile(r"(?:>>?|\btee(?:\s+-a)?)\s*['\"]?([^\s'\";|&<>]+)")
# Writers whose target is code-read but has no file suffix to see. Calibrated on
# 2026-12-15: "until I say so" landed as `launchctl setenv KIPI_FLEET_API_KEYS 0`,
# and "nothing waits on me" as a branch-protection `gh api -X PUT`.
_BASH_WRITERS = re.compile(r"\bfocus_add\.py\b|\bapply-claude-changes\.sh\b|\blaunchctl\s+setenv\b"
                           r"|\bgh\s+api\b[^|;&]*?(?:-X|--method)\s*(?:PUT|PATCH|POST)\b"
                           r"|\bsed\s+-i\b[^|;&]*?\S+\.(?:json|py|sh|ya?ml|toml)\b")


def code_read_path(path: str) -> bool:
    p = path.replace("\\", "/")
    if _NOT_LANDING.search(p):
        return False
    return p.endswith(CODE_SUFFIXES) or bool(_RULE_FILE.search(p))


def landed_writes(turn: list) -> list:
    """Code-read files this turn wrote, from tool calls whose result was not an error."""
    calls: dict = {}
    failed: set = set()
    for rec in turn:
        c = _content(rec)
        if not isinstance(c, list):
            continue
        for b in c:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                calls[b.get("id")] = (b.get("name"), b.get("input") or {})
            elif b.get("type") == "tool_result" and b.get("is_error"):
                failed.add(b.get("tool_use_id"))
    out = []
    for tid, (name, inp) in calls.items():
        if tid in failed:
            continue
        if name in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
            fp = str(inp.get("file_path") or inp.get("notebook_path") or "")
            if fp and code_read_path(fp):
                out.append(fp)
        elif name == "Bash":
            cmd = str(inp.get("command") or "")
            if _BASH_WRITERS.search(cmd):
                out.append(_BASH_WRITERS.search(cmd).group(0))
                continue
            for m in _BASH_TARGET.finditer(cmd):
                if code_read_path(m.group(1)) and not m.group(1).startswith("&"):
                    out.append(m.group(1))
                    break
    return out


def final_assistant_text(turn: list) -> str:
    out: list = []
    for rec in turn:
        if rec.get("type") == "user":
            out = []
            continue
        if rec.get("type") == "assistant":
            t = _text(rec)
            if t:
                out.append(t)
    return "\n".join(out).strip()


_ENF_LINE = re.compile(r"\benforc\w*|\bheld[_ ]by\b|\bgate\b|\bhook\b", _I)
_PATH_TOKEN = re.compile(r"[~\w./-]+\.(?:py|sh|js|mjs|ts)\b")


def named_enforcer(text: str, cwd: str) -> str | None:
    """A code path that exists, on a line that says it enforces. A made-up path
    does not pass: the file has to be there."""
    for line in text.splitlines():
        # The words are judged with the paths taken out: "see gate.py" names a
        # file called gate, it does not say the file enforces anything.
        if not _ENF_LINE.search(_PATH_TOKEN.sub(" ", line)):
            continue
        for tok in _PATH_TOKEN.findall(line):
            cands = [Path(os.path.expanduser(tok))]
            if not tok.startswith(("/", "~")) and cwd:
                cands.append(Path(cwd) / tok)
            for c in cands:
                if c.is_file() and c.suffix in ENFORCER_SUFFIXES:
                    return str(c)
    return None


def _blocks_this_turn(turn: list) -> int:
    n = 0
    for rec in turn:
        if rec.get("type") == "user" and TAG in _text(rec) and _text(rec).startswith("Stop hook feedback"):
            n += 1
    return n


def _log(row: dict) -> None:
    p = Path(os.environ.get("KIPI_RULING_GATE_LOG")
             or Path.home() / ".local/state/kipi/ruling-lands-gate.jsonl")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    except OSError:
        pass


HOWTO = (
    "The founder set a standing rule this turn. Land it in a file the code reads before you stop:\n"
    "  - a config/JSON the code loads, a test, a gate or hook, or a rule file with its Rule-ID and\n"
    "    Enforced-by line (rule_gate.py checks the enforcer); or\n"
    "  - if code already enforces it, say so with the path: \"Enforced by <path/to/gate.py>\".\n"
    "A memory note is not a landing: no code reads it. ({rule})\n")


def stop_hook(payload: dict) -> tuple:
    """(exit code, stderr text). 2 blocks the turn end; 0 lets it end."""
    prompt, turn = split_turn(load_records(payload.get("transcript_path")))
    if prompt is None:
        return 0, ""
    ep = prompt.get("entrypoint")
    if ep is not None and ep not in FOUNDER_ENTRYPOINTS:
        return 0, ""
    hits = scan(_text(prompt))
    if not hits:
        return 0, ""
    wrote = landed_writes(turn)
    if wrote:
        _log({"ts": time.time(), "verdict": "landed", "hits": hits, "wrote": wrote[:5]})
        return 0, ""
    enf = named_enforcer(final_assistant_text(turn) or (payload.get("last_assistant_message") or ""),
                         str(payload.get("cwd") or prompt.get("cwd") or ""))
    if enf:
        _log({"ts": time.time(), "verdict": "named-enforcer", "hits": hits, "enforcer": enf})
        return 0, ""
    if _blocks_this_turn(turn) >= MAX_BLOCKS_PER_TURN:
        _log({"ts": time.time(), "verdict": "pass-cap", "hits": hits})
        return 0, ""
    _log({"ts": time.time(), "verdict": "block", "hits": hits})
    why = "\n".join(f"  - {k}: {s!r}" for k, s in hits)
    return 2, f"{TAG}: BLOCKED. Ruling markers in the founder's message:\n{why}\n{HOWTO.format(rule=RULE_ID)}"


def main(argv) -> int:
    if "--stop-hook" in argv:
        try:
            payload = json.load(sys.stdin)
        except ValueError:
            return 0
        try:
            rc, err = stop_hook(payload if isinstance(payload, dict) else {})
        except Exception as exc:  # a crashed gate must not wedge every turn; the log shows it
            _log({"ts": time.time(), "error": repr(exc)})
            sys.stderr.write(f"{TAG}: internal error, turn not judged: {exc!r}\n")
            return 0
        if err:
            sys.stderr.write(err)
        return rc
    if len(argv) >= 2 and argv[1] == "check-text":
        hits = scan(sys.stdin.read())
        for k, s in hits:
            print(f"{k}: {s}")
        return 2 if hits else 0
    sys.stderr.write("usage: ruling_lands_gate.py --stop-hook < payload | check-text < prompt\n")
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv))
