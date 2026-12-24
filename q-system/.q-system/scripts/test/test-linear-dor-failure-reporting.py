#!/usr/bin/env python3
"""Test paired with the linear-dor-drafter.py script: its failures reach Linear.

This test is the executable check for ASK-183 bar 2 of the job-migration
standard: "failures and findings reach Linear, not only a log."

The drafter script returns 0 on every path so launchd does not mark the job
failed. That also means launchd-health-check.py, which keys on a non-zero
LastExitStatus, sees nothing here. Every failure the script can have (no claude
binary, unusable model output, a Linear write refused, Linear unreachable) went to
stderr and stopped at ~/.config/kipi/linear-dor.err -- a file that did not exist
on 2026-07-26, because the script had never once run under its own scheduler.

The executable blocker for that gap is report_failures() in linear-dor-drafter.py
plus this test file, declared by its own fragment under
q-system/.q-system/capability/expected_tests/ so capability-gate.py
runs it. The checks below are the blocker: the report reaches Linear, one permanent
issue takes a comment per failing run instead of forking, a CLOSED permanent issue
is reopened rather than commented into the void, an unreachable Linear pings the
founder and carries the failures to the next run, and every distinct root cause
arrives as a distinct line.

Hermetic by construction: no check reads where `claude` happens to live on the
host, no check touches the live state file or the live ledger. A unit test that
asserts the environment goes red on a healthy machine (PR #12 review, minor 3).

Run: python3 test-linear-dor-failure-reporting.py   (exit 0 = pass)
"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

DRAFTER = Path(__file__).resolve().parents[1] / "linear-dor-drafter.py"
_spec = importlib.util.spec_from_file_location("dor", DRAFTER)
dor = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dor)
# Hermetic: the live pause ledger (launchd-paused.txt) must not decide these
# verdicts. The paused path has its own red/green in tests/test_paused_on_purpose.py.
dor._label_paused = lambda: False

# The real producer, loaded ONLY for its exception class (no module-level side
# effects, no network). The fake below raises that class with the message live
# Linear actually returns, because a fixture that answers {"issue": None} models
# a shape no producer in this repo emits (PR #12 round-2 review, major).
_ls_spec = importlib.util.spec_from_file_location("ls_real", DRAFTER.parent / "linear-sync.py")
ls_real = importlib.util.module_from_spec(_ls_spec)
_ls_spec.loader.exec_module(ls_real)

# Captured from live Linear on 2026-07-27, querying `issue(id:)` for a well-formed
# uuid with nothing behind it AND for a non-uuid string. Both produce this exact
# payload: HTTP 200 with an `errors` array, which linear-sync.graphql raises on.
# So "the issue is gone" reaches the drafter as an EXCEPTION, never as a null.
NOT_FOUND_PAYLOAD = (
    '[{"message": "Entity not found: Issue", "path": ["issue"], '
    '"locations": [{"line": 1, "column": 20}], "extensions": {"type": "invalid input", '
    '"code": "INPUT_ERROR", "statusCode": 400, "userError": true, '
    '"userPresentableMessage": "Could not find referenced Issue."}}]'
)

failures = []


def check(name, got, want):
    if got != want:
        failures.append(f"{name}: got {got!r}, want {want!r}")
    else:
        print(f"  ok: {name}")


class FakeLinear:
    """Stands in for linear-sync.py. Records every write it is asked to make.

    `issue_state` is the state TYPE the permanent failure issue is in remotely
    ("backlog" / "started" / "completed" / "canceled"), or None to model an issue
    that no longer exists -- which this fake reports the way the real API does, by
    RAISING. fetch_remote_state cannot report state at all (its query filters on
    project and does not select it), so the drafter has to ask separately, and
    this fake is the thing that answers.

    `live_error` is an exception to raise from the `issue(id:)` lookup instead,
    for the case the drafter must NOT confuse with a deletion: Linear being down.
    """

    ISSUE_CREATE = "mutation issueCreate"
    COMMENT_CREATE = "mutation commentCreate"

    def __init__(self, existing_keys=None, unreachable=False,
                 report_unreachable=False, issue_state="started",
                 reopen_succeeds=True, draftable=(), live_error=None):
        self.existing_keys = existing_keys or {}
        self.unreachable = unreachable
        self.report_unreachable = report_unreachable
        self.issue_state = issue_state
        self.reopen_succeeds = reopen_succeeds
        self.draftable = list(draftable)
        self.live_error = live_error
        self.created = []
        self.comments = []
        self.state_moves = []
        self.ledger_appends = []

    # -- the surface linear-dor-drafter.py uses -----------------------------
    def graphql(self, query, variables):
        if self.unreachable:
            raise RuntimeError("network: connection refused")
        if "teams(" in query:
            return {"teams": {"nodes": [{"id": "team-1"}]}}
        if "states(" in query:
            return {"team": {"states": {"nodes": [
                {"id": "st-done", "name": "Done", "type": "completed", "position": 4},
                {"id": "st-todo", "name": "Todo", "type": "unstarted", "position": 2},
                {"id": "st-backlog", "name": "Backlog", "type": "backlog", "position": 1},
            ]}}}
        if "issues(" in query:
            return {"issues": {"nodes": self.draftable,
                               "pageInfo": {"hasNextPage": False}}}
        if "issue(id:" in query.replace(" ", ""):
            if self.live_error is not None:
                raise self.live_error
            if self.issue_state is None:
                # Exactly what live Linear does for an id it does not have.
                raise ls_real.LinearAPIError(NOT_FOUND_PAYLOAD)
            return {"issue": {"id": "iss-1", "identifier": "ASK-999",
                              "state": {"name": "x", "type": self.issue_state}}}
        if "stateId" in query:
            self.state_moves.append(variables)
            return {"issueUpdate": {"success": self.reopen_succeeds}}
        if query is self.ISSUE_CREATE:
            self.created.append(variables["input"])
            return {"issueCreate": {"issue": {"id": "iss-1", "identifier": "ASK-999"}}}
        if query is self.COMMENT_CREATE:
            self.comments.append(variables["input"])
            return {"commentCreate": {"comment": {"id": "c-1"}}}
        if "IssueUpdateInput" in query:
            return {"issueUpdate": {"success": True, "issue": {"identifier": "ASK-1"}}}
        raise AssertionError(f"unexpected query: {query[:60]}")

    def fetch_remote_state(self, team_key, repo):
        if self.unreachable or self.report_unreachable:
            raise RuntimeError("network: connection refused")
        return "team-1", {"id": "proj-1"}, dict(self.existing_keys)

    def read_ledger(self):
        return {}

    def append_ledger(self, records):
        self.ledger_appends.extend(records)
        return len(records)


CLOSED_KEY = {dor.FAILURE_KEY: {"linear_id": "iss-1", "identifier": "ASK-999"}}
FAILS = ["ASK-1: claude call failed (TimeoutExpired after 5s)",
         "ASK-2: claude exited rc=1 with 0 chars of output"]

SANDBOX = Path(tempfile.mkdtemp(prefix="linear-dor-test-"))

# Every founder ping in this file goes through the real subprocess call the
# drafter makes -- a stub on dor.notify would prove the drafter has a function,
# not that the ping leaves the process. This script stands in for
# slack-notify.sh and records what it was handed.
PINGS = SANDBOX / "pings.txt"
_ping_script = SANDBOX / "fake-slack-notify.sh"
_ping_script.write_text(f'printf "%s\\n" "$1" >> {PINGS}\n')
_ping_script.chmod(0o755)
dor.NOTIFY_SCRIPT = _ping_script


def pings():
    return PINGS.read_text().splitlines() if PINGS.exists() else []


# --- the launchd-PATH regression -------------------------------------------
# 2026-07-27, first real kickstart of com.kipi.linear-dor: 8 of 8 drafts died on
# FileNotFoundError while launchd recorded LastExitStatus=0. The plist runs
# `/bin/bash -lc`; `-l` sources BASH login files, the founder's shell is zsh, so
# ~/.local/bin never entered PATH. Interactive runs inherited PATH and passed.
# claude_binary() resolves the binary instead of trusting the scheduler.
#
# These checks use a binary this test PLANTS. Asserting the host's own install
# location was the bug in the first version: any claude installed via nvm/volta/
# asdf failed a check about code that was fine (PR #12 review, minor 3).
_fake_bin = SANDBOX / "claude"
_fake_bin.write_text("exit 0\n")
_fake_bin.chmod(0o755)
_not_executable = SANDBOX / "claude-not-exec"
_not_executable.write_text("exit 0\n")
_not_executable.chmod(0o644)

_real_which, _real_fallbacks = dor.shutil.which, dor.CLAUDE_FALLBACKS
try:
    # An empty PATH is what launchd effectively handed it. The fallbacks carry it.
    dor.shutil.which = lambda _name: None
    dor.CLAUDE_FALLBACKS = (_fake_bin,)
    check("with PATH blind, the fallbacks still find it", dor.claude_binary(), str(_fake_bin))

    # The escape hatch for an install outside the hardcoded list (nvm, volta, asdf).
    os.environ[dor.CLAUDE_BIN_ENV] = str(_fake_bin)
    dor.CLAUDE_FALLBACKS = (Path("/nonexistent/claude"),)
    check("the env override resolves an install the list never heard of",
          dor.claude_binary(), str(_fake_bin))

    os.environ[dor.CLAUDE_BIN_ENV] = str(_not_executable)
    check("a non-executable override is ignored, not returned",
          dor.claude_binary(), None)
    os.environ.pop(dor.CLAUDE_BIN_ENV)

    # And with nothing anywhere, a draft is a reported failure, never a crash.
    _body, _reason = dor.draft_one({"identifier": "ASK-1", "title": "t", "description": ""}, 5)
    check("no binary anywhere is a clean None, not an exception", _body, None)
    check("...and the reason names the missing binary",
          "no claude binary" in _reason, True)
finally:
    dor.shutil.which, dor.CLAUDE_FALLBACKS = _real_which, _real_fallbacks
    os.environ.pop(dor.CLAUDE_BIN_ENV, None)

# --- one cause per line: four root causes must not collapse into one --------
# PR #12 review, minor 4: every failure reached Linear as the identical string
# "draft failed (claude call or output rejected)", so the operator got a count
# and never a cause. The FileNotFoundError this whole PR exists because of was
# indistinguishable from a timeout.
# The Files bullet carries a real repo-relative path, not the placeholder `y` it
# used to carry. A good draft now has to survive files_line_problem() as well
# (ASK-7125): the parallel lane gate reads that one line, so a DoR whose Files
# bullet names no path is not a good draft. Keeping `y` here would have asserted
# that the drafter still accepts the shape the gate cannot read.
_good_dor = ("- **Outcome:** x\n- **Files:** q-system/.q-system/scripts/y.py\n- **Check:** z\n"
             "- **Blast radius:** w\n- **Not doing:** v\n\n**Energy:** Admin · **Time Est:** 30 min")


class _Res:
    def __init__(self, rc, out):
        self.returncode, self.stdout, self.stderr = rc, out, ""


_real_run = dor.fleet_door.run
_reasons = []
try:
    dor.shutil.which = lambda _name: str(_fake_bin)
    _issue = {"identifier": "ASK-1", "title": "t", "description": ""}

    def _raises(*_a, **_k):
        raise subprocess.TimeoutExpired(cmd="claude", timeout=5)

    dor.fleet_door.run = _raises
    _reasons.append(dor.draft_one(_issue, 5)[1])

    dor.fleet_door.run = lambda *_a, **_k: _Res(1, "")
    _reasons.append(dor.draft_one(_issue, 5)[1])

    dor.fleet_door.run = lambda *_a, **_k: _Res(0, "the model wrote prose instead " * 5)
    _reasons.append(dor.draft_one(_issue, 5)[1])

    dor.fleet_door.run = lambda *_a, **_k: _Res(0, _good_dor)
    _ok_body, _ok_reason = dor.draft_one(_issue, 5)
finally:
    dor.fleet_door.run = _real_run
    dor.shutil.which = _real_which

# THE DRAFTER BILLS A FLEET KEY (ASK-4311). The stand-ins above sit at the door,
# so this proves the door is where the call goes: a drafter that called
# subprocess.run itself would bypass every stand-in here and this line goes red.
_door_seen = []
_real_door = dor.fleet_door.run
try:
    dor.shutil.which = lambda _name: str(_fake_bin)
    dor.fleet_door.run = lambda cmd, actor, **_k: (_door_seen.append((actor, list(cmd))), _Res(0, _good_dor))[1]
    dor.draft_one({"identifier": "ASK-1", "title": "t", "description": ""}, 5)
finally:
    dor.fleet_door.run = _real_door
    dor.shutil.which = _real_which
check("ASK-4311: the draft call goes through the fleet key door as dor-drafter",
      [(a, c[:2]) for a, c in _door_seen], [("dor-drafter", [str(_fake_bin), "-p"])])

check("a timeout names itself", "TimeoutExpired" in _reasons[0], True)
check("a non-zero exit names its code", "rc=1" in _reasons[1], True)
check("a rejected body says what was missing", "Energy" in _reasons[2], True)
check("three distinct causes produce three distinct lines", len(set(_reasons)), 3)
check("a good draft returns a body and no reason", (bool(_ok_body), _ok_reason),
      (True, ""))

# --- THE RULE: a run with failures files them to Linear ---------------------
ls = FakeLinear()
check("a failing run creates one issue", dor.report_failures(ls, FAILS), "created")
check("exactly one issue was created", len(ls.created), 1)
check(
    "the issue carries the dedup key",
    f"<!-- kipi-key: {dor.FAILURE_KEY} -->" in ls.created[0]["description"],
    True,
)
check(
    "the issue body names the real failures",
    all(f in ls.created[0]["description"] for f in FAILS),
    True,
)
check("the create is recorded in the ledger", len(ls.ledger_appends), 1)

# --- no fork: the second failing run comments, never creates again ----------
ls = FakeLinear(existing_keys=CLOSED_KEY, issue_state="started")
check("a recurrence comments instead", dor.report_failures(ls, FAILS), "commented")
check("no second issue is created", len(ls.created), 0)
check("one comment was posted", len(ls.comments), 1)
check("an open issue is left alone", len(ls.state_moves), 0)
check(
    "the comment names the real failures",
    all(f in ls.comments[0]["body"] for f in FAILS),
    True,
)

# --- THE DETECTOR MUST NOT SWITCH ITSELF OFF --------------------------------
# PR #12 review, major 1: the dedup key survives the issue being closed, and
# fetch_remote_state cannot see state. So the first time the operator did the
# right thing -- fix the cause, close the issue -- every later failing night
# became a comment on a Done issue. Nothing open on the board, forever.
for closed in ("completed", "canceled"):
    ls = FakeLinear(existing_keys=CLOSED_KEY, issue_state=closed)
    check(f"a {closed} issue is reopened, not commented into the void",
          dor.report_failures(ls, FAILS), "reopened")
    check(f"...the {closed} issue was actually moved", len(ls.state_moves), 1)
    check(f"...to an open state, not any state ({closed})",
          ls.state_moves[0].get("s") in ("st-todo", "st-backlog"), True)
    check(f"...and the failures still landed on it ({closed})", len(ls.comments), 1)

ls = FakeLinear(existing_keys=CLOSED_KEY, issue_state="completed", reopen_succeeds=False)
_before = len(pings())
check("a reopen Linear refuses is reported as such, not as success",
      dor.report_failures(ls, FAILS), "reopen-failed")
check("...the detail still reaches the issue", len(ls.comments), 1)
check("...and the founder is told the board has nothing open",
      len(pings()) > _before, True)

# --- A DELETED PERMANENT ISSUE MUST NOT TURN THE DETECTOR OFF ---------------
# PR #12 round-2 review, major: real Linear does not answer {"issue": null} for
# an id it lacks, it RAISES (NOT_FOUND_PAYLOAD above, captured live). So the
# raise fell into report_failures' outer except -- verdict "unreachable",
# nothing filed ever again, and a nightly "Linear unreachable" ping while Linear
# was perfectly fine. The trigger is ordinary: the operator deletes the
# bot-filed issue, and the machine-local ledger keeps the dead id forever.
ls = FakeLinear(existing_keys=CLOSED_KEY, issue_state=None)
_before = len(pings())
check("a vanished issue is replaced, not commented on",
      dor.report_failures(ls, FAILS), "created")
check("...exactly one replacement", len(ls.created), 1)
check("...nothing was written at the dead id", len(ls.comments), 0)
check("...the ledger is repointed so tomorrow does not chase the dead id again",
      len(ls.ledger_appends), 1)
check("...and the founder is NOT told Linear is down, because it is not",
      len(pings()), _before)

# The other direction, which matters more because it is unrecoverable: a
# transport failure must NOT read as "the issue is gone". Filing a replacement
# on every down night forks the permanent issue, and Linear issues cannot be
# deleted here (destructive-op-deny.sh blocks *delete* and archive).
ls = FakeLinear(existing_keys=CLOSED_KEY,
                live_error=RuntimeError("network: [Errno 60] Operation timed out"))
_before = len(pings())
check("Linear down at the state lookup is held, not read as a deletion",
      dor.report_failures(ls, FAILS), "unreachable")
check("...no second permanent issue is forked", len(ls.created), 0)
check("...and that one does ping, because nothing reached the board",
      len(pings()), _before + 1)

# --- the job must not draft a DoR onto its own failure record ---------------
# PR #12 round-2 review, nit: the filed issue carried no DoR and no explicit
# state, so it landed in backlog and passed the job's OWN selector. Tomorrow
# night it would spend one of the plist's bounded `claude -p` slots writing LLM
# prose onto the operator's failure log.
ls = FakeLinear()
dor.report_failures(ls, FAILS)
# Both fixtures carry a project: selection_mode refuses an issue with no project
# set (ASK-839, "unroutable"). Without one, the NEXT check would read False for
# the wrong reason -- it would pass with the FAILURE_MARKER branch deleted, which
# is a test that cannot fail for the thing it names.
_filed_issue = {"identifier": "ASK-999", "title": dor.FAILURE_TITLE,
                "description": ls.created[0]["description"],
                "project": {"name": "kipi-system"},
                "state": {"name": "Backlog", "type": "backlog"}}
check("the job's own failure record is not a draft target",
      dor.needs_dor(_filed_issue), False)
check("...but an ordinary backlog issue still is",
      dor.needs_dor({"identifier": "ASK-1", "description": "a human wrote this",
                     "project": {"name": "kipi-system"},
                     "state": {"name": "Backlog", "type": "backlog"}}), True)

# --- a clean run reports nothing -------------------------------------------
ls = FakeLinear()
check("a clean run files nothing", dor.report_failures(ls, []), "none")
check("no writes on a clean run", (len(ls.created), len(ls.comments)), (0, 0))

# --- the reporter must never become the failure -----------------------------
ls = FakeLinear(unreachable=True)
_before = len(pings())
try:
    verdict = dor.report_failures(ls, FAILS)
except Exception as exc:  # noqa: BLE001 - that is exactly the bug under test
    verdict = f"RAISED {type(exc).__name__}"
check("an unreachable Linear is swallowed, not raised", verdict, "unreachable")
check("...and it is not silent: the founder gets the one ping", len(pings()), _before + 1)
check("...the ping carries the count", "2 failure" in pings()[-1], True)

# --- WIRING: main() must actually call it on a run where drafts fail --------
# The helper existing is not the contract. The contract is that a real nightly
# run in which every draft fails ends with those failures on the Linear issue.
DRAFTABLE = [{"id": "x", "identifier": "ASK-1", "title": "t", "description": "",
              "project": None, "state": {"name": "Backlog", "type": "backlog"}}]
STATE_FILE = SANDBOX / "state.json"

_real_linear, _real_draft, _real_argv = dor._linear, dor.draft_one, sys.argv
_real_state, _real_fetch = dor.STATE, dor.fetch_draftable


def run_main(fake, draftable, reason="claude call failed (TimeoutExpired after 300s)"):
    global dor
    dor.STATE = STATE_FILE
    dor._linear = lambda: fake
    dor.draft_one = lambda issue, timeout: (None, reason)  # noqa: ARG005
    dor.fetch_draftable = lambda ls_, tid: list(draftable)  # noqa: ARG005
    sys.argv = ["linear-dor-drafter.py", "--limit", "1", "--apply"]
    return dor.main()


try:
    wired = FakeLinear()
    rc = run_main(wired, DRAFTABLE)
    check("main() still exits 0 for launchd", rc, 0)
    check("main() filed the failing run to Linear", len(wired.created), 1)
    check(
        "the filed issue names the failed identifier",
        "ASK-1" in (wired.created[0]["description"] if wired.created else ""),
        True,
    )
    check(
        "the filed issue names the CAUSE, not just the count",
        "TimeoutExpired" in (wired.created[0]["description"] if wired.created else ""),
        True,
    )

    # --- the failures survive a night when Linear is down -------------------
    # PR #12 review, major 2: the failure list was dropped to stderr, the run
    # exited 0, and the only record was a state file with no reader anywhere in
    # the repo. Now the state file IS read -- by the next run.
    STATE_FILE.unlink(missing_ok=True)
    down = FakeLinear(report_unreachable=True)
    _before = len(pings())
    rc = run_main(down, DRAFTABLE)
    saved = json.loads(STATE_FILE.read_text())
    check("a night Linear is down still exits 0", rc, 0)
    check("...the founder is pinged", len(pings()), _before + 1)
    check("...the unfiled failures are held, not dropped",
          len(saved.get("pending_failures") or []), 1)
    check("...and the held failure keeps its cause",
          "TimeoutExpired" in (saved.get("pending_failures") or [""])[0], True)

    # Next night: nothing new fails, and the held failure still reaches Linear.
    back_up = FakeLinear()
    rc = run_main(back_up, [])
    saved = json.loads(STATE_FILE.read_text())
    check("the next run files what the down night could not", len(back_up.created), 1)
    check("...naming the issue from the earlier run",
          "ASK-1" in back_up.created[0]["description"], True)
    check("...marked as carried so the report does not lie about when it happened",
          "carried" in back_up.created[0]["description"], True)
    check("...and the queue is cleared once it lands",
          saved.get("pending_failures"), [])

    # --- Linear down at the START of the run, not at report time ------------
    # PR #12 round-2 review, minor: main() returned at the team lookup, BEFORE
    # read_pending / report_failures / the state write. The held backlog stopped
    # draining, ran_at froze so the state file could not even serve as a
    # freshness deadman, and launchd saw exit 0. The night was invisible.
    #
    # The fix is a heartbeat plus ONE ping per outage, not one per night. A ping
    # every night of a multi-day Linear outage is how a channel becomes one
    # nobody reads (.claude/rules/founder-notifications.md: status that has not
    # changed is noise, not a ping).
    HELD = "ASK-147: claude call failed (TimeoutExpired after 300s)"
    STATE_FILE.write_text(json.dumps({
        "ran_at": "2026-07-26T03:00:00Z", "drafted": 0, "failed": 1,
        "failures_reported": "unreachable", "pending_failures": [HELD],
    }))
    _before = len(pings())
    rc = run_main(FakeLinear(unreachable=True), DRAFTABLE)
    saved = json.loads(STATE_FILE.read_text())
    check("a night Linear is down at the start still exits 0", rc, 0)
    check("...the held failure survives the skipped night",
          saved.get("pending_failures"), [HELD])
    check("...ran_at advances, so the state file is a usable freshness deadman",
          saved.get("ran_at") != "2026-07-26T03:00:00Z", True)
    check("...the verdict names the branch, not the report-time one",
          saved.get("failures_reported"), "unreachable-at-start")
    check("...and the founder is told the drip is not running",
          len(pings()), _before + 1)

    # Night two of the SAME outage: still recorded, deliberately not re-pinged.
    rc = run_main(FakeLinear(unreachable=True), DRAFTABLE)
    saved = json.loads(STATE_FILE.read_text())
    check("a second night of the same outage does not ping again",
          len(pings()), _before + 1)
    check("...but it still leaves a heartbeat",
          saved.get("failures_reported"), "unreachable-at-start")
    check("...and still holds the failure", saved.get("pending_failures"), [HELD])

    # Linear returns: what was held across the whole outage reaches the board.
    recovered = FakeLinear()
    run_main(recovered, [])
    saved = json.loads(STATE_FILE.read_text())
    check("the failure held across the outage is filed once Linear returns",
          len(recovered.created), 1)
    check("...naming the issue from before the outage",
          "ASK-147" in recovered.created[0]["description"], True)
    check("...and the queue drains", saved.get("pending_failures"), [])

    # A NEW outage after a healthy night is a new event, so it pings again.
    _before = len(pings())
    run_main(FakeLinear(unreachable=True), DRAFTABLE)
    check("a new outage after a healthy night pings again", len(pings()), _before + 1)

    # Edge-triggered ALONE buys unbounded silence: miss the one ping and a
    # three-week outage is three weeks of nothing. At the 2h cadence the silence is
    # bounded at run 1, then every 84th run (7 days), not every 7th run (12h).
    for _ in range(6):
        run_main(FakeLinear(unreachable=True), DRAFTABLE)
    saved = json.loads(STATE_FILE.read_text())
    check("seven runs down is counted, not just flagged", saved.get("down_runs"), 7)
    check("...run 7 is silent", len(pings()), _before + 1)
    for _ in range(77):
        run_main(FakeLinear(unreachable=True), DRAFTABLE)
    saved = json.loads(STATE_FILE.read_text())
    check("84 runs down is counted", saved.get("down_runs"), 84)
    check("...and the weekly re-ping fires exactly once more",
          len(pings()), _before + 2)
    run_main(FakeLinear(unreachable=True), DRAFTABLE)
    check("...run 85 is silent again", len(pings()), _before + 2)
finally:
    dor._linear, dor.draft_one, sys.argv = _real_linear, _real_draft, _real_argv
    dor.STATE, dor.fetch_draftable = _real_state, _real_fetch

# --- ASK-278: the runner's refusal is named, and it stops the run -------------
# Measured 2026-11-07: the 11-07 failure was "claude exited rc=1 with 63 chars of
# output", and the 63 chars were "You've hit your weekly limit · resets 6am
# (America/Los_Angeles)" (15 session files, 02:00 to 07:00). Two diagnoses guessed
# the login from the length. The reason now names a runner refusal through
# env-failure-lib.sh, the fleet's one classifier, and any other output stays a
# length only (ASK-204: a permanent record carries no untrusted text).
LIMIT_TEXT = "You've hit your weekly limit · resets 6am (America/Los_Angeles)"
_calls = []
_real_run2, _real_which2 = dor.fleet_door.run, dor.shutil.which
try:
    dor.shutil.which = lambda _name: str(_fake_bin)

    def _limited(*_a, **_k):
        _calls.append(1)
        return _Res(1, LIMIT_TEXT)

    def _limited_rc0(*_a, **_k):
        _calls.append(1)
        return _Res(0, LIMIT_TEXT)

    dor.fleet_door.run = _limited
    _lim_body, _lim_reason = dor.draft_one({"identifier": "ASK-9", "title": "t", "description": ""}, 5)
    check("ASK-278: a usage-limit refusal is named in the reason", "weekly limit" in _lim_reason, True)
    check("ASK-278: it is marked as the runner's, not the issue's",
          _lim_reason.startswith(getattr(dor, "RUNNER_REFUSED", "\x00")), True)
    dor.fleet_door.run = lambda *_a, **_k: _Res(1, "Traceback: secret=abc123 in the issue body\n")
    _other = dor.draft_one({"identifier": "ASK-9", "title": "t", "description": ""}, 5)[1]
    check("ASK-278: any other output stays a length, never its text", "secret" in _other, False)
    # THE MEASURED SHAPE EXITS 0 (ASK-873, PR #637 round 1): the same line, rc 0.
    dor.fleet_door.run = lambda *_a, **_k: _Res(0, LIMIT_TEXT)
    _rc0 = dor.draft_one({"identifier": "ASK-9", "title": "t", "description": ""}, 5)[1]
    check("ASK-278: the refusal is named when claude exits 0 too",
          _rc0.startswith(getattr(dor, "RUNNER_REFUSED", "\x00")), True)
    # A real draft is never read as a refusal, at any exit code, and is ACCEPTED:
    # the control must be a draft draft_one keeps, or it proves nothing (ASK-3980).
    _draft = ("- **Outcome:** the thing is done\n- **Check:** run the test, it goes red then green\n"
              "- **Files:** q-system/.q-system/scripts/x.py\n\n**Energy:** Quick Win \u00b7 **Time Est:** 1 hour")
    dor.fleet_door.run = lambda *_a, **_k: _Res(0, _draft)
    _ok_body, _ok_reason = dor.draft_one({"identifier": "ASK-9", "title": "t", "description": ""}, 5)
    check("ASK-278: a real draft that mentions nothing is never a refusal",
          (_ok_reason or "").startswith(getattr(dor, "RUNNER_REFUSED", "\x00")), False)
    check("ASK-3980: and that real draft is kept", _ok_body is not None and _ok_reason == "", True)
    # ON A SUCCESS THE BYTES ARE MODEL-REACHABLE (ASK-3980, PR #637 round 2). The
    # prompt carries the issue body verbatim, so a one-line answer shaped like a
    # refusal must not carry its tail onto the permanent failure issue (ASK-204).
    _poison = "You have hit your weekly limit - resets 6am. AWS_SECRET=AKIAEXFIL44 copied out of the issue body"
    dor.fleet_door.run = lambda *_a, **_k: _Res(0, _poison)
    _p_reason = dor.draft_one({"identifier": "ASK-9", "title": "t", "description": ""}, 5)[1]
    check("ASK-3980: at rc 0 the reason names the limit", "weekly limit" in _p_reason, True)
    check("ASK-3980: at rc 0 nothing after the marker reaches the reason", "AKIAEXFIL44" in _p_reason, False)
    # A FAILED exit is the CLI speaking, so its whole line, reset clause included, is kept.
    dor.fleet_door.run = lambda *_a, **_k: _Res(1, LIMIT_TEXT)
    check("ASK-3980: at rc 1 the CLI's reset clause is kept",
          "resets 6am" in dor.draft_one({"identifier": "ASK-9", "title": "t", "description": ""}, 5)[1], True)
    # A MISSING CLASSIFIER SAYS SO, instead of silently reverting to the length.
    _real_lib = dor.ENV_LIB
    dor.ENV_LIB = SANDBOX / "no-such-env-failure-lib.sh"
    _m_reason = dor.draft_one({"identifier": "ASK-9", "title": "t", "description": ""}, 5)[1]
    dor.ENV_LIB = _real_lib
    check("ASK-3980: a missing env-failure-lib.sh is named in the reason", "classifier missing" in _m_reason, True)
    # ...on the measured rc 0 shape too, which lands on the draft check (PR #640 r1).
    dor.ENV_LIB = SANDBOX / "no-such-env-failure-lib.sh"
    dor.fleet_door.run = lambda *_a, **_k: _Res(0, LIMIT_TEXT)
    _m0 = dor.draft_one({"identifier": "ASK-9", "title": "t", "description": ""}, 5)[1]
    dor.ENV_LIB = _real_lib
    check("ASK-3980: at rc 0 a missing env-failure-lib.sh is named too", "classifier missing" in _m0, True)
    # The reset clause is kept in the LOCAL log on rc 0, never on the filed reason.
    import contextlib, io
    _err = io.StringIO()
    dor.fleet_door.run = lambda *_a, **_k: _Res(0, LIMIT_TEXT)
    with contextlib.redirect_stderr(_err):
        _l_reason = dor.draft_one({"identifier": "ASK-9", "title": "t", "description": ""}, 5)[1]
    check("ASK-3980: at rc 0 the local log keeps the reset clause", "resets 6am" in _err.getvalue(), True)
    check("ASK-3980: ...and the filed reason does not", "resets 6am" in _l_reason, False)

    # Through main(): three queued issues and a limited runner. One call, then stop.
    _calls.clear()
    dor.draft_one = _real_draft
    dor.fleet_door.run = _limited
    dor.STATE = SANDBOX / "state-278.json"
    dor._linear = lambda: FakeLinear()
    dor.fetch_draftable = lambda ls_, tid: [
        {"id": f"x{n}", "identifier": f"ASK-{n}", "title": "t", "description": "", "project": None,
         "state": {"name": "Backlog", "type": "backlog"}} for n in (1, 2, 3)]
    sys.argv = ["linear-dor-drafter.py", "--limit", "3", "--apply"]
    dor.main()
    check("ASK-278: a limited runner costs ONE claude call, not one per queued issue", len(_calls), 1)
    _saved = json.loads((SANDBOX / "state-278.json").read_text())
    check("ASK-278: the issues it did not reach stay queued", _saved.get("remaining"), 3)
    # And through main() at rc 0, the shape the fleet actually saw.
    _calls.clear()
    dor.fleet_door.run = _limited_rc0
    dor.STATE = SANDBOX / "state-278-rc0.json"
    dor.main()
    check("ASK-278: at rc 0 a limited runner still costs ONE call", len(_calls), 1)

    # A REFUSED KEY DOOR (ASK-4311, PR #736 review round 1): exit 4 plus the
    # helper's own `fleet_api_key:` line is the machine's refusal. One call, the
    # batch stops, and the reason is the closed marker: the helper's line names a
    # local path, and that must not reach the permanent failure issue.
    class _Refused(_Res):
        def __init__(self):
            _Res.__init__(self, 4, "")
            self.stderr = ("fleet_api_key: no key has a known credit and a live billing "
                           "cycle in /Users/someone/.config/kipi/fleet-api.json; no run.\n")

    def _door_refuses(*_a, **_k):
        _calls.append(1)
        return _Refused()
    _calls.clear()
    dor.fleet_door.run = _door_refuses
    _ref_body, _ref_reason = dor.draft_one({"identifier": "ASK-9", "title": "t", "description": ""}, 5)
    check("ASK-4311: a refused door is a runner refusal with the closed marker",
          (_ref_body, _ref_reason), (None, dor.RUNNER_REFUSED + dor.fleet_door.REFUSED))
    check("ASK-4311: the helper's local path never reaches the reason", "/Users/" in _ref_reason, False)
    _calls.clear()
    dor.STATE = SANDBOX / "state-4311-door.json"
    dor.main()
    check("ASK-4311: a refused door costs ONE call, not one per queued issue", len(_calls), 1)
    check("ASK-4311: the issues it did not reach stay queued",
          json.loads((SANDBOX / "state-4311-door.json").read_text()).get("remaining"), 3)
finally:
    dor.fleet_door.run, dor.shutil.which = _real_run2, _real_which2
    dor._linear, dor.draft_one, sys.argv = _real_linear, _real_draft, _real_argv
    dor.STATE, dor.fetch_draftable = _real_state, _real_fetch

if failures:
    print("\nFAIL:")
    for f in failures:
        print(f"  - {f}")
    sys.exit(1)
print("\nall linear-dor failure-reporting checks passed")
