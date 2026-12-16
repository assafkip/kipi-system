#!/usr/bin/env python3
"""review-cap-ledger-guard.py: PreToolUse guard on the files that count review rounds (ASK-6627).

Founder asked 2026-12-15 whether an agent could still get past the review limits. Measured
the same day: the grants ledger is a plain file, and an agent renamed a `.round-cap-*`
marker to `.overridden-*` to hide a capped PR from the reopen check. The reader now checks a
grant against the decisions log (review_cap_grants.decision_for) and the round count is
keyed by the work (review-rounds.py). This hook is the third part: it refuses an agent's
Write, Edit or Bash write to the files those two rely on.

PROTECTED, by name: the grants ledger and the decisions log, the work-rounds ledger, the
cap-ladder's raise log, the spent-raise log, a `.round-raise-*` file, a `.round-cap-*` marker and the
`.overridden-*` name it was renamed to.

POLARITY (same as claude-path-write-guard.py, ASK-282): writers cannot be enumerated, so
readers are. A Bash command that names a protected path is BLOCKED unless the program is on
the read-only list below and no redirect points at the path. A Write or Edit whose path
is protected is blocked. The legitimate writers (review-cap-decide.py, review-rounds.py,
cap-ladder.py, pr-review-agent.sh) run INSIDE a script, so the command the hook sees
never names the path.

SCOPE HONESTY: this is coverage, not a boundary. It reads command text, so a path built in
a variable (`P=...; echo x > $P`) is not seen, and a raw shell outside the hook is outside it.
What makes the ledgers hard to forge is the pair the reader demands (a grant needs its
decision row; a raise needs the ladder's own row); this hook makes each of those two edits a
refused tool call. Not a security gate in the ASK-1180 sense: a crash here costs one
unguarded write that the reader's own cross-check still has to accept, so it is classified
NOT_SECURITY, and it still refuses on a crash when the call names a protected path.

Exit 2 blocks. Anything else allows.
"""
from __future__ import annotations

import json
import os
import shlex
import sys

PROTECTED = (
    "review-cap-grants.jsonl", "review-cap-decisions.jsonl", ".config/kipi/review-cap",
    ".work-rounds.jsonl", ".round-raise-", ".round-cap-", ".overridden-",
    "cap-ladder/raises.jsonl", ".raise-used.jsonl",
)
# Programs with no file-writing channel on any command line. Not "usually used to read":
# sort -o, sed -i, tee, dd of=, find -delete and every interpreter can write, so none is here.
READERS = {"cat", "head", "tail", "grep", "egrep", "fgrep", "rg", "wc", "ls", "stat", "less",
           "more", "jq", "diff", "cmp", "test", "[", "file", "du", "shasum", "sha256sum", "md5"}
# A quoted argument to these is code, so a protected name inside it is a path touch.
INTERPRETERS = {"python", "python3", "bash", "sh", "zsh", "perl", "ruby", "node", "awk", "sed",
                "eval", "xargs"}
SKIP_PREFIX = {"env", "command", "builtin", "time", "nice", "nohup", "exec"}
SEPARATORS = {";", "&&", "||", "|", "&", "(", ")", "\n"}
NEXT = ("An extra review round comes from cap-ladder.py (a PR) or review-cap-decide.py (a PRD "
        "or an issue), never from editing these files. Read them with cat, grep or jq.")


def touches(text: str) -> bool:
    return any(p in text for p in PROTECTED)


def _program(seg: list) -> str:
    for tok in seg:
        if "=" in tok and not tok.startswith(("-", "/", ".")) and tok.split("=", 1)[0].isidentifier():
            continue
        base = os.path.basename(tok)
        if base in SKIP_PREFIX:
            continue
        return base
    return ""


def _segments(command: str) -> list:
    segs, cur = [], []
    for line in command.split("\n"):
        lex = shlex.shlex(line, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        for tok in lex:
            if tok in SEPARATORS or (tok and set(tok) <= set(";&|()")):
                segs.append(cur)
                cur = []
            else:
                cur.append(tok)
        segs.append(cur)
        cur = []
    return [s for s in segs if s]


def bash_refusal(command: str) -> str:
    if not touches(command):
        return ""
    try:
        segs = _segments(command)
    except ValueError:
        # Unbalanced quote (a heredoc apostrophe, say): cannot be parsed, and it names a
        # protected path, so it is refused. "I could not tell" is not "it is a read".
        return "the command names a review-cap file and could not be parsed"
    for seg in segs:
        prog = _program(seg)
        hit = False
        for tok in seg:
            if any(c.isspace() for c in tok):
                hit = hit or (prog in INTERPRETERS and touches(tok))
            else:
                hit = hit or touches(tok)
        if not hit:
            continue
        if prog not in READERS:
            return f"`{prog or 'a redirect'}` could write a review-cap file"
        for i, tok in enumerate(seg):
            if tok and set(tok) <= set("<>") and ">" in tok:
                tgt = next((t for t in seg[i + 1:] if t != "&" and not t.isdigit()), "")
                if touches(tgt):
                    return "a redirect points at a review-cap file"
    return ""


def refusal(payload: dict) -> str:
    ti = payload.get("tool_input") or {}
    tool = payload.get("tool_name") or ""
    if tool == "Bash":
        return bash_refusal(str(ti.get("command") or ""))
    path = str(ti.get("file_path") or ti.get("notebook_path") or "")
    if path and touches(path):
        return f"{tool} on {os.path.basename(path)}"
    return ""


def main() -> int:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
    except ValueError:
        return 0
    try:
        why = refusal(payload)
    except Exception as exc:  # noqa: BLE001
        # In jurisdiction (the raw text names a protected path) a crash refuses.
        sys.stderr.write(f"review-cap-ledger-guard: crashed ({type(exc).__name__})\n")
        why = "the guard crashed on a call that names a review-cap file" if touches(raw) else ""
    if why:
        sys.stderr.write(f"BLOCKED (ASK-6627): {why}. {NEXT}\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
