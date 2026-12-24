"""ASK-7719: a ticket's repeats are proven by GitHub, and nothing else passes for that proof.

`Hub` is the GitHub these tests talk to. The end-to-end tests put this file on PATH as `gh`, so
the real issue_runner.py runs against it. Run and job fields are the ones GitHub's API returned
for run 51486455688 (2026-12-23). Every way to fake a pass that ticket_passes.py names has a
test here that shows it refused, beside one good run that passes.
"""
import copy
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ticket_passes as tp  # noqa: E402

MAIN = "a" * 40


class Hub:
    """GitHub, as far as ticket_passes.py asks it. `mode` says what a started run does."""

    def __init__(self, mode="green", workflow=True, pushed=True):
        self.mode, self.workflow, self.pushed, self.runs, self.jobs, self.started = mode, workflow, pushed, [], {}, 0

    def add(self, title, passes, check="success", **over):
        rid = 1000 + len(self.runs)
        done = "success" if check == "success" else "failure"
        self.runs.insert(0, {"id": rid, "display_title": title, "path": tp.WORKFLOW_PATH, "head_sha": MAIN,
                             "event": "workflow_dispatch", "head_branch": "main", "status": "completed",
                             "conclusion": done, "run_attempt": 1, "html_url": f"https://github.test/{rid}", **over})
        self.jobs[str(rid)] = [
            {"name": f"pass {i}", "conclusion": "success" if i > 1 else done,
             "steps": [{"name": tp.CHECK_STEP, "conclusion": "success" if i > 1 else check}]} for i in passes]
        return self.runs[0]

    def api(self, path, *args, **_):
        def no(code):
            raise tp.NoAnswer(f"HTTP {code}")
        if self.mode == "down":
            no(503)
        if path.count("/") == 2:
            return {"default_branch": "main"}
        rest = path.split("/", 3)[3]
        if rest.endswith("/dispatches"):
            i = dict(re.match(r"inputs\[(\w+)\]=(.*)", a, re.S).groups() for a in args if a.startswith("inputs["))
            assert "ref=refs/heads/main" in args
            self.started += 1
            passes = json.loads(i["passes"])
            self.add(tp.title(i["tree"], i["digest"]), passes[:-1] if self.mode == "one missing" else passes,
                     check="failure" if self.mode == "red" else "success",
                     **({"status": "in_progress", "conclusion": None} if self.mode == "slow" else {}))
            return {}
        if rest.startswith("actions/workflows/"):
            return {"workflow_runs": copy.deepcopy(self.runs)} if self.workflow else no(404)
        if rest.startswith("commits/"):
            return {"sha": rest[8:]} if self.pushed else no(422)
        if rest.startswith("compare/"):
            return {"merge_base_commit": {"sha": MAIN}}
        if rest.startswith("contents/"):
            return {"sha": "file-on-main" if rest.split("=")[1] in ("main", MAIN) else "another-file"}
        rid = rest.split("/")[2]
        if "/jobs" in rest:
            return {"jobs": self.jobs[rid]}
        return next(r for r in self.runs if str(r["id"]) == rid)


if __name__ == "__main__":      # this file as `gh`
    import pickle
    box = Path(os.environ["FAKE_GH_BOX"])
    hub = pickle.loads(box.read_bytes())
    try:
        print(json.dumps(hub.api(*[a for a in sys.argv[2:]])))
    except tp.NoAnswer as exc:
        sys.exit(str(exc))
    finally:
        box.write_bytes(pickle.dumps(hub))
    sys.exit(0)

import pytest  # noqa: E402
import issue_runner as ir  # noqa: E402
import test_issue_runner_verifiable_green as base  # noqa: E402

TITLE = tp.title("t" * 40, "d" * 64)


def _facts(**run):
    hub = Hub()
    r = hub.add(TITLE, range(1, 6), **run)
    return {"run": r, "jobs": hub.jobs[str(r["id"])], "base": MAIN, "file_there": "f", "file_now": "f"}


def test_five_green_passes_of_the_same_tree_and_checks_are_a_proof():
    assert tp.problems(_facts(), TITLE, 5, "main") == []


@pytest.mark.parametrize("fake,says", [
    (lambda f: f["run"].update(display_title=tp.title("0" * 40, "d" * 64)), "another tree"),
    (lambda f: f["run"].update(display_title=tp.title("t" * 40, "0" * 64)), "other checks"),
    (lambda f: f["run"].update(path=".github/workflows/mine.yml"), "not a run of"),
    (lambda f: f["run"].update(event="push"), "not a run of"),
    (lambda f: f["run"].update(head_branch="sana/x"), "not a run of"),
    (lambda f: f.update(base="b" * 40), "is not on main"),
    (lambda f: f.update(file_there="mine"), "workflow file is not"),
    (lambda f: f["run"].update(conclusion="cancelled"), "ended cancelled"),
    (lambda f: f["run"].update(status="in_progress", conclusion=None), "ended in_progress"),
    (lambda f: f["run"].update(run_attempt=2), "run again"),
    (lambda f: f["jobs"].pop(), "4 of 5"),
    (lambda f: f["jobs"].__setitem__(4, f["jobs"][3]), "4 of 5"),
    (lambda f: f["jobs"][2].update(conclusion="cancelled"), "4 of 5"),
    (lambda f: f["jobs"][2]["steps"][0].update(conclusion="skipped"), "4 of 5"),
])
def test_each_fake_is_refused_and_named(fake, says):
    facts = _facts()
    fake(facts)
    assert says in "; ".join(tp.problems(facts, TITLE, 5, "main"))


# --- the pass on GitHub ----------------------------------------------------------------

def _pass(cwd, verb, checks, tree=None, digest=None):
    env = {**os.environ, "CHECKS": checks, "DIGEST": digest or tp.digest(checks), "PYTHONDONTWRITEBYTECODE": "1",
           "TREE": tree or tp._git(cwd, "rev-parse", "HEAD^{tree}")}
    return subprocess.run([sys.executable, str(HERE / "ticket_passes.py"), verb], cwd=cwd, env=env,
                          capture_output=True, text=True)


def test_a_pass_is_red_on_another_tree_other_checks_or_a_test_that_did_not_run(tmp_path):
    skips = base.REAL_TEST.replace("    def test_answer", "    @unittest.skipIf(True, 'no Mac')\n    def test_answer")
    repo = base._tool_repo(tmp_path, skips)
    cmd = "python3 tests/test_tool.py"
    here = tp.payload([(cmd, 0)])
    assert _pass(repo, "inputs", here).returncode == 0
    assert _pass(repo, "inputs", here, tree="0" * 40).returncode == 1
    assert _pass(repo, "inputs", here, digest="0" * 64).returncode == 1
    assert _pass(repo, "run", here).returncode == 0
    skipped = _pass(repo, "run", tp.payload([(cmd, 1)]))
    assert skipped.returncode == 1 and "0 tests ran here and 1 on the Mac" in skipped.stdout
    assert _pass(repo, "run", tp.payload([("exit 3", None)])).returncode == 1


# --- the whole verify, against the real runner ------------------------------------------

COUNTING = ("python3 -c \"import pathlib; p = pathlib.Path('.prd-os/count'); "
            "p.write_text(str(int(p.read_text()) + 1) if p.exists() else '1')\" && python3 tests/test_tool.py")


class Ticket:
    """One loaded ticket whose repeats count as slow, beside a fake GitHub."""

    def __init__(self, tmp_path, hub, test=base.REAL_TEST):
        import pickle
        tmp_path.mkdir(exist_ok=True)
        self.repo = base._repo(tmp_path, {"scripts/tool.py": base.TOOL, "tests/test_tool.py": test},
                               ["scripts/tool.py", "tests/test_tool.py"], COUNTING)
        for cmd in (["remote", "add", "origin", "https://github.com/o/r.git"], ["add", "-A"], ["commit", "-qm", "work"]):
            subprocess.run(["git", *cmd], cwd=self.repo, check=True, capture_output=True)
        self.box, self.state = tmp_path / "hub", tmp_path / "state"
        self.box.write_bytes(pickle.dumps(hub))
        bindir = tmp_path / "bin"
        bindir.mkdir()
        (bindir / "gh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{__file__}" "$@"\n')
        (bindir / "gh").chmod(0o755)
        self.env = {"PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_BOX": str(self.box),
                    "KIPI_STATE_DIR": str(self.state), "KIPI_LOCAL_REPEATS_S": "0"}

    def verify(self, *args, **env):
        return base._issue(self.repo, "verify", *args, env_extra={**self.env, **env})

    @property
    def runs_here(self):
        return int((self.repo / ".prd-os/count").read_text())

    @property
    def hub(self):
        import pickle
        return pickle.loads(self.box.read_bytes())

    @property
    def log(self):
        f = self.state / "ticket-repeats.jsonl"
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def test_the_repeats_run_on_github_and_the_mac_runs_each_check_once(tmp_path):
    t = Ticket(tmp_path, Hub())
    r = t.verify()
    assert r.returncode == 0, r.stderr
    rep = base._state(t.repo)["verified_green"]["repeats"]
    assert (rep["green"], rep["n"], rep["where"], t.runs_here, t.hub.started) == (5, 5, "github", 1, 1)
    assert [x["where"] for x in t.log] == ["github"]
    # The same code again takes the run that exists.
    assert t.verify().returncode == 0
    assert t.hub.started == 1 and t.runs_here == 2


@pytest.mark.parametrize("mode,says", [("red", "4 of 5"), ("one missing", "4 of 5")])
def test_a_red_or_missing_pass_is_refused_and_never_repeated_on_the_mac(tmp_path, mode, says):
    t = Ticket(tmp_path, Hub(mode))
    r = t.verify()
    assert r.returncode == 2 and says in r.stderr, r.stderr
    assert t.runs_here == 1 and not base._state(t.repo)["receipts"].get("verified")


def test_a_red_check_stands_so_nobody_repeats_until_it_is_green(tmp_path):
    t = Ticket(tmp_path, Hub("red"))
    t.verify()
    again = t.verify()
    assert again.returncode == 2 and "already failed on this code" in again.stderr
    assert t.hub.started == 1


@pytest.mark.parametrize("hub", [Hub("down"), Hub(workflow=False)], ids=["no reply", "no workflow"])
def test_no_answer_from_github_repeats_on_the_mac_and_says_so_in_the_log(tmp_path, hub):
    t = Ticket(tmp_path, hub)
    r = t.verify()
    assert r.returncode == 0, r.stderr
    assert t.runs_here == 5
    line = (t.state / "ticket-repeats.jsonl").read_text()
    ledger = json.loads((HERE.parents[2] / "q-system/.q-system/problem-classes.json").read_text())
    symptom = next(c for c in ledger["classes"] if c["id"] == "C21")["symptom"][0]
    assert symptom["log"].endswith("ticket-repeats.jsonl") and re.search(symptom["re"], line)


def test_passes_that_do_not_end_in_time_are_no_answer(tmp_path, monkeypatch):
    t, hub = Ticket(tmp_path, Hub()), Hub("slow")
    monkeypatch.setattr(tp, "_api", hub.api)
    with pytest.raises(tp.NoAnswer, match="did not end"):
        tp.prove(t.repo, [("x", 1)], 5, [], wait_s=0)


def test_code_github_does_not_have_is_refused_with_a_way_out(tmp_path):
    t = Ticket(tmp_path, Hub(pushed=False))
    r = t.verify()
    assert r.returncode == 2 and "is not pushed" in r.stderr and t.runs_here == 1
    (t.repo / "scripts/tool.py").write_text(base.TOOL + "\n")
    r = t.verify()
    assert r.returncode == 2 and "scripts/tool.py is not committed" in r.stderr
    r = t.verify("--here", "holds a secret plan")
    assert r.returncode == 0, r.stderr
    assert t.log[-1]["where"] == "mac" and t.log[-1]["why"] == "holds a secret plan"


def test_a_test_only_the_mac_can_run_stays_here_and_is_named(tmp_path):
    t = Ticket(tmp_path, Hub(), test="# mac_only: reads the Keychain\n" + base.REAL_TEST)
    r = t.verify()
    assert r.returncode == 0, r.stderr
    assert t.runs_here == 5 and t.hub.started == 0
    assert t.log[-1]["where"] == "mac-only" and "tests/test_tool.py" in t.log[-1]["why"]


def test_short_repeats_stay_on_the_mac(tmp_path):
    t = Ticket(tmp_path, Hub())
    assert t.verify(KIPI_LOCAL_REPEATS_S="60").returncode == 0
    assert t.runs_here == 5 and t.hub.started == 0 and t.log == []


# --- the pull request asks GitHub again --------------------------------------------------

def test_the_pull_request_refuses_a_receipt_github_does_not_confirm(tmp_path, monkeypatch):
    t = Ticket(tmp_path, Hub())
    assert t.verify().returncode == 0
    rec, hub = base._state(t.repo)["verified_green"]["repeats"]["github"], t.hub
    monkeypatch.setattr(tp, "_api", hub.api)
    ask = lambda **over: "; ".join(tp.recheck(t.repo, {**rec, **over}, [COUNTING], "o/r", 5))  # noqa: E731
    assert ask() == ""
    assert "not in o/r" in ask(repo="me/fork")
    assert "does not name" in ask(checks=tp.payload([("true", None)]))
    assert "not that commit's tree" in ask(tree="0" * 40)
    assert "cannot be read" in ask(run_id="typed")
    assert "passes are green" in ask(n=6)
    assert "this change asks for 5" in ask(n=1)
    hub.runs[0]["head_branch"] = "sana/x"
    assert "not a run of .github/workflows/ticket-passes.yml on main" in ask(branch="sana/x")
    hub.runs[0]["head_branch"] = "main"
    old = subprocess.run(["git", "commit-tree", "-m", "x", "HEAD^{tree}"], cwd=t.repo, capture_output=True, text=True)
    assert "not in this pull request" in ask(commit=old.stdout.strip())
    hub.mode = "down"
    assert "COULD NOT READ" in ask()


def test_a_closed_ticket_carries_its_passes_and_the_pull_request_reads_them(tmp_path, monkeypatch, capsys):
    import pickle

    import ci_reverify
    import test_size_class_depth as sized
    t = Ticket(tmp_path / "gh", Hub())
    for k, v in t.env.items():
        monkeypatch.setenv(k, v)
    repo = sized._sized_repo(tmp_path, {"scripts/tool.py": sized.SMALL_EDIT})
    subprocess.run(["git", "remote", "remove", "origin"], cwd=repo, capture_output=True)
    subprocess.run(["git", "remote", "add", "origin", "https://github.com/o/r.git"], cwd=repo, check=True)
    subprocess.run(["git", "update-ref", "refs/remotes/origin/main", "HEAD~1"], cwd=repo, check=True)
    before = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    sized._close_ready(repo)
    closed = sized._issue(repo, "close")
    assert closed.returncode == 0, closed.stdout + closed.stderr
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "close"], cwd=repo, check=True)
    paths = ir.Paths(repo)
    row = next(r for r in ci_reverify.closed_rows(repo, paths, before) if r.get("github_passes"))
    assert row["github_passes"]["repo"] == "o/r"
    hub = pickle.loads(t.box.read_bytes())
    monkeypatch.setattr(tp, "_api", hub.api)
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    assert ci_reverify.reverify(repo, before) == 0, capsys.readouterr().err
    monkeypatch.setattr(ci_reverify, "size_class", lambda root: {"class": "L"})
    assert ci_reverify.reverify(repo, before) == 1
    assert "2 passes, and this change asks for 5" in capsys.readouterr().err
    monkeypatch.undo()
    monkeypatch.setattr(tp, "_api", hub.api)
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    hub.runs[0]["conclusion"] = "failure"
    assert ci_reverify.reverify(repo, before) == 1
    assert "its GitHub passes: it ended failure" in capsys.readouterr().err
