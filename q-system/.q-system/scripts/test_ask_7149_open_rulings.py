#!/usr/bin/env python3
"""ASK-7149 batch: three founder rulings held by executable checks.

Holds the acts named by these memory notes:
  * no-full-suite-on-commit.md: verify refuses a full-suite required check;
  * feedback_repeated_narrow_fixes_mean_full_rca.md: a returning problem stops
    at the third patch and asks for the class RCA first;
  * arctic-shift-is-the-only-reddit-transport.md: the shared Reddit module is
    the only read path and direct side doors are refused.

Run: python3 test_ask_7149_open_rulings.py [--mutants]
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TEST_REL = "q-system/.q-system/scripts/test_ask_7149_open_rulings.py"
FILES = (
    "plugins/kipi-dsse/scripts/check_budget.py",
    "q-system/.q-system/scripts/problem_classes.py",
    "plugins/kipi-core/hooks/reddit-route-guard.py",
    TEST_REL,
)


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def code_path(root: Path, name: str) -> Path:
    rel = {
        "check_budget.py": "plugins/kipi-dsse/scripts/check_budget.py",
        "problem_classes.py": "q-system/.q-system/scripts/problem_classes.py",
        "reddit-route-guard.py": "plugins/kipi-core/hooks/reddit-route-guard.py",
    }
    return root / rel[name]


def check_no_full_suite(root: Path) -> None:
    cb = load("check_budget_ask7149", code_path(root, "check_budget.py"))
    for cmd in ("python3 -m pytest", "pytest -q", "bash verify.sh --full", "kipi check"):
        assert cb.is_full_suite(cmd), f"full suite passed the budget: {cmd}"
    for cmd in (
        "python3 -m pytest -q q-system/.q-system/tests/test_problem_classes.py",
        "python3 q-system/.q-system/scripts/test_ask_7149_open_rulings.py --mutants",
    ):
        assert not cb.is_full_suite(cmd), f"targeted check refused as full suite: {cmd}"
    full = ["python3 -m pytest", "python3 -m pytest -q tests/test_tool.py"]
    assert cb.full_suite_checks(full) == ["python3 -m pytest"]


def check_third_patch_stops_for_rca(root: Path) -> None:
    pc = load("problem_classes_ask7149", code_path(root, "problem_classes.py"))
    cls = {"id": "C02", "name": "A finished build is refused by a check already red",
           "question": "Is this test red without the change?",
           "symptom": [{"log": ".config/kipi/linear-worker.log", "re": "refused"}],
           "match": {"words": [r"refused commit"], "files": [], "tickets": [], "not_tickets": {}}}
    t0 = dt.datetime(2026, 12, 18, 12, 0, tzinfo=dt.timezone.utc)
    at = lambda hours: t0 + dt.timedelta(hours=hours)
    fixes = [{"pr": "kipi-system#1", "at": at(0)}, {"pr": "kipi-system#2", "at": at(24)}]
    one_return = pc.judge(cls, fixes[:1], [at(5)], at(6))
    assert one_return["state"] == "open", one_return
    two_returns = pc.judge(cls, fixes, [at(5), at(30)], at(31))
    assert (two_returns["rounds"], two_returns["state"]) == (2, "rca-required"), two_returns
    ans = pc.stop_answer("A refused commit gets one rework pass", now=at(32), classes=[cls],
                         state={"at": pc.iso(at(31)), "seen": {"C02": [pc.iso(at(5)), pc.iso(at(30))]},
                                "fixes": {"C02": [{"pr": f["pr"], "at": pc.iso(f["at"])} for f in fixes]}})
    assert ans["stop"] and "RCA first" in ans["why"], ans


def check_reddit_side_doors_refused(root: Path) -> None:
    guard = load("reddit_guard_ask7149", code_path(root, "reddit-route-guard.py"))
    refused = (
        ("mcp__plugin_kipi-core_kipi__kipi_reddit_listing", {"subreddit": "ClaudeAI"}),
        ("WebFetch", {"url": "https://www.reddit.com/r/ClaudeAI/new.json"}),
        ("WebFetch", {"url": "https://api.pullpush.io/reddit/search/submission/?q=x"}),
        ("WebFetch", {"url": "https://arctic-shift.photon-reddit.com/api/posts/search?subreddit=x"}),
        ("mcp__claude_ai_Firecrawl__firecrawl_scrape", {"url": "https://old.reddit.com/r/x/"}),
    )
    for tool, inp in refused:
        assert guard.verdict(tool, inp), f"side door stayed open: {tool} {inp}"
    allowed = (
        ("WebFetch", {"url": "https://docs.python.org/3/"}),
        ("Read", {"file_path": "/tmp/reddit.json"}),
    )
    for tool, inp in allowed:
        assert guard.verdict(tool, inp) == "", f"sanctioned read refused: {tool} {inp}"


CASES = (check_no_full_suite, check_third_patch_stops_for_rca, check_reddit_side_doors_refused)

MUTANTS = (
    ("full-suite pytest check disabled",
     "    return True\n\n\ndef _targets",
     "    return False\n\n\ndef _targets",
     "plugins/kipi-dsse/scripts/check_budget.py"),
    ("third patch no longer stops",
     "    elif len(rds) >= MAX_PATCHES - 1:\n",
     "    elif len(rds) >= MAX_PATCHES:\n",
     "q-system/.q-system/scripts/problem_classes.py"),
    ("reddit hosts are not blocked",
     "    return any(host == h or host.endswith(\".\" + h) for h in BLOCKED_HOSTS)\n",
     "    return False\n",
     "plugins/kipi-core/hooks/reddit-route-guard.py"),
)


def run_cases(root: Path) -> list[str]:
    failed = []
    for fn in CASES:
        try:
            fn(root)
            print(f"PASS {fn.__name__}")
        except Exception as exc:  # noqa: BLE001
            failed.append(fn.__name__)
            print(f"FAIL {fn.__name__}: {type(exc).__name__}: {exc}")
    return failed


def run_mutants() -> list[str]:
    failed = []
    for name, old, new, rel in MUTANTS:
        tmp = Path(tempfile.mkdtemp(prefix="ask7149-open-mutant-"))
        try:
            for f in FILES:
                dst = tmp / f
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(ROOT / f, dst)
            target = tmp / rel
            src = target.read_text()
            if old not in src:
                failed.append(name)
                print(f"FAIL mutant target present: {name}")
                continue
            target.write_text(src.replace(old, new, 1))
            r = subprocess.run([sys.executable, str(tmp / TEST_REL)],
                               capture_output=True, text=True, timeout=90)
            if r.returncode == 0:
                failed.append(name)
                print(f"FAIL mutant survived: {name}")
            else:
                print(f"PASS mutant killed: {name}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return failed


if __name__ == "__main__":
    bad = run_cases(ROOT)
    if "--mutants" in sys.argv:
        bad += run_mutants()
    print(f"{len(bad)} failed")
    sys.exit(1 if bad else 0)