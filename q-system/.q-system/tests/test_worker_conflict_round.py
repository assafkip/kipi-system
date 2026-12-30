"""An approved PR that conflicts with main: solved it merges, unsolved nothing reaches the PR (ASK-3829, PR #1931)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))
import road_world  # noqa: E402
sys.path.insert(0, str(road_world.SCRIPTS))
import cap_states  # noqa: E402

LEDGER, MARKS = "linear-worker-attempts.json", ("<<<<<<<", "=======", ">>>>>>>")
# Every process from the builder up to the claim's holder: the holder alone leaves its loop, which ends the round.
KILL = """p=$(grep -o '"holder_pid": [0-9]*' .linear-claims.json | grep -o '[0-9]*$'); q=$$; all=$$
while [ "$q" -gt 1 ] && [ "$q" != "$p" ]; do q=$(ps -o ppid= -p "$q" | tr -d ' '); all="$q $all"; done
[ "$q" != "$p" ] || kill -9 $all"""
# Each way a round ends without an answer: who builds, and what it does in the tree. They follow each other in ONE
# kept tree, so a half file of one round is what the next builder would meet if a round did not start fresh.
UNSOLVED = [
    ("exit 1, half a file without marks", "kimi", "echo half > tool.txt; exit 1"),
    ("exit 0, nothing touched after the half file", "kimi", "true"),
    ("cut by the clock", "clock", "echo half > tool.txt; sleep 90"),
    ("exit 0, nothing touched after the cut", "kimi", "true"),
    ("commits half a file itself, exit 1", "claude", "echo half > tool.txt; git add -A; git commit -qm mine; exit 1"),
    ("commits the marks itself, exit 0", "claude", "rm .sana-conflict-open; git add -A; git commit -qm mine"),
    ("gives the merge up, exit 0", "claude", "git merge --abort"),
    ("the second runner dies", "second", "echo quarter > tool.txt; exit 1"),
    ("the second runner leaves the first one's half file alone", "second", "true"),
    ("the worker is killed after the builder's own commit", "claude", "echo half > tool.txt; git add -A; git commit -qm mine; " + KILL),
    ("exit 0, nothing touched after the kill", "kimi", "true"),
]


@pytest.fixture
def world(tmp_path):
    with road_world.world(tmp_path) as one:
        yield one


def attribute(world, text):
    (world.repo / ".gitattributes").write_text(f"tool.txt {text}\n")
    for args in (["add", "-A"], ["commit", "-qm", "an attribute"], ["push", "-q", "origin", "main"]):
        world.git(*args)


def move_main(world, text: "str | None" = "main\n", red=False):
    """Main changes the approved file (None deletes it) and owns a file with mark-like lines; the PR is not armed."""
    clone = world.top / "main-change"
    if not clone.exists():
        world.git("clone", "-q", "-b", "main", world.top / "origin.git", clone)
    (clone / "tool.txt").unlink() if text is None else (clone / "tool.txt").write_text(text)
    (clone / "marks.txt").write_text("<<<<<<< already on main\n")
    for args in (["add", "-A"], ["commit", "-qm", "move main"], ["push", "-q", "origin", "main"]):
        world.git("-C", clone, "-c", "user.name=t", "-c", "user.email=t@t", *args)
    pr, head = json.loads((world.top / "gh.json").read_text()), world.head
    (world.top / "gh.json").write_text(json.dumps({**pr, "armed": False, **({"checks": {"validate": "fail"}, "red_head": head} if red else {})}))
    return head


def build(world, seat, script):
    """One worker run whose builder is `seat` and does `script` in the tree; before a second runner the first leaves half a file."""
    runner = world.top / ("bin/claude" if seat == "claude" else "bin/seat")
    runner.write_text("#!/usr/bin/env bash\n" + script + "\n")
    runner.chmod(0o755)
    kept = dict(world.env)
    world.env.update({"claude": {"KIPI_ROUTE_SEAT": "claude"}, "clock": {"KIPI_WORKER_TIMEOUT": "20"},
                      "second": {"KIPI_CODEX_RUNNER": str(runner)},
                      "second, cut": {"KIPI_CODEX_RUNNER": str(runner), "KIPI_WORKER_TIMEOUT": "12"}}.get(seat, {}))
    world.work(no_edit="", answers='cd "$TREE"\n' + ("echo half > tool.txt; echo no tool > .sana-blocked-capability" if seat.startswith("second") else script))
    world.env = kept


def assert_merged(world, old):
    world.git("fetch", "-q", "origin")
    assert world.head != old and world.armed, world.said
    for base in ("origin/main", old):   # no rebase and no forced push
        world.git("merge-base", "--is-ancestor", base, world.head)
    assert not any(mark in world.git("show", f"{world.head}:tool.txt") for mark in MARKS)
    names = world.git("ls-tree", "-r", "--name-only", world.head).splitlines()
    assert ".sana-conflict-open" not in names
    assert all("\nstatus: closed" in world.git("show", f"{world.head}:{n}") for n in names if n.startswith(".prd-os/issues/")), world.said


def assert_put_back(world, old):
    tree = world.state / "worktrees/ask-811"
    assert (world.git("-C", tree, "rev-parse", "HEAD"), world.git("-C", tree, "status", "--porcelain")) == (old, ""), world.said
    assert subprocess.run(["git", "-C", str(tree), "rev-parse", "-q", "--verify", "MERGE_HEAD"], capture_output=True).returncode
    assert "NOT converged" in world.said and " converged:" not in world.said.replace("NOT converged:", ""), world.said


def test_no_unsolved_end_reaches_the_pr_and_the_next_round_starts_fresh(world):
    world.work()
    old = move_main(world)
    (world.repo / ".git/info/exclude").write_text("tool.txt\n")   # tracked, but under an ignore rule: its marks were not seen
    for name, seat, script in UNSOLVED:
        (world.state / LEDGER).unlink(missing_ok=True)   # each end is a first round
        build(world, seat, script)
        assert (world.head, world.count("reads")) == (old, 1), name + "\n" + world.said
        if "killed" not in name:
            assert_put_back(world, old)
    refs = world.git("for-each-ref", "--format=%(refname)", "refs/kipi/refused/ASK-811").splitlines()
    assert "half" in {world.git("show", f"{ref}:tool.txt") for ref in refs}   # nobody's work is thrown away
    build(world, "second", "echo solved built > tool.txt")
    assert_merged(world, old)


def test_a_solved_conflict_merges_after_a_refused_push_and_when_main_moves_again(world):
    world.work()
    old = move_main(world, red=True)   # the conflict goes before the red check: GitHub runs no checks on a PR that conflicts
    look = 'cp "$TREE/tool.txt" "$ONE_PR/seen"'
    assert (world.work(edit="one\n", answers=look, no_push=""), world.head, world.count("reads")) == (0, old, 1), world.said
    assert "NOT converged" in world.said and "is approved, but" not in world.said and all(mark in (world.top / "seen").read_text() for mark in MARKS), world.said
    assert not any(word in (world.top / "prompt-2").read_text() for word in ("git rebase", "force-with-lease"))
    assert (world.work(no_push=None), world.count("builds")) == (0, 2), world.said   # solved once, no second build
    assert_merged(world, old)
    (world.state / LEDGER).unlink()   # both rounds are spent, and the cap has its own test
    old = move_main(world, "main again\n")
    assert world.work(edit="two\n") == 0, world.said
    assert_merged(world, old)


@pytest.mark.parametrize("kind", ["deleted", "binary"])
def test_a_file_git_cannot_mark_needs_a_decision(world, kind):
    if kind == "binary":
        attribute(world, "binary")
    world.work()
    old = move_main(world, None if kind == "deleted" else "main\n")
    build(world, "kimi", "true")
    assert world.head == old, world.said
    assert_put_back(world, old)
    build(world, "kimi", "grep -qx tool.txt .sana-conflict-open; echo built on purpose > tool.txt; rm .sana-conflict-open")
    assert_merged(world, old)


def test_the_cap_counts_ended_rounds_only_so_the_ladder_can_take_it(world):
    world.work()
    old = move_main(world)
    build(world, "kimi", "exit 1")
    assert "conflict_rounds" not in (world.state / LEDGER).read_text(), world.said
    for seat, script in (("kimi", "true"), ("second, cut", "echo quarter > tool.txt; sleep 60")):
        build(world, seat, script)
        assert cap_states.run_ended("o/kipi-system", 7, old, None, next(world.top.rglob("runs.jsonl")))   # else the ladder waits for ever
    build(world, "kimi", "true")
    assert "cap-ladder.py takes this cap" in world.said and world.head == old, world.said
    assert json.loads((world.state / LEDGER).read_text())["ASK-811"]["conflict_paged"] is True


def test_main_that_goes_in_clean_needs_no_build_but_an_order(world):
    """GitHub does not read merge=union, so it says DIRTY where the worker's merge has no conflict."""
    attribute(world, "merge=union")
    world.work()
    old = move_main(world)
    assert (world.work(), world.count("builds")) == (0, 1), world.said
    assert_merged(world, old)
