#!/usr/bin/env python3
"""test_voice_lint_caps: capitals are not a rule, and `--fix` stays callable.

WHY (2026-12-24, ASK-6173): the capitals rule came from one client email in July. He ruled on
2026-08-23 that uneven capitals are his voice, and the rule kept refusing drafts and rewriting
his posts after that. It is deleted.

Isolation: every case writes to a tempfile. No test touches a real content path.
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "voice-lint.py"
_SPEC = importlib.util.spec_from_file_location("voice_lint", SCRIPT)
voice_lint = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(voice_lint)

HIS_CASING = "the form is live.\n\nthen i sent it. it runs on railway.\n"


def _tmp(text):
    path = Path(tempfile.mkdtemp()) / "linkedin-post.md"
    path.write_text(text, encoding="utf-8")
    return path


class CapitalsAreNotARule(unittest.TestCase):
    def test_lowercase_starts_and_a_bare_i_are_clean(self):
        self.assertEqual(voice_lint.lint_file(str(_tmp(HIS_CASING))), [])


class TheFixModeExitCodeIsUsable(unittest.TestCase):
    """Scar 2026-08-10: --fix did not exist, the call hit the usage branch and exited 1, and
    the caller discarded the result. Callers in other repos still run it, so it answers."""

    def _run(self, path):
        return subprocess.run([sys.executable, str(SCRIPT), "--fix", str(path)],
                              capture_output=True, text=True)

    def test_fix_exits_0_and_leaves_his_casing(self):
        path = _tmp(HIS_CASING)
        self.assertEqual(self._run(path).returncode, 0)
        self.assertEqual(path.read_text(encoding="utf-8"), HIS_CASING)

    def test_fix_exits_1_on_a_missing_file(self):
        self.assertEqual(self._run("/nonexistent/draft.md").returncode, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
