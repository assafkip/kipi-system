#!/usr/bin/env python3
"""No open ticket is ever assigned to the founder (ASK-7124).

THE RULING. Founder, 2026-12-15, voice, as transcribed: "We should change that.
Nothing should come to me."

RED FIRST. The first case asks every consumer on this tree what it would do with
one open ticket assigned to the founder (Linear user 0c1a55b1). On main nothing
answers: linear-owner-sweep.py classifies by owner LABEL and never reads
`assignee`, and no other script writes an assignee at all. So the case is red on
behaviour, not on an import.

THE MEASUREMENT BEHIND IT (2026-12-15, team ASK): 10 open tickets carried the
founder as assignee, all labelled owner:sana. Linear's issue history for ASK-7015,
ASK-7018 and ASK-6247 shows the assignment never happens at create -- every row
is a later `issueUpdate` whose actor is the founder's own Linear account, which is
also the identity of the personal API key every fleet script holds. Team ASK's own
auto-assign settings were measured OFF the same day
(cycleIssueAutoAssignStarted=False, cycleIssueAutoAssignCompleted=False,
defaultTemplateForMembers=None, defaultTemplateForNonMembers=None, templates=[]),
so the team settings are not the source.

THE SOURCE, CAUGHT IN THE ACT. ASK-7124 assigned itself to the founder at
2026-12-16T04:20:44Z, one second after PR #1222 opened on sana/ask-7124: a Linear
botActor row, then a move to a started state, then assignee None -> Assaf Kipnis.
That is Linear's GitHub integration assigning the pull-request author, and the API
exposes no field for it (no `GitHubSettings` type; `IntegrationsSettings` and its
update input carry only Slack and Teams toggles). No gate in this repo can reach
it, which is why the SWEEP is the half that actually holds the ruling and the
`save_issue` gate is only the hand/agent door.

NEVER A LIVE PATH. Everything here is the pure half or a fake transport. --apply
refuses under pytest, and test_refuses_apply_under_pytest proves that rail is real.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import re
import subprocess
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
SWEEP_PATH = SCRIPTS / "linear-assignee-sweep.py"
PLIST_PATH = SCRIPTS / "com.kipi.linear-assignee-sweep.plist"
JOB_LABEL = "com.kipi.linear-assignee-sweep"

# The two founder accounts named on ASK-7124.
FOUNDER_KTLYST = "0c1a55b1-1031-4056-adff-960fbba25187"
FOUNDER_ASK = "0a96dacd-a849-4a8c-8dbc-93043b6e0a7a"
SANA_APP = "819c9810-0561-46c1-8ff0-8e402fe56d7e"


def _load(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


sweep = _load("linear_assignee_sweep", SWEEP_PATH) if SWEEP_PATH.exists() else None
gate = _load("exec_ticket_gate", SCRIPTS / "exec_ticket_gate.py")
owner_sweep = _load("linear_owner_sweep", SCRIPTS / "linear-owner-sweep.py")


def ticket(ident: str = "ASK-9001", assignee_id: str | None = FOUNDER_KTLYST,
           name: str = "Assaf Kipnis", state: str = "unstarted",
           labels: tuple = ("owner:sana",)) -> dict:
    """One open board row in the shape BOARD_QUERY returns."""
    who = None if assignee_id is None else {"id": assignee_id, "name": name,
                                            "displayName": name.split()[0].lower()}
    return {
        "id": f"uuid-{ident}",
        "identifier": ident,
        "title": "a fleet ticket",
        "state": {"type": state},
        "assignee": who,
        "labels": {"nodes": [{"id": f"l-{n}", "name": n} for n in labels]},
    }


def unassigners(issue: dict) -> list:
    """Which consumers on this tree would take the founder off this ticket."""
    who = []
    if owner_sweep.plan([issue], frozenset()) and _owner_sweep_unassigns(issue):
        who.append("linear-owner-sweep.py")
    if sweep is not None and issue["identifier"] in [
            i["identifier"] for i in sweep.plan([issue])["unassign"]]:
        who.append("linear-assignee-sweep.py")
    return who


def _owner_sweep_unassigns(issue: dict) -> bool:
    """linear-owner-sweep.py writes labels only; it never names an assignee."""
    return "assignee" in SWEEP_SOURCE_OWNER


SWEEP_SOURCE_OWNER = (SCRIPTS / "linear-owner-sweep.py").read_text()


# --- the red case -----------------------------------------------------------

def test_an_open_ticket_assigned_to_the_founder_gets_unassigned_by_someone():
    who = unassigners(ticket())
    assert who, ("ASK-9001 (open, owner:sana, assignee 0c1a55b1) is left assigned to "
                 "the founder by every consumer on this tree: linear-owner-sweep.py "
                 "classifies by owner label and never reads `assignee`, and nothing "
                 "else writes one")


def test_a_ticket_with_no_assignee_is_left_alone():
    assert sweep is not None, "linear-assignee-sweep.py does not exist on this tree"
    p = sweep.plan([ticket(assignee_id=None)])
    assert p["unassign"] == []
    assert p["unassigned"] == 1


# --- the sweep's rules ------------------------------------------------------

needs_sweep = pytest.mark.skipif(sweep is None,
                                 reason="linear-assignee-sweep.py not on this tree")


@needs_sweep
@pytest.mark.parametrize("uid", [FOUNDER_KTLYST, FOUNDER_ASK])
def test_both_founder_accounts_are_swept(uid):
    p = sweep.plan([ticket(assignee_id=uid)])
    assert [i["identifier"] for i in p["unassign"]] == ["ASK-9001"]


@needs_sweep
def test_another_users_assignee_is_counted_and_never_touched():
    p = sweep.plan([ticket("ASK-1", assignee_id=SANA_APP, name="Sana"),
                    ticket("ASK-2", assignee_id="feedbeef-0000", name="Someone Else")])
    assert p["unassign"] == []
    assert sum(len(v) for v in p["other"].values()) == 2


@needs_sweep
@pytest.mark.parametrize("state", ["completed", "canceled"])
def test_a_closed_ticket_is_never_swept(state):
    p = sweep.plan([ticket(state=state)])
    assert p["unassign"] == []
    assert p["closed"] == 1


@needs_sweep
def test_the_owner_label_is_irrelevant_to_this_sweep():
    """Out of scope on ASK-7124: the owner label sweep's existing label logic."""
    for labels in [(), ("owner:assaf",), ("owner:sana",), ("owner:cole", "needs-scope")]:
        p = sweep.plan([ticket(labels=labels)])
        assert [i["identifier"] for i in p["unassign"]] == ["ASK-9001"], labels


@needs_sweep
def test_plan_is_pure_no_network_no_clock():
    before = json.dumps(sweep.plan([ticket()]), sort_keys=True, default=str)
    after = json.dumps(sweep.plan([ticket()]), sort_keys=True, default=str)
    assert before == after


# --- comment first, then the write ------------------------------------------


class FakeSync:
    """One board, one issue, recording every mutation in order."""

    def __init__(self, issue: dict, comments: list | None = None, fail: str = "",
                 pages: list | None = None, refuse: str = ""):
        self.issue = issue
        # `pages` is the paginated form of `comments`: one list of bodies per page.
        # Linear returns at most 100 comments a page, so a long ticket can carry this
        # job's marker outside page one (ASK-7124 review, codex + claude).
        self.pages = pages if pages is not None else [comments or []]
        self.fail = fail
        # `refuse` names a mutation that returns success:false WITHOUT a GraphQL
        # errors array -- the shape linear-sync.graphql returns normally.
        self.refuse = refuse
        self.calls: list = []

    def linear_api_key(self):
        return "fake"

    def _page(self, index: int) -> dict:
        return {"nodes": [{"body": b} for b in self.pages[index]],
                "pageInfo": {"hasNextPage": index + 1 < len(self.pages),
                             "endCursor": f"cursor-{index}"}}

    def graphql(self, query: str, variables: dict):
        if "commentCreate" in query:
            self.calls.append(("comment", variables["input"]["body"]))
            if self.fail == "comment":
                raise RuntimeError("comment refused")
            return {"commentCreate": {"success": self.refuse != "comment"}}
        if "issueUpdate" in query:
            self.calls.append(("update", variables["input"]))
            if self.fail == "update":
                raise RuntimeError("update refused")
            return {"issueUpdate": {"success": self.refuse != "update"}}
        if "comments(first:100,after" in query.replace(" ", ""):
            cursor = variables.get("a")
            index = [f"cursor-{i}" for i in range(len(self.pages))].index(cursor) + 1
            self.calls.append(("comment-page", cursor))
            if self.fail == "comment-page":
                raise RuntimeError("comment page refused")
            return {"issue": {"comments": self._page(index)}}
        self.calls.append(("read", variables.get("id")))
        return {"issue": {
            "id": self.issue["id"],
            "identifier": self.issue["identifier"],
            "state": self.issue["state"],
            "assignee": self.issue["assignee"],
            "comments": self._page(0),
        }}


@needs_sweep
def test_comment_lands_before_the_unassign():
    fake = FakeSync(ticket())
    sweep.apply_one(fake, ticket())
    kinds = [c[0] for c in fake.calls]
    assert kinds == ["read", "comment", "update"], kinds
    assert fake.calls[2][1] == {"assigneeId": None}


@needs_sweep
def test_a_refused_comment_stops_that_ticket_before_its_write():
    fake = FakeSync(ticket(), fail="comment")
    with pytest.raises(Exception):
        sweep.apply_one(fake, ticket())
    assert [c[0] for c in fake.calls] == ["read", "comment"]


@needs_sweep
def test_a_retry_does_not_post_a_second_comment():
    fake = FakeSync(ticket(), comments=[f"<!-- {sweep.SWEEP_MARKER}:ASK-9001 -->"])
    sweep.apply_one(fake, ticket())
    assert [c[0] for c in fake.calls] == ["read", "update"]


# --- a mutation that returns success:false is not a write (ASK-7124 review) --
# linear-sync.graphql:409 raises ONLY on a GraphQL `errors` array and otherwise
# returns `data`, so Linear's refusal shape (`success: false`, no errors) comes back
# as an ordinary result. Before the fix: a refused commentCreate still unassigned the
# ticket with its reason recorded nowhere, and a refused issueUpdate printed as
# "unassigned" with exit 0, so the sweep reported a board it had not cleaned.


@needs_sweep
def test_a_comment_refused_by_success_false_stops_before_the_write():
    fake = FakeSync(ticket(), refuse="comment")
    with pytest.raises(sweep.WriteRefused):
        sweep.apply_one(fake, ticket())
    assert [c[0] for c in fake.calls] == ["read", "comment"]


@needs_sweep
def test_an_unassign_refused_by_success_false_is_a_failed_write():
    fake = FakeSync(ticket(), refuse="update")
    with pytest.raises(sweep.WriteRefused):
        sweep.apply_one(fake, ticket())
    assert [c[0] for c in fake.calls] == ["read", "comment", "update"]


# --- the marker may be past page one (ASK-7124 review) -----------------------
# ISSUE_QUERY asks for 100 comments. A ticket with more than that can carry this
# job's own marker on a later page, and reading "absent from page one" as "absent"
# posts a fresh unassign comment every 15 minutes, forever.


@needs_sweep
def test_a_marker_on_a_later_comment_page_still_suppresses_the_comment():
    fake = FakeSync(ticket(), pages=[[f"c{i}" for i in range(100)],
                                     [f"<!-- {sweep.SWEEP_MARKER}:ASK-9001 -->"]])
    sweep.apply_one(fake, ticket())
    assert [c[0] for c in fake.calls] == ["read", "comment-page", "update"]


@needs_sweep
def test_a_marker_absent_from_every_page_still_gets_exactly_one_comment():
    fake = FakeSync(ticket(), pages=[[f"c{i}" for i in range(100)], ["d1", "d2"]])
    assert sweep.apply_one(fake, ticket()) == "unassigned"
    assert [c[0] for c in fake.calls] == ["read", "comment-page", "comment", "update"]


@needs_sweep
def test_a_comment_page_that_cannot_be_read_writes_nothing():
    """Unknown marker state posts no comment and removes no assignee: next run retries."""
    fake = FakeSync(ticket(), pages=[["c"], ["d"]], fail="comment-page")
    with pytest.raises(sweep.WriteRefused):
        sweep.apply_one(fake, ticket())
    assert [c[0] for c in fake.calls] == ["read", "comment-page"]


@needs_sweep
def test_comment_pagination_is_bounded():
    """A cursor that never advances is refused, not walked forever."""
    class Stuck(FakeSync):
        def graphql(self, query, variables):
            if "comments(first:100,after" in query.replace(" ", ""):
                self.calls.append(("comment-page", variables.get("a")))
                return {"issue": {"comments": {
                    "nodes": [], "pageInfo": {"hasNextPage": True, "endCursor": "same"}}}}
            return super().graphql(query, variables)

    fake = Stuck(ticket(), pages=[["c"], ["d"]])
    with pytest.raises(sweep.WriteRefused):
        sweep.apply_one(fake, ticket())
    assert len([c for c in fake.calls if c[0] == "comment-page"]) == sweep.COMMENT_PAGE_CAP


@needs_sweep
def test_an_assignee_that_changed_since_the_walk_is_left_alone():
    fake = FakeSync(ticket(assignee_id=SANA_APP, name="Sana"))
    did = sweep.apply_one(fake, ticket())
    assert [c[0] for c in fake.calls] == ["read"]
    assert "since" in did


@needs_sweep
def test_a_ticket_closed_since_the_walk_is_left_alone():
    fake = FakeSync(ticket(state="completed"))
    did = sweep.apply_one(fake, ticket())
    assert [c[0] for c in fake.calls] == ["read"]
    assert did == "closed-since-walk"


@needs_sweep
def test_refuses_apply_under_pytest():
    rc = sweep.main(["--apply"])
    assert rc == sweep.EXIT_REFUSED_FIXTURE


# --- the source gate: mcp__linear__save_issue -------------------------------


def _hook(tool_input: dict) -> str:
    """The hook's stdout for one save_issue payload ('' when it allows)."""
    import io
    payload = {"tool_name": "mcp__linear__save_issue", "tool_input": tool_input}
    buf, real = io.StringIO(), sys.stdout
    sys.stdout = buf
    try:
        gate.hook(io.StringIO(json.dumps(payload)))
    finally:
        sys.stdout = real
    return buf.getvalue()


@pytest.mark.parametrize("tin", [
    {"id": "ASK-9001", "assignee": "me"},
    {"id": "ASK-9001", "assignee": FOUNDER_KTLYST},
    {"id": "ASK-9001", "assignee": "assaf@ktlystlabs.com"},
    {"id": "ASK-9001", "assignee": "Assaf Kipnis"},
    {"id": "ASK-9001", "assigneeId": FOUNDER_ASK},
    {"team": "ASK", "title": "t", "description": "d", "assignee": "me"},
])
def test_save_issue_refuses_a_founder_assignee(tin):
    out = _hook(tin)
    assert "deny" in out, f"{tin} was allowed through: {out!r}"


@pytest.mark.parametrize("tin", [
    {"id": "ASK-9001", "assignee": None},
    {"id": "ASK-9001", "assignee": ""},
    {"id": "ASK-9001", "description": "no assignee field at all"},
])
def test_save_issue_allows_a_clear_or_an_absent_assignee(tin):
    assert _hook(tin) == ""


def test_the_founder_assignee_check_names_both_accounts():
    assert FOUNDER_KTLYST in gate.FOUNDER_ASSIGNEE_IDS
    assert FOUNDER_ASK in gate.FOUNDER_ASSIGNEE_IDS


# --- wiring -----------------------------------------------------------------


@needs_sweep
def test_the_job_runs_the_sweep_with_apply():
    plist = PLIST_PATH.read_text()
    assert f"<string>{JOB_LABEL}</string>" in plist
    assert "q-system/.q-system/scripts/linear-assignee-sweep.py --apply" in plist


@needs_sweep
def test_the_job_runs_more_often_than_the_nightly_owner_sweep():
    """ASK-7124: "Run it more often than nightly if cheap." The source is Linear's
    GitHub integration, which re-assigns seconds after any PR event, so the cadence
    is the only thing this job controls about how long the founder can see it."""
    plist = PLIST_PATH.read_text()
    secs = int(re.search(r"<key>StartInterval</key><integer>(\d+)</integer>", plist).group(1))
    assert 0 < secs <= 3600, f"StartInterval {secs}s is not more often than nightly"


@needs_sweep
def test_the_posted_cadence_matches_the_plist():
    """The comment renders SWEEP_INTERVAL_SECONDS; it must be the interval
    launchd actually runs, or the comment lies about how long the ticket can
    sit assigned (ASK-7124 review, claude)."""
    plist = PLIST_PATH.read_text()
    secs = int(re.search(r"<key>StartInterval</key><integer>(\d+)</integer>", plist).group(1))
    assert sweep.SWEEP_INTERVAL_SECONDS == secs
    assert f"every {secs // 60} minutes" in sweep.comment_body(ticket())


@needs_sweep
def test_the_job_is_pinned_to_its_own_tree():
    table = json.loads((HERE.parent / "job-checkouts.json").read_text())
    assert JOB_LABEL in table["pinned"]
    assert JOB_LABEL not in table["shared_exceptions"]


def test_a_pinned_job_that_was_never_installed_is_a_finding(tmp_path):
    """ASK-7124: committing a template and a `pinned` row installs nothing, and
    launchd-health-check's other two modes both start from a plist on disk, so a
    job nobody installed was invisible. Fixed in this PR rather than queued,
    because the finding names job-checkouts.json, which this branch changes."""
    health = _load("launchd_health_check", SCRIPTS / "launchd-health-check.py")
    table = tmp_path / "job-checkouts.json"
    table.write_text(json.dumps({"pinned": ["com.kipi.a", JOB_LABEL],
                                 "shared_exceptions": {}}))
    assert health.uninstalled_pinned(["com.kipi.a"], table) == [JOB_LABEL]
    assert health.uninstalled_pinned(["com.kipi.a", JOB_LABEL], table) == []


@pytest.mark.parametrize("body", ["{not json", json.dumps({"pinned": "not-a-list"}),
                                  json.dumps({})])
def test_an_unreadable_or_shapeless_table_invents_no_findings(tmp_path, body):
    health = _load("launchd_health_check", SCRIPTS / "launchd-health-check.py")
    table = tmp_path / "job-checkouts.json"
    table.write_text(body)
    assert health.uninstalled_pinned([], table) == []
    assert health.uninstalled_pinned([], tmp_path / "absent.json") == []


@needs_sweep
def test_the_sweep_is_syntactically_loadable_as_a_script():
    rc = subprocess.run([sys.executable, str(SWEEP_PATH), "--help"],
                        capture_output=True, text=True)
    assert rc.returncode == 0, rc.stderr
