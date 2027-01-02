"""The call-site detector, proved on a throwaway repo with real lines (ASK-2008)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

# Same import shape as the sibling engine tests: the package's parent on the
# path, so the suite runs from any cwd with no deployment tree on disk.
PKG_PARENT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PKG_PARENT not in sys.path:
    sys.path.insert(0, PKG_PARENT)
from voiceloop import call_sites as cs  # noqa: E402

# Real lines, copied from the scripts they came from, not typed for the test.
# The real files name the binary a few lines up; the detector needs that word.
BIN_LINE = 'binary = shutil.which("claude") or "claude"\n'  # linear-triage.py:380
PY_LINE = BIN_LINE + 'res = subprocess.run([binary, "-p", prompt],\n                     capture_output=True)\n'  # linear-triage.py:388
SH_LINE = ('  if run_bounded "$T" bash -c "cd \'$TREE\' && KIPI_AGENT=\'$A\' claude -p '
           '\\"\\$1\\" </dev/null >>\'$LOG\' 2>&1" _ "$PROMPT"; then\n    :\n  fi\n')  # linear-worker.sh:2074
POPEN_LINE = BIN_LINE + 'proc = subprocess.Popen(\n    [command, "-p", "--model", FABLE_MODEL],\n    stdin=subprocess.PIPE)\n'  # fable-escalate.py:313
# The two PR #413 round 1 misses, as they are written in the wild:
IFEXP_LINE = ('r = subprocess.run(\n    [CLAUDE_BIN if os.access(CLAUDE_BIN, os.X_OK) else "claude",\n'
              '     "-p", "--output-format", "json", "--model", MODEL, PROMPT])\n')  # claude_auth_probe.py:96
FIRST_LINE = 'CLAUDE_BIN = os.environ.get("CLAUDE_BIN", "claude")\nDEFAULT_ARGS = ["-p", "--permission-mode", "acceptEdits"]\n'  # executor.py:22

# automation/separate_suites.py in the consulting instance, 2026-12-24: the file
# classifies .claude/ paths and builds a pytest argv. The nested plugin fragment
# starts with pytest's own -p, which is not the model's --print.
PYTEST_PLUGIN_FRAGMENT = '''SKELETON = ("q-system/", "plugins/", ".claude/")
cmd = ([sys.executable, "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider",
        *([] if where.startswith("gtm/") else ["-p", "automation.skip_is_red"]),
        "-m", "not machine_local", *members])
'''


GIT_TAIL = '''import subprocess
NOTE = "claude -p is metered elsewhere"


def _git_bytes(cwd, *args, stdin=None, env=None):
    try:
        r = subprocess.run(["git", "--no-replace-objects", "-C", cwd, *args], input=stdin, env=env)
    except subprocess.TimeoutExpired:
        raise Keep(f"check failed (git {args[0]} timed out)") from None
    return r.stdout


def salvage(wt, tree, proof):
    args = ["commit-tree", tree, "-p", proof.head]
    for lost in proof.lost:
        args += ["-p", lost]
    args += ["-m", f"kept from {wt}"]
    return _git_bytes(wt, *args, env=None).decode().strip()
'''


def repo(tmp_path: Path, files: dict) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    return tmp_path


def test_real_call_shapes_are_seen_and_mentions_are_not(tmp_path):
    root = repo(tmp_path, {
        "a.py": "import subprocess\n" + PY_LINE,
        "b.sh": "#!/bin/bash\n" + SH_LINE,
        "c.py": "import subprocess\n" + POPEN_LINE,
        # unparseable under this Python, still a caller: the text fallback sees it
        "f.py": 'print "x"\nargv = [CLAUDE, "-p", prompt]\n',
        "d.sh": "#!/bin/bash\n# claude -p in a comment only\necho hi\n",
        "e.py": 'MSG = "we run claude -p here"\n',
        # pytest's own -p flag, the false positive a bare grep buys
        "g.py": 'argv = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]\n',
        # a variable before "-p" in a file that never names claude (round 1 minor 2)
        "h.py": 'argv = [ssh_bin, "-p", str(port), host]\n',
        "i.py": "import os, subprocess\n" + IFEXP_LINE,
        "j.py": "import os\n" + FIRST_LINE,
        # options between claude and -p, and a printed mention (round 1 minor 4)
        "k.sh": '#!/bin/bash\nclaude --model "$M" -p "$PROMPT" </dev/null\n',
        # path-qualified binary, and the long flag in Python (round 2 minors)
        "m.sh": '#!/bin/bash\n~/.local/bin/claude -p "$PROMPT" </dev/null\n',
        "n.py": 'import subprocess\nsubprocess.run(["claude", "--print", prompt])\n',
        "l.sh": '#!/bin/bash\necho "run: claude -p x"\nprintf "%s" "claude -p y"\n',
        # a real caller behind a pipe on an echo line (round 4 major)
        "o.sh": '#!/bin/bash\necho "$prompt" | claude --model sonnet --print > out.txt\n',
        # the line that took 16.8 s to reject under the old regex (round 4 minor)
        "p.sh": '#!/bin/bash\nclaude ' + " ".join("--flag%d value%d" % (i, i) for i in range(24)) + ' --model x\n',
        # round 5: a continued line IS a call; a quoted `;` and a sudo user are NOT
        "q.sh": '#!/bin/bash\nclaude \\\n  --model "$M" \\\n  -p "$PROMPT"\n',
        "r.sh": "#!/bin/bash\necho 'a; claude -p x'\nsudo -u claude /opt/svc/run.sh -p x\n",
        "s.sh": '#!/bin/bash\nxargs -I {} claude -p {} < prompts.txt\n',
        # a substitution inside an assignment runs the model (run_daily.sh:89 shape)
        "t.sh": '#!/bin/bash\nout="$(env -u ANTHROPIC_API_KEY "$CLAUDE_BIN" -p "$@" 2>&1)"; rc=$?\n',
        # a variable-held wrapper with flags (run_producer_job.sh:63), and a case
        # arm whose pattern looks like the binary (pr-review-agent.sh:876)
        "u.sh": '#!/bin/bash\nout="$($NO_SUPABASE -u ANTHROPIC_API_KEY "$CLAUDE_BIN" -p "$@" 2>&1)"\n',
        "v.sh": ('#!/bin/bash\ncase "$E" in\n  claude) run_bounded "$T" bash -c \\\n'
                 '     "cd \'$R\' && claude -p --model \'$M\' \\"\\$1\\" </dev/null > \'$2\' 2>&1" _ "$PROMPT" ;;\nesac\n'),
        # a case arm alone is a pattern, not a call
        "w.sh": '#!/bin/bash\ncase "$E" in\n  claude) echo yes ;;\nesac\n',
        # PR #418 round 1: a bare & separates; a comment ending in \ hides nothing
        "x.sh": '#!/bin/bash\nsleep 1 & claude -p "$PROMPT"\n',
        "y.sh": '#!/bin/bash\n# the call below is real \\\nclaude -p "$PROMPT"\n',
        "tests/t.py": "import subprocess\n" + PY_LINE,
        ".review-scratch/x.sh": "#!/bin/bash\n" + SH_LINE,
    })
    assert cs.call_sites(root) == {"a.py", "b.sh", "c.py", "f.py", "i.py", "j.py", "k.sh", "m.sh", "n.py", "o.sh", "q.sh", "s.sh", "t.sh", "u.sh", "v.sh", "x.sh", "y.sh"}


def test_a_pytest_plugin_fragment_is_not_a_model_call():
    assert cs.py_calls(PYTEST_PLUGIN_FRAGMENT) is False


def test_git_commit_tree_tail_is_not_a_model_call():
    assert cs.py_calls(GIT_TAIL) is False


def test_a_tail_added_behind_a_rule_a_program_is_not_a_model_call():
    text = '''NOTE = "claude -p is metered elsewhere"
def run(tree, proof):
    args = ["commit-tree", tree, "-p", proof.head]
    subprocess.run(["git", *args])
'''
    assert cs.py_calls(text) is False


@pytest.mark.parametrize("old,new", [
    pytest.param('["git", "--no-replace-objects"', '[CLAUDE_BIN, "--no-replace-objects"',
                 id="helper-head-is-a-variable"),
    pytest.param('["git", "--no-replace-objects"', '[tool, "--no-replace-objects"',
                 id="helper-head-is-unknown"),
    pytest.param('    return _git_bytes(wt, *args, env=None).decode().strip()',
                 '    if proof.keep:\n        return args\n'
                 '    return _git_bytes(wt, *args, env=None).decode().strip()',
                 id="args-are-also-returned"),
    pytest.param('def _git_bytes(cwd', 'def _unused_git_bytes(cwd',
                 id="helper-is-not-defined"),
    pytest.param('NOTE = "claude -p is metered elsewhere"',
                 'NOTE = "claude -p is metered elsewhere"\n_git_bytes = other',
                 id="helper-name-is-reassigned"),
    pytest.param('_git_bytes(wt, *args, env=None)', '_git_bytes(*args, env=None)',
                 id="star-fills-the-cwd-parameter"),
    pytest.param('NOTE = "claude -p is metered elsewhere"',
                 'NOTE = "claude -p is metered elsewhere"\nOTHER = ["claude", "-p", prompt]',
                 id="a-second-list-runs-claude"),
    pytest.param('    return _git_bytes(wt, *args, env=None).decode().strip()',
                 '    subprocess.run(args)\n'
                 '    return _git_bytes(wt, *args, env=None).decode().strip()',
                 id="args-are-passed-whole-to-subprocess"),
    pytest.param('    args = ["commit-tree", tree, "-p", proof.head]',
                 '    args += ["commit-tree", tree, "-p", proof.head]',
                 id="args-have-no-literal-assignment"),
    pytest.param('    args += ["-m", f"kept from {wt}"]',
                 '    args = make_args()',
                 id="args-are-also-assigned-from-a-call"),
    # The helper's name can stand for something else.
    pytest.param('def salvage(wt, tree, proof)', 'def salvage(wt, tree, proof, _git_bytes=None)',
                 id="helper-name-is-a-parameter"),
    pytest.param('    args = ["commit-tree"', '    def _git_bytes(cwd, *a, env=None):\n'
                 '        return run([cwd, *a])\n    args = ["commit-tree"',
                 id="helper-is-defined-again-inside"),
    pytest.param('def _git_bytes(cwd', '@swap\ndef _git_bytes(cwd', id="helper-is-decorated"),
])
def test_git_commit_tree_tail_stays_counted_when_the_proof_breaks(old, new):
    assert cs.py_calls(GIT_TAIL.replace(old, new)) is True


def test_ssh_can_run_the_model_so_it_stays_counted():
    assert cs.py_calls('r = run(["ssh", host, "claude", "-p", prompt])\n') is True


def test_a_list_with_git_at_its_head_is_not_a_model_call():
    assert cs.py_calls('NOTE = "claude"\nr = run(["git", "commit-tree", tree, "-p", parent])\n') is False


def test_a_long_flag_line_is_rejected_in_linear_time():
    import time
    line = "claude " + " ".join("--flag%d value%d" % (i, i) for i in range(40)) + " --model x\n"
    t = time.perf_counter()
    assert cs.sh_calls(line) is False
    assert time.perf_counter() - t < 0.05


def test_a_broken_repo_says_so(tmp_path):
    import pytest
    with pytest.raises(RuntimeError, match="git ls-files failed"):
        cs.tracked(tmp_path)  # not a git repo


def test_an_untracked_file_is_not_a_site_yet(tmp_path):
    root = repo(tmp_path, {"a.py": "import subprocess\n" + PY_LINE})
    (root / "later.py").write_text("import subprocess\n" + PY_LINE)
    assert cs.call_sites(root) == {"a.py"}


def test_check_reports_new_and_stale_but_not_absent(tmp_path):
    root = repo(tmp_path, {
        "a.py": "import subprocess\n" + PY_LINE,
        "b.sh": "#!/bin/bash\n" + SH_LINE,
        "wrapped.py": "x = 1\n",           # listed, present, no longer calls: stale
        "wrapper.py": "import subprocess\n" + PY_LINE,
    })
    new, stale = cs.check(root, {"a.py": "r", "wrapped.py": "r", "absent.py": "r"},
                          wrappers=["wrapper.py"])
    assert new == {"b.sh"}
    assert stale == {"wrapped.py"}  # absent.py is neither
