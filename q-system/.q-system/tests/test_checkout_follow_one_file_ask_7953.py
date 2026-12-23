"""ASK-7953: one file never holds a checkout, and no edit made there is lost.

consulting's checkout stayed behind from 2026-12-15 to 12-23 over three stacked holds, each of
them one or two files. The cases below are the real ones from that checkout, on a fake origin:
an RCA committed on both sides, a staged file whose edit was already on main, two rows ledgers
and the numbers generated from them, and an edit on the same lines main changed.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import time
from pathlib import Path

import pytest

from test_checkout_follow_merge_ask_7062 import git, world  # noqa: F401


def policy(w, **more):
    f = w["env"]["KIPI_CHECKOUT_FOLLOW_POLICY"]
    doc = json.load(open(f))
    doc["targets"]["live"].update(more)
    json.dump(doc, open(f, "w"))


def age(w, hours):
    """Make every recorded conflict and kept file `hours` older."""
    from pathlib import Path
    f = Path(w["env"]["KIPI_CHECKOUT_FOLLOW_STATE"]) / "live.files.json"
    doc = json.loads(f.read_text())
    doc["conflict"] = {p: t - hours * 3600 for p, t in doc.get("conflict", {}).items()}
    for k in doc.get("kept", {}).values():
        k["since"] -= hours * 3600
    f.write_text(json.dumps(doc))


def copies(w):
    from pathlib import Path
    d = Path(w["env"]["KIPI_CHECKOUT_FOLLOW_STATE"]) / "levelled"
    return [c.read_text() for c in d.glob("*")] if d.is_dir() else []


def commit(w, path, body):
    f = w["live"] / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(body)
    git(w["live"], "add", path)
    git(w["live"], "commit", "-q", "-m", "local")


# ---- committed conflicts ------------------------------------------------------------

def test_the_same_document_committed_on_both_sides_does_not_hold(world):
    commit(world, "docs/rca.md", "a\nb\n")
    world["push"]("docs/rca.md", "a\nb")  # the real difference: a final newline
    out = world["tick"]()
    assert world["behind"]() == 0, out
    assert world["paged"]() == []


def test_a_session_document_keeps_the_local_text(world):
    commit(world, "q-system/output/rca/x.md", "local words\n")
    world["push"]("q-system/output/rca/x.md", "other words\n")
    out = world["tick"]()
    assert world["behind"]() == 0, out
    assert (world["live"] / "q-system/output/rca/x.md").read_text() == "local words\n"


def test_a_code_conflict_holds_for_a_day_then_takes_mains_and_keeps_a_copy(world):
    commit(world, "job.sh", "echo local\n")
    world["push"]("job.sh", "echo main\n")
    world["tick"]()
    age(world, 23)
    world["tick"]()
    assert world["behind"]() == 1
    assert (world["live"] / "job.sh").read_text() == "echo local\n"
    assert "Next: checkout-follow.py takes" in world["paged"]()[0]
    age(world, 1)
    out = world["tick"]()
    assert world["behind"]() == 0, out
    assert (world["live"] / "job.sh").read_text() == "echo main\n"
    assert copies(world) == ["echo local\n"]
    commit(world, "job.sh", "echo local again\n")  # a new conflict gets its own day
    world["push"]("job.sh", "echo main again\n")
    world["tick"]()
    assert world["behind"]() == 1


def test_NEGATIVE_a_busy_tick_does_not_restart_the_day(world):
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


# ---- his uncommitted files ----------------------------------------------------------

def test_a_staged_edit_that_main_already_has_takes_mains_file(world):
    f = world["live"] / "notes.md"
    f.write_text("n1 by telegram\n")
    git(world["live"], "add", "notes.md")
    world["push"]("notes.md", "n1 by telegram\nand more\n")
    out = world["tick"]()
    assert world["behind"]() == 0, out
    assert f.read_text() == "n1 by telegram\nand more\n"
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
    world["push"]("job.sh", "echo v2\necho his\n")  # the PR the page asks for
    world["tick"]()
    assert f.read_text() == "echo v2\necho his\n"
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
    live = rows(("a", 2), ("b", 1), ("his", 1)), "3\n"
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


def test_a_generator_that_fails_is_paged(voice):
    policy(voice, derived=[{"input": "rows.jsonl", "outputs": ["sum.txt"], "refresh": ["false"]}])
    voice["put"](rows(("a", 1), ("b", 1), ("his", 1)), "3\n")
    voice["push"]("rows.jsonl", rows(("a", 2), ("b", 1)))
    voice["tick"]()
    assert voice["behind"]() == 0
    page, = voice["paged"]()
    assert page.startswith("checkout-follow refresh-failed for live-derived") and "sum.txt" in page
