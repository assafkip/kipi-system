#!/usr/bin/env python3
"""Re-run verify contract 2 in CI for every issue a PR closes (ASK-1819).

WHY: local `issue_runner.py verify` runs as the same OS user as the agent, and three forgeries
reached a green there (ASK-1810 findings 1, 2 and 7b):
  1. set `verify_contract` to 1 in the untracked .claude/state/active-issue.json before
     verify, so a check that only runs a temp-dir copy closes;
  2. append "the real script ran" to the observer log, whose path the check inherited;
  7b. exec(compile(src, <real path>, 'exec')) labels any source as the real file.
This file never reads the state file. The contract comes from the spec's generated-by `at=`
and the CI clock, and the checks run from the committed bytes. What is left of 2 and 7b is code
that has to sit in the PR diff, where the reviewer reads it. That is the bar, not impossibility:
code inside the observed process can always lie about itself.

Which issues: closeout rows (rows with `closed_at`) that this PR adds to the receipt ledger,
`.prd-os/receipts.jsonl` or its `receipts.d/` fragments. A review row has no `closed_at`.

What it recomputes, with issue_runner's own functions, so the two doors cannot drift: the
full-suite refusal, the unnamed-runner refusal, every check's exit code, the real path, and
tests defined vs ran. Not the k-of-N repeats and not mutants: CI runs each check once.

Exit 0: no closed issue, or every one holds. Exit 1: a closed issue fails, named on stderr.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import issue_runner as ir  # noqa: E402
import ledger_fragments  # noqa: E402
from check_budget import full_suite_checks  # noqa: E402

# The commit that made contract 2 the load default: 9c6f4e6e (#374, ASK-1796), committed
# 2026-09-19 20:35:47 -0700. A spec generated before it was loaded under contract 1 and keeps
# it. Local verify grandfathers by LOAD time, which only the state file knows, so CI uses the
# spec's own date: an issue whose spec is newer than this cannot have been loaded before it.
CONTRACT_2_SINCE = datetime(2026, 9, 20, 3, 35, 47, tzinfo=timezone.utc)


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)


def _lines_at(root: Path, rev: str, rel: str) -> list[str]:
    r = _git(root, "show", f"{rev}:{rel}")
    return r.stdout.splitlines() if r.returncode == 0 else []


def closed_issue_ids(root: Path, paths: ir.Paths, base: str) -> list[str]:
    """Issue ids from closeout rows that HEAD has and the merge base does not."""
    ledger = paths.receipts_path
    rels = [ledger.relative_to(root).as_posix(),
            ledger_fragments.fragment_dir(ledger).relative_to(root).as_posix()]
    changed = _git(root, "diff", "--name-only", "--diff-filter=AM", f"{base}...HEAD", "--", *rels)
    if changed.returncode != 0:
        raise SystemExit(f"ci_reverify: cannot diff {base}...HEAD: {changed.stderr.strip()}")
    mb = _git(root, "merge-base", base, "HEAD").stdout.strip() or base
    ids: list[str] = []
    for rel in changed.stdout.split():
        old = set(_lines_at(root, mb, rel))
        for line in _lines_at(root, "HEAD", rel):
            if line in old or not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("closed_at") and row.get("issue_id") not in ids:
                ids.append(row["issue_id"])
    return ids


def contract_for(marker_at: str, spec_is_new: bool, now: datetime) -> tuple[int | None, str]:
    """(contract, reason). None is a refusal."""
    try:
        at = datetime.fromisoformat(marker_at.replace("Z", "+00:00"))
        if at.tzinfo is None:
            raise ValueError
    except ValueError:
        return None, f"generated-by at={marker_at!r} is not an ISO time with a zone"
    if at > now:
        return None, f"generated-by at={marker_at} is in the future of the CI clock ({now:%Y-%m-%dT%H:%M:%SZ})"
    # A spec this PR adds was loaded after contract 2 shipped, whatever date it carries. A
    # backdated at= on a new spec is a downgrade written into the diff; it is refused here.
    if spec_is_new:
        return 2, "spec is added by this PR"
    if at < CONTRACT_2_SINCE:
        return 1, f"spec generated {marker_at}, before contract 2 ({CONTRACT_2_SINCE:%Y-%m-%d}); grandfathered"
    return 2, f"spec generated {marker_at}"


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
    ids = closed_issue_ids(root, paths, base)
    if not ids:
        print(f"ci_reverify: this PR closes no issue (no closeout row added since {base[:12]}); nothing to re-verify")
        return 0
    mb = _git(root, "merge-base", base, "HEAD").stdout.strip() or base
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
                rel = spec.relative_to(root).as_posix()
                is_new = _git(root, "cat-file", "-e", f"{mb}:{rel}").returncode != 0
                contract, why = contract_for(marker["marker_at"], is_new, now)
                if contract is None:
                    problems.append(why)
                elif contract == 1:
                    print(f"ci_reverify: {issue_id} contract 1 ({why}); not recomputed")
                    continue
                else:
                    refusals, summary = recompute(paths, list(fm.get("required_checks") or []),
                                                  list(fm.get("allowed_files") or []))
                    problems.extend(refusals)
                    if not refusals:
                        print(f"ci_reverify: {issue_id} contract 2 ok ({why}); real path "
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
