#!/usr/bin/env python3
"""DELIVERED is not ENFORCED: lesson delivery and real enforcement stay apart (ASK-7149).

RED CASE: test_memory_rulings_held_f2.py proves a lesson body reaches the model.
memory_triage.py called that ENFORCED-ELSEWHERE, so 36 notes whose words were
only delivered counted as held. The two cases here pin the split:

  * a note named only by the delivery test is DELIVERED;
  * DELIVERED stays in the sweep's unheld count, because delivery is not a gate.

Fixtures live in temp dirs with a temp HOME; no machine path is read or written.
Run: python3 test_memory_triage_delivered.py [--mutants]
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DELIVERY_TEST = "test_memory_rulings_held_f2.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mt = _load("memory_triage", HERE / "memory_triage.py")


def note(name: str) -> str:
    return (f"---\nname: {name}\ndescription: d\nmetadata:\n  type: feedback\n---\n"
            "Never push on Fridays.\n")


def world(tmp: Path) -> tuple[Path, Path, Path]:
    home = tmp / "home"
    root = tmp / "repo"
    mem = home / ".claude/projects/p/memory"
    hooks = home / ".claude/hooks"
    scripts = root / "q-system/.q-system/scripts"
    mem.mkdir(parents=True)
    hooks.mkdir(parents=True)
    scripts.mkdir(parents=True)
    (home / ".claude/rules").mkdir(parents=True)
    (mem / "feedback_delivered-by-lesson.md").write_text(
        note("delivered-by-lesson"), encoding="utf-8")
    (hooks / DELIVERY_TEST).write_text("# delivers delivered-by-lesson\n", encoding="utf-8")
    return home, root, mem


def classify(home: Path, root: Path, mem: Path) -> dict:
    lint = mt._lint()
    holders = lint.Holders(root, user_settings=False)
    corpus = mt.Corpus([root], home, [str(mem / "*.md")])
    path = mem / "feedback_delivered-by-lesson.md"
    row = mt.classify(str(path), path.read_text(encoding="utf-8"), corpus, lint, holders)
    assert row is not None
    return row


def run_sweep(home: Path, root: Path, mem: Path, sidecar: Path) -> dict:
    r = subprocess.run(
        [sys.executable, str(HERE / "capability-claim-lint.py"), "--memory-sweep",
         "--json", "--glob", str(mem / "*.md"), "--root", str(root)],
        capture_output=True, text=True, check=False,
        env=dict(os.environ, HOME=str(home), KIPI_MEMORY_TRIAGE=str(sidecar),
                 KIPI_RETIRED_PROJECTS=str(home / "no-retired.json")))
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


CASES = []


def case(fn):
    CASES.append(fn)
    return fn


@case
def delivery_only_is_delivered(tmp: Path) -> None:
    home, root, mem = world(tmp)
    row = classify(home, root, mem)
    assert row["class"] == "DELIVERED", row
    assert row["enforcer"].endswith(DELIVERY_TEST), row
    assert "delivered" in row["evidence"].lower(), row


@case
def delivered_stays_in_the_sweeps_unheld_count(tmp: Path) -> None:
    home, root, mem = world(tmp)
    out = tmp / "memory-triage.json"
    r = subprocess.run(
        [sys.executable, str(HERE / "memory_triage.py"), "--glob", str(mem / "*.md"),
         "--root", str(root), "--home", str(home), "--out", str(out)],
        capture_output=True, text=True, check=False,
        env=dict(os.environ, HOME=str(home),
                 KIPI_RETIRED_PROJECTS=str(home / "no-retired.json")))
    assert r.returncode == 0, r.stderr
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["counts"]["DELIVERED"] == 1, data["counts"]
    sweep = run_sweep(home, root, mem, out)
    assert sweep["triaged_out"] == 0, sweep
    assert sweep["state_a_rule"] == 1, sweep
    assert sweep["unheld"][0]["note"].endswith("feedback_delivered-by-lesson.md"), sweep


MUTANTS = [
    ("delivery holder is not an enforcer",
     'DELIVERY_HOLDERS = {"test_memory_rulings_held_f2.py"}',
     "DELIVERY_HOLDERS = set()", "memory_triage.py"),
    ("delivered notes leave the sweep",
     'r.get("class") in ("HISTORY", "SUPERSEDED")',
     'r.get("class") in ("HISTORY", "SUPERSEDED", "DELIVERED")',
     "capability-claim-lint.py"),
]
FILES = ("memory_triage.py", "capability-claim-lint.py", "memory_conventions.py",
         "test_memory_triage_delivered.py")


def run_cases() -> list[str]:
    failures = []
    for fn in CASES:
        with tempfile.TemporaryDirectory(prefix="mtr-delivered-") as d:
            try:
                fn(Path(d))
                print(f"PASS {fn.__name__}")
            except Exception as exc:  # noqa: BLE001 - the harness reports every case
                failures.append(fn.__name__)
                print(f"FAIL {fn.__name__}: {type(exc).__name__}: {exc}")
    return failures


def run_mutants() -> list[str]:
    failures = []
    for name, old, new, fname in MUTANTS:
        d = Path(tempfile.mkdtemp(prefix="mtr-delivered-mutant-"))
        for f in FILES:
            shutil.copy(HERE / f, d / f)
        p = d / fname
        src = p.read_text(encoding="utf-8")
        if old not in src:
            failures.append(name)
            print(f"FAIL mutant target present: {name}")
            continue
        p.write_text(src.replace(old, new, 1), encoding="utf-8")
        r = subprocess.run([sys.executable, str(d / "test_memory_triage_delivered.py")],
                           capture_output=True, text=True, check=False)
        if r.returncode == 0:
            failures.append(name)
            print(f"FAIL mutant survived: {name}")
        else:
            print(f"PASS mutant killed: {name}")
    return failures


if __name__ == "__main__":
    failed = run_cases()
    if "--mutants" in sys.argv:
        failed += run_mutants()
    print(f"{len(failed)} failed")
    sys.exit(1 if failed else 0)