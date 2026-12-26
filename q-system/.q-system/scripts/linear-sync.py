#!/usr/bin/env python3
"""Idempotent planner for Linear project/issue creation across the kipi fleet.

Pairs with q-system/output/plans/linear-sdlc-standard-2026-07-26.md (Part 2) and
its reproducer q-system/.q-system/scripts/test/test-linear-sync-idempotent.sh.

PLANNER *AND* CREATOR (ASK-113, updated 2026-07-26). This file used to say it
could not reach Linear: there was no API key, so Linear was reachable only
through the MCP server, which the agent has and a subprocess does not. That was
true of the credentials, never of the design -- verified while reading two other
Linear agent orchestrators, both of which simply use an API key. A key now lives
at ~/.config/kipi/linear-api-key (0600), so the whole flow runs headless:

    remote -> plan -> create --apply   (and `record` for the MCP path)

The MCP path still works and is still correct when an agent is already in
session. `create` is what makes the rollout a script instead of one repo per
agent session.

The deterministic half is still the part that decides WHAT to create and the part
that remembers what was created; `create` adds the network call under the same
two guards.

WHY THE DEDUP KEY IS LOAD-BEARING: nothing in this file can take back what it
creates. Its GraphQL mutations create and update, never delete or archive, and
test_linear_sync_permanence.py derives that set from this source instead of
trusting this sentence. The one exception it allows by name is issueRemoveLabel:
a single-label detach on an issue that stays, which removes no object. A duplicate it mints stays until a person removes it
outside this flow. So there are two independent guards, and the remote one is
the truth:

    1. ledger guard  - fast, local, q-system/output/linear-ledger.jsonl
    2. remote guard  - authoritative, parses <!-- kipi-key: ... --> markers out of
                       the descriptions of issues that already exist in Linear

The ledger is a cache. It is *.jsonl, which lefthook's blocked-paths rule refuses
to commit, so it cannot travel with the repo. That is exactly why the remote guard
exists: a fresh clone, a wiped ledger, or a parallel session must not produce
duplicates.

(ASK-1249) This paragraph used to credit a PreToolUse guard with refusing Linear
deletes, and named a tool prefix that guard did not match (measured 2026-09-04).
Whether an agent is refused a delete is that guard's claim, held by its own
tests (ASK-1144). This file does not restate it, and the test above fails if it
tries.
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

QROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

# Exit codes are distinct so a test can tell a refusal from a crash.
EXIT_OK = 0
EXIT_USAGE = 1
EXIT_COLLISION = 3
# The write was already true when we got there: nothing was changed and nothing
# failed. Distinct from EXIT_OK because "I did it" and "someone else did it"
# lead to different reporting -- see cmd_unblock.
EXIT_NOOP = 4
# The creation gate said no (ASK-4205): an unregistered producer, a producer
# whose registry row has no consumer or no exit, or a plan that would land an
# issue with no project. Its own code so a caller can tell "refused on purpose"
# from a crash or a Linear outage, and log the reason it was given.
EXIT_REFUSED = 5
# back-in-progress found that a run after the put-back already looked and closed
# the ticket with no repo change. The worker may close the PR the ticket is Done
# for; it must not move the ticket or write another put-back comment.
EXIT_LOOKED = 12

VERIFIED_NO_REPO_CHANGE = "Verified with no repo change:"
BACK_IN_PROGRESS_MARKER = "Back to In Progress: PR "


# The registry key a plan from `plan` carries. One producer for this path today:
# the capability-map rollout (kipi linear plan, then kipi linear create).
CAPABILITY_PRODUCER = "linear-sync-capability"

# How long a writer waits for another process to finish ITS read-decide-write on
# the same issue. Two graphql calls at timeout=30 each is the whole of that
# critical section, so anything past this is a wedged holder rather than a busy
# one, and the caller is told to try again instead of writing blind.
LOCK_WAIT_SECONDS = 90

MARKER_RE = re.compile(r"<!--\s*kipi-key:\s*([^\s>]+)\s*-->")
PROJECT_SUFFIX = "__project__"


def ledger_path() -> str:
    """Single source for the ledger location. KIPI_LINEAR_LEDGER exists so the
    test suite never opens the live file (fable-discipline test isolation)."""
    return os.environ.get(
        "KIPI_LINEAR_LEDGER", os.path.join(QROOT, "output", "linear-ledger.jsonl")
    )


def slugify(text: str) -> str:
    """Lowercase, collapse every non-alphanumeric run to a single hyphen, trim.

    A '/' inside a capability name becomes '-', so a name can never forge the
    repo/capability separator and collide with a different repo's key.
    """
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


def make_key(repo: str, capability: str) -> str:
    return f"{slugify(repo)}/{slugify(capability)}"


def project_key(repo: str) -> str:
    return f"{slugify(repo)}/{PROJECT_SUFFIX}"


# --- ledger: one reader, one writer ------------------------------------------


def read_ledger() -> dict:
    """Return {key: record}. A malformed line is skipped, not fatal: the remote
    guard is the authority, so a corrupt cache degrades to 'slower', not 'wrong'."""
    path = ledger_path()
    out = {}
    if not os.path.exists(path):
        return out
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(rec, dict) and rec.get("key"):
                out[rec["key"]] = rec
    return out


def append_ledger(records: list) -> int:
    """The ONLY writer. Append-only by construction: opened 'a', never 're-written'.
    Re-appending a known key is harmless (read_ledger dedups by last-wins), which
    is why `record` is safe to re-run after a partial failure."""
    if not records:
        return 0
    path = ledger_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(path, "a", encoding="utf-8") as fh:
        for rec in records:
            rec.setdefault("created_at", now)
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return len(records)


# --- planning -----------------------------------------------------------------


def parse_remote(remote: dict) -> tuple:
    """Pull kipi-key markers out of the remote snapshot.

    Only a marker counts. Matching on title was considered and rejected: a title
    match would SKIP a create that is genuinely needed the moment a human edits a
    title, silently losing work. A false dedup is worse than a missed one, because
    the missed one is visible and the false one is not.
    """
    found = {}
    for issue in remote.get("issues") or []:
        m = MARKER_RE.search(issue.get("description") or "")
        if not m:
            continue
        found[m.group(1)] = {
            "linear_id": issue.get("id"),
            "identifier": issue.get("identifier"),
        }
    proj = remote.get("project")
    return found, proj


def build_issue(repo: str, cap: dict, index: int) -> dict:
    key = make_key(repo, cap["name"])
    cap_id = f"CAP-{index + 1:02d}"
    summary = (cap.get("summary") or "").strip()
    title = f"{cap_id} {cap['name']}"
    if summary:
        title = f"{title}: {summary}"
    if len(title) > 120:
        title = title[:117].rstrip() + "..."

    lines = [
        f"<!-- kipi-key: {key} -->",
        "",
        summary or "_No summary in the capability map._",
        "",
        "| Field | Value |",
        "| -- | -- |",
        f"| Repo | `{repo}` |",
        f"| Layer | {cap.get('layer', 'unclassified')} |",
        f"| Status claimed | {cap.get('status', 'UNKNOWN')} |",
        f"| Entry point | {cap.get('entry') or '_not recorded_'} |",
        f"| Trigger | {cap.get('trigger') or '_not recorded_'} |",
        f"| Depends on | {cap.get('depends') or '_nothing recorded_'} |",
        f"| Feeds | {cap.get('feeds') or '_nothing recorded_'} |",
        "",
        "## Evidence",
        "",
        cap.get("evidence") or "_No command proves this yet. That is the gap._",
        "",
        "## Definition of Done",
        "",
        "Per the fleet SDLC standard: the command and its real output pasted here,",
        "the reproducer green after being observed red, wiring proven end to end,",
        "and a commit naming this issue id.",
    ]
    return {
        "key": key,
        "title": title,
        "description": "\n".join(lines),
        "labels": _labels_for(cap),
        "state": _state_for(cap),
        "capability": cap.get("name"),
    }


def build_rollup(repo: str, rolled: list) -> dict:
    """One issue per repo carrying every UNWIRED engine, with the full list.

    Nothing is dropped: each script is named in the table with its line count and
    why it was flagged, so the rollup is a work-list rather than a summary that
    loses the detail.
    """
    key = f"{slugify(repo)}/unwired-engine-audit"
    rows = ["| Script | Lines | Why flagged |", "| -- | -- | -- |"]
    for cap in sorted(rolled, key=lambda c: c.get("entry") or ""):
        ev = cap.get("evidence") or ""
        lines = re.search(r"(\d+) lines", ev)
        rows.append(
            f"| `{cap.get('entry')}` | {lines.group(1) if lines else '?'} | "
            f"{'no test, no wiring reference' if 'NO test and NO wiring' in ev else ev[:60]} |"
        )
    # Pluralization is not cosmetic here: 10 of the 15 repos with work roll up to
    # exactly ONE engine, and a Linear issue cannot be deleted, so "found 1 Python
    # engines / 1 groomings for one call" would be permanent in most of the fleet.
    # Caught on the first live create (ASK-118), spillover sp-77c8f0e9.
    count = len(rolled)
    one = count == 1
    engines = "engine" if one else "engines"
    they_are = "it is" if one else "they are"
    the_scripts = "the script below is" if one else "every script below is"

    body = [
        f"<!-- kipi-key: {key} -->",
        "",
        f"`capability-map-gen.py` found **{count} Python {engines}** in `{repo}` "
        "with neither a paired test nor any reference on a wiring surface "
        "(settings.json, lefthook.yml, a hook, a command, the kipi CLI, or another script).",
        "",
        f"That does not prove {'it is' if one else 'they are'} dead. It proves nothing "
        f"in the repo *says* {they_are} alive, which is the same position a future "
        "reader is in.",
        "",
        "## The list",
        "",
        *rows,
        "",
        "## Definition of Ready",
        "",
        f"- **Outcome:** {the_scripts} either wired (and the wiring is visible), "
        "tested, or deleted. Nothing is left in the ambiguous middle.",
        "- **Check:** re-run the generator and confirm the UNWIRED count for this repo "
        "drops to 0:",
        "",
        "```bash",
        "python3 q-system/.q-system/scripts/capability-map-gen.py \\",
        f"  --root <repo> --repo {repo} --out /tmp/{slugify(repo)}.json",
        "```",
        "",
        "- **Not doing:** engines that ARE referenced but lack a test. That is a "
        "test-coverage issue, not a liveness one.",
    ]

    # The "why one issue and not N" rationale only means anything when N > 1.
    # At N=1 it read "Why this is one issue and not 1", which is nonsense.
    if not one:
        body += [
            "",
            f"## Why this is one issue and not {count}",
            "",
            "Wiring-or-deleting a repo's dead scripts is a single decision made once "
            "with the whole list in view. Split across "
            f"{count} issues it becomes {count} groomings for one call, and Linear "
            "issues cannot be deleted here, so each one is permanent.",
        ]

    body += ["", "Filed under ASK-113."]

    return {
        "key": key,
        "title": f"Audit {count} unwired {engines} in {repo}",
        "description": "\n".join(body),
        "labels": ["kind:capability", "unwired", "needs-evidence"],
        "state": "Backlog",
        "capability": "unwired engine audit",
    }


def _labels_for(cap: dict) -> list:
    """Only labels that actually exist in the workspace.

    Linear refuses an unresolved label name outright (it will not auto-create),
    and every label is another permanent object. `layer:*` was dropped on purpose:
    the layer is already in the issue's own field table AND in the capability map,
    which is what the overlap join reads. Seven more labels bought nothing.
    """
    labels = ["kind:capability"]
    status = str(cap.get("status") or "").upper()
    if status == "UNWIRED":
        labels.append("unwired")
    if status in ("NEEDS_WORK", "UNWIRED", "BROKEN"):
        labels.append("needs-evidence")
    return labels


def _state_for(cap: dict) -> str:
    """Map a claimed capability status onto a Linear workflow state.

    LIVE lands in Done ONLY when the map carries evidence. A LIVE claim with no
    command behind it is exactly the thing the triage pass is supposed to catch,
    so it lands in Todo with a needs-evidence label instead of being rubber-stamped.
    """
    status = str(cap.get("status") or "").upper()
    has_evidence = bool((cap.get("evidence") or "").strip())
    if status in ("LIVE", "DONE", "SHIPPED"):
        return "Done" if has_evidence else "Todo"
    if status in ("NEEDS_WORK", "DEGRADED", "PARTIAL", "BROKEN"):
        return "Todo"
    if status in ("PLANNED", "IDEA", "PROPOSED"):
        return "Backlog"
    return "Backlog"


# ---------------------------------------------------------------------------
# Direct creation over the Linear API
#
# Why this exists: queue-and-drain was built because a shell had no way to reach
# Linear, so capture was local and an agent session drained it. That constraint
# was a missing credential, not a law -- verified 2026-07-26 while reading two
# other Linear agent orchestrators, both of which simply use an API key. With a
# key, `create` closes the loop and the drain round trip is optional.
#
# The permanence rule still dominates every design choice below: this file has
# no delete or archive mutation (module docstring), so a duplicate it creates
# outlives the run that made it. Hence: refetch the remote
# guard immediately before writing, append the ledger after EVERY single create
# rather than at the end, and require --apply.

LINEAR_API_URL = os.environ.get("KIPI_LINEAR_API_URL", "https://api.linear.app/graphql")


class LinearAPIError(Exception):
    """A GraphQL call failed. Never swallowed: a failed create must stop the run."""


def linear_api_key() -> str:
    """The Sana key, then the founder key, from env or the gitignored files.

    Same convention as the Slack webhook and cockpit-token: 0600 files under
    ~/.config/kipi/, never in the repo, never in a committed config.
    KIPI_LINEAR_IDENTITY=founder is the explicit opt-out from the Sana token.
    """
    env = os.environ.get("KIPI_LINEAR_API_KEY")
    if env:
        return env.strip()
    sana_path = os.path.expanduser("~/.config/kipi/linear-sana-token")
    if (os.environ.get("KIPI_LINEAR_IDENTITY") != "founder"
            and os.path.isfile(sana_path)):
        with open(sana_path, encoding="utf-8") as fh:
            return fh.read().strip()
    path = os.path.expanduser("~/.config/kipi/linear-api-key")
    if not os.path.isfile(path):
        raise LinearAPIError(
            f"no Linear API key. Create one at https://linear.app/settings/api "
            f"then:\n  umask 077 && printf '%%s' '<key>' > {path}\n"
            "or export KIPI_LINEAR_API_KEY."
        )
    with open(path, encoding="utf-8") as fh:
        key = fh.read().strip()
    if not key:
        raise LinearAPIError(f"{path} is empty")
    return key


def graphql(query: str, variables: dict) -> dict:
    """One GraphQL call. Raises on transport OR on a GraphQL `errors` array.

    Linear returns HTTP 200 with an `errors` key for application-level failures,
    so checking the status code alone would read a failed create as a success and
    then append a ledger record for an object that does not exist.
    """
    import urllib.error
    import urllib.request

    body = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        LINEAR_API_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": linear_api_key(),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:400]
        raise LinearAPIError(f"HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise LinearAPIError(f"network: {exc.reason}") from exc
    if payload.get("errors"):
        raise LinearAPIError(json.dumps(payload["errors"])[:500])
    return payload.get("data") or {}


TEAM_QUERY = """
query($key: String!) {
  teams(filter: { key: { eq: $key } }) { nodes { id key name } }
}
"""

PROJECT_ISSUES_QUERY = """
query($projectId: ID!, $after: String) {
  issues(filter: { project: { id: { eq: $projectId } } }, first: 100, after: $after) {
    nodes { id identifier description state { id name type } team { id } }
    pageInfo { hasNextPage endCursor }
  }
}
"""

# One issue by its Linear id, INDEPENDENT of what project it currently sits in.
# A project-scoped listing is the wrong sole lookup for a standing rollup issue:
# moving it to another project is ordinary triage, and after the move the owning
# job could no longer find it, so it stopped updating it and reported an
# all-clear instead (PR #11 fourth review, finding 2). The ledger already holds
# the linear_id; this is how a caller uses it.
ISSUE_BY_ID_QUERY = """
query($id: String!) {
  issue(id: $id) { id identifier description state { id name type } team { id } }
}
"""

TEAM_PROJECTS_QUERY = """
query($teamId: String!) {
  team(id: $teamId) { projects(first: 250) { nodes { id name description } } }
}
"""

PROJECT_CREATE = """
mutation($input: ProjectCreateInput!) {
  projectCreate(input: $input) { success project { id name } }
}
"""

# linear-filer-lint-skip: AUTOMATED and currently unmarked. cmd_create bulk-files
# from a scanner-generated CAPABILITY-MAP.json, so a human triggers the run but
# nobody decides the N issues individually -- this SHOULD attach TRIAGE_LABEL.
# Captured as sp-1306aca4 rather than changed here: adding a label to four live
# filers is a behaviour change to production inflow, not a lint fix, and it earns
# its own issue. The marker is an address for that item, never an exemption.
ISSUE_CREATE = """
mutation($input: IssueCreateInput!) {
  issueCreate(input: $input) { success issue { id identifier } }
}
"""

# Rewrites an EXISTING issue rather than creating a second one. Needed by any
# caller whose issue is a standing rollup (fleet-health's cron/spillover
# findings): the dedup key is stable on purpose, so without an update the body
# freezes at the truth of the day it was filed and every later occurrence is
# swallowed by the "already exists" guard. Never used to change a kipi-key
# marker -- that would fork the identity the whole ledger is built on.
ISSUE_UPDATE = """
mutation($id: String!, $input: IssueUpdateInput!) {
  issueUpdate(id: $id, input: $input) { success issue { id identifier } }
}
"""

# Removes ONE label, server-side. The alternative -- reading labelIds and
# sending the survivors back through issueUpdate -- is a full-set overwrite that
# drops whatever another actor added between the read and the write. See
# cmd_unblock for why that window is routine on this board rather than rare.
ISSUE_REMOVE_LABEL = """
mutation($id: String!, $labelId: String!) {
  issueRemoveLabel(id: $id, labelId: $labelId) { success }
}
"""

TEAM_STATES_QUERY = """
query($teamId: String!) {
  team(id: $teamId) { states(first: 100) { nodes { id name type position } } }
}
"""

# Linear WorkflowState.type values that mean "this issue is off the board".
CLOSED_STATE_TYPES = ("completed", "canceled")

# Where a reopen lands, best first. `unstarted` is the team's Todo column: the
# issue is back on the board without falsely claiming someone is on it.
_REOPEN_TYPE_PREFERENCE = ("unstarted", "backlog", "triage")

_REOPEN_STATE_CACHE: dict = {}


def reopen_state_id(team_id: str) -> str:
    """The workflow state a CLOSED issue should be moved back to, or "".

    Needed because a standing rollup issue's identity is its kipi-key, so there
    is exactly one of them forever. Rewriting a Done issue's body leaves the
    finding invisible on the board while the run reports it as handled. State is
    what carries visibility; the body does not.

    Returns "" when the team exposes no reopenable state, so the caller can
    still write the body rather than failing the whole run over a missing column.
    """
    if team_id in _REOPEN_STATE_CACHE:
        return _REOPEN_STATE_CACHE[team_id]
    nodes = (
        ((graphql(TEAM_STATES_QUERY, {"teamId": team_id}).get("team") or {}).get("states") or {})
        .get("nodes")
        or []
    )
    chosen = ""
    for wanted in _REOPEN_TYPE_PREFERENCE:
        matches = [n for n in nodes if n.get("type") == wanted]
        if matches:
            chosen = sorted(matches, key=lambda n: n.get("position") or 0)[0]["id"]
            break
    _REOPEN_STATE_CACHE[team_id] = chosen
    return chosen


def fetch_remote_state(team_key: str, repo: str) -> tuple:
    """(team_id, project_or_None, {kipi-key: {...}}) straight from Linear.

    This is the AUTHORITATIVE duplicate guard, refetched at create time rather
    than trusted from the plan's `--remote` snapshot. A plan written an hour ago
    and applied now would otherwise recreate anything added in between, and
    those duplicates cannot be deleted.
    """
    teams = (graphql(TEAM_QUERY, {"key": team_key}).get("teams") or {}).get("nodes") or []
    if not teams:
        raise LinearAPIError(f"no team with key {team_key!r}")
    team_id = teams[0]["id"]

    projects = (
        ((graphql(TEAM_PROJECTS_QUERY, {"teamId": team_id}).get("team") or {}).get("projects") or {})
        .get("nodes")
        or []
    )
    pkey = project_key(repo)
    project = None
    for proj in projects:
        if MARKER_RE.search(proj.get("description") or "") and pkey in (
            MARKER_RE.findall(proj.get("description") or "")
        ):
            project = proj
            break
        if (proj.get("name") or "").strip() == repo:
            project = proj
            break

    keys: dict = {}
    if project:
        after = None
        while True:
            page = (
                graphql(PROJECT_ISSUES_QUERY, {"projectId": project["id"], "after": after}).get(
                    "issues"
                )
                or {}
            )
            for node in page.get("nodes") or []:
                found = MARKER_RE.search(node.get("description") or "")
                if found:
                    state = node.get("state") or {}
                    keys[found.group(1)] = {
                        "linear_id": node["id"],
                        "identifier": node["identifier"],
                        # The live body, so a caller holding a standing rollup
                        # issue can tell "unchanged" from "needs a rewrite"
                        # without a second fetch. cmd_remote does not carry this
                        # into its snapshot; the snapshot is a dedup guard only.
                        "description": node.get("description") or "",
                        # STATE, for the same reason. A standing rollup issue the
                        # operator closed is the correct end state of the fix;
                        # rewriting its body afterwards puts the finding somewhere
                        # nobody looks. A caller cannot tell without this field.
                        "state_type": state.get("type") or "",
                        "state_name": state.get("name") or "",
                        # The issue's OWN team. A project can span teams, and a
                        # workflow state id belongs to one team, so a caller
                        # moving an issue back onto the board must ask that
                        # issue's team for the state rather than assume the
                        # team it started the lookup from.
                        "team_id": (node.get("team") or {}).get("id") or "",
                    }
            info = page.get("pageInfo") or {}
            if not info.get("hasNextPage"):
                break
            after = info.get("endCursor")
    return team_id, project, keys


# What Linear's "that id is not an issue" reads like on the wire. Matched on the
# message rather than the status code because the call returns HTTP 200 with an
# `errors` array (see graphql's docstring).
_ENTITY_NOT_FOUND_RE = re.compile(r"Entity not found|Could not find referenced", re.I)


def fetch_issue(linear_id: str) -> dict:
    """One issue by id, in the same record shape `fetch_remote_state` returns.

    Same shape ON PURPOSE: a caller that already handles a tracked issue must not
    need a second code path for "the same issue, found a different way". Two
    readers of one input with different semantics is the defect this avoids.

    Returns {} when the issue is gone, so the caller can tell "moved" (a record)
    from "not there any more" (empty) and report the second rather than silently
    treating a key it can no longer maintain as handled.
    """
    try:
        node = (graphql(ISSUE_BY_ID_QUERY, {"id": linear_id}) or {}).get("issue") or {}
    except LinearAPIError as exc:
        # Linear answers an unknown id with a GraphQL ERROR, not a null issue.
        # Verified live 2026-07-27: `Entity not found: Issue ... code
        # INPUT_ERROR`. The first cut of this function checked for a null node
        # and never saw that, so a deleted issue would have surfaced to the
        # operator as "Linear rejected the write" instead of "this key has no
        # issue any more" -- right ping, wrong sentence.
        if not _ENTITY_NOT_FOUND_RE.search(str(exc)):
            raise  # a 429 or a dropped connection is NOT "gone"
        return {}
    if not node.get("id"):
        return {}
    state = node.get("state") or {}
    return {
        "linear_id": node["id"],
        "identifier": node.get("identifier") or "",
        "description": node.get("description") or "",
        "state_type": state.get("type") or "",
        "state_name": state.get("name") or "",
        "team_id": (node.get("team") or {}).get("id") or "",
    }


COMMENT_CREATE = """
mutation($input: CommentCreateInput!) {
  commentCreate(input: $input) { success comment { id } }
}
"""

ISSUE_BY_ID = """
query($id: String!) { issue(id: $id) { id identifier title state { name type } } }
"""

# THE READ HALF OF THE REVIEW CONVERSATION (ASK-221). `progress` could already
# WRITE a comment onto an issue, so the trail was one-way: codex posted its review
# and Sana never saw it, because the worker reads PR comments and the review
# conversation the founder asked for lives on the Linear issue. Without a read verb
# "they can talk to each other" is one agent talking.
#
# `botActor` is the FALLBACK, not the usual case: verified against ASK-221's live
# thread 2026-07-29, `user.name` comes back as the token owner ("Assaf Kipnis") for
# agent-written comments, because these go through the founder's API token. So the
# API author identifies the TOKEN, never the agent -- which is exactly why the
# agent name is carried in the BODY by `progress` and why --agent below filters on
# text rather than on this field. botActor only covers a genuine bot integration.
ISSUE_COMMENTS = """
query($id: String!) {
  issue(id: $id) {
    id identifier title description
    comments(first: 100) {
      nodes { id createdAt body user { name } botActor { name } }
    }
  }
}
"""


# ---------------------------------------------------------------------------
# A started ticket nobody is working, and the one way back to Backlog (ASK-3825)
#
# RULE-2026-11-06-B: "A ticket the worker picks up returns to Backlog when its
# run fails, caps or parks." Measured 2026-11-06: 15 owner:sana tickets sat In
# Progress, the oldest 43 days, because every drain (the worker picker, the DoR
# drafter, linear-route.py) reads only backlog and unstarted. Nothing moved a
# ticket back, so a failed run made it invisible to every consumer at once.
#
# BOTH HALVES LIVE HERE, in the module every reader already imports, so the
# worker picker, the DoR drafter and linear-triage-health.py ask ONE predicate
# whether a started ticket is abandoned. Three copies of "abandoned" would drift
# the way ASK-839's alert test did across three readers.

# How long a ticket must sit in a started state before an unclaimed one counts
# as abandoned. 24 hours, because the orchestrator moves a lane's tickets to In
# Progress BY HAND when the lane starts, precisely so the fleet worker leaves
# them alone, and those tickets carry no worker claim and often no PR yet. A
# lane that runs inside a day is never raced; at end of day the orchestrator
# moves unfinished ones back itself. A worker run is bounded at 1800s, so no
# legitimate worker-owned started state outlives this window without a claim.
# The measured abandoned population is 7 to 43 days old, far past it.
STARTED_STALE_HOURS = 24

# THE WINDOW IS FOR A LANE, SO THE FLEET'S OWN START DOES NOT OPEN ONE (ASK-7444).
# Measured 2026-12-22 08:09Z: every ticket the window held but one had a fleet run
# on record (ASK-7551 23.9h, ASK-7322 9.4h, ASK-7564 0.3h, all dispatched and none
# with a live claim), so the worker waited a day on its own work. A fleet start
# holds the ticket for this long after the newer of its start and its last
# confirmed dispatch instead: the measured start lag (up to 2843 s after the
# dispatch, ci-redrive.py DISPATCH_START_SLACK_S) plus the 1800 s run plus the
# minutes Linear takes to attach the PR the run opened. The run itself is held by
# its live claim. PR #1388 read this off the claim file's mtime, but
# linear-claim.py removes that file on release, so that clock never fired; the
# dispatch log survives a release.
FLEET_RUN_GUARD_HOURS = 2
DISPATCH_LOG_NAME = "dispatch.log"

# ANY OPEN PR HOLDS A STARTED TICKET, whatever branch it is on. A PR on a lane's
# branch is someone's live work the worker cannot see as EXISTING_PR, so picking
# the ticket would open a duplicate beside it. A PR on the worker's own branch
# already has consumers (ci-redrive, review-redrive, converge, auto-merge), and
# one that is approved and waiting on CI would otherwise be the dispatcher's
# next issue on every tick, spending the daily cap on a skip.

# Linear's GitHub integration attaches every PR to its issue across repos, with
# the PR status and head branch in the metadata (read live 2026-11-06 on
# ASK-2058 and ASK-3685). One small query per candidate, never a field on the
# 250-issue board page, so the board walk keeps its complexity.
ISSUE_PRS_Q = """query($id:String!){issue(id:$id){attachments(first:50){nodes{url metadata}}}}"""
PR_DONE_STATUSES = ("merged", "closed")

ISSUE_FOR_REQUEUE_Q = """
query($id: String!) { issue(id: $id) { id identifier state { name type } team { id } } }
"""

# Where a requeue lands, best first. Backlog, not Todo: the ticket did not
# finish, and Backlog is the column every drain in this repo reads.
REQUEUE_TARGET_TYPES = ("backlog", "unstarted")

_REQUEUE_STATE_CACHE: dict = {}
_CLAIM_MODULE = None


def _parse_stamp(stamp):
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def lane_marker(identifier: str, now=None) -> str:
    """Why an interactive lane holds this issue right now, or "" (ASK-4095).

    A lane writes ~/.config/kipi/lanes/<ID>.json with lane-mark.py; it is live
    until its "until" stamp. The fleet cannot otherwise see an interactive
    session: it holds no worker claim and writes no attempts-ledger row, and on
    2026-11-08 23:25Z the red-CI redrive put a second writer on #666 for that
    reason. FAIL CLOSED: a marker that exists but cannot be read is respected.
    """
    base = os.environ.get("KIPI_LANES_DIR") or os.path.expanduser("~/.config/kipi/lanes")
    path = os.path.join(base, f"{identifier}.json")
    if not os.path.isfile(path):
        return ""
    try:
        with open(path, encoding="utf-8") as fh:
            record = json.load(fh)
    except (OSError, ValueError) as exc:
        return f"its lane marker {path} is unreadable ({str(exc)[:80]})"
    until = _parse_stamp(record.get("until")) if isinstance(record, dict) else None
    if until is None:
        return f"its lane marker {path} names no expiry"
    now = now or datetime.now(timezone.utc)
    if until <= now:
        return ""
    return (f"lane marker: {record.get('agent') or 'an agent'} holds {identifier} "
            f"until {record.get('until')}")


def lane_ended(identifier: str, started, now=None) -> str:
    """Why the lane that may have started this ticket is over, or "" (ASK-7444).

    The 24h window guesses at a lane that wrote no marker. A marker that was live at
    or after the start and has since ended (lane-mark.py `end`, or its "until"
    passed) is the lane saying it is done, so the guess has nothing left to cover.
    Real case: ASK-7444 was refused by the worker and by review-redrive.py 8h into
    the window, its lane marker ended at 2026-12-22 05:13Z. A marker that ended
    BEFORE the start says nothing about whoever started it after, and a marker that
    cannot be read is lane_marker's to hold, so both read "" here.
    """
    base = os.environ.get("KIPI_LANES_DIR") or os.path.expanduser("~/.config/kipi/lanes")
    path = os.path.join(base, f"{identifier}.json")
    if started is None or not os.path.isfile(path):
        return ""
    try:
        with open(path, encoding="utf-8") as fh:
            record = json.load(fh)
    except (OSError, ValueError):
        return ""
    if not isinstance(record, dict):
        return ""
    now = now or datetime.now(timezone.utc)
    end = _parse_stamp(record.get("ended")) or _parse_stamp(record.get("until"))
    if end is None or end > now or end < started:
        return ""
    return f"its lane marker ({record.get('agent') or 'an agent'}) ended at {record.get('ended') or record.get('until')}"


def _claim_module():
    """linear-claim.py, loaded once. Its holder_death_reason is THE liveness rule.

    Reused rather than re-implemented: that function carries the one-way doubt
    rule (only positive proof of death releases a claim) and the zombie and
    recycled-pid cases. A second copy here is how the two would disagree about
    whether a run is still alive.
    """
    global _CLAIM_MODULE
    if _CLAIM_MODULE is None:
        import importlib.util
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "linear-claim.py")
        spec = importlib.util.spec_from_file_location("linear_claim_for_sync", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _CLAIM_MODULE = mod
    return _CLAIM_MODULE


def live_claim_file(path: str) -> str:
    """Why one .linear-claims.json is a live or unreadable claim, or "" (ASK-7562).

    The rule is linear-claim.py's holder_death_reason, loaded once by
    _claim_module. FAIL CLOSED on anything unreadable: a claim nobody can read
    is respected. A claim whose holder is dead reads "".
    """
    if not os.path.isfile(path):
        return ""
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read().strip()
    except OSError as exc:
        return f"its worker tree claim is unreadable ({exc})"
    if not text:
        return ""
    try:
        record = json.loads(text)
    except ValueError:
        return "its worker tree claim is not valid JSON"
    if not isinstance(record, dict) or not record.get("agent"):
        return "its worker tree claim holds no claim record"
    try:
        gone = _claim_module().holder_death_reason(record)
    except Exception as exc:  # the liveness rule could not run: respect the claim
        return f"its worker tree claim could not be checked ({exc})"
    if gone is not None:
        return ""
    return f"a live claim by {record.get('agent')} (session {record.get('session')})"


def live_claim(worktrees_dir: str, identifier: str) -> str:
    """Why this issue's worker tree is claimed by a live run, or "" when it is not.

    The worker takes its claim with linear-claim.py inside
    <worktrees>/<id-lowercase>, the tree it will work in, with --holder-pid set
    to its own pid. That lock is the live claim: it exists for exactly as long
    as a run holds the tree, and a killed run leaves a holder that reads dead.
    FAIL CLOSED on anything unreadable: a claim nobody can read is respected.
    """
    path = os.path.join(worktrees_dir, (identifier or "").lower(), ".linear-claims.json")
    return live_claim_file(path)


def open_prs(issue_id: str) -> list:
    """Open PRs attached to the issue, on any branch, as one line each.

    Raises LinearAPIError when Linear cannot answer; the caller must then hold
    the ticket, because "could not look" is not "there is none".
    """
    data = graphql(ISSUE_PRS_Q, {"id": issue_id}) or {}
    nodes = (((data.get("issue") or {}).get("attachments") or {}).get("nodes")) or []
    out = []
    for node in nodes:
        url = node.get("url") or ""
        if "/pull/" not in url:
            continue
        meta = node.get("metadata") or {}
        # Any status that is not a stated end counts as open. An unknown status
        # holds the ticket; a wrong pick opens a duplicate PR beside live work.
        if str(meta.get("status") or "").lower() in PR_DONE_STATUSES:
            continue
        branch = str(meta.get("branch") or "")
        out.append(f"open PR {url} on {branch or 'an unknown branch'}")
    return out


# The worker's own record of every issue the fleet has run: linear-worker.sh
# ATTEMPTS, written only by attempts-ledger.py. Read here, never written.
ATTEMPTS_LEDGER_NAME = "linear-worker-attempts.json"


def worker_history(state_dir: str, identifier: str) -> str:
    """"" when the fleet has run this issue before, else why that is not proven.

    THE POSITIVE RELEASE SIGNAL (PR #611 review, finding 1, major). A clock
    alone cannot tell a slow lane from an abandoned run: the orchestrator moves
    a lane's tickets to In Progress by hand, with no claim and often no PR, and
    a person working in their own checkout updates nothing on the ticket. A row
    in the attempts ledger is proof the fleet worker, the redrives or converge
    took the issue, so a started ticket WITHOUT one was started by someone the
    fleet cannot see. Since ASK-5845 that alone no longer holds it forever:
    started_hold_reason releases it after 24h of age AND 6h without a Linear
    update, a lane marker, a live claim or an open PR. Measured 2026-11-06: none
    of the 19 lane tickets ASK-3815 to ASK-3833 has a row; every started ticket
    the fleet worked (ASK-2058, ASK-1876, ASK-2810, ASK-3036, ASK-142, ASK-767)
    has one. FAIL CLOSED: an unreadable ledger proves nothing.
    """
    path = os.path.join(state_dir, ATTEMPTS_LEDGER_NAME)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return "no attempts ledger here, so no proof the fleet ever ran it"
    except (OSError, ValueError) as exc:
        return f"the attempts ledger is unreadable ({str(exc)[:80]})"
    if not isinstance(data, dict):
        return "the attempts ledger is not a JSON object"
    if isinstance(data.get(identifier), dict) and data.get(identifier):
        return ""
    return ("no worker history: started outside the fleet worker, so nothing "
            "proves nobody is on it")


_REDRIVE_MODULE = None


def _redrive_module():
    """ci-redrive.py, loaded once, for its fleet_ran and last_dispatch.

    Those two are the redrives' rule for "the fleet started this run" (ASK-4011,
    ASK-7115). Reused, not copied, so the worker's pick and both redrives cannot
    disagree about whose start a stamp is.
    """
    global _REDRIVE_MODULE
    if _REDRIVE_MODULE is None:
        import importlib.util
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ci-redrive.py")
        spec = importlib.util.spec_from_file_location("ci_redrive_for_sync", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _REDRIVE_MODULE = mod
    return _REDRIVE_MODULE


def fleet_started(state_dir: str, identifier: str, started):
    """The newer of the start and the last fleet dispatch when the fleet started it, else None.

    The fleet started it when the dispatcher confirmed a run no more than
    DISPATCH_START_SLACK_S before the start, or after it (ci-redrive.py lane_live's
    own rule). A ledger row alone is NOT this start's evidence (PR #1437 round 1,
    major): ASK-3678 had rounds 3 from a run 29h earlier, and a session lane started
    it at 06:00Z; read as the fleet's start, a lane with no marker would get a second
    writer after 2h. Only `state_dir`'s dispatch log is read, never the live default,
    so a test's empty state dir proves nothing. Any failure reads None: the window
    then applies, which is the old hold, never a new release.
    """
    if not state_dir or started is None:
        return None
    try:
        ci = _redrive_module()
        dispatched = ci.last_dispatch(identifier, os.path.join(state_dir, DISPATCH_LOG_NAME))
        slack = ci.DISPATCH_START_SLACK_S
    except Exception:  # noqa: BLE001 - no rule loaded, no release
        return None
    if dispatched is None or (started - dispatched).total_seconds() > slack:
        return None
    return max(started, dispatched)


# A STARTED TICKET THE FLEET NEVER RAN IS ABANDONED AFTER 6 QUIET HOURS (ASK-5845).
# This used to hold it forever: "no worker history" was a hold, so a ticket a
# session started and then walked away from sat In Progress for good. Measured
# 2026-11-27: 36 owner:sana tickets started, 30 with no Linear update for 2 to 36
# days, and the worker logged that hold 222 times in 4000 lines. The lane worry
# that motivated the hold is covered by positive signals, so a clock plus
# absence is enough: a lane writes a marker (lane_marker), a run holds a claim
# (live_claim), a PR holds the ticket (open_prs), and a person at work touches
# the ticket (updatedAt). Any of the four holds it.
STARTED_ABANDONED_QUIET_HOURS = 6
NO_HISTORY_PREFIX = "no worker history"
ISSUE_UPDATED_Q = """query($id:String!){issue(id:$id){updatedAt}}"""


def quiet_hours(issue: dict, now) -> tuple:
    """(hours since the last Linear update, "") or (0.0, why it is unknown).

    The worker board page does not select updatedAt (linear-worker.sh is owned
    by another change), so a missing field is read per candidate here. FAIL
    CLOSED: a read that fails or returns no stamp is "unknown", never "quiet".
    """
    stamp = issue.get("updatedAt")
    if not stamp:
        try:
            data = graphql(ISSUE_UPDATED_Q, {"id": issue.get("id") or issue.get("identifier") or ""}) or {}
        except Exception as exc:
            return 0.0, f"its last update could not be read ({str(exc)[:120]})"
        stamp = (data.get("issue") or {}).get("updatedAt")
    updated = _parse_stamp(stamp)
    if updated is None:
        return 0.0, "Linear gave no updatedAt, so its quiet time is unknown"
    return (now - updated).total_seconds() / 3600.0, ""


def started_hold_reason(issue: dict, now=None, state_dir: str = "") -> str:
    """"" when a STARTED issue is abandoned and a drain may take it; else why not.

    Always: no live lane marker, no live worker claim, no open PR. A start the
    fleet made (fleet_started) is past FLEET_RUN_GUARD_HOURS; any other start is
    past STARTED_STALE_HOURS or its lane's marker ended after it (lane_ended).
    The fleet never ran it (no ledger row): also no Linear update for
    STARTED_ABANDONED_QUIET_HOURS. `state_dir` is the worker's
    KIPI_STATE_DIR: its worktrees/ and its attempts ledger are both read from
    there. Cheap checks first; the Linear reads run only for a ticket that
    passed every local one. Any doubt holds the ticket (fail closed): an
    unreadable or missing ledger is NOT "no history", it holds.
    """
    if ((issue.get("state") or {}).get("type") or "") != "started":
        return "not in a started state"
    now = now or datetime.now(timezone.utc)
    started = _parse_stamp(issue.get("startedAt"))
    if started is None:
        return "Linear gave no startedAt, so its age is unknown"
    ident = issue.get("identifier") or ""
    history = worker_history(state_dir, ident)
    never_ran = history.startswith(NO_HISTORY_PREFIX)
    if history and not never_ran:
        return history
    hours = (now - started).total_seconds() / 3600.0
    # A live lane marker holds EVERY started ticket, fleet-run or not: with the
    # window gone for the fleet's own starts (below) it is the lane's only signal
    # on a ticket the fleet also ran.
    marker = lane_marker(ident, now)
    if marker:
        return marker
    claim = live_claim(os.path.join(state_dir, "worktrees"), ident)
    if claim:
        return claim
    # The 24h lane window is a guess at a lane that wrote no marker (PR #906 review,
    # finding 1): updatedAt equals startedAt on a ticket a person moved by hand, so
    # the 6h quiet clock alone would be a 6h window. Two kinds of evidence answer
    # the guess (ASK-7444): the fleet started it (then only FLEET_RUN_GUARD_HOURS,
    # for the run's PR to attach), or the lane's own marker ended after the start.
    fleet = fleet_started(state_dir, ident, started)
    if fleet is not None:
        since = (now - fleet).total_seconds() / 3600.0
        if since < FLEET_RUN_GUARD_HOURS:
            return (f"the fleet started it {since:.1f}h ago, inside the "
                    f"{FLEET_RUN_GUARD_HOURS}h a run and its PR attachment take")
    elif hours < STARTED_STALE_HOURS and not lane_ended(ident, started, now):
        return (f"started {hours:.1f}h ago, inside the {STARTED_STALE_HOURS}h window "
                f"a lane gets before the worker may take it")
    if never_ran:
        quiet, unknown = quiet_hours(issue, now)
        if unknown:
            return unknown
        if quiet < STARTED_ABANDONED_QUIET_HOURS:
            return (f"{NO_HISTORY_PREFIX}, but updated {quiet:.1f}h ago, inside the "
                    f"{STARTED_ABANDONED_QUIET_HOURS}h quiet window")
    try:
        prs = open_prs(issue.get("id") or issue.get("identifier") or "")
    except Exception as exc:
        return f"its PRs could not be read ({str(exc)[:120]})"
    if prs:
        return prs[0]
    return ""


def requeue_state_id(team_id: str) -> str:
    """The team's Backlog state (else Todo), or "" when it has neither."""
    if team_id in _REQUEUE_STATE_CACHE:
        return _REQUEUE_STATE_CACHE[team_id]
    nodes = (
        ((graphql(TEAM_STATES_QUERY, {"teamId": team_id}).get("team") or {}).get("states") or {})
        .get("nodes")
        or []
    )
    chosen = ""
    for wanted in REQUEUE_TARGET_TYPES:
        matches = [n for n in nodes if n.get("type") == wanted]
        if matches:
            chosen = sorted(matches, key=lambda n: n.get("position") or 0)[0]["id"]
            break
    _REQUEUE_STATE_CACHE[team_id] = chosen
    return chosen


def requeue_issue(ref: str, exit_name: str, why: str = "", agent: str = "") -> tuple:
    """Move a STARTED issue back to Backlog and say why in one line.

    Returns (outcome, message), outcome one of:
      moved      the state moved and the comment posted
      unchanged  the issue is not in a started state; nothing was written. This
                 is what makes a repeat call free of comments: once it is in
                 Backlog, every later call on the same exit is a no-op.
      failed     nothing moved, or the state moved and the comment did not.
    Raises LinearAPIError only on a transport failure of the first read.

    This is not a close. Done and Canceled are never touched: moving state
    FORWARD stays with the closeout gates (see cmd_progress). Moving a ticket
    BACK says "nobody is working this", which is the honest state after a run
    that failed, capped or parked.
    """
    issue = (graphql(ISSUE_FOR_REQUEUE_Q, {"id": ref}) or {}).get("issue")
    if not issue:
        return "failed", f"no issue {ref}"
    state = issue.get("state") or {}
    ident = issue.get("identifier") or ref
    if (state.get("type") or "") != "started":
        return "unchanged", f"{ident}: already {state.get('name') or state.get('type') or '?'}, nothing to move"
    target = requeue_state_id((issue.get("team") or {}).get("id") or "")
    if not target:
        return "failed", f"{ident}: the team has no Backlog or Todo state to return it to"
    res = (graphql(ISSUE_UPDATE, {"id": issue["id"], "input": {"stateId": target}}) or {})
    if not (res.get("issueUpdate") or {}).get("success"):
        return "failed", f"{ident}: Linear did not move it to Backlog. Raw: {res}"
    who = agent or os.environ.get("KIPI_AGENT") or "sana"
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    # ONE LINE, by contract: the exit is the fact a reader needs, and a
    # multi-paragraph note per failed run is how an issue's thread becomes
    # unreadable. Newlines in the reason are folded so a caller cannot break it.
    reason = " ".join(str(why or "").split())[:300]
    line = (f"**{who}** · {stamp} · Back to Backlog from {state.get('name') or 'started'}. "
            f"Exit: {exit_name}" + (f" ({reason})" if reason else "") + ".")
    made = (graphql(COMMENT_CREATE, {"input": {"issueId": issue["id"], "body": line}}) or {})
    created = made.get("commentCreate") or {}
    if not created.get("success"):
        return "failed", (f"{ident}: moved to Backlog, but the comment naming the exit "
                          f"did not post. Raw: {created}")
    return "moved", f"{ident}: {state.get('name') or 'started'} -> Backlog (exit: {exit_name})"


def cmd_requeue(args) -> int:
    """CLI face of requeue_issue: exit 0 moved or nothing to move, 1 otherwise."""
    try:
        outcome, message = requeue_issue(args.issue, args.exit, args.why or "", args.agent or "")
    except LinearAPIError as exc:
        print(f"BLOCK: {exc}", file=sys.stderr)
        return EXIT_USAGE
    if outcome == "failed":
        print(f"BLOCK: {message}", file=sys.stderr)
        return EXIT_USAGE
    print(message)
    return EXIT_OK


ISSUE_FOR_DONE_Q = """
query($id: String!) { issue(id: $id) { id identifier title state { name type } team { id }
                                       labels { nodes { name } } } }
"""

# A LEARNED-LESSON TICKET NEVER CLOSES HERE, FOR ANY CALLER (ASK-7734). Its one
# ending is a reviewed PR. The refusal first sat in one caller, the worker's
# lesson_held_check.py, so any other caller of this writer (a session, a script)
# could close a lesson on any non-empty text. It is read from Linear's own title
# and labels, never from a caller's row. Chief's learned producer gives every
# lesson both: the "learned-lesson" label and a title carrying "learned-lesson:<key>"
# (chief bots/learned/skills/tickets.py LABELS and ticket_title). Either one refuses.
# Chief's own `drop N` veto cancels a lesson through its own path; this writer
# never touches Canceled, so the veto is unchanged.
LESSON_LABEL = "learned-lesson"
LESSON_TITLE_MARK = "learned-lesson:"
# Kept word for word with lesson_held_check.py ENDINGS; test_done_refuses_lessons.py
# fails when the two drift, because the worker says either one.
LESSON_ENDINGS = (
    "a learned-lesson ticket never closes on a run's own evidence (a held block, prose or "
    "won't-fix are all refused). Open one small PR instead, and the reviewer judges it: "
    "(1) build: the check plus the change, and the lesson file gains held_by naming the check; "
    "(2) held: a test already enforces the lesson, so the lesson file gains held_by naming that "
    "test, and the PR body shows a one-line break of the behaviour that makes the test fail, with "
    "the failing output; (3) refused: it must not be built, so the lesson file gains "
    "prose_accepted: <date> <reason naming the ruling it conflicts with, or why no check can hold it>. "
    "The lesson file is in q-system/lessons/ of kipi-system, or docs/lessons/ of any other repo, titled with "
    "the ticket's first line"
)


def is_lesson_issue(issue: dict) -> bool:
    """True when Linear's own record marks this issue a learned lesson."""
    labels = ((issue.get("labels") or {}).get("nodes") or [])
    if any(str((n or {}).get("name") or "").strip().lower() == LESSON_LABEL for n in labels):
        return True
    return LESSON_TITLE_MARK in str(issue.get("title") or "").lower()


def cmd_done(args) -> int:
    """Move an issue to Done because recon proved its outcome already holds (ASK-7448).

    The worker's one exit for a verified no-op. Before it, a run that proved "nothing
    to change" was a failed attempt: ASK-7377 ran 5 times on 2026-12-19, and run 5
    invented an RCA doc (PR #1292) only so a diff could exist.

    EVIDENCE FIRST, THEN THE MOVE. A Done with no reason on it is a silent close, the
    same order cmd_close keeps. If the comment fails, nothing moves; if the move fails
    after the comment, exit 1 and the caller treats the run as not done.
    Canceled is never touched: that was a deliberate decision by someone else.
    """
    try:
        evidence = open(args.evidence_file, encoding="utf-8", errors="replace").read(6000).strip()
    except OSError as exc:
        print(f"BLOCK: cannot read the evidence file: {exc}", file=sys.stderr)
        return EXIT_USAGE
    if not evidence:
        print("BLOCK: empty evidence; a verified no-op names the commands and their output", file=sys.stderr)
        return EXIT_USAGE
    try:
        issue = (graphql(ISSUE_FOR_DONE_Q, {"id": args.issue}) or {}).get("issue")
        if not issue:
            print(f"BLOCK: no issue {args.issue}", file=sys.stderr)
            return EXIT_USAGE
        ident = issue.get("identifier") or args.issue
        stype = (issue.get("state") or {}).get("type") or ""
        if is_lesson_issue(issue):
            print(f"BLOCK: {ident}: .sana-already-done refused, {LESSON_ENDINGS} (ASK-7734)", file=sys.stderr)
            return EXIT_USAGE
        if stype == "completed":
            print(f"{ident}: already Done, nothing to move")
            return EXIT_OK
        if stype == "canceled":
            print(f"BLOCK: {ident} is Canceled; a verified no-op does not reopen it", file=sys.stderr)
            return EXIT_USAGE
        nodes = (((graphql(TEAM_STATES_QUERY, {"teamId": (issue.get("team") or {}).get("id") or ""})
                   .get("team") or {}).get("states") or {}).get("nodes") or [])
        done = sorted((n for n in nodes if n.get("type") == "completed"),
                      key=lambda n: n.get("position") or 0)
        if not done:
            print(f"BLOCK: {ident}: the team has no completed state", file=sys.stderr)
            return EXIT_USAGE
        who = args.agent or os.environ.get("KIPI_AGENT") or "sana"
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        # Three answers reach this writer since ASK-7806 (PR #1386 review, minor):
        # already true, made true by a step outside the repo, or no change is right.
        # The evidence says which; this line must not claim the first for all three.
        body = (f"**{who}** · {stamp}\n\n{VERIFIED_NO_REPO_CHANGE} the evidence below shows the "
                f"outcome holds (already true, made true by a step outside the repo, or no change is "
                f"the right answer), so there is no PR. Moving to Done. Evidence:\n\n```\n{evidence}\n```")
        made = (graphql(COMMENT_CREATE, {"input": {"issueId": issue["id"], "body": body}}) or {})
        if not (made.get("commentCreate") or {}).get("success"):
            print(f"BLOCK: {ident}: the evidence comment did not post, nothing moved. Raw: {made}", file=sys.stderr)
            return EXIT_USAGE
        res = (graphql(ISSUE_UPDATE, {"id": issue["id"], "input": {"stateId": done[0]["id"]}}) or {})
        if not (res.get("issueUpdate") or {}).get("success"):
            print(f"BLOCK: {ident}: evidence posted but Linear did not move it to Done. Raw: {res}", file=sys.stderr)
            return EXIT_USAGE
    except LinearAPIError as exc:
        print(f"BLOCK: {exc}", file=sys.stderr)
        return EXIT_USAGE
    print(f"{ident}: moved to {done[0].get('name') or 'Done'} (verified already done)")
    return EXIT_OK



ISSUE_FOR_CLOSE_Q = """
query($id: String!) {
  issue(id: $id) { id identifier state { type name }
                   team { id states { nodes { id type name position } } }
                   labels { nodes { name } } }
}
"""

# A verdict never closes these, whatever it says: chief ASK-3955's never-auto-close set, plus
# `ready` (a ticket the picker may already hold).
NEVER_CLOSE_LABELS = frozenset({"frozen", "security", "data-loss", "ready"})
CLOSABLE_STATE_TYPES = ("backlog", "unstarted", "triage")
VERDICT_CLOSE_MARKER = "kipi-verdict-close"
# linear-route-decide.py's undone() reads this record off the board: a ticket that carries it
# and is open again was reopened by someone, so that nightly pass never cancels it again
# (PR #1032 review: without it, a reopened verdict close was re-canceled the same night).
ROUTE_CLOSE_RECORD = "<!-- kipi-route-decision: CLOSE -->"


def _state_id(issue: dict, state_type: str, prefer_name: str = "") -> str:
    """The team's state of this type: the one named `prefer_name` first, else the first by position.

    By name first because a team can carry two canceled-type states (Canceled, Duplicate); by
    position alone a close landed in Duplicate (PR #1032 review).
    """
    states = ((issue.get("team") or {}).get("states") or {}).get("nodes") or []
    matches = sorted((s for s in states if s.get("type") == state_type),
                     key=lambda s: s.get("position") or 0)
    named = [s for s in matches if (s.get("name") or "").lower() == prefer_name.lower()]
    pick = named or matches
    return pick[0]["id"] if pick else ""


def _read_for_close(issue_ref: str):
    """(issue, None) or (None, exit code) after printing why."""
    try:
        issue = (graphql(ISSUE_FOR_CLOSE_Q, {"id": issue_ref}) or {}).get("issue")
    except LinearAPIError as exc:
        print(f"BLOCK: {exc}", file=sys.stderr)
        return None, EXIT_USAGE
    if not issue:
        print(f"BLOCK: no issue {issue_ref}", file=sys.stderr)
        return None, EXIT_USAGE
    return issue, None


def _close_refusal(issue: dict) -> "tuple[int, str] | None":
    """Why this issue must not be closed now, as (exit code, message), or None."""
    ident = issue.get("identifier")
    stype = (issue.get("state") or {}).get("type") or ""
    if stype in CLOSED_STATE_TYPES:
        return EXIT_NOOP, f"{ident}: already {stype}"
    if stype not in CLOSABLE_STATE_TYPES:
        return EXIT_REFUSED, f"REFUSED: {ident} is {stype or 'in an unknown state'}; a verdict never closes work in flight"
    labels = {n.get("name") for n in ((issue.get("labels") or {}).get("nodes") or [])}
    if labels & NEVER_CLOSE_LABELS:
        return EXIT_REFUSED, f"REFUSED: {ident} carries {sorted(labels & NEVER_CLOSE_LABELS)}"
    # An open PR is work in flight whatever the state says; pr-owner.py would then close the PR
    # as orphaned (PR #1032 review). "Could not look" is not "there is none": that refuses too.
    try:
        prs = open_prs(issue["id"])
    except LinearAPIError as exc:
        return EXIT_USAGE, f"BLOCK: {ident}: could not read its PRs ({exc})"
    if prs:
        return EXIT_REFUSED, f"REFUSED: {ident} has {prs[0]}"
    return None


def _comment(issue_id: str, body: str) -> bool:
    made = graphql(COMMENT_CREATE, {"input": {"issueId": issue_id, "body": body}}) or {}
    return bool((made.get("commentCreate") or {}).get("success"))


def cmd_close(args) -> int:
    """Cancel one issue reversibly, with the decision and its undo in a comment.

    WHY HERE (ASK-6627). The founder had every open owner:sana ticket judged against its
    code (2026-12-07) and the unneeded ones closed. Spillover tickets close through
    spillover-linear-check.py, which is bundle-aware. Every other ticket needed a writer:
    chief's ASK-3955 close reaches only the Chief project. This file is already the fleet's
    Linear client, so a close here is not a new writer.

    REVERSIBLE AND AUDITABLE. Canceled, never deleted. Under this issue's write lock: read,
    refuse work in flight (state, labels, open PRs), comment, RE-READ, cancel. The comment
    lands first because a close with no reason on it is a silent close; the re-read and the
    follow-up comments keep that comment true when the state moved or the cancel failed.
    """
    if not (args.reason or "").strip():
        print("BLOCK: --reason is empty; a close without its reason is a silent close", file=sys.stderr)
        return EXIT_USAGE
    with _IssueLock(args.issue) as lock:
        refusal = lock.refusal
        if refusal:
            print(f"BLOCK: {args.issue}: {refusal}", file=sys.stderr)
            return EXIT_USAGE
        return _close_locked(args)


def _close_locked(args) -> int:
    issue, code = _read_for_close(args.issue)
    if issue is None:
        return code
    ident = issue.get("identifier") or args.issue
    refused = _close_refusal(issue)
    if refused:
        print(refused[1], file=sys.stderr if refused[0] != EXIT_NOOP else sys.stdout)
        return refused[0]
    target = _state_id(issue, "canceled", "Canceled")
    if not target:
        print(f"BLOCK: the team of {ident} has no canceled state", file=sys.stderr)
        return EXIT_USAGE
    if not args.apply:
        print(f"{ident}: would cancel ({args.source}): {args.reason.strip()}")
        return EXIT_OK
    body = (f"Closing, by {args.source}, reversibly.\n\n{args.reason.strip()}\n\n"
            f"Undo: `python3 q-system/.q-system/scripts/linear-sync.py reopen {ident} --apply`, "
            f"or move it back to Backlog.\n\n<!-- {VERDICT_CLOSE_MARKER} -->\n{ROUTE_CLOSE_RECORD}")
    try:
        if not _comment(issue["id"], body):
            print(f"BLOCK: the comment did not land on {ident}; not closing", file=sys.stderr)
            return EXIT_USAGE
        return _cancel_after_comment(issue, ident, target)
    except LinearAPIError as exc:
        print(f"BLOCK: {ident}: {exc}", file=sys.stderr)
        return EXIT_USAGE


def _cancel_after_comment(issue: dict, ident: str, target: str) -> int:
    """Re-read, then cancel. Either refusal leaves a follow-up so the close comment stays true."""
    fresh, code = _read_for_close(issue["id"])
    moved = _close_refusal(fresh) if fresh else (code, "could not re-read")
    if moved:
        _comment(issue["id"], f"Not closed after all: {moved[1]}. The ticket stays as it is.")
        print(moved[1], file=sys.stderr)
        return moved[0] if moved[0] != EXIT_NOOP else EXIT_REFUSED
    res = graphql(ISSUE_UPDATE, {"id": issue["id"], "input": {"stateId": target}}) or {}
    if not (res.get("issueUpdate") or {}).get("success"):
        _comment(issue["id"], "Not closed after all: Linear refused the state change. The ticket is still open.")
        print(f"BLOCK: Linear did not cancel {ident}", file=sys.stderr)
        return EXIT_USAGE
    print(f"{ident}: canceled")
    return EXIT_OK


def cmd_reopen(args) -> int:
    """Undo a verdict close: back to Backlog, where a verdict close found it.

    Only a canceled ticket that carries this verb's close marker moves. Another writer's
    deliberate cancel is never undone here (PR #1032 review). Backlog, not Todo, so a
    reopened ticket never looks picked up. The state change and its comment are both checked:
    an undo with no record on the ticket is not reported as done.
    """
    with _IssueLock(args.issue) as lock:
        refusal = lock.refusal
        if refusal:
            print(f"BLOCK: {args.issue}: {refusal}", file=sys.stderr)
            return EXIT_USAGE
        return _reopen_locked(args)


def _reopen_locked(args) -> int:
    issue, code = _read_for_close(args.issue)
    if issue is None:
        return code
    ident = issue.get("identifier") or args.issue
    if ((issue.get("state") or {}).get("type") or "") != "canceled":
        print(f"{ident}: not canceled; nothing to reopen")
        return EXIT_NOOP
    try:
        bodies = [n.get("body") or "" for n in
                  ((((graphql(ISSUE_COMMENTS, {"id": issue["id"]}) or {}).get("issue") or {})
                    .get("comments") or {}).get("nodes") or [])]
    except LinearAPIError as exc:
        print(f"BLOCK: {ident}: could not read its comments ({exc})", file=sys.stderr)
        return EXIT_USAGE
    if not any(f"<!-- {VERDICT_CLOSE_MARKER} -->" in b for b in bodies):
        print(f"{ident}: canceled by another writer, not by a verdict close; left alone")
        return EXIT_NOOP
    target = (_state_id(issue, "backlog") or _state_id(issue, "unstarted") or _state_id(issue, "triage"))
    if not target:
        print(f"BLOCK: no reopenable state for {ident}", file=sys.stderr)
        return EXIT_USAGE
    if not args.apply:
        print(f"{ident}: would reopen to backlog")
        return EXIT_OK
    try:
        res = graphql(ISSUE_UPDATE, {"id": issue["id"], "input": {"stateId": target}}) or {}
    except LinearAPIError as exc:
        print(f"BLOCK: {ident}: {exc}", file=sys.stderr)
        return EXIT_USAGE
    if not (res.get("issueUpdate") or {}).get("success"):
        print(f"BLOCK: Linear did not reopen {ident}", file=sys.stderr)
        return EXIT_USAGE
    try:
        noted = _comment(issue["id"], f"Reopened: {(args.reason or '').strip() or 'verdict close undone'}")
    except LinearAPIError:
        noted = False
    if not noted:
        print(f"WARN: {ident} reopened to backlog, but the reopen comment did not land", file=sys.stderr)
        return EXIT_USAGE
    print(f"{ident}: reopened to backlog")
    return EXIT_OK


def cmd_back_in_progress(args) -> int:
    """Move a Done ticket back to In Progress because its PR still holds work.

    A ticket reaches Done when any PR naming it merges. With two PRs, the
    second one can still hold work main does not have. This writer is the
    worker's exit for that case: it moves only a completed ticket, and it
    leaves one comment per PR so a later Done does not duplicate the note.
    """
    with _IssueLock(args.issue) as lock:
        refusal = lock.refusal
        if refusal:
            print(f"BLOCK: {args.issue}: {refusal}", file=sys.stderr)
            return EXIT_USAGE
        return _back_in_progress_locked(args)


def _back_in_progress_locked(args) -> int:
    issue, code = _read_for_close(args.issue)
    if issue is None:
        return code
    ident = issue.get("identifier") or args.issue
    state = issue.get("state") or {}
    if (state.get("type") or "") != "completed":
        print(f"{ident}: is {state.get('name') or state.get('type') or 'unknown'}, nothing to put back")
        return EXIT_OK
    prs = args.pr if isinstance(args.pr, (list, tuple)) else [args.pr]
    prs = [int(pr) for pr in prs]
    if not prs:
        print(f"BLOCK: {ident}: no PR to put back", file=sys.stderr)
        return EXIT_USAGE
    first = prs[0]
    nodes = []
    try:
        nodes = [n for n in
                 ((((graphql(ISSUE_COMMENTS, {"id": issue["id"]}) or {}).get("issue") or {})
                   .get("comments") or {}).get("nodes") or []) if isinstance(n, dict)]
    except LinearAPIError as exc:
        # The comment is the duplicate guard, so an unreadable thread is not
        # a reason to leave the ticket Done while its PR holds the work.
        print(f"WARN: {ident}: could not read its comments ({exc}); moving and commenting",
              file=sys.stderr)
    seen_prs = set()
    back_marks = []
    look_marks = []
    for node in nodes:
        body = node.get("body") or ""
        stamp = _parse_stamp(node.get("createdAt"))
        if stamp is not None and stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        if body.startswith(BACK_IN_PROGRESS_MARKER):
            numbers = {int(n) for n in re.findall(r"#(\d+)", body)}
            seen_prs |= numbers
            if first in numbers and stamp is not None:
                back_marks.append(stamp)
        if VERIFIED_NO_REPO_CHANGE in body and stamp is not None:
            look_marks.append(stamp)
    if back_marks and any(stamp > max(back_marks) for stamp in look_marks):
        print(f"{ident}: looked at after it was put back, so Done holds and PR #{first} may close")
        return EXIT_LOOKED
    target = _state_id(issue, "started", "In Progress")
    if not target:
        print(f"BLOCK: no started state named In Progress for {ident}", file=sys.stderr)
        return EXIT_USAGE
    try:
        res = graphql(ISSUE_UPDATE, {"id": issue["id"], "input": {"stateId": target}}) or {}
    except LinearAPIError as exc:
        print(f"BLOCK: {ident}: {exc}", file=sys.stderr)
        return EXIT_USAGE
    if not (res.get("issueUpdate") or {}).get("success"):
        print(f"BLOCK: Linear did not move {ident} to In Progress", file=sys.stderr)
        return EXIT_USAGE
    if all(pr in seen_prs for pr in prs):
        print(f"{ident}: back to In Progress (PR #{first} was already noted)")
        return EXIT_OK
    numbers = ", ".join(f"#{pr}" for pr in prs)
    body = (f"{BACK_IN_PROGRESS_MARKER}{numbers} still open. Merging would change main, and "
            "Linear sets a ticket to Done when any pull request that names it merges.\n"
            "Look at each one: when main already has the same result from later work, close "
            "that PR with the reason. Otherwise finish it. Then Done holds.")
    try:
        posted = _comment(issue["id"], body)
    except LinearAPIError:
        posted = False
    if not posted:
        print(f"WARN: {ident} is back to In Progress, but the PR #{first} comment did not land",
              file=sys.stderr)
        return EXIT_USAGE
    print(f"{ident}: back to In Progress")
    return EXIT_OK


def cmd_progress(args) -> int:
    """Post a progress note onto an issue, and optionally move its state.

    Why this exists: measured 2026-07-26, ONE issue out of 146 carried any
    progress comments (ASK-113, where sessions had been reporting by hand). An
    issue that says only "In Progress" with no trail is indistinguishable from an
    abandoned one -- which is exactly the "left hanging" state the founder is
    trying to eliminate. The trail belongs ON the issue, not in a chat log or a
    Slack message, because those cannot be read later by whoever picks it up.

    Agents call this as they work. The founder reads the issue, not the agent.
    """
    try:
        issue = graphql(ISSUE_BY_ID, {"id": args.issue}).get("issue")
    except LinearAPIError as exc:
        print(f"BLOCK: {exc}", file=sys.stderr)
        return EXIT_USAGE
    if not issue:
        print(f"BLOCK: no issue {args.issue}", file=sys.stderr)
        return EXIT_USAGE

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    who = args.agent or os.environ.get("KIPI_AGENT") or "sana"
    body = f"**{who}** · {stamp}\n\n{args.note}"
    if args.evidence:
        # "I ran X and got Y" beats "should work" -- the repo's own bar.
        body += f"\n\n```\n{args.evidence}\n```"

    # CHECK THE MUTATION RESULT. Codex found this on 2026-07-29 (major,
    # linear-sync.py:663): the return value was discarded, so a rejected
    # commentCreate still printed "progress noted" and exited 0. That is the
    # slack-notify.sh always-exits-0 defect again (sp-8f879dc5) on the channel the
    # review CONVERSATION now depends on -- the reviewer would report that its
    # findings reached the issue when no comment exists, and Sana would be told to
    # reply to a thread that is not there.
    result = graphql(COMMENT_CREATE, {"input": {"issueId": issue["id"], "body": body}})
    created = (result or {}).get("commentCreate") or {}
    if not created.get("success") or not (created.get("comment") or {}).get("id"):
        print(f"BLOCK: Linear accepted the request but did not create the comment on "
              f"{issue['identifier']}. Nothing was posted. Raw: {created}", file=sys.stderr)
        return EXIT_USAGE
    print(f"{issue['identifier']}: progress noted by {who} (state: {issue['state']['name']})")
    # Deliberately does NOT change state. A progress note and a state transition
    # are different claims: "here is what happened" vs "this is now done". Moving
    # state belongs to the closeout gates (/issue-verify, /issue-closeout), which
    # refuse without receipts. Letting a comment also flip state would route
    # around them.
    return EXIT_OK


ISSUE_LABELS = """query($id:String!){
  issue(id: $id) {
    id identifier
    team { id }
    labels { nodes { id name } }
  }
}"""

TEAM_LABELS = """query($t:String!){
  team(id: $t) { labels(first: 250) { nodes { id name } } }
}"""

LABEL_CREATE = """mutation($input: IssueLabelCreateInput!){
  issueLabelCreate(input: $input) { success issueLabel { id name } }
}"""

# THE READY CAP (ASK-3950, NEW-6). 215 tickets were ready while the worker merges
# about 2.4 a day: a queue that deep hides months of wait. The picker sees at most
# READY_CAP (2.4 * 14 = 35, two weeks of merges); the overflow carries `icebox`
# and the picker ignores it, and the top of the icebox returns as the ready set
# drains. Order is the picker's own pick_order_key, handed in by the caller:
# a second ordering here would drift from the one the worker works by.
#
# THE 30-DAY EXIT IS NOT BUILT HERE. chief E2 (ASK-3955, bots/triage) already
# closes, reversibly, a Backlog ticket labelled `parked` whose review date
# (dueDate) is past. An icebox ticket is stamped dueDate = today + 30; when that
# date passes this pass swaps `icebox` for `parked` and E2 does the close. One
# closer, one rule, no second set of exemptions to keep in step. The stamp
# overwrites an earlier dueDate on purpose: E2 reads the same field as the park's
# review date, so a stale one would close the ticket early.
#
# ONLY BACKLOG TICKETS ARE CAPPED. E2 closes Backlog only, so a Todo or started
# ticket given `icebox` would sit there for ever. A ticket with its own due date
# is never parked either (see icebox_plan). Those always stay in view and
# take their slots first; the cap trims Backlog around them.
#
# NEVER RE-PARKED: a ticket already labelled `parked` (E2's countdown, including
# an expired icebox) is left alone, so the handoff cannot loop back to icebox.
ICEBOX_LABEL = "icebox"
PARKED_LABEL = "parked"
# NO READY CAP (founder ruling 2026-12-21, ASK-7444, RULE-2026-12-21-NOCAPS). The
# cap hid work; it never limited work in progress (memory, disk and the lanes
# do that). On 2026-12-21 the worker log read "63 were already iceboxed and waiting".
# icebox_plan now caps nothing and returns every iceboxed ticket to the view, so
# icebox_apply unlabels them, bounded per tick, and nothing reaches the park close.
# READY_CAP stays only because linear-worker.sh (owned by other lanes) still reads
# ls.READY_CAP as a default; icebox_plan ignores it.
READY_CAP = 0
ICEBOX_DAYS = 30
# One tick's writes, counted in TICKETS: each is up to two mutations (a label and
# a date), so a tick is at most 200 calls. 180 tickets are parked on the first
# run; the VIEW is cut at the cap whether or not the labels have landed, so a
# bounded write loop only slows the labelling, never the cap.
ICEBOX_WRITES_PER_TICK = 100

ISSUE_ADD_LABEL = """
mutation($id: String!, $labelId: String!) {
  issueAddLabel(id: $id, labelId: $labelId) { success }
}
"""
ISSUE_SET_DUE = """
mutation($id: String!, $input: IssueUpdateInput!) {
  issueUpdate(id: $id, input: $input) { success }
}
"""


def icebox_plan(pool: list, cap: int, today: str, key, held=frozenset()) -> dict:
    """Decide the view and the label moves. Pure: no I/O, so a test can fail it.

    NO CAP since the founder ruling of 2026-12-21 (ASK-7444, see READY_CAP): every
    ticket is in view, in the picker's own order, and every iceboxed one comes
    back (refill: label off, our dueDate stamp cleared). Nothing is parked, handed
    to the park close, or stamped. `cap` and `held` are still accepted because
    linear-worker.sh passes them; neither changes the answer now.
    """
    def names(i):
        return {l["name"] for l in i["labels"]["nodes"]}

    ranked = sorted(pool, key=key)
    cold = [i for i in ranked if ICEBOX_LABEL in names(i)]
    return {"view": ranked, "park": [], "refill": cold, "expire": [],
            "stamp": [], "cap": None}


def icebox_apply(plan: dict, today: str, team_id: str, limit: int = ICEBOX_WRITES_PER_TICK) -> dict:
    """The single writer of `icebox`. Server-side add/remove, never a full-set
    labelIds write: that overwrite drops a label another actor added between the
    read and the write (see cmd_unblock). Failures are counted, never raised: a
    refused write must not stop the picker."""
    from datetime import date, timedelta
    known = {n["name"]: n["id"] for n in
             ((graphql(TEAM_LABELS, {"t": team_id}).get("team") or {})
              .get("labels") or {}).get("nodes", [])}

    def label_id(name):
        if name not in known:
            made = ((graphql(LABEL_CREATE, {"input": {"name": name, "teamId": team_id}}) or {})
                    .get("issueLabelCreate") or {})
            if not made.get("success"):
                raise LinearAPIError(f"could not create label {name}")
            known[name] = made["issueLabel"]["id"]
        return known[name]

    exit_date = (date.fromisoformat(today) + timedelta(days=ICEBOX_DAYS)).isoformat()
    done = {"parked": 0, "refilled": 0, "expired": 0, "stamped": 0, "failed": 0}
    budget = [limit]

    def run(kind, issues, steps):
        for i in issues:
            if budget[0] <= 0:
                return
            budget[0] -= 1
            try:
                for query, variables in steps(i):
                    r = graphql(query, variables) or {}
                    if not next(iter(r.values()), {}).get("success"):
                        raise LinearAPIError(f"{i['identifier']}: write refused: {r}")
                done[kind] += 1
            except Exception:
                done["failed"] += 1

    def add(i, name):
        return (ISSUE_ADD_LABEL, {"id": i["id"], "labelId": label_id(name)})

    def rem(i, name):
        return (ISSUE_REMOVE_LABEL, {"id": i["id"], "labelId": label_id(name)})

    def due(i, value):
        return (ISSUE_SET_DUE, {"id": i["id"], "input": {"dueDate": value}})

    # Expiry first: the ticket must leave icebox for E2 before anything else.
    run("expired", plan["expire"], lambda i: [add(i, PARKED_LABEL), rem(i, ICEBOX_LABEL)])
    run("refilled", plan["refill"], lambda i: [rem(i, ICEBOX_LABEL), due(i, None)])
    run("parked", plan["park"], lambda i: [due(i, exit_date), add(i, ICEBOX_LABEL)])
    run("stamped", plan["stamp"], lambda i: [due(i, exit_date)])
    return done


def cmd_label(args) -> int:
    """Add a label to an issue, without disturbing the labels already on it.

    WHY THIS EXISTS (ASK-275). linear-triage.py has classified issues as
    `needs-scope` since 2026-07-27, and its verdict has always been a COMMENT.
    Grepping that file for a label mutation returns zero. So the classifier was a
    producer with no machine-readable output: a human could read the verdict, and
    nothing in the loop could. The worker picker cannot filter on prose.

    Adding the label is what turns a refusal into something ready() can exclude.
    Before this, the only way to get a correctly-refused issue out of the queue
    was to relabel it `owner:assaf` -- the FOUNDER queue -- which is how ASK-149
    ended up there on 2026-07-30. A re-scope is engineering work, so it must not
    land on the founder.

    READ-MODIFY-WRITE, deliberately: Linear's issueUpdate takes labelIds as the
    COMPLETE set, so sending only the new id would silently strip every existing
    label, including owner:sana -- which would drop the issue out of the queue for
    the wrong reason and make it un-findable. The union is computed here and the
    result is verified below rather than assumed.
    """
    try:
        issue = graphql(ISSUE_LABELS, {"id": args.issue}).get("issue")
    except LinearAPIError as exc:
        print(f"BLOCK: {exc}", file=sys.stderr)
        return EXIT_USAGE
    if not issue:
        print(f"BLOCK: no issue {args.issue}", file=sys.stderr)
        return EXIT_USAGE

    current = {n["name"]: n["id"] for n in (issue.get("labels") or {}).get("nodes", [])}
    if args.name in current:
        # Idempotent on purpose: the worker may refuse the same issue twice before
        # the picker next runs, and a second call must not be an error.
        print(f"{issue['identifier']}: already labelled {args.name}")
        return EXIT_OK

    team_id = (issue.get("team") or {}).get("id")
    known = {n["name"]: n["id"]
             for n in ((graphql(TEAM_LABELS, {"t": team_id}).get("team") or {})
                       .get("labels") or {}).get("nodes", [])}
    label_id = known.get(args.name)
    if not label_id:
        made = graphql(LABEL_CREATE, {"input": {"name": args.name, "teamId": team_id}})
        created = (made or {}).get("issueLabelCreate") or {}
        if not created.get("success"):
            print(f"BLOCK: could not create label {args.name}: {created}", file=sys.stderr)
            return EXIT_USAGE
        label_id = created["issueLabel"]["id"]

    result = graphql(ISSUE_UPDATE, {
        "id": issue["id"],
        "input": {"labelIds": sorted(set(current.values()) | {label_id})},
    })
    updated = (result or {}).get("issueUpdate") or {}
    # CHECK THE MUTATION RESULT, same reason cmd_progress does (codex 2026-07-29):
    # a discarded return value turns a rejected write into a reported success, and
    # here that would mean the worker believes an issue is out of the queue while
    # the picker keeps handing it back -- an infinite, silent redispatch loop.
    if not updated.get("success"):
        print(f"BLOCK: Linear did not apply {args.name} to {issue['identifier']}. "
              f"Raw: {updated}", file=sys.stderr)
        return EXIT_USAGE
    print(f"{issue['identifier']}: labelled {args.name}")
    return EXIT_OK


def _lock_dir() -> str:
    """Where the per-issue write locks live.

    `~/.config/kipi` and not the system temp dir: the two processes that race
    here are a launchd sweep and an interactive worker, and on macOS those get
    DIFFERENT per-session TMPDIRs, so a lock taken there would be two locks and
    no mutual exclusion at all. The override exists for tests, which must not
    write into the operator's real config; production never sets it.
    """
    return os.environ.get("KIPI_LOCK_DIR") or os.path.expanduser("~/.config/kipi/locks")


class _IssueLock:
    """Serialise one issue's read-decide-write across processes on this host.

    WHY A LOCK AND NOT A SMARTER READ (codex, PR #77 round 4). cmd_unblock reads
    the labels, decides, and mutates. Two sweeps land in that window together --
    the worker runs the expiry before every pick and a scheduled sweep runs it on
    its own clock -- and then both see the label present, both call
    issueRemoveLabel, and both are answered `success: true`, because the live
    mutation is idempotent. Nothing in the answer distinguishes the process that
    took the label off from the one that asked for a label already gone. So both
    reported a recovery and both posted the permanent "the capability arrived"
    comment. A Linear comment cannot be deleted; the duplicate is on the issue
    forever. Round 3 fixed only the non-overlapping half of this, where the loser
    arrives after the winner has finished.

    Linear offers no conditional write to close it server-side, so it is closed
    where the concurrency actually is: both racers are processes on one Mac.
    flock is the right primitive rather than a lockfile-exists check because the
    kernel releases it when the holder dies, so a crashed sweep cannot wedge the
    recovery path permanently -- which would recreate the never-expiring block
    this whole issue exists to remove.

    BOTH failure directions refuse (codex, PR #77 round 5). Round 4 had the
    can't-CREATE case run unlocked, reasoning that a lock refusing every unblock
    is worse than the duplicate comment it prevents. That is wrong in the only
    direction that matters here. The two racers share one home directory, so a
    broken lock dir is not a coin flip that hits one of them -- it hits both, at
    the same time, and hands back exactly the unserialised read-decide-write this
    class exists to remove. The failure is silent and its damage is permanent:
    Linear comments cannot be deleted. A refusal is loud, writes nothing, leaves
    the issue in the state it was already in, and the sweep retries in 15 minutes.

    NO FALLBACK DIRECTORY, deliberately. A second location only serialises the
    two processes if both CHOSE it, and one process can fail on the primary
    (ENOSPC, EMFILE, a transient perms change) while the other succeeds -- then
    they hold two different locks, both believe they are serialised, and the
    duplicate lands anyway. Exclusion theatre is worse than a refusal, because a
    refusal is visible. And this is not the never-expiring block the issue
    removes: that block needed a HUMAN to delete a label, while this one clears
    itself the moment the directory works, which is a precondition every other
    part of the loop already has.

      - the lock cannot be CREATED (read-only home, a file where the dir goes):
        refuse, naming the path, so the operator fixes the directory instead of
        reading exit 1 as "Linear is down".
      - the lock cannot be ACQUIRED within LOCK_WAIT_SECONDS: refuse. The holder
        is past its own transport timeouts, and writing anyway is exactly the
        duplicate this class is here to stop. The sweep runs again in 15 minutes.
    """

    def __init__(self, issue: str):
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", issue) or "issue"
        self.path = os.path.join(_lock_dir(), f"unblock-{safe}.lock")
        self.fh = None
        self.held = False
        self.error = None

    def __enter__(self):
        import fcntl
        import time
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            self.fh = open(self.path, "a+")
        except OSError as exc:
            self.error = exc
            return self
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while True:
            try:
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.held = True
                return self
            except OSError:
                if time.monotonic() >= deadline:
                    return self
                time.sleep(0.05)

    def __exit__(self, *exc):
        if self.fh:
            self.fh.close()
        return False

    @property
    def refusal(self) -> "str | None":
        """Why this write must not go out, or None when the lock is held.

        One property for both directions so the caller cannot handle one and
        forget the other -- which is how the creation case shipped unlocked.
        """
        if self.held:
            return None
        if self.error is not None:
            return (f"the unblock lock at {self.path} could not be created "
                    f"({self.error}). Refusing to write without mutual exclusion: "
                    f"a second sweep in the same window posts a second permanent "
                    f"recovery comment, and Linear comments cannot be deleted. "
                    f"Fix the directory (or set $KIPI_LOCK_DIR); the next sweep "
                    f"clears the block with no human in the path.")
        return (f"another process has held the unblock lock for longer than "
                f"{LOCK_WAIT_SECONDS}s ({self.path}). Refusing to write blind -- "
                f"that is how one removal becomes two recovery comments. "
                f"The next sweep retries.")


def cmd_unblock(args) -> int:
    """Remove ONE label from an issue, keeping every other label on it.

    THE INVERSE OF cmd_label, AND IT DID NOT EXIST (ASK-288). The worker could
    apply `blocked:capability` and nothing in the fleet could take it off, so a
    park was permanent: the label removes the issue from the picker, and the
    Linear comment's "once it exists, remove this label" named a human as the
    only actor who could. Ten issues sat at that state on 2026-08-01 while the
    loop reported a healthy empty queue every 15 minutes.

    A block worth applying automatically is a block worth clearing
    automatically. capability_block_expiry.py is the caller: it re-tests the
    recorded probe and calls this only on an affirmative pass.

    NOT READ-MODIFY-WRITE (codex, PR #77). The first cut mirrored cmd_label:
    read every label, drop one, send the rest back through issueUpdate, which
    takes labelIds as the COMPLETE set. That makes the write a full-set
    overwrite carrying a snapshot taken seconds earlier -- so any label another
    actor added in between is silently deleted. This fleet runs a picker, a
    worker and this expiry sweep against ONE board, so a concurrent labeller is
    the normal case rather than a rare interleaving, and the label most likely
    to be added in that window is the one a second worker uses to claim the
    issue. Losing it would double-dispatch the issue that was just recovered.

    issueRemoveLabel names the single label and lets the server do the set
    arithmetic under its own lock. The read below is only to resolve the label
    NAME to an id and to answer "was it even applied"; nothing read there is
    written back.

    THE READ AND THE WRITE ARE ONE CRITICAL SECTION (codex, PR #77 round 4).
    Separating "did I remove it" from "was it already gone" only works if no
    other process can remove it between the two, which is what _IssueLock buys.
    See that class for why the lock is a host lock and why NEITHER failure
    direction -- cannot create, cannot acquire -- is allowed to write anyway.
    """
    with _IssueLock(args.issue) as lock:
        refusal = lock.refusal
        if refusal:
            print(f"BLOCK: {args.issue}: {refusal}", file=sys.stderr)
            return EXIT_USAGE
        return _unblock_locked(args)


def _unblock_locked(args) -> int:
    """cmd_unblock's body, running with this issue's write lock held."""
    try:
        issue = graphql(ISSUE_LABELS, {"id": args.issue}).get("issue")
    except LinearAPIError as exc:
        print(f"BLOCK: {exc}", file=sys.stderr)
        return EXIT_USAGE
    if not issue:
        print(f"BLOCK: no issue {args.issue}", file=sys.stderr)
        return EXIT_USAGE

    current = {n["name"]: n["id"] for n in (issue.get("labels") or {}).get("nodes", [])}
    if args.name not in current:
        # Idempotent, matching cmd_label: two expiry sweeps can overlap, and the
        # second must not be an error just because the first won.
        #
        # BUT IT IS NOT EXIT_OK EITHER (codex, PR #77 round 3). Returning 0 told
        # the caller "the label is gone" and the caller cannot tell that from
        # "the label is gone BECAUSE OF ME". capability_block_expiry counted the
        # loser of an overlapping sweep as a clear and posted a second permanent
        # "the capability arrived" comment onto an issue that already had one.
        # Linear comments cannot be deleted, so every duplicate is forever.
        #
        # This branch is the only place that knows the difference -- it is the
        # read that answered "was it even applied" -- so it reports the
        # difference rather than making the caller take the same read again and
        # race on it a second time. EXIT_NOOP is a success, not a failure: the
        # world is in the state the caller asked for.
        print(f"{issue['identifier']}: not labelled {args.name}, nothing to remove")
        return EXIT_NOOP

    result = graphql(ISSUE_REMOVE_LABEL,
                     {"id": issue["id"], "labelId": current[args.name]})
    updated = (result or {}).get("issueRemoveLabel") or {}
    # CHECK THE MUTATION RESULT (codex 2026-07-29, the same defect twice above):
    # a discarded return value here reports an un-parked issue that is still
    # parked, so the caller logs a recovery the picker will never see.
    if not updated.get("success"):
        print(f"BLOCK: Linear did not remove {args.name} from {issue['identifier']}. "
              f"Raw: {updated}", file=sys.stderr)
        return EXIT_USAGE
    print(f"{issue['identifier']}: removed {args.name}")
    return EXIT_OK


def cmd_comments(args) -> int:
    """Print an issue's comment thread so an agent can READ what the other said.

    Why this exists: the review conversation between Sana and the codex reviewer
    is supposed to happen on the Linear issue (founder directive 2026-07-29), and
    an issue is the only place both agents can see. Before this, `progress` could
    write a comment but nothing could read one back, so each agent was posting
    into a channel it could not hear.

    Prints plain text, not JSON, on purpose: the consumer is an LLM reading its
    own prompt context, and a JSON blob costs tokens to restate as prose.
    """
    try:
        issue = graphql(ISSUE_COMMENTS, {"id": args.issue}).get("issue")
    except LinearAPIError as exc:
        print(f"BLOCK: {exc}", file=sys.stderr)
        return EXIT_USAGE
    if not issue:
        print(f"BLOCK: no issue {args.issue}", file=sys.stderr)
        return EXIT_USAGE

    nodes = (issue.get("comments") or {}).get("nodes") or []
    # SORT EXPLICITLY. Do not trust the API's order. Verified live on ASK-221
    # 2026-07-29: Linear returns this connection NEWEST-FIRST, and the first cut of
    # this verb documented and assumed oldest-first -- so `--last N` sliced the tail
    # of a descending list and returned the OLDEST N. It hid the Codex reply that
    # arrived 4 seconds after the request, through two turns of looking straight at
    # it. My own test passed because its fixture was hand-written ascending: the
    # exact defect Codex flagged in this same session (a fixture built from the
    # author's mental model rather than from what the producer emits), committed
    # twice in one day. Sorting here makes the order a property of this function
    # instead of an assumption about a remote API.
    nodes.sort(key=lambda n: n.get("createdAt") or "")
    if args.agent:
        # MATCH THE ATTRIBUTION MARKER, NOT ANY MENTION. `progress` writes the
        # author as the literal first line "**<who>** · <stamp>", so `**sana**` is
        # the author and a bare "sana" anywhere else is just prose ABOUT Sana.
        #
        # Codex found the bare-substring version on 2026-07-29 (minor,
        # linear-sync.py:699) and it was a live bug, not a hypothetical: the
        # reviewer's own comment body contains the sentence "Sana: reply to this
        # comment on THIS issue", so `--agent sana` returned the REVIEWER's comment
        # as if Sana had written it. My own test passed because its fixture never
        # put the word "sana" inside the reviewer's comment. The real prompt does.
        # ANCHOR TO THE FIRST LINE, not anywhere in the body. `progress` writes the
        # author as the literal first line "**<who>** · <stamp>", so that line IS the
        # attribution and everything after it is prose.
        #
        # Codex found the whole-body version on 2026-07-30 (minor, reproducer with
        # real output): a comment authored by codex-reviewer whose prose contains the
        # markdown `**sana**` was attributed to Sana. Third time in one session that
        # my fixture missed the shape that breaks it -- the earlier regression case
        # covered the bare text "Sana:" and not the marker token itself, so the suite
        # stayed green over a live bug. See feedback-fixtures-from-producers.
        # MATCH THE COMPLETE PRODUCER-OWNED PREFIX, delimiter included. `progress`
        # emits exactly "**<who>** · <stamp>", so the attribution is the marker AND
        # the " · " that follows it. Without the delimiter, prose that merely OPENS
        # with a bold mention -- "**sana** please review this note" -- is read as
        # authorship.
        #
        # THIRD NARROWING OF THE SAME BUG, all three found by codex, each time
        # because I removed the case in front of me instead of the ambiguity:
        # bare substring -> marker anywhere in body -> marker at start of line ->
        # (now) the full attribution prefix. The delimiter is what makes this a
        # producer contract rather than a guess about prose.
        prefix = f"**{args.agent.lower()}** · "
        nodes = [n for n in nodes
                 if (n.get("body") or "").lstrip().split("\n", 1)[0].lower().startswith(prefix)]
    if args.last and args.last > 0:
        nodes = nodes[-args.last:]

    # THE DESCRIPTION, FOR A RUNNER THAT CANNOT READ LINEAR (ASK-5847). Codex's
    # Linear connector needed reauth on 2026-11-27, so the worker hands it the DoR
    # and the comments (which held the measured scope) inside its prompt.
    if getattr(args, "with_description", False):
        print(f"{issue['identifier']}: {issue['title']}\n")
        print((issue.get("description") or "(no description)").strip())
        print("\n=== comments ===")

    if not nodes:
        print(f"{issue['identifier']}: no comments match")
        return EXIT_OK

    print(f"{issue['identifier']}: {issue['title']}  ({len(nodes)} comment(s))")
    for n in nodes:
        who = (n.get("user") or {}).get("name") \
            or (n.get("botActor") or {}).get("name") or "unknown"
        print(f"\n--- {n.get('createdAt', '?')} · via {who} ---")
        print((n.get("body") or "").strip())
    return EXIT_OK


def cmd_remote(args) -> int:
    """Write the snapshot `plan --remote` expects, straight from the API.

    Before the API key existed this snapshot had to be hand-fetched in an agent
    session over MCP, which is why the rollout stalled at one repo per session.
    Reusing fetch_remote_state means the snapshot and the create-time guard read
    the SAME markers through the same code -- a second fetcher would be a second
    definition of "already exists", and the two would drift.
    """
    try:
        _team_id, project, keys = fetch_remote_state(args.team, args.repo)
    except LinearAPIError as exc:
        print(f"BLOCK: {exc}", file=sys.stderr)
        return EXIT_USAGE
    issues = [
        {"id": v["linear_id"], "identifier": v["identifier"],
         "description": f"<!-- kipi-key: {k} -->"}
        for k, v in keys.items()
    ]
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump({"project": project, "issues": issues}, fh, indent=2, ensure_ascii=False)
    print(
        f"{args.repo}: project={'found' if project else 'MISSING'}, "
        f"{len(issues)} existing keyed issue(s) -> {args.out}"
    )
    return EXIT_OK


def _producer_refusal(cli_producer, plan_producer) -> str:
    """An empty string when the named producer may create through this file, else the reason.

    The registry and its reader live beside this file
    (q-system/.q-system/ticket-producers.json, ticket_producers.py). Loaded by
    path, lazily, because other scripts import THIS file by path for its graphql
    client and must not need the gate's module on sys.path to do so. A reader
    that cannot be loaded refuses: the gate fails closed.
    """
    if cli_producer and plan_producer and cli_producer != plan_producer:
        return (f"--producer {cli_producer} and the plan's producer {plan_producer} disagree. "
                f"Name one.")
    producer = cli_producer or plan_producer or ""
    try:
        import importlib.util
        here = os.path.dirname(os.path.abspath(__file__))
        spec = importlib.util.spec_from_file_location(
            "ticket_producers", os.path.join(here, "ticket_producers.py"))
        tp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tp)
    except Exception as exc:  # noqa: BLE001 - any failure to load is a refusal
        return f"cannot load the gate's reader ticket_producers.py: {exc}. The gate fails closed."
    root = tp.repo_root()
    me = os.path.relpath(os.path.abspath(__file__), root).replace(os.sep, "/")
    return tp.refusal(producer, me, root) or ""


def cmd_create(args) -> int:
    """Apply a plan against live Linear. Dry by default; --apply to write.

    Gated (ASK-4205): the plan's producer must be registered with a consumer and
    an exit, and an issue is never created with no project. A refusal exits
    EXIT_REFUSED with the reason on stderr, before any write."""
    try:
        with open(args.plan, "r", encoding="utf-8") as fh:
            plan = json.load(fh)
    except OSError as exc:
        print(f"BLOCK: cannot read plan {args.plan}: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except json.JSONDecodeError as exc:
        # An empty or malformed plan must be a clean refusal, not a traceback:
        # this is the first thing a new operator hits, and a stack trace reads as
        # "the tool is broken" rather than "point me at a real plan file".
        print(
            f"BLOCK: plan {args.plan} is not valid JSON ({exc}). Generate one with "
            "`kipi linear plan --map <capability-map> --remote <snapshot> --out <plan>`.",
            file=sys.stderr,
        )
        return EXIT_USAGE
    if not isinstance(plan, dict) or not plan.get("repo"):
        print(f"BLOCK: plan {args.plan} has no 'repo' field", file=sys.stderr)
        return EXIT_USAGE
    repo = plan["repo"]

    # THE CREATION GATE (ASK-4205), before any network call, dry run included.
    # Founder, 2026-11-09: "What's the point of tickets that nothing can close?"
    # The audit that day measured 72.5 filed a day against 20 closed. A plan
    # names its producer, and the producer must have a registry row with a
    # consumer and an exit, or nothing is created. Dry runs are gated too: a dry
    # run that passes and an --apply that refuses would be two answers.
    why = _producer_refusal(getattr(args, "producer", None), plan.get("producer"))
    if why:
        print(f"REFUSED (creation gate): {why}", file=sys.stderr)
        return EXIT_REFUSED

    try:
        team_id, project, remote_keys = fetch_remote_state(args.team, repo)
    except LinearAPIError as exc:
        print(f"BLOCK: {exc}", file=sys.stderr)
        return EXIT_USAGE

    ledger = read_ledger()
    known = set(ledger) | set(remote_keys)

    want_project = plan.get("create_project")
    if project:
        want_project = None  # already exists remotely; never make a second one
    issues = [i for i in (plan.get("create_issues") or []) if i["key"] not in known]
    skipped = len(plan.get("create_issues") or []) - len(issues)

    # NO PROJECT, NO CREATE (ASK-4205, folding the inflow audit's R7). With no
    # project in Linear and none in the plan, the loop below sent issueCreate with
    # no projectId. The worker, the DoR drafter and the alert lane all skip a
    # ticket with no project, so it is one nothing picks up: 261 of 619 open
    # hand-filed tickets were that shape on 2026-11-09. The MCP path already
    # refuses it (linear_gate.py, RULE-2026-11-08-PROJECT); this is the API path.
    if issues and not project and not want_project:
        print(
            f"REFUSED (creation gate): {len(issues)} issue(s) for {repo} would be created with "
            f"no Linear project (none named {repo} on the board, and the plan has no "
            f"create_project). Re-run `plan`, which adds one, or create the project first.",
            file=sys.stderr,
        )
        return EXIT_REFUSED

    print(
        f"{repo}: would create project={'yes' if want_project else 'exists'}, "
        f"{len(issues)} issue(s), skipping {skipped} already known"
    )
    if not args.apply:
        print("dry run. re-run with --apply to write to Linear.")
        return EXIT_OK

    if want_project:
        data = graphql(
            PROJECT_CREATE,
            {
                "input": {
                    "name": want_project["name"],
                    "description": (
                        f"{want_project.get('summary', '')}\n\n"
                        f"<!-- kipi-key: {want_project['key']} -->"
                    ).strip(),
                    "teamIds": [team_id],
                }
            },
        )
        created = (data.get("projectCreate") or {}).get("project") or {}
        if not created.get("id"):
            print("BLOCK: projectCreate returned no project", file=sys.stderr)
            return EXIT_USAGE
        project = created
        # Append IMMEDIATELY. A crash before the next write must not lose the
        # record of a permanent object.
        append_ledger([{
            "key": want_project["key"], "kind": "project",
            "linear_id": created["id"], "identifier": created.get("name"),
            "source": "api-create",
        }])
        print(f"  created project {created.get('name')} ({created['id']})")

    made = 0
    for issue in issues:
        payload = {
            "title": issue["title"],
            "description": issue["description"],
            "teamId": team_id,
        }
        try:
            payload["description"] = _exec_ticket_gate().ensure(
                payload["title"], payload["description"], defect=True,
                check_hint="the capability check that filed it passes on its next linear-sync.py run.")
        except ValueError as exc:  # PlanTicketRefused: skip this one, file the rest
        # PR #1093 round 1: an uncaught refusal skipped this loop's own failure path.
            print(f"  not filed {issue['title'][:60]!r}: {exc}", file=sys.stderr)
            continue
        if project:
            payload["projectId"] = project["id"]
        try:
            data = graphql(ISSUE_CREATE, {"input": payload})
        except LinearAPIError as exc:
            # Stop on the first failure. Continuing would keep spending against a
            # broken condition (bad auth, rate limit) and the ledger's account of
            # what exists would drift from Linear.
            print(f"BLOCK after {made} create(s): {exc}", file=sys.stderr)
            return EXIT_USAGE
        node = (data.get("issueCreate") or {}).get("issue") or {}
        if not node.get("id"):
            print(f"BLOCK: issueCreate returned no issue for {issue['key']}", file=sys.stderr)
            return EXIT_USAGE
        append_ledger([{
            "key": issue["key"], "kind": "issue",
            "linear_id": node["id"], "identifier": node.get("identifier"),
            "source": "api-create",
        }])
        made += 1
        print(f"  {node.get('identifier')}  {issue['title'][:70]}")

    print(f"{repo}: created {made} issue(s). Ledger updated per create.")
    return EXIT_OK


def cmd_plan(args) -> int:
    with open(args.map, "r", encoding="utf-8") as fh:
        cmap = json.load(fh)
    repo = cmap.get("repo")
    if not repo:
        print("BLOCK: capability map has no 'repo' field", file=sys.stderr)
        return EXIT_USAGE
    caps = cmap.get("capabilities") or []

    # Collision check BEFORE anything else. Two capabilities that slugify to the
    # same key would silently become one issue, and the second would look "already
    # created" forever. Refuse the map instead of guessing which one wins.
    seen = {}
    for cap in caps:
        k = make_key(repo, cap.get("name", ""))
        if k in seen:
            print(
                f"BLOCK: '{cap.get('name')}' and '{seen[k]}' both slugify to {k}.\n"
                f"       Rename one in the capability map. Two capabilities sharing a\n"
                f"       dedup key would collapse into one permanent issue.",
                file=sys.stderr,
            )
            return EXIT_COLLISION
        seen[k] = cap.get("name")

    with open(args.remote, "r", encoding="utf-8") as fh:
        remote = json.load(fh)
    remote_keys, remote_project = parse_remote(remote)

    ledger = read_ledger()

    # Rehydrate: anything Linear knows about that the ledger does not. This is what
    # makes a lost ledger a no-op instead of 400 duplicates.
    rehydrate = [
        {"key": k, "kind": "issue", "linear_id": v["linear_id"],
         "identifier": v["identifier"], "source": "remote-rehydrate"}
        for k, v in remote_keys.items()
        if k not in ledger
    ]
    pkey = project_key(repo)
    if remote_project and pkey not in ledger:
        rehydrate.append({
            "key": pkey, "kind": "project",
            "linear_id": remote_project.get("id"),
            "identifier": remote_project.get("name"),
            "source": "remote-rehydrate",
        })
    if rehydrate:
        append_ledger(rehydrate)
        ledger = read_ledger()

    known = set(ledger) | set(remote_keys)

    create_issues = []
    rolled = []
    for i, cap in enumerate(caps):
        if not cap.get("track", True):
            continue
        if args.filter == "actionable" and _state_for(cap) == "Done":
            continue
        # UNWIRED is a survey finding, not a defect: "this script has no test and
        # no caller" is ONE decision for the repo (audit them, wire them, or delete
        # them), not N decisions. Filing it per script would make the founder groom
        # 25 items to make 1 call, and every one of those issues is permanent.
        # NEEDS_WORK and BROKEN stay individual: each is a distinct defect.
        if args.rollup and str(cap.get("status", "")).upper() == "UNWIRED":
            rolled.append(cap)
            continue
        issue = build_issue(repo, cap, i)
        if issue["key"] in known:
            continue
        create_issues.append(issue)

    if rolled:
        rollup = build_rollup(repo, rolled)
        if rollup["key"] not in known:
            create_issues.append(rollup)

    create_project = None
    if pkey not in known:
        create_project = {
            "key": pkey,
            "name": repo,
            "summary": (cmap.get("summary") or f"Capabilities of the {repo} repo.")[:255],
            "description": cmap.get("description") or "",
        }

    plan = {
        "repo": repo,
        # Read by `create`'s creation gate (ASK-4205): this plan's tickets come
        # from the capability rollout, whose registry row names their consumer.
        "producer": CAPABILITY_PRODUCER,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "create_project": create_project,
        "create_issues": create_issues,
        "skipped_known": len(caps) - len(create_issues),
        "rehydrated": len(rehydrate),
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(plan, fh, indent=2, ensure_ascii=False)

    print(
        f"{repo}: plan {len(create_issues)} issue(s), "
        f"project={'yes' if create_project else 'exists'}, "
        f"skipped {plan['skipped_known']} known, rehydrated {len(rehydrate)}"
    )
    return EXIT_OK


def cmd_record(args) -> int:
    with open(args.results, "r", encoding="utf-8") as fh:
        results = json.load(fh)
    records = []
    proj = results.get("project")
    if proj and proj.get("key"):
        records.append({"key": proj["key"], "kind": "project",
                        "linear_id": proj.get("linear_id"),
                        "identifier": proj.get("identifier")})
    for issue in results.get("issues") or []:
        if issue.get("key"):
            records.append({"key": issue["key"], "kind": "issue",
                            "linear_id": issue.get("linear_id"),
                            "identifier": issue.get("identifier")})
    n = append_ledger(records)
    print(f"recorded {n} object(s) to {ledger_path()}")
    return EXIT_OK


def cmd_key(args) -> int:
    print(make_key(args.repo, args.capability))
    return EXIT_OK


def cmd_status(args) -> int:
    """Answer 'which repos are done' without re-querying Linear."""
    ledger = read_ledger()
    repos = {}
    for key, rec in ledger.items():
        repo = key.split("/", 1)[0]
        bucket = repos.setdefault(repo, {"project": False, "issues": 0})
        if rec.get("kind") == "project" or key.endswith(PROJECT_SUFFIX):
            bucket["project"] = True
        else:
            bucket["issues"] += 1
    if not repos:
        print("ledger empty: no repos rolled out yet")
        return EXIT_OK
    print(f"{'repo':32} {'project':8} issues")
    for repo in sorted(repos):
        b = repos[repo]
        print(f"{repo:32} {'yes' if b['project'] else 'NO':8} {b['issues']}")
    print(f"\n{len(repos)} repo(s) in the ledger at {ledger_path()}")
    return EXIT_OK


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("plan", help="decide what to create; writes a plan JSON")
    p.add_argument("--map", required=True, help="path to a CAPABILITY-MAP.json")
    p.add_argument("--remote", required=True, help="snapshot of what Linear already has")
    p.add_argument("--out", required=True, help="where to write the plan")
    p.add_argument("--filter", choices=["all", "actionable"], default="all")
    p.add_argument("--rollup", action="store_true",
                   help="collapse UNWIRED engines into one audit issue per repo")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("record", help="append created objects to the ledger")
    p.add_argument("--results", required=True)
    p.set_defaults(func=cmd_record)

    p = sub.add_parser("key", help="print the dedup key for a repo/capability pair")
    p.add_argument("--repo", required=True)
    p.add_argument("--capability", required=True)
    p.set_defaults(func=cmd_key)

    p = sub.add_parser("progress", help="post a progress note onto an issue")
    p.add_argument("issue", help="issue identifier, e.g. ASK-113")
    p.add_argument("note", help="what happened, in one or two sentences")
    p.add_argument("--agent", help="who is reporting (default: $KIPI_AGENT or sana)")
    p.add_argument("--evidence", help="the command and its real output")
    p.set_defaults(func=cmd_progress)

    p = sub.add_parser("label", help="add one label to an issue, keeping the rest")
    p.add_argument("issue", help="issue identifier, e.g. ASK-148")
    p.add_argument("name", help="label to add, e.g. needs-scope")
    p.set_defaults(func=cmd_label)

    p = sub.add_parser("requeue",
                       help="move a started issue back to Backlog with a one-line comment")
    p.add_argument("issue", help="issue identifier, e.g. ASK-2058")
    p.add_argument("--exit", required=True,
                   help="the run exit that sent it back: fail, cap, park or dormant")
    p.add_argument("--why", default="", help="one line of detail, e.g. rc=1, attempt 2 of 3")
    p.add_argument("--agent", help="who is reporting (default: $KIPI_AGENT or sana)")
    p.set_defaults(func=cmd_requeue)

    p = sub.add_parser("done", help="move an issue to Done with the evidence that its outcome already holds")
    p.add_argument("issue", help="issue identifier, e.g. ASK-7377")
    p.add_argument("--evidence-file", required=True, help="file holding the commands run and their real output")
    p.add_argument("--agent", help="who is reporting (default: $KIPI_AGENT or sana)")
    p.set_defaults(func=cmd_done)

    p = sub.add_parser("close", help="cancel one issue reversibly, reason and undo in a comment (dry unless --apply)")
    p.add_argument("issue")
    p.add_argument("--reason", required=True, help="the decision and its evidence, posted as the comment")
    p.add_argument("--source", required=True, help="who decided, e.g. 'the ASK-6627 verdict review'")
    p.add_argument("--apply", action="store_true")
    p.set_defaults(func=cmd_close)

    p = sub.add_parser("reopen", help="undo a verdict close: canceled back to Backlog (dry unless --apply)")
    p.add_argument("issue")
    p.add_argument("--reason", default="")
    p.add_argument("--apply", action="store_true")
    p.set_defaults(func=cmd_reopen)

    p = sub.add_parser("back-in-progress", help="put a Done ticket back to In Progress while its PR holds work")
    p.add_argument("issue")
    p.add_argument("--pr", required=True, action="append", type=int,
                   help="an open PR that still holds work; repeat for every PR of the ticket")
    p.add_argument("--agent", help="who is reporting (default: $KIPI_AGENT or sana)")
    p.set_defaults(func=cmd_back_in_progress)

    p = sub.add_parser("unblock", help="remove one label from an issue, keeping the rest")
    p.add_argument("issue", help="issue identifier, e.g. ASK-288")
    p.add_argument("name", help="label to remove, e.g. blocked:capability")
    p.set_defaults(func=cmd_unblock)

    p = sub.add_parser("comments", help="read an issue's comment thread")
    p.add_argument("issue", help="issue identifier, e.g. ASK-221")
    p.add_argument("--agent", help="only comments whose body names this agent")
    p.add_argument("--last", type=int, default=0, help="only the N most recent")
    p.add_argument("--with-description", action="store_true",
                   help="print the issue description (its DoR) before the comments")
    p.set_defaults(func=cmd_comments)

    p = sub.add_parser("remote", help="fetch the remote snapshot plan --remote wants")
    p.add_argument("--repo", required=True)
    p.add_argument("--team", default="ASK")
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_remote)

    p = sub.add_parser("create", help="apply a plan to live Linear (dry unless --apply)")
    p.add_argument("--plan", required=True, help="plan JSON from `plan`")
    p.add_argument("--team", default="ASK", help="Linear team KEY (default ASK)")
    # Dry by default and --apply to write, because nothing here can undo a create
    # (no delete or archive mutation, module docstring), so this tool cannot take
    # back an accidental run.
    p.add_argument("--apply", action="store_true", help="actually write to Linear")
    p.add_argument("--producer",
                   help="registry id of who is filing (q-system/.q-system/ticket-producers.json); "
                        "default: the plan's `producer` field")
    p.set_defaults(func=cmd_create)

    p = sub.add_parser("status", help="which repos are rolled out")
    p.set_defaults(func=cmd_status)

    args = ap.parse_args()
    return args.func(args)



def _exec_ticket_gate():
    """exec_ticket_gate.py beside this file: the one owner of RULE-2026-12-11-EXECTICKET
    (ASK-6861). Every Linear create path runs it; test_exec_ticket_gate.py fails CI
    on a create path that does not."""
    import importlib.util as _ilu
    import os as _os
    spec = _ilu.spec_from_file_location(
        "exec_ticket_gate", _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                                          "exec_ticket_gate.py"))
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


if __name__ == "__main__":
    sys.exit(main())
