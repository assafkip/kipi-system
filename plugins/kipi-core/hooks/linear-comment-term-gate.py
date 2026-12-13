#!/usr/bin/env python3
"""PreToolUse gate: an agent's Linear comment may not name a client or deal (ASK-7002).

Scar, 2026-12-12: a prospect's deal slug, a person's name, went into a Linear
comment an agent posted through mcp__linear__save_comment. Nothing on that path
looked at the text. The commit-msg guard only sees commits.

ONE AUTHORITY. The terms, the boundary rule and the bypass trailer all come from
q-system/.q-system/scripts/client-name-guard.py, loaded by path from the same
clone this plugin runs from (the marketplace clone is a kipi-system clone). A
second copy of the term logic here would drift from the commit gate.

Exit codes (Claude Code hook contract): 0 allow, 2 block with stderr shown to
the agent. Anything this hook cannot do (no guard file, guard fails to load, no
token list on this machine) is 0 with a stderr note: a hook that fails closed on
a missing file blocks every Linear comment fleet-wide for nothing.

Bypass: a line `client-name-guard-skip: <reason>` at column 0 in the comment,
the same trailer the commit gate reads. For deal work where naming the client is
the point.
"""
import importlib.util
import json
import os
import sys
from pathlib import Path

GUARD = Path(os.environ.get("KIPI_CLIENT_NAME_GUARD") or (
    Path(__file__).resolve().parents[3]
    / "q-system" / ".q-system" / "scripts" / "client-name-guard.py"))


def load_guard():
    spec = importlib.util.spec_from_file_location("kipi_client_name_guard", GUARD)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return 0
    if not str(data.get("tool_name") or "").endswith("save_comment"):
        return 0
    body = (data.get("tool_input") or {}).get("body") or ""
    if not isinstance(body, str) or not body.strip():
        return 0
    if not GUARD.is_file():
        print(f"linear-comment-term-gate: no guard at {GUARD}; not checked", file=sys.stderr)
        return 0
    try:
        guard = load_guard()
        tokens = guard.load_tokens()
        if not tokens or guard.bypass_reason(body):
            return 0
        found = guard.hits(body, tokens)
    except Exception as exc:  # a broken guard must not stop every comment
        print(f"linear-comment-term-gate: guard failed ({type(exc).__name__}); not checked",
              file=sys.stderr)
        return 0
    if not found:
        return 0
    print(f"BLOCK: this Linear comment names {len(found)} client or deal term(s): "
          f"{', '.join(found)}.\n"
          "  fix   : use a generic label (a prospect, the client) and post again\n"
          "  intend: put 'client-name-guard-skip: <reason>' on its OWN LINE in the comment",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
