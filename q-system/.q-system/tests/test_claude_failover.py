"""claude_failover: an account that is out moves the work down the account list (ASK-6053).

RULE-2026-11-30-S: "Whenever one of them runs out, the other one should be the one to run on
as a backup." The switch rule and the account-list shape match the consulting writer (PR
#667). The stub `claude` answers by which account it runs under (CLAUDE_CONFIG_DIR's name,
unset = default), so each test reads which accounts ran from the stub's own call log. Every
account dir, the list, the state and the log are tmp_path paths created at run time.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import claude_failover as cf  # noqa: E402

# The live text, measured 2026-11-30.
WEEKLY = "You've hit your weekly limit · resets Dec 1 at 1pm (America/Los_Angeles)"
GATES = ["bash hooks/destructive-op-deny.sh", "python3 hooks/linear_gate.py"]

STUB = r"""#!/bin/bash
case "$(basename "${CLAUDE_CONFIG_DIR:-.claude}")" in
  .claude-bots) acct=bots; mode="${STUB_BOTS:-ok}" ;;
  .claude-routines) acct=routines; mode="${STUB_ROUTINES:-ok}" ;;
  *) acct=default; mode="${STUB_DEFAULT:-ok}" ;;
esac
echo "$acct" >> "$STUB_CALLS"
[ -n "${ANTHROPIC_API_KEY:-}" ] && echo "key-leaked" >> "$STUB_CALLS"
case "$mode" in
  ok) echo "answer from $acct" ;;
  weekly) echo "$STUB_WEEKLY"; exit 1 ;;
  weekly0) echo "$STUB_WEEKLY"; exit 0 ;;
  json429) echo '{"type":"result","is_error":true,"api_error_status":429,"result":"x"}' ;;
  expired) echo "Failed to authenticate: OAuth session expired" >&2; exit 1 ;;
  json401) echo '{"type":"result","is_error":true,"api_error_status":401,"result":"x"}' ;;
  forbid) echo "API Error: 403 model not available on this account"; exit 1 ;;
  overloaded) echo "API Error: 529 Overloaded. This is a server-side issue"; exit 1 ;;
  json400) echo '{"type":"result","is_error":true,"api_error_status":400,"result":"bad"}' ;;
  refuse) echo "I can't help with that."; exit 1 ;;
  mention) echo "Done. The client retries on a rate limit, see retry.py."; exit 0 ;;
  empty) exit 0 ;;
  slow) echo "agent line 1"; sleep 5; echo "agent line 2" ;;
esac
"""


def _settings(config_dir, commands):
    (config_dir / "settings.json").write_text(json.dumps({"hooks": {"PreToolUse": [
        {"matcher": "*", "hooks": [{"type": "command", "command": c} for c in commands]}]}}))


@pytest.fixture
def rig(tmp_path, monkeypatch):
    stub = tmp_path / "claude"
    stub.write_text(STUB)
    stub.chmod(0o755)
    # Real shape, not empty dirs (round 2 BLOCK): an account dir is a settings layer whose
    # hooks are the fleet's gates. All carry the same gates unless a test drops one.
    dirs = {}
    for name in (".claude", ".claude-bots", ".claude-routines"):
        d = tmp_path / name
        d.mkdir()
        _settings(d, GATES)
        dirs[name] = d
    listing = tmp_path / "claude-accounts.json"
    listing.write_text(json.dumps({"accounts": [str(dirs[".claude-bots"]),
                                                str(dirs[".claude-routines"]),
                                                str(dirs[".claude"])]}))
    calls = tmp_path / "calls.log"
    log = tmp_path / "failover.jsonl"
    monkeypatch.setenv("KIPI_CLAUDE_ACCOUNTS", str(listing))
    monkeypatch.setenv("KIPI_DEFAULT_CONFIG_DIR", str(dirs[".claude"]))
    monkeypatch.setenv("KIPI_CLAUDE_FAILOVER_LOG", str(log))
    monkeypatch.setenv("KIPI_CLAUDE_LOGIN_STATE", str(tmp_path / "state.json"))
    monkeypatch.setenv("STUB_CALLS", str(calls))
    monkeypatch.setenv("STUB_WEEKLY", WEEKLY)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-reach-the-child")

    class Rig:
        pass
    r = Rig()
    r.stub, r.dirs, r.log, r.tmp, r.listing = str(stub), dirs, log, tmp_path, listing
    r.calls = lambda: calls.read_text().split() if calls.exists() else []
    r.rows = lambda: [json.loads(x) for x in log.read_text().splitlines()]
    r.reset = lambda: calls.unlink() if calls.exists() else None
    return r


def _run(r, **kw):
    return cf.run([r.stub, "-p", "x"], caller="t", capture_output=True, text=True, **kw)


def _shell(r, script="claude-failover.sh", env=None):
    argv = ["bash", str(SCRIPTS / script)]
    if script == "claude-failover.sh":
        argv += ["--caller", "t", "--", r.stub]
    return subprocess.run(argv + ["-p", "x"], capture_output=True, text=True, env=env)


# ------------------------------------------------------ the account list ----
def test_the_shipped_list_has_pr_667s_shape_and_no_machine_path():
    doc = json.loads((SCRIPTS.parent / "config" / "claude-accounts.json").read_text())
    assert doc["accounts"] == ["~/.claude-bots", "~/.claude-routines", "~/.claude"]


def test_the_walk_starts_on_the_callers_account_then_follows_the_list(rig):
    order = [cf.label(a) for a in cf.walk(dict(os.environ))]
    assert order == ["default", "bots", "routines"]
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(rig.dirs[".claude-routines"])}
    assert [cf.label(a) for a in cf.walk(env)] == ["routines", "bots", "default"]


def test_a_listed_dir_that_does_not_exist_is_skipped(rig):
    shutil.rmtree(rig.dirs[".claude-bots"])
    assert [cf.label(a) for a in cf.walk(dict(os.environ))] == ["default", "routines"]


def test_the_walk_attempts_one_dir_per_claude_account(rig):
    gmail = {"oauthAccount": {"accountUuid": "u-gmail",
                              "emailAddress": "person@example.com"}}
    other = {"oauthAccount": {"accountUuid": "u-other",
                              "emailAddress": "other@example.com"}}
    # The default login lives beside its config dir; a named dir keeps its own.
    (rig.tmp / ".claude.json").write_text(json.dumps(gmail))
    (rig.dirs[".claude-bots"] / ".claude.json").write_text(json.dumps(gmail))
    (rig.dirs[".claude-routines"] / ".claude.json").write_text(json.dumps(other))
    assert [cf.label(a) for a in cf.walk(dict(os.environ))] == ["default", "routines"]


def test_the_interactive_login_runs_with_the_variable_unset(rig, monkeypatch):
    # PR #667, live 2026-11-30: ~/.claude NAMED as CLAUDE_CONFIG_DIR answered "OAuth
    # session expired" while the same login with the variable unset wrote.
    assert "CLAUDE_CONFIG_DIR" not in cf.env_for(str(rig.dirs[".claude"]),
                                                 {"CLAUDE_CONFIG_DIR": "x"})


# ----------------------------------------------------------- what moves ----
@pytest.mark.parametrize("mode", ["weekly", "json429", "expired", "json401", "weekly0"])
def test_this_accounts_usage_or_login_moves_the_run(rig, monkeypatch, mode):
    monkeypatch.setenv("STUB_DEFAULT", mode)
    p = _run(rig)
    assert (p.stdout.strip(), rig.calls()) == ("answer from bots", ["default", "bots"])
    row, = rig.rows()
    assert (row["account"], row["out"], row["failover"]) == ("bots", ["default"], "answered")
    assert "@" not in json.dumps(row) and "/" not in json.dumps(row["account"])


@pytest.mark.parametrize("mode", ["overloaded", "json400", "refuse", "empty", "forbid",
                                  "mention"])
def test_the_service_or_the_prompt_never_moves_the_run(rig, monkeypatch, mode):
    monkeypatch.setenv("STUB_DEFAULT", mode)
    _run(rig)
    assert rig.calls() == ["default"]


def test_the_walk_goes_down_the_whole_list(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    monkeypatch.setenv("STUB_BOTS", "expired")
    p = _run(rig)
    assert (p.stdout.strip(), rig.calls()) == ("answer from routines", ["default", "bots", "routines"])
    assert rig.rows()[0]["out"] == ["default", "bots"]


def test_every_account_out_returns_the_first_output(rig, monkeypatch, capsys):
    for k in ("STUB_DEFAULT", "STUB_BOTS", "STUB_ROUTINES"):
        monkeypatch.setenv(k, "weekly")
    p = _run(rig)
    assert p.stdout.strip() == WEEKLY and rig.calls() == ["default", "bots", "routines"]
    assert rig.rows()[0]["failover"] == "every account out"
    assert "every account out" in capsys.readouterr().err


def test_a_later_unrelated_failure_keeps_the_first_output(rig, monkeypatch):
    # Round 1 major 3: B's 403 replaced A's limit line and the outage detector went blind.
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    monkeypatch.setenv("STUB_BOTS", "forbid")
    assert _run(rig).stdout.strip() == WEEKLY
    assert rig.rows()[0]["failover"] == "bots failed otherwise, first output kept"


def test_a_later_timeout_keeps_the_first_output_and_its_row(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    monkeypatch.setenv("STUB_BOTS", "slow")
    assert _run(rig, timeout=4).stdout.strip() == WEEKLY  # under the stub's 5 s, room for a busy machine
    assert rig.rows()[0]["failover"] == "bots did not finish, first output kept"


def test_the_walk_stays_inside_the_callers_timeout(rig, monkeypatch):
    # Its own clock: with a real one, 0.6 s was all a busy machine had to start the stub.
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    now = iter([0.0, 59.5])
    monkeypatch.setattr(cf, "time", types.SimpleNamespace(**{**vars(time), "monotonic": lambda: next(now)}))
    _run(rig, timeout=60)
    assert rig.calls() == ["default"] and rig.rows()[0]["failover"] == "no time left"


def test_check_applies_to_the_answer(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    assert _run(rig, check=True).returncode == 0


def test_the_api_key_never_reaches_a_login_run(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    _run(rig)
    assert "key-leaked" not in rig.calls()


def test_a_mark_starts_the_next_run_past_the_account(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    _run(rig)
    rig.reset()
    _run(rig)
    assert rig.calls() == ["bots"]


# ------------------------------------------------------------ the gate ----
def test_no_move_to_an_account_missing_a_gate_hook(rig, monkeypatch):
    # Round 2 BLOCK: ~/.claude-bots carried 1 hook entry to ~/.claude's 37.
    _settings(rig.dirs[".claude-bots"], GATES[:1])
    _settings(rig.dirs[".claude-routines"], [])
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    _run(rig)
    assert rig.calls() == ["default"]
    assert rig.rows()[0]["failover"].startswith("not switched: routines lacks 2 gate hook")
    rig.reset()
    assert _shell(rig).stdout == WEEKLY + "\n"
    rig.reset()
    _shell(rig)
    assert rig.calls() == ["default"]


@pytest.mark.parametrize("body", ["{not json", "[]", '{"hooks": "x"}'])
def test_an_unreadable_source_login_refuses_the_switch(rig, body):
    # PR #963 round 3 nit (ASK-6072): an unreadable SOURCE read as "no hooks", so
    # nothing was missing and a tool-using run moved to a login with unknown gates.
    (rig.dirs[".claude"] / "settings.json").write_text(body)
    why = cf.may_switch([rig.stub, "-p", "x"], str(rig.dirs[".claude"]),
                        str(rig.dirs[".claude-bots"]))
    assert why and why.startswith("cannot read default settings.json")
    # A tool-less run still moves: with no tools there is no gate to lose.
    assert cf.may_switch([rig.stub, "-p", "x", "--tools", ""], str(rig.dirs[".claude"]),
                         str(rig.dirs[".claude-bots"])) is None


def test_an_unreadable_source_login_keeps_the_run_home(rig, monkeypatch):
    (rig.dirs[".claude"] / "settings.json").write_text("{not json")
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    _run(rig)
    assert rig.calls() == ["default"]


def test_the_gate_skips_to_an_account_that_carries_the_hooks(rig, monkeypatch):
    _settings(rig.dirs[".claude-bots"], [])
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    assert _run(rig).stdout.strip() == "answer from routines"
    assert rig.calls() == ["default", "routines"]


def test_a_tool_less_run_moves_whatever_the_hooks(rig, monkeypatch):
    _settings(rig.dirs[".claude-bots"], [])
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    p = cf.run([rig.stub, "-p", "x", "--tools", ""], caller="t", capture_output=True, text=True)
    assert p.stdout.strip() == "answer from bots"


# ------------------------------------------------------------ shell door ----
def test_shell_door_never_replays_and_the_next_run_starts_past_the_account(rig, monkeypatch):
    # Round 1 major 2: the worker's agent posts to Linear and opens PRs; a replay repeats
    # them. The out run's bytes come back untouched; the NEXT run moves.
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    p = _shell(rig)
    assert (p.returncode, p.stdout, p.stderr) == (1, WEEKLY + "\n", "")
    assert rig.calls() == ["default"]
    assert rig.rows()[0]["failover"] == "next run: bots"
    rig.reset()
    p = _shell(rig)
    assert (p.returncode, p.stdout.strip(), rig.calls()) == (0, "answer from bots", ["bots"])


def test_shell_door_streams_so_a_killed_run_keeps_its_bytes(rig, monkeypatch, tmp_path):
    # Round 1 major 4: a buffered front end left 0 bytes when run_bounded killed it.
    monkeypatch.setenv("STUB_DEFAULT", "slow")
    out = tmp_path / "out.txt"
    with open(out, "wb") as fh:
        proc = subprocess.Popen(["bash", str(SCRIPTS / "claude-failover.sh"), "--caller", "t",
                                 "--", rig.stub, "-p", "x"], stdout=fh,
                                stderr=subprocess.STDOUT, start_new_session=True)
        # Killed once the line is out, not after a set time: on a busy machine 1.5 s came first.
        end = time.time() + 60
        while not out.read_text() and proc.poll() is None and time.time() < end:
            time.sleep(0.05)
        assert proc.poll() is None, "the model ended first, so this proved nothing"
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=10)
    assert out.read_text() == "agent line 1\n"


def test_shell_door_ends_with_the_model_not_with_what_it_left_behind(rig, tmp_path):
    # ASK-6847: a leftover that kept the model's output open held the front end for as long
    # as it lived. The run ends with the model, and the leftover is neither ended nor cut off.
    mark, stub = tmp_path / "leftover.txt", tmp_path / "leaver"
    stub.write_text("#!/bin/bash\n(sleep 8; echo late; echo late >&2; echo alive > '%s') &\n"
                    "echo answer; echo note >&2; exit 3\n" % mark)
    stub.chmod(0o755)
    # Files here too: this test must not wait on a pipe itself.
    with open(tmp_path / "o", "wb") as out, open(tmp_path / "e", "wb") as err:
        rc = subprocess.run(["bash", str(SCRIPTS / "claude-failover.sh"), "--caller", "t", "--",
                             str(stub), "-p", "x"], stdout=out, stderr=err, timeout=60).returncode
    assert not mark.exists(), "the front end waited for the leftover"
    assert (rc, (tmp_path / "o").read_text(), (tmp_path / "e").read_text()) == (3, "answer\n", "note\n")
    for _ in range(150):
        if mark.exists() and mark.read_text():  # made first, written a moment later
            break
        time.sleep(0.2)
    assert mark.read_text() == "alive\n"


@pytest.mark.parametrize("how", ["ended", "reader gone"])
def test_shell_door_takes_the_model_with_it(rig, tmp_path, how):
    # ASK-6847: the model writes to a file, so nothing told it that its front end was gone. A
    # signal to the front end alone, or a reader that left, kept it running and spending.
    beat, stub = tmp_path / "beat.txt", tmp_path / "steps"
    stub.write_text("#!/bin/bash\nfor i in $(seq 60); do echo step; echo $i > '%s'; sleep 0.5; done\n" % beat)
    stub.chmod(0o755)
    proc = subprocess.Popen(["bash", str(SCRIPTS / "claude-failover.sh"), "--caller", "t", "--", str(stub)],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    assert proc.stdout.readline() == b"step\n"
    if how == "ended":
        proc.terminate()
    proc.stdout.close()
    proc.wait(timeout=20)
    time.sleep(1)
    last = beat.read_text()
    time.sleep(2)
    assert beat.read_text() == last, "the model ran on without its front end"


def test_fleet_claude_plan_branch_routes_to_the_door(rig, monkeypatch):
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    env = {**os.environ, "KIPI_FLEET_API_KEYS": "0", "KIPI_CLAUDE_BIN": rig.stub}
    assert _shell(rig, script="fleet-claude.sh", env=env).stdout == WEEKLY + "\n"
    assert _shell(rig, script="fleet-claude.sh", env=env).stdout.strip() == "answer from bots"


def test_fleet_claude_without_the_helper_refuses_by_name(rig, tmp_path):
    lone = tmp_path / "lone"
    lone.mkdir()
    shutil.copy(SCRIPTS / "fleet-claude.sh", lone / "fleet-claude.sh")
    p = subprocess.run(["bash", str(lone / "fleet-claude.sh"), "-p", "x"], capture_output=True,
                       text=True, env={**os.environ, "KIPI_FLEET_API_KEYS": "0",
                                       "KIPI_CLAUDE_BIN": rig.stub})
    assert p.returncode == 4 and "claude_failover.py is missing" in p.stderr
    assert rig.calls() == []


def test_fleet_door_plan_branches_fail_over(rig, monkeypatch):
    import fleet_door
    monkeypatch.setenv("STUB_DEFAULT", "weekly")
    env = {**os.environ, "KIPI_FLEET_API_KEYS": "0"}
    p = fleet_door.run([rig.stub, "-p", "x"], "t", env=env, capture_output=True, text=True)
    assert p.stdout.strip() == "answer from bots"
    for k in ("KIPI_FLEET_API_KEYS", "KIPI_FLEET_KEY_SLOT", "KIPI_FLEET_RUN"):
        env.pop(k, None)
    monkeypatch.setenv("KIPI_CLAUDE_LOGIN_STATE", str(rig.tmp / "state2.json"))
    p = fleet_door.run_for_caller([rig.stub, "-p", "x"], "t", env=env,
                                  capture_output=True, text=True)
    assert p.stdout.strip() == "answer from bots"


def test_a_stub_binary_never_touches_the_live_files(rig, monkeypatch):
    for k in ("KIPI_CLAUDE_FAILOVER_LOG", "KIPI_CLAUDE_LOGIN_STATE", "PYTEST_CURRENT_TEST"):
        monkeypatch.delenv(k, raising=False)
    assert cf._live_path("KIPI_CLAUDE_LOGIN_STATE", "~/x", [rig.stub]) is None


def test_classifier_reads_the_measured_text_and_not_an_answer():
    done = subprocess.CompletedProcess
    assert cf.account_out(done([], 1, WEEKLY, ""))
    assert cf.account_out(done([], 0, WEEKLY + "\n", ""))
    assert cf.account_out(done([], 1, "", "Claude AI usage limit reached|1764000000"))
    assert not cf.account_out(done([], 0, "We discuss the rate limit here.\nAnd more.", ""))
    assert not cf.account_out(done([], 0, "ok", "approaching usage limit"))


def test_a_pinned_hook_is_the_same_gate_as_its_instance_form():
    # ASK-7106: the default login's exec_ticket_gate hook was repinned to the dispatch
    # copy; a backup still carrying the old spelling read as a missing gate (--parity red).
    old = ('test -f "$HOME/projects/kipi-system/q-system/.q-system/scripts/exec_ticket_gate.py" && '
           'python3 -I "$HOME/projects/kipi-system/q-system/.q-system/scripts/exec_ticket_gate.py" --hook')
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "hook_pin", Path(cf.__file__).resolve().parent / "hook_pin.py")
    hp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hp)
    pinned = hp.repin(old, "exec_ticket_gate.py", hp.load_registry(), "PreToolUse")
    assert pinned != old
    assert cf._gate_id(pinned) == cf._gate_id(old)
    assert cf._gate_id(pinned.replace("exec_ticket_gate", "merge-bypass-gate")) != cf._gate_id(old)


def test_mirror_does_not_add_a_pinned_twin_of_a_hook_the_backup_already_runs():
    # PR #1227 review, major: --mirror-logins keyed by raw text and added the default's
    # pinned exec_ticket_gate beside the backup's instance form, then reported parity ok.
    import importlib.util
    here = Path(cf.__file__).resolve().parent
    spec = importlib.util.spec_from_file_location("hook_pin", here / "hook_pin.py")
    hp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hp)
    spec = importlib.util.spec_from_file_location("apply_claude_changes", here / "apply_claude_changes.py")
    eng = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(eng)
    old = ('test -f "$HOME/projects/kipi-system/q-system/.q-system/scripts/exec_ticket_gate.py" && '
           'python3 -I "$HOME/projects/kipi-system/q-system/.q-system/scripts/exec_ticket_gate.py" --hook')
    pinned = hp.repin(old, "exec_ticket_gate.py", hp.load_registry(), "PreToolUse")
    group = lambda c: {"hooks": {"PreToolUse": [{"matcher": "mcp__linear__save_issue",
                                                  "hooks": [{"type": "command", "command": c}]}]}}
    out, added = eng._mirrored(group(pinned), group(old))
    assert added == 0
    assert len(out["hooks"]["PreToolUse"][0]["hooks"]) == 1
    _, added = eng._mirrored(group(old), group(pinned))   # the reverse: backup already pinned
    assert added == 0
    other = pinned.replace("exec_ticket_gate", "merge-bypass-gate")
    _, added = eng._mirrored(group(other), group(old))
    assert added == 1   # a different gate is still mirrored
