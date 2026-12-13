#!/usr/bin/env python3
"""ASK-7042: the skeleton's q-system/CLAUDE.md must pass the INSTALLED rule gate as an
instance's main checkout judges it.

THE SCAR. 2026-12-12, PR #1124 (ASK-1930) reworded one sentence of the "Session
Continuity" section of q-system/CLAUDE.md. In a kipi-system worktree the gate
grandfathers a section by merge-base(HEAD, origin/main), so after merge the new text
passed there. An instance's main checkout has no worktree baseline: it is judged
against the install baseline only, where the reworded section is NEW and has no
Rule-ID. The 2026-12-13 skeleton sync (consulting 0cab2f4d) carried it, and every
consulting Stop was refused (8 agents in one day; ASK-7045, ASK-7046, ASK-7047).

HOW IT JUDGES. The file is copied into a sandbox OUTSIDE any git tree and outside temp
space, so worktree_baseline() finds nothing and only the install baseline applies,
the same verdict an instance's main checkout gets. failing() is the gate's own
function, called read-only on the installed copy.

THE NEGATIVE CONTROL. The same check runs on the PR #1124 text of the section and must
come back red; without that, a green here could mean the check reads nothing.

CI has no installed gate, so the test skips there; it guards the local pre-merge run.
"""
import importlib.util
import os
import shutil
import subprocess
import uuid

import pytest

GATE = os.path.expanduser("~/.config/kipi/gate-locked/hooks/rule_gate.py")
REPO = subprocess.run(["git", "-C", os.path.dirname(os.path.abspath(__file__)), "rev-parse",
                       "--show-toplevel"], capture_output=True, text=True).stdout.strip()

# The PR #1124 wording, the exact section that refused every consulting Stop.
BAD_SECTION = (
    "\n## Session Continuity\n\n"
    "Read `memory/last-handoff.md` for prior session context. Run `/q-wrap` at end of day. "
    "`/q-morning` is the one-message day brief and does not detect missed wraps. "
    "PostCompact hook re-injects mode, loops, and voice reminders.\n"
)

pytestmark = pytest.mark.skipif(not os.path.isfile(GATE), reason="rule gate not installed (CI)")


@pytest.fixture(scope="module")
def gate():
    spec = importlib.util.spec_from_file_location("installed_rule_gate", GATE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if mod.load_baseline() is None:
        pytest.skip("installed rule gate has no baseline")
    return mod


@pytest.fixture
def sandbox():
    # Not tmp_path: the gate treats /tmp and /var/folders as temp space (see
    # test_rule_gate_tree_scope.py), and a sandbox inside a git tree would get a
    # worktree baseline instead of the install baseline.
    d = os.path.join(os.path.expanduser("~/.cache/kipi-rule-gate-tests"), "skel-" + uuid.uuid4().hex)
    os.makedirs(d)
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _judge(gate, folder, text):
    path = os.path.join(folder, "CLAUDE.md")
    with open(path, "w") as fh:
        fh.write(text)
    assert gate.tree_root(path) is None, "sandbox sits inside a git tree; the verdict would be wrong"
    # ONLY THE MISSING-RULE-ID VERDICT IS TRUSTED HERE (PR #1156 review, minor 1). Out of
    # tree, a relative 'Enforced by:' path resolves against the sandbox, so a correctly
    # wired section would read red here while an instance passes it. Enforcer wiring is
    # judged by the gate in the real tree; this test pins the class that broke the fleet.
    return [(h, w) for h, w in gate.failing(path, gate.read_text(path), gate.load_baseline(), {})
            if w == "no 'Rule-ID:' line"]


def test_skeleton_q_system_claude_md_passes(gate, sandbox):
    with open(os.path.join(REPO, "q-system", "CLAUDE.md")) as fh:
        text = fh.read()
    assert _judge(gate, sandbox, text) == []


def test_negative_control_reworded_section_is_refused(gate, sandbox):
    with open(os.path.join(REPO, "q-system", "CLAUDE.md")) as fh:
        text = fh.read()
    if "## Session Continuity" in text:
        pytest.fail("the moved section is back in q-system/CLAUDE.md")
    bad = _judge(gate, sandbox, text.rstrip("\n") + "\n" + BAD_SECTION)
    assert [h for h, _ in bad] == ["## Session Continuity"]
