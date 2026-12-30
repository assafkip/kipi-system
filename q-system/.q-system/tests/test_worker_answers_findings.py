"""A refused review is answered by the builder, in the branch, before the next review (sp-4febc39a, ASK-3829)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))
import road_world  # noqa: E402
from test_worker_conflict_round import move_main  # noqa: E402

RECORD = ".prd-os/reviews/ASK-811-answers.json"
# The builder: the command and the finding ids come out of its prompt.
ANSWER = """tool="$(grep -o "python3 '[^']*issue_findings.py'" "$PROMPT" | head -1 | cut -d"'" -f2)" || exit 0
answer() { grep -q "^- $1 " "$PROMPT" || return 0; CLAUDE_PROJECT_DIR="$TREE" python3 "$tool" set-disposition ASK-811 "$1" rejected --rationale "checked in build $BUILD: $1"; }
repaired() { grep -q "^- $1 " "$PROMPT" || return 0; CLAUDE_PROJECT_DIR="$TREE" python3 "$tool" set-disposition ASK-811 "$1" accepted --search '^built' \\
  --rationale "repaired, said in build $BUILD" --place "tool.txt:1=fixed: this is the line that says it" || true; }
"""


@pytest.fixture
def world(tmp_path):
    with road_world.world(tmp_path) as one:
        for n, rows in {1: "major|the tool breaks on empty input|tool.txt:1\nminor|the tool says too little|tool.txt:1\n",
                        2: "major|the tool forgets its second line|tool.txt:1\n"}.items():
            (one.top / f"refuse-{n}").write_text(rows)
        (one.top / "answers").write_text(ANSWER + "answer finding-1; answer finding-2; answer finding-3")
        yield one


def answers(world):
    rows = json.loads(world.git("show", f"{world.head}:{RECORD}"))["answers"]
    said = lambda row: row.get("rationale") or next(a["answer"] for a in row["places"]["answers"] if not a["sha"])
    return sorted((row["severity"], row["disposition"], said(row)) for row in rows)


ROUND_1 = [("major", "rejected", "checked in build 2: finding-1"), ("minor", "rejected", "checked in build 2: finding-2")]


def test_refused_once_and_repaired_closes(world):
    (world.top / "refuse-2").unlink()
    assert (world.work(), world.armed, world.closed) == (0, False, False), world.said
    refused = world.head
    # The builder may not commit, and `accepted` needs the repair committed: it is taken in the run after the worker's commit.
    done = world.work(edit="two", answers=ANSWER + "repaired finding-1; answer finding-2")
    assert (done, world.closed, world.count("builds"), world.count("reads")) == (0, True, 3, 2), world.said
    assert answers(world) == [("major", "accepted", "fixed: repaired, said in build 3"), ROUND_1[1]]
    world.git("cat-file", "-e", f"{json.loads((world.state / 'pr-reviews/o_kipi-system__pr-7.verdict.json').read_text())['head_sha']}:{RECORD}")
    assert "breaks on empty input" in (world.top / "prompt-2").read_text() and refused != world.head
    # A tree kept from before takes over what the close read since then, in its own checkout.
    kept, tree = world.state / "road/o-kipi-system/ASK-811/findings.jsonl", world.top / "old-tree"
    world.git("clone", "-q", "-b", road_world.BRANCH, world.top / "origin.git", tree)
    kept.write_text(kept.read_text() + json.dumps({**json.loads(kept.read_text().splitlines()[0]), "id": "finding-9", "disposition": "pending"}) + "\n")
    ask = subprocess.run([sys.executable, str(road_world.ROAD), "findings", "ASK-811", "--repo-root", str(tree), "--state-dir", str(kept.parent)], capture_output=True, text=True)
    assert ask.returncode == 3 and "finding-9" in ask.stdout, ask.stdout + ask.stderr


@pytest.mark.parametrize("second_try", [True, False])
def test_a_finding_left_out_gets_one_more_try_and_then_holds_the_pr(world, second_try):
    (world.top / "refuse-2").unlink()
    world.work()
    late = 'answer finding-1; [ "$BUILD" != 4 ] || answer finding-2' if second_try else "answer finding-1"
    charged = world.work(edit="two", answers=ANSWER + late)
    assert world.count("builds") == 4, "the build, its answers, one more try, and no other"
    again = (world.top / "prompt-4").read_text().rsplit("## ANSWER EACH FINDING", 1)[1]
    assert "- finding-2 (" in again and "- finding-1 (" not in again
    assert (charged, world.closed, world.count("reads")) == ((0, True, 2) if second_try else (1, False, 1)), world.said
    if second_try:
        return
    assert "is held, no review started: finding-2 (minor, tool.txt): no answer yet" in world.said
    # The next run has a head nobody read, and still knows what is open.
    assert (world.work(answers=ANSWER + "answer finding-2"), world.closed, world.count("reads")) == (1, True, 2), world.said


def test_a_builder_that_says_it_cannot_answer_is_not_asked_a_third_time(world):
    """PR 1915, 2026-12-30: Kimi's box refused the answer script, Kimi wrote that down, and the same run was started once more."""
    (world.top / "refuse-2").unlink()
    world.work()
    world.work(edit="two", answers='[ "$BUILD" != 3 ] || echo "my box refused the script" > "$TREE/.sana-blocked-capability"')
    assert world.count("builds") == 3, world.said
    assert "BLOCKED on a missing capability" in world.said, world.said


@pytest.mark.parametrize("tree", ["the same tree", "a second tree"])
def test_two_refused_rounds_keep_every_answer(world, tree):
    world.work()
    world.work(edit="two")
    assert (world.closed, answers(world)) == (False, ROUND_1), world.said
    if tree == "a second tree":
        made = [line[9:] for line in world.git("worktree", "list", "--porcelain").splitlines() if line.startswith("worktree ")][1]
        world.git("worktree", "remove", "--force", made)
        (world.state / "road/o-kipi-system/ASK-811/findings.jsonl").unlink()   # as from another machine
    assert (world.work(edit="three"), world.closed, world.count("builds")) == (0, True, 3), world.said
    assert answers(world) == sorted([*ROUND_1, ("major", "rejected", "checked in build 3: finding-3")])


def test_a_pr_repaired_before_this_change_is_answered_after_its_approval(world):
    """The old road: refused, repaired, approved, and no answer. The close names the finding, the next run answers it."""
    (world.top / "refuse-2").unlink()
    world.work()
    (world.top / "old-repair").mkdir()
    world.git("clone", "-q", "-b", road_world.BRANCH, world.top / "origin.git", world.top / "old-repair")
    old = ["-C", world.top / "old-repair"]
    (world.top / "old-repair/tool.txt").write_text("built\nrepaired\n")
    world.git(*old, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "repaired (ASK-811)")
    world.git(*old, "push", "-q", "origin", road_world.BRANCH)
    subprocess.run(["bash", str(world.top / "bin/reviewer"), "7"], env={**world.env, "SCRIPTS": str(road_world.SCRIPTS)}, check=True)
    assert (world.work(), world.closed, world.count("builds")) == (0, True, 2), world.said   # the close refuses, one build answers
    assert answers(world) == ROUND_1


def test_a_conflict_after_the_close_is_solved_answered_and_read_once(world):
    """The round asked for no answer, the close refused the old one, and the push of a new one was refused for ever."""
    (world.top / "refuse-2").unlink()
    world.work()
    world.work(edit="two", answers=ANSWER + "repaired finding-1; answer finding-2")
    assert (world.closed, world.count("builds"), world.count("reads")) == (True, 3, 2), world.said
    old = move_main(world)
    world.work(edit="three", answers=ANSWER.replace("ASK-811 ", "ASK-811-again-2 ") + "repaired finding-1")
    assert (world.head != old, world.armed, world.count("builds"), world.count("reads")) == (True, True, 5, 3), world.said


def test_a_review_that_cannot_be_read_costs_nothing(world):
    world.work()
    (world.top / "comment-1").write_text("## Verdict: REQUEST CHANGES\nFindings: 2 (blocker 0, major 1, minor 1, nit 0).\n")
    for kept in (world.state / "pr-reviews").glob("*.md"):
        kept.unlink()
    assert (world.work(), world.count("builds")) == (0, 1), world.said
    assert "could not be read into the order, no build and no attempt" in world.said
