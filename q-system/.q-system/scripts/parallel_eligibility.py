#!/usr/bin/env python3
"""Parallel when we can, sequential when we have to (RULE-2026-12-15-PARALLEL, ASK-7123).

Founder, 2026-12-15: "Sequential when we have to, and parallel, concurrent when we can."

kipi-dispatch.sh asks this, and only this, whether one more converge run may start
in a repo that already has live runs. The answer is "parallel" only when every one
of these holds against EVERY live issue in that repo:

  * it is a different issue;
  * no Linear blocks/duplicate relation joins the two (the dispatcher's form of
    depends_on): one needs the other's output, or they are one change;
  * both name their files (the DoR `**Files:**` line, found by prd_split.py's
    section parser) with every path-shaped word readable as a repo path or glob,
    and the two sets do not overlap. A ticket with no Files line (or "unknown")
    uses the basenames of the files its body names instead (ASK-7473). A ticket
    that names no file anywhere is UNKNOWN SCOPE: it runs beside declared work,
    and only one unknown-scope run per repo at a time (ASK-7760);
  * free disk is at or over the worktree floor (worktree-disk-floor.py --check).

Anything this cannot prove -- a Linear read that failed, a Files line it cannot read, a
disk reading that failed -- comes out SEQUENTIAL. Why fail closed: the cost of a
wrong "parallel" is two unattended runs editing one file and handing back
conflicting PRs (ASK-223 vs live ASK-222, 2026-07-28, the reason ASK-811 held one
run per repo). The cost of a wrong "sequential" is one tick of waiting, which is
what the fleet did every tick before this existed.

CLI:
  parallel_eligibility.py decide --candidate ASK-N --live ASK-a[,ASK-b...]
        [--issues-json FILE]   offline issue payloads (tests, dry runs)
  parallel_eligibility.py conflicts --candidates "ASK-N ASK-M ..." --live ASK-a[,ASK-b...]
        Prints the candidates that may NOT start beside the live ones, comma-joined, from ONE
        Linear read. Exit 0 = the list is complete. Any other exit = it could not be made.
  Prints one line. Exit 0 = parallel (start it). Exit 1 = sequential (do not).
  Exit 2 = bad arguments (the caller treats that as sequential too).
"""
from __future__ import annotations

import argparse
import fnmatch
import importlib.util
import json
import re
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
    derived: bool = False             # files came from the ticket body, not a DoR
    unscoped: bool = False            # the ticket names no file anywhere (ASK-7760)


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


# A BODY-DERIVED SET IS NOT EXHAUSTIVE (PR #1300 review r1, major). "fix x.py and
# its test" derives only x.py, while another ticket names test_x.py, and an exact
# basename match read the two as disjoint. When either side is derived, files
# also collide on their stem: lower case, '-' as '_', no extension, no test_ /
# test- prefix and no _test / .test suffix. Errs toward sequential, like the rest.
def _stem(path: str) -> str:
    base = _norm(path).rsplit("/", 1)[-1].lower()
    base = base.split(".", 1)[0] if not base.startswith(".") else base
    base = base.replace("-", "_")
    for pre in ("test_",):
        if base.startswith(pre) and len(base) > len(pre):
            base = base[len(pre):]
    if base.endswith("_test") and len(base) > 5:
        base = base[:-5]
    return base


def shared_stems(x: list[str], y: list[str]) -> list[tuple[str, str]]:
    return [(a, b) for a in x for b in y if _stem(a) and _stem(a) == _stem(b)]


# --- the decision ------------------------------------------------------------

def pair_verdict(cand: Item, live: Item) -> tuple[bool, str]:
    if cand.id == live.id:
        return False, f"{cand.id} is itself the live run"
    if live.id in cand.links or cand.id in live.links:
        return False, f"{cand.id} and {live.id} are linked (blocks / duplicate)"
    # UNKNOWN SCOPE CONFLICTS ONLY WITH UNKNOWN SCOPE (ASK-7760). A ticket whose
    # DoR and body name no file at all (chief's lesson tickets: "decided by the
    # builder from recon") refused every parallel lane: 36 passes in 24 h, about
    # 22 tickets runnable at once on 2026-12-21. A declared Files line was never a
    # write scope either (decisions.md Residual), so the cost of a wrong guess is
    # the same conflicted PR. Two unknown-scope runs in one repo stay sequential.
    # An UNREADABLE line or a failed read is not unknown scope: it stays closed,
    # or `/Users/.../kipi-dispatch.sh` beside `kipi-dispatch.sh` reads parallel
    # again (PR #1216 review r1, major).
    if cand.files is None and live.files is None and cand.unscoped and live.unscoped:
        return False, f"{cand.id} and live {live.id} both name no file; one such run per repo"
    if cand.files is None and not cand.unscoped:
        return False, f"{cand.id} declares no files ({cand.note or 'no DoR Files line'})"
    if live.files is None and not live.unscoped:
        return False, f"live {live.id} declares no files ({live.note or 'no DoR Files line'})"
    if cand.files is None or live.files is None:
        blind = cand if cand.files is None else live
        return True, (f"{cand.id} and {live.id} are not linked and {blind.id} names no file; "
                      "it runs beside declared work (ASK-7760)")
    common = shared_files(cand.files, live.files)
    if common:
        a, b = common[0]
        return False, f"{cand.id} and {live.id} share files ({a} ~ {b})"
    if cand.derived or live.derived:
        near = shared_stems(cand.files, live.files)
        if near:
            a, b = near[0]
            return False, (f"{cand.id} and {live.id} name the same module ({a} ~ {b}); "
                           "a body-derived file set is not exhaustive")
    how = ""
    if cand.derived or live.derived:
        how = " (files derived from the ticket text: " + ", ".join(
            o.id for o in (cand, live) if o.derived) + ")"
    return True, f"{cand.id} and {live.id} touch disjoint files and are not linked{how}"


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
    # Said in the verdict, so dispatch.log shows which lanes rest on a body guess.
    guessed = [o.id for o in [cand, *live] if o.derived]
    how = f"; files derived from the ticket text for {', '.join(guessed)}" if guessed else ""
    blind = [o.id for o in [cand, *live] if o.unscoped]
    how += f"; {', '.join(blind)} names no file (ASK-7760)" if blind else ""
    return True, f"parallel: {cand.id} is independent of live {ids}{how} ({RULE_ID})"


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
    """The paths a DoR's `**Files:**` line declares, or None when it cannot say.

    prd_split finds the section and the Files value (one reading of WHERE the line
    is). The words in it are classed here, more strictly than prd_split's
    allowed_files: a span it would drop makes this return None instead. The two
    sets can differ, by design; this one only ever errs toward sequential."""
    ps = _load("kipi_prd_split", PRD_SPLIT)
    description = unwrap_autolinks(description or "")
    section = ps._dor_section(description)
    if section is None:
        return None, "no Definition of Ready"
    value = ps._dor_fields(section).get("files", "")
    if not value:
        return None, "DoR has no Files line"
    if ps._UNKNOWN_RE.search(value):
        return None, "DoR Files line says unknown"
    # NO DECLARED SPAN MAY VANISH (PR #1216 review r1, major). prd_split's
    # _extract_paths keeps only backticked spans when a line has any, and its
    # token regex silently drops `/abs`, `~/x` and globs. For a write scope a drop
    # errs toward a loud block; here the SURVIVING paths decide, so a shared file
    # written `/Users/.../kipi-dispatch.sh` in one DoR and `kipi-dispatch.sh` in the
    # other ruled "parallel". So every whitespace/comma/backtick word is classed
    # here: prose is skipped, a repo path or repo glob is kept, and anything
    # path-shaped this cannot place in the repo makes the whole line undeclared.
    paths: list[str] = []
    for raw in re.split(r"[\s,;`]+", value):
        tok = raw.strip("()\"'").rstrip(".:")
        if tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
            tok = tok[2:-2]
        if not tok or ("/" not in tok and "." not in tok):
            continue  # a prose word, or an annotation like (new)
        if tok.startswith(("/", "~", "\\")) or "://" in tok or ".." in tok.split("/"):
            return None, f"DoR Files names a path outside the repo ({tok[:80]})"
        if GLOB_CHARS & set(tok):
            if not _REPO_GLOB_RE.fullmatch(tok):
                return None, f"DoR Files names a span it cannot read ({tok[:80]})"
        elif not ps._PATH_TOKEN_RE.fullmatch(tok):
            return None, f"DoR Files names a span it cannot read ({tok[:80]})"
        if tok not in paths:
            paths.append(tok)
    if not paths:
        return None, "DoR Files line names no path"
    return paths, ""


_REPO_GLOB_RE = re.compile(r"[A-Za-z0-9_.*?\[\]\-/]+")

# Linear turns a bare `kipi-dispatch.sh` in issue text into
# [kipi-dispatch.sh](<http://kipi-dispatch.sh>). Read as written, that is a URL,
# and a Files line holding one was "a path outside the repo" (ASK-7472 and
# ASK-7424, 2026-12-20). Only a link whose target is its own text is unwrapped; a
# real link keeps its URL and stays unreadable.
_AUTOLINK_RE = re.compile(r"\[([^\]\s]+)\]\(<?https?://([^)>\s]+)>?\)")


def unwrap_autolinks(text: str) -> str:
    return _AUTOLINK_RE.sub(
        lambda m: m.group(1) if m.group(2).rstrip("/") == m.group(1) else m.group(0), text)


# FILES THE BODY NAMES, for a ticket whose DoR declares none (ASK-7473). Measured
# 2026-12-20: 24 of 27 ready kipi-system tickets had no Files line or "unknown",
# so no busy repo ever got a parallel lane. Most still name the script they are
# about. Every file-shaped word is cut to its BASENAME: a basename overlaps any
# same-named file anywhere (paths_overlap), so a guess errs toward sequential.
# A body that names no file stays undeclared. Not used when a Files line exists
# but cannot be read (a path outside the repo): that ticket said where it works.
_FILE_EXTS = ("py", "sh", "md", "csv", "json", "jsonl", "ndjson", "js", "mjs",
              "cjs", "ts", "tsx", "plist", "yml", "yaml", "toml", "txt", "diff",
              "patch", "html", "css", "sql", "cfg", "ini", "zsh")
_BODY_FILE_RE = re.compile(
    r"(?<![A-Za-z0-9_.\-])([A-Za-z0-9_.\-/~\\]*[A-Za-z0-9_\-]\.(?:%s))(?![A-Za-z0-9_\-])"
    % "|".join(_FILE_EXTS))
_DERIVABLE_NOTES = ("no Definition of Ready", "DoR has no Files line",
                    "DoR Files line says unknown", "DoR Files line names no path")


# A FILE THE TICKET ONLY CITES IS NOT A FILE IT CHANGES (ASK-7444). On 2026-12-23 11:48 to 11:52
# PT, 24 lanes were free and no run started: all three picks "shared" a file that neither ticket
# would edit. The names came from lines our own filing scripts write (who reads the ticket, who
# filed it, how it is proven, what NOT to touch) and from an RCA named as the source. A ticket that
# does change such a file says so in its Files line, which this never reads.
_CITING_LINE_RE = re.compile(
    r"^[\s>*\-\[\]]*(?:Consumer:|Not doing:|Done when:|Promoted from |Split from |Filed by |Stub written by |"
    r"This alert fired again |Action: promotes it to |alert-to-linear\.py)", re.I)
_CITED_DOC_RE = re.compile(r"^rca-.*\.md$")


def body_files(description: str) -> list[str]:
    names: list[str] = []
    for line in unwrap_autolinks(description or "").splitlines():
        if _CITING_LINE_RE.match(line.replace("`", "").replace("**", "")):
            continue
        for m in _BODY_FILE_RE.finditer(line):
            base = m.group(1).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
            if base and base not in names and not _CITED_DOC_RE.match(base):
                names.append(base)
    return names


def item_from_payload(ident: str, payload: dict) -> Item:
    # Only Linear relations: the shipped QUERY returns them. prd-os writes its
    # depends_on into spec frontmatter keyed by entry ids, which never match a
    # live Linear identifier, so reading it here would be a claim with no input
    # (PR #1216 review r1, minor 3).
    links: set[str] = set()
    for n in ((payload.get("relations") or {}).get("nodes") or []):
        if n.get("type") in SEQUENCING_RELATIONS:
            links.add(((n.get("relatedIssue") or {}).get("identifier")) or "")
    for n in ((payload.get("inverseRelations") or {}).get("nodes") or []):
        if n.get("type") in SEQUENCING_RELATIONS:
            links.add(((n.get("issue") or {}).get("identifier")) or "")
    links.discard("")
    description = payload.get("description") or ""
    files, note = dor_files(description)
    if files is None and note in _DERIVABLE_NOTES:
        derived = body_files(description)
        if derived:
            return Item(ident, derived, links, "files derived from the ticket text", True)
        return Item(ident, None, links, f"{note}; the body names no file", unscoped=True)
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


MANY = (
    'query($n: [Float!]) { issues(first: 250, filter: {team: {key: {eq: "ASK"}}, number: {in: $n}}) '
    "{ nodes { identifier description "
    "relations { nodes { type relatedIssue { identifier } } } "
    "inverseRelations { nodes { type issue { identifier } } } } } }"
)


def conflicts(cands: list[str], live_ids: list[str], offline: dict | None) -> list[str]:
    """The candidates that cannot run beside live_ids. Raises when the read fails: no list beats a
    short one. A ticket the read did not return is in the list."""
    ids = cands + live_ids
    if offline is None:
        ls = _load("kipi_linear_sync", LINEAR_SYNC)
        got = ls.graphql(MANY, {"n": [int(i.rsplit("-", 1)[1]) for i in ids]})["issues"]["nodes"]
        offline = {n["identifier"]: n for n in got}
    live = [fetch(i, offline) for i in live_ids]
    return [c for c in cands if not decide(fetch(c, offline), live, 0)[0]]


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
    c = sub.add_parser("conflicts")
    c.add_argument("--candidates", required=True)
    c.add_argument("--live", default="")
    c.add_argument("--issues-json")
    args = ap.parse_args(argv)

    offline = None
    if args.issues_json:
        with open(args.issues_json, encoding="utf-8") as fh:
            offline = json.load(fh)
    live_ids = [x for x in (s.strip() for s in args.live.split(",")) if x]
    if args.cmd == "conflicts":
        print(",".join(conflicts(args.candidates.split(), live_ids, offline)))
        return 0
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
