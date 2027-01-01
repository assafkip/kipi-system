#!/usr/bin/env python3
"""The capability gate's picked tests, run on several machines (ASK-7719).

WHY. Measured 2026-12-23 over 155 green pull request runs: validate took a median
1249 s, 1148 s of it one step on one machine. The same tests on four machines are
the same work in about a third of the time. This file changes WHERE a test runs,
never WHETHER: change-size.py stays the one picker.

FOUR COMMANDS. validate.yml uses the first three, one per job; the nightly uses all four:
  plan   capability-gate.py [--diff-base B] --plan-out plan.json. Picks once and calls
         write_plan here: the diff's tests with B, every declared test without it. One pick,
         because machines that each picked for themselves could disagree, and a test they
         all leave to another runs nowhere.
  run    gate_parts.py run --plan plan.json --part K --out DIR. Runs part K through
         capability-gate.py's own runner and writes DIR/part-K.json.
  join   gate_parts.py join --plan plan.json --results DIR. The required check.
         Red unless the plan succeeded, every part left a result for THIS plan with
         no error, and every picked test is in exactly one part.
  tree   gate_parts.py tree TREE --part K --of M. Splits every pytest test file under
         TREE over M machines and runs part K directly.

THE JOIN FAILS CLOSED. GitHub reports a skipped required job as passed, and a job
whose `needs` failed is skipped. So validate.yml runs the join with `if: always()`,
and the join trusts no job status alone: a part that was cancelled, never started or
crashed before it wrote leaves no file, and no file is red.

HOW IT DIVIDES. By seconds refreshed from main's `tests-ran` artifacts into
test-seconds.json, with a KIPI_TEST_SECONDS file overlaid in CI, longest first onto the
emptiest machine that it does not make the last to end. A stale or missing number costs
balance, never coverage. A `serial` test holds the whole machine, so its seconds count once per
worker. A small pick gets fewer machines: open PRs share 40, so about three full picks fit side
by side, and each part spends about 40 s on set-up.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import io
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
SECONDS_FILE = "q-system/.q-system/test-seconds.json"
# Four until 2026-12-28 (ASK-4617): a full pick then left 9.6 to 13.1 minutes of tests on
# each machine, against the 240 s aimed for below.
# Ten until 2026-12-31 (ASK-8014): a full pick is about 12,800 s of tests, 320 s a machine, and one machine
# in ten is a fifth slower than the middle one. That one ended the check after 10 minutes.
# TIMING ONLY, never merged (ASK-8014): a changed planner picks every test, the largest check there is.
MAX_PARTS = 12
# One machine's share before a second one is worth its set-up.
PART_TARGET_S = 240
# A test nobody has timed yet. The median of the 585 timed on 2026-12-23 is
# 1.6 s; this is above it so a batch of new tests spreads out instead of piling up.
# These need the plugin's own dependencies, installed only on the machine that runs them.
MCP_TESTS = "plugins/kipi-core/kipi-mcp/tests/"
UNKNOWN_S = 10
# States run_tests gives a test that did not execute, each with its own reason.
ACCOUNTED = {"ran", "failed", "timeout", "quarantined", "skeleton-only", "zero-execution"}


def load_gate():
    spec = importlib.util.spec_from_file_location("capability_gate", HERE / "capability-gate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _gh(path):
    """Bytes from GitHub's API, or None when gh cannot supply them."""
    try:
        p = subprocess.run(["gh", "api", path], capture_output=True, timeout=60)
        return p.stdout if p.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def measured_seconds(repo, records, gh=_gh):
    if records <= 0: return {}, 0
    try:
        artifacts = json.loads(gh(
            f"repos/{repo}/actions/artifacts?name=tests-ran&per_page=100") or b"{}")["artifacts"]
    except (ValueError, TypeError, KeyError, AttributeError):
        artifacts = []
    if not isinstance(artifacts, list): artifacts = []
    valid = []
    for a in artifacts:
        if not isinstance(a, dict) or not isinstance(a.get("workflow_run"), dict): continue
        run = a["workflow_run"]
        ids = (run.get("head_repository_id"), run.get("repository_id"))
        if (a.get("expired") or run.get("head_branch") != "main" or None in ids
                or ids[0] != ids[1] or "id" not in a or not isinstance(a.get("created_at"), str)):
            continue
        valid.append(a)
    seconds, read = {}, 0
    for a in sorted(valid, key=lambda x: x["created_at"], reverse=True)[:records]:
        try:
            raw = gh(f"repos/{repo}/actions/artifacts/{a['id']}/zip")
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                rows = json.loads(z.read("tests-ran.json"))["rows"]
            if not isinstance(rows, list): continue
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, EOFError, zipfile.BadZipFile): continue
        read += 1
        for row in rows:
            try:
                if row["state"] != "ran": continue
                path, value = row["path"], float(row["seconds"])
                if not isinstance(path, str) or value < 0 or not math.isfinite(value): continue
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError): continue
            seconds[path] = max(value, seconds.get(path, 0.0))
    return seconds, read


def _seconds_file(path):
    try:
        raw = json.loads(path.read_text())["seconds"]
        return {p: float(s) for p, s in raw.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError): return {}


def read_seconds(root: Path) -> dict[str, float]:
    """Stored times with the optional CI file on top; bad files are ignored alone."""
    seconds = _seconds_file(root / SECONDS_FILE)
    override = os.environ.get("KIPI_TEST_SECONDS")
    if override: seconds.update(_seconds_file(Path(override)))
    return seconds


def spread(cost: dict[str, float], n: int) -> list[list[str]]:
    """PURE. Longest first onto the currently emptiest of exactly n parts."""
    parts, load = [[] for _ in range(n)], [0.0] * n
    for path in sorted(cost, key=lambda p: (-cost[p], p)):
        i = load.index(min(load))
        parts[i].append(path)
        load[i] += cost[path]
    return parts


def ends(part: list[str], took: dict[str, float], serial: set[str], workers: int) -> float:
    """PURE. When a machine with these tests is done, as run_jobs in capability-gate.py runs them: each
    free worker takes the next test, and the serial ones start after the last of the pool."""
    free = [0.0] * workers
    for p in part:
        if p not in serial:
            free[free.index(min(free))] += took[p]
    return max(free) + sum(took[p] for p in part if p in serial)


def divide(entries: list[dict], seconds: dict[str, float], workers: int) -> list[list[str]]:
    """PURE. The parts, each longest first. Every entry is in exactly one.

    Each test goes to the emptiest of the machines that it does not make the last one to end. Until
    2026-12-31 only the seconds were added up: a serial test of 100 s stood behind a file of 400 s, and
    that machine decided the whole check in 11 of the 22 runs over 10 minutes (ASK-8014)."""
    took = {e["path"]: seconds.get(e["path"], UNKNOWN_S) for e in entries}
    serial = {e["path"] for e in entries if e.get("serial") is True}
    cost = {p: s * (workers if p in serial else 1) for p, s in took.items()}
    n = math.ceil(sum(cost.values()) / (workers * PART_TARGET_S)) if cost else 0
    parts: list[list[str]] = [[] for _ in range(max(1, min(MAX_PARTS, len(cost), n)))]
    last = 0.0   # when the slowest machine ends so far
    for path in sorted(cost, key=lambda p: (-cost[p], p)):
        part = min(parts, key=lambda p: (max(last, ends([*p, path], took, serial, workers)), sum(cost[t] for t in p)))
        part.append(path)
        last = max(last, ends(part, took, serial, workers))
    return parts


def tree_parts(root: Path, tree: str, of: int) -> list[list[str]]:
    """Every file pytest collects under `tree` by default, in exactly one of `of` parts. No plan
    travels: each machine works out the same answer from the same commit."""
    paths = {p.relative_to(root).as_posix() for pattern in ("test_*.py", "*_test.py")
             for p in (root / tree).rglob(pattern)}
    seconds = _seconds_file(root / SECONDS_FILE)   # never KIPI_TEST_SECONDS: it differs per machine
    # In name order inside a part, as pytest walks a directory.
    return [sorted(part) for part in spread({p: seconds.get(p, UNKNOWN_S) for p in paths}, of)]


def digest(parts: list[list[str]]) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:16]


def write_plan(root: Path, manifest: dict, only, base: str, out: str, notes: list[str],
               workers: int) -> None:
    """`only` is select_for_diff's answer: a set of paths, or None for every test.
    `selected` keeps that answer as it came. A picked path the manifest does not hold
    gets no part, and the join then names it instead of nobody noticing."""
    entries = [e for e in manifest.get("expected_tests", []) if only is None or e["path"] in only]
    seconds = read_seconds(root)
    # A test whose subject is macOS gets a macOS machine, after the Linux parts.
    mac = [e for e in entries if e.get("os") == "mac"]
    linux = divide([e for e in entries if e.get("os") != "mac"], seconds, workers) if len(mac) < len(entries) else []
    parts = linux + (divide(mac, seconds, workers) if mac else [])
    plan = {"base": base, "digest": digest(parts), 
            "selected": sorted(only if only is not None else [e["path"] for e in entries]),
            "parts": parts, "gate_notes": list(notes),
            "seconds": {e["path"]: seconds[e["path"]] for e in entries if e["path"] in seconds}}
    Path(out).write_text(json.dumps(plan, indent=1))
    notes.append(f"plan: {len(entries)} tests in {len(parts)} part(s): "
                 + ", ".join(f"{len(p)} tests {sum(seconds.get(t, UNKNOWN_S) for t in p):.0f}s" for p in parts))
    # The matrix in validate.yml. A number, a fixed runner name and a yes/no, so nothing
    # from a path reaches a shell.
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write("parts=" + json.dumps([
                {"n": n, "os": "ubuntu-latest" if n <= len(linux) else "macos-latest",
                 "mcp": any(t.startswith(MCP_TESTS) for t in p)} for n, p in enumerate(parts, 1)]) + "\n")


def run_part(root: Path, plan: dict, part: int, out: Path) -> int:
    gate = load_gate()
    errors, notes = [], []
    mode = gate.detect_mode(root, errors)
    manifest = gate.load_manifest(root, errors)
    if manifest is None:
        gate.report(mode, errors, notes)
        return 1
    gate.load_overlay(root, manifest, errors)
    mine = plan["parts"][part - 1]
    by_path = {e["path"]: e for e in manifest["expected_tests"]}
    # In the plan's order: the longest starts first, so it never starts last.
    todo = {**manifest, "expected_tests": [by_path[p] for p in mine if p in by_path]}
    recorded = plan["seconds"] if "seconds" in plan else read_seconds(root)
    rows = gate.run_tests(root, todo, mode, errors, notes, recorded=recorded)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"part-{part}.json").write_text(json.dumps(
        {"part": part, "digest": plan["digest"], "rows": rows, "errors": errors, "notes": notes}))
    gate.report(mode, errors, notes)
    return 1 if errors else 0


def join(plan: dict | None, results: list[dict], job_results: dict[str, str]) -> tuple[list[str], list[str], list[dict]]:
    """PURE. (errors, notes, rows). job_results is {job name: GitHub's result}."""
    errors, notes, rows = [], [], []
    for job, result in job_results.items():
        if result != "success":
            errors.append(f"job {job} ended '{result or 'unknown'}', not success; its own log says why")
    if plan is None:
        return errors + ["no plan: nothing says which tests this change needs"], notes, rows
    notes += plan["gate_notes"]
    ran_in: dict[str, list[int]] = {}
    by_part = {r["part"]: r for r in results}
    for k, tests in enumerate(plan["parts"], 1):
        r = by_part.get(k)
        if r is None:
            errors.append(f"part {k} of {len(plan['parts'])} left no result (failed before it wrote, "
                          f"cancelled, or never started): {len(tests)} tests did not run")
            continue
        if r["digest"] != plan["digest"]:
            errors.append(f"part {k} ran another plan ({r['digest']}, not {plan['digest']})")
        errors += r["errors"]
        notes += r["notes"]
        rows += r["rows"]
        for row in r["rows"]:
            if row["state"] in ACCOUNTED:
                ran_in.setdefault(row["path"], []).append(k)
    picked = set(plan["selected"])
    # THE COMPARISON IS WITH THE PICKER'S LIST, not with the parts' own lists: a
    # test the division dropped is in no part, so the parts agree with each other.
    for path in sorted(picked - set(ran_in)):
        errors.append(f"picked but ran in no part: {path}")
    for path in sorted(set(ran_in) - picked):
        errors.append(f"ran but was not picked: {path}")
    for path, ks in sorted(ran_in.items()):
        if len(ks) > 1:
            errors.append(f"ran {len(ks)} times, in parts {ks}: {path}")
    notes.append(f"{len(picked)} picked, {len(ran_in)} accounted for in {len(by_part)} part(s)")
    return errors, notes, rows


def time_warnings(plan, rows):
    if plan is None: return []
    recorded, missing, lines = plan.get("seconds", {}), set(), []
    for row in rows:
        try:
            raw_path = row["path"]; path = raw_path.replace("\r", "").replace("\n", "")
            if row.get("state") == "ran" and raw_path not in recorded:
                missing.add(path)
            seconds, limit = float(row["seconds"]), float(row["limit"])
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
        if limit > 0 and seconds > 0.70 * limit:
            lines.append(f"{path} took {seconds:.1f} s of its {limit:g} s")
    if missing:
        lines.insert(0, "no recorded time for ran tests: " + ", ".join(sorted(missing))
                     + "; each had only its declared limit")
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--plan", required=True)
    r.add_argument("--part", required=True, type=int)
    r.add_argument("--out", required=True)
    r.add_argument("--repo-root", default=".")
    t = sub.add_parser("times")
    t.add_argument("--repo", required=True)
    t.add_argument("--records", type=int, default=8)
    t.add_argument("--out")
    t.add_argument("--write", action="store_true")
    t.add_argument("--repo-root", default=".")
    tr = sub.add_parser("tree")
    tr.add_argument("tree", metavar="TREE")
    tr.add_argument("--part", required=True, type=int)
    tr.add_argument("--of", required=True, type=int)
    tr.add_argument("--repo-root", default=".")
    j = sub.add_parser("join")
    j.add_argument("--plan", required=True)
    j.add_argument("--results", required=True)
    j.add_argument("--job", action="append", default=[], metavar="NAME=RESULT")
    j.add_argument("--record", default="", metavar="FILE", help="write the merged rows here")
    a = ap.parse_args(argv)
    if a.cmd == "times":
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", a.repo): ap.error("--repo must be OWNER/NAME")
        seconds, count = measured_seconds(a.repo, a.records)
        measured = f"{date.today().isoformat()}, {count} tests-ran records from main"
        if a.out:
            Path(a.out).write_text(json.dumps(
                {"measured": measured, "seconds": seconds}, indent=1) + "\n")
        if not count:
            print("::warning::no measured test times from GitHub; the stored test-seconds.json is used")
            return 0
        if a.write:
            root, target = Path(a.repo_root), Path(a.repo_root) / SECONDS_FILE
            merged = _seconds_file(target)
            merged.update(seconds)
            merged = {p: merged[p] for p in sorted(merged) if (root / p).is_file()}
            with tempfile.NamedTemporaryFile("w", dir=target.parent, prefix=target.name + ".", delete=False,
                                             encoding="utf-8") as f:
                f.write(json.dumps({"measured": measured, "seconds": merged}, indent=1) + "\n")
                temporary = f.name
            os.chmod(temporary, target.stat().st_mode & 0o777 if target.exists() else 0o644)
            os.replace(temporary, target)
        return 0
    if a.cmd == "tree":
        if not 1 <= a.part <= a.of:
            ap.error(f"part {a.part} is not one of {a.of}")
        root = Path(a.repo_root).resolve()
        parts = tree_parts(root, a.tree, a.of)
        files, total = parts[a.part - 1], sum(map(len, parts))
        if not total:
            ap.error(f"{a.tree} holds no test file")
        print(f"tree part {a.part} of {a.of}: {len(files)} of {total} test files", flush=True)
        # `pytest` with no file would run the whole repo.
        return subprocess.run(["pytest", *files, "-q"], cwd=root).returncode if files else 0
    plan_file = Path(a.plan)
    if a.cmd == "run":
        plan = json.loads(plan_file.read_text())
        if not 1 <= a.part <= len(plan["parts"]):
            ap.error(f"part {a.part} is not one of {len(plan['parts'])}")
        return run_part(Path(a.repo_root).resolve(), plan, a.part, Path(a.out))
    plan = json.loads(plan_file.read_text()) if plan_file.is_file() else None
    results = [json.loads(p.read_text()) for p in sorted(Path(a.results).glob("part-*.json"))]
    errors, notes, rows = join(plan, results, dict(x.split("=", 1) for x in a.job))
    if a.record:
        Path(a.record).write_text(json.dumps({"base": (plan or {}).get("base"), "rows": rows}, indent=1))
    for line in time_warnings(plan, rows):
        print(f"::warning::{line}")
    # The gate's own printer, so whoever reads validate's log finds the same RED lines.
    load_gate().report("joined", errors, notes)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
