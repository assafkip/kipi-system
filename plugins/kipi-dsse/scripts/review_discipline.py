#!/usr/bin/env python3
"""review_discipline: the reviewer rules that code, not a prompt, must hold (ASK-6627).

ONE IMPLEMENTATION, THREE CALLERS. The later-round scope and closure filter was
embedded in pr-verdict-lib.sh (pr-review-agent.sh, ASK-6756). /prd-review and
/issue-review need the same two rules, and a second and third copy would drift the
way every prompt copy of these rules did. So the logic lives here and the three callers
import or exec it:
  - q-system/.q-system/scripts/pr-verdict-lib.sh runs this file as a CLI (`main`);
  - prd-os review_rounds.py + findings_writer.py call `drop_rows`;
  - kipi-dsse issue_findings.py calls `drop_rows`.
plugins/kipi-dsse/scripts/review_discipline.py is a byte-identical twin (a plugin cannot
import across plugin roots once installed); tests/test_review_discipline.py pins the twin.

THE RULES (founder 2026-12-15, "this can't be only enforced in prose. Must be code";
founder 2026-11-14, "one review per issue through pr-review-agent.sh, a second round only
for a blocker or major, delta only"):
  1. CLOSED. A finding an earlier round raised that the LAST earlier round did not raise
     again was closed. A current row matching a closed row reopens it: dropped.
  2. NO DELTA LINE. A row none of whose file:line locations falls inside a hunk of the
     delta is dropped, unless it is a STILL LIVE re-raise of the last earlier round.
  A blocker is never dropped. A wrong keep costs one more round; a wrong drop deletes a
  live finding from the gate (PR #1079 review round 1: wording match missed 34 of 51
  major re-raises on real rounds).

DOC MODE (PRD and issue prose have ONE file and no line numbers in a reviewer's words):
  - an unlocated row is anchored to the document so two unlocated rows can match;
  - the "same file as an open finding" exemption is OFF, since it would exempt every row
    of a one-file document;
  - a bare file never counts as a delta line: the row must cite a line.

Also here: `read_cap_override`, the founder-owned cap override (ASK-6627 item d). It lives
beside the filter because both plugins need it and both already carry this twin.
"""
from __future__ import annotations

import json
import os
import pwd
import re
import stat
import sys

STOP = {"the", "and", "for", "but", "only", "still", "with", "that", "this", "from",
        "into", "not", "are", "was", "has", "its", "when", "which", "than", "then"}

# Row = (raw, claim, loc). raw starts with `<severity>|`; the CLI prints raw back.
Row = tuple


def parse_block_rows(block: str) -> list:
    """Rows of a findings block: `severity|claim|location[|nonblocking]` lines."""
    out = []
    for line in block.splitlines():
        if not re.match(r"^(blocker|major|minor|nit)\|", line):
            continue
        parts = line.split("|")
        if len(parts) >= 4 and parts[-1].strip() == "nonblocking":
            parts = parts[:-1]
        loc = parts[-1] if len(parts) >= 3 else ""
        claim = "|".join(parts[1:-1]) if len(parts) >= 3 else (parts[1] if len(parts) > 1 else "")
        out.append((line, claim, loc))
    return out


def make_row(severity: str, claim: str, loc: str = "") -> tuple:
    """A row for an API caller (no block text to parse)."""
    clean = (claim or "").replace("|", "/").replace("\n", " ")
    return (f"{severity}|{clean}|{loc or ''}", clean, loc or "")


def norm_path(p: str) -> str:
    p = p.strip().strip("`'\"")
    for pre in ("./", "a/", "b/"):
        if p.startswith(pre):
            p = p[len(pre):]
    return p


def locs(loc: str) -> list:
    """file:line, file:line-line2, several separated by commas or spaces; a bare file has line None."""
    found = []
    for tok in re.split(r"[,\s;]+", (loc or "").strip()):
        tok = tok.strip("`'\"()")
        if not tok:
            continue
        m = re.match(r"^(.+?):(\d+)(?:[-:](\d+))?", tok)
        if m:
            found.append((norm_path(m.group(1)), int(m.group(2)), int(m.group(3) or m.group(2))))
        else:
            found.append((norm_path(tok), None, None))
    return found


def _files(loc: str, default_file: str) -> set:
    got = {p for p, _, _ in locs(loc)}
    if not got and default_file:
        return {default_file}
    return got


def _words(claim: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", claim.lower()) if len(w) >= 3 and w not in STOP}


def _same(a, b, default_file: str) -> bool:
    if not (_files(a[2], default_file) & _files(b[2], default_file)):
        return False
    wa, wb = _words(a[1]), _words(b[1])
    if not wa or not wb:
        return a[1].strip().lower() == b[1].strip().lower()
    return len(wa & wb) / len(wa | wb) >= 0.5


def read_delta(text: str) -> tuple:
    """(hunks, delta_files) from a unified diff: new-side line ranges per file."""
    hunks: dict = {}
    delta_files: set = set()
    path = None
    for line in text.splitlines():
        if line.startswith("--- ") and line[4:].split("\t")[0] != "/dev/null":
            # Every file the delta names counts for a bare-file row, including one it
            # deletes or only deletes from (PR #1079 review round 2, minor 3).
            delta_files.add(norm_path(line[4:].split("\t")[0]))
        if line.startswith("+++ "):
            t = line[4:].split("\t")[0]
            path = None if t == "/dev/null" else norm_path(t)
            if path:
                delta_files.add(path)
        elif line.startswith("@@") and path:
            m = re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", line)
            if m:
                start, n = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
                if n > 0:
                    hunks.setdefault(path, []).append((start, start + n - 1))
    return hunks, delta_files


def drop_rows(current: list, prior_blocks: list, diff_text, doc_mode: bool = False,
              default_file: str = "") -> list:
    """The rows to drop: [(row, reason)]. Empty on round 1 (no prior block).

    prior_blocks: one list of rows per earlier round, oldest first; an EMPTY list is a
    round that raised nothing, so every row before it was closed by it.
    diff_text: the delta as a unified diff, or None for a full later round (closure only).
    """
    if not prior_blocks:
        return []
    df = default_file if doc_mode else ""
    last = prior_blocks[-1]
    closed = [r for b in prior_blocks[:-1] for r in b if not any(_same(r, o, df) for o in last)]
    hunks, delta_files = ({}, set())
    scope = diff_text is not None
    if scope:
        hunks, delta_files = read_delta(diff_text)

    def in_delta(loc):
        for p, a, b in locs(loc):
            if a is None:
                # A bare file the delta changes counts in PR mode (PR #1079 review, minor):
                # the row names no line, so it cannot be shown to sit outside the hunks.
                # In doc mode the row must cite a line.
                if not doc_mode and p in delta_files:
                    return True
                continue
            for s, e in hunks.get(p, []):
                if a <= e and b >= s:
                    return True
        return False

    # THE DROP FAILS TOWARD KEEPING (PR #1079 review, round 1). A blocker is never dropped;
    # in PR mode a row on a file the last earlier round still had a finding on is never
    # dropped (it may be that finding re-raised as STILL LIVE in new words).
    open_files = set()
    if not doc_mode:
        for o in last:
            open_files |= _files(o[2], "")
    out = []
    for r in current:
        if r[0].startswith("blocker|"):
            continue
        if (_files(r[2], "") & open_files) or any(_same(r, o, df) for o in last):
            continue
        if any(_same(r, c, df) for c in closed):
            out.append((r, "reopens a finding an earlier round closed"))
        elif scope and not in_delta(r[2]):
            out.append((r, "cites no line of the delta"))
    return out


# ---------------------------------------------------------------------------
# Founder-owned cap override (ASK-6627 item d)
# ---------------------------------------------------------------------------
#
# WHY A ROOT-OWNED FILE AND NOT AN ENV VAR. ISSUE_ALLOW_REVIEW_REPEAT=1 was set from the
# agent's own shell, so the cap bound only agents that chose to obey it (the same shape as
# every gate the fleet has had to move out of agent reach). The record now lives in
# ~/.config/kipi/gate-locked/, a root-owned directory: reading is free, writing needs the
# founder's sudo. The home directory comes from the password database, never $HOME, since
# $HOME is an env var the agent sets. A file that is not owned by root, or is writable by
# group or others, is ignored: it was not written through sudo.
OVERRIDE_FILENAME = "review-cap-override.json"


def _gate_locked_dir() -> str:
    return os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".config", "kipi", "gate-locked")


def read_cap_override(subject: str, kind: str, path: str = "", trusted_uid: int = 0) -> int:
    """Extra review rounds the founder granted for `subject` (issue or PRD id) and `kind`.

    The file is a JSON list of {"id": "<subject>", "kind": "standard|adversarial|any",
    "extra_rounds": N, "reason": "..."}. Absent, unreadable, wrongly owned or malformed
    all mean 0: a bad record never widens the cap. `path` and `trusted_uid` exist for the
    tests; no env var reaches them.
    """
    p = path or os.path.join(_gate_locked_dir(), OVERRIDE_FILENAME)
    try:
        st = os.stat(p)
        if st.st_uid != trusted_uid or (st.st_mode & (stat.S_IWGRP | stat.S_IWOTH)):
            return 0
        if not stat.S_ISREG(st.st_mode):
            return 0
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return 0
    if not isinstance(data, list):
        return 0
    total = 0
    for rec in data:
        if not isinstance(rec, dict) or rec.get("id") != subject:
            continue
        if rec.get("kind") not in (kind, "any"):
            continue
        n = rec.get("extra_rounds")
        if isinstance(n, int) and not isinstance(n, bool) and n > 0:
            total += n
    return total


def override_help(subject: str, kind: str) -> str:
    """The exact one-time founder command, printed in the refusal."""
    rec = json.dumps([{"id": subject, "kind": kind, "extra_rounds": 1, "reason": "why"}])
    return (f"The founder can grant one more round: sudo sh -c \"mkdir -p ~/.config/kipi/gate-locked "
            f"&& printf '%s' '{rec}' > ~/.config/kipi/gate-locked/{OVERRIDE_FILENAME}\" "
            f"(root-owned on purpose; no env var raises this cap).")


# ---------------------------------------------------------------------------
# CLI for pr-verdict-lib.sh (later_round_drop_rows): same inputs, same output as before
# ---------------------------------------------------------------------------

def main(argv: list) -> int:
    diff = argv[1] if len(argv) > 1 else ""
    # Keep the round order even for an earlier round with an EMPTY block: it raised nothing,
    # so every row before it was closed by it.
    raw_blocks = os.environ.get("KIPI_LRD_PRIOR", "").split("\n\x1e\n")
    blocks = [parse_block_rows(b) for b in raw_blocks if b.strip()]
    if not blocks:
        return 0
    text = None
    if diff:
        try:
            text = open(diff, encoding="utf-8", errors="replace").read()
        except OSError:
            # A delta round whose diff cannot be read applies NO scope drop: dropping on a
            # missing input would empty every block and approve.
            print("  WARN: later-round scope: the delta diff is unreadable, so no row is dropped for scope",
                  file=sys.stderr)
    for row, reason in drop_rows(parse_block_rows(os.environ.get("KIPI_LRD_CUR", "")), blocks, text):
        print(row[0] + "\t" + reason)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
