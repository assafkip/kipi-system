#!/usr/bin/env python3
"""No committed launchd template sends its stdout or stderr into a tracked file.

Founder, 2026-11-07: a job writes its state and output under ~/.config/kipi or
~/.local/state/kipi, never into tracked files of a checkout.

Scar (measured 2026-12-22 PT): com.kipi.lessons-daily's StandardOutPath was
__KIPI_REPO__/q-system/output/lessons-daily.out, a tracked file. Every 08:00 run
appended to it, so the shared checkout read dirty, checkout-follow needed an
allow_dirty entry for it, and job-checkouts.json named it as one of the two
reasons the job cannot be pinned (a pinned tree it dirties refuses every
advance). launchd opens these paths itself, before the script runs, so no
script-side redirect can fix it; only the template can.

Read-only: renders each template's two paths as text and asks git which files
are tracked. Nothing is installed, loaded or written.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
TEMPLATE_DIRS = (REPO / "q-system" / ".q-system" / "scripts", REPO / "automation")
KEYS = ("StandardOutPath", "StandardErrorPath")
# install-plist.sh substitutes these two with the checkout the job runs from.
REPO_TOKENS = ("__KIPI_REPO__", "__ROOT__")


def _tracked() -> set[str]:
    out = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z"],
                         capture_output=True, text=True, check=True).stdout
    return {p for p in out.split("\0") if p}


def _log_paths(text: str) -> list[tuple[str, str]]:
    found = []
    for key in KEYS:
        for m in re.finditer(rf"<key>{key}</key>\s*<string>([^<]+)</string>", text):
            found.append((key, m.group(1).strip()))
    return found


def in_tree_tracked(text: str, tracked: set[str]) -> list[str]:
    """Each StandardOutPath/StandardErrorPath that lands on a tracked file."""
    bad = []
    for key, value in _log_paths(text):
        for tok in REPO_TOKENS:
            prefix = tok + "/"
            if value.startswith(prefix) and value[len(prefix):] in tracked:
                bad.append(f"{key}={value}")
    return bad


def _templates():
    for d in TEMPLATE_DIRS:
        yield from sorted(d.glob("com.kipi.*.plist"))


def test_no_template_logs_into_a_tracked_file():
    tracked = _tracked()
    offenders = {}
    for t in _templates():
        bad = in_tree_tracked(t.read_text(encoding="utf-8"), tracked)
        if bad:
            offenders[t.name] = bad
    assert not offenders, (
        "launchd writes these job logs into tracked files of the checkout the job runs "
        f"from; point them under __HOME__/.local/state/kipi instead: {offenders}")


def test_the_check_sees_a_tracked_log_path():
    """Negative self-test: a template pointing at a tracked file is caught,
    with either repo token, and an out-of-tree path is not."""
    tracked = {"q-system/output/x.out"}
    planted = ("<key>StandardOutPath</key><string>__KIPI_REPO__/q-system/output/x.out</string>"
               "<key>StandardErrorPath</key><string>__ROOT__/q-system/output/x.out</string>")
    assert len(in_tree_tracked(planted, tracked)) == 2
    clean = "<key>StandardOutPath</key><string>__HOME__/.local/state/kipi/logs/x.out</string>"
    assert in_tree_tracked(clean, tracked) == []
    untracked = "<key>StandardOutPath</key><string>__KIPI_REPO__/q-system/output/y.out</string>"
    assert in_tree_tracked(untracked, tracked) == []


def test_templates_were_found():
    assert any(t.name == "com.kipi.lessons-daily.plist" for t in _templates())
