#!/usr/bin/env python3
"""Ticket fingerprints: the git blob hash of each file a finding names, at filing.

ASK-6650. Idea from google/abfs (Apache-2.0), doc/ARCHITECTURE.md, "Two-Phase
Build Caching": a cached build result carries a ReadPatch (path -> content
hash of every file the step read) and is reused only when every hash still
matches the tree. No abfs code is copied here; only the idea.

Here the "result" is a ticket. A finding that names files carries
{path: blob_sha} from the moment it was captured. Later, a $0 pass compares
those hashes to HEAD:

  gone       every named file is absent at HEAD   -> the finding is obsolete
  unchanged  every named file has the same blob    -> still as filed, no judge
  changed    anything else                         -> only these go to a model
  unknown    the ticket names no file we can hash  -> a model, as today

why one module: the four filers (prd_runner spillover add, findings_writer,
kipi-dsse issue_findings, alert-to-linear) live in two plugins and the q-system
scripts. prd-os and kipi-dsse already load spillover-linear-check.py BY PATH
from the repo so neither plugin imports the other; they load this file the
same way. Two copies of the path regex would drift, and a drifted extractor
is a fingerprint that silently names different files on each side.

Stdlib only. Every public function that touches git NEVER RAISES: a filer must
never lose a ticket because a hash could not be taken. A missing stamp reads
"unknown", which is today's behaviour.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

# The env var spillover-linear-check.py uses to hand a ROW'S capture-time map
# to alert-to-linear.py. why: the daily check retries failed filings days
# later. Re-hashing at retry time would stamp the later code, and a finding
# fixed in between would then read "unchanged" forever.
ENV_KEY = "KIPI_ALERT_FILE_FINGERPRINT"

MARKER_PREFIX = "<!-- kipi-file-fingerprint: "
MARKER_RE = re.compile(r"<!-- kipi-file-fingerprint: (\{.*?\}) -->", re.S)

# Extensions a finding names when it names code or config. Same set the
# spillover review's facts pass used (D5), so backfill and filing agree.
_EXT = r"py|sh|md|jsonl|json|ts|tsx|js|mjs|yml|yaml|toml|plist|html|css|sql"
PATH_RE = re.compile(
    r"(?<![\w/.-])((?:[\w.-]+/)*[\w-][\w.-]*\.(?:" + _EXT + r"))(?![\w-])")

# A finding that names 40 files is a sweep, not a pointer. Cap so one huge
# description cannot make the Linear body or the ledger row balloon.
MAX_PATHS = 20

BUCKETS = ("gone", "unchanged", "changed", "unknown")

# What a bucket lets a $0 pass DO. Measured 2026-12-08 on 597 Opus-labelled
# tickets (~/.local/state/kipi/tmp/fingerprint-pass.md): unchanged -> Opus
# "work" only 72.6%, but unchanged -> "not fixed" 93.7%; gone -> obsolete 3/5.
# So no bucket closes or keeps a ticket alone. "unchanged" only says the
# defect is not fixed, which drops the fixed-check from the judge and blocks
# a close-as-fixed. Everything else goes to a model, as before.
ACTIONS = {"unchanged": "not-fixed", "gone": "model", "changed": "model",
           "unknown": "model"}

# A file cited with a line number (`path:12`) is the one the finding is
# ABOUT; one named in passing is often a test or config next to it. The same
# pass measured the cited-only variant at 16/19 = 84.2% (coverage 3.7%).
CITED_RE = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)*[\w-][\w.-]*\.(?:" + _EXT + r")):\d")


def _git(repo_root, *args: str, timeout: float = 20.0) -> str | None:
    """stdout of a read-only git command, or None. GIT_OPTIONAL_LOCKS=0
    because a filer runs while another lane may be mid-commit in the repo."""
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
    try:
        res = subprocess.run(["git", "-C", str(repo_root), *args],
                             capture_output=True, text=True, timeout=timeout,
                             env=env, stdin=subprocess.DEVNULL)
    except Exception:  # noqa: BLE001
        return None
    return res.stdout if res.returncode == 0 else None


def tree_blobs(repo_root, ref: str = "HEAD") -> dict:
    """{path: blob_sha} for every file at `ref`. {} on any failure."""
    out = _git(repo_root, "ls-tree", "-r", "-z", "--full-tree", ref, timeout=60.0)
    if not out:
        return {}
    blobs = {}
    for entry in out.split("\0"):
        meta, _, path = entry.partition("\t")
        parts = meta.split()
        if len(parts) == 3 and parts[1] == "blob":
            blobs[path] = parts[2]
    return blobs


def resolve_paths(text: str, tracked) -> list:
    """Repo-relative tracked paths a text names, in order, deduped, capped.

    A token with a slash must match a tracked path exactly (a leading `./` is
    dropped), or be the unique tracked path ending in it. A bare file name
    resolves only when exactly one tracked file has that name: `config.py`
    names nothing when the repo has six of them, and a wrong guess here is a
    fingerprint on the wrong file.
    """
    tracked = tracked if isinstance(tracked, (set, frozenset, dict)) else set(tracked)
    by_name: dict = {}
    for p in tracked:
        by_name.setdefault(p.rsplit("/", 1)[-1], []).append(p)
    found: list = []
    for m in PATH_RE.finditer(text or ""):
        tok = m.group(1)
        while tok.startswith("./"):
            tok = tok[2:]
        hit = None
        if tok in tracked:
            hit = tok
        else:
            cands = by_name.get(tok.rsplit("/", 1)[-1], [])
            if "/" in tok:
                cands = [c for c in cands if c.endswith("/" + tok)]
            if len(cands) == 1:
                hit = cands[0]
        if hit and hit not in found:
            found.append(hit)
            if len(found) >= MAX_PATHS:
                break
    return found


def cited_paths(text: str, tracked) -> list:
    """The subset of resolve_paths that the text cites with `:<line>`."""
    cited = set()
    for m in CITED_RE.finditer(text or ""):
        tok = m.group(1)
        while tok.startswith("./"):   # a prefix, not lstrip: .github/ keeps its dot
            tok = tok[2:]
        cited.add(tok)
    return [p for p in resolve_paths(text, tracked)
            if p in cited or any(p.endswith("/" + c) or p == c for c in cited)]


def stamp(text: str, repo_root, extra_paths=(), cited_only: bool = False) -> dict:
    """{path: blob_sha} of the files `text` names, hashed from the WORKING
    TREE now. Never raises; {} when nothing resolves or git is unavailable.
    cited_only keeps only files cited as `path:N` (alert-to-linear's direct
    alerts, whose file lists are often volatile, not the subject).

    The working tree, not HEAD: a finding describes the code the agent is
    looking at. When a file in HEAD has uncommitted edits, its hash exists in
    no commit, so the pass reads "changed" and sends it to a model. That is the
    safe direction; HEAD would have stamped code the finder never saw. A file
    not in HEAD at all (new, maybe staged) is not stamped: nothing could ever
    be compared with it.
    """
    try:
        root = Path(repo_root)
        if not (root / ".git").exists():
            return {}
        # Files in HEAD only, not the index: a file staged but never committed
        # exists in no tree the pass can compare against, and it would read
        # "gone" the next night (PR #1038 review round 2).
        tracked = set(tree_blobs(root, "HEAD"))
        if not tracked:
            return {}
        joined = " ".join([text or "", *map(str, extra_paths)])
        paths = (cited_paths(joined, tracked) if cited_only
                 else resolve_paths(joined, tracked))
        # A tracked file deleted in the working tree makes `git hash-object`
        # fail for the WHOLE call; drop it so the other paths are still stamped.
        paths = [p for p in paths if (root / p).is_file()]
        if not paths:
            return {}
        out = _git(root, "hash-object", "--", *paths)
        if out is None:
            return {}
        shas = out.split()
        if len(shas) != len(paths):
            return {}
        return dict(zip(paths, shas))
    except Exception:  # noqa: BLE001
        return {}


def marker(fp: dict) -> str:
    """One HTML comment line for a Linear description. Empty map, empty line."""
    if not fp:
        return ""
    return MARKER_PREFIX + json.dumps(fp, sort_keys=True, separators=(",", ":")) + " -->"


def parse_marker(text: str) -> dict | None:
    """The map from a description, or None when it carries no marker."""
    m = MARKER_RE.search(text or "")
    if not m:
        return None
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def classify(fp: dict | None, head: dict) -> str:
    """The bucket for one ticket. `head` is tree_blobs(repo, "HEAD").

    Decision points (each has a mutant in test_ticket_fingerprint.py):
      1. no map        -> unknown
      2. every path absent at HEAD -> gone
      3. every path same blob      -> unchanged
      4. otherwise                 -> changed
    A path whose recorded sha is None (backfill could not find it at the
    filing ref) makes the ticket "changed": we cannot vouch for it.
    """
    if not fp:
        return "unknown"
    # An EMPTY head is an unreadable tree (a wrong branch name, a path that is
    # not a checkout), never a repo with no files. Without this, every ticket
    # in that repo read "gone" (PR #1038 review round 1, major).
    if not head:
        return "unknown"
    if all(p not in head for p in fp):
        return "gone"
    if all(sha is not None and head.get(p) == sha for p, sha in fp.items()):
        return "unchanged"
    return "changed"


def filing_ref(repo_root, filed_at: str, branch: str = "HEAD") -> str | None:
    """Last first-parent commit on `branch` at or before `filed_at`.
    The same rule as the spillover review's D5. None when none exists."""
    out = _git(repo_root, "rev-list", "-1", "--first-parent",
               f"--before={filed_at}", branch)
    return out.strip() or None if out else None


def backfill(paths, blobs_at_ref: dict) -> dict:
    """Rebuild a map for an already-open ticket from the tree at its filing
    ref. A named path absent at that ref records None (see classify)."""
    return {p: blobs_at_ref.get(p) for p in paths}
