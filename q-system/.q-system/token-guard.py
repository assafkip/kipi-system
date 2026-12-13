#!/usr/bin/env python3
"""
Token Bleed Guardrail System
Two-layer defense against runaway token consumption in Claude Code sessions.
Layer 1: Hook-based circuit breaker (this script).
Layer 2: CLAUDE.md + .claude/rules/token-discipline.md (behavioral).

Called by three hooks:
  - PreToolUse: counts tool calls and enforces limits
  - PostToolUse (Edit|Write|MultiEdit|Bash): progress resets (successful edit
    clears that file's spiral counter; successful commit clears the volume
    counters)
  - UserPromptSubmit: resets per-message counters + sweeps stale caches

Per-actor budget scoping (sp0-guard-actor-scope):
  Counters are keyed per ACTOR, not per session. Subagent (Task/workflow)
  tool calls fire hooks with the parent's session_id and transcript_path but
  carry their own `agent_id` field — observed live in
  q-system/output/guard-payload-dump.json (2026-06-11): main-session events
  have no agent_id; each spawned agent's events carry a distinct agent_id.
  Cache key: /tmp/claude-guard-{session_id}.json for the main actor,
  /tmp/claude-guard-{session_id}-agent-{agent_id}.json per subagent. A
  spinning single actor still hits its own ceiling; a fan-out no longer
  burns the orchestrator's budget (and a blocked subagent no longer
  deadlocks the parent).

Commit-progress valve (both wirings):
  A successful `git commit` resets the volume counters — the ceiling gates
  lack-of-progress, not raw volume (founder-approved 2026-06-11). Wiring A:
  PostToolUse on Bash (settings.json matcher includes Bash). Wiring B:
  PreToolUse checks whether the repo HEAD commit is newer than the last
  volume reset — this works even when PostToolUse delivery is missing, and
  takes effect live (the script is re-read every hook fire). The
  empty-commit edge is accepted, not defended (same posture as the
  commit-string volume exemption below).

Exit codes:
  0 = allow (optionally with warning via stdout JSON)
  2 = block (stderr message goes to Claude as feedback)
"""

import calendar
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shlex
import stat
import sys
import time


# How a blocked agent gets out (ASK-6423, PR #1016 review): the worker reads a
# refusal only from these sentinel files (linear-worker.sh brief, step 7); a
# reason left in prose or a final report never reaches the loop.
REFUSE_HOW = ("If nothing gets past it: in a worker run, write the reason to "
              "`.sana-blocked-capability` (the runner lacks something) or `.sana-needs-scope` "
              "(the spec is wrong), since a refusal only in prose is invisible to the loop; "
              "in a session, say it in your reply.")

# --- Thresholds ---
RETRY_LIMIT = 3            # Same tool+input N times = block
VOLUME_CEILING = 50         # Tool calls since last user message = block (OFF, see check_volume)
VOLUME_CEILING_ENABLED = os.environ.get("KIPI_TOKEN_GUARD_VOLUME_CEILING") == "1"  # off unless set; only the tests that pin the mechanism set it
VOLUME_WARNING = 35         # Tool calls since last user message = warn
AGENT_CEILING = 30          # Agent spawns per user message = block (morning routine needs ~25)
MCP_RATE_WINDOW = 60        # Seconds
MCP_RATE_LIMIT = 30         # MCP calls in window = block
READ_SPIRAL_LIMIT = 15      # Consecutive reads without write = warn
FILE_REREAD_LIMIT = 3       # Same file path read N times = warn
GREP_DRIFT_LIMIT = 5        # Greps since last write = warn
EDIT_FAIL_LIMIT = 3         # Edit attempts on same file without success = block
AGENT_NO_OUTPUT_LIMIT = 3   # Agent spawns with no write between them = warn
STALL_TIME_SECONDS = 120    # Seconds since last write + calls = warn
STALL_MIN_CALLS = 10        # Minimum calls before time-based stall triggers
GATE_GRACE = 8              # Calls granted at the ceiling to clear a gate that refused the commit
GATE_GRACE_GRANTS = 1       # Grants per user-message window (bounded: no re-arming ratchet)

# Sensitive file patterns
SENSITIVE_PATTERNS = (".env", ".pem", ".key", "credentials")

# Read-only browser/desktop observation tools. Repeating one of these with
# identical input is legitimate polling of a CHANGING screen, not a stuck
# retry — the hash can't see that the page behind it moved. Scar
# (sp-ff7611cd, cole-gtm 2026-07): LinkedIn's compose overlay is not in the
# DOM, so a screenshot is the ONLY way to verify the recipient before
# typing; check_exact_retry blocked the 3rd identical screenshot, the loop
# correctly refused to blind-send, and the DM lane went quiet. Exemption is
# scoped to check_exact_retry ONLY — the volume ceiling still catches a
# genuinely runaway observation loop.
OBSERVATION_TOOLS = frozenset((
    "mcp__computer-use__screenshot",
    "mcp__computer-use__cursor_position",
    "mcp__claude-in-chrome__read_page",
    "mcp__claude-in-chrome__get_page_text",
    "mcp__claude-in-chrome__tabs_context_mcp",
    "mcp__playwright__browser_snapshot",
    "mcp__playwright__browser_take_screenshot",
    "mcp__plugin_chrome-devtools-mcp_chrome-devtools__take_screenshot",
    "mcp__plugin_chrome-devtools-mcp_chrome-devtools__take_snapshot",
    # Poll takes no input, so every Poll hashes the same and the harness adds
    # Polls itself. Scar (ASK-5543, 2026-11-22): the 3rd Poll blocked Sana
    # agents twice mid-task and spent the Fable escalation cap.
    "Poll",
))
# Multi-action tools where only the observation action is read-only.
OBSERVATION_ACTIONS = {"mcp__claude-in-chrome__computer": ("screenshot", "zoom")}


def is_readonly_observation(tool_name, tool_input):
    if tool_name in OBSERVATION_TOOLS:
        return True
    actions = OBSERVATION_ACTIONS.get(tool_name)
    if actions:
        return (tool_input or {}).get("action") in actions
    return False


CACHE_TTL_DAYS = 7          # Stale guard caches in /tmp older than this are swept


def actor_cache_key(hook_input):
    """Per-actor cache key. Subagents share the parent's session_id but carry
    their own agent_id (evidence: q-system/output/guard-payload-dump.json) —
    compounding the two gives each actor its own budget. No agent_id = the
    main session actor."""
    session_id = hook_input.get("session_id", "unknown")
    agent_id = hook_input.get("agent_id")
    if agent_id:
        return f"{session_id}-agent-{agent_id}"
    return session_id


def is_subagent_actor(actor_key):
    """True for a `{session_id}-agent-{agent_id}` key, False for a bare
    session id. Scar (ASK-777): a subagent's reset paths are not the main
    actor's, so both the fan-out below and the ceiling's advice have to know
    which kind of actor they are talking to. Session ids are uuids and carry
    no `-agent-` segment, so the suffix match is unambiguous."""
    return bool(actor_key) and "-agent-" in actor_key


def cache_path(actor_key):
    return f"/tmp/claude-guard-{actor_key}.json"


def sweep_stale_caches(max_age_days=CACHE_TTL_DAYS):
    """Delete guard caches older than max_age_days. Runs on UserPromptSubmit
    only (once per user message), so the per-tool-call path stays free of
    directory scans. Subagent caches have no UserPromptSubmit of their own;
    this sweep is their cleanup path."""
    import glob
    cutoff = time.time() - max_age_days * 86400
    # Both patterns: the sidecar lock files (sp-016776e6) do not end in .json,
    # so the original glob would have left one per actor in /tmp forever.
    stale = glob.glob("/tmp/claude-guard-*.json") + glob.glob(
        "/tmp/claude-guard-*.lock")
    for path in stale:
        try:
            if os.path.getmtime(path) < cutoff:
                os.remove(path)
        except OSError:
            pass


def load_cache(actor_key):
    path = cache_path(actor_key)
    if os.path.exists(path):
        try:
            with open(path) as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            pass
    return {
        "actor_key": actor_key,
        "tool_calls_since_user": 0,
        "agent_calls_since_user": 0,
        "mcp_timestamps": [],
        "repeat_map": {},
        "consecutive_reads": 0,
        "warnings_issued": 0,
        "file_read_counts": {},
        "greps_since_write": 0,
        "edit_targets": {},
        "agents_without_write": 0,
        "last_write_time": time.time(),
        "calls_since_write": 0,
        "last_volume_reset": time.time(),
        "gate_grace_remaining": 0,
        "gate_grace_gate": None,
        "gate_grace_grants": 0,
    }


def save_cache(actor_key, cache):
    path = cache_path(actor_key)
    try:
        with open(path, "w") as f:
            json.dump(cache, f)
    except IOError:
        pass


# --- The single-writer chokepoint (sp-016776e6) ------------------------------
# load_cache/save_cache are a read-modify-write, and Claude Code fires this hook
# once per tool call — so parallel tool calls mean parallel guard processes on
# ONE actor's cache file. Unlocked, each read the same pre-state and the last
# writer won; every other process's mutation was silently dropped.
#
# The lost mutation that cost real money is `fable_escalations`, the counter
# request_escalation reads to decide whether this actor has spent its
# KIPI_FABLE_CAP budget of billed `claude -p --model claude-fable-5-2` calls. A
# dropped increment let the next process read a stale count, believe it was
# under the cap, and buy another one.
#
# MEASURED over the shipped ledger before the fix (188 rows,
# q-system/output/fable-escalations/, 2026-08-08): 172 rows attempted a real
# call against a cap of 2 per actor. 90 landed in a second that already carried
# another real call, 7 in the worst single second, and 8 distinct seconds carry
# two DIFFERENT triggers — two concurrent guard processes is the only thing that
# produces that. The two colliding CAPPED pairs are 2026-08-04T03:35:31Z and
# 2026-08-08T22:07:13Z, each one `exact-retry` racing one `volume-ceiling`.
#
# WHY A LOCK AND NOT AN ATOMIC WRITE. tmpfile + os.replace was the tempting fix
# and it does not work: it makes the WRITE atomic, not the read-modify-write.
# Both processes still read the same pre-state, so the update is still lost —
# just lost cleanly. The read and the write have to be inside one critical
# section, which is what this is.
#
# LOST UPDATES WERE NOT THE WORST OF IT. save_cache truncates and rewrites in
# place, so two concurrent writers can interleave: running the concurrency suite
# against a no-lock mutant produced a cache whose JSON ended at byte 464 with a
# longer writer's tail still after it. load_cache catches JSONDecodeError and
# returns fresh defaults, so a torn write silently reset every counter this
# guard owns — the ceiling, the retry map and the escalation budget all back to
# zero, with nothing logged and nothing to see afterwards.
#
# WHY THE REGION HOLDS NO SUBPROCESS. This hook is wired at `timeout: 5` on all
# three events fleet-wide, and a hook that overruns its timeout has its exit 2
# DISCARDED (measured 2026-08-03; see the escalation block comment below). So a
# lock held across `_head_commit_epoch`'s git call (capped at 3s) could turn
# contention into a SPENT refusal — trading this defect for a worse one. The git
# probe is therefore hoisted out of the region by main(), leaving only in-memory
# work under the lock: microseconds, not milliseconds.
LOCK_WAIT_SECONDS = 2.0     # unreachable in practice; the region is pure CPU
LOCK_POLL_SECONDS = 0.002


def lock_path(actor_key):
    """A sidecar, never the cache file itself.

    HONEST ABOUT WHY, because the first version of this comment was wrong.
    It claimed save_cache's mode-"w" truncate would drop a lock taken on the
    cache path; a mutant that pointed this function AT the cache file survived
    the concurrency suite 8/8, because truncation keeps the same inode and flock
    follows the inode. So that is not the reason.

    The real reasons are narrower and both structural: the lock must exist
    before the cache does (an actor's first tool call has no cache file yet, and
    load_cache is happy to return defaults for one), and a sidecar cannot be
    invalidated by any future change that REPLACES the cache rather than
    rewriting it in place — an os.replace-based atomic write, the obvious next
    edit here, swaps the inode and would silently orphan every held lock.
    """
    return f"/tmp/claude-guard-{actor_key}.lock"


def _acquire(handle, deadline_s=LOCK_WAIT_SECONDS):
    """Bounded LOCK_EX. True if held, False if the wait ran out."""
    end = time.time() + deadline_s
    while True:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            if time.time() >= end:
                return False
            time.sleep(LOCK_POLL_SECONDS)


# Holds the open lock handles for this process's lifetime. Module-level on
# purpose: a handle kept only in a local could be garbage-collected, and closing
# the fd releases the flock — silently, mid-region, with everything still
# looking correct.
_HELD_LOCKS = []


def hold_actor_lock(actor_key):
    """Take this actor's lock and keep it until the process exits.

    The PreToolUse path cannot use a `with` block: every check ends in
    block()/warn(), both of which sys.exit, and the path already saves the cache
    itself at each of those exits. Rather than re-indent ~110 lines of checks
    (a mechanical edit with plenty of room to hide a defect) the lock is simply
    held for the rest of the invocation and released by the OS on process exit,
    which is the one exit every path shares.

    Fails open on purpose — see locked_cache.
    """
    try:
        handle = open(lock_path(actor_key), "a+")
    except OSError:
        return False
    _HELD_LOCKS.append(handle)
    return _acquire(handle)


@contextlib.contextmanager
def locked_cache(actor_key):
    """Yield this actor's cache under an exclusive lock; write it back on exit.

    Every load-mutate-save site in this file goes through here — that is what
    makes it a chokepoint rather than N per-site locks that the next new caller
    forgets. The yielded dict is written back on exit, including when the body
    raises SystemExit, which is how block() and warn() leave. Every mutator in
    this file mutates in place and returns the same object, so rebinding the
    name inside the body is safe.

    FAILS OPEN, DELIBERATELY. If the lock cannot be taken the body still runs
    unlocked — today's behaviour, no worse. This hook's whole job is refusing a
    runaway loop, and a guard that withheld its refusal because it could not get
    a lock would be a guard that fails closed on its own plumbing. Same posture
    as request_escalation: the mechanism may only ADD to a refusal, never
    withhold one.
    """
    handle = None
    try:
        handle = open(lock_path(actor_key), "a+")
        _acquire(handle)
    except OSError:
        handle = None
    cache = load_cache(actor_key)
    try:
        yield cache
    finally:
        save_cache(actor_key, cache)
        if handle is not None:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            handle.close()


def update_counters(tool_name, tool_input, cache):
    """Update all counters from the current hook invocation."""
    cache["tool_calls_since_user"] = cache.get("tool_calls_since_user", 0) + 1

    # Track agent spawns (per user message)
    if tool_name == "Agent":
        cache["agent_calls_since_user"] = cache.get("agent_calls_since_user", 0) + 1

    # Track exact repeats
    input_hash = hashlib.md5(
        (tool_name + json.dumps(tool_input, sort_keys=True)).encode()
    ).hexdigest()[:12]
    key = f"{tool_name}:{input_hash}"
    repeat_map = cache.get("repeat_map", {})
    repeat_map[key] = repeat_map.get(key, 0) + 1
    cache["repeat_map"] = repeat_map

    # Track consecutive reads vs writes
    if tool_name in ("Read", "Grep", "Glob"):
        cache["consecutive_reads"] = cache.get("consecutive_reads", 0) + 1
    elif tool_name in ("Edit", "Write", "Bash", "Agent"):
        cache["consecutive_reads"] = 0

    # --- Token suck detection ---

    # Track file re-reads
    if tool_name == "Read":
        file_path = tool_input.get("file_path", "")
        if file_path:
            counts = cache.get("file_read_counts", {})
            counts[file_path] = counts.get(file_path, 0) + 1
            cache["file_read_counts"] = counts

    # Track greps since last write
    if tool_name in ("Grep", "Glob"):
        cache["greps_since_write"] = cache.get("greps_since_write", 0) + 1

    # Track edit attempts per file
    if tool_name == "Edit":
        file_path = tool_input.get("file_path", "")
        if file_path:
            targets = cache.get("edit_targets", {})
            targets[file_path] = targets.get(file_path, 0) + 1
            cache["edit_targets"] = targets

    # Track agents without write
    if tool_name == "Agent":
        cache["agents_without_write"] = cache.get("agents_without_write", 0) + 1

    # Track calls since last write + reset write-dependent counters on write
    cache["calls_since_write"] = cache.get("calls_since_write", 0) + 1
    if tool_name in ("Edit", "Write"):
        cache["greps_since_write"] = 0
        cache["agents_without_write"] = 0
        cache["last_write_time"] = time.time()
        cache["calls_since_write"] = 0
    # Only Write resets edit_targets (Edit can't reset its own spiral tracker)
    if tool_name == "Write":
        cache["edit_targets"] = {}

    # Track MCP rate
    if tool_name.startswith("mcp__"):
        now = time.time()
        timestamps = cache.get("mcp_timestamps", [])
        timestamps = [t for t in timestamps if now - t < MCP_RATE_WINDOW]
        timestamps.append(now)
        cache["mcp_timestamps"] = timestamps

    return cache


def check_sensitive_file(tool_name, tool_input):
    """Block edits to sensitive files."""
    if tool_name not in ("Edit", "Write"):
        return None
    file_path = (tool_input.get("file_path", "") or "").lower()
    for pattern in SENSITIVE_PATTERNS:
        if pattern in file_path:
            return f"BLOCK: Attempted to modify sensitive file matching '{pattern}'."
    return None


def check_exact_retry(tool_name, tool_input, cache):
    """Block if same tool+input attempted N times. Read-only observation
    tools are exempt (see OBSERVATION_TOOLS scar): an identical screenshot
    of a changing screen is polling, not retrying."""
    if is_readonly_observation(tool_name, tool_input):
        return None
    input_hash = hashlib.md5(
        (tool_name + json.dumps(tool_input, sort_keys=True)).encode()
    ).hexdigest()[:12]
    key = f"{tool_name}:{input_hash}"
    count = cache.get("repeat_map", {}).get(key, 0)
    if count >= RETRY_LIMIT:
        # ASK-6423: the count includes this blocked call, so count - 1 ran. The old
        # text said "{count} times", told an unattended worker to tell an absent
        # founder, and said "diagnose the failure" though this check never sees
        # whether the call failed (165 denials over 29 timed-out runs, ASK-6415).
        return (f"This exact call was already let through {count - 1} times, so this identical "
                "attempt is blocked. Change the input or the approach before calling "
                "again. " + REFUSE_HOW)
    return None


# Founder, 2026-11-19 (case-057), verbatim: "Remove the 50 tool guard for 4 points".
# The 4 Points instance holds that ruling in q-investigate/.guard-overrides.json, a
# file the skeleton never ships, so only that instance reads "off". The helper first
# lived only in the instance's q-system copy, which every sync overwrites (ASK-5487).
# It still matters after the 2026-11-21 fleet default went off: setting
# KIPI_TOKEN_GUARD_VOLUME_CEILING=1 turns the ceiling back on everywhere else.
# Unreadable or malformed means no override, so the ceiling keeps its setting.
def _volume_ceiling_off():
    root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    path = os.path.join(root, "q-investigate", ".guard-overrides.json")
    try:
        with open(path) as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("volume_ceiling") == "off"


def _volume_ceiling_active():
    return VOLUME_CEILING_ENABLED and not _volume_ceiling_off()


def check_volume(cache):
    """Block at ceiling, warn at warning threshold. Both are OFF unless
    KIPI_TOKEN_GUARD_VOLUME_CEILING=1 (founder 2026-11-21: "remove the 50 tool call block").

    The gate-refusal budget is spent HERE and nowhere else — only on a call the
    ceiling would otherwise have blocked. That is why granting it eagerly (on any
    refused commit, at any call count) costs nothing: a run that never reaches the
    ceiling never touches it."""
    # Founder, 2026-11-21, verbatim: "remove the 50 tool call block from this build. Its a
    # token suck". The ceiling stalled every agent that could only commit through REPL
    # (the block refused the exempt commit too). The volume check is off; the retry,
    # edit-spiral, agent and MCP checks stay.
    if not _volume_ceiling_active():
        return None
    calls = cache.get("tool_calls_since_user", 0)
    subagent = is_subagent_actor(cache.get("actor_key"))
    if calls >= VOLUME_CEILING:
        gate = cache.get("gate_grace_gate")
        remaining = cache.get("gate_grace_remaining", 0)
        if remaining > 0:
            cache["gate_grace_remaining"] = remaining - 1
            return ("warn", f"{gate} refused your commit, so you have {remaining - 1} call(s) left to satisfy that gate and retry `git commit` (which is exempt from this ceiling). At zero this run hard-stops. Do nothing else with these calls.")
        if gate:
            return ("block", f"{gate} refused the checkpoint and the {GATE_GRACE}-call grace budget is spent. Stop. Report what {gate} is asking for, what you tried, and that the work is staged and uncommitted.")
        # Scar (ASK-777, 2026-08-14): a read-only subagent -- a verification
        # sweep, a triage pass, issue filing through MCP -- authors nothing, so
        # "commit finished work now" is advice it cannot take. That night it
        # sent the agent looking for a commit to MANUFACTURE. Its real exits are
        # to stop, or for its coordinator to start a new turn; say only those.
        if subagent:
            return ("block", f"{VOLUME_CEILING} tool calls in this subagent's turn. Stop and summarize what you've accomplished and what's remaining, in your final report. Do not look for something to commit: your budget resets when your coordinator's session takes a new user message, not when you write a file.")
        return ("block", f"{VOLUME_CEILING} tool calls without user input or a commit. Commit finished work now (git commit is exempt from this ceiling and resets it), or stop and summarize what you've accomplished and what's remaining.")
    if calls >= VOLUME_WARNING and cache.get("warnings_issued", 0) == 0:
        remaining = VOLUME_CEILING - calls
        cache["warnings_issued"] = 1
        if subagent:
            return ("warn", f"You've made {calls} tool calls in this subagent's turn. You have {remaining} remaining before hard stop. A commit will not reset this; focus on producing your report.")
        return ("warn", f"You've made {calls} tool calls since the last user message. You have {remaining} remaining before hard stop. Committing finished work resets the counter; otherwise focus on producing output.")
    return None


def check_agent_ceiling(tool_name, cache):
    """Block if too many agents spawned since last user message."""
    if tool_name != "Agent":
        return None
    count = cache.get("agent_calls_since_user", 0)
    if count > AGENT_CEILING:
        return f"{AGENT_CEILING} subagents spawned since last user message. Use direct tool calls (Grep, Glob, Read) instead."
    return None


def check_mcp_rate(tool_name, cache):
    """Block if MCP calls exceed rate limit."""
    if not tool_name.startswith("mcp__"):
        return None
    timestamps = cache.get("mcp_timestamps", [])
    if len(timestamps) > MCP_RATE_LIMIT:
        return f"{MCP_RATE_LIMIT} MCP calls in the last {MCP_RATE_WINDOW} seconds. Pause and batch your requests."
    return None


def check_read_spiral(tool_name, cache):
    """Warn if too many consecutive reads without output."""
    if tool_name not in ("Read", "Grep", "Glob"):
        return None
    count = cache.get("consecutive_reads", 0)
    if count >= READ_SPIRAL_LIMIT:
        return f"{READ_SPIRAL_LIMIT} consecutive read operations with no output. Are you exploring or producing?"
    return None


def check_file_reread(tool_name, tool_input, cache):
    """Warn if same file read too many times."""
    if tool_name != "Read":
        return None
    file_path = tool_input.get("file_path", "")
    count = cache.get("file_read_counts", {}).get(file_path, 0)
    if count >= FILE_REREAD_LIMIT:
        short = os.path.basename(file_path)
        # ASK-6423: the counter is keyed on path, not line range, so "you already
        # have this information" was false for reads of different ranges (measured
        # in the 2026-12-03 harness audit). State the count; claim nothing else.
        return (f"This is Read call number {count} on {short} since the last user message "
                "(counted per path, not per line range). If you are re-reading the same "
                "lines, use what you already read.")
    return None


def check_grep_drift(tool_name, cache):
    """Warn if too many greps without producing output."""
    if tool_name not in ("Grep", "Glob"):
        return None
    count = cache.get("greps_since_write", 0)
    if count >= GREP_DRIFT_LIMIT:
        return f"{count} searches without producing output. You're searching, not working. Pick a direction."
    return None


def check_edit_spiral(tool_name, tool_input, cache):
    """Block if too many edit attempts on the same file."""
    if tool_name != "Edit":
        return None
    file_path = tool_input.get("file_path", "")
    count = cache.get("edit_targets", {}).get(file_path, 0)
    if count >= EDIT_FAIL_LIMIT:
        short = os.path.basename(file_path)
        # ASK-6423: the count includes this blocked Edit; successful edits are
        # cleared in PostToolUse, so count - 1 earlier attempts were never seen to
        # apply. A PreToolUse hook cannot see the outcome itself, so say only that.
        # No founder: an unattended worker has none to tell.
        return (f"{count - 1} earlier edit attempts on {short} were not recorded as applied, so this "
                "Edit is blocked. Read the file again and match its exact current text. "
                + REFUSE_HOW)
    return None


def check_agent_no_output(tool_name, cache):
    """Warn if agents spawned with no writes between them."""
    if tool_name != "Agent":
        return None
    count = cache.get("agents_without_write", 0)
    if count >= AGENT_NO_OUTPUT_LIMIT:
        # ASK-6423: counts Agent CALLS, including ones another check blocked, so it
        # says calls, not spawns (PR #1015 review). No founder.
        return (f"{count} Agent calls since the last Edit or Write, including this one. "
                "For a lookup a single Grep, Glob or Read can answer, use those directly.")
    return None


def check_time_stall(cache):
    """Warn if too much time and too many calls since last write. Re-fires at
    most once per STALL_TIME_SECONDS: without the rate limit a legitimate
    read-only stretch (an audit, a reproduction pass) got the SAME warning on
    EVERY tool call — observed live 2026-07-23, 9 consecutive warns in one
    session (F4, prd-silent-absence-capability-gate). One nudge per window
    keeps the detector; the spam killed its signal."""
    last_write = cache.get("last_write_time", time.time())
    elapsed = time.time() - last_write
    calls = cache.get("calls_since_write", 0)
    if elapsed >= STALL_TIME_SECONDS and calls >= STALL_MIN_CALLS:
        last_warn = cache.get("last_stall_warn_time", 0)
        if time.time() - last_warn < STALL_TIME_SECONDS:
            return None
        cache["last_stall_warn_time"] = time.time()
        minutes = int(elapsed // 60)
        return f"{minutes} minutes and {calls} tool calls since your last write. You may be stuck. Summarize what you've tried and what's blocking you."
    return None


# --- Cross-model escalation on a stuck block (ASK-311) -----------------------
# The executable is scripts/fable-escalate.py; the test that pins this branch is
# tests/test_fable_escalation.py. Every check in this file terminates in exactly
# two outcomes, block() or warn(), and neither changes the REASONING
# DISTRIBUTION — so a pattern that deadlocks Opus deadlocks it again on the next
# attempt. This is the third outcome: the script above hands the situation to a
# different model in a fresh session, gets a triage back, and staples it to the
# refusal. Opus keeps the work; Fable never implements.
#
# ONLY ON A STUCK BLOCK, NEVER ON A WARN. A warn means "you may be drifting" and
# most runs recover unaided (the time-stall detector fires on any legitimate
# read-only audit stretch). A block means the run has already stopped, so the
# few seconds a triage costs were lost anyway. Which blocks count is declared at
# the call site, not inferred from the message text: a sensitive-file refusal is
# policy and an MCP rate limit is environmental-trigger class
# (self-healing-retry.md rule 5), and no amount of cross-model triage fixes
# either one.
FABLE_ESCALATE_SCRIPT = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "scripts", "fable-escalate.py")


def _int_env(name, default):
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


# WHY THE CALL IS SPAWNED AND NEVER AWAITED (decision D1, revised on PR #75
# round 1 after Codex flagged the synchronous call as a major).
#
# This hook's entry in BOTH .claude/settings.json and settings-template.json
# carries `timeout: 5`, on all three events, fleet-wide. The synchronous design
# allowed KIPI_FABLE_TIMEOUT (45) + 15 = 60s inside that 5s budget.
#
# What blowing a hook timeout actually costs, MEASURED live 2026-08-03 against
# `claude -p` with a PreToolUse hook pinned at `timeout: 5`
# (scratchpad repro, two arms so the probe can distinguish):
#     hook sleeps 0s then exits 2  ->  tool BLOCKED (marker file absent)
#     hook sleeps 8s then exits 2  ->  tool RAN     (marker file created)
# The runner kills the slow hook and DISCARDS its exit 2. So waiting on the
# model does not delay the refusal, it SPENDS it: a stuck session would get
# neither the block nor the triage, which is worse than before this feature.
#
# Raising the timeout was the obvious alternative and it is worse. It is a
# fleet-wide edit to the hottest hook in the repo, it makes every tool call wait
# up to the new bound whenever the guard wedges, and any instance that pins its
# own timeout silently reverts to the broken shape. Spawning is correct at every
# timeout value, so the number stops being load-bearing.
#
# The refusal is therefore printed immediately and unchanged, and the model call
# runs DETACHED. Its answer is picked up by whichever later hook fire finds it.
# --- Where the hand-off lives, and why it is not a shared /tmp name ----------
# (ASK-877, PR #203 Codex major. Follow-on to sp-3caa724d / sp-39c0d7bd.)
#
# This used to be "/tmp/claude-fable-pending-%s.json". /tmp is mode 1777 and
# STICKY, and the earlier fix only taught the READER to distrust a file owned by
# another uid. That leaves a stronger move untouched: a foreign-owned file
# PARKED at the predictable name can never be displaced. os.replace() in the
# writer fails with EACCES (sticky /tmp refuses to replace another uid's file),
# write_pending swallows the error, the reader refuses the contents and — being
# unable to unlink a foreign file — leaves it there. Measured on a real
# root-owned squat: two consecutive write+read attempts both returned None and
# the squat survived both. Delivery for that actor was off for good, silently.
#
# So the name stops being shared. The hand-off lives in a per-uid directory that
# only this uid may write, created 0700. Inside it, no other account can create
# a file, replace one, or park an undisplaceable squat, so the class is closed at
# the directory rather than re-litigated per file.
#
# The squat then has one place left to stand: the DIRECTORY name itself. That is
# why pending_dir() steps to the next candidate instead of giving up. A name we
# cannot own is a name we skip, so an obstruction costs at most the triage that
# was in flight — never every future one.
FABLE_PENDING_ROOT = "/tmp"
FABLE_PENDING_DIR_TEMPLATE = "claude-fable-%d"
FABLE_PENDING_NAME_TEMPLATE = "pending-%s.json"
FABLE_PENDING_DIR_ATTEMPTS = 8

# --- What the hand-off file must prove before a word of it is believed --------
# (sp-3caa724d + sp-39c0d7bd, RCA rca-claude-tampering-investigation-2026-08-16)
#
# The triage is printed VERBATIM into an agent's context inside a system-looking
# banner, so this file is an input channel, not a cache. It lives in /tmp, which
# is mode 1777 with a name any local process can predict from a session id. The
# read used to accept anything that was a dict with a truthy `triage` key.
#
# What actually went wrong on 2026-08-16 was not an attacker, it was routing: a
# subagent's PreToolUse payload carries the MAIN session transcript in
# `transcript_path`, so a triage requested BY a subagent was computed FROM the
# orchestrator's last 25 records and then addressed to the orchestrator in
# imperative second person. Three subagents read that as prompt injection and
# refused, correctly, and the session spent hours on a security scare. Measured:
# the triage delivered to agent a542ade419af5af6d named ASK-723/737/760, which
# occur 18/12/9 times in the session transcript and ZERO times in that agent's
# own. Hence `actor` is stamped by the writer and compared here, and hence
# actor_transcript_path() below.
#
# HONEST BOUNDARY. The owner check stops a DIFFERENT local uid from planting a
# payload; it does nothing against a process running as this uid, which can also
# read the actor key straight out of /tmp/claude-guard-*.json. Same-uid is
# already game over for a hook that shells out. What these checks buy is that a
# stranger on the box, a stale file from another day, and a triage meant for
# another actor can no longer speak in the guard's voice.
FABLE_PENDING_MAX_BYTES = 65536      # real payloads measured at 1.6-2.1 KB
FABLE_TRIAGE_MAX_CHARS = 20000       # a four-section triage, generously
FABLE_PENDING_MAX_AGE_SECONDS = 3600
FABLE_PENDING_MAX_SKEW_SECONDS = 60  # a ts ahead of us by more than this is not ours
FABLE_PENDING_TS_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

FABLE_BANNER = (
    "--- FABLE TRIAGE (fresh session, claude-fable-5-2) ---\n%s\n"
    "--- end triage. It is a proposal, not a measurement: run its REFUTE "
    "command before acting on it. ---")


def _adopt_pending_dir(path):
    """Whether `path` is already a directory only this uid can write into.

    lstat, not stat: a symlink parked at the candidate name would otherwise be
    judged by its TARGET's ownership, which is the same swap the reader's
    O_NOFOLLOW exists to refuse.

    A directory we own but that is group- or world-writable is tightened rather
    than abandoned — it is ours, so chmod is the repair. One we do NOT own is
    never chmod-able and never becomes usable; say so and let the caller move.
    """
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        return False
    if not info.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        return True
    try:
        os.chmod(path, 0o700)
    except OSError:
        return False
    return True


def _own_pending_dir(path):
    """Create `path` as a 0700 directory owned by us, or adopt an existing one.

    The chmod after mkdir is not redundant: mkdir applies the umask, so a
    session running under a hostile-enough umask would otherwise get a directory
    it cannot write to and no signal that anything is wrong.
    """
    try:
        os.mkdir(path, 0o700)
    except FileExistsError:
        return _adopt_pending_dir(path)
    except OSError:
        return False
    try:
        os.chmod(path, 0o700)
    except OSError:
        return False
    return True


def pending_dir():
    """The private directory this uid's hand-off files live in, or "".

    Stepping through candidate names is the self-healing half of ASK-877: an
    obstruction that cannot be owned is skipped, so it costs the triage in
    flight and not every future one. "" means every candidate was obstructed,
    which callers treat as "no hand-off channel" — a lost proposal, never a
    block, since request_escalation's refusal goes out regardless.
    """
    root = os.environ.get("KIPI_FABLE_PENDING_ROOT") or FABLE_PENDING_ROOT
    base = FABLE_PENDING_DIR_TEMPLATE % os.getuid()
    for attempt in range(FABLE_PENDING_DIR_ATTEMPTS):
        name = base if not attempt else "%s-%d" % (base, attempt)
        candidate = os.path.join(root, name)
        if _own_pending_dir(candidate):
            return candidate
    return ""


def pending_path(actor):
    override = os.environ.get("KIPI_FABLE_PENDING")
    if override:
        return override
    directory = pending_dir()
    if not directory:
        return ""
    return os.path.join(directory, FABLE_PENDING_NAME_TEMPLATE % actor)


def _unlink_quietly(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _read_pending_file(path):
    """The parsed hand-off object, or None. Consumes the file.

    O_NOFOLLOW, then fstat on the FD we actually opened: checking the path with
    os.stat and then opening it is a swap window, and a symlink at a predictable
    /tmp name is the cheapest way to aim this read somewhere else.

    A file that is opened is always removed, whether or not it validates.
    Leaving a rejected payload in place would make every later tool call in the
    session re-read and re-reject the same bytes, and a poisoned file would sit
    there until reboot. A foreign-owned file is the one we do NOT remove: /tmp
    is sticky, so the unlink would fail anyway, and refusing it forever is the
    safe direction.
    """
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return None
        if info.st_uid != os.getuid():
            return None
        if info.st_size > FABLE_PENDING_MAX_BYTES:
            _unlink_quietly(path)
            return None
        raw = os.read(fd, FABLE_PENDING_MAX_BYTES)
    except OSError:
        return None
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
    _unlink_quietly(path)
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None


def _pending_is_fresh(ts, now=None):
    """True for a timestamp written by a child of THIS run, roughly.

    A pending file outlives the session that made it — /tmp today holds ones
    from three days ago — and the path is derived from a session id, so a
    redirected or reused path can hand a new actor a stale answer about work
    that is long finished.
    """
    if not isinstance(ts, str):
        return False
    try:
        written = calendar.timegm(time.strptime(ts, FABLE_PENDING_TS_FORMAT))
    except (ValueError, TypeError):
        return False
    age = (time.time() if now is None else now) - written
    return -FABLE_PENDING_MAX_SKEW_SECONDS <= age <= FABLE_PENDING_MAX_AGE_SECONDS


def pending_payload_is_trustworthy(data, actor):
    """Whether this object may be printed into `actor`'s context as a triage.

    Fails closed on every question it cannot answer. `actor` is the check that
    exists because of the 2026-08-16 scare: a triage is scoped to the actor that
    requested it, and correct advice for a coordinator ("skip what is already
    done", "the next output is the final report") reads as an instruction to
    hide work and fabricate results when a worker receives it.
    """
    if not isinstance(data, dict):
        return False
    triage = data.get("triage")
    if not isinstance(triage, str) or not triage.strip():
        return False
    if len(triage) > FABLE_TRIAGE_MAX_CHARS:
        return False
    if not isinstance(data.get("trigger"), str):
        return False
    if not isinstance(data.get("actor"), str) or data["actor"] != actor:
        return False
    return _pending_is_fresh(data.get("ts"))


def take_pending_triage(actor):
    """The triage from THIS actor's own earlier escalation, consumed once.

    The child writes tmp+rename, so a read here sees either the whole file or no
    file; there is no partial-JSON window. Removing it on read is what makes it
    deliver once instead of on every later tool call.

    Every rejection is silent by design: this runs inside a PreToolUse hook that
    fires on every tool call, so raising here would break the session rather
    than the injection. Silence costs one undelivered proposal.
    """
    if not isinstance(actor, str) or not actor:
        return None
    data = _read_pending_file(pending_path(actor))
    if not pending_payload_is_trustworthy(data, actor):
        return None
    return data["triage"]


def actor_transcript_path(hook_input):
    """The transcript of the ACTOR this hook fired for, never the session's.

    A subagent's payload carries the parent's `transcript_path` (the same field
    the cache key exists to work around) while its own records live beside it in
    `<session>/subagents/agent-<agent_id>.jsonl`. Feeding the parent's file to
    the triage model is what produced orchestrator-addressed advice inside three
    subagents on 2026-08-16 and read, correctly, as prompt injection.

    Returns "" rather than the parent's path when a subagent's own transcript
    cannot be found: build_packet already degrades to trigger + guard message
    ("(transcript unavailable)"), which is a thin triage. Another actor's
    context is a wrong one, and thin beats wrong here.
    """
    path = hook_input.get("transcript_path") or ""
    agent_id = hook_input.get("agent_id")
    if not agent_id:
        return path
    if not path:
        return ""
    base, ext = os.path.splitext(path)
    own = os.path.join(base, "subagents", "agent-%s%s" % (agent_id, ext or ".jsonl"))
    return own if os.path.exists(own) else ""


def _transcript_starved_reason(path):
    """Why this transcript cannot be triaged from, or None when it can.

    Imports the check from fable-escalate.py rather than restating it, so the
    hook's cap accounting and the script's call decision can never disagree
    about what "readable" means. `stop_after=1` keeps it to the first renderable
    record: this runs inside a 5s hook budget against transcripts that reach
    5MB.

    FAILS OPEN. Any import or read problem returns None, which spends the call
    exactly as before this change. A guard that silently SUPPRESSED escalations
    because its own helper broke would be a worse failure than the one being
    fixed here -- same shape as the missing-script no-op above.
    """
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "fable_escalate_check", FABLE_ESCALATE_SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        status, _ = module.transcript_status(path, stop_after=1)
        return None if status == module.TRANSCRIPT_OK else status
    except Exception:
        return None


def request_escalation(cache, hook_input, trigger, reason, actor):
    """Spawn the triage DETACHED and return a one-line note, or None.

    Returns in milliseconds. It never waits on the model, so it cannot blow this
    hook's budget and cannot cost the refusal (see the block comment above).

    EVERY failure path returns None so the caller emits today's plain refusal.
    The lesson this is built against is
    `a-hook-that-fails-closed-on-a-missing-script-blocks-the-fix-too`: a
    fail-closed hook whose own dependency is missing blocks the repair too. A
    missing script and an unspawnable child are both a no-op here. The
    escalation can only ADD to a refusal, never withhold one.
    """
    if os.environ.get("KIPI_FABLE_ESCALATION") == "0":
        return None
    if not os.path.exists(FABLE_ESCALATE_SCRIPT):
        return None
    import subprocess

    # ONE resolution, asked once, used by both the starvation check and the
    # child. Merge of origin/main 2026-08-29: this branch read the raw
    # `transcript_path`, main had already replaced it with
    # actor_transcript_path() so a SUBAGENT's triage is built from its own
    # records instead of the orchestrator's (the 2026-08-16 prompt-injection
    # scare). The starvation check has to be asked about the file the child
    # will actually read, or the two disagree exactly where it matters: for a
    # subagent the parent transcript is readable while the actor's own is
    # missing, so checking the raw path would answer "fed", spend a cap slot,
    # and hand the child an empty packet -- the defect this whole change
    # exists to close. actor_transcript_path() returning "" for a subagent
    # whose own transcript is absent is itself a starved case, and is now
    # reported as one rather than silently degrading to
    # "(transcript unavailable)".
    transcript = actor_transcript_path(hook_input)
    starved_reason = _transcript_starved_reason(transcript)

    count = cache.get("fable_escalations", 0)
    capped = count >= _int_env("KIPI_FABLE_CAP", 2)
    args = [
        sys.executable, FABLE_ESCALATE_SCRIPT, "--json",
        "--trigger", trigger,
        "--reason", (reason or "")[:500],
        "--transcript", transcript,
        "--count", str(count),
        "--pending-file", pending_path(actor),
        # Stamped into the payload so the READER can refuse a triage that was
        # not computed for it. Without it the hand-off carries no addressee at
        # all and any file at the path speaks with the guard's authority.
        "--actor", str(actor or ""),
    ]
    if cache.get("fable_capped_notified"):
        args.append("--capped-notified")
    try:
        # start_new_session detaches the child from this hook's process group,
        # so the runner killing the hook on timeout does not take it down too.
        # DEVNULL on all three streams matters: a child holding an inherited
        # pipe can wedge a later read of it long after the parent is gone.
        subprocess.Popen(
            args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return None

    # A STARVED ESCALATION IS NOT AN ESCALATION, SO IT DOES NOT SPEND A SLOT.
    # The child still runs, because its job here is to write the receipt row
    # that says the transcript could not be read; it just will not call the
    # model. Not incrementing the counter is what keeps FABLE_CAP meaningful:
    # the cap is what stops any further triage for this actor, and reaching it
    # must mean "two real triages ran and did not unstick this", never "two
    # packets went out empty". Measured 2026-08-03: 23 of 27 calls were
    # starved, and they were what drove the cap. (The cap itself no longer
    # pages the founder -- ASK-504 removed that on main because the cap branch
    # returns before call_fable and so could never carry a diagnosis. The cap
    # still spends the actor's only two chances at a triage, which is what
    # starved attempts must not be allowed to burn.)
    if starved_reason:
        return ("[Cross-model triage skipped: %s. No model call was spent and "
                "no escalation slot was consumed; the ledger row is the "
                "receipt.]" % starved_reason)

    if capped:
        # Asserts NOTHING about anyone having been reached. Scar (PR #75 round 1,
        # Codex major): the text once claimed "the founder has been paged" off a
        # notifier exit code. ASK-504 then removed the cap page entirely, and
        # ASK-6423 dropped the founder from this note: the agent reading it is
        # often an unattended worker, and its final report is the route out.
        cache["fable_capped_notified"] = True
        return ("[Fable escalation cap spent for this actor. Cross-model triage "
                "did not unstick this. Say what is blocking you in your final "
                "report; `fable-escalate.py --report` lists the triage ledger. "
                "Nothing here claims anyone was reached.]")

    cache["fable_escalations"] = count + 1
    return ("[Cross-model triage requested (trigger: %s). It arrives on a later "
            "tool call in this session, or read it with `fable-escalate.py "
            "--report`.]" % trigger)


def block(message, cache=None, hook_input=None, trigger=None, actor=None,
          triage=None):
    """Exit with code 2 to block the tool call.

    `trigger` is what opts a refusal into cross-model escalation, and it is set
    per call site rather than sniffed from the text. `triage` is the answer to an
    EARLIER escalation that happened to land before this call; it rides along on
    whatever the guard was going to say anyway.

    The refusal itself is never delayed and never conditional: the escalation
    only appends. Untagged call sites with nothing pending keep the exact
    behaviour they had before ASK-311, byte for byte, and
    tests/test_fable_escalation.py asserts that against a literal.
    """
    parts = [message]
    if triage:
        parts.append(FABLE_BANNER % triage)
    if trigger and cache is not None and hook_input is not None:
        note = request_escalation(cache, hook_input, trigger, message, actor)
        if note:
            parts.append(note)
        save_cache(actor, cache)
    print("\n\n".join(parts), file=sys.stderr)
    sys.exit(2)


def uncount_blocked_attempt(cache, tool_name, tool_input):
    """A guard-BLOCKED call never executed, so it must not count toward the
    escalation counters. Scar (2026-07-02, client_b agent repo): at the
    volume ceiling each blocked Edit still incremented repeat_map; the 3rd
    blocked retry was reported as 'attempted this exact call 3 times' for a
    call that ran ZERO times (exact-retry outranks volume), hijacking the true
    block reason. Only repeat_map and edit_targets are undone — the volume
    counters stay, since a blocked attempt still spent budget and the volume
    message stays truthful either way."""
    input_hash = hashlib.md5(
        (tool_name + json.dumps(tool_input, sort_keys=True)).encode()
    ).hexdigest()[:12]
    key = f"{tool_name}:{input_hash}"
    repeat_map = cache.get("repeat_map", {})
    if repeat_map.get(key, 0) > 1:
        repeat_map[key] -= 1
    else:
        repeat_map.pop(key, None)
    if tool_name == "Edit":
        targets = cache.get("edit_targets", {})
        file_path = tool_input.get("file_path", "")
        if targets.get(file_path, 0) > 1:
            targets[file_path] -= 1
        else:
            targets.pop(file_path, None)
    return cache


def warn(message):
    """Output warning as PreToolUse additionalContext (doesn't block). Must be
    nested under hookSpecificOutput with hookEventName — a top-level
    additionalContext key is silently ignored by Claude Code, which left every
    warning tier invisible until 2026-07-02 (the guard jumped from zero
    feedback straight to exit-2 blocks). warn() is only called from the
    PreToolUse path; UserPromptSubmit and PostToolUse exit before the checks."""
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "additionalContext": message,
        }
    }))
    sys.exit(0)


# The subcommands that make a checkpoint possible, for the volume-ceiling
# exemption only. `add` is here because a blocked `git add` makes the commit
# impossible regardless — staging is part of the checkpoint, not a separate
# errand. It is deliberately NOT in the reset/grace readers below: `git add`
# ships nothing, so it must never reset the ceiling or mint a grace budget.
GIT_CHECKPOINT_SUBCOMMANDS = ("commit", "add")


def _is_commit_command(tool_name, tool_input):
    """A `git commit`/`git add` invocation, judged from the command alone
    (PreToolUse has no response yet). Used to EXEMPT the checkpoint from the
    volume ceiling — a commit is the checkpoint the ceiling is asking for, so
    blocking it deadlocks the run (the PostToolUse commit-reset can never fire
    if PreToolUse blocks the commit first).

    Scar (sp-91a19d16, observed live 2026-08-01): this was `"git commit" in cmd`,
    a raw substring test, and it was wrong in BOTH directions at once. Too tight:
    `git -C <worktree> commit -m ...` contains no "git commit" substring, and
    `git add` was never matched at all — so an agent working in a worktree (the
    standard dispatch pattern here) could never clear the ceiling. One finished
    cross-repo GH_REPO scoping with a passing 26-case suite, could not commit any
    of it, correctly refused to route around the gate, and stopped. Too loose:
    `echo "git commit"` and `grep -r "git commit" .` carried the substring and
    cleared the ceiling while shipping nothing. Match the INVOCATION, not the
    substring; the tokeniser below already knew how."""
    if tool_name != "Bash":
        return False
    cmd = (tool_input or {}).get("command", "") or ""
    return _invokes_git_subcommand(cmd, GIT_CHECKPOINT_SUBCOMMANDS)


def _invokes_git_subcommand(command, subcommands):
    """True only when the command actually RUNS `git <subcommand>`, for any
    subcommand in `subcommands`.

    A substring test on the command text is not that: `grep -rn "git commit"
    canonical/` carries the string and ships nothing, and a failing one was read
    as a refused checkpoint (PR #27 review, finding 2). Tokenising drops the
    quoted mention (shlex collapses "git commit" into ONE token, which is not
    `git`) while keeping `cd x && git add -A && git commit -m y`, `git -C x
    commit`, and the newline/`;`-separated forms — the scan walks every token,
    so the position of the verb in the command does not matter.

    Two callers, two subcommand sets, on purpose. The ceiling exemption passes
    GIT_CHECKPOINT_SUBCOMMANDS, where a false negative is the expensive error: it
    blocks the checkpoint the ceiling is asking for and deadlocks the run, while
    a false positive costs one exempted call that still cannot reset anything.
    _invokes_git_commit passes commit-only, because there a false positive is the
    expensive one: it mints a grace budget, or resets the ceiling, for a command
    that committed nothing."""
    if not command:
        return False
    segments = _command_segments(command)
    for position, (operator, tokens) in enumerate(segments):
        if position and not _segment_is_reachable(
                operator, segments[position - 1][1]):
            continue
        if _segment_invokes(tokens, subcommands):
            return True
    return False


# Shell operators that end one command and begin the next.
_CMD_SEPARATORS = frozenset(("&&", "||", ";", "|", "&"))

# git's global options that swallow the following token as their value.
_GIT_GLOBAL_TWO_WORD = frozenset(
    ("-c", "-C", "--git-dir", "--work-tree", "--namespace", "--exec-path"))

# Commands whose exit status is knowable from the text alone. Everything else is
# runtime-valued, so `foo && git commit` stays reachable.
_ALWAYS_FALSE = frozenset(("false", "/bin/false", "/usr/bin/false"))
_ALWAYS_TRUE = frozenset(("true", "/bin/true", "/usr/bin/true", ":"))

# The flag meaning "this invocation ships nothing", per subcommand. `-n` is add's
# short --dry-run, but commit's -n is --no-verify: a REAL commit. Reading them
# the same way would refuse a --no-verify checkpoint, which is exactly the
# strands-finished-work failure this exemption exists to prevent.
_DRY_RUN_FLAGS = {
    "commit": frozenset(("--dry-run",)),
    "add": frozenset(("--dry-run", "-n")),
}


def _command_segments(command):
    """Every independently-executable command in the string, as
    (preceding_operator, tokens).

    Newlines are real command separators in shell but plain WHITESPACE to shlex,
    so lines are split first and `&&`/`||`/`;`/`|`/`&` split what remains. Doing
    it in that order is what keeps _is_dry_run's argument region from running off
    the end of one command into the next."""
    segments = []
    for line in command.splitlines():
        if not line.strip():
            continue
        try:
            tokens = shlex.split(line, comments=True)
        except ValueError:
            tokens = line.split()
        operator, current = None, []
        for token in tokens:
            if token in _CMD_SEPARATORS:
                segments.append((operator, current))
                operator, current = token, []
            else:
                current.append(token)
        segments.append((operator, current))
    return segments


def _segment_is_reachable(operator, previous_tokens):
    """False only for the two cases decidable from the text alone: a command
    guarded by `false &&`, or by `true ||`.

    Deliberately NOT general reachability. That needs a real shell parser, and
    even with one, `foo && git commit` depends on foo's runtime exit status, so
    it is undecidable here. The error budget forces the narrowness: calling a
    REACHABLE commit unreachable refuses a real checkpoint and strands finished
    work, the expensive failure. So only the always-false/always-true builtins,
    only as a whole command, and only against the IMMEDIATELY preceding segment
    (`false && a && git commit` leaves the commit reachable — conservative in the
    safe direction). (Round-1 review, MINOR.)"""
    guard = previous_tokens[0] if len(previous_tokens) == 1 else None
    if operator == "&&" and guard in _ALWAYS_FALSE:
        return False
    if operator == "||" and guard in _ALWAYS_TRUE:
        return False
    return True


def _segment_invokes(tokens, subcommands):
    """Scan one command for `git [global-opts] <subcommand>` that is not a dry
    run. The scan walks every token rather than assuming position 0, so wrapper
    prefixes (`env FOO=bar git commit ...`) still match."""
    index = 0
    while index < len(tokens):
        if tokens[index] == "git" or tokens[index].endswith("/git"):
            cursor = index + 1
            while cursor < len(tokens) and tokens[cursor].startswith("-"):
                if tokens[cursor] in _GIT_GLOBAL_TWO_WORD:
                    cursor += 2
                else:
                    cursor += 1
            if (cursor < len(tokens) and tokens[cursor] in subcommands
                    and not _is_dry_run(tokens, cursor)):
                return True
            index = cursor
        index += 1
    return False


def _is_dry_run(tokens, subcommand_index):
    """True when THIS invocation carries its subcommand's dry-run flag.

    Scoped to the one invocation and matched on WHOLE tokens, never on the
    command string. Scar (sp-9ca7e393, round-1 review MAJOR): this was
    `"--dry-run" in command`, so `git commit -m "fix: honor --dry-run flag"` was
    read as a dry run and blocked at the volume ceiling — a real commit refused,
    leaving unattended work uncommitted until a human resumed it, the same shape
    as the worktree strand this file's other scar records. It also masked a real
    commit that followed a dry-run probe (`git commit --dry-run && git -C x
    commit -m y`). shlex collapses a quoted message into ONE token, so exact
    matching inside the invocation's own argument region cannot be fooled by
    message text."""
    flags = _DRY_RUN_FLAGS.get(tokens[subcommand_index], frozenset())
    for token in tokens[subcommand_index + 1:]:
        # A new `git ...` begins the next invocation; its flags are not ours.
        if token == "git" or token.endswith("/git"):
            break
        if token in flags:
            return True
    return False


def _invokes_git_commit(command):
    """True only when the command actually RUNS `git commit`. Feeds the
    volume-counter reset and the gate-grace budget, so it stays commit-only:
    `git add` ships nothing and must not look like progress."""
    return _invokes_git_subcommand(command, ("commit",))


def _is_successful_commit(command, tool_response):
    """True only for a `git commit` that actually created a commit. A no-op
    ('nothing to commit'), a --dry-run, or a failed commit is NOT progress and must not
    reset the volume counter — only a real commit does. Conservative: requires the
    git-commit verb, not a dry-run, no error, and output that isn't a no-op."""
    if not _invokes_git_commit(command):
        return False
    if isinstance(tool_response, dict) and tool_response.get("error"):
        return False
    text, code = _response_text_and_code(tool_response)
    # A non-zero exit code is a failed commit even when the response carries no
    # `error` key. Without this the two readers of one response disagreed: a
    # refusal delivered as exit_code=1 was a gate refusal to
    # _commit_gate_refusal and a landed commit here — so it reset the ceiling
    # and cleared the budget it had just minted, one branch earlier in the same
    # if/elif chain. (Narrower than sp-1078fbe2, which is the case where the
    # response carries no failure signal at all; that stays captured, not fixed.)
    if code is not None and code != 0:
        return False
    text = text.lower()
    if "nothing to commit" in text or "no changes added to commit" in text:
        return False
    return True


# --- The gate-refusal grace budget (ASK-215) ---------------------------------
# The commit exemption above covers the commit COMMAND. It does not cover the
# commit's PRECONDITIONS. A commit refused by a pre-commit gate is not a
# checkpoint, and satisfying that gate needs an Edit the ceiling blocks — so the
# run deadlocks with everything staged and nothing committed (observed 2026-07-27
# on ASK-214: lefthook's plugin-version-bump refused the checkpoint, the agent had
# 18 of 20 tests done, and the work was recovered by hand).
#
# The fix is a BOUNDED budget, not an allowlist. This repo has seven blocking
# pre-commit gates and each can demand a different file; exempting plugin.json
# specifically is whack-a-mole that the next gate defeats. The budget is blind to
# which gate fired, so it also covers gates that do not exist yet.

# Failures of `git commit` that are NOT a gate refusing the checkpoint. The no-op
# entries are the load-bearing ones: without them an agent could mint budget with
# an empty commit, which is the runaway loop the ceiling exists to stop.
NON_GATE_COMMIT_FAILURES = (
    "nothing to commit",
    "no changes added to commit",
    "nothing added to commit",
    "empty commit message",
    "not a git repository",
    "please tell me who you are",
    "unmerged files",
    "needs merge",
    # Transient / environmental git failures. A lock collision is routine in
    # this fleet, not exotic: a 15-minute auto-committer and parallel sessions
    # share a checkout. Reporting one as "a pre-commit gate refused the
    # checkpoint" spends the whole budget chasing a gate that does not exist and
    # then hands the operator a fabricated diagnosis at 3am (PR #27 review,
    # finding 1). Nothing is lost by excluding them: the recovery is to retry
    # `git commit`, which the ceiling already exempts, so no budget is needed.
    "index.lock",
    "another git process",
    "cannot lock ref",
    "gpg failed to sign",
    "failed to write commit object",
)

# git's OWN failures exit 128. git normalises EVERY hook refusal to exit 1,
# whatever status the hook returned — captured 2026-07-28 by
# q-system/output/capture-git-transient-failures.sh (hook exits 1, 2, 3, 42 and
# 128 all produced git exit 1; index.lock, cannot-lock-ref and a gpg failure all
# produced 128). So a 128 is git failing, never a gate refusing. It is the one
# near-positive signal available, since git prints no marker of its own, and it
# covers transient failures whose text nobody has enumerated yet.
GIT_SELF_FAILURE_EXIT = 128

# lefthook v2 marks each FAILED command in its summary with a boxing glove
# (passing ones get a check mark). Verified against real output 2026-07-27.
LEFTHOOK_FAIL_MARK = "\U0001f94a"

# Words a gate shouts as a prefix; they are severity labels, not gate names.
_NOT_A_GATE_NAME = frozenset(("block", "error", "fail", "failed", "warning",
                              "fatal", "traceback", "hint", "usage", "note"))


def _response_text_and_code(tool_response):
    """(combined output text, exit code or None) from a tool_response. The Bash
    response shape is not pinned by contract, so read every key the fleet has
    observed — same key set as rca-notify.py's looks_failed."""
    if isinstance(tool_response, str):
        return tool_response, None
    if not isinstance(tool_response, dict):
        return "", None
    code = tool_response.get("exit_code", tool_response.get("returncode"))
    if not isinstance(code, int):
        # The runtime reports a failed Bash call as an `error` STRING
        # ("Exit code 128"), not an integer field. Parsing it is what makes the
        # exit-128 rule reachable on the shape the runtime actually sends; the
        # integer keys stay supported because the shape is not pinned.
        match = re.search(r"exit code\s+(\d+)",
                          str(tool_response.get("error", "")), re.I)
        code = int(match.group(1)) if match else None
    parts = []
    for key in ("stdout", "stderr", "output", "content"):
        value = tool_response.get(key)
        if isinstance(value, str):
            parts.append(value)
    return "\n".join(parts), code if isinstance(code, int) else None


def _refusing_gate_name(text):
    """Best-effort name of the gate that refused the commit.

    git passes a hook's output through verbatim and adds NO marker of its own
    (verified 2026-07-27: a hook-refused commit printed only the hook's text and
    exit 1), so the name can only come from the gate's own output. Two readers,
    then a generic label — the block message must never fall back to "50 tool
    calls", which is the wrong reason and sent the ASK-214 agent back into the
    deadlock instead of at the gate."""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(LEFTHOOK_FAIL_MARK):
            rest = stripped[len(LEFTHOOK_FAIL_MARK):].strip(" ️")
            name = rest.split(":")[0].split("(")[0].strip()
            if name and " " not in name:
                return name
    # A plain hook / husky / pre-commit-framework line: "my-gate: refused".
    # Only UNINDENTED lines are candidates. A gate prints its name at the left
    # margin and indents the detail beneath it, and without that rule this
    # repo's own commit-msg gate was named `subject`, off its indented
    # "  subject: <the message>" detail line (PR #27 review, finding 4).
    for line in text.splitlines():
        if not line[:1].strip():
            continue
        head = line.strip().split(":")[0]
        if (head and head != line.strip() and " " not in head
                and len(head) <= 48 and head[0].isalnum()
                and head.lower() not in _NOT_A_GATE_NAME):
            return head
    return "a pre-commit gate"


def _commit_gate_refusal(command, tool_response):
    """The name of the gate that refused this `git commit`, or None.

    Deliberately narrow on WHAT it excludes and blind to WHICH gate fired: any
    commit that failed, other than the known non-gate failures above, is treated
    as a refused checkpoint. A mis-read costs at most GATE_GRACE calls; missing a
    real refusal costs the whole run."""
    if not _invokes_git_commit(command):
        return None
    text, code = _response_text_and_code(tool_response)
    errored = bool(isinstance(tool_response, dict) and tool_response.get("error"))
    failed = errored or (code is not None and code != 0)
    if not failed:
        return None
    if code == GIT_SELF_FAILURE_EXIT:
        return None
    lowered = text.lower()
    for phrase in NON_GATE_COMMIT_FAILURES:
        if phrase in lowered:
            return None
    return _refusing_gate_name(text)


def grant_gate_grace(cache, gate):
    """Record the refusing gate always; hand out budget at most
    GATE_GRACE_GRANTS times per user-message window.

    Re-arming on every refusal would turn the ceiling into an endless ratchet —
    refuse, get 8, spend 8, refuse again — which is the runaway loop the ceiling
    exists to stop. A second refusal updates the NAME (so the hard stop cites the
    gate actually blocking now) without topping the budget up: the budget is per
    deadlock episode, not per gate."""
    cache["gate_grace_gate"] = gate
    if cache.get("gate_grace_grants", 0) >= GATE_GRACE_GRANTS:
        return cache
    cache["gate_grace_grants"] = cache.get("gate_grace_grants", 0) + 1
    cache["gate_grace_remaining"] = GATE_GRACE
    return cache


def clear_gate_grace(cache):
    """The checkpoint landed, so the episode is over. Clearing matters: stale
    budget left on the cache would silently widen a LATER ceiling in the same
    session by GATE_GRACE calls."""
    cache["gate_grace_remaining"] = 0
    cache["gate_grace_gate"] = None
    cache["gate_grace_grants"] = 0
    return cache


def reset_per_message_counters(cache):
    """Reset counters that track 'since last user message'."""
    cache["tool_calls_since_user"] = 0
    cache["agent_calls_since_user"] = 0
    cache["repeat_map"] = {}
    cache["consecutive_reads"] = 0
    cache["warnings_issued"] = 0
    cache["file_read_counts"] = {}
    cache["greps_since_write"] = 0
    cache["edit_targets"] = {}
    cache["agents_without_write"] = 0
    cache["last_write_time"] = time.time()
    cache["calls_since_write"] = 0
    cache["last_volume_reset"] = time.time()
    cache = clear_gate_grace(cache)
    return cache


def reset_subagent_counters_for_session(session_id):
    """Give this session's subagent actors the turn reset the main actor just
    got. Returns the actor keys that were reset.

    Scar (ASK-777, 2026-08-14): a subagent has exactly two reset paths on
    paper, and only one of them exists for it. `UserPromptSubmit` is delivered
    to the main actor alone, and a read-only subagent authors no commit, so its
    counter only ever climbs. The cache outlives the run, so a RESUMED subagent
    opened already at the ceiling and its first tool call was blocked; the run
    was freed only by a human deleting /tmp/claude-guard-*.json by hand.

    A new human message on the parent session is a new turn for every actor
    under that session, so the parent's event fans out to its subagents. This
    keeps the ceiling honest rather than loosening it:
      - Scoped to ONE session id. A runaway background subagent of some other
        session is not re-armed by this user's message (fails closed).
      - The trigger is still a HUMAN message. Nothing an agent can mint itself
        resets anything, so the ASK-4144 no-op class gains no new path here.
      - The main actor's cache is skipped: its own reset already ran, under its
        own lock, on the line above the call site.

    Deliberately NOT a cache age-out (option 3 on the ticket): ageing the cache
    would weaken the ceiling for the main actor too.
    """
    import glob
    prefix = f"{session_id}-agent-"
    pattern = cache_path(f"{glob.escape(prefix)}*")
    reset = []
    for path in sorted(glob.glob(pattern)):
        name = os.path.basename(path)
        actor_key = name[len("claude-guard-"):-len(".json")]
        if not is_subagent_actor(actor_key):
            continue
        # Each subagent owns its own lock; the parent never holds two at once.
        with locked_cache(actor_key) as cache:
            reset_per_message_counters(cache)
        reset.append(actor_key)
    return reset


AUTO_COMMIT_SUBJECT = "chore: update project files"  # the repo's 15-min auto-committer


def _head_commit_epoch():
    """Unix time of the most recent NON-auto commit, or None outside a repo /
    on error. The 15-minute auto-committer ships dirty files on a timer, not
    progress — counting it would quietly turn the ceiling into '50 calls per
    15 minutes'. Excluded by exact subject match."""
    import subprocess
    try:
        out = subprocess.run(
            ["git", "-C", os.environ.get("CLAUDE_PROJECT_DIR", "."),
             "log", "-1", "--format=%ct", "--fixed-strings",
             f"--grep={AUTO_COMMIT_SUBJECT}", "--invert-grep"],
            capture_output=True, text=True, timeout=3)
    except (subprocess.SubprocessError, OSError):
        return None
    stamp = out.stdout.strip()
    if out.returncode == 0 and stamp.isdigit():
        return int(stamp)
    return None


def reset_volume_if_committed(cache, head_epoch):
    """The commit-progress valve, PreToolUse side. A repo HEAD commit newer
    than the last volume reset means the run is shipping — zero the volume
    counters (gate lack-of-progress, not raw volume). Only consulted once the
    counter is near the ceiling, so the common path stays subprocess-free.
    Works even when PostToolUse delivery is missing (the dead-valve defect
    this issue closes).

    `head_epoch` is PASSED IN, not read here (sp-016776e6). This function now
    runs inside the cache lock, and _head_commit_epoch shells out to git with a
    3s cap — long enough that holding the lock across it could push a waiting
    hook past its own 5s timeout, at which point the runner discards its exit 2
    and the refusal is lost. The subprocess stays outside the region; only the
    comparison happens inside."""
    if cache.get("tool_calls_since_user", 0) < VOLUME_WARNING:
        return cache
    if head_epoch and head_epoch > cache.get("last_volume_reset", 0):
        cache["tool_calls_since_user"] = 0
        cache["agent_calls_since_user"] = 0
        cache["warnings_issued"] = 0
        cache["last_volume_reset"] = time.time()
        cache = clear_gate_grace(cache)
    return cache


def main():
    # Runtime guard (scar sp-28bf75a4): this is a Claude Code circuit breaker.
    # Foreign runtimes that load the kipi plugins via their own marketplace clone
    # (e.g. Codex through ~/.codex/.tmp/marketplaces/kipi) must NOT run it -- a
    # UserPromptSubmit block fired inside `codex exec` and killed an in-repo Codex
    # review. CLAUDECODE=1 is set only by the Claude Code runtime; absent it, no-op.
    if not os.environ.get("CLAUDECODE"):
        sys.exit(0)
    # Read hook input from stdin
    try:
        hook_input = json.load(sys.stdin)
    except (json.JSONDecodeError, EOFError):
        sys.exit(0)

    # Per-actor key: the main session and each spawned subagent get their own
    # counter file (see module docstring; evidence in guard-payload-dump.json).
    actor = actor_cache_key(hook_input)
    hook_event = hook_input.get("hook_event_name", "")

    # UserPromptSubmit: reset per-message counters, sweep stale caches, exit.
    # Only the main actor receives this event, so it fans the turn out to this
    # session's subagent actors too (ASK-777) — otherwise a read-only subagent,
    # which can never reach the commit reset either, is stuck at the ceiling
    # forever and a resumed one opens already blocked.
    if hook_event == "UserPromptSubmit":
        with locked_cache(actor) as cache:
            reset_per_message_counters(cache)
        # Sweep BEFORE the fan-out, never after: the fan-out rewrites each
        # cache it resets, which refreshes its mtime, and a TTL-expired
        # subagent cache swept afterwards would be resurrected instead of
        # deleted (caught by test_stale_caches_swept_on_user_prompt_submit).
        sweep_stale_caches()
        if not is_subagent_actor(actor):
            reset_subagent_counters_for_session(hook_input.get("session_id", "unknown"))
        sys.exit(0)

    tool_name = hook_input.get("tool_name", "")
    tool_input = hook_input.get("tool_input", {})

    # PostToolUse: a SUCCESSFUL edit is progress, not a spiral — clear that file's edit
    # counter so the PreToolUse edit-spiral check only fires on repeated FAILED edits (the
    # real spiral). A failed edit keeps counting. check_exact_retry still catches identical
    # retries regardless. Without this, 3 successful edits to one file in a turn falsely block.
    if hook_event == "PostToolUse":
        if tool_name == "Edit":
            resp = hook_input.get("tool_response")
            failed = (isinstance(resp, dict) and resp.get("error")) or (
                isinstance(resp, str) and resp.strip().lower().startswith(
                    ("error", "edit failed", "no match", "string not found")))
            if not failed:
                with locked_cache(actor) as cache:
                    cache.get("edit_targets", {}).pop(
                        tool_input.get("file_path", ""), None)
        # A SUCCESSFUL `git commit` is a durable check-in, so it resets the volume counter —
        # the same shape as the edit-spiral reset above (progress clears the counter). The
        # 50-call ceiling exists to catch a stuck/spinning run, NOT to punish a run that is
        # shipping tested, committed increments (the autonomous-PRD case). A run that grinds
        # 50 calls WITHOUT committing still gets stopped; one that commits keeps going. This
        # makes the guard gate lack-of-progress, not raw volume. (sr-staff call 2026-06-11.)
        elif tool_name == "Bash" and _is_successful_commit(
                tool_input.get("command", ""), hook_input.get("tool_response")):
            with locked_cache(actor) as cache:
                cache["tool_calls_since_user"] = 0
                cache["agent_calls_since_user"] = 0
                cache["warnings_issued"] = 0
                cache["last_volume_reset"] = time.time()
                clear_gate_grace(cache)
        # A commit REFUSED by a pre-commit gate is the other half of the valve.
        # It is not progress, so it must not reset the counter — but the gate's
        # precondition needs an Edit the ceiling blocks, so the run gets a bounded
        # budget to satisfy the gate and retry. See the grace block above (ASK-215).
        elif tool_name == "Bash":
            gate = _commit_gate_refusal(
                tool_input.get("command", ""), hook_input.get("tool_response"))
            if gate:
                with locked_cache(actor) as cache:
                    grant_gate_grace(cache, gate)
        sys.exit(0)

    # The commit probe shells out to git, so it runs BEFORE the lock is taken —
    # holding the cache lock across a 3s subprocess could push a waiting hook
    # past its own 5s timeout, and an overrun hook has its exit 2 discarded
    # (sp-016776e6; see the chokepoint comment above reset_volume_if_committed).
    #
    # The peek deciding whether to pay for the probe is an unlocked read. Being
    # wrong about it costs one wasted or one skipped probe on a single tool
    # call, never correctness: the authoritative count is re-read under the lock
    # on the very next line, and a missed reset lands on the following call.
    #
    # The probe is paid only while something it resets can still refuse (ASK-5487
    # review): with the volume ceiling off, fleet default or the 4 Points override,
    # every call past VOLUME_WARNING used to shell out to git for nothing. The agent
    # ceiling shares this reset, so a count at that ceiling still pays for it.
    head_epoch = None
    peek = load_cache(actor)
    if peek.get("tool_calls_since_user", 0) >= VOLUME_WARNING and (
            _volume_ceiling_active()
            or peek.get("agent_calls_since_user", 0) >= AGENT_CEILING):
        head_epoch = _head_commit_epoch()

    # Everything from here to process exit runs under this actor's lock, so the
    # load-mutate-save below is one critical section rather than a race. The
    # existing save_cache calls at each block/warn exit are unchanged; they now
    # simply happen while the lock is held.
    hold_actor_lock(actor)

    # Load cache, update counters from this invocation. The commit-progress
    # valve runs before the checks so a freshly-shipped commit lifts the
    # ceiling even when the PostToolUse event never arrived (wiring B).
    cache = load_cache(actor)
    cache = update_counters(tool_name, tool_input, cache)
    cache = reset_volume_if_committed(cache, head_epoch)

    # A triage from an earlier stuck refusal, if the detached call has landed.
    # One cheap open() on the common path (the file is absent almost always).
    # Consumed HERE rather than only on the next refusal: the point is to reach
    # the agent while it is still deciding, and waiting for another block would
    # deliver the advice after the decision it was meant to inform.
    pending_triage = take_pending_triage(actor)

    # --- Run checks in priority order ---

    # 1. Sensitive file blocking (highest priority)
    msg = check_sensitive_file(tool_name, tool_input)
    if msg:
        cache = uncount_blocked_attempt(cache, tool_name, tool_input)
        save_cache(actor, cache)
        block(msg, triage=pending_triage)

    # 2. Exact retry detection
    msg = check_exact_retry(tool_name, tool_input, cache)
    if msg:
        cache = uncount_blocked_attempt(cache, tool_name, tool_input)
        save_cache(actor, cache)
        block(msg, cache=cache, hook_input=hook_input,
              trigger="exact-retry", actor=actor, triage=pending_triage)

    # 3. Volume ceiling/warning — EXEMPT a git commit. A commit is the checkpoint the
    # ceiling is asking for; blocking it deadlocks the run (the PostToolUse commit-reset
    # can't fire if the commit never runs). Sensitive-file + exact-retry checks above still
    # apply to commits; only the volume ceiling is skipped.
    #
    # A volume WARNING is held, not emitted here. warn() exits 0, so emitting it
    # inline made checks 4-11 unreachable — for the whole grace budget, an agent
    # spiralling on the gate file got GATE_GRACE unchecked edit attempts and
    # never heard "your edit approach is wrong", then got a block that blamed the
    # gate (PR #27 review, finding 3). Held warnings are emitted at the end, or
    # carried into a later warning; a later BLOCK outranks them and wins.
    pending_warning = None

    def emit_warning(message):
        if pending_warning and message != pending_warning:
            message = pending_warning + "\n\n" + message
        if pending_triage and (FABLE_BANNER % pending_triage) != message:
            message = (FABLE_BANNER % pending_triage) + "\n\n" + message
        warn(message)

    if not _is_commit_command(tool_name, tool_input):
        result = check_volume(cache)
        if result:
            level, msg = result
            if level == "block":
                cache = uncount_blocked_attempt(cache, tool_name, tool_input)
                save_cache(actor, cache)
                block(msg, cache=cache, hook_input=hook_input,
                      trigger="volume-ceiling", actor=actor,
                      triage=pending_triage)
            pending_warning = msg

    # 4. Subagent ceiling
    msg = check_agent_ceiling(tool_name, cache)
    if msg:
        cache = uncount_blocked_attempt(cache, tool_name, tool_input)
        save_cache(actor, cache)
        block(msg, triage=pending_triage)

    # 5. MCP rate limit
    msg = check_mcp_rate(tool_name, cache)
    if msg:
        cache = uncount_blocked_attempt(cache, tool_name, tool_input)
        save_cache(actor, cache)
        block(msg, triage=pending_triage)

    # 6. Read spiral warning
    msg = check_read_spiral(tool_name, cache)
    if msg:
        save_cache(actor, cache)
        emit_warning(msg)

    # 7. File re-read warning
    msg = check_file_reread(tool_name, tool_input, cache)
    if msg:
        save_cache(actor, cache)
        emit_warning(msg)

    # 8. Grep drift warning
    msg = check_grep_drift(tool_name, cache)
    if msg:
        save_cache(actor, cache)
        emit_warning(msg)

    # 9. Edit spiral block
    msg = check_edit_spiral(tool_name, tool_input, cache)
    if msg:
        cache = uncount_blocked_attempt(cache, tool_name, tool_input)
        save_cache(actor, cache)
        block(msg, cache=cache, hook_input=hook_input,
              trigger="edit-spiral", actor=actor, triage=pending_triage)

    # 10. Agent no-output warning
    msg = check_agent_no_output(tool_name, cache)
    if msg:
        save_cache(actor, cache)
        emit_warning(msg)

    # 11. Time stall warning
    msg = check_time_stall(cache)
    if msg:
        save_cache(actor, cache)
        emit_warning(msg)

    # All clear. A triage that landed since the last call is delivered here —
    # the ordinary case, because the agent is usually working when it arrives.
    save_cache(actor, cache)
    if pending_triage:
        emit_warning(FABLE_BANNER % pending_triage)
    if pending_warning:
        warn(pending_warning)
    sys.exit(0)


if __name__ == "__main__":
    main()
