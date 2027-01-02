"""ASK-7719: a ticket's repeats are proven by GitHub, and nothing else passes for that proof.

`Hub` is the GitHub these tests talk to. The end-to-end tests put this file on PATH as `gh`, so
the real issue_runner.py and ci_reverify.py run against it. Run and job fields are the ones the
API returned for run 51486455688 (2026-12-23), and a run's title comes from the workflow file.

The tests named `faulty` replay what the review of PR #1569 found. They use only the commands and
that file, so they also run on that version's code, where each of them is red.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ticket_passes as tp  # noqa: E402

FLOWS = HERE.parents[2] / ".github/workflows"
MAIN, ELSEWHERE = "a" * 40, "b" * 40


class Hub:
    """GitHub, as far as these scripts ask it. `mode` says what a started run does."""

    def __init__(self, mode="green", workflow=True, pushed=True):
        self.mode, self.workflow, self.pushed = mode, workflow, pushed
        self.runs, self.jobs, self.started, self.edited = [], {}, 0, False

    @classmethod
    def load(cls, box: Path):
        hub = cls()
        vars(hub).update(json.loads(box.read_text()))
        return hub

    def save(self, box: Path):
        box.write_text(json.dumps(vars(self)))

    def add(self, title, passes, check="success", died=None, **over):
        """`died`: no pass got to the checks. "no machine" has no steps, "setup" a broken one."""
        rid = 1000 + len(self.runs)
        done = "success" if check == "success" and not died else "failure"
        self.runs.insert(0, {"id": rid, "display_title": title, "path": tp.WORKFLOW_PATH, "head_sha": MAIN,
                             "event": "workflow_dispatch", "head_branch": "main", "status": "completed",
                             "conclusion": done, "run_attempt": 1, "created_at": "2026-12-23T00:00:00Z",
                             "html_url": f"https://github.test/{rid}", **over})
        one = lambda c: [{"name": tp.CHECK_STEP, "conclusion": c}]  # noqa: E731
        self.jobs[str(rid)] = [
            {"id": i, "name": f"pass {i}", "conclusion": "failure", "steps": [] if died == "no machine" else one("skipped")}
            if died else
            {"id": i, "name": f"pass {i}", "conclusion": "success" if i > 1 else done,
             "steps": one("success" if i > 1 else check)} for i in passes]
        return self.runs[0]

    def start(self, inputs):
        name = re.search(r"^run-name: (.*)$", (FLOWS / tp.WORKFLOW).read_text(), re.M)[1]
        title = re.sub(r"\$\{\{ inputs\.(\w+) \}\}", lambda m: inputs[m[1]], name)
        passes = json.loads(inputs["passes"])
        return self.add(title, passes[:-1] if self.mode == "one missing" else passes,
                        check="failure" if self.mode == "red" else "success",
                        died=self.mode if self.mode in ("no machine", "setup") else None,
                        **({"status": "in_progress", "conclusion": None} if self.mode == "slow" else {}))

    def api(self, path, *args, **_):
        def no(code):
            raise tp.NoAnswer(f"HTTP {code}")
        if self.mode == "down":
            no(503)
        if path.count("/") == 2:
            return {"default_branch": "main"}
        rest, _, query = path.split("/", 3)[3].partition("?")
        ask = dict(re.findall(r"(\w+)=([^&]*)", query))
        if rest.endswith("/dispatches"):
            assert "ref=refs/heads/main" in args
            self.started += 1
            self.start(dict(re.match(r"inputs\[(\w+)\]=(.*)", a, re.S).groups() for a in args if a.startswith("inputs[")))
            return {}
        if rest.startswith("actions/workflows/"):
            at = 100 * (int(ask.get("page", 1)) - 1)
            return {"total_count": len(self.runs), "workflow_runs": self.runs[at:at + 100]} if self.workflow else no(404)
        if rest == "commits":
            return [{"sha": MAIN}]
        if rest.startswith("commits/"):
            return {"sha": rest[8:]} if self.pushed else no(422)
        if rest.startswith("compare/"):
            return {"merge_base_commit": {"sha": MAIN}}
        if rest.startswith("contents/"):
            return {"sha": "edited" if self.edited and ask["ref"] == "main" else "the file"} if self.workflow else no(404)
        if rest.startswith("git/trees/"):
            return {"sha": "other scripts" if ELSEWHERE in rest else "the scripts"}
        rid = rest.split("/")[2]
        if "/jobs" in rest:
            return {"total_count": len(self.jobs[rid]), "jobs": self.jobs[rid]}
        run = next(r for r in self.runs if str(r["id"]) == rid)
        if run["status"] == "in_progress" and self.mode != "slow":
            run.update(status="completed", conclusion="success")
        return run


if __name__ == "__main__":      # this file as `gh`
    box = Path(os.environ["FAKE_GH_BOX"])
    hub = Hub.load(box)
    try:
        print(json.dumps(hub.api(*sys.argv[2:])))
    except tp.NoAnswer as exc:
        sys.exit(str(exc))
    finally:
        hub.save(box)
    sys.exit(0)

import pytest  # noqa: E402
import issue_runner as ir  # noqa: E402
import test_issue_runner_verifiable_green as base  # noqa: E402
import test_size_class_depth as sized  # noqa: E402

# copy_of() met git's background maintenance: its lock file went away between the listing and the copy
# (runs 52432854506, 52636668663, 52771450673 and 53070036961). Every git started here leaves it off.
os.environ.update(GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="maintenance.auto", GIT_CONFIG_VALUE_0="false",
                  GIT_CONFIG_KEY_1="gc.auto", GIT_CONFIG_VALUE_1="0")

COUNTING = ("python3 -c \"import pathlib; p = pathlib.Path('.prd-os/count'); "
            "p.write_text(str(int(p.read_text()) + 1) if p.exists() else '1')\" && python3 tests/test_tool.py")


def git(repo, *args):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert r.returncode == 0, (args, r.stderr)
    return r.stdout.strip()


# --- one run, judged ---------------------------------------------------------------------

NAME = ("1" * 40, "2" * 40, "3" * 40)


def _facts():
    hub = Hub()
    r = hub.add(tp.title(*NAME, 5), range(1, 6))
    return {"run": r, "jobs": hub.jobs[str(r["id"])], "judge_ok": True}


def test_five_green_passes_of_the_same_tree_and_checks_are_a_proof():
    assert tp.problems(_facts(), *NAME, 5, "main") == []


def test_the_workflow_names_a_run_the_way_the_reader_reads_it():
    run = Hub().start({"tree": NAME[0], "code": NAME[1], "digest": NAME[2], "count": "2", "passes": "[1, 2]"})
    assert tp.named(run) == (*NAME, 2)


@pytest.mark.parametrize("fake,says", [
    (lambda f: f["run"].update(display_title=tp.title("0" * 40, *NAME[1:], 5)), "another tree or other checks"),
    (lambda f: f["run"].update(display_title=tp.title(*NAME[:2], "0" * 40, 5)), "another tree or other checks"),
    (lambda f: f["run"].update(path=".github/workflows/mine.yml"), "not a run of"),
    (lambda f: f["run"].update(event="push"), "not a run of"),
    (lambda f: f["run"].update(head_branch="sana/x"), "not a run of"),
    (lambda f: f.update(judge_ok=False), "are not the ones main had"),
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
    assert says in "; ".join(tp.problems(facts, *NAME, 5, "main"))


def test_a_run_from_a_tag_called_main_brings_its_own_judge_and_is_refused(monkeypatch):
    hub = Hub()
    monkeypatch.setattr(tp, "_api", hub.api)
    assert tp.read_run("o/r", hub.add("x", [1])["id"], "main")["judge_ok"]
    assert not tp.read_run("o/r", hub.add("x", [1], head_sha=ELSEWHERE)["id"], "main")["judge_ok"]


def test_a_listing_that_comes_back_short_is_no_answer(monkeypatch):
    monkeypatch.setattr(tp, "_api", lambda *_: {"total_count": 3, "workflow_runs": [{"id": 1}]})
    with pytest.raises(tp.NoAnswer, match="1 of 3"):
        tp.runs_of("o/r", "x")


def test_a_red_first_attempt_is_not_washed_by_a_green_second_one(monkeypatch):
    hub = Hub()
    run = hub.add("x", [1, 2], run_attempt=2)
    monkeypatch.setattr(tp, "_api", hub.api)
    assert tp.red_run("o/r", [run]) == ""
    hub.jobs["1000"].append({"id": 9, "name": "pass 2", "conclusion": "failure",
                             "steps": [{"name": tp.CHECK_STEP, "conclusion": "failure"}]})
    assert tp.red_run("o/r", [run])


# --- the pass on GitHub ----------------------------------------------------------------

def _pass(cwd, verb, checks, **over):
    env = {**os.environ, "CHECKS": checks, "DIGEST": tp.digest(checks), "PYTHONDONTWRITEBYTECODE": "1",
           "TREE": git(cwd, "rev-parse", "HEAD^{tree}"), "CODE": tp.code_id(cwd, "HEAD"), "COUNT": "2",
           "PASSES": "[1, 2]", **over}
    return subprocess.run([sys.executable, str(HERE / "ticket_passes.py"), verb], cwd=cwd, env=env,
                          capture_output=True, text=True)


def test_a_pass_is_red_on_anything_but_what_its_title_says(tmp_path):
    repo = base._tool_repo(tmp_path, base.REAL_TEST)
    checks = tp.payload([{"command": "python3 tests/test_tool.py"}])
    assert _pass(repo, "inputs", checks).returncode == 0
    for fake in ({"TREE": "0" * 40}, {"CODE": "0" * 40}, {"DIGEST": "0" * 40}, {"COUNT": "5"}):
        assert _pass(repo, "inputs", checks, **fake).returncode == 1, fake


def test_a_pass_is_red_when_a_test_did_not_run(tmp_path):
    skips = base.REAL_TEST.replace("    def test_answer", "    @unittest.skipIf(True, 'no Mac')\n    def test_answer")
    repo = base._tool_repo(tmp_path, skips)
    row = {"command": "python3 tests/test_tool.py"}
    assert _pass(repo, "run", tp.payload([{**row, "ran": 0}])).returncode == 0
    skipped = _pass(repo, "run", tp.payload([{**row, "ran": 1}]))
    assert skipped.returncode == 1 and "0 tests ran here and 1 on the Mac" in skipped.stdout
    assert _pass(repo, "run", tp.payload([{"command": "exit 3"}])).returncode == 1


# --- the whole verify, against the real runner ------------------------------------------

MADE = {}       # a starting state the real commands made, by what went into it


@pytest.fixture(scope="session", autouse=True)
def made(tmp_path_factory):
    MADE["at"] = tmp_path_factory.mktemp("made")


def copy_of(key, into, make):
    """`make(dir)` runs once per key, and each test gets its own copy (PR #1594: 816s on a busy Mac)."""
    if key not in MADE:
        at = MADE["at"] / str(len(list(MADE["at"].iterdir())))
        make(at)
        MADE[key] = at
    shutil.copytree(MADE[key], into, symlinks=True, dirs_exist_ok=True)


def test_git_keeps_no_background_lock_in_a_folder_these_tests_copy(tmp_path):
    """A copy is red when git's own upkeep takes its lock file away halfway (ASK-8288)."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    got = [subprocess.run(["git", "-C", str(tmp_path), "config", "--get", key], capture_output=True,
                          text=True).stdout.strip() for key in ("maintenance.auto", "gc.auto")]
    assert got == ["false", "0"]


class Ticket:
    """One loaded ticket whose repeats count as slow, beside a fake GitHub."""

    def __init__(self, tmp_path, hub, test=base.REAL_TEST, repo=None):
        tmp_path.mkdir(exist_ok=True)

        def make(at):
            at.mkdir()
            made = base._repo(at, {"scripts/tool.py": base.TOOL, "tests/test_tool.py": test},
                              ["scripts/tool.py", "tests/test_tool.py"], COUNTING)
            git(made, "add", "-A")
            git(made, "commit", "-qm", "work")
        if repo is None:
            copy_of(("loaded", test), tmp_path, make)
        self.repo = repo or tmp_path / "repo"
        subprocess.run(["git", "remote", "remove", "origin"], cwd=self.repo, capture_output=True)
        git(self.repo, "remote", "add", "origin", "https://github.com/o/r.git")
        bindir = tmp_path / "bin"
        bindir.mkdir()
        (bindir / "gh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{__file__}" "$@"\n')
        (bindir / "gh").chmod(0o755)
        self.place(tmp_path, self.repo, {})
        hub.save(self.box)

    def place(self, at, repo, env):
        self.repo, self.box, self.state = repo, at / "hub", at / "state"
        self.env = {"PATH": f"{at / 'bin'}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_BOX": str(self.box),
                    "KIPI_STATE_DIR": str(self.state), "KIPI_LOCAL_REPEATS_S": "0", "GITHUB_REPOSITORY": "o/r", **env}

    def run(self, *args, **env):
        return base._issue(self.repo, *args, env_extra={**self.env, **env})

    def verify(self, *args, **env):
        return self.run("verify", *args, **env)

    def change(self, **over):
        """GitHub as somebody else left it."""
        hub = self.hub
        vars(hub).update(over)
        hub.save(self.box)
        return hub

    @property
    def runs_here(self):
        return int((self.repo / ".prd-os/count").read_text())

    @property
    def hub(self):
        return Hub.load(self.box)

    @property
    def log(self):
        f = self.state / "ticket-repeats.jsonl"
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def test_the_repeats_run_on_github_and_the_mac_runs_each_check_once(tmp_path):
    t = Ticket(tmp_path, Hub())
    r = t.verify()
    assert r.returncode == 0, r.stderr
    rep = base._state(t.repo)["verified_green"]["repeats"]
    assert (rep["green"], rep["n"], rep["proof"]["where"], t.runs_here, t.hub.started) == (5, 5, "github", 1, 1)
    assert rep["proof"]["counts"] == [{"ran": 1, "skipped": 0}]
    assert [x["where"] for x in t.log] == ["github"]
    # The same code again takes the run that exists.
    assert t.verify().returncode == 0
    assert t.hub.started == 1 and t.runs_here == 2


def test_a_run_under_an_older_judge_is_not_taken_again(tmp_path):
    t = Ticket(tmp_path, Hub())
    assert t.verify().returncode == 0
    t.change(edited=True)
    assert t.verify().returncode == 0
    assert t.hub.started == 2


def test_a_missing_pass_is_refused_and_never_repeated_on_the_mac(tmp_path):
    t = Ticket(tmp_path, Hub("one missing"))
    r = t.verify()
    assert r.returncode == 2 and "4 of 5" in r.stderr, r.stderr
    assert t.runs_here == 1 and not base._state(t.repo)["receipts"].get("verified")


def test_a_red_check_stands_so_nobody_repeats_until_it_is_green(tmp_path):
    t = Ticket(tmp_path, Hub("red"))
    first = t.verify()
    assert first.returncode == 2 and "already failed on this code" in first.stderr
    t.change(mode="green")
    # A commit that changes only the runner's records is the same code.
    (t.repo / ".prd-os/issues/note.md").write_text("n\n")
    git(t.repo, "add", ".prd-os/issues/note.md")
    git(t.repo, "commit", "-qm", "records")
    again = t.verify()
    assert again.returncode == 2 and "refused before running anything" in again.stderr
    assert "starts a new count" in again.stderr
    assert t.hub.started == 1 and t.runs_here == 1
    # The way out of a random red: other code, or a mended test, is asked again.
    (t.repo / "scripts/tool.py").write_text(base.TOOL + "\n# mended\n")
    git(t.repo, "commit", "-qam", "mended")
    assert t.verify().returncode == 0
    assert t.hub.started == 2


@pytest.mark.parametrize("hub", [Hub("down"), Hub(workflow=False)], ids=["no reply", "no workflow"])
def test_no_answer_from_github_repeats_on_the_mac_and_says_so_in_the_log(tmp_path, hub):
    t = Ticket(tmp_path, hub)
    r = t.verify()
    assert r.returncode == 0, r.stderr
    assert t.runs_here == 5
    assert ("repeats probe-1" in r.stderr) == hub.workflow
    line = (t.state / "ticket-repeats.jsonl").read_text()
    ledger = json.loads((HERE.parents[2] / "q-system/.q-system/problem-classes.json").read_text())
    symptom = next(c for c in ledger["classes"] if c["id"] == "C21")["symptom"][0]
    assert symptom["log"].endswith("ticket-repeats.jsonl") and re.search(symptom["re"], line)


def test_passes_that_do_not_end_in_time_are_no_answer(tmp_path, monkeypatch):
    t, hub = Ticket(tmp_path, Hub()), Hub("slow")
    monkeypatch.setattr(tp, "_api", hub.api)
    with pytest.raises(tp.NoAnswer, match="did not end"):
        tp.prove(tp.ready(t.repo, []), [{"command": "x", "ran": 1}], 5, wait_s=0)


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

class Closed(Ticket):
    """A ticket closed through the real commands, its receipt committed on the PR branch."""

    def __init__(self, tmp_path, hub=None, **env):
        hub = hub or Hub()
        copy_of(("closed", json.dumps([vars(hub), env], sort_keys=True)), tmp_path,
                lambda at: at.mkdir() or self.close(at, hub, env))
        self.place(tmp_path / "gh", tmp_path / "repo", env)
        self.before = (tmp_path / "gh/before").read_text()

    def close(self, at, hub, env):
        super().__init__(at / "gh", hub, repo=sized._sized_repo(at, {"scripts/tool.py": sized.SMALL_EDIT}))
        self.env.update(env)
        (at / "gh/before").write_text(git(self.repo, "rev-parse", "HEAD"))
        saved = {k: os.environ.get(k) for k in self.env}
        os.environ.update(self.env)
        try:
            sized._close_ready(self.repo)
            r = self.run("close")
        finally:
            for k, v in saved.items():
                os.environ.pop(k) if v is None else os.environ.__setitem__(k, v)
        assert r.returncode == 0, r.stdout + r.stderr
        self.commit("close")

    def commit(self, message):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", message)

    def check(self, since=None, **env):
        """What the pull request's required check says."""
        return base._run(self.repo, HERE / "ci_reverify.py", "--base", since or self.before,
                         env_extra={**self.env, **env})

    def receipt(self):
        for name, _n, line in ir.ledger_fragments.iter_lines(ir.Paths(self.repo).receipts_path):
            if json.loads(line).get("closed_at"):
                return Path(name), json.loads(line)

    @property
    def key(self):
        return next(k for k in ("repeats", "github_passes") if k in self.receipt()[1])

    def said(self, **over):
        """The receipt says something else about its repeats."""
        path, row = self.receipt()
        row[self.key] = {**row[self.key], **over}
        path.write_text(json.dumps(row, sort_keys=True) + "\n")
        self.commit("another receipt")

    def forge(self, checks, n=2):
        """A real green run on the receipt's own tree, of other checks, and a receipt that names it."""
        text, tree = json.dumps(checks, separators=(",", ":")), self.receipt()[1][self.key]["tree"]
        hub = self.hub
        run = hub.start({"tree": tree, "code": getattr(tp, "code_id", lambda *_: "")(self.repo, tree), "checks": text,
                         "digest": tp.digest(text), "count": str(n), "passes": json.dumps(list(range(1, n + 1)))})
        hub.save(self.box)
        self.said(run_id=run["id"], checks=text, n=n, counts=[{k: c[k] for k in ("ran", "skipped")} for c in checks])


def test_the_pull_request_accepts_what_github_confirms(tmp_path):
    t = Closed(tmp_path)
    r = t.check()
    assert r.returncode == 0, r.stderr
    assert t.receipt()[1]["repeats"]["run_id"] == 1000


def test_the_pull_request_refuses_a_receipt_github_does_not_confirm(tmp_path):
    t = Closed(tmp_path)

    def says(text, **env):
        r = t.check(**env)
        assert r.returncode == 1 and text in r.stderr, r.stdout + r.stderr
    good = t.receipt()[1]["repeats"]
    t.said(run_id="typed")
    says("cannot be read")
    t.said(run_id=good["run_id"], n=1)
    says("1 passes, and this change asks for 2")
    t.said(n=good["n"], tree="0" * 40)
    says("is not in this pull request")
    t.said(tree=good["tree"])
    assert t.check().returncode == 0
    t.forge([{"command": "true", "ran": 1, "skipped": 0}])
    says("another tree or other checks")
    t.said(**good)
    hub = t.hub
    hub.runs[-1]["head_branch"] = "sana/x"
    hub.save(t.box)
    says("not a run of .github/workflows/ticket-passes.yml on main")
    t.change(mode="down")
    says("COULD NOT READ")


def test_a_run_that_has_not_ended_is_waited_for_and_then_refused(tmp_path, monkeypatch):
    t = Closed(tmp_path)
    hub = t.hub
    said = t.receipt()[1]["repeats"]
    hub.mode, hub.runs[0]["status"] = "slow", "in_progress"
    monkeypatch.setattr(tp, "_api", hub.api)
    assert "has not ended" in tp.recheck(t.repo, said, {"c": 1}, "o/r", 2, "HEAD", lambda _: [], True, wait_s=0)[0]


def test_a_short_ticket_may_repeat_on_the_mac_but_not_past_a_red_run(tmp_path):
    t = Closed(tmp_path, KIPI_LOCAL_REPEATS_S="600")
    assert t.receipt()[1]["repeats"]["why"] == "short" and t.hub.started == 0
    assert t.check().returncode == 0
    slow = t.check(KIPI_LOCAL_REPEATS_S="0")
    assert slow.returncode == 1 and "names no run on GitHub" in slow.stderr
    hub, tree = t.hub, git(t.repo, "rev-parse", "HEAD^{tree}")
    hub.add(tp.title(tree, tp.code_id(t.repo, "HEAD"), "0" * 40, 2), [1, 2], check="failure")
    hub.save(t.box)
    red = t.check()
    assert red.returncode == 1 and "a check failed on this code" in red.stderr


def test_a_repo_without_the_workflow_is_not_asked_for_passes(tmp_path):
    t = Closed(tmp_path, Hub(workflow=False))
    assert t.check().returncode == 0


def test_a_ticket_closed_without_passes_gets_them_after_the_fact(tmp_path):
    t = Closed(tmp_path, Hub("down"))
    t.change(mode="green")
    r = t.check()
    assert r.returncode == 1 and "issue_runner.py repeats probe-1" in r.stderr
    t.change(mode="red")
    r = t.run("repeats", "probe-1")
    assert r.returncode == 2 and "nothing written" in r.stderr and not git(t.repo, "status", "--porcelain")
    t.change(mode="green", runs=[], jobs={})
    r = t.run("repeats", "probe-1")
    assert r.returncode == 0, r.stderr
    t.commit("the passes")
    r = t.check()
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("which", ["the code that ran", "the code of the pull request"])
def test_a_red_run_counts_for_the_code_that_ran_and_for_the_code_that_merges(tmp_path, which):
    t = Closed(tmp_path)
    ran = t.receipt()[1]["repeats"]["tree"]
    (t.repo / "not-this-tickets-file.txt").write_text("came with main\n")
    t.commit("main merged in")
    assert t.check().returncode == 0
    rev = ran if which == "the code that ran" else "HEAD^{tree}"
    assert tp.code_id(t.repo, ran) != tp.code_id(t.repo, "HEAD")
    hub = t.hub
    hub.add(tp.title(git(t.repo, "rev-parse", rev), tp.code_id(t.repo, rev), "0" * 40, 2), [1, 2], check="failure")
    hub.save(t.box)
    r = t.check()
    assert r.returncode == 1 and "a check failed on this code" in r.stderr


def test_repeats_takes_only_a_closed_ticket_whose_checks_hold(tmp_path):
    t = Ticket(tmp_path, Hub())
    r = t.run("repeats", "probe-1")
    assert r.returncode == 2 and "is not closed" in r.stderr
    spec = t.repo / ".prd-os/issues/probe-1.md"
    spec.write_text(re.sub(r"(?m)^status:.*$", "status: closed", spec.read_text(), count=1))
    test = t.repo / "tests/test_tool.py"
    test.write_text(test.read_text().replace("unittest.main()", "sys.exit(3)").replace("import ", "import sys\nimport ", 1))
    git(t.repo, "commit", "-qam", "a check that is red")
    r = t.run("repeats", "probe-1")
    assert r.returncode == 2 and "repeats refused" in r.stderr and t.hub.started == 0
    test.write_text("# mac_only: reads the Keychain\n" + base.REAL_TEST)
    r = t.run("repeats", "probe-1")
    assert r.returncode == 0 and json.loads(r.stdout)["needed"] is False and t.hub.started == 0


# --- what the review of PR #1569 broke ----------------------------------------------------

def test_faulty_a_receipt_that_leaves_the_passes_out_is_refused(tmp_path):
    t = Closed(tmp_path)
    path, row = t.receipt()
    row.pop(t.key)
    path.write_text(json.dumps(row, sort_keys=True) + "\n")
    t.commit("no word about the repeats")
    assert t.check().returncode == 1


def test_faulty_code_that_changed_after_the_passes_is_refused(tmp_path):
    t = Closed(tmp_path)
    tool = t.repo / "scripts/tool.py"
    tool.write_text(tool.read_text() + "\nimport random\nFLAKY = random.random()\n")
    t.commit("new code after the passes")
    assert t.check().returncode == 1


def test_faulty_a_run_without_a_count_is_refused(tmp_path):
    t = Closed(tmp_path)
    t.forge([{"command": sized.FAST_CHECK, "ran": None, "skipped": None}])
    assert t.check().returncode == 1


def test_faulty_a_run_of_some_of_the_specs_checks_is_refused(tmp_path):
    t = Closed(tmp_path)
    spec = t.repo / ".prd-os/issues/probe-1.md"
    text = spec.read_text()
    line = next(x for x in text.splitlines() if x.lstrip().startswith("- ") and sized.FAST_CHECK in x)
    spec.write_text(text.replace(line, f"{line}\n{line.replace(sized.FAST_CHECK, sized.FAST_CHECK + ' -v')}", 1))
    t.commit("a second check, which no pass ran")
    r = t.check()
    assert r.returncode == 1, r.stdout + r.stderr


def test_faulty_a_newer_green_run_does_not_hide_a_red_one_at_verify(tmp_path):
    t = Ticket(tmp_path, Hub("red"))
    t.verify()
    hub = t.hub
    hub.add(hub.runs[0]["display_title"], range(1, 6))
    hub.save(t.box)
    assert t.verify().returncode == 2


def test_faulty_a_red_run_beside_the_named_green_one_is_refused_on_the_pull_request(tmp_path):
    t = Closed(tmp_path)
    hub = t.hub
    hub.add(hub.runs[0]["display_title"], [1, 2], check="failure")
    hub.save(t.box)
    assert t.check().returncode == 1


def test_faulty_a_red_run_is_not_forgotten_behind_a_hundred_newer_ones(tmp_path):
    t = Ticket(tmp_path, Hub("red"))
    t.verify()
    hub = t.hub
    hub.mode = "green"
    for _ in range(100):
        hub.add("ticket passes of somebody else", [1, 2])
    hub.save(t.box)
    assert t.verify().returncode == 2
    assert t.hub.started == 1


def test_faulty_here_does_not_replace_a_red_result(tmp_path):
    t = Ticket(tmp_path, Hub("red"))
    t.verify()
    r = t.verify("--here", "GitHub is flaky")
    assert r.returncode == 2 and "already failed on this code" in r.stderr


@pytest.mark.parametrize("mode", ["no machine", "setup"])
def test_faulty_a_run_that_never_reached_the_checks_is_no_answer(tmp_path, mode):
    t = Ticket(tmp_path, Hub(mode))
    r = t.verify()
    assert r.returncode == 0, r.stderr
    assert t.runs_here == 5


def test_faulty_only_the_newest_receipt_of_a_ticket_is_judged(tmp_path):
    t = Closed(tmp_path)
    path, row = t.receipt()
    old = {**row, "closed_at": "2020-01-01T00:00:00Z", t.key: {**row[t.key], "run_id": 1, "n": 1}}
    (path.parent / f"a{path.name}").write_text(json.dumps(old, sort_keys=True) + "\n")
    t.commit("the close before the reopen")
    r = t.check()
    assert r.returncode == 0, r.stderr


def test_faulty_an_edit_of_the_workflow_on_main_does_not_void_older_passes(tmp_path):
    t = Closed(tmp_path)
    t.change(edited=True)
    r = t.check()
    assert r.returncode == 0, r.stderr


def test_faulty_a_rebase_that_keeps_the_trees_keeps_the_passes(tmp_path):
    t = Closed(tmp_path)
    start = git(t.repo, "rev-parse", f"{t.before}~1")
    one = git(t.repo, "commit-tree", f"{t.before}^{{tree}}", "-p", start, "-m", "reworded")
    two = git(t.repo, "commit-tree", "HEAD^{tree}", "-p", one, "-m", "close")
    git(t.repo, "checkout", "-q", "--detach", two)
    r = t.check(start)
    assert r.returncode == 0, r.stderr


def test_faulty_another_tickets_merged_receipt_is_not_judged_here(tmp_path):
    """The step's own line from verify.yml, on GitHub's test merge, with a base.sha that main has left."""
    t = Closed(tmp_path)
    hub = t.hub
    hub.runs[0]["conclusion"] = "failure"       # nothing of that ticket holds any more
    hub.save(t.box)
    old_main = git(t.repo, "rev-parse", f"{t.before}~1")
    squash = git(t.repo, "commit-tree", "HEAD^{tree}", "-p", old_main, "-m", "that ticket, merged")
    git(t.repo, "checkout", "-q", "--detach", old_main)
    (t.repo / "other.txt").write_text("unrelated\n")
    t.commit("this pull request")
    mine = git(t.repo, "rev-parse", "HEAD")
    git(t.repo, "checkout", "-q", "--detach", squash)
    git(t.repo, "merge", "-q", "--no-ff", "-m", "refs/pull/2/merge", mine)
    step = re.search(r"run: (python3 plugins/kipi-dsse/scripts/ci_reverify\.py.*)$", (FLOWS / "verify.yml").read_text(), re.M)[1]
    r = subprocess.run(["bash", "-c", step.replace("plugins/kipi-dsse/scripts", str(HERE))], cwd=t.repo,
                       capture_output=True, text=True, env={**os.environ, **t.env, "GITHUB_WORKSPACE": str(t.repo)})
    assert r.returncode == 0 and "closes no issue" in r.stdout, r.stdout + r.stderr


def _main_test(text, body="self.assertTrue(True)"):
    return text.replace("class T(unittest.TestCase):",
                        f"class MainAdded(unittest.TestCase):\n    def test_main(self):\n        {body}\n\n"
                        "class T(unittest.TestCase):", 1)


def _main_merge(t, changes):
    """Advance main, merge the PR like GitHub, and run verify.yml's own reverify line."""
    head = git(t.repo, "rev-parse", "HEAD")
    old_main = git(t.repo, "rev-parse", f"{t.before}~1")
    git(t.repo, "checkout", "-q", "--detach", old_main)
    for rel, text in changes.items():
        path = t.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    t.commit("main moves on")
    git(t.repo, "merge", "-q", "--no-ff", "-m", "refs/pull/1788/merge", head)
    step = re.search(r"run: (python3 plugins/kipi-dsse/scripts/ci_reverify\.py.*)$",
                     (FLOWS / "verify.yml").read_text(), re.M)[1]
    return subprocess.run(["bash", "-c", step.replace("plugins/kipi-dsse/scripts", str(HERE))],
                          cwd=t.repo, capture_output=True, text=True,
                          env={**os.environ, **t.env, "GITHUB_WORKSPACE": str(t.repo)})


def test_main_adding_a_test_uses_the_pr_heads_count(tmp_path):
    t = Closed(tmp_path)
    r = _main_merge(t, {"tests/test_tool.py": _main_test(base.REAL_TEST)})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "main changed tests/test_tool.py" in r.stdout
    assert "python3 tests/test_tool.py: 2 tests here, 1 tests on the PR head" in r.stdout
    assert len(git(t.repo, "worktree", "list").splitlines()) == 1


def test_main_adding_a_failing_test_still_fails(tmp_path):
    t = Closed(tmp_path)
    r = _main_merge(t, {"tests/test_tool.py": _main_test(base.REAL_TEST, "self.fail('main is red')")})
    assert r.returncode == 1 and "check FAILED" in r.stderr, r.stdout + r.stderr


def test_main_added_test_does_not_excuse_a_short_receipt(tmp_path):
    t = Closed(tmp_path)
    t.forge([{"command": sized.FAST_CHECK, "ran": 0, "skipped": 0}])
    r = _main_merge(t, {"tests/test_tool.py": _main_test(base.REAL_TEST)})
    assert r.returncode == 1 and "were asked for" in r.stderr, r.stdout + r.stderr


def test_main_without_a_test_file_change_keeps_the_refusal(tmp_path):
    t = Closed(tmp_path)
    t.forge([{"command": sized.FAST_CHECK, "ran": 0, "skipped": 0}])
    r = _main_merge(t, {"main.txt": "main moved, but did not touch the test\n"})
    assert r.returncode == 1 and "were asked for" in r.stderr, r.stdout + r.stderr
    assert "using the PR head count" not in r.stdout


def test_main_no_short_count_does_not_measure_the_head(tmp_path):
    t = Closed(tmp_path)
    r = _main_merge(t, {"tests/test_tool.py": base.REAL_TEST + "# main changed only this comment\n"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "using the PR head count" not in r.stdout


@pytest.mark.parametrize("change", ["add", "remove"])
def test_main_added_test_does_not_hide_pr_drift(tmp_path, change):
    t = Closed(tmp_path)
    if change == "add":
        text = base.REAL_TEST.replace("\nif __name__ == '__main__':",
                                      "\n    def test_pr_added(self):\n        pass\n\nif __name__ == '__main__':")
    else:
        text = base.REAL_TEST.replace("def test_answer", "def answer_test")
    (t.repo / "tests/test_tool.py").write_text(text)
    t.commit(f"PR {change}s a test after its receipt")
    r = _main_merge(t, {"tests/test_tool.py": _main_test(base.REAL_TEST)})
    assert r.returncode == 1 and "changed after the passes" in r.stderr, r.stdout + r.stderr


@pytest.mark.parametrize("uncountable", [False, True], ids=["red", "no readable count"])
def test_main_head_check_that_cannot_run_is_refused(tmp_path, uncountable):
    t = Closed(tmp_path)
    guard = "if not (HERE / 'scripts/main_helper.py').is_file(): raise SystemExit(0)\n" if uncountable else ""
    text = base.REAL_TEST.replace("self.assertEqual(tool.answer(), 42)",
                                  "self.assertTrue((HERE / 'scripts/main_helper.py').is_file())").replace(
        "s = importlib", guard + "s = importlib", 1)
    (t.repo / "tests/test_tool.py").write_text(text)
    t.commit("the PR head needs a file that only main has")
    r = _main_merge(t, {"tests/test_tool.py": _main_test(base.REAL_TEST),
                        "scripts/main_helper.py": "# present in the merge, absent on the PR head\n"})
    assert r.returncode == 1 and "were asked for" in r.stderr, r.stdout + r.stderr
    assert "using the PR head count" not in r.stdout
    assert len(git(t.repo, "worktree", "list").splitlines()) == 1


def test_faulty_a_receipt_that_looks_like_a_renamed_one_is_judged(tmp_path):
    t = Closed(tmp_path)
    path, row = t.receipt()
    t.said(run_id=9999)     # the same length, or git does not see a rename
    head, twin = git(t.repo, "rev-parse", "HEAD"), path.parent / f"0{path.name[1:]}"
    git(t.repo, "checkout", "-q", "--detach", t.before)
    path.parent.mkdir(parents=True, exist_ok=True)
    twin.write_text(json.dumps({**row, "issue_id": "older-1"}, sort_keys=True) + "\n")
    t.commit("main holds a receipt that looks the same")
    start = git(t.repo, "rev-parse", "HEAD")
    git(t.repo, "rm", "-q", str(twin))
    git(t.repo, "checkout", head, "--", ".")
    t.commit("the pull request")
    assert t.check(start).returncode == 1


def test_faulty_a_running_run_of_fewer_passes_is_not_waited_for(tmp_path):
    t = Ticket(tmp_path, Hub())
    assert t.verify().returncode == 0
    hub = t.hub
    text = hub.runs[0]["display_title"]
    hub.runs, hub.jobs = [], {}
    hub.add(re.sub(r" x5$", " x2", text), [1, 2], status="in_progress", conclusion=None)
    hub.save(t.box)
    r = t.verify()
    assert r.returncode == 0, r.stderr


def _ledger_check(repo):
    return subprocess.run([sys.executable, str(HERE.parents[2] / "q-system/.q-system/scripts/receipts-ledger-check.py")],
                          cwd=repo, capture_output=True, text=True)


def test_faulty_the_receipt_close_writes_can_be_committed(tmp_path):
    """The real ledger check, on the receipt a real close wrote (found by the ASK-7470 lane)."""
    t = Closed(tmp_path)
    git(t.repo, "reset", "-q", "--soft", "HEAD~1")
    r = _ledger_check(t.repo)
    assert r.returncode == 0, r.stderr
    assert ".prd-os/receipts.d/" in git(t.repo, "diff", "--cached", "--name-only")


def test_a_typed_reason_stays_out_of_the_public_receipt(tmp_path):
    t = Closed(tmp_path, Hub("down"))
    assert t.run("reopen", "probe-1", "--reason", "x").returncode == 2      # the only other way out
    git(t.repo, "reset", "-q", "--soft", "HEAD~1")
    assert _ledger_check(t.repo).returncode == 0
    assert t.receipt()[1]["repeats"]["why"] == "no-answer"
    path, row = t.receipt()
    row["repeats"]["why"] = "holds a secret plan"
    text = json.dumps(row, sort_keys=True) + "\n"
    git(t.repo, "rm", "-q", "--cached", str(path))
    path.unlink()
    ir.ledger_fragments.append_line(ir.Paths(t.repo).receipts_path, text.strip(), kind="receipt")
    git(t.repo, "add", "-A")
    r = _ledger_check(t.repo)
    assert r.returncode == 1 and "`repeats.why` is not one of" in r.stderr


def test_the_late_receipt_can_be_committed_too(tmp_path):
    t = Closed(tmp_path, Hub("down"))
    t.change(mode="green")
    assert t.run("repeats", "probe-1").returncode == 0
    git(t.repo, "add", "-A")
    r = _ledger_check(t.repo)
    assert r.returncode == 0, r.stderr
