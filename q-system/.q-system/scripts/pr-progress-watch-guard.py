#!/usr/bin/env python3
"""PreToolUse(Bash) guard: a hand-rolled PR wait loop must use pr-progress-watch.sh (ASK-5842).

A second clause refuses a wait over 240 seconds in a model's own Bash command.
Its boundary is textual: time.sleep in python, a script file's waits, and a sleep with
a variable duration are not seen.

Pairs with q-system/.q-system/scripts/pr-progress-watch.sh, the one watcher that
exits on MERGED, CLOSED, a stall or a deadline.

why: 2026-11-27 a session armed `while ...; gh pr view 903 --json state,mergeCommit;
sleep 300; done` that woke only on merge. The PR was stuck on a reviewer nothing had
started and the session idled about 5h. A loop with one exit is a hang with extra
steps, so the loop is refused and the refusal names the script that has the other exits.
This guard holds the watcher clause of the memory note feedback_remove_unneeded_holds
(founder 2026-11-27: no long wait-for-merge watchers; remove holds that do not help).

Blocks when ONE command text holds all three: a shell loop (while/until/for ... do), a
`gh pr view`, `gh pr checks`, `gh pr status` or `gh api .../pulls/N` call, and `sleep`, and does not mention
pr-progress-watch. Bypass for a command that only QUOTES the pattern (a commit
message, an echo): `pr-watch-skip: <why>` in the command.

Honest boundary: a regex reads text, not intent. A loop inside a script file the
command merely runs is invisible here, and so is a loop built on `watch` or a
recursive re-arm, or one polling through `gh run`, `gh pr list` or a raw `curl`. A bounded
multi-PR sweep with a short sleep is blocked and needs the bypass (its why is 10+
characters). So is a one-shot wait that shares a command with an UNRELATED loop
(`sleep 2; gh pr checks 904; for f in a b; do ruff check $f; done`): the three regexes
read the whole text, not the loop body. Chosen over body-matching because the cost is one
turn plus the bypass, and a body parser is a new way to be wrong (PR #907 round 2). Pinned
by the `oneshot-wait-plus-unrelated-loop` row of LOOP_SHAPES. It catches the inline shape that cost the 5h.

Exit codes: 2 = block (stderr goes back to Claude), 0 = allow. Malformed input
allows: failing closed on the harness's own bug would block every Bash call.
"""
from __future__ import annotations

import json
import re
import shlex
import sys

LIMIT = 240

# why `do` after a `;` or newline: a bare `for` matched English in a comment and refused a one-shot
# `sleep 120; gh pr checks 904` (round 1). Requiring `do` on the SAME line then let every
# multi-line loop through (round 2), so `do` may follow a newline. Then `[^;]` in the header
# let a C-style `for ((i=0;i<9;i++)); do` and `while cmd; test; do` through (round 3), because
# those headers hold an earlier `;`. The header now stops only at a newline (`[^\n]*?`), so a `;`
# inside it is fine and `do` is the first `;`/newline-then-do on the same logical line. Pinned by
# LOOP_SHAPES in test_pr_progress_watch.py. A comment that reads "for ...; do ..." can still
# match; the bypass covers it.
LOOP_RE = re.compile(r"\b(while|until|for)\b[^\n]*?[;\n]\s*do\b")
GH_RE = re.compile(r"\bgh\s+(pr\s+(view|checks|status)\b|api\s+\S*pulls/)")
SLEEP_RE = re.compile(r"\bsleep\b")
WATCHER = "pr-progress-watch"
BYPASS_RE = re.compile(r"pr-watch-skip:\s*\S[^\n]{9,}")

MESSAGE = (
    "BLOCKED: this command loops `gh pr view`/`gh pr checks` with `sleep`, so it wakes "
    "only on one event.\n\n"
    "Use the watcher, which also wakes on a stall:\n"
    "  bash q-system/.q-system/scripts/pr-progress-watch.sh <pr> [-R owner/repo] "
    "[--stall-min N] [--deadline-min M]\n"
    "  exit 0 = PR<n> MERGED <oid> or PR<n> CLOSED\n"
    "  exit 3 = PR<n> STALLED <reason> (no change for N min, default 30, or deadline, "
    "default 360); the reason names red checks, a conflict, changes requested, checks "
    "still running, or no verdict at the head\n"
    "Run it in the background and act on the exit.\n\n"
    "Scar: a 6h merge-only loop on PR 903 idled a session about 5h while the PR waited "
    "on a reviewer nothing had started (ASK-5842).\n"
    "If this command only QUOTES the pattern, or is a bounded sweep over several PRs and not a\n"
    "wait, add `pr-watch-skip: <why>` to it; the why must be at least 10 characters.\n"
)


def blocked(command: str) -> bool:
    if WATCHER in command or BYPASS_RE.search(command):
        return False
    return bool(LOOP_RE.search(command) and GH_RE.search(command) and SLEEP_RE.search(command))


WAIT_MESSAGE = (
    "BLOCKED: a wait over 240 seconds in a model's command is refused; a script waits instead.\n"
    '  bash q-system/.q-system/scripts/wait-guard.sh --then "<next script>" -- <job>\n'
    "(or a ticket or PR in place of --then), after which the turn may end.\n"
    "For one PR, use q-system/.q-system/scripts/pr-progress-watch.sh.\n"
    "One look after up to 240 seconds is fine. No wait at all? Add `pr-watch-skip: <why>`, 10 characters or more.\n"
)

def words(text):
    text = re.sub(r"(<<-?\s*(['\"]?)([A-Za-z_]\w*)\2[^\n]*\n).*?^[ \t]*\3[ \t]*(?:\n|$)", r"\1", text, flags=re.S | re.M)
    text = re.sub(r"^[ \t]*#.*(?:\n|$)", "", text, flags=re.M)
    # shlex takes a # inside a word for a comment, and a comment takes its newline along: two lines were one (PR 1967).
    text = re.sub(r"(?<=[^\s;&|()])#", "_", text).replace("\n", "\n\n")
    lex = shlex.shlex(text, posix=True, punctuation_chars=";&|()<>\n")
    lex.whitespace_split = True; lex.whitespace = " \t\r"
    return list(lex)

def rounds(kind, text):
    if kind == "for":
        head = text.split(" do ", 1)[0]
        m = re.search(r"\bseq\s+([^)`;|]*)", head)
        if m:
            try: a = [int(word) for word in m[1].split()]
            except ValueError: return None
            return abs(a[-1] - (a[0] if a[1:] else 1)) // abs(a[1] if a[2:] else 1) + 1 if a and a[1:2] != [0] else None
        m = re.search(r"\(\(.*?<\s*=?\s*(\d+)", head)
        if m: return int(m[1])
        m = re.search(r"\{(-?\d+)\.\.(-?\d+)\}", head)
        if m: return abs(int(m[2]) - int(m[1])) + 1
        m = re.search(r"\bin\s+(.*?)(?:\s+do\b|;)", text)
        if not m or any(re.search(r"[$*`]", word) for word in m[1].split()): return None
        return len(m[1].split()) or None
    if not ("++" in text or "+=" in text or re.search(r"=\$\s*\(\(\s*\w+\s*\+\s*1", text)): return None
    return max(map(int, re.findall(r"-(?:gt|ge|lt|le)\s+\$?(\d+)", text)), default=None)   # the counter's, not a `-ge 1`

def detached(tokens, i): return i < len(tokens) and re.match(r"&(?!&)", tokens[i]) is not None

def seconds(tokens, deadline):
    stack = [["", 0, 0.0]]; command = True; i = 0
    while i < len(tokens):
        token = tokens[i]
        if re.fullmatch(r"[;&|()<>\n]+", token) or token == "}" and command:
            # A group put in the background, such as a watchdog around a job, holds nobody.
            for n, char in enumerate(token):
                if char == "(": stack.append(["(", i, 0.0])
                elif char in ")}" and stack[-1][0] == {")": "(", "}": "{"}[char]:
                    subtotal = stack.pop()[2]
                    if not detached([token[n + 1:] or "", *tokens[i + 1:i + 2]], 0 if token[n + 1:] else 1): stack[-1][2] += subtotal
            command = True; i += 1; continue
        if token == "{" and command: stack.append(["{", i, 0.0]); i += 1; continue
        if token in ("do", "then", "else", "elif", "!"): command = True; i += 1; continue
        if not command: i += 1; continue
        command = False
        if token == "done" and stack[-1][0] in ("for", "while", "until"):
            kind, start, subtotal = stack.pop()
            text = " ".join(tokens[start:i + 1]); count = rounds(kind, text)
            timed = re.search(r"\bSECONDS\b|-(?:ge|gt|lt|le)\s+\$[A-Za-z_]", text)
            if deadline is not None and subtotal and timed: subtotal = deadline
            elif count is not None: subtotal *= count
            elif subtotal: subtotal = float("inf")
            if not detached(tokens, i + 1): stack[-1][2] += subtotal
        elif token in ("for", "while", "until"): stack.append([token, i, 0.0]); command = token != "for"
        else:
            k = i; cap = float("inf")
            while k < len(tokens) and (re.match(r"^[A-Za-z_]\w*=", tokens[k]) or tokens[k] in ("nohup", "time", "command", "sudo")): k += 1
            if tokens[k:k + 1] == ["timeout"] and k + 2 < len(tokens) and (m := re.fullmatch(r"(\d+)([smh]?)", tokens[k + 1])):
                cap = int(m[1]) * {"": 1, "s": 1, "m": 60, "h": 3600}[m[2]]; k += 2
            name = tokens[k] if k < len(tokens) else ""
            if name in ("sleep", "/bin/sleep"):
                j = k + 1
                while j < len(tokens) and not re.fullmatch(r"[;&|()<>\n]+", tokens[j]): j += 1
                if not detached(tokens, j):
                    for value in tokens[k + 1:j]:
                        m = re.fullmatch(r"(\d+(?:\.\d+)?)([smhd]?)", value)
                        if m: stack[-1][2] += float(m[1]) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m[2] or "s"]
            elif name in ("bash", "sh", "zsh") and k + 2 < len(tokens) and tokens[k + 1] in ("-c", "-lc"):
                stack[-1][2] += min(cap, seconds(words(tokens[k + 2]), None))
        i += 1
    return sum(row[2] for row in stack)

def long_wait(tool_input):
    command = tool_input["command"]
    if BYPASS_RE.search(command): return False
    m = re.search(r"SECONDS\s*\+\s*(\d+)", command)
    m = m or re.search(r"date\s+\+%s.*?\+\s*(\d+)", command)
    m = m or re.search(r"\$SECONDS\s+-(?:ge|gt|lt|le)\s+(\d+)", command)
    deadline = int(m[1]) if m else None
    try: total = seconds(words(command), deadline)
    except ValueError: return False
    if total == float("inf"):
        return tool_input.get("run_in_background") is True or tool_input.get("timeout", 0) > 240000
    return total > LIMIT


def main() -> int:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except (json.JSONDecodeError, ValueError):
        return 0
    if not isinstance(data, dict) or data.get("tool_name") not in (None, "Bash"):
        return 0
    tool_input = data.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str):
        return 0
    if blocked(command):
        sys.stderr.write(MESSAGE)
        return 2
    if long_wait(tool_input):
        sys.stderr.write(WAIT_MESSAGE)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
