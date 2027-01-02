"""cut-change.py apply opens every part once and closes the original last (ASK-3829). `gh` is a file here."""
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cut_change import TWO, Rig, lines  # noqa: E402

GH = """#!%s
import json, sys
a, path = sys.argv[1:], %r
db = json.load(open(path))
get = lambda flag: a[a.index(flag) + 1]
if a[1] == "view":
    print(json.dumps(db["old"]))
elif a[1] == "list":
    print(json.dumps([p for p in db["new"] if p["head"] == get("--head")]))
elif a[1] == "create":
    db["new"].append({"state": "OPEN", "head": get("--head"), "title": get("--title"), "body": get("--body"),
                      "url": "https://x/pull/%%d" %% (8 + len(db["new"]))})
    print("made it\\n" + db["new"][-1]["url"])
elif a[1] == "close":
    db["old"]["state"], db["closed"] = "CLOSED", db.get("closed", []) + [get("--comment")]
json.dump(db, open(path, "w"))
"""
ROAD = """import pathlib, sys
a = sys.argv
order = pathlib.Path(a[a.index("--repo-root") + 1], ".prd-os/issues", a[a.index("--order") + 1] + ".md")
order.parent.mkdir(exist_ok=True)
order.write_text("open\\n")
"""


@pytest.fixture
def rig(tmp_path):
    rig = Rig(tmp_path)
    rig.db, gate = tmp_path / "gh.json", tmp_path / "home/.config/kipi/focus-gate/hooks/focus_gate.py"
    review = {"body": "## Verdict: REQUEST CHANGES\n\nFindings: 1 (major 1).\nsecret detail", "url": "https://x/c1",
              "authorAssociation": "OWNER"}
    alien = {**review, "body": "Verdict: APPROVE. Findings: 9.", "url": "https://x/c2", "authorAssociation": "NONE"}
    rig.db.write_text(json.dumps({"old": {"title": "Two tools (ASK-12)", "state": "OPEN", "comments": [review, alien]},
                                  "new": []}))
    for path, text in ((tmp_path / "bin/gh", GH % (sys.executable, str(rig.db))), (tmp_path / "road.py", ROAD),
                       (gate, "")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(0o755)
    rig.gate, rig.road = gate, tmp_path / "road.py"
    rig.env.update(PATH=f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}", KIPI_PRD_ROAD=str(tmp_path / "road.py"))
    rig.commit("main", {".prd-os/config.json": "{}\n"})
    rig.go = lambda *more: rig.cut("apply", "acme/widget#7", "--trees", str(tmp_path / "wt"), *more)
    rig.gh = lambda: json.loads(rig.db.read_text())
    rig.branches = lambda: rig.git("ls-remote", "origin", "refs/heads/sana/*")
    return rig


def test_apply_says_first_and_opens_only_when_told(rig):
    rig.change(TWO)
    rig.cut("plan")
    code, answer = rig.go()
    assert (code, answer["outcome"], rig.gh()["new"], rig.branches()) == (0, "dry", [], "")


def test_every_part_is_opened_once_and_then_the_original_is_closed(rig):
    rig.change(TWO)
    rig.cut("plan")
    code, answer = rig.go("--go")
    db, branches = rig.gh(), rig.branches()
    assert (code, answer["outcome"], db["old"]["state"], len(db["closed"])) == (0, "applied", "CLOSED", 1)
    assert [p["title"] for p in db["new"]] == ["Two tools, part 1 of 2 (ASK-12)", "Two tools, part 2 of 2 (ASK-12)"]
    assert all("#7" in b and "1 (major 1) https://x/c1" in b and "secret" not in b for b in [p["body"] for p in db["new"]])
    assert all(p["url"] in db["closed"][0] for p in db["new"])
    part = rig.git("diff", "--name-only", "origin/main", "origin/sana/ask-12-cut7-1").splitlines()
    assert part == [".prd-os/issues/ASK-12-cut7-1.md", *sorted(rig.plan["parts"][0]["files"])]
    assert rig.go("--go")[0] == 0 and rig.gh() == db and rig.branches() == branches


def test_a_conflict_holds_the_original_open_until_the_part_is_repaired(rig):
    rig.change({**TWO, "README.md": "one\nTWO\nthree\n"}, main={"README.md": "one\n2\nthree\n"})
    rig.cut("plan")
    code, answer = rig.go("--go")
    tree = rig.tmp / "wt/sana-ask-12-cut7-3"
    assert (code, [h["part"] for h in answer["held"]], len(rig.gh()["new"])) == (13, [3], 2)
    assert "fleet-run.sh build" in answer["held"][0]["next"] and str(tree) in answer["held"][0]["next"]
    assert rig.go("--go")[0] == 13 and rig.gh()["old"]["state"] == "OPEN"
    rig.git("-C", str(tree), "commit", "-qam", "with its markers")
    assert "marker" in rig.go("--go")[1]["held"][0]["why"]
    (tree / "README.md").write_text("one\nTWO, 2\nthree\n")
    (tree / "helper.py").write_text("x = 1\n")
    rig.git("-C", str(tree), "commit", "-qam", "without helper.py")
    assert "not committed" in rig.go("--go")[1]["held"][0]["why"]
    rig.git("-C", str(tree), "add", "-A")
    rig.git("-C", str(tree), "commit", "-qm", "repaired")
    assert rig.go("--go")[0] == 0 and len(rig.gh()["new"]) == 3 and rig.gh()["old"]["state"] == "CLOSED"
    assert "but for a repair" in rig.gh()["new"][2]["body"] and "it was repaired in" in rig.gh()["closed"][0]


def test_a_tree_that_a_killed_run_left_is_never_committed(rig):
    rig.change(TWO)
    rig.cut("plan")
    git, tree = rig.tmp / "bin/git", rig.tmp / "wt/sana-ask-12-cut7-1"
    git.write_text(f"""#!{sys.executable}
import os, sys
if "--index" in sys.argv:   # git dies in the middle of the patch, and a file is missing
    os.unlink(os.path.join(sys.argv[2], "README.md"))
    sys.exit(128)
os.execv({shutil.which("git")!r}, sys.argv)
""")
    git.chmod(0o755)
    assert rig.go("--go")[0] == 13
    git.unlink()
    held = rig.go("--go")[1]["held"][0]
    assert "killed" in held["why"] and "commit" not in held["next"] and rig.gh()["old"]["state"] == "OPEN"
    for n in (1, 2):
        rig.git("worktree", "remove", "--force", str(tree)[:-1] + str(n))
        rig.git("branch", "-D", f"sana/ask-12-cut7-{n}")
    assert rig.go("--go")[0] == 0 and len(rig.gh()["new"]) == 2


def test_a_part_that_does_not_apply_at_all_names_the_repair_every_time(rig):
    rig.commit("main", {"gone.py": "x = 1\n"})
    rig.change({**TWO, "gone.py": "x = 2\n"})
    rig.git("rm", "-q", "gone.py")
    rig.commit("main", {})
    rig.cut("plan")
    for _ in range(2):
        held = rig.go("--go")[1]["held"]
        assert len(held) == 1 and "fleet-run.sh build" in held[0]["next"] and "add -A --sparse" in held[0]["next"]


@pytest.mark.parametrize("break_it,want", [("no gate", 13), ("patch", 3)])
def test_nothing_is_opened_without_the_focus_gate_or_the_proof(rig, break_it, want):
    rig.change(TWO)
    rig.cut("plan")
    if break_it == "no gate":
        rig.gate.unlink()
    else:
        (rig.out / "part-1.patch").write_bytes((rig.out / "part-2.patch").read_bytes())
    assert rig.go("--go")[0] == want
    assert rig.gh()["new"] == [] and rig.branches() == "" and rig.gh()["old"]["state"] == "OPEN"


def test_only_an_open_part_of_this_plan_counts_and_the_gate_is_asked_every_time(rig):
    rig.change(TWO)
    rig.cut("plan")
    rig.road.write_text("import sys; sys.exit(75)")
    code, answer = rig.go("--go")
    assert (code, rig.gh()["new"]) == (13, []) and "fleet-run" not in answer["held"][0]["next"]
    rig.road.write_text(ROAD)
    rig.gate.write_text("import sys; sys.exit(2)")   # the trees stand already
    assert rig.go("--go")[0] == 13 and rig.gh()["new"] == []
    rig.gate.write_text("")
    assert rig.go("--go")[0] == 0
    db = rig.gh()
    db["old"]["state"] = "OPEN"
    for change in ({"state": "CLOSED"}, {"body": "Cut: of an older plan"}):
        new = [{**db["new"][0], **change}, db["new"][1]]
        rig.db.write_text(json.dumps({**db, "new": new}))
        assert rig.go("--go")[0] == 13 and rig.gh()["old"]["state"] == "OPEN"
    rig.git("checkout", "-q", rig.head)
    rig.change({**TWO, "tool_a.py": lines("a", 90)})
    rig.cut("plan")
    rig.db.write_text(json.dumps({**db, "new": []}))
    assert "older plan" in str(rig.go("--go")[1]["held"])
