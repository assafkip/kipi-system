#!/usr/bin/env python3
"""Pins worktree-clone.py and worktree-create-lib.sh (ASK-6653).

Contract under test (the helper never runs a plain checkout itself):
  0 = cloned tree published at <tree>
  3 = clone not used: nothing at <tree>, nothing registered for it (every failure
      before publish, unreadable own start time, clone disabled, no clonefile)
  1 = INFRA: after publish the repair, the back-rename and the rmtree all failed
The caller (worktree-create-lib.sh) runs the original plain `git worktree add` on 3.

The decision logic runs in-process with a copy stand-in for clonefile(2), so it
is exercised on Linux CI too. One subprocess test uses the real clonefile on
macOS. Real git repos under tmp_path only; nothing touches a live checkout.
"""
import importlib.util
import os
import shutil
import stat
import subprocess
import sys

import pytest

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")
SCRIPT = os.path.join(SCRIPTS, "worktree-clone.py")
LIB = os.path.join(SCRIPTS, "worktree-create-lib.sh")
DARWIN = sys.platform == "darwin"


def g(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, check=True).stdout


def load():
    spec = importlib.util.spec_from_file_location("worktree_clone", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def fake_clone(s, d, flags):
    """Stand-in for clonefile(2): a plain copy that keeps source mode bits, as clonefile does."""
    shutil.copy2(s, d, follow_symlinks=False)
    return 0


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "src"
    r.mkdir()
    g(r, "init", "-q", "-b", "main")
    g(r, "config", "user.email", "t@example.com")
    g(r, "config", "user.name", "t")
    (r / "a.txt").write_text("alpha\n")
    (r / "sub").mkdir()
    (r / "sub" / "b.bin").write_bytes(bytes(range(256)) * 64)
    (r / "run.sh").write_text("#!/bin/sh\n")
    os.chmod(r / "run.sh", 0o755)
    os.symlink("a.txt", r / "link")
    g(r, "add", "-A")
    g(r, "commit", "-q", "-m", "one")
    return r


def run(repo, tmp_path, name, base="HEAD", fn=fake_clone, mod=None):
    """In-process run with clonefile replaced by `fn` (None = no clone available)."""
    mod = mod or load()
    mod._clonefile = lambda: fn
    tree = tmp_path / name
    rc = mod.main(["--repo", str(repo), "--tree", str(tree), "--base", base, "--branch", "br-" + name])
    return tree, rc


def staging_left(tmp_path, repo):
    return [n for n in os.listdir(tmp_path) if ".cloning-" in n] or (
        ".cloning-" in g(repo, "worktree", "list", "--porcelain"))


def snapshot(root):
    out = {}
    for d, _, fs in os.walk(root):
        if ".git" in d.split(os.sep):
            continue
        for f in fs:
            if f == ".git" and d == str(root):
                continue  # a worktree's .git is a pointer file; not content
            p = os.path.join(d, f)
            rel = os.path.relpath(p, root)
            out[rel] = (os.readlink(p) if os.path.islink(p) else open(p, "rb").read(), os.stat(p, follow_symlinks=False).st_mode & 0o111)
    return out


def plain_tree(repo, tmp_path, name):
    t = tmp_path / name
    g(repo, "worktree", "add", "-q", "-b", "pl-" + name, str(t), "HEAD")
    return t


def test_clone_equals_base_clean_and_independent(repo, tmp_path, capsys):
    tree, rc = run(repo, tmp_path, "t1")
    assert rc == 0
    assert capsys.readouterr().out.strip() == "clone 4/4"
    assert g(tree, "status", "--porcelain") == ""
    assert snapshot(tree) == snapshot(repo)
    (tree / "a.txt").write_text("changed in clone\n")
    assert (repo / "a.txt").read_text() == "alpha\n"  # write in clone does not touch source


def test_dirty_source_file_does_not_leak(repo, tmp_path, capsys):
    (repo / "a.txt").write_text("DIRTY\n")
    (repo / "sub" / "b.bin").unlink()
    tree, _ = run(repo, tmp_path, "t2")
    assert capsys.readouterr().out.strip() == "clone 2/4"  # the 2 dirty ones not offered
    assert (tree / "a.txt").read_text() == "alpha\n"
    assert (tree / "sub" / "b.bin").read_bytes() == bytes(range(256)) * 64
    assert g(tree, "status", "--porcelain") == ""


def test_staged_source_edit_does_not_leak(repo, tmp_path, capsys):
    # Worktree-vs-index is clean after `git add`, so only a HEAD comparison sees it.
    (repo / "a.txt").write_text("STAGED\n")
    g(repo, "add", "a.txt")
    tree, _ = run(repo, tmp_path, "t6")
    assert capsys.readouterr().out.strip() == "clone 3/4"
    assert (tree / "a.txt").read_text() == "alpha\n"
    assert g(tree, "status", "--porcelain") == ""


def test_base_differs_from_source_head(repo, tmp_path, capsys):
    base = g(repo, "rev-parse", "HEAD").strip()
    (repo / "a.txt").write_text("two\n")
    (repo / "new.txt").write_text("new\n")
    g(repo, "add", "-A")
    g(repo, "commit", "-q", "-m", "two")
    tree, _ = run(repo, tmp_path, "t3", base=base)
    assert capsys.readouterr().out.strip() == "clone 3/4"  # a.txt cloned, then rewritten by git
    assert (tree / "a.txt").read_text() == "alpha\n"
    assert not (tree / "new.txt").exists()
    assert g(tree, "status", "--porcelain") == ""


def test_clone_unavailable_is_exit_3_with_nothing_left(repo, tmp_path, capsys):
    tree, rc = run(repo, tmp_path, "t4", fn=None)
    cap = capsys.readouterr()
    assert rc == 3 and cap.out.strip() == ""
    assert "worktree-clone:" in cap.err  # the reason is not silent
    assert not tree.exists() and not staging_left(tmp_path, repo)


def test_clone_failure_is_exit_3_with_nothing_left(repo, tmp_path, capsys):
    tree, rc = run(repo, tmp_path, "t5", fn=lambda s, d, f: -1)  # a non-APFS volume
    assert rc == 3
    assert "clonefile failed" in capsys.readouterr().err
    assert not tree.exists() and not staging_left(tmp_path, repo)


def test_cloned_file_mode_matches_plain_checkout(repo, tmp_path):
    os.chmod(repo / "a.txt", 0o400)  # a mode-only change: git tracks only the exec bit
    tree, _ = run(repo, tmp_path, "t7")
    plain = plain_tree(repo, tmp_path, "t7p")
    for rel in ("a.txt", "sub/b.bin", "run.sh"):
        assert stat.S_IMODE(os.stat(tree / rel).st_mode) == stat.S_IMODE(os.stat(plain / rel).st_mode), rel


def test_fault_after_add_is_exit_3_and_cleans_up(repo, tmp_path):
    mod = load()

    def boom(*a, **k):
        raise RuntimeError("injected: no space")

    mod.settle = boom
    tree, rc = run(repo, tmp_path, "t8", mod=mod)
    assert rc == 3
    assert not tree.exists() and not staging_left(tmp_path, repo)


def test_existing_tree_is_never_touched_and_no_staging_left(repo, tmp_path):
    # Round-2 race: a concurrent worker owns <tree>; removal on failure used to
    # delete THEIR tree. Build is private, publish is an atomic exclusive rename.
    tree = tmp_path / "t10"
    g(repo, "worktree", "add", "-q", "-b", "other", str(tree), "HEAD")
    (tree / "marker.txt").write_text("theirs\n")
    mod = load()
    mod._clonefile = lambda: fake_clone
    rc = mod.main(["--repo", str(repo), "--tree", str(tree), "--base", "HEAD", "--branch", "br-t10"])
    assert rc == 3
    assert (tree / "marker.txt").read_text() == "theirs\n"
    assert not staging_left(tmp_path, repo)


def test_publish_keeps_the_branch(repo, tmp_path):
    tree, rc = run(repo, tmp_path, "t11")
    assert rc == 0
    assert g(tree, "rev-parse", "--abbrev-ref", "HEAD").strip() == "br-t11"
    assert ".cloning-" not in g(repo, "worktree", "list", "--porcelain")


def _xattr_set(path, name, val):
    if DARWIN:
        subprocess.run(["xattr", "-w", name, val, str(path)], check=True)
    else:
        os.setxattr(path, name.encode(), val.encode())


def _xattr_list(path):
    if DARWIN:
        return subprocess.run(["xattr", str(path)], capture_output=True, text=True).stdout.split()
    return os.listxattr(path)


def test_cloned_file_carries_no_xattr(repo, tmp_path):
    try:
        _xattr_set(repo / "a.txt", "user.test" if not DARWIN else "com.example.test", "v")
    except OSError:
        pytest.skip("filesystem without user xattrs")

    def clone_with_xattr(s, d, flags):  # clonefile copies xattrs; so does this stand-in
        fake_clone(s, d, flags)
        for n in _xattr_list(os.fsdecode(s)):
            if "test" in n:
                _xattr_set(os.fsdecode(d), n, "v")
        return 0

    tree, _ = run(repo, tmp_path, "t12", fn=clone_with_xattr)
    assert not [n for n in _xattr_list(tree / "a.txt") if "test" in n]  # OS-added provenance is not ours


def test_failed_removal_is_reported_and_leaves_no_registration(repo, tmp_path, capsys, monkeypatch):
    mod = load()

    def boom(*a, **k):
        raise RuntimeError("injected")

    mod.settle = boom
    real_run = subprocess.run

    def run_no_remove(cmd, *a, **k):
        if "remove" in cmd:
            return subprocess.CompletedProcess(cmd, 1, b"", b"cannot remove")
        return real_run(cmd, *a, **k)

    monkeypatch.setattr(mod.subprocess, "run", run_no_remove)
    _, rc = run(repo, tmp_path, "t14", mod=mod)
    assert rc == 3
    assert "could not remove staging" in capsys.readouterr().err
    assert not staging_left(tmp_path, repo)  # rmtree + prune cleaned it


def test_tree_appearing_mid_run_survives_and_exit_is_3(repo, tmp_path):
    tree = tmp_path / "t15"

    def racer(s, d, flags):  # a concurrent worker creates <tree> while we clone
        if not tree.exists():
            tree.mkdir()  # EMPTY: os.rename would silently replace it, a no-replace rename must not
        return fake_clone(s, d, flags)

    _, rc = run(repo, tmp_path, "t15", fn=racer)
    assert rc == 3
    assert os.listdir(tree) == []
    assert not staging_left(tmp_path, repo)


def _dead_pid():
    p = subprocess.Popen(["true"])
    p.wait()
    return p.pid


def _orphan(repo, tmp_path, name, pid, start, branch):
    path = tmp_path / (".%s.cloning-%d-%d-abc123" % (name, pid, start))
    g(repo, "worktree", "add", "-q", "--no-checkout", "-B", branch, str(path), "HEAD")
    return path


def test_dead_pid_orphan_is_reaped_and_run_succeeds(repo, tmp_path):
    orphan = _orphan(repo, tmp_path, "t16", _dead_pid(), 1, "br-t16")  # holds the branch
    tree, rc = run(repo, tmp_path, "t16")
    assert rc == 0
    assert not orphan.exists()
    assert str(orphan) not in g(repo, "worktree", "list", "--porcelain")
    assert g(tree, "status", "--porcelain") == ""


def test_dead_orphan_is_reaped_even_when_the_clone_is_not_used(repo, tmp_path):
    # Reap runs first on EVERY path; otherwise an exit-3 run leaves the orphan holding
    # the branch and the plain fallback then fails on it.
    orphan = _orphan(repo, tmp_path, "t27", _dead_pid(), 1, "br-t27")
    _, rc = run(repo, tmp_path, "t27", fn=None)
    assert rc == 3
    assert not orphan.exists()


def test_dead_orphan_of_another_tree_name_is_reaped_too(repo, tmp_path):
    other = _orphan(repo, tmp_path, "t18x", _dead_pid(), 1, "other-branch")
    _, rc = run(repo, tmp_path, "t18")
    assert rc == 0
    assert not other.exists()


def test_recycled_pid_with_wrong_start_time_is_reaped(repo, tmp_path):
    mod = load()
    child = subprocess.Popen(["sleep", "30"])
    try:
        real = mod.proc_start(child.pid)
        assert real
        orphan = _orphan(repo, tmp_path, "t17", child.pid, real - 100, "br-t17")  # same branch we need
        tree, rc = run(repo, tmp_path, "t17", mod=mod)
        assert rc == 0 and not orphan.exists()
    finally:
        child.kill()
        child.wait()


def test_live_owner_with_matching_start_time_is_left_alone(repo, tmp_path):
    mod = load()
    child = subprocess.Popen(["sleep", "30"])
    try:
        orphan = _orphan(repo, tmp_path, "t20", child.pid, mod.proc_start(child.pid), "br-t20")
        _, rc = run(repo, tmp_path, "t20", mod=mod)  # branch is held by a live run: not stolen
        assert rc == 3
        assert orphan.exists()
        assert not (tmp_path / "t20").exists()
    finally:
        child.kill()
        child.wait()


def test_unreadable_start_time_of_a_live_owner_means_alive(repo, tmp_path):
    mod = load()
    child = subprocess.Popen(["sleep", "30"])
    try:
        orphan = _orphan(repo, tmp_path, "t25", child.pid, 12345, "br-t25")  # start differs, but...
        mod.proc_start = lambda pid: None  # ...it cannot be read, so it is not provably dead
        mod.reap_orphan_staging(str(repo), str(tmp_path / "t25"))
        assert orphan.exists()
    finally:
        child.kill()
        child.wait()


def test_own_start_time_unreadable_is_exit_3(repo, tmp_path, capsys):
    mod = load()
    mod.proc_start = lambda pid: None
    tree, rc = run(repo, tmp_path, "t26", mod=mod)
    cap = capsys.readouterr()
    assert rc == 3 and cap.out.strip() == ""
    assert "start time" in cap.err
    assert not tree.exists() and not staging_left(tmp_path, repo)


def _failing_repair(mod):
    real_run = subprocess.run

    def fail_repair(cmd, *a, **k):
        if "repair" in cmd:
            return subprocess.CompletedProcess(cmd, 1, b"", b"injected repair failure")
        return real_run(cmd, *a, **k)

    mod.subprocess.run = fail_repair
    return real_run


def _fail_back_rename(mod):
    real = mod.rename_noreplace
    calls = []

    def flaky(src, dst):
        calls.append(1)
        if len(calls) >= 2:
            raise OSError(1, "injected: back-rename failed")
        return real(src, dst)

    mod.rename_noreplace = flaky


def test_repair_failure_rolls_back_to_exit_3(repo, tmp_path):
    mod = load()
    mod._clonefile = lambda: fake_clone
    real_run = _failing_repair(mod)
    try:
        tree = tmp_path / "t19"
        rc = mod.main(["--repo", str(repo), "--tree", str(tree), "--base", "HEAD", "--branch", "br-t19"])
    finally:
        mod.subprocess.run = real_run
    assert rc == 3
    assert not tree.exists() and not staging_left(tmp_path, repo)


def test_failed_back_rename_removes_our_dir_and_exits_3(repo, tmp_path):
    mod = load()
    mod._clonefile = lambda: fake_clone
    _fail_back_rename(mod)
    real_run = _failing_repair(mod)
    try:
        tree = tmp_path / "t23"
        rc = mod.main(["--repo", str(repo), "--tree", str(tree), "--base", "HEAD", "--branch", "br-t23"])
    finally:
        mod.subprocess.run = real_run
    assert rc == 3
    assert not tree.exists()  # a non-worktree dir at <tree> would read as a collision
    assert not staging_left(tmp_path, repo)


def test_unremovable_tree_is_the_only_exit_1(repo, tmp_path):
    mod = load()
    mod._clonefile = lambda: fake_clone
    _fail_back_rename(mod)
    real_run = _failing_repair(mod)
    real_rmtree = mod.shutil.rmtree
    mod.shutil.rmtree = lambda *a, **k: None  # rmtree fails to remove anything
    try:
        tree = tmp_path / "t24"
        rc = mod.main(["--repo", str(repo), "--tree", str(tree), "--base", "HEAD", "--branch", "br-t24"])
    finally:
        mod.subprocess.run = real_run
        mod.shutil.rmtree = real_rmtree
    assert rc == 1  # INFRA: a directory we own is stuck at <tree>


def test_a_submodule_entry_is_never_offered_for_cloning():
    # A gitlink is a directory in the source; clonefile would copy it whole.
    out = (b"100644 blob aaaa\tsrc/a.py\0"
           b"160000 commit bbbb\tvendor/sub\0"
           b"120000 blob cccc\tlink\0")
    assert load().tracked_blobs(out) == [b"src/a.py", b"link"]


@pytest.mark.skipif(not DARWIN, reason="clonefile(2) is macOS only")
def test_real_clonefile_end_to_end(repo, tmp_path):
    tree = tmp_path / "real"
    r = subprocess.run([sys.executable, SCRIPT, "--repo", str(repo), "--tree", str(tree),
                        "--base", "HEAD", "--branch", "br-real"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().startswith("clone ")
    assert g(tree, "status", "--porcelain") == ""
    assert snapshot(tree) == snapshot(repo)
    (tree / "a.txt").write_text("changed in clone\n")
    assert (repo / "a.txt").read_text() == "alpha\n"


@pytest.mark.skipif(not DARWIN, reason="APFS block sharing is macOS only")
def test_clone_really_shares_blocks(repo, tmp_path):
    big = repo / "big.bin"
    with open(big, "wb") as f:
        for _ in range(256):
            f.write(b"\xab" * (1 << 20))
    g(repo, "add", "-A")
    g(repo, "commit", "-q", "-m", "big")
    before = shutil.disk_usage(tmp_path).free
    tree = tmp_path / "t22"
    r = subprocess.run([sys.executable, SCRIPT, "--repo", str(repo), "--tree", str(tree),
                        "--base", "HEAD", "--branch", "br-t22"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().startswith("clone ")
    used = before - shutil.disk_usage(tmp_path).free
    assert used < 64 * (1 << 20), "a byte copy of 256 MiB used %d MiB" % (used >> 20)


# ---- the worker's call site: worktree-create-lib.sh -------------------------------

def call_site(repo, tmp_path, helper_rc, name, pre=None, calls=1, real_helper=False):
    """Source the lib, run create_worktree `calls` times. With a stub helper exiting
    helper_rc, or (real_helper) the production `python3 "$helper"` line with the real
    helper and KIPI_WORKTREE_CLONE=0 (exit 3)."""
    stub = tmp_path / ("stub-%s.sh" % name)
    stub.write_text("#!/bin/sh\nexit %d\n" % helper_rc)
    stub.chmod(0o755)
    tree = tmp_path / name
    if pre:
        pre(tree)
    log = tmp_path / ("log-%s" % name)
    script = (
        'say(){ echo "SAY: $*" >>"%(log)s"; }\n'
        '. "%(lib)s"\n'
        'for i in $(seq %(n)d); do create_worktree; echo "RC=$?"; done\n'
    ) % {"log": log, "lib": LIB, "n": calls}
    env = dict(os.environ, TARGET_REPO=str(repo), TREE=str(tree), BASE="HEAD", BRANCH="br-" + name,
               LOG=str(log), ISSUE="ASK-1")
    if real_helper:
        env.update(SCRIPT_DIR=SCRIPTS, KIPI_WORKTREE_CLONE="0")
    else:
        env["WT_CLONE_HELPER"] = str(stub)
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)
    rcs = [int(l[3:]) for l in r.stdout.splitlines() if l.startswith("RC=")]
    say = log.read_text() if log.exists() else ""
    return tree, (rcs[0] if calls == 1 else rcs), say


def test_worker_rc0_uses_the_tree_without_a_plain_add(repo, tmp_path):
    tree, rc, _ = call_site(repo, tmp_path, 0, "w0")
    assert rc == 0 and not tree.exists()  # the stub published nothing, and nothing else ran


def test_worker_rc3_runs_the_original_plain_add(repo, tmp_path):
    tree, rc, _ = call_site(repo, tmp_path, 3, "w3")
    assert rc == 0
    assert g(tree, "status", "--porcelain") == ""
    assert (tree / "a.txt").read_text() == "alpha\n"


def test_worker_rc1_is_infra_and_never_claims(repo, tmp_path):
    tree, rc, say = call_site(repo, tmp_path, 1, "w1")
    assert rc != 0 and "is unusable" in say and "INFRA" not in say
    assert not tree.exists()  # no plain add was attempted


def test_worker_unregistered_dir_at_tree_is_infra_every_time(repo, tmp_path):
    tree, rcs, say = call_site(repo, tmp_path, 3, "w4", calls=2,
                               pre=lambda t: (t.mkdir(), (t / "x").write_text("x")))
    assert all(rc != 0 for rc in rcs) and len(rcs) == 2  # never claimed, twice running
    assert "INFRA" not in say  # the worker's call site says it, not the lib


def test_worker_gate_predicate_is_registration_not_directory(repo, tmp_path):
    # The worker's `if ! tree_registered` gate: a plain dir must NOT count as a tree.
    def probe(pre):
        t = tmp_path / ("gate-%d" % len(os.listdir(tmp_path)))
        pre(t)
        script = '. "%s"\ntree_registered && echo YES || echo NO\n' % LIB
        env = dict(os.environ, TARGET_REPO=str(repo), TREE=str(t))
        return subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env).stdout.strip()

    assert probe(lambda t: t.mkdir()) == "NO"
    assert probe(lambda t: g(repo, "worktree", "add", "-q", "-b", "gb%d" % len(os.listdir(tmp_path)), str(t), "HEAD")) == "YES"


def test_worker_production_line_runs_the_real_helper(repo, tmp_path):
    # No WT_CLONE_HELPER: the `python3 "$helper"` line itself runs. KIPI_WORKTREE_CLONE=0
    # makes the real helper exit 3, so the plain add follows.
    tree, rc, _ = call_site(repo, tmp_path, 0, "w6", real_helper=True)
    assert rc == 0
    assert (tree / "a.txt").read_text() == "alpha\n"
    assert "clone not used" in (tmp_path / "log-w6").read_text()  # the helper really ran


def test_worker_registered_tree_is_a_collision_not_infra(repo, tmp_path):
    def pre(t):
        g(repo, "worktree", "add", "-q", "-b", "mine", str(t), "HEAD")

    tree, rc, say = call_site(repo, tmp_path, 3, "w5", pre=pre)
    assert rc == 0 and "INFRA" not in say  # the claim step adjudicates it


def test_lib_never_says_infra_and_worker_call_site_owns_the_line():
    # #1063 review finding 1: terminal-states.json keys the worktree-create-failed row on
    # "could not create worktree" inside linear-worker.sh. The lib saying it moved the exit.
    lib = open(LIB).read()
    assert 'say "INFRA' not in lib
    worker = open(os.path.join(SCRIPTS, "linear-worker.sh")).read()
    i = worker.index("if ! create_worktree; then")
    assert 'say "INFRA: could not create worktree' in worker[i:i + 200]
    assert "continue" in worker[i:i + 300]


def test_owner_alive_compares_start_time_when_pid_is_not_signalable(monkeypatch):
    # #1063 review finding 2: PermissionError returned True without the start-time check.
    mod = load()

    def deny(pid, sig):
        raise PermissionError

    monkeypatch.setattr(mod.os, "kill", deny)  # os is shared: a bare assignment leaked into later tests
    monkeypatch.setattr(mod, "proc_start", lambda pid: 200)
    assert mod.owner_alive(1, 100) is False  # recycled pid: the name's start time is wrong
    assert mod.owner_alive(1, 200) is True
    monkeypatch.setattr(mod, "proc_start", lambda pid: None)
    assert mod.owner_alive(1, 100) is True  # unreadable = never reap on a doubt


def test_branch_contention_does_not_report_a_leaked_staging(repo, tmp_path, capsys):
    # #1063 review finding 4: the add failed, so no staging existed to "fail to remove".
    g(repo, "worktree", "add", "-q", "-b", "br-t30", str(tmp_path / "holder"), "HEAD")
    _, rc = run(repo, tmp_path, "t30")
    err = capsys.readouterr().err
    assert rc == 3 and "staging add failed" in err
    assert "could not remove staging" not in err


def test_prunable_tree_is_not_registered(repo, tmp_path):
    # #1063 review finding 3: a worktree whose directory is gone must not skip the create path.
    t = tmp_path / "gone"
    g(repo, "worktree", "add", "-q", "-b", "gone-b", str(t), "HEAD")
    shutil.rmtree(t)
    script = '. "%s"\ntree_registered && echo YES || echo NO\n' % LIB
    env = dict(os.environ, TARGET_REPO=str(repo), TREE=str(t))
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env).stdout.strip()
    assert out == "NO"


def test_clone_files_never_clones_a_dirty_path():
    # #1063 round 2: the guard was unpinned; settle() hid its deletion. Assert on `done`.
    mod = load()
    seen = []

    def fn(s, d, flags):
        seen.append(d)
        return 0

    import tempfile
    with tempfile.TemporaryDirectory() as src, tempfile.TemporaryDirectory() as dst:
        for n in ("a.txt", "b.txt"):
            open(os.path.join(src, n), "w").write("x")
        done, ok = mod.clone_files(fn, src, dst, [b"a.txt", b"b.txt"], {b"a.txt"})
    assert ok and done == [b"b.txt"] and len(seen) == 1


def test_locked_orphan_staging_is_reaped(repo, tmp_path):
    # #1063 round 2: a kill inside `worktree add` leaves git's `locked` marker; one --force
    # refuses it and prune honours it, so the branch stayed held for good.
    orphan = _orphan(repo, tmp_path, "t40", _dead_pid(), 1, "br-t40")
    g(repo, "worktree", "lock", "--reason", "initializing", str(orphan))
    tree, rc = run(repo, tmp_path, "t40")
    assert rc == 0 and not orphan.exists()
    assert g(tree, "status", "--porcelain") == ""


def test_unexpected_crash_exits_3_not_1(repo, tmp_path, capsys):
    mod = load()

    def boom(*a, **k):
        raise OverflowError("injected")

    mod.reap_orphan_staging = boom
    _, rc = run(repo, tmp_path, "t41", mod=mod)
    assert rc == 3 and "unexpected OverflowError" in capsys.readouterr().err
