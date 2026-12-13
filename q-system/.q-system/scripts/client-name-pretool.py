#!/usr/bin/env python3
"""PreToolUse: refuse PR text or a Linear comment naming a client or deal (ASK-7014, ASK-7016).

WHY. client-name-guard.py checks commit messages and staged content at
commit-msg, and pr-review-agent.sh masks its own PR comments (ASK-7002). PR
bodies, titles and comments that an agent writes with `gh pr create|comment|
edit|review` had no check, and a PR is read by everyone with repo access, on a
public repo by everyone.

SHAPE. Wired once at USER level (~/.claude/settings.json, through
apply-claude-changes.sh with --root $HOME), so it covers every repo an agent
works in. It runs the copy in the pinned dispatch checkout, which tracks
origin/main. It loads client-name-guard.py from its own directory: one token
source, never a second list.

  * Only a Bash command that runs `gh pr create|comment|edit|review` is read.
    Every other command exits 0 before any token is loaded.
  * The whole command text is scanned (inline --body, --title, a heredoc body,
    the branch name), plus the contents of every --body-file / -F file.
  * A body file that cannot be read BLOCKS. A guard that cannot see the text
    must not report it clean. Pass an absolute path.
  * The refusal names a COUNT, never a term: this message lands in transcripts.
  * Bypass: the guard's own column-0 trailer `client-name-guard-skip: <reason>`
    inside the body. Same rule as the commit gate: a mention is not a use.

Exit codes (Claude Code PreToolUse contract): 0 allow, 2 block with stderr
shown to the agent. Anything unexpected inside the hook (bad JSON, the guard
missing) exits 0 with a stderr note: this hook must never wedge every Bash call.
"""

import importlib.util
import json
import re
import shlex
import sys
from pathlib import Path

GUARD = Path(__file__).resolve().parent / "client-name-guard.py"

# `gh pr <write-subcommand>` anywhere in the command, including after `cd x &&`.
GH_PR_WRITE = re.compile(r"(?<![\w-])gh\s+pr\s+(create|comment|edit|review)\b")
BODY_FILE_FLAGS = ("--body-file", "-F")


def _load_guard():
    spec = importlib.util.spec_from_file_location("client_name_guard_pretool", GUARD)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def body_files(command: str) -> list:
    """The paths given to --body-file / -F, in any spelling gh accepts."""
    try:
        toks = shlex.split(command, posix=True)
    except ValueError:
        # An unbalanced quote: gh itself would fail to parse it too.
        toks = command.split()
    out = []
    for i, t in enumerate(toks):
        if t in BODY_FILE_FLAGS and i + 1 < len(toks):
            out.append(toks[i + 1])
        elif t.startswith("--body-file="):
            out.append(t.split("=", 1)[1])
    return out


def check_bash(command: str, cwd: str):
    """(exit code, stderr message) for one Bash command."""
    if not GH_PR_WRITE.search(command or ""):
        return 0, ""
    guard = _load_guard()
    tokens = guard.load_tokens()
    if not tokens:
        return 0, ""
    texts = [command]
    for raw in body_files(command):
        if raw == "-":
            continue  # stdin body: it is in the command text (heredoc or pipe)
        p = Path(raw).expanduser()
        if not p.is_absolute():
            p = Path(cwd or ".") / p
        try:
            texts.append(p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            return 2, (f"BLOCKED by client-name-pretool (ASK-7014): cannot read the PR "
                       f"body file {raw!r} from {cwd or '.'}, so it cannot be checked for "
                       f"client names. Pass the body file as an absolute path.")
    joined = "\n".join(texts)
    if guard.bypass_reason(joined):
        return 0, ""
    n = len(guard.hits(joined, tokens))
    if not n:
        return 0, ""
    return 2, (f"BLOCKED by client-name-pretool (ASK-7014): this gh pr text names "
               f"{n} client/deal term(s). Terms are not printed. Find them with "
               f"`python3 {GUARD} --redact < <body-file>` and replace each with a "
               f"generic label. Intended (recorded permission): put "
               f"'client-name-guard-skip: <reason>' on its own line in the body.")


# An agent's Linear comment through any Linear MCP server (ASK-7016). A plugin
# hook cannot do this: installed plugins are a cache subtree of the plugin only
# and cannot reach client-name-guard.py (PR #1129 round 1). Same script, same
# user-scope wiring, a second matcher.
LINEAR_COMMENT = re.compile(r"^mcp__[A-Za-z0-9_-]*[Ll]inear[A-Za-z0-9_-]*__save_comment$")


def check_linear_comment(body: str):
    """(exit code, stderr message) for one Linear comment body."""
    guard = _load_guard()
    tokens = guard.load_tokens()
    if not tokens or guard.bypass_reason(body):
        return 0, ""
    n = len(guard.hits(body, tokens))
    if not n:
        return 0, ""
    return 2, (f"BLOCKED by client-name-pretool (ASK-7016): this Linear comment names "
               f"{n} client/deal term(s). Terms are not printed. Replace each with a "
               f"generic label (`python3 {GUARD} --redact` shows where). Intended: put "
               f"'client-name-guard-skip: <reason>' on its own line in the comment.")


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    if not isinstance(event, dict) or not GUARD.is_file():
        return 0
    tool = str(event.get("tool_name") or "")
    tin = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    try:
        if tool == "Bash":
            rc, msg = check_bash(str(tin.get("command") or ""), str(event.get("cwd") or ""))
        elif LINEAR_COMMENT.search(tool):
            rc, msg = check_linear_comment(str(tin.get("body") or ""))
        else:
            return 0
    except Exception as exc:  # noqa: BLE001 -- never wedge every Bash call
        print(f"client-name-pretool: internal error, allowed ({type(exc).__name__})",
              file=sys.stderr)
        return 0
    if msg:
        print(msg, file=sys.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main())
