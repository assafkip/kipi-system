#!/usr/bin/env python3
"""THE login failover for a `claude` run billed to a subscription login (ASK-6053).

Founder ruling RULE-2026-11-30-S: "Whenever one of them runs out, the other one should
be the one to run on as a backup." There are two logins on the machine: the default one
(~/.claude, CLAUDE_CONFIG_DIR unset) and the bots one (CLAUDE_CONFIG_DIR=~/.claude-bots).
Nothing is assigned to either.

TWO MOVES, BY WHAT A REPLAY COSTS.
  STICKY (every caller). A run that hit a limit marks its login limited in the state file;
      for MARK_TTL the next run on that login starts on the other one instead. This is
      what the shell doors get: the worker's agent commits, posts to Linear and opens a
      PR, so a second run of the same prompt could repeat permanent writes (PR #963 round
      1, major 2). The limited run's bytes go back untouched, so the worker's own outage
      halt (env-failure-lib.sh) still sees the bare limit line and charges no attempt.
  REPLAY (run(), the Python one-shot callers: judges, triage, evals; replay=True). The
      same argv runs once more on the other login, inside the caller's own timeout. Its
      answer is used only when it SUCCEEDED; otherwise the first run's limit output is
      returned, so a second login failing for another reason never hides the limit (round
      1, major 3).
A refusal, an empty answer, an auth error, a server error, a timeout and a spawn error are
not limits: none of them is per login.

WHAT IS A LIMIT. A failed run whose text matches LIMIT_TEXT or carries api_error_status
429, OR a run that exited 0 whose WHOLE output is the limit notice. The second shape is the
one measured on 2026-08-15 (ASK-873, linear-worker.sh: every `claude -p` printed the
weekly-limit line and exited 0); the whole-output rule is env-failure-lib.sh's, so an answer
that merely mentions "rate limit" is still an answer. The live text, measured 2026-11-30:
"You've hit your weekly limit · resets Dec 1 at 1pm (America/Los_Angeles)" (ASK-6048).

WHY ONE MODULE. On origin/main the plan was spent from three doors (fleet_door's plan
branches, fleet-claude.sh's KIPI_FLEET_API_KEYS=0 branch, the shell workers' =0 fallback)
and five files that shelled `claude` themselves. test_claude_login_failover_census.py fails
on a new one that does not come here. The API-key path (fleet_api_key.py) is not a login.

THE RECORD AND THE STATE. `_record` is the one writer of the log (one row per run, login
named `default` or `bots`, never an email); `_mark` is the one writer of the state. Neither
is written when the binary is a stub under a temp dir (a test, shell or Python) or under
pytest without the explicit seams KIPI_CLAUDE_FAILOVER_LOG / KIPI_CLAUDE_LOGIN_STATE.

  python3 claude_failover.py --caller NAME [--replay] -- claude -p ...   (shell front end)
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

# ASK-6048 pattern, kept word for word so the two repos read a limit the same way.
LIMIT_TEXT = re.compile(
    r"session limit|usage limit|weekly limit|rate[ _-]?limit|hit your \w+ limit"
    r"|limit (?:has been )?reached|out of (?:usage|credits)", re.I)
HEAD = 300
# An exit-0 run is limited only when EVERY line is the CLI's own sentence, anchored from
# its first word, as env-failure-lib.sh's ENV_LINE_RE reads it. Unanchored, the answer
# "Done. The client retries on a rate limit." read as a limit (round 2 test).
NOTICE_LINE = re.compile(
    r"^\s{0,3}((you've |you have )?hit your (weekly|usage|session|\d{1,3}-hour) limit"
    r"|(claude ai )?usage limit reached)\b.{0,160}$", re.I)
NOTICE_MAX = 400
# How long a limit mark sends runs to the other login. An expired mark costs one fast
# limited call to re-learn it; a long one would keep a recovered login idle.
MARK_TTL = 3600
KEEP = 4096


def bots_dir():
    """The bots login's config dir. KIPI_BOTS_CONFIG_DIR is the test seam."""
    return os.path.expanduser(os.environ.get("KIPI_BOTS_CONFIG_DIR") or "~/.claude-bots")


def default_dir():
    """The default login's config dir. KIPI_DEFAULT_CONFIG_DIR is the test seam."""
    return os.path.expanduser(os.environ.get("KIPI_DEFAULT_CONFIG_DIR") or "~/.claude")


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
        if not os.path.isdir(default_dir()):
            return None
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
    """(failed, api_error_status, text, whole): what a finished run reported about itself.
    `whole` is everything it printed, for the exit-0 whole-output rule."""
    # getattr: a test's fake run may carry only the fields its caller reads.
    out, err = _text(getattr(proc, "stdout", None)), _text(getattr(proc, "stderr", None))
    failed = getattr(proc, "returncode", 0) != 0
    status, head, whole = None, out[:HEAD], (out + "\n" + err).strip()
    try:
        payload = json.loads(out)
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        # --output-format json: an is_error turn can exit 0, and the API status rides here.
        failed = failed or bool(payload.get("is_error"))
        status = payload.get("api_error_status")
        head = str(payload.get("result") or "")[:HEAD]
        whole = (head + "\n" + err).strip()
    return failed, status, head + " " + err[-HEAD:], whole


def is_limit(proc):
    """True when a run hit a usage, session, weekly or rate limit (see WHAT IS A LIMIT)."""
    if proc is None:
        return False
    failed, status, text, whole = said(proc)
    if failed:
        return status == 429 or bool(LIMIT_TEXT.search(text))
    lines = [ln for ln in whole.splitlines() if ln.strip()]
    return (bool(lines) and len(whole) <= NOTICE_MAX
            and all(NOTICE_LINE.match(ln) for ln in lines))


def _failed(proc):
    return said(proc)[0] or is_limit(proc)


# ---------------------------------------------------------------- live files ----
_TEMP_ROOTS = tuple(os.path.realpath(p) for p in
                    {tempfile.gettempdir(), "/tmp", "/private/tmp", "/var/folders",
                     "/private/var/folders"})


def _stub(cmd):
    """A binary under a temp dir is a test's stub: its runs never touch the live files."""
    found = shutil.which(cmd[0]) if cmd else None
    return bool(found) and os.path.realpath(found).startswith(_TEMP_ROOTS)


def _live_path(var, default, cmd):
    explicit = os.environ.get(var)
    if explicit:
        return explicit
    if os.environ.get("PYTEST_CURRENT_TEST") or _stub(cmd):
        return None
    return os.path.expanduser(default)


def _record(row, cmd):
    """The one writer of the failover log. A log that cannot be written never fails a run."""
    path = _live_path("KIPI_CLAUDE_FAILOVER_LOG", "~/.config/kipi/claude-failover.jsonl", cmd)
    if not path:
        return
    row = {"at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
           **row}
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
    except OSError as exc:
        sys.stderr.write("claude_failover: could not record (%s)\n" % exc)


def _state_path(cmd):
    return _live_path("KIPI_CLAUDE_LOGIN_STATE", "~/.config/kipi/claude-login-state.json", cmd)


@contextlib.contextmanager
def _locked_state(cmd):
    """(state dict, path) under an exclusive lock; the caller's edits are written back."""
    path = _state_path(cmd)
    if not path:
        yield {}
        return
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            with open(path, encoding="utf-8") as fh:
                state = json.load(fh)
        except (OSError, ValueError):
            state = {}
        before = json.dumps(state, sort_keys=True)
        yield state
        if json.dumps(state, sort_keys=True) != before:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(state, fh, sort_keys=True)
            os.replace(tmp, path)


def _marked(state, login, now):
    return now - float((state.get("limited") or {}).get(login, 0)) < MARK_TTL


def _mark(login, cmd, now=None):
    """The one writer of the state: `login` hit a limit now."""
    try:
        with _locked_state(cmd) as state:
            state.setdefault("limited", {})[login] = now or time.time()
    except OSError as exc:
        sys.stderr.write("claude_failover: could not mark %s (%s)\n" % (login, exc))


def start_env(env, cmd):
    """The env to START on: the other login while this one carries a fresh limit mark and
    the other does not. Both marked, or no other login: the caller's own."""
    alt = other_login_env(env)
    if alt is None:
        return env
    try:
        with _locked_state(cmd) as state:
            now = time.time()
            if _marked(state, login_name(env), now) and not _marked(state, login_name(alt), now):
                return alt
    except OSError:
        pass
    return env


def _say(caller, line, announce):
    if announce:
        sys.stderr.write("claude_failover: %s: %s\n" % (caller, line))


# ------------------------------------------------------------------- python ----
def run(cmd, *, caller, spawn=None, env=None, announce=True, replay=True, **kw):
    """`subprocess.run(cmd, **kw)` on the plan, with the login failover.

    `spawn` replaces subprocess.run (fleet_door's process group). `env` defaults to
    os.environ; ANTHROPIC_API_KEY is always stripped (this is the plan path). `check=True`
    is applied to the answer returned. The replay runs inside what is left of `timeout=`,
    so the caller's bound holds (round 1, minor). Without captured output there is nothing
    to classify: no mark, no replay. TimeoutExpired and OSError propagate unchanged.
    `announce=False` keeps this module's lines off stderr.
    """
    cmd = list(cmd)
    spawn = spawn or subprocess.run
    check = kw.pop("check", False)
    env = {k: v for k, v in (os.environ if env is None else env).items()
           if k != "ANTHROPIC_API_KEY"}
    env = start_env(env, cmd)
    started = time.monotonic()
    first = spawn(cmd, env=env, **kw)
    row = {"caller": caller, "login": login_name(env), "rc": getattr(first, "returncode", None)}
    final = first
    if is_limit(first):
        _mark(login_name(env), cmd)
        row["limited"] = [login_name(env)]
        alt = other_login_env(env)
        left = None if kw.get("timeout") is None else kw["timeout"] - (time.monotonic() - started)
        if alt is None:
            row["failover"] = "no other login"
        elif not replay:
            row["failover"] = "next run"
            _say(caller, "%s login limited; the next run starts on %s"
                 % (login_name(env), login_name(alt)), announce)
        elif left is not None and left < 1:
            row["failover"] = "no time left"
        else:
            second = spawn(cmd, env=alt, **{**kw, **({"timeout": left} if left else {})})
            row.update(failover_from=login_name(env), retry_login=login_name(alt),
                       retry_rc=getattr(second, "returncode", None))
            if is_limit(second):
                _mark(login_name(alt), cmd)
                row["limited"].append(login_name(alt))
                row["failover"] = "exhausted"
                _say(caller, "both logins limited", announce)
            elif _failed(second):
                row["failover"] = "retry failed, limit kept"
                _say(caller, "%s login limited; %s failed too, returning the limit"
                     % (login_name(env), login_name(alt)), announce)
            else:
                final = second
                row.update(login=login_name(alt), rc=row["retry_rc"])
                _say(caller, "%s login limited; answered on %s"
                     % (login_name(env), login_name(alt)), announce)
    _record(row, cmd)
    if check and getattr(final, "returncode", 0):
        raise subprocess.CalledProcessError(final.returncode, cmd, final.stdout, final.stderr)
    return final


def runner(caller, spawn=None):
    """run() as a subprocess.run drop-in (lean_call.run(runner=), run_model(run=))."""
    def _run(cmd, **kw):
        return run(cmd, caller=caller, spawn=spawn, **kw)
    _run.claude_failover = caller
    return _run


# -------------------------------------------------------------------- shell ----
def _pump(src, dst, keep_tail, out):
    kept = bytearray()
    for chunk in iter(lambda: src.read1(KEEP), b""):
        dst.write(chunk)
        dst.flush()
        kept += chunk
        if len(kept) > 2 * KEEP:
            kept = kept[-KEEP:] if keep_tail else kept[:KEEP]
    out.append(bytes(kept[-KEEP:] if keep_tail else kept[:KEEP]))


def stream(cmd, *, env):
    """Run `cmd`, passing its stdout and stderr through AS THEY COME, and return a
    CompletedProcess holding the stdout head and stderr tail for classification.

    why streaming (round 1, major 4): the first front end buffered and wrote at exit, so a
    run SIGTERMed by the worker's run_bounded left zero bytes in its log and RUN_OUT_FILE.
    """
    proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    outs, errs = [], []
    threads = [threading.Thread(target=_pump, args=(proc.stdout, sys.stdout.buffer, False, outs)),
               threading.Thread(target=_pump, args=(proc.stderr, sys.stderr.buffer, True, errs))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    rc = proc.wait()
    return subprocess.CompletedProcess(cmd, rc, outs[0] if outs else b"", errs[0] if errs else b"")


def main(argv=None):
    """Shell front end: sticky only unless --replay. stdin is closed (every shell site
    passes the prompt as an argument and `</dev/null`). Nothing of this module's own is
    printed: the worker reads a `2>&1` capture holding ONLY the limit line as an outage,
    and one extra line charged the issue an attempt (test-worker-env-halt.sh)."""
    ap = argparse.ArgumentParser(prog="claude_failover")
    ap.add_argument("--caller", required=True)
    ap.add_argument("--replay", action="store_true",
                    help="re-run on the other login; only for a run with no side effects")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)
    cmd = args.cmd[1:] if args.cmd[:1] == ["--"] else args.cmd
    if not cmd:
        ap.error("no command after --")
    try:
        if args.replay:
            proc = run(cmd, caller=args.caller, capture_output=True,
                       stdin=subprocess.DEVNULL, announce=False)
            sys.stdout.buffer.write(proc.stdout or b"")
            sys.stderr.buffer.write(proc.stderr or b"")
            return proc.returncode
        env = start_env({k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}, cmd)
        proc = stream(cmd, env=env)
    except OSError as exc:
        sys.stderr.write("claude_failover: %s could not run: %s\n" % (args.caller, exc))
        return 127
    row = {"caller": args.caller, "login": login_name(env), "rc": proc.returncode}
    if is_limit(proc):
        _mark(login_name(env), cmd)
        row.update(limited=[login_name(env)], failover="next run")
    _record(row, cmd)
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
