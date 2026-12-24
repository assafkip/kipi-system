#!/usr/bin/env python3
"""PreToolUse guard for the Claude PR reviewer: end a process by its id, never by its name.

why (ASK-7562, 2026-12-23): the reviewer of one PR tidied up after its own test with
`pkill -f "claude-failover.sh"`. That is the script that starts every review on this Mac, so
two other reviews ended a second later with no verdict, one of them after an hour.

Refused: pkill and killall, a kill of every process (-1), and a kill whose id was looked up
by name (pgrep, pidof, ps). Allowed: `kill <number>`, `kill %1`, `kill $!`, and a variable
that took its value from $!. Wired in review-lean-settings.json. The Codex seats need no
guard: their sandbox refuses a signal to any process outside it. Kimi has no tools.

Limit: this reads the command, not a script file the command runs.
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
HOW = ("Keep the id of what you start and end only that:  cmd & P=$!; ...; kill $P  "
       "Another review, or the founder's own session, can have the same name.")


def refusal(command):
    """Why the command may not run, or None."""
    text = re.sub(r"\\\n", " ", command)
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
