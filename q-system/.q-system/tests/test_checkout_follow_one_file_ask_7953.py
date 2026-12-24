"""ASK-7953: one file never holds a checkout, and no edit made there is lost.

consulting's checkout stayed behind from 2026-12-15 to 12-23 over three stacked holds, each of
them one or two files. The cases below are the real ones from that checkout, on a fake origin:
an RCA committed on both sides, a staged file whose edit was already on main, two rows ledgers
and the numbers generated from them, and an edit on the same lines main changed.
"""
from __future__ import annotations

import importlib.util
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from test_checkout_follow_merge_ask_7062 import SCRIPT, git, world  # noqa: F401


def policy(w, **more):
    f = w["env"]["KIPI_CHECKOUT_FOLLOW_POLICY"]
    doc = json.load(open(f))
    doc["targets"]["live"].update(more)
    json.dump(doc, open(f, "w"))


def age(w, hours):
    """Make every conflict held, and every file kept, `hours` longer."""
    f = Path(w["env"]["KIPI_CHECKOUT_FOLLOW_STATE"]) / "live.files.json"
    doc = json.loads(f.read_text())
    for c in doc.get("conflict", {}).values():
        if c["held"] is not None:
            c["held"] += hours * 3600
    for k in doc.get("kept", {}).values():
        k["since"] -= hours * 3600
    f.write_text(json.dumps(doc))


def files(w, name="files"):
    f = Path(w["env"]["KIPI_CHECKOUT_FOLLOW_STATE"]) / f"live.{name}.json"
    return json.loads(f.read_text()) if f.exists() else {}


def die_at(w, hook, when="true"):
    """kill -9 the script from inside git, at `hook`: the stop a power cut or a kill makes."""
    f = w["live"] / ".git" / "hooks" / hook
    f.write_text(f'#!/bin/bash\n{when} || exit 0\nkill -9 "$(ps -o ppid= -p $PPID)"\nexit 1\n')
    f.chmod(0o755)
    r = subprocess.run([sys.executable, str(SCRIPT), "--only", "live"], env=w["env"], capture_output=True)
    assert r.returncode == -9, "nothing stopped the run"
    f.unlink()


LINES = [f"line {i}" for i in range(1, 10)]


def text(**at):
    """LINES, with l3="x" replacing line 3."""
    return "".join(at.get(f"l{i + 1}", v) + "\n" for i, v in enumerate(LINES))


def copies(w):
    d = Path(w["env"]["KIPI_CHECKOUT_FOLLOW_STATE"]) / "levelled"
    return [c.read_text() for c in d.glob("*")] if d.is_dir() else []


def commit(w, path, body):
    f = w["live"] / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(body)
    git(w["live"], "add", path)
    git(w["live"], "commit", "-q", "-m", "local")


# ---- committed conflicts ------------------------------------------------------------

@pytest.fixture
def settling(world):  # noqa: F811
    policy(world, conflicts="settle")
    return world


def test_the_same_document_committed_on_both_sides_does_not_hold(settling):
    commit(settling, "q-system/output/rca/x.md", "a\nb\n")
    settling["push"]("q-system/output/rca/x.md", "a\nb")  # the real difference: a final newline
    out = settling["tick"]()
    assert settling["behind"]() == 0, out
    assert settling["paged"]() == []


def test_a_session_document_keeps_the_local_text(settling):
    f = settling["live"] / "q-system/output/plan.md"
    settling["push"]("q-system/output/plan.md", text())
    settling["tick"]()
    moved = "line 2\nline 1\n" + text()[14:]  # a line moved, which a count of lines cannot see
    commit(settling, "q-system/output/plan.md", moved)
    settling["push"]("q-system/output/plan.md", text(l1="main"))
    out = settling["tick"]()
    assert settling["behind"]() == 0, out
    assert f.read_text() == moved


def test_a_code_conflict_holds_for_a_day_then_takes_mains_and_keeps_a_copy(settling):
    world = settling
    commit(world, "job.sh", "echo local\n")
    world["push"]("job.sh", "echo main\n")
    world["tick"]()
    age(world, 23)
    world["tick"]()
    assert world["behind"]() == 1
    assert (world["live"] / "job.sh").read_text() == "echo local\n"
    page, = world["paged"]()
    assert "job.sh" in page and "Next: checkout-follow.py takes" in page
    age(world, 1)
    out = world["tick"]()
    assert world["behind"]() == 0, out
    assert (world["live"] / "job.sh").read_text() == "echo main\n"
    assert copies(world) == ["echo local\n"]
    commit(world, "job.sh", "echo local again\n")  # a new conflict gets its own day
    world["push"]("job.sh", "echo main again\n")
    world["tick"]()
    assert world["behind"]() == 1


def test_NEGATIVE_a_committed_move_of_a_line_holds_like_any_conflict(settling):
    settling["push"]("tool.py", text())
    settling["tick"]()
    moved = "line 2\nline 1\n" + text()[14:]
    commit(settling, "tool.py", moved)
    settling["push"]("tool.py", text(l1="main"))
    out = settling["tick"]()
    assert settling["behind"]() == 1 and "conflict" in out
    assert (settling["live"] / "tool.py").read_text() == moved


def test_NEGATIVE_a_row_that_does_not_settle_holds_for_as_long_as_it_takes(world):  # noqa: F811
    commit(world, "q-system/output/plan.md", "local\n")  # settled at once on a row that does
    world["push"]("q-system/output/plan.md", "main\n")
    world["tick"]()
    assert world["behind"]() == 1 and "plan.md" in world["paged"]()[0]
    commit(world, "job.sh", "echo local\n")
    world["push"]("job.sh", "echo main\n")
    world["tick"]()
    age(world, 100)
    world["tick"]()
    assert world["behind"]() == 2


def test_NEGATIVE_a_busy_tick_does_not_restart_the_day(settling):
    world = settling
    commit(world, "job.sh", "echo local\n")
    world["push"]("job.sh", "echo main\n")
    world["tick"]()
    age(world, 25)
    lock = world["live"] / ".git" / "index.lock"
    lock.write_text("")
    assert "busy" in world["tick"]()
    lock.unlink()
    world["tick"]()
    assert world["behind"]() == 0


def test_a_new_local_commit_on_the_file_starts_a_new_day_and_a_new_page(settling):
    world = settling
    commit(world, "job.sh", "echo local\n")
    world["push"]("job.sh", "echo main\n")
    world["tick"]()
    age(world, 25)
    commit(world, "job.sh", "echo one minute old\n")
    world["tick"]()
    assert world["behind"]() == 1
    assert (world["live"] / "job.sh").read_text() == "echo one minute old\n"
    assert len(world["paged"]()) == 2
    age(world, 25)
    world["push"]("other.txt", "main moves on\n")  # main's own commits do not restart it
    world["tick"]()
    assert world["behind"]() == 0


def test_the_day_starts_when_the_page_was_delivered(settling):
    world = settling
    notify = Path(world["env"]["KIPI_NOTIFY"])
    works = notify.read_text()
    notify.write_text("#!/bin/bash\nexit 1\n")
    commit(world, "job.sh", "echo local\n")
    world["push"]("job.sh", "echo main\n")
    world["tick"]()
    age(world, 25)
    world["tick"]()
    assert world["behind"]() == 1 and files(world)["conflict"]["job.sh"]["held"] is None
    notify.write_text(works)
    world["tick"]()
    assert files(world)["conflict"]["job.sh"]["held"] == 0
    # A file that joins the hold is not in the page already sent, so it gets its own.
    commit(world, "notes.md", "local\n")
    world["push"]("notes.md", "main\n")
    world["tick"]()
    world["tick"]()
    first, second = world["paged"]()
    assert "job.sh" in first and "notes.md" in second and "job.sh" not in second


def test_a_night_asleep_is_not_a_day_held(settling):
    world = settling
    commit(world, "job.sh", "echo local\n")
    world["push"]("job.sh", "echo main\n")
    world["tick"]()
    f = Path(world["env"]["KIPI_CHECKOUT_FOLLOW_STATE"]) / "live.files.json"
    doc = json.loads(f.read_text())
    doc["conflict"]["job.sh"]["at"] -= 30 * 3600
    f.write_text(json.dumps(doc))
    world["tick"]()
    assert world["behind"]() == 1
    assert 0 < files(world)["conflict"]["job.sh"]["held"] <= 900


# ---- his uncommitted files ----------------------------------------------------------

def test_a_staged_edit_that_main_already_has_takes_mains_file(world):  # noqa: F811
    world["push"]("list.txt", text())
    world["tick"]()
    f = world["live"] / "list.txt"
    f.write_text(text(l2="by telegram"))
    git(world["live"], "add", "list.txt")
    world["push"]("list.txt", text(l2="by telegram", l7="and more"))
    out = world["tick"]()
    assert world["behind"]() == 0, out
    assert f.read_text() == text(l2="by telegram", l7="and more")
    assert git(world["live"], "status", "--porcelain", "--untracked-files=no") == ""


def test_edits_on_other_lines_are_merged_and_stay_uncommitted(world):
    world["push"]("list.txt", "".join(f"{i}\n" for i in range(9)))
    world["tick"]()
    f = world["live"] / "list.txt"
    f.write_text("his\n" + f.read_text())
    world["push"]("list.txt", "".join(f"{i}\n" for i in range(9)) + "mains\n")
    world["tick"]()
    assert world["behind"]() == 0
    assert f.read_text().splitlines() == ["his", *map(str, range(9)), "mains"]
    assert "his" not in git(world["live"], "show", "HEAD:list.txt")


@pytest.mark.parametrize("his, mains, both", [
    # A bag of lines says "main already has it" to each of these. Git says both edits hold.
    (text()[7:] + "line 1\n", text(l5="main"), text(l5="main")[7:] + "line 1\n"),
    ("again\n" + text(), text() + "again\n", "again\n" + text() + "again\n"),
    (text()[:-7], text(l2="main"), text(l2="main")[:-7]),
], ids=["a moved line", "a line main added elsewhere", "a deleted line"])
def test_NEGATIVE_his_edit_is_there_only_when_git_says_so(world, his, mains, both):  # noqa: F811
    world["push"]("list.txt", text())
    world["tick"]()
    f = world["live"] / "list.txt"
    f.write_text(his)
    world["push"]("list.txt", mains)
    out = world["tick"]()
    assert world["behind"]() == 0
    assert f.read_text() == both, out


def test_a_file_main_adds_in_a_directory_only_he_has_is_written(world):  # noqa: F811
    d = world["live"] / "drafts"
    d.mkdir()
    (d / "mine.md").write_text("his\n")
    world["push"]("drafts/tool.py", "main\n")
    out = world["tick"]()
    assert world["behind"]() == 0
    assert (d / "tool.py").exists(), out
    assert (d / "tool.py").read_text() == "main\n" and (d / "mine.md").read_text() == "his\n"
    assert git(world["live"], "status", "--porcelain") == "?? drafts/mine.md"


def test_NEGATIVE_a_line_he_deleted_does_not_come_back(world):
    world["push"]("list.txt", "".join(f"{i}\n" for i in range(9)))
    world["tick"]()
    f = world["live"] / "list.txt"
    f.write_text("".join(f"{i}\n" for i in range(1, 9)))
    world["push"]("list.txt", "".join(f"{i}\n" for i in range(9)) + "mains\n")
    world["tick"]()
    assert f.read_text().splitlines() == [*map(str, range(1, 9)), "mains"]


def test_a_kept_file_is_paged_after_a_day_and_ends_when_main_has_his_lines(world):
    f = world["live"] / "job.sh"
    f.write_text("echo his\n")
    world["push"]("job.sh", "echo v2\n")
    world["tick"]()
    assert world["paged"]() == []
    age(world, 25)
    world["tick"]()
    world["tick"]()
    page, = world["paged"]()
    assert page.startswith("checkout-follow kept for live-kept") and "job.sh" in page and "open a PR" in page
    # The ticket door refuses `staged` and `dirty` pages: no builder may do them. This one it files.
    path = Path(__file__).resolve().parents[1] / "scripts/alert-to-linear.py"
    spec = importlib.util.spec_from_file_location("alert_to_linear", path)
    door = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(door)
    assert door.no_consumer(page) == ""
    assert door.no_consumer(page.replace("follow kept for", "follow staged for")) != ""
    his = git(world["live"], "hash-object", "job.sh")
    world["push"]("job.sh", "echo v2\necho his\n", "a PR that never looked at his copy")
    world["tick"]()
    assert f.read_text() == "echo his\n"
    world["push"]("job.sh", "echo v2\necho his\n# placed\n", f"his lines (#9)\n\nfrom {his}")
    world["tick"]()
    assert f.read_text() == "echo v2\necho his\n# placed\n"
    world["tick"]()
    state = json.loads(open(world["env"]["KIPI_CHECKOUT_FOLLOW_STATE"] + "/live-kept.json").read())
    assert state["state"] == "ok"


def test_NEGATIVE_a_kept_file_is_never_read_as_already_merged(world):
    """HEAD moves past a kept file. Judged against HEAD, his copy looks like a revert of main."""
    f = world["live"] / "job.sh"
    f.write_text("echo his\n")
    for v in ("echo v2\n", "echo v3\n", "echo v4\n"):
        world["push"]("job.sh", v)
        world["tick"]()
        assert f.read_text() == "echo his\n"


def test_a_kept_file_that_was_committed_here_is_still_reported(world):  # noqa: F811
    commit(world, "x.txt", "x\n")
    (world["live"] / "job.sh").write_text("echo his\n")
    world["push"]("job.sh", "echo v2\n")
    world["tick"]()
    git(world["live"], "commit", "-q", "-am", "auto-commit")
    age(world, 25)
    out = world["tick"]()
    assert "kept for live-kept" in world["paged"]()[0]
    assert "kept 1, ok 1" in out.splitlines()[-1]  # the tick line does not read all well


def test_a_staged_version_that_is_not_the_file_on_disk_survives(world):  # noqa: F811
    live = world["live"]
    world["push"]("list.txt", text())
    world["push"]("clash.txt", text())
    world["tick"]()
    for name in ("list.txt", "clash.txt"):
        (live / name).write_text(text(l1="staged"))
        git(live, "add", name)
        (live / name).write_text(text(l9="on disk"))
    world["push"]("list.txt", text(l5="main"))
    world["push"]("clash.txt", text(l1="main"))
    world["tick"]()
    assert world["behind"]() == 0
    assert git(live, "show", ":list.txt") + "\n" == text(l1="staged", l5="main")
    assert (live / "list.txt").read_text() == text(l5="main", l9="on disk")
    assert git(live, "show", ":clash.txt") + "\n" == text(l1="staged")
    assert (live / "clash.txt").read_text() == text(l1="main", l9="on disk")


def test_main_making_a_file_executable_reaches_the_file_he_edited(world):  # noqa: F811
    world["push"]("run.sh", text())
    world["tick"]()
    f = world["live"] / "run.sh"
    f.write_text(text(l2="his"))
    seed = world["live"].parent / "seed"
    (seed / "run.sh").chmod(0o755)
    world["push"]("run.sh", text(l9="main"))
    world["tick"]()
    assert f.read_text() == text(l2="his", l9="main") and f.stat().st_mode & 0o100


def test_unresolved_conflict_entries_in_the_index_are_busy(world):  # noqa: F811
    live = world["live"]
    (live / "job.sh").write_text("echo his\n")
    blob = git(live, "hash-object", "-w", "job.sh")
    subprocess.run(["git", "-C", str(live), "update-index", "--index-info"], check=True, text=True,
                   input=f"0 {'0' * 40}\tjob.sh\n100644 {blob} 2\tjob.sh\n100644 {blob} 3\tjob.sh\n")
    world["push"]("job.sh", "echo v2\n")
    assert "busy" in world["tick"]()
    assert git(live, "ls-files", "-u") != ""


# ---- a stop at any point --------------------------------------------------------------

def test_a_stop_between_the_move_and_the_files_is_finished_by_the_next_run(world):  # noqa: F811
    live = world["live"]
    world["push"]("doc.md", text())
    world["tick"]()
    (live / "doc.md").write_text(text(l1="his"))
    git(live, "add", "doc.md")
    (live / "job.sh").write_text("echo his\n")
    (live / "old.json").write_text('{"live": true}\n')
    world["push"]("doc.md", text(l5="main"))
    world["push"]("job.sh", "echo v2\n")
    world["push"]("old.json", None, "untrack old.json")
    die_at(world, "post-merge")
    assert world["behind"]() == 0 or git(live, "log", "-1", "--format=%s").startswith("Merge")
    assert (live / "doc.md").read_text() == text(l1="his")  # moved, and not written yet
    out = world["tick"]()
    assert (live / "doc.md").read_text() == text(l1="his", l5="main"), out
    assert git(live, "show", ":doc.md") + "\n" == text(l1="his", l5="main")  # still staged
    assert (live / "job.sh").read_text() == "echo his\n" and list(files(world)["kept"]) == ["job.sh"]
    assert git(live, "ls-files", "old.json") == "" and (live / "old.json").exists()
    assert git(live, "ls-tree", "HEAD", "old.json") == ""  # the commit dropped it, not only the index
    assert not files(world, "move") and world["behind"]() == 0
    world["push"]("doc.md", text(l5="main", l9="main 2"))  # the base of his edit was not lost
    world["tick"]()
    assert (live / "doc.md").read_text() == text(l1="his", l5="main", l9="main 2")


def test_what_he_writes_after_the_stop_is_what_is_merged(world):  # noqa: F811
    live = world["live"]
    world["push"]("doc.md", text())
    world["tick"]()
    (live / "doc.md").write_text(text(l1="his"))
    world["push"]("doc.md", text(l5="main"))
    die_at(world, "post-merge")
    (live / "doc.md").write_text(text(l1="his", l9="later"))
    world["tick"]()
    assert (live / "doc.md").read_text() == text(l1="his", l5="main", l9="later")


def test_a_stop_before_the_move_leaves_the_old_state(world):  # noqa: F811
    live = world["live"]
    (live / "job.sh").write_text("echo his\n")
    git(live, "add", "job.sh")
    world["push"]("job.sh", "echo v2\n")
    head = git(live, "rev-parse", "HEAD")
    die_at(world, "reference-transaction", '[ "$1" = prepared ] && grep -q refs/heads/main$')
    assert git(live, "rev-parse", "HEAD") == head and files(world, "move")
    for lock in (live / ".git").rglob("*.lock"):
        lock.unlink()
    git(live, "fetch", "-q", "origin")
    out = world["tick"]()
    assert world["behind"]() == 0, out
    assert (live / "job.sh").read_text() == "echo his\n"
    assert git(live, "show", ":job.sh") == "echo his" and not files(world, "move")


@pytest.mark.parametrize("swapped", [False, True])
def test_a_commit_made_after_the_stop_is_kept(world, swapped):  # noqa: F811
    live = world["live"]
    world["push"]("doc.md", text())
    world["tick"]()
    (live / "doc.md").write_text(text(l1="his"))
    (live / "old.json").write_text('{"live": true}\n')
    world["push"]("doc.md", text(l5="main"))
    world["push"]("old.json", None, "untrack old.json")
    die_at(world, "post-merge")
    if swapped:  # stopped one step later, after the branch left the first commit
        move = files(world, "move")
        git(live, "update-ref", "HEAD", move["final"], move["first"])
    (live / "his.txt").write_text("his\n")
    git(live, "add", "his.txt")
    git(live, "commit", "-q", "-m", "his commit")
    his = git(live, "rev-parse", "HEAD")
    out = world["tick"]()
    assert git(live, "merge-base", his, "HEAD") == his, out
    assert (live / "doc.md").read_text() == text(l1="his", l5="main"), out


def test_a_commit_after_a_stop_before_the_move_does_not_lose_the_base(world):  # noqa: F811
    live = world["live"]
    world["push"]("doc.md", text())
    world["tick"]()
    (live / "doc.md").write_text(text(l1="his"))
    world["push"]("doc.md", text(l5="main"))
    die_at(world, "reference-transaction", '[ "$1" = prepared ] && grep -q refs/heads/main$')
    for lock in (live / ".git").rglob("*.lock"):
        lock.unlink()
    git(live, "commit", "-q", "-m", "auto-commit")  # takes the entry the stopped run staged
    world["tick"]()
    assert (live / "doc.md").read_text() == text(l1="his")
    assert list(files(world)["kept"]) == ["doc.md"]
    world["push"]("doc.md", text(l5="main", l9="main 2"))
    world["tick"]()
    assert (live / "doc.md").read_text() == text(l1="his", l5="main", l9="main 2")
    assert files(world)["kept"] == {}  # merged, so the next edit is measured from HEAD again


def test_NEGATIVE_a_file_written_after_the_decision_is_not_replaced(tmp_path):
    spec = importlib.util.spec_from_file_location("checkout_follow", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    f = tmp_path / "doc.md"
    f.write_text("a job wrote this\n")
    assert mod.write_file(f, b"merged\n", b"decided on this\n", None) is False
    assert f.read_text() == "a job wrote this\n" and list(tmp_path.iterdir()) == [f]
    assert mod.write_file(f, b"merged\n", b"a job wrote this\n", None) is True
    assert f.read_text() == "merged\n" and list(tmp_path.iterdir()) == [f]


def test_a_file_that_cannot_be_written_is_tried_again_and_said(world):  # noqa: F811
    live = world["live"]
    for name in ("shut/a.md", "z.md"):
        world["push"](name, text())
    world["tick"]()
    for name in ("shut/a.md", "z.md"):
        (live / name).write_text(text(l1="his"))
        world["push"](name, text(l5="main"))
    git(live, "fetch", "-q", "origin")
    (live / "shut").chmod(0o555)
    try:
        out = world["tick"]()
        assert "unfinished 1" in out, out
        assert (live / "z.md").read_text() == text(l1="his", l5="main")  # it holds only itself
        assert (live / "shut/a.md").read_text() == text(l1="his")
        (live / "z.md").write_text(text(l1="his"))  # he takes main's line out: his to do
        assert "unfinished 1" in world["tick"]()
    finally:
        (live / "shut").chmod(0o755)
    world["tick"]()
    assert (live / "shut/a.md").read_text() == text(l1="his", l5="main")
    assert (live / "z.md").read_text() == text(l1="his")  # done once, so not decided again
    assert "unfinished" in world["paged"]()[0]
    assert git(live, "status", "--porcelain") == "M shut/a.md\n M z.md"


def test_a_directory_where_main_writes_a_file_still_holds(world):
    d = world["live"] / "new"
    d.mkdir()
    (d / "x").write_text("his\n")
    world["push"]("new", "a file\n")
    world["tick"]()
    assert world["behind"]() == 1
    assert (d / "x").read_text() == "his\n"
    assert "dirty-overlap" in world["paged"]()[0]


def test_a_refused_move_puts_the_index_back(world):
    live = world["live"]
    (live / "notes.md").write_text("his\n")
    git(live, "add", "notes.md")
    before = git(live, "status", "--porcelain")
    world["push"]("notes.md", "main\n")
    world["push"]("job.sh", "echo v2\n")
    hook = live / ".git" / "hooks" / "reference-transaction"
    hook.write_text('#!/bin/bash\n[ "$1" = prepared ] && grep -q "refs/heads/main$" && exit 1\nexit 0\n')
    hook.chmod(0o755)
    out = world["tick"]()
    assert "refused" in out, out
    assert (live / "notes.md").read_text() == "his\n"
    assert "M  notes.md" in git(live, "status", "--porcelain") and "M  notes.md" in before
    assert not files(world, "move")


# ---- ledgers and the numbers made from them ------------------------------------------

def rows(*pairs):
    return "".join(json.dumps({"id": i, "t": t}) + "\n" for i, t in pairs)


@pytest.fixture
def voice(world):  # noqa: F811
    """rows.jsonl, and sum.txt that a generator writes from it: the row count."""
    gen = ("import pathlib; n = str(len(open('rows.jsonl').readlines())); p = pathlib.Path('sum.txt'); "
           "p.read_text().strip() == n or p.write_text(n + '\\n')")
    policy(world, row_keys={"rows.jsonl": "id"},
           derived=[{"input": "rows.jsonl", "outputs": ["sum.txt"], "refresh": [sys.executable, "-c", gen]}])
    world["push"]("rows.jsonl", rows(("a", 1), ("b", 1)))
    world["push"]("sum.txt", "2\n")
    world["tick"]()

    def put(r, n):
        (world["live"] / "rows.jsonl").write_text(r)
        (world["live"] / "sum.txt").write_text(n)
    world["put"] = put
    world["got"] = lambda: ((world["live"] / "rows.jsonl").read_text(), (world["live"] / "sum.txt").read_text())
    return world


def test_rows_added_on_both_sides_are_all_there_and_the_number_is_recomputed(voice):
    voice["put"](rows(("a", 1), ("b", 1), ("his", 1)), "3\n")
    voice["push"]("rows.jsonl", rows(("a", 2), ("b", 1), ("main", 1)))
    voice["push"]("sum.txt", "main says 3\n")
    out = voice["tick"]()
    assert voice["behind"]() == 0, out
    assert voice["got"]() == (rows(("a", 2), ("b", 1), ("main", 1), ("his", 1)), "4\n")


def test_live_rows_that_already_hold_mains_keep_their_own_number(voice):
    """consulting on 2026-12-23: the live ledger was main's plus 6 rows."""
    # A generator that does nothing, so the number seen is the one the move left.
    policy(voice, derived=[{"input": "rows.jsonl", "outputs": ["sum.txt"], "refresh": ["true"]}])
    live = rows(("his", 1), ("b", 1), ("a", 2)), "3\n"
    voice["put"](*live)
    voice["push"]("rows.jsonl", rows(("a", 2), ("b", 1)))
    voice["push"]("sum.txt", "2 \n")
    voice["tick"]()
    assert voice["behind"]() == 0
    assert voice["got"]() == live


def test_NEGATIVE_one_row_changed_on_both_sides_is_not_decided_here(voice):
    live = rows(("a", "his"), ("b", 1))
    voice["put"](live, "2\n")
    voice["push"]("rows.jsonl", rows(("a", "main"), ("b", "main")))
    out = voice["tick"]()
    assert voice["behind"]() == 0
    assert voice["got"]()[0] == live and "rows.jsonl: his copy kept" in out


def test_rows_committed_here_and_on_main_are_all_there(voice):
    policy(voice, conflicts="settle")
    commit(voice, "rows.jsonl", rows(("a", 1), ("b", 1), ("his", 1)))
    voice["push"]("rows.jsonl", rows(("a", 1), ("b", 1), ("main", 1)))
    out = voice["tick"]()
    assert voice["behind"]() == 0, out
    assert voice["got"]() == (rows(("a", 1), ("b", 1), ("main", 1), ("his", 1)), "4\n")


def test_NEGATIVE_a_row_committed_two_ways_holds(voice):
    policy(voice, conflicts="settle")
    commit(voice, "rows.jsonl", rows(("a", "his"), ("b", 1)))
    voice["push"]("rows.jsonl", rows(("a", "main"), ("b", 1)))
    voice["tick"]()
    assert voice["behind"]() == 1


def test_NEGATIVE_a_row_he_deleted_and_main_changed_is_not_brought_back(voice):
    voice["put"](rows(("a", 1)), "1\n")
    voice["push"]("rows.jsonl", rows(("a", 1), ("b", 2)))
    out = voice["tick"]()
    assert voice["got"]()[0] == rows(("a", 1)) and "rows.jsonl: his copy kept" in out


def test_a_generator_that_fails_is_paged(voice):
    policy(voice, derived=[{"input": "rows.jsonl", "outputs": ["sum.txt"], "refresh": ["false"]}])
    voice["put"](rows(("a", 1), ("b", 1), ("his", 1)), "3\n")
    voice["push"]("rows.jsonl", rows(("a", 2), ("b", 1)))
    voice["tick"]()
    assert voice["behind"]() == 0
    page, = voice["paged"]()
    assert page.startswith("checkout-follow refresh-failed for live-derived") and "sum.txt" in page
    assert "refresh-failed 1" in voice["tick"]()  # and the tick line does not read all well


def test_a_generator_that_failed_runs_again_until_it_works(voice):
    good = json.load(open(voice["env"]["KIPI_CHECKOUT_FOLLOW_POLICY"]))["targets"]["live"]["derived"]
    policy(voice, derived=[dict(good[0], refresh=["false"])])
    voice["put"](rows(("a", 1), ("b", 1), ("his", 1)), "stale\n")
    voice["push"]("rows.jsonl", rows(("a", 2), ("b", 1)))
    voice["tick"]()
    policy(voice, derived=good)
    voice["tick"]()
    assert voice["got"]()[1] == "stale\n"  # not on every tick: it may take 5 minutes to fail
    f = Path(voice["env"]["KIPI_CHECKOUT_FOLLOW_STATE"]) / "live.files.json"
    doc = json.loads(f.read_text())
    doc["refresh"]["rows.jsonl"] -= 1000
    f.write_text(json.dumps(doc))
    out = voice["tick"]()
    assert voice["got"]()[1] == "3\n" and out.splitlines()[-1].endswith("tick: ok 1"), out


# ---- an --ff-only checkout: a file git does not track, where main adds one ------------------

RULE = "# Three patches\n\n- one\n- two\n"


@pytest.fixture
def ff(world):  # noqa: F811
    """The skeleton's row: never ahead, and no tracked change allowed."""
    git(world["live"], "push", "-q", "origin", "main")
    git(world["live"].parent / "seed", "pull", "-q", "origin", "main")
    policy(world, mode="ff", clean_required=True)
    (world["live"] / "rules").mkdir()
    return world


@pytest.mark.parametrize("mains", [RULE, "---\nRule-ID: R1\n---\n" + RULE], ids=["identical", "superset"])
def test_ff_an_untracked_file_that_main_holds_whole_takes_mains(ff, mains):
    f = ff["live"] / "rules/three.md"
    f.write_text(RULE)
    ff["push"]("rules/three.md", mains)
    out = ff["tick"]()
    assert ff["behind"]() == 0, out
    assert f.read_text() == mains
    assert git(ff["live"], "status", "--porcelain") == "" and ff["paged"]() == []
    assert copies(ff) == ([] if mains == RULE else [RULE])


@pytest.mark.parametrize("his", [RULE + "- his own\n", RULE.replace("- one\n- two", "- two\n- one")],
                         ids=["a line main lacks", "the same lines in another order"])
def test_ff_an_untracked_file_with_an_edit_of_his_holds_only_itself(ff, his):
    f = ff["live"] / "rules/three.md"
    f.write_text(his)
    ff["push"]("rules/three.md", "---\n" + RULE)
    ff["push"]("job.sh", "echo v2\n")
    out = ff["tick"]()
    assert ff["behind"]() == 0, out
    assert f.read_text() == his and (ff["live"] / "job.sh").read_text() == "echo v2\n"
    ff["push"]("job.sh", "echo v3\n")  # and it does not hold the next move either
    ff["push"]("rules/three.md", "----\n" + RULE)
    out = ff["tick"]()
    assert ff["behind"]() == 0, out
    assert f.read_text() == his and (ff["live"] / "job.sh").read_text() == "echo v3\n"
    age(ff, 25)
    ff["tick"]()
    assert "kept for live-kept" in ff["paged"]()[0] and "three.md" in ff["paged"]()[0]
    ff["push"]("rules/three.md", "---\n" + his)
    ff["tick"]()
    assert f.read_text() == "---\n" + his and git(ff["live"], "status", "--porcelain") == ""


def test_ff_a_stop_after_the_move_is_finished(ff):
    f = ff["live"] / "rules/three.md"
    f.write_text(RULE)
    ff["push"]("rules/three.md", "---\n" + RULE)
    die_at(ff, "post-merge")
    assert f.read_text() == RULE
    ff["tick"]()
    assert f.read_text() == "---\n" + RULE and not files(ff, "move")


def test_NEGATIVE_ff_a_tracked_edit_still_holds(ff):
    (ff["live"] / "notes.md").write_text("somebody writes in a run checkout\n")
    ff["push"]("job.sh", "echo v2\n")
    assert "dirty" in ff["tick"]()
    assert ff["behind"]() == 1
