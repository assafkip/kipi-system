"""cut-change.py cuts one change over the limit into parts and proves that no line is lost (ASK-3829).

A scratch origin with refs/pull/7/head stands in for GitHub: nothing here leaves the machine."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

CUT = Path(__file__).resolve().parents[1] / "scripts/cut-change.py"
ALLOW, DENY = "exit 0", """echo '{"hookSpecificOutput":{"permissionDecision":"deny"}}'"""


def lines(name, n, first=""):
    return first + "".join(f"{name}_{i} = {i}\n" for i in range(n - first.count("\n")))


class Rig:
    def __init__(self, tmp):
        self.tmp, self.clone, self.out = tmp, tmp / "clone", tmp / "out"
        self.env = {**os.environ, "HOME": str(tmp / "home"), "GIT_CONFIG_GLOBAL": "/dev/null",
                    **{f"GIT_{who}_{k}": "t@t.co" for who in ("AUTHOR", "COMMITTER") for k in ("NAME", "EMAIL")}}
        self.guard(ALLOW)
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(tmp / "acme/widget.git")], check=True)
        subprocess.run(["git", "clone", "-q", str(tmp / "acme/widget.git"), str(self.clone)],
                       check=True, capture_output=True)
        self.commit("main", {"README.md": "one\ntwo\nthree\n"})

    def guard(self, body):
        hook = self.tmp / "home/.claude/hooks/ps-archive-deny.sh"
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text(body + "\n")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.clone), *args], env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, ref, files):
        for name, text in files.items():
            path = self.clone / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-qm", f"work on {ref}")
        self.git("push", "-q", "origin", f"HEAD:{ref}")
        return self.git("rev-parse", "HEAD")

    def change(self, files, main=None):
        """The change under test as PR 7, and then what main got in the meantime."""
        self.head = self.commit("refs/pull/7/head", files)
        self.git("reset", "-q", "--hard", "origin/main")
        return self.commit("main", main) if main else None

    def cut(self, verb, slug="acme/widget#7", *more):
        r = subprocess.run([sys.executable, str(CUT), verb, slug, "--clone", str(self.clone), "--out", str(self.out),
                            *more], env=self.env, capture_output=True, text=True)
        assert r.stdout.strip(), r.stderr
        self.plan = json.loads((self.out / "plan.json").read_text()) if self.out.exists() else None
        return r.returncode, json.loads(r.stdout.strip().splitlines()[-1])


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


TWO = {"tool_a.py": lines("a", 100), "tests/test_tool_a.py": lines("ta", 60, "import tool_a\n"),
       "tool_b.py": lines("b", 120), "tests/test_tool_b.py": lines("tb", 100, "import tool_b\n")}


def test_parts_fit_hold_code_with_its_test_and_drop_what_main_has(rig):
    landed = rig.change({**TWO, "landed.py": "x = 1\n", ".prd-os/issues/ASK-1.md": "the old order\n"},
                        main={"landed.py": "x = 1\n"})
    rig.commit("main", {"landed.py": "x = 1\ny = 2\n"})   # main went on with it; the first commit is named
    code, answer = rig.cut("plan")
    plan = rig.plan
    assert (code, answer["outcome"], answer["parts"]) == (0, "ready", 2)
    assert {frozenset(p["files"]): p["lines"] for p in plan["parts"]} == {
        frozenset({"tool_a.py", "tests/test_tool_a.py"}): 160, frozenset({"tool_b.py", "tests/test_tool_b.py"}): 220}
    dropped = {f: d for d in plan["dropped"] for f in d["files"]}
    assert dropped["landed.py"]["commit"] == landed and ".prd-os/issues/ASK-1.md" in dropped
    assert plan["head"] == rig.head
    rig.git("rm", "-q", "landed.py")
    rig.commit("main", {})
    assert rig.cut("plan")[1]["parts"] == 3   # main took it back, so it is a part again


def test_a_change_of_the_mode_is_not_taken_for_landed(rig):
    (rig.clone / "run.sh").touch(mode=0o755)
    rig.change({"run.sh": "echo 1\n"}, main={"run.sh": "echo 1\n"})
    rig.cut("plan")
    assert [p["files"] for p in rig.plan["parts"]] == [["run.sh"]]


def test_a_call_through_an_import_that_is_not_new_is_seen(rig):
    rig.commit("main", {"alpha.py": "import jobs\n", "jobs.py": "x = 1\n"})
    rig.change({"alpha.py": "import jobs\n" + lines("a", 200) + "jobs.go()\n", "tests/test_alpha.py": "import alpha\n",
                "jobs.py": lines("j", 200), "tests/test_jobs.py": "import jobs\n"})
    assert rig.cut("plan")[0] == 0
    assert [("jobs.py" in p["files"], p["after"]) for p in rig.plan["parts"]] == [(True, []), (False, [1])]


def test_a_part_has_the_size_that_is_left_of_it_on_main(rig):
    landed = lines("a", 200) + "one\ntwo\nthree\n"
    rig.commit("main", {"rules.md": "one\ntwo\nthree\n"})
    rig.change({"rules.md": landed + lines("z", 120)}, main={"rules.md": landed})
    assert rig.cut("plan")[0] == 0 and rig.plan["parts"][0]["lines"] == 120


@pytest.mark.parametrize("old,new", [("+a_5 = 5\n", ""), ("+a_5 = 5\n", "+a_5 = 5\n+extra = 1\n")])
def test_prove_goes_red_when_a_line_is_lost_or_added(rig, old, new):
    rig.change({**TWO, ".prd-os/issues/ASK-1.md": "the old order\n"})
    assert rig.cut("prove")[0] == 2   # no plan yet
    rig.cut("plan")
    assert rig.cut("prove")[0] == 0
    part = next(p for p in rig.out.glob("*.patch") if old in p.read_text())
    text, count = part.read_text(), 100 + new.count("\n") - 1
    part.write_text(text.replace(old, new).replace("+1,100 @@\n+a_0", f"+1,{count} @@\n+a_0"))
    code, answer = rig.cut("prove")
    assert (code, answer["outcome"]) == (3, "not-equal") and "tool_a.py" in answer["why"]
    part.unlink()
    assert rig.cut("prove")[0] == 3
    rig.cut("plan")
    text = (rig.out / "plan.json").read_text()
    (rig.out / "plan.json").write_text(text.replace(rig.plan["merge_base"], "0" * 40))
    assert rig.cut("prove")[0] == 75   # git gave no answer, which is not "not equal"


def test_what_cannot_get_under_the_limit_is_named_with_its_size(rig):
    rig.change({**TWO, "big.py": lines("g", 200), "tests/test_big.py": lines("tg", 150, "import big\n")})
    code, answer = rig.cut("plan")
    assert (code, answer["outcome"]) == (10, "needs-a-hand-cut")
    assert answer["hand"] == [["big.py", 200], ["tests/test_big.py", 150]]
    assert all(p["lines"] < 300 for p in rig.plan["parts"] if p["state"] == "ready")
    assert sum(p["state"] == "ready" for p in rig.plan["parts"]) == 2


def test_a_conflict_with_main_is_named_and_not_solved(rig):
    rig.change({**TWO, "README.md": "one\nTWO\nthree\n"}, main={"README.md": "one\n2\nthree\n"})
    code, answer = rig.cut("plan")
    assert (code, answer["outcome"], answer["conflict"]) == (11, "conflict", ["README.md"])


def test_all_of_it_on_main_leaves_nothing_to_cut(rig):
    rig.change(TWO, main=TWO)
    assert rig.cut("plan")[0] == 12


@pytest.mark.parametrize("guard,slug,want", [(DENY, "acme/widget#7", 4), ("exit 1", "acme/widget#7", 75),
                                             (DENY, "acme/other#7", 4), (ALLOW, "acme/other#7", 2)])
def test_the_archive_and_a_wrong_clone_are_never_read(rig, guard, slug, want):
    rig.change(TWO)
    rig.guard(guard)
    assert rig.cut("plan", slug)[0] == want and not rig.out.exists()
