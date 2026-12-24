"""Git plan step 5 (ASK-7062, ASK-7023): the five-minute ff-only trigger.

The scar. ~/projects/kipi-system sat 29 commits behind origin/main for two days while
launchd jobs ran from it (ASK-7023). Nothing moved a checkout when main moved.

The plan's check, run on a fake origin and never on a live checkout:
  * a fake origin gains a commit: the run checkout is behind 1, then 0 inside ONE tick;
  * a dirty run checkout pages once (a second tick does not page again) and does not move;
  * 0 behind is a no-op: one fetch, one rev-parse, nothing paged, nothing written.
Plus the policy covers every registry instance, and the plist is pinned and every 300s.
"""
from __future__ import annotations

import json
import os
import plistlib
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
QS = REPO / "q-system" / ".q-system"
SCRIPT = QS / "scripts" / "checkout-follow.py"
POLICY = QS / "checkout-follow.json"
PLIST = QS / "scripts" / "com.kipi.checkout-follow.plist"
GIT_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")

# The modes `follow()` dispatches. This tuple is a SECOND COPY of the script's dispatch,
# which is how it went stale: ASK-7157 taught checkout-follow.py and the live policy
# `detach`, this allowlist (then ff/merge/delegate/hold) stayed, and the whole gates.yml
# pytest run went red on a policy the script handles correctly. The dispatch cross-check at
# the end of test_the_live_policy_... is the consequence; it fails on the next drift in
# either direction, instead of letting the policy file be the thing that discovers it.
MODES = ("ff", "merge", "delegate", "hold", "detach")


def policy_row_problems(name: str, row: dict) -> list:
    """Every per-row policy invariant, as data, so a negative self-test can show teeth."""
    bad = []
    if row.get("mode") not in MODES:
        bad.append(f"{name}: unknown mode {row.get('mode')!r}")
    if len(row.get("why", "")) <= 40:
        bad.append(f"{name}: why is too short to say who owns the checkout")
    if row.get("mode") == "delegate" and not row.get("command"):
        bad.append(f"{name}: delegate row names no command")
    if row.get("mode") == "detach":
        # A detached tree has no @{u} and no branch, so `upstream_ref`
        # (checkout-follow.py:227) returns None and the row logs `no-upstream` on every
        # tick forever: a target that reads as configured and never moves. `branch` is the
        # mirror trap -- `detach_follow` never reads it, so a row carrying one states a
        # constraint nothing applies.
        up = row.get("upstream", "")
        if "/" not in up:
            bad.append(f"{name}: detach upstream {up!r} is not a remote ref; it cannot resolve")
        if "branch" in row:
            bad.append(f"{name}: detach row carries `branch`, which detach_follow never reads")
    return bad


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
    """A bare origin, a run checkout cloned from it, and a second clone that pushes."""
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True, env=_env())
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(origin), str(seed)], check=True, env=_env())
    git(seed, "checkout", "-q", "-b", "main")
    (seed / "job.sh").write_text("echo v1\n")
    git(seed, "add", "job.sh")
    git(seed, "commit", "-q", "-m", "v1")
    git(seed, "push", "-q", "origin", "main")
    run = tmp_path / "run"
    subprocess.run(["git", "clone", "-q", str(origin), str(run)], check=True, env=_env())

    pages = tmp_path / "pages.log"
    notify = tmp_path / "notify.sh"
    notify.write_text(f'#!/bin/bash\nprintf "%s\\n" "$1" >> "{pages}"\n')
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"skeleton": {"path": str(run)}, "instances": []}))
    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps({"targets": {"run": {
        "source": "skeleton", "mode": "ff", "upstream": "origin/main", "branch": "main",
        "page": True, "clean_required": True, "allow_dirty": ["state/"], "why": "fixture"}}}))
    env = _env(KIPI_CHECKOUT_FOLLOW_POLICY=str(policy), KIPI_INSTANCE_REGISTRY=str(registry),
               KIPI_CHECKOUT_FOLLOW_STATE=str(tmp_path / "state"), KIPI_NOTIFY=str(notify))

    def tick():
        r = subprocess.run([sys.executable, str(SCRIPT)], env=env, capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout

    def gain_commit(msg):
        (seed / "job.sh").write_text(f"echo {msg}\n")
        git(seed, "commit", "-q", "-am", msg)
        git(seed, "push", "-q", "origin", "main")

    def behind():
        git(run, "fetch", "-q", "origin")
        return int(git(run, "rev-list", "--count", "HEAD..origin/main"))

    def paged():
        return pages.read_text().splitlines() if pages.exists() else []

    return dict(run=run, tick=tick, gain_commit=gain_commit, behind=behind, paged=paged,
                state=tmp_path / "state")


def test_ASK_7023_origin_gains_a_commit_behind_1_then_0_in_one_tick(world):
    world["gain_commit"]("v2")
    assert world["behind"]() == 1
    out = world["tick"]()
    assert world["behind"]() == 0, out
    assert (world["run"] / "job.sh").read_text() == "echo v2\n"
    assert world["paged"]() == []


def test_a_dirty_run_checkout_pages_once_and_does_not_move(world):
    # A tracked file origin does NOT change: git --ff-only alone would carry it and move.
    # The first version dirtied job.sh, which origin also changed, so git's own refusal
    # paged and the guard's mutant survived (the tmp path's "dirty" matched the assert).
    seed = world["run"].parent / "seed"
    (seed / "other.sh").write_text("echo other\n")
    git(seed, "add", "other.sh")
    git(seed, "commit", "-q", "-m", "other")
    git(seed, "push", "-q", "origin", "main")
    world["tick"]()
    head = git(world["run"], "rev-parse", "HEAD")
    (world["run"] / "other.sh").write_text("echo a job wrote here\n")
    world["gain_commit"]("v2")
    world["tick"]()
    world["gain_commit"]("v3")
    world["tick"]()  # still dirty, same state: no second page
    assert git(world["run"], "rev-parse", "HEAD") == head
    assert world["behind"]() == 2
    pages = world["paged"]()
    assert len(pages) == 1, pages
    assert pages[0].startswith("checkout-follow dirty for run "), pages[0]
    assert "other.sh" in pages[0]


def test_allow_dirty_paths_do_not_stop_the_move(world):
    # Control for the dirty test: a tracked change under allow_dirty is a known writer,
    # so the same tick that refuses job.sh moves this one.
    seed = world["run"].parent / "seed"
    (seed / "state").mkdir()
    (seed / "state" / "x").write_text("1\n")
    git(seed, "add", "state/x")
    git(seed, "commit", "-q", "-m", "state file")
    git(seed, "push", "-q", "origin", "main")
    world["tick"]()
    assert world["behind"]() == 0
    (world["run"] / "state" / "x").write_text("2\n")  # the known writer
    world["gain_commit"]("v2")
    world["tick"]()
    assert world["behind"]() == 0
    assert (world["run"] / "state" / "x").read_text() == "2\n"
    assert world["paged"]() == []


def test_zero_behind_is_a_no_op(world):
    out = world["tick"]()
    assert world["paged"]() == []
    assert "fast-forwarded" not in out
    assert not (world["state"] / "run.json").exists() or \
        json.loads((world["state"] / "run.json").read_text())["state"] == "ok"


def test_a_registry_instance_with_no_row_pages_once(world, tmp_path):
    reg = json.loads((tmp_path / "registry.json").read_text())
    reg["instances"].append({"name": "newcomer", "path": str(world["run"])})
    (tmp_path / "registry.json").write_text(json.dumps(reg))
    world["tick"]()
    world["tick"]()
    pages = world["paged"]()
    assert len(pages) == 1 and "newcomer" in pages[0], pages


def test_an_unnamed_instance_takes_the_default_row_and_is_followed(world, tmp_path):
    # The public policy never names a client; the default row covers it.
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(tmp_path / "origin.git"), str(other)], check=True, env=_env())
    reg = json.loads((tmp_path / "registry.json").read_text())
    reg["instances"].append({"name": "a-client", "path": str(other)})
    (tmp_path / "registry.json").write_text(json.dumps(reg))
    pol = json.loads((tmp_path / "policy.json").read_text())
    pol["default"] = {"mode": "ff", "upstream": "@{u}", "page": False, "why": "fixture"}
    (tmp_path / "policy.json").write_text(json.dumps(pol))
    world["gain_commit"]("v2")
    world["tick"]()
    assert git(other, "rev-list", "--count", "HEAD..origin/main") == "0"
    assert (other / "job.sh").read_text() == "echo v2\n"
    assert world["paged"]() == []


def test_a_delegate_runs_its_owner_once_per_upstream_sha(world, tmp_path):
    calls = tmp_path / "owner.log"
    pol = json.loads((tmp_path / "policy.json").read_text())
    pol["targets"]["run"] = {"source": "skeleton", "mode": "delegate", "upstream": "origin/main",
                             "command": ["bash", "-c", f'echo "$X" >> "{calls}"'],
                             "env": {"X": "{path}"}, "why": "fixture"}
    (tmp_path / "policy.json").write_text(json.dumps(pol))
    world["tick"]()  # 0 behind: the owner never runs
    assert not calls.exists()
    world["gain_commit"]("v2")
    world["tick"]()
    world["tick"]()  # same sha, owner did not move it: not run again inside the hour
    assert calls.read_text().splitlines() == [str(world["run"])]
    world["gain_commit"]("v3")
    world["tick"]()  # main moved again: run again
    assert len(calls.read_text().splitlines()) == 2
    assert world["paged"]() == []  # the owner pages its own failures


def test_a_transient_busy_between_dirty_ticks_does_not_page_again(world):
    # PR #1192 review minor 2: dirty, busy, dirty paged the same dirt twice.
    seed = world["run"].parent / "seed"
    (seed / "other.sh").write_text("echo other\n")
    git(seed, "add", "other.sh")
    git(seed, "commit", "-q", "-m", "other")
    git(seed, "push", "-q", "origin", "main")
    world["tick"]()
    (world["run"] / "other.sh").write_text("echo a job wrote here\n")
    world["gain_commit"]("v2")
    world["tick"]()  # dirty: pages
    lock = world["run"] / ".git" / "index.lock"
    lock.write_text("")
    world["tick"]()  # busy: a transient tick
    lock.unlink()
    world["tick"]()  # dirty again, same dirt: no second page
    assert len(world["paged"]()) == 1, world["paged"]()


def test_an_unchanged_held_state_is_logged_once(world):
    # First live install: 5 diverged trees logged on every tick, 1440 repeat lines a day.
    git(world["run"], "commit", "-q", "--allow-empty", "-m", "local")  # ahead
    world["gain_commit"]("v2")  # and behind: diverged
    first, second = world["tick"](), world["tick"]()
    assert "run: diverged" in first and "Next: a merge by hand" in first
    assert "run: diverged" not in second
    assert "tick: diverged 1" in second  # the tally still names it every tick


def test_a_fast_forward_from_ok_is_still_logged(world):
    # PR #1194 review major: the held-state guard swallowed "fast-forwarded", so a tick
    # that moved a tree read the same as an idle one.
    world["tick"]()  # 0 behind: ok
    world["gain_commit"]("v2")
    out = world["tick"]()
    assert "run: ok: fast-forwarded 1 commits to origin/main, now 0 behind" in out, out


def test_the_default_registry_is_the_repo_root_copy():
    # PR #1192 review minor 1: TREE was q-system/, so the fallback never existed.
    import importlib.util
    spec = importlib.util.spec_from_file_location("cf_mod", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    old = os.environ.pop("KIPI_INSTANCE_REGISTRY", None)
    try:
        spec.loader.exec_module(m)
        assert m.registry_path() == REPO / "instance-registry.json"
        assert m.registry_path().is_file()
    finally:
        if old is not None:
            os.environ["KIPI_INSTANCE_REGISTRY"] = old


def test_a_stuck_busy_pages_once_not_every_hour(world, tmp_path):
    lock = world["run"] / ".git" / "index.lock"
    world["gain_commit"]("v2")
    lock.write_text("")
    env_state = world["state"]
    world["tick"]()
    # Age the busy state past the bound, twice, as two stuck hours would.
    for _ in range(2):
        s = json.loads((env_state / "run.json").read_text())
        s["since"] -= 7200
        (env_state / "run.json").write_text(json.dumps(s))
        world["tick"]()
        world["tick"]()
    pages = world["paged"]()
    assert len(pages) == 1 and pages[0].startswith("checkout-follow busy-stuck for run "), pages
    lock.unlink()
    world["tick"]()
    assert world["behind"]() == 0


def test_the_live_policy_covers_every_registry_instance_and_names_an_owner():
    doc = json.loads(POLICY.read_text())
    policy = doc["targets"]
    assert doc["default"]["mode"] == "merge" and doc["default"]["page"] is False
    assert [n for n, r in policy.items() if r.get("source") == "skeleton"] == ["kipi-system"]
    bad = []
    for name, row in list(policy.items()) + [("default", doc["default"])]:
        bad += policy_row_problems(name, row)
    assert bad == [], bad

    # A green live policy proves nothing unless the checks can fail, so each one is shown
    # rejecting the row it exists for, and a valid detach row is shown passing.
    long_why = "x" * 41
    assert policy_row_problems("m", {"mode": "teleport", "why": long_why})
    assert policy_row_problems("m", {"mode": "ff", "why": "short"})
    assert policy_row_problems("m", {"mode": "delegate", "why": long_why})
    assert policy_row_problems("m", {"mode": "detach", "upstream": "@{u}", "why": long_why})
    assert policy_row_problems(
        "m", {"mode": "detach", "upstream": "origin/HEAD", "branch": "main", "why": long_why})
    assert policy_row_problems(
        "m", {"mode": "detach", "upstream": "origin/HEAD", "why": long_why}) == []

    # The drift this file was RED on (ASK-7157, PR #1259 review): the script learned
    # `detach` and MODES above, its second copy, did not. Read the modes out of the script
    # so the next divergence fails on the copy, not on a correct policy row.
    src = SCRIPT.read_text()
    dispatched = set(re.findall(r'\bmode == "([a-z-]+)"', src))
    dispatched |= set(re.findall(r'\bmode != "([a-z-]+)"', src))  # the `ff` fall-through
    assert dispatched, "no mode dispatch found in checkout-follow.py; the regex went stale"
    assert dispatched == set(MODES), f"script dispatches {sorted(dispatched)}, MODES {sorted(MODES)}"


def test_no_row_runs_follow_main_and_the_ahead_checkouts_merge():
    # ASK-7062 step 6: follow_main.sh is retired in consulting. A delegate row still naming
    # it would exit 127, log `delegated` and page nobody, the silent stall this job ends.
    rows = json.loads(POLICY.read_text())["targets"]
    assert not [n for n, r in rows.items() if "follow_main" in json.dumps([r.get("command"), r.get("env")])]
    for n in ("ASK_AI_consultant", "ktlyst", "ktlyst_lawyer", "brag"):
        assert rows[n]["mode"] == "merge" and rows[n]["branch"] == "main" and rows[n]["page"], n


def test_the_job_is_pinned_and_ticks_every_five_minutes():
    text = re.sub(r"<!--.*?-->", "", PLIST.read_text(), flags=re.S)
    p = plistlib.loads(text.encode())
    assert p["Label"] == "com.kipi.checkout-follow"
    assert p["StartInterval"] == 300
    assert p["ProgramArguments"][-1].endswith("/scripts/checkout-follow.py")  # bash -lc "python3 <path>"
    assert p["EnvironmentVariables"]["KIPI_JOB_READS_PRIMARY"] == "1"
    # install-plist.sh wraps a pinned label in kipi-job-pinned.sh at render time.
    table = json.loads((QS / "job-checkouts.json").read_text())
    assert "com.kipi.checkout-follow" in table["pinned"]
