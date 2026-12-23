"""Git plan step 6 (ASK-7062): checkout-follow's `merge` mode replaces follow_main.sh.

The checkouts it moves (consulting, the product and lawyer instances, brag) are always ahead of
origin/main by design: auto-commit and the fleet sync commit state onto local main. So
--ff-only refuses forever, and follow_main.sh merged them once a day, per file around
dirty files. The plan's red/green, on a fake origin and never on a live checkout:
  * a clean merge moves the tree and keeps the local commits;
  * a dirty or staged file holds only itself, and the edit is untouched (ASK-7953);
  * a committed conflict holds and pages once, and leaves no MERGE_HEAD behind.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "q-system" / ".q-system" / "scripts" / "checkout-follow.py"
GIT_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")


def _env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in GIT_ENV}
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t")
    env.update(extra)
    return env


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], env=_env(), capture_output=True,
                          text=True, check=True).stdout.strip()


@pytest.fixture
def world(tmp_path):
    """A bare origin, a live checkout ahead of it by one local state commit, a pusher."""
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True, env=_env())
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(origin), str(seed)], check=True, env=_env())
    git(seed, "checkout", "-q", "-b", "main")
    for f, body in (("job.sh", "echo v1\n"), ("notes.md", "n1\n"), ("old.json", "{}\n")):
        (seed / f).write_text(body)
    git(seed, "add", ".")
    git(seed, "commit", "-q", "-m", "v1")
    git(seed, "push", "-q", "origin", "main")
    live = tmp_path / "live"
    subprocess.run(["git", "clone", "-q", str(origin), str(live)], check=True, env=_env())
    (live / "state.json").write_text('{"n": 1}\n')  # auto-commit's state commit: ahead by 1
    git(live, "add", "state.json")
    git(live, "commit", "-q", "-m", "state")

    pages = tmp_path / "pages.log"
    notify = tmp_path / "notify.sh"
    notify.write_text(f'#!/bin/bash\nprintf "%s\\n" "$1" >> "{pages}"\n')
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"instances": [{"name": "live", "path": str(live)}]}))
    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps({"targets": {"live": {
        "mode": "merge", "upstream": "origin/main", "branch": "main", "page": True,
        "why": "fixture"}}, "default": {"mode": "hold", "why": "fixture"}}))
    env = _env(KIPI_CHECKOUT_FOLLOW_POLICY=str(policy), KIPI_INSTANCE_REGISTRY=str(registry),
               KIPI_CHECKOUT_FOLLOW_STATE=str(tmp_path / "state"), KIPI_NOTIFY=str(notify))

    def tick():
        r = subprocess.run([sys.executable, str(SCRIPT), "--only", "live"], env=env,
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout

    def push(path, body=None, msg="main"):
        if body is None:
            git(seed, "rm", "-q", path)
        else:
            (seed / path).parent.mkdir(parents=True, exist_ok=True)
            (seed / path).write_text(body)
            git(seed, "add", path)
        git(seed, "commit", "-q", "-m", msg)
        git(seed, "push", "-q", "origin", "main")

    def behind():
        git(live, "fetch", "-q", "origin")
        return int(git(live, "rev-list", "--count", "HEAD..origin/main"))

    def paged():
        return pages.read_text().splitlines() if pages.exists() else []

    return dict(live=live, tick=tick, push=push, behind=behind, paged=paged, env=env)


def test_a_clean_merge_moves_the_tree_and_keeps_local_commits(world):
    live = world["live"]
    world["push"]("job.sh", "echo v2\n")
    assert world["behind"]() == 1
    out = world["tick"]()
    assert world["behind"]() == 0, out
    assert (live / "job.sh").read_text() == "echo v2\n"
    assert (live / "state.json").exists()  # the local state commit survived: a merge, not a reset
    assert "live: ok: merged 1 commits from origin/main, now 0 behind" in out, out
    assert world["paged"]() == []
    assert not (Path(git(live, "rev-parse", "--absolute-git-dir")) / "kipi-update.run").exists()


def test_a_dirty_path_the_merge_does_not_touch_still_merges(world):
    # Control for the overlap hold: the live tree is never clean, and dirt elsewhere is his.
    live = world["live"]
    (live / "notes.md").write_text("his edit\n")
    world["push"]("job.sh", "echo v2\n")
    world["tick"]()
    assert world["behind"]() == 0
    assert (live / "notes.md").read_text() == "his edit\n"
    assert world["paged"]() == []


def test_a_dirty_overlap_holds_itself_and_not_the_other_commits(world):
    live = world["live"]
    (live / "job.sh").write_text("echo his edit\n")
    world["push"]("job.sh", "echo v2\n")
    world["push"]("notes.md", "n2\n")
    out = world["tick"]()
    assert world["behind"]() == 0, out
    assert (live / "notes.md").read_text() == "n2\n"
    assert (live / "job.sh").read_text() == "echo his edit\n"
    assert "job.sh: his copy kept" in out
    world["push"]("job.sh", "echo v3\n")
    world["tick"]()
    assert world["behind"]() == 0
    assert (live / "job.sh").read_text() == "echo his edit\n"
    assert git(live, "show", "HEAD:job.sh") == "echo v3"
    assert world["paged"]() == []


def test_an_untracked_file_the_merge_adds_is_an_overlap(world):
    live = world["live"]
    (live / "new.txt").write_text("a job wrote this\n")
    world["push"]("new.txt", "from main\n")
    world["tick"]()
    assert world["behind"]() == 0
    assert (live / "new.txt").read_text() == "a job wrote this\n"
    assert git(live, "show", "HEAD:new.txt") == "from main"


def test_a_path_main_deletes_that_the_live_tree_writes_stays_on_disk(world):
    # The old UNTRACK_KEEPS_LOCAL case: main drops a file a live job still writes.
    live = world["live"]
    (live / "old.json").write_text('{"live": true}\n')
    world["push"]("old.json", None, "untrack old.json")
    out = world["tick"]()
    assert (live / "old.json").read_text() == '{"live": true}\n'
    assert world["behind"]() == 0, out
    assert git(live, "ls-files", "old.json") == ""
    assert world["paged"]() == []


def test_a_committed_conflict_holds_and_pages_once(world):
    live = world["live"]
    (live / "job.sh").write_text("echo local\n")
    git(live, "commit", "-q", "-am", "local job edit")
    head = git(live, "rev-parse", "HEAD")
    world["push"]("job.sh", "echo v2\n")
    world["tick"]()
    world["tick"]()
    gitdir = Path(git(live, "rev-parse", "--absolute-git-dir"))
    assert not (gitdir / "MERGE_HEAD").exists()  # the preflight wrote nothing to the tree
    assert git(live, "rev-parse", "HEAD") == head
    assert git(live, "status", "--porcelain", "--untracked-files=no") == ""
    pages = world["paged"]()
    assert len(pages) == 1, pages
    assert pages[0].startswith("checkout-follow conflict for live "), pages[0]
    assert "job.sh" in pages[0]


def test_a_held_update_marker_is_busy_and_does_not_move(world):
    live = world["live"]
    common = Path(git(live, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    marker = common / "kipi-update.run"
    p = subprocess.Popen(["sleep", "30"])
    try:
        marker.write_text(f"{p.pid} {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}\n")
        world["push"]("job.sh", "echo v2\n")
        out = world["tick"]()
        assert world["behind"]() == 1
        assert "live: busy: kipi-update.sh's run marker is held" in out, out
        assert marker.read_text().split()[0] == str(p.pid)  # not released: it is not ours
    finally:
        p.kill()
    assert world["paged"]() == []


def test_a_stale_update_marker_is_replaced_and_the_merge_moves(world):
    # PR #1195 review major: a dead pid's marker made take_marker refuse forever, logging
    # "taken at the same moment" 288 times a day. A SIGKILL mid-merge leaves exactly that.
    live = world["live"]
    common = Path(git(live, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    marker = common / "kipi-update.run"
    marker.write_text("999999 2026-01-01T00:00:00Z\n")
    world["push"]("job.sh", "echo v2\n")
    out = world["tick"]()
    assert world["behind"]() == 0, out
    assert not marker.exists()
    assert world["paged"]() == []


def test_a_staged_path_elsewhere_stays_staged_and_holds_nothing(world):
    # git merge refuses on any staged path, touched or not. On 2026-12-17 one staged file in
    # consulting held 64 commits, then 147 (ASK-7953).
    live = world["live"]
    (live / "notes.md").write_text("staged by another writer\n")
    git(live, "add", "notes.md")
    world["push"]("job.sh", "echo v2\n")
    world["tick"]()
    assert world["behind"]() == 0
    assert (live / "job.sh").read_text() == "echo v2\n"
    assert git(live, "status", "--porcelain", "--untracked-files=no") == "M  notes.md"
    assert (live / "notes.md").read_text() == "staged by another writer\n"
    assert world["paged"]() == []


def test_an_ignored_file_the_merge_adds_is_an_overlap(world):
    # PR #1195 review minor: status without --ignored never saw it, and the merge
    # overwrote a job's ignored output while reporting ok.
    live = world["live"]
    (live / ".git" / "info" / "exclude").write_text("out/\n")
    (live / "out").mkdir()
    (live / "out" / "r.json").write_text('{"live": true}\n')
    world["push"]("out/r.json", '{"main": true}\n')
    world["tick"]()
    assert world["behind"]() == 0
    assert (live / "out" / "r.json").read_text() == '{"live": true}\n'


def test_ASK_7575_a_ledger_both_sides_appended_to_merges_with_every_line_once(world):
    """The consulting checkout was held on .prd-os/receipts.jsonl alone on 2026-12-21.
    Both sides created and appended the ledger; the instance has no .gitattributes."""
    live = world["live"]
    (live / ".prd-os").mkdir()
    (live / ".prd-os" / "receipts.jsonl").write_text('{"id": "local-1"}\n{"id": "local-2"}\n')
    git(live, "add", ".prd-os/receipts.jsonl")
    git(live, "commit", "-q", "-m", "local receipts")
    world["push"](".prd-os/receipts.jsonl", '{"id": "main-1"}\n')
    out = world["tick"]()
    assert world["behind"]() == 0, out
    rows = (live / ".prd-os" / "receipts.jsonl").read_text().splitlines()
    assert sorted(rows) == ['{"id": "local-1"}', '{"id": "local-2"}', '{"id": "main-1"}']
    assert git(live, "status", "--porcelain", "--untracked-files=no") == ""
    assert world["paged"]() == []


def test_ASK_7575_NEGATIVE_a_ledger_beside_a_real_conflict_still_holds(world):
    """The ledger rule resolves the ledger and nothing else: a code conflict stops the merge."""
    live = world["live"]
    head_file = live / "job.sh"
    (live / ".prd-os").mkdir()
    (live / ".prd-os" / "receipts.jsonl").write_text('{"id": "local-1"}\n')
    head_file.write_text("echo local\n")
    git(live, "add", ".prd-os/receipts.jsonl", "job.sh")
    git(live, "commit", "-q", "-m", "local receipts and code")
    head = git(live, "rev-parse", "HEAD")
    world["push"](".prd-os/receipts.jsonl", '{"id": "main-1"}\n')
    world["push"]("job.sh", "echo main\n")
    world["tick"]()
    assert git(live, "rev-parse", "HEAD") == head
    assert head_file.read_text() == "echo local\n"
    pages = world["paged"]()
    assert len(pages) == 1 and "1 path(s): job.sh" in pages[0], pages


def _skeleton(tmp_path, *versions):
    """A skeleton repo whose main held each version of job.sh in turn."""
    sk = tmp_path / "skeleton"
    subprocess.run(["git", "init", "-q", "-b", "main", str(sk)], check=True, env=_env())
    for v in versions:
        (sk / "job.sh").write_text(v)
        git(sk, "add", "job.sh")
        git(sk, "commit", "-q", "-m", "v")
    return sk


def test_ASK_7575_a_conflict_on_the_skeletons_own_bytes_keeps_them_and_merges(world, tmp_path):
    """consulting, 2026-12-21: the sync wrote the skeleton's linear-worker.sh here, a worker
    edited the same file on origin/main, and the checkout was held for it."""
    live = world["live"]
    world["env"]["KIPI_CHECKOUT_FOLLOW_SKELETON"] = str(_skeleton(tmp_path, "echo sync\n", "echo newer\n"))
    (live / "job.sh").write_text("echo sync\n")
    git(live, "commit", "-q", "-am", "chore: sync q-system from skeleton")
    world["push"]("job.sh", "echo worker\n")
    world["push"]("notes.md", "n2\n")
    out = world["tick"]()
    assert world["behind"]() == 0, out
    assert (live / "job.sh").read_text() == "echo sync\n"
    assert (live / "notes.md").read_text() == "n2\n"
    assert "kept the skeleton's version here of job.sh" in out
    assert world["paged"]() == []


def test_ASK_7575_NEGATIVE_one_edit_beside_a_skeleton_file_holds_and_names_only_itself(world, tmp_path):
    live = world["live"]
    world["env"]["KIPI_CHECKOUT_FOLLOW_SKELETON"] = str(_skeleton(tmp_path, "echo sync\n"))
    (live / "job.sh").write_text("echo sync\n")
    (live / "notes.md").write_text("his own line\n")
    git(live, "commit", "-q", "-am", "sync and a person's edit")
    head = git(live, "rev-parse", "HEAD")
    world["push"]("job.sh", "echo worker\n")
    world["push"]("notes.md", "n2\n")
    world["tick"]()
    assert git(live, "rev-parse", "HEAD") == head
    pages = world["paged"]()
    assert len(pages) == 1 and "1 path(s): notes.md." in pages[0], pages
