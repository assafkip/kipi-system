#!/usr/bin/env python3
"""Refuse a turn or a ticket that routes an agent's action to the founder (ASK-6247).

Rule-ID: RULE-2026-12-15-SANA-IS-THE-PERSON
Founder, 2026-12-15, verbatim: "nothing needs to be waiting on me to do anything.
Everything is Sana. And also, if things are stuck or not merged or whatever,
because of whatever reason, it needs to be figured out and not open useless
tickets or reach out to me so I can tell Sana." Then: "Memory notes are useless.
They should be enforced in code." Earlier, 2026-09-23: "nothing needs a person -
Sana is the person."

WHY A HOOK NOW. permission-ask-counter.py (2026-09-01) measured this shape and
stayed advisory because a CLAUDE.md note said "hooks are the wrong layer for
this". The 2026-12-15 ruling supersedes that note for this behaviour. Measured
the same day, in one session, every one of these reached him: "Run this:
`! set-usage-stop 95`", a sudo step per extra review round, "I'd wait for your
yes before flipping it", "Want it started now?", "your call", "My call: X. ...
say so", and option menus ending in a question. The fixtures in
tests/test_founder_route_gate.py are those phrasings.

ONE DETECTOR, TWO DOORS.
  * Stop hook (`--stop-hook`, payload on stdin): reads the FINAL assistant
    message of the turn from the transcript and exits 2 with the reason and the
    rewrite instruction when it routes an action to him.
  * exec_ticket_gate.py: ensure() and the save_issue hook call ticket_problems()
    so a ticket whose action is "founder to run" / "waiting on Assaf" is refused.
scan() is the only phrase judge; a second copy would drift (see exec_ticket_gate
docstring, "Three copies of a regex drift").

THE ONE EXEMPTION. A step that a system refusal reserves for him (the
destructive-op-deny approval hash, rule-gate's founder-only approvals, the
usage-stop line, an apply-claude-changes REFUSED line). It is read from TOOL
RESULTS of the same turn, never from text the model writes: a hook deny arrives
as an is_error tool_result that starts "PreToolUse:<Tool> hook error:", which a
Bash `echo` cannot produce (a failing Bash result starts "Exit code N"). And the
final message must CARRY that refusal (its hash, or its opening words verbatim),
so the founder reads the system's words, not a paraphrase.

HONEST BOUNDARY. It reads words. A message that routes work to him in words none
of the patterns know passes. Quoted spans ("...", `code`, > blockquotes, fenced
blocks) are mentions, not asks, and are not judged, so a report that quotes a
phrasing passes; an ask hidden inside quotation marks passes too. A code span
that starts with sudo is judged a handed command even when it describes code
(1 of 372 real final messages, measured 2026-12-15). Whether an
action is "one an agent can take" is not judged beyond the refusal exemption.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

RULE_ID = "RULE-2026-12-15-SANA-IS-THE-PERSON"
TAG = "founder-route-gate"
HERE = Path(__file__).resolve().parent
LOG = HERE.parent.parent / "output" / "founder-route-gate.jsonl"
# The Stop hook blocks at most this many times in one turn, then lets the turn
# end and logs it. Unbounded re-blocking on a rewrite that still matches would
# burn the session; zero re-blocks (stop_hook_active -> pass, the other Stop
# gates' choice) lets the rewrite repeat the ask verbatim and stop anyway.
MAX_BLOCKS_PER_TURN = 2

# --------------------------------------------------------------- the patterns
# (kind, regex). Applied to the message with mentions stripped (see _judged_text).
_I = re.I | re.M
PATTERNS = (
    ("command for him", re.compile(
        r"\b(?:you(?:'ll| will)?\s+(?:need\s+to\s+|have\s+to\s+|can\s+|should\s+|must\s+)?|please\s+)run\b"
        r"|(?:^|[.:!?]\s+|^\s*[-*]\s*)run\s+(?:this|these|the\s+following|it\s+yourself)\b"
        r"|\bin\s+your\s+(?:own\s+)?(?:shell|terminal)\b|\bpaste\s+(?:this|it|the\s+following)\b"
        r"|\bfrom\s+your\s+(?:shell|terminal|machine)\b", _I)),
    ("request for his yes", re.compile(
        r"\b(?:your|his|the\s+founder'?s|assaf'?s)\s+(?:yes|ok|okay|go(?:-ahead)?|approval|sign[- ]?off"
        r"|green\s+light|nod|confirmation|answer|decision)\b"
        # Imperative only ("..., say so."): PR #1205 review found "You say yes, then
        # it moves them" describing a product flow, not asking him.
        r"|(?:^|[,;:.!?]\s*|\b(?:just|then|and|please)\s+)(?:say|give(?:\s+me)?)\s+(?:go|yes|so|the\s+word)\b"
        r"|\bif\s+you\s+(?:approve|agree|prefer|say\s+so|want\s+(?:it|me|this|that))\b"
        r"|\b(?:let\s+me\s+know|tell\s+me)\s+(?:if|when|whether|which|what)\b"
        r"|\bapprove\s+(?:this|it|the)\b|\b(?:ok|okay)\s+to\s+(?:proceed|go|merge|ship|apply|flip|start)\b", _I)),
    ("your call", re.compile(
        r"\b(?:your\s+call|up\s+to\s+you|you\s+decide|your\s+pick|your\s+choice|dealer'?s\s+choice)\b", _I)),
    ("offer as a question", re.compile(
        r"\b(?:want\s+me\s+to|should\s+i|shall\s+i|do\s+you\s+want|would\s+you\s+like|would\s+you\s+rather)\b"
        r"|\bwant\s+(?:it|this|that|them|one)\b[^.?!\n]{0,40}\?"
        r"|\b(?:proceed|go\s+ahead|ship\s+it|merge\s+it)\s*\?", _I)),
    ("waiting on him", re.compile(
        r"\b(?:wait(?:ing|s)?|hold(?:ing)?|parked|blocked|pending|stuck)\s+(?:on|for|until)\s+"
        r"(?:you\b|your\b|assaf\b|the\s+founder\b|him\b|his\b)"
        r"|\bonce\s+you\b|\bwhen\s+you(?:'re|\s+are)?\s+ready\b|\bover\s+to\s+you\b"
        r"|\bneeds?\s+(?:you|assaf|the\s+founder)\s+to\b|\b(?:i'?d|i\s+would|i'?ll|i\s+will)\s+wait\s+for\s+you", _I)),
    # ASK-7149: two shapes the patterns above let through, from memory notes
    # merging-prs-is-sanas-job ("Can you click Merge on PR #42?", 2026-09-30) and
    # nothing-needs-a-person-sana-is-the-person (tickets labelled "needs a person", 2026-09-23).
    ("his hands on it", re.compile(
        r"\b(?:can|could|would)\s+you\s+(?:please\s+)?(?:click\s+)?merge\b"
        r"|\bclick\s+(?:the\s+)?(?:green\s+)?merge\b"
        r"|\b(?:please|you(?:'ll|\s+will)?\s+(?:need|have)\s+to)\s+merge\b", _I)),
    # Its own kind, Stop door only; the ticket door has the narrower TICKET_PERSON below.
    # The label avoids the phrase itself: test_no_handoff_to_nobody.py reads every string
    # literal outside a re call, and a kind name is one (PR #1253 review round 2).
    ("person label", re.compile(r"\bneeds?\s+a\s+(?:person|human)\b", _I)),
)
# The `!` prefix runs a command in the user's own shell in Claude Code. A line or
# code span that starts with it is a command handed to him, quoted or not. Two
# command characters at least: PR #1205 review measured `!r` (a repr format spec)
# in a real report blocked as a handed command.
BANG = re.compile(r"(?:^|`)\s*!\s*[\w./~$-]{2,}", re.M)
# Only a span or line that STARTS with sudo: measured 2026-12-15 on 372 real final
# messages, a report describing code that builds `sudo sh -c "..."` was flagged.
SUDO = re.compile(r"`\s*!?\s*sudo\s+[^`\n]+`|^\s*[-*]?\s*\$?\s*sudo\s+\S", re.M)
OPTION = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*)?(?:\(?[A-Da-d1-9][).:]|option\s+[A-D1-9]\b)", re.I)

_FENCE = re.compile(r"```.*?(?:```|\Z)", re.S)
_CODE_SPAN = re.compile(r"`[^`\n]*`")
_QUOTED = re.compile(r"\"[^\"\n]{1,300}\"|“[^”\n]{1,300}”")
_BLOCKQUOTE = re.compile(r"^\s*>.*$", re.M)


def _judged_text(text: str) -> str:
    """The message minus what it quotes: a report that names a phrasing is not
    making the ask. Order matters: fences before spans."""
    t = _FENCE.sub(" ", text or "")
    t = _BLOCKQUOTE.sub(" ", t)
    t = _CODE_SPAN.sub(" ", t)
    return _QUOTED.sub(" ", t)


def _last_line(text: str) -> str:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def scan(text: str) -> list:
    """[(kind, snippet)] for every way `text` routes an action to the founder."""
    hits = []
    raw = _FENCE.sub(lambda m: m.group(0) if BANG.search(m.group(0)) else " ", text or "")
    m = BANG.search(raw)
    if m:
        hits.append(("command for him", _snip(raw, m)))
    m = SUDO.search(text or "")
    if m:
        hits.append(("sudo step for him", _snip(text, m)))
    judged = _judged_text(text)
    for kind, rx in PATTERNS:
        m = rx.search(judged)
        if m:
            hits.append((kind, _snip(judged, m)))
    options = [ln for ln in judged.splitlines() if OPTION.match(ln)]
    last = _last_line(judged).rstrip("*_ )")
    if len(options) >= 2 and last.endswith("?"):
        hits.append(("choice menu ending in a question", last[-120:]))
    return hits


def _snip(text: str, m) -> str:
    a = max(0, m.start() - 30)
    return " ".join(text[a:m.end() + 40].split())[:140]


# --------------------------------------------------- tickets (exec_ticket_gate)
TICKET_ROUTE = re.compile(
    r"\b(?:needs?|requires?|waiting\s+(?:on|for)|blocked\s+on|parked\s+for|awaits?|awaiting|pending|"
    r"escalated?\s+to|hand(?:ed)?\s+off\s+to)\s+(?:(?:the\s+)?founder|assaf|him|his)\b"
    r"|\b(?:(?:the\s+)?founder|assaf)\s+(?:to|must|should|needs\s+to|has\s+to|will)\s+"
    r"(?:run|approve|decide|apply|sign|review|merge|type|pick|choose|confirm|label|prioriti[sz]e|flip|set)\b"
    r"|\bfounder[- ](?:action|approval|decision|review|sign[- ]?off)\s+(?:needed|required)\b"
    r"|\bfounder[- ]only\b|\bowner\s*:\s*(?:founder|assaf)\b", re.I)
# The founder's own 2026-09-23 label, "needs a person", and only that. Not "needs a
# human": linear-worker.sh's not-armed page says "Needs a human: gh pr merge ..." on
# purpose (handoff-wording-exceptions.json, ASK-3962, until pr-owner.py consumes it),
# and alert-to-linear puts it in the title, so a wider pattern drops that page at 3am
# (PR #1253 review round 1, major). test_no_handoff_to_nobody.py polices that wording.
TICKET_PERSON = re.compile(r"\bneeds?\s+a\s+person\b", re.I)


def ticket_problems(title: str, description: str, transcript_path: str | None = None) -> list:
    """[] when the ticket's action is an agent's; else why it routes to him.

    The exemption needs a system refusal in the filing session's own tool
    results (transcript_path, from the save_issue hook payload). A script
    filing through ensure() has no session, so it has no exemption: code never
    files a ticket for the founder to act on."""
    text = _judged_text(f"{title or ''}\n{description or ''}")
    hits = [("routes to the founder", _snip(text, m)) for m in [TICKET_ROUTE.search(text)] if m]
    # Only patterns that NAME him, plus a `!` shell command. A ticket body talks to
    # the agent that works it: "say so on this issue" (fleet-health-daily.py
    # launchd-failing, linear-job-migration.py) was refused in PR #1205 round 1
    # when the Stop door's second-person phrases ran here.
    hits += [h for h in scan(f"{title or ''}\n{description or ''}") if h[0] == "command for him"]
    hits += [("person label", _snip(text, m)) for m in [TICKET_PERSON.search(text)] if m]
    if not hits:
        return []
    if transcript_path:
        refusals = system_refusals(current_turn(load_records(transcript_path)))
        if carried_refusal(f"{title}\n{description}", refusals):
            return []
    return [f"{kind}: {snip!r}" for kind, snip in hits]


TICKET_HOWTO = (
    "A ticket's action belongs to an agent or a script, never to the founder ({rule}).\n"
    "Founder, 2026-12-15: \"nothing needs to be waiting on me to do anything. Everything is Sana.\"\n"
    "Do the step yourself, or name the agent or script that does it. If a system refusal\n"
    "reserves the step for him (destructive-op-deny's approval hash, a safety-limit refusal),\n"
    "quote the refusal's exact text in the ticket; only that is let through."
)


def ticket_refusal_text(problems: list) -> str:
    return f"{TAG}: refused.\n  - " + "\n  - ".join(problems) + "\n" + TICKET_HOWTO.format(rule=RULE_ID)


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


def _is_human_prompt(rec: dict) -> bool:
    """A user record the founder typed. Tool results, harness-injected records
    (isMeta) and Stop-hook feedback are inside the turn, not its start."""
    if rec.get("type") != "user" or rec.get("isMeta"):
        return False
    c = _content(rec)
    if isinstance(c, str):
        return not c.startswith("Stop hook feedback")
    if isinstance(c, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            return False
        txt = "".join(b.get("text", "") for b in c if isinstance(b, dict))
        return bool(txt) and not txt.startswith("Stop hook feedback")
    return False


def current_turn(records: list) -> list:
    start = 0
    for i, rec in enumerate(records):
        if _is_human_prompt(rec):
            start = i + 1
    return records[start:]


def final_assistant_text(turn: list) -> str:
    """Text blocks of the assistant records after the turn's last tool result or
    Stop-hook feedback: the message the founder reads."""
    out = []
    for rec in turn:
        if rec.get("type") == "user":
            out = []
            continue
        if rec.get("type") != "assistant":
            continue
        c = _content(rec)
        if isinstance(c, str):
            out.append(c)
        elif isinstance(c, list):
            out += [b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text"]
    return "\n".join(t for t in out if t).strip()


def _blocks_this_turn(turn: list) -> int:
    n = 0
    for rec in turn:
        if rec.get("type") == "user":
            c = _content(rec)
            s = c if isinstance(c, str) else json.dumps(c)
            if "Stop hook feedback" in (s or "") and TAG in (s or ""):
                n += 1
    return n


_HOOK_ERR = re.compile(r"^(?:Error:\s*)?PreToolUse:\S+ hook error:\s*(?:\[[^\]]*\]:\s*)?")
_HASH = re.compile(r"\b[0-9a-f]{64}\b")
# A refusal that reserves the step for the founder. Anything else a hook says
# ("use the sanctioned path", "change the input") is the agent's to do.
_FOUNDER_ONLY = re.compile(
    r"destructive-op-deny:.*\b[0-9a-f]{64}\b"
    r"|\bminted\s+by\s+the\s+founder\b|\bfounder\b[^.]{0,60}\bown\s+shell\b"
    r"|^usage-stop[\w-]*:|\b(?:own|agent'?s)\s+(?:safety|usage)\s+(?:limit|line|stop)\b", re.I | re.S)


def _result_text(block: dict) -> str:
    c = block.get("content")
    if isinstance(c, list):
        return "\n".join(b.get("text", "") for b in c if isinstance(b, dict))
    return c if isinstance(c, str) else ""


def system_refusals(turn: list) -> list:
    """Refusal bodies, from this turn's TOOL RESULTS, that reserve a step for him."""
    cmds = {}
    out = []
    for rec in turn:
        c = _content(rec)
        if not isinstance(c, list):
            continue
        for b in c:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                cmds[b.get("id")] = json.dumps(b.get("input") or {})
            elif b.get("type") == "tool_result" and b.get("is_error"):
                text = _result_text(b)
                m = _HOOK_ERR.match(text)
                if m:
                    body = text[m.end():]
                    if _FOUNDER_ONLY.search(body):
                        out.append(body)
                elif "apply-claude-changes" in cmds.get(b.get("tool_use_id"), ""):
                    out += [ln.strip() for ln in text.splitlines() if ln.strip().startswith("REFUSED")]
    return out


def carried_refusal(message: str, refusals: list) -> bool:
    """True when the message quotes one of the refusals: its hash, or its first
    60 characters verbatim (whitespace-normalised)."""
    msg = " ".join((message or "").split())
    for body in refusals:
        h = _HASH.search(body)
        if h and h.group(0) in msg:
            return True
        head = " ".join(body.split())[:60]
        if len(head) >= 20 and head in msg:
            return True
    return False


STOP_HOWTO = (
    "Rewrite the message ({rule}). Founder, 2026-12-15: \"nothing needs to be waiting on me to do\n"
    "anything. Everything is Sana.\" So:\n"
    "  * Do the action yourself now with a tool call, then report what you ran and what it returned.\n"
    "  * A choice is yours: state the call and the reason and carry it out. No question, no menu.\n"
    "  * Stuck: diagnose it and name the agent or script that takes the next step.\n"
    "  * Only when a system refusal reserves the step for him (destructive-op-deny's approval hash,\n"
    "    a refusal to change your own safety limit) quote that refusal's exact text in the message."
)


def _log(row: dict) -> None:
    # A test never writes the live log: it sets KIPI_FOUNDER_ROUTE_LOG, and under
    # pytest without it nothing is written (fable-discipline: no live data path).
    path = os.environ.get("KIPI_FOUNDER_ROUTE_LOG")
    if not path and os.environ.get("PYTEST_CURRENT_TEST"):
        return
    path = path or str(LOG)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    except OSError:
        pass


def stop_hook(payload: dict) -> tuple:
    """(exit code, stderr text). 2 blocks the turn; 0 lets it end."""
    turn = current_turn(load_records(payload.get("transcript_path")))
    text = final_assistant_text(turn) or (payload.get("last_assistant_message") or "")
    hits = scan(text)
    if not hits:
        return 0, ""
    refusals = system_refusals(turn)
    if refusals and carried_refusal(text, refusals):
        _log({"ts": time.time(), "verdict": "allow-refusal", "hits": hits})
        return 0, ""
    if payload.get("stop_hook_active") and _blocks_this_turn(turn) >= MAX_BLOCKS_PER_TURN:
        _log({"ts": time.time(), "verdict": "pass-cap", "hits": hits})
        return 0, ""
    _log({"ts": time.time(), "verdict": "block", "hits": hits})
    why = "\n".join(f"  - {k}: {s!r}" for k, s in hits)
    note = ""
    if refusals:
        note = "\n  (A system refusal ran this turn, but the message does not quote it verbatim.)"
    return 2, (f"{TAG}: BLOCKED. The final message routes an action or a decision to the founder:\n"
               f"{why}{note}\n{STOP_HOWTO.format(rule=RULE_ID)}\n")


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
        text = sys.stdin.read()
        hits = scan(text)
        for k, s in hits:
            print(f"{k}: {s}")
        return 2 if hits else 0
    sys.stderr.write("usage: founder_route_gate.py --stop-hook < payload | check-text < message\n")
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv))
