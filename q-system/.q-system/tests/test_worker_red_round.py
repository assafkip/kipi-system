"""An approved PR whose required check is red: which ends of its round are charged, and which one holds the next build (ASK-3829)."""
import io
import json
import subprocess
from pathlib import Path

from test_worker_closes_order import branch_orders, road_world, world  # noqa: F401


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


def test_a_red_round_without_an_accepted_statement_is_built_again(world):
    """Round 3 of PR 1934: every end nobody had listed was marked "found nothing to change"."""
    world.work()
    old, path = world.head, world.state / "linear-worker-attempts.json"
    set_checks(world, {"verify": "fail"}, old)
    hook = Path(world.git("rev-parse", "--absolute-git-dir")) / "hooks/pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f'#!/bin/sh\n[ ! -f "{world.top}/hook-says-no" ] || {{ echo "refused by the case"; exit 1; }}\n')
    hook.chmod(0o755)
    for ends in ({"no_edit": "", "answers": LOOKED + 'echo no > "$TREE/.sana-needs-scope"\n'},   # a refusal beside the statement
                 {"no_edit": None, "edit": "repaired\n", "hook_says_no": "", "answers": ""},   # the hooks refuse the commit of the repair
                 {"answers": LOOKED},                           # and a statement beside it
                 {"hook_says_no": None, "no_push": ""}):       # a statement beside an unpushed repair
        builds = world.count("builds")
        assert (world.work(**ends), world.head, world.count("reads"), marks(world)) == (1, old, 1, []), world.said
        assert world.count("builds") > builds, world.said   # the end before this one held nothing
        ledger = json.loads(path.read_text())
        path.write_text(json.dumps({**ledger, "ASK-811": {**ledger["ASK-811"], "count": 0}}))


def test_a_silent_builder_is_asked_until_the_cap(world):
    world.work()
    set_checks(world, {"verify": "fail"}, world.head)
    assert [(world.work(no_edit=""), marks(world)) for _ in range(3)] == [(1, []), (2, []), (3, [])], world.said
    assert (world.work(), world.count("builds")) == (3, 4), world.said


def test_a_red_round_with_no_runner_is_free_but_a_scope_refusal_is_charged(tmp_path):
    worker = (road_world.SCRIPTS / "linear-worker.sh").read_text()
    start = worker.index('    if [ -n "$RED_ROUND" ] && [ "$PRIMARY_RC" = 0 ]')
    end = worker.index('    if [ -z "$CONFLICT_HELD"', start)
    charges = tmp_path / "charges"
    # Run the worker's own arm, not a copy of its accounting rule.
    harness = r"""
set -u
: > "$0"
bump_attempt() { printf '%s|%s\n' "$1" "$2" >> "$0"; }
account_red_round() {
""" + worker[start:end] + r"""
}
RED_ROUND=1; PRIMARY_RC=0; ISSUE=ASK-811; RED_LOOKED=; RUN_HEAD_BEFORE=0123456789abcdef
LEDGER=unused; ATTEMPTS=unused
SEAT_DOWN='every second runner is down'; REFUSED=capability; ROAD_HELD='nobody answered'; account_red_round
SEAT_DOWN=; REFUSED=scope; ROAD_HELD='scope refusal'; account_red_round
"""
    done = subprocess.run(["bash", "-c", harness, str(charges)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert charges.read_text().splitlines() == ["ASK-811|scope refusal"]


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


def test_a_red_head_nobody_read_is_repaired(world):
    """Chief PR 1202: no verdict, its one review start spent, `validate` red. The reviewer refuses a red head, the
    worker named review-redrive.py, and that one refused the same red: nobody moved the PR."""
    world.work()
    old, path = world.head, world.state / "linear-worker-attempts.json"
    for f in (world.state / "pr-reviews").iterdir():
        f.unlink()
    ledger = json.loads(path.read_text())
    path.write_text(json.dumps({**ledger, "ASK-811": {**ledger.get("ASK-811", {}), f"gate20_review_pr7_{old[:12]}": True}}))
    set_checks(world, {"verify": "fail"}, old)
    builds, reads = world.count("builds"), world.count("reads")
    world.work(edit="repaired\n")
    assert (world.count("builds"), world.count("reads")) == (builds + 1, reads + 1) and world.head != old, world.said
