#!/usr/bin/env python3
"""PreToolUse: refuse text bound for a PR that names a client or deal (ASK-7014).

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
  * Only the gh pr segment's own body files are read; relative paths resolve
    against the last `cd`; `-F -` reads the segment's `< file` or a `cat file |`.
  * A literal body file that cannot be read BLOCKS (gh could not read it
    either). A path with a shell expansion is skipped with a stderr note.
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


SEPARATORS = {"&&", "||", ";", "|", "&", "\n"}


def _segments(command: str) -> list:
    """The command split into simple commands, keeping each one's operator.

    PR #1138 round 1: a -F belonging to another command in the same compound
    (`grep -F x f && gh pr create ...`) was read as a body file.
    """
    # A NEWLINE ENDS A COMMAND (PR #1138 round 2): shlex counts it as
    # whitespace, so `cd sub` on one line and `gh pr create` on the next merged
    # into one segment. Here it is a punctuation char, and any token made only of
    # separator chars (`;`, `&&`, `\n\n`, `;\n`) ends the segment.
    lex = shlex.shlex(command, posix=True, punctuation_chars="();<>|&\n")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    segs, cur = [], []
    try:
        for tok in lex:
            if tok and set(tok) <= set("&|;\n"):
                segs.append((cur, tok))
                cur = []
            elif tok and set(tok) <= set("()"):
                continue  # a subshell paren: `(cd x && gh ...)` still cds
            else:
                cur.append(tok)
    except ValueError:
        # An unbalanced quote: gh itself would fail to parse it too.
        return [(command.split(), "")]
    segs.append((cur, ""))
    return segs


def _is_gh_pr_write(toks: list) -> bool:
    return any(toks[i:i + 2] == ["gh", "pr"] and i + 2 < len(toks)
               and toks[i + 2] in ("create", "comment", "edit", "review")
               for i in range(len(toks)))


def body_sources(command: str, cwd: str) -> list:
    """(raw path, resolved Path) for every file a gh pr write reads its body from.

    Only the gh pr segment's own flags. A relative path resolves against the
    last `cd` before it (round 1 minor). `-F -` reads stdin: a `< file` in the
    segment, or `cat file |` just before it (round 1 minor).
    """
    out, here, prev = [], Path(cwd or "."), None
    for toks, op in _segments(command):
        if toks[:1] == ["cd"] and len(toks) >= 2:
            # A cd through a shell expansion leaves the directory unknown (round 2
            # minor): a relative body file after it is skipped, not mis-resolved.
            here = (None if here is None or any(c in toks[1] for c in "$`*?")
                    else here / Path(toks[1]).expanduser())
        elif _is_gh_pr_write(toks):
            raws = []
            for i, t in enumerate(toks):
                if t in BODY_FILE_FLAGS and i + 1 < len(toks):
                    raws.append(toks[i + 1])
                elif t.startswith("--body-file="):
                    raws.append(t.split("=", 1)[1])
            if "-" in raws:
                raws.remove("-")
                raws += [toks[i + 1] for i, t in enumerate(toks)
                         if t == "<" and i + 1 < len(toks)]
                if prev and prev[1] == "|" and prev[0][:1] == ["cat"]:
                    raws += [a for a in prev[0][1:] if not a.startswith("-")]
            for raw in raws:
                q = Path(raw).expanduser()
                out.append((raw, q if q.is_absolute() else (None if here is None else here / q)))
        prev = (toks, op)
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
    for raw, path in body_sources(command, cwd):
        if path is None or any(c in raw for c in "$`*?"):
            # A shell expansion the hook cannot evaluate (round 1 major: blocking
            # it refused legitimate calls). Said, not silent.
            print(f"client-name-pretool: body file {raw!r} uses a shell expansion "
                  f"and was not checked", file=sys.stderr)
            continue
        try:
            texts.append(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            # A literal path gh could not read either: blocking costs nothing
            # and a guard that cannot see the text must not call it clean.
            return 2, (f"BLOCKED by client-name-pretool (ASK-7014): cannot read the PR "
                       f"body file {raw!r} (resolved to {path}), so it cannot be checked "
                       f"for client names. Pass the body file as an absolute path.")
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
