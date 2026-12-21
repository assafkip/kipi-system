#!/usr/bin/env python3
"""The DoR drafter refuses the two issue shapes a DoR cannot help (ASK-839).

THE DEFECT. linear-dor-drafter.py selected on state + description alone. It
therefore drafted a Definition of Ready onto:

  1. fleet alert tickets filed by alert-to-linear.py, whose body is a raw alert
     line ("auto-commit left 3 file(s) uncommitted") that nobody scoped, and
  2. issues with no project at all, which linear-worker.sh cannot route to any
     checkout because in_this_repo() is false for them in every repo at once.

Writing a DoR onto either does not make it executable. It makes it READY-SHAPED,
and ready-shaped is the only thing the worker queue checks. So the drip was
manufacturing permanently-unreachable work, one batch a night.

MEASURED against the live ASK board 2026-08-15: 81 open alert tickets, 19 of
them already drafted onto, and all 19 sat in the UNREACHABLE bucket -- 43% of it.
62 more were still queued for the same treatment.

This is the second question ASK-839 asked in so many words ("should the DoR
drafter refuse to draft onto a project-unset issue?"). The answer is yes, and
this file is the answer in a form that can fail.

Run: python3 q-system/.q-system/scripts/test/test-dor-refuses-unroutable.py
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# REF HATCH, copied from test-worker-project-scope.sh. Points the suite at a
# different copy of the drafter so the PRE-FIX one can be checked out of a git
# ref and watched to FAIL. A regression case added after its own fix has never
# been observed red, and an unobserved-red case asserts nothing.
#
#   git show <ref>:q-system/.q-system/scripts/linear-dor-drafter.py > /tmp/old.py
#   KIPI_DRAFTER_UNDER_TEST=/tmp/old.py python3 test-dor-refuses-unroutable.py
DRAFTER = os.environ.get("KIPI_DRAFTER_UNDER_TEST") or os.path.join(
    HERE, "..", "linear-dor-drafter.py")

PASS, FAIL = 0, 0


def ok(name):
    global PASS
    PASS += 1
    print(f"  ok   {name}")


def bad(name, detail=""):
    global FAIL
    FAIL += 1
    print(f"  FAIL {name}\n     {detail}")


def load(path):
    spec = importlib.util.spec_from_file_location("dor_drafter_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def issue(ident, project=None, desc="", labels=(), state="backlog"):
    """The shape ISSUES_Q returns. Fields copied from that query, not invented:
    a fixture built from a guess tests the guess (feedback_fixtures_from_producers)."""
    return {
        "id": ident, "identifier": ident, "title": "fixture " + ident,
        "description": desc,
        "project": ({"name": project} if project else None),
        "state": {"name": state, "type": state},
        "labels": {"nodes": [{"id": n, "name": n} for n in labels]},
    }


ALERT_BODY = (
    "Filed automatically by the fleet alert path.\n\n"
    "```\n[consulting] auto-commit left 3 file(s) uncommitted\n```\n\n"
    "<!-- kipi-alert-fingerprint: deadbeefdeadbeef -->"
)


def run(mod, label):
    print(f"== DoR drafter selection ({label})")

    # The control. Without it every assertion below is satisfied by a
    # selection_mode() that returns None for everything.
    normal = issue("ASK-800", project="kipi-system", desc="just a description")
    if mod.selection_mode(normal) == "draft":
        ok("still drafts an ordinary routable issue (ASK-800)")
    else:
        bad("still drafts an ordinary routable issue (ASK-800)",
            f"selection_mode returned {mod.selection_mode(normal)!r}")

    alert_routed = issue("ASK-801", project="kipi-system", desc=ALERT_BODY)
    if mod.selection_mode(alert_routed) is None:
        ok("refuses a fleet alert ticket even when it HAS a project (ASK-801)")
    else:
        bad("refuses a fleet alert ticket even when it HAS a project (ASK-801)",
            f"selection_mode returned {mod.selection_mode(alert_routed)!r} -- "
            "an alert is not dispatch work whether or not it is routable")

    alert_unset = issue("ASK-802", project=None, desc=ALERT_BODY)
    if mod.selection_mode(alert_unset) is None:
        ok("refuses a project-unset fleet alert ticket (ASK-802)")
    else:
        bad("refuses a project-unset fleet alert ticket (ASK-802)",
            f"selection_mode returned {mod.selection_mode(alert_unset)!r}")

    unset = issue("ASK-803", project=None, desc="a real engineering issue, no project")
    if mod.selection_mode(unset) is None:
        ok("refuses a project-unset issue: a DoR would make it ready and "
           "unreachable (ASK-803)")
    else:
        bad("refuses a project-unset issue (ASK-803)",
            f"selection_mode returned {mod.selection_mode(unset)!r} -- drafting "
            "onto an unroutable ticket promotes it into a queue nothing serves")

    # AN ISSUE THAT TALKS ABOUT ALERTS IS NOT AN ALERT (ASK-839, PR #191 round 4).
    # The exclusion matched the bare marker NAME anywhere in the body, so any
    # issue whose prose merely names the mechanism was dropped from drafting
    # forever, silently. The body below is copied out of ASK-839's own live
    # description -- the issue that BUILT this exclusion is excluded by it, which
    # is how the defect was found. Same class as the bare "Definition of Ready"
    # substring that removed a founder's issue from this drafter (sp-b784a19a): a
    # comment marker is structure, a sentence naming it is not.
    about_alerts = issue(
        "ASK-805", project="kipi-system",
        desc="| Population | Count |\n| -- | -- |\n"
             "| Open project-unset alert tickets (carry `kipi-alert-fingerprint`) | 81 |\n\n"
             "The writer stamps kipi-alert-fingerprint into every ticket it files.")
    if mod.selection_mode(about_alerts) == "draft":
        ok("drafts an ordinary issue that only DISCUSSES the alert marker (ASK-805)")
    else:
        bad("drafts an ordinary issue that only DISCUSSES the alert marker (ASK-805)",
            f"selection_mode returned {mod.selection_mode(about_alerts)!r} -- "
            "matching the bare name silently excludes real work from drafting")

    # The other half of the same predicate: the writer's real stamp still has to
    # be caught. Asserting only the new case would let the fix be "delete the
    # exclusion", which is the original defect back.
    odd_spacing = issue("ASK-806", project="kipi-system",
                        desc="alert body\n\n<!--kipi-alert-fingerprint:abc123-->")
    if mod.selection_mode(odd_spacing) is None:
        ok("still refuses the writer's stamp with no spaces around it (ASK-806)")
    else:
        bad("still refuses the writer's stamp with no spaces around it (ASK-806)",
            f"selection_mode returned {mod.selection_mode(odd_spacing)!r}")

    # The redrive path runs BEFORE the project test in selection_mode, so it has
    # its own case: an issue Sana refused is re-scoped by this job, and losing
    # that path would silently strand every needs-scope issue.
    redrive = issue("ASK-804", project="kipi-system",
                    desc="## Definition of Ready\nOutcome: x",
                    labels=(mod.NEEDS_SCOPE_LABEL,))
    if mod.selection_mode(redrive) == "redraft":
        ok("the needs-scope redrive still works (ASK-804)")
    else:
        bad("the needs-scope redrive still works (ASK-804)",
            f"selection_mode returned {mod.selection_mode(redrive)!r}")


def run_started(mod, label):
    """A started issue nobody is working is drafted again; a lane's is not (ASK-3825).

    Driven through fetch_draftable with the REAL linear-sync.py, so the rule the
    drafter asks is the same started_hold_reason the worker picker asks. Only the
    transport is replaced: graphql answers from a dict, and KIPI_STATE_DIR points
    at an empty temp dir so no live claim file is ever read.
    """
    import tempfile
    from datetime import datetime, timedelta, timezone
    print(f"== DoR drafter, started tickets ({label})")
    spec = importlib.util.spec_from_file_location(
        "ls_for_drafter_test", os.path.join(HERE, "..", "linear-sync.py"))
    ls = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ls)
    now = datetime.now(timezone.utc)

    def started(ident, hours, **kw):
        node = issue(ident, project="kipi-system", state="started", **kw)
        node["startedAt"] = (now - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")
        return node

    board = [
        started("ASK-820", 24 * 30, desc="a real issue with no DoR yet"),
        started("ASK-821", 1, desc="a lane moved this to In Progress an hour ago and marked it"),
        started("ASK-822", 24 * 30, desc="## Definition of Ready\nOutcome: x",
                labels=(mod.NEEDS_SCOPE_LABEL,)),
        started("ASK-823", 24 * 30, desc="a person started this and touched it an hour ago"),
    ]
    # ASK-5845: no fleet history is held only while Linear saw an update inside 6h.
    # Set it on the node so the hold is for that reason, never "no updatedAt".
    board[3]["updatedAt"] = (now - timedelta(hours=1)).isoformat().replace("+00:00", "Z")

    def fake_graphql(query, variables):
        if "attachments(" in query:
            return {"issue": {"attachments": {"nodes": []}}}
        return {"issues": {"nodes": board, "pageInfo": {"hasNextPage": False}}}

    ls.graphql = fake_graphql
    old_state = os.environ.get("KIPI_STATE_DIR")
    old_lanes = os.environ.get("KIPI_LANES_DIR")
    state = tempfile.mkdtemp()
    os.environ["KIPI_STATE_DIR"] = state
    # Founder ruling 2026-12-21 (ASK-7444): no 24h clock holds a started ticket, so
    # what holds the lane's hour-old ASK-821 is its lane-mark.py marker. A temp lanes
    # dir, so the real ~/.config/kipi/lanes is never read by this test.
    lanes = tempfile.mkdtemp()
    os.environ["KIPI_LANES_DIR"] = lanes
    with open(os.path.join(lanes, "ASK-821.json"), "w") as fh:
        fh.write('{"agent": "lane-a", "until": "%s"}'
                 % (now + timedelta(hours=2)).isoformat().replace("+00:00", "Z"))
    # The fleet ran ASK-820, ASK-821 and ASK-822; nobody in it ran ASK-823.
    with open(os.path.join(state, "linear-worker-attempts.json"), "w") as fh:
        fh.write('{"ASK-820": {"rounds": 1}, "ASK-821": {"rounds": 1}, '
                 '"ASK-822": {"rounds": 1}}')
    try:
        got = {i["identifier"] for i in mod.fetch_draftable(ls, "team-fixture")}
        ranked = {i["identifier"]: m for m, i in mod.prioritise(
            [i for i in board if i["identifier"] in got])}
    finally:
        if old_state is None:
            os.environ.pop("KIPI_STATE_DIR", None)
        else:
            os.environ["KIPI_STATE_DIR"] = old_state
        if old_lanes is None:
            os.environ.pop("KIPI_LANES_DIR", None)
        else:
            os.environ["KIPI_LANES_DIR"] = old_lanes

    if "ASK-820" in got:
        ok("drafts a started issue abandoned 30 days with no claim and no PR (ASK-820)")
    else:
        bad("drafts an abandoned started issue (ASK-820)",
            f"THE DEFECT: selected {sorted(got)}; a started ticket is invisible to the drafter")
    if "ASK-821" not in got:
        ok("leaves alone a ticket moved to In Progress an hour ago (ASK-821, the lane trap)")
    else:
        bad("leaves an hour-old started ticket alone (ASK-821)",
            "the drafter would rewrite a live lane ticket")
    if "ASK-823" not in got:
        ok("leaves alone a started ticket the fleet never ran that Linear updated an hour ago (ASK-823)")
    else:
        bad("leaves a ticket with no worker history alone (ASK-823)",
            "the drafter would rewrite a ticket a lane or a person started")
    if ranked.get("ASK-822") == "redraft":
        ok("a started needs-scope refusal is ranked a redraft, not a first draft (ASK-822)")
    else:
        bad("a started needs-scope refusal is ranked a redraft (ASK-822)",
            f"selected {sorted(got)}, ranked {ranked}")


run(load(DRAFTER), os.path.basename(DRAFTER))
run_started(load(DRAFTER), os.path.basename(DRAFTER))
print()
print(f"  {PASS} passed, {FAIL} failed")
sys.exit(0 if FAIL == 0 else 1)
