#!/usr/bin/env bash
# Subscription only, never the billed API (founder, 2026-09-28: "I don't want to
# use the API"). `claude` prefers ANTHROPIC_API_KEY over the subscription login
# when both exist, so one exported key in a launchd env turns every unattended
# run into metered API spend. Every headless model call must make inheriting the
# key impossible AT THE CALL, not somewhere earlier in the file.
#
# WHICH FILES: every file that shells the model on its own. That is the
# inventory q-system/.q-system/model-call-sites.json (`wrapper` + `shared` +
# `skeleton` rows whose file is in this tree) UNION what the detector
# plugins/kipi-core/voiceloop/call_sites.py finds here right now. A hard-coded
# list missed morning-brief.py and lessons-distill.py (Codex, PR #464 P1); the
# inventory is already held complete by tests/test_model_call_sites.py.
# PLUS every instance-local caller in each registered instance checked out on
# this machine (the `instances` rows; codex major, PR #464 round 3), labelled by
# hash because this repo is public. One not checked out here prints NOT CHECKED.
#
# WHAT EACH CALL MUST CARRY:
#   shell   every non-comment `claude ... -p/--print` command, including one
#           inside a `bash -c` string, a `$( )` substitution or a string held
#           in a variable for later execution, has `env -u ANTHROPIC_API_KEY`
#           in front of the binary in the SAME command. A file-level `unset`
#           counts for nothing: a later `source` or `export` can put the key
#           back before the call (Codex, PR #464 P2).
#   python  the subprocess call whose argv runs the model passes
#           `env=subscription_env()` (or a name bound to it), the helper returns
#           os.environ minus the key (proved by CALLING it with the key set),
#           and no other line in the file names ANTHROPIC_API_KEY (no re-add).
#           `env=os.environ`, `env=dict(os.environ)` or no env= all fail.
#           An `opencode run` argv counts as a model call: it reads the key too.
#           OR the call goes through the Python fleet door (ASK-4311):
#           `fleet_door.run(...)`, `fleet_door.run_for_caller(...)`, or a runner
#           call carrying `runner=`/`run=fleet_door.runner(...)`. A file whose
#           every call is the door names ANTHROPIC_API_KEY nowhere: the door
#           strips an inherited key and the helper injects the fleet one.
#   both    no site reads the Keychain itself (`find-generic-password`): only
#           fleet_api_key.py does, so there is one place a key is read.
# Negative controls at the end prove each of those shapes is caught.
set -uo pipefail
# This suite stubs `claude` as the runner, so it asks for the Claude seat out loud;
# without it the build and review route (RULE-2026-12-19-ROUTE, ASK-7393) would send
# the run to fleet-run.sh and Bedrock. model_route.py reads this.
export KIPI_ROUTE_SEAT=claude

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
exec python3 - "$ROOT" <<'PY'
import ast
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(sys.argv[1])
sys.path.insert(0, str(ROOT / "plugins" / "kipi-core"))
from voiceloop import call_sites as cs  # noqa: E402

KEY = "ANTHROPIC_API_KEY"
PASS = FAIL = 0


def ok(msg):
    global PASS
    PASS += 1
    print("  ok   " + msg)


def bad(msg):
    global FAIL
    FAIL += 1
    print("  FAIL " + msg)


# ---------------------------------------------------------------- shell ----
_NAME_EQ = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# `${VAR-claude -p ...}`: a default command held in a parameter expansion
# (linear-worker.sh SECOND_RUNNER_FALLBACK), executed later as `$VAR "$1"`.
_EXPANSION_DEFAULT = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*:?[-=]([^}]*)\}")


def _strips(prefix):
    """Does this command prefix run the binary under `env -u ANTHROPIC_API_KEY`?"""
    seen_env = False
    for i, tok in enumerate(prefix):
        if tok.rsplit("/", 1)[-1] == "env":
            seen_env = True
        elif seen_env and tok in ("-u", "--unset") and i + 1 < len(prefix) and prefix[i + 1] == KEY:
            return True
        elif seen_env and tok in ("-u" + KEY, "--unset=" + KEY):
            return True
    return False


def _seg_bad(seg, depth):
    tokens = cs._tokens(seg)
    ci = cs._command_index(tokens)
    out = []
    if ci >= 0 and cs._BINARY_TOKEN.match(tokens[ci]) \
            and any(cs._FLAG_TOKEN.match(t) for t in tokens[ci + 1:]) \
            and not _strips(tokens[:ci]) \
            and not cs.is_fleet_door(tokens[ci]):
        # TWO ACCEPTED SHAPES, NOT ONE (ASK-4311). `env -u ANTHROPIC_API_KEY
        # claude` bills the founder's plan and is still accepted. The fleet door
        # bills an Ultra Console API credit and is accepted too, because the
        # founder's 2026-11-09 ruling is that FLEET work should spend Anthropic's
        # credit rather than his plan. What stays refused is the third shape: a
        # bare `claude -p` that inherits whatever key happens to be in the
        # environment, metered by nothing and billed to whoever is paying.
        out.append(seg.strip())
    # A command string carried as one token: `bash -c "..."`, a quoted case-arm
    # continuation, or `NAME="... claude -p ..."` executed later.
    for tok in tokens:
        body = _NAME_EQ.sub("", tok, count=1)
        if " " in body and cs._CLAUDE_WORD.search(body):
            out += _line_bad(body, depth + 1)
    return out


def _line_bad(line, depth=0):
    if depth > cs._MAX_DEPTH:
        return []
    out = []
    # The default is scanned as a command of its own, then the expansion is
    # read as the plain variable it evaluates to.
    for default in _EXPANSION_DEFAULT.findall(line):
        out += _line_bad(default, depth + 1)
    line = _EXPANSION_DEFAULT.sub("$_VAR", line)
    segs = cs._segments(line)
    if cs._SH_PRINTS.match(line):
        segs = segs[1:]
    for seg in segs:
        out += _seg_bad(seg, depth)
    for sub in cs._substitutions(line):
        out += _line_bad(sub, depth + 1)
    return out


def sh_violations(text):
    out = []
    for line in cs._logical_lines(text):
        if line.lstrip().startswith("#"):
            continue
        out += _line_bad(line)
    return out


# --------------------------------------------------------------- python ----
_SUBPROCESS = {"run", "Popen", "check_output", "check_call", "call"}
# lean_call.run (scripts/lean_call.py) is subprocess.run with the lean flags; its
# env= is the caller's, so the caller is checked exactly like a subprocess call.
# claude_failover.run (ASK-6053) is subprocess.run plus the login failover; its env=
# is the caller's too, so it is checked the same way rather than trusted as a door.
_RUNNERS = {"subprocess", "lean_call", "claude_failover"}


def _argv_list(node):
    if getattr(node, "other_program", False):
        return False
    elts = node.elts
    # OpenCode runs Anthropic models too and reads the same key, so its argv is a
    # model call (codex minor on #464: prompt_render.py's OpenCode branch had no env=).
    if elts and isinstance(elts[0], ast.Constant) and elts[0].value == "opencode":
        return True
    if elts and cs._is_dash_p(elts[0]) and any(
            not (isinstance(e, ast.Constant) and isinstance(e.value, str) and e.value.startswith("-"))
            for e in elts[1:]):
        return True
    return any(cs._is_dash_p(elts[i]) and cs._binary_like(elts[i - 1]) for i in range(1, len(elts)))


def _assigned(name, scope):
    for n in ast.walk(scope):
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in n.targets):
            yield n.value
        elif isinstance(n, (ast.AugAssign, ast.AnnAssign)) and isinstance(n.target, ast.Name) \
                and n.target.id == name and n.value is not None:
            yield n.value


def _model_expr(node, scope, funcs, depth=0):
    if depth > 6 or node is None:
        return False
    rec = lambda n, s=scope: _model_expr(n, s, funcs, depth + 1)  # noqa: E731
    if isinstance(node, (ast.List, ast.Tuple)):
        return _argv_list(node)
    if isinstance(node, ast.BinOp):
        return rec(node.left) or rec(node.right)
    if isinstance(node, ast.IfExp):
        return rec(node.body) or rec(node.orelse)
    if isinstance(node, ast.BoolOp):
        return any(rec(v) for v in node.values)
    if isinstance(node, ast.ListComp):
        return rec(node.generators[0].iter)
    if isinstance(node, ast.Name):
        return any(rec(v) for v in _assigned(node.id, scope)) or any(
            rec(arg, caller) for arg, caller in _bound_args(scope, node.id, funcs))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in funcs:
        fn = funcs[node.func.id]
        if any(rec(r.value, fn) for r in ast.walk(fn) if isinstance(r, ast.Return)):
            return True
    # An argv transformer (`no_tools_argv(argv)`, `list(argv)`) fed a model argv
    # returns one (ASK-6372). Over-reading adds an env= check on that call, but it
    # also satisfies the file-level "no model call recognized" net, so an unresolved
    # model call elsewhere in the SAME file can go unreported (review round 2, minor).
    if isinstance(node, ast.Call):
        return any(rec(a) for a in node.args)
    return False


def _bound_args(fn, name, funcs):
    """(expression, caller scope) for every in-file call of `fn` binding parameter `name`.

    why (ASK-6372): generate.py's only shell call is `run(argv, ...)` where both `run`
    and `argv` are PARAMETERS of the recorder, filled by two callers in the same file.
    Read only by assignment, both names resolved to nothing, so the file printed "no
    model subprocess call recognized" while its env was in fact stripped. A parameter
    now resolves to what any in-file caller passes for it."""
    if not isinstance(fn, ast.FunctionDef) or name == fn.name:
        return
    a = fn.args
    positional = [p.arg for p in a.posonlyargs + a.args]
    if name not in positional and name not in [p.arg for p in a.kwonlyargs]:
        return
    for caller in funcs.values():
        for c in ast.walk(caller):
            if not (isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == fn.name):
                continue
            for k in c.keywords:
                if k.arg == name:
                    yield k.value, caller
            if name in positional and positional.index(name) < len(c.args):
                yield c.args[positional.index(name)], caller


def _runs_subprocess(node, scope, funcs, depth=0):
    """Is `node` subprocess.run (or a sibling), directly or through an injected name?

    The injected runner is the test seam shape: `run = run or subprocess.run`, then
    `run(argv, ...)`, often one function away from where the default is chosen."""
    if depth > 6 or node is None:
        return False
    rec = lambda n, s=scope: _runs_subprocess(n, s, funcs, depth + 1)  # noqa: E731
    if isinstance(node, ast.Attribute):
        return node.attr in _SUBPROCESS and isinstance(node.value, ast.Name) \
            and node.value.id in _RUNNERS
    if isinstance(node, ast.BoolOp):
        return any(rec(v) for v in node.values)
    if isinstance(node, ast.IfExp):
        return rec(node.body) or rec(node.orelse)
    if isinstance(node, ast.Name):
        return any(rec(v) for v in _assigned(node.id, scope)) or any(
            rec(arg, caller) for arg, caller in _bound_args(scope, node.id, funcs))
    return False


def _is_helper_call(node):
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
    return name.endswith("subscription_env")


def _env_ok(call, scope):
    env = next((k.value for k in call.keywords if k.arg == "env"), None)
    if env is None and any(k.arg is None for k in call.keywords):
        # why (ASK-6372 round 2): generate.py set env=subscription_env() in a kw dict,
        # then kw.update(extra), then run(argv, **kw). The key was stripped, so "inherits
        # os.environ" was a false alarm, but any later update could replace env with no
        # error. The rule is env= AT the call, where a splat carrying env is a TypeError.
        return "no env= at the call; env reaches it only through a ** splat a caller can override"
    if env is None:
        return "no env= (inherits os.environ, key included)"
    if _is_helper_call(env):
        return None
    if isinstance(env, ast.Name):
        vals = list(_assigned(env.id, scope))
        if vals and all(_is_helper_call(v) for v in vals):
            return None
    return "env=%s does not come from subscription_env()" % ast.unparse(env)


class _InstanceModule:
    """Stands in for an instance-relative module (`from . import decide`) the skeleton
    cannot load. Every attribute is the stub and every call returns a truthy string, so
    the helper's `if lane:` branches RUN under the proof instead of being skipped. A
    branch that re-adds the key is therefore exercised, not hidden by a falsy stub."""

    def __getattr__(self, _name):
        return self

    def __call__(self, *_a, **_k):
        return "stub"


def _helper_namespace(tree):
    """`os`, the module's literal constants, and relative imports answered by the stub.

    why (ASK-6372): generate.py's helper reads a module constant and does
    `from . import decide`. Exec'd with only `os`, it raised and crashed the whole
    guard. Only literal constants are copied; nothing of the instance is imported."""
    import builtins
    ns = {"os": os}
    for n in tree.body:
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            try:
                ns[n.targets[0].id] = ast.literal_eval(n.value)
            except (ValueError, TypeError, SyntaxError):
                pass
    real_import = builtins.__import__

    def _import(name, globals=None, locals=None, fromlist=(), level=0):  # noqa: A002
        return _InstanceModule() if level else real_import(name, globals, locals, fromlist, level)

    ns["__builtins__"] = dict(vars(builtins), __import__=_import)
    return ns


def _helper_ok(tree, text, path):
    """The file's subscription_env strips the key when CALLED with it set."""
    defs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.endswith("subscription_env")]
    imported = any(isinstance(n, ast.ImportFrom) and (n.module or "").endswith("prompt_render")
                   and any(a.name == "subscription_env" for a in n.names) for n in ast.walk(tree))
    if not defs and imported:
        return None
    if not defs:
        return "no subscription_env() defined or imported"
    fn = defs[0]
    ns = _helper_namespace(tree)
    exec(compile(ast.Module(body=[fn], type_ignores=[]), str(path), "exec"), ns)
    saved = os.environ.get(KEY)
    os.environ[KEY] = "sk-ant-negative-control"
    try:
        got = ns[fn.name]()
    except Exception as exc:  # noqa: BLE001 -- an unprovable helper is a FAIL, not a crash
        return "%s() could not be called standalone (%s: %s)" % (fn.name, type(exc).__name__, exc)
    finally:
        if saved is None:
            os.environ.pop(KEY, None)
        else:
            os.environ[KEY] = saved
    if KEY in got or "PATH" not in got:
        return "%s() does not return os.environ minus %s" % (fn.name, KEY)
    # No re-add: the key is named only inside the helper.
    helper_lines = set(range(fn.lineno, fn.end_lineno + 1))
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and n.value == KEY and n.lineno not in helper_lines:
            return "line %d names %s outside the helper (a re-add?)" % (n.lineno, KEY)
    return None


def py_violations(text, path="<src>"):
    tree = ast.parse(text)
    other = cs.other_program_argvs(tree)
    for node in ast.walk(tree):
        if id(node) in other:
            node.other_program = True
    funcs = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    scopes = [tree] + list(funcs.values())
    calls = []
    for scope in scopes:
        for n in ast.walk(scope):
            runner_call = isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
                and n.func.attr in _SUBPROCESS and isinstance(n.func.value, ast.Name) \
                and n.func.value.id in _RUNNERS
            runner_call = runner_call or (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                                          and _runs_subprocess(n.func, scope, funcs))
            door_call = isinstance(n, ast.Call) and cs.is_py_fleet_door_call(n)
            if runner_call or door_call:
                argv = n.args[0] if n.args else next((k.value for k in n.keywords if k.arg in ("args", "cmd")), None)
                if _model_expr(argv, scope, funcs):
                    calls.append((n, scope))
    # innermost scope wins for a call seen from the module and its function
    seen, out = {}, []
    for n, scope in calls:
        if id(n) not in seen or scope is not tree:
            seen[id(n)] = (n, scope)
    if not seen:
        return ["no model subprocess call recognized (the resolver is blind to this file's shape)"]
    plan_calls = 0
    for n, scope in seen.values():
        if cs.is_py_fleet_door_call(n):
            continue  # the door strips any inherited key; the helper injects the fleet key
        plan_calls += 1
        why = _env_ok(n, scope)
        if why:
            out.append("line %d: %s" % (n.lineno, why))
    if not out and plan_calls:
        why = _helper_ok(tree, text, path)
        if why:
            out.append(why)
    elif not out:
        # Every call is the door: the file has no key handling of its own to do.
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and n.value == KEY:
                out.append("line %d names %s, but every call goes through the fleet door "
                           "(a re-add?)" % (n.lineno, KEY))
                break
    return out


def keychain_violations(text):
    """A site that reads the Keychain itself. Only fleet_api_key.py may (ASK-4311)."""
    return ["reads the Keychain itself (find-generic-password); only fleet_api_key.py may"
            ] if "find-generic-password" in text else []


# ---------------------------------------------------------------- sites ----
spec = json.loads((ROOT / "q-system" / ".q-system" / "model-call-sites.json").read_text())
rows = set(spec.get("wrapper", [])) | set(spec.get("shared", {})) | set(spec.get("skeleton", {}))
sites = sorted({r for r in rows if (ROOT / r).is_file()} | cs.call_sites(ROOT))

print("subscription-only guard: %d model call sites" % len(sites))
for rel in sites:
    text = (ROOT / rel).read_text(errors="replace")
    v = py_violations(text, rel) if rel.endswith(".py") else sh_violations(text)
    v += keychain_violations(text)
    if v:
        bad("%s can run claude on the billed API key: %s" % (rel, v[0][:160]))
        for extra in v[1:]:
            print("         also: " + extra[:160])
    else:
        ok("%s strips %s at every call" % (rel, KEY))

# ------------------------------------------------------------ instances ----
# Codex major, PR #464 round 3: the rows above are this tree only, so the 41
# inventoried instance-local callers (model-call-sites.json `instances`) were
# never read and the guard said green while scheduled instance jobs could still
# inherit the key. Every registered instance checked out on this machine is now
# scanned with the same checkers. Labels are hashes, never paths or names: this
# repo is public and a review run posts this output to the PR. The real path of a
# hash prints with `python3 q-system/.q-system/tests/test_model_call_sites.py`.
# An instance not checked out here (CI, a cloud session) is NOT CHECKED, counted
# and printed, never counted as a pass.
import hashlib  # noqa: E402


def _key(s):
    return hashlib.sha256(s.encode()).hexdigest()[:12]


def instance_roots():
    """(name, path or None) per registry instance. KIPI_INSTANCE_PATHS is a JSON
    {name: path} override for a clone that lives elsewhere (tests, a cloud session)."""
    reg = json.loads((ROOT / "instance-registry.json").read_text())
    moved = json.loads(os.environ.get("KIPI_INSTANCE_PATHS") or "{}")
    for it in reg.get("instances", []):
        p = Path(os.path.expanduser(str(moved.get(it["name"], it.get("path", "")))))
        yield it["name"], (p if it.get("has_git") and (p / ".git").exists() else None)


def instance_sites(path):
    return sorted(r for r in cs.call_sites(path) - set(spec.get("wrapper", []))
                  if not r.startswith(("q-system/", "plugins/")))


def instance_violations(path):
    """(rel, first violation or None) for every instance-local model caller under path."""
    for rel in instance_sites(path):
        text = (path / rel).read_text(errors="replace")
        v = py_violations(text, rel) if rel.endswith(".py") else sh_violations(text)
        yield rel, v


not_checked = []
for name, path in instance_roots():
    rows = spec.get("instances", {}).get(_key(name), {})
    if path is None:
        if rows:
            not_checked.append((_key(name), len(rows)))
        continue
    waived = spec.get("api_by_design", {}).get(_key(name), {})
    for rel, v in instance_violations(path):
        label = "instance %s file %s" % (_key(name), _key(rel))
        if _key(rel) in waived:
            # A founder-recorded exception waives only the names-the-key check;
            # an unstripped model call in the same file still fails.
            v = [x for x in v if "outside the helper" not in x]
            if not v:
                ok("%s: API path kept by founder decision (api_by_design); every claude call strips %s"
                   % (label, KEY))
                continue
        if v:
            bad("%s can run claude on the billed API key: %s" % (label, v[0][:160]))
        else:
            ok("%s strips %s at every call" % (label, KEY))
NOT_CHECKED = sum(n for _, n in not_checked)
for h, n in not_checked:
    print("  NOT CHECKED instance %s: %d inventoried caller(s), no checkout on this machine" % (h, n))

# ------------------------------------------------------ negative controls --
SH_CONTROLS = {
    "a bare claude -p": 'claude -p "hi"\n',
    "unset, then source, then a bare call": 'unset ANTHROPIC_API_KEY\nsource ./env.sh\nclaude -p "hi"\n',
    "a bare call inside bash -c": 'run_bounded 60 bash -c "cd /x && claude -p \\"$1\\"" _ "$p"\n',
    "a bare call held in a variable": 'FALLBACK="claude -p --model x"\n',
    "a bare call in a substitution": 'out="$(claude --print "$p")"\n',
    "env without -u": 'env FOO=1 claude -p "hi"\n',
    "a bare call as a parameter-expansion default": 'FB="${OVERRIDE-claude -p --model x}"\n',
}
for label, src in SH_CONTROLS.items():
    if sh_violations(src):
        ok("negative control caught: shell, %s" % label)
    else:
        bad("negative control PASSED: shell, %s" % label)
if sh_violations('env -u ANTHROPIC_API_KEY claude -p "hi"\n$TO env -u ANTHROPIC_API_KEY "$CLAUDE_BIN" -p x\n'):
    bad("positive control: env -u ANTHROPIC_API_KEY was not accepted")
else:
    ok("positive control: env -u ANTHROPIC_API_KEY claude -p is accepted")

# THE FLEET DOOR, BOTH DIRECTIONS (ASK-4311). The acceptance added for the door
# is only worth having if it is narrow, so it is proved from both sides: the door
# passes, and a bare call sitting in a file that ALSO uses the door still fails.
# Without the second half, naming the door anywhere in a file would wave through
# every unmetered call in it.
FLEET_OK = ('"$FLEET_CLAUDE" -p "hi"\n'
            '$FLEET_CLAUDE -p --model x "$p"\n'
            'bash -c "cd /x && $FLEET_CLAUDE -p \\"$1\\"" _ "$p"\n'
            'FB="${OVERRIDE-$FLEET_CLAUDE -p --model x}"\n'
            '/opt/k/q-system/.q-system/scripts/fleet-claude.sh -p "$p"\n')
if sh_violations(FLEET_OK):
    bad("positive control: the fleet door was not accepted (%s)"
        % sh_violations(FLEET_OK)[:1])
else:
    ok("positive control: $FLEET_CLAUDE -p is accepted (metered, keyed door)")

if sh_violations('$FLEET_CLAUDE -p "ok"\nclaude -p "sneaky"\n'):
    ok("negative control caught: a bare call beside the fleet door")
else:
    bad("negative control PASSED: a bare call beside the fleet door")

if cs.is_fleet_door("claude") or not cs.is_fleet_door("$FLEET_CLAUDE"):
    bad("is_fleet_door() does not distinguish the door from a bare binary")
else:
    ok("is_fleet_door() accepts only the door, not a bare claude")

HELPER = ("def subscription_env():\n"
          "    return {k: v for k, v in os.environ.items() if k != 'ANTHROPIC_API_KEY'}\n")
PY_CONTROLS = {
    "no env= at all": 'import subprocess\nsubprocess.run(["claude", "-p", x])\n',
    "env=os.environ": 'import os, subprocess\nsubprocess.run(["claude", "-p", x], env=os.environ)\n',
    "env=dict(os.environ)": 'import os, subprocess\nenv = dict(os.environ)\nsubprocess.run(["claude", "-p", x], env=env)\n',
    "a helper that keeps the key": 'import os, subprocess\ndef subscription_env():\n    return dict(os.environ)\n'
                                   'subprocess.run(["claude", "-p", x], env=subscription_env())\n',
    "an opencode run with no env=": 'import subprocess\nargs = ["opencode", "run", "--pure"]\n'
                                    'args.append(p)\nsubprocess.run(args, text=True)\n',
    "a lean_call.run with no env=": 'import lean_call\nlean_call.run(["claude", "-p", x])\n',
    "a re-add after the helper": 'import os, subprocess\n' + HELPER +
                                 'e = subscription_env()\ne["ANTHROPIC_API_KEY"] = "k"\n'
                                 'subprocess.run(["claude", "-p", x], env=e)\n',
}
for label, src in PY_CONTROLS.items():
    if py_violations(src):
        ok("negative control caught: python, %s" % label)
    else:
        bad("negative control PASSED: python, %s" % label)
# THE PYTHON DOOR, BOTH DIRECTIONS (ASK-4311). Accepted only as the canonical
# module name and only on the call that spawns; a bare call beside it still fails.
PY_DOOR_OK = {
    "fleet_door.run": 'import fleet_door\nfleet_door.run([binary, "-p", x], "a", capture_output=True)\n',
    "fleet_door.run_for_caller": 'import fleet_door\nfleet_door.run_for_caller([binary, "-p", x], "a")\n',
    "lean_call.run(runner=fleet_door.runner(..))":
        'import lean_call, fleet_door\nlean_call.run([b, "-p", x], runner=fleet_door.runner("a"))\n',
}
for label, src in PY_DOOR_OK.items():
    if py_violations(src):
        bad("positive control: the python door was not accepted (%s): %s" % (label, py_violations(src)))
    else:
        ok("positive control: %s is accepted (metered, keyed door)" % label)
PY_DOOR_BAD = {
    "a bare call beside the python door":
        'import fleet_door, subprocess\nfleet_door.run([b, "-p", x], "a")\nsubprocess.run(["claude", "-p", x])\n',
    "a runner that is not the door":
        'import lean_call\nlean_call.run([b, "-p", x], runner=my_runner)\n',
    "the door under an alias": 'import fleet_door as fd\nfd.run([b, "-p", x], "a")\n',
    "a door-only file that sets the key itself":
        'import os, fleet_door\nos.environ["ANTHROPIC_API_KEY"] = k\nfleet_door.run([b, "-p", x], "a")\n',
}
for label, src in PY_DOOR_BAD.items():
    if py_violations(src):
        ok("negative control caught: python, %s" % label)
    else:
        bad("negative control PASSED: python, %s" % label)
for label, src in {"python": 'subprocess.run(["security", "find-generic-password", "-w", "-s", s])\n',
                   "shell": 'KEY="$(security find-generic-password -w -s x)"\n'}.items():
    (ok if keychain_violations(src) else bad)(
        "negative control caught: %s, a site that reads the Keychain itself" % label)

good = 'import os, subprocess\n' + HELPER + 'subprocess.run(["claude", "-p", x], env=subscription_env())\n'
if py_violations(good):
    bad("positive control: env=subscription_env() was not accepted: %s" % py_violations(good))
else:
    ok("positive control: env=subscription_env() is accepted")

# THE INJECTED RUNNER (ASK-6372). generate.py shells through `run(argv, ...)` where
# `run` and `argv` are parameters filled by in-file callers. These controls assert
# the SPECIFIC reason, because "no model subprocess call recognized" is non-empty
# too: a control that only checks non-empty would pass on a still-blind resolver.
INJECTED = ('import os, subprocess\n' + HELPER +
            'def _shell(argv, *, run, extra=None):\n'
            '    return run(argv, capture_output=True, **(extra or {}){ENV})\n'
            'def go(p, run=None):\n'
            '    run = run or subprocess.run\n'
            '    return _shell(no_tools([BIN, "-p", p]), run=run)\n')
_got = py_violations(INJECTED.replace("{ENV}", ""))
(ok if _got and "** splat" in _got[0] else bad)(
    "negative control caught: python, an injected runner with no env= at the call (%s)" % _got[:1])
_got = py_violations('import subprocess\nsubprocess.run(["claude", "-p", x], text=True)\n')
(ok if _got and "inherits os.environ" in _got[0] else bad)(
    "control: a call with no env= and no splat still reads as inheriting the key (%s)" % _got[:1])
_got = py_violations(INJECTED.replace("{ENV}", ", env=subscription_env()"))
(ok if not _got else bad)("positive control: an injected runner with env=subscription_env() "
                          "is accepted%s" % ((" (%s)" % _got[:1]) if _got else ""))
_got = py_violations(INJECTED.replace("{ENV}", ", env=subscription_env()")
                     .replace("run = run or subprocess.run", "run = run or my_runner"))
(ok if _got and "no model subprocess call" in _got[0] else bad)(
    "control: a runner never bound to subprocess is not read as one (%s)" % _got[:1])

# ASK-2201. A git helper's commit-tree tail is not a model call; a real bare
# claude call in the same file is still the only thing reported.
_ASK2201 = ('import subprocess\n'
            'def _git_bytes(cwd, *args, stdin=None, env=None):\n'
            '    try:\n'
            '        r = subprocess.run(["git", "--no-replace-objects", "-C", cwd, *args], input=stdin, env=env)\n'
            '    except subprocess.TimeoutExpired:\n'
            '        raise Keep(f"check failed (git {args[0]} timed out)") from None\n'
            '    return r.stdout\n'
            'def salvage(wt, tree, proof):\n'
            '    args = ["commit-tree", tree, "-p", proof.head]\n'
            '    for lost in proof.lost:\n'
            '        args += ["-p", lost]\n'
            '    args += ["-m", f"kept from {wt}"]\n'
            '    return _git_bytes(wt, *args, env=None).decode().strip()\n'
            'def bare(prompt):\n'
            '    subprocess.run(["claude", "-p", prompt])\n')
_got = py_violations(_ASK2201)
(ok if len(_got) == 1 and "inherits os.environ" in _got[0] else bad)(
    "negative control caught: the git commit-tree tail is not a call, the bare claude call is (%s)"
    % _got[:2])
_got = py_violations('import subprocess\ndef f(tree):\n'
                     '    args = ["git", "commit-tree", tree, "-p", "HEAD"]\n'
                     '    subprocess.run(args)\n')
(ok if _got and "no model subprocess call" in _got[0] else bad)(
    "control: an argv proven to run git is not read as a model call (%s)" % _got[:1])

# A helper with an instance-relative import is CALLED, with the import stubbed truthy,
# so a key kept under `if decide.lane():` is caught rather than skipped.
REL_HELPER = ('import os, subprocess\nCONST = {"A": "1"}\n'
              'def subscription_env():\n'
              '    from . import decide\n'
              '    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}\n'
              '    if decide.lane():\n'
              '        env.update({MUT})\n'
              '    env.update(CONST)\n'
              '    return env\n'
              'subprocess.run(["claude", "-p", x], env=subscription_env())\n')
_got = py_violations(REL_HELPER.replace("{MUT}", "{'KIPI_VOICE_LANE': decide.lane()}"))
(ok if not _got else bad)("positive control: a helper with a relative import and a module "
                          "constant is proved by calling it%s" % ((" (%s)" % _got[:1]) if _got else ""))
_got = py_violations(REL_HELPER.replace("{MUT}", "os.environ"))
(ok if _got and "does not return os.environ minus" in _got[0] else bad)(
    "negative control caught: python, a helper that restores the key under a stubbed branch (%s)"
    % _got[:1])

# The real shapes, both extracted verbatim by `ast` from the instance file, never
# hand-edited (review round 2, finding 1: a hand-edited fixture asserted the one
# shape the real file did not have). OLD: env set in a kw dict, kw.update(extra),
# run(argv, **kw); it must FAIL as a splat. FIXED: env=subscription_env() in the
# run() call itself; it must PASS.
_FIX = ROOT / "q-system" / ".q-system" / "scripts" / "test" / "fixtures" / "subscription-only"
_got = py_violations((_FIX / "injected-runner-old.py.fixture").read_text())
(ok if _got and "** splat" in _got[0] else bad)(
    "negative control caught: the real OLD shape, env only through a splatted kw dict (%s)" % _got[:1])
_got = py_violations((_FIX / "injected-runner-fixed.py.fixture").read_text())
(ok if not _got else bad)("fixture from the real FIXED file: env=subscription_env() at the run() "
                          "call is read and accepted%s" % ((" (%s)" % _got[:1]) if _got else ""))

# An instance checkout is really read: a bare call in a throwaway repo is caught,
# and the same file stripped at the call passes.
import subprocess as _sp  # noqa: E402
import tempfile  # noqa: E402
with tempfile.TemporaryDirectory() as _tmp:
    _t = Path(_tmp)
    _sp.run(["git", "init", "-q", str(_t)], check=True)
    (_t / "job.py").write_text('import subprocess\nsubprocess.run(["claude", "-p", "hi"])\n')
    (_t / "ok.sh").write_text('env -u ANTHROPIC_API_KEY claude -p "hi"\n')
    _sp.run(["git", "-C", str(_t), "add", "-A"], check=True)
    _found = dict(instance_violations(_t))
    if _found.get("job.py"):
        ok("negative control caught: an instance-local bare call")
    else:
        bad("negative control PASSED: an instance-local bare call (instance scan is blind)")
    if "ok.sh" in _found and not _found["ok.sh"]:
        ok("positive control: an instance-local stripped call is accepted")
    else:
        bad("positive control: instance-local stripped call: %r" % (_found.get("ok.sh"),))

# The Python door's own environments, imported the way a caller would: neither the
# plan path nor the helper's env may carry an inherited key (ASK-4311).
try:
    sys.path.insert(0, str(ROOT / "q-system" / ".q-system" / "scripts"))
    import fleet_door
    os.environ[KEY] = "sk-ant-negative-control"
    leaked = [n for n, e in (("plan_env", fleet_door.plan_env()),
                             ("door_env", fleet_door.door_env(["/usr/local/bin/claude", "-p", "x"])))
              if KEY in e]
    os.environ.pop(KEY, None)
    (ok if not leaked else bad)("fleet_door plan_env()/door_env() drop %s%s"
                                % (KEY, (" (leaked: %s)" % leaked) if leaked else ""))
except Exception as exc:  # noqa: BLE001
    bad("fleet_door unavailable: %s" % exc)

# The wrapper's own helper, imported the way a caller would.
try:
    from voiceloop import prompt_render
    os.environ[KEY] = "sk-ant-negative-control"
    got = prompt_render.subscription_env()
    os.environ.pop(KEY, None)
    (ok if KEY not in got else bad)("prompt_render.subscription_env() drops %s" % KEY)
except Exception as exc:  # noqa: BLE001
    bad("prompt_render.subscription_env() unavailable: %s" % exc)

print()
print("passed %d, failed %d, NOT CHECKED %d instance caller(s)" % (PASS, FAIL, NOT_CHECKED))
sys.exit(0 if PASS > 0 and FAIL == 0 else 1)
PY
