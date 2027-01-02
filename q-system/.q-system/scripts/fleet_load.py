#!/usr/bin/env python3
"""fleet_load: build a headless job's lean launch from fleet-load-allowlist.json (ASK-4747, ASK-4756).

RULE-2026-11-13-E decided WHAT each job class loads; this is the one reader that turns
that file into launch arguments, so the worker does not keep a second copy of the list.

  settings   --job J --tree T [--guard-json S]   settings JSON for `claude -p --settings`:
             the guard set S (may be empty) plus enabledPlugins=false for every plugin
             the machine knows about whose name the job's row does not list, plus
             claudeMdExcludes for the row's instruction_excludes (ASK-6019). Prints
             nothing when there is nothing to pass, so the caller adds no --settings.
  mcp-config --job J                             the strict MCP config for --mcp-config.
  startup    --session SID --ticket T --record OUT [--job J]
             reads the run's own transcript, reports what loaded at start-up (skill
             count, deferred tool names, MCP servers) against the row's
             startup_ceiling, appends one row to OUT, and prints ONE alert line only
             for a metric newly over the ceiling or newly unread (the transcript
             carried no record of it), against the previous row. The line says
             "grew past its ceiling" for a real breach and "could not be read" for
             an unread count: an unread count is a read failure, not growth.

Exit 0 on success; 1 on a file it cannot read or parse (the caller logs it and falls
back to the full launch, which costs tokens and loses no gate); 2 on a row this code
cannot serve (an MCP server list it has no definitions for).

Why disable-the-rest and never force-enable the row: the worker runs in client trees
whose project settings may turn a fleet plugin off on purpose. Forcing it on would add
hooks that tree never ran. Turning the rest off can only remove what the job's row
says it does not use. Measured 2026-11-12 in a kipi-system tree (ASK-4756): 117,872
first-request tokens with the full set, 76,036 with this launch (76,166 re-measured
after the 2026-11-13 account sync).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ALLOW = Path(__file__).resolve().parent.parent / "fleet-load-allowlist.json"
STRICT_EMPTY = '{"mcpServers":{}}'


class Unservable(Exception):
    """A row this code cannot turn into launch arguments (exit 2). Not a LookupError:
    KeyError is one, and a missing job would then read as an unservable row."""


def config_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def user_scope_path(glob: str, cfg: Path) -> str:
    """Resolve a `~/.claude/...` allowlist entry against the CLI's config dir.

    Scar (PR #965 review, ASK-6069): expanduser() sent the exclude to $HOME/.claude,
    but a run under the failover login (ASK-6048) sets CLAUDE_CONFIG_DIR to another
    dir, so the CLI loaded <that dir>/CLAUDE.md and the exclude missed it, silently.
    `cfg` is config_dir(): CLAUDE_CONFIG_DIR when set, else ~/.claude.
    """
    if glob == "~/.claude" or glob.startswith("~/.claude/"):
        return str(cfg) + glob[len("~/.claude"):]
    return os.path.expanduser(glob)


def job_row(job: str, allow: Path = ALLOW) -> dict:
    return json.loads(allow.read_text())["jobs"][job]


def _load(p: Path) -> dict:
    # A missing file is "nothing installed there"; a present file that does not parse
    # is an error, never an empty set: an empty set would turn nothing off and pass.
    if not p.exists():
        return {}
    d = json.loads(p.read_text())
    if not isinstance(d, dict):
        raise ValueError(f"{p}: not a JSON object")
    return d


def known_plugins(tree: Path, cfg: Path) -> set[str]:
    """Every plugin id (name@marketplace) the CLI could load for a session in `tree`.

    Four sources, each seen in `claude plugin list --json` on 2026-11-12/13: the install
    records, the enabledPlugins keys of the user and tree settings, a skills-dir plugin
    (a ~/.claude/skills/<dir> holding .claude-plugin/plugin.json, listed as
    <name>@skills-dir), and an account-synced plugin (<name>@synced). The CLI itself is not called: the worker's test suites stub
    `claude` on PATH, and a stray stub call would record argv and commit.
    """
    ids = set(_load(cfg / "plugins" / "installed_plugins.json").get("plugins", {}))
    # Both user files and both tree files: the CLI reads all four (PR #792 review, minor).
    for s in (cfg / "settings.json", cfg / "settings.local.json",
              tree / ".claude" / "settings.json", tree / ".claude" / "settings.local.json"):
        ids |= set(_load(s).get("enabledPlugins", {}) or {})
    skills = cfg / "skills"
    if skills.is_dir():
        for pj in sorted(skills.glob("*/.claude-plugin/plugin.json")):
            name = _load(pj).get("name") or pj.parent.parent.name
            ids.add(f"{name}@skills-dir")
    # Account-synced plugins (<name>@synced, scope "synced"): pushed by an account sync
    # under plugins/synced/<account>/<dir>/. Four appeared on 2026-11-13 between two
    # measurements ten minutes apart and took the lean listing from 106 skills to 164;
    # the start-up ratchet is what caught it. A fifth source would show up the same way.
    synced = cfg / "plugins" / "synced"
    if synced.is_dir():
        for pj in sorted(synced.glob("*/*/.claude-plugin/plugin.json")):
            name = _load(pj).get("name") or pj.parent.parent.name
            ids.add(f"{name}@synced")
    return ids


def lean_settings(job: str, tree: Path, guard_json: str, cfg: Path, allow: Path = ALLOW) -> str:
    row = job_row(job, allow)
    keep = set(row["plugins"])
    off = {i: False for i in sorted(known_plugins(tree, cfg)) if i.split("@", 1)[0] not in keep}
    doc = json.loads(guard_json) if guard_json.strip() else {}
    if off:
        doc["enabledPlugins"] = {**(doc.get("enabledPlugins") or {}), **off}
    # Instruction files this job never acts on (ASK-6019). Rule files cannot be
    # narrowed in place: apply_claude_changes.py refuses every frontmatter change and
    # every body cut, and a `paths:` scope is per file read, not per run type, so it
    # would also change what the founder's sessions load. claudeMdExcludes on this
    # job's own launch is the one lever that cuts the worker and nothing else.
    # Measured 2026-11-30: it drops user and project rule files; auto-memory stays.
    # `~` is expanded here, not left to the CLI: the one user-scope entry
    # (~/.claude/CLAUDE.md, ASK-6055) must match the absolute path the CLI loads, and
    # the measured proof used the expanded form.
    excl = [user_scope_path(e["glob"], cfg) for e in row.get("instruction_excludes") or []]
    if excl:
        doc["claudeMdExcludes"] = list(doc.get("claudeMdExcludes") or []) + excl
    # Auto-memory index (ASK-6069): the CLI loads <config dir>/projects/<repo>/memory/
    # MEMORY.md into every first request (14.9k chars, ~6.8k tokens measured 2026-11-30).
    # autoMemoryEnabled is the supported key; --settings outranks the tree's own
    # settings.json, which sets it true (measured: the key in --settings dropped
    # MEMORY.md from the transcript). A missing row key leaves the CLI default alone.
    if row.get("auto_memory") is False:
        doc["autoMemoryEnabled"] = False
    # The job's own permission mode (ASK-7964), beside the guard's deny list. Without it the
    # run takes the tree's defaultMode, so a change made for interactive sessions reached it.
    if row.get("permission_mode"):
        doc["permissions"] = {**(doc.get("permissions") or {}), "defaultMode": row["permission_mode"]}
    return json.dumps(doc) if doc else ""


def mcp_config(job: str, allow: Path = ALLOW) -> str:
    row = job_row(job, allow)
    if not row.get("strict_mcp"):
        return ""
    if row.get("mcp_servers"):
        # The file names servers but holds no definitions; serving them needs code.
        raise Unservable(f"{job}: mcp_servers {row['mcp_servers']} named, but fleet_load has no definitions for them")
    return STRICT_EMPTY


def startup_counts(transcript: Path) -> dict:
    """What the session loaded before its first request, from its attachment records.
    A count whose record the transcript did not carry is None (unread), never 0."""
    out = {"skills": None, "skill_listing_chars": None, "deferred_tools": None, "mcp_servers": None}
    # None until a record that lists MCP servers is read. Seeded at 0 it passed the
    # tightest ceiling (0) on a transcript that carried nothing (PR #796 review, minor 3).
    servers: set[str] | None = None
    for line in transcript.read_text().splitlines():
        try:
            a = json.loads(line).get("attachment") or {}
        except (ValueError, AttributeError):
            continue
        t = a.get("type")
        if t == "skill_listing" and out["skills"] is None:
            out["skills"] = a.get("skillCount", len(a.get("names") or []))
            out["skill_listing_chars"] = len(a.get("content") or "")
        elif t == "deferred_tools_delta" and out["deferred_tools"] is None:
            out["deferred_tools"] = len(a.get("addedNames") or [])
            servers = set() if servers is None else servers
            for k in ("pendingMcpServers", "needsAuthMcpServers", "failedMcpServers"):
                # The CLI writes failed entries as {"name", "errorCode", "error"} objects; set()
                # on them raised TypeError and lost the whole row (14 of 400 transcripts, 2026-11-13).
                servers |= {v.get("name") if isinstance(v, dict) else v for v in a.get(k) or []}
            servers |= {n.split("__")[1] for n in a.get("addedNames") or [] if n.startswith("mcp__") and n.count("__") >= 2}
        elif t == "mcp_instructions_delta":
            servers = (set() if servers is None else servers) | set(a.get("addedNames") or [])
    out["mcp_servers"] = None if servers is None else len(servers)
    return out


def over_ceiling(counts: dict, ceiling: dict) -> list[str]:
    # A count the transcript did not carry is reported as unread, never as zero:
    # a zero would pass every ceiling (ASK-4756, "silence is not a clean zero").
    over = []
    for k in ("skills", "deferred_tools", "mcp_servers"):
        if k not in ceiling:
            continue
        v = counts.get(k)
        if v is None:
            over.append(f"{k} unread")
        elif v > ceiling[k]:
            over.append(f"{k} {v} > {ceiling[k]}")
    return over


def _breach(entry: str) -> tuple[str, str]:
    """("skills", "unread") or ("skills", "over"): an unread count and a real breach of
    the same metric are different states, so one never latches the other (PR #792
    review round 3)."""
    parts = entry.split()
    return (parts[0], "unread" if parts[1:] == ["unread"] else "over")


def startup(session: str, ticket: str, record: Path, cfg: Path, job: str = "worker", allow: Path = ALLOW) -> str:
    hits = sorted((cfg / "projects").glob(f"*/{session}.jsonl"))
    if not hits:
        return ""  # no transcript, no row: same rule as run_tokens.py --record
    counts = startup_counts(hits[0])
    over = over_ceiling(counts, job_row(job, allow).get("startup_ceiling") or {})
    # The latch is the SET of metrics over, read back from this file's last row (this
    # function is the file's reader as well as its writer). A boolean latch let a run
    # already over on skills hide a later MCP server breach (PR #792 review round 2).
    prev_over: set[tuple[str, str]] = set()
    if record.exists():
        rows = [ln for ln in record.read_text().splitlines() if ln.strip()]
        if rows:
            try:
                prev_over = {_breach(o) for o in json.loads(rows[-1]).get("over") or []}
            except (ValueError, AttributeError, IndexError):
                prev_over = set()
    row = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "job": job,
           "ticket": ticket, "session": session, **counts, "over": over}
    record.parent.mkdir(parents=True, exist_ok=True)
    with record.open("a") as f:
        f.write(json.dumps(row) + "\n")
    new = [o for o in over if _breach(o) not in prev_over]
    if not new:  # alert on the state change, once per newly breached metric (founder-notifications.md)
        return ""
    # Two states, two sentences. One sentence for both filed a transcript the ratchet
    # could not read as a token regression in Sana's queue (PR #796 review, minor 1).
    grew = [o for o in new if _breach(o)[1] == "over"]
    unread = [o for o in new if _breach(o)[1] == "unread"]
    said = ([f"grew past its ceiling on {ticket}: {'; '.join(grew)}"] if grew else []) + \
           ([f"could not be read on {ticket}: {'; '.join(unread)}"] if unread else [])
    return f"{job} start-up {' | '.join(said)} (fleet-load-allowlist.json {job}.startup_ceiling, ASK-4756)"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("settings"); s.add_argument("--job", required=True); s.add_argument("--tree", required=True)
    s.add_argument("--guard-json", default="")
    m = sub.add_parser("mcp-config"); m.add_argument("--job", required=True)
    u = sub.add_parser("startup"); u.add_argument("--session", required=True); u.add_argument("--ticket", default="")
    u.add_argument("--record", required=True); u.add_argument("--job", default="worker")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "settings":
            out = lean_settings(a.job, Path(a.tree), a.guard_json, config_dir())
        elif a.cmd == "mcp-config":
            out = mcp_config(a.job)
        else:
            out = startup(a.session, a.ticket, Path(a.record), config_dir(), a.job)
    except Unservable as e:
        print(f"fleet_load: {e}", file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"fleet_load: {a.cmd}: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    if out:
        print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
