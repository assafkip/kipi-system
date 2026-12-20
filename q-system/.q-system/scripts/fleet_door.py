#!/usr/bin/env python3
"""How a PYTHON fleet call site reaches `claude` (ASK-4311). The shell sites use
fleet-claude.sh; this is the same door for Python, over the same helper.

WHY A SECOND FRONT END AND NOT JUST fleet-claude.sh. A Python site resolves its
own binary (launchd's PATH is thin, so linear-alert-triage.py probes a login
shell and the drafter walks a list of install paths), and it needs a
`subprocess.run`-shaped answer back. Handing that resolved path to the shim would
throw the resolution away. So every Python site calls `run()` here, and `run()`
calls `fleet_api_key.py exec -- <the site's own argv>`. One helper still reads the
Keychain, picks the key and writes the spend ledger; nothing here does any of it.

TWO DOORS, BY WHO LAUNCHED THE RUN (founder, 2026-11-09: fleet work moves to the
API credit, his own session work stays on the plan):
  run()             always the key. For unattended jobs: launchd, the dispatcher.
  run_for_caller()  the key when the CALLER is a fleet run, the plan otherwise.
                    For tools that run inside whichever session called them (a
                    token-guard hook, an eval an agent starts by hand), so a tool
                    run in the founder's own session never changes what his
                    session bills. "A fleet run" is read from the environment the
                    parent left: the helper sets KIPI_FLEET_KEY_SLOT in every run
                    it starts (fleet_api_key.py, the producer that exists today).
                    KIPI_FLEET_RUN=1 is the mark a launchd fleet job sets for such
                    a child. Its first producer is cap-ladder's RCA rung, handed
                    to lane C on ASK-4395; until that lands, nothing in this tree
                    sets it, and that rung bills the plan.

NO FALLBACK TO THE PLAN WHEN A KEY IS MISSING. The helper refuses (exit 4 no key
or paused, 5 the month's credit gone) and this module says so on the caller's
own stderr, because a silent fallback is the bug this whole change exists to end:
the run would succeed, the founder would pay, and nothing would say so.
KIPI_FLEET_API_KEYS=0 is the one deliberate way back to the plan, the same switch
fleet-claude.sh honours, and it is announced on every call.

ONE EXCEPTION: A CALLER MAY OPT INTO THE PLAN WHEN THE KEY IS OUT OF CREDIT
(plan_on_no_credit=True). The DoR drafter is the producer of every autonomous
worker's Definition of Ready, so a spent key cannot be allowed to stop it
(ASK-7323). This is NOT a fallback for a missing key, a bad setup, or an
unconfirmed auto-reload: only the helper's own money refusals qualify, and the
fallback is announced on stderr. The default stays False for every other caller.

A TIMEOUT STOPS THE WHOLE RUN, NOT ONLY THE HELPER. `subprocess.run(timeout=)`
SIGKILLs the direct child only. Through the door the direct child is the helper,
so the billed `claude` underneath would keep running as an orphan and its cost
would never reach the ledger. The run starts in its own session and a timeout
sends SIGTERM to the whole group first: the helper's handler records the run as
unmetered and kills its child, then a SIGKILL sweeps whatever is left.

A TEST NEVER REACHES THE REAL KEYCHAIN. The helper reads fake keys only under
KIPI_TEST=1, and most existing suites never set it (4 of them did on 2026-11-10).
So the door sets it itself when the run is plainly a test: KIPI_TEST=1 already,
pytest running, or a binary that resolves under the temp root (where every fake
`claude` in this repo lives; no real install does). In that mode an unset ledger
path is pointed at a temp dir too. A test with no fake key then gets exit 4, which
fails it loudly, instead of a real key handed to a fake that records its env.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import claude_failover  # noqa: E402  (ASK-6053: the plan branches fail over between logins)

HELPER = os.path.join(HERE, "fleet_api_key.py")
KEY = "ANTHROPIC_API_KEY"

#: The helper's refusal codes (fleet_api_key.py EXIT_NO_KEY / EXIT_CREDIT_GONE).
EXIT_NO_KEY = 4
EXIT_CREDIT_GONE = 5

#: SIGTERM first so the helper can record the killed run, then SIGKILL.
STOP_GRACE_SECONDS = 10

_LEDGER_VARS = ("KIPI_FLEET_SPEND_LEDGER", "KIPI_FLEET_EVENTS", "KIPI_FLEET_STATE")
_LEDGER_FILES = {"KIPI_FLEET_SPEND_LEDGER": "spend.jsonl",
                 "KIPI_FLEET_EVENTS": "events.jsonl",
                 "KIPI_FLEET_STATE": "state.json"}
_TEST_DIR = {}


#: The claude.ai connectors switch for a HEADLESS fleet run (ASK-6059). This module is
#: the one owner of the policy: plan_env() applies it to every Python door path (and
#: the helper inherits it), and the shell sites eval `fleet_door.py headless-exports`.
#: Why: an unattended `claude -p` loaded all 11 claude.ai connectors (Claude Docs,
#: Gmail, Slack, Notion...), about 40k chars of deferred names and server instructions
#: in the first request, and in 7 days (2026-11-23..30) no fleet-worker, reviewer or
#: chief-class run called one. Measured on a captured first request: =false drops
#: every claude.ai server and leaves the local and plugin MCP servers. Interactive
#: sessions never pass through here, so they keep the connectors.
#: --disallowedTools mcp__claude_ai_Claude_Docs was measured too and is NOT the cut:
#: it drops the 8 tool names and keeps the 1,895-char server instructions.
CONNECTORS_VAR = "ENABLE_CLAUDEAI_MCP_SERVERS"
#: A fleet job that does need a claude.ai connector sets this to 1 and keeps them.
CONNECTORS_OPT_IN = "KIPI_CLAUDEAI_CONNECTORS"


def headless_env(env=None):
    """`env` (a copy) with the claude.ai connectors off, unless the caller opted in or
    already chose a value itself (an explicit caller choice is never overwritten).

    The opt-in also clears an inherited "false": linear-worker.sh exports it for its
    whole tree, so without this a nested job could never opt back in (PR #959 review)."""
    out = dict(os.environ if env is None else env)
    if out.get(CONNECTORS_OPT_IN) == "1":
        if out.get(CONNECTORS_VAR) == "false":
            del out[CONNECTORS_VAR]
    elif CONNECTORS_VAR not in out:
        out[CONNECTORS_VAR] = "false"
    return out


def plan_env(env=None):
    """The headless environment minus the API key: what a plan-billed `claude` runs in."""
    src = headless_env(env)
    return {k: v for k, v in src.items() if k != KEY}


def critical_ticket(ticket, gate_path):
    """`ticket`, normalized, when it is on the active focus gate at `gate_path`; else None.

    Founder, 2026-11-24, verbatim: "for the critical jobs we use the normal account, not the
    api key. this is settled already". The settled ruling is the focus gate's (2026-11-23):
    tickets off the critical list wait "for when the credits are back", so a critical one
    never waits on API credit. why: the review of kipi-system PR #874 (ASK-5586, critical)
    refused "every known key's cycle credit is spent".

    Both arguments are explicit, with no default and no env read, on purpose. The first
    version read KIPI_TICKET from the env and fell back to ~/.config/kipi/focus-gate/focus.json;
    a review exported KIPI_TICKET to its whole subtree, so the reviewer's own test runs read
    the live gate. Two guesses at "am I under a test" (KIPI_TEST, pytest loaded) each missed
    a runner (PR #874 rounds 3 and 4, rca-critical-ticket-routing-test-isolation-2026-11-24).
    The one caller that routes is `fleet_api_key.py exec --ticket --focus-gate`."""
    import json
    ticket = (ticket or "").strip().upper()
    if not ticket or not gate_path:
        return None
    try:
        with open(gate_path, encoding="utf-8") as fh:
            focus = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(focus, dict):
        return None
    critical = {str(t).strip().upper() for t in focus.get("critical") or []}
    return ticket if focus.get("active") and ticket in critical else None


def in_fleet_run(env=None):
    """Did a fleet run launch this one? (See run_for_caller.)"""
    src = os.environ if env is None else env
    return bool(src.get("KIPI_FLEET_KEY_SLOT")) or src.get("KIPI_FLEET_RUN") == "1"


def _temp_roots():
    roots = {tempfile.gettempdir(), "/tmp", "/private/tmp", "/var/folders",
             "/private/var/folders"}
    return {os.path.realpath(r) for r in roots}


def _resolve(binary, env):
    if not binary:
        return None
    if os.sep in binary:
        return os.path.realpath(binary)
    found = shutil.which(binary, path=env.get("PATH"))
    return os.path.realpath(found) if found else None


def in_test(cmd, env):
    if env.get("KIPI_TEST") == "1" or os.environ.get("PYTEST_CURRENT_TEST"):
        return True
    path = _resolve(cmd[0] if cmd else None, env)
    return bool(path) and any(path == r or path.startswith(r + os.sep)
                              for r in _temp_roots())


def door_env(cmd, env=None):
    """The helper's environment. Never an inherited key: the helper injects its own."""
    out = plan_env(env)
    if in_test(cmd, out):
        out["KIPI_TEST"] = "1"
        if any(not out.get(k) for k in _LEDGER_VARS):
            d = _TEST_DIR.get("dir")
            if not d or not os.path.isdir(d):
                d = _TEST_DIR["dir"] = tempfile.mkdtemp(prefix="fleet-door-test-")
            for k in _LEDGER_VARS:
                if not out.get(k):
                    out[k] = os.path.join(d, _LEDGER_FILES[k])
    return out


def door_argv(cmd, actor):
    return [sys.executable, HELPER, "exec", "--actor", actor, "--"] + list(cmd)


def _stop(proc):
    """SIGTERM the run's whole process group, then SIGKILL what is left."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except OSError:
        return
    try:
        proc.wait(timeout=STOP_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _spawn(argv, cmd, input=None, timeout=None, check=False, capture_output=False,
           env=None, **kw):
    """subprocess.run's contract, with the run in its own process group."""
    if input is not None:
        if kw.get("stdin") is not None:
            raise ValueError("stdin and input arguments may not both be used.")
        kw["stdin"] = subprocess.PIPE
    if capture_output:
        if kw.get("stdout") is not None or kw.get("stderr") is not None:
            raise ValueError("stdout and stderr arguments may not be used with capture_output.")
        kw["stdout"] = kw["stderr"] = subprocess.PIPE
    proc = subprocess.Popen(argv, env=env, start_new_session=True, **kw)
    try:
        out, err = proc.communicate(input=input, timeout=timeout)
    except subprocess.TimeoutExpired:
        _stop(proc)
        try:
            out, err = proc.communicate(timeout=STOP_GRACE_SECONDS)
        except (subprocess.TimeoutExpired, ValueError, OSError):
            out = err = None
        raise subprocess.TimeoutExpired(cmd, timeout, output=out, stderr=err)
    except BaseException:
        _stop(proc)
        raise
    rc = proc.poll()
    if check and rc:
        raise subprocess.CalledProcessError(rc, cmd, out, err)
    return subprocess.CompletedProcess(cmd, rc, out, err)


#: What a site puts on a PERMANENT record for a refused door. A closed vocabulary on
#: purpose: the helper's own line can carry a local path, so it stays in this Mac's
#: log, and only this marker reaches Linear (the ASK-204 rule the drafter already
#: follows for a runner refusal).
REFUSED = "the fleet key door refused the run (no key, paused, or no billable credit)"


#: The helper's REFUSAL sentences (fleet_api_key.py cmd_exec, every `return 4/5`),
#: matched as phrases. The `fleet_api_key:` prefix alone is not enough (PR #736
#: review round 2): the helper also writes it on paths that go on to run the child
#: ("cannot read ... starting fresh", "cannot lock", "cannot write"), so a child
#: that then exits 4 itself read as a refused door, and the drafter would have
#: filed "the door refused" on a night the key worked. Pinned against the REAL
#: helper by test_fleet_door.py, so a reworded refusal turns that suite red rather
#: than leaving this check quietly blind.
REFUSAL_PHRASES = (
    "no key has a known credit",
    "no key has auto-reload confirmed off",
    "cycle credit is spent",
    "paused (both credits read as exhausted)",
    "no key for slot",
    "both credits read as exhausted",
)

#: The subset of REFUSAL_PHRASES that means the fleet has no billable credit.
#: Kept separate from configuration refusals (a missing key, an unconfirmed
#: auto-reload) so the opt-in plan fallback can never quietly paper over a setup
#: fault.
MONEY_PHRASES = (
    "cycle credit is spent",
    "both credits read as exhausted",
)


def _refusal_lines(res):
    err = getattr(res, "stderr", None)
    if isinstance(err, bytes):
        err = err.decode("utf-8", "replace")
    return [ln for ln in (err or "").splitlines()
            if ln.startswith("fleet_api_key:") and any(p in ln for p in REFUSAL_PHRASES)]


def door_refused(res):
    """Did the key door refuse this run (no key, paused, or no billable credit)?

    Exit 4 or 5 alone is ambiguous, since a child may exit 4 itself, so one of the
    helper's own refusal sentences on the captured stderr is required as well. A
    refusal is the MACHINE's, not the issue's (ASK-869): it refuses every item
    behind this one the same way.

    WHO ASKS (PR #736 review rounds 1 and 2): the two sites where a refusal would
    otherwise land on a permanent record or burn a batch. The drafter stops its
    batch and files the closed marker; alert triage names the door. Every other
    Python site fails that one call, and run() below says so on its stderr.
    """
    return (getattr(res, "returncode", None) in (EXIT_NO_KEY, EXIT_CREDIT_GONE)
            and bool(_refusal_lines(res)))


def refused_for_money(res):
    """Did the door refuse because the fleet has no billable credit? (ASK-592)

    Reads the helper's own refusal sentence, so it is true on exactly the runs
    the door stopped for money and false on a configuration refusal or on the
    night credit returns.
    """
    return door_refused(res) and any(
        p in ln for ln in _refusal_lines(res) for p in MONEY_PHRASES)


def _say_refusal(actor, res):
    if not door_refused(res):
        return  # the child's own exit code, or the helper's line already reached stderr
    sys.stderr.write("fleet_door: %s was refused by the fleet key door (exit %d) and did "
                     "NOT fall back to the plan: %s\n"
                     % (actor, res.returncode, _refusal_lines(res)[-1]))
    sys.stderr.flush()


def run(cmd, actor, env=None, plan_on_no_credit=False, **kw):
    """`subprocess.run(cmd, ...)`, billed to a fleet API key. For unattended jobs.

    plan_on_no_credit=True is the one exception to the no-fallback rule, for a
    caller that must keep running after the fleet's credit is gone. It applies
    only when the helper itself reports a money stop; a missing key or a bad
    setup still refuses.
    """
    src = os.environ if env is None else env
    if src.get("KIPI_FLEET_API_KEYS", "1") == "0":
        sys.stderr.write("fleet_door: KIPI_FLEET_API_KEYS=0 -- %s bills the PLAN, not the "
                         "API credit\n" % actor)
        sys.stderr.flush()
        return _plan(cmd, actor, src, **kw)
    res = _spawn(door_argv(cmd, actor), list(cmd), env=door_env(cmd, src), **kw)
    if plan_on_no_credit and refused_for_money(res):
        sys.stderr.write("fleet_door: %s found no fleet API credit; falling back to "
                         "the PLAN\n" % actor)
        sys.stderr.flush()
        return _plan(cmd, actor, src, **kw)
    _say_refusal(actor, res)
    return res


def run_for_caller(cmd, actor, env=None, **kw):
    """The key inside a fleet run, the plan (key stripped) inside anyone else's."""
    src = os.environ if env is None else env
    if in_fleet_run(src):
        return run(cmd, actor, env=env, **kw)
    return _plan(cmd, actor, src, **kw)


def _plan(cmd, actor, src, **kw):
    """A plan-billed run. Through claude_failover, because the plan is a LOGIN and a
    limit on one login is answered by the other (RULE-2026-11-30-S). Both plan branches
    above used to call _spawn here directly, so eight Python callers failed on a weekly
    limit while the other login had usage left (ASK-6053)."""
    return claude_failover.run(
        list(cmd), caller=actor, env=plan_env(src),
        spawn=lambda argv, **k: _spawn(argv, list(cmd), **k), **kw)


def runner(actor, plan_on_no_credit=False):
    """run() as a drop-in for subprocess.run (lean_call.run(runner=), run_model(run=))."""
    def _run(cmd, **kw):
        return run(cmd, actor, plan_on_no_credit=plan_on_no_credit, **kw)
    _run.fleet_door = ("run", actor)  # what a site's test asserts it was handed
    return _run


def runner_for_caller(actor):
    def _run(cmd, **kw):
        return run_for_caller(cmd, actor, **kw)
    _run.fleet_door = ("run_for_caller", actor)
    return _run


def headless_exports(env=None):
    """Shell lines that apply headless_env() to a shell site's own environment."""
    src = os.environ if env is None else env
    out = headless_env(src)
    k = CONNECTORS_VAR
    if out.get(k) == src.get(k):
        return ""
    # Only the module's own literal or a removal is ever emitted, never a caller value.
    return "unset %s\n" % k if k not in out else "export %s=%s\n" % (k, out[k])


if __name__ == "__main__":
    # `eval "$(python3 fleet_door.py headless-exports)"`: fleet-claude.sh and
    # linear-worker.sh take the policy from here, so there is one writer of it.
    if sys.argv[1:] == ["headless-exports"]:
        sys.stdout.write(headless_exports())
        sys.exit(0)
    sys.stderr.write("usage: fleet_door.py headless-exports\n")
    sys.exit(2)
