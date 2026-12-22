#!/usr/bin/env python3
"""base_red.py: a commit refused by a test that is red on clean main is held, not charged (ASK-7814).

The refusals are real blocks from ~/.config/kipi/linear-worker.log of 2026-12-22, cut to
the hook, file-list, FAILED and count lines:
  chief-pair-order.txt  ASK-7544: green alone, red beside test_bot_dirs.py on clean main
  own-change.txt        ASK-7206: red only with that build's own change
  outside-state.txt     ASK-7517: grades files in another repo
Each is replayed against a small git repo in a temp folder, never a live one.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIX = HERE / "fixtures" / "base-red"
sys.path.insert(0, str(HERE.parent))
FAILS: list = []


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {name}")
    if not ok:
        FAILS.append(name)
        print(f"       {str(detail)[:400]}")


def git(cwd, *a):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                          check=True, capture_output=True, text=True, env=env).stdout.strip()


def put(root: Path, files: dict):
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)


def repo(tmp: Path, name: str, files: dict) -> Path:
    """A checkout with an origin whose main holds `files`."""
    seed, r = tmp / f"{name}-seed", tmp / name
    seed.mkdir()
    git(seed, "init", "-q", "-b", "main")
    put(seed, files)
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "seed")
    git(tmp, "clone", "-q", str(seed), str(r))
    return r


def push_main(r: Path, files: dict):
    seed = r.parent / f"{r.name}-seed"
    put(seed, files)
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "main moves")


def build(r: Path, issue: str, files: dict):
    """The refused build as the worker leaves it: a branch, and the edits in a stash."""
    git(r, "switch", "-qc", f"sana/{issue.lower()}")
    put(r, files)
    git(r, "add", "-A")
    git(r, "stash", "push", "-qm", f"{issue}: pre-commit refusal, clear_refused_edits")
    git(r, "switch", "-q", "main")


PAIR = {  # chief's shape: collecting test_bot_dirs.py leaves a stand-in behind
    "tests/test_bot_dirs.py": "import sys\nsys.modules['bots_stand_in'] = 1\n\n\ndef test_a():\n    pass\n",
    "tests/test_skills_import_isolated.py":
        "import sys\n\n\ndef test_skills_keeps_a_submodule_already_imported_from_its_own_folder():\n"
        "    assert 'bots_stand_in' not in sys.modules\n",
}
LUAR = "plugins/kipi-core/voiceloop/tests/test_luar_env_guard.py"
GREEN = ("import os\nimport unittest\n\n\n"
         "class LuarEnvGuard(unittest.TestCase):\n    def test_built_env_worker_keeps_the_hub_online(self):\n"
         "        assert os.path.exists('worker.py')\n")


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td).resolve()
        os.environ["KIPI_BASE_RED_LEDGER"] = str(tmp / "base-red.json")
        os.environ["KIPI_VERIFY_PYTHON"] = sys.executable
        import base_red as b
        led = lambda: json.loads((tmp / "base-red.json").read_text()) if (tmp / "base-red.json").exists() else {}
        text = {n: (FIX / f"{n}.txt").read_text() for n in ("chief-pair-order", "own-change", "outside-state")}

        # The real refusals name what they name.
        g = b.parse_refusal(text["chief-pair-order"])
        check("the chief refusal names its test and the files it ran beside",
              g and g[0]["suite"] == "." and len(g[0]["failed"]) == 1 and "test_bot_dirs.py" in g[0]["listed"], g)
        g = b.parse_refusal(text["outside-state"])
        check("a parametrized test in a suite keeps its suite and its node id",
              g and g[0]["suite"] == "q-system/.q-system/tests" and g[0]["failed"][0].endswith("path1]"), g)
        check("a check that is not pytest is never replayed",
              b.parse_refusal(text["chief-pair-order"] + "🥊 gitleaks: a secret (0.1 seconds)\n") is None)
        for other in ("shell:contracts", "ruff", "python syntax", "json parse", "mcp-denylist-namespaces"):
            check(f"a verify refusal that also names {other} is never replayed",
                  b.parse_refusal(text["own-change"].replace("(2/6): ", f"(2/6): {other} ")) is None)

        # Red on main only beside another file: base-red, held, named once.
        chief = repo(tmp, "chief", PAIR)
        build(chief, "ASK-7544", {"app.py": "x = 1\n"})
        rc, line = b.refusal("ASK-7544", str(chief), text["chief-pair-order"], now=1000)
        check("the chief pair is base-red, although the test is green alone", rc == b.NEW, (rc, line))
        key = next(iter(led()["tests"]))
        check("the hold names the stash the build is in",
              led()["held"]["ASK-7544"]["stash"] == git(chief, "rev-parse", "stash@{0}"), led())
        build(chief, "ASK-7573", {"other.py": "x = 1\n"})
        rc, line = b.refusal("ASK-7573", str(chief), text["chief-pair-order"], now=1100)
        check("a second ticket on the same test is held and alerts nobody", rc == b.KNOWN, (rc, line))
        check("no throwaway tree is left behind", "base-red-" not in git(chief, "worktree", "list"))

        # The build's own fault is still charged.
        cons = repo(tmp, "cons", {LUAR: GREEN, "plugins/kipi-core/voiceloop/worker.py": ""})
        build(cons, "ASK-7206", {"plugins/kipi-core/voiceloop/other.py": "x = 1\n"})
        rc, line = b.refusal("ASK-7206", str(cons), text["own-change"], now=1000)
        check("a test that is green on main is the build's own refusal",
              rc == b.NOT_BASE_RED and "ASK-7206" not in led()["held"], (rc, line))
        red = repo(tmp, "red", {LUAR: GREEN})
        build(red, "ASK-7206", {LUAR: GREEN + "\n# changed\n"})
        rc, line = b.refusal("ASK-7206", str(red), text["own-change"], now=1000)
        check("a build that edits the red test is not excused", rc == b.NOT_BASE_RED and "edits" in line, (rc, line))
        flaky = repo(tmp, "flaky", {LUAR: GREEN.replace(
            "assert os.path.exists('worker.py')",
            f"p = {str(tmp / 'ran')!r}\n        seen = os.path.exists(p)\n        open(p, 'w').close()\n        assert seen")})
        build(flaky, "ASK-7206", {"x.py": "x = 1\n"})
        rc, line = b.refusal("ASK-7206", str(flaky), text["own-change"], now=1000)
        check("a test that fails once and then passes on main excuses nothing", rc == b.NOT_BASE_RED, (rc, line))

        # The hold: cached, rechecked when main moves, released on green.
        check("a held ticket waits", "HELD" in b.held_line("ASK-7544", now=1200))
        check("a ticket with no hold is built", b.held_line("ASK-1", now=1200) == "")
        real, ran = b.run_files, []
        b.run_files = lambda *a: ran.append(1) or real(*a)
        b.held_line("ASK-7544", now=1300)
        check("the test is not run again while main has not moved", ran == [], ran)
        push_main(chief, {"note.md": "unrelated\n"})
        check("main moved and the test is still red: the ticket still waits",
              "HELD" in b.held_line("ASK-7544", now=1400) and ran == [1], ran)
        push_main(chief, {"tests/test_bot_dirs.py": "def test_a():\n    pass\n"})
        check("main moved and the test is green: the ticket is built", b.held_line("ASK-7544", now=1500) == "")
        check("the green test releases every ticket it held", key not in led()["tests"] and not led()["held"], led())
        b.run_files = real
        b.refusal("ASK-7573", str(repo(tmp, "chief2", PAIR)), text["chief-pair-order"], now=1000)
        build(tmp / "chief2", "ASK-7573", {"app.py": "x = 1\n"})
        b.refusal("ASK-7573", str(tmp / "chief2"), text["chief-pair-order"], now=1000)
        b.run_files = lambda *a: None
        check("a recheck that cannot be read builds the ticket and forgets the hold",
              led()["held"] and b.held_line("ASK-7573", now=9000) == "" and not led()["held"], led())
        b.run_files = real

        # PR #1482 round 1: half of what justified the hold went green.
        two = {"tests/test_a.py": "def test_a():\n    assert False\n\n\ndef test_b():\n    assert False\n"}
        half = repo(tmp, "half", two)
        build(half, "ASK-8", {"app.py": "x = 1\n"})
        both = "FAILED tests/test_a.py::test_a\nFAILED tests/test_a.py::test_b\n" + text["chief-pair-order"].splitlines()[-1]
        rc, line = b.refusal("ASK-8", str(half), both, now=1000)
        push_main(half, {"tests/test_a.py": two["tests/test_a.py"].replace("test_b():\n    assert False", "test_b():\n    pass")})
        check("a hold ends when only part of its evidence is still red",
              rc == b.NEW and b.held_line("ASK-8", now=1100) == "" and not led()["held"], (rc, line, led()))

        # Through ticket_step0.py, the door the worker uses.
        (tmp / "base-red.json").write_text(json.dumps({
            "tests": {"k": {"repo": str(chief), "suite": ".", "failed": ["tests/x.py::t"], "files": ["tests/x.py"],
                            "head": git(chief, "rev-parse", "origin/main"), "checked_at": 9e12}},
            "held": {"ASK-7544": {"tests": ["k"]}}}))
        # key shape is repo|suite|node; give the row its real one
        d = led()
        d["tests"]["chief|.|tests/x.py::t"] = d["tests"].pop("k")
        d["held"]["ASK-7544"]["tests"] = ["chief|.|tests/x.py::t"]
        (tmp / "base-red.json").write_text(json.dumps(d))
        for issue, want, rc_want in (("ASK-7544", "hold", 3), ("ASK-7545", "pass", 0)):
            p = subprocess.run([sys.executable, str(HERE.parent / "ticket_step0.py"), "--issue", issue],
                               input="Fix the weather reply", capture_output=True, text=True, timeout=120)
            check(f"step 0 on {issue}: {want}",
                  p.returncode == rc_want and json.loads(p.stdout)["decision"] == want, p.stdout + p.stderr)
    print("FAIL" if FAILS else "PASS", len(FAILS), "failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
