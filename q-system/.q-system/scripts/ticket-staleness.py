#!/usr/bin/env python3
"""$0 staleness pass over open tickets, from capture-time file hashes (ASK-6650).

For each ticket: take its {path: blob_sha} map, compare it to the repo's
head tree, and emit a bucket and an action. No model, no network, no writes
anywhere but --out. It never closes a ticket: see ACTIONS in
ticket_fingerprint.py for what each bucket is measured to justify.

Where a ticket's map comes from, first hit wins:
  1. the row's own `fingerprint` (a ledger row stamped at capture)
  2. the `kipi-file-fingerprint` marker in its Linear description
  3. BACKFILL: the files its text names, hashed at its filing ref. The filing
     ref is the row's `filing_ref` when the caller already has one (the
     spillover review computed it per ticket, D5 / D15), else the last
     first-parent commit on the repo's branch at or before `filed`.

Input: JSONL, one ticket per line, with
  id, repo (a key of --repos), and any of: fingerprint, description, title,
  paths, filing_ref, filed, head_ref.
--repos: JSON {name: {"path": ..., "branch": ...}}.

Output (--out, JSONL): id, repo, source (row|marker|backfill|none), bucket,
bucket_cited, action, paths. A summary line goes to stdout.

--verdicts (optional): a JSONL of judged rows {id, action_now}. Prints the
bucket x verdict table, so this instrument can be checked against a labelled
set with the same trees the judge read (a verdict's head_ref is used as head).

Consumer: linear-alert-triage.py calls assess() for each ticket it judges and
puts the bucket into the model's prompt as one computed fact line. Nothing
reads --out or the action field to block or close anything: --out is the
measurement batch (the 3,158-ticket pass), and action is advice the batch
reports. A bucket never closes or keeps a ticket on its own.
"""
from __future__ import annotations

import argparse
import collections
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load_tf():
    spec = importlib.util.spec_from_file_location("ticket_fingerprint",
                                                  HERE / "ticket_fingerprint.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


tf = _load_tf()


class Trees:
    """Cache of {path: blob} per (repo, ref) and tracked sets. One ls-tree per
    distinct ref: 3,000 tickets share a few hundred filing refs."""

    def __init__(self):
        self._blobs: dict = {}
        self._refs: dict = {}

    def blobs(self, repo: str, ref: str) -> dict:
        key = (repo, ref)
        if key not in self._blobs:
            self._blobs[key] = tf.tree_blobs(repo, ref)
        return self._blobs[key]

    def filing_ref(self, repo: str, filed: str, branch: str) -> str | None:
        key = (repo, filed, branch)
        if key not in self._refs:
            self._refs[key] = tf.filing_ref(repo, filed, branch)
        return self._refs[key]


def ticket_text(row: dict) -> str:
    parts = [str(row.get("title") or ""), str(row.get("description") or "")]
    parts += [str(p) for p in (row.get("paths") or [])]
    return "\n".join(parts)


def map_for(row: dict, repo: str, branch: str, trees: Trees) -> tuple:
    """(source, fingerprint map, filing ref used or None)."""
    if isinstance(row.get("fingerprint"), dict) and row["fingerprint"]:
        return "row", row["fingerprint"], None
    marked = tf.parse_marker(str(row.get("description") or ""))
    if marked:
        return "marker", marked, None
    ref = row.get("filing_ref")
    if not ref and row.get("filed"):
        ref = trees.filing_ref(repo, row["filed"], branch)
    if not ref:
        return "none", {}, None
    at_ref = trees.blobs(repo, ref)
    if not at_ref:
        return "none", {}, ref
    paths = tf.resolve_paths(ticket_text(row), at_ref)
    return ("backfill" if paths else "none"), tf.backfill(paths, at_ref), ref


def assess(row: dict, repos: dict, trees: Trees) -> dict:
    name = row.get("repo")
    info = repos.get(name) or {}
    repo = info.get("path")
    out = {"id": row.get("id"), "repo": name}
    if not repo or not Path(repo).exists():
        out.update(source="none", bucket="unknown", bucket_cited="unknown",
                   bucket_mentioned="unknown", moved=[], action=tf.ACTIONS["unknown"], paths={}, note="repo not found")
        return out
    branch = info.get("branch") or "HEAD"
    source, fp, ref = map_for(row, repo, branch, trees)
    head = trees.blobs(repo, row.get("head_ref") or branch)
    bucket = tf.classify(fp, head)
    cited = set(tf.cited_paths(ticket_text(row), fp.keys())) if fp else set()
    fp_cited = {p: s for p, s in fp.items() if p in cited}
    # bucket_mentioned: the files it names but does not cite, so the triage's
    # fact line can say whether a fix may sit there (PR #1038 delta review).
    fp_mentioned = {p: s for p, s in fp.items() if p not in cited}
    out.update(source=source, bucket=bucket,
               bucket_cited=tf.classify(fp_cited, head),
               bucket_mentioned=tf.classify(fp_mentioned, head),
               # The files whose blob differs at HEAD (or is gone): a "changed"
               # line names only these (PR #1053 review: 13 of 51 real changed
               # tickets listed byte-identical files after "changed").
               moved=sorted(p for p, s in fp.items() if head.get(p) != s),
               action=tf.ACTIONS[bucket], paths=fp, cited=sorted(fp_cited),
               **({"filing_ref": ref} if ref else {}))
    return out


def _read_jsonl(path) -> list:
    rows = []
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            raw = raw.strip()
            if raw:
                try:
                    rows.append(json.loads(raw))
                except ValueError:
                    continue
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--population", required=True)
    ap.add_argument("--repos", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--verdicts")
    args = ap.parse_args(argv)

    repos = json.loads(Path(args.repos).read_text())
    rows = _read_jsonl(args.population)
    verdicts = {}
    if args.verdicts:
        for v in _read_jsonl(args.verdicts):  # newest row wins
            verdicts[v.get("id")] = v
    trees = Trees()
    results = []
    for row in rows:
        v = verdicts.get(row.get("id"))
        if v:
            # Score with the trees the judge read, so both see the same code.
            row = {**row, **{k: v[k] for k in ("filing_ref", "head_ref") if v.get(k)}}
        results.append(assess(row, repos, trees))
    Path(args.out).write_text("".join(json.dumps(r) + "\n" for r in results))

    by_bucket = collections.Counter(r["bucket"] for r in results)
    by_source = collections.Counter(r["source"] for r in results)
    print(json.dumps({"tickets": len(results), "buckets": dict(by_bucket),
                      "sources": dict(by_source),
                      "not_fixed_at_zero_cost": by_bucket.get("unchanged", 0)}))
    if verdicts:
        for key in ("bucket", "bucket_cited"):
            table = collections.defaultdict(collections.Counter)
            for r in results:
                v = verdicts.get(r["id"])
                if v:
                    table[r[key]][v.get("action_now")] += 1
            for b in tf.BUCKETS:
                c = table.get(b)
                if c:
                    n = sum(c.values())
                    print(f"{key}={b}: n={n} " + " ".join(
                        f"{k}={c[k]}" for k in sorted(c, key=str)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
