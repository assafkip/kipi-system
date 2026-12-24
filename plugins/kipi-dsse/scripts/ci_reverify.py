#!/usr/bin/env python3
"""Re-run verify contract 2 in CI for every issue a PR closes (ASK-1819).

WHY: local `issue_runner.py verify` runs as the same OS user as the agent, and three forgeries
reached a green there (ASK-1810 findings 1, 2 and 7b):
  1. set `verify_contract` to 1 in the untracked .claude/state/active-issue.json before
     verify, so a check that only runs a temp-dir copy closes;
  2. append "the real script ran" to the observer log, whose path the check inherited;
  7b. exec(compile(src, <real path>, 'exec')) labels any source as the real file.
This file never reads the state file. Every closed issue is held to contract 2 (no
grandfathering: see below), the spec's generated-by `at=` must not be in the future of the CI
clock, and the checks run from the committed bytes. What is left of 2 and 7b is code
that has to sit in the PR diff, where the reviewer reads it. That is the bar, not impossibility:
code inside the observed process can always lie about itself.

Which issues: closeout rows (rows with `closed_at`) that this PR adds to the receipt ledger,
`.prd-os/receipts.jsonl` or its `receipts.d/` fragments. A review row has no `closed_at`.

What it recomputes, with issue_runner's own functions, so the two doors cannot drift: the
full-suite refusal, the unnamed-runner refusal, every check's exit code, the real path, and
tests defined vs ran. Not mutants: CI runs each check once. A row that claims its repeats ran
on GitHub (`github_passes`, ASK-7719) is held to that run, read again from the API here, where
the agent controls neither `gh` nor the token. A row that claims local repeats is not.

Exit 0: no closed issue, or every one holds. Exit 1: a closed issue fails, named on stderr.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import issue_runner as ir  # noqa: E402
import ledger_fragments  # noqa: E402
import ticket_passes  # noqa: E402
from check_budget import depth, full_suite_checks, size_class  # noqa: E402

# NO GRANDFATHERING (PR #1141 round 1, major). The first version held a spec generated before
# contract 2 shipped (9c6f4e6e, 2026-09-20) to contract 1. But cmd_load sets verify_contract=2
# at EVERY load, whatever the spec's date, and amend only raises it; the one issue loaded
# under contract 1 closed 2026-09-19. So that branch exempted 63 of 78 open specs, and the
# only way to reach contract 1 today is the state-file downgrade this file exists to catch.
# Every closed issue is held to contract 2. The spec's at= and the clock only refuse a marker
# that is malformed or dated in the future.


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)


def _lines_at(root: Path, rev: str, rel: str) -> list[str]:
    r = _git(root, "show", f"{rev}:{rel}")
    return r.stdout.splitlines() if r.returncode == 0 else []


def closed_issue_ids(root: Path, paths: ir.Paths, base: str) -> list[str]:
    return list(dict.fromkeys(r["issue_id"] for r in closed_rows(root, paths, base)))


def closed_rows(root: Path, paths: ir.Paths, base: str) -> list[dict]:
    """The closeout rows that HEAD has and the merge base does not."""
    ledger = paths.receipts_path
    rels = [ledger.relative_to(root).as_posix(),
            ledger_fragments.fragment_dir(ledger).relative_to(root).as_posix()]
    changed = _git(root, "diff", "--name-only", "--diff-filter=AM", f"{base}...HEAD", "--", *rels)
    if changed.returncode != 0:
        raise SystemExit(f"ci_reverify: cannot diff {base}...HEAD: {changed.stderr.strip()}")
    mb = _git(root, "merge-base", base, "HEAD").stdout.strip() or base
    rows: list[dict] = []
    for rel in changed.stdout.split():
        old = set(_lines_at(root, mb, rel))
        for line in _lines_at(root, "HEAD", rel):
            if line in old or not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("closed_at") and row.get("issue_id"):
                rows.append(row)
    return rows


def marker_refusal(marker_at: str, now: datetime) -> str | None:
    """Why the spec's generated-by at= cannot be trusted, or None."""
    try:
        at = datetime.fromisoformat(marker_at.replace("Z", "+00:00"))
        if at.tzinfo is None:
            raise ValueError
    except ValueError:
        return f"generated-by at={marker_at!r} is not an ISO time with a zone"
    if at > now:
        return f"generated-by at={marker_at} is in the future of the CI clock ({now:%Y-%m-%dT%H:%M:%SZ})"
    return None


def recompute(paths: ir.Paths, checks: list[str], allowed: list[str]) -> tuple[list[str], dict]:
    """Contract 2 on the committed bytes. Returns (refusals, summary)."""
    full = full_suite_checks(checks)
    if full:
        return [f"{full[0]!r} runs the full suite; refused before anything ran"], {}
    unnamed = ir._unnamed_test_runs(paths, checks)
    if unnamed:
        return [f"{unnamed[0]!r} starts a test runner without naming a test file"], {}
    if not checks:
        return ["the spec has no required_checks, so there is nothing to recompute"], {}
    refusals, seen, outputs = [], {}, {}
    targets, _ = ir._real_path_targets(paths, allowed)
    for command in checks:
        result, _took, observed = ir._run_observed(paths, command, targets)
        seen[command] = observed
        outputs[command] = (result.stdout or "", result.stderr or "")
        if result.returncode != 0:
            tail = ((result.stdout or "") + (result.stderr or ""))[-600:]
            refusals.append(f"check FAILED (rc={result.returncode}): {command}\n{tail}")
    if refusals:
        return refusals, {}
    real = ir._real_path(paths, allowed, seen)
    if real["status"] == "refused":
        refusals.append(f"no required check ran any of {real['targets']} at its tracked path. "
                        f"A test that runs a copy proves the copy. Limits: {ir.REAL_PATH_LIMITS}.")
    counts = [ir._defined_vs_ran(paths, c, *outputs[c]) for c in checks]
    for row in counts:
        if row["status"] == "refused":
            refusals.append(f"{row['command']}: {row['reason']} ({', '.join(row.get('files', []))})")
    return refusals, {"driven": real["driven"],
                      "defined_vs_ran": [f"{r.get('defined', '-')}/{r.get('ran', '-')}" for r in counts]}


def reverify(root: Path, base: str, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    paths = ir.Paths(root)
    rows = closed_rows(root, paths, base)
    ids = list(dict.fromkeys(r["issue_id"] for r in rows))
    if not ids:
        print(f"ci_reverify: this PR closes no issue (no closeout row added since {base[:12]}); nothing to re-verify")
        return 0
    failed = 0
    for issue_id in ids:
        problems: list[str] = []
        try:
            spec, fm, text = ir._load_spec(paths, issue_id)
        except FileNotFoundError:
            spec = None
            problems.append(f"no issue spec for it under {paths.issues_dir.relative_to(root)}")
        if spec is not None:
            marker = ir._extract_marker_fields(text)
            if marker is None:
                problems.append("its spec has no generated-by marker, so its contract cannot be read")
            else:
                refused = marker_refusal(marker["marker_at"], now)
                if refused:
                    problems.append(refused)
                else:
                    refusals, summary = recompute(paths, list(fm.get("required_checks") or []),
                                                  list(fm.get("allowed_files") or []))
                    problems.extend(refusals)
                    for row in rows:
                        if row["issue_id"] == issue_id and row.get("github_passes"):
                            bad = ticket_passes.recheck(root, row["github_passes"], list(fm.get("required_checks") or []),
                                                        os.environ.get("GITHUB_REPOSITORY") or ticket_passes.slug(root),
                                                        depth(size_class(root)["class"])["repeat_min"])
                            problems.extend(f"its GitHub passes: {b}" for b in bad)
                    if not refusals:
                        print(f"ci_reverify: {issue_id} contract 2 ok (spec generated "
                              f"{marker['marker_at']}); real path "
                              f"{summary['driven'] or 'none required'}; defined/ran "
                              f"{', '.join(summary['defined_vs_ran'])}")
        if problems:
            failed += 1
            for p in problems:
                sys.stderr.write(f"ci_reverify: {issue_id} FAILED: {p}\n")
    if failed:
        sys.stderr.write(f"ci_reverify: {failed} of {len(ids)} closed issue(s) do not hold under contract 2 "
                         "recomputed from the committed bytes. Fix the check or the code, re-run "
                         "`issue_runner.py verify` locally, and push.\n")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", required=True, help="the PR base sha")
    ap.add_argument("--repo", default=".", help="repo root (default: cwd)")
    a = ap.parse_args(argv)
    root = Path(_git(Path(a.repo), "rev-parse", "--show-toplevel").stdout.strip() or a.repo).resolve()
    return reverify(root, a.base)


if __name__ == "__main__":
    sys.exit(main())
