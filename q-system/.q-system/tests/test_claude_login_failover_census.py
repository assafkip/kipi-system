"""Every `claude` run on a subscription login goes through the login failover (ASK-6053).

why (RULE-2026-11-30-S, founder 2026-11-30): "Whenever one of them runs out, the other one
should be the one to run on as a backup." On origin/main the failover existed only in the
consulting repo's pipeline; every skeleton caller spawned `claude` itself, so a weekly limit
on one login failed it while the other login had usage left.

THE INSTRUMENT. The population is `voiceloop.call_sites` (the fleet's one definition of a
model call). A site is ROUTED when its spawn goes through a door that reaches
claude_failover.run: fleet_door (its plan branches call it), fleet-claude.sh (its plan
branch execs claude-failover.sh), claude-failover.sh, or claude_failover itself.
  .py  file level: the code (AST, not a comment) calls a door, and no subprocess/os call
       spawns a `[claude, ..., -p]` argv literal, the head a "claude" string or a name
       bound to one (`CLAUDE = "claude"`, `os.environ.get(..., "claude")`). BLIND SPOT: a
       file that calls a door AND spawns raw through an argv held in a variable
       (`cmd = [...]; subprocess.run(cmd)`) reads routed.
  .sh  door tokens are replaced by a neutral word and call_sites.sh_calls must then see
       nothing. Two shapes the detector cannot see are checked here as well: a *CLAUDE*
       variable assigned a bare `claude` (the KIPI_FLEET_API_KEYS=0 fallback that every
       `$FLEET_CLAUDE -p` line then runs raw), and a `claude "$@"` passthrough.

THE LIST ONLY SHRINKS: a row whose file no longer spawns raw fails as stale, and the row
count may not pass CEILING. A new raw site fails until it is routed.
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "plugins" / "kipi-core"))
from voiceloop import call_sites as cs  # noqa: E402

# path -> why it is not routed yet. Rows leave; none are added without a review question.
EXCEPTIONS = {
    "plugins/kipi-core/voiceloop/prompt_render.py":
        "the engine, shipped in a plugin that cannot import q-system; every caller hands "
        "it run= (fleet_door.runner here, generate._measured_run in consulting, both "
        "fail over), so its default subprocess.run spawn is the bare-engine fallback",
    # The two below route through claude-failover.sh; the raw line is the fallback for a
    # test skeleton that copied the script without the helper (21 suites do), loud on
    # stderr. They leave when those suites copy claude_failover.py too.
    "q-system/.q-system/scripts/linear-worker.sh":
        "raw only when claude_failover.py is not beside it (single-file test skeletons)",
    "q-system/.q-system/scripts/pr-review-agent.sh":
        "raw only when claude_failover.py is not beside it (single-file test skeletons)",
}
CEILING = 3
# What keeps the two shell rows honest: their routed line must stay.
ROUTED_LINE = {"q-system/.q-system/scripts/linear-worker.sh": "--caller linear-worker -- claude",
               "q-system/.q-system/scripts/pr-review-agent.sh": "--caller pr-review-agent -- claude"}

# The login doors: their tokens in command position are not a raw spawn.
_SH_DOOR = re.compile(
    r"""(\S*/)?((fleet-claude|claude-failover)\.sh|claude_failover\.py)|\$\{?(KIPI_)?FLEET_CLAUDE\}?""")
# FLEET_CLAUDE="env -u ANTHROPIC_API_KEY claude": the variable every worker line runs.
_SH_RAW_ASSIGN = re.compile(
    r"""^\s*(export\s+)?[A-Z_]*CLAUDE[A-Z_]*=["']?(env\s+(-u\s+\S+\s+)*)?(\S*/)?claude["'\s]*$""")
# exec env -u K "${KIPI_CLAUDE_BIN:-claude}" "$@": a pass-through with no -p on the line.
# Anchored on COMMAND position: the key door's `exec python3 "$HELPER" exec -- claude "$@"`
# hands claude to fleet_api_key.py, which bills an API key, not a login.
_SH_PASSTHROUGH = re.compile(
    r"""^\s*(exec\s+)?(env\s+(-u\s+\S+\s+)*)?["']?(\$\{\w*CLAUDE\w*:-claude\}|(\S*/)?claude)["']?\s+["']?\$@""")
_PY_DOOR_MODULES = {"fleet_door": {"run", "run_for_caller", "runner", "runner_for_caller"},
                    "claude_failover": {"run", "runner"}}
_SPAWNS = {("subprocess", "run"), ("subprocess", "Popen"), ("subprocess", "check_output"),
           ("subprocess", "call"), ("subprocess", "check_call")}


def _is_door_call(node):
    f = node.func
    return (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name)
            and f.attr in _PY_DOOR_MODULES.get(f.value.id, ()))


def _claude_names(tree):
    """Names bound to the binary: `CLAUDE = "claude"` or `os.environ.get(..., "claude")`,
    this repo's own idiom (audhd-output-eval.py, skill-trigger-eval.py; round 1 minor)."""
    def names_claude(v):
        if isinstance(v, ast.Constant):
            return str(v.value).endswith("claude")
        return isinstance(v, ast.Call) and any(names_claude(a) for a in v.args)
    return {t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) and names_claude(n.value)
            for t in n.targets if isinstance(t, ast.Name)}


def _is_raw_spawn(node, claude_names=frozenset()):
    f = node.func
    if not (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name)):
        return False
    if (f.value.id, f.attr) not in _SPAWNS and not (f.value.id == "os" and f.attr.startswith("exec")):
        return False
    argv = node.args[0] if node.args else None
    if not isinstance(argv, (ast.List, ast.Tuple)) or not argv.elts:
        return False
    head = argv.elts[0]
    flags = {e.value for e in argv.elts if isinstance(e, ast.Constant)}
    is_claude = ((isinstance(head, ast.Constant) and str(head.value).endswith("claude"))
                 or (isinstance(head, ast.Name) and head.id in claude_names))
    return is_claude and bool(flags & {"-p", "--print"})


def py_raw(text):
    tree = ast.parse(text)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    names = _claude_names(tree)
    if any(_is_raw_spawn(n, names) for n in calls):
        return True
    return not any(_is_door_call(n) for n in calls)


def sh_raw(text):
    for line in cs._logical_lines(text):
        # A line that names a door hands `claude` to it as an argument: routed.
        if line.lstrip().startswith("#") or _SH_DOOR.search(line):
            continue
        if _SH_RAW_ASSIGN.match(line) or _SH_PASSTHROUGH.search(line):
            return True
    return cs.sh_calls(_SH_DOOR.sub("LOGIN_DOOR", text))


def raw_sites(root):
    """Tracked .py/.sh outside tests that spawn `claude` on a login without the failover."""
    found = set()
    for rel in cs.tracked(root):
        if cs._TEST_DIR.search(rel) or cs._SCRATCH.search(rel):
            continue
        path = root / rel
        if not path.is_file():
            continue
        text = path.read_text(errors="replace")
        if rel.endswith(".py"):
            if cs.py_calls(text) and py_raw(text):
                found.add(rel)
        elif cs.sh_calls(text) or sh_raw(text):
            if sh_raw(text):
                found.add(rel)
    return found


def test_no_raw_claude_caller_outside_the_exceptions():
    raw = raw_sites(ROOT)
    new = raw - set(EXCEPTIONS)
    assert not new, ("these spawn `claude` on a login with no failover; route them "
                     "through fleet_door / claude_failover.run / claude-failover.sh: %s"
                     % sorted(new))


def test_the_exception_list_only_shrinks():
    stale = {p for p in EXCEPTIONS if (ROOT / p).exists() and p not in raw_sites(ROOT)}
    assert not stale, "routed now, remove the row and lower CEILING: %s" % sorted(stale)
    assert len(EXCEPTIONS) <= CEILING
    for rel, line in ROUTED_LINE.items():
        assert "claude-failover.sh " + line in (ROOT / rel).read_text(), rel


def test_the_python_and_shell_doors_reach_the_failover():
    # fleet_door is the door eight Python sites count as routed through; it has to call
    # the failover itself, or the census passes them on a door that does not fail over.
    tree = ast.parse((ROOT / "q-system/.q-system/scripts/fleet_door.py").read_text())
    assert any(isinstance(n, ast.Call) and _is_door_call(n)
               and n.func.value.id == "claude_failover" for n in ast.walk(tree))
    assert not sh_raw((ROOT / "q-system/.q-system/scripts/fleet-claude.sh").read_text())


# The instrument has to be able to fail. Each shape below was a real raw spawn on main.
def test_census_sees_each_raw_shape_and_passes_each_door():
    assert py_raw('import subprocess\nsubprocess.run(["claude", "-p", x])')
    assert py_raw('import subprocess\ncmd = ["claude", "-p"]\nsubprocess.run(cmd)')
    assert not py_raw('import fleet_door\nfleet_door.run(["claude", "-p", x], actor="a")')
    assert not py_raw('claude_failover.run(["claude", "-p", x], caller="a")')
    assert py_raw('claude_failover.run(c, caller="a")\nsubprocess.run(["claude", "-p", x])')
    assert py_raw('import fleet_door\nCLAUDE = os.environ.get("X", "claude")\n'
                  'fleet_door.run([CLAUDE, "-p", x], actor="a")\nsubprocess.run([CLAUDE, "-p", x])')
    assert sh_raw('env -u ANTHROPIC_API_KEY claude -p "$p"')
    assert sh_raw('  FLEET_CLAUDE="env -u ANTHROPIC_API_KEY claude"')
    assert sh_raw('exec env -u ANTHROPIC_API_KEY "${KIPI_CLAUDE_BIN:-claude}" "$@"')
    assert not sh_raw('$FLEET_CLAUDE -p "$p" </dev/null')
    assert not sh_raw('bash "$HERE/claude-failover.sh" --caller w -- claude -p "$p"')
    assert not sh_raw('  FLEET_CLAUDE="bash $SCRIPT_DIR/claude-failover.sh --caller w -- claude"')
