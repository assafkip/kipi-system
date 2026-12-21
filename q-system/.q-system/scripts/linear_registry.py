#!/usr/bin/env python3
"""The ONE reader of instance-registry.json for Linear-project reachability (ASK-1951).

WHY THIS FILE EXISTS
--------------------
`linear-worker.sh` resolved two facts from the registry inside a `python3 -`
heredoc: this repo's board name, and the set of board names whose checkout is on
this machine. ASK-1951 needs a THIRD consumer -- a check that fails when an
owner:sana issue sits on a project no checkout backs -- and the only honest way
to add it is to read the same derivation, not to retype it.

Retyping is the failure this file refuses. A copied list agrees on the day it is
written, which is what makes it look safe, and it keeps agreeing until the real
value moves; then the copy goes on asserting the old contract and PASSES
(lessons/derive-a-value-from-its-owner-never-restate-it-in-a-test). ASK-729
already recorded that the project-name derivation was duplicated between the
worker and spillover-promote.py. This is that one read, now importable.

THE ALIAS IS A FIELD, NOT A GUESS (ASK-840). A row's `name` was once read as if
it WERE the Linear project name. Nothing required those namespaces to agree and
measured against the live board they do not, so `linear_project` states the
mapping and `name` is only the fallback.

THE SKELETON ROW IS A CHECKOUT TOO (ASK-1951). The heredoc iterated
`reg["instances"]` only. `skeleton` is a SIBLING key, so the skeleton's own board
project -- `kipi-system`, which holds more dispatchable issues than any other --
resolved to no checkout at all. Measured against the live board 2026-09-26: 124
of the 137 issues this resolver called unreachable were `kipi-system`, whose
checkout is on disk and is the very repo the worker runs in. Reporting a present
checkout as absent is the same defect ASK-1951 is about, pointed the other way,
and it would have made the new check red forever on its own skeleton.

registry_ok travels separately and is NOT the same as an empty list. An
unreadable registry means reachability is UNKNOWN; reporting unknown as
unreachable fires a false alarm on every project at once.
"""
from __future__ import annotations

import json
import sys
import os


def linear_project(entry: dict) -> str:
    """The name this row carries ON THE BOARD. Explicit field first, name second."""
    if not isinstance(entry, dict):
        return ""
    return (entry.get("linear_project") or entry.get("name") or "").strip()


def _rows(reg):
    """Every registry row that can back a checkout, skeleton included.

    The skeleton is a single object under its own key, not a member of
    `instances`; yielding it here is what keeps `kipi-system` from resolving to
    nothing. `standalone` and `eliminated` are deliberately NOT yielded: a
    standalone repo carries no q-system and is not a dispatch target, and an
    eliminated row names a path that is gone by definition.
    """
    if isinstance(reg, dict):
        skel_row = reg.get("skeleton")
        if isinstance(skel_row, dict):
            yield skel_row
        entries = reg.get("instances", [])
    else:
        entries = reg
    if isinstance(entries, list):
        for e in entries:
            if isinstance(e, dict):
                yield e


def registry_facts(registry_path: str, target_repo: str | None = None,
                   overlay_path: str | None = None) -> dict:
    """Read the registry once and answer both reachability questions.

    Returns ``{"name", "local_repos", "ok", "skeleton_project", "repo_routes"}``.

    * ``name`` -- the board project of the row whose path IS ``target_repo``, or
      "" when no row matches. The caller decides the fallback; deriving one here
      would hide "no row claims this checkout" behind a basename guess.
    * ``local_repos`` -- one row per board project whose directory exists here,
      sorted, carrying the path and the pinned dispatch remote (``dispatch.expected_remote``;
      for the skeleton row only, its top-level ``remote``). The remote
      travels WITH the row because repo-preflight needs it and re-reading the
      registry to find it is the second reader ASK-729 refused to add.
    * ``ok`` -- False when the registry could not be read or parsed. Callers MUST
      treat False as UNKNOWN, never as unreachable.
    * ``skeleton_project`` -- who owns the project-unset population (ASK-839).
    """
    ok = True
    try:
        with open(registry_path) as fh:
            reg = json.load(fh)
    except Exception:
        reg, ok = [], False

    skel = os.path.realpath(target_repo) if target_repo else None
    name = ""
    local = []
    for e in _rows(reg):
        path = e.get("path")
        if not path:
            continue
        proj = linear_project(e)
        if skel and not name and os.path.realpath(path) == skel:
            name = proj
        if proj and os.path.isdir(path):
            dispatch = e.get("dispatch") if isinstance(e.get("dispatch"), dict) else {}
            # SKELETON ONLY: its row pins the remote under a top-level `remote`
            # (ASK-6627). Reading just dispatch.expected_remote sent the home repo to
            # repo-preflight with no remote: 297 issues reported REFUSED on
            # remote,credentials,branch-protection while the dispatcher enters it.
            # An instance row's top-level remote is not a dispatch consent, so no
            # other row gets this fallback.
            is_skel = isinstance(reg, dict) and e is reg.get("skeleton")
            local.append({"project": proj, "path": path,
                          "remote": dispatch.get("expected_remote")
                          or (e.get("remote") if is_skel else "") or ""})
    # THE PRIVATE OVERLAY (ASK-3526, KIPI_DISPATCH_TARGETS in kipi-dispatch.sh)
    # pins the remotes of client repos outside this public repo. An opted-in
    # overlay row supplies the remote for a checkout the registry already lists,
    # or adds a checkout the registry does not carry. Without this, the worker
    # would preflight a client repo with no pin and report it refused on
    # "remote" while the dispatcher enters it. Unreadable adds nothing.
    routes = repo_routes(reg)
    if ok and overlay_path:
        try:
            with open(overlay_path) as fh:
                ov = json.load(fh)
        except Exception:
            ov = {}
        by_real = {os.path.realpath(r["path"]): r for r in local}
        # Same rule as fleet_candidates: a recorded OFF in the public registry
        # is not switched on from the overlay, compared by realpath.
        off = {os.path.realpath(e["path"]) for e in _rows(reg) if e.get("path")
               and isinstance(e.get("dispatch"), dict) and e["dispatch"].get("enabled") is False}
        for e in _rows({"instances": ov.get("instances", [])} if isinstance(ov, dict) else []):
            d = e.get("dispatch") if isinstance(e.get("dispatch"), dict) else {}
            path = e.get("path")
            if not path or d.get("enabled") is not True or not d.get("expected_remote"):
                continue
            real = os.path.realpath(path)
            if real in off:
                continue
            if skel and not name and real == skel:
                name = linear_project(e)
            # A Repo: line naming an overlay-only client repo must route to it,
            # not fall to unreachable while its checkout sits on disk (ASK-5296).
            if linear_project(e):
                for alias in _repo_aliases(e):
                    routes.setdefault(alias, linear_project(e))
            row = by_real.get(real)
            if row is not None:
                row["remote"] = row["remote"] or d["expected_remote"]
            elif linear_project(e) and os.path.isdir(path):
                local.append({"project": linear_project(e), "path": path,
                              "remote": d["expected_remote"]})
    local.sort(key=lambda r: r["project"])

    skel_row = reg.get("skeleton") if isinstance(reg, dict) else None
    return {
        "name": name,
        "local_repos": local,
        "ok": ok,
        "skeleton_project": linear_project(skel_row) if isinstance(skel_row, dict) else "",
        "repo_routes": routes,
    }


# ROUTE BY THE DOR'S Repo: LINE (ASK-5296, sp-2ee8bfa2, sp-7f07a59e). Dispatch
# routed on the Linear project alone. ASK-4943 said "Repo: kipi-system" in its DoR,
# sat on a project that maps to ktlyst-saas-product, and got a ktlyst worktree; so
# did ASK-5041 and ASK-5085. Three dispatches spent, zero diffs, and the agent was
# the first thing to notice. The Repo: line is the routing signal because it is the
# only one that discriminates: inferring the repo from allowed-file paths cannot,
# since q-system/.q-system/scripts/* exists in every instance checkout too.
def _repo_aliases(e: dict) -> list:
    """Every spelling a DoR author uses for this row: board name, row name, dir, remote."""
    out = [linear_project(e), e.get("name") or ""]
    path = (e.get("path") or "").rstrip("/")
    if path:
        out.append(os.path.basename(path))
    dispatch = e.get("dispatch") if isinstance(e.get("dispatch"), dict) else {}
    for remote in (e.get("remote"), dispatch.get("expected_remote")):
        if isinstance(remote, str) and remote.strip():
            tail = remote.strip().rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1]
            out.append(tail[:-4] if tail.endswith(".git") else tail)
    return [a.strip().lower() for a in out if a and a.strip()]


def repo_routes(reg) -> dict:
    """Lower-cased repo alias -> board project. The skeleton is read first and the
    first row to claim an alias keeps it, so a collision never moves home work."""
    routes = {}
    for e in _rows(reg):
        proj = linear_project(e)
        if not proj:
            continue
        for alias in _repo_aliases(e):
            routes.setdefault(alias, proj)
    return routes


_TOKEN_TRIM = "*_`'\".,;:()[]<>"


def repo_line(description) -> str:
    """The repo a DoR names on a line of its own starting with Repo:, or "".

    Line-anchored on purpose: prose that mentions a Repo: line mid-sentence (this
    very defect's DoR quotes one in a table) must not route anything.
    """
    for line in (description or "").splitlines():
        s = line.strip().lstrip("*_`>-# ").strip()
        if s[:5].lower() != "repo:":
            continue
        words = s[5:].strip().strip(_TOKEN_TRIM).split()
        token = words[0].strip(_TOKEN_TRIM) if words else ""
        # A URL, an owner/repo slug or a git@host:owner/repo remote all name the
        # repo by their last segment. Kept verbatim, the home repo spelled as a URL
        # fell into UNREACHABLE in every checkout (PR #1161 review, minor 3).
        token = token.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1]
        return token[:-4] if token.lower().endswith(".git") else token
    return ""


def route_project(description, board_project, routes) -> str:
    """The board project an issue should be dispatched under.

    No Repo: line -> the board project, unchanged (today's behaviour). A Repo: line
    naming a registry row -> that row's board project. A Repo: line naming a repo
    the registry does not know -> the name itself, so it lands in the worker's
    EXISTING unreachable bucket naming the repo needed, never in a wrong worktree.
    """
    token = repo_line(description)
    if not token:
        return board_project
    return (routes or {}).get(token.lower()) or token


def local_by_project(facts: dict) -> dict:
    """Board project -> its local row, from the facts a single read produced."""
    return {r["project"]: r for r in facts.get("local_repos") or [] if r.get("project")}


def default_registry_path() -> str:
    """The skeleton's registry, which is the only copy that exists.

    The path being looked UP is the target; the registry doing the looking up is
    always the skeleton. An instance carries no instance-registry.json, so
    reading it relative to an instance would fall through to unreadable and
    report UNKNOWN -- which is why `ok` is carried at all.
    """
    # KIPI_INSTANCE_REGISTRY first (ASK-7062): kipi-job-pinned.sh sets it only for a job
    # whose template opts in, so a pinned registry reader sees the primary checkout's
    # machine-local rows. Unset everywhere else, so stall-sweep and the router keep
    # reading the same tree copy the pinned dispatcher reads.
    override = os.environ.get("KIPI_INSTANCE_REGISTRY")
    if override:
        return override
    env = os.environ.get("KIPI_SKEL")
    if env:
        return os.path.join(env, "instance-registry.json")
    here = os.path.dirname(os.path.realpath(__file__))
    return os.path.realpath(os.path.join(here, "..", "..", "..", "instance-registry.json"))


# WHICH CHECKOUT ONE ISSUE'S WORK LIVES IN (ASK-7765, ASK-7545). The dispatcher
# answers this per repo and exports KIPI_TARGET_REPO, which converge, the worker
# and the reviewer all inherit. A hand run of `kipi converge --issue X` exported
# nothing, so all three fell back to $SKEL for an issue on another board project:
# on 2026-12-21 the worker reviewed kipi-system PR #1036 for ASK-7494 (a consulting
# PR #1036), the reviewer refused, and converge asked kipi-system for the PR and
# stopped at exit 7. Same routing as the worker's pick (route_project over the
# same registry facts, overlay included), so the two can never disagree.
def checkout_for(issue: dict, facts: dict) -> str:
    """The local checkout path for ``issue`` (``project{name}`` + ``description``), or ""."""
    board = ((issue or {}).get("project") or {}).get("name") or ""
    proj = route_project((issue or {}).get("description"), board, facts.get("repo_routes") or {})
    row = local_by_project(facts).get(proj) or {}
    return row.get("path") or ""


def _cli(argv) -> int:
    """``checkout-for <ISSUE-ID> [--issue-json FILE]``: print the issue's checkout path.

    Exit 0 with a path, 3 when the issue's project has no checkout here, 4 when the
    issue or the registry could not be read, 5 when a fixture run would have reached
    live Linear. --issue-json is the offline seam: a fixture issue instead of the
    Linear call.
    """
    import argparse
    ap = argparse.ArgumentParser(prog="linear_registry.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("checkout-for")
    c.add_argument("issue")
    c.add_argument("--issue-json", default="")
    a = ap.parse_args(argv)
    # NO LIVE LINEAR FROM A FIXTURE (ASK-7765). The first cut of this lookup ran
    # inside test-converge.sh and asked the real board about its ASK-999, which
    # happened to exist. Any of these seams means a suite is driving converge;
    # only --issue-json or a loopback KIPI_LINEAR_API_URL may answer it then.
    # The URL counts only when it is loopback (PR #1321 review round 1, minor): a
    # fixture env carrying the real endpoint is still a fixture.
    from urllib.parse import urlparse
    host = urlparse(os.environ.get("KIPI_LINEAR_API_URL") or "").hostname or ""
    fixture = [k for k in ("KIPI_SKEL", "KIPI_STATE_DIR", "KIPI_CONVERGE_WORKER") if os.environ.get(k)]
    if not a.issue_json and fixture and host not in ("127.0.0.1", "localhost", "::1"):
        print(f"checkout-for {a.issue}: fixture run ({', '.join(fixture)} set), live Linear refused",
              file=sys.stderr)
        return 5
    try:
        if a.issue_json:
            with open(a.issue_json) as fh:
                issue = json.load(fh)
        else:
            import importlib.util
            here = os.path.dirname(os.path.realpath(__file__))
            spec = importlib.util.spec_from_file_location("ls", os.path.join(here, "linear-sync.py"))
            ls = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(ls)
            issue = ls.graphql("query($id:String!){issue(id:$id){identifier description project{name}}}",
                               {"id": a.issue}).get("issue") or {}
    except Exception as exc:
        print(f"checkout-for {a.issue}: issue unreadable: {str(exc)[:200]}", file=sys.stderr)
        return 4
    # The private overlay, defaulted by the worker's own rule (dispatch_targets_default
    # in linear-worker.sh): explicit wins; a fixture (KIPI_SKEL or
    # KIPI_DISPATCH_REGISTRY) never reads the live one.
    overlay = os.environ.get("KIPI_DISPATCH_TARGETS")
    if overlay is None and not os.environ.get("KIPI_SKEL") and not os.environ.get("KIPI_DISPATCH_REGISTRY"):
        overlay = os.path.expanduser("~/.config/kipi/dispatch-targets.json")
    facts = registry_facts(default_registry_path(), None, overlay or None)
    if not facts.get("ok"):
        print(f"checkout-for {a.issue}: registry unreadable", file=sys.stderr)
        return 4
    path = checkout_for(issue, facts)
    if not path:
        board = (issue.get("project") or {}).get("name") or "<no project>"
        print(f"checkout-for {a.issue}: project '{board}' has no checkout on this machine", file=sys.stderr)
        return 3
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli(sys.argv[1:]))
