"""ASK-7106: skeleton gates run from the pinned kipi-system copy.

Founder, 2026-12-15: "Didn't we fix that, that all projects sync from the same place?"
Consulting's gates ran its own q-system copy, refreshed only by a founder-approved sync,
so merged gate fixes did not reach it for hours. These tests hold the fix:

  * the repo's template and its own settings wire no listed script through an
    instance path without the pinned path (the guard that keeps it fixed);
  * the check goes red on the fixture that does, and on a pinned gate whose
    fail-closed exit was dropped (it can fail);
  * the shell form really runs the pinned copy, falls back to the instance copy, and
    fails closed for a gate when both are missing;
  * the apply engine's census sees a repin as the same hook, and still sees a removal;
  * the fleet merge keeps exactly one pinned form;
  * enforced-claim-lint still sees which script a pinned hook invokes.

Fixtures are under fixtures/hook_pin/ and carry no machine paths. Every shell run uses
a temp HOME and a temp project dir, never the live ones.
"""
# Holds memory note no-tickets-on-the-old-setup (ASK-7149): every gate runs from the pinned origin/main copy, never an old one.
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

QS = Path(__file__).resolve().parents[1]
ROOT = QS.parents[1]
SCRIPTS = QS / "scripts"
FIX = Path(__file__).resolve().parent / "fixtures" / "hook_pin"
CHECK = SCRIPTS / "hook_pin.py"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hp = _load("hook_pin", CHECK)
REG = hp.load_registry()


def _check(*paths):
    return subprocess.run([sys.executable, str(CHECK), "check", *map(str, paths)],
                          capture_output=True, text=True)


# ---------------------------------------------------------------- the guard

def test_repo_settings_run_every_listed_script_from_the_pinned_copy():
    r = _check(ROOT / "settings-template.json", ROOT / ".claude" / "settings.json")
    assert r.returncode == 0, r.stdout


def test_check_is_red_on_an_instance_path_without_the_pinned_path():
    r = _check(FIX / "unpinned.settings.json")
    assert r.returncode == 1
    assert "exec_ticket_gate.py" in r.stdout
    assert "founder_route_gate.py" in r.stdout
    assert "miyo-research-gate.py" in r.stdout          # $HOME/projects/kipi-system spelling
    assert "claude-integrity-tripwire" not in r.stdout   # per_instance, never pinned
    assert "claude-path-write-guard" not in r.stdout     # the for-loop restorer is not an invocation


def test_check_is_red_on_a_pinned_gate_without_its_fail_closed_exit():
    r = _check(FIX / "gate-open.settings.json")
    assert r.returncode == 1
    assert "exec_ticket_gate.py" in r.stdout


def test_check_is_green_on_the_pinned_fixture():
    assert _check(FIX / "pinned.settings.json").returncode == 0


def test_repin_text_produces_the_pinned_fixture_and_is_idempotent():
    src = (FIX / "unpinned.settings.json").read_text()
    want = (FIX / "pinned.settings.json").read_text()
    got, _ = hp.repin_text(src, list(REG["scripts"]), REG)
    assert got == want
    again, _ = hp.repin_text(got, list(REG["scripts"]), REG)
    assert again == got


# ------------------------------------------------------------ the transform

def test_unpin_inverts_repin_for_every_template_hook():
    tpl = json.loads((ROOT / "settings-template.json").read_text())
    pinned = [c for _, _, c in hp.iter_hooks(tpl) if hp.parse_pinned(c)]
    assert len(pinned) >= len(REG["scripts"]) - 1   # every listed script the template wires
    for c in pinned:
        name = hp.parse_pinned(c).group("name")
        assert hp.repin(hp.unpin(c), name, REG, "PreToolUse" if "exit 2;" in c else "Stop") == c


def test_repin_refuses_what_it_cannot_invert():
    with pytest.raises(hp.PinError):
        hp.repin('KIPI_HOOK=x; python3 "$CLAUDE_PROJECT_DIR/q-system/.q-system/scripts/exec_ticket_gate.py"',
                 "exec_ticket_gate.py", REG)
    with pytest.raises(hp.PinError):   # two spellings of one script in one command
        hp.repin('python3 "$CLAUDE_PROJECT_DIR/q-system/.q-system/scripts/exec_ticket_gate.py" && '
                 'python3 $HOME/projects/kipi-system/q-system/.q-system/scripts/exec_ticket_gate.py',
                 "exec_ticket_gate.py", REG)


def test_registry_lists_existing_skeleton_scripts_and_no_excluded_one():
    for name in REG["scripts"]:
        assert (SCRIPTS / name).is_file(), name
    assert not set(REG["scripts"]) & set(REG["per_instance"])


# ------------------------------------------------------- the shell, for real

def _pinned_command(event):
    src = 'test -f "$CLAUDE_PROJECT_DIR/q-system/.q-system/scripts/exec_ticket_gate.py" && ' \
          'python3 -I "$CLAUDE_PROJECT_DIR/q-system/.q-system/scripts/exec_ticket_gate.py" --hook'
    return hp.repin(src, "exec_ticket_gate.py", REG, event)


def _tree(base, label):
    d = base / "q-system/.q-system/scripts"
    d.mkdir(parents=True)
    (d / "exec_ticket_gate.py").write_text("import sys; print(%r, sys.argv[1:])\n" % label)


def _run(cmd, home, proj):
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "CLAUDE_PROJECT_DIR": str(proj)}
    return subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, env=env)


def test_shell_runs_the_pinned_copy_when_it_exists(tmp_path):
    home, proj = tmp_path / "home", tmp_path / "proj"
    _tree(home / ".local/state/kipi/dispatch/kipi-system", "PINNED")
    _tree(proj, "INSTANCE")
    r = _run(_pinned_command("PreToolUse"), home, proj)
    assert r.returncode == 0 and r.stdout.startswith("PINNED") and "--hook" in r.stdout, r


def test_shell_falls_back_to_the_instance_copy(tmp_path):
    home, proj = tmp_path / "home", tmp_path / "proj"
    home.mkdir()
    _tree(proj, "INSTANCE")
    r = _run(_pinned_command("PreToolUse"), home, proj)
    assert r.returncode == 0 and r.stdout.startswith("INSTANCE"), r


def test_shell_fails_closed_for_a_gate_when_both_copies_are_missing(tmp_path):
    (tmp_path / "home").mkdir()
    (tmp_path / "proj").mkdir()
    r = _run(_pinned_command("PreToolUse"), tmp_path / "home", tmp_path / "proj")
    assert r.returncode == 2 and "the gate cannot run" in r.stderr, r


def test_shell_never_holds_a_stop_hook_open(tmp_path):
    (tmp_path / "home").mkdir()
    (tmp_path / "proj").mkdir()
    r = _run(_pinned_command("Stop"), tmp_path / "home", tmp_path / "proj")
    assert r.returncode != 2, r


# ------------------------------------------------------- the readers it moves

def test_apply_census_sees_a_repin_as_the_same_hook_and_a_removal_as_a_removal():
    eng = _load("apply_claude_changes", SCRIPTS / "apply_claude_changes.py")
    before = json.loads((FIX / "unpinned.settings.json").read_text())
    after = json.loads((FIX / "pinned.settings.json").read_text())
    assert eng._hook_entries(before) == eng._hook_entries(after)
    after["hooks"]["Stop"][0]["hooks"].pop(0)
    with pytest.raises(eng.Refusal):
        eng.ratchet_check({"hooks": eng._hook_entries(before)}, {"hooks": eng._hook_entries(after)})


def test_apply_repin_op_refuses_a_script_not_in_the_registry():
    eng = _load("apply_claude_changes", SCRIPTS / "apply_claude_changes.py")
    edit = {"op": "repin_hooks", "insert": "claude-integrity-tripwire.py", "file": ".claude/settings.json"}
    with pytest.raises(eng.Refusal):
        eng.apply_edit((FIX / "unpinned.settings.json").read_text(), edit, ".claude/settings.json")


def test_fleet_merge_keeps_one_pinned_form(tmp_path):
    inst = tmp_path / "settings.json"
    inst.write_text((FIX / "unpinned.settings.json").read_text())
    r = subprocess.run([sys.executable, str(ROOT / "kipi-settings-merge.py"),
                        str(ROOT / "settings-template.json"), str(inst)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    merged = json.loads(inst.read_text())
    assert not hp.unpinned(merged, REG)
    runs = [c for e, _, c in hp.iter_hooks(merged)
            if e == "PreToolUse" and "exec_ticket_gate.py" in c]
    # Two groups: the old tool name, and every tool of a Linear connector (ASK-6861).
    assert len(runs) == 2 and all(hp.parse_pinned(c) for c in runs)


def test_enforced_claim_lint_sees_the_script_a_pinned_hook_invokes():
    lint = _load("enforced_claim_lint", SCRIPTS / "enforced-claim-lint.py")
    assert "q-system/.q-system/scripts/exec_ticket_gate.py" in lint.command_targets(_pinned_command("PreToolUse"))


# ------------------------------------------------- moving a script back out

def test_new_setup_agent_hook_stays_on_the_instance_copy():
    # PR #1224 review, major: from the pinned copy new-setup-check.py read origin/main's
    # instance-registry.json (no machine-local rows) and passed an old-setup repo, exit 0.
    assert "new-setup-agent-hook.py" not in REG["scripts"]
    assert "new-setup-agent-hook.py" in REG["per_instance"]
    for f in (ROOT / "settings-template.json", ROOT / ".claude" / "settings.json"):
        for _, _, c in hp.iter_hooks(json.loads(f.read_text())):
            m = hp.parse_pinned(c)
            assert not (m and m.group("name") == "new-setup-agent-hook.py"), f


def test_unpin_text_restores_the_instance_form_and_refuses_a_listed_script():
    src = (FIX / "unpinned.settings.json").read_text()
    pinned = (FIX / "pinned.settings.json").read_text()
    reg = json.loads(json.dumps(REG))
    reg["scripts"].pop("exec_ticket_gate.py")
    back, counts = hp.unpin_text(pinned, ["exec_ticket_gate.py"], reg)
    assert counts == {"exec_ticket_gate.py": 1}
    tok = '"$CLAUDE_PROJECT_DIR/q-system/.q-system/scripts/exec_ticket_gate.py"'
    want = json.loads(src)["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    assert json.loads(back)["hooks"]["PreToolUse"][0]["hooks"][0]["command"] == want and tok in want
    with pytest.raises(hp.PinError):
        hp.unpin_text(pinned, ["exec_ticket_gate.py"], REG)


def test_unpin_text_handles_one_command_wired_on_two_matchers():
    # PR #1224 review r2: claude-path-write-guard.py is wired twice with one command.
    reg = json.loads(json.dumps(REG))
    reg["scripts"].pop("claude-path-write-guard.py")
    tpl = (ROOT / "settings-template.json").read_text()
    back, counts = hp.unpin_text(tpl, ["claude-path-write-guard.py"], reg)
    assert counts["claude-path-write-guard.py"] >= 2
    assert not any(hp.parse_pinned(c) and hp.parse_pinned(c).group("name") == "claude-path-write-guard.py"
                   for _, _, c in hp.iter_hooks(json.loads(back)))
