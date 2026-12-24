#!/usr/bin/env python3
"""Count the open ASK tickets that fail the execution-ticket check (ASK-6861).

Rule-ID: RULE-2026-12-11-EXECTICKET

Reads the live board, runs exec_ticket_gate.check() on every open issue and
prints the count. Read-only: it never writes to Linear. The rewrite or close of
each failing ticket is a per-ticket call (is this code work or not), recorded on
the ticket itself; run this before and after and the two counts are the sweep.

  python3 exec-ticket-sweep.py                 # counts + failing list
  python3 exec-ticket-sweep.py --json          # every verdict, one per line
  python3 exec-ticket-sweep.py --closed 60     # Done in 60 days that closed on a plan
  python3 exec-ticket-sweep.py --capture DIR ASK-1 ASK-2 ...
        # write those issues' title+description verbatim as test fixtures,
        # with the Linear updatedAt they were read at (fixtures are captured,
        # never typed by hand)

Spillover and alert defect tickets are counted in their own bucket: they are
filed by machines that already name the code, so a failure there is a filer
defect, not a plan ticket.
"""
from __future__ import annotations

import importlib.util
import json
import re
import os
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("exec_ticket_gate", HERE / "exec_ticket_gate.py")
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)

API = "https://api.linear.app/graphql"
TEAM_KEY = "ASK"
OPEN_QUERY = """
query($team: String!, $after: String) {
  issues(first: 100, after: $after,
         filter: {team: {key: {eq: $team}}, state: {type: {nin: ["completed", "canceled"]}}}) {
    pageInfo { hasNextPage endCursor }
    nodes { identifier title description updatedAt url state { name type }
            labels { nodes { name } } }
  }
}"""
ONE_QUERY = ("query($id: String!) { issue(id: $id) { identifier title description updatedAt url"
             " state { type } attachments(first: 30) { nodes { url metadata } } } }")


def _key() -> str:
    env = os.environ.get("KIPI_LINEAR_API_KEY", "").strip()
    if env:
        return env
    return Path(os.path.expanduser("~/.config/kipi/linear-api-key")).read_text().strip()


def gql(query: str, variables: dict) -> dict:
    req = urllib.request.Request(API, data=json.dumps({"query": query, "variables": variables}).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": _key()})
    with urllib.request.urlopen(req, timeout=30) as r:
        out = json.load(r)
    if out.get("errors"):
        raise RuntimeError(out["errors"])
    return out["data"]


def open_issues() -> list:
    rows, after = [], None
    while True:
        page = gql(OPEN_QUERY, {"team": TEAM_KEY, "after": after})["issues"]
        rows += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return rows
        after = page["pageInfo"]["endCursor"]


def is_machine(issue: dict) -> bool:
    """Filed by a detector, not a person: its marker, chief's bot prefix, or the
    needs-triage label every automated filer sets (automated-filer-marking.md)."""
    d = issue.get("description") or ""
    labels = {n.get("name") for n in ((issue.get("labels") or {}).get("nodes") or [])}
    return (any(m in d for m in gate.MACHINE_MARKERS)
            or (issue.get("title") or "").startswith("chief-bot:")
            or "needs-triage" in labels)


_CAP_WORD = re.compile(r"\b[A-Z][a-z]{2,}\b")


def tree_vocabulary(root: Path, outdir: Path) -> set:
    """Capitalized words the tracked tree already carries, fixtures and data CSVs out."""
    import subprocess
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True)
    words = set()
    for rel in out.stdout.decode().split("\0"):
        p = root / rel
        if not rel or rel.endswith(".csv") or p.parent.resolve() == outdir.resolve():
            continue
        try:
            words |= set(_CAP_WORD.findall(p.read_text(encoding="utf-8", errors="ignore")))
        except OSError:
            continue
    return words


def unknown_names(text: str, vocabulary: set) -> list:
    """Capitalized words no tracked file carries: a person's name, until shown otherwise."""
    return sorted({w for w in _CAP_WORD.findall(text) if w not in vocabulary})


def capture(outdir: str, ids: list) -> int:
    """Write Linear tickets as test fixtures. This repo is PUBLIC.

    PR #1093 round 1 blocker: a captured ticket carried a third party's given
    name, which client-name-guard.py cannot see (it matches a fixed token list).
    A ticket whose text has a capitalized word no tracked file carries is not
    written; the word is printed masked. Pick an engineering-only ticket instead.
    """
    Path(outdir).mkdir(parents=True, exist_ok=True)
    vocab = tree_vocabulary(Path(__file__).resolve().parents[3], Path(outdir))
    rc = 0
    for i in ids:
        issue = gql(ONE_QUERY, {"id": i})["issue"]
        issue["captured_from"] = "linear-graphql"
        # The close guard judges merged PRs by their files, so the fixture keeps
        # the file lists GitHub returned at capture time.
        urls = gate.merged_pr_urls((issue.pop("attachments") or {}).get("nodes") or [])
        issue["merged_pr_files"] = {u: gate.pr_files(u) for u in urls}
        names = unknown_names(f"{issue.get('title') or ''}\n{issue.get('description') or ''}", vocab)
        if names:
            print(f"NOT captured {issue['identifier']}: {len(names)} word(s) no tracked file carries "
                  f"(masked: {', '.join(w[0] + '*' * (len(w) - 1) for w in names)})")
            rc = 1
            continue
        (Path(outdir) / f"{issue['identifier']}.json").write_text(json.dumps(issue, indent=2) + "\n")
        print(f"captured {issue['identifier']} (updatedAt {issue['updatedAt']})")
    return rc


CLOSED_QUERY = """
query($team: String!, $since: DateTimeOrDuration!, $after: String) {
  issues(first: 100, after: $after,
         filter: {team: {key: {eq: $team}}, state: {type: {eq: "completed"}}, completedAt: {gt: $since}}) {
    pageInfo { hasNextPage endCursor }
    nodes { identifier title description attachments(first: 30) { nodes { url metadata } } }
  }
}"""


def merged_prs_naming(ident: str):
    """Merged PRs on the owner's repos whose title or body names this ticket; None = could not read.

    [] used to stand for both, so a search GitHub refused flagged a Done ticket as closed with
    no merged PR (ASK-7444)."""
    import subprocess
    try:
        out = subprocess.run(["gh", "search", "prs", ident, "--owner", "assafkip", "--merged",
                              "--json", "repository,number,title,body", "--limit", "20"],
                             capture_output=True, text=True, timeout=30)
        if out.returncode != 0:
            return None
        rows = json.loads(out.stdout or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    rx = re.compile(rf"\b{re.escape(ident)}\b")
    return [f"{r['repository']['name']}#{r['number']}" for r in rows
            if rx.search(f"{r.get('title') or ''}\n{r.get('body') or ''}")]


def closed_sweep(days: int) -> int:
    """Done tickets closed on a plan: plan title, or plan-only merges / no PR with work left."""
    rows, after = [], None
    while True:
        page = gql(CLOSED_QUERY, {"team": TEAM_KEY, "since": f"-P{days}D", "after": after})["issues"]
        rows += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    flagged = []
    for it in rows:
        desc = it.get("description") or ""
        urls = gate.merged_pr_urls((it.get("attachments") or {}).get("nodes") or [])
        why = "plan title" if gate.check(it["title"], desc)["plan"] else ""
        if not why and gate.unchecked_items(desc):
            named = [] if urls else merged_prs_naming(it["identifier"])
            if named is None:
                print(f"could not read GitHub for {it['identifier']}: not judged this run")
                continue
            if not urls and not named:
                # Measured 2026-12-11: 13 of 13 Done tickets with no merged PR
                # ATTACHED had merged PRs that NAME them (work landed under a
                # sibling ticket's PR). Only a ticket no merged PR names is flagged.
                why = "no merged PR names it, unchecked Done-when"
            elif gate.plan_merge_close(desc, [gate.pr_files(u) for u in urls]):
                why = "plan/doc-only merges, unchecked Done-when"
        if why:
            flagged.append((it["identifier"], why, it["title"][:80]))
    for ident, why, title in flagged:
        print(f"CLOSED-ON-PLAN\t{ident}\t{why}\t{title}")
    print(f"closed_{days}d={len(rows)} closed_on_plan={len(flagged)}")
    return 0


def main(argv) -> int:
    if len(argv) > 1 and argv[1] == "--capture":
        return capture(argv[2], argv[3:])
    if len(argv) > 1 and argv[1] == "--closed":
        return closed_sweep(int(argv[2]) if len(argv) > 2 else 60)
    rows = open_issues()
    plan_only, machine_no_code, no_check = [], [], 0
    for it in rows:
        v = gate.check(it["title"], it.get("description") or "")
        if "--json" in argv:
            print(json.dumps({"id": it["identifier"], "ok": v["ok"], "reasons": v["reasons"],
                              "machine": is_machine(it), "title": it["title"]}))
        # PLAN-ONLY = the deliverable is a plan, or the text names no code at all.
        # A ticket that names its code but no check is thin, not a plan: it is
        # counted, and linear-dor-drafter.py is what writes its check.
        if v["plan"] or (not v["code"] and not is_machine(it)):
            plan_only.append((it, v))
        elif not v["code"]:
            machine_no_code.append(it)
        elif not v["check"]:
            no_check += 1
    if "--json" not in argv:
        for it, v in plan_only:
            print(f"PLAN-ONLY\t{it['identifier']}\t{it['state']['name']}\t"
                  f"{'; '.join(r.split(':')[0] for r in v['reasons'])}\t{it['title'][:90]}")
    print(f"open={len(rows)} plan_only={len(plan_only)} "
          f"plan_titled={sum(1 for _, v in plan_only if v['plan'])} "
          f"machine_filed_no_code_path={len(machine_no_code)} code_but_no_check={no_check}")
    return 1 if plan_only else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
