#!/usr/bin/env python3
"""A Done ticket the worker held as NOT done goes back to Backlog (ASK-4020).

RED FIRST. The ASK-297 shape, with its real 2026-11-08 timestamps: PR linked
17:48:04Z, needs-scope added 17:48:26Z, merged 17:48:31Z, Done 17:48:33Z. On main
nothing reads it, so it stays Done and the case fails on behaviour.

NEGATIVE SELF-TESTS: a stale hold (added before the PR was linked, no NOT done
after it) stays Done; a NOT done superseded by a later run stays Done; a merge this
job already acted on stays Done; a refused state move writes no comment.

NEVER A LIVE PATH. The pure half and a fake transport; --apply refuses under pytest.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
QDIR = HERE.parent
SCRIPTS = QDIR / "scripts"
PATH = SCRIPTS / "linear-not-done-reopen.py"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


mod = _load("not_done_reopen_under_test", PATH) if PATH.exists() else None
needs = pytest.mark.skipif(mod is None, reason="linear-not-done-reopen.py not on this tree")

PR = "https://github.com/assafkip/example-client/pull/20"
LID = "090411f4-a01b-43c7-a14a-29667ecd73d5"


def ask297(*, label_added="2026-11-08T17:48:26.931Z", state="completed", comments=(),
           labels=(("needs-scope", LID), ("owner:sana", "o1")), merged=True):
    meta = {"status": "merged" if merged else "open", "branch": "sana/ask-297",
            "mergedAt": "2026-11-08T17:48:31.000Z"}
    return {"id": "uuid-297", "identifier": "ASK-297", "state": {"type": state},
            "labels": {"nodes": [{"name": n, "id": i} for n, i in labels]},
            "attachments": {"nodes": [{"url": PR, "createdAt": "2026-11-08T17:48:04.475Z",
                                       "metadata": meta}]},
            "history": {"nodes": [{"createdAt": label_added, "addedLabelIds": [LID]},
                                  {"createdAt": "2026-11-08T17:48:33.570Z", "addedLabelIds": None}]},
            "comments": {"nodes": [{"body": b} for b in comments], "pageInfo": {"hasNextPage": False}}}


# --- red first ----------------------------------------------------------------------

def test_the_ask_297_shape_goes_back_to_backlog():
    assert mod is not None, "linear-not-done-reopen.py does not exist: ASK-297 stays Done with half its work open"
    d = mod.decide(ask297(), {})
    assert d["reopen"] and d["label"] == "needs-scope" and d["merge"]["url"] == PR


@needs
def test_the_window_is_the_pr_link_not_the_merge():
    """The label landed 4s BEFORE the merge. The DoR's "after the merge" rule misses it."""
    d = mod.decide(ask297(), {})
    assert d["reopen"] and "after the PR was linked" in d["why"]


# --- negative self-tests --------------------------------------------------------------

@needs
def test_a_stale_hold_from_before_the_pr_stays_done():
    d = mod.decide(ask297(label_added="2026-10-19T16:08:50.523Z"), {})
    assert not d["reopen"] and "stale hold" in d["why"]


LOG = [
    "2026-11-08T17:30:00Z start ASK-297 on sana/ask-297 in /t (attempt 1/3)",
    "2026-11-08T17:53:38Z ASK-297 is NOT done: held at needs-scope. Any PR above carries only the half",
    "2026-11-08T17:53:38Z ASK-297 is NOT done: held at needs-scope. Any PR above carries only the half",
]


@needs
def test_a_logged_not_done_after_the_pr_reopens_even_with_a_stale_label():
    """Measured: ASK-1739, ASK-894, ASK-3072 had the label land before the PR link."""
    d = mod.decide(ask297(label_added="2026-11-08T17:40:00Z"), mod.read_log(LOG))
    assert d["reopen"] and "logged NOT done" in d["why"]


@needs
def test_a_not_done_superseded_by_a_later_run_stays_done():
    log = mod.read_log(LOG + ["2026-11-08T19:00:00Z start ASK-297 on sana/ask-297 in /t (attempt 2/3)"])
    d = mod.decide(ask297(label_added="2026-11-08T17:40:00Z"), log)
    assert not d["reopen"]


@needs
def test_work_finished_by_another_actor_stays_done():
    """PR #661 review, major, the reviewer's repro: the worker gave up and logged NOT
    done, then the orchestrator finished the same PR. The hold label is gone."""
    issue = ask297(label_added="2026-11-08T17:40:00Z", labels=(("owner:sana", "o1"),))
    d = mod.decide(issue, mod.read_log(LOG))
    assert not d["reopen"] and "no hold label" in d["why"]


@needs
def test_a_not_done_that_named_no_hold_never_reopens():
    log = mod.read_log(["2026-11-08T17:53:38Z ASK-297 is NOT done and is NOT held: no label was applied"])
    d = mod.decide(ask297(label_added="2026-11-08T17:40:00Z"), log)
    assert not d["reopen"]


@needs
def test_a_not_done_must_name_a_hold_still_on_the_ticket():
    log = mod.read_log(["2026-11-08T17:53:38Z ASK-297 is NOT done: held at blocked:capability."])
    d = mod.decide(ask297(label_added="2026-11-08T17:40:00Z"), log)
    assert not d["reopen"]


@needs
def test_a_cut_history_is_said_in_the_reason():
    issue = ask297(label_added="2026-10-19T16:08:50.523Z")
    issue["history"]["pageInfo"] = {"hasNextPage": True}
    assert "history cut at 100" in mod.decide(issue, {})["why"]


@needs
def test_a_not_done_from_before_the_pr_stays_done():
    log = mod.read_log(["2026-11-08T17:00:00Z ASK-297 is NOT done: held at needs-scope."])
    d = mod.decide(ask297(label_added="2026-11-08T17:40:00Z"), log)
    assert not d["reopen"]


@needs
def test_a_merge_this_job_already_acted_on_stays_done():
    d = mod.decide(ask297(comments=[f"<!-- {mod.MARKER}: {PR} -->\nBack to Backlog"]), {})
    assert not d["reopen"] and "respected" in d["why"]


@needs
@pytest.mark.parametrize("issue,why", [
    (ask297(state="started"), "not completed"),
    (ask297(merged=False), "no merged PR"),
    (ask297(labels=(("owner:sana", "o1"),)), "no hold label"),
    (ask297(label_added="2026-10-19T16:08:50.523Z"), "stale hold"),
])
def test_other_shapes_stay(issue, why):
    d = mod.decide(issue, {})
    assert not d["reopen"] and why in d["why"]


@needs
def test_the_log_is_read_once_per_line_shape():
    log = mod.read_log(LOG + ["garbage line", "2026-11-08T18:00:00Z worker: something else"])
    assert len(log["ASK-297"]["not_done"]) == 2 and len(log["ASK-297"]["start"]) == 1
    assert {lab for _, lab in log["ASK-297"]["not_done"]} == {"needs-scope"}


# --- the comment ------------------------------------------------------------------------

@needs
@pytest.mark.parametrize("label,named", [
    ("needs-scope", "linear-dor-drafter.py"),
    ("blocked:capability", "ASK-3960"),
])
def test_the_comment_names_the_next_consumer(label, named):
    d = mod.decide(ask297(), {})
    d["label"] = label
    body = mod.reopen_comment(d)
    assert body.startswith(f"<!-- {mod.MARKER}: {PR} -->") and named in body
    banned = ("someone", "a human", "a person", "manual", "operator")
    assert not [w for w in banned if w in body.lower()]


# --- the write path -----------------------------------------------------------------------

class Fake:
    def __init__(self, state_ok=True, comment_ok=True, now_state="backlog"):
        self.calls, self.state_ok, self.comment_ok = [], state_ok, comment_ok
        self.now_state = now_state

    def graphql(self, q, v):
        if "issue(id:$id){id state{type}}" in q:
            self.calls.append(("read", v["id"]))
            return {"issue": {"id": v["id"], "state": {"type": self.now_state}}}
        if "issueUpdate" in q:
            self.calls.append(("state", v["input"]["stateId"]))
            return {"issueUpdate": {"success": self.state_ok}}
        if "commentCreate" in q:
            self.calls.append(("comment", v["input"]["body"][:30]))
            return {"commentCreate": {"success": self.comment_ok}}
        raise AssertionError(q[:50])


@needs
def test_state_moves_first_then_one_comment(tmp_path):
    f = Fake()
    pend = tmp_path / "pending.json"
    assert mod.apply_one(f, ask297(), mod.decide(ask297(), {}), "BACKLOG", pend, tmp_path / "acted.json") == "reopened"
    assert [c[0] for c in f.calls] == ["state", "comment"] and f.calls[0][1] == "BACKLOG"
    assert not pend.exists()


@needs
def test_a_refused_state_move_writes_no_comment(tmp_path):
    """A marker on a ticket that never moved would make every later run skip it."""
    f = Fake(state_ok=False)
    with pytest.raises(RuntimeError):
        mod.apply_one(f, ask297(), mod.decide(ask297(), {}), "BACKLOG", tmp_path / "p.json", tmp_path / "acted.json")
    assert [c[0] for c in f.calls] == ["state"]


@needs
def test_a_refused_comment_is_kept_and_posted_next_run(tmp_path):
    """PR #661, Codex P2: moved to Backlog, so no longer a candidate; the comment must
    still land."""
    pend = tmp_path / "pending.json"
    with pytest.raises(RuntimeError):
        mod.apply_one(Fake(comment_ok=False), ask297(), mod.decide(ask297(), {}), "BACKLOG", pend, tmp_path / "acted.json")
    assert list(mod.read_pending(pend)) == ["ASK-297"]
    assert mod.retry_pending(Fake(comment_ok=False), pend) == ([], ["ASK-297"], [])
    assert mod.retry_pending(Fake(), pend) == (["ASK-297"], [], [])
    assert mod.read_pending(pend) == {}


@needs
def test_a_comment_refused_for_good_is_dropped_after_the_cap(tmp_path):
    """PR #661 review, major: it used to exit 6 every hour, and launchd-health paged."""
    pend = tmp_path / "pending.json"
    with pytest.raises(RuntimeError):
        mod.apply_one(Fake(comment_ok=False), ask297(), mod.decide(ask297(), {}), "BACKLOG", pend, tmp_path / "acted.json")
    refusals = 1  # apply_one's own try
    while mod.read_pending(pend):
        f = Fake(comment_ok=False)
        mod.retry_pending(f, pend)
        refusals += sum(1 for c in f.calls if c[0] == "comment")
        assert refusals <= mod.MAX_COMMENT_ATTEMPTS + 1
    # PR #661 round 2, minor: the cap counts every refusal, the first try included.
    assert refusals == mod.MAX_COMMENT_ATTEMPTS


@needs
def test_a_retry_rereads_the_ticket_and_drops_a_comment_that_is_no_longer_true(tmp_path):
    pend = tmp_path / "pending.json"
    mod.write_pending(pend, {"ASK-297": {"issue_id": "uuid-297", "body": "b", "attempts": 1}})
    f = Fake(now_state="completed")
    posted, left, dropped = mod.retry_pending(f, pend)
    assert (posted, left) == ([], []) and "completed" in dropped[0]
    assert [c[0] for c in f.calls] == ["read"]


@needs
def test_a_corrupt_pending_file_is_moved_aside_not_read_as_empty(tmp_path):
    pend = tmp_path / "pending.json"
    pend.write_text('{"ASK-297": {"issue_id": "u", "bo')
    assert mod.read_pending(pend) == {}
    assert not pend.exists() and [p.name for p in tmp_path.iterdir() if "corrupt" in p.name]


@needs
def test_reopens_past_the_cap_are_listed_not_lost():
    issues = [ask297() for _ in range(mod.MAX_REOPENS + 2)]
    for n, i in enumerate(issues):
        i["identifier"] = f"ASK-{n}"
    decisions = [mod.decide(i, {}) for i in issues]
    plan, capped = mod.split_plan(issues, decisions)
    assert len(plan) == mod.MAX_REOPENS and capped == ["ASK-10", "ASK-11"]


@needs
def test_over_100_comments_without_the_marker_is_not_acted_on():
    """PR #661, Codex P1: the marker may sit on page two."""
    issue = ask297()
    issue["comments"]["pageInfo"]["hasNextPage"] = True
    d = mod.decide(issue, {})
    assert not d["reopen"] and "page one" in d["why"]


@needs
def test_refuses_apply_under_pytest():
    assert mod.main(["--apply"]) == mod.EXIT_REFUSED_FIXTURE


# --- the wiring ------------------------------------------------------------------------------

@needs
def test_the_job_runs_hourly_from_a_pinned_tree():
    """Pinned: it reads Linear and the worker log under ~/.config/kipi, never the registry."""
    import plistlib
    raw = (SCRIPTS / "com.kipi.linear-not-done-reopen.plist").read_text()
    assert "q-system/.q-system/scripts/linear-not-done-reopen.py --apply" in raw
    rendered = plistlib.loads(raw.replace("__KIPI_REPO__", "/r").replace("__HOME__", "/h").encode())
    assert rendered["StartInterval"] == 3600
    assert "instance-registry" not in PATH.read_text() and "linear_registry" not in PATH.read_text()
    table = json.loads((QDIR / "job-checkouts.json").read_text())
    assert "com.kipi.linear-not-done-reopen" in table["pinned"]


@needs
def test_a_refused_comment_never_costs_the_once_per_merge_record(tmp_path):
    """PR #661 round 2, major, the reviewer's repro: comment refused, ticket re-closed,
    every hour. It used to reopen every hour; now only the first."""
    pend, acted = tmp_path / "pending.json", tmp_path / "acted.json"
    reopens = 0
    for _hour in range(5):
        log_acted = mod.read_acted(acted)
        d = mod.decide(ask297(), {}, log_acted)
        mod.retry_pending(Fake(comment_ok=False, now_state="completed"), pend)
        if d["reopen"]:
            reopens += 1
            with pytest.raises(RuntimeError):
                mod.apply_one(Fake(comment_ok=False), ask297(), d, "BACKLOG", pend, acted)
    assert reopens == 1
    assert mod.read_acted(acted) == {"ASK-297": [PR]}


@needs
def test_a_new_merge_on_the_same_ticket_can_reopen_it(tmp_path):
    acted = {"ASK-297": ["https://github.com/assafkip/example-client/pull/19"]}
    assert mod.decide(ask297(), {}, acted)["reopen"]


@needs
def test_an_unreadable_acted_record_refuses_to_guess(tmp_path):
    p = tmp_path / "acted.json"
    p.write_text("{not json")
    with pytest.raises(RuntimeError):
        mod.read_acted(p)


@needs
def test_a_malformed_pending_row_is_dropped_not_a_crash(tmp_path):
    pend = tmp_path / "pending.json"
    mod.write_pending(pend, {"ASK-1": {"attempts": "x"}, "ASK-2": "junk"})
    posted, left, dropped = mod.retry_pending(Fake(), pend)
    assert (posted, left) == ([], []) and len(dropped) == 2


# --- ASK-4084: a non-object or corrupt acted.json --------------------------------

@needs
def test_a_non_object_record_is_corrupt_not_never_acted(tmp_path):
    """PR #661 round 3, minor 1: `[]` read as {} and the reopen loop came back."""
    p = tmp_path / "acted.json"
    p.write_text("[]")
    acted, recovered = mod.load_acted_or_recover(p)
    assert recovered and acted == {}
    assert not p.exists() and [q.name for q in tmp_path.iterdir() if "corrupt" in q.name]


@needs
def test_a_corrupt_record_unwedges_after_one_run_with_no_reopens(tmp_path):
    """PR #661 round 3, minor 2: it exited 9 on every hourly run, forever."""
    p = tmp_path / "acted.json"
    p.write_text("{not json")
    acted, recovered = mod.load_acted_or_recover(p)
    assert recovered
    issues = [ask297()]
    decisions = [mod.decide(issues[0], {}, acted)]
    assert decisions[0]["reopen"]                     # the decision alone would act...
    plan, held = mod.plan_for_run(issues, decisions, recovered)
    assert plan == [] and held == ["ASK-297"]         # ...the recovering run does not
    acted2, recovered2 = mod.load_acted_or_recover(p)  # the next run is normal
    assert (acted2, recovered2) == ({}, False)


@needs
def test_a_good_record_is_read_as_is(tmp_path):
    p = tmp_path / "acted.json"
    p.write_text(json.dumps({"ASK-297": [PR]}))
    assert mod.load_acted_or_recover(p) == ({"ASK-297": [PR]}, False)


# --- a ticket closes with its proof, and only with it (ASK-8277) ------------------------------

LIST = "## The work is finished when\n1. The gate refuses it. Seen 2026-12-30: exit 2\n2. The report prints it."
SEEN = LIST + " Seen 2026-12-31: 24 of 24"
ORDER = [".prd-os/issues/ASK-297.md", "a.py"]
RECEIPT = [*ORDER, ".prd-os/receipts.d/x.jsonl"]


def merged(description="", state=("started", "In Review"), files=RECEIPT, open_pr="", done_at="2027-01-02T00:00:00Z", label="owner:sana"):
    issue = {**ask297(labels=((label, "o1"),)), "description": description, "completedAt": done_at,
             "state": {"type": state[0], "name": state[1]}}
    if open_pr:
        issue["attachments"]["nodes"].append({"url": PR[:-2] + "21", "createdAt": "2026-11-08T18:00:00.000Z",
                                              "metadata": {"status": open_pr, "branch": "sana/ask-297-b"}})
    d = mod.decide(issue, {}, pr_files={PR: files})
    return "close" if d.get("close") else "back" if d["reopen"] else "stays"


@pytest.mark.parametrize("want,kw", [
    ("close", {"files": RECEIPT}), ("close", {"files": ["a.py"]}),   # a repo without orders closes as before
    ("back", {"files": ORDER}), ("stays", {"files": None}),
    # chief's live_close_gate.py holds it there until its live check passed (ASK-8268, review of PR 1960).
    ("stays", {"label": "needs-live-check"}), ("stays", {"label": "needs-live-check", "files": ORDER}),
    ("stays", {"label": "needs-live-check", "files": ORDER, "state": ("completed", "Done")}),
    ("close", {"description": SEEN}), ("back", {"description": LIST}),
    ("stays", {"open_pr": "draft"}), ("stays", {"open_pr": "open", "description": LIST}),
    # A Done set by hand goes back too, but only from the day of the switch on.
    ("back", {"state": ("completed", "Done"), "files": ORDER}), ("back", {"state": ("completed", "Done"), "description": LIST}),
    ("stays", {"state": ("completed", "Done"), "files": ORDER, "done_at": "2026-12-01T00:00:00Z"}),
    ("stays", {"state": ("completed", "Done")}),
])
def test_after_a_merge_the_proof_decides(want, kw):
    """ASK-3829 went to Done 8 times in 8 days, by merges of one of its many parts."""
    assert merged(**kw) == want
    assert f'{{completedAt:{{gte:"{mod.SWITCHED}"}}}}' in mod.UNCHECKED_QUERY   # or a Done by hand is never read


def test_the_ticket_moves_to_done_once_and_says_nothing(tmp_path):
    f, issue = Fake(), {**ask297(), "id": "uuid-297"}
    d = {"identifier": "ASK-297", "reopen": False, "close": True, "merge": {"url": PR}, "why": "", "label": None}
    assert mod.apply_one(f, issue, d, "BACKLOG", tmp_path / "p.json", tmp_path / "a.json", done_id="DONE") == "closed"
    assert f.calls == [("state", "DONE")]


def test_a_project_completes_when_every_line_is_seen():
    writes = []

    def graphql(q, v):
        if "projectUpdate" in q:
            writes.append((v["id"], v["input"]))
            return {"projectUpdate": {"success": True}}
        if "projectStatuses" in q:
            return {"projectStatuses": {"nodes": [{"id": "s1", "type": "started"}, {"id": "s9", "type": "completed"}]}}
        return {"projects": {"nodes": [
            {"id": "a", "name": "A", "content": SEEN}, {"id": "b", "name": "B", "content": LIST},
            {"id": "c", "name": "C", "content": "## The work is finished when\nNo finish line known."},
            {"id": "d", "name": "D", "content": None}], "pageInfo": {"hasNextPage": False}}}
    sync = type("S", (), {"graphql": staticmethod(graphql)})
    assert mod.finish_projects(sync, apply=False) == ["A"] and not writes
    assert mod.finish_projects(sync, apply=True) == ["A"] and writes == [("a", {"statusId": "s9"})]
