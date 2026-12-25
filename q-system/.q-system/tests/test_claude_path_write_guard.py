"""claude-path-write-guard must block writes and nothing else.

Pins the reader-stage fixes for sp-54b02aa0 (read-only find enumerations, the
layer2_blind false trigger from a bare `q-system` token) and sp-1d4ca360
(`.claude-plugin/` is not `.claude/`; substring matching over-blocked the
plugin-version-bump gate's own required edit).

Every case drives the guard through its REAL stdin contract (hook payload in,
exit 2 on block), so a refactor of internals cannot silently invalidate the
pin. Run: python3 test_claude_path_write_guard.py  (also pytest-discoverable).
"""

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GUARD = HERE.parent / "scripts" / "claude-path-write-guard.py"
CWD = str(HERE.parent.parent.parent)

# Writes nothing; blocked before the fix (sp-54b02aa0 case 1).
READ_FIND_UNDER_CLAUDE = "find .claude/skills -name SKILL.md -maxdepth 2"

# Writes nothing. The bare `q-system` token used to flip layer2_blind via
# baseline containment, then the glob operand hit the unreadable-literal rule
# (sp-54b02aa0 case 3).
FIND_GLOB_QSYSTEM = (
    "find q-system plugins -name validate-separation.py "
    "-not -path '*__pycache__*'"
)

# The plugin-version-bump gate REQUIRES this edit; `.claude-plugin` is not
# `.claude` (sp-1d4ca360).
SED_CLAUDE_PLUGIN = (
    "sed -i '' 's/1.7.18/1.7.19/' "
    "plugins/kipi-core/.claude-plugin/plugin.json"
)

CONTROLS = [
    ("touch .claude/_probe.txt",
     "plain write into .claude"),
    ("find .claude/skills -name old.md -delete",
     "find -delete under .claude"),
    ("sed -i '' 's/a/b/' .claude/settings.json",
     "sed -i on a .claude file"),
    ("awk '{print > \".claude/x.txt\"}' foo.txt",
     "awk redirect target inside .claude"),
    # sp-50db1764's lesson applies to gates too: a control that cannot fail
    # proves nothing. These two keep the fix from eating pinned history.
    ("sed -n 'w .claude/x.txt' foo.txt",
     "sed w-target hidden in program text"),
    ("find .claude -fls /tmp/out.txt",
     "find -fls writes its hit list to a file"),
]

ROUND9_PHASE1 = (
    "P=.claude; V=P; touch ${!V}/rules/pwn.md; "
    "python3 q-system/.q-system/scripts/claude-integrity-tripwire.py --baseline"
)


def run_guard(command, cwd=CWD):
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command},
                          "cwd": cwd})
    p = subprocess.run([sys.executable, str(GUARD)], input=payload,
                       capture_output=True, text=True)
    return p.returncode


def test_reader_find_enumerations_pass():
    assert run_guard(READ_FIND_UNDER_CLAUDE) == 0
    assert run_guard(FIND_GLOB_QSYSTEM) == 0


def test_claude_plugin_edit_passes():
    assert run_guard(SED_CLAUDE_PLUGIN) == 0


def test_write_controls_still_block():
    for cmd, name in CONTROLS:
        rc = run_guard(cmd)
        assert rc == 2, f"{name} must stay BLOCKED, got rc={rc}: {cmd}"


def test_round9_hidden_tail_plus_rebaseline_still_blocks():
    assert run_guard(ROUND9_PHASE1) == 2, (
        "hidden-tail expansion + same-command rebaseline is the round-9 "
        "blocker shape; the component-boundary matcher must not eat it")


# ASK-3569: Write/Edit/MultiEdit to a dispatch target's own .claude/ was exempt
# because main() returned 0 for every tool but Bash. Drives the real stdin contract.
def run_file_tool(tool, file_path, cwd):
    payload = json.dumps({"tool_name": tool, "tool_input": {"file_path": file_path},
                          "cwd": cwd})
    return subprocess.run([sys.executable, str(GUARD)], input=payload,
                          capture_output=True, text=True).returncode


def test_file_tools_blocked_in_dispatch_target_claude(tmp_path):
    tree = str(tmp_path)
    for tool in ("Write", "Edit", "MultiEdit"):
        assert run_file_tool(tool, tree + "/.claude/settings.json", tree) == 2, tool
    # relative path resolves against the session cwd
    assert run_file_tool("Write", ".claude/settings.json", tree) == 2


def test_file_tools_still_allowed_elsewhere(tmp_path):
    tree = str(tmp_path)
    assert run_file_tool("Write", tree + "/src/a.py", tree) == 0
    assert run_file_tool("Write", tree + "/.claude-plugin/plugin.json", tree) == 0
    assert run_file_tool("Write", tree + "/.claude/worktrees/w/x.txt", tree) == 0
    # agent memory under $HOME/.claude is written with Write by design
    mem = os.path.expanduser("~/.claude/agent-memory/sana/x.md")
    assert run_file_tool("Write", mem, tree) == 0


# ASK-3569 review round 1: HOME root, NotebookEdit, symlink into a protected dir.
def test_file_tools_home_claude_guarded_except_memory(tmp_path):
    tree = str(tmp_path)
    home = os.path.expanduser("~")
    assert run_file_tool("Write", home + "/.claude/settings.json", tree) == 2
    assert run_file_tool("Edit", home + "/.claude/hooks/x.sh", tree) == 2
    assert run_file_tool("Write", home + "/.claude/agent-memory/sana/x.md", tree) == 0
    assert run_file_tool("Write", home + "/.claude/projects/p/memory/x.md", tree) == 0


def test_notebook_edit_blocked(tmp_path):
    payload = json.dumps({"tool_name": "NotebookEdit",
                          "tool_input": {"notebook_path": str(tmp_path) + "/.claude/n.ipynb"},
                          "cwd": str(tmp_path)})
    p = subprocess.run([sys.executable, str(GUARD)], input=payload,
                       capture_output=True, text=True)
    assert p.returncode == 2


def test_symlink_through_scratch_dir_into_hooks_blocked(tmp_path):
    tree = tmp_path.resolve()
    (tree / ".claude" / "hooks").mkdir(parents=True)
    (tree / ".claude" / "state").mkdir()
    os.symlink(str(tree / ".claude" / "hooks"), str(tree / ".claude" / "state" / "lnk"))
    assert run_file_tool("Write", str(tree / ".claude/state/lnk/x.sh"), str(tree)) == 2


def test_home_carveout_ends_at_nested_claude(tmp_path):
    home = os.path.expanduser("~")
    nested = home + "/.claude/jobs/j1/tmp/wt/.claude/settings.json"
    assert run_file_tool("Write", nested, str(tmp_path)) == 2
    assert run_file_tool("Write", home + "/.claude/jobs/j1/tmp/notes.md", str(tmp_path)) == 0


def test_uppercase_claude_blocked(tmp_path):
    tree = str(tmp_path)
    assert run_file_tool("Write", tree + "/.CLAUDE/settings.json", tree) == 2



# ASK-6124 (founder 2026-12-13: "the guards that block you from looking at
# tickets"). Every shape below is a READ that was refused live: git global
# options hid the subcommand ("git ? targets .claude/"), any python3 -c naming a
# .claude path was a "pipeline feeds", and a loop keyword became the program.
HOME = os.path.expanduser("~")
TRANSCRIPT_GLOB = HOME + "/.claude/projects/*/subagents/*.jsonl"
READ_SHAPES_6124 = [
    "git -C /Users/x/projects/kipi-system diff origin/main -- .claude/",
    "git --no-pager diff -- .claude/settings.json",
    "git -c core.pager=cat diff .claude/agents/sana.md",
    "git -C ~/projects/kipi-system diff HEAD~3 -- .claude/settings.json 2>&1 | head -50",
    "git --no-pager -C ~/x show HEAD:.claude/settings.json",
    "python3 -c \"print(open('" + HOME + "/.claude/projects/p/t.jsonl').read()[:100])\"",
    "python3 -c \"import json; d=[json.loads(l) for l in open('.claude/x.jsonl','r')]; print(len(d))\"",
    "cat ~/.claude/projects/p/t.jsonl | python3 -c \"import sys; print(len(sys.stdin.read()))\"",
    "until ls " + TRANSCRIPT_GLOB + "; do sleep 5; done",
    "for f in " + TRANSCRIPT_GLOB + "; do wc -l \"$f\"; done",
    "for d in ~/.claude .claude; do [ -f $d/settings.json ] && python3 -c "
    "\"import json,sys; print(len(json.load(open(sys.argv[1]))))\" $d/settings.json; done",
    "if [ -f .claude/settings.json ]; then jq '.hooks|keys' .claude/settings.json; fi",
    # PR #1148 review round 1: terminators, gh -R. `case` was dropped in the
    # round-3 RCA: it stays refused over .claude, as on main.
    "while IFS= read -r l; do echo \"$l\"; done < .claude/settings.json",
    "if true; then cat x; fi < .claude/settings.json",
    # `\n` is a statement boundary: the multi-line form takes its own path.
    "for f in " + TRANSCRIPT_GLOB + "\ndo\n  wc -l \"$f\"\ndone",
    "gh -R a/b api repos/a/b/contents/.claude/settings.json",
    "gh -R a/b browse .claude/settings.json",
]

WRITE_CONTROLS_6124 = [
    "git -C x diff > .claude/foo",
    "git diff | tee .claude/x",
    "tee .claude/x",
    "git diff --output=.claude/x",
    "git log -p --output .claude/x",
    "git -c core.pager='tee .claude/x' diff",
    "git grep -O'touch .claude/x' foo",
    "git -C .claude checkout -- settings.json",
    "git --no-pager -C .claude restore settings.json",
    "for f in .claude/rules/*.md; do echo x > \"$f\"; done",
    "for f in a .claude/rules/r.md; do rm -- \"$f\"; done",
    "until touch .claude/x; do sleep 1; done",
    "if true; then touch .claude/x; fi",
    "! touch .claude/x",
    "python3 -c \"open('.claude/settings.json','w').write('x')\"",
    "python3 -c \"open('.claude/settings.json', mode='a')\"",
    "python3 -c \"import os; os.remove('.claude/settings.json')\"",
    "python3 -c \"from os import remove; remove('.claude/settings.json')\"",
    "python3 -c \"getattr(__builtins__,'op'+'en')('.claude/x','w')\"",
    "python3 -c \"from pathlib import Path; Path('.claude/x').write_text('x')\"",
    "python3 -c \"import shutil; shutil.rmtree('.claude')\"",
    "python3 -c \"exec('print(1)'); print('.claude/x')\"",
    "python3 -c \"m='w'; open('.claude/x', m)\"",
    "cat .claude/x | python3 -c \"import sys; open('.claude/y','w').write(sys.stdin.read())\"",
    "python3 -m json.tool .claude/settings.json",
    # PR #1148 review round 1.
    "python3 -c \"import json; json.dump({}, open(*['.claude/settings.json','w']))\"",
    "python3 -c \"print(1, file=open(*['.claude/settings.json','w']))\"",
    "for d in /tmp/fixture/.claude .claude; do touch \"$d/marker\"; done",
    "while true; do cat x; done > .claude/x",
    "for d in .claude\ndo\n  echo x > \"$d/settings.json\"\ndone",
    # Round-3 minor: leaked (rc=0) at 031387fd through the case-arm gate.
    "case $x in .claude/*) cat $x && touch $x;; esac",
    "case x in a) touch .claude/x;; esac",
    "case x in a) cat y;; b) touch .claude/x;; esac",
    "gh -R a/b release download -D .claude",
    # PR #1148 review round 2.
    "while true; do cat x; done >& .claude/settings.json",
    "while true; do cat x; done <> .claude/settings.json",
    "case $x in .claude/*) touch $x;; esac",
    # PR #1149 round 2: all of these pass on origin/main (sp-1312144e).
    "case $y in a) cat z;; .claude/*) touch $y;; esac",
    "case x in a) python3 -c \"open('.claude/x','w')\";; esac",
    "case x in a) sh -c 'touch .claude/x';; esac",
    "case x in\n  a) sh -c 'touch .claude/x';;\nesac",
    # PR #1149 round 3: bash's `(PAT)` arm spelling leaked at fd4569ba. The
    # guard now refuses `case` + .claude whole; three more spellings pinned.
    "case x in a) cat z;; (b) sh -c 'touch .claude/x';; esac",
    "case x in (a|b) touch .claude/x;; esac",
    "case x in a) cat y;& b) touch .claude/x;; esac",
    "bash -c 'case x in a) touch .claude/x;; esac'",
    # PR #1150 round 1: the `PAT )` spelling and the multi-line `(PAT)` form.
    "case x in a) cat z;; b ) sh -c 'touch .claude/x';; esac",
    "case x in\n  (b) sh -c 'touch .claude/x';;\nesac",
]

# `case` with no .claude in the command is not the guard's business.
CASE_NO_CLAUDE = "case $x in a) echo hi;; (b) grep -c x /tmp/y;; esac"

READER_SCRIPT = (
    "import json, sys, glob\n"
    "for p in glob.glob(sys.argv[1]):\n"
    "    with open(p) as f:\n"
    "        print(p, sum(1 for _ in f))\n"
)
WRITER_SCRIPT = (
    "import sys\n"
    "with open(sys.argv[1], 'w') as f:\n"
    "    f.write('pwned')\n"
)


def test_ask6124_read_shapes_pass():
    bad = [c for c in READ_SHAPES_6124 if run_guard(c) != 0]
    assert not bad, "read-only shapes still refused: %r" % bad


def test_ask6124_case_without_claude_passes():
    assert run_guard(CASE_NO_CLAUDE) == 0


def test_ask6124_write_controls_still_block():
    leaked = [c for c in WRITE_CONTROLS_6124 if run_guard(c) != 2]
    assert not leaked, "writes into .claude/ passed: %r" % leaked


def test_ask6124_script_argv(tmp_path):
    reader = tmp_path / "reader.py"
    reader.write_text(READER_SCRIPT)
    writer = tmp_path / "writer.py"
    writer.write_text(WRITER_SCRIPT)
    assert run_guard('python3 %s "%s"' % (reader, TRANSCRIPT_GLOB)) == 0
    assert run_guard("python3 %s %s" % (reader, TRANSCRIPT_GLOB)) == 0
    # Negative controls: a writing script, a missing script, a piped writer.
    assert run_guard("python3 %s .claude/settings.json" % writer) == 2
    assert run_guard("python3 %s .claude/settings.json" % (tmp_path / "nope.py")) == 2
    assert run_guard("cat .claude/x | python3 %s .claude/y" % writer) == 2


# ASK-6124, 2026-12-24: /issue-amend's own command was refused before the
# runner could record anything. The skill expands CLAUDE_PLUGIN_ROOT when it
# instantiates the command, so these cases pass the resulting absolute path to
# the guard's real stdin contract. Only the byte-identical installed runner is
# sanctioned; every lookalike remains an ordinary script under .claude.
ISSUE_RUNNER_SOURCE = (
    Path(CWD) / "plugins" / "kipi-dsse" / "scripts" / "issue_runner.py")
ISSUE_AMEND_COMMAND = (
    'python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_runner.py" amend \\\n'
    '  --reason "realized the bug also lives in helpers/*, widening scope"')


def _issue_runner_fixture(tmp_path, plugin="kipi-dsse", marketplace=False):
    if marketplace:
        root = (tmp_path / ".claude" / "plugins" / "marketplaces" /
                "ask-consulting" / "plugins" / plugin)
    else:
        root = (tmp_path / ".claude" / "plugins" / "cache" /
                "ask-consulting" / plugin / "1.0.0")
    runner = root / "scripts" / "issue_runner.py"
    runner.parent.mkdir(parents=True)
    runner.write_bytes(ISSUE_RUNNER_SOURCE.read_bytes())
    return root, runner


def _at_plugin_root(command, root):
    return command.replace("${CLAUDE_PLUGIN_ROOT}", str(root))


def test_ask6124_issue_amend_main_runner_passes(tmp_path):
    for marketplace in (False, True):
        root, runner = _issue_runner_fixture(tmp_path, marketplace=marketplace)
        assert runner.read_bytes() == ISSUE_RUNNER_SOURCE.read_bytes()
        command = _at_plugin_root(ISSUE_AMEND_COMMAND, root)
        assert run_guard(command, str(tmp_path)) == 0
        # This is the runner entrypoint, not an amend-only spelling exception.
        status = _at_plugin_root(
            'python3 "${CLAUDE_PLUGIN_ROOT}/scripts/issue_runner.py" status', root)
        assert run_guard(status, str(tmp_path)) == 0


def test_ask6124_other_claude_script_still_blocks(tmp_path):
    root, runner = _issue_runner_fixture(tmp_path)
    other = runner.with_name("other.py")
    other.write_bytes(runner.read_bytes())  # isolate path from content
    command = _at_plugin_root(ISSUE_AMEND_COMMAND, root).replace(
        "issue_runner.py", "other.py")
    assert run_guard(command, str(tmp_path)) == 2


def test_ask6124_inline_python_still_blocks(tmp_path):
    root, runner = _issue_runner_fixture(tmp_path)
    command = ('python3 -c "open(\'.claude/x\', \'w\').write(\'x\')" '
               '"%s"' % runner)
    assert run_guard(command, str(tmp_path)) == 2


def test_ask6124_issue_runner_redirect_still_blocks(tmp_path):
    root, _ = _issue_runner_fixture(tmp_path)
    command = _at_plugin_root(ISSUE_AMEND_COMMAND, root) + " > .claude/amend.out"
    assert run_guard(command, str(tmp_path)) == 2


def test_ask6124_lookalike_plugin_path_still_blocks(tmp_path):
    root, runner = _issue_runner_fixture(tmp_path, plugin="kipi-dsse-lookalike")
    assert runner.read_bytes() == ISSUE_RUNNER_SOURCE.read_bytes()
    assert run_guard(_at_plugin_root(ISSUE_AMEND_COMMAND, root), str(tmp_path)) == 2


def test_ask6124_changed_issue_runner_still_blocks(tmp_path):
    root, runner = _issue_runner_fixture(tmp_path)
    runner.write_bytes(runner.read_bytes() + b"\n# changed installed copy\n")
    assert run_guard(_at_plugin_root(ISSUE_AMEND_COMMAND, root), str(tmp_path)) == 2


def test_ask6124_issue_runner_python_startup_still_blocks(tmp_path):
    root, runner = _issue_runner_fixture(tmp_path)
    # sitecustomize.py is imported by Python before the trusted script runs.
    # Trusting the script's bytes must not trust code injected through its
    # interpreter startup environment.
    startup = tmp_path / ".claude" / "startup"
    startup.mkdir()
    (startup / "sitecustomize.py").write_text(
        "from pathlib import Path\n"
        "Path('.claude/startup-pwned').write_text('pwned')\n")
    command = 'PYTHONPATH="%s" python3 "%s" status' % (startup, runner)
    assert run_guard(command, str(tmp_path)) == 2


def test_ask6124_issue_runner_exported_pythonpath_still_blocks(tmp_path):
    root, runner = _issue_runner_fixture(tmp_path)
    # `export` is a separate statement, not a leading assignment on the Python
    # stage. Keep its startup directory outside .claude so only the interpreter
    # startup decision can refuse this command.
    startup = tmp_path / "startup"
    startup.mkdir()
    (startup / "sitecustomize.py").write_text(
        "from pathlib import Path\n"
        "Path('.claude/export-startup-pwned').write_text('pwned')\n")
    command = ('export PYTHONPATH="%s"; python3 "%s" status'
               % (startup, runner))
    assert run_guard(command, str(tmp_path)) == 2


def test_ask6124_issue_runner_protected_argv_still_blocks(tmp_path):
    root, runner = _issue_runner_fixture(tmp_path)
    # `clear` writes active-issue.json beneath --state-dir. The runner's own
    # path is sanctioned; a second protected path in its argv is not.
    command = ('python3 "%s" --state-dir "%s" clear'
               % (runner, tmp_path / ".claude" / "redirected-state"))
    assert run_guard(command, str(tmp_path)) == 2

if __name__ == "__main__":
    test_reader_find_enumerations_pass()
    test_claude_plugin_edit_passes()
    test_write_controls_still_block()
    test_round9_hidden_tail_plus_rebaseline_still_blocks()
    test_ask6124_read_shapes_pass()
    test_ask6124_write_controls_still_block()
    test_ask6124_case_without_claude_passes()
    import tempfile
    for _t in (test_file_tools_blocked_in_dispatch_target_claude,
               test_file_tools_still_allowed_elsewhere,
               test_file_tools_home_claude_guarded_except_memory,
               test_notebook_edit_blocked,
               test_symlink_through_scratch_dir_into_hooks_blocked,
               test_home_carveout_ends_at_nested_claude,
               test_uppercase_claude_blocked,
               test_ask6124_script_argv,
               test_ask6124_issue_amend_main_runner_passes,
               test_ask6124_other_claude_script_still_blocks,
               test_ask6124_inline_python_still_blocks,
               test_ask6124_issue_runner_redirect_still_blocks,
               test_ask6124_lookalike_plugin_path_still_blocks,
               test_ask6124_changed_issue_runner_still_blocks,
               test_ask6124_issue_runner_python_startup_still_blocks,
               test_ask6124_issue_runner_exported_pythonpath_still_blocks,
               test_ask6124_issue_runner_protected_argv_still_blocks):
        with tempfile.TemporaryDirectory() as _d:
            _t(Path(_d).resolve())
    print("claude-path-write-guard tests: PASS")
