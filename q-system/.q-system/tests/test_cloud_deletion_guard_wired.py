"""A cloud session starts the deletion guard from the repo's own settings (ASK-8083).

The wired command runs as Claude Code runs it, with a made-up call on stdin. The deletion in that
call is only text here: nothing executes it.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
GUARD = "q-system/.q-system/hooks/destructive-op-deny.sh"
DELETE = "rm -rf /made-up/folder"


@pytest.fixture(params=[".claude/settings.json", "settings-template.json"])
def wired(request):
    if request.param == "settings-template.json" and not (REPO / request.param).is_file():
        pytest.skip("an instance has no template")
    groups = json.loads((REPO / request.param).read_text())["hooks"]["PreToolUse"]
    found = [(g["matcher"], h["command"]) for g in groups for h in g["hooks"] if GUARD in h["command"]]
    assert len(found) == 1 and found[0][0] == "*", found
    return found[0][1]


@pytest.fixture
def project(tmp_path):
    guard = tmp_path / "project" / GUARD
    guard.parent.mkdir(parents=True)
    shutil.copy(REPO / GUARD, guard)
    (tmp_path / "home").mkdir()
    return tmp_path / "project"


def call(command, project, cloud="true", shell=DELETE, path=None):
    env = {"PATH": path or os.environ["PATH"], "HOME": str(project.parent / "home"),
           "CLAUDE_PROJECT_DIR": str(project)}
    if cloud is not None:
        env["CLAUDE_CODE_REMOTE"] = cloud
    payload = {"tool_name": "Bash", "tool_input": {"command": shell}, "cwd": str(project)}
    return subprocess.run(["/bin/sh", "-c", command], input=json.dumps(payload), env=env, cwd=project,
                          capture_output=True, text=True, timeout=30, check=False)


def test_a_deletion_is_refused_in_a_cloud_session(wired, project):
    r = call(wired, project)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_a_harmless_command_passes_in_a_cloud_session(wired, project):
    r = call(wired, project, shell="ls")
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")


@pytest.mark.parametrize("cloud", [None, "", "false"])
def test_nothing_runs_outside_a_cloud_session(wired, project, cloud):
    r = call(wired, project, cloud=cloud)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    assert not list((project.parent / "home").rglob("*.log")), "the guard itself ran"


def test_a_missing_guard_refuses(wired, project):
    (project / GUARD).unlink()
    r = call(wired, project, shell="ls")
    assert r.returncode == 2 and "missing or not executable" in r.stderr


def test_a_guard_that_is_not_executable_refuses(wired, project):
    (project / GUARD).chmod(0o644)
    r = call(wired, project, shell="ls")
    assert r.returncode == 2 and "missing or not executable" in r.stderr


def test_a_guard_without_jq_refuses(wired, project, tmp_path):
    (tmp_path / "empty").mkdir()
    r = call(wired, project, shell="ls", path=str(tmp_path / "empty"))
    assert r.returncode == 2 and "jq is not installed" in r.stderr


def test_a_guard_that_crashes_refuses(wired, project):
    (project / GUARD).write_text("#!/bin/sh\nexit 1\n")
    r = call(wired, project, shell="ls")
    assert r.returncode == 2 and "ended with an error" in r.stderr
