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
tests defined vs ran. Not mutants: CI runs each check once. The repeats are read again from
GitHub's API (ticket_passes.recheck, ASK-7719): an issue whose own checks are slow HERE needs
green passes there, whatever its receipt says, and a red run on its code refuses it. A short
issue's repeats on the Mac are taken from its receipt, as before.

If main changed a check's named test file since the merge-base, measure a short count once on
the PR head in a detached worktree; recheck gets min(merged, head), or the old count if unmeasurable.
Scar PR 1788: 90 on the receipt, 92 after main added two; the PR's own 90 proves its receipt.

Exit 0: no closed issue, or every one holds. Exit 1: a closed issue fails, named on stderr.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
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
    return [r for r in added_rows(root, paths, base) if r.get("closed_at")]


def newest_repeats(rows: list[dict], issue_id: str):
    """What the issue's newest receipt says about its repeats. Only the newest: an issue that
    closed, was reopened and closed again is judged on the close that stands (review of #1569)."""
    said = [r for r in rows if r["issue_id"] == issue_id and (r.get("closed_at") or r.get("repeats_at"))]
    said.sort(key=lambda r: str(r.get("repeats_at") or r.get("closed_at")))
    return said[-1].get("repeats") if said else None


def added_rows(root: Path, paths: ir.Paths, base: str) -> list[dict]:
    """The ledger rows with an issue id that HEAD has and the merge base does not."""
    ledger = paths.receipts_path
    rels = [ledger.relative_to(root).as_posix(),
            ledger_fragments.fragment_dir(ledger).relative_to(root).as_posix()]
    # --no-renames: git shows a new receipt as a rename of a deleted one, and a filter on added
    # and modified files then never saw it.
    changed = _git(root, "diff", "--name-only", "--no-renames", f"{base}...HEAD", "--", *rels)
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
            if isinstance(row, dict) and row.get("issue_id"):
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
    seconds = {}
    for command in checks:
        result, seconds[command], observed = ir._run_observed(paths, command, targets)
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
    # Counted as verify counts it: a rule of its own here refused what verify had passed (PR 1576).
    counts = [ir._defined_vs_ran(paths, c, *outputs[c], shell_cases=True) for c in checks]
    for row in counts:
        if row["status"] == "refused":
            refusals.append(f"{row['command']}: {row['reason']} ({', '.join(row.get('files', []))})")
    return refusals, {"driven": real["driven"], "seconds": seconds, "ran": {r["command"]: r.get("ran") for r in counts},
                      "defined_vs_ran": [f"{r.get('defined', '-')}/{r.get('ran', '-')}" for r in counts]}


# Times what the Mac calls slow. The two machines differ, and an issue near the line would pass
# there and be refused here.
SLOW = 2


def _main_head_count(root: Path, paths: ir.Paths, base: str, head: str, command: str):
    """The head's measured count and main's changed files, or None: no exemption."""
    files = ir._test_files(paths, ir._check_tokens(command), (".py", ".sh"))
    mb = _git(root, "merge-base", base, head)
    if not files or mb.returncode or not mb.stdout.strip():
        return None
    changed = _git(root, "diff", "--name-only", mb.stdout.strip(), base, "--", *files)
    if changed.returncode or not changed.stdout.strip():
        return None
    with tempfile.TemporaryDirectory(prefix="kipi-head-") as tmp:
        work = Path(tmp) / "head"
        added = _git(root, "worktree", "add", "--detach", str(work), head)
        if added.returncode:
            return None
        try:
            result, _, _ = ir._run_observed(ir.Paths(work), command)
            count = ir._defined_vs_ran(ir.Paths(work), command, result.stdout or "", result.stderr or "",
                                       shell_cases=True)
            ran = count.get("ran")
            if result.returncode or count.get("status") == "refused" or type(ran) is not int:
                return None
            return ran, ", ".join(changed.stdout.splitlines())
        finally:
            _git(root, "worktree", "remove", "--force", str(work))


def repeats_problems(root: Path, paths: ir.Paths, fm: dict, said, summary: dict, head: str,
                     base: str) -> list[str]:
    """Why this issue's repeats are not proven. The rules come from the spec, the size of the
    change and this machine's own clock, never from the receipt."""
    checks, allowed = list(fm.get("required_checks") or []), list(fm.get("allowed_files") or [])
    go = ir._github_checks(paths, ir._own_checks(paths, checks, allowed))
    floor = depth(size_class(root)["class"])["repeat_min"]
    slow = (floor - 1) * sum(summary["seconds"][c] for c in go) > SLOW * ticket_passes.local_repeats_s()
    try:
        repo = os.environ.get("GITHUB_REPOSITORY") or ticket_passes.slug(root)
    except ticket_passes.NoAnswer:
        return []       # a clone with no GitHub behind it
    need = {c: summary["ran"].get(c) for c in go}
    counts = said.get("counts") if isinstance(said, dict) else []
    for command, row in zip(go, counts if isinstance(counts, list) else []):
        here = need[command]
        ran, skipped = (row.get("ran"), row.get("skipped") or 0) if isinstance(row, dict) else (None, 0)
        if type(here) is not int or type(ran) is not int or type(skipped) is not int or here <= ran + skipped:
            continue
        measured = _main_head_count(root, paths, base, head, command)
        if measured is not None:
            head_ran, changed = measured
            need[command] = min(here, head_ran)
            print(f"ci_reverify: main changed {changed}; using the PR head count for {command}: "
                  f"{here} tests here, {head_ran} tests on the PR head")
    return ticket_passes.recheck(
        root, said, need, repo, floor, head,
        lambda tree: (["(git cannot compare the two trees)"] if
                      (d := ir._allowed_drift(paths, tree, f"{head}^{{tree}}", allowed)) is None else d), slow)


def reverify(root: Path, base: str, now: datetime | None = None, head: str = "HEAD") -> int:
    now = now or datetime.now(timezone.utc)
    paths = ir.Paths(root)
    rows = added_rows(root, paths, base)
    ids = list(dict.fromkeys(r["issue_id"] for r in rows if r.get("closed_at")))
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
                    if not refusals:
                        bad = repeats_problems(root, paths, fm, newest_repeats(rows, issue_id), summary, head, base)
                        if bad:
                            problems.append(f"its repeats: {'; '.join(bad)}. New passes for a closed issue: push, "
                                            f"run `issue_runner.py repeats {issue_id}`, commit the receipt and push")
                    if not problems:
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
    ap.add_argument("--head", default="HEAD", help="the PR's own commit, when HEAD is GitHub's test merge")
    a = ap.parse_args(argv)
    root = Path(_git(Path(a.repo), "rev-parse", "--show-toplevel").stdout.strip() or a.repo).resolve()
    return reverify(root, a.base, head=a.head)


if __name__ == "__main__":
    sys.exit(main())
