"""ASK-4617: the size door before `gh pr create`. Real git and the real hook as a process."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k not in ("B", "NOWHERE_SET")}
ENV.update({f"GIT_{a}_{b}": "t" for a in ("AUTHOR", "COMMITTER") for b in ("NAME", "EMAIL")}, GIT_CONFIG_GLOBAL="/dev/null")

def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], env=ENV, check=True, capture_output=True)

def check(world, command, answer="", text="", at="repo"):
    """`answer`: "" passes without a word, too-big and unknown are refused, the rest is let through and said."""
    ledger = world / "home/.config/kipi/pr-reviews/size-door.jsonl"
    ledger.unlink(missing_ok=True)
    command = command.replace("{repo}", f"{world}/repo").replace("{other}", f"{world}/other").replace("{tmp}", str(world))
    event = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(world / at)}
    env = dict(ENV, HOME=str(world / "home"), GIT_DIR=str(world))   # git sets GIT_DIR in a hook: not to be followed
    p = subprocess.run([sys.executable, "-I", str(world / "other/hooks/client-name-pretool.py")], input=json.dumps(event),
                       capture_output=True, text=True, env=env, cwd=world / at, timeout=30)
    said = p.stderr or json.loads(p.stdout or "{}").get("systemMessage", "")
    rows = [json.loads(line)["answer"] for line in ledger.read_text().splitlines()] if ledger.exists() else []
    assert (p.returncode, rows) == (2 if answer in ("too-big", "unknown") else 0, [answer] if answer else []), said
    assert bool(said) == bool(answer) and text in said, said

@pytest.fixture(scope="module")
def world(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("pr-size")
    (tmp / "other/hooks").mkdir(parents=True)   # in a repo: the counter reads the start of the rule from its history
    for name in ("client-name-pretool.py", "change-size.py", "capability_manifest.py"):
        shutil.copy2(HERE / name, tmp / "other/hooks")
    (tmp / "body.md").write_text("Size-exception: this generated migration cannot be split safely\n")
    for root in (tmp / "repo", tmp / "other"):
        (root / "sub").mkdir(parents=True)
        git(root, "init", "-q", "-b", "main")
        git(root, "remote", "add", "origin", f"https://github.com/acme/{root.name}.git")
        git(root, "add", "-A")
        git(root, "commit", "-q", "--allow-empty", "-m", "base")
        git(root, "update-ref", "refs/remotes/origin/main", "main")
    for n in range(10):
        (tmp / f"many/{n}/.git").mkdir(parents=True)
    for name, base, n in (("small", "main", 300), ("part1", "main", 200), ("part2", "part1", 200),
                          ("sana/ask-1", "main", 301), ("big", "main", 301)):   # big stays checked out
        git(tmp / "repo", "checkout", "-q", "-B", name, base)
        (tmp / "repo" / f"{name[-5:]}.py").write_text("x = 1\n" * n)
        git(tmp / "repo", "add", "-A")
        git(tmp / "repo", "commit", "-qm", name)
        git(tmp / "repo", "update-ref", f"refs/remotes/origin/{name}", name)
    return tmp

@pytest.mark.parametrize("at,command", [
    ("repo", "(cd {other} && true); gh pr create --base main"), ("repo", "cd {other} | true; gh pr create"),
    ("repo/sub", "gh pr create --draft"), (".", "cd {repo} && URL=\"$(gh pr create --title x)\""),
    ("other", "pushd {repo} && gh pr new"), ("other", "git -C {repo} status; gh pr create --head big"),
    ("other", "env -C {repo} gh pr create"), ("other", "bash -lc 'cd {repo} && gh pr create'"),
    ("other", "eval \"cd {repo}; gh pr create\""), ("other", "cd {other}; cd ../repo && gh pr create"),
    ("other", "cd {other} && (cd {repo}; gh pr create)"), ("other", "cd {tmp}/rep* && gh pr create"),
    ("other", "gh pr create; cd {repo} && gh pr create"), ("other", "W={tmp}\ncd \"$W/repo\"\ngh pr create --fill"),
    ("other", "cd {repo} && gh pr create --body \"$(cat <<'EOF'\nit's text\nEOF\n)\" --base main"),
])
def test_a_big_branch_in_any_folder_the_command_names_is_refused(world, at, command):
    check(world, command, "too-big", "counted against origin/main. Largest: big.py (301)", at=at)

@pytest.mark.parametrize("command", [
    "cd \"$NOWHERE_SET\" && gh pr create", "cd $(cat x) && gh pr create", "cd - && gh pr create", "cd /; gh pr create",
    "gh pr create --head \"$B\"", "gh pr create --title it's", "gh pr create -R else/where", "gh pr create -B nowhere",
    "ls {tmp}/many/*; gh pr create"])
def test_what_cannot_be_counted_is_refused_with_the_way_to_write_it(world, command):
    check(world, command, "unknown", "cd <folder> && gh pr create --base <base>")

@pytest.mark.parametrize("command", [
    "cd {other} && gh pr create", "cd {repo} && gh pr create --head part2 --base part1", "grep -c \"gh pr create\" f",
    "URL=$(gh pr create --head small --base main); echo \"$URL\"", "git commit -m \"gh pr create (new) is refused\"",
    "git commit -m \"$(cat <<'EOF'\nx\nEOF\n)\" && gh pr create -H small", "cat > n <<'EOF'\ngh pr create --fill\nEOF"])
def test_a_small_pr_and_text_that_names_the_command_pass_without_a_word(world, command):
    check(world, command)

def test_the_two_exceptions_are_let_through_said_and_logged(world):
    check(world, "gh pr create --head sana/ask-1", "worker", "no step that cuts")
    check(world, "gh pr create --body-file {tmp}/body.md", "exception", "generated migration")

def test_a_missing_counter_is_refused(world):
    counter = world / "other/hooks/change-size.py"
    counter.rename(world / "off")
    try:
        check(world, "gh pr create", "unknown", "FileNotFoundError")
    finally:
        (world / "off").rename(counter)
