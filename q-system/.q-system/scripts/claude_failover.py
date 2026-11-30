#!/usr/bin/env python3
"""THE login failover for a `claude` run billed to a subscription login (ASK-6053).

Founder ruling RULE-2026-11-30-S: "Whenever one of them runs out, the other one should
be the one to run on as a backup." There are two logins on the machine: the default one
(~/.claude, CLAUDE_CONFIG_DIR unset) and the bots one (CLAUDE_CONFIG_DIR=~/.claude-bots).
Nothing is assigned to either.

WHAT IT DOES. A run that FAILED on a usage, session, weekly or rate limit is run once more,
the same argv, on the other login. A refusal, an empty answer, an auth error, a server
error, a timeout and a spawn error are NOT retried: none of them is per login, so the other
login would fail the same way and spend its usage doing it. Both limited returns the second
answer and says "both logins limited" on stderr.

WHY ONE MODULE. On origin/main the plan was spent from three doors (fleet_door's plan
branches, fleet-claude.sh's KIPI_FLEET_API_KEYS=0 branch, the shell workers' own =0
fallback) and five files that shelled `claude` themselves. A retry copied into each would
be eight retries to keep in step. Every one of them now calls `run()` here, or the shell
front end claude-failover.sh, and test_claude_login_failover_census.py fails on a new one
that does not. The API-key path (fleet_api_key.py) is not a login and is not routed here:
it has its own key-1 then key-2 failover.

WHY THESE WORDS. The live text, measured 2026-11-30 on the bots login: "You've hit your
weekly limit · resets Dec 1 at 1pm (America/Los_Angeles)". The consulting classifier read
it as nothing until "weekly limit" was added (ASK-6048), so the pattern is the one that
fixed that, and the text is read from stdout too: a text-mode run (no --output-format json)
prints the notice on stdout, not stderr (ASK-6050).

THE RECORD. One JSON row per run, appended by `_record` only (the single writer), naming the
login that answered as `default` or `bots`, never an account email. Path:
KIPI_CLAUDE_FAILOVER_LOG, else ~/.config/kipi/claude-failover.jsonl; under pytest the
default is os.devnull, so a test that forgets the seam never writes the live log.

  python3 claude_failover.py --caller NAME -- claude -p ...   (the shell front end)
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys

# ASK-6048 pattern, kept word for word so the two repos read a limit the same way.
LIMIT_TEXT = re.compile(
    r"session limit|usage limit|weekly limit|rate[ _-]?limit|hit your \w+ limit"
    r"|limit (?:has been )?reached|out of (?:usage|credits)", re.I)
HEAD = 300


def bots_dir():
    """The bots login's config dir. KIPI_BOTS_CONFIG_DIR is the test seam."""
    return os.path.expanduser(os.environ.get("KIPI_BOTS_CONFIG_DIR") or "~/.claude-bots")


def login_name(env):
    """'bots' when `env` points the CLI at the bots login, else 'default'."""
    cfg = (env or {}).get("CLAUDE_CONFIG_DIR")
    if cfg and os.path.realpath(os.path.expanduser(cfg)) == os.path.realpath(bots_dir()):
        return "bots"
    return "default"


def other_login_env(env):
    """`env` pointed at the other login, or None when that login is not on this machine."""
    alt = dict(env)
    if login_name(env) == "bots":
        alt.pop("CLAUDE_CONFIG_DIR", None)
        return alt
    if not os.path.isdir(bots_dir()):
        return None
    alt["CLAUDE_CONFIG_DIR"] = bots_dir()
    return alt


def _text(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value or ""


def said(proc):
    """(failed, api_error_status, text): what a finished run reported about itself."""
    # getattr: a test's fake run may carry only the fields its caller reads.
    out, err = _text(getattr(proc, "stdout", None)), _text(getattr(proc, "stderr", None))
    failed = getattr(proc, "returncode", 0) != 0
    status, head = None, out[:HEAD]
    try:
        payload = json.loads(out)
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        # --output-format json: an is_error turn can exit 0, and the API status rides here.
        failed = failed or bool(payload.get("is_error"))
        status = payload.get("api_error_status")
        head = str(payload.get("result") or "")[:HEAD]
    return failed, status, head + " " + err[-HEAD:]


def is_limit(proc):
    """True when a FAILED run hit a usage, session, weekly or rate limit.

    Only a failed run: an answer that exits 0 and mentions "rate limit" in its text is an
    answer, and a stderr warning ("approaching usage limit") on a success is not a limit.
    """
    if proc is None:
        return False
    failed, status, text = said(proc)
    return failed and (status == 429 or bool(LIMIT_TEXT.search(text)))


def log_path():
    explicit = os.environ.get("KIPI_CLAUDE_FAILOVER_LOG")
    if explicit:
        return explicit
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return os.devnull
    return os.path.expanduser("~/.config/kipi/claude-failover.jsonl")


def _record(row):
    """The one writer of the failover log. A log that cannot be written never fails a run."""
    row = {"at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
           **row}
    path = log_path()
    try:
        if path != os.devnull:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
    except OSError as exc:
        sys.stderr.write("claude_failover: could not record (%s)\n" % exc)


def run(cmd, *, caller, spawn=None, env=None, announce=True, **kw):
    """`subprocess.run(cmd, **kw)` on the plan, with the login failover.

    `spawn` replaces subprocess.run for a caller with its own spawn (fleet_door's process
    group). `env` is the child env, default os.environ; ANTHROPIC_API_KEY is always
    stripped, because this is the plan path and a key in the env would bill the API.
    `check=True` is applied to the FINAL answer, so a limited first run reaches the retry
    instead of raising. Without captured output there is nothing to classify, and the run
    is returned as is (no retry): the safe side, since a retry spends usage.
    TimeoutExpired and OSError propagate unchanged. `announce=False` keeps the
    both-limited notice off stderr (the shell front end; the row still records it).
    """
    spawn = spawn or subprocess.run
    check = kw.pop("check", False)
    env = {k: v for k, v in (os.environ if env is None else env).items()
           if k != "ANTHROPIC_API_KEY"}
    first = spawn(list(cmd), env=env, **kw)
    row = {"caller": caller, "login": login_name(env), "rc": getattr(first, "returncode", None)}
    final = first
    if is_limit(first):
        alt = other_login_env(env)
        if alt is None:
            row.update(limited=[login_name(env)], failover="no other login")
        else:
            second = spawn(list(cmd), env=alt, **kw)
            row.update(login=login_name(alt), failover_from=login_name(env),
                       rc=getattr(second, "returncode", None), limited=[login_name(env)])
            final = second
            if is_limit(second):
                row["limited"].append(login_name(alt))
                row["failover"] = "exhausted"
                if announce:
                    sys.stderr.write("claude_failover: %s: both logins limited\n" % caller)
    _record(row)
    if check and getattr(final, "returncode", 0):
        raise subprocess.CalledProcessError(final.returncode, list(cmd),
                                            final.stdout, final.stderr)
    return final


def runner(caller, spawn=None):
    """run() as a subprocess.run drop-in (lean_call.run(runner=), run_model(run=))."""
    def _run(cmd, **kw):
        return run(cmd, caller=caller, spawn=spawn, **kw)
    _run.claude_failover = caller
    return _run


def main(argv=None):
    """Shell front end. stdin is closed on both attempts: every shell site on origin/main
    passes the prompt as an argument and `</dev/null`, and reading an inherited pipe that
    never closes would hang the worker. Output is buffered and printed once, from the login
    that answered, so a limit notice never lands in front of the real answer."""
    ap = argparse.ArgumentParser(prog="claude_failover")
    ap.add_argument("--caller", required=True)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)
    cmd = args.cmd[1:] if args.cmd[:1] == ["--"] else args.cmd
    if not cmd:
        ap.error("no command after --")
    try:
        # announce=False: the worker reads a `2>&1` capture holding ONLY the limit line as
        # an outage (env-failure-lib.sh); one line of ours after it charged the issue an
        # attempt for the machine's outage (test-worker-env-halt.sh, ASK-6053 round 1).
        proc = run(cmd, caller=args.caller, capture_output=True, stdin=subprocess.DEVNULL,
                   announce=False)
    except OSError as exc:
        sys.stderr.write("claude_failover: %s could not run: %s\n" % (args.caller, exc))
        return 127
    sys.stdout.buffer.write(proc.stdout or b"")
    sys.stderr.buffer.write(proc.stderr or b"")
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
