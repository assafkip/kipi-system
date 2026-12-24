#!/usr/bin/env python3
"""THE account failover for a `claude` run billed to a subscription login (ASK-6053).

Founder ruling RULE-2026-11-30-S: "Whenever one of them runs out, the other one should
be the one to run on as a backup."

THE ACCOUNTS. An ordered list of CLAUDE_CONFIG_DIRs in q-system/.q-system/config/
claude-accounts.json ({"accounts": [...]}, KIPI_CLAUDE_ACCOUNTS for another file), the SAME
shape and the SAME switch rule as the consulting writer (PR #667, writer-accounts.json), so
the skeleton and that instance do not keep two failover rules. A dir that does not exist is
skipped. ~/.claude runs with CLAUDE_CONFIG_DIR UNSET: live 2026-11-30 the same login named
by the variable answered "OAuth session expired" (PR #667).

WHAT MOVES A RUN (PR #667's rule): the run FAILED and the failure is THIS account's usage or
login: api_error_status 401/403/429, or the text names a usage/session/weekly/rate limit, a
missing or expired login. Never a timeout, a spawn error, a 5xx/overloaded or a 400: the
next account fails those the same way. One addition, measured here: a run that exits 0 and
whose EVERY line is the CLI's own limit notice (ASK-873, 2026-08-15) is out too.

THREE DIFFERENCES FROM PR #667, each from a scar in this repo:
  1. The walk starts on the CALLER's login, then follows the list. Nothing in the fleet is
     assigned to an account; starting every fleet call on the list's head would move all
     billing at merge.
  2. A move needs may_switch: the run can call no tool (`--tools ""`), or the next account
     registers every hook the current one does. A config dir is the user settings layer;
     measured, ~/.claude-bots carried 1 hook entry to ~/.claude's 37, so a move ran the
     unattended worker with destructive-op-deny and linear_gate off (PR #963 round 2 BLOCK).
  3. Agentic doors never replay. The shell front end (worker, reviewer, heartbeat,
     fleet-claude.sh) runs once, streams its bytes untouched and MARKS the account; the
     next run starts past it (MARK_TTL). Its agent commits, posts to Linear and opens PRs,
     so a replay repeats permanent writes (round 1 major 2). Python one-shot callers
     (run()) do walk the list inside the caller's own timeout; when no account answers,
     the FIRST run's output comes back, so the outage evidence is never replaced by an
     unrelated later failure (round 1 major 3).

THE RECORD AND THE STATE. `_record` writes one row per run naming accounts by label
(`default`, `bots`, `routines`: the dir name), never an email or a path; `_mark` is the one
writer of the state. Neither is written for a stub binary under a temp dir or under pytest
without the explicit seams KIPI_CLAUDE_FAILOVER_LOG / KIPI_CLAUDE_LOGIN_STATE.

  python3 claude_failover.py --caller NAME -- claude -p ...   (shell front end)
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
import signal
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ACCOUNTS_PATH = os.path.join(os.path.dirname(HERE), "config", "claude-accounts.json")

# The shared account-move rule lives in kipi-core's voiceloop, which chief already
# loads at runtime. One predicate and one order for both consumers.
_KIPI_CORE = os.path.abspath(os.path.join(HERE, "..", "..", "..", "plugins", "kipi-core"))
if os.path.isdir(_KIPI_CORE) and _KIPI_CORE not in sys.path:
    sys.path.insert(0, _KIPI_CORE)
from voiceloop import claude_accounts  # noqa: E402

# PR #667's account rule, word for word, now in the shared module.
ACCOUNT_STATUSES = claude_accounts.ACCOUNT_STATUSES
ACCOUNT_TEXT = claude_accounts.ACCOUNT_TEXT
HEAD = claude_accounts.HEAD
# The exit-0 addition: every line is the CLI's own sentence, anchored from its first word
# like env-failure-lib.sh's ENV_LINE_RE. Unanchored, "Done. The client retries on a rate
# limit." read as a limit.
NOTICE_LINE = claude_accounts.NOTICE_LINE
NOTICE_MAX = claude_accounts.NOTICE_MAX
# How long a mark sends runs past an account. Expiry costs one fast refused call.
MARK_TTL = 3600
KEEP = 4096


# ----------------------------------------------------------------- accounts ----
def default_dir():
    """The interactive login's dir. KIPI_DEFAULT_CONFIG_DIR is the test seam."""
    return claude_accounts.default_dir()


def accounts(path=None):
    """The listed account dirs that exist, in order. An unreadable file is no list."""
    return claude_accounts.accounts(path, default=ACCOUNTS_PATH)


def _same(a, b):
    return os.path.realpath(a) == os.path.realpath(b)


def same_account(a, b):
    """Whether two config dirs / envs are the same claude.ai account."""
    return claude_accounts.same_account(a, b)


def account_of(env):
    """The config dir `env` runs on: CLAUDE_CONFIG_DIR, else the interactive login."""
    cfg = (env or {}).get("CLAUDE_CONFIG_DIR")
    return os.path.expanduser(cfg) if cfg else default_dir()


def label(account):
    """`default`, or the dir's name without `.claude-`: a name, never a path or email."""
    if _same(account, default_dir()):
        return "default"
    name = os.path.basename(os.path.normpath(account)).lstrip(".")
    return name[len("claude-"):] if name.startswith("claude-") else name


def env_for(account, env):
    """`env` on `account`. The interactive login runs with the variable unset (PR #667)."""
    out = claude_accounts.normalize_env(env)
    if _same(account, default_dir()):
        out.pop("CLAUDE_CONFIG_DIR", None)
    else:
        out["CLAUDE_CONFIG_DIR"] = account
    return out


def walk(env):
    """The caller's account first, then every listed account not yet in the walk.

    One identity is one step: two config dirs logged into the same claude.ai
    account are never both attempted.
    """
    order = [account_of(env)]
    for a in accounts():
        if not any(same_account(a, b) for b in order):
            order.append(a)
    return order


# --------------------------------------------------------------------- gate ----
# A command that runs a file inside a plugin tree, in the three spellings the logins
# use: ${CLAUDE_PLUGIN_ROOT}/<rel> (the plugin's own hooks.json), the marketplace clone
# .../plugins/marketplaces/<mkt>/plugins/<name>/<rel> and the install cache
# .../plugins/cache/<mkt>/<name>/<version>/<rel> (explicit settings.json lines).
_ROOT_REF = re.compile(r"""\$\{?CLAUDE_PLUGIN_ROOT\}?/([^\s"';|&]+)""")
_TREE_REF = re.compile(
    r"""plugins/(?:marketplaces/([^/\s"']+)/plugins/([^/\s"']+)"""
    r"""|cache/([^/\s"']+)/([^/\s"']+)/[^/\s"']+)/([^\s"';|&]+)""")


def _unpin(command):
    """hook_pin.unpin beside this file, or the command unchanged when it is absent."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hook_pin.py")
    if not os.path.isfile(path):
        return command
    import importlib.util
    spec = importlib.util.spec_from_file_location("hook_pin", path)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception:
        return command
    return mod.unpin(command)


def _gate_id(command, plugin=None):
    """What a hook IS for parity: `plugin:<name>@<mkt>/<rel>` when the command runs one
    file inside a plugin tree, else the command text unchanged.

    ASK-6125 follow-on, 2026-12-15: after --mirror-logins, --parity still read "default
    lacks 1 gate hook(s) of bots". The backup wires new-view-gate.py as an explicit
    `test ! -f <marketplace path> || python3 <marketplace path>`; the default runs the
    same file through kipi-core's hooks.json as `python3 "${CLAUDE_PLUGIN_ROOT}/hooks/
    new-view-gate.py"`, from the versioned cache. Command text, and even the resolved
    absolute path, differ for one gate, so the key is the plugin and the file's path
    inside it: version, clone-vs-cache and the `test ! -f` guard drop out. A command
    naming two different plugin files stays its raw text, never a guess at which one.
    """
    # A hook pinned to the dispatch copy (ASK-7106) is the same gate as the instance
    # form it inverts to. Without this, repinning three user hooks in the default left
    # the backups' old spellings unmatched and --parity red (measured 2026-12-16).
    command = _unpin(command)
    refs = set()
    if plugin:
        refs.update("plugin:%s/%s" % (plugin, rel) for rel in _ROOT_REF.findall(command))
    for mkt, name, cmkt, cname, rel in _TREE_REF.findall(command):
        refs.add("plugin:%s@%s/%s" % (name or cname, mkt or cmkt, rel))
    return refs.pop() if len(refs) == 1 else command


def _commands(hooks_obj):
    """Every command string in a `hooks` mapping ({event: [{hooks: [...]}]})."""
    found = []
    for groups in (hooks_obj or {}).values():
        for group in groups or []:
            for hook in (group or {}).get("hooks") or []:
                if isinstance(hook, dict) and hook.get("command"):
                    found.append(hook["command"])
    return found


def _plugin_hooks(config_dir, enabled):
    """Gate ids of every plugin `enabled` (the login's enabledPlugins) turns on.

    Only a value of exactly true counts, and only the plugin's user-scope install in THIS
    login's plugins/installed_plugins.json: the user layer is what a login carries to
    any repo, and a project-scope install is the project's, common to every login. An
    enabled plugin whose hooks we cannot read raises, so _hooks returns None: a SOURCE
    login with an invisible gate would otherwise "lack nothing" (the ASK-6072 rule).
    A readable install with no hooks/hooks.json is a plugin with no hooks, a fact.
    """
    on = [k for k, v in (enabled or {}).items() if v is True]
    if not on:
        return set()
    with open(os.path.join(config_dir, "plugins", "installed_plugins.json"),
              encoding="utf-8") as fh:
        installed = json.load(fh)["plugins"]
    found = set()
    for key in on:
        root = next(e["installPath"] for e in installed[key] if e.get("scope") == "user")
        if not os.path.isdir(root):
            raise OSError("plugin %s: install dir missing" % key)
        manifest = os.path.join(root, ".claude-plugin", "plugin.json")
        if os.path.isfile(manifest):
            with open(manifest, encoding="utf-8") as fh:
                if json.load(fh).get("hooks") is not None:
                    # A manifest-declared hooks file or inline block: a shape this read
                    # does not follow, so unknown, never "none".
                    raise ValueError("plugin %s: manifest declares hooks" % key)
        path = os.path.join(root, "hooks", "hooks.json")
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as fh:
            body = json.load(fh)
        found.update(_gate_id(c, key) for c in _commands(body["hooks"]))
    return found


def _hooks(config_dir):
    """Every gate an account runs from its user layer: each hook command in its
    settings.json plus each hook of a plugin its enabledPlugins turns on, keyed by
    _gate_id. None when any of it cannot be read.

    None, not an empty set (PR #963 round 3 nit, ASK-6072): an empty set for an unreadable
    SOURCE made `src - dst` empty, so a login whose gates we could not see "lacked
    nothing" and the switch was allowed. Unknown is not "no hooks"; the caller refuses.
    """
    try:
        with open(os.path.join(config_dir, "settings.json"), encoding="utf-8") as fh:
            settings = json.load(fh)
        found = {_gate_id(c) for c in _commands(settings.get("hooks"))}
        found |= _plugin_hooks(config_dir, settings.get("enabledPlugins"))
    except (OSError, ValueError, AttributeError, TypeError, KeyError, StopIteration):
        # AttributeError/TypeError: valid JSON of the wrong shape (a list, a string
        # under "hooks") is as unreadable as broken JSON, and used to raise here.
        # KeyError/StopIteration: an enabled plugin with no user-scope install record.
        return None
    return found


def _unknown_part(config_dir):
    """Which read made _hooks None: the settings file itself, or an enabled plugin's
    hooks. Named apart so a red parity line points at the file to fix."""
    try:
        with open(os.path.join(config_dir, "settings.json"), encoding="utf-8") as fh:
            settings = json.load(fh)
        _commands(settings.get("hooks"))
    except (OSError, ValueError, AttributeError, TypeError):
        return "settings.json"
    return "enabled plugin hooks"


def tool_less(cmd):
    """`--tools ""`: the run can call no tool, so no gate hook has anything to gate."""
    return any(a == "--tools" and b == "" for a, b in zip(cmd, cmd[1:]))


def _agent_named(cmd):
    """The X of `--agent X` / `--agent=X` in a claude command, else None."""
    for a, b in zip(cmd, list(cmd[1:]) + [None]):
        if a == "--agent":
            return b
        if isinstance(a, str) and a.startswith("--agent="):
            return a.split("=", 1)[1]
    return None


def _user_agents(config_dir):
    """Names of the user agents a login carries: each agents/*.md file stem and the
    `name:` in its frontmatter (the CLI resolves --agent by that name)."""
    d = os.path.join(config_dir, "agents")
    try:
        files = [n for n in os.listdir(d) if n.endswith(".md") and not n.startswith(".")]
    except OSError:
        return set()
    names = set()
    for n in files:
        names.add(n[:-3])
        try:
            with open(os.path.join(d, n), encoding="utf-8", errors="replace") as fh:
                head = fh.read(4096).splitlines()
        except OSError:
            continue
        if head and head[0].strip() == "---":
            for line in head[1:]:
                if line.strip() == "---":
                    break
                if line.startswith("name:"):
                    names.add(line.split(":", 1)[1].strip().strip("\"'"))
    return names


def may_switch(cmd, src, dst):
    """None when `cmd` may move from account `src` to `dst`, else why not (difference 2)."""
    # ASK-7398: checked before tool_less, because a tool-less run still needs its agent.
    # The reply lane's `--agent ryan` failed with rc 1 on ~/.claude-routines, which had
    # no agents/, while parity read only hooks and called the move safe. Refused only
    # when the source carries the agent: one from a project or plugin dir is not a
    # user-layer difference between the two logins.
    agent = _agent_named(cmd)
    if agent and agent in _user_agents(src) and agent not in _user_agents(dst):
        return "%s lacks agent %s of %s" % (label(dst), agent, label(src))
    if tool_less(cmd):
        return None
    have, want = _hooks(dst), _hooks(src)
    for side, hooks in ((src, want), (dst, have)):
        if hooks is None:
            return "cannot read %s %s, so its gate hooks are unknown" % (
                label(side), _unknown_part(side))
    missing = want - have
    if missing:
        return "%s lacks %d gate hook(s) of %s" % (label(dst), len(missing), label(src))
    return None


def parity(default=None, listed=None):
    """Every reason a tool-using run could not fail over between two logins; [] when none.

    The enforcer for ASK-6072: RULE-2026-11-30-S holds only while this is empty. Built on
    _hooks and the same wording as may_switch, the one gate it predicts, so the check and
    the gate cannot disagree about what a hook is.

    Every ORDERED PAIR, not default -> backup only (PR #968 round 1): the walk starts on
    the caller's login, so a backup with an extra hook is a source the gate refuses to
    leave. No backup at all is red too: that is the state the rule most plainly breaks,
    and the first version printed nothing and exited 0 there.
    """
    default = default or default_dir()
    logins = [default] + [a for a in (accounts() if listed is None else listed)
                          if not _same(a, default)]
    if len(logins) < 2:
        return ["no backup login listed in claude-accounts.json exists on this machine"]
    hooks = [(label(a), _hooks(a)) for a in logins]
    # Named on the login at fault (round 1: an unreadable default was blamed on every
    # backup), and missing told apart from corrupt (round 2: both read "unreadable").
    problems = ["%s: %s %s" % (n, _unknown_part(a), "missing" if not os.path.isfile(
        os.path.join(a, "settings.json")) else "unreadable")
        for a, (n, h) in zip(logins, hooks) if h is None]
    # Pairs by POSITION, not label (round 2 nit): two dirs sharing a basename share a
    # label and were never compared.
    for i, (src, want) in enumerate(hooks):
        for j, (dst, have) in enumerate(hooks):
            if i != j and want is not None and have is not None and want - have:
                problems.append("%s lacks %d gate hook(s) of %s" % (dst, len(want - have), src))
    # ASK-7398 review round 1: may_switch refuses an --agent move to a login without
    # the agent, so parity must see that gap too, or --parity prints ok while the
    # reply lane's `--agent ryan` has no login to move to.
    agents = [_user_agents(a) for a in logins]
    for i, (src, _) in enumerate(hooks):
        for j, (dst, _) in enumerate(hooks):
            lack = sorted(agents[i] - agents[j]) if i != j else []
            if lack:
                problems.append("%s lacks %d agent(s) of %s: %s" % (
                    dst, len(lack), src, ", ".join(lack[:3])))
    return problems


def _own_options(argv):
    """The leading tokens that are THIS module's options, up to where the command starts.

    Round 2: `"--parity" in argv` matched a `--parity` inside the wrapped claude command,
    so that run was silently replaced by a parity report at exit 0. Only a token before
    the command counts.
    """
    own, i = [], 0
    while i < len(argv):
        if argv[i] == "--caller":
            own, i = own + argv[i:i + 2], i + 2
        elif argv[i].startswith("--caller=") or argv[i] == "--parity":
            own, i = own + [argv[i]], i + 1
        else:
            break
    return own


# --------------------------------------------------------------- classifier ----
def _text(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value or ""


def said(proc):
    """(failed, api_error_status, text, whole) of a finished run."""
    # getattr: a test's fake run may carry only the fields its caller reads.
    out, err = _text(getattr(proc, "stdout", None)), _text(getattr(proc, "stderr", None))
    failed = getattr(proc, "returncode", 0) != 0
    status, head, whole = None, out[:HEAD], (out + "\n" + err).strip()
    try:
        payload = json.loads(out)
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        failed = failed or bool(payload.get("is_error"))
        status = payload.get("api_error_status")
        head = str(payload.get("result") or "")[:HEAD]
        whole = (head + "\n" + err).strip()
    return failed, status, head + " " + err[-HEAD:], whole


def account_out(proc):
    """True when THIS account is out: its usage or its login (see WHAT MOVES A RUN)."""
    if proc is None:
        return False
    failed, status, text, whole = said(proc)
    return claude_accounts.should_move(
        {"failed": failed, "api_error_status": status, "text": text, "whole": whole}
    ) is not None


is_limit = account_out  # the name the round-1 callers and tests read


def _failed(proc):
    return said(proc)[0] or account_out(proc)


# --------------------------------------------------------------- live files ----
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
    except OSError:
        pass  # silent: a line of ours in the worker's 2>&1 capture charges an issue


@contextlib.contextmanager
def _locked_state(cmd):
    """The state dict under an exclusive lock; the caller's edits are written back."""
    path = _live_path("KIPI_CLAUDE_LOGIN_STATE", "~/.config/kipi/claude-login-state.json", cmd)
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


def _mark(account, cmd):
    """The one writer of the state: `account` is out now. Silent on failure, for the same
    reason as _record."""
    try:
        with _locked_state(cmd) as state:
            state.setdefault("out", {})[label(account)] = time.time()
    except OSError:
        pass


def _marked(cmd):
    """Labels of the accounts marked out within MARK_TTL."""
    try:
        with _locked_state(cmd) as state:
            now = time.time()
            return {k for k, at in (state.get("out") or {}).items()
                    if now - float(at) < MARK_TTL}
    except (OSError, ValueError, TypeError):
        return set()


def start_env(env, cmd):
    """The env to start on: the caller's account unless it is marked out, else the first
    account in the walk that is not marked and that the run may move to."""
    here = account_of(env)
    marked = _marked(cmd)
    if label(here) not in marked:
        return env
    for a in walk(env)[1:]:
        if label(a) not in marked and not may_switch(cmd, here, a):
            return env_for(a, env)
    return env


def _say(caller, line, announce):
    if announce:
        sys.stderr.write("claude_failover: %s: %s\n" % (caller, line))


# ------------------------------------------------------------------- python ----
def run(cmd, *, caller, spawn=None, env=None, announce=True, replay=True, **kw):
    """`subprocess.run(cmd, **kw)` on the plan, with the account failover.

    `spawn` replaces subprocess.run (fleet_door's process group). `env` defaults to
    os.environ; ANTHROPIC_API_KEY is always stripped (this is the plan path). The walk
    stays inside `timeout=`. `check=True` applies to the answer returned. Without
    captured output there is nothing to classify: no mark, no walk. A TimeoutExpired or
    OSError of the FIRST run propagates unchanged; one of a later account ends the walk
    and the first run's output comes back.
    """
    cmd = list(cmd)
    spawn = spawn or subprocess.run
    check = kw.pop("check", False)
    env = {k: v for k, v in (os.environ if env is None else env).items()
           if k != "ANTHROPIC_API_KEY"}
    env = start_env(env, cmd)
    started = time.monotonic()
    here = account_of(env)
    first = spawn(cmd, env=env, **kw)
    row = {"caller": caller, "account": label(here), "rc": getattr(first, "returncode", None)}
    final = first
    if account_out(first):
        _mark(here, cmd)
        row["out"] = [label(here)]
        row["failover"] = "no other account"
        marked = _marked(cmd)
        for a in walk(env)[1:]:
            if label(a) in marked and label(a) not in row["out"]:
                continue
            blocked = may_switch(cmd, here, a)
            if blocked:
                row["failover"] = "not switched: " + blocked
                continue
            if not replay:
                row["failover"] = "next run: " + label(a)
                break
            left = None if kw.get("timeout") is None else kw["timeout"] - (time.monotonic() - started)
            if left is not None and left < 1:
                row["failover"] = "no time left"
                break
            try:
                nxt = spawn(cmd, env=env_for(a, env), **{**kw, **({"timeout": left} if left else {})})
            except (subprocess.TimeoutExpired, OSError):
                row["failover"] = "%s did not finish, first output kept" % label(a)
                break
            if account_out(nxt):
                _mark(a, cmd)
                row["out"].append(label(a))
                row["failover"] = "every account out"
                continue
            if _failed(nxt):
                row["failover"] = "%s failed otherwise, first output kept" % label(a)
                break
            final = nxt
            row.update(account=label(a), rc=nxt.returncode, failover="answered")
            break
        _say(caller, "%s out; %s" % (label(here), row["failover"]), announce)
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
def stream(cmd, *, env):
    """Run `cmd`, passing stdout and stderr through as they come; return the stdout head
    and stderr tail for classification. A buffered front end left 0 bytes when the
    worker's run_bounded killed it (round 1 major 4).

    The run ends when `cmd` ends. It writes to files, not pipes: a pipe reaches its end only
    when every process that inherited it closes it, so one leftover of the model held this
    for as long as it lived (ASK-6847). A leftover is not ours to end, and closing the pipe
    on it would end it at its next line; the file stays open for it. The model itself does
    end when this stops early: a file never tells it that its reader is gone, as a pipe did."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        ended = threading.Event()
        threading.Thread(target=lambda: (proc.wait(), ended.set()), daemon=True).start()
        sinks = {out.fileno(): sys.stdout.buffer, err.fileno(): sys.stderr.buffer}
        at = dict.fromkeys(sinks, 0)
        last = False
        try:
            while not last:
                last = ended.wait(0.5)  # read once more after the end: its last lines
                for fd, sink in sinks.items():
                    end = os.fstat(fd).st_size  # a leftover that keeps printing cannot hold this
                    while at[fd] < end and (chunk := os.pread(fd, min(65536, end - at[fd]), at[fd])):
                        sink.write(chunk)
                        sink.flush()
                        at[fd] += len(chunk)
        finally:
            if not ended.is_set():
                proc.terminate()
        tail = max(0, at[err.fileno()] - KEEP)
        return subprocess.CompletedProcess(cmd, proc.returncode, os.pread(out.fileno(), KEEP, 0),
                                           os.pread(err.fileno(), KEEP, tail))


def main(argv=None):
    """Shell front end: one run, streamed, marked when its account is out; never a replay
    (difference 3). stdin is closed (every shell site passes the prompt as an argument and
    `</dev/null`). Nothing of this module's own is printed: the worker reads a `2>&1`
    capture holding ONLY the limit line as an outage."""
    argv = sys.argv[1:] if argv is None else argv
    if "--parity" in _own_options(argv):
        # The live read of the ASK-6072 enforcer: exit 1 while any two logins could not
        # fail over to each other, so drift is loud on a machine.
        problems = parity()
        print("\n".join(problems) if problems else "ok: every login carries the same gate hooks")
        return 1 if problems else 0
    ap = argparse.ArgumentParser(prog="claude_failover")
    ap.add_argument("--caller", required=True)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)
    cmd = args.cmd[1:] if args.cmd[:1] == ["--"] else args.cmd
    if not cmd:
        ap.error("no command after --")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so stream() can end the model
    try:
        env = start_env({k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}, cmd)
        proc = stream(cmd, env=env)
    except OSError as exc:
        sys.stderr.write("claude_failover: %s could not run: %s\n" % (args.caller, exc))
        return 127
    here = account_of(env)
    row = {"caller": args.caller, "account": label(here), "rc": proc.returncode}
    if account_out(proc):
        _mark(here, cmd)
        nxt = [a for a in walk(env)[1:] if not may_switch(cmd, here, a)]
        row.update(out=[label(here)],
                   failover=("next run: " + label(nxt[0])) if nxt else "no account to move to")
    _record(row, cmd)
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
