"""ASK-7157: detached client runners follow merges without losing local work.

All Git repositories, policy, notification output and state live under tmp_path.
The production policy and plist are read only to check the existing job's wiring.
"""
import json
import os
import plistlib
import subprocess
import sys
from pathlib import Path

import pytest


QS = Path(__file__).resolve().parents[1]
SCRIPT = QS / "scripts" / "checkout-follow.py"


@pytest.fixture
def world(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_AUTHOR_NAME="fixture", GIT_AUTHOR_EMAIL="fixture@example.test",
        GIT_COMMITTER_NAME="fixture", GIT_COMMITTER_EMAIL="fixture@example.test",
        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
    )

    def git(path, *args):
        return subprocess.run(
            ["git", "-C", str(path), *args], env=env, check=True,
            capture_output=True, text=True, timeout=30,
        ).stdout.strip()

    origin, seed, client = (tmp_path / n for n in ("origin.git", "seed", "client"))
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    git(tmp_path, "clone", "-q", str(origin), str(seed))
    (seed / "test_held.py").write_text("assert 'v1'\n")
    (seed / "local.txt").write_text("original\n")
    git(seed, "add", ".")
    git(seed, "commit", "-q", "-m", "initial")
    git(seed, "push", "-q", "origin", "main")
    git(tmp_path, "clone", "-q", str(origin), str(client))
    git(client, "checkout", "-q", "-b", "sana/work")
    runners = tmp_path / "_runners"
    runners.mkdir()
    runner = runners / "client-main"
    git(client, "worktree", "add", "--detach", str(runner), "origin/main")
    before = git(runner, "rev-parse", "HEAD")
    policy, registry, pages = (tmp_path / n for n in ("policy.json", "registry.json", "pages.log"))
    policy.write_text(json.dumps({"targets": {"client-runners-main": {
        "paths_glob": str(runners / "*-main"), "mode": "detach",
        "upstream": "origin/HEAD", "page": True,
    }}}))
    registry.write_text(json.dumps({"instances": []}))
    notify = tmp_path / "notify.sh"
    notify.write_text(f'#!/bin/bash\nprintf "%s\\n" "$1" >> "{pages}"\n')
    env.update(
        KIPI_CHECKOUT_FOLLOW_POLICY=str(policy), KIPI_INSTANCE_REGISTRY=str(registry),
        KIPI_CHECKOUT_FOLLOW_STATE=str(tmp_path / "state"), KIPI_NOTIFY=str(notify),
    )

    def merge():
        git(seed, "checkout", "-q", "-b", "feature")
        (seed / "test_held.py").write_text("assert 'v2'\n")
        (seed / "heavy").mkdir()
        (seed / "heavy" / "data.txt").write_text("outside the sparse set\n")
        git(seed, "add", ".")
        git(seed, "commit", "-q", "-m", "updated holder")
        git(seed, "checkout", "-q", "main")
        git(seed, "merge", "-q", "--no-ff", "feature", "-m", "merge holder")
        git(seed, "push", "-q", "origin", "main")
        return git(seed, "rev-parse", "HEAD")

    def tick():
        result = subprocess.run(
            [sys.executable, str(SCRIPT)], env=env, capture_output=True,
            text=True, timeout=30,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout

    def paged():
        return pages.read_text().splitlines() if pages.exists() else []

    return dict(git=git, runner=runner, client=client, origin=origin, before=before,
                merge=merge, tick=tick, paged=paged, policy=policy)


def test_merged_origin_reaches_detached_runner_in_one_tick(world):
    w = world
    want = w["merge"]()
    assert want != w["before"]
    assert w["git"](w["runner"], "rev-parse", "HEAD") == w["before"]
    out = w["tick"]()
    assert w["git"](w["runner"], "rev-parse", "HEAD") == want, out
    assert w["git"](w["runner"], "rev-parse", "--abbrev-ref", "HEAD") == "HEAD"
    assert (w["runner"] / "test_held.py").read_text() == "assert 'v2'\n"
    assert w["git"](w["client"], "branch", "--show-current") == "sana/work"
    assert w["git"](w["client"], "rev-parse", "HEAD") == w["before"]
    assert "fast-forwarded" in out
    assert "fast-forwarded" not in w["tick"]()
    assert w["paged"]() == []


@pytest.mark.parametrize("staged", [False, True])
def test_dirty_runner_stays_untouched_and_pages_once(world, staged):
    w = world
    # Origin changes a DIFFERENT file, so Git alone would permit the move.
    local = w["runner"] / "local.txt"
    local.write_text("local edit\n")
    if staged:
        w["git"](w["runner"], "add", "local.txt")
    status = w["git"](w["runner"], "status", "--porcelain")
    w["merge"]()
    assert "client-runners-main-client-main: dirty:" in w["tick"]()
    w["tick"]()
    assert w["git"](w["runner"], "rev-parse", "HEAD") == w["before"]
    assert local.read_text() == "local edit\n"
    assert w["git"](w["runner"], "status", "--porcelain") == status
    assert len(w["paged"]()) == 1
    assert w["paged"]()[0].startswith("checkout-follow dirty for client-runners-main-client-main ")


@pytest.mark.parametrize("condition", ["off-branch", "diverged", "busy", "fetch-failed"])
def test_unsafe_or_failing_runner_is_logged_and_not_moved(world, condition):
    w = world
    if condition == "off-branch":
        w["git"](w["runner"], "checkout", "-q", "-b", "someone-elses-work")
    elif condition == "diverged":
        w["git"](w["runner"], "commit", "-q", "--allow-empty", "-m", "local work")
    elif condition == "busy":
        gitdir = Path(w["git"](w["runner"], "rev-parse", "--absolute-git-dir"))
        (gitdir / "index.lock").write_text("")
    before = w["git"](w["runner"], "rev-parse", "HEAD")
    w["merge"]()
    if condition == "fetch-failed":
        w["git"](w["client"], "remote", "set-url", "origin", str(w["origin"] / "missing"))
    assert f"client-runners-main-client-main: {condition}:" in w["tick"]()
    assert w["git"](w["runner"], "rev-parse", "HEAD") == before
    if condition != "busy":
        assert len(w["paged"]()) == 1


def test_sparse_set_survives_refresh(world):
    w = world
    w["git"](w["runner"], "sparse-checkout", "set", "--no-cone", "/test_held.py")
    sparse = w["git"](w["runner"], "sparse-checkout", "list")
    want = w["merge"]()
    out = w["tick"]()
    assert w["git"](w["runner"], "rev-parse", "HEAD") == want, out
    assert w["git"](w["runner"], "sparse-checkout", "list") == sparse
    assert (w["runner"] / "test_held.py").read_text() == "assert 'v2'\n"
    assert not (w["runner"] / "heavy").exists()
    assert not (w["runner"] / "local.txt").exists()


def test_origin_head_can_name_a_default_other_than_main(world):
    w = world
    want = w["merge"]()
    w["git"](w["client"], "fetch", "-q", "origin")
    w["git"](w["client"], "update-ref", "refs/remotes/origin/release", want)
    w["git"](w["client"], "push", "-q", "origin", f"{want}:refs/heads/release")
    w["git"](w["origin"], "symbolic-ref", "HEAD", "refs/heads/release")
    w["git"](w["client"], "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/release")
    assert "to origin/release" in w["tick"]()
    assert w["git"](w["runner"], "rev-parse", "HEAD") == want


def test_missing_origin_head_falls_back_to_main(world):
    w = world
    w["git"](w["client"], "symbolic-ref", "-d", "refs/remotes/origin/HEAD")
    want = w["merge"]()
    out = w["tick"]()
    assert w["git"](w["runner"], "rev-parse", "HEAD") == want, out


def test_no_matching_runners_is_silent(world):
    policy = json.loads(world["policy"].read_text())
    policy["targets"]["client-runners-main"]["paths_glob"] += "-absent"
    world["policy"].write_text(json.dumps(policy))
    assert "client-runners-main" not in world["tick"]()
    assert world["paged"]() == []


def test_existing_job_wires_runner_policy_inside_one_hour():
    row = json.loads((QS / "checkout-follow.json").read_text())["targets"]["client-runners-main"]
    assert row["mode"] == "detach"
    assert row["paths_glob"] == "~/projects/_runners/*-main"
    assert row["upstream"] == "origin/HEAD"
    assert row["page"] is True
    plist = plistlib.loads((QS / "scripts" / "com.kipi.checkout-follow.plist").read_bytes())
    assert 0 < plist["StartInterval"] <= 3600
    assert plist["ProgramArguments"][-1].endswith("/scripts/checkout-follow.py")
    assert plist["Label"] in json.loads((QS / "job-checkouts.json").read_text())["pinned"]
