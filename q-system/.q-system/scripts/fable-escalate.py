#!/usr/bin/env python3
"""Cross-model escalation: when Opus is stuck, Fable triages (ASK-311).

Pairs with `.claude/rules/fable-escalation.md`. This script is the ONLY caller
of `claude -p --model claude-fable-5-2` in the fleet, and the only writer of the
escalation ledger. Two callers:

  token-guard.py  — automatic, on a Tier-A stuck BLOCK (see WHY SYNCHRONOUS)
  a human/agent   — `fable-escalate.py --trigger founder-repeat --reason "..."`
                    for the Tier-B/C judgment triggers the rule carries

Fable does NOT implement. It returns a triage packet (diagnosis / what to stop
doing / next path / the refuting check) and Opus keeps the work.

Contract with token-guard: one JSON object on stdout —
  {"triage": str|null, "escalated": bool, "capped": bool, "notified": bool,
   "delivered": bool, "handed_off": bool, "starved": bool, "failure": str|null}
`notified` means a page was ATTEMPTED; `delivered` means it could actually have
left the machine. They are separate because slack-notify.sh exits 0 having sent
nothing when no webhook resolves, so one field cannot carry both facts without
lying about one of them.
`escalated` means Fable answered; `handed_off` means that answer actually landed
at the pending file the guard collects from. Same reason they are two fields: a
triage that was computed and could not be written is a spend with no delivery,
and when it happens `failure` says so rather than staying null (ASK-886).
`starved` means no call was made at all because the transcript could not be read.
It is not the negation of `escalated`: a call that ran and failed is also
`escalated: false`, and the two need different next actions -- a starved run is a
plumbing defect on this machine, a failed one is a model or timeout problem. A
starved run also spends no cap slot (token-guard.py's request_escalation).
Exit is ALWAYS 0. A non-zero exit from here would turn a triage attempt into a
guard crash, and the guard's job (blocking a runaway loop) outranks this one.

WHY SYNCHRONOUS, AND ONLY FROM token-guard.py (decision D1, ASK-311).
The paired test is q-system/.q-system/tests/test_fable_escalation.py; the hook
that calls this script is token-guard.py on its PreToolUse exit-2 path.
Measured 2026-08-02: `claude -p --model claude-fable-5` answered in 5.35s, not
the 20-60s the design brief assumed. That exit-2 path is the one moment where
the session has ALREADY stopped — the agent is about to be told to give up — so
a few seconds there cost nothing that was not already lost, and the test suite
pins the ceiling at FABLE_CAP calls per actor. The same call on a warn tier, or
on UserPromptSubmit while the founder waits, would be latency with a human in
the loop; those tiers instead hand over the CLI this script exposes.

WHY THE PACKET GOES ON STDIN, NOT ARGV.
argv is world-readable through `ps`. The packet is a slice of the session
transcript, so it can carry file contents, error text and prompts. stdin is not
in the process table and has no length limit.
"""

import argparse
import collections
import datetime
import hashlib
# notify_channel_configured() loads linear-sync.py through importlib.util. It
# was never imported, so the NameError was swallowed by that function's own
# except and the channel read as absent on every machine (ASK-4033).
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time

# The triage model. ASK-6025: 5-2 over 5, replayed 2026-11-30 on 2 ledger packets
# rebuilt byte-exact, in the argv below: four sections held on both, $0.39-0.40
# vs $0.50 per call at equal tokens. With tools on, 5-2 called tools (3-4 turns).
FABLE_MODEL = "claude-fable-5-2"
RCA_MODEL_FALLBACK = "claude-opus-5"
RCA_TOOLS = "Read,Grep,Glob,Bash"
RCA_ALLOWED_TOOLS = (
    "Read,Grep,Glob,Bash(gh pr view:*),Bash(gh pr diff:*),Bash(gh pr checks:*),"
    "Bash(gh run view:*),Bash(git log:*),Bash(git show:*),Bash(git diff:*)"
)
# ASK-6017: the triage call reads one packet on stdin and calls no tool. Without
# a strict empty MCP config, every call opened with ~34k chars of deferred MCP
# tool names and instructions (109 runs in 7 days, measured 2026-11-30). Same
# literal as fleet_load.STRICT_EMPTY, the config linear-worker.sh passes.
NO_MCP_CONFIG = '{"mcpServers":{}}'

DEFAULT_TIMEOUT = 45        # seconds; the hook runner's own default is 60
DEFAULT_CAP = 2             # escalations per actor per session, then the human
TRANSCRIPT_WINDOW = 25      # trailing records fed to Fable
PER_RECORD_CHARS = 600
PACKET_CHAR_CAP = 12000
REASON_CHARS = 800          # the caller's own message, bounded at this end too

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, HERE)
import fleet_door  # noqa: E402  (ASK-4311: who pays for the triage call)

#: This runs from the token-guard hook inside ANY session and from cap-ladder's
#: nightly rung, so the call FOLLOWS ITS CALLER (ASK-4311): a fleet run (a worker
#: session the key door started, or a launchd job that sets KIPI_FLEET_RUN=1 for
#: this child) bills a fleet API key through the metered door; the founder's own
#: session stays on his plan with any inherited key stripped, exactly as before.
#: cap-ladder.py does not set the mark yet: that file is lane C's (ASK-4395), and
#: until it does, cap-ladder's RCA rung bills the plan.
DOOR_ACTOR = "fable-escalate"
QROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
DEFAULT_LEDGER_DIR = os.path.join(QROOT, "output", "fable-escalations")
DEFAULT_NOTIFY = os.path.join(HERE, "slack-notify.sh")

ASK = """You are triaging a stuck coding agent. You are NOT implementing anything.

Return exactly four labelled sections, no preamble:
DIAGNOSIS: what is actually blocking, as one falsifiable claim.
STOP: the approach that is looping, named concretely.
NEXT: one concrete action, with the command or file path that proves it.
REFUTE: the command that would show this diagnosis is wrong.

Be blunt and specific. If the packet is not enough to diagnose, say so in
DIAGNOSIS and make NEXT the command that would collect what is missing."""


# --------------------------------------------------------------------------
# packet
# --------------------------------------------------------------------------

def _render(record):
    """One transcript record as a short plain-text line, or None."""
    message = record.get("message")
    if not isinstance(message, dict):
        return None
    role = message.get("role") or record.get("type") or "?"
    content = message.get("content")
    if isinstance(content, str):
        parts = [content]
    elif isinstance(content, list):
        parts = []
        for block in content:
            if not isinstance(block, dict):
                continue
            kind = block.get("type")
            if kind == "text":
                parts.append(str(block.get("text", "")))
            elif kind == "tool_use":
                parts.append("[tool %s] %s" % (
                    block.get("name"),
                    json.dumps(block.get("input", {}), default=str)))
            elif kind == "tool_result":
                parts.append("[result] %s" % json.dumps(
                    block.get("content", ""), default=str))
    else:
        return None
    body = " ".join(p for p in parts if p).strip()
    if not body:
        return None
    return "%s: %s" % (role, body[:PER_RECORD_CHARS])


def transcript_tail(path, window=TRANSCRIPT_WINDOW):
    """The last `window` renderable records of a Claude Code transcript.

    BOUNDED ON PURPOSE. The window is what makes the fresh-session property
    testable: the child sees a slice we can hash and log, not 'the session'.
    An unreadable or absent transcript yields nothing — the packet degrades to
    the trigger and the guard's own message, which still beats no triage.
    """
    if not path or not os.path.exists(path):
        return []
    lines = []
    try:
        with open(path, encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                rendered = _render(record)
                if rendered:
                    lines.append(rendered)
    except OSError:
        return []
    return lines[-window:]


def _fixture_refusal():
    """The single definition of "a suite must not spend a real model call".

    Lives here rather than inline in call_fable because escalate() has to CHECK
    IT FIRST, ahead of the starvation refusal below. Both refuse the call, so
    neither can bill anything, but they record different reasons and the fixture
    reason is the one a suite author needs to see. Ordering it second would have
    hidden the chokepoint behind starvation for every test that passes an empty
    transcript_path, which is how most of them are written -- a safety guard
    that stops being reachable stops being tested, and an untested guard is the
    one that is broken when it finally matters.
    """
    if os.environ.get("KIPI_FABLE_CLAUDE_CMD"):
        return None
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return "fixture run: refused to spend a real Fable call"
    return None


TRANSCRIPT_OK = "ok"


def transcript_status(path, stop_after=None):
    """(status, renderable_record_count) for a session transcript.

    WHY THIS IS ITS OWN FUNCTION AND NOT A BOOL INSIDE build_packet.
    Measured 2026-08-03: 31 escalations ran, and 23 of them sent a packet whose
    entire session tail was the literal "(transcript unavailable)". Nothing in
    the ledger said so. The row recorded packet_bytes and a confident-looking
    diagnosis, and that diagnosis was Fable paraphrasing the trigger line back
    at us, because the trigger line was the only content in the packet. The
    empty packets were only findable at all because they are byte-identical
    (845 for the volume-ceiling reason, 757 for exact-retry), which is a
    forensic accident, not observability. So the REASON a packet had no
    transcript is now recorded on the row rather than re-derived from byte
    sizes by the next person.

    `stop_after` exists for the hook: token-guard runs on a 5s budget and only
    needs "is there anything at all to read", so it stops at the first
    renderable record instead of rendering a 5MB transcript.
    """
    if not path:
        return "no transcript path supplied", 0
    if not os.path.exists(path):
        return "transcript path does not exist: %s" % path, 0
    count = 0
    try:
        with open(path, encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if _render(record):
                    count += 1
                    if stop_after and count >= stop_after:
                        return TRANSCRIPT_OK, count
    except OSError as exc:
        return "transcript unreadable: %s" % exc, 0
    if not count:
        return "transcript has no renderable records", 0
    return TRANSCRIPT_OK, count


def build_packet(trigger, reason, transcript_path):
    """Header + as much recent tail as fits + the four-section ASK.

    THE ASK IS RESERVED BEFORE THE TAIL IS FITTED, and the tail is filled
    newest-first so the OLDEST records are the ones dropped.

    Scar (PR #75 round 1, Codex minor): this was header + tail + ASK joined and
    then sliced [:PACKET_CHAR_CAP]. A full window is TRANSCRIPT_WINDOW x
    PER_RECORD_CHARS = 25 x 600 = 15000 against a 12000 cap, so on any busy
    session the slice cut the ASK off entirely -- Fable was handed a transcript
    and never asked a question -- and what it did cut from the tail was the
    NEWEST end, which is the part describing the loop. Truncating from the end
    is backwards for both halves of the packet at once.
    """
    # Capped HERE, not only by the caller. token-guard trims the reason to 500,
    # but the CLI path (Tier B/C, a human typing --reason) has no such limit,
    # and an over-long one would push the total past the cap and put the ASK
    # back within reach of a truncation.
    header = [
        "TRIGGER: %s" % str(trigger)[:200],
        "WHAT THE GUARD SAID: %s" % ((reason or "(none)")[:REASON_CHARS]),
        "",
    ]
    label = "RECENT SESSION TAIL (%d of %d records, oldest first):"
    fixed = len("\n".join(header)) + len(ASK) + len(label % (99, 99)) + 8
    budget = max(0, PACKET_CHAR_CAP - fixed)

    tail = transcript_tail(transcript_path)
    kept = []
    for line in reversed(tail):
        if len(line) + 1 > budget:
            break
        budget -= len(line) + 1
        kept.append(line)
    kept.reverse()

    body = [label % (len(kept), len(tail))]
    body.extend(kept or ["(transcript unavailable)"])
    return "\n".join(header + body + ["", ASK])


# --------------------------------------------------------------------------
# the call
# --------------------------------------------------------------------------

# LAUNCHD'S PATH HAS NO ~/.local/bin (ASK-5788). cap-ladder runs this under
# launchd, where shutil.which("claude") finds nothing: every cap RCA on ASK-4431
# (rungs 1 to 4, 2026-11-27/28) logged "claude binary not found", so rungs 1-3
# climbed with no RCA and rung 4 had no decision to record. Same scar as
# linear-alert-triage.py CLAUDE_CANDIDATES (ASK-3823).
CLAUDE_CANDIDATES = ("~/.local/bin/claude", "~/.claude/local/claude",
                     "/opt/homebrew/bin/claude", "/usr/local/bin/claude")


def claude_binary():
    found = shutil.which("claude")
    if found:
        return found
    for cand in CLAUDE_CANDIDATES:
        path = os.path.expanduser(cand)
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def call_fable(packet, timeout, model=None, tools=None, extra_args=None):
    """(triage, failure). Never raises, never hangs, never leaks a child.

    The triage caller keeps FABLE_MODEL and `--tools ""`. The cap RCA passes the
    routed Opus model and its read-only tool set.

    start_new_session + killpg, NOT subprocess.run(timeout=...). A plain run()
    kills only the direct child; a grandchild still holding the inherited stdout
    pipe keeps communicate() blocked long after the timeout fired, which is the
    exact hang this branch exists to make impossible. Scar: the same shape cost
    a full debugging session on a captured `claude -p` call earlier in this repo.
    fleet_door owns that now (own session, the whole group stopped on a timeout),
    on both the plan path and the key path, so there is one copy of it.
    """
    command = os.environ.get("KIPI_FABLE_CLAUDE_CMD")

    # --- fixture-run chokepoint -------------------------------------------
    # A suite must never spend a real model call. MEASURED, not assumed: adding
    # this branch turned the pre-existing tests/test_token_guard.py from 0.7s
    # into 60.9s with 6 failures, because six of its cases drive the volume
    # ceiling and every one of them started billing Fable. Per-suite stubbing
    # would have fixed those six and left the next ceiling test someone writes
    # on the live path — the same three holes as the slack-notify scar
    # (2026-08-01): only branches that carry the stub, only tests someone
    # remembered, only at write time.
    #
    # PYTEST_CURRENT_TEST is set by pytest for the duration of every test and is
    # inherited by subprocesses; nothing in production sets it. That asymmetry
    # is total in both directions, which is what makes it safe to refuse on.
    # An explicit KIPI_FABLE_CLAUDE_CMD overrides it, because a suite that
    # points at its own stub has already opted out of the live path.
    if not command and _fixture_refusal():
        return None, _fixture_refusal()

    command = command or claude_binary()
    if not command or not os.path.exists(command):
        return None, "claude binary not found"

    env = dict(os.environ)
    # RECURSION GUARD. The child is itself a `claude` process, so without this
    # its own token-guard could hit a stuck block and escalate again, and each
    # escalation would fork another. One marker closes the whole tree.
    env["KIPI_FABLE_ESCALATION"] = "0"
    env.pop("KIPI_FABLE_CLAUDE_CMD", None)

    # Run OUTSIDE the project. A `claude -p` started in the repo loads the
    # repo's CLAUDE.md, rules and hooks — neither fresh nor free, and it would
    # make "the child saw only the packet" untrue.
    workdir = os.environ.get("TMPDIR") or "/tmp"

    started = time.time()
    try:
        proc = fleet_door.run_for_caller(
            [command, "-p", "--model", model or FABLE_MODEL,
             "--strict-mcp-config", "--mcp-config", NO_MCP_CONFIG,
             # The triage child reads a text packet and makes no tool call, and each schema
             # is re-sent on every request (ASK-6018). The cap RCA passes its read-only set.
             "--tools", "" if tools is None else tools, *(extra_args or [])],
            actor=DOOR_ACTOR,
            input=packet, capture_output=True, text=True, env=env, cwd=workdir,
            timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, "timeout after %ss" % timeout
    except OSError as exc:
        return None, "spawn failed: %s" % exc
    out, err = proc.stdout, proc.stderr

    if proc.returncode != 0:
        return None, "exit %s: %s" % (proc.returncode, (err or "").strip()[:200])
    triage = (out or "").strip()
    if not triage:
        return None, "empty response after %.1fs" % (time.time() - started)
    return triage, None


# --------------------------------------------------------------------------
# ledger (single writer)
# --------------------------------------------------------------------------

def log_row(row):
    """Append one row under an exclusive lock.

    Single-writer chokepoint: two actors in one session (an orchestrator and a
    subagent) can escalate in the same second, and a bare append is only atomic
    below the pipe buffer. A packet hash plus a triage body clears it easily.
    """
    directory = os.environ.get("KIPI_FABLE_LEDGER_DIR") or DEFAULT_LEDGER_DIR
    path = os.path.join(
        directory, "escalations-%s.jsonl" % time.strftime("%Y-%m-%d"))
    try:
        os.makedirs(directory, exist_ok=True)
        import fcntl
        with open(path, "a", encoding="utf-8") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            fh.flush()
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass  # an unwritable ledger must never cost the caller its block


def notify_channel_configured():
    """True when an alert could actually leave this machine.

    An explicit KIPI_FABLE_NOTIFY_CMD means the caller supplied its own
    notifier and owns its delivery semantics, so its channel is not ours to
    judge.

    Scar (sp-7773af84, measured 2026-08-14, the reason this reads Linear and not
    a webhook): on 2026-08-10 slack-notify.sh's destination changed from Slack to
    Linear -- it now shells alert-to-linear.py and never resolves a webhook at
    all. This function was left behind still gating on the retired Slack webhook (an env var and
    a state file), which by then decided NOTHING about whether an
    alert could be filed. Two failures came out of that, in opposite directions:

      1. Production: a machine holding a valid Linear key but no leftover webhook
         file answered False here, so `send_ping` returned False WITHOUT EVER
         RUNNING THE NOTIFIER. The watchdog's page was suppressed by a channel
         that no longer exists.
      2. CI: test_launchd_health_check.py set a webhook to a refused port and
         asserted "not delivered". The webhook was inert, so the assertion was
         really measuring whether the runner had a Linear key -- it failed on
         `refuses -> NOT delivered` on a keyed machine and on the opposite
         assertion, `accepts -> delivered`, in CI. It could not be green anywhere,
         and on a keyed machine it filed REAL tickets (ASK-736 repeats, ASK-744,
         ASK-745, all canceled).

    So the channel is asked about the destination that exists. The key lookup is
    borrowed from linear-sync.py -- the fleet's single writer for how it talks to
    Linear, and the same module alert-to-linear.py loads -- rather than re-derived
    here, because a copy is exactly what drifted above. KIPI_ALERT_CAPTURE is a
    genuine configured destination too: the message is appended to that file and
    nothing is dropped, which is what the bash and python suites redirect into.

    A load failure or a missing key answers False -- "no channel" -- which the
    callers read as NOT delivered. That costs a duplicate alert, never a missed
    one. It is the same trade the rest of this path makes.
    """
    if os.environ.get("KIPI_FABLE_NOTIFY_CMD"):
        return True
    if (os.environ.get("KIPI_ALERT_CAPTURE") or "").strip():
        return True
    try:
        spec = importlib.util.spec_from_file_location(
            "kipi_linear_sync_channel",
            os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "linear-sync.py"))
        if spec is None or spec.loader is None:
            return False
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.linear_api_key()
    except Exception:  # noqa: BLE001
        return False
    return True


# slack-notify.sh's EXIT CONTRACT (ASK-534), transcribed once. Read it as a
# closed set: an rc that is not in this table is `unknown`, which reads as NOT
# delivered, so an older or newer notifier costs a duplicate ping and never a
# missed one.
NOTIFY_EXIT_VERDICTS = {
    0: "delivered",
    1: "send-failed",
    3: "not-configured",
    4: "refused-fixture",
}


def notify_send(message, notify=None, timeout=20):
    """Run the notifier and report what is KNOWN about delivery. Never raises.

    The one Python reader of slack-notify.sh's outcome. Both callers that need a
    delivery verdict go through it -- `notify_cap` below and `send_ping` in
    launchd-health-check.py -- for the same reason `notify_channel_configured`
    is borrowed rather than re-derived: a safety property re-implemented at each
    call site is not a chokepoint, and the copies drift exactly where they
    disagree.

    Scar (PR #134 review round 5, reproduced 2026-08-09 before the fix): both
    callers computed `delivered = rc == 0 and channel_configured`. slack-notify.sh
    exits 0 unconditionally, including after a curl that never reached Slack, so
    with a webhook pointing at a refused port BOTH recorded a delivered page that
    never left the machine. The watchdog then committed the run and stayed silent
    for the next 13 scheduled runs. A configured channel says a page COULD leave;
    it says nothing about whether this one did.

    So the verdict is read from the notifier itself, which is the only place the
    POST outcome exists. This branch first carried its own side channel for that
    (KIPI_NOTIFY_VERDICT_FILE, because slack-notify.sh exited 0 on every path and
    could not be changed without touching ~15 callers). Merging origin/main
    2026-08-09 made that unnecessary: ASK-534 landed the same fix at the same
    chokepoint and gave the script a real EXIT CONTRACT after auditing every
    caller. Two mechanisms for one fact is the drift `fleet-homogeneity` exists
    to stop, and the exit code is the one the rest of the fleet already reads
    (kipi-dispatch.sh:197 branches on it), so the side channel was deleted and
    the rc table below is the single reader. Same verdict vocabulary either way.

    Returns: {attempted, exit, delivered, channel_configured, verdict, note}.

    HONEST BOUNDARY, and the trade this merge makes explicit:

    `delivered` means Slack accepted the POST, never that a human read it. It
    answers False for a rc outside the table and for a notifier that dies before
    it reports -- both cost a duplicate ping, never a missed one.

    The direction that got WEAKER is worth naming rather than burying. The
    verdict file could not be forged by an old notifier: absent meant unknown
    meant not-delivered. An exit code can be. A pre-ASK-534 slack-notify.sh
    exits 0 on every path, including after a curl that never left the machine,
    and this table reads that 0 as `delivered`. In THIS repo the notifier is
    migrated, so the table is right; an instance running a stale copy through a
    lagging `kipi update` would get a false delivered. That is a version-skew
    hole in the fleet, not in this function, and it is captured as spillover
    rather than papered over with a guess here.

    A custom KIPI_FABLE_NOTIFY_CMD owns its own delivery semantics, so it is
    judged by its exit code as before; only the default notifier is held to the
    contract table.
    """
    notify = notify or os.environ.get("KIPI_FABLE_NOTIFY_CMD") or DEFAULT_NOTIFY
    # The verdict protocol is a property of the SCRIPT being run, not of who asked
    # for it, so this is keyed on the resolved path. A caller that points
    # KIPI_FABLE_NOTIFY_CMD at the real notifier gets the real verdict; anything
    # else is a notifier this fleet did not write and cannot make claims about.
    own_verdict = os.path.realpath(notify) == os.path.realpath(DEFAULT_NOTIFY)
    configured = notify_channel_configured()
    record = {"attempted": False, "exit": None, "delivered": False,
              "channel_configured": configured, "verdict": None, "note": None}

    if not os.path.exists(notify):
        record["note"] = "notifier not found at %s" % notify
        return record

    try:
        proc = subprocess.run(["bash", notify, message], timeout=timeout,
                              capture_output=True, text=True)
    except (subprocess.SubprocessError, OSError) as exc:
        record["note"] = "notifier failed to run: %s" % exc
        return record

    record["attempted"] = True
    record["exit"] = proc.returncode

    if not own_verdict:
        # The caller supplied the notifier and owns its semantics.
        record["delivered"] = bool(proc.returncode == 0 and configured)
    else:
        record["verdict"] = NOTIFY_EXIT_VERDICTS.get(
            proc.returncode, "unknown rc=%s" % proc.returncode)
        record["delivered"] = record["verdict"] == "delivered"

    if not record["delivered"]:
        record["note"] = ("exit %s, verdict %s, channel_configured=%s"
                          % (proc.returncode, record["verdict"] or "none",
                             configured))
    return record


def notify_cap(trigger, count):
    """Page once when cross-model triage did not unstick the run.

    NO LIVE CALLER SINCE ASK-504. `escalate()` used to call this from the cap
    branch and no longer does: that branch returns before call_fable, so the
    page it sent could never carry a diagnosis (measured over the whole ledger,
    2026-08-08: 6 capped rows, `diagnosis` None on all 6). Kept, not deleted,
    because it is the only place the notifier's delivery vocabulary is mapped
    into the ledger's `notify_*` namespace.

    MERGE NOTE, 2026-08-29 (this branch's starvation work vs main's ASK-504).
    This branch grew a `transcript_state` argument here so a cap reached by
    STARVED escalations would not page a claim that the machine tier had been
    spent. Main removed the cap page outright, for a stronger and later-measured
    reason, and a page that never goes out cannot make that claim. So the
    argument is not carried forward -- it would guard a branch nothing can
    reach, which reads as protection and is not. The property it existed for is
    kept where it is still live and still consumed: the capped ROW records
    `cap_basis` (fed/starved) plus `transcript_status`, so a reader of
    `--report` can still tell "two real triages ran and did not unstick this"
    from "two packets went out empty".

    Returns a record of what is KNOWN, never a bare claim of success.

    Scar (PR #75 round 1, Codex major): this returned True whenever the notifier
    process merely STARTED, and the caller wrote that straight into the ledger
    as `notified` AND used it to suppress every later page. With no webhook
    configured slack-notify.sh sends nothing and exits 0, so the row asserted a
    page that never happened and then guaranteed no further attempt would be
    made -- the founder was never reached at all, and the record said otherwise.
    Same class as rca-specification-reported-as-state-2026-08-02: a receipt for
    an action that did not occur.

    The one-arg legacy form on purpose: main's slack-notify.sh takes the message
    as $1, and the ASK-294 decision gate (unmerged at time of writing) keeps
    that caller working through its fail-open-loudly branch. Passing --kind to
    the version on main would make the flag the message body.
    """
    message = ("agent stuck after %d Fable escalations (last trigger: %s). "
               "Cross-model triage did not unstick it; a human call is next."
               % (count, trigger))
    # The verdict is READ from the notifier, not inferred from its exit code.
    # `notify_send` carries the scar; this function only renames its keys into
    # the ledger's `notify_*` namespace, which is already written to disk.
    sent = notify_send(message)
    return {"notify_attempted": sent["attempted"],
            "notify_exit": sent["exit"],
            "notify_delivered": sent["delivered"],
            "notify_channel_configured": sent["channel_configured"],
            "notify_verdict": sent["verdict"],
            "notify_note": sent["note"]}


# --------------------------------------------------------------------------
# --kind rca: the cap-site packet (ASK-3824)
# --------------------------------------------------------------------------
#
# WHY A SECOND PACKET BUILDER AND NOT THE TRANSCRIPT TAIL. Tier A escalates from
# INSIDE a live session, so the last 25 records are the loop. A cap is the
# opposite: it is persisted state read on a later tick, and the session that
# produced it is gone. Sending a transcript tail there sends whatever the worker
# printed last, which is the cap message itself -- the measured failure shape
# this file already carries (2026-08-03: 23 of 27 packets had no transcript, and
# the "diagnosis" was Fable paraphrasing the trigger line back at us).
#
# So an RCA packet is built from ARTIFACTS the cap leaves behind: the diff, the
# review threads, the attempts-ledger rows, the CI log tail, and the spec. Every
# collector is bounded, every failure is NAMED in the packet rather than leaving
# a silent hole, and the row records which sources were readable. A thin packet
# yields a thin RCA; the point is that the reader can tell which they got.

RCA_ASK = """You are writing a root-cause analysis of a stuck engineering task
that has exhausted its retries. You are NOT implementing anything, and nothing
you write will be applied.

Return exactly five labelled sections, no preamble:
SURFACE: the immediate failure, as one falsifiable claim.
STRUCTURAL: the property of the system that let it happen, not the symptom.
STOP: the approach that is looping, named concretely. A second runner reads this
first, so name the thing it must not repeat.
NEXT: one concrete action a different model could take, with the command or file
path that proves it.
REFUTE: the command that would show this diagnosis is wrong.

Be blunt and specific. The packet names any source it could not read -- if what
is missing is what you need, say so in SURFACE and make NEXT the command that
collects it. Do not infer around a hole and present the inference as a finding.
Check the finding and the CI result with your tools, and name what you ran."""

# THE DECISION, ASKED OF THE SAME RCA AGENT (ASK-3824, rung 4). Founder
# 2026-11-08: "What's the point of timed retries? What's gonna change in seven,
# fourteen or 28 days?" So after three rungs the ladder stops retrying and asks
# for exactly one decision, which cap-ladder.py validates and applies.
DECIDE_ASK = {
    "any": """
DECISION: exactly one line, one of:
  DECISION: CLOSE
  DECISION: BLOCKED-ON ASK-<n>
  DECISION: BLOCKED-ON https://github.com/<owner>/<repo>/pull/<n>
  DECISION: BLOCKED-ON FOUNDER-DECISION: <spend|access|outside>: <one line>
CLOSE needs a non-empty EVIDENCE: line naming a command and what it printed.
BLOCKED-ON must name an OPEN ticket with an owner:* label or an OPEN fleet PR; FOUNDER-DECISION is
only for spend, access or reach outside the fleet. Anything else is refused.""",
}

RCA_SOURCE_CHARS = 2500      # per collector, before the whole-packet cap
RCA_PACKET_CHAR_CAP = 40000  # a cap packet is a diff, not a chat tail
RCA_COLLECT_TIMEOUT = 25
RCA_WORKER_STDERR_CHARS = 4000
RCA_ATTEMPTS_CAP = 3  # cap-ladder.py MAX_ATTEMPTS: below it there is no attempts cap
# One `start` covers every bounded run in the worker iteration: the primary
# run, an in-process rework after a refused commit, and the second-runner path.
# KIPI_WORKER_TIMEOUT can also exceed the 1800s default. Expiring on one agent
# timeout forgets a live worker and attributes its output to another issue, so
# only a start older than a day is treated as a crashed run.
RCA_WORKER_RUN_STALE_SECS = 24 * 60 * 60


def _worker_log_path():
    return (os.environ.get("CAP_WORKER_LOG")
            or os.environ.get("CAP_LADDER_WORKER_LOG")
            or os.environ.get("KIPI_WORKER_LOG")
            or os.path.join(os.path.expanduser("~"), ".config", "kipi",
                            "linear-worker.log"))


def _is_worker_log_line(line):
    return (len(line) >= 21 and line[4:5] == "-" and line[10:11] == "T"
            and line[19:20] == "Z" and line[20:21] == " ")


def _worker_run_event(line):
    """(action, issue) for a worker start/run-duration line, else None."""
    if not _is_worker_log_line(line):
        return None
    body = line[21:]
    for action, prefix in (("start", "start "), ("end", "run-duration ")):
        if body.startswith(prefix):
            fields = body[len(prefix):].split()
            if fields:
                return action, fields[0]
    return None


def _worker_output_event(line):
    """(action, issue) for a run-output frame line, else None.

    The worker brackets every runner transcript it tees into the shared log
    with these markers. A raw line inside one frame has an owner; a raw line
    outside every frame does not, because another worker may have written it.
    """
    if not _is_worker_log_line(line):
        return None
    body = line[21:]
    for action, prefix in (("frame_start", "run-output-start "),
                           ("frame_end", "run-output-end ")):
        if body.startswith(prefix):
            fields = body[len(prefix):].split()
            if fields:
                return action, fields[0]
    return None


def _worker_log_time(line):
    """The UTC timestamp on a worker log line, or None when it is not one."""
    if not _is_worker_log_line(line):
        return None
    try:
        return datetime.datetime.strptime(line[:20], "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return None


def _worker_output_text(state):
    lines = state["lines"]
    while lines and not lines[-1].strip():
        lines.pop()
    while lines and not lines[0].strip():
        lines.popleft()
    return "\n".join(lines).strip()


def _worker_failure_stderr(issue, row):
    """(text, note) for the rc=1 worker run's stderr, or None when not that cap.

    A cleared `count` is the ledger's "no attempts cap": cap-ladder clears it
    after a rung, but leaves the old `why` and `last` behind. Without that gate
    a later review cap inherits an old worker failure. The run marker, not the
    ledger timestamp, identifies the output: the worker writes the marker
    before bump_attempt stamps the row, so a one-second boundary makes an exact
    timestamp match drop the real stderr.

    The worker tees runner output into a log shared by concurrent workers, so
    every transcript is bracketed by run-output-start/end markers carrying its
    issue. Raw lines are attributed only while exactly one frame is open, to
    that frame's owner. A worker's second-runner transcript is written after
    its own run-duration marker, so the frame, not the active run window, is
    what proves ownership. Raw lines outside every frame are never guessed at:
    an unframed region, or overlapping frames, is named as withheld instead.
    An empty latest rc=1 run clears an earlier run's output instead of
    inheriting it.

    A frame is proof of ownership only while it is open. A crashed second
    runner can leave one open forever, so frames expire on the same 24h clock
    as active runs, and are forgotten when their owner starts again. A raw
    line that arrives while two frames are open belongs to neither: it is
    dropped and marked withheld. Captured text before or after that overlap
    is still evidence, so the packet keeps it and carries the warning instead
    of presenting the partial transcript as complete.
    """
    row = row or {}
    if "rc=1" not in str(row.get("why") or ""):
        return None
    count = row.get("count")
    if not isinstance(count, int) or count < RCA_ATTEMPTS_CAP:
        return None
    inline = row.get("stderr")
    if isinstance(inline, str) and inline.strip():
        return inline.strip()[-RCA_WORKER_STDERR_CHARS:], None
    path = _worker_log_path()
    marker = "run-duration %s " % issue
    active = {}
    frames = {}
    last_run = {}
    target = None
    found = False
    found_state = None

    def fresh_state(started_at, framed=False):
        return {
            "lines": collections.deque(maxlen=200),
            "concurrent": False,
            "started_at": started_at,
            "framed": framed,
            "unframed": False,
            "withheld": False,
            "frame_overlap": False,
        }

    def expire(now):
        nonlocal target
        if now is None:
            return
        stale_active = [
            owner for owner, state in active.items()
            if state["started_at"] is not None
            and now - state["started_at"]
            > datetime.timedelta(seconds=RCA_WORKER_RUN_STALE_SECS)
        ]
        for owner in stale_active:
            state = active.pop(owner)
            if target is state:
                target = None
        stale_frames = [
            owner for owner, frame in frames.items()
            if frame["started_at"] is not None
            and now - frame["started_at"]
            > datetime.timedelta(seconds=RCA_WORKER_RUN_STALE_SECS)
        ]
        for owner in stale_frames:
            frame = frames.pop(owner)
            if last_run.get(owner) is frame["state"]:
                last_run.pop(owner, None)

    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for raw in fh:
                line = raw.rstrip("\n")
                line_time = _worker_log_time(line)
                expire(line_time)
                event = _worker_run_event(line)
                if event:
                    action, owner = event
                    if action == "start":
                        frames.pop(owner, None)
                        state = fresh_state(line_time)
                        active[owner] = state
                        last_run[owner] = state
                        if owner == issue:
                            target = state
                        elif target is not None:
                            target["concurrent"] = True
                        continue
                    state = active.pop(owner, None)
                    if state is None:
                        state = last_run.get(owner)
                    if state is None:
                        state = fresh_state(line_time)
                        last_run[owner] = state
                    if owner == issue:
                        if marker in line and "outcome=fail rc=1" in line:
                            found = True
                            found_state = state
                        target = None
                    continue
                output = _worker_output_event(line)
                if output:
                    action, owner = output
                    if action == "frame_end":
                        frames.pop(owner, None)
                        continue
                    state = active.get(owner)
                    if state is None:
                        state = last_run.get(owner)
                        if state is not None and line_time is not None:
                            started_at = state.get("started_at")
                            if started_at is not None and line_time - started_at > datetime.timedelta(
                                    seconds=RCA_WORKER_RUN_STALE_SECS):
                                state = None
                    if state is None:
                        state = fresh_state(line_time, framed=True)
                        last_run[owner] = state
                    state["framed"] = True
                    frames[owner] = {"state": state, "started_at": line_time}
                    continue
                if _is_worker_log_line(line):
                    continue
                if frames:
                    if len(frames) > 1:
                        for frame in frames.values():
                            frame["state"]["withheld"] = True
                            frame["state"]["frame_overlap"] = True
                    else:
                        frame_owner, frame = next(iter(frames.items()))
                        if any(owner != frame_owner for owner in active):
                            frame["state"]["withheld"] = True
                        else:
                            frame["state"]["lines"].append(line)
                            frame["state"]["framed"] = True
                    continue
                if target is not None:
                    target["unframed"] = True
    except OSError as exc:
        return "", "could not read %s: %s" % (path, exc)
    if found:
        text = _worker_output_text(found_state) if found_state is not None else ""
        note = None
        if found_state is not None and found_state.get("withheld"):
            if found_state.get("frame_overlap"):
                note = ("rc=1 run output for %s was withheld: concurrent "
                        "run-output frames shared %s; captured text may be "
                        "incomplete" % (issue, path))
            else:
                note = ("some rc=1 run output for %s was withheld: concurrent "
                        "worker output in %s could not be attributed"
                        % (issue, path))
        if text:
            return text[-RCA_WORKER_STDERR_CHARS:], note
        if note:
            return "", note
        if found_state is not None and found_state.get("unframed"):
            return "", ("rc=1 run output for %s was withheld: raw lines in "
                        "%s carry no run-output frame" % (issue, path))
        if found_state is None or not found_state.get("framed"):
            return "", ("rc=1 run output for %s was withheld: no "
                        "run-output frame for the run exists in %s"
                        % (issue, path))
        return "", "the latest rc=1 run for %s captured no output in %s" % (
            issue, path)
    return "", "no rc=1 run output for %s in %s" % (issue, path)


def _run_capture(argv, timeout=RCA_COLLECT_TIMEOUT, cwd=None,
                 exit_status_lines=None):
    """(text, note). Never raises. `note` names the failure, or is None.

    `exit_status_lines` names expected nonzero exits whose stdout is evidence;
    its label is prepended to that output. Empty output remains unreadable.
    """
    try:
        proc = subprocess.run(argv, capture_output=True, text=True,
                              timeout=timeout, cwd=cwd, stdin=subprocess.DEVNULL)
    except (subprocess.SubprocessError, OSError) as exc:
        return "", "%s failed: %s" % (argv[0], exc)
    text = (proc.stdout or "").strip()
    if proc.returncode != 0:
        status_line = (exit_status_lines or {}).get(proc.returncode)
        if status_line and text:
            return "%s\n%s" % (status_line, text), None
        return "", "%s exit %s: %s" % (argv[0], proc.returncode,
                                       (proc.stderr or "").strip()[:160])
    return text, None if text else "%s produced nothing" % argv[0]


def collect_rca_sources(issue, pr, branch, repo_args=""):
    """[(label, text, note)] for every declared RCA source, in packet order.

    A SOURCE THAT COULD NOT BE READ STILL GETS A ROW, with its note. The scar in
    this file is a packet whose emptiness was only findable because the bytes
    happened to be identical; a declared source that silently contributes nothing
    is the same defect wearing a different shape.
    """
    gh_args = [a for a in (repo_args or "").split() if a]
    sources = []

    def add(label, text, note, limit=RCA_SOURCE_CHARS):
        text = text or ""
        sources.append((label, text if limit is None else text[:limit], note))

    if branch and branch != "-":
        text, note = _run_capture(
            ["git", "diff", "--stat", "origin/main...%s" % branch])
        add("DIFF STAT (origin/main...%s)" % branch, text, note)
        text, note = _run_capture(
            ["git", "log", "--oneline", "-20", "origin/main..%s" % branch])
        add("COMMITS ON %s" % branch, text, note)
    else:
        add("DIFF", "", "no branch supplied, so no diff could be collected")

    if pr and pr != "-":
        text, note = _run_capture(
            ["gh", "pr", "view", str(pr)] + gh_args
            + ["--json", "reviews,comments,title,mergeStateStatus"])
        add("REVIEW THREADS ON PR #%s" % pr, text, note, limit=None)
        text, note = _run_capture(
            ["gh", "pr", "checks", str(pr)] + gh_args,
            exit_status_lines={
                1: "CI STATUS: a check failed (gh pr checks exit 1)",
                8: "CI STATUS: checks pending (gh pr checks exit 8)",
            })
        add("CI CHECKS ON PR #%s" % pr, text, note)
    else:
        add("REVIEW THREADS", "", "no PR supplied, so no review thread was read")

    ledger = (os.environ.get("CAP_ATTEMPTS")
              or os.environ.get("CAP_LADDER_ATTEMPTS")
              or os.path.join(os.path.expanduser("~"), ".config", "kipi",
                              "linear-worker-attempts.json"))
    row = None
    try:
        with open(ledger, encoding="utf-8") as fh:
            rows = json.load(fh)
        row = rows.get(issue) if isinstance(rows, dict) else None
        add("ATTEMPTS LEDGER ROW (%s)" % issue,
            json.dumps(row, indent=2, default=str) if row else "",
            None if row else "no row for %s in %s" % (issue, ledger))
    except (OSError, ValueError) as exc:
        add("ATTEMPTS LEDGER ROW (%s)" % issue, "",
            "could not read %s: %s" % (ledger, exc))

    worker_stderr = _worker_failure_stderr(issue, row)
    if worker_stderr is not None:
        text, note = worker_stderr
        # The collector already kept the tail. The generic 2500-character head
        # slice would cut off the final error lines.
        add("WORKER RUN STDERR (rc=1)", text, note, limit=None)

    spec, note = _spec_for(issue)
    add("THE SPEC (%s Definition of Ready)" % issue, spec, note)
    return sources


def _spec_for(issue):
    """(description, note) for a Linear issue, through the fleet's one reader.

    linear-sync.py is the single place that knows how this fleet talks to Linear,
    the same module alert-to-linear.py loads. Re-deriving the key lookup here is
    exactly what drifted in notify_channel_configured (sp-7773af84).
    """
    # A LOCAL import, on purpose. A module-level `import importlib.util` here
    # changes notify_channel_configured(), which uses importlib without
    # importing it and so has always answered False on main. That is its own
    # defect, reported separately (ASK-3824 PR), not fixed as a side effect.
    import importlib.util
    try:
        spec = importlib.util.spec_from_file_location(
            "kipi_linear_sync_spec",
            os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "linear-sync.py"))
        if spec is None or spec.loader is None:
            return "", "linear-sync.py could not be loaded"
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        data = module.graphql(
            "query($id:String!){issue(id:$id){identifier title description}}",
            {"id": issue})
        body = (data["issue"].get("description") or "").strip()
        return body, None if body else "%s has an empty description" % issue
    except Exception as exc:  # noqa: BLE001
        return "", "could not read %s from Linear: %s" % (issue, exc)


def build_rca_packet(issue, site, pr, branch, reason, sources, decide=""):
    """Header + every source, labelled, + the five-section RCA ask.

    THE ASK IS RESERVED BEFORE THE SOURCES ARE FITTED, same as build_packet and
    for the same scar: a cap packet is dominated by a diff, so a naive
    header+body+ask slice cuts the question off and hands Fable a diff with
    nothing asked of it (PR #75 round 1).
    """
    header = [
        "CAP SITE: %s" % str(site)[:120],
        "ISSUE: %s" % str(issue)[:40],
        "PR: %s    BRANCH: %s" % (str(pr)[:20], str(branch)[:120]),
        "WHAT CAPPED: %s" % ((reason or "(none)")[:REASON_CHARS]),
        "",
        "Every source below is declared. One that could not be read says so on "
        "its own line; treat that as missing evidence, not as absence of a "
        "problem.",
        "",
    ]
    budget = RCA_PACKET_CHAR_CAP - len("\n".join(header)) - len(RCA_ASK) - len(DECIDE_ASK.get(decide, "")) - 32
    body = []
    for label, text, note in sources:
        if text:
            block = "=== %s ===\n%s" % (label, text)
            if note:
                # Partial evidence must not read as complete. The worker
                # stderr source keeps the lines it could attribute and says
                # which lines were dropped instead of hiding the warning
                # behind non-empty text.
                block += "\n(NOTE: %s)" % note
        else:
            block = "=== %s ===\n(UNREADABLE: %s)" % (
                label, note or "no reason recorded")
        if label.startswith("REVIEW THREADS ON PR #"):
            body.append(block)
            # The review is kept whole. A large-but-under-cap review used to
            # consume the rest of the budget and drop the sources after it,
            # including worker stderr and the Definition of Ready. Keeping
            # those is worth more than the cap; the packet says so by size.
            budget = float("inf")
            continue
        if len(block) + 2 > budget:
            body.append("=== %s ===\n(DROPPED: packet budget exhausted)" % label)
            continue
        budget -= len(block) + 2
        body.append(block)
    return "\n".join(header + body + ["", RCA_ASK + DECIDE_ASK.get(decide, "")])


def rca_model() -> str:
    """The model for the cap RCA, from model_route.py pick --job rca, once.

    Any failure falls back to Opus: this job's ruling is Opus with tools.
    """
    try:
        proc = subprocess.run(
            [sys.executable, os.path.join(HERE, "model_route.py"), "pick", "--job", "rca"],
            capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        lines = [l.strip() for l in (proc.stdout or "").splitlines() if l.strip()]
        if proc.returncode == 0 and lines:
            return lines[0]
    except (OSError, subprocess.SubprocessError):
        pass
    return RCA_MODEL_FALLBACK


def rca_escalate(issue, site, pr, branch, reason, repo_args="", decide=""):
    """Diagnose one cap. Returns the contract dict the cap resolver reads.

    THE RCA IS WRITTEN TO DISK AND POSTED, in that order. The file is the durable
    artifact the second runner's brief points at and the lessons corpus promotes
    from; the comment is what makes the diagnosis visible on the ticket. A post
    that fails must not cost the file, so the file goes first and the row records
    both outcomes separately -- the same split as `escalated` vs `handed_off`
    above, for the same reason (ASK-886).
    """
    result = {"rca_path": None, "escalated": False, "posted": False,
              "failure": None, "sources_read": 0, "sources_declared": 0}
    sources = collect_rca_sources(issue, pr, branch, repo_args)
    result["sources_declared"] = len(sources)
    result["sources_read"] = sum(1 for _l, t, _n in sources if t)
    packet = build_rca_packet(issue, site, pr, branch, reason, sources, decide)

    model = rca_model()
    started = time.time()
    rca, failure = call_fable(
        packet, _int_env("KIPI_FABLE_RCA_TIMEOUT", 540), model=model,
        tools=RCA_TOOLS,
        extra_args=["--allowedTools", RCA_ALLOWED_TOOLS, "--add-dir", REPO_ROOT])
    duration = round(time.time() - started, 2)
    result["escalated"] = rca is not None
    result["failure"] = failure

    if rca:
        result["rca_path"] = _write_rca(issue, site, rca, reason, model)
        if result["rca_path"]:
            result["posted"] = _post_rca(issue, site, result["rca_path"], rca, model)
        else:
            result["failure"] = failure or "RCA computed but could not be written"

    log_row({
        "ts": _now(),
        "kind": "rca",
        "trigger": "cap:%s" % site,
        "model": model,
        "issue": issue,
        "pr": str(pr or ""),
        "branch": branch or "",
        "reason": (reason or "")[:300],
        "packet_sha256": hashlib.sha256(packet.encode()).hexdigest(),
        "packet_bytes": len(packet.encode()),
        "sources_declared": result["sources_declared"],
        "sources_read": result["sources_read"],
        # Which sources were EMPTY, by name. "5 of 7 read" does not tell the next
        # reader whether the diff or the spec was the hole, and those two produce
        # very different RCAs.
        "sources_unreadable": [l for l, t, _n in sources if not t],
        "fable_ok": rca is not None,
        "failure": result["failure"],
        "duration_s": duration,
        "diagnosis": (rca or "")[:1500],
        "rca_path": result["rca_path"],
        "rca_posted": result["posted"],
        "capped": False,
        "starved": False,
        "call_spent": True,
        "next_path_taken": "cap-ladder",
    })
    return result


def _write_rca(issue, site, rca, reason, model=None):
    """The RCA file, under lesson-candidates/. Returns its path, or None."""
    directory = (os.environ.get("CAP_RCA_DIR")
                 or os.path.join(QROOT, "output", "lesson-candidates"))
    path = os.path.join(directory, "rca-cap-%s-%s-%s.md"
                        % (issue.lower(), site, time.strftime("%Y-%m-%d")))
    body = ("# Cap RCA: %s at %s\n\n"
            "- date: %s\n- site: %s\n- what capped: %s\n"
            "- model: %s (diagnosis only; it never implements)\n\n"
            "%s\n" % (issue, site, _now(), site,
                      (reason or "").replace("\n", " ")[:400],
                      model or FABLE_MODEL, rca))
    try:
        os.makedirs(directory, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)
        return path
    except OSError:
        return None


def _post_rca(issue, site, path, rca, model=None):
    """Post the RCA as a comment on the issue. Returns whether it landed."""
    # The ladder, not a park (founder 2026-11-08: "if Fable does the root cause
    # and Opus still fails? After that it just hangs and goes nowhere"). The
    # reader of this comment is the next runner, so it says what happens next.
    note = ("**Cap RCA (%s), written by %s.** cap-ladder.py (ASK-3824) moves "
            "this cap on: RCA and continue, then a different runner, then a "
            "re-scope, then a finish on the same PR, then one recorded decision "
            "(close, or blocked on an owned blocker). It never parks the ticket "
            "and never retries on a timer. Read STOP before you start: it names "
            "the approach that looped.\n\n"
            "Full RCA on disk: `%s`\n\n%s"
            % (site, model or FABLE_MODEL, path, rca[:4000]))
    sync = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "linear-sync.py")
    try:
        proc = subprocess.run(
            ["python3", sync, "progress", issue, note, "--agent", "sana"],
            capture_output=True, text=True, timeout=60,
            stdin=subprocess.DEVNULL)
        return proc.returncode == 0
    except (subprocess.SubprocessError, OSError):
        return False


# --------------------------------------------------------------------------
# entry
# --------------------------------------------------------------------------

def write_pending(path, trigger, triage, actor=""):
    """Hand the triage back to the guard, atomically and addressed.

    tmp + rename in the SAME directory, so a hook reading concurrently sees
    either no file or the whole file. A plain open("w") would expose a window
    where the reader gets half a JSON object and silently discards the triage
    (json.load raises, the guard's except returns None) -- a loss that looks
    exactly like "the model had nothing to say".

    `actor` is the addressee. The executable that acts on it is
    `pending_payload_is_trustworthy()` in token-guard.py, tested by
    tests/test_fable_escalation.py; nothing here enforces anything. The field is
    written even when empty so it always exists, since an absent addressee and a
    wrong one are the same fact to that check (sp-39c0d7bd).

    The file is created 0600 inside a directory created 0700, and the guard
    picks that directory precisely because only this uid may write into it
    (ASK-877, `pending_dir()` in token-guard.py). Both layers are kept: the mode
    is what stops another local account reading a slice of this session's
    transcript back out of the file (sp-3caa724d), and the private directory is
    what stops one PARKING a file at this name that can never be displaced.

    Returns whether the triage actually landed at `path`. It used to return
    nothing and swallow every OSError, which is how the squat above stayed
    silent: os.replace() onto a foreign-owned file in sticky /tmp raises EACCES,
    and an unchecked exception made a permanently dead channel look exactly like
    a model that had nothing to say.
    """
    if not path:
        return False
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, mode=0o700, exist_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"trigger": trigger, "triage": triage, "ts": _now(),
                       "actor": actor or ""}, fh)
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def escalate(trigger, reason, transcript_path, count, capped_notified,
             pending_file="", actor=""):
    result = {"triage": None, "escalated": False, "capped": False,
              "notified": False, "delivered": False, "handed_off": False,
              "failure": None, "starved": False}

    cap = _int_env("KIPI_FABLE_CAP", DEFAULT_CAP)
    if count >= cap:
        result["capped"] = True
        result["failure"] = "cap reached (%d)" % cap
        # WHAT THIS CAP WAS REACHED ON IS DECIDED HERE, off the transcript the
        # cap fired on, not off an invariant maintained in another file.
        # token-guard is what keeps starved escalations from counting toward the
        # cap, but the row that OUTLIVES the episode must not depend on a caller
        # having upheld that for its truth.
        #
        # This started life as the input to the page below. Merging origin/main
        # 2026-08-29 removed that page entirely (ASK-504, reasoned in the block
        # under this row), and `cap_basis` is what survives the removal: a
        # reader of `--report` can still separate "two real triages ran and did
        # not unstick this" from "two packets went out empty", which is the
        # whole distinction this branch exists to make. Measured 2026-08-03:
        # 23 of 27 calls were starved, and starved calls were what drove the cap.
        cap_state, _ = transcript_status(transcript_path)
        row = {"ts": _now(), "trigger": trigger, "capped": True,
               "fable_ok": False, "failure": result["failure"],
               "transcript_status": cap_state,
               "transcript_path": transcript_path or "",
               "cap_basis": "fed" if cap_state == TRANSCRIPT_OK else "starved",
               "call_timeout_s": 0, "next_path_taken": None}
        # THE CAP NO LONGER PAGES THE FOUNDER (ASK-504).
        #
        # This branch returns BEFORE call_fable, so the page it used to send
        # could never carry a diagnosis. Measured over the whole ledger
        # (63 rows, 2026-08-08): 6 capped rows, `diagnosis` None on all 6.
        # Structurally always empty, not occasionally. The founder received
        # "cross-model triage did not unstick this" with nothing about what was
        # stuck, and called it useless.
        #
        # Worse, it was not even firing on stuckness. 4 of those 6 were
        # `volume-ceiling` -- a token-BUDGET heuristic that trips on a long
        # read-heavy session making steady progress. And two pairs share one
        # timestamp with different triggers (08-04T03:35:31Z, 08-08T22:07:13Z):
        # parallel PreToolUse hooks race token-guard's unlocked cache, so
        # `capped_notified` was stale in both copies and BOTH paged.
        #
        # `founder-notifications.md` says do not ping for routine progress. So
        # the mechanism is deleted rather than tuned -- guarding a page that can
        # never have content just moves the noise. The refusal still reaches the
        # founder through the agent's own reply, which the old cap message
        # already conceded is the reliable route to a human.
        #
        # The ROW SURVIVES on purpose. A silent cap would be the worse defect;
        # the episode stays auditable via `fable-escalate.py --report`.
        row.update({"notify_attempted": False, "notify_exit": None,
                    "notify_delivered": False,
                    "notify_channel_configured": notify_channel_configured(),
                    "notify_note": "cap reached; founder not paged by design "
                                   "(ASK-504) -- this path never calls Fable, "
                                   "so a page here carries no diagnosis"})
        log_row(row)
        return result

    # STARVED ESCALATIONS DO NOT SPEND A CALL AND DO NOT SPEND A CAP SLOT.
    # Measured 2026-08-03: of 27 attempted calls, 23 went out on a packet with
    # zero transcript records. 8 of those 23 then burned the full 45s timeout,
    # while 0 of the 4 packets that DID carry a tail timed out -- so the empty
    # packets were not cheap, they were the expensive ones. Worse, two of them
    # were enough to hit FABLE_CAP and page the founder with a message asserting
    # the machine tier had been spent. It had not been spent, it had been
    # starved, and those are different conditions with different next actions.
    # A triage that cannot read its input has nothing to add to the refusal, so
    # the correct move is to refuse the call and record why.
    status, records = transcript_status(transcript_path)
    if status != TRANSCRIPT_OK:
        result["failure"] = "starved: %s" % status
        result["starved"] = True
        log_row({
            "ts": _now(),
            "trigger": trigger,
            "reason": (reason or "")[:300],
            "fable_ok": False,
            "starved": True,
            "call_spent": False,
            "failure": result["failure"],
            "transcript_status": status,
            "transcript_records": 0,
            "transcript_path": transcript_path or "",
            "duration_s": 0,
            "diagnosis": "",
            "next_path_taken": None,
            "capped": False,
        })
        return result

    packet = build_packet(trigger, reason, transcript_path)
    started = time.time()
    triage, failure = call_fable(packet, _int_env("KIPI_FABLE_TIMEOUT",
                                                  DEFAULT_TIMEOUT))
    duration = round(time.time() - started, 2)

    result["triage"] = triage
    result["escalated"] = triage is not None

    # THE HAND-OFF RUNS BEFORE THE ROW, AND THE ROW CARRIES ITS OUTCOME
    # (ASK-886, PR #203 round 2 Codex major).
    #
    # cc1cbc06 taught write_pending to RETURN whether the triage landed, and
    # then this caller threw that answer away. Reproduced on this branch with
    # every `claude-fable-<uid>` candidate obstructed: pending_path() is "",
    # write_pending() returns False, and escalate() still reported
    # `escalated: true` with `failure: null`. The triage vanished and the only
    # record of the episode said the escalation worked -- the same confident
    # success over a dead channel that cc1cbc06 closed, one level up the stack.
    #
    # `escalated` stays TRUE here on purpose. Fable was called and it answered;
    # that call cost money and this ledger is the only place the spend is
    # recorded. Flipping the flag would erase the call to describe a delivery
    # failure, so delivery gets its own field -- the same split already made
    # between `notified` (a page was attempted) and `delivered` (it could
    # actually have left the machine).
    #
    # The row is written AFTER the hand-off so it can state the outcome. A row
    # written first would have to assert a hand-off that had not happened yet,
    # and a receipt for an action that did not occur is the
    # rca-specification-reported-as-state class.
    handoff_note = None
    if triage:
        result["handed_off"] = write_pending(pending_file, trigger, triage,
                                             actor)
        if not result["handed_off"]:
            handoff_note = ("write refused at %s" % pending_file
                            if pending_file else
                            "no hand-off path: every private directory "
                            "candidate was obstructed")
            failure = failure or (
                "triage computed but not handed off (%s)" % handoff_note)
    result["failure"] = failure

    log_row({
        "ts": _now(),
        "trigger": trigger,
        "reason": (reason or "")[:300],
        "packet_sha256": hashlib.sha256(packet.encode()).hexdigest(),
        "packet_bytes": len(packet.encode()),
        "fable_ok": triage is not None,
        "starved": False,
        "call_spent": True,
        "transcript_status": status,
        "transcript_records": records,
        "transcript_path": transcript_path or "",
        "failure": failure,
        "duration_s": duration,
        "diagnosis": (triage or "")[:1500],
        # Filled by nothing today. A field with no writer is a lie, so it is
        # recorded as unknown rather than as a claim about what Opus did next.
        "next_path_taken": None,
        "handoff_attempted": bool(triage),
        "handed_off": result["handed_off"],
        "handoff_note": handoff_note,
        "capped": False,
    })
    return result


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _int_env(name, default):
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


def report():
    """Print every escalation on record, newest file last.

    The ledger's reader. A JSONL file with a producer and no consumer is an
    artifact nobody checks, and this one carries the only evidence that the
    escalation fired at all, what it cost, and whether the model answered.
    """
    directory = os.environ.get("KIPI_FABLE_LEDGER_DIR") or DEFAULT_LEDGER_DIR
    if not os.path.isdir(directory):
        print("no escalations recorded (%s)" % directory)
        return
    total = 0
    starved = 0
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".jsonl"):
            continue
        for line in open(os.path.join(directory, name), encoding="utf-8"):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            total += 1
            if row.get("starved"):
                starved += 1
            status = "ok" if row.get("fable_ok") else (
                row.get("failure") or "failed")
            print("%s  %-16s %-6.6ss  %s" % (
                row.get("ts", "?"), row.get("trigger", "?"),
                str(row.get("duration_s", "")), status))
            first = (row.get("diagnosis") or "").splitlines()
            if first:
                print("    %s" % first[0][:110])
            # A row whose triage never reached the agent reads as an ordinary
            # success on the status column (`fable_ok` is about the MODEL, not
            # about delivery), so the hand-off failure gets its own line. A
            # field written to the ledger that nothing ever prints is a
            # producer with no consumer (ASK-886).
            if row.get("handoff_attempted") and not row.get("handed_off"):
                print("    hand-off: NOT DELIVERED (%s)"
                      % (row.get("handoff_note") or "reason not recorded"))
            # The cap row is the one a human needs to trust, so it never prints
            # a bare "notified". It prints whether the page could have LEFT the
            # machine, and why not when it could not.
            if row.get("capped"):
                print("    page: attempted=%s exit=%s channel=%s delivered=%s%s"
                      % (row.get("notify_attempted"), row.get("notify_exit"),
                         row.get("notify_channel_configured"),
                         row.get("notify_delivered"),
                         " (%s)" % row["notify_note"]
                         if row.get("notify_note") else ""))
            # A starved row is the one a reader would otherwise mistake for a
            # thin triage. It names the plumbing failure instead.
            if row.get("starved"):
                print("    STARVED: no call spent, no cap slot used (%s)"
                      % row.get("transcript_status"))
    print("%d escalation(s) in %s (%d starved: never had a transcript to read)"
          % (total, directory, starved))


def main():
    if "--report" in sys.argv[1:]:
        report()
        sys.exit(0)

    parser = argparse.ArgumentParser(description=__doc__)
    # --trigger is required for a triage and MEANINGLESS for a cap RCA, whose
    # trigger is the site. So it is optional here and the requirement is enforced
    # per kind below, rather than making every cap site pass a field it has to
    # invent (ASK-3824).
    parser.add_argument("--kind", default="triage", choices=("triage", "rca"),
                        help="triage = the in-session Tier A/B/C lens; "
                             "rca = a cap site's full-packet root-cause analysis")
    parser.add_argument("--trigger", default="")
    parser.add_argument("--issue", default="", help="--kind rca: the ticket")
    parser.add_argument("--site", default="", help="--kind rca: the cap site tag")
    parser.add_argument("--pr", default="", help="--kind rca: the PR number")
    parser.add_argument("--branch", default="", help="--kind rca: the branch")
    parser.add_argument("--decide", default="", choices=("", "any"),
                        help="--kind rca: also ask for one decision (cap-ladder.py decide)")
    parser.add_argument("--repo-args", default="",
                        help="--kind rca: gh repo args, e.g. '--repo owner/name'")
    parser.add_argument("--reason", default="")
    parser.add_argument("--transcript", default="")
    parser.add_argument("--count", type=int, default=0,
                        help="escalations already spent by this actor")
    parser.add_argument("--capped-notified", action="store_true")
    parser.add_argument("--pending-file", default="",
                        help="where to drop the triage for the guard to collect")
    parser.add_argument("--actor", default="",
                        help="the actor this triage is FOR; the guard refuses "
                             "to deliver it to any other actor")
    parser.add_argument("--json", action="store_true",
                        help="machine output (the token-guard contract)")
    args = parser.parse_args()

    disabled = os.environ.get("KIPI_FABLE_ESCALATION") == "0"

    if args.kind == "rca":
        if not args.issue or not args.site:
            parser.error("--kind rca needs --issue and --site")
        if disabled:
            # Every key the rca contract names, on every path, for the same
            # reason the triage contract does it: a consumer that has to ask
            # whether a field exists will one day read its absence as False.
            out = {"rca_path": None, "escalated": False, "posted": False,
                   "failure": "disabled", "sources_read": 0,
                   "sources_declared": 0}
        else:
            out = rca_escalate(args.issue, args.site, args.pr, args.branch,
                               args.reason, args.repo_args, args.decide)
        if args.json:
            print(json.dumps(out))
        else:
            print(out["rca_path"] or ("no rca: %s" % out["failure"]))
        sys.exit(0)

    if not args.trigger:
        parser.error("--trigger is required for --kind triage")

    if disabled:
        # Every key the contract above names, on every path. A consumer that
        # has to ask whether a field exists before reading it is a consumer
        # that will one day read the absence as False and be wrong.
        out = {"triage": None, "escalated": False, "capped": False,
               "notified": False, "delivered": False, "handed_off": False,
               "starved": False, "failure": "disabled"}
    else:
        out = escalate(args.trigger, args.reason, args.transcript,
                       args.count, args.capped_notified, args.pending_file,
                       args.actor)

    if args.json:
        print(json.dumps(out))
    else:
        print(out["triage"] or ("no triage: %s" % out["failure"]))
    sys.exit(0)


if __name__ == "__main__":
    main()
