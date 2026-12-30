"""ASK-7575: whose bytes a synced file holds, answered from git. Throwaway repos only."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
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


def hooks(*cmds, **more):
    return {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": c, **more} for c in cmds]}]}}


def test_settings_json_is_proven_by_making_the_merge_again(repos):
    """The updater writes it anew for each project: 6 of 12 sync PRs failed on this one file (ASK-7405)."""
    sk, inst, base = repos
    f, own = ".claude/settings.json", dict(hooks("own.sh", **{"async": True}), model="mine")
    commit(sk, {"settings-template.json": json.dumps(hooks("kipi.sh"))})
    base = commit(inst, {f: json.dumps(own)})
    spec = importlib.util.spec_from_file_location("ksm", Path(sb.SKELETON) / "kipi-settings-merge.py")
    ksm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ksm)
    made = ksm.merge_settings(hooks("kipi.sh"), own)
    assert "own.sh" in json.dumps(made) and "kipi.sh" in json.dumps(made) and made["model"] == "mine"

    def carry(settings):
        git(inst, "checkout", "-q", "--detach", base)
        return sb.carry_ok(str(inst), base, commit(inst, {"a.py": "a2\n", "b.py": "b2\n", f: settings}), str(sk))
    ok, why = carry(json.dumps(made))
    assert ok and "updater's merge" in why, why
    for other in (dict(made, model="other"), hooks("kipi.sh"), hooks("own.sh", "kipi.sh", "new.sh")):
        ok, why = carry(json.dumps(other))
        assert not ok and "not the updater's merge" in why, why
    assert "true" in json.dumps(made) and not carry(json.dumps(made).replace("true", "1"))[0]
    assert not carry(None)[0] and not carry("no json")[0]


def test_the_count_of_approvals_names_no_project(tmp_path, capsys):
    for name, body in (("a", {"light_reason": "sync carry, 3 file(s), and .claude/settings.json is the updater's merge"}),
                       ("b", {"light_reason": "size S"}), ("c", {"verdict": "BLOCK"}), ("d", [])):
        (tmp_path / f"{name}__pr-1.verdict.json").write_text(json.dumps(body))
    (tmp_path / "torn__pr-1.verdict.json").write_text("{")
    assert sb.main(["approved", "--records", str(tmp_path)]) == 0
    assert capsys.readouterr().out == "1 sync PR(s) approved with a remade settings.json\n"
    assert sb.main(["approved", "--records", str(tmp_path / "none")]) == 1


def test_a_file_the_skeleton_still_has_is_not_dropped_as_an_old_version(repos):
    """An older commit without b.py is no reason to take b.py out of a project (sp-472c13e9)."""
    sk, inst, _ = repos
    commit(sk, {"late.py": "l\n"})
    base = commit(inst, {"late.py": "l\n"})
    ok, why = sb.carry_ok(str(inst), base, commit(inst, {"late.py": None}), str(sk))
    assert not ok and "late.py" in why and "still has" in why, why


class Road:
    """The judge as GitHub's runner has it: a shallow checkout of kipi-system, the project only through GitHub."""
    CODE = ("q-system/.q-system/scripts/spec-merge-gate.py", "q-system/.q-system/scripts/skeleton_bytes.py",
            "kipi-update-shipped-blobs.py", "plugins/kipi-dsse/scripts", "plugins/prd-os/scripts")

    def __init__(self, tmp_path, sk, inst):
        self.sk, self.inst, self.ids = sk, inst, {"o/kipi": "1", "{owner}/{repo}": "2"}
        for path in self.CODE:
            src, to = Path(sb.SKELETON) / path, sk / path
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, to) if src.is_dir() else shutil.copy(src, to)
        self.tip = commit(sk, {"b.py": "b3\n"})
        self.runner = tmp_path / "o" / "kipi"
        (tmp_path / "remote" / "o").mkdir(parents=True)
        (tmp_path / "remote" / "o" / "kipi.git").symlink_to(sk / ".git")
        subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{tmp_path}/remote/o/kipi.git", str(self.runner)],
                       env=ENV, check=True)
        spec = importlib.util.spec_from_file_location("judge", self.runner / self.CODE[0])
        self.judge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.judge)
        self.judge.gh = self.gh

    def gh(self, args, cwd, until=None):
        if args[:2] == ["pr", "view"]:
            return json.dumps({"headRefOid": self.head})
        repo = next(a for a in args if a.startswith("repos/")).removeprefix("repos/")
        path = repo.removeprefix("{owner}/{repo}/")
        if path.startswith("compare/"):
            fork = git(self.inst, "merge-base", self.base, self.head)
            return json.dumps({"merge_base_commit": {"sha": fork}, "files": []})
        if path.startswith("git/trees/"):
            ref = path[10:].split("?")[0]
            rows = [x.split(None, 3) for x in git(self.inst, "ls-tree", "-r", self.base if ref == "HEAD" else ref).splitlines()]
            return json.dumps({"truncated": False, "tree": [dict(zip(("mode", "type", "sha", "path"), r)) for r in rows]})
        if path.startswith("git/blobs/"):
            return git(self.inst, "cat-file", "blob", path[10:])
        if repo not in self.ids:
            raise FileNotFoundError("HTTP 404")
        return self.ids[repo] + "\n"

    def says(self, base, files):
        git(self.inst, "checkout", "-q", "--detach", base)
        self.base, self.head = base, commit(self.inst, files)
        return self.judge.road("7", ".")


COPY = {"a.py": "a2\n", "b.py": "b2\n", "gone.py": None}


def test_the_road_judge_lets_an_exact_copy_through(repos, tmp_path):
    sk, inst, base = repos
    copied = git(sk, "rev-parse", "HEAD")   # not the newest commit: the sync PR is a day old
    road = Road(tmp_path, sk, inst)
    rc, line = road.says(base, COPY)
    assert rc == 0 and f"exact copy of kipi-system {copied[:12]}" in line, line


@pytest.mark.parametrize("change", [
    {"b.py": "b2 \n"}, {"own.md": "o2\n"}, {"new.py": "n\n"}, {".claude/settings.json": "{}\n"},
    {"b.py": None}, {"b.py": "never merged\n"}, {".prd-os/issues/ASK-1.md": "---\nstatus: in-progress\n---\n"}],
    ids=["one byte", "own file", "extra file", "merged settings", "deleted", "not on main", "an open order"])
def test_the_road_judge_keeps_the_normal_rule_for_anything_else(repos, tmp_path, change):
    sk, inst, base = repos
    road = Road(tmp_path, sk, inst)
    git(road.runner, "checkout", "-q", "-b", "side")
    commit(road.runner, {"b.py": "never merged\n"})
    rc, line = road.says(base, {**COPY, **change})
    assert rc == 2 and "exact copy" not in line, line


def test_the_road_judge_is_not_green_over_an_edit_that_landed_after_the_fork(repos, tmp_path):
    sk, inst, base = repos
    road = Road(tmp_path, sk, inst)
    road.says(base, COPY)
    git(inst, "checkout", "-q", "--detach", base)
    road.base = commit(inst, {"a.py": "a worker's edit\n"})
    assert road.judge.road("7", ".")[0] == 2


def test_the_road_judge_does_not_take_the_updaters_merge_as_a_copy(repos, tmp_path):
    """The reviewer's lane may: it reads that file's merge. The judge passes bytes only."""
    sk, inst, _ = repos
    commit(sk, {"settings-template.json": "{}"})
    base = commit(inst, {".claude/settings.json": json.dumps(hooks("own.sh"))})
    road = Road(tmp_path, sk, inst)
    rc, line = road.says(base, {**COPY, ".claude/settings.json": json.dumps(hooks("own.sh"), indent=1)})
    assert sb.carry_ok(str(inst), base, road.head, str(sk))[0], "the sample is no merge of the updater"
    assert rc == 2 and "exact copy" not in line, line


@pytest.mark.parametrize("fault", ["kipi-system itself", "no id", "empty id", "no history", "no main"])
def test_the_road_judge_that_cannot_tell_is_not_green(repos, tmp_path, fault):
    """In kipi-system a revert has the bytes of an older commit, so there this rule would pass it."""
    sk, inst, base = repos
    road = Road(tmp_path, sk, inst)
    if fault == "kipi-system itself":
        road.ids["{owner}/{repo}"] = "1"
    elif fault == "no id":
        del road.ids["o/kipi"]
    elif fault == "empty id":
        road.ids["{owner}/{repo}"] = ""
    elif fault == "no history":
        (tmp_path / "remote/o/kipi.git").unlink()
    else:
        git(road.runner, "fetch", "-q", "--unshallow")
        git(road.runner, "update-ref", "-d", "refs/remotes/origin/main")
    rc, line = road.says(base, COPY)
    assert rc == 2 and "no order of its own" in line, line
