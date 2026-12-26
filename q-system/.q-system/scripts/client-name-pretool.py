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
  * No shell structure is parsed (PR #1138 RCA: three rounds, three constructs).
    Every word after -F / --body-file (and its glued forms), every `cat`
    argument, and every `$(< file)` anywhere in the command is a candidate; a
    bare `< file` is one only when the body comes from stdin (`-F -`). Each is
    tried against the cwd and every `cd` target. Whatever is a file is read.
    Over-reading costs a false block, which the trailer clears; under-reading
    is the leak.
  * A candidate that is not a file, or uses a shell expansion, is skipped with a
    stderr note. It never blocks: gh fails on an unreadable body file anyway.
  * The refusal names a COUNT, never a term: this message lands in transcripts.
  * Bypass: the guard's own column-0 trailer `client-name-guard-skip: <reason>`
    inside the body. Same rule as the commit gate: a mention is not a use.

SIZE DOOR (ASK-4617). The same hook also refuses a NEW pull request over the one
limit in change-size.py, before it is opened; PR_MAX_LINES and the counting never
live here. A PR already open is left to its review rounds, and a size that cannot be
read is let through with a systemMessage, never silently. It counts what is committed
before the command starts: a commit made in the same command is seen by the push door.

Exit codes (Claude Code PreToolUse contract): 0 allow, 2 block with stderr
shown to the agent. Anything unexpected inside the hook (bad JSON, the guard
missing) exits 0 with a stderr note: this hook must never wedge every Bash call.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shlex
import string
import subprocess
import sys
from datetime import datetime, timezone
from itertools import takewhile
from pathlib import Path

GUARD = Path(__file__).resolve().parent / "client-name-guard.py"

# `gh pr <write-subcommand>` anywhere in the command, including after `cd x &&`.
GH_PR_WRITE = re.compile(r"(?<![\w-])gh\s+pr\s+(create|comment|edit|review)\b")
# A body file larger than this is read only this far; a PR body is never near it.
MAX_READ = 2_000_000


def _load_guard():
    spec = importlib.util.spec_from_file_location("client_name_guard_pretool", GUARD)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PUNCT = set("();<>|&")
# A shell expansion or glob: the hook cannot evaluate it, so the path is unknown.
EXPANSION = set("$`*?")


def _token_streams(command: str) -> list:
    """Every way of reading the command into words; the caller unions them.

    NO SHELL STRUCTURE IS PARSED (PR #1138 RCA). Three review rounds each found one
    more construct (compound -F, newline, continuation, comment, subshell cd) that a
    segment parser read differently from bash; each fix exposed the next. So the hook
    never decides which segment a flag belongs to. It reads the command twice, as
    shlex words and as a naive whitespace split, and collects candidates from both:
    over-reading costs at most a false block, which the trailer clears; under-reading
    is the leak.
    """
    # A backslash-newline is no character at all to bash.
    text = command.replace("\\\r\n", "").replace("\\\n", "")
    streams = []
    lex = shlex.shlex(text, posix=True, punctuation_chars="();<>|&")
    lex.whitespace_split = True
    lex.commenters = ""  # a `#` comment must not swallow the next line's words
    try:
        streams.append(list(lex))
    except ValueError:
        pass  # an apostrophe in a heredoc body; the naive stream still runs
    naive = re.findall(r"[^\s;&|()<>]+|[;&|()<>]+", text)
    streams.append([t[1:-1] if len(t) > 1 and t[0] == t[-1] and t[0] in "'\"" else t
                    for t in naive])
    return streams


def _substitutions(text: str) -> list:
    """The body of every `$( ... )` and backtick span, with nested parens kept.

    PR #1185 round 3 minor 2: a `[^()]*` regex skipped any substitution holding
    a paren, so `$(awk '{print $(1)}' f)` was never read. Depth is counted here,
    quotes are not: an unbalanced count runs to the end of the text, which
    over-reads, the safe side.
    """
    out = re.findall(r"`([^`]*)`", text)
    i = text.find("$(")
    while i != -1:
        depth, j = 1, i + 2
        while j < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[j], 0)
            j += 1
        out.append(text[i + 2:j - 1 if not depth else j])
        i = text.find("$(", i + 2)
    return out


def _unquote(v: str) -> str:
    """A naive-stream value keeps its quotes (`--body-file="b.md"`); shlex drops them.
    PR #1185 review, minor 2: when shlex failed, the quoted value was never a file."""
    return v[1:-1] if len(v) > 1 and v[0] == v[-1] and v[0] in "'\"" else v


def _is_punct(tok: str) -> bool:
    return bool(tok) and set(tok) <= PUNCT


def body_sources(command: str, cwd: str) -> tuple:
    """(paths to read, raw candidates skipped as unresolvable).

    Candidates, anywhere in the command: the word after -F or --body-file, and
    the glued forms --body-file=X, -FX and -F=X; every argument of `cat`
    (`--body "$(cat f)"` and backticks too) and every `$(< f)`, always. A bare
    `< f` only when a body comes from stdin (`-F -`): otherwise it feeds another
    command, and reading it blocked a clean body, including the redact-then-post
    chain the refusal recommends (PR #1185 review, minor 3). Gating `cat` the same
    way let `--body "$(cat f)"` through (round 2 blocker), so it is never gated.
    A relative candidate is tried against the session cwd and against
    every directory a `cd` in the command names (alone and chained in order).
    Whatever is a file is read.
    """
    raws, stdin_raws, cds = [], [], []
    for toks in _token_streams(command):
        cat = False
        for i, t in enumerate(toks):
            nxt = toks[i + 1] if i + 1 < len(toks) else ""
            if _is_punct(t):
                cat = False
                if t.endswith("<") and nxt and not _is_punct(nxt):
                    # `$(< f)` is a body read in place; a bare `< f` may feed anything.
                    (raws if "(" in t else stdin_raws).append(nxt.strip("`\"'"))
                continue
            if cat and not t.startswith("-"):
                raws.append(t.strip("`\"'"))
            if t in ("-F", "--body-file") and nxt and not _is_punct(nxt):
                raws.append(nxt)
            elif t.startswith("--body-file="):
                raws.append(_unquote(t.split("=", 1)[1]))
            elif t.startswith("-F") and len(t) > 2:
                # pflag's glued short form: -FX and -F=X (PR #1185 review, minor 2).
                raws.append(_unquote(t[2:].removeprefix("=")))
            elif t == "cd" and nxt and not _is_punct(nxt):
                cds.append(nxt)
            cat = cat or t.strip("`\"'$") == "cat"
    # Every word inside a command substitution, whatever reads it: `$(cat f)`,
    # `$(head f)`, `$(sed .. f)`, backticks. Naming readers one by one is the
    # construct-by-construct chase the RCA ended (PR #1185 round 2 blocker).
    text = command.replace("\\\r\n", "").replace("\\\n", "")
    quiet = []  # substitution words: tried, but a miss is no news (round 3 minor 3)
    for inner in _substitutions(text):
        for w in re.findall(r"[^\s;&|()<>]+", inner):
            w = w.strip("`\"'")
            if w and not w.startswith("-"):
                quiet.append(w)
    if "-" in raws:
        raws += stdin_raws
    loud = set(raws)
    raws += quiet

    base = Path(cwd or ".")
    dirs, chain = [base], base
    for d in cds:
        if any(c in d for c in EXPANSION):
            continue
        p = Path(d).expanduser()
        chain = p if p.is_absolute() else chain / p
        dirs += [chain, p if p.is_absolute() else base / p]

    found, skipped, seen = [], [], set()
    for raw in dict.fromkeys(raws):
        if raw in ("", "-"):
            continue
        if any(c in raw for c in EXPANSION):
            skipped.append(raw)
            continue
        q = Path(raw).expanduser()
        hits = [q] if q.is_absolute() else [d / q for d in dirs]
        hits = [h for h in hits if h.is_file()]
        if not hits and raw in loud:
            skipped.append(raw)
        for h in hits:
            key = h.resolve()
            if key not in seen:
                seen.add(key)
                found.append(h)
    return found, skipped


_ASSIGN = re.compile(r"^(?:([A-Za-z_]\w*)=(.*)|export)$", re.S)
# Where shlex cannot read the quotes: the words at the start of a command, not inside a text.
_CREATES = re.compile(r"(?:^|[;&|(\n])\s*(?:[A-Za-z_]\w*=\S*\s+)*gh\s+pr\s+(?:create|new)\b")
_HEREDOC = re.compile(r"(<<-?\s*(['\"]?)([A-Za-z_]\w*)\2[^\n]*\n).*?^[ \t]*\3[ \t]*$", re.S | re.M)


def _run(cwd, *argv):
    """Callers need a loud failure that names the command, never a status to parse."""
    done = subprocess.run(list(argv), cwd=cwd, capture_output=True, text=True, timeout=5)
    if done.returncode:
        raise RuntimeError(f"{argv[0]} {argv[1]}: {(done.stderr or '')[:150]}")
    return done.stdout.strip()


def _create_call(command, cwd):
    """Only a parsed gh pr create call is judged; text that mentions one stays free."""
    text = _HEREDOC.sub(lambda m: m.group(1), (command or "").replace("\\\r\n", "").replace("\\\n", ""))
    variables = {}

    def expand(word):
        return os.path.expanduser(string.Template(word).safe_substitute({**os.environ, **variables}))

    # shlex reads URL="$(gh pr create ...)" as one quoted word, so the second reading opens it.
    for reading in (text, text.replace('"$(', "$(").replace(')"', ")")):
        try:
            lex = shlex.shlex(reading, posix=True, punctuation_chars="();<>|&\n")
            lex.whitespace, lex.whitespace_split, lex.commenters = " \t\r", True, ""
            tokens = list(lex)
        except ValueError:
            return (None, []) if _CREATES.search(reading) else None
        folder, at_start = cwd or None, True
        for i, token in enumerate(tokens):
            if token and set(token) <= PUNCT | {"\n"}:
                at_start = True
            elif at_start and (match := _ASSIGN.match(token)):
                if match.group(1):
                    variables[match.group(1)] = match.group(2)
            elif at_start and token == "cd" and i + 1 < len(tokens):
                target = expand(tokens[i + 1])
                unread = target == "-" or any(c in target for c in "$`*")
                folder = None if unread or not (folder or os.path.isabs(target)) else os.path.join(folder or "", target)
                at_start = False
            elif token == "gh" and tokens[i + 1:i + 3] in (["pr", "create"], ["pr", "new"]):
                own = takewhile(lambda word: not word or not set(word) <= PUNCT | {"\n"}, tokens[i + 3:])
                parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
                for flags in (("-B", "--base"), ("-H", "--head"), ("-R", "--repo")):
                    parser.add_argument(*flags, default="")
                return folder, parser.parse_known_args([expand(word) for word in own])[0]
            else:
                at_start = False
    return None


def _judge(command, cwd, folder, args, known):
    """The count must use the PR branch and base, not the checkout; unreadable is unknown.
    `known` is filled on the way, so that the row of an uncounted PR still names it."""
    if folder is None or any("$" in value for value in (args.base, args.head, args.repo)):
        raise ValueError("the command's folder or branch could not be read")
    folder = _run(folder, "git", "rev-parse", "--show-toplevel")   # the counter looks for files at the root
    url = _run(folder, "git", "remote", "get-url", "origin")
    repo = known["repo"] = re.search(r"[:/]([^/:]+/[^/]+?)(?:\.git)?/?$", url).group(1).lower()
    if args.repo and repo != args.repo.lower():
        raise ValueError(f"this folder is not a checkout of {args.repo}")
    branch = known["branch"] = args.head.split(":", 1)[-1] or _run(folder, "git", "branch", "--show-current")
    head = known["head"] = _run(folder, "git", "rev-parse", "--verify", "-q", f"{branch or 'HEAD'}^{{commit}}")
    if args.base:
        base = f"origin/{args.base}"
    else:
        refs = _run(folder, "git", "for-each-ref",
                    "--format=%(if)%(symref)%(then)%(symref:short)%(else)%(refname:short)%(end)",
                    *(f"refs/remotes/origin/{name}" for name in ("HEAD", "main", "master")))
        if not refs:
            raise RuntimeError("no base branch on origin")
        base = refs.splitlines()[0]
    _run(folder, "git", "rev-parse", "--verify", "-q", base)
    spec = importlib.util.spec_from_file_location("change_size_pretool", GUARD.with_name("change-size.py"))
    counter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(counter)
    found, _ = body_sources(command, cwd)
    body = "\n".join([command] + [Path(path).read_text(errors="replace") for path in found])
    meta = {"createdAt": datetime.now(timezone.utc).isoformat(), "headRefName": branch, "body": body}
    verdict = counter.pr_door(Path(folder), base, meta, head=head)
    if verdict.get("answer") == "too-big":
        listed = _run(folder, "gh", "pr", "list", "--head", branch, "--state", "open", "--limit", "1",
                      "--json", "number", "-R", repo)
        if json.loads(listed):
            verdict["answer"] = "open"
    return {**verdict, "base": base}


def check_pr_size(command, cwd):
    """A PR that cannot be measured is let through with a note, never silently."""
    for key in [key for key in os.environ if key.startswith("GIT_")]:
        del os.environ[key]   # from a worktree git sets GIT_DIR, and another repo would be counted
    known = {}
    try:
        call = _create_call(command, cwd)
        if call is None:
            return 0, ""
        verdict = {**_judge(command, cwd, *call, known), **known}
    except (Exception, SystemExit) as exc:
        verdict = {**known, "answer": "unknown", "why": f"{type(exc).__name__}: {exc}"[:200]}
    answer = verdict.get("answer", "unknown")
    if answer in ("fits", "open"):
        return 0, ""
    why = verdict.get("why", "")
    try:
        path = Path.home() / ".config/kipi/pr-reviews/size-door.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        row = {"ts": datetime.now(timezone.utc).isoformat(), "door": "pr create", "why": why,
               **{key: verdict.get(key) for key in ("repo", "branch", "head", "answer", "lines")}}
        with path.open("a") as handle:
            handle.write(json.dumps(row) + "\n")
    except OSError:
        pass
    if answer == "too-big":
        largest = ", ".join(f"{path} ({n})" for path, n in (verdict.get("files") or [])[:5]) or "-"
        head, base = verdict["head"][:12], verdict["base"]
        return 2, (
            f"BLOCKED by the size door (ASK-4617): {verdict['branch']} is too big for a new PR: {why}, counted "
            f"against {base}. Largest: {largest}. Whoever opens it cuts it now, a draft too; the work stays in "
            f"{head}. For each part that works alone, with its tests: git checkout -b <part> {base}; "
            f"git checkout {head} -- <its files>; commit, push, open its PR. A part that stands on another part "
            f"names it with --base. A change that cannot be cut: a line 'Size-exception: <why, 30 characters or "
            f"more>' in the PR text; it is counted.")
    text = f"size door (ASK-4617): this PR was let through, not refused: {answer}, {why}"
    print(json.dumps({"systemMessage": text, "hookSpecificOutput": {
        "hookEventName": "PreToolUse", "additionalContext": text}}))   # stderr of an exit 0 is shown to nobody
    return 0, ""


def check_bash(command: str, cwd: str):
    """(exit code, stderr message) for one Bash command."""
    # Joined first, as bash does: `gh pr \<newline> create` is a gh pr write
    # (PR #1185 review, minor 1).
    if not GH_PR_WRITE.search((command or "").replace("\\\r\n", "").replace("\\\n", "")):
        return 0, ""
    guard = _load_guard()
    tokens = guard.load_tokens()
    if not tokens:
        return 0, ""
    texts, names = [command], ["the command text"]
    found, skipped = body_sources(command, cwd)
    for raw in skipped:
        # Never a block (PR #1138 RCA): blocking an unresolvable path refused
        # legitimate calls in round 1. Said, not silent.
        print(f"client-name-pretool: {raw!r} could not be resolved to a file and was "
              f"not checked", file=sys.stderr)
    for path in found:
        try:
            with open(path, "rb") as fh:
                texts.append(fh.read(MAX_READ).decode("utf-8", errors="replace"))
                names.append(str(path))
        except OSError:
            print(f"client-name-pretool: {path} could not be read and was not checked",
                  file=sys.stderr)
    joined = "\n".join(texts)
    if guard.bypass_reason(joined):
        return 0, ""
    n = len(guard.hits(joined, tokens))
    if not n:
        return 0, ""
    # Where, never what: the agent needs to know which
    # source to fix (PR #1185 review, minor 3: an over-read input was blamed on
    # "this gh pr text").
    # A path can itself carry a term (a folder named after the client): withheld then.
    where = [nm if not guard.hits(nm, tokens) else "a file whose path names a term (withheld)"
             for nm, t in zip(names, texts) if guard.hits(t, tokens)]
    return 2, (f"BLOCKED by client-name-pretool (ASK-7014): this gh pr call names "
               f"{n} client/deal term(s), found in: {'; '.join(where)}. Terms are not "
               f"printed. Find them with "
               f"`python3 {GUARD} --redact < <body-file>` and replace each with a "
               f"generic label. Intended (recorded permission): put "
               f"'client-name-guard-skip: <reason>' on its own line in the body.")


# An agent's write through any Linear connector (ASK-7016, ASK-6861). A plugin
# hook cannot do this: installed plugins are a cache subtree of the plugin only
# and cannot reach client-name-guard.py (PR #1129 round 1). exec_ticket_gate.py's
# hook, which is wired on every Linear tool, calls check_linear_comment() too, so
# this check runs wherever that one does. Which tools write, and which of their
# fields are prose, is linear_connector.py's answer for both: this file once matched
# `save_*` and `create_*` by itself, and the connector's rename switched it off.


def _load_connector():
    path = GUARD.parent / "linear_connector.py"
    spec = importlib.util.spec_from_file_location("linear_connector_pretool", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check_linear_comment(body: str):
    """(exit code, stderr message) for the text of one Linear comment or issue write."""
    guard = _load_guard()
    tokens = guard.load_tokens()
    if not tokens or guard.bypass_reason(body):
        return 0, ""
    n = len(guard.hits(body, tokens))
    if not n:
        return 0, ""
    return 2, (f"BLOCKED by client-name-pretool (ASK-7016): this Linear write names "
               f"{n} client/deal term(s). Terms are not printed. Replace each with a "
               f"generic label (`python3 {GUARD} --redact` shows where). Intended: put "
               f"'client-name-guard-skip: <reason>' on its own line in the comment.")


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    if not isinstance(event, dict):
        return 0
    tool = str(event.get("tool_name") or "")
    tin = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    try:
        if tool == "Bash":
            command, cwd = str(tin.get("command") or ""), str(event.get("cwd") or "")
            rc, msg = (0, "")
            if GUARD.is_file():
                rc, msg = check_bash(command, cwd)
            if rc == 0:
                rc, msg = check_pr_size(command, cwd)
        else:
            if not GUARD.is_file():
                return 0
            lc = _load_connector()
            if lc.kind(tool) in ("", "read"):
                return 0
            rc, msg = check_linear_comment(lc.prose(lc.linear_tool(tool), tin))
    except Exception as exc:  # noqa: BLE001 -- never wedge every Bash call
        print(f"client-name-pretool: internal error, allowed ({type(exc).__name__})",
              file=sys.stderr)
        return 0
    if msg:
        print(msg, file=sys.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main())
