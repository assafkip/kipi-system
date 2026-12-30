#!/usr/bin/env python3
"""code_list.py: every function of a repository that says what it does (ASK-3829). No model here."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

S = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(S))
FAILS = []
LAMPS = '''"""Looks after the lamps."""


# why this shape
@staticmethod
def relight(lamp):
    """Lights a lamp that went out."""
    return lamp.on()


def silent(): return 1
'''
DOORS = """#!/bin/bash
set -u

# Opens the doors.

# Opens one door
# and waits.
open_door() {
  echo open; }
quiet() { echo; }
close_door() { # shuts it again
  echo shut; }
"""
FILES = {"lamps.py": LAMPS, "doors.sh": DOORS, "broken.py": "def (", "tests/lamps.py": LAMPS, "test_lamps.py": LAMPS,
         "output/old.py": LAMPS, "notes.md": "no code", "tests_on_lamps.py": '"""Looks at lamps."""'}
GIT = """#!/bin/bash
echo "$*" >> "$FAKE/gits"
[ -f "$FAKE/slow" ] && sleep 30
export PATH="{path}"  # the fleet's git shim looks for git on PATH again and was counted twice
exec {git} "$@"
"""


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {name}")
    if not ok:
        FAILS.append(name)
        print(f"       {str(detail)[:600]}")


def make_repo(folder):
    for name, text in FILES.items():
        (folder / "repo" / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / "repo" / name).write_text(text)
    git = ["git", "-C", str(folder / "repo"), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    for step in (["init", "-q", "-b", "main"], ["add", "."], ["commit", "-q", "-m", "x"]):
        subprocess.run(git + step, check=True)
    (folder / "repo" / "lamps.py").write_text("# changed, not committed\n")


def main():
    import code_list
    with tempfile.TemporaryDirectory() as td:
        folder = Path(td)
        make_repo(folder)
        (folder / "bin").mkdir()
        (folder / "bin/git").write_text(GIT.format(git=shutil.which("git"), path=os.environ["PATH"]))
        (folder / "bin/git").chmod(0o755)
        env = dict(os.environ, FAKE=td, PATH=f"{folder / 'bin'}:{os.environ['PATH']}")
        command = [sys.executable, str(S / "code_list.py"), "--repo", str(folder / "repo"), "--ref", "main"]
        out = subprocess.run(command, capture_output=True, text=True, env=env, timeout=60).stdout
        want = ("doors.sh: Opens the doors.\n  open_door: Opens one door and waits.\n  close_door: shuts it again\n"
                "lamps.py: Looks after the lamps.\n  relight: Lights a lamp that went out.\ntests_on_lamps.py: Looks at lamps.\n")
        check("the list has the functions that say what they do, from git, without tests and output", out == want, out)
        check("one git process reads all files", (folder / "gits").read_text().count("cat-file") == 1)
        (folder / "slow").write_text("")
        slow = subprocess.run(command + ["--seconds", "1"], capture_output=True, text=True, env=env, timeout=20)
        check("a slow git ends at the limit", slow.returncode == 75 and "1 seconds" in slow.stderr, slow)

    shown = code_list.snippet("lamps.py", "relight", LAMPS).splitlines()
    check("a function is shown with its comment, decorator and line numbers",
          (shown[0], shown[-1]) == ("4: # why this shape", "8:     return lamp.on()"), shown)
    shown = code_list.snippet("doors.sh", "open_door", DOORS).splitlines()
    check("a shell function too", (shown[0], shown[2]) == ("6: # Opens one door", "8: open_door() {"), shown)
    twice = "class A:\n    def go(self): pass\nclass B:\n    def go(self):\n        'Goes.'\n"
    check("of two with one name, the one that is on the list is shown", "Goes." in code_list.snippet("t.py", "go", twice))
    check("without a function the script itself is shown", code_list.snippet("lamps.py", "", LAMPS).startswith('1: """'))
    import bedrock_review
    asked = []
    bedrock_review.converse = lambda model, prompt, *more: asked.append(prompt) or "an answer"
    with tempfile.NamedTemporaryFile("w") as question:
        question.write("Which code lights a lamp?")
        question.flush()
        rc = bedrock_review.main(["ask", "--model", "m", "--prompt-file", question.name])
        door = ["bash", str(S / "fleet-run.sh"), "ask", "--model", "bedrock:m", "--prompt-file", question.name, "--root", "."]
        refused = subprocess.run(door, capture_output=True, text=True, timeout=60)
    check("a question reaches the model as it is written", (rc, asked) == (0, ["Which code lights a lamp?"]), asked)
    check("the door takes no tree with a question", refused.returncode == 2 and "question only" in refused.stderr, refused)
    print(f"{'FAILED' if FAILS else 'PASS'}: {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
