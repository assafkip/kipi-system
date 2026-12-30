"""A seal that does not come through holds the arm, and the runs after it bring the PR home (ASK-3829)."""
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))
import road_world  # noqa: E402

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


def set_checks(world, checks, red_head=""):
    pr = json.loads((world.top / "gh.json").read_text())
    pr.update(armed=False, checks=checks)
    if red_head:
        pr["red_head"] = red_head
    (world.top / "gh.json").write_text(json.dumps(pr))


LOOKED = 'echo "verify fails on main too: gh run view 1" > "$TREE/.sana-already-done"\n'


def marks(world):
    ledger = json.loads((world.state / "linear-worker-attempts.json").read_text())["ASK-811"]
    return [k for k in ledger if k.startswith(("red_still_", "disputed_"))]


@pytest.mark.parametrize("ends", [
    {"no_edit": ""},                                                    # no change and no word why
    {"edit": "repaired\n", "hook_says_no": ""},                         # the hooks refuse the commit of the repair
    {"edit": "repaired\n", "hook_says_no": "", "answers": LOOKED},      # and a statement beside that repair
    {"edit": "repaired\n", "no_push": "", "answers": LOOKED},           # a statement beside an unpushed repair
    {"no_edit": "", "answers": LOOKED + 'echo no > "$TREE/.sana-needs-scope"\n'},
], ids=["silent", "refused_commit", "refused_commit_and_statement", "unpushed_and_statement", "refusal_and_statement"])
def test_a_red_round_without_an_accepted_statement_is_built_again(world, ends):
    """Round 3 of PR 1934: every end nobody had listed was marked "found nothing to change"."""
    world.work()
    old = world.head
    set_checks(world, {"verify": "fail"}, old)
    hook = Path(world.git("rev-parse", "--absolute-git-dir")) / "hooks/pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f'#!/bin/sh\n[ ! -f "{world.top}/hook-says-no" ] || {{ echo "refused by the case"; exit 1; }}\n')
    hook.chmod(0o755)
    assert (world.work(**ends), world.head, world.count("reads"), marks(world)) == (1, old, 1, []), world.said
    builds = world.count("builds")
    assert (world.work(), marks(world)) == (2, []) and world.count("builds") > builds, world.said
    if len(ends) == 1:   # every end is charged alike; one of them is walked to the cap that ends it
        assert (world.work(), marks(world)) == (3, []), world.said
        builds = world.count("builds")
        assert (world.work(), world.count("builds")) == (3, builds), world.said


def test_a_red_check_after_the_close_is_repaired_and_armed(world):
    world.work()
    old = world.head
    set_checks(world, {"verify": "fail"}, old)
    assert world.work(crash="") == 1, world.said   # a dead builder found nothing out: the next run builds again
    assert world.work(crash=None, edit="repaired\n", no_push="") == 2, world.said
    assert (world.head, world.count("reads")) == (old, 1), world.said
    assert "NOT converged" in world.said
    assert world.work(no_push=None) == 3, world.said   # the pushed repair is charged too
    assert world.head != old and world.armed and world.closed
    prompt = (world.top / "prompt-3").read_text()
    assert "A REQUIRED CHECK IS RED" in prompt and "verify" in prompt
    assert branch_orders(world) == sorted([road_world.ORDER, ".prd-os/issues/ASK-811-again-2.md"])
    assert world.count("reads") == 2, world.said


def test_every_red_round_is_charged_and_the_rounds_end_at_the_cap(world, monkeypatch):
    """A started ticket, so only the worker's own offer picks it: ci-redrive.py hands one red back once."""
    world.work()
    monkeypatch.setattr(road_world.Linear, "state", {"name": "in progress", "type": "started"})
    monkeypatch.setattr(road_world.Linear, "attachments", [{"url": "https://github.com/o/kipi-system/pull/7", "metadata": {"status": "open", "branch": road_world.BRANCH}}])
    set_checks(world, {"verify": "fail"})
    old, sent, answer = world.head, [], road_world.Linear.do_POST

    def listen(self):
        sent.append(self.rfile.read(int(self.headers["Content-Length"])))
        self.rfile = io.BytesIO(sent[-1])
        answer(self)
    monkeypatch.setattr(road_world.Linear, "do_POST", listen)
    assert (world.work(no_edit="", answers=LOOKED), world.head, world.count("builds"), world.count("reads")) == (1, old, 2, 1), world.said
    assert marks(world) == [f"red_still_{old[:12]}"], world.said
    assert ".sana-already-done" in (world.top / "prompt-2").read_text().split("A REQUIRED CHECK IS RED")[1].split("\n\n")[0]
    assert sent and not [b for b in sent if b"verify fails on main too" in b]   # no dispute, and the ticket is not closed
    # The builder found nothing to repair (main is red, or the test machine died): no second build before main moves.
    assert (world.work(), world.count("builds")) == (1, 2) and "offered again once main has moved" in world.said, world.said
    world.git("fetch", "-q", "origin")
    world.git("push", "-q", "origin", world.git("commit-tree", "origin/main^{tree}", "-p", "origin/main", "-m", "main moves") + ":main")
    assert (world.work(), world.count("builds"), world.count("reads")) == (2, 3, 1), world.said
    moved = world.head
    assert moved != old   # main went in, and that push runs the checks again
    set_checks(world, {"verify": "pending"})
    assert (world.work(), world.head, world.count("builds")) == (2, moved, 3), world.said
    set_checks(world, {"verify": "fail"})
    assert (world.work(edit="a real repair", no_edit=None), world.count("builds"), world.count("reads")) == (3, 4, 2), world.said
    assert world.head != moved and world.closed   # pushed and approved again, and still charged
    assert (world.work(), world.count("builds")) == (3, 4), world.said
    assert "verify is red there and 3/3 attempts are spent: cap-ladder.py takes it" in world.said


def test_converge_never_calls_a_red_head_done(world):
    world.work()
    set_checks(world, {"verify": "fail"})
    (world.top / "no-edit").write_text("")
    world.run("converge.sh", "--issue", "ASK-811", "--max-rounds", "3")
    assert "verify is red there -- NOT done" in world.said and "DONE exit-1" not in world.said, world.said


def test_a_check_red_on_an_open_order_is_cured_by_the_close(world):
    """verify is red while an armed PR holds an open order: a run killed before the close leaves exactly that."""
    world.work(seal_says="75")
    set_checks(world, {"verify": "fail"}, world.head)
    (world.top / "gh.json").write_text(json.dumps({**json.loads((world.top / "gh.json").read_text()), "armed": True}))
    assert (world.work(), world.closed, world.armed, world.count("builds"), world.count("reads")) == (0, True, True, 1, 1), world.said


def test_only_a_red_required_check_starts_a_round(world):
    world.work()
    builds = world.count("builds")
    for checks in ({"verify": "pending"}, {}, {"kipi/road": "fail"}):
        set_checks(world, checks)
        assert world.work() == 0, world.said
        assert world.count("builds") == builds, world.said


def test_an_open_order_says_who_closes_it_and_stops_at_the_cap(world):
    assert [world.work(seal_says="75") for _ in range(3)] == [0, 0, 0], world.said
    assert "its order ASK-811 is still open: the worker closes it, offered once an hour" in world.said
    assert "waits on GitHub" not in world.said
    mark = world.state / "road/o-kipi-system/offered-7"
    mark.unlink()
    path = world.state / "linear-worker-attempts.json"
    ledger = json.loads(path.read_text())
    ledger["ASK-811"]["count"] = 3
    path.write_text(json.dumps(ledger))
    assert world.work() == 3, world.said
    assert not mark.exists() and world.count("builds") == 1
    assert "its order ASK-811 is still open and 3/3 attempts are spent: cap-ladder.py takes it" in world.said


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
