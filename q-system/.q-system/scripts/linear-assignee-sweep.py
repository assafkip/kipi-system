#!/usr/bin/env python3
"""No open ticket is ever assigned to the founder (ASK-7124).

THE RULING. Founder, 2026-12-15, voice, as transcribed: "We should change that.
Nothing should come to me."

THE DEFECT, MEASURED 2026-12-15 on team ASK: 10 open tickets carried a founder
account as assignee (ASK-2335, 6247, 7015, 7018, 7123, 6013, 1122, 6264, 6833,
6829), every one of them labelled owner:sana. The Chief main session unassigned
all 10 by hand. Nothing stopped it from happening again, and it did: ASK-6247 was
re-assigned 2.5 minutes after that manual clear (history row 2026-12-16T00:45:28Z)
and ASK-7018 again at 02:28:00Z.

WHERE IT COMES FROM, CAUGHT IN THE ACT. This ticket assigned ITSELF to the founder
while this script was being written, 2026-12-16T04:20:44Z, within one second of PR
#1222 being opened on branch sana/ask-7124. Its history reads, oldest of the three
first:

    04:20:44.470Z  botActor Linear   (no field change)
    04:20:44.574Z  actor Assaf Kipnis   state -> a started state
    04:20:44.671Z  actor Assaf Kipnis   assignee None -> Assaf Kipnis

That is Linear's GITHUB INTEGRATION: a linked pull request moves its issue to a
started state and assigns the PR author's Linear user. Every earlier case fits the
same clock -- ASK-7015 assigned 34 minutes after create, ASK-7018 16 minutes after,
ASK-6247 re-assigned 2.5 minutes after the Chief cleared it by hand.

THE API CANNOT TURN IT OFF (introspected 2026-12-16, every mutation enumerated).
The `github` integration is present on this workspace (Integration.service ==
"github") and the schema exposes no field for its assign behaviour:

  * no `GitHubSettings` type exists, and `IntegrationSettings` returns no fields;
  * `integrationsSettingsUpdate` takes `IntegrationsSettingsUpdateInput`, whose
    fields are only `slack*` and `microsoftTeams*` notification toggles;
  * the full mutation list holds 14 `integrationGithub*`/`integrationGitHub*`
    entries, all connect, commit, import or remove-code-access. None sets an
    assignee policy;
  * `userSettingsUpdate` exists, but `UserSettingsUpdateInput` carries no
    `autoAssignToSelf`, and that preference reads **false** already
    (userSettings.autoAssignToSelf), so the personal "assign to me when I change a
    status" setting is not the cause either.

So the behaviour lives inside Linear's GitHub integration and no mutation reaches
it. There is nothing left to switch off that this fleet can address, which is why
this sweep IS the enforcement rather than a stopgap in front of one.

RULED OUT FIRST, both measured the same day. Team ASK's own auto-assign settings
are off (cycleIssueAutoAssignStarted=False, cycleIssueAutoAssignCompleted=False,
defaultTemplateForMembers=None, defaultTemplateForNonMembers=None, templates=[]),
and no script in kipi-system writes an `assigneeId` at all (zero grep hits across
every .py, .sh, .js and .ts in the repo). The hand/agent door through
mcp__linear__save_issue is gated separately in exec_ticket_gate.py
(FOUNDER_ASSIGNEE_IDS); this sweep is the net under every door, including the
integration, which no gate in this repo can reach.

WHY NO ASSIGNEE AND NOT ANOTHER ONE. Linear refuses an app user as assignee or
delegate ("One or more app users lack the required capability."), so Sana cannot
hold it. The fleet picks work by the owner:sana label, not by assignee
(kipi-dispatch.sh has no assignee filter) and linear-claim.py's remote_collision
treats an empty assignee the same as his name, so clearing it costs the pickers
nothing.

WHAT IT DOES. One pass over the open board:
  * a ticket with no assignee is counted and left alone;
  * a ticket assigned to anyone who is not a founder account is counted, listed by
    name, and never touched;
  * a ticket assigned to a founder account gets ONE comment carrying SWEEP_MARKER,
    then assigneeId: null.

The owner LABEL is irrelevant here. Labels belong to linear-owner-sweep.py, which
this sweep never duplicates (ASK-7124 "Out of scope").

COMMENT FIRST, THEN THE WRITE, the way linear-owner-sweep.py does it. The comment
is looked up before it is posted, so a write that fails after its comment landed
is retried next hour with no second comment. A comment that fails stops that
ticket before its write, because an assignee removed with no recorded reason is a
silent change of who is accountable.

RE-READ BEFORE EVERY WRITE. The board walk is a snapshot. An assignee that changed
to a real person between the walk and the write is left alone, and so is a ticket
that closed in between.

THE FIXTURE CHOKEPOINT. --apply refuses under pytest, the same rail
linear-owner-sweep.py, linear-route.py and linear-triage-health.py carry. A suite
can never unassign a real ticket.

Usage:
    python3 linear-assignee-sweep.py                 # report only
    python3 linear-assignee-sweep.py --json          # the same, as JSON
    python3 linear-assignee-sweep.py --apply         # write, every ticket in scope

EXIT CODES
  0  measured, and every write it attempted landed
  2  usage error
  3  no Linear API key configured
  4  refused: --apply under pytest
  6  at least one write did not land (named in the output)
  9  incomplete: the board walk failed; nothing written
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import pathlib
import sys
import tempfile
from datetime import datetime, timezone

HERE = pathlib.Path(__file__).resolve().parent

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_NO_KEY = 3
EXIT_REFUSED_FIXTURE = 4
EXIT_WRITE_FAILED = 6
EXIT_INCOMPLETE = 9

SWEEP_MARKER = "kipi-assignee-sweep"
CLOSED_STATE_TYPES = ("completed", "canceled")
JOB_LABEL = "com.kipi.linear-assignee-sweep"

# The founder's two Linear accounts (ASK-7124). Ids, not names: a display name is
# editable in Linear and two of the five workspace users read "Assaf Kipnis".
FOUNDER_USER_IDS = (
    "0c1a55b1-1031-4056-adff-960fbba25187",  # assaf@ktlystlabs.com, the API key identity
    "0a96dacd-a849-4a8c-8dbc-93043b6e0a7a",  # assaf@askconsulting.io
)

# Job state lives outside every checkout (separate-worktrees.md).
EVIDENCE_PATH = (pathlib.Path.home() / ".local" / "state" / "kipi"
                 / "linear-assignee-sweep" / "last-run.json")

TEAM_QUERY = 'query($k:String!){teams(filter:{key:{eq:$k}}){nodes{id}}}'
BOARD_QUERY = """query($t:ID!,$a:String){issues(filter:{team:{id:{eq:$t}},
 state:{type:{nin:["completed","canceled"]}}},first:250,after:$a){
 nodes{id identifier title state{type} assignee{id name displayName}}
 pageInfo{hasNextPage endCursor}}}"""
# The re-read before a write: the assignee to see a hand-off that arrived after the
# walk, comments to find this job's own marker. 100 is a page, not a promise; the
# truncation flag rides along so "no marker on page one" is never read as "none".
ISSUE_QUERY = """query($id:String!){issue(id:$id){id identifier state{type}
 assignee{id name displayName} comments(first:100){nodes{body} pageInfo{hasNextPage}}}}"""
COMMENT_CREATE = """mutation($input:CommentCreateInput!){commentCreate(input:$input){success}}"""
ISSUE_UPDATE = """mutation($id:String!,$input:IssueUpdateInput!){issueUpdate(id:$id,input:$input){success}}"""


class WriteRefused(RuntimeError):
    """A write that did not land, with the step that refused it."""


# ---------------------------------------------------------------------------
# the pure half: no network, no clock
# ---------------------------------------------------------------------------

def assignee_id(issue: dict) -> str:
    return str(((issue.get("assignee") or {}).get("id") or "")).strip().lower()


def assignee_name(issue: dict) -> str:
    who = issue.get("assignee") or {}
    return str(who.get("name") or who.get("displayName") or who.get("id") or "unnamed")


def is_founder(issue: dict) -> bool:
    return assignee_id(issue) in {u.lower() for u in FOUNDER_USER_IDS}


def classify(issue: dict) -> str:
    """One of: closed, unassigned, other, unassign."""
    if ((issue.get("state") or {}).get("type")) in CLOSED_STATE_TYPES:
        return "closed"
    if not assignee_id(issue):
        return "unassigned"
    return "unassign" if is_founder(issue) else "other"


def plan(issues: list) -> dict:
    """The whole decision for one board walk. Pure: no network, no clock."""
    out: dict = {"unassign": [], "other": {}, "unassigned": 0, "closed": 0}
    for issue in issues:
        kind = classify(issue)
        if kind == "unassign":
            out["unassign"].append(issue)
        elif kind == "other":
            out["other"].setdefault(assignee_name(issue), []).append(issue.get("identifier"))
        else:
            out[kind] += 1
    return out


def comment_body(issue: dict) -> str:
    return (
        f"<!-- {SWEEP_MARKER}:{issue.get('identifier')} -->\n"
        f"**Unassigned from the founder.** Founder ruling 2026-12-15: \"Nothing should "
        f"come to me.\" No open ticket on this board carries a founder account as "
        f"assignee (ASK-7124).\n\n"
        f"This changes nothing about who works it. The fleet picks by the `owner:*` "
        f"label, not by assignee: `kipi-dispatch.sh` has no assignee filter and "
        f"`linear-claim.py` treats an empty assignee the same as his name. Linear "
        f"refuses an app user as assignee, so the target state is no assignee at all.\n\n"
        f"Written by `linear-assignee-sweep.py` ({JOB_LABEL}, hourly). To give this "
        f"ticket a different owner, change its `owner:*` label; that is "
        f"`linear-owner-sweep.py`'s job, not this one's."
    )


def marker_present(comment_nodes: list) -> bool:
    needle = f"<!-- {SWEEP_MARKER}:"
    return any(needle in (n.get("body") or "") for n in comment_nodes)


# ---------------------------------------------------------------------------
# the network half
# ---------------------------------------------------------------------------

def _load_sync():
    """linear-sync.py owns the transport, including the KIPI_LINEAR_API_URL seam."""
    spec = importlib.util.spec_from_file_location("linear_sync", HERE / "linear-sync.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def fetch_board(sync, team_key: str) -> list:
    """Open issues. Raises on a broken walk rather than reporting a short board."""
    team_id = sync.graphql(TEAM_QUERY, {"k": team_key})["teams"]["nodes"][0]["id"]
    issues, after = [], None
    while True:
        page = sync.graphql(BOARD_QUERY, {"t": team_id, "a": after})["issues"]
        issues += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    return issues


def apply_one(sync, issue: dict) -> str:
    """Write one ticket. Returns what happened; raises WriteRefused on a refused write."""
    fresh = ((sync.graphql(ISSUE_QUERY, {"id": issue["id"]}) or {}).get("issue")) or {}
    if not fresh:
        raise WriteRefused(f"{issue.get('identifier')}: re-read returned nothing")
    if ((fresh.get("state") or {}).get("type")) in CLOSED_STATE_TYPES:
        return "closed-since-walk"
    if not assignee_id(fresh):
        return "unassigned-since-walk"
    if not is_founder(fresh):
        return f"reassigned-since-walk to {assignee_name(fresh)}"

    comments = (fresh.get("comments") or {}).get("nodes") or []
    if not marker_present(comments):
        try:
            sync.graphql(COMMENT_CREATE,
                         {"input": {"issueId": fresh["id"], "body": comment_body(issue)}})
        except Exception as exc:
            # No reason recorded means no write. The next hour retries both halves.
            raise WriteRefused(f"{issue.get('identifier')}: comment refused ({exc})") from exc
    try:
        sync.graphql(ISSUE_UPDATE, {"id": fresh["id"], "input": {"assigneeId": None}})
    except Exception as exc:
        raise WriteRefused(f"{issue.get('identifier')}: unassign refused ({exc})") from exc
    return "unassigned"


def write_evidence(path: pathlib.Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".last-run.", suffix=".json")
    with os.fdopen(fd, "w") as fh:
        json.dump(payload, fh, indent=2, sort_keys=True)
    os.replace(tmp, path)


def main(argv: list) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--team", default=os.environ.get("KIPI_LINEAR_TEAM", "ASK"))
    ap.add_argument("--json", action="store_true", help="print the result as JSON")
    ap.add_argument("--apply", action="store_true", help="write (default: report only)")
    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:
        # --help is argparse's SystemExit(0) and is not a usage error. Collapsing
        # both into exit 2 would make `--help` look like a broken script to any
        # caller that reads the code (test_the_sweep_is_syntactically_loadable).
        return EXIT_OK if exc.code in (0, None) else EXIT_USAGE

    if args.apply and os.environ.get("PYTEST_CURRENT_TEST"):
        print("linear-assignee-sweep: REFUSED --apply under pytest.", file=sys.stderr)
        return EXIT_REFUSED_FIXTURE

    sync = _load_sync()
    try:
        sync.linear_api_key()
    except Exception as exc:
        print(f"linear-assignee-sweep: no Linear key configured ({exc})", file=sys.stderr)
        return EXIT_NO_KEY
    try:
        issues = fetch_board(sync, args.team)
    except Exception as exc:
        print(f"linear-assignee-sweep: board walk failed ({exc}); nothing written. Exit 9.",
              file=sys.stderr)
        return EXIT_INCOMPLETE

    p = plan(issues)
    written, failed = [], []
    if args.apply:
        for issue in p["unassign"]:
            try:
                written.append({"id": issue["identifier"], "did": apply_one(sync, issue)})
            except Exception as exc:
                # One refused write must not abandon the rest of the population.
                failed.append({"id": issue.get("identifier"), "error": str(exc)[:200]})

    result = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "applied": bool(args.apply),
        "open": len(issues),
        "founder_assigned": len(p["unassign"]),
        "founder_assigned_ids": [i.get("identifier") for i in p["unassign"]],
        "no_assignee": p["unassigned"],
        "other_assignees": p["other"],
        "written": written,
        "failed": failed,
    }
    if args.apply:
        try:
            write_evidence(EVIDENCE_PATH, result)
        except OSError as exc:
            print(f"linear-assignee-sweep: run evidence not written ({exc})", file=sys.stderr)
            failed.append({"id": "*", "error": "run evidence not written"})
            result["failed"] = failed

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        others = sum(len(v) for v in p["other"].values())
        print(f"linear-assignee-sweep: {len(issues)} open; {len(p['unassign'])} assigned to "
              f"a founder account; {p['unassigned']} with no assignee; {others} assigned to "
              f"somebody else (counted, left as is).")
        for who, ids in sorted(p["other"].items()):
            print(f"  other {who}: {', '.join(i for i in ids if i)}")
        for row in written:
            print(f"  WROTE {row['id']}: {row['did']}")
        for row in failed:
            print(f"  FAILED {row['id']}: {row['error']}", file=sys.stderr)
        if not args.apply:
            for issue in p["unassign"]:
                print(f"  would unassign {issue.get('identifier')} "
                      f"(currently {assignee_name(issue)})")
            print("report only. --apply to write.")
    return EXIT_WRITE_FAILED if failed else EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
