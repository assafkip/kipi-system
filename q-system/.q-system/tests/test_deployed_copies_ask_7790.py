"""A launchd job's deployed script copy follows origin/main (ASK-7790).

Scar, 2026-12-21: com.kipi.disk-janitor and com.kipi.disk-janitor-floor run
~/.config/kipi/disk_janitor.py, a copy only install-disk-janitor.sh writes.
PR #1351 and PR #1354 merged janitor changes and neither ran until an agent ran
the installer by hand. These tests hold the refresh (worktree-reaper's start path)
and the check (launchd-health-check) that goes red when the refresh did not land.

Every repo, HOME and plist dir here is under tmp_path.
"""
import importlib.util
import json
import os
import subprocess
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


dc = _load("deployed_copies_t", "deployed_copies.py")
CARRIER = "com.kipi.worktree-reaper"
LABEL = "com.kipi.tool"


def _git(cwd, *args, env=None):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, env=env)


def _commit(repo, text, when):
    (repo / "tool.py").write_text(text)
    env = dict(os.environ, GIT_AUTHOR_DATE=f"@{when} +0000", GIT_COMMITTER_DATE=f"@{when} +0000",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", text.strip(), env=env)
    _git(repo, "push", "-q", "origin", "HEAD:main")


def _world(tmp_path, when=1_000_000):
    """origin + a writer clone + the carrier's pinned tree, in a fake HOME."""
    home = tmp_path / "home"
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    writer = tmp_path / "writer"
    subprocess.run(["git", "clone", "-q", str(origin), str(writer)], check=True, capture_output=True)
    man = writer / dc.MANIFEST
    man.parent.mkdir(parents=True)
    man.write_text(json.dumps({"carrier": CARRIER, "copies": [{
        "name": "tool", "labels": [LABEL], "src": "tool.py", "dst": ".config/kipi/tool.py",
        "installer": "install.sh", "dst_env": "TOOL_DST", "stale_after_s": 3600}]}))
    (writer / "install.sh").write_text('cp "$(dirname "$0")/tool.py" "$TOOL_DST"\n')
    (home / ".config/kipi").mkdir(parents=True)
    _commit(writer, "v1\n", when)
    tree = home / ".local/state/kipi/jobs" / CARRIER / "kipi-system"
    subprocess.run(["git", "clone", "-q", str(origin), str(tree)], check=True, capture_output=True)
    agents = home / "Library/LaunchAgents"
    agents.mkdir(parents=True)
    (agents / f"{LABEL}.plist").write_text("<plist/>")
    return home, writer, tree, agents


def _dst(home):
    return home / ".config/kipi/tool.py"


def test_refresh_installs_a_stale_copy_from_the_carrier_tree(tmp_path, capsys):
    home, _, tree, _ = _world(tmp_path)
    _dst(home).write_text("old\n")
    assert dc.refresh(tree, home) == 0
    assert _dst(home).read_text() == "v1\n"
    assert "refreshed tool" in capsys.readouterr().out


def test_a_refresh_that_did_not_land_is_red(tmp_path, capsys):
    home, _, tree, _ = _world(tmp_path)
    (tree / "install.sh").write_text("exit 0\n")  # an installer that wrote nothing
    _dst(home).write_text("old\n")
    assert dc.refresh(tree, home) == 1
    assert "refresh FAILED for tool" in capsys.readouterr().out


def test_refresh_never_rolls_back_from_a_tree_behind_origin_main(tmp_path):
    home, writer, tree, _ = _world(tmp_path)
    _commit(writer, "v2\n", 1_000_100)
    _git(tree, "fetch", "-q", "origin")  # the advance fetched, then was refused
    _dst(home).write_text("v2\n")
    dc.refresh(tree, home)
    assert _dst(home).read_text() == "v2\n"


def test_refresh_refuses_any_tree_but_the_carriers(tmp_path):
    home, writer, _, _ = _world(tmp_path)
    _dst(home).write_text("old\n")
    dc.refresh(writer, home)  # an agent worktree at origin/main
    assert _dst(home).read_text() == "old\n"


def test_check_is_red_past_the_window_and_green_inside_it(tmp_path):
    home, _, tree, agents = _world(tmp_path, when=1_000_000)
    _dst(home).write_text("old\n")
    assert dc.stale(tree, home, agents, now=1_000_000 + 3599) == []
    red = dc.stale(tree, home, agents, now=1_000_000 + 3601)
    assert [(lb, k) for lb, k, _ in red] == [(LABEL, "stale_copy")]
    _dst(home).write_text("v1\n")
    assert dc.stale(tree, home, agents, now=1_000_000 + 99_999) == []


def test_a_copy_that_no_job_runs_is_answered_for_by_the_carrier(tmp_path):
    """git_low_memory (ASK-7562) is run by sessions and scripts, so it names no job."""
    home, writer, _, agents = _world(tmp_path)
    man = writer / dc.MANIFEST
    row = json.loads(man.read_text())
    row["copies"][0]["labels"] = []
    man.write_text(json.dumps(row))
    _dst(home).write_text("old\n")
    assert dc.stale(writer, home, agents, now=time.time()) == []
    (agents / f"{CARRIER}.plist").write_text("<plist/>")
    assert [lb for lb, _, _ in dc.stale(writer, home, agents, now=time.time())] == [CARRIER]


def test_check_skips_a_copy_whose_job_is_not_installed(tmp_path):
    home, _, tree, agents = _world(tmp_path)
    (agents / f"{LABEL}.plist").unlink()
    assert dc.stale(tree, home, agents, now=time.time()) == []


def test_reaper_refreshes_before_it_reaps():
    reaper = _load("worktree_reaper_t", "worktree-reaper.py")
    order = []
    saved = (reaper.refresh_deployed_copies, reaper.reap_hogs, reaper.run,
             reaper.load_config, reaper.prune_plugin_rows)
    reaper.refresh_deployed_copies = lambda apply: order.append(("refresh", apply)) or 0
    reaper.reap_hogs = lambda apply: order.append(("reap", apply))
    reaper.run = lambda cfg, apply: {"failed": []}
    reaper.load_config = lambda path=None: {}
    reaper.prune_plugin_rows = lambda apply: 0
    try:
        reaper.main(["--apply"])
    finally:
        (reaper.refresh_deployed_copies, reaper.reap_hogs, reaper.run,
         reaper.load_config, reaper.prune_plugin_rows) = saved
    assert order[:2] == [("refresh", True), ("reap", True)]


def test_launchd_health_reports_stale_copies_and_an_unrunnable_check(tmp_path, monkeypatch):
    lh = _load("launchd_health_t", "launchd-health-check.py")
    monkeypatch.setattr(lh, "LAUNCH_AGENTS", tmp_path)
    monkeypatch.setattr(lh, "stale_copy_problems", lambda: [(LABEL, "stale_copy", "x")])
    assert (LABEL, "stale_copy", "x") in lh.discover_problems()
    monkeypatch.undo()

    class Broken:
        ROOT = tmp_path

        @staticmethod
        def stale(*a):
            raise OSError("boom")
    got = lh.stale_copy_problems(module=Broken)
    assert len(got) == 1 and got[0][1] == "stale_copy" and "boom" in got[0][2]
