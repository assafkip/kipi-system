#!/usr/bin/env python3
"""Parallel when we can, sequential when we have to (RULE-2026-12-15-PARALLEL, ASK-7123).

Founder, 2026-12-15: "Sequential when we have to, and parallel, concurrent when we can."

kipi-dispatch.sh asks this, and only this, whether one more converge run may start
in a repo that already has live runs. The answer is "parallel" only when every one
of these holds against EVERY live issue in that repo:

  * it is a different issue;
  * no blocks/duplicate link joins the two (Linear relations, or a prd-os
    `depends_on`): one needs the other's output, or they are one change;
  * both name their files (the DoR `**Files:**` line, parsed by prd_split.py, the
    same parser that turns it into allowed_files) and the two sets do not overlap;
  * free disk is at or over the worktree floor (worktree-disk-floor.py --check).

Anything this cannot prove -- a Linear read that failed, a DoR with no Files line, a
disk reading that failed -- comes out SEQUENTIAL. Why fail closed: the cost of a
wrong "parallel" is two unattended runs editing one file and handing back
conflicting PRs (ASK-223 vs live ASK-222, 2026-07-28, the reason ASK-811 held one
run per repo). The cost of a wrong "sequential" is one tick of waiting, which is
what the fleet did every tick before this existed.

CLI:
  parallel_eligibility.py decide --candidate ASK-N --live ASK-a[,ASK-b...]
        [--issues-json FILE]   offline issue payloads (tests, dry runs)
  Prints one line. Exit 0 = parallel (start it). Exit 1 = sequential (do not).
  Exit 2 = bad arguments (the caller treats that as sequential too).
"""
from __future__ import annotations

import argparse
import fnmatch
import importlib.util
import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

RULE_ID = "RULE-2026-12-15-PARALLEL"

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent.parent
PRD_SPLIT = REPO_ROOT / "plugins/prd-os/scripts/prd_split.py"
LINEAR_SYNC = HERE / "linear-sync.py"
DISK_FLOOR = HERE / "worktree-disk-floor.py"

# Linear relation types that make two issues one sequence. `related` is a
# pointer between topics, not an ordering, so it does not serialize.
SEQUENCING_RELATIONS = {"blocks", "duplicate"}
GLOB_CHARS = set("*?[")


@dataclass
class Item:
    id: str
    files: list[str] | None          # None = not declared, which is never "disjoint"
    links: set[str] = field(default_factory=set)
    note: str = ""                    # why files is None, for the log line


# --- file overlap ------------------------------------------------------------

def _norm(p: str) -> str:
    p = p.strip().strip("`").replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p.rstrip("/")


def _literal_prefix(p: str) -> str:
    for i, ch in enumerate(p):
        if ch in GLOB_CHARS:
            return p[:i]
    return p


def paths_overlap(a: str, b: str) -> bool:
    """True when an edit under `a` could touch a file under `b`.

    Every ambiguity resolves toward OVERLAP, because overlap only costs a wait:
      * a directory covers everything below it;
      * a glob matches what it matches, and two globs overlap when one literal
        prefix extends the other (we do not intersect glob languages);
      * a bare basename (`converge.sh`) may be any file with that name.
    """
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return True
    if a == b:
        return True
    if b.startswith(a + "/") or a.startswith(b + "/"):
        return True
    ga, gb = bool(GLOB_CHARS & set(a)), bool(GLOB_CHARS & set(b))
    if ga and gb:
        pa, pb = _literal_prefix(a), _literal_prefix(b)
        return pa.startswith(pb) or pb.startswith(pa)
    if ga or gb:
        pat, lit = (a, b) if ga else (b, a)
        if fnmatch.fnmatch(lit, pat) or fnmatch.fnmatch(lit, pat.rstrip("/*") + "/*"):
            return True
        # the pattern may name a directory the literal sits above or below
        pre = _literal_prefix(pat).rstrip("/")
        return bool(pre) and (lit.startswith(pre) or pre.startswith(lit + "/"))
    if "/" not in a or "/" not in b:
        return a.rsplit("/", 1)[-1] == b.rsplit("/", 1)[-1]
    return False


def shared_files(x: list[str], y: list[str]) -> list[tuple[str, str]]:
    return [(a, b) for a in x for b in y if paths_overlap(a, b)]


# --- the decision ------------------------------------------------------------

def pair_verdict(cand: Item, live: Item) -> tuple[bool, str]:
    if cand.id == live.id:
        return False, f"{cand.id} is itself the live run"
    if live.id in cand.links or cand.id in live.links:
        return False, f"{cand.id} and {live.id} are linked (depends_on / blocks / duplicate)"
    if cand.files is None:
        return False, f"{cand.id} declares no files ({cand.note or 'no DoR Files line'})"
    if live.files is None:
        return False, f"live {live.id} declares no files ({live.note or 'no DoR Files line'})"
    common = shared_files(cand.files, live.files)
    if common:
        a, b = common[0]
        return False, f"{cand.id} and {live.id} share files ({a} ~ {b})"
    return True, f"{cand.id} and {live.id} touch disjoint files and are not linked"


def decide(cand: Item, live: list[Item], disk_rc: int, disk_line: str = "") -> tuple[bool, str]:
    """Parallel only if the disk floor holds AND every live pair is independent.

    The floor is checked first and wins: an extra lane under the floor is how the
    disk reached 0 bytes on 2026-11-08 (ASK-3648) and how the 2026-12-13 lanes
    stalled at 4.1-5.6 GB (ASK-7055). rc 2 (could not measure) is NOT a pass here,
    unlike the floor's own callers: they proceed because refusing would hold the
    one run that keeps the fleet moving, while an EXTRA lane is optional work.
    """
    if disk_rc != 0:
        why = "under the floor" if disk_rc == 1 else "could not be measured"
        return False, f"sequential: free disk {why} ({disk_line.strip() or 'no reading'})"
    if not live:
        return True, f"parallel: no live run to conflict with ({RULE_ID})"
    for other in live:
        ok, why = pair_verdict(cand, other)
        if not ok:
            return False, f"sequential: {why} ({RULE_ID})"
    ids = ", ".join(o.id for o in live)
    return True, f"parallel: {cand.id} is independent of live {ids} ({RULE_ID})"


# --- inputs ------------------------------------------------------------------

def _load(name: str, path: Path):
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def dor_files(description: str) -> tuple[list[str] | None, str]:
    """allowed_files from a DoR, via prd_split's own parser -- one reading of the
    `**Files:**` line fleet-wide, so the scope the worker enforces and the scope
    this compares can never disagree."""
    ps = _load("kipi_prd_split", PRD_SPLIT)
    section = ps._dor_section(description or "")
    if section is None:
        return None, "no Definition of Ready"
    value = ps._dor_fields(section).get("files", "")
    if not value:
        return None, "DoR has no Files line"
    if ps._UNKNOWN_RE.search(value):
        return None, "DoR Files line says unknown"
    # prd_split reads ONLY the backticked spans when a line has any, so
    # "`a.py`, b.py" yields [a.py]. For a write scope that errs toward a loud
    # block; here a dropped path would read as "disjoint" and start a lane on a
    # shared file. So this takes the union of both readings: more paths, more
    # overlap, never less.
    paths = list(ps._extract_paths(value))
    for p in ps._extract_paths(value.replace("`", "")):
        if p not in paths:
            paths.append(p)
    if not paths:
        return None, "DoR Files line names no path"
    return paths, ""


def item_from_payload(ident: str, payload: dict) -> Item:
    links: set[str] = set(payload.get("depends_on") or [])
    for n in ((payload.get("relations") or {}).get("nodes") or []):
        if n.get("type") in SEQUENCING_RELATIONS:
            links.add(((n.get("relatedIssue") or {}).get("identifier")) or "")
    for n in ((payload.get("inverseRelations") or {}).get("nodes") or []):
        if n.get("type") in SEQUENCING_RELATIONS:
            links.add(((n.get("issue") or {}).get("identifier")) or "")
    links.discard("")
    files, note = dor_files(payload.get("description") or "")
    return Item(ident, files, links, note)


QUERY = (
    "query($id: String!) { issue(id: $id) { identifier description "
    "relations { nodes { type relatedIssue { identifier } } } "
    "inverseRelations { nodes { type issue { identifier } } } } }"
)


def fetch(ident: str, offline: dict | None) -> Item:
    try:
        if offline is not None:
            payload = offline.get(ident)
            if payload is None:
                return Item(ident, None, set(), "not in the offline payload")
        else:
            ls = _load("kipi_linear_sync", LINEAR_SYNC)
            payload = (ls.graphql(QUERY, {"id": ident}) or {}).get("issue")
            if not payload:
                return Item(ident, None, set(), "Linear returned no issue")
        return item_from_payload(ident, payload)
    except Exception as exc:  # noqa: BLE001 -- any read failure is "cannot prove", never a pass
        return Item(ident, None, set(), f"read failed: {exc!r}"[:160])


def disk_floor() -> tuple[int, str]:
    try:
        r = subprocess.run([sys.executable, str(DISK_FLOOR), "--check"],
                           capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        return r.returncode, (r.stdout or r.stderr)
    except Exception as exc:  # noqa: BLE001
        return 2, f"disk-floor did not run: {exc!r}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or RULE_ID).splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("decide")
    d.add_argument("--candidate", required=True)
    d.add_argument("--live", default="")
    d.add_argument("--issues-json")
    args = ap.parse_args(argv)

    offline = None
    if args.issues_json:
        with open(args.issues_json, encoding="utf-8") as fh:
            offline = json.load(fh)
    live_ids = [x for x in (s.strip() for s in args.live.split(",")) if x]
    rc, line = disk_floor()
    if rc != 0:
        _, why = decide(Item(args.candidate, None), [], rc, line)
        print(why)
        return 1
    cand = fetch(args.candidate, offline)
    live = [fetch(i, offline) for i in live_ids]
    ok, why = decide(cand, live, rc, line)
    print(why)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
