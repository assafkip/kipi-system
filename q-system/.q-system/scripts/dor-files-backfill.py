#!/usr/bin/env python3
"""One pass: give open owner:sana tickets a Files line the parallel gate can read.

ASK-7125, the backfill half. linear-dor-drafter.py now refuses to write a DoR whose
`**Files:**` line parallel_eligibility.dor_files() cannot read, which fixes INFLOW.
The tickets already on the board are untouched by that, and they are the ones the
dispatcher is picking from tonight.

MEASURED 2026-12-15, 81 open owner:sana issues:

    readable Files line      1
    no Definition of Ready  48   <- not this script's job; the drafter writes those
    DoR has no Files line    24   <- THIS SCRIPT. The paths are IN the ticket, under
                                     a label prd_split's parser does not map to
                                     `files`: `**Allowed files**`, `**Files.**` with
                                     a period, an unbolded `* Files:`
    says unknown              5   <- left alone, deliberately: see below
    path outside the repo     3   <- left alone, the paths really are outside

WHAT IT WILL NOT DO:

  * It never invents a path. Every path it writes is copied out of the ticket's own
    text. A ticket whose text yields nothing readable is reported and left exactly
    as it was, and it keeps running sequentially. That is the issue's own ruling:
    "Tickets with nothing readable stay sequential."
  * It never writes a line NARROWER than the ticket's own list. dor_files reads
    repo globs, bare basenames and extensionless directories; a span dropped from
    the line is a smaller blast radius than the ticket declared, and the gate then
    rules PARALLEL on two tickets that share a file. Sequential was never the bug.
    A token it cannot place refuses the whole ticket, naming the token.
  * It never overwrites a Files line the gate can already read.
  * It never touches a ticket that says `unknown`. That answer is the drafter
    prompt's sanctioned one and the honest state of a ticket whose next step is the
    worker's recon pass; rewriting it would be this script guessing.
  * It never edits anything but the one inserted line. The description is rebuilt as
    prefix + inserted line + the original bytes, so a human's words survive intact.
  * It writes nothing without --apply.

VERIFIED AGAINST THE READER, NEVER AGAINST ITSELF: every candidate description is
run back through parallel_eligibility.dor_files() before it is sent to Linear, and a
rewrite the gate still cannot read is DROPPED rather than written. A backfill that
trusted its own parser would fill the board with lines that look right and change
nothing, which is the defect it exists to clear.

CLI:
  dor-files-backfill.py              dry run: what it would write, and why not
  dor-files-backfill.py --apply      write them
  dor-files-backfill.py --limit N    stop after N candidates
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEAM_KEY = "ASK"
OWNER_LABEL = "owner:sana"
# Labels that mean "the paths this issue touches" to a human and nothing to
# prd_split._dor_fields, which only maps `files`. Ordered: the earlier the label,
# the more certain it is a path list rather than prose that mentions paths.
PATH_LABELS = ("files", "allowed files", "files.", "allowed-files", "paths",
               "files to touch", "source fix")


def _load(name: str, path: Path):
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    # Registered before exec: @dataclass resolves its own module through
    # sys.modules on Python 3.14 and raises AttributeError when it is absent.
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def gate():
    """parallel_eligibility.py: the ONE reader of a Files line (ASK-7125)."""
    return _load("kipi_parallel_eligibility", HERE / "parallel_eligibility.py")


def prd_split():
    return _load("kipi_prd_split", HERE.parent.parent.parent /
                 "plugins/prd-os/scripts/prd_split.py")


# --- reading paths out of a ticket -------------------------------------------

def _candidate_tokens(text: str) -> list:
    """Every whitespace/comma/backtick word in `text`, trimmed the way a path is."""
    out = []
    for raw in re.split(r"[\s,;`]+", text or ""):
        tok = raw.strip("()\"'<>").rstrip(".:")
        if tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
            tok = tok[2:-2]
        tok = tok.strip("*_")
        if tok:
            out.append(tok)
    return out


REPO = HERE.parent.parent.parent


def _verdict(tok: str, ps) -> str:
    """"keep", "drop" or "refuse" for one path-shaped token.

    The gate's own classes, in its order (parallel_eligibility.dor_files): a repo
    glob, a repo-relative path, a bare basename. Two questions dor_files never has
    to ask, because it reads a list somebody declared and this MINES one:

      * is an extensionless `a/b` a directory or a phrase? ASK-5765's
        `(before/after)` is the phrase, `q-system/.q-system/scripts` the
        directory, and the repo on disk is what separates them.
      * is `1.7.6` a bare basename? Token-shaped, dotted, and real on ASK-570 --
        an extension is letters, a version is not.

    "drop" is for a token that PROVABLY cannot be a repo span, which is a URL and
    nothing else: dropping it cannot narrow the line, because no file it could
    collide with exists. `~/.config/chief/instances.json` is NOT that -- it is a
    real file two tickets can share, so dropping it would rule them parallel, and
    it refuses instead.
    """
    if "://" in tok:
        return "drop"
    if tok.startswith(("/", "~", "\\")) or ".." in tok.split("/"):
        return "refuse"
    if set("*?[") & set(tok):
        return "keep" if re.fullmatch(r"[A-Za-z0-9_.*?\[\]\-/]+", tok) else "refuse"
    if not ps._PATH_TOKEN_RE.fullmatch(tok):
        return "refuse"
    if tok.endswith("/"):
        return "keep"
    last = tok.rsplit("/", 1)[-1]
    if "." in last:
        return "keep" if last.rsplit(".", 1)[-1].isalpha() else "refuse"
    return "keep" if (REPO / tok).is_dir() else "refuse"


def repo_paths_in(text: str, ps) -> tuple:
    """(paths to write, the path-shaped tokens this cannot place), in order.

    NO DECLARED SPAN IS EVER DROPPED (PR #1226 review r1, major 2). dor_files reads
    repo globs, bare basenames and extensionless directories; this function used to
    skip all three and write what was left. A line narrower than the ticket's own
    list is the worst outcome available here: the gate reads the smaller set, two
    tickets that really do share a file rule PARALLEL, and two lanes edit it at
    once. Sequential was never the bug; a false parallel is.

    So a token is either written or it refuses the ticket (recover_paths), and
    nothing in between. Prose words -- no separator and no dot, the same test
    dor_files makes -- are not path-shaped and are not tokens at all.
    """
    paths, seen, unplaceable = [], set(), []
    for tok in _candidate_tokens(text):
        if "/" not in tok and "." not in tok:
            continue
        verdict = _verdict(tok, ps)
        if verdict == "drop":
            continue
        if verdict == "refuse":
            if tok not in unplaceable:
                unplaceable.append(tok)
            continue
        if tok not in seen:
            seen.add(tok)
            paths.append(tok)
    return paths, unplaceable


def recover_paths(description: str, ps) -> tuple:
    """(paths, source_label) mined from the ticket's own DoR, or ([], reason).

    Only the Definition of Ready section is mined. Text above it is the founder's
    or a producer's prose, where a path is as likely to be an example as a target.
    """
    section = ps._dor_section(description or "")
    if section is None:
        return [], "no Definition of Ready"
    fields = ps._dor_fields(section)
    for label in PATH_LABELS:
        value = fields.get(label)
        if not value:
            continue
        if ps._UNKNOWN_RE.search(value):
            return [], f"`{label}` says the paths are unknown"
        found, refused = _mined(value, ps, label)
        if found or refused:
            return found, refused or label
    # _dor_fields cannot reach the two commonest live shapes, so they get a block
    # scan. MEASURED on the board 2026-12-15:
    #   `**Files.**` (ASK-6690) has a period, which _LABEL_LINE_RE's [A-Za-z ] class
    #     rejects outright, so the line is not a label at all;
    #   `**Allowed files**` (ASK-6919, ASK-6647) IS a label, but its paths sit after
    #     a blank line, and _dor_fields ends a value at the first blank line;
    #   `* Files:` unbolded (ASK-7112) is not a label either.
    # All three are "a header, then the paths". So: find the header, then take its
    # own tail plus the bullet block under it.
    label, value = _labelled_block(section)
    if label:
        if ps._UNKNOWN_RE.search(value):
            return [], f"`{label}` says the paths are unknown"
        found, refused = _mined(value, ps, label)
        if found or refused:
            return found, refused or label
    return [], "no readable repo-relative path in the Definition of Ready"


def _mined(value: str, ps, label: str) -> tuple:
    """(paths, "") to write, or ([], why) to refuse this ticket whole.

    Two ways a list refuses, both of them "leave the ticket exactly as it was and
    let it keep running sequentially", which is the state it is already in:

    1. A token nobody can place. Dropping it writes a line narrower than the list
       (review r1 major 2, the false-parallel defect); writing it declares a span
       the ticket never named (`before/after`, measured on ASK-5765). Neither is
       allowed, so the ticket is not touched and the token is named in the report.
    2. Every path is a bare basename. The gate reads those -- `converge.sh`
       overlaps any file with that name -- so such a line is honest and useless:
       the ticket reads as DECLARED, goes sequential anyway, and this sweep skips
       it as already readable forever after. A basename beside a real path is a
       different case and is written, because dropping it is the narrowing above.
    """
    found, unplaceable = repo_paths_in(value, ps)
    if unplaceable:
        return [], (f"cannot place {', '.join('`%s`' % t for t in unplaceable[:3])} "
                    f"from `{label}`; a narrower line would read as a false parallel")
    if found and all("/" not in p for p in found):
        return [], (f"`{label}` names only bare basenames ({', '.join(found[:3])}), "
                    f"which declare a ticket that still cannot go parallel")
    return found, ""


_BLOCK_HEADER_RE = re.compile(
    r"(?mi)^\s*(?:[-*+]\s+)?\*{0,2}\s*(files|allowed files|allowed-files|paths|"
    r"files to touch)\s*[:.]?\s*\*{0,2}\s*[:.]?\s*(.*)$"
)


_FIELD_BULLET_RE = re.compile(r"^\s*[-*+]\s+\*{0,2}[A-Za-z][A-Za-z \-]{0,40}\*{0,2}\s*:")


def _labelled_block(section: str) -> tuple:
    """(label, text) for the first path-list header in `section` and its block.

    The block is the header's own tail plus the bullet lines beneath it, blank
    lines skipped, stopping at the first non-blank line that is not a bullet. That
    is where a prose paragraph begins, and mining a paragraph for paths turns an
    example into a target.
    """
    lines = section.splitlines()
    for i, line in enumerate(lines):
        m = _BLOCK_HEADER_RE.match(line)
        if not m:
            continue
        label, buf = m.group(1).strip().lower(), [m.group(2)]
        for nxt in lines[i + 1:]:
            if not nxt.strip():
                continue
            # A LABELLED BULLET IS THE NEXT FIELD, not a path in this list (ASK-7760).
            # The lesson DoR's `* Done when:` and `* Owner:` bullets were read as the
            # Files list, and `q-system/lessons/` + `com.kipi.dispatch` were written
            # onto lesson tickets that never named a file.
            if _FIELD_BULLET_RE.match(nxt):
                break
            if re.match(r"^\s*[-*+]\s+\S", nxt):
                buf.append(nxt)
                continue
            break
        text = "\n".join(buf).strip()
        if text:
            return label, text
    return "", ""


# --- writing the line --------------------------------------------------------

def files_line(paths: list) -> str:
    """The one canonical shape. Backticked, because prd_split._split_candidates
    prefers backticked spans when a line has any, so marking them keeps the
    OTHER reader (issue_runner scope) reading the same set this one does."""
    return "- **Files:** " + ", ".join(f"`{p}`" for p in paths)


def patch_description(description: str, paths: list, ps) -> str:
    """`description` with a canonical Files line inserted into its DoR section.

    Inserted after the Outcome bullet when there is one, else at the top of the
    section. Nothing else in the description is rewritten -- every original byte
    is carried through, which is what keeps a human's words safe.
    """
    m = ps._DOR_HEADING_RE.search(description)
    if not m:
        raise ValueError("no Definition of Ready heading")
    head, rest = description[: m.end()], description[m.end():]
    line = files_line(paths)
    outcome = re.search(r"(?mi)^\s*(?:[-*+]\s+)?\*{0,2}outcome\*{0,2}\s*:.*$", rest)
    at = outcome.end() if outcome else 0
    before, after = rest[:at], rest[at:]
    # A DoR FIELD VALUE RUNS UNTIL THE NEXT LABEL OR THE NEXT BLANK LINE
    # (prd_split._dor_fields). So a Files line followed by an unlabelled paragraph
    # swallows it, and the paths read back as the paragraph's words. MEASURED by
    # this file's own end-to-end case before the terminator was added: the
    # ASK-6919 shape read back as ['...storage-move.py', '...test_storage_move.py',
    # 'Problem.', 'investigation/'], and two disjoint tickets both "shared"
    # `Problem.` so the pair came out sequential -- the exact defect the backfill
    # exists to clear, reintroduced by the backfill. Terminate the value.
    nxt = next((l for l in after.splitlines() if l.strip()), "")
    terminator = "\n" if ps._LABEL_LINE_RE.match(nxt) else "\n\n"
    return head + before + "\n" + line + terminator + after.lstrip("\n")


def plan_for(issue: dict, pe, ps) -> dict:
    """What this script would do to one issue, and why. No writes, no network."""
    desc = issue.get("description") or ""
    ident = issue.get("identifier") or "?"
    files, note = pe.dor_files(desc)
    if files is not None:
        return {"id": ident, "action": "skip", "why": f"already readable: {files}"}
    if note == "DoR Files line says unknown":
        return {"id": ident, "action": "skip",
                "why": "says unknown; its next step is the worker's recon, not a rewrite"}
    if note == "no Definition of Ready":
        return {"id": ident, "action": "skip",
                "why": "no Definition of Ready; linear-dor-drafter.py writes that"}
    paths, source = recover_paths(desc, ps)
    if not paths:
        return {"id": ident, "action": "skip", "why": f"nothing recoverable: {source}"}
    try:
        new_desc = patch_description(desc, paths, ps)
    except ValueError as exc:
        return {"id": ident, "action": "skip", "why": f"cannot place the line: {exc}"}
    # THE PROOF, against the reader and not against this file's own parser.
    got, why = pe.dor_files(new_desc)
    if got is None:
        return {"id": ident, "action": "drop",
                "why": f"rewrite still unreadable by the gate ({why}); not written"}
    return {"id": ident, "action": "write", "why": f"from `{source}`: {got}",
            "paths": got, "description": new_desc}


# --- Linear ------------------------------------------------------------------

ISSUES_Q = """query($t:String!,$a:String){issues(first:100, after:$a, filter:{
  team:{key:{eq:$t}},
  state:{type:{in:["backlog","unstarted","started"]}},
  labels:{name:{eq:"%s"}}}){
  pageInfo{hasNextPage endCursor}
  nodes{id identifier title description}}}""" % OWNER_LABEL

UPDATE_M = ("mutation($id:String!,$d:String!)"
            "{issueUpdate(id:$id,input:{description:$d}){success}}")


def fetch_open(ls) -> list:
    nodes, after = [], None
    while True:
        page = ls.graphql(ISSUES_Q, {"t": TEAM_KEY, "a": after})["issues"]
        nodes += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return nodes
        after = page["pageInfo"]["endCursor"]


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--apply", action="store_true",
                    help="write the lines; without it nothing is sent to Linear")
    ap.add_argument("--limit", type=int, default=0, help="stop after N write candidates")
    args = ap.parse_args(argv)

    pe, ps = gate(), prd_split()
    ls = _load("kipi_linear_sync", HERE / "linear-sync.py")
    plans = [plan_for(i, pe, ps) for i in fetch_open(ls)]

    writes = [p for p in plans if p["action"] == "write"]
    if args.limit:
        writes = writes[: args.limit]
    drops = [p for p in plans if p["action"] == "drop"]

    print(f"{len(plans)} open {OWNER_LABEL} issues; "
          f"{len(writes)} would gain a readable Files line, {len(drops)} dropped")
    for p in writes:
        print(f"  WRITE {p['id']}: {p['why']}")
    for p in drops:
        print(f"  DROP  {p['id']}: {p['why']}")
    if not args.apply:
        print("\ndry run. Re-run with --apply to write.")
        return 0

    # Re-read each issue immediately before writing: the description may have moved
    # since the fetch above (a drafter run, a person), and overwriting that with a
    # stale body would delete their words.
    done = 0
    for p in writes:
        fresh = ls.graphql("query($id:String!){issue(id:$id){id description}}",
                           {"id": p["id"]})["issue"]
        # The plan is RECOMPUTED from the fresh body, never replayed from the stale
        # one. If the body moved, the recomputed plan either writes the right line
        # for the new text or declines; it can never paste a body read minutes ago.
        again = plan_for({"identifier": p["id"],
                          "description": fresh.get("description") or ""}, pe, ps)
        if again["action"] != "write":
            print(f"  SKIP  {p['id']}: changed since the read ({again['why']})")
            continue
        ls.graphql(UPDATE_M, {"id": fresh["id"], "d": again["description"]})
        print(f"  wrote {p['id']}: {again['paths']}")
        done += 1
    print(f"\nwrote {done} of {len(writes)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
