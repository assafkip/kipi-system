"""ASK-6034: the apply log says who ran it. The live agent file got a line and the log had no caller."""
import os
import subprocess
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1] / "scripts" / "apply_claude_changes.py"


def test_the_log_of_an_apply_names_the_programs_above_it_and_the_folder(tmp_path):
    root, here = tmp_path / "root", tmp_path / "worktree-of-the-caller"
    root.mkdir()
    here.mkdir()
    missing = "no-such-proposal-sk-secret.json"
    subprocess.run([sys.executable, str(ENGINE), missing, "--root", str(root)], cwd=here, capture_output=True, timeout=60)
    log = (root / "q-system/output/claude-changes/apply.log").read_text()
    line, = [x for x in log.splitlines() if x.startswith("  caller: ")]
    assert f"({os.getpid()})" in line, "the program that started it is not named"
    assert line.endswith("worktree-of-the-caller")
    assert "secret" not in line, "an argument went into the log"
