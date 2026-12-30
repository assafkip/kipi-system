"""What a pre-push hook says against the worker's push reaches the builder in the same run (ASK-3829).

The builder was gone when the hook spoke: 3 builds, 3 refused pushes, no PR, "opened no PR (no output)".
The size door and the workflow guard are the real scripts, set as git hooks in the made-up repo.
"""
import json
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))
import road_world  # noqa: E402
from test_worker_answers_findings import ANSWER  # noqa: E402
from test_worker_conflict_round import move_main  # noqa: E402

GOOD, BAD = "printf 'a,b\\n1,2\\n' > data.csv\n", """printf 'a,b\\n"1"x,%s\\n' "$BUILD" > data.csv\n"""
RIGHT = "printf 'on: push\\n%sjobs:\\n  a:\\n    runs-on: ubuntu-latest\\n    steps:\\n      - run: true\\n' > .github/workflows/zz.yml\n"
IN_TREE = 'cd "$TREE"\n'
ANSWERED = ANSWER + "answer finding-1\n" + IN_TREE


def when_told(word, then, otherwise):
    return f'{IN_TREE}if grep -q "{word}" "$PROMPT"; then\n{then}else\n{otherwise}fi\n'


CSV = when_told("data.csv does not parse", GOOD, BAD)
WORKFLOW = when_told("workflow guard: REFUSED", RIGHT % "", RIGHT % "permissions:\\n  statuses: write\\n")


def hook(world, name, command):
    world.git("config", f"hook.{name}.event", "pre-push")
    world.git("config", f"hook.{name}.command", command)


@pytest.fixture
def world(tmp_path, monkeypatch):
    files = "`tool.txt`, `data.csv`, `big.sh`, `.github/workflows/zz.yml`"
    monkeypatch.setattr(road_world, "TICKET", road_world.TICKET.replace("`tool.txt`", files))
    with road_world.world(tmp_path) as one:
        (one.repo / ".github/workflows").mkdir(parents=True)
        for name in ("data.csv", "big.sh", ".github/workflows/zz.yml"):   # an order names files that are there
            (one.repo / name).write_text("old\n" if name == "data.csv" else "# old\n")
        for args in (["add", "-A"], ["commit", "-qm", "files"], ["push", "-q", "origin", "main"]):
            one.git(*args)
        scripts = shlex.quote(str(road_world.SCRIPTS))
        hook(one, "size", f"python3 {scripts}/size-push-door.py")
        hook(one, "guard", f"python3 {scripts}/prepush-workflow-guard.py || {{ echo '🥊 workflow-guard (0.02 seconds)' >&2; exit 1; }}; :")
        (one.top / "bin/drafter").write_text('#!/bin/sh\necho "$*" >> "$ONE_PR/drafts"\n')
        (one.top / "bin/drafter").chmod(0o755)
        one.env["KIPI_DOR_DRAFTER"] = str(one.top / "bin/drafter")
        yield one


def refused_once(world):
    (world.top / "refuse-1").write_text("major|the tool is wrong|tool.txt:1\n")
    world.work()
    return world.head


def why(world):
    return json.loads((world.state / "linear-worker-attempts.json").read_text())["ASK-811"]["why"]


@pytest.mark.parametrize("answers", [CSV, WORKFLOW], ids=["data file", "workflow right"])
def test_a_first_build_is_told_and_merges_in_the_same_run(world, answers):
    assert (world.work(answers=answers), world.count("builds"), world.armed, world.closed) == (0, 2, True, True), world.said


def test_a_repair_round_is_told_and_merges_in_the_same_run(world):
    refused_once(world)
    assert (world.work(edit="two", answers=ANSWERED + CSV), world.count("builds"), world.armed) == (0, 3, True), world.said


def test_a_conflict_round_is_told(world):
    world.work()
    old = move_main(world)
    world.work(answers=IN_TREE + "echo solved built > tool.txt\n" + CSV, no_edit="")
    assert world.head != old and world.armed, world.said
    world.git("fetch", "-q", "origin")
    assert world.git("show", f"{world.head}:data.csv") == "a,b\n1,2"


def test_a_refused_red_round_is_charged_once(world):
    world.work()
    state = json.loads((world.top / "gh.json").read_text())
    (world.top / "gh.json").write_text(json.dumps({**state, "armed": False, "checks": {"verify": "fail"}, "red_head": world.head}))
    assert world.work(edit="two", answers=IN_TREE + BAD) == 1 and "push refused by size-door" in why(world), world.said


def test_a_push_that_stays_refused_ends_with_a_reason_and_a_taker(world):
    for n in (1, 2, 3):   # the first run asks twice; a later first build was told already, so the same words buy no second one
        assert (world.work(answers=IN_TREE + BAD), world.count("builds")) == (n, n + 1), world.said
        assert "push refused by size-door" in why(world) and "no output" not in why(world)
    assert (world.work(), world.count("builds"), world.git("ls-remote", "origin", road_world.BRANCH)) == (3, 4, ""), world.said
    assert "cap-ladder.py takes this cap" in world.said


def test_the_first_build_of_the_next_run_is_told(world):
    world.work(answers=IN_TREE + BAD)
    assert (world.work(answers=CSV), world.count("builds"), world.armed) == (1, 3, True), world.said
    assert "data.csv does not parse" in (world.top / "prompt-3").read_text()


def test_another_check_that_refuses_still_gets_its_pass(world):
    world.work(answers=IN_TREE + BAD)
    both = IN_TREE + GOOD + when_told("workflow guard: REFUSED", RIGHT % "", RIGHT % "permissions:\\n  statuses: write\\n")
    assert (world.work(answers=both), world.count("builds"), world.armed) == (1, 4, True), world.said
    assert "data.csv does not parse" not in (world.top / "prompt-4").read_text()   # the old words went with the repair


def test_a_pushed_change_carries_no_old_refusal(world):
    world.work(answers=CSV)
    (world.top / "gh.json").write_text(json.dumps({**json.loads((world.top / "gh.json").read_text()), "armed": False,
                                                   "checks": {"verify": "fail"}, "red_head": world.head}))
    world.work(edit="two", answers=IN_TREE + "echo more >> tool.txt\n")
    assert "does not parse" not in (world.top / "prompt-3").read_text(), world.said


def test_a_refused_repair_on_an_open_pr_is_charged_and_not_read_again(world):
    old = refused_once(world)
    assert world.work(edit="two", answers=ANSWERED + BAD) == 1, world.said
    assert (world.head, world.count("reads")) == (old, 1) and "push refused by size-door" in why(world), world.said


def test_a_repair_that_grows_too_big_is_cut_and_its_pr_is_closed(world):
    refused_once(world)
    big = ANSWERED + 'seq 400 | sed "s/^/echo /" > big.sh\n'
    assert (world.work(edit="two", answers=big), world.count("builds"), world.count("drafts", "ASK-811")) == (0, 2, 1), world.said
    assert json.loads((world.top / "gh.json").read_text()).get("closed"), world.said
    world.git("fetch", "-q", "origin")
    assert world.git("diff", "--name-only", "origin/main", f"origin/{road_world.BRANCH}") == ""


def test_a_big_repair_cut_by_the_clock_keeps_its_pr(world):
    refused_once(world)
    world.env["KIPI_WORKER_TIMEOUT"] = "20"
    world.work(edit="two", answers=ANSWERED + 'seq 400 | sed "s/^/echo /" > big.sh; sleep 60\n')
    assert not json.loads((world.top / "gh.json").read_text()).get("closed") and world.count("drafts", "ASK-811") == 0, world.said


@pytest.mark.parametrize("said", ["approved head: REFUSED. PR #7 is approved", "open findings: REFUSED. finding-1 has no answer"])
def test_a_rule_about_the_head_starts_no_build(world, said):
    hook(world, "head", f"echo '{said}' >&2; echo '🥊 approved-head (0.1 seconds)' >&2; exit 1; :")
    assert (world.work(), world.count("builds")) == (1, 1), world.said
    assert "push refused by approved-head" in why(world)


def test_a_fault_of_the_network_starts_no_build(world):
    assert (world.work(no_push=""), world.count("builds")) == (1, 1), world.said
    assert "the push failed" in why(world) and "no output" not in why(world) and "push refused by" not in world.said


def test_the_first_fault_on_an_open_pr_is_free_and_a_lasting_one_is_counted(world):
    old = refused_once(world)
    assert (world.work(edit="two", answers=ANSWERED, no_push=""), world.work(), world.head, world.count("reads")) == (0, 1, old, 1), world.said
    assert (world.work(no_push=None), world.head != old, world.count("reads")) == (1, True, 2), world.said


def test_a_refused_push_of_the_closed_order_goes_to_the_builder(world):
    hook(world, "close", "grep -qs '^status: closed' .prd-os/issues/ASK-811.md && [ ! -f \"$ONE_PR/fixed\" ] && "
         "{ echo 'size door: zz does not parse (b), so it is not pushed: repair the file' >&2; exit 1; }; :")
    assert (world.work(), world.armed) == (1, False), world.said
    assert "push refused by size-door" in why(world)
    world.work(edit="two", answers='touch "$ONE_PR/fixed"\n')
    assert "zz does not parse" in (world.top / "prompt-2").read_text() and world.armed, world.said


def note(text):
    lib = str(road_world.SCRIPTS / "no-pr-reason-lib.sh")
    return subprocess.run(["bash", "-c", '. "$1"; push_refused_why "$2"; echo; refusal_rework_note "$2" push', "_", lib,
                           text + "error: failed to push some refs to 'o'\n"], capture_output=True, text=True).stdout


def test_the_note_is_cut_and_holds_no_control_characters():
    said = note("banner\n" * 90 + "size door: \x1b[31ma.csv does not parse (b), so it is not pushed: " + "x" * 900 + "\n")
    assert said.startswith("push refused by size-door\n") and "a.csv does not parse" in said
    assert "\x1b" not in said and "x" * 300 not in said and "banner" not in said


def test_the_note_names_what_the_capability_gate_found():
    assert 'print(f"  RED: {first}")' in (road_world.SCRIPTS / "capability-gate.py").read_text(), "the gate prints another form now"
    said = note("  RED: engine zz.py has no caller\n" + "      | tail\n" * 8 + "capability pre-push: REFUSED 04c9 (gate exit 1).\n")
    assert "RED: engine zz.py has no caller" in said and said.count("| tail") == 8, said
