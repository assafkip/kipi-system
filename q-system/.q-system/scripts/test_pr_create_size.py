"""ASK-4617: the size door before `gh pr create`. Real git, the real hook as a process, a stub gh."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")

git = lambda root, *args: subprocess.check_output(["git", "-C", str(root), *args], env=ENV)

rows = lambda w: [json.loads(x) for x in w.ledger.read_text().splitlines()] if w.ledger.exists() else []

def check(world, command, code=0, row="", text="", on="main", at="repo", answer="[]"):
    git(world.repo, "checkout", "-q", on)
    [path.unlink(missing_ok=True) for path in (world.ledger, world.log)]
    command = command.replace("{repo}", str(world.repo)).replace("{tmp}", str(world.tmp))
    env = dict(ENV, HOME=str(world.home), PATH=f"{world.bin}:{ENV['PATH']}", GH_ANSWER=answer,
               GIT_DIR=str(world.tmp))   # as git sets it in a hook: the count must not follow it
    event = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(getattr(world, at))}
    p = subprocess.run(
        [sys.executable, "-I", str(world.scripts / "client-name-pretool.py")],
        input=json.dumps(event), capture_output=True, text=True, env=env, cwd=getattr(world, at), timeout=30)
    assert p.returncode == code, p.stderr
    assert [r["answer"] for r in rows(world)] == ([row] if row else [])
    said = p.stderr if code else json.loads(p.stdout or "{}").get(
        "hookSpecificOutput", {}).get("additionalContext", "")
    assert bool(said) == bool(row) and text in said, (p.stdout, p.stderr)

@pytest.fixture(scope="module")
def world(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("pr-size")
    repo, scripts, home, bin = (tmp / p for p in ("repo", "repo/scripts", "home", "bin"))
    log, ledger = tmp / "gh-log", home / ".config/kipi/pr-reviews/size-door.jsonl"
    for path in (repo, scripts, home, bin):
        path.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "remote", "add", "origin", "https://github.com/acme/widgets.git")
    for name in ("client-name-pretool.py", "change-size.py", "capability_manifest.py"):
        shutil.copy2(HERE / name, scripts / name)
    (repo / "instance-registry.json").write_text("{}")   # the skeleton counts synced files; seen from its top only
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    git(repo, "update-ref", "refs/remotes/origin/main", "main")
    (gh := bin / "gh").write_text(f"#!/bin/sh\necho called>>'{log}'\nprintf %s \"$GH_ANSWER\"\n[ -n \"$GH_ANSWER\" ]")
    gh.chmod(0o755)
    (tmp / "body.md").write_text("Size-exception: this generated migration cannot be split safely\n")

    def branch(name, base, n):
        git(repo, "checkout", "-q", "-B", name, base)
        (big := repo / "q-system/.q-system/big.py").parent.mkdir(parents=True, exist_ok=True)
        big.write_text((big.read_text() if base != "main" else "") + "x = 1\n" * n)
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", name)
        git(repo, "update-ref", f"refs/remotes/origin/{name}", name)

    for name, base, n in (("big", "main", 301), ("small", "main", 300), ("part1", "main", 200),
                          ("part2", "part1", 200), ("sana/ask-1", "main", 301)):
        branch(name, base, n)
    return SimpleNamespace(tmp=tmp, repo=repo, scripts=scripts, home=home, bin=bin, log=log, ledger=ledger)

@pytest.mark.parametrize("command", [
    "cd {repo} && gh pr create --head big --base main", "cd {repo} && gh pr create --draft --title x",
    "W={repo}\ncd \"$W\"\ngh pr create --fill",
    "cd {repo} && URL=\"$(gh pr create --title x)\"", "cd {repo}; gh pr new -t x",
    "cd {repo} && gh pr create --body \"$(cat <<'EOF'\nit's gh text\nEOF\n)\"",
    "cd {repo} && gh pr create --body \"$(cat <<'EOF'\nit's gh text\nEOF\n)\" --base main",
])
def test_every_command_form_is_refused_over_the_limit(world, command):
    check(world, command, code=2, row="too-big", on="big", at="tmp")

@pytest.mark.parametrize("text", [
    "301 changed lines, the limit is 300", "counted against origin/main", "Largest: q-system/.q-system/big.py (301)",
    "git checkout -b <part> origin/main", "Size-exception:",
])
def test_refusal_names_count_base_largest_and_how_to_cut(world, text):
    check(world, "gh pr create --head big --base main", code=2, row="too-big", text=text)

def test_small_change_passes_silently_without_calling_gh(world):
    check(world, "gh pr create --head small --base main")
    assert not world.log.exists()

def test_a_part_on_a_part_counts_from_its_own_base(world):
    check(world, "cd {repo} && gh pr create --head part2 --base part1", at="tmp")
    check(world, "cd {repo} && gh pr create --head part2", code=2, row="too-big", at="tmp")

def test_the_row_of_an_uncounted_pr_names_it(world):
    check(world, "gh pr create --head big --base main", row="unknown", answer="")
    assert (rows(world)[0]["repo"], rows(world)[0]["branch"]) == ("acme/widgets", "big")

def test_open_pr_branch_is_not_touched(world):
    check(world, "gh pr create --head big --base main", answer='[{"number": 7}]')

@pytest.mark.parametrize("command", [
    "git commit -m \"gh pr create (new) is refused\"",
    "cat > n.md <<'EOF'\ngh pr create --fill\nEOF",
])
def test_text_naming_the_command_opens_nothing(world, command):
    check(world, command, on="big")
    assert not world.log.exists()

@pytest.mark.parametrize("command,row,text,more", [
    ("gh pr create --head big --base main", "unknown", "gh pr", {"answer": ""}),
    ("cd \"$NOWHERE_SET\" && gh pr create", "unknown", "folder or branch", {"at": "tmp"}),
    ("cd {repo} && gh pr create --title it's", "unknown", "folder or branch", {"at": "tmp"}),
    ("gh pr create --head big --base main -R other/repo", "unknown", "not a checkout of other/repo", {}),
    ("gh pr create --base nowhere", "unknown", "rev-parse", {"on": "big"}),
    ("gh pr create --head sana/ask-1 --base main", "worker", "no step that cuts", {}),
    ("gh pr create --head big --base main --body-file {tmp}/body.md", "exception", "generated migration", {}),
])
def test_what_is_let_through_is_said_and_logged(world, command, row, text, more):
    check(world, command, row=row, text=text, **more)

def test_subfolder_run_is_still_refused(world):
    check(world, "gh pr create --head big --base main", code=2, row="too-big", at="scripts")

def test_missing_counter_is_said_and_logged(world):
    moved = (counter := world.scripts / "change-size.py").with_name("change-size.py.off")
    counter.rename(moved)
    try:
        check(world, "gh pr create --head big --base main", row="unknown", text="FileNotFoundError")
    finally:
        moved.rename(counter)
