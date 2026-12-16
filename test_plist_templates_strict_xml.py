#!/usr/bin/env python3
"""Every plist the repo ships must parse as strict XML (ASK-7062).

Why this exists. On 2026-12-14 the ASK-7062 trigger inventory reported five
installed launchd jobs as invalid XML. They were: each template carried `--`
inside an XML comment (prose like "label -- the watchdog", `--all`, `--apply`).
XML forbids `--` in a comment. Apple's CoreFoundation parser tolerates it, so
`plutil -lint` said OK and launchd loaded and ran every one of them. Every
strict reader did not: `plistlib`/expat and `xmllint` reject the whole file.
fleet-health-daily.py grew a comment-stripping workaround for exactly this
(_XML_COMMENT_RE), and trigger-inventory.py fell back to raw text, so the
defect stayed in the templates and each new reader met it again.

install-plist.sh validates with `plutil -lint`, which is the lenient parser, so
it cannot catch this. This test is the strict check, run over the committed
templates with no stripping. The rendered copy differs only by placeholder
substitution (paths), so a template that parses strictly renders strictly.
"""

import plistlib
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


def _tracked_plists():
    # git ls-files, not rglob: worktrees and build dirs under the repo root
    # would otherwise be scanned, and an untracked scratch plist is not shipped.
    out = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "*.plist"],
        capture_output=True, text=True, check=True,
    ).stdout.split()
    return [ROOT / p for p in out]


def strict_parse_error(raw: bytes):
    """None if `raw` parses as a plist with no leniency, else the error text."""
    try:
        plistlib.loads(raw)
    except Exception as exc:  # noqa: BLE001 - any parse failure is the finding
        return f"{type(exc).__name__}: {exc}"
    return None


PLISTS = _tracked_plists()


def test_collector_found_the_templates():
    # An empty list would pass every parametrized case below by having none.
    names = {p.name for p in PLISTS}
    assert len(PLISTS) >= 20, PLISTS
    assert "com.kipi.launchd-health.plist" in names


def test_checker_rejects_double_hyphen_in_comment():
    # Negative self-test: the exact ASK-7062 defect must be caught.
    bad = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b"<!-- com.kipi.x -- the watchdog, see --all -->\n"
        b'<plist version="1.0"><dict><key>Label</key>'
        b"<string>com.kipi.x</string></dict></plist>\n"
    )
    assert strict_parse_error(bad) is not None
    assert strict_parse_error(bad.replace(b" -- ", b" - ").replace(b"--all", b"all")) is None


@pytest.mark.parametrize("path", PLISTS, ids=lambda p: p.name)
def test_shipped_plist_is_strict_xml(path):
    err = strict_parse_error(path.read_bytes())
    assert err is None, (
        f"{path.relative_to(ROOT)} is not strict XML: {err}. "
        "Usual cause: `--` inside an <!-- comment -->, which plutil and launchd "
        "accept but plistlib and xmllint reject. Reword the comment."
    )
