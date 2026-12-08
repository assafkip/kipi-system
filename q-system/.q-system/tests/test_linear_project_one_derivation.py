#!/usr/bin/env python3
"""A registry row's board name has ONE derivation: linear_registry.linear_project (ASK-458).

WHY: ASK-729 and ASK-840 each paid for a retyped copy of this derivation that
agreed on the day it was written and then drifted. When ASK-458 was worked
(2026-12-08) four copies remained. Two of them, in cap-ladder.py and
capability_block_expiry.py, read only `linear_project` for the skeleton row. The
live registry's skeleton row carries `name: kipi-system` and no `linear_project`,
so the home project resolved to "" there and to "kipi-system" everywhere else.

No live path: the behaviour case copies the scripts into tmp_path with its own
registry and HOME.
"""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
# A read of the field outside the one module is a second derivation.
READ = re.compile(r"""\.get\(\s*["']linear_project["']""")


def test_no_script_reads_linear_project_itself():
    hits = [f"{p.name}:{n}" for p in sorted(SCRIPTS.glob("*.py")) if p.name != "linear_registry.py"
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if READ.search(line)]
    assert hits == [], "derive through linear_registry.linear_project instead"


def test_scan_can_fail():
    # Negative self-test: the pattern must see the canonical module's own read.
    assert READ.search((SCRIPTS / "linear_registry.py").read_text(encoding="utf-8"))


def test_cap_ladder_home_row_uses_the_name_when_no_alias(tmp_path, monkeypatch):
    scripts = tmp_path / "q-system" / ".q-system" / "scripts"
    scripts.mkdir(parents=True)
    for f in ("cap-ladder.py", "linear_registry.py"):
        shutil.copy(SCRIPTS / f, scripts / f)
    (tmp_path / "instance-registry.json").write_text(json.dumps(
        {"skeleton": {"name": "kipi-system", "remote": "https://github.com/o/kipi-system.git"},
         "instances": []}))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("CAP_LADDER_TARGETS", raising=False)
    spec = importlib.util.spec_from_file_location("cap_ladder_under_test", scripts / "cap-ladder.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert [t["project"] for t in mod.targets()] == ["kipi-system"]
