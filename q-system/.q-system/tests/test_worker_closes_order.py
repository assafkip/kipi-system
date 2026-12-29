"""A seal that does not come through holds the arm, and the runs after it bring the PR home (ASK-3829)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))
import road_world  # noqa: E402
sys.path.insert(0, str(road_world.SCRIPTS)); import cap_states  # noqa: E402,E702

ANSWER = r"""tool="$(grep -o "python3 '[^']*issue_findings.py'" "$PROMPT" | head -1 | cut -d"'" -f2)"
order="$(sed -n 's/.*set-disposition \([^ ]*\) <finding id>.*/\1/p' "$PROMPT" | head -1)"
[ -n "$tool" ] && [ -n "$order" ] || exit 0
grep -q '^- finding-1 ' "$PROMPT" || exit 0
CLAUDE_PROJECT_DIR="$TREE" python3 "$tool" set-disposition "$order" finding-1 rejected --rationale "answered in build $BUILD"
"""


@pytest.fixture
def world(tmp_path):
    with road_world.world(tmp_path) as one:
        yield one


def refuse_live_head(world):
    """The second reader's refusal arrives after the worker closed and armed the head."""
    (world.top / "comment-90").write_text("## Verdict: REQUEST CHANGES\nFINDINGS:\nmajor|the second reader sees a fault|tool.txt:1\nEND FINDINGS\n")
    record = world.state / "pr-reviews/o_kipi-system__pr-7.verdict.json"
    record.write_text(json.dumps({**json.loads(record.read_text()), "verdict": "REQUEST CHANGES", "head_sha": world.head}))
    pr = json.loads((world.top / "gh.json").read_text())
    (world.top / "gh.json").write_text(json.dumps({**pr, "armed": False}))   # so `armed` below is the arm of the repair
    subprocess.run([str(world.top / "bin/gh"), "api", "-X", "POST", f"repos/o/kipi-system/statuses/{world.head}",
                    "-f", "state=failure", "-f", "context=kipi/reviewer-approved",
                    "-f", "description=risk hold: second seat said REQUEST CHANGES at this head; rework from its findings",
                    "-f", "target_url=https://github.com/o/kipi-system/pull/7#issuecomment-90"], env=world.env, check=True)


def branch_orders(world):
    world.git("fetch", "-q", "origin")
    return sorted(world.git("diff", "--name-only", "--diff-filter=A", f"origin/main...origin/{road_world.BRANCH}",
                            "--", ".prd-os/issues/*.md").splitlines())


def test_a_machine_fault_holds_the_arm_and_costs_nothing(world):
    assert [world.work(seal_says="75"), world.work(seal_says="75"), world.work(seal_says="2 2"), world.work(seal_says="75")] == [0] * 4, world.said
    assert (world.armed, world.closed, world.count("builds")) == (False, False, 1), world.said
    assert (world.work(), world.armed, world.closed, world.count("builds"), world.count("reads")) == (0, True, True, 1, 1), world.said


def test_a_push_that_fails_twice_is_tried_again(world):
    world.work(seal_says="75")
    assert [world.work(no_push=""), world.work()] == [0, 0], world.said
    assert (world.armed, world.closed, world.count("builds")) == (False, False, 1), world.said
    assert (world.work(no_push=None), world.armed, world.closed, world.count("builds")) == (0, True, True, 1), world.said


def test_an_approval_that_does_not_carry_is_carried_by_a_later_run(world):
    """The head moved and the approval did not follow, as after a run that died between the two."""
    world.work(seal_says="75")
    assert [world.work(no_status=""), world.work(), world.work()] == [0] * 3, world.said
    assert (world.armed, world.closed, world.count("builds")) == (False, True, 1), world.said
    assert (world.work(no_status=None), world.armed, world.count("builds"), world.count("reads")) == (0, True, 1, 1), world.said


def test_a_refused_seal_goes_to_a_build_and_is_charged_once(world):
    assert (world.work(seal_says="3"), world.armed) == (1, False), world.said
    # A second read refused this head as too big: the refused order must not take the approved PR to the cut.
    (world.state / "pr-reviews/o_kipi-system__pr-7.refused.json").write_text(json.dumps(
        {"slug": "o/kipi-system", "pr": 7, "head_sha": world.head, "reason": "refused: too big: 400 lines", "at": "2026-12-29T01:00:00Z"}))
    assert (world.work(seal_says="3 75", edit="two"), world.armed, world.count("builds")) == (1, False, 2), world.said
    assert "cutting too-big" not in world.said
    assert (world.work(), world.armed, world.closed, world.count("builds")) == (1, True, True, 2), world.said


def test_every_run_after_a_refusal_costs_one_attempt(world):
    assert [world.work(seal_says="3"), world.work(seal_says="3 3", no_edit=""), world.work(seal_says="3 3", crash="")] == [1, 2, 3], world.said
    assert not world.armed and not world.closed


def test_a_closed_order_longer_than_a_pipe_reads_as_closed(world, monkeypatch):
    monkeypatch.setattr(road_world, "TICKET", road_world.TICKET.replace("is built", "is built " + "and tested " * 12000))
    world.work()
    pr = json.loads((world.top / "gh.json").read_text())
    (world.top / "gh.json").write_text(json.dumps({**pr, "armed": False}))
    assert (world.closed, world.work(), world.armed, world.count("builds")) == (True, 0, True, 1), world.said


def test_a_repair_after_the_close_gets_its_next_order(world):
    world.work()   # the first order closes and the PR arms
    for n in (2, 3):
        refuse_live_head(world)
        assert world.work(edit=f"repair {n}", answers=ANSWER) == 0, world.said
        names = branch_orders(world)
        expected = sorted([road_world.ORDER, *[f".prd-os/issues/ASK-811-again-{i}.md" for i in range(2, n + 1)]])
        assert (world.armed, names) == (True, expected), world.said
        assert all("\nstatus: closed" in world.git("show", f"{world.head}:{name}") for name in names)


def test_an_order_somebody_else_opened_is_continued(world):
    world.work(seal_says="75")   # approved, and its order is still open
    assert (world.armed, branch_orders(world)) == (False, [road_world.ORDER]), world.said
    clone = world.top / "renamed"
    world.git("clone", "-q", "-b", road_world.BRANCH, world.top / "origin.git", clone)
    old, renamed = ["-C", clone], ".prd-os/issues/ASK-811-pr7.md"
    world.git(*old, "mv", road_world.ORDER, renamed)
    spec = clone / renamed
    spec.write_text(spec.read_text().replace("id: ASK-811\n", "id: ASK-811-pr7\n"))
    world.git(*old, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "rename the order")
    world.git(*old, "push", "-q", "origin", road_world.BRANCH)
    refuse_live_head(world)
    assert world.work(edit="repaired", answers=ANSWER) == 0, world.said
    assert (world.armed, branch_orders(world)) == (True, [renamed]), world.said
    assert "\nstatus: closed" in world.git("show", f"{world.head}:{renamed}")


def move_main(world, delete=False):
    """Conflict the approved tool change; main also owns a mark-like fixture."""
    record = world.state / "pr-reviews/o_kipi-system__pr-7.verdict.json"
    record.write_text(json.dumps({**json.loads(record.read_text()), "head_sha": world.head}))
    clone = world.top / "main-change"
    world.git("clone", "-q", "-b", "main", world.top / "origin.git", clone)
    (clone / "tool.txt").unlink() if delete else (clone / "tool.txt").write_text("main\n")
    (clone / "marks-fixture.txt").write_text("<<<<<<< already on main\n")
    world.git("-C", clone, "add", "-A")
    world.git("-C", clone, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "move main")
    world.git("-C", clone, "push", "-q", "origin", "main")
    world.git("fetch", "-q", "origin")
    return world.head


def disarm(world):
    pr = json.loads((world.top / "gh.json").read_text())
    (world.top / "gh.json").write_text(json.dumps({**pr, "armed": False}))


def merge_open(world):
    tree = world.state / "worktrees/ask-811"
    return subprocess.run(["git", "-C", str(tree), "rev-parse", "-q", "--verify", "MERGE_HEAD"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def assert_merged(world, old):
    world.git("fetch", "-q", "origin")
    world.git("merge-base", "--is-ancestor", "origin/main", world.head)
    world.git("merge-base", "--is-ancestor", old, world.head)
    assert world.head != old
    assert not any(mark in world.git("show", f"{world.head}:tool.txt") for mark in ("<<<<<<<", "=======", ">>>>>>>"))


def test_a_conflict_after_the_close_is_repaired_and_armed(world):
    world.work()
    old = move_main(world)
    disarm(world)
    answers = 'cp "$TREE/tool.txt" "$ONE_PR/conflict-seen"'
    assert (world.work(edit="resolved\n", answers=answers, no_push=""), world.head, world.count("reads")) == (0, old, 1) and "NOT converged" in world.said, world.said
    assert world.work(no_push=None) == 0, world.said
    assert not any(word in (world.top / "prompt-2").read_text() for word in ("git rebase", "force-with-lease"))
    assert all(mark in (world.top / "conflict-seen").read_text() for mark in ("<<<<<<<", "=======", ">>>>>>>"))
    assert_merged(world, old)
    assert (world.armed, world.closed, world.count("builds")) == (True, True, 2), world.said


def test_a_conflict_left_in_the_files_is_never_pushed(world):
    world.work()
    old = move_main(world)
    arms = world.count("gh.calls", "pr merge")
    tree = world.state / "worktrees/ask-811"
    for _ in range(2):
        assert world.work(no_edit="") == 0, world.said
        assert world.head == old and world.count("gh.calls", "pr merge") == arms
        assert not merge_open(world) and world.git("-C", tree, "status", "--porcelain") == "" and "ok ASK-811" not in world.said
        assert "NOT converged" in world.said and " converged:" not in world.said.replace("NOT converged:", "")
        assert cap_states.run_ended("o/kipi-system", 7, old, None, next(world.top.rglob("runs.jsonl")))   # else cap-ladder.py waits for ever
    assert (world.count("builds"), world.count("reads")) == (5, 1)   # one rework pass a round, and no second read of the same head
    refs = world.git("for-each-ref", "--format=%(refname)", "refs/kipi/refused/ASK-811").splitlines()
    assert refs and "<<<<<<<" in world.git("show", f"{refs[-1]}:tool.txt")
    assert world.work(no_edit="") == 0, world.said
    assert "cap-ladder.py takes this cap" in world.said
    ledger = json.loads((world.state / "linear-worker-attempts.json").read_text())
    assert ledger["ASK-811"]["conflict_paged"] is True


def test_a_deleted_file_nobody_decided_on_is_never_pushed(world):
    """Git leaves no mark for it, so doing nothing looked like an answer."""
    world.work()
    old = move_main(world, delete=True)
    disarm(world)
    assert (world.work(no_edit=""), world.head) == (0, old), world.said
    assert not merge_open(world) and not (world.state / "worktrees/ask-811/.sana-conflict-open").exists()
    answers = 'grep -qx tool.txt "$TREE/.sana-conflict-open"; rm "$TREE/.sana-conflict-open"'
    assert world.work(no_edit=None, edit="kept on purpose\n", answers=answers) == 0, world.said
    assert_merged(world, old)
    assert world.armed and ".sana-conflict-open" not in world.git("ls-tree", "-r", "--name-only", world.head), world.said


def test_main_that_goes_in_clean_needs_no_build_but_an_order(world):
    """GitHub does not read merge=union, so it says DIRTY where the worker's merge has no conflict."""
    (world.repo / ".gitattributes").write_text("tool.txt merge=union\n")
    world.git("add", "-A")
    world.git("commit", "-qm", "a union file")
    world.git("push", "-q", "origin", "main")
    world.work()
    old = move_main(world)
    disarm(world)
    paged = world.state / "env-alert.claim"   # an outage was paged; a run without a builder does not show its end
    paged.mkdir()
    assert (world.work(), world.count("builds"), world.armed, paged.exists()) == (0, 1, True, True), world.said
    assert_merged(world, old)
    assert branch_orders(world) == [".prd-os/issues/ASK-811-again-2.md", road_world.ORDER], world.said


def test_a_worker_killed_in_the_conflict_goes_on(world):
    world.work()
    old = move_main(world)
    disarm(world)
    assert world.work(crash="") == 1, world.said
    # A run that did not end is no round: at that cap cap-ladder.py waited for a run and the worker for the cap.
    assert merge_open(world) and "conflict_rounds" not in (world.state / "linear-worker-attempts.json").read_text()
    # Cut off by the clock, the file has no marks but is half done: that was pushed, approved and armed without an order.
    world.env["KIPI_WORKER_TIMEOUT"] = "20"
    assert (world.work(crash=None, answers='echo half > "$TREE/tool.txt"; sleep 90'), world.head, merge_open(world)) == (2, old, True), world.said
    assert world.env.pop("KIPI_WORKER_TIMEOUT") and (world.state / "worktrees/ask-811/tool.txt").read_text() == "half\n"
    assert world.work(answers=None, edit="resumed\n") == 2, world.said
    assert not merge_open(world)
    assert_merged(world, old)
    assert world.armed, world.said


def test_a_refused_merge_commit_keeps_what_main_changed_in_hidden_files(tmp_path):
    """A lean tree holds main's change to a hidden file only in the index; an unstage would undo it on the branch."""
    done = subprocess.run(["bash", "-c", r"""set -u; LOG="$PWD/log"; STATE_DIR="$PWD"; ISSUE=ASK-1; say() { :; }
git init -q -b main r; cd r; git config user.email t@t; git config user.name t
mkdir big; echo old > big/shot; echo a > f; git add -A; git commit -qm seed; git checkout -qb b; echo b > f; git commit -qam b
git checkout -q main; echo m > f; echo new > big/shot; git commit -qam m; git checkout -q b
git sparse-checkout set --no-cone '/*' '!/big'; git merge -q main >/dev/null 2>&1
. "$1/no-pr-reason-lib.sh"; eval "$(sed -n '/^RUNNER_DISPATCH_CLEARED=/,/^# clear_refused_edits/p' "$1/linear-worker.sh")"
echo both > f; printf '#!/bin/sh\nexit 1\n' > .git/hooks/pre-commit; chmod +x .git/hooks/pre-commit
commit_runner_edits "$PWD" ASK-1 one; echo "refused $?"; rm .git/hooks/pre-commit; commit_runner_edits "$PWD" ASK-1 two
git log -1 --format=%p | wc -w | tr -d ' '; git show HEAD:big/shot HEAD:f""", "_", str(road_world.SCRIPTS)],
                          cwd=tmp_path, capture_output=True, text=True)
    assert done.stdout.split() == ["refused", "2", "2", "new", "both"], done.stdout + done.stderr
