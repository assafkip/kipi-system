"""An open PR is repaired in the repo it lives in (ASK-7974).

linear-worker.sh keeps its picker inside a shell heredoc, so this cuts the two
functions out by name and runs them over stub tickets. No Linear, no GitHub.
test-worker-wip-ceiling.sh case 14 runs the same rule through the whole worker.
"""
from __future__ import annotations

import ast
import pathlib

WORKER = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "linear-worker.sh"
URL = "https://github.com/x/acme/pull/1"


def cut(start, end):
    text = WORKER.read_text()
    a = text.index(start)
    code = text[a:text.index(end, a)]
    ast.parse(code)
    return code


def world(project="kipi-system", labels=("owner:sana",)):
    """The worker of repo acme, with one ticket on another project."""
    ticket = {"identifier": "ASK-1", "project": project, "labels": labels, "state": {"type": "backlog"}}
    env = {
        "repo_project": "acme",
        "route_of": lambda i: i["project"],
        "by_ident": {"ASK-1": ticket},
        "hold": lambda kind, why: (kind, why),
        "held_only_by": lambda i, url: False,
        "_started_memo": {},
    }
    env["ready"] = lambda i: "owner:sana" in i["labels"] and env["in_this_repo"](i)
    env["refusal"] = lambda i: ("off-repo", "") if not env["in_this_repo"](i) else ("refused-label", "")
    exec(cut("def in_this_repo(i):", "\n\n"), env)
    start = "_PR_LIVES_HERE = set()" if "_PR_LIVES_HERE = set()" in WORKER.read_text() else "def rework_hold(ident, url):"
    exec(cut(start, "\n\ndef lane_branch_issue("), env)
    return env, ticket


def test_a_pr_here_is_offered_though_its_ticket_is_on_another_project():
    env, _ = world()
    assert env["rework_hold"]("ASK-1", URL) == ("", "")


def test_the_lift_ends_with_the_question():
    env, ticket = world()
    env["rework_hold"]("ASK-1", URL)
    assert not env["in_this_repo"](ticket), "a fresh pick must still go by project"


def test_the_lift_ends_when_the_question_raises():
    env, ticket = world()

    def boom(i):
        raise RuntimeError("Linear")

    env["ready"] = boom
    try:
        env["rework_hold"]("ASK-1", URL)
    except RuntimeError:
        pass
    assert not env["in_this_repo"](ticket)


def test_every_other_rule_still_holds():
    env, _ = world(labels=("owner:assaf",))
    assert env["rework_hold"]("ASK-1", URL)[0] == "refused-label"
