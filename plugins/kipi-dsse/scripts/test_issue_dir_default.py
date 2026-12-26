"""Self-contained regression test for the issues_dir default.

With NO `.prd-os/config.json`, issue_runner must resolve issues_dir to
`.prd-os/issues` — the same default config.py (and prd-os/prd_split) use.
Previously DEFAULT_ISSUES_DIR was `issues`, so a no-config repo wrote specs to
`.prd-os/issues` (via config/prd_split) while this runner looked under
`./issues`, and `load` failed.

Run: python3 test_issue_dir_default.py   (also discoverable by pytest)
"""

import contextlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

RUNNER = Path(__file__).resolve().parent / "issue_runner.py"
FINDINGS_WRITER = Path(__file__).resolve().parent / "issue_findings.py"

_MARKER = (
    "<!-- generated-by: prd_split.py prd=prd-fixture finding=finding-fixture "
    "at=2026-04-20T00:00:00Z -->"
)

_SPEC = f"""\
---
id: align-check
title: align-check fixture
status: open
priority: p0
allowed_files:
  - src/x.py
disallowed_files: []
required_checks: []
required_reviews: []
---
{_MARKER}

Fixture spec.
"""


@contextlib.contextmanager
def _repo_with_spec():
    with tempfile.TemporaryDirectory() as d:
        repo = Path(d)
        (repo / ".git").mkdir()
        # No config.json. Spec lives at the canonical default location.
        issues = repo / ".prd-os" / "issues"
        issues.mkdir(parents=True)
        (issues / "align-check.md").write_text(_SPEC)

        env = os.environ.copy()
        env["CLAUDE_PROJECT_DIR"] = str(repo)
        yield repo, env


def test_default_issues_dir_is_prd_os_issues():
    with _repo_with_spec() as (repo, env):
        r = subprocess.run(
            [sys.executable, str(RUNNER), "load", "align-check"],
            cwd=str(repo), capture_output=True, text=True, env=env,
        )
        assert r.returncode == 0, r.stderr
        assert json.loads(r.stdout)["loaded"] == "align-check"


def test_the_ledger_and_the_runner_share_the_default_folder():
    with _repo_with_spec() as (repo, env):
        r = subprocess.run(
            [sys.executable, str(RUNNER), "load", "align-check"],
            cwd=str(repo), capture_output=True, text=True, env=env,
        )
        assert r.returncode == 0, r.stderr
        added = subprocess.run(
            [sys.executable, str(FINDINGS_WRITER), "add", "align-check",
             "--source", "codex-review"],
            cwd=str(repo),
            input=json.dumps([{"severity": "major", "body": "bad", "affected_path": "src/x.py"}]),
            capture_output=True, text=True, env=env,
        )
        assert added.returncode == 0, added.stderr
        triaged = subprocess.run(
            [sys.executable, str(RUNNER), "triage"],
            cwd=str(repo), capture_output=True, text=True, env=env,
        )
        assert triaged.returncode != 0
        assert "still pending" in triaged.stderr


if __name__ == "__main__":
    test_default_issues_dir_is_prd_os_issues()
    test_the_ledger_and_the_runner_share_the_default_folder()
    print("ok")
