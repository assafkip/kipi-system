"""ASK-7575: whose bytes a synced file holds, answered from git. Throwaway repos only."""
from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "scripts" / "skeleton_bytes.py"
_spec = importlib.util.spec_from_file_location("skeleton_bytes", SRC)
sb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sb)
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


def git(repo, *a):
    return subprocess.run(["git", "-C", str(repo), *a], env=ENV, check=True, capture_output=True, text=True).stdout.strip()


def commit(repo, files):
    for f, body in files.items():
        p = repo / f
        p.parent.mkdir(parents=True, exist_ok=True)
        if body is None:
            p.unlink()
        else:
            p.write_text(body)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "c")
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repos(tmp_path):
    sk, inst = tmp_path / "sk", tmp_path / "inst"
    for r in (sk, inst):
        r.mkdir()
        git(r, "init", "-q", "-b", "main")
    commit(sk, {"a.py": "a1\n", "b.py": "b1\n", "gone.py": "g\n"})
    commit(sk, {"a.py": "a2\n", "gone.py": None})
    commit(sk, {"b.py": "b2\n"})
    base = commit(inst, {"a.py": "a1\n", "b.py": "b1\n", "gone.py": "g\n", "own.md": "o\n"})
    return sk, inst, base


def test_an_exact_carry_is_ok_including_a_deletion(repos):
    sk, inst, base = repos
    head = commit(inst, {"a.py": "a2\n", "b.py": "b2\n", "gone.py": None})
    ok, why = sb.carry_ok(str(inst), base, head, str(sk))
    assert ok and "3 file(s) identical" in why, why


def test_versions_from_two_commits_are_not_one_carry(repos):
    """a.py old and b.py new never stood together in the skeleton, so nobody reviewed the pair."""
    sk, inst, base = repos
    commit(inst, {"a.py": "zz\n"})
    base = commit(inst, {"a.py": "a2\n"})
    head = commit(inst, {"a.py": "a1\n", "b.py": "b2\n"})
    assert sb.carry_ok(str(inst), base, head, str(sk))[0] is False


def test_one_foreign_byte_is_refused(repos):
    sk, inst, base = repos
    head = commit(inst, {"a.py": "a2\n", "own.md": "o2\n"})
    ok, why = sb.carry_ok(str(inst), base, head, str(sk))
    assert not ok and "own.md" in why


def test_a_dropped_exec_bit_is_not_the_skeletons_file(repos):
    sk, inst, base = repos
    commit(inst, {"a.py": "a2\n", "b.py": "b2\n", "gone.py": None})
    (inst / "a.py").chmod(0o755)
    git(inst, "add", "-A")
    git(inst, "commit", "-q", "-m", "x")
    assert sb.carry_ok(str(inst), base, "HEAD", str(sk))[0] is False


def test_a_carry_over_an_instance_edit_is_refused_and_named(repos):
    """consulting #1086 put the skeleton's version over 16 files a worker had edited."""
    sk, inst, _ = repos
    base = commit(inst, {"a.py": "a worker's edit\n"})
    head = commit(inst, {"a.py": "a2\n", "b.py": "b2\n", "gone.py": None})
    ok, why = sb.carry_ok(str(inst), base, head, str(sk))
    assert not ok and "overwrites 1 file(s)" in why and "a.py" in why
    assert sb.edited(str(inst), base, ["a.py", "b.py", "absent.py"], str(sk)) == ["a.py"]


def test_a_chmod_on_the_base_is_an_edit(repos):
    """PR #1488 round 1: the bytes were the skeleton's, the exec bit was a worker's."""
    sk, inst, _ = repos
    (inst / "b.py").chmod(0o755)
    git(inst, "add", "-A")
    git(inst, "commit", "-q", "-m", "worker makes it executable")
    base = git(inst, "rev-parse", "HEAD")
    (inst / "b.py").chmod(0o644)
    head = commit(inst, {"b.py": "b2\n"})
    assert sb.edited(str(inst), base, ["b.py"], str(sk)) == ["b.py"]
    assert sb.carry_ok(str(inst), base, head, str(sk))[0] is False


def test_only_merged_skeleton_commits_count(repos):
    """An unpushed commit in the skeleton checkout was reviewed by nobody."""
    sk, inst, base = repos
    git(sk, "update-ref", "refs/remotes/origin/main", "HEAD")
    commit(sk, {"b.py": "local only\n"})
    head = commit(inst, {"a.py": "a2\n", "gone.py": None, "b.py": "local only\n"})
    assert sb.carry_ok(str(inst), base, head, str(sk))[0] is False


def test_no_answer_from_git_is_exit_2(repos):
    _, inst, base = repos
    assert sb.main(["carry-ok", "--repo", str(inst), "--base", "no-such-ref", "--skeleton", str(inst)]) == 2


def test_unlanded_names_what_the_next_sync_would_write_over_or_delete(tmp_path):
    sk = tmp_path / "sk"
    subprocess.run(["git", "init", "-q", "-b", "main", str(sk)], env=ENV, check=True)
    shared, md = "q-system/.q-system/scripts/a.py", ".claude/rules/r.md"
    commit(sk, {shared: "v1\n", md: "r1\n", ".claude/settings.json": "{}\n", "plugins/kipi-core/p.py": "p1\n",
                "q-system/.q-system/scripts/retired.py": "x\n", ".claude/rules/retired.md": "x\n"})
    old = sb.blobs_at(str(sk), "HEAD")
    commit(sk, {shared: "v2\n", "q-system/.q-system/scripts/retired.py": None, ".claude/rules/retired.md": None})
    assert sb.unlanded(old, str(sk)) == []  # an older version of kipi-system is not the project's work
    mine = dict.fromkeys((shared, md, ".claude/settings.json", ".claude/rules/ours.md", "app/x.py",
                          "q-system/.q-system/scripts/ours.py", "q-system/memory/m.md",
                          "q-system/.q-system/scripts/retired.py", ".claude/rules/retired.md",
                          "plugins/kipi-core/ours.py", "plugins/our-own-plugin/x.py"), "100644 " + "0" * 40)
    assert sb.unlanded(mine, str(sk)) == [md, "plugins/kipi-core/ours.py", shared,
                                             "q-system/.q-system/scripts/retired.py"]
