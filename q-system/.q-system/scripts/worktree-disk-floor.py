#!/usr/bin/env python3
"""PreToolUse gate: refuse a new git worktree when the disk is under the floor (ASK-2882).

A worktree of the consulting repo is ~390 MB. On 2026-10-22 agents kept adding
them until the disk hit 0 bytes free and every write on the Mac failed. This
refuses `git worktree add` (Bash) and EnterWorktree when free space is under
`refuse_worktree_below_gb` in worktree-reaper.json. Entering an existing
worktree (EnterWorktree with `path`) and everything else is allowed.

ASK-7654: the same floor before a TEST RUN and before a COMMIT, because a full
disk makes both fail in a way that reads as broken code. They do not get the
same answer. A test run is refused. A commit is only told the reading: a
committed tree is one that can be removed, so refusing the commit would keep the
disk full (the reason EnterWorktree with `path` is allowed below).

Contract: PreToolUse hook JSON on stdin. Deny = permissionDecision JSON on
stdout, exit 0. Warn = additionalContext JSON, exit 0. Allow = no output, exit 0.
A crash on a command that names a worktree add denies (the gate fails closed in
its own jurisdiction); a crash on anything else allows, so this can never block
unrelated work. Free space that cannot be measured does not refuse a test run
either: repairing the measurement takes a test run.

`--check` (ASK-3648): the same floor for the shell producers that cut trees with
no tool call, so this hook never sees them: kipi-dispatch.sh before a tick and
linear-worker.sh before `git worktree add`. On 2026-11-08 those producers took the
disk to 0 bytes free while this hook stood guard over a door nobody used.
Prints one line. Exit 0 = at or over the floor, 1 = under it, 2 = could not
measure. The callers proceed on 2: a full disk makes `git worktree add` fail
loudly anyway, while refusing on a broken measurement would hold every tick
with nothing that clears it.
"""
from __future__ import annotations

import importlib.util
import json
import math
import os
import re
import shlex
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WORKTREE_ADD = re.compile(r"\bworktree\s+add\b")
# The body of a heredoc is text, not commands: a commit message may name pytest.
HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)(\w+)\1([^\n]*)\n.*?^[ \t]*\2[ \t]*$", re.S | re.M)
# The same, only where the heredoc is a commit's own message.
COMMIT_HEREDOC = re.compile(r"(\bgit\b[^\n;&|]*\bcommit\b[^\n;&|]*)<<-?[ \t]*(['\"]?)(\w+)\2([^\n]*)\n"
                            r".*?^[ \t]*\3[ \t]*$", re.S | re.M)
ASSIGNMENT = re.compile(r"[A-Za-z_]\w*=")
# verify.sh and pr_verify.py are this repo's own test runners.
TEST_SCRIPT = re.compile(r"(test[-_].*|verify|pr_verify)\.(sh|py)$")
SEPARATORS = ";&|()\n"
# Whose options are skipped to find the command, with the ones that take the next word.
# `command` is not here on purpose: `command -v pytest` runs nothing.
VALUE_OPTS = {"env": {"-u", "--unset", "-C", "--chdir"}, "timeout": {"-k", "-s", "--kill-after", "--signal"},
              "sudo": {"-u", "-g", "-h", "-p"}, "time": {"-o", "-f"}, "exec": {"-a"}}
SHELL_VALUE_OPTS = {"-o", "-O", "+o", "+O", "--rcfile", "--init-file"}
PREFIXES = {"sudo", "command", "builtin", "time", "nohup", "exec", "env", "do", "then", "else", "!"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
GIT_VALUE_OPTS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
TEST_COMMANDS = (["npm", "test"], ["npm", "run", "test"], ["pnpm", "test"], ["pnpm", "run", "test"],
                 ["yarn", "test"], ["make", "test"], ["go", "test"], ["cargo", "test"],
                 ["uv", "run", "pytest"])


def _reaper():
    spec = importlib.util.spec_from_file_location(
        "worktree_reaper", os.path.join(HERE, "worktree-reaper.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _segments(command: str) -> list:
    """The simple commands in a command line, as word lists. A quoted text stays one
    word, so `echo "run pytest"` is an echo and not a test run."""
    lex = shlex.shlex(command, posix=True, punctuation_chars=SEPARATORS)
    lex.whitespace_split = True
    lex.whitespace = " \t\r"
    lex.commenters = ""      # shlex eats the newline with the comment, joining two commands
    try:
        words = list(lex)
    except ValueError:       # an open quote: split at every separator, quoted or not
        parts = []
        for line in command.splitlines():
            pieces = re.split(r"[;&|()]+", line)
            # From a commit on, the line is its message: a word in there must not refuse the commit.
            cut = next((i for i, p in enumerate(pieces) if _segment_action(p.split()) == "commit"), len(pieces))
            parts += pieces[:cut] + [" ".join(pieces[cut:])]
        return [part.split() for part in parts]
    out = [[]]
    for word in words:
        if word and set(word) <= set(SEPARATORS):
            out.append([])
        else:
            out[-1].append(word)
    return out


def _skip_options(words: list, i: int, takes_value: set) -> int:
    """The index of the first word from i on that is no option and no option's value."""
    while i < len(words) and words[i][:1] in ("-", "+"):
        i += 2 if words[i] in takes_value else 1
    return i


def _strip_prefix(words: list) -> list:
    """`FOO=1 timeout 600 pytest` is a pytest."""
    i = 0
    while i < len(words):
        if words[i] in VALUE_OPTS:
            duration = words[i] == "timeout"
            i = _skip_options(words, i + 1, VALUE_OPTS[words[i]]) + duration
        elif words[i] in PREFIXES or ASSIGNMENT.match(words[i]):
            i += 1
        else:
            break
    return words[i:]


def _segment_action(words: list):
    words = _strip_prefix(words)
    if not words:
        return None
    cmd, args = os.path.basename(words[0]), words[1:]
    script = next((a for a in args if not a.startswith("-")), "")
    if cmd in SHELLS:
        # bash reads flags up to its first plain word, so `-c` may follow `-l` or `-o pipefail`.
        end = _skip_options(args, 0, SHELL_VALUE_OPTS)
        if any(re.match(r"-[a-z]*c$", a) for a in args[:end]):
            return _command_action(args[end]) if end < len(args) else None
        script = args[end] if end < len(args) else ""
        return "test" if TEST_SCRIPT.match(os.path.basename(script)) else None
    if cmd.startswith("python"):
        if "-m" in args:
            return "test" if args[args.index("-m") + 1:][:1] in (["pytest"], ["unittest"]) else None
        return "test" if TEST_SCRIPT.match(os.path.basename(script)) else None
    if cmd in ("pytest", "py.test") or TEST_SCRIPT.match(cmd):
        return "test"
    if any([cmd] + args[:len(t) - 1] == t for t in TEST_COMMANDS):
        return "test"
    if cmd == "git":
        while args and args[0].startswith("-"):
            args = args[2:] if args[0] in GIT_VALUE_OPTS else args[1:]
        return "commit" if args[:1] == ["commit"] else None
    return None


def _names_worktree_add(command: str) -> bool:
    """Any mention counts, except in a commit's message: refusing that commit would
    keep its tree from being freed."""
    if not WORKTREE_ADD.search(command):
        return False
    return any(WORKTREE_ADD.search(" ".join(words)) and _segment_action(words) != "commit"
               for words in _segments(COMMIT_HEREDOC.sub(r"\1\4", command)))


def _command_action(command: str):
    """"worktree", "test", "commit" or None: the strictest thing the command does."""
    if _names_worktree_add(command):
        return "worktree"
    found = {_segment_action(words) for words in _segments(HEREDOC.sub(r"\3", command))}
    return next((a for a in ("test", "commit") if a in found), None)


def action_of(payload: dict):
    if payload.get("tool_name") == "EnterWorktree":
        # `path` enters a worktree that already exists and allocates nothing;
        # only a create costs disk (PR #556 review). Refusing re-entry would
        # block the agent from committing and freeing its own tree.
        return None if (payload.get("tool_input") or {}).get("path") else "worktree"
    if payload.get("tool_name") != "Bash":
        return None
    return _command_action((payload.get("tool_input") or {}).get("command") or "")


def deny(reason: str) -> None:
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": f"worktree-disk-floor: {reason}",
    }}))


def warn(text: str) -> None:
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "additionalContext": f"worktree-disk-floor: {text}",
    }}))


def floor_of(cfg: dict, reaper) -> tuple:
    """(floor_gb, note). A value that is not a finite number >= 0 ("5 GB", "nan", -1,
    missing) falls back to the reaper's default, so a hand-edit cannot turn the floor
    off. 0 stays legal: it is the explicit off. PR #674 review round 1, minors 1-2."""
    raw = cfg.get("refuse_worktree_below_gb")
    try:
        floor = float(raw)
        if math.isfinite(floor) and floor >= 0:
            return floor, ""
    except (TypeError, ValueError):
        pass
    return (float(reaper.DEFAULTS["refuse_worktree_below_gb"]),
            f" (refuse_worktree_below_gb {raw!r} is not a usable number; using the default)")


def grew() -> str:
    """The scratch folder that grew most, from the cleaner's last look (disk_janitor.py
    grown_scratch, every 5 minutes on a low disk), or "" when that is old or unreadable."""
    try:
        with open(os.path.expanduser("~/.config/kipi/disk-janitor-floor.json"), encoding="utf-8") as fh:
            g = json.load(fh)["grew"]
        if time.time() - g["at"] > 1800:
            return ""
        return (f" The scratch folder that grew most in 30 minutes: {g['path']}, {g['bytes'] / 2**20:.0f} MB, "
                f"session {g['session']}. Report it to your lead; no ticket.")
    except Exception:  # noqa: BLE001 - it only adds a name; the refusal stands without it
        return ""


def check() -> int:
    # The floor read and the comparison sit INSIDE the try (PR #656 review,
    # finding 2): exit 1 holds the whole fleet, so a crash after the measure (a
    # hand-edited "5 GB" in the config) must read as "could not measure", not as
    # "under the floor".
    #
    # A MALFORMED FLOOR VALUE KEEPS THE FLOOR ON (PR #656 review round 2, finding
    # 2). The one config error a person makes is a hand-edited value like "5 GB".
    # Exit 2 would turn the floor off in all three producers, so the value falls
    # back to the reaper's default and the line says so. Only a failure to
    # measure free space itself is exit 2.
    try:
        reaper = _reaper()
        cfg = reaper.load_config()
        free = float(reaper.free_gb())
    except Exception as exc:  # noqa: BLE001
        print(f"disk-floor: could not measure free disk space ({exc!r})")
        return 2
    floor, note = floor_of(cfg, reaper)
    under = free < floor
    print(f"disk-floor: {free:.1f} GB free, floor {floor:g} GB -> {'UNDER' if under else 'OK'}{note}")
    return 1 if under else 0


def main() -> int:
    if "--check" in sys.argv[1:]:
        return check()   # never reads stdin: a caller inside `while read` keeps its input
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except ValueError:
        if WORKTREE_ADD.search(raw):
            deny("could not read the hook input for a worktree add; refusing")
        return 0
    action = action_of(payload)
    if action is None:
        return 0
    try:
        reaper = _reaper()
        cfg = reaper.load_config()
        free = reaper.free_gb()
    except Exception as exc:  # noqa: BLE001
        if action == "worktree":
            deny(f"could not measure free disk space ({exc!r}); refusing the worktree")
        else:
            warn(f"could not measure free disk space ({exc!r}); the {action} goes ahead unchecked")
        return 0
    # A MALFORMED FLOOR KEEPS THE FLOOR ON (ASK-4039, PR #656 round 3, minor 1): the
    # hook path used to compare outside the try, so a hand-edited "5 GB" raised and the
    # hook exited 1 with no deny, failing OPEN. Same default fallback as --check.
    floor, note = floor_of(cfg, reaper)   # the bound module, never a second load
    if free < floor:
        reading = f"{free:.1f} GB free, under the {floor:g} GB floor{note}. "
        named = grew()
        remedy = (f"python3 {HERE}/worktree-reaper.py lists finished worktrees, "
                  f"and --apply removes them.")
        if action == "worktree":
            deny(f"{reading}A worktree is ~0.4 GB. Free space first: {remedy}{named}")
        elif action == "test":
            deny(f"{reading}A test run can fail partway on a full disk and read as broken "
                 f"code. Free space first: {remedy}{named}")
        else:
            warn(f"{reading}The commit goes ahead, since a committed tree can be freed. If it "
                 f"fails, suspect the disk before the code. To free space: {remedy}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
