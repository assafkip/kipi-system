"""The conflict rounds that end without an answer, so that two machines share test_worker_conflict_round.py (ASK-8014)."""
import test_worker_conflict_round as first
from test_worker_conflict_round import LEDGER, assert_merged, assert_put_back, build, move_main

# The size check picks a test by its text. This half runs on every change like the other one, which reads git ls-tree.
world = first.world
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
