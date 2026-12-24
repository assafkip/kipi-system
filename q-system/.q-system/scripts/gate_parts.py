#!/usr/bin/env python3
"""The capability gate's picked tests, run on several machines (ASK-7719).

WHY. Measured 2026-12-23 over 155 green pull request runs: validate took a median
1249 s, 1148 s of it one step on one machine. The same tests on four machines are
the same work in about a third of the time. This file changes WHERE a test runs,
never WHETHER: change-size.py stays the one picker.

THREE STEPS, one per job in validate.yml:
  plan   capability-gate.py --diff-base B --plan-out plan.json. Picks once and calls
         write_plan here. One pick, because four machines that each picked for
         themselves could disagree, and a test all four leave to another runs nowhere.
  run    gate_parts.py run --plan plan.json --part K --out DIR. Runs part K through
         capability-gate.py's own runner and writes DIR/part-K.json.
  join   gate_parts.py join --plan plan.json --results DIR. The required check.
         Red unless the plan succeeded, every part left a result for THIS plan with
         no error, and every picked test is in exactly one part.

THE JOIN FAILS CLOSED. GitHub reports a skipped required job as passed, and a job
whose `needs` failed is skipped. So validate.yml runs the join with `if: always()`,
and the join trusts no job status alone: a part that was cancelled, never started or
crashed before it wrote leaves no file, and no file is red.

HOW IT DIVIDES. By the seconds in test-seconds.json, longest first onto the emptiest
machine. A stale or missing number costs balance, never coverage. A `serial` test
holds the whole machine, so its seconds count once per worker. A small pick gets
fewer machines: open PRs share 40, and each part spends about 40 s on set-up.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SECONDS_FILE = "q-system/.q-system/test-seconds.json"
# Modelled over 94 merges, 2026-12-23 (ASK-7719): with the slow tests made faster, six
# machines end a median change 65 s sooner than four. Eight gain 19 s more, so six.
MAX_PARTS = 6
# One machine's share before a second one is worth its set-up.
PART_TARGET_S = 150
# A test nobody has timed yet. The median of the 585 timed on 2026-12-23 is
# 1.6 s; this is above it so a batch of new tests spreads out instead of piling up.
UNKNOWN_S = 10
# These need the plugin's own dependencies, installed only on the machine that runs them.
MCP_TESTS = "plugins/kipi-core/kipi-mcp/tests/"
# A browser takes 21 s to install, once 1,079 s, and few changes pick a test that opens one.
# Run on GitHub with and without it, 2026-12-23: 19 of the 48 tests that could need it answered
# differently, all named like this. The words are for one that comes later under another name.
BROWSER_NAME = re.compile(r"test_(dc|design)_")
BROWSER_WORDS = re.compile(r"(?m)^\s*(import|from) (playwright|PIL)\b|environ[^\n]*DC_REQUIRE_REAL_PRODUCERS")
# States run_tests gives a test that did not execute, each with its own reason.
ACCOUNTED = {"ran", "failed", "timeout", "quarantined", "skeleton-only", "zero-execution"}


def load_gate():
    spec = importlib.util.spec_from_file_location("capability_gate", HERE / "capability-gate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read_seconds(root: Path) -> dict[str, float]:
    """{} when the file is absent or unreadable: the balance and the raised limits
    (capability-gate.py limit_for) are lost, no test is."""
    try:
        raw = json.loads((root / SECONDS_FILE).read_text())["seconds"]
        return {p: float(s) for p, s in raw.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def divide(entries: list[dict], seconds: dict[str, float], workers: int) -> list[list[str]]:
    """PURE. The parts, each longest first. Every entry is in exactly one."""
    cost = {}
    for e in entries:
        s = seconds.get(e["path"], UNKNOWN_S)
        cost[e["path"]] = s * (workers if e.get("serial") is True else 1)
    n = math.ceil(sum(cost.values()) / (workers * PART_TARGET_S)) if cost else 0
    n = max(1, min(MAX_PARTS, len(cost), n))
    parts, load = [[] for _ in range(n)], [0.0] * n
    for path in sorted(cost, key=lambda p: (-cost[p], p)):
        i = load.index(min(load))
        parts[i].append(path)
        load[i] += cost[path]
    return parts


def needs_browser(root: Path, test: str) -> bool:
    if BROWSER_NAME.match(Path(test).name):
        return True
    try:
        return bool(BROWSER_WORDS.search((root / test).read_text(errors="replace")))
    except OSError:
        return False    # no such file: the run says so by name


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
            "parts": parts, "gate_notes": list(notes)}
    Path(out).write_text(json.dumps(plan, indent=1))
    notes.append(f"plan: {len(entries)} tests in {len(parts)} part(s): "
                 + ", ".join(f"{len(p)} tests {sum(seconds.get(t, UNKNOWN_S) for t in p):.0f}s" for p in parts))
    # The matrix in validate.yml. A number, a fixed runner name and a yes/no, so nothing
    # from a path reaches a shell.
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write("parts=" + json.dumps([
                {"n": n, "os": "ubuntu-latest" if n <= len(linux) else "macos-latest",
                 "mcp": any(t.startswith(MCP_TESTS) for t in p),
                 "browser": any(needs_browser(root, t) for t in p)} for n, p in enumerate(parts, 1)]) + "\n")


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
    rows = gate.run_tests(root, todo, mode, errors, notes)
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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--plan", required=True)
    r.add_argument("--part", required=True, type=int)
    r.add_argument("--out", required=True)
    r.add_argument("--repo-root", default=".")
    j = sub.add_parser("join")
    j.add_argument("--plan", required=True)
    j.add_argument("--results", required=True)
    j.add_argument("--job", action="append", default=[], metavar="NAME=RESULT")
    j.add_argument("--record", default="", metavar="FILE", help="write the merged rows here")
    a = ap.parse_args(argv)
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
    # The gate's own printer, so whoever reads validate's log finds the same RED lines.
    load_gate().report("joined", errors, notes)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
