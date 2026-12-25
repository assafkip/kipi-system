#!/usr/bin/env python3
"""memory_ruling_select.py picks founder-ruling notes by text and --check holds the set (ASK-7149).

RED CASE: two hand-typed greps gave 261 and 210 for the same backlog. The
selector is code, picks by the note's text (not its class), and --check fails
while one is ACTIVE-UNENFORCED, or when a pinned note lost its ruling words or
was deleted (a note must never leave the backlog by being cut).

Fixtures live in a temp dir; no machine path is read or written.
Mutation: each mutant breaks one clause in a COPY and the suite must go red.
Run: python3 test_memory_ruling_select.py
"""
from __future__ import annotations

import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Every temp dir this file makes sits under one run root, removed at exit, so a
# run leaves nothing behind (2026-12-22: 560 ecl-home-* and 676 mrs-home-* in the
# temp folder, one per case, none removed).
_RUN_ROOT = tempfile.mkdtemp(prefix="mrs-run-")
atexit.register(shutil.rmtree, _RUN_ROOT, True)

HERE = Path(__file__).resolve().parent
SCRIPT = "memory_ruling_select.py"
FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def run(script: Path, *args) -> subprocess.CompletedProcess:
    # HOME points at an empty temp dir: the retired check's default glob is
    # ~/.claude, and a test must never read the live memory notes.
    env = {**os.environ, "HOME": tempfile.mkdtemp(prefix="mrs-home-", dir=_RUN_ROOT)}
    env.pop("KIPI_MEMORY_TRIAGE", None)
    return subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True, env=env)


def world(tmp: Path, classes: dict) -> Path:
    """Notes plus a sidecar naming them. classes: name -> (text, class)."""
    rows = []
    for name, (text, cls) in classes.items():
        p = tmp / name
        p.write_text(text, encoding="utf-8")
        rows.append({"note": str(p), "class": cls, "sha256": "x"})
    side = tmp / "side.json"
    side.write_text(json.dumps({"generated": "t", "notes": rows}), encoding="utf-8")
    return side


RULING = "Founder, 2026-12-15, verbatim: \"never push on Fridays\"."
PLAIN = "Never push on Fridays."


def suite(script: Path) -> list[str]:
    global FAILS
    FAILS = []
    tmp = Path(tempfile.mkdtemp(prefix="mrs-"))
    try:
        side = world(tmp, {"a.md": (RULING, "ACTIVE-UNENFORCED"), "b.md": (PLAIN, "ACTIVE-UNENFORCED"),
                           "c.md": (RULING, "HELD")})
        out = tmp / "sel.jsonl"
        r = run(script, "--sidecar", str(side), "--out", str(out), "--check")
        sel = [json.loads(l) for l in out.read_text().splitlines()] if out.exists() else []
        names = sorted(Path(x["note"]).name for x in sel)
        check("selects ruling notes by text whatever their class", names == ["a.md", "c.md"], str(names))
        check("non-ruling note left out", "b.md" not in names)
        check("--check red while a ruling note is ACTIVE-UNENFORCED", r.returncode == 1, r.stdout)

        side = world(tmp, {"a.md": (RULING, "SUPERSEDED"), "b.md": (PLAIN, "ACTIVE-UNENFORCED"),
                           "c.md": (RULING, "HELD")})
        r = run(script, "--sidecar", str(side), "--check", "--pinned", str(out))
        check("--check green when every ruling note left ACTIVE-UNENFORCED", r.returncode == 0, r.stdout)

        side = world(tmp, {"a.md": ("Never push on Fridays, he said.", "ACTIVE-UNENFORCED"),
                           "c.md": (RULING, "HELD")})
        r = run(script, "--sidecar", str(side), "--check", "--pinned", str(out))
        check("pinned note with its ruling words cut is red", r.returncode == 1 and "lost its ruling" in r.stdout,
              r.stdout)

        (tmp / "a.md").unlink()
        side = tmp / "side2.json"
        side.write_text(json.dumps({"generated": "t", "notes": [
            {"note": str(tmp / "c.md"), "class": "HELD"}]}), encoding="utf-8")
        r = run(script, "--sidecar", str(side), "--check", "--pinned", str(out))
        check("pinned note that was deleted is red", r.returncode == 1 and "deleted" in r.stdout, r.stdout)

        # Review #1238: a one-row jsonl pin (what --out writes for one note) parses
        # as one object, not a list; it must still pin that note.
        one = tmp / "one.jsonl"
        one.write_text(json.dumps({"note": str(tmp / "c.md")}) + "\n", encoding="utf-8")
        r = run(script, "--sidecar", str(side), "--check", "--pinned", str(one))
        check("one-row jsonl pin reads", r.returncode == 0 and "Traceback" not in r.stderr, r.stderr[-300:])

        # RULE-2026-12-16-MEMRETIRE: a retired note names its old project path;
        # the path must be gone and must be the path this memory dir belongs to.
        empty = world(tmp, {"c.md": (RULING, "HELD")})
        gone = tmp / "proj" / "old_hub"
        live = tmp / "proj" / "live"
        live.mkdir(parents=True)
        slug = lambda p: "".join(ch if ch.isalnum() else "-" for ch in str(p))
        projects = tmp / "home" / "projects"

        def retired_note(proj: Path, dir_proj: Path, line: bool = True) -> str:
            d = projects / slug(dir_proj) / "memory"
            d.mkdir(parents=True, exist_ok=True)
            head = (f"RETIRED 2026-12-16 RULE-2026-12-16-MEMRETIRE: project path {proj}. Dissolved.\n"
                    if line else "Cites RULE-2026-12-16-MEMRETIRE only.\n")
            (d / "n.md").write_text(f"---\nname: n\n---\n{head}{RULING}\n", encoding="utf-8")
            return str(projects / "*" / "memory" / "*.md")

        def rcheck(g):
            return run(script, "--sidecar", str(empty), "--check", "--glob", g)

        r = rcheck(retired_note(gone, gone))
        check("retired note whose project path is gone holds", r.returncode == 0, r.stdout)
        shutil.rmtree(projects)
        r = rcheck(retired_note(live, live))
        check("retired note whose project path exists is red", r.returncode == 1 and "exists again" in r.stdout,
              r.stdout)
        shutil.rmtree(projects)
        r = rcheck(retired_note(gone, live))
        check("retired note naming another project's path is red",
              r.returncode == 1 and "not this memory dir" in r.stdout, r.stdout)
        shutil.rmtree(projects)
        agent = tmp / "home" / "agent-memory" / "sana"
        agent.mkdir(parents=True)
        (agent / "n.md").write_text(
            f"---\nname: n\n---\nRETIRED 2026-12-16 RULE-2026-12-16-MEMRETIRE: project path {gone}. x\n", "utf-8")
        r = rcheck(str(agent / "*.md"))
        check("agent memory note cannot retire by project path", r.returncode == 1 and "not project memory" in r.stdout,
              r.stdout)
        r = rcheck(retired_note(gone, gone, line=False))
        check("retired id with no RETIRED line is red", r.returncode == 1 and "no 'RETIRED" in r.stdout, r.stdout)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return list(FAILS)


MUTANTS = [
    ("one-row pin crashes", "    if isinstance(rows, dict):\n        rows = [rows]\n", ""),
    ("revived project passes", "        elif os.path.exists(proj):", "        elif False:"),
    ("any memory dir passes", "f.parent.parent.name != project_slug(proj)", "False"),
    ("retired violations ignored by --check", "missing or retired else 0", "missing else 0"),
    ("check ignores ACTIVE-UNENFORCED", "return 1 if active or missing or retired else 0",
     "return 1 if missing or retired else 0"),
    ("deleted pinned note passes", "                missing.append(n)\n                print(f\"  pinned note was deleted",
     "                print(f\"  pinned note was deleted"),
    ("cut ruling words pass", "            elif n in listed:\n                missing.append(n)",
     "            elif n in listed:\n                pass"),
    ("selector ignores the text", "        if RULING_RE.search(text):\n            out.append", "        if True:\n            out.append"),
]


def main() -> int:
    fails = suite(HERE / SCRIPT)
    if fails:
        print(f"{len(fails)} FAILED")
        return 1
    src = (HERE / SCRIPT).read_text(encoding="utf-8")
    killed = 0
    for name, old, new in MUTANTS:
        if old not in src:
            print(f"FAIL mutant anchor missing: {name}")
            return 1
        d = Path(tempfile.mkdtemp(prefix="mrs-mut-"))
        try:
            (d / SCRIPT).write_text(src.replace(old, new, 1), encoding="utf-8")
            if suite(d / SCRIPT):
                killed += 1
            else:
                print(f"FAIL mutant survived: {name}")
        finally:
            shutil.rmtree(d, ignore_errors=True)
    print(f"mutants killed {killed}/{len(MUTANTS)}")
    return 0 if killed == len(MUTANTS) else 1


if __name__ == "__main__":
    sys.exit(main())
