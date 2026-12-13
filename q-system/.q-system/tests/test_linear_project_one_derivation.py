#!/usr/bin/env python3
"""A registry row's board name has ONE derivation: linear_registry.linear_project (ASK-458).

WHY: ASK-729 and ASK-840 each paid for a retyped copy of this derivation that
agreed on the day it was written and then drifted. When ASK-458 was worked
(2026-12-08), four copies remained: alert-to-linear.py, cap-ladder.py (two) and
capability_block_expiry.py (two). They agreed on main's registry that day, so this
pins the shape, not a live misfiling: any read of the field outside the one
module is a second derivation waiting to drift.

Scope: every .py and .sh under scripts/, heredocs included, in both spellings
(.get("linear_project") and ["linear_project"]). Test files are left out on
purpose: they build fixtures and assert on the field, they do not derive a name.
"""
from __future__ import annotations

import re
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
READ = re.compile(r"""(?:\.get\(|\[)\s*["']linear_project["']""")


def _is_test(p: Path) -> bool:
    return "test" in p.relative_to(SCRIPTS).parts[:-1] or p.name.startswith(("test_", "test-"))


def test_no_script_reads_linear_project_itself():
    hits = []
    for p in sorted(SCRIPTS.rglob("*")):
        if p.suffix not in (".py", ".sh") or not p.is_file() or p.name == "linear_registry.py" or _is_test(p):
            continue
        hits += [f"{p.relative_to(SCRIPTS)}:{n}" for n in _hits(p.read_text(encoding="utf-8", errors="replace"))]
    assert hits == [], "derive through linear_registry.linear_project instead"


def _hits(text: str) -> list[int]:
    # Whole-file text, not per line: `\s` then spans a `.get(` wrapped onto the
    # next line, a style this repo uses (PR #1040 r2). Line numbers of each match.
    return [text.count("\n", 0, m.start()) + 1 for m in READ.finditer(text)]


def test_scan_can_fail():
    # Negative self-test: the pattern sees both spellings and a wrapped call, so a
    # green scan means absent, not unseen.
    assert READ.search((SCRIPTS / "linear_registry.py").read_text(encoding="utf-8"))
    assert READ.search("""name = row["linear_project"]""")
    # PR #1040 r3: through the scan's own function, so a return to per-line
    # splitting goes red here, not only a weaker regex.
    assert _hits("""x = 1\nname = (row.get(\n        "linear_project") or "")\n""") == [2]
