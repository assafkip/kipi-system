"""A push of minors onto an approved commit is refused; every other push goes through (ASK-7973).

Real pushes: a bare repo is the remote, the hook is this repo's own `pre-push` section of
lefthook.yml run by lefthook, and the script is the one the hook names. GitHub is stood in for, by a
`gh` on PATH that prints one JSON file. Records, ledger and HOME are temporary.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPTS = "q-system/.q-system/scripts"
NEEDED = ("prepush-approved-head.py", "approved_waits.py", "ci-redrive.py")
SLUG = "acme/widget"
REFUSAL = {"context": "kipi/reviewer-approved", "state": "FAILURE", "targetUrl": f"https://github.com/{SLUG}/pull/7#issuecomment-1"}


class Lane:
    """A clone with an approved PR head on its remote, ready for one more push."""

    def __init__(self, tmp: Path):
        self.tmp, self.tree = tmp, tmp / "tree"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "KIPI_", "LEFTHOOK"))}
        self.env.update(HOME=str(tmp / "home"), PATH=f"{tmp / 'bin'}:{os.environ['PATH']}",
                        GIT_CONFIG_GLOBAL=str(tmp / "gitconfig"), GIT_CONFIG_SYSTEM="/dev/null")
        # The script reads the GitHub name from the remote's address; git itself is sent to the bare repo.
        (tmp / "gitconfig").write_text(
            f'[user]\n\tname = t\n\temail = t@t\n[url "{tmp / "remote.git"}"]\n\tinsteadOf = https://github.com/{SLUG}.git\n')
        self.reviews = tmp / "home/.config/kipi/pr-reviews"
        self.reviews.mkdir(parents=True)
        (tmp / "bin").mkdir()
        gh = tmp / "bin/gh"
        gh.write_text(f'#!/bin/sh\necho "$@" >> "{tmp}/gh.calls"\n[ -f "{tmp}/gh.json" ] || exit 1\ncat "{tmp}/gh.json"\n')
        gh.chmod(0o755)
        subprocess.run(["git", "init", "-q", "--bare", str(tmp / "remote.git")], check=True, env=self.env)
        self.tree.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", f"https://github.com/{SLUG}.git")
        for name in NEEDED:
            dst = self.tree / SCRIPTS / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / SCRIPTS / name, dst)
        # This repo's own step, cut from its lefthook.yml. The capability gate has its own suite; a step
        # that reads the same input stands in its place, so two steps must both get git's lines.
        step = re.search(r"(?m)^    approved-head:\n(?:      .*\n)+", (REPO / "lefthook.yml").read_text())[0]
        (self.tree / "lefthook.yml").write_text(
            f"pre-push:\n  commands:\n{step}    zz-second:\n      run: cat > '{tmp}/second.stdin'\n      use_stdin: true\n")
        self.commit("app.py", "one\n", "main")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "-b", "topic")
        self.approved = self.commit("app.py", "one\ntwo\n", "the change")
        self.git("push", "-q", "origin", "topic")
        self.git("fetch", "-q", "origin")
        self.install_hook()
        self.record()
        self.github()

    def install_hook(self):
        """The real lefthook on the Mac and in `validate`. `verify` and ticket-passes.yml have none and skipped
        every push while they read green (PR 1689, PR 1768). There sh does lefthook's part: each step's `run`,
        with git's lines only for a step that asks for them."""
        if shutil.which("lefthook"):
            subprocess.run(["lefthook", "install"], cwd=self.tree, env=self.env, check=True, capture_output=True)
            return
        lines, sh = self.tmp / "git.stdin", ""
        for step in re.split(r"(?m)^    (?=\S+:$)", (self.tree / "lefthook.yml").read_text())[1:]:
            given = lines if re.search(r"(?m)^      use_stdin: true$", step) else "/dev/null"
            sh += f"( {re.search(r'(?m)^      run: (.+)$', step)[1]} ) < '{given}' || bad=1\n"
        hook = self.tree / ".git/hooks/pre-push"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text(f"#!/bin/sh\nbad=0\ncat > '{lines}'\n{sh}exit $bad\n")
        hook.chmod(0o755)

    def git(self, *a):
        return subprocess.run(["git", *a], cwd=self.tree, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, rel, text, message):
        p = self.tree / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def record(self, **over):
        d = dict(pr=7, verdict="APPROVE WITH NITS", usable=True, head_sha=self.approved) | over
        (self.reviews / f"{SLUG.replace('/', '_')}__pr-7.verdict.json").write_text(json.dumps(d))

    def github(self, test="SUCCESS", gate="SUCCESS", **over):
        d = dict(state="OPEN", headRefName="topic", headRefOid=self.approved, mergeable="MERGEABLE", statusCheckRollup=[
            {"__typename": "CheckRun", "name": "validate", "status": "COMPLETED", "conclusion": test},
            {"__typename": "StatusContext", "context": "kipi/reviewer-approved", "state": gate}]) | over
        (self.tmp / "gh.json").write_text(json.dumps(d))

    def order(self, rows=(), **state):
        for rel, text in {
            ".claude/state/active-issue.json": json.dumps({"issue_id": "ASK-1-x"} | state),
            ".prd-os/config.json": json.dumps({"findings_dir": ".prd-os/findings"}),
            ".prd-os/findings/issue/ASK-1-x-findings.jsonl": "".join(json.dumps(r) + "\n" for r in rows),
        }.items():
            path = self.tree / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        with (self.tree / ".git/info/exclude").open("a") as fh:
            fh.write(".claude/\n.prd-os/config.json\n.prd-os/findings/\nplugins/kipi-dsse/\n")
        shutil.copytree(REPO / "plugins/kipi-dsse/scripts", self.tree / "plugins/kipi-dsse/scripts",
                        ignore=shutil.ignore_patterns("test*", "__pycache__"))
        self.record(verdict="REQUEST CHANGES")
        self.github(statusCheckRollup=[REFUSAL])

    def push(self):
        """(went through, what the hook said). Read from the remote, not from the exit code alone."""
        p = subprocess.run(["git", "push", "origin", "topic"], cwd=self.tree, env=self.env, capture_output=True, text=True)
        there = subprocess.run(["git", "--git-dir", str(self.tmp / "remote.git"), "rev-parse", "topic"],
                               capture_output=True, text=True, env=self.env).stdout.strip()
        assert (p.returncode == 0) == (there == self.git("rev-parse", "HEAD")), p.stderr
        return p.returncode == 0, p.stdout + p.stderr

    def main_moves(self, rel, text):
        """main gets a commit, and the topic branch takes it in."""
        self.git("checkout", "-q", "main")
        self.commit(rel, text, "main moves")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "topic")
        self.git("fetch", "-q", "origin")


@pytest.fixture
def lane(tmp_path):
    return Lane(tmp_path)


def test_a_minor_after_the_approval_is_refused(lane):
    lane.commit("app.py", "one\ntwo, reworded\n", "a minor")
    ok, said = lane.push()
    assert not ok
    assert f"approved at {lane.approved[:12]}; a minor is not repaired here, its order rejects it with the reason (set-disposition ... rejected --after-approval)" in said


def test_running_tests_are_not_a_reason_to_push(lane):
    lane.github(statusCheckRollup=[{"__typename": "CheckRun", "name": "validate", "status": "IN_PROGRESS", "conclusion": ""}])
    lane.commit("app.py", "one\ntwo, reworded\n", "a minor")
    assert not lane.push()[0]


@pytest.mark.parametrize("facts", [
    dict(test="FAILURE"), dict(gate="FAILURE"), dict(mergeable="CONFLICTING"),
    dict(mergeable="UNKNOWN"), dict(mergeable=None), dict(state="CLOSED"),
    dict(headRefName="another-branch"),
    dict(statusCheckRollup=[{"__typename": "StatusContext", "context": "kipi/codex-approved", "state": "FAILURE"}]),
], ids=["a test is red", "the gate is refused", "conflict", "conflict not computed", "no word on a conflict", "closed", "other branch", "another reviewer refused"])
def test_a_push_that_is_needed_goes_through(lane, facts):
    lane.github(**facts)
    lane.commit("app.py", "one\ntwo, repaired\n", "a repair")
    assert lane.push()[0]


@pytest.mark.parametrize("record", [dict(verdict="REQUEST CHANGES"), dict(usable=False), dict(head_sha="a" * 40)],
                         ids=["refused", "unusable", "older commit"])
def test_no_approval_of_this_commit_asks_github_nothing(lane, record):
    lane.record(**record)
    lane.commit("app.py", "one\ntwo, repaired\n", "a repair")
    ok, said = lane.push()
    assert ok and "approved head:" not in said
    assert not (lane.tmp / "gh.calls").exists()


def test_no_answer_from_github_is_said_and_lets_the_push_through(lane):
    (lane.tmp / "gh.json").unlink()
    lane.commit("app.py", "one\ntwo, reworded\n", "a minor")
    ok, said = lane.push()
    assert ok and "not checked" in said


def test_settling_a_conflict_with_main_goes_through_while_github_still_says_mergeable(lane):
    lane.main_moves("app.py", "one\nthree, on main\n")
    subprocess.run(["git", "merge", "-q", "origin/main"], cwd=lane.tree, env=lane.env, capture_output=True)
    lane.commit("app.py", "one\ntwo and three\n", "settle the conflict")
    ok, said = lane.push()
    assert ok and "settles a conflict with main" in said


# app.py: main adds a line above the PR's own, in the file the PR changes (PR 1669, round 1).
@pytest.mark.parametrize("rel,text", [("other.py", "new on main\n"), ("app.py", "zero\none\n")], ids=["other file", "same file"])
def test_a_clean_merge_of_main_goes_through_and_a_minor_beside_it_does_not(lane, rel, text):
    lane.main_moves(rel, text)
    lane.git("merge", "-q", "--no-edit", "origin/main")
    merged = lane.git("rev-parse", "HEAD")
    lane.commit("app.py", "one\ntwo, reworded\n", "a minor")
    assert not lane.push()[0]
    lane.git("checkout", "-q", "-B", "topic", merged)
    ok, said = lane.push()
    assert ok and "own change stays the same" in said


@pytest.mark.parametrize("rel,through", [
    (".prd-os/issues/ASK-1.md", True), (".prd-os/receipts.d/20261224T000000000000Z-receipt-0123456789abcdef.jsonl", True),
    ("plugins/kipi-core/.claude-plugin/plugin.json", True), (".prd-os/prds/plan.md", False), ("plugins/kipi-core/x.json", False),
])
def test_the_orders_own_records_and_a_version_go_through_a_plan_does_not(lane, rel, through):
    lane.commit(rel, "{}\n", "records")
    assert lane.push()[0] is through


def test_records_beside_code_are_refused(lane):
    lane.commit(".prd-os/issues/ASK-1.md", "status: closed\n", "close")
    lane.commit("app.py", "one\ntwo, reworded\n", "a minor")
    assert not lane.push()[0]


@pytest.mark.parametrize("row,through", [
    (dict(severity="major", status="open"), True), (dict(severity="blocker", status="open"), True),
    (dict(severity="minor", status="open"), False), (dict(severity="major", status="resolved"), False), (None, False),
], ids=["major", "blocker", "minor", "resolved major", "unknown id"])
def test_a_commit_that_names_a_grave_open_finding_goes_through(lane, row, through):
    ledger = lane.tree / ".prd-os/spillover.jsonl"
    ledger.parent.mkdir(exist_ok=True)
    ledger.write_text("" if row is None else json.dumps({"id": "sp-0123abcd"} | row) + "\n")
    (lane.tree / ".git/info/exclude").write_text(".prd-os/spillover.jsonl\n")
    lane.commit("app.py", "one\ntwo, repaired\n", "a repair\n\nFinding: sp-0123abcd")
    assert lane.push()[0] is through


def test_the_next_step_of_the_hook_still_gets_gits_lines(lane):
    lane.record(verdict="REQUEST CHANGES")
    new = lane.commit("app.py", "one\ntwo, repaired\n", "a repair")
    assert lane.push()[0]
    assert (lane.tmp / "second.stdin").read_text().split() == ["refs/heads/topic", new, "refs/heads/topic", lane.approved]


def test_the_shipped_file_itself_refuses_and_lets_through(lane):
    """The lane pushes through a copy. This runs the file at its own path, with git's own lines."""
    new = lane.commit("app.py", "one\ntwo, reworded\n", "a minor")

    def answer(head):
        return subprocess.run([sys.executable, str(REPO / SCRIPTS / "prepush-approved-head.py")], cwd=lane.tree, env=lane.env,
                              input=f"refs/heads/topic {head} refs/heads/topic {lane.approved}\n", capture_output=True, text=True).returncode
    assert (answer(new), answer(lane.approved)) == (1, 0)


@pytest.mark.parametrize("verdict,read,row,through,needle", [
    ("REQUEST CHANGES", False, None, False, "import-review --pr 7 --repo acme/widget"),
    ("BLOCK", False, None, False, "import-review --pr 7 --repo acme/widget"),
    ("REQUEST CHANGES", True, {"id": "finding-1", "disposition": "pending", "out_of_scope": False},
     False, "finding-1"),
    ("REQUEST CHANGES", True, {"id": "finding-1", "disposition": "rejected", "review": "a" * 40},
     False, "not committed"),
    ("REQUEST CHANGES", True, {"id": "finding-1", "disposition": "pending", "out_of_scope": True}, True, ""),
], ids=["unread", "block", "pending", "answer not committed", "out of scope"])
def test_a_refusal_waits_for_its_findings_to_be_read_and_answered(lane, verdict, read, row, through, needle):
    lane.order([] if row is None else [row], **({"refused_head": lane.approved} if read else {}))
    lane.record(verdict=verdict)
    lane.commit("app.py", "one\ntwo, repaired\n", "repair")
    ok, said = lane.push()
    assert ok is through
    assert not needle or (needle in said and "cancels the approval" not in said)


@pytest.mark.parametrize("refused", [True, False])
def test_the_answers_alone_are_no_close_record(lane, refused):
    if refused: lane.order([{"id": "finding-1", "disposition": "pending"}], refused_head=lane.approved)
    lane.commit(".prd-os/reviews/ASK-1-x-answers.json", "{}\n", "one answer")
    assert not lane.push()[0]


ANSWERS = ".prd-os/reviews/ASK-1-x-answers.json"
OLD = {"id": "finding-1", "issue_id": "ASK-1-x", "severity": "major", "body": "b", "affected_path": "app.py:2"}


def _answers(row, said):
    key = hashlib.sha256(json.dumps([row[k] for k in ("issue_id", "severity", "body", "affected_path")]).encode()).hexdigest()
    return json.dumps({"answers": [{**row, "finding": key, "rationale": said}]})


@pytest.mark.parametrize("how", ["stale", "stale, a worker's tree", "fresh", "a minor of this approval", "closed"])
def test_answers_alone_pass_onto_an_approved_head_only_when_its_own_are_out_of_date(lane, how):
    """PR 1944: approved, its answers were for an older file; seal asked for new ones and this check refused them."""
    stale = how.startswith("stale")
    row = OLD | {"disposition": "rejected", "review": lane.approved, "rationale": "it is meant so",
                 "severity": "minor" if "minor" in how else "major"}
    lane.order([row])
    if "worker" in how:   # it keeps the order's state in its own folder
        (lane.tree / ".claude/state/active-issue.json").unlink()
    if seen := {"fresh": (ANSWERS, _answers(row, "it is meant so")),
                "closed": (".prd-os/issues/ASK-1-x.md", "---\nstatus: closed\n---\n")}.get(how):
        lane.approved = lane.commit(*seen, "what the reader saw")
        lane.git("push", "-q", "--no-verify", "origin", "topic")
    if how == "fresh":
        (lane.tree / ".prd-os/findings/issue/ASK-1-x-findings.jsonl").write_text(json.dumps(row | {"rationale": "other words"}))
    lane.record()
    lane.github()
    lane.commit(ANSWERS, _answers(row, "other words" if how == "fresh" else "it is meant so"), "new answers")
    ok, said = lane.push()
    assert ok is stale and ("out of date" in said) is stale, said


def test_a_repair_of_a_red_test_waits_for_its_answers_too(lane):
    lane.order([OLD | {"disposition": "pending"}])
    lane.record()
    lane.github(test="FAILURE")
    lane.commit("app.py", "one\ntwo, repaired\n", "repair")
    ok, said = lane.push()
    assert not ok and "a test is red" in said and "finding-1 (no answer yet)" in said


@pytest.mark.parametrize("over,why", [
    ({"statusCheckRollup": [REFUSAL | {"state": "PENDING"}, REFUSAL | {"context": "kipi/codex-approved"}]},
     "does not show the reviewer's refusal"),
    ({"statusCheckRollup": [REFUSAL | {"targetUrl": ""}]}, "does not link the refusal's comment"),
    ({"state": "CLOSED"}, "the PR is not open"), ({"headRefOid": "a" * 40}, "moved off the refused head"),
    (None, "GitHub gave no answer"),
], ids=["gate pending", "no comment link", "closed", "moved on", "no github"])
def test_a_refusal_github_cannot_show_is_not_waited_on(lane, over, why):
    lane.order()
    lane.github(**({"statusCheckRollup": [REFUSAL]} | (over or {})))
    if over is None:
        (lane.tmp / "gh.json").write_text("no JSON")
    lane.commit("app.py", "one\ntwo, repaired\n", "repair")
    ok, said = lane.push()
    assert ok and "not checked" in said and why in said


@pytest.mark.parametrize("has_order,rel", [(False, "app.py"), (True, ".prd-os/issues/ASK-1.md")],
                         ids=["no order", "order records"])
def test_a_push_that_cannot_wait_goes_through(lane, has_order, rel):
    lane.order() if has_order else lane.record(verdict="REQUEST CHANGES")
    lane.commit(rel, "one\n", "repair")
    ok, said = lane.push()
    assert ok and (has_order or "findings not checked" in said)


# An order's own check is no check of the PR, so the rollup stays green when it is red. On a copy of
# main the worker built 5 repairs for such a head and all 5 pushes were refused (2026-12-30, ASK-3829).

@pytest.mark.parametrize("same", [True, False], ids=["the approved commit", "another commit"])
def test_a_repair_goes_on_when_the_orders_own_check_was_refused_at_the_approved_commit(lane, same):
    left = lane.tree / ".git/kipi-order-red" / (lane.approved if same else "b" * 40)
    left.parent.mkdir()
    left.write_text("red")
    lane.commit("app.py", "one\ntwo, repaired\n", "a repair")
    ok, said = lane.push()
    assert ok is same, said
    assert ("order's own check is red" in said) is same


@pytest.mark.parametrize("run, goes", [
    ({}, True), (dict(code="c" * 40), False), (dict(conclusion="cancelled"), False),
    (dict(status="in_progress", conclusion=None), False), (dict(step="success"), False),
], ids=["red", "another commit", "cancelled", "still running", "only the setup broke"])
def test_a_repair_goes_on_when_the_orders_repeats_are_red_on_github(lane, run, goes):
    scripts = REPO / "plugins/kipi-dsse/scripts"
    shutil.copytree(scripts, lane.tree / "plugins/kipi-dsse/scripts", ignore=shutil.ignore_patterns("test*", "__pycache__"))
    (lane.tree / ".git/info/exclude").write_text("plugins/kipi-dsse/\n__pycache__/\n")
    code = subprocess.run([sys.executable, "-c", "import sys, ticket_passes as t; print(t.code_id(*sys.argv[1:]))",
                           str(lane.tree), lane.approved], cwd=scripts, capture_output=True, text=True, check=True).stdout.strip()
    run = dict(code=code, status="completed", conclusion="failure", step="failure") | run
    row = {"id": 5, "display_title": f"ticket passes {'d' * 40} {run['code']} {'e' * 40} x5", "run_attempt": 1,
           "event": "workflow_dispatch", "status": run["status"], "conclusion": run["conclusion"]}
    job = {"id": 6, "name": "pass 1", "conclusion": "failure",
           "steps": [{"name": "The ticket's checks", "conclusion": run["step"]}]}
    (lane.tmp / "runs.json").write_text(json.dumps({"total_count": 1, "workflow_runs": [row]}))
    (lane.tmp / "jobs.json").write_text(json.dumps({"total_count": 1, "jobs": [job]}))
    (lane.tmp / "bin/gh").write_text(
        f'#!/bin/sh\ncase "$*" in *"/5/jobs"*) f=jobs ;; *ticket-passes.yml/runs*) f=runs ;; *) f=gh ;; esac\ncat "{lane.tmp}/$f.json"\n')
    lane.commit("app.py", "one\ntwo, repaired\n", "a repair")
    ok, said = lane.push()
    assert ok is goes, said
    assert ("order's own check is red" in said) is goes


# A real major found after the approval, on the PR's own file: spillover takes no such row (ASK-6892), and this
# hook took no other id (PR 1948, 2026-12-30). The order's own ledger holds it; the real tool writes it here.

def _found_later(lane, how):
    head, order = lane.approved, "ASK-1-x"
    lane.order()
    if how != "another order's":
        lane.approved = head = lane.commit(f".prd-os/issues/{order}.md", "---\nid: ASK-1-x\n---\n", "the order")
    if how == "a used id":
        lane.approved = head = lane.commit("app.py", "one\ntwo, once\n", "an earlier repair\n\nFinding: finding-1")
    lane.git("push", "-q", "--no-verify", "origin", "topic")
    lane.record()
    lane.github()
    tool = lambda *a, text="": subprocess.run(
        [sys.executable, "plugins/kipi-dsse/scripts/issue_findings.py", *a], cwd=lane.tree, input=text, text=True,
        capture_output=True, check=True, env=lane.env | {"CLAUDE_PROJECT_DIR": str(lane.tree)})
    review = {"another head": lane.git("rev-parse", "HEAD~1").strip(), "a short head": head[:12]}.get(how, head)
    tool("add", order, "--source", "manual", "--review", review, text=json.dumps([{
        "severity": "minor" if how == "a minor" else "major", "body": "two is wrong",
        "affected_path": "other.py" if how == "a file of no change here" else "app.py:2"}]))
    ledger = lane.tree / f".prd-os/findings/issue/{order}-findings.jsonl"
    if how == "a hand-made row":
        ledger.write_text(json.dumps({"id": "finding-1", "severity": "major", "review": head, "affected_path": "app.py",
                                      "body": "two is wrong", "disposition": "accepted"}) + "\n")
    lane.commit("app.py", "one\ntwo, repaired\n", "a repair")
    if how == "a rejected one":
        tool("set-disposition", order, "finding-1", "rejected", "--rationale", "it is right")
    elif how not in ("a hand-made row", "no answer yet"):
        tool("set-disposition", order, "finding-1", "accepted", "--rationale", "repaired", "--search", "two, repaired",
             "--place", "app.py:2=fixed: it is right now")
    if (lane.tree / ANSWERS).is_file():
        lane.git("add", ANSWERS)
    lane.git("commit", "-q", "--allow-empty", "--amend", "-m",
             "a repair" + ("" if how == "no id in the commit" else "\n\nFinding: finding-1"))
    if how == "in a worker's tree":   # it keeps the order's state in its own folder
        (lane.tree / ".claude/state/active-issue.json").unlink()
    return lane.push()


@pytest.mark.parametrize("how", ["in a session's tree", "in a worker's tree"])
def test_a_repair_of_a_major_from_the_orders_own_ledger_goes_onto_the_approved_head(lane, how):
    ok, said = _found_later(lane, how)
    assert ok and "ASK-1-x finding-1" in said, said


@pytest.mark.parametrize("how", ["a minor", "another order's", "another head", "a short head", "a used id", "a hand-made row",
                                 "a file of no change here", "a rejected one", "no id in the commit",
                                 "no answer yet"])
def test_no_other_finding_opens_an_approved_head(lane, how):
    ok, said = _found_later(lane, how)
    assert not ok and "approved head: REFUSED" in said, said
