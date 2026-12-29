"""ASK-7654: free disk is checked before a test run and before a commit.

Lesson: check-free-disk-space-before-each-test-run-and-commit

Under the floor a test run is refused and a commit is warned about, never refused: a
commit is how an agent makes its tree clean, and only a clean tree can be freed.
The floor comes from a temp config, so no case depends on this machine's free space.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
LESSON = REPO / "q-system" / "lessons" / "check-free-disk-space-before-each-test-run-and-commit.md"
GUARD = REPO / "q-system" / ".q-system" / "scripts" / "worktree-disk-floor.py"
UNDER = 10 ** 9     # a floor no disk meets: every reading is under it
OFF = 0


def answer(tmp_path, command, floor=UNDER):
    cfg = tmp_path / "worktree-reaper.json"
    cfg.write_text(json.dumps({"refuse_worktree_below_gb": floor}), encoding="utf-8")
    return run_hook(cfg, command)


def run_hook(cfg, command):
    """("deny" | "warn" | "silent", text) from the real hook on one Bash command."""
    proc = subprocess.run(
        [sys.executable, str(GUARD)],
        input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
        capture_output=True, text=True, timeout=30,
        env={**os.environ, "KIPI_WORKTREE_REAPER_CONFIG": str(cfg)},
    )
    assert proc.returncode == 0, proc.stderr
    if not proc.stdout.strip():
        return "silent", ""
    out = json.loads(proc.stdout)["hookSpecificOutput"]
    if out.get("permissionDecision") == "deny":
        return "deny", out["permissionDecisionReason"]
    return "warn", out["additionalContext"]


@pytest.mark.parametrize("command", [
    "python3 -m pytest q-system/tests/test_example.py -q",
    "FOO=1 pytest -q tests/test_example.py",
    "python3 q-system/tests/test_example.py",
    "bash q-system/.q-system/scripts/test/test-dispatch-disk-floor.sh",
    "bash -lc 'python3 -m pytest tests/test_example.py -q'",
    "cd /tmp/repo\npython3 -m pytest tests/test_example.py -q",
    "npm test",
    # The forms agents type, seen in the process list on 2026-12-23.
    "timeout 600 python3 -m pytest q-system/.q-system/tests/test_example.py -q",
    "cd /tmp/repo # the lane's tree\npython3 -m pytest -q 2>&1 | tail -5",
    "(cd /tmp/repo && pytest -q)",
    "git commit -m 'save' && pytest -q",
    # A prefix command's own options, and a shell with flags before -c.
    "env -u ANTHROPIC_API_KEY python3 -m pytest -q",
    "env -i PATH=/usr/bin pytest -q",
    "timeout -k 5 600 pytest -q",
    "time -p pytest -q",
    "sudo -u kipi pytest -q",
    "exec -a name pytest -q",
    "bash -l -c 'pytest -q'",
    "bash -o pipefail -c 'pytest -q'",
    "zsh --login -c 'pytest -q'",
    # An open quote: each command on the line still counts.
    "echo it's done; pytest -q",
])
def test_a_test_run_is_refused_under_the_floor(tmp_path, command):
    kind, text = answer(tmp_path, command)
    assert kind == "deny", command
    assert "free" in text and "worktree-reaper.py" in text


@pytest.mark.parametrize("command", [
    "git commit -m 'ASK-7654 save'",
    "git -C /tmp/repo -c user.name=t commit -m 'ASK-7654 save'",
    "git add -A && git commit -m 'ASK-7654 save'",
    # An odd quote and a separator in the text around it.
    "git commit -m 'ASK-7654 save' # (pytest did't pass yet)",
    "git add -A && git commit -m 'don't (worktree add is refused)'",
    # A message that TALKS about a test run is still only a commit.
    "git commit -F - <<'EOF'\nASK-7654 save\n\npytest q-system/tests is green\nEOF",
])
def test_a_commit_is_warned_about_and_never_refused(tmp_path, command):
    kind, text = answer(tmp_path, command)
    assert kind == "warn", command
    assert "GB free" in text


@pytest.mark.parametrize("command", [
    "git status",
    "git log --grep commit",
    "git worktree remove ../x",
    "echo pytest is a test runner",
    "python3 -c 'print(\"pytest\")'",
    "cat > notes.md <<EOF\npytest tests/\ngit commit\nEOF",
    "rg pytest q-system",
    "env -u pytest git status",
    "command -v pytest",                   # asks where it is, runs nothing
    "bash 'pytest notes.sh' -c now",       # -c after the script is the script's own flag
    "bash -l -c 'echo pytest'",
])
def test_an_unrelated_command_is_silent_under_the_floor(tmp_path, command):
    assert answer(tmp_path, command)[0] == "silent", command


@pytest.mark.parametrize("command", [
    "bash q-system/.q-system/verify.sh --full",
    "python3 q-system/.q-system/scripts/pr_verify.py --pr 1603",
])
def test_the_repos_own_test_runners_are_refused_too(tmp_path, command):
    assert answer(tmp_path, command)[0] == "deny", command


@pytest.mark.parametrize("command", [
    "git -C repo worktree add ../x -b y",
    "bash -c 'git worktree add ../x'",
    "for d in a b; do git worktree add ../$d; done",
    "bash <<EOF\ngit worktree add ../x\nEOF",
    "git commit -m x && git worktree add ../x",
    "git commit -m x && bash -c 'git worktree add ../x'",
    "git commit -m x && bash <<EOF\ngit worktree add ../x\nEOF",
])
def test_a_new_worktree_is_still_refused(tmp_path, command):
    assert answer(tmp_path, command)[0] == "deny", command


@pytest.mark.parametrize("command", [
    "git commit -m 'the worktree add path is refused under the floor'",
    "git add -A && git commit -F - <<'EOF'\nworktree add is refused\nEOF",
])
def test_a_commit_message_that_names_worktree_add_is_a_commit(tmp_path, command):
    assert answer(tmp_path, command)[0] == "warn", command


@pytest.mark.parametrize("command", ["pytest -q", "git commit -m x", "git worktree add ../x"])
def test_an_explicit_zero_floor_is_the_off_switch(tmp_path, command):
    assert answer(tmp_path, command, OFF)[0] == "silent", command


@pytest.mark.parametrize("command,kind", [
    ("pytest -q", "warn"), ("git commit -m x", "warn"), ("git worktree add ../x", "deny")])
def test_a_broken_measurement_stops_only_a_new_worktree(tmp_path, command, kind):
    cfg = tmp_path / "worktree-reaper.json"
    cfg.write_text("[]", encoding="utf-8")      # not a table: load_config raises on it
    got, text = run_hook(cfg, command)
    assert (got, "could not measure" in text) == (kind, True)


def test_the_lesson_names_this_check():
    here = Path(__file__).resolve().relative_to(REPO).as_posix()
    assert f"held_by: {here}" in LESSON.read_text(encoding="utf-8")
