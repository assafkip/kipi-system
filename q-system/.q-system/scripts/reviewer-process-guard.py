#!/usr/bin/env python3
"""PreToolUse guard for the Claude PR reviewer: end a process by its id, never by its name,
and leave none behind.

why (ASK-7562, 2026-12-23): the reviewer of one PR tidied up after its own test with
`pkill -f "claude-failover.sh"`. That is the script that starts every review on this Mac, so
two other reviews ended a second later with no verdict, one of them after an hour.

Refused: pkill and killall, a kill of every process (-1), and a kill whose id was looked up
by name (pgrep, pidof, ps). Allowed: `kill <number>`, `kill %1`, `kill $!`, and a variable
that took its value from $!.

Also refused (ASK-7973): a command that leaves a process behind, which is nohup, setsid, disown,
or an & that nothing later in the same command waits for or ends. The CLI stops a command after 90
seconds, not what it left: with the limit at 5 seconds `sleep 20 &` ran its full 20.

Wired in review-lean-settings.json. The Codex seats need no
guard: their sandbox refuses a signal to any process outside it. Kimi has no tools.

Limit: this reads the command, not a script file the command runs, and not an & inside the
quotes of `bash -c '...'`.
Exit 0 = allowed, exit 2 = refused, the reason on stderr.
"""
import json
import re
import sys

# A word is a command at the start, after a separator, after an opening $( or `, after a
# word that runs another command, or as the text of `sh -c`, trap or eval. So a grep for
# "pkill" is fine.
COMMAND = (r"(?:^|[;&|(){}`\n!]|\b(?:sudo|exec|command|env|nohup|xargs|time|then|do|else|if|while"
           r"|nice|setsid|caffeinate|timeout|eval)\b(?:[ \t]+(?:-\S+|\w+=\S*|\d+[smh]?))*"
           r"|(?:-\w*c|\b(?:trap|eval))[ \t]*['\"])[ \t]*(?:\\|[\w./-]*/)?")
BY_NAME = re.compile(COMMAND + r"(pkill|killall)\b")
KILL = re.compile(COMMAND + r"kill\b([^;&|\n)`]*)")
LOOKUP = re.compile(COMMAND + r"(?:pgrep|pidof|ps(?![ \t]+(?:-o[ \t]*\S+[ \t]+)?-p))\b")
OWN = re.compile(r"\b(\w+)=\"?\$!")
LEAVES = re.compile(COMMAND + r"(nohup|setsid|disown)\b")
WAITS = re.compile(COMMAND + r"wait\b")
# What an & is part of when it starts nothing: a here-document's text, an escape, quotes, a
# comment, arithmetic, && and the redirects. A here-document goes first: its text can hold a
# lone quote. Blanked at the same length, so a place in one text is that place in the other.
HEREDOC = re.compile(r"(?<!<)<<-?[ \t]*(['\"\\]?)(\w+)\1?[^\n]*\n(.*?)(?=^[ \t]*\2[ \t]*$|\Z)", re.S | re.M)
NOT_LONE = re.compile(r"\\.|'[^']*'|\"(?:\\.|[^\"\\])*\"|(?<![^\s;(])#[^\n]*|\(\(.*?\)\)|&&|[<>|]&|&>|;&", re.S)
HOW = ("Keep the id of what you start and end only that:  cmd & P=$!; ...; kill $P  "
       "Another review, or the founder's own session, can have the same name.")


def blank(match, group=0):
    whole, start = match.group(0), match.start()
    a, b = match.start(group) - start, match.end(group) - start
    return whole[:a] + re.sub(r"[^\n]", " ", whole[a:b]) + whole[b:]


def left_behind(text):
    """Why the command would leave a process running, or None."""
    said = ("One command of a review ends after 90 seconds and leaves nothing running. Run it in front, "
            "for one test file. If the proof needs longer, write in the finding what you would run and go on. ")
    plain = NOT_LONE.sub(blank, HEREDOC.sub(lambda m: blank(m, 3), text))
    named = LEAVES.search(plain)
    if named:
        return "%s leaves a process running. %s" % (named.group(1), said)
    lone = plain.rfind("&")
    if lone < 0 or WAITS.search(plain, lone):
        return None
    own = [re.escape(name) for name in OWN.findall(text)]
    ends = r"\bkill\b[^;&|\n]*(\$!|%\S" + "".join(r"|\$\{?%s\b" % name for name in own) + ")"
    if re.search(ends, text[lone:]):
        return None
    return "this & starts a process that nothing in the command waits for or ends. " + said + HOW


def refusal(command):
    """Why the command may not run, or None."""
    text = re.sub(r"\\\n", " ", command)
    left = left_behind(text)
    if left:
        return left
    named = BY_NAME.search(text)
    if named:
        return "%s ends every process on this Mac that matches a name. %s" % (named.group(1), HOW)
    own = set(OWN.findall(text))
    for match in KILL.finditer(text):
        body = match.group(1)
        opened = re.search(r"['\"](?=[ \t]*[\w./-]*$)", text[:match.start(1)])
        if opened:                  # sh -c '...' and trap '...' end at the same quote
            body = body.split(opened.group(0), 1)[0]
        words = body.replace('"', " ").replace("'", " ").split()
        if "-1" in words[1:]:       # as the first word it is the signal
            return "kill with the target -1 ends every process of this user. " + HOW
        targets = [word for word in words if not re.fullmatch(r"--?\w*|\d*>.*|/dev/null", word)]
        fixed = [word for word in targets if re.fullmatch(r"\d+|%\S+|\$!", word)
                 or word.strip("-${}") in own]
        if LOOKUP.search(text) and (not targets or fixed != targets):
            return "this kill gets its process id from a search by name. " + HOW
    return None


def main():
    try:
        payload = json.load(sys.stdin)
        command = (payload.get("tool_input") or {}).get("command") or ""
        why = refusal(command) if payload.get("tool_name") == "Bash" else None
    except Exception as exc:  # noqa: BLE001  a guard that cannot read refuses
        why = "the command could not be read (%r)" % exc
    if why:
        print("reviewer-process-guard: " + why, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
