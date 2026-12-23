"""ASK-3829: the walk never leaves its copy of the repo behind, however it ends.

The copy is about 50 MB and the walk is for every ticket, so one left behind per run fills the
disk. The walk's body is replaced here by one that makes a real worktree of a scratch repo and
then ends the way the case says; the guard around it is the shipped one, run as a process.
"""
import importlib.util
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

DSSE = Path(__file__).resolve().parent
ROOT = DSSE.parents[2]

DRIVER = '''
import collections, sys
sys.path.insert(0, {dsse!r})
import road_walk
from pathlib import Path
end = {end!r}

def body(root, tree, box, repo, pr, ticket):
    road_walk._git(Path({repo!r}), "worktree", "add", "-q", "--detach", str(tree), "HEAD")
    print("COPY", tree, flush=True)
    if end == "stop":
        raise road_walk.Stop
    if end == "crash":
        raise RuntimeError("boom")
    if end == "hang":
        # What a check is: a shell under a shell under the runner, still writing in the copy.
        loop = "for i in $(seq 300); do mkdir -p $0/late; sleep 0.1; done"
        road_walk._run(["bash", "-c", "bash -c '" + loop + "' $0 & wait", str(tree)], tree)
    return {{"receipt": "r"}}

road_walk.walk = body
remove = road_walk._remove
road_walk._remove = lambda root, scratch: remove(Path({repo!r}), scratch)
usage = collections.namedtuple("usage", "free")
road_walk.shutil.disk_usage = lambda p: usage({free!r} * 2**20)
sys.exit(road_walk.main(["--repo", "o/n", "--pr", "1", "--ticket", "ASK-1", "--out", {out!r}]))
'''


@pytest.fixture
def world(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    for a in (["init", "-q"], ["config", "user.email", "t@t.co"], ["config", "user.name", "t"],
              ["commit", "-q", "--allow-empty", "-m", "x"]):
        subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True)
    (tmp_path / "tmp").mkdir()

    def start(end, free=99999):
        code = DRIVER.format(dsse=str(DSSE), end=end, repo=str(repo), out=str(tmp_path / "box"), free=free)
        return subprocess.Popen([sys.executable, "-c", code], text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, cwd=str(ROOT),
                                env={**os.environ, "TMPDIR": str(tmp_path / "tmp")})

    def copies():
        held = subprocess.run(["git", "worktree", "list"], cwd=repo, capture_output=True, text=True)
        return (list((tmp_path / "tmp/kipi-road-walk").glob("walk-*")), len(held.stdout.splitlines()) - 1)
    return start, copies


def _until_copied(p):
    line = p.stdout.readline()
    assert line.startswith("COPY "), line + p.stderr.read()
    return Path(line.split(" ", 1)[1].strip())


@pytest.mark.parametrize("end, code", [("close", 0), ("stop", 1), ("crash", 1)])
def test_the_copy_is_gone_when_the_walk_ends(world, end, code):
    start, copies = world
    p = start(end)
    out, err = p.communicate(timeout=60)
    assert "COPY" in out and p.returncode == code, out + err
    assert copies() == ([], 0)


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP])
def test_the_copy_is_gone_when_the_walk_is_stopped(world, sig):
    start, copies = world
    p = start("hang")
    tree = _until_copied(p)
    time.sleep(0.5)
    p.send_signal(sig)
    p.communicate(timeout=60)
    assert p.returncode == 128 + sig
    time.sleep(0.5)   # a check that outlived the walk would make the folder again
    assert copies() == ([], 0) and not tree.exists()


def test_a_kill_leaves_a_copy_and_the_next_walk_removes_it(world):
    start, copies = world
    p = start("hang")
    _until_copied(p)
    time.sleep(0.5)
    # The check has a group of its own, so it is stopped here the way a reboot would stop it.
    kids = subprocess.run(["pgrep", "-P", str(p.pid)], capture_output=True, text=True).stdout.split()
    p.kill()
    for k in kids:
        os.killpg(int(k), signal.SIGKILL)
    p.communicate(timeout=60)
    assert len(copies()[0]) == 1, "the kill was meant to leave a copy"
    q = start("close")
    out, err = q.communicate(timeout=60)
    assert q.returncode == 0 and "a killed walk left" in out, out + err
    assert copies() == ([], 0)


def test_a_second_walk_is_refused_and_leaves_the_first_alone(world):
    start, copies = world
    first = start("hang")
    tree = _until_copied(first)
    second = start("close")
    out, _ = second.communicate(timeout=60)
    assert second.returncode == 1 and "one at a time" in out
    assert tree.exists() and len(copies()[0]) == 1
    first.terminate()
    first.communicate(timeout=60)
    assert copies() == ([], 0)


def test_under_the_disk_floor_no_copy_is_made(world):
    start, copies = world
    p = start("close", free=5119)
    out, _ = p.communicate(timeout=60)
    assert p.returncode == 1 and "COPY" not in out and "5119 MB free" in out
    assert copies() == ([], 0)
    p = start("close", free=5120)
    assert "COPY" in p.communicate(timeout=60)[0] and p.returncode == 0


def test_the_floor_is_the_fleets_one_disk_floor():
    def load(name, path):
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod
    janitor = load("_janitor", ROOT / "q-system/.q-system/scripts/disk_janitor.py")
    assert load("_walk", DSSE / "road_walk.py").FLOOR_MB == janitor.FLOOR_GB * 1024
