#!/usr/bin/env python3
"""Pins worktree-reaper.py and worktree-disk-floor.py (ASK-2882).

The property that matters: a finished worktree goes, and a worktree holding
anything that is not already safe elsewhere stays. Every case builds real git
repos under tmp_path; `gh` is a stub on PATH; nothing touches a live checkout.
"""
import hashlib
import importlib.util
import json
import os
import plistlib
import shutil
import subprocess
import tarfile
import sys
import time
import types

import pytest

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")
REAPER = os.path.join(SCRIPTS, "worktree-reaper.py")
GUARD = os.path.join(SCRIPTS, "worktree-disk-floor.py")
LINEAR_CLAIM = os.path.join(SCRIPTS, "linear-claim.py")
SLUG_URL = "git@github.com:acme/widget.git"
LATER = time.time() + 86400   # every tree reads as idle for a day


def _load():
    spec = importlib.util.spec_from_file_location("worktree_reaper", REAPER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mod = _load()


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture(scope="session")
def base_repos(tmp_path_factory):
    """seed, origin.git and primary, made once. Every test gets a copy: making them took
    a third of the time of these files, and the issue runner must fit five runs."""
    return tmp_path_factory.mktemp("base")


@pytest.fixture
def env(tmp_path, monkeypatch, base_repos):
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                 "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
                 "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                 # The copies below must not meet git's background maintenance and its lock (ASK-8288).
                 "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false",
                 "GIT_CONFIG_KEY_1": "gc.auto", "GIT_CONFIG_VALUE_1": "0",
                 "KIPI_ALERT_CAPTURE": str(tmp_path / "alerts.txt"),
                 "KIPI_LANES_DIR": str(tmp_path / "lane-marks")}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("KIPI_LINEAR_CLAIMS", raising=False)
    (tmp_path / "lane-marks").mkdir()
    seed = tmp_path / "seed"
    origin = tmp_path / "origin.git"
    primary = tmp_path / "primary"
    if not (base_repos / "primary").exists():
        made = base_repos / "seed"
        subprocess.run(["git", "init", "-q", "-b", "main", str(made)], check=True)
        (made / "a.txt").write_text("a\n")
        git(made, "add", "a.txt")
        git(made, "commit", "-qm", "base")
        subprocess.run(["git", "clone", "-q", "--bare", str(made), str(base_repos / "origin.git")], check=True)
        subprocess.run(["git", "clone", "-q", str(base_repos / "origin.git"), str(base_repos / "primary")],
                       check=True)
        git(base_repos / "primary", "config", "remote.origin.url", SLUG_URL)
        git(base_repos / "primary", "config", "ssh.variant", "simple")
    for made in (seed, origin, primary):
        shutil.copytree(base_repos / made.name, made, symlinks=True)
    # origin is GitHub, and only the ssh command leads to the local bare. An insteadOf
    # would say the remote is on this machine, and such a remote holds nothing.
    ssh = tmp_path / "ssh"
    ssh.write_text(f"#!/bin/sh\nexec \"${{2%% *}}\" '{origin}'\n")
    ssh.chmod(0o755)
    git(primary, "config", "core.sshCommand", str(ssh))
    gh_bin = tmp_path / "bin"
    gh_bin.mkdir()
    prs = tmp_path / "prs.json"
    prs.write_text("[]")
    # `gh api repos/<slug>/commits/<sha>` answers from origin, as GitHub does for a PR head.
    (gh_bin / "gh").write_text(
        f"#!/bin/sh\nif [ \"$1\" = api ]; then\n  sha=${{2##*/}}\n"
        f"  git -C '{origin}' cat-file -e $sha 2>/dev/null && echo $sha && exit 0\n"
        f"  echo 'gh: No commit found for SHA (HTTP 422)' >&2; exit 1\nfi\ncat '{prs}'\n")
    (gh_bin / "gh").chmod(0o755)
    # The real lsof, asked about this test run's own processes only. Every run() lists the
    # open files of the whole machine, 0.3 s and 10,000 paths, and no other process works
    # in a fixture. That was 150 of the 208 seconds these two files took.
    lsof = shutil.which("lsof")
    if lsof:
        (gh_bin / "lsof").write_text(f'#!/bin/sh\nexec "{lsof}" -g {os.getpgrp()} "$@"\n')
        (gh_bin / "lsof").chmod(0o755)
    monkeypatch.setenv("PATH", f"{gh_bin}{os.pathsep}{os.environ['PATH']}")
    roots = tmp_path / "wt"
    roots.mkdir()
    # SCAR, PR #1348 (ASK-7790): the kept report became an every-apply-run write,
    # and DEFAULTS name the LIVE ~/.config/kipi/worktree-reaper-kept.txt. A test
    # that went through main() -> load_config() wrote three fixture trees into
    # the live report. The default is pointed at tmp here, for every test.
    monkeypatch.setitem(mod.DEFAULTS, "kept_report", str(tmp_path / "kept-default.txt"))
    monkeypatch.setitem(mod.DEFAULTS, "orphan_manifest", str(tmp_path / "orphans.jsonl"))
    monkeypatch.setitem(mod.DEFAULTS, "last_run_stamp", str(tmp_path / "last-run"))
    mod._NAMED.clear()     # pytest gives a passed test's folder name to the next one
    # One home for repos and lost folders, all under tmp; no live plist is read.
    cfg = {"repo_homes": [str(tmp_path)], "lost_homes": [str(tmp_path)], "pinned": [],
           "launch_agents": str(tmp_path / "LaunchAgents"), "min_idle_hours": 6, "alarm_below_gb": 0,
           "refuse_worktree_below_gb": 0, "orphan_manifest": str(tmp_path / "orphans.jsonl"),
           "lock_stale_days": 14, "short_wait_below_gb": 0}

    class E:
        pass

    e = E()
    e.tmp, e.primary, e.roots, e.cfg, e.prs = tmp_path, primary, roots, cfg, prs

    def make(name, merged=False):
        wt = roots / name
        git(primary, "worktree", "add", "-q", "-b", name, str(wt), "origin/main")
        (wt / f"{name}.txt").write_text(name)
        git(wt, "add", ".")
        git(wt, "commit", "-qm", name)
        if merged:
            git(wt, "push", "-q", "origin", "HEAD:main")
        return wt

    e.make = make
    return e


def test_git_keeps_no_background_lock_in_a_folder_these_tests_copy(env, tmp_path):
    """A copy is red when git's own upkeep takes its lock file away halfway (ASK-8288)."""
    subprocess.run(["git", "init", "-q", str(tmp_path / "fresh")], check=True)
    got = [subprocess.run(["git", "-C", str(tmp_path / "fresh"), "config", "--get", key], capture_output=True,
                          text=True).stdout.strip() for key in ("maintenance.auto", "gc.auto")]
    assert got == ["false", "0"]


def test_merged_clean_idle_tree_is_removed_and_its_branch_survives(env):
    wt = env.make("done", merged=True)
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)]
    assert not wt.exists()
    assert git(env.primary, "branch", "--list", "done")   # no commit was lost


def test_dry_run_removes_nothing(env):
    wt = env.make("done", merged=True)
    out = mod.run(env.cfg, apply=False, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)]
    assert wt.exists()


def test_untracked_file_keeps_a_merged_tree(env):
    wt = env.make("done", merged=True)
    (wt / "notes.md").write_text("unsaved work")
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["removed"] == []
    assert "uncommitted" in out["kept"][os.path.realpath(wt)]
    assert wt.exists()


def test_unmerged_tree_without_a_pr_is_kept(env):
    wt = env.make("wip")
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["kept"][os.path.realpath(wt)] == "not merged and no PR found"


def test_squash_merged_pr_removes_a_tree_whose_commits_are_not_on_main(env):
    wt = env.make("feat")
    env.prs.write_text(json.dumps([{"number": 7, "state": "MERGED",
                                    "headRefName": "feat", "headRefOid": "x"}]))
    _gh_serves(env, git(wt, 'rev-parse', 'HEAD'))   # GitHub has the PR's head
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)]


def test_an_open_pr_keeps_the_tree_even_beside_a_merged_one(env):
    wt = env.make("feat")
    env.prs.write_text(json.dumps([
        {"number": 7, "state": "MERGED", "headRefName": "feat", "headRefOid": "x"},
        {"number": 9, "state": "OPEN", "headRefName": "feat", "headRefOid": "y"}]))
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["kept"][os.path.realpath(wt)].startswith("PR #9 is open")


def test_recently_touched_unmerged_tree_is_kept(env):
    wt = env.make("wip")
    env.prs.write_text(json.dumps([{"number": 7, "state": "CLOSED",
                                    "headRefName": "wip", "headRefOid": "x"}]))
    _gh_serves(env, git(wt, 'rev-parse', 'HEAD'))
    out = mod.run(env.cfg, apply=True, now=time.time())
    assert mod.TOUCHED in out["kept"][os.path.realpath(wt)] and wt.exists()


def test_a_tree_already_on_main_waits_out_its_last_write(env):
    # It used to go at once, for the disk (2026-12-21). An agent that keeps working after
    # its merge then lost its tree in minutes (PR #1505 round 3), so the wait is back.
    wt = env.make("done", merged=True)
    now = time.time()
    out = mod.run(env.cfg, apply=True, now=now)
    assert mod.TOUCHED in out["kept"][os.path.realpath(wt)] and wt.exists()
    assert mod.run(env.cfg, apply=True, now=now + 7 * 3600)["removed"] == [os.path.realpath(wt)]


def test_a_squash_merged_tree_waits_out_its_last_write(env):
    wt = env.make("feat")
    env.prs.write_text(json.dumps([{"number": 7, "state": "MERGED",
                                    "headRefName": "feat", "headRefOid": "x"}]))
    _gh_serves(env, git(wt, 'rev-parse', 'HEAD'))
    now = time.time()
    out = mod.run(env.cfg, apply=True, now=now)
    assert mod.TOUCHED in out["kept"][os.path.realpath(wt)] and wt.exists()
    assert mod.run(env.cfg, apply=True, now=now + 7 * 3600)["removed"] == [os.path.realpath(wt)]


def test_recently_touched_tree_with_an_open_pr_is_kept(env):
    wt = env.make("feat")
    env.prs.write_text(json.dumps([
        {"number": 7, "state": "MERGED", "headRefName": "feat", "headRefOid": "x"},
        {"number": 9, "state": "OPEN", "headRefName": "feat", "headRefOid": "y"}]))
    out = mod.run(env.cfg, apply=True, now=time.time())
    assert os.path.realpath(wt) in out["kept"]


def test_the_status_check_does_not_make_an_idle_tree_look_touched(env):
    wt = env.make("done", merged=True)
    gitdir = git(wt, "rev-parse", "--absolute-git-dir")
    old = time.time() - 7 * 3600
    for name in ("index", "HEAD", os.path.join("logs", "HEAD")):
        os.utime(os.path.join(gitdir, name), (old, old))
    index = os.path.join(gitdir, "index")
    (wt / "done.txt").touch()   # a stat change: a plain `git status` rewrites the index
    was = os.stat(index).st_mtime_ns
    out = mod.run(env.cfg, apply=False, now=time.time() + 7 * 3600)
    assert out["removed"] == [os.path.realpath(wt)] and os.stat(index).st_mtime_ns == was
    git(wt, "status")
    assert os.stat(index).st_mtime_ns != was, "control: a plain status does rewrite it"


@pytest.mark.parametrize("machine_checkout", [
    "~/.local/state/kipi/dispatch/kipi-system",   # kipi-dispatch-pinned.sh PINNED
    "~/projects/kipi-scheduled",                  # the launchd jobs' checkout
    # ASK-7790 added /private/tmp and other roots; these job checkouts stay out.
    "~/.local/state/kipi/checkouts/consulting-sent-audit",
    "~/.local/state/chief/runtime/chief",
    "~/projects/_runners/kipi-accountant-main",
])
def test_shipped_config_pins_the_fleets_own_checkouts(machine_checkout, tmp_path, monkeypatch):
    # These are detached at origin/main, so "already on main" would remove them.
    # Until 2026-12-22 only a missing glob kept them out. The census sees every
    # tree, so the pin is written down and this holds it.
    monkeypatch.setenv("HOME", str(tmp_path))
    here = os.path.expanduser(machine_checkout)
    os.makedirs(here)
    why = mod.pinned_why(here, mod.load_config(), "")
    assert why, machine_checkout


@pytest.mark.parametrize("unused", [
    "~/.local/state/kipi/dispatch-main",       # the job reads its own tree under jobs/ now
    "~/.local/state/kipi/dispatch-checkout",
    "~/.config/kipi/pinned/client-b",
    "~/.config/kipi/writer-lane/consulting",
])
def test_a_checkout_no_job_names_is_not_pinned(unused, tmp_path, monkeypatch):
    # 2026-12-23: these patterns held two trees from August and 509 MB more that no
    # installed plist and no script names. A plist that names one still pins it.
    monkeypatch.setenv("HOME", str(tmp_path))
    here = os.path.expanduser(unused)
    os.makedirs(here)
    assert not mod.pinned_why(here, mod.load_config(), "")
    agents = tmp_path / "Library" / "LaunchAgents"
    agents.mkdir(parents=True)
    (agents / "com.kipi.x.plist").write_bytes(plistlib.dumps(
        {"Label": "com.kipi.x", "ProgramArguments": ["/bin/bash", f"{here}/run.sh"]}))
    paths, bad = mod.read_plists(mod.load_config())
    assert not bad and mod.pinned_why(here, mod.load_config(), paths) == "a launchd plist names it"


def test_locked_tree_is_kept(env):
    wt = env.make("done", merged=True)
    git(env.primary, "worktree", "lock", str(wt))
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert "locked by git worktree lock" in out["kept"][os.path.realpath(wt)]


def test_a_process_working_inside_keeps_the_tree(env):
    wt = env.make("done", merged=True)
    proc = subprocess.Popen(["sleep", "30"], cwd=str(wt))
    try:
        out = mod.run(env.cfg, apply=True, now=LATER)
    finally:
        proc.kill()
        proc.wait()
    assert out["kept"][os.path.realpath(wt)] == "a process is working in it"


def test_a_process_that_arrives_mid_pass_keeps_the_tree(env, monkeypatch):
    # PR #556 review, finding 1: the first census is empty, an agent resumes the
    # dormant tree before its turn, and only a census taken at remove time sees it.
    wt = env.make("done", merged=True)
    censuses = iter([frozenset(), mod._folder_ids([os.path.realpath(wt)])])
    monkeypatch.setattr(mod, "held_dirs", lambda: next(censuses))
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["removed"] == [] and wt.exists()
    assert "a process is working in it" in out["kept"][os.path.realpath(wt)]


def test_failed_process_census_removes_nothing(env, monkeypatch):
    wt = env.make("done", merged=True)
    monkeypatch.setattr(mod, "held_dirs", lambda: None)
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["removed"] == [] and wt.exists()


def test_a_primary_checkout_under_a_root_is_never_a_candidate(env):
    subprocess.run(["git", "clone", "-q", str(env.primary), str(env.roots / "clone")],
                   check=True)
    assert mod.candidates(env.cfg) == []


def _alarm_lines(capsys):
    return [ln for ln in capsys.readouterr().out.splitlines()
            if ln.startswith("worktree-reaper: ")]


def test_alarm_logs_and_files_no_ticket_under_the_floor(env, capsys):
    """Founder ruling 2026-12-21 (ASK-7790): "Never open a ticket on that stop".
    The 2026-12-21 log read "worktree-reaper: ALARM free=4.9GB floor=10GB" and
    filed ASK-7803 for disk that was macOS swap. The line stays; no ticket."""
    env.cfg["alarm_below_gb"] = 10**9
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["alarmed"]
    assert any(ln.startswith("worktree-reaper: ALARM free=") for ln in _alarm_lines(capsys))
    assert not (env.tmp / "alerts.txt").exists(), "the alarm filed a ticket"


def test_alarm_lists_the_kept_trees_largest_first_with_reasons(env, capsys):
    """ASK-7790: the alarm only said "see the log", so its ticket named nothing
    to free. It now carries every kept tree by size with its keep reason, and
    the full list goes to a file the ticket points at."""
    small, big = env.make("small"), env.make("big")
    (small / "notes.txt").write_text("x")
    (big / "blob.bin").write_bytes(b"\0" * (3 * 2**20))
    report = env.tmp / "kept.txt"
    env.cfg.update({"alarm_below_gb": 10**9, "kept_report": str(report)})
    mod.run(env.cfg, apply=True, now=LATER)
    line = next(ln for ln in _alarm_lines(capsys) if "Kept " in ln)
    assert "Kept 2 worktrees" in line, line
    assert line.index("wt/big (") < line.index("wt/small ("), "not largest first"
    assert f"({mod.DIRTY}" in line and f"Full list: {report}" in line
    rows = report.read_text().splitlines()[1:]
    assert [os.path.basename(r.split("\t")[1]) for r in rows] == ["big", "small"]


def test_alarm_lists_a_tree_whose_remove_failed(env, monkeypatch, capsys):
    """PR #1329 review, round 1: a failed remove still holds its disk, and
    passing only the kept list left it out of the alarm."""
    wt = env.make("done", merged=True)
    monkeypatch.setattr(mod, "remove", lambda *a, **k: (False, "git refused removal"))
    env.cfg["alarm_below_gb"] = 10**9
    out = mod.run(env.cfg, apply=True, now=LATER)
    line = next(ln for ln in _alarm_lines(capsys) if "Kept " in ln)
    assert out["failed"] and "wt/done (remove failed: git refused removal)" in line, line


def test_no_alarm_above_the_floor_or_on_a_dry_run(env, capsys):
    mod.run(env.cfg, apply=True, now=LATER)
    env.cfg["alarm_below_gb"] = 10**9
    mod.run(env.cfg, apply=False, now=LATER)
    assert not [ln for ln in _alarm_lines(capsys) if "ALARM" in ln]


def _guard(tmp_path, payload, floor):
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"refuse_worktree_below_gb": floor}))
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    r = subprocess.run([sys.executable, GUARD], input=raw, capture_output=True, text=True,
                       env={**os.environ, "KIPI_WORKTREE_REAPER_CONFIG": str(cfg)})
    assert r.returncode == 0
    return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] if r.stdout else "allow"


BASH_ADD = {"tool_name": "Bash", "tool_input": {"command": "git -C repo worktree add ../x -b y"}}


@pytest.mark.parametrize("payload,floor,want", [
    (BASH_ADD, 10**9, "deny"),
    (BASH_ADD, 0, "allow"),
    ({"tool_name": "Bash", "tool_input": {"command": "git status"}}, 10**9, "allow"),
    ({"tool_name": "Bash", "tool_input": {"command": "git worktree remove ../x"}}, 10**9, "allow"),
    ({"tool_name": "EnterWorktree", "tool_input": {}}, 10**9, "deny"),
    ({"tool_name": "EnterWorktree", "tool_input": {"name": "fix"}}, 10**9, "deny"),
    ({"tool_name": "EnterWorktree", "tool_input": {}}, 0, "allow"),
    # PR #556 review, finding 2: entering an existing tree allocates nothing.
    ({"tool_name": "EnterWorktree", "tool_input": {"path": "/x/wt"}}, 10**9, "allow"),
    ('{"broken": "git worktree add', 0, "deny"),
    ('{"broken": "git status', 10**9, "allow"),
])
def test_guard_refuses_a_new_worktree_only_under_the_floor(tmp_path, payload, floor, want):
    assert _guard(tmp_path, payload, floor) == want


def test_shipped_config_and_job_are_wired():
    cfg = mod.load_config()
    assert cfg["repo_homes"] and cfg["lost_homes"] and cfg["pinned"]
    assert cfg["refuse_worktree_below_gb"] < cfg["alarm_below_gb"]
    plist = open(os.path.join(SCRIPTS, "com.kipi.worktree-reaper.plist")).read()
    assert "scripts/worktree-reaper.py" in plist and "<string>--apply</string>" in plist
    # Both files: kipi update builds every instance's settings from the template
    # only, so a hook missing there never reaches the repos that make worktrees.
    root = os.path.join(SCRIPTS, "..", "..", "..")
    for rel in (os.path.join(".claude", "settings.json"), "settings-template.json"):
        settings = json.load(open(os.path.join(root, rel)))
        matchers = {m["matcher"] for m in settings["hooks"]["PreToolUse"]
                    if any("worktree-disk-floor.py" in h["command"] for h in m["hooks"])}
        assert {"Bash", "EnterWorktree"} <= matchers, rel


# --- ASK-4390 (disk 4.1 GB free, 2026-11-10) ----------------------------------
# A dry run kept 167 of 168 trees. 27 of those read "not merged and no PR found"
# while GitHub was unreachable, and 8 were review trees whose PR the lookup could
# not see because a later push moved the PR head off the sha they were reviewed at.


def _gh_says(env, body):
    (env.tmp / "bin" / "gh").write_text("#!/bin/sh\n" + body)


@pytest.mark.parametrize("gh_body", [
    "echo 'TLS handshake timeout' >&2\nexit 1\n",   # the 2026-11-10 outage
    "echo 'not json'\n",                            # exit 0, unreadable output
])
def test_a_failed_pr_lookup_is_its_own_keep_reason(env, capsys, gh_body):
    wt = env.make("wip")
    _gh_says(env, gh_body)
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["kept"][os.path.realpath(wt)] == "PR lookup failed"
    assert out["pr_lookup_failed"] == 1
    assert "pr_lookup_failed=1" in capsys.readouterr().out


def _review_tree(env, n, key="acme_widget", fetched=True):
    """A pr-review-agent.sh tree, review-trees/<key>__pr-<N>: detached at the head
    it reviewed, which a later push to the PR left behind, so neither the PR's
    headRefOid nor its branch name matches the tree. `fetched` puts that head on
    refs/remotes/pr/<N>, as review_worktree does (pr-review-agent.sh update-ref)."""
    root = env.tmp / "review-trees"
    root.mkdir(exist_ok=True)
    wt = root / f"{key}__pr-{n}"
    git(env.primary, "worktree", "add", "-q", "--detach", str(wt), "origin/main")
    (wt / "reviewed.txt").write_text(str(n))
    git(wt, "add", "reviewed.txt")
    git(wt, "commit", "-qm", f"head reviewed for PR {n}")
    if fetched:
        git(env.primary, "update-ref", f"refs/remotes/pr/{n}", git(wt, "rev-parse", "HEAD"))
        git(wt, "push", "-q", "origin", f"HEAD:refs/pull/{n}/head")
    return wt


def _pr(n, state):
    return {"number": n, "state": state, "headRefName": "feat", "headRefOid": "later-push"}


def test_review_tree_of_a_merged_pr_is_found_by_its_number(env):
    wt = _review_tree(env, 12)
    env.prs.write_text(json.dumps([_pr(12, "MERGED")]))
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)]
    assert not wt.exists()


@pytest.mark.parametrize("dirty", [False, True])
def test_an_idle_review_tree_of_an_open_pr_goes(salv, dirty):
    # Kept for the open PR, these filled the disk until the reviewer could not make a new
    # tree (2026-12-23). It makes this one again.
    wt = _review_tree(salv, 12)
    if dirty:
        (wt / "notes.md").write_text("unsaved work\n")
    salv.prs.write_text(json.dumps([_pr(12, "OPEN")]))
    assert mod.run(salv.cfg, apply=True, now=time.time())["removed"] == [], "it waits first"
    assert mod.run(salv.cfg, apply=True, now=LATER)["removed"] == [os.path.realpath(wt)]
    assert len(list(salv.dest.glob("tree__*"))) == dirty


@pytest.mark.parametrize("dirty", [False, True])
def test_a_live_review_lock_keeps_the_review_tree_of_an_open_pr(salv, dirty):
    wt = _review_tree(salv, 12)
    if dirty:
        (wt / "notes.md").write_text("unsaved work\n")
    salv.prs.write_text(json.dumps([_pr(12, "OPEN")]))
    (wt.parent / (wt.name + ".lock")).write_text(str(os.getpid()))
    assert os.path.realpath(wt) in mod.run(salv.cfg, apply=True, now=LATER)["kept"] and wt.exists()


@pytest.mark.parametrize("dirty", [False, True])
def test_an_idle_worker_tree_of_an_open_pr_is_kept(salv, dirty):
    wt = _dirty(salv, "feat", merged=False) if dirty else salv.make("feat")
    salv.prs.write_text(json.dumps([_pr(12, "OPEN")]))
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert "is open" in out["kept"][os.path.realpath(wt)] and wt.exists()


def test_a_work_tree_put_under_review_trees_is_kept_for_its_open_pr(salv):
    # Only review-trees/<this repo's key>__pr-<N> is a tree the reviewer makes again.
    wt = salv.make("feat")
    home = salv.tmp / "review-trees"
    home.mkdir(exist_ok=True)
    git(salv.primary, "worktree", "move", str(wt), str(home / "my-fix"))
    salv.prs.write_text(json.dumps([_pr(12, "OPEN")]))
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert "is open" in out["kept"][os.path.realpath(home / "my-fix")] and (home / "my-fix").exists()


def test_review_tree_is_kept_when_the_lookup_fails(env):
    wt = _review_tree(env, 12)
    _gh_says(env, "exit 1\n")
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["kept"][os.path.realpath(wt)] == "PR lookup failed"


def test_review_tree_named_for_another_repo_does_not_borrow_its_number(env):
    # The number in the name is only this repo's PR when the key is this repo's
    # artifact_key; acme/other's PR 12 says nothing about acme/widget's PR 12.
    wt = _review_tree(env, 12, key="acme_other")
    env.prs.write_text(json.dumps([_pr(12, "MERGED")]))
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["kept"][os.path.realpath(wt)] == "not merged and no PR found"


def test_a_live_review_lock_keeps_a_finished_review_tree(env):
    wt = _review_tree(env, 12)
    env.prs.write_text(json.dumps([_pr(12, "MERGED")]))
    (wt.parent / (wt.name + ".lock")).write_text(str(os.getpid()))
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["kept"][os.path.realpath(wt)] == "a review run holds its lock"
    assert wt.exists()


def test_a_dead_review_lock_does_not_keep_it(env):
    # release_wt_lock deletes the .lock on a clean exit, but a killed run leaves
    # it: 114 of them named a dead PID on 2026-11-10. Only a live holder counts.
    p = subprocess.Popen(["true"])
    p.wait()
    wt = _review_tree(env, 12)
    env.prs.write_text(json.dumps([_pr(12, "CLOSED")]))
    (wt.parent / (wt.name + ".lock")).write_text(str(p.pid))
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)]


@pytest.mark.parametrize("reader", ["the reaper", "the janitor"])
def test_a_lock_older_than_the_process_with_its_number_does_not_keep_it(env, reader):
    """macOS gives a number out again (ASK-7562). This test's own process stands in for the
    unrelated one: it runs, and it started after the lock was written."""
    wt = _review_tree(env, 12)
    env.prs.write_text(json.dumps([_pr(12, "MERGED")]))
    lock = wt.parent / (wt.name + ".lock")
    lock.write_text(str(os.getpid()))
    ctx = types.SimpleNamespace(pr_state=lambda slug, n: "MERGED")
    gate = lambda: mod._janitor().finished_pr_gate(ctx, str(wt))  # noqa: E731
    if reader == "the janitor":
        assert gate()[0] == "skip-lock-held"      # the lock is younger: a real holder
    os.utime(lock, (1577836800, 1577836800))
    if reader == "the janitor":
        assert gate() is None
    else:
        assert mod.run(env.cfg, apply=True, now=LATER)["removed"] == [os.path.realpath(wt)]


# --- PR #731 round 1 review -------------------------------------------------

@pytest.mark.parametrize("age_s,kept", [(0, True), (3600, False)])
def test_an_empty_review_lock_counts_only_while_fresh(env, age_s, kept):
    # Finding 2. acquire_wt_lock reads an empty lock as a claim mid-create and
    # reclaims it once it stays empty, so it must not pin a merged tree forever.
    wt = _review_tree(env, 12)
    env.prs.write_text(json.dumps([_pr(12, "MERGED")]))
    lock = wt.parent / (wt.name + ".lock")
    lock.write_text("")
    t = time.time() - age_s
    os.utime(lock, (t, t))
    out = mod.run(env.cfg, apply=True, now=LATER)
    if kept:
        assert out["kept"][os.path.realpath(wt)] == "a review run holds its lock"
    else:
        assert out["removed"] == [os.path.realpath(wt)]


def _gh_commit_api(env, api_body):
    """gh stub: `gh api ...` runs api_body, anything else prints the PR list."""
    _gh_says(env, f'if [ "$1" = api ]; then\n{api_body}\nfi\ncat \'{env.prs}\'\n')


def _gh_serves(env, *shas):
    """GitHub as it is: it serves what main holds, and these commits (a PR's head)."""
    also = " || ".join(["false", *(f'[ "$sha" = {s} ]' for s in shas)])
    _gh_commit_api(env, f"sha=${{2##*/}}\nif {also} || git -C '{env.tmp / 'origin.git'}' "
                        "merge-base --is-ancestor $sha main 2>/dev/null; then echo $sha; exit 0; fi\n"
                        "echo 'gh: No commit found for SHA (HTTP 422)' >&2\nexit 1")


def test_a_review_tree_whose_head_is_on_no_remote_ref_is_kept(env):
    # Round 1, finding 3. A detached tree has no branch ref to keep its commits,
    # so "loses no commit" needs HEAD on a remote ref, or on GitHub itself.
    wt = _review_tree(env, 12, fetched=False)
    env.prs.write_text(json.dumps([_pr(12, "MERGED")]))
    _gh_commit_api(env, "echo 'gh: No commit found for SHA (HTTP 422)' >&2\nexit 1")
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["kept"][os.path.realpath(wt)] == f"PR #12 merged; {mod.NOWHERE}: no salvage_dir"
    assert wt.exists()


def test_a_bailed_review_tree_whose_head_github_has_is_removed(env):
    # Round 2, finding 1. _wt_bail deletes refs/remotes/pr/<N> and leaves the
    # tree; its HEAD is a PR head GitHub keeps, so the remote-ref gate alone
    # would keep it forever.
    wt = _review_tree(env, 12, fetched=False)
    env.prs.write_text(json.dumps([_pr(12, "MERGED")]))
    _gh_serves(env, git(wt, 'rev-parse', 'HEAD'))
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)]


def test_a_failed_commit_lookup_keeps_the_tree_under_its_own_reason(env):
    wt = _review_tree(env, 12, fetched=False)
    env.prs.write_text(json.dumps([_pr(12, "MERGED")]))
    _gh_commit_api(env, "echo 'TLS handshake timeout' >&2\nexit 1")
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["kept"][os.path.realpath(wt)] == f"PR #12 merged; {mod.COMMIT_LOOKUP_FAILED}"


def test_a_failed_census_at_remove_time_is_not_called_a_process(env, monkeypatch):
    # Round 2, finding 2: lsof failing at the per-tree re-check read as
    # "a process is working in it" when nothing was.
    wt = env.make("done", merged=True)
    censuses = iter([frozenset(), None])
    monkeypatch.setattr(mod, "held_dirs", lambda: next(censuses))
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert "process census failed" in out["kept"][os.path.realpath(wt)]
    assert wt.exists()


def test_a_removed_review_tree_loses_no_commit(env):
    wt = _review_tree(env, 12)
    head = git(wt, "rev-parse", "HEAD")
    env.prs.write_text(json.dumps([_pr(12, "MERGED")]))
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)]
    assert git(env.primary, "for-each-ref", "--contains", head, "refs/remotes")


AGENT = os.path.join(SCRIPTS, "pr-review-agent.sh")
CLAIM = '_wt_lock_path=""; source "$1"; acquire_wt_lock "$2"; echo "$?"'


def _real_acquire_wt_lock(tmp):
    """acquire_wt_lock sliced from pr-review-agent.sh, as test-pr-review-reap-trees.sh
    slices it: the reaper must agree with the review's OWN claim code."""
    body = subprocess.run(["sed", "-n", "/^acquire_wt_lock() {/,/^}/p", AGENT],
                          check=True, capture_output=True, text=True).stdout
    assert body.startswith("acquire_wt_lock() {")
    path = tmp / "lock.sh"
    path.write_text(body)
    return path


def test_a_review_that_claims_before_the_remove_keeps_the_tree(env, monkeypatch):
    # Finding 1. A review that claimed between the verdict and `git worktree
    # remove` lost its tree. Here the REAL acquire_wt_lock claims it at that point
    # and its shell stays alive, the way a running review does.
    wt = _review_tree(env, 12)
    env.prs.write_text(json.dumps([_pr(12, "MERGED")]))
    lock_sh, rc = _real_acquire_wt_lock(env.tmp), env.tmp / "claim.rc"
    real_claim, procs = mod._claim_review_tree, []

    def review_claims_first(path):
        procs.append(subprocess.Popen(
            ["bash", "-c", CLAIM + ' > "$3"; sleep 30', "_", str(lock_sh), path, str(rc)]))
        deadline = time.time() + 20
        while not (rc.exists() and rc.read_text().strip()):
            assert time.time() < deadline, "the review's claim never finished"
            time.sleep(0.05)
        assert rc.read_text().strip() == "0"   # the review won its claim
        return real_claim(path)

    monkeypatch.setattr(mod, "_claim_review_tree", review_claims_first)
    try:
        out = mod.run(env.cfg, apply=True, now=LATER)
    finally:
        for p in procs:
            p.kill()
            p.wait()
    assert out["kept"][os.path.realpath(wt)] == "a review run holds its lock"
    assert wt.exists()


def test_a_review_arriving_after_the_reaper_claim_is_turned_away(env, monkeypatch):
    wt = _review_tree(env, 12)
    env.prs.write_text(json.dumps([_pr(12, "MERGED")]))
    lock_sh, real_remove, seen = _real_acquire_wt_lock(env.tmp), mod.remove, {}

    def late_review_then_remove(path, force=False):
        r = subprocess.run(["bash", "-c", CLAIM, "_", str(lock_sh), path],
                           capture_output=True, text=True)
        seen["rc"] = r.stdout.strip()
        return real_remove(path, force=force)

    monkeypatch.setattr(mod, "remove", late_review_then_remove)
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert seen["rc"] == "2"   # acquire_wt_lock: busy, a live holder that is not it
    assert out["removed"] == [os.path.realpath(wt)]
    assert not (wt.parent / (wt.name + ".lock")).exists()   # the reaper released it


@pytest.mark.parametrize("layout", [
    "~/projects/kipi-system/worktrees/install-x",      # <repo>/worktrees/*
    "~/projects/_worktrees/kipi-voicegate-3",          # shared _worktrees dir
    "~/projects/kipi-system-worktrees/stall-chief",    # <repo>-worktrees/*
    # ASK-7790 census, 2026-12-21: linked worktrees found where no root reached.
    "~/projects/wt/client-ask-6610",
    "~/projects/chief-ask-6979",
    "~/projects/_worktrees_chief_radar-li",
    "~/projects/chief-worktrees/ask-1",
    "~/projects/consulting/projects/client-a/.claude/worktrees/agent-a2",
    "~/projects/client-saas/projects/product/.git/kipi-recut/ask-4309-clean",
    "~/.local/state/kipi/wt-ask5768",
    "/private/tmp/chief-ask7513",
    "/private/tmp/claude-501/s/314321907541/scratchpad/chief-b44",
    "/private/tmp/claude-501/s/314321907541/chief-main",
    "/private/var/folders/th/ty0kb7r56d/T/opencode/ask7467-base",
])
def test_no_layout_agents_cut_trees_in_is_pinned(layout):
    # ASK-7790: this list was once the roots' own test. The census needs no layout;
    # what must hold is that the pin list never swallows an agent's tree.
    assert mod.pinned_why(os.path.expanduser(layout), mod.load_config(), "") is None


# ---- Salvage (ASK-6174) ----------------------------------------------------------
# The 2026-12-01 sweep salvaged dirty trees once; three days later 13 were back
# (5.5 GB). These pin the repeating version: work is saved and proven before a
# tree goes, and every doubt keeps the tree. The second volume is a tmp dir that
# the fixture reports as another device; one test runs the real device check.

@pytest.fixture
def salv(env, monkeypatch):
    dest = env.tmp / "storage"
    dest.mkdir()
    real = mod._device
    monkeypatch.setattr(mod, "_device",
                        lambda p: -1 if os.path.realpath(p).startswith(str(dest)) else real(p))
    env.cfg.update({"salvage_dir": str(dest), "salvage_idle_hours": 12,
                    "salvage_exclude": []})
    env.dest = dest
    return env


def _dirty(env, name, merged=True):
    wt = env.make(name, merged=merged)
    (wt / "notes.md").write_text("unsaved work\n")
    (wt / "a.txt").write_text("edited\n")
    return wt


def _rows(folder):
    return [json.loads(x) for x in (folder / mod.SALVAGE_LOG).read_text().splitlines()]


def test_a_merged_tree_waits_the_shorter_clock(salv):
    # ASK-7562: a merged tree waits min_idle_hours, not salvage_idle_hours.
    salv.cfg.update(salvage_idle_hours=2, min_idle_hours=1)
    wt = salv.make("done")
    salv.prs.write_text(json.dumps([{**_pr(7, "MERGED"), "headRefName": "done"}]))
    now = time.time()
    assert mod.TOUCHED in mod.run(salv.cfg, apply=True, now=now + 1800)["kept"][os.path.realpath(wt)]
    assert mod.run(salv.cfg, apply=True, now=now + 5400)["removed"] == [os.path.realpath(wt)]


def _files(row):
    """{name: text} of the archive one salvage row names."""
    with tarfile.open(row["files_tar"]) as fh:
        return {m.name: fh.extractfile(m).read().decode() for m in fh if m.isfile()}


def _ahead(env, name):
    """A dirty tree whose commit is on no remote, so its save has a bundle too."""
    return _dirty(env, name, merged=False)


def test_dirty_idle_tree_is_saved_then_removed_and_restores_in_a_fresh_clone(salv):
    wt = _ahead(salv, "dirty")
    (wt / "seed.txt").write_text("tracked, then deleted\n")
    git(wt, "add", "seed.txt")
    git(wt, "commit", "-qm", "second")
    (wt / "seed.txt").unlink()
    want = {p.name: p.read_text() for p in wt.iterdir() if p.name != ".git"}
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)] and not wt.exists()
    row = _rows(salv.dest)[-1]
    # The save alone, against a fresh clone of origin, gives the whole tree back.
    fresh = salv.tmp / "fresh"
    subprocess.run(["git", "clone", "-q", str(salv.tmp / "origin.git"), str(fresh)], check=True)
    git(fresh, "fetch", "-q", row["bundle"], f"{row['ref']}:{row['ref']}")
    git(fresh, "checkout", "-q", row["commit"])
    subprocess.run(["tar", "-xzf", row["files_tar"], "-C", str(fresh)], check=True)
    for name in row["deleted"]:
        (fresh / name).unlink()
    assert {p.name: p.read_text() for p in fresh.iterdir() if p.name != ".git"} == want


def test_clean_unpushed_tree_with_no_pr_is_bundled_then_removed(salv):
    wt = salv.make("lonely")   # committed, never pushed, no PR
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)]
    row = _rows(salv.dest)[-1]
    assert row["bundle"] and git(salv.primary, "show", f"{row['ref']}:lonely.txt") == "lonely"


def test_salvage_is_off_without_a_salvage_dir(salv):
    wt = _dirty(salv, "dirty")
    del salv.cfg["salvage_dir"]
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert out["kept"][os.path.realpath(wt)] == mod.DIRTY and wt.exists()


def test_a_keep_that_is_not_dirty_or_unpushed_is_never_salvaged(salv):
    wt = salv.make("live")
    git(salv.primary, "worktree", "lock", str(wt))
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert "locked by git worktree lock" in out["kept"][os.path.realpath(wt)]


def test_excluded_tree_is_kept(salv):
    wt = _dirty(salv, "chief-x")
    salv.cfg["salvage_exclude"] = [str(salv.roots / "chief*")]
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert "excluded" in out["kept"][os.path.realpath(wt)] and wt.exists()


def test_locked_dirty_tree_is_kept(salv):
    wt = _dirty(salv, "dirty")
    git(salv.primary, "worktree", "lock", str(wt))
    out = mod.run(salv.cfg, apply=True, now=LATER)
    # ASK-7790: a git worktree lock is reported as its own keep, never "in use".
    assert "locked by git worktree lock" in out["kept"][os.path.realpath(wt)] and wt.exists()


def test_recently_edited_file_keeps_the_tree_even_when_git_is_idle(salv):
    wt = _dirty(salv, "dirty")
    gitdir = git(wt, "rev-parse", "--absolute-git-dir")
    old = time.time() - 3 * 86400
    for name in ("index", "HEAD", os.path.join("logs", "HEAD")):
        os.utime(os.path.join(gitdir, name), (old, old))
    out = mod.run(salv.cfg, apply=True, now=time.time())   # notes.md written just now
    assert mod.TOUCHED in out["kept"][os.path.realpath(wt)] and wt.exists()


def test_open_pr_keeps_a_dirty_tree(salv):
    wt = _dirty(salv, "dirty", merged=False)
    salv.prs.write_text(json.dumps([{"number": 988, "state": "OPEN", "headRefName": "dirty",
                                     "headRefOid": "x"}]))
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert "PR for it is open" in out["kept"][os.path.realpath(wt)] and wt.exists()


def test_unmounted_salvage_dir_keeps_the_tree(salv):
    wt = _dirty(salv, "dirty")
    salv.cfg["salvage_dir"] = str(salv.tmp / "Volumes" / "Storage")   # not there
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert "not mounted" in out["kept"][os.path.realpath(wt)] and wt.exists()
    assert not (salv.tmp / "Volumes").exists()   # never created on the internal disk


def test_salvage_dir_on_the_same_disk_keeps_the_tree(salv, monkeypatch):
    monkeypatch.setattr(mod, "_device", lambda p: os.stat(p).st_dev)   # the real check
    wt = _dirty(salv, "dirty")
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert "same disk" in out["kept"][os.path.realpath(wt)] and wt.exists()


def test_a_write_during_salvage_keeps_the_tree(salv, monkeypatch):
    wt = _dirty(salv, "dirty")
    real = mod._save_files

    def racing(*a):
        tar = real(*a)
        (wt / "late.md").write_text("an agent came back")
        return tar

    monkeypatch.setattr(mod, "_save_files", racing)
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert "changed during salvage" in out["kept"][os.path.realpath(wt)]
    assert (wt / "late.md").exists()


def _cut_bundles_short(monkeypatch):
    """git writes the bundle and says so, and its first line is not all on the disk."""
    real = mod._git_bytes

    def cut(cwd, *args, **kw):
        out = real(cwd, *args, **kw)
        if args[:2] == ("bundle", "create"):
            os.truncate(args[3], 10)
        return out
    monkeypatch.setattr(mod, "_git_bytes", cut)


def test_shipped_salvage_dir_is_never_the_protected_archive(monkeypatch):
    # The real name is a client name and this repo is public (ASK-7012), so the
    # refusal is proven on a fixture digest, and the shipped config is checked
    # through the same predicate the reaper uses.
    cfg = mod.load_config()
    assert cfg["salvage_dir"] and not mod._in_protected_archive(cfg["salvage_dir"])
    fixture = "fixture-arch1"
    monkeypatch.setattr(mod, "PROTECTED_ARCHIVE_SHA256",
                        hashlib.sha256(fixture.encode()).hexdigest())
    monkeypatch.setattr(mod, "PROTECTED_ARCHIVE_LEN", len(fixture))
    dest, why = mod._salvage_target({"salvage_dir": "/Volumes/Storage/Fixture-Arch1/x"}, "/")
    assert dest is None and "protected archive" in why
    assert not mod._in_protected_archive("/Volumes/Storage/other/x")


def test_a_bundle_that_fails_verify_keeps_the_tree(salv, monkeypatch):
    wt = _ahead(salv, "dirty")
    _cut_bundles_short(monkeypatch)
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert "git bundle exit" in out["kept"][os.path.realpath(wt)] and wt.exists()


# ---- Salvage, PR #992 review round 1 findings ------------------------------------

def _salvage_refs(env):
    return git(env.primary, "for-each-ref", "--format=%(refname)", "refs/kipi-salvage/")


def test_same_basename_in_two_roots_gets_two_copies(salv):
    # blocker 1: one name for both trees overwrote the first tree's only copies.
    other = salv.tmp / "wt2"
    other.mkdir()
    a = _ahead(salv, "dirty")
    b = other / "dirty"
    git(salv.primary, "worktree", "add", "-q", "-b", "dirty2", str(b), "origin/main")
    git(b, "commit", "-q", "--allow-empty", "-m", "second tree's commit")
    (b / "notes.md").write_text("second tree's work\n")
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert sorted(out["removed"]) == sorted([os.path.realpath(a), os.path.realpath(b)])
    rows = _rows(salv.dest)
    assert len({r["ref"] for r in rows}) == 2 and len({r["files_tar"] for r in rows}) == 2
    assert {_files(r)["notes.md"] for r in rows} == {"unsaved work\n", "second tree's work\n"}


def _save_name(wt):
    tag = mod.hashlib.sha1(os.path.realpath(wt).encode()).hexdigest()[:8]
    return f"{wt.name}-{tag}-{git(wt, 'rev-parse', 'HEAD')}"


def test_an_existing_bundle_file_is_never_overwritten(salv):
    wt = _ahead(salv, "dirty")
    old = salv.dest / f"primary__{_save_name(wt)}.bundle"
    old.write_text("an earlier copy")
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert os.path.realpath(wt) in out["kept"] and wt.exists()
    assert old.read_text() == "an earlier copy"


def test_a_save_that_is_there_already_is_used_again(salv, monkeypatch):
    # A remove that fails every two hours must not write a new copy every two hours.
    wt = _ahead(salv, "dirty")
    monkeypatch.setattr(mod, "remove", lambda *a, **k: (False, "error: busy"))
    for _ in range(2):
        assert mod.run(salv.cfg, apply=True, now=LATER)["failed"] == [os.path.realpath(wt)]
    assert len(list(salv.dest.glob("*.bundle"))) == 1 and len(_salvage_refs(salv).split()) == 1
    assert len(list(salv.dest.glob("tree__*.tar.gz"))) == 1


def test_a_tree_with_a_git_repo_inside_is_kept_and_reported(salv):
    # A tar of the inner repo used to let the tree go. Its commits, stashes and submodules
    # are states this tree's git does not report, so the tree stays (PR #1505 round 3).
    wt = _dirty(salv, "dirty")
    subprocess.run(["git", "init", "-q", str(wt / "inner")], check=True)
    out = mod.run(salv.cfg, apply=True, now=LATER)
    why = out["kept"][os.path.realpath(wt)]
    assert mod.INNER_REPO in why and mod.keep_exit(why) is None and wt.exists()
    assert list(salv.dest.iterdir()) == []


def test_an_exception_in_one_salvage_does_not_end_the_pass(salv, monkeypatch):
    # major 3: it escaped, and the summary line and the disk alarm never ran.
    wt = _dirty(salv, "dirty")

    def boom(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(mod, "save_and_remove", boom)
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert out["failed"] == [os.path.realpath(wt)] and "free_gb" in out


def test_a_save_that_cannot_be_recorded_keeps_the_tree(salv):
    # The row is what says where the save is and which files were deleted.
    wt = _dirty(salv, "dirty")
    (salv.dest / mod.SALVAGE_LOG).mkdir()
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert wt.exists() and mod.SALVAGE_LOG in out["kept"][os.path.realpath(wt)] and out["blind"]


def test_dry_run_does_not_promise_a_salvage_apply_would_refuse(salv):
    # minor 1: the dry run said "removed" for a tree whose target was missing.
    wt = _dirty(salv, "dirty")
    salv.cfg["salvage_dir"] = str(salv.tmp / "gone")
    out = mod.run(salv.cfg, apply=False, now=LATER)
    assert out["removed"] == [] and "does not exist" in out["kept"][os.path.realpath(wt)]


# ---- Salvage, PR #992 review round 2 findings ------------------------------------

def test_a_bundle_timeout_leaves_no_half_bundle(salv, monkeypatch):
    # round 2 major: the timeout escaped before the cleanup ran.
    wt = _ahead(salv, "dirty")
    real = mod.subprocess.run

    def slow(cmd, **kw):
        if "bundle" in cmd and "create" in cmd:
            real(cmd, **kw)   # the file is on disk, as in a real timeout
            raise subprocess.TimeoutExpired(cmd, 600)
        return real(cmd, **kw)

    monkeypatch.setattr(mod.subprocess, "run", slow)
    out = mod.run(salv.cfg, apply=True, now=LATER)
    monkeypatch.undo()
    assert "timed out" in out["kept"][os.path.realpath(wt)] and wt.exists()
    assert list(salv.dest.iterdir()) == []


# ---- Salvage under launchd: probe and internal fallback (ASK-6433) ---------------
# 2026-12-04 every bundle write to /Volumes/Storage blocked in open() for 600s
# under launchd (TCC). A FIFO at the probe path blocks open() for write the same
# way: a real hang, killed by the real timeout, no stubbed probe.

@pytest.fixture
def blocked(salv, monkeypatch):
    os.mkfifo(salv.dest / mod.PROBE_NAME)
    monkeypatch.setattr(mod, "PROBE_TIMEOUT_S", 1)
    salv.fb = salv.tmp / "fallback"
    salv.cfg.update({"salvage_fallback_dir": str(salv.fb)})
    return salv


def test_a_hung_storage_write_falls_back_inside_the_probe_timeout(blocked):
    wt = _ahead(blocked, "dirty")
    t0 = time.monotonic()
    out = mod.run(blocked.cfg, apply=True, now=LATER)
    assert time.monotonic() - t0 < 30 and out["removed"] == [os.path.realpath(wt)]
    row = _rows(blocked.fb)[-1]
    assert row["target"] == "fallback" and row["bundle"].startswith(str(blocked.fb))
    assert not list(blocked.dest.glob("*.bundle"))
    assert not (blocked.dest / mod.SALVAGE_LOG).exists()


def test_a_hung_storage_write_without_a_fallback_keeps_the_tree(blocked):
    wt = _dirty(blocked, "dirty")
    del blocked.cfg["salvage_fallback_dir"]
    out = mod.run(blocked.cfg, apply=True, now=LATER)
    assert "probe write timed out" in out["kept"][os.path.realpath(wt)] and wt.exists()


def test_the_next_run_goes_back_to_storage_once_the_write_works(blocked):
    # A TCC grant needs no config edit: every run probes again.
    _dirty(blocked, "dirty")
    mod.run(blocked.cfg, apply=True, now=LATER)
    (blocked.dest / mod.PROBE_NAME).unlink()   # the grant: writes go through now
    _dirty(blocked, "later")
    mod.run(blocked.cfg, apply=True, now=LATER)
    row = _rows(blocked.dest)[-1]
    assert row["target"] == "storage" and row["files_tar"].startswith(str(blocked.dest))


# ---- PR #997 review round 1 findings ---------------------------------------------

def test_a_refused_storage_write_falls_back(salv, monkeypatch, capsys):
    # The production form, measured under launchd 2026-12-04: EPERM at once, no hang.
    salv.dest.chmod(0o500)
    monkeypatch.setitem(salv.cfg, "salvage_fallback_dir", str(salv.tmp / "fallback"))
    wt = _dirty(salv, "dirty")
    try:
        out = mod.run(salv.cfg, apply=True, now=LATER)
    finally:
        salv.dest.chmod(0o700)
    assert out["removed"] == [os.path.realpath(wt)]
    assert "NOT writable: probe write failed" in capsys.readouterr().out


def test_a_fallback_that_cannot_be_written_keeps_the_tree_and_the_run_is_red(blocked):
    blocked.fb.mkdir()
    blocked.fb.chmod(0o000)
    wt = _dirty(blocked, "dirty")
    try:
        out = mod.run(blocked.cfg, apply=True, now=LATER)
    finally:
        blocked.fb.chmod(0o700)
    assert mod.NOWHERE in out["kept"][os.path.realpath(wt)] and wt.exists() and out["blind"]


def test_an_os_error_making_the_fallback_leaves_no_orphan_ref(blocked, monkeypatch):
    wt = _dirty(blocked, "dirty")

    def no_mkdir(*a, **kw):
        raise PermissionError("read-only")

    monkeypatch.setattr(mod.os, "makedirs", no_mkdir)
    out = mod.run(blocked.cfg, apply=True, now=LATER)
    assert "read-only" in out["kept"][os.path.realpath(wt)] and wt.exists()
    assert not _salvage_refs(blocked)


# ---- Run litter (ASK-7128) -------------------------------------------------------
# SCAR, measured 2026-12-15 ~02:30Z: the reaper removed 1 tree and kept 40, 24 of
# them as DIRTY, some from 2026-11-10. Nearly every one of those 24 held only files
# a finished run wrote into the checkout -- a month stamp, a blocked-capability
# marker, a scratch .pr-body file -- so a merged run left a tree that looked dirty
# forever and the disk floor alert kept firing (ASK-7043, ASK-7045, ASK-7055).

def _litter_cfg(env, *globs):
    env.cfg["litter_paths"] = list(globs) or list(mod.DEFAULTS["litter_paths"])
    return env.cfg


def test_merged_tree_holding_only_the_sycophancy_stamp_is_removed(salv):
    env = salv
    # The DoR's check that can fail. Red before ASK-7128.
    wt = env.make("done", merged=True)
    (wt / "q-system" / "memory").mkdir(parents=True)
    (wt / "q-system" / "memory" / ".sycophancy-monthly-stamp").write_text("2026-12")
    out = mod.run(_litter_cfg(env), apply=True, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)], out["kept"]
    assert not wt.exists()
    assert git(env.primary, "branch", "--list", "done")   # no commit was lost


def test_a_changed_py_file_still_keeps_a_merged_tree(env):
    """The other half: litter never widens into real work."""
    wt = env.make("done", merged=True)
    (wt / "tool.py").write_text("print(1)\n")
    out = mod.run(_litter_cfg(env), apply=True, now=LATER)
    assert out["removed"] == []
    assert out["kept"][os.path.realpath(wt)] == mod.DIRTY
    assert wt.exists()


def test_litter_beside_real_work_keeps_the_tree(env):
    wt = env.make("done", merged=True)
    (wt / ".sana-blocked-capability").write_text("no gh")
    (wt / "tool.py").write_text("print(1)\n")
    out = mod.run(_litter_cfg(env), apply=True, now=LATER)
    assert out["kept"][os.path.realpath(wt)] == mod.DIRTY and wt.exists()


def test_litter_in_a_modified_tracked_file_is_removed_too(salv):
    env = salv   # a tracked litter path reads as ` M`, not `??`; both are run litter
    wt = env.make("done", merged=True)
    stamp = wt / "stamp.txt"
    stamp.write_text("first\n")
    git(wt, "add", "stamp.txt")
    git(wt, "commit", "-qm", "stamp")
    git(wt, "push", "-q", "origin", "HEAD:main")
    stamp.write_text("second\n")
    out = mod.run(_litter_cfg(env, "stamp.txt"), apply=True, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)], out["kept"]


def test_a_merged_tree_holding_only_a_round_cap_rca_is_kept(env):
    """PR #1220 finding 1. An RCA is the record of why three rounds failed, and
    .gitignore 39-46 un-ignores q-system/output/rca/*.md for exactly that reason.
    Round 1 of this PR listed it as litter, so a merged RCA-only tree was removed
    with --force AND skipped the salvage branch, destroying the postmortem. It must
    read DIRTY: that keeps the tree, and salvage_verdict/_snapshot (`git add -A`)
    put the file in the bundle if the tree is later salvaged. Either way it lives."""
    wt = env.make("done", merged=True)
    rca = wt / "q-system" / "output" / "rca" / "rca-ask-401-round-cap-2026-11-10.md"
    rca.parent.mkdir(parents=True)
    rca.write_text("# why three rounds failed\n")
    out = mod.run(_litter_cfg(env), apply=True, now=LATER)
    assert out["removed"] == [], out["removed"]
    assert out["kept"][os.path.realpath(wt)] == mod.DIRTY
    assert rca.read_text() == "# why three rounds failed\n"


def test_an_unmerged_litter_only_tree_is_still_kept(env):
    """Litter clears the dirty gate; it never decides merged-ness (DoR outcome 3)."""
    wt = env.make("wip")
    (wt / ".sana-needs-scope").write_text("unbounded")
    out = mod.run(_litter_cfg(env), apply=True, now=LATER)
    assert out["kept"][os.path.realpath(wt)] == mod.NO_PR and wt.exists()


def test_no_litter_config_keeps_every_dirty_tree_as_before(env):
    wt = env.make("done", merged=True)
    (wt / ".sana-needs-scope").write_text("unbounded")
    env.cfg["litter_paths"] = []
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["kept"][os.path.realpath(wt)] == mod.DIRTY and wt.exists()


def test_a_quoted_unreadable_status_path_is_never_read_as_litter(env):
    """core.quotePath wraps a non-ASCII name in quotes; fail closed, keep the tree."""
    assert mod._status_paths(' M "q-system/memory/\\303\\251.txt"\n') is None
    assert mod._status_paths(" M a.txt\nR  old.py -> new.py\n") == ["a.txt", "new.py"]


def test_the_shipped_config_litter_list_covers_the_measured_paths(env):
    """Pins the 2026-12-15 census: each measured path is litter, each real one is not."""
    pats = mod.DEFAULTS["litter_paths"]
    for p in ("q-system/memory/.sycophancy-monthly-stamp", ".active-case",
              "q-investigate/memory/investigation-state.md",
              ".sana-blocked-capability", ".sana-blocked-capability.probe",
              ".sana-needs-scope", ".codex-blocked-capability",
              ".pr-body-ask-7128.md", ".fetch-issue.py"):
        assert mod._all_litter([p], {"litter_paths": pats}), p
    for p in ("chief/launchd.py", "pyproject.toml", "tests/test_triage_rails_mutation.py",
              "q-system/output/rca/rca-conclusions-before-evidence-2026-07-28.md",
              # PR #1220 finding 1: EVERY RCA is a record, round-cap ones included.
              "q-system/output/rca/rca-ask-401-round-cap-2026-11-10.md",
              "q-system/.q-system/scripts/worktree-reaper.py"):
        assert not mod._all_litter([p], {"litter_paths": pats}), p


# ---- ASK-7790: sparse trees, snapshot retries, planned vs done ---------------------
# 2026-12-20: a dry run listed 13 salvageable trees; --apply removed 1. Every one of
# the 13 was a sparse checkout. The snapshot built a throwaway index with
# `read-tree HEAD`, which carries no skip-worktree bits, then `git add -A` refused
# the untracked files outside the sparse definition (exit 1, stderr discarded).
# The run printed "kept", exited 0, and the job looked green.

def _sparse_dirty(env, name):
    wt = env.make(name, merged=True)
    (wt / "in").mkdir()
    (wt / "out").mkdir()
    (wt / "in" / "keep.md").write_text("in\n")
    (wt / "out" / "tracked.md").write_text("tracked outside the cone\n")
    git(wt, "add", ".")
    git(wt, "commit", "-qm", "dirs")
    git(wt, "push", "-q", "origin", "HEAD:main")
    git(wt, "sparse-checkout", "set", "--no-cone", "/*", "!/out/")
    assert not (wt / "out" / "tracked.md").exists()
    (wt / "out").mkdir(exist_ok=True)
    (wt / "out" / "new.md").write_text("untracked work outside the cone\n")
    (wt / "in" / "keep.md").write_text("edited\n")
    return wt


def test_a_sparse_tree_is_salvaged_with_nothing_lost(salv):
    wt = _sparse_dirty(salv, "sparse")
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)], out["kept"]
    row = _rows(salv.dest)[-1]
    assert _files(row) == {"out/new.md": "untracked work outside the cone\n", "in/keep.md": "edited\n"}
    # The skip-worktree file is absent on disk but is NOT a deletion.
    assert row["deleted"] == []
    assert git(salv.primary, "show", f"{row['commit']}:out/tracked.md") == "tracked outside the cone"


def test_main_is_red_when_done_falls_well_short_of_planned(salv, monkeypatch, tmp_path):
    for n in ("a1", "a2", "a3"):
        _dirty(salv, n)

    def nope(*_a):
        raise mod.Keep("nope")
    monkeypatch.setattr(mod, "_save_files", nope)
    monkeypatch.setattr(mod, "reap_hogs", lambda apply: 0)
    monkeypatch.setattr(mod, "prune_plugin_rows", lambda apply: 0)
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps(salv.cfg))
    monkeypatch.setattr(mod.time, "time", lambda: LATER)
    assert mod.main(["--apply", "--config", str(cfg)]) == 1


def test_the_probe_line_names_where_bundles_go_instead(salv, monkeypatch, capsys):
    _dirty(salv, "dirty")
    fb = salv.tmp / "fallback"
    salv.cfg["salvage_fallback_dir"] = str(fb)
    monkeypatch.setattr(mod, "_probe_writable", lambda d, timeout=None: (False, "probe write failed (PermissionError)"))
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert len(out["removed"]) == 1
    assert f"bundles go to salvage_fallback_dir {os.path.realpath(fb)}" in capsys.readouterr().out


# ---- No tree is kept forever (ASK-7790) --------------------------------------------
# Founder, 2026-12-21, verbatim: "I don't think any work tree anywhere should be
# untouched forever." And: "Shouldn't they just close once the ticket is closed?"


def _ticket_tree(env, name, **kw):
    wt = env.make(name, **kw)
    gitdir = git(wt, "rev-parse", "--absolute-git-dir")
    now = time.time()
    for f in ("index", "HEAD", os.path.join("logs", "HEAD")):
        os.utime(os.path.join(gitdir, f), (now, now))   # touched just now
    return wt


def _tickets(monkeypatch, answer, seen=None):
    def fake(team, nums):
        if seen is not None:
            seen.append((team, list(nums)))
        return answer if not callable(answer) else answer(nums)
    monkeypatch.setattr(mod, "ticket_states", fake)


def test_a_closed_ticket_shortens_the_wait_and_never_ends_it(salv, monkeypatch):
    # An agent can close its ticket and go on writing (PR #1505 round 3).
    clean = _ticket_tree(salv, "ask-101")                       # committed, unpushed
    dirty = _ticket_tree(salv, "sana-ask-102", merged=True)
    (dirty / "notes.md").write_text("unsaved\n")
    other = _ticket_tree(salv, "ask-103")
    salv.cfg["ticket_team"] = "ASK"
    seen = []
    _tickets(monkeypatch, {101: True, 102: True, 103: False}, seen)
    now = time.time()
    out = mod.run(salv.cfg, apply=True, now=now)
    assert out["removed"] == [] and all(mod.TOUCHED in why for why in out["kept"].values()), out
    assert seen == [("ASK", [101, 102, 103])]
    out = mod.run(salv.cfg, apply=True, now=now + 7 * 3600)     # min_idle_hours 6, salvage 12
    assert sorted(out["removed"]) == sorted([os.path.realpath(clean), os.path.realpath(dirty)]), out
    assert list(out["kept"]) == [os.path.realpath(other)]
    done = {r["tree"]: r for r in _rows(salv.dest) if r["removed"]}
    assert git(salv.primary, "show", f"{done[os.path.realpath(clean)]['ref']}:ask-101.txt") == "ask-101"


def test_the_ticket_number_can_come_from_the_branch(salv):
    wt = salv.tmp / "wt" / "lane-x"
    git(salv.primary, "worktree", "add", "-q", "-b", "sana/ask-7001", str(wt), "origin/main")
    assert mod.ticket_num(str(wt)) == 7001
    assert mod.ticket_num(str(salv.tmp / "wt" / "kipi-wt-ask7845")) == 7845
    assert mod.ticket_num(str(salv.tmp / "wt" / "task-12")) is None


def test_an_open_ticket_keeps_the_idle_wait(salv, monkeypatch):
    wt = _ticket_tree(salv, "ask-103")
    salv.cfg["ticket_team"] = "ASK"
    _tickets(monkeypatch, {103: False})
    out = mod.run(salv.cfg, apply=True, now=time.time())
    assert mod.TOUCHED in out["kept"][os.path.realpath(wt)] and wt.exists()


def test_a_failed_ticket_lookup_keeps_the_tree(salv, monkeypatch):
    wt = _ticket_tree(salv, "ask-104")
    salv.cfg["ticket_team"] = "ASK"
    _tickets(monkeypatch, None)
    out = mod.run(salv.cfg, apply=True, now=time.time())
    assert mod.TOUCHED in out["kept"][os.path.realpath(wt)] and wt.exists()


def test_a_closed_ticket_with_an_open_pr_keeps_the_tree(salv, monkeypatch):
    wt = _ticket_tree(salv, "ask-105")
    salv.prs.write_text(json.dumps([{"number": 77, "state": "OPEN", "headRefName": "ask-105",
                                     "headRefOid": "x"}]))
    salv.cfg["ticket_team"] = "ASK"
    _tickets(monkeypatch, {105: True})
    out = mod.run(salv.cfg, apply=True, now=time.time())
    assert "is open" in out["kept"][os.path.realpath(wt)] and wt.exists()


def test_a_closed_ticket_tree_a_process_is_in_is_kept(salv, monkeypatch):
    wt = _ticket_tree(salv, "ask-106")
    salv.cfg["ticket_team"] = "ASK"
    _tickets(monkeypatch, {106: True})
    monkeypatch.setattr(mod, "held_dirs", lambda: mod._folder_ids([os.path.realpath(wt)]))
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert "a process is working in it" in out["kept"][os.path.realpath(wt)] and wt.exists()


def test_no_ticket_team_means_no_lookup(salv, monkeypatch):
    _ticket_tree(salv, "ask-107")
    seen = []
    _tickets(monkeypatch, {}, seen)
    mod.run(salv.cfg, apply=True, now=time.time())
    assert seen == []


def test_the_shipped_config_holds_the_ruling():
    cfg = mod.load_config()
    assert cfg["salvage_exclude"] == []
    assert cfg["ticket_team"] == "ASK"
    raw = open(mod.DEFAULT_CONFIG).read()
    assert "I don't think any work tree anywhere should be untouched forever." in raw


def test_a_local_only_detached_review_tree_is_salvaged(salv):
    wt = _review_tree(salv, 12, fetched=False)
    salv.prs.write_text(json.dumps([_pr(12, "MERGED")]))
    _gh_commit_api(salv, "echo 'gh: No commit found for SHA (HTTP 422)' >&2\nexit 1")
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)] and not wt.exists(), out


def test_an_open_pr_keep_shows_how_long_it_has_been_open(env):
    wt = env.make("feat")
    made = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(LATER - 5 * 86400))
    env.prs.write_text(json.dumps([{"number": 9, "state": "OPEN", "headRefName": "feat",
                                    "headRefOid": "x", "createdAt": made}]))
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["kept"][os.path.realpath(wt)].startswith("PR #9 is open, open 5.0d")


# ---- ASK-7562: open PRs finish, waits follow free space -------------------------

def _open_pr_tree(env, name, number=77, push=True):
    wt = env.make(name)
    if push:
        git(wt, "push", "-q", "origin", f"HEAD:{name}")
    head = git(wt, "rev-parse", "HEAD")
    env.prs.write_text(json.dumps([{"number": number, "state": "OPEN",
                                    "headRefName": name, "headRefOid": head}]))
    return wt, head


def _merged_pr_tree(env, name, state="MERGED", number=70):
    wt = env.make(name)
    git(wt, "push", "-q", "origin", f"HEAD:{name}")
    head = git(wt, "rev-parse", "HEAD")
    env.prs.write_text(json.dumps([{"number": number, "state": state,
                                    "headRefName": name, "headRefOid": head}]))
    return wt


def _ignore_claims(wt):
    common = git(wt, "rev-parse", "--git-common-dir")
    if not os.path.isabs(common):
        common = os.path.join(str(wt), common)
    info = os.path.join(common, "info")
    os.makedirs(info, exist_ok=True)
    with open(os.path.join(info, "exclude"), "a") as fh:
        fh.write(".linear-claims.json\n")


def _claim(wt, pid):
    """A worker claim in the tree itself, gitignored like the worker's."""
    _ignore_claims(wt)
    (wt / ".linear-claims.json").write_text(json.dumps(
        {"agent": "test", "session": "s1", "holder_pid": pid}))


def _real_claim(wt, session, issue="ASK-9000", holder_pid=None):
    """The real linear-claim.py claim, in the tree, with no env override."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("KIPI_LINEAR_CLAIMS", "KIPI_SESSION_ID", "CLAUDE_SESSION_ID")}
    cmd = [sys.executable, LINEAR_CLAIM, "claim", issue,
           "--agent", "race", "--session", session]
    if holder_pid is not None:
        cmd += ["--holder-pid", str(holder_pid)]
    return subprocess.run(cmd, cwd=str(wt), env=env, capture_output=True,
                          text=True, timeout=30)


def _main_cfg(env, name, **kw):
    cfg = dict(env.cfg)
    cfg.update(kw)
    path = env.tmp / name
    path.write_text(json.dumps(cfg))
    return path


def _main_with_stubs(env, monkeypatch, argv, free):
    """main() with everything outside the skip decision stubbed."""
    calls = []
    monkeypatch.setattr(mod, "free_gb", free if callable(free) else lambda *_: free)

    def done(*_a, **_k):
        calls.append("run")
        return {"removed": [], "failed": [], "unread": [], "blind": False, "planned": 0}

    monkeypatch.setattr(mod, "run", done)
    for name in ("refresh_deployed_copies", "reap_hogs", "prune_plugin_rows"):
        monkeypatch.setattr(mod, name, lambda *a, _n=name: calls.append(_n) or 0)
    return mod.main(argv), calls


def test_open_pr_tree_needs_open_pr_idle_hours(env):
    wt, _ = _open_pr_tree(env, "ask-7601")
    now = time.time()
    assert mod.TOUCHED in mod.run(env.cfg, apply=True, now=now)["kept"][os.path.realpath(wt)]
    assert mod.run(env.cfg, apply=True, now=now + 3 * 3600)["removed"] == [os.path.realpath(wt)]


def test_open_pr_tree_must_be_on_a_remote_tracking_branch(env):
    wt, _ = _open_pr_tree(env, "ask-7602", push=False)
    out = mod.run(env.cfg, apply=True, now=LATER)
    why = out["kept"][os.path.realpath(wt)]
    assert why.startswith("PR #77 is open") and "not pushed" in why and wt.exists()


def test_open_pr_tree_that_is_dirty_is_kept(env):
    wt, _ = _open_pr_tree(env, "ask-7602b")
    (wt / "notes.md").write_text("work in progress\n")
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["kept"][os.path.realpath(wt)] == mod.DIRTY and wt.exists()


def test_open_pr_tree_with_a_lock_is_kept(env):
    wt, _ = _open_pr_tree(env, "ask-7602c")
    git(env.primary, "worktree", "lock", str(wt))
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert "locked by git worktree lock" in out["kept"][os.path.realpath(wt)] and wt.exists()


def test_open_pr_tree_with_a_process_in_it_is_kept(env):
    wt, _ = _open_pr_tree(env, "ask-7602d")
    proc = subprocess.Popen(["sleep", "30"], cwd=str(wt))
    try:
        out = mod.run(env.cfg, apply=True, now=LATER)
    finally:
        proc.kill()
        proc.wait()
    assert out["kept"][os.path.realpath(wt)] == "a process is working in it" and wt.exists()


def test_open_pr_tree_with_a_live_lane_mark_is_kept(env):
    wt, _ = _open_pr_tree(env, "ask-7603")
    until = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 7200))
    (env.tmp / "lane-marks" / "ASK-7603.json").write_text(json.dumps(
        {"issue": "ASK-7603", "agent": "test", "until": until}))
    out = mod.run(env.cfg, apply=True, now=LATER)
    why = out["kept"][os.path.realpath(wt)]
    assert why.startswith("PR #77 is open") and "lane marker" in why and wt.exists()


def test_open_pr_tree_with_a_lane_mark_reader_error_is_kept(env, monkeypatch):
    wt, _ = _open_pr_tree(env, "ask-7603b")

    def no_reader(_identifier):
        raise RuntimeError("lane reader failed")

    monkeypatch.setattr(mod, "lane_marker", no_reader)
    out = mod.run(env.cfg, apply=True, now=LATER)
    why = out["kept"][os.path.realpath(wt)]
    assert why.startswith("PR #77 is open") and "lane mark" in why and wt.exists()


def test_open_pr_tree_without_a_ticket_id_is_kept(env):
    wt, _ = _open_pr_tree(env, "feature")
    out = mod.run(env.cfg, apply=True, now=LATER)
    why = out["kept"][os.path.realpath(wt)]
    assert why.startswith("PR #77 is open") and "no ticket id" in why and wt.exists()


def test_open_pr_tree_still_needs_the_proof(env):
    wt, _ = _open_pr_tree(env, "ask-7606")
    _gh_commit_api(env, "echo 'TLS handshake timeout' >&2\nexit 1")
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert "commit lookup failed" in out["kept"][os.path.realpath(wt)] and wt.exists()


def test_open_pr_tree_with_all_conditions_is_removed_and_branch_survives(env):
    wt, _ = _open_pr_tree(env, "ask-7605")
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)] and not wt.exists()
    assert git(env.primary, "branch", "--list", "ask-7605")
    assert git(env.primary, "branch", "-r", "--list", "origin/ask-7605")


def test_an_open_pr_tree_with_a_live_claim_is_kept_and_a_dead_claim_goes(salv):
    wt, _ = _open_pr_tree(salv, "ask-7616")
    _claim(wt, os.getpid())
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert "a live claim by test" in out["kept"][os.path.realpath(wt)] and wt.exists()
    dead = subprocess.Popen(["true"])
    dead.wait()
    _claim(wt, dead.pid)
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)] and not wt.exists()


def test_a_claim_taken_after_run_first_read_keeps_the_tree(salv, monkeypatch):
    wt = salv.make("ask-7701", merged=True)
    _ignore_claims(wt)
    real = mod.claim_file_live
    calls = []

    def first_read_then_claim(path):
        answer = real(path)
        calls.append(path)
        if len(calls) == 1:
            r = _real_claim(wt, "late", holder_pid=os.getpid())
            assert r.returncode == 0, r.stderr
            assert "claimed ASK-9000" in r.stdout
        return answer

    monkeypatch.setattr(mod, "claim_file_live", first_read_then_claim)
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert len(calls) >= 2
    why = out["kept"][os.path.realpath(wt)]
    assert "a live claim by race" in why and wt.exists()


def test_a_claim_cannot_be_taken_while_the_reaper_holds_the_tree_lock(env, monkeypatch):
    wt = env.make("done", merged=True)
    real_held = mod.held_dirs
    calls = {"n": 0, "claim": None}

    def census():
        calls["n"] += 1
        if calls["n"] == 2:
            calls["claim"] = _real_claim(wt, "intruder", holder_pid=os.getpid())
        return real_held()

    monkeypatch.setattr(mod, "held_dirs", census)
    out = mod.run(env.cfg, apply=True, now=LATER)
    r = calls["claim"]
    assert r is not None and r.returncode != 0
    assert "claimed" not in r.stdout
    assert "claim lock" in r.stderr
    assert out["removed"] == [os.path.realpath(wt)] and not wt.exists()


def test_a_folder_lock_held_by_another_process_keeps_the_tree(env):
    wt = env.make("done", merged=True)
    code = ("import fcntl, os, sys, time\n"
            "fd = os.open(sys.argv[1], os.O_RDONLY)\n"
            "fcntl.flock(fd, fcntl.LOCK_EX)\n"
            "print('locked', flush=True)\n"
            "time.sleep(60)\n")
    proc = subprocess.Popen([sys.executable, "-c", code, str(wt)],
                            stdout=subprocess.PIPE, text=True, cwd=str(env.tmp),
                            start_new_session=True)
    try:
        assert proc.stdout.readline().strip() == "locked"
        out = mod.run(env.cfg, apply=True, now=LATER)
        why = out["kept"][os.path.realpath(wt)]
        assert "folder lock is busy" in why and wt.exists()
    finally:
        proc.kill()
        proc.wait()
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)] and not wt.exists()


def test_a_guard_file_of_a_live_process_keeps_the_tree(env, monkeypatch):
    wt = env.make("done", merged=True)
    proc = subprocess.Popen(["sleep", "60"], start_new_session=True)
    real_save = mod._save

    def save_then_guard(*args, **kwargs):
        rec = real_save(*args, **kwargs)
        (wt / ".linear-claims.json.guard").write_text(f"{proc.pid}:{time.time()}")
        return rec

    monkeypatch.setattr(mod, "_save", save_then_guard)
    try:
        out = mod.run(env.cfg, apply=True, now=LATER)
    finally:
        proc.kill()
        proc.wait()
    why = out["kept"][os.path.realpath(wt)]
    assert "a worker claim is being taken" in why
    assert ".linear-claims.json.guard" in why and wt.exists()


def test_a_guard_file_of_a_dead_process_does_not_keep_the_tree(salv):
    """No next claim comes to a finished tree, so its debris would hold it for good."""
    wt = salv.make("done", merged=True)
    with open(os.path.join(git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir"),
                           "info", "exclude"), "a") as fh:
        fh.write(".linear-claims.json.guard\n")
    gone = subprocess.Popen(["true"])
    gone.wait()
    guard = wt / ".linear-claims.json.guard"
    guard.write_text(f"{gone.pid}:{time.time()}")
    assert not mod._guard_held(str(guard))
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert not wt.exists(), out["kept"]


def test_a_guard_file_without_a_number_is_a_hold(tmp_path):
    guard = tmp_path / ".linear-claims.json.guard"
    assert not mod._guard_held(str(guard))
    guard.write_text("")
    assert mod._guard_held(str(guard))


def test_a_live_claim_keep_has_an_exit_and_an_unreadable_claim_is_reported(env, capsys):
    live = env.make("ask-7710", merged=True)
    _claim(live, os.getpid())
    bad = env.make("ask-7711", merged=True)
    _claim(bad, os.getpid())
    (bad / ".linear-claims.json").write_text("{not json")
    out = mod.run(env.cfg, apply=True, now=LATER)
    printed = capsys.readouterr().out
    live_why = out["kept"][os.path.realpath(live)]
    bad_why = out["kept"][os.path.realpath(bad)]
    assert "a live claim by test" in live_why
    assert mod.keep_exit(live_why) == "its holder exits"
    assert "not valid JSON" in bad_why
    assert mod.keep_exit(bad_why) is None
    assert f"{mod.NO_EXIT}: {os.path.realpath(bad)}" in printed
    assert f"{mod.NO_EXIT}: {os.path.realpath(live)}" not in printed


def test_worker_recut_of_an_open_pr_holds_the_prs_commit(env):
    wt, head = _open_pr_tree(env, "ask-7607")
    assert mod.run(env.cfg, apply=True, now=LATER)["removed"] == [os.path.realpath(wt)]
    again = env.roots / "again"
    git(env.primary, "worktree", "add", "-q", "-B", "ask-7607", str(again),
        "origin/ask-7607")
    assert git(again, "rev-parse", "HEAD") == head


def test_merged_pr_waits_min_idle_hours(env, monkeypatch):
    env.cfg.update(min_idle_hours=1, salvage_idle_hours=2, short_wait_below_gb=8)
    monkeypatch.setattr(mod, "free_gb", lambda *_: 100.0)
    wt = _merged_pr_tree(env, "merged-7608")
    now = time.time()
    assert mod.TOUCHED in mod.run(env.cfg, apply=True,
                                  now=now + 1800)["kept"][os.path.realpath(wt)]
    assert mod.run(env.cfg, apply=True,
                   now=now + 5400)["removed"] == [os.path.realpath(wt)]


def test_merged_pr_waits_zero_under_short_wait_below_gb(env, monkeypatch):
    env.cfg.update(min_idle_hours=1, salvage_idle_hours=2, short_wait_below_gb=8)
    monkeypatch.setattr(mod, "free_gb", lambda *_: 5.0)
    wt = _merged_pr_tree(env, "merged-7609")
    assert mod.run(env.cfg, apply=True, now=time.time())["removed"] == [os.path.realpath(wt)]


def test_a_merged_tree_under_low_disk_with_a_live_claim_is_kept(env, monkeypatch):
    env.cfg.update(min_idle_hours=1, salvage_idle_hours=2, short_wait_below_gb=8)
    monkeypatch.setattr(mod, "free_gb", lambda *_: 5.0)
    wt = _merged_pr_tree(env, "merged-7617")
    _claim(wt, os.getpid())
    out = mod.run(env.cfg, apply=True, now=time.time())
    assert "a live claim by test" in out["kept"][os.path.realpath(wt)] and wt.exists()


def test_a_merged_pr_on_main_waits_one_hour_under_short_wait_below_gb(env, monkeypatch):
    env.cfg.update(min_idle_hours=1, salvage_idle_hours=2, short_wait_below_gb=8)
    monkeypatch.setattr(mod, "free_gb", lambda *_: 5.0)
    wt = env.make("done", merged=True)
    head = git(wt, "rev-parse", "HEAD")
    env.prs.write_text(json.dumps([{"number": 72, "state": "MERGED",
                                    "headRefName": "done", "headRefOid": head}]))
    now = time.time()
    assert mod.TOUCHED in mod.run(env.cfg, apply=True,
                                  now=now + 1800)["kept"][os.path.realpath(wt)]
    assert mod.run(env.cfg, apply=True,
                   now=now + 5400)["removed"] == [os.path.realpath(wt)]


def test_a_new_lane_on_main_with_a_merged_pr_and_a_live_lane_mark_is_kept_under_low_disk(
        env, monkeypatch):
    env.cfg.update(min_idle_hours=1, salvage_idle_hours=2, short_wait_below_gb=8)
    monkeypatch.setattr(mod, "free_gb", lambda *_: 5.0)
    wt = env.make("ask-7618", merged=True)
    head = git(wt, "rev-parse", "HEAD")
    env.prs.write_text(json.dumps([{"number": 72, "state": "MERGED",
                                    "headRefName": "ask-7618", "headRefOid": head}]))
    until = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 7200))
    (env.tmp / "lane-marks" / "ASK-7618.json").write_text(json.dumps(
        {"issue": "ASK-7618", "agent": "test", "until": until}))
    now = time.time()
    out = mod.run(env.cfg, apply=True, now=now + 3 * 3600)
    why = out["kept"][os.path.realpath(wt)]
    assert why.startswith("PR #72 merged; already on ") and "; lane marker:" in why
    assert wt.exists()


def test_already_on_main_keeps_one_hour_under_short_wait_below_gb(env, monkeypatch):
    env.cfg.update(min_idle_hours=1, salvage_idle_hours=2, short_wait_below_gb=8)
    monkeypatch.setattr(mod, "free_gb", lambda *_: 5.0)
    wt = env.make("done", merged=True)
    now = time.time()
    assert mod.TOUCHED in mod.run(env.cfg, apply=True,
                                  now=now + 1800)["kept"][os.path.realpath(wt)]
    assert mod.run(env.cfg, apply=True,
                   now=now + 5400)["removed"] == [os.path.realpath(wt)]


def test_already_on_main_with_a_live_lane_mark_is_kept(env, monkeypatch):
    env.cfg.update(min_idle_hours=1, salvage_idle_hours=2, short_wait_below_gb=8)
    monkeypatch.setattr(mod, "free_gb", lambda *_: 100.0)
    wt = env.make("ask-7611", merged=True)
    until = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 7200))
    (env.tmp / "lane-marks" / "ASK-7611.json").write_text(json.dumps(
        {"issue": "ASK-7611", "agent": "test", "until": until}))
    now = time.time()
    out = mod.run(env.cfg, apply=True, now=now + 3 * 3600)
    why = out["kept"][os.path.realpath(wt)]
    assert why.startswith("already on ") and "; lane marker:" in why and wt.exists()


def test_already_on_main_with_an_unreadable_lane_mark_is_kept(env, monkeypatch):
    env.cfg.update(min_idle_hours=1, salvage_idle_hours=2, short_wait_below_gb=8)
    monkeypatch.setattr(mod, "free_gb", lambda *_: 100.0)
    wt = env.make("ask-7614", merged=True)
    (env.tmp / "lane-marks" / "ASK-7614.json").write_text("{not json")
    now = time.time()
    out = mod.run(env.cfg, apply=True, now=now + 3 * 3600)
    why = out["kept"][os.path.realpath(wt)]
    assert why.startswith("already on ") and "lane marker" in why
    assert "unreadable" in why and wt.exists()


def test_already_on_main_without_a_lane_mark_is_removed_after_one_hour(env, monkeypatch):
    env.cfg.update(min_idle_hours=1, salvage_idle_hours=2, short_wait_below_gb=8)
    monkeypatch.setattr(mod, "free_gb", lambda *_: 100.0)
    wt = env.make("ask-7612", merged=True)
    now = time.time()
    out = mod.run(env.cfg, apply=True, now=now + 3 * 3600)
    assert out["removed"] == [os.path.realpath(wt)] and not wt.exists()


def test_already_on_main_with_a_lane_mark_and_a_closed_ticket_is_kept(env, monkeypatch):
    # Removed until 2026-12-26. Lanes work on closed tickets, and the wait is 30 minutes now.
    env.cfg.update(min_idle_hours=1, salvage_idle_hours=2, short_wait_below_gb=8,
                   ticket_team="ASK")
    monkeypatch.setattr(mod, "free_gb", lambda *_: 100.0)
    wt = env.make("ask-7613", merged=True)
    until = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 7200))
    (env.tmp / "lane-marks" / "ASK-7613.json").write_text(json.dumps(
        {"issue": "ASK-7613", "agent": "test", "until": until}))
    _tickets(monkeypatch, {7613: True})
    now = time.time()
    out = mod.run(env.cfg, apply=True, now=now + 3 * 3600)
    assert "lane marker:" in out["kept"][os.path.realpath(wt)] and wt.exists()


def test_closed_pr_keeps_todays_wait_even_under_short_wait_below_gb(env, monkeypatch):
    env.cfg.update(min_idle_hours=1, salvage_idle_hours=2, short_wait_below_gb=8)
    monkeypatch.setattr(mod, "free_gb", lambda *_: 5.0)
    wt = _merged_pr_tree(env, "closed-7610", state="CLOSED", number=71)
    now = time.time()
    assert mod.TOUCHED in mod.run(env.cfg, apply=True,
                                  now=now + 5400)["kept"][os.path.realpath(wt)]
    assert mod.run(env.cfg, apply=True,
                   now=now + 9000)["removed"] == [os.path.realpath(wt)]


def test_receipts_and_gate_records_are_saved_before_the_tree_goes(salv):
    wt = salv.make("done", merged=True)
    receipt = wt / ".prd-os" / "receipts.d" / "r.jsonl"
    gate = wt / ".prd-os" / "gates.d" / "g.jsonl"
    receipt.parent.mkdir(parents=True)
    gate.parent.mkdir(parents=True)
    receipt.write_text('{"receipt": 1}\n')
    gate.write_text('{"gate": 1}\n')
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)], out["kept"]
    saved = _files(_rows(salv.dest)[-1])
    assert saved[".prd-os/receipts.d/r.jsonl"] == '{"receipt": 1}\n'
    assert saved[".prd-os/gates.d/g.jsonl"] == '{"gate": 1}\n'


def test_apply_skips_a_full_run_when_there_is_room_and_a_recent_stamp(env, monkeypatch,
                                                                    capsys):
    stamp = env.tmp / "last-run"
    stamp.write_text(str(time.time()))
    cfg = _main_cfg(env, "reaper-early.json", last_run_stamp=str(stamp),
                    short_wait_below_gb=8)
    rc, calls = _main_with_stubs(env, monkeypatch,
                                 ["--apply", "--config", str(cfg)], 9.0)
    assert rc == 0 and calls == []
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1 and "last full run" in lines[0]


@pytest.mark.parametrize("body", [None, "not-a-time"])
def test_missing_or_unreadable_stamp_means_a_full_run(env, monkeypatch, body):
    stamp = env.tmp / "last-run"
    if body is not None:
        stamp.write_text(body)
    cfg = _main_cfg(env, "reaper-stamp.json", last_run_stamp=str(stamp),
                    short_wait_below_gb=8)
    rc, calls = _main_with_stubs(env, monkeypatch,
                                 ["--apply", "--config", str(cfg)], 9.0)
    assert rc == 0 and "run" in calls and stamp.exists()


def test_unreadable_free_disk_means_a_full_run(env, monkeypatch):
    stamp = env.tmp / "last-run"
    stamp.write_text(str(time.time()))
    cfg = _main_cfg(env, "reaper-free.json", last_run_stamp=str(stamp),
                    short_wait_below_gb=8)

    def no_disk(*_a):
        raise OSError("disk unreadable")

    rc, calls = _main_with_stubs(env, monkeypatch,
                                 ["--apply", "--config", str(cfg)], no_disk)
    assert rc == 0 and "run" in calls


def test_a_failed_free_disk_read_fails_the_run(env, monkeypatch):
    def no_disk(*_a, **_k):
        raise OSError("disk unreadable")

    monkeypatch.setattr(mod, "free_gb", no_disk)
    with pytest.raises(OSError, match="disk unreadable"):
        mod.run(env.cfg, apply=False, now=LATER)


def test_a_full_run_under_short_wait_below_gb_runs_and_writes_the_stamp(env, monkeypatch):
    stamp = env.tmp / "last-run"
    old = time.time() - 100
    stamp.write_text(str(old))
    cfg = _main_cfg(env, "reaper-low.json", last_run_stamp=str(stamp),
                    short_wait_below_gb=8)
    rc, calls = _main_with_stubs(env, monkeypatch,
                                 ["--apply", "--config", str(cfg)], 5.0)
    assert rc == 0 and "run" in calls
    assert float(stamp.read_text()) > old


def test_a_manual_run_without_apply_always_runs_and_leaves_no_stamp(env, monkeypatch):
    stamp = env.tmp / "last-run"
    cfg = _main_cfg(env, "reaper-dry.json", last_run_stamp=str(stamp),
                    short_wait_below_gb=8)
    rc, calls = _main_with_stubs(env, monkeypatch, ["--config", str(cfg)], 9.0)
    assert rc == 0 and "run" in calls
    assert not stamp.exists()


# Every keep reason the job can return, as built by the code. Each must name what
# ends it, or have none and be reported with size and age as NO EXIT.
BOUNDED = [
    "touched 1.0h ago", "PR #9 is open", "PR #9 is open, open 5.0d", mod.LOCK_HELD,
    "a process is working in it", mod.LOOKUP_FAILED, mod.COMMIT_LOOKUP_FAILED,
    "process census failed", "check failed (boom)", "launchd plists could not be read",
    "a live claim by test (session s1)", f"{mod.CLAIM_BUSY} (.linear-claims.json.guard is there)",
    f"{mod.CLAIM_BUSY} (the folder lock is busy)",
    "lane marker: test holds ASK-7611 until 2026-01-01T00:00:00Z",
    f"PR #9 merged; {mod.TOUCHED}1.0h ago, waits 2h", f"{mod.DIRTY}; salvage; {mod.NOWHERE}: /s",
    f"PR #9 merged; {mod.CHANGED}",
    f"{mod.DIRTY}; work touched 1.0h ago, salvage waits 2h",
    f"{mod.DIRTY}; a PR for it is open", f"{mod.DIRTY}; locked or in use",
    "review lock could not be taken (mutex busy)",
    f"{mod.DIRTY}; locked by git worktree lock", f"{mod.NOT_LISTED}; {mod.BUILDER_BOX}",
    f"{mod.ORPHAN}: its git dir /x is gone; archived to /s/o.tgz; {mod.JANITOR_EXIT}",
    "the tree changed during salvage (saved on refs/kipi-salvage/x)", mod.GONE,
    f"{mod.DIRTY}; salvage check failed (boom)",
]
UNBOUNDED = [
    "git cannot read it: fatal: not a git repository",
    "git cannot read it: its .git file is gone and the folder is still here", f"{mod.ORPHAN}: its git dir /x is gone",
    f"{mod.ORPHAN}: its git dir /x is gone; not archived: bundle not verified (x)",
    f"{mod.DIRTY}; salvage excluded by config", mod.DIRTY, mod.NO_PR,
    mod.NOT_LISTED, mod.ODD_PATH,
    "its worker tree claim is not valid JSON",
    "worker tree claim could not be read (RuntimeError)",
    "not salvaged: bundle not verified (x)", "remove failed: git refused",
    f"PR #9 merged; {mod.INNER_REPO}: a/.git", f"PR #9 merged; {mod.UNFINISHED}: modules",
    f"{mod.MOVED} (orphaned: its git dir /x is gone)",
    "PR #9 merged; .env is a secret file no remote holds; it is never archived",
]


@pytest.mark.parametrize("why", BOUNDED)
def test_a_time_bounded_keep_names_what_ends_it(why):
    assert mod.keep_exit(why)


@pytest.mark.parametrize("why", UNBOUNDED)
def test_every_keep_reason_has_an_exit_or_is_reported(why, env):
    """The ruling: a keep with no exit is never silent. The tree is in the kept
    report, written on every apply run, with its size, its age and NO EXIT."""
    assert mod.keep_exit(why) is None
    wt = env.make("held")
    rows = mod.kept_by_size([(os.path.realpath(wt), why)])
    report = env.tmp / "kept.txt"
    assert mod.write_kept_report(rows, str(report))
    line = report.read_text().splitlines()[1].split("\t")
    assert line[1] == os.path.realpath(wt) and line[2] == why
    assert line[0].endswith("MB") and line[3].startswith("idle ") and line[4] == mod.NO_EXIT
    assert mod.NO_EXIT in mod.kept_text(rows, str(report))


def test_the_kept_report_is_written_above_the_disk_floor_too(env):
    wt = env.make("wip")   # unmerged, no PR, salvage off: no exit
    report = env.tmp / "kept.txt"
    env.cfg["kept_report"] = str(report)
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert not out["alarmed"]
    body = report.read_text()
    assert os.path.realpath(wt) in body and mod.NO_EXIT in body


def test_every_reason_literal_in_the_source_is_classified():
    """A new keep reason added to verdict() or salvage_verdict() must land in
    BOUNDED or UNBOUNDED, so nobody adds a forever-keep the ruling test misses."""
    import inspect
    import re as _re
    src = inspect.getsource(mod.verdict) + inspect.getsource(mod.salvage_verdict)
    lits = _re.findall(r'return False, f?"(?:\{why\}; )?([^"{]+)', src)
    names = _re.findall(r"return False, ([A-Z_]+)\b", src)
    known = " | ".join(BOUNDED + UNBOUNDED)
    missing = [x for x in lits if x.strip() not in known]
    missing += [n for n in names if getattr(mod, n) not in known]
    assert lits and names and not missing, missing


def test_files_that_would_pass_the_floor_keep_the_tree_and_the_run_is_red(blocked, monkeypatch):
    # PR #1348 round 1, major: a path once skipped every check of the room left.
    wt = _dirty(blocked, "dirty")
    with open(wt / "big.bin", "wb") as fh:      # holes: it takes no disk, its save does
        fh.truncate(20 * 2**20)
    blocked.cfg["refuse_worktree_below_gb"] = 5
    monkeypatch.setattr(mod, "free_gb", lambda *_a: 5.0)
    out = mod.run(blocked.cfg, apply=True, now=LATER)
    assert "5 GB floor" in out["kept"][os.path.realpath(wt)] and wt.exists()
    assert out["blind"] and not blocked.fb.exists()


def test_an_alarm_never_names_a_kept_report_it_could_not_write(env, monkeypatch, capsys):
    env.make("wip")
    env.cfg.update({"alarm_below_gb": 10**9, "kept_report": str(env.tmp / "kept.txt")})
    monkeypatch.setattr(mod, "write_kept_report", lambda rows, report: False)
    mod.run(env.cfg, apply=True, now=LATER)
    line = next(ln for ln in _alarm_lines(capsys) if "Kept " in ln)
    assert "Kept 1 worktrees" in line and "Full list" not in line, line


def test_no_test_reaches_the_live_kept_report(salv, monkeypatch, tmp_path):
    """The main() path, the one that loads DEFAULTS, writes only under tmp."""
    live = os.path.expanduser("~/.config/kipi/worktree-reaper-kept.txt")
    before = os.path.getmtime(live) if os.path.exists(live) else None
    _dirty(salv, "a1")
    monkeypatch.setattr(mod, "reap_hogs", lambda apply: 0)
    monkeypatch.setattr(mod, "prune_plugin_rows", lambda apply: 0)
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps(salv.cfg))
    mod.main(["--apply", "--config", str(cfg)])
    after = os.path.getmtime(live) if os.path.exists(live) else None
    assert after == before


# ---- Orphans and stale locks (ASK-7790, the last keeps with no exit) ----------


def _orphan(env, name):
    wt = env.make(name)
    admin = git(wt, "rev-parse", "--absolute-git-dir")
    shutil.rmtree(admin)   # git forgets the tree; its folder stays, as measured live
    return wt


def test_an_orphan_is_archived_recorded_and_handed_to_the_janitor(salv, tmp_path_factory):
    wt = _orphan(salv, "lost")
    (wt / "work.txt").write_text("only copy\n")
    out = mod.run(salv.cfg, apply=True, now=LATER)
    why = out["kept"][os.path.realpath(wt)]
    assert why.startswith(mod.ORPHAN) and mod.JANITOR_EXIT in why, why
    assert mod.keep_exit(why)
    rec = json.loads((salv.tmp / "orphans.jsonl").read_text().splitlines()[0])
    assert rec["tree"] == os.path.realpath(wt) and rec["verified"] is True
    back = tmp_path_factory.mktemp("back")   # outside lost_homes, or the copy is a second lost tree
    subprocess.run(["tar", "-xzf", rec["tar"], "-C", str(back)], check=True)
    assert (back / "work.txt").read_text() == "only copy\n"
    assert (back / "a.txt").exists() and (back / ".git").exists(), "the whole tree, tracked files too"
    assert wt.exists()   # the reaper never deletes a folder itself
    again = mod.run(salv.cfg, apply=True, now=LATER)   # no second archive
    assert len((salv.tmp / "orphans.jsonl").read_text().splitlines()) == 1
    assert mod.JANITOR_EXIT in again["kept"][os.path.realpath(wt)]


def test_a_dry_run_archives_no_orphan(salv):
    wt = _orphan(salv, "lost")
    out = mod.run(salv.cfg, apply=False, now=LATER)
    assert mod.JANITOR_EXIT not in out["kept"][os.path.realpath(wt)]
    assert not (salv.tmp / "orphans.jsonl").exists()


def test_an_orphan_that_would_pass_the_floor_is_not_archived(salv, monkeypatch):
    wt = _orphan(salv, "lost")
    salv.cfg["refuse_worktree_below_gb"] = 5
    monkeypatch.setattr(mod, "free_gb", lambda *_a: 5.0)
    out = mod.run(salv.cfg, apply=True, now=LATER)
    why = out["kept"][os.path.realpath(wt)]
    assert "not archived" in why and "5 GB floor" in why, why
    assert not list(salv.dest.glob("orphan*"))


def _locked_dirty(env, name, days_old):
    wt = _dirty(env, name)
    git(env.primary, "worktree", "lock", "--reason", "one session; Sana unlocks after", str(wt))
    lock = os.path.join(git(wt, "rev-parse", "--absolute-git-dir"), "locked")
    t = time.time() - days_old * 86400
    os.utime(lock, (t, t))
    return wt


def test_a_lock_past_lock_stale_days_is_released_after_salvage(salv):
    wt = _locked_dirty(salv, "held", days_old=42)
    out = mod.run(salv.cfg, apply=True, now=time.time() + 86400)
    assert os.path.realpath(wt) in out["removed"] and not wt.exists(), out
    assert _files(_rows(salv.dest)[-1])["notes.md"] == "unsaved work\n"


def test_a_recent_lock_still_keeps_the_tree(salv):
    wt = _locked_dirty(salv, "held", days_old=2)
    out = mod.run(salv.cfg, apply=True, now=time.time() + 86400)
    assert "locked by git worktree lock" in out["kept"][os.path.realpath(wt)] and wt.exists()


def test_a_clean_merged_tree_under_a_stale_lock_is_unlocked_and_removed(env):
    wt = env.make("done", merged=True)
    git(env.primary, "worktree", "lock", str(wt))
    lock = os.path.join(git(wt, "rev-parse", "--absolute-git-dir"), "locked")
    t = time.time() - 30 * 86400
    os.utime(lock, (t, t))
    out = mod.run(env.cfg, apply=True, now=LATER)
    assert out["removed"] == [os.path.realpath(wt)] and not wt.exists(), out


def test_a_failed_orphan_tar_leaves_no_tar_and_no_record(salv, monkeypatch):
    wt = _orphan(salv, "lost")
    monkeypatch.setattr(mod._janitor(), "_tar_readback", lambda path: {})
    out = mod.run(salv.cfg, apply=True, now=LATER)
    why = out["kept"][os.path.realpath(wt)]
    assert "not archived: " in why and "read back" in why and mod.keep_exit(why) is None, why
    assert not list(salv.dest.glob("orphan__*")) and not (salv.tmp / "orphans.jsonl").exists()


def test_an_orphan_changed_after_its_archive_is_archived_again(salv):
    wt = _orphan(salv, "lost")
    mod.run(salv.cfg, apply=True, now=LATER)
    (wt / "late.txt").write_text("new work\n")
    mod.run(salv.cfg, apply=True, now=LATER)
    rows = [json.loads(x) for x in (salv.tmp / "orphans.jsonl").read_text().splitlines()]
    assert len(rows) == 2 and rows[1]["fingerprint"] == mod.tree_fingerprint(os.path.realpath(wt))
    assert rows[0]["fingerprint"] != rows[1]["fingerprint"]


def test_a_stale_lock_on_a_litter_tree_is_released_and_the_tree_goes(salv):
    wt = salv.make("done", merged=True)
    (wt / ".sana-needs-scope").write_text("state\n")
    git(salv.primary, "worktree", "lock", str(wt))
    lock = os.path.join(git(wt, "rev-parse", "--absolute-git-dir"), "locked")
    t = time.time() - 30 * 86400
    os.utime(lock, (t, t))
    assert mod.run(_litter_cfg(salv), apply=True, now=LATER)["removed"] == [os.path.realpath(wt)]


def test_an_orphan_that_changes_during_its_tar_is_not_recorded(salv, monkeypatch):
    wt = _orphan(salv, "lost")
    real = mod._save_files

    def racing(*a):
        tar = real(*a)
        (wt / "mid.txt").write_text("written while the tar ran\n")
        return tar
    monkeypatch.setattr(mod, "_save_files", racing)
    out = mod.run(salv.cfg, apply=True, now=LATER)
    assert "changed during salvage" in out["kept"][os.path.realpath(wt)]
    assert not (salv.tmp / "orphans.jsonl").exists()


# ---- ASK-7790: a tree removed by its own owner mid-run is gone, not NO EXIT ----
# Measured 2026-12-21 in ~/.config/kipi/worktree-reaper.out: 9 "git cannot read it"
# NO EXIT lines (review-trees pr-1389, pr-776, ask-7400-route-test, /private/tmp
# mutant clones, two scratchpad clones). Every one of those paths was gone from disk
# by the next run: candidates() listed the tree, then pr-review-agent.sh's own
# `git worktree remove --force` (or the agent that made it) deleted it before
# verdict() read it. A tree that no longer exists holds no disk and needs no exit.
def test_a_tree_removed_by_its_owner_after_listing_is_gone_not_no_exit(env, monkeypatch, capsys):
    wt = env.make("done", merged=True)
    real = os.path.realpath(wt)
    git(env.primary, "worktree", "remove", "--force", str(wt))   # its owner removes it
    monkeypatch.setattr(mod, "candidates", lambda *_a: [real])  # listed before that
    out = mod.run(env.cfg, apply=True, now=LATER)
    printed = capsys.readouterr().out
    assert real not in out["kept"] and out["gone"] == [real]
    assert mod.NO_EXIT not in printed and "no_exit=0" in printed
    assert f"gone: {real}" in printed


def test_a_half_removed_tree_still_on_disk_stays_reported(env, monkeypatch):
    # PR #1403 review round 1, major: an owner killed after unlinking .git leaves
    # files on disk. That remainder is not gone: it stays a NO EXIT keep.
    wt = env.make("done", merged=True)
    real = os.path.realpath(wt)
    (wt / "leftover").write_text("unfinished removal\n")
    (wt / ".git").unlink()
    monkeypatch.setattr(mod, "candidates", lambda *_a: [real])
    out = mod.run(env.cfg, apply=True, now=LATER)
    why = out["kept"][real]
    assert out["gone"] == [] and why.startswith("git cannot read it: ") and mod.keep_exit(why) is None
    assert (wt / "leftover").exists()   # the reaper deletes no folder itself


def test_a_present_tree_git_cannot_read_stays_with_gits_reason(env):
    # Not provably safe: the folder and its .git file are there, git refuses it,
    # and it is no orphan the janitor's rule covers. It stays, NO EXIT, and the
    # line says what git said, so the report names the cause.
    wt = env.make("done", merged=True)
    (wt / ".git").write_text("not a gitdir pointer\n")
    out = mod.run(env.cfg, apply=True, now=LATER)
    why = out["kept"][os.path.realpath(wt)]
    assert why.startswith("git cannot read it: ") and len(why) > len("git cannot read it: "), why
    assert mod.keep_exit(why) is None and wt.exists()


def test_a_process_in_a_subfolder_keeps_a_tree_already_on_main(env):
    # The Sana chat tree (chief targets.py STATIC["sana"], ~/projects/_wt/sana-wa)
    # sits at origin/main between turns. A run's cwd can be below the tree root;
    # a real process there, seen by the real lsof census, keeps the tree.
    wt = env.make("done", merged=True)
    sub = wt / "run" / "deep"
    sub.mkdir(parents=True)
    proc = subprocess.Popen(["sleep", "60"], cwd=str(sub))
    try:
        out = mod.run(env.cfg, apply=True, now=LATER)
    finally:
        proc.kill()
        proc.wait()
    assert out["kept"][os.path.realpath(wt)] == "a process is working in it" and wt.exists()
