#!/usr/bin/env python3
"""Paired test for client-name-pretool.py (ASK-7014).

Driven the way Claude Code drives it: a PreToolUse event as JSON on stdin, exit
code and stderr read back. A real HOME in a temp dir holds a SYNTHETIC token,
because the guard reads its list from Path.home(). Nothing here names a real
client: this repo is public.

NEGATIVE SELF-TEST:
    test-client-name-pretool.py --against /path/to/other/hook.py
Against a hook that allows everything (or none at all), the REGRESSION cases
must FAIL.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOOK = HERE.parent / "client-name-pretool.py"
GUARD = HERE.parent / "client-name-guard.py"
CONNECTOR = HERE.parent / "linear_connector.py"
CLIENT = "Zorptech"   # synthetic

results = []


def record(name, ok, detail=""):
    results.append((name, ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" -- {detail}" if detail else ""))


def setup(tmp, hook):
    """A home with the token list, and the hook beside a copy of the guard,
    the layout the dispatch checkout has."""
    home = Path(tmp) / "home"
    (home / ".config" / "kipi").mkdir(parents=True)
    (home / ".config" / "kipi" / "client-tokens").write_text(f"{CLIENT}\n")
    scripts = Path(tmp) / "scripts"
    scripts.mkdir()
    shutil.copy2(hook, scripts / "client-name-pretool.py")
    shutil.copy2(GUARD, scripts / "client-name-guard.py")
    shutil.copy2(CONNECTOR, scripts / "linear_connector.py")
    return home, scripts / "client-name-pretool.py"


def run(hook, home, event):
    env = dict(os.environ, HOME=str(home))
    p = subprocess.run([sys.executable, "-I", str(hook)], input=json.dumps(event),
                       capture_output=True, text=True, env=env, timeout=60)
    return p.returncode, p.stderr


def bash(cmd, cwd="/"):
    return {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": cwd}


def main(hook):
    print(f"client-name-pretool self-test against: {hook}\n")
    with tempfile.TemporaryDirectory() as tmp:
        home, h = setup(tmp, hook)
        body = Path(tmp) / "body.md"

        rc, err = run(h, home, bash(f'gh pr create --title "fix" --body "about {CLIENT} rollout"'))
        record("REGRESSION: inline --body naming a client BLOCKS (exit 2)",
               rc == 2 and "1 client/deal term" in err, f"rc={rc}")
        record("the refusal never prints the term", CLIENT.lower() not in err.lower())

        body.write_text(f"## Summary\nShips the {CLIENT} fix.\n")
        rc, _ = run(h, home, bash(f"cd /x && gh pr create --body-file {body}"))
        record("REGRESSION: --body-file naming a client BLOCKS", rc == 2, f"rc={rc}")
        rc, _ = run(h, home, bash(f"gh pr comment 12 -F {body}"))
        record("REGRESSION: -F on gh pr comment BLOCKS", rc == 2, f"rc={rc}")
        rc, _ = run(h, home, bash("gh pr edit 12 --body-file=body.md", cwd=tmp))
        record("REGRESSION: --body-file=relative resolves against cwd and BLOCKS",
               rc == 2, f"rc={rc}")

        heredoc = f"gh pr create --body \"$(cat <<'EOF'\nfixes {CLIENT}\nEOF\n)\""
        rc, _ = run(h, home, bash(heredoc))
        record("REGRESSION: heredoc body BLOCKS", rc == 2, f"rc={rc}")

        body.write_text("## Summary\nShips the generic fix.\n")
        rc, _ = run(h, home, bash(f"gh pr create --body-file {body}"))
        record("a clean body file passes", rc == 0, f"rc={rc}")
        rc, err = run(h, home, bash("gh pr create --body-file /nonexistent/b.md"))
        # PR #1138 RCA: never block on a path the hook cannot read (gh fails on it
        # anyway); say it on stderr instead.
        record("an unreadable body file is allowed, with a stderr note",
               rc == 0 and "not checked" in err, f"rc={rc}")

        rc, _ = run(h, home, bash(f"echo {CLIENT} > notes.txt"))
        record("a command that writes no PR text is not read", rc == 0, f"rc={rc}")
        rc, _ = run(h, home, bash(f"gh pr view 12 --json body | grep {CLIENT}"))
        record("a read-only gh pr call is not read", rc == 0, f"rc={rc}")

        body.write_text(f"Case study.\nclient-name-guard-skip: permission recorded\n{CLIENT}\n")
        rc, _ = run(h, home, bash(f"gh pr create --body-file {body}"))
        record("the column-0 bypass trailer in the body allows", rc == 0, f"rc={rc}")
        body.write_text(f"Docs: use  client-name-guard-skip to bypass. {CLIENT}\n")
        rc, _ = run(h, home, bash(f"gh pr create --body-file {body}"))
        record("a mention of the trailer is not a bypass", rc == 2, f"rc={rc}")

        # PR #1138 round 1.
        rc, _ = run(h, home, bash(f'grep -F needle /nonexistent && gh pr create --body "ok"'))
        record("an unrelated -F in the same compound is not a body file", rc == 0, f"rc={rc}")
        rc, _ = run(h, home, bash('gh pr create --body-file "$BODY"'))
        record("a shell-variable body path is skipped, not blocked", rc == 0, f"rc={rc}")
        sub = Path(tmp) / "sub"
        sub.mkdir()
        (sub / "b.md").write_text(f"about {CLIENT}\n")
        (Path(tmp) / "b.md").write_text("clean\n")
        rc, _ = run(h, home, bash("cd sub && gh pr create --body-file b.md", cwd=tmp))
        record("REGRESSION: a relative body file resolves after cd and BLOCKS", rc == 2, f"rc={rc}")
        rc, _ = run(h, home, bash(f"gh pr create --body-file - < {sub / 'b.md'}"))
        record("REGRESSION: -F - with a < redirect BLOCKS", rc == 2, f"rc={rc}")
        rc, _ = run(h, home, bash(f"cat {sub / 'b.md'} | gh pr comment 3 -F -"))
        record("REGRESSION: cat file | gh pr comment -F - BLOCKS", rc == 2, f"rc={rc}")

        # PR #1138 round 2.
        rc, _ = run(h, home, bash("cd sub\ngh pr create --body-file b.md", cwd=tmp))
        record("REGRESSION: a cd on its own line is honoured and the body BLOCKS", rc == 2, f"rc={rc}")
        rc, _ = run(h, home, bash('grep -F x /nonexistent\ngh pr create --body "ok"'))
        record("an unrelated -F on another line is not a body file", rc == 0, f"rc={rc}")
        rc, _ = run(h, home, bash('cd "$REPO" && gh pr create --body-file b.md', cwd=tmp))
        record("a relative body after cd through a variable is skipped, not blocked", rc == 0, f"rc={rc}")

        rc, _ = run(h, home, bash("(cd sub && gh pr create --body-file b.md)", cwd=tmp))
        record("REGRESSION: a cd inside a subshell is honoured and the body BLOCKS", rc == 2, f"rc={rc}")
        # CONSTRUCT TABLE (PR #1140 successor, the RCA's action item). Three rounds
        # each found one more shell construct a segment parser misread; the hook now
        # parses no structure. Each row is a construct class, the body file names
        # the client, and the hook must BLOCK.
        deep = sub / "deeper"
        deep.mkdir()
        (deep / "d.md").write_text(f"about {CLIENT}\n")
        table = [
            ("backslash line continuation", "gh pr create \\\n  --body-file sub/b.md"),
            ("continuation inside the flag pair", "gh pr create --body-file \\\n sub/b.md"),
            ("comment line before the gh line", "cd sub # go there\ngh pr create --body-file b.md"),
            ("trailing comment on the gh line", "gh pr create --body-file sub/b.md # ship it"),
            ("subshell cd", "(cd sub && gh pr create --body-file b.md)"),
            ("newline-separated cd", "cd sub\ngh pr create --body-file b.md"),
            ("chained cds", "cd sub && cd deeper && gh pr create -F d.md"),
            ("heredoc with an apostrophe beside a body file",
             "cat > /dev/null <<'EOF'\ndon't parse me\nEOF\ngh pr create --body-file sub/b.md"),
            ("unbalanced quote elsewhere", "echo it's && gh pr create --body-file sub/b.md"),
            ("--body-file= form after cd", "cd sub; gh pr edit 3 --body-file=b.md"),
            ("-F - from a < redirect after cd", "cd sub && gh pr comment 3 -F - < b.md"),
            ("cat pipe after cd", "cd sub && cat b.md | gh pr comment 3 -F -"),
        ]
        table += [  # PR #1185 review, minors 1 and 2.
            ("continuation inside the gh pr phrase", "gh pr \\\n create --body-file sub/b.md"),
            ("quoted --body-file= with an apostrophe elsewhere",
             "echo it's && gh pr create --body-file=\"sub/b.md\""),
            ("glued -FX", "gh pr comment 3 -Fsub/b.md"),
            ("glued -F=X", "gh pr comment 3 -F=sub/b.md"),
            # PR #1185 round 2 blocker: a body read in place by command substitution.
            ("--body \"$(cat f)\"", "gh pr create --body \"$(cat sub/b.md)\""),
            ("--body with backtick cat", "gh pr create --body \"`cat sub/b.md`\""),
            ("--body \"$(< f)\"", "gh pr create --body \"$(< sub/b.md)\""),
            ("$(cat f) beside an apostrophe", "echo it's; gh pr comment 3 --body \"$(cat sub/b.md)\""),
            ("any reader in a substitution: head", "gh pr create --body \"$(head -50 sub/b.md)\""),
            ("any reader in a substitution: sed", "gh pr edit 3 --body \"$(sed -n 1,9p sub/b.md)\""),
            # PR #1185 round 3 minor 2: a paren inside the substitution.
            ("a substitution holding a paren", "gh pr create --body \"$(awk '{print $(1)}' sub/b.md)\""),
            ("a nested substitution", "gh pr create --body \"$(head -n \"$(echo 5)\" sub/b.md)\""),
        ]
        for name, cmd in table:
            rc, err = run(h, home, bash(cmd, cwd=tmp))
            record(f"REGRESSION construct: {name} BLOCKS", rc == 2, f"rc={rc} {err.strip()[:120]}")

        # PR #1185 review, minor 3: an input to another command is not the body.
        (Path(tmp) / "clean.md").write_text("generic fix\n")
        rc, err = run(h, home, bash(
            f"python3 redact.py < sub/b.md > /dev/null && gh pr create --body-file clean.md", cwd=tmp))
        record("a < input to another command does not block a clean body file", rc == 0,
               f"rc={rc} {err.strip()[:120]}")
        rc, err = run(h, home, bash("cat sub/b.md | gh pr comment 3 -F -", cwd=tmp))
        record("a refusal names where the term was found (a path, never the term)",
               rc == 2 and "sub/b.md" in err and CLIENT.lower() not in err.lower(), f"rc={rc}")

        # PR #1185 round 3 minor 3: a substitution's command words are not body
        # files that failed to resolve, so a clean call prints no such note.
        rc, err = run(h, home, bash('gh pr create --body "$(git log -1 --format=%s HEAD)"', cwd=tmp))
        record("substitution words that are not files print no 'not checked' note",
               rc == 0 and "not checked" not in err, f"rc={rc} {err.strip()[:120]}")

        named = Path(tmp) / CLIENT.lower()
        named.mkdir()
        (named / "b.md").write_text(f"about {CLIENT}\n")
        rc, err = run(h, home, bash(f"gh pr create --body-file {named / 'b.md'}"))
        record("a body path that names the client is withheld from the refusal",
               rc == 2 and CLIENT.lower() not in err.lower() and "withheld" in err, f"rc={rc}")
        # ASK-7016: an agent's Linear comment through an MCP server.
        def lin(body, tool="mcp__linear__save_comment"):
            return {"tool_name": tool, "tool_input": {"issueId": "ASK-1", "body": body}}
        rc, err = run(h, home, lin(f"Triage: the {CLIENT} deal is stale."))
        record("REGRESSION: a Linear comment naming a client BLOCKS (exit 2)",
               rc == 2 and "Linear write names 1" in err, f"rc={rc}")
        record("the Linear refusal never prints the term", CLIENT.lower() not in err.lower())
        rc, _ = run(h, home, lin(f"about {CLIENT}", tool="mcp__claude_ai_Linear__save_comment"))
        record("REGRESSION: another Linear MCP server's save_comment BLOCKS", rc == 2, f"rc={rc}")
        rc, _ = run(h, home, lin("Triage: the deal is stale."))
        record("a clean Linear comment passes", rc == 0, f"rc={rc}")
        rc, _ = run(h, home, lin(f"case\nclient-name-guard-skip: permission recorded\n{CLIENT}"))
        record("the trailer in a Linear comment allows", rc == 0, f"rc={rc}")
        # PR #1190 review: save_issue writes a title and description to the same
        # permanent surface.
        def issue(**fields):
            return {"tool_name": "mcp__linear__save_issue", "tool_input": dict(team="ASK", **fields)}
        rc, _ = run(h, home, issue(title=f"Ship the {CLIENT} fix"))
        record("REGRESSION: a Linear issue title naming a client BLOCKS", rc == 2, f"rc={rc}")
        rc, err = run(h, home, issue(title="x", description=f"Context: {CLIENT}."))
        record("REGRESSION: a Linear issue description naming a client BLOCKS",
               rc == 2 and CLIENT.lower() not in err.lower(), f"rc={rc}")
        rc, _ = run(h, home, issue(id="ASK-1", patch={"old": "a", "new": f"b {CLIENT}"}))
        record("REGRESSION: a description patch naming a client BLOCKS", rc == 2, f"rc={rc}")
        rc, _ = run(h, home, issue(title="Ship the fix", description="Context: generic."))
        record("a clean Linear issue passes", rc == 0, f"rc={rc}")
        rc, _ = run(h, home, issue(title="x", description=f"case\nclient-name-guard-skip: recorded\n{CLIENT}"))
        record("the trailer in a Linear issue description allows", rc == 0, f"rc={rc}")

        # PR #1190 round 2: the class, not one more tool. Every Linear prose write.
        for tool, fields in [
            ("mcp__linear__save_project", {"name": f"{CLIENT} rollout"}),
            ("mcp__linear__save_project", {"name": "p", "summary": f"for {CLIENT}"}),
            ("mcp__linear__save_document", {"title": "d", "content": f"notes on {CLIENT}"}),
            ("mcp__linear__save_status_update", {"body": f"{CLIENT} is on track"}),
            ("mcp__linear__save_milestone", {"name": "m", "description": f"{CLIENT} cut"}),
            ("mcp__claude_ai_Linear__create_attachment", {"title": f"{CLIENT} export"}),
            # The connector's names since 2026-12-22 (ASK-6861).
            ("mcp__linear__CreateIssue", {"title": f"{CLIENT} rollout"}),
            ("mcp__linear__PostComment", {"body": f"notes on {CLIENT}"}),
        ]:
            rc, _ = run(h, home, {"tool_name": tool, "tool_input": fields})
            record(f"REGRESSION: {tool.rsplit('__', 1)[1]} {sorted(fields)} naming a client BLOCKS",
                   rc == 2, f"rc={rc}")
        rc, _ = run(h, home, {"tool_name": "mcp__linear__save_issue_label",
                              "tool_input": {"name": f"client:{CLIENT}"}})
        record("a Linear label write is not checked (a label is a name, not prose)", rc == 0, f"rc={rc}")

        rc, _ = run(h, home, lin(f"about {CLIENT}", tool="mcp__linear__get_issue"))
        record("a Linear read tool is not checked", rc == 0, f"rc={rc}")

        rc, _ = run(h, home, {"tool_name": "Read", "tool_input": {"file_path": "/x"}})
        record("another tool is ignored", rc == 0, f"rc={rc}")
        env_rc = subprocess.run([sys.executable, "-I", str(h)], input="not json",
                                capture_output=True, text=True,
                                env=dict(os.environ, HOME=str(home))).returncode
        record("bad JSON never wedges the tool (exit 0)", env_rc == 0, f"rc={env_rc}")

    with tempfile.TemporaryDirectory() as tmp:
        # No token list: a clone that is not the founder's has nothing to protect.
        home = Path(tmp) / "home"
        home.mkdir()
        scripts = Path(tmp) / "scripts"
        scripts.mkdir()
        shutil.copy2(hook, scripts / "client-name-pretool.py")
        shutil.copy2(GUARD, scripts / "client-name-guard.py")
        shutil.copy2(CONNECTOR, scripts / "linear_connector.py")
        rc, _ = run(scripts / "client-name-pretool.py", home,
                    bash(f'gh pr create --body "about {CLIENT}"'))
        record("no token list: allowed", rc == 0, f"rc={rc}")

    with tempfile.TemporaryDirectory() as tmp:
        # A passage the store lists (ASK-7012). The text is made up.
        home, h = setup(tmp, hook)
        d = home / "projects/consulting/q-consult/private-store/kipi-system"
        d.mkdir(parents=True)
        (d / "passages.txt").write_text("nine quiet green doors behind the ladder\n")
        rc, err = run(h, home, bash('gh pr create --body "Nine quiet, green doors behind the ladder"'))
        record("a stored passage in PR text BLOCKS, and is not repeated",
               rc == 2 and "ladder" not in err, f"rc={rc}")
        rc, _ = run(h, home, bash('gh pr create --body "nine quiet doors"'))
        record("part of a stored passage in PR text passes", rc == 0, f"rc={rc}")

    failed = [n for n, ok in results if not ok]
    print()
    if failed:
        print(f"client-name-pretool self-test: {len(failed)} FAILED")
        return 1
    print(f"client-name-pretool self-test: all {len(results)} cases passed")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--against", type=Path, default=HOOK)
    sys.exit(main(ap.parse_args().against))
