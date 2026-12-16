"""ASK-6893: new-setup-check.py says FAIL for a repo on the old setup and PASS for
one on the new, per piece, and exits 1 on any FAIL. Fixture HOME and skeleton
only: the live ~/.claude and registry are never read here.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "new-setup-check.py"
NS = {"selector": ("q-system/.q-system/verify.sh",
                   "# A MERGE OF THE DEFAULT BRANCH COUNTS ONLY THE BRANCH'S OWN DIFF (ASK-6892).\n"),
      "reviewer": ("q-system/.q-system/scripts/pr-verdict-lib.sh",
                   "# THE LAST ROUND REROUTES TOO (ASK-6892, founder\n")}


def _env(**kw) -> dict:
    """os.environ minus CI markers: the gate skips CI by design (PR #1098 review)."""
    e = {k: v for k, v in os.environ.items() if k not in ("CI", "GITHUB_ACTIONS")}
    # The gate may run `claude plugin update` (ASK-7010). A test must never reach the
    # live CLI, which writes the real ~/.claude: a missing binary unless a test stubs one.
    e["KIPI_CLAUDE_BIN"] = "/nonexistent/claude"
    # The hook alert goes through slack-notify.sh, which files a real Linear ticket
    # (ASK-1250). A test reaches a stub or nothing, never the real script.
    e["KIPI_NEW_SETUP_NOTIFY"] = "/nonexistent/slack-notify.sh"
    e.update(kw)
    return e


def _w(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def _fleet(tmp: Path, new: bool) -> tuple[Path, Path, Path]:
    home, skel, inst = tmp / "home", tmp / "skel", tmp / "inst"
    for repo in (skel, inst):
        for rel, marker in NS.values():
            _w(repo / rel, marker if new else "# old\n")
    _w(skel / "instance-registry.json", json.dumps({"instances": [{"name": "inst", "path": str(inst)}]}))
    for name, ver in (("prd-os", "0.33.2"), ("kipi-dsse", "0.18.1")):
        _w(skel / "plugins" / name / ".claude-plugin/plugin.json", json.dumps({"version": ver}))
    cache = home / ".claude/plugins/cache/kipi"
    _w(cache / "prd-os/x/scripts/prd_runner.py", "def _spillover_in_diff(\n" if new else "")
    _w(cache / "kipi-dsse/x/scripts/issue_findings.py", "# FIX IT IN THIS PR (ASK-6892\n" if new else "")
    loaded = ("0.33.2", "0.18.1") if new else ("0.32.2", "0.17.1")
    _w(home / ".claude/plugins/installed_plugins.json", json.dumps({"plugins": {
        "prd-os@kipi": [{"scope": "user", "version": loaded[0], "installPath": str(cache / "prd-os/x")}],
        "kipi-dsse@kipi": [{"scope": "user", "version": loaded[1], "installPath": str(cache / "kipi-dsse/x")}]}}))
    if new:
        _wire(home)     # the new setup has the destructive-op guard wired at 0755 (ASK-1250)
    else:
        _w(home / ".claude/settings.json", "{}")
    return home, skel, inst


def _run(home: Path, skel: Path, *args: str) -> subprocess.CompletedProcess:
    env = _env(KIPI_NEW_SETUP_HOME=str(home), KIPI_SKELETON=str(skel))
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, env=env)


def test_old_setup_fails_every_piece(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=False)
    r = _run(home, skel)
    assert r.returncode == 1, r.stdout + r.stderr
    for piece in ("exec-ticket-gate", "reviewer", "selector", "fix-now", "plugin-versions"):
        assert f"FAIL {piece}" in r.stdout, piece


def test_new_setup_passes(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=True)
    r = _run(home, skel)
    assert r.returncode == 0, r.stdout + r.stderr
    # Repo rows start the line; the full run's "HOOKS PASS" row is not a repo (ASK-1250).
    rows = [ln for ln in r.stdout.splitlines() if ln.startswith("PASS ")]
    assert len(rows) == 2 and "FAIL" not in r.stdout and "HOOKS PASS" in r.stdout


def test_one_old_piece_is_enough_to_fail(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=True)
    _w(inst / NS["selector"][0], "# old\n")
    r = _run(home, skel, "--repo", str(inst / "q-system"))
    assert r.returncode == 1
    assert "FAIL inst" in r.stdout and "FAIL selector" in r.stdout
    assert "kipi-system" not in r.stdout  # --repo checks only the repo that holds the path


def test_a_path_outside_the_fleet_is_not_checked(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=False)
    r = _run(home, skel, "--repo", str(tmp_path / "elsewhere"))
    assert r.returncode == 0 and "not a fleet repo" in r.stdout


HOOK = SCRIPT.parent / "new-setup-agent-hook.py"


def _spawn(home: Path, skel: Path, cwd: Path, prompt: str) -> subprocess.CompletedProcess:
    env = _env(KIPI_NEW_SETUP_HOME=str(home), KIPI_SKELETON=str(skel),
               KIPI_CAPABILITY_TOKEN=str(home / "no-token-tool"))
    payload = json.dumps({"tool_name": "Agent", "cwd": str(cwd), "tool_input": {"prompt": prompt}})
    return subprocess.run([sys.executable, str(HOOK)], input=payload, capture_output=True,
                          text=True, env=env)


def test_agent_spawn_for_a_ticket_in_an_old_repo_is_refused(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=False)
    r = _spawn(home, skel, inst, "Work ASK-6892 in this repo")
    assert r.returncode == 2, r.stderr
    assert "REFUSED (agent)" in r.stderr and "FAIL selector" in r.stderr


def test_agent_spawn_for_a_ticket_in_a_new_repo_is_allowed(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=True)
    assert _spawn(home, skel, inst, "Review PR #1097").returncode == 0


def test_agent_spawn_without_a_ticket_is_not_checked(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=False)
    assert _spawn(home, skel, inst, "summarise this file").returncode == 0


QS = SCRIPT.parents[1]


def _with_surfaces(inst: Path) -> None:
    """Real verify.sh, reviewer, gate and check copied into the fixture repo."""
    import shutil
    (inst / "q-system/.q-system/scripts").mkdir(parents=True, exist_ok=True)
    shutil.copy(QS / "verify.sh", inst / "q-system/.q-system/verify.sh")
    for f in ("new-setup-gate.sh", "new-setup-check.py", "pr-review-agent.sh"):
        shutil.copy(QS / "scripts" / f, inst / "q-system/.q-system/scripts" / f)
    subprocess.run(["git", "init", "-q", str(inst)], check=True)


def _surface(home, skel, inst, *cmd):
    env = _env(KIPI_NEW_SETUP_HOME=str(home), KIPI_SKELETON=str(skel),
               KIPI_CAPABILITY_TOKEN=str(home / "no-token-tool"))
    return subprocess.run(["bash", *cmd], cwd=str(inst), capture_output=True, text=True,
                          env=env, timeout=120)


def test_verify_refuses_in_an_old_repo(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=False)
    _with_surfaces(inst)
    r = _surface(home, skel, inst, "q-system/.q-system/verify.sh", "--staged")
    assert r.returncode == 2 and "REFUSED (verify)" in r.stderr, r.stdout + r.stderr


def test_verify_is_not_refused_in_a_new_repo(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=True)
    _with_surfaces(inst)
    # The fixture's markers live in the copied files, so restore them after the copy.
    for rel, marker in NS.values():
        p = inst / rel
        p.write_text(p.read_text() + "\n" + marker)
    r = _surface(home, skel, inst, "q-system/.q-system/verify.sh", "--staged")
    assert "REFUSED" not in r.stderr, r.stderr


def test_reviewer_refuses_in_an_old_repo(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=False)
    _with_surfaces(inst)
    r = _surface(home, skel, inst, "q-system/.q-system/scripts/pr-review-agent.sh", "1")
    assert r.returncode == 2 and "REFUSED (reviewer)" in r.stderr, r.stdout + r.stderr


def test_worker_skips_an_old_repo_and_tells_sana(tmp_path):
    import shutil
    home, skel, inst = _fleet(tmp_path, new=False)
    _with_surfaces(inst)
    shutil.copy(QS / "scripts" / "linear-worker.sh", inst / "q-system/.q-system/scripts/linear-worker.sh")
    sent = tmp_path / "sent.txt"
    stub = tmp_path / "notify.sh"
    stub.write_text(f'#!/usr/bin/env bash\nprintf "%s\\n" "$*" >> "{sent}"\n')
    stub.chmod(0o755)
    env = _env(KIPI_NEW_SETUP_HOME=str(home), KIPI_SKELETON=str(skel),
               KIPI_CAPABILITY_TOKEN=str(home / "no-token-tool"), KIPI_NOTIFY=str(stub))
    r = subprocess.run(["bash", str(QS / "scripts" / "linear-worker.sh"), "--repo", str(inst)],
                       capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0 and "SKIP" in r.stderr, r.stdout + r.stderr
    assert "not on the new setup" in sent.read_text()



def test_verify_full_and_ci_are_not_gated(tmp_path):
    # PR #1098 review major 1: CI has no Claude install; only the commit door gates.
    home, skel, inst = _fleet(tmp_path, new=False)
    _with_surfaces(inst)
    assert "REFUSED" not in _surface(home, skel, inst, "q-system/.q-system/verify.sh", "--full").stderr
    env = _env(KIPI_NEW_SETUP_HOME=str(home), KIPI_SKELETON=str(skel), CI="true")
    r = subprocess.run(["bash", str(SCRIPT.parent / "new-setup-gate.sh"), "verify", str(inst)],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr


def test_reviewer_gates_the_review_repo_not_its_cwd(tmp_path):
    # PR #1098 review major 3: the dispatcher runs the reviewer from its own checkout.
    home, skel, inst = _fleet(tmp_path, new=False)
    _with_surfaces(inst)
    elsewhere = tmp_path / "dispatch-checkout"
    elsewhere.mkdir()
    env = _env(KIPI_NEW_SETUP_HOME=str(home), KIPI_SKELETON=str(skel),
               KIPI_CAPABILITY_TOKEN=str(home / "no-token-tool"))
    r = subprocess.run(["bash", str(inst / "q-system/.q-system/scripts/pr-review-agent.sh"), "1",
                        "--repo", str(inst)], cwd=str(elsewhere), capture_output=True,
                       text=True, env=env, timeout=120)
    assert r.returncode == 2 and "REFUSED (reviewer)" in r.stderr, r.stdout + r.stderr


def test_a_version_bump_on_the_branch_is_not_refused(tmp_path):
    # PR #1098 review major 2: compare with the merged version, not the working tree.
    home, skel, inst = _fleet(tmp_path, new=True)
    g = ["-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run(["git", "init", "-q", "-b", "main", str(skel)], check=True)
    subprocess.run(["git", "-C", str(skel), *g, "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(skel), *g, "commit", "-q", "-m", "s"], check=True)
    subprocess.run(["git", "clone", "-q", "--bare", str(skel), str(tmp_path / "o.git")], check=True)
    subprocess.run(["git", "-C", str(skel), "remote", "add", "origin", str(tmp_path / "o.git")], check=True)
    subprocess.run(["git", "-C", str(skel), "fetch", "-q", "origin"], check=True)
    _w(skel / "plugins/prd-os/.claude-plugin/plugin.json", json.dumps({"version": "0.33.3"}))
    r = _run(home, skel)
    assert r.returncode == 0, r.stdout


def test_the_daily_alert_text_is_constant():
    # PR #1098 review: a per-repo text files a new ticket each time the set changes.
    plist = (SCRIPT.parent / "com.kipi.new-setup-check.plist").read_text()
    msg = plist.split('slack-notify.sh" "', 1)[1].split('"', 1)[0]
    assert "$(" not in msg and "ASK-6893" in msg


def test_the_daily_job_grades_the_real_skeleton_and_fails_on_a_real_fail(tmp_path):
    # PR #1098 round 3: pinned, the job ran its own origin/main copy, which derives the
    # skeleton from its own path, so the kipi-system row always passed. ASK-7062 pins it
    # again, with the template opting in to KIPI_JOB_READS_PRIMARY so kipi-job-pinned.sh
    # exports KIPI_SKELETON=<primary checkout>. Prove a copy in ANOTHER tree, given that
    # variable, grades the primary and not itself.
    table = json.loads((SCRIPT.parents[1] / "job-checkouts.json").read_text())
    assert "com.kipi.new-setup-check" in table["pinned"]
    assert "com.kipi.new-setup-check" not in table["shared_exceptions"]
    tmpl = (SCRIPT.parent / "com.kipi.new-setup-check.plist").read_text()
    assert "<key>KIPI_JOB_READS_PRIMARY</key><string>1</string>" in tmpl
    home, skel, _inst = _fleet(tmp_path, new=False)
    pinned = tmp_path / "jobs" / "com.kipi.new-setup-check" / "kipi-system"
    for rel, marker in NS.values():
        _w(pinned / rel, marker)                     # the pinned tree is on the new setup
    copy = pinned / "q-system/.q-system/scripts/new-setup-check.py"
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_text(SCRIPT.read_text())
    env = _env(KIPI_NEW_SETUP_HOME=str(home), KIPI_SKELETON=str(skel))
    r = subprocess.run([sys.executable, str(copy)], capture_output=True, text=True, env=env)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"FAIL kipi-system ({skel.resolve()})" in r.stdout or f"FAIL kipi-system ({skel})" in r.stdout, r.stdout


def test_the_kipi_system_row_is_the_registrys_declared_skeleton(tmp_path):
    # PR #1099 review: a copy in another tree graded itself, not the declared skeleton.
    home, skel, _inst = _fleet(tmp_path, new=False)
    reg = json.loads((skel / "instance-registry.json").read_text())
    other = tmp_path / "copy"
    for rel, marker in NS.values():
        _w(other / rel, marker)                      # the copy itself is on the new setup
    reg["skeleton"] = {"path": str(skel)}            # the declared skeleton is not
    _w(other / "instance-registry.json", json.dumps(reg))
    r = _run(home, other)
    assert r.returncode == 1 and f"FAIL kipi-system ({skel})" in r.stdout, r.stdout


def test_a_repo_without_a_reviewer_is_graded_on_the_declared_skeletons(tmp_path):
    # PR #1099 round 2: chief has no reviewer copy; its fallback graded the running copy.
    home, skel, inst = _fleet(tmp_path, new=True)
    (inst / NS["reviewer"][0]).unlink()                      # chief-shaped: no reviewer
    _w(skel / NS["reviewer"][0], "# old\n")                  # declared skeleton is old
    other = tmp_path / "copy"
    for rel, marker in NS.values():
        _w(other / rel, marker)                              # the running copy is new
    reg = json.loads((skel / "instance-registry.json").read_text())
    reg["skeleton"] = {"path": str(skel)}
    _w(other / "instance-registry.json", json.dumps(reg))
    r = _run(home, other, "--repo", str(inst))
    assert r.returncode == 1 and str(skel / NS["reviewer"][0]) in r.stdout, r.stdout


def test_the_gate_names_a_check_that_could_not_run(tmp_path):
    # PR #1099 review: exit 2 (no registry) was reported as "not on the new setup",
    # with a one-run bypass that could not apply.
    home, skel, _inst = _fleet(tmp_path, new=True)
    (skel / "instance-registry.json").unlink()
    gate = SCRIPT.parent / "new-setup-gate.sh"
    env = _env(KIPI_NEW_SETUP_HOME=str(home), KIPI_SKELETON=str(skel))
    r = subprocess.run(["bash", str(gate), "verify", str(skel)], capture_output=True, text=True, env=env)
    assert r.returncode == 2 and "could not run" in r.stderr, r.stderr
    assert "not on the new setup" not in r.stderr and "bypass" not in r.stderr, r.stderr


# ASK-7010: a merged patch bump refused every agent and reviewer fleet-wide until a
# manual `claude plugin update` (PR #1130, 2026-12-13). The gate now refreshes a
# patch-only lag once, under a lock, and re-checks with the same strict comparison.
STUB = """#!/usr/bin/env python3
import json, os, sys
log = os.environ["STUB_LOG"]
open(log, "a").write(" ".join(sys.argv[1:]) + " cwd=" + os.getcwd() + "\\n")
if os.environ.get("STUB_FAIL"):
    sys.exit(1)
if sys.argv[1:3] == ["plugin", "update"]:
    name = sys.argv[3].split("@")[0]
    p = os.environ["STUB_INSTALLED"]
    d = json.load(open(p))
    for r in d["plugins"][sys.argv[3]]:
        r["version"] = os.environ["STUB_TO_" + name.replace("-", "_").upper()]
    json.dump(d, open(p, "w"))
"""


def _lagging(tmp_path, prd: str, dsse: str):
    """New setup, then the skeleton is bumped past the loaded copies."""
    home, skel, inst = _fleet(tmp_path, new=True)
    _w(skel / "plugins/prd-os/.claude-plugin/plugin.json", json.dumps({"version": prd}))
    _w(skel / "plugins/kipi-dsse/.claude-plugin/plugin.json", json.dumps({"version": dsse}))
    stub = tmp_path / "claude"
    _w(stub, STUB)
    stub.chmod(0o755)
    _with_surfaces(inst)
    env = dict(KIPI_CLAUDE_BIN=str(stub), STUB_LOG=str(tmp_path / "calls.log"),
               STUB_INSTALLED=str(home / ".claude/plugins/installed_plugins.json"),
               STUB_TO_PRD_OS=prd, STUB_TO_KIPI_DSSE=dsse)
    return home, skel, inst, env


def _gate(home, skel, inst, env):
    e = _env(KIPI_NEW_SETUP_HOME=str(home), KIPI_SKELETON=str(skel),
             KIPI_CAPABILITY_TOKEN=str(home / "no-token-tool"), **env)
    return subprocess.run(["bash", str(inst / "q-system/.q-system/scripts/new-setup-gate.sh"),
                           "agent", str(inst)], capture_output=True, text=True, env=e, timeout=120)


def test_a_patch_bump_is_refreshed_once_and_not_refused(tmp_path):
    home, skel, inst, env = _lagging(tmp_path, "0.33.4", "0.18.6")
    r = _gate(home, skel, inst, env)
    assert r.returncode == 0, r.stderr
    calls = (tmp_path / "calls.log").read_text()
    assert "plugin marketplace update kipi" in calls
    assert "plugin update prd-os@kipi --scope user" in calls
    assert "plugin update kipi-dsse@kipi --scope user" in calls
    # Once: a second spawn finds nothing lagging and runs no CLI at all.
    assert _gate(home, skel, inst, env).returncode == 0
    assert (tmp_path / "calls.log").read_text() == calls


def test_a_minor_gap_still_refuses_and_is_not_refreshed(tmp_path):
    # Negative control, the gate's purpose: a different minor is an old setup that
    # needs the instance sync too, so the gate refuses it and never runs the CLI.
    home, skel, inst, env = _lagging(tmp_path, "0.34.0", "0.18.1")
    r = _gate(home, skel, inst, env)
    assert r.returncode == 2, r.stderr
    assert "prd-os loaded 0.33.2 < skeleton 0.34.0" in r.stderr
    assert not (tmp_path / "calls.log").exists()


def test_a_failed_refresh_still_refuses(tmp_path):
    home, skel, inst, env = _lagging(tmp_path, "0.33.4", "0.18.1")
    r = _gate(home, skel, inst, {**env, "STUB_FAIL": "1"})
    assert r.returncode == 2, r.stderr
    assert "prd-os loaded 0.33.2 < skeleton 0.33.4" in r.stderr
    assert "refresh failed" in r.stderr


# ASK-7011: plugin-versions read the shared checkout's LOCAL origin/main ref, which
# nothing fetched. On 2026-12-13 it printed PASS while user-scope prd-os was 0.33.4
# and main was 0.33.6. The check now fetches origin main before it reads.
def _skel_with_origin(tmp_path, skel):
    g = ["-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run(["git", "init", "-q", "-b", "main", str(skel)], check=True)
    subprocess.run(["git", "-C", str(skel), *g, "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(skel), *g, "commit", "-q", "-m", "s"], check=True)
    subprocess.run(["git", "clone", "-q", "--bare", str(skel), str(tmp_path / "o.git")], check=True)
    subprocess.run(["git", "-C", str(skel), "remote", "add", "origin", str(tmp_path / "o.git")], check=True)
    subprocess.run(["git", "-C", str(skel), "fetch", "-q", "origin"], check=True)
    # main moves on the remote; the shared checkout never fetches it
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(tmp_path / "o.git"), str(other)], check=True)
    _w(other / "plugins/prd-os/.claude-plugin/plugin.json", json.dumps({"version": "0.33.6"}))
    subprocess.run(["git", "-C", str(other), *g, "commit", "-qam", "bump"], check=True)
    subprocess.run(["git", "-C", str(other), "push", "-q", "origin", "main"], check=True)


def test_plugin_versions_reads_the_remote_main_not_a_stale_ref(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=True)
    _skel_with_origin(tmp_path, skel)
    r = _run(home, skel, "--repo", str(inst))
    assert r.returncode == 1, r.stdout
    assert "prd-os loaded 0.33.2 < skeleton 0.33.6" in r.stdout


def test_an_unreachable_remote_falls_back_to_the_local_ref(tmp_path):
    # Negative control: offline is not a refusal by itself; the last known main grades.
    home, skel, inst = _fleet(tmp_path, new=True)
    _skel_with_origin(tmp_path, skel)
    subprocess.run(["git", "-C", str(skel), "remote", "set-url", "origin", str(tmp_path / "gone.git")],
                   check=True)
    r = _run(home, skel, "--repo", str(inst))
    assert r.returncode == 0, r.stdout


def test_the_fix_hint_names_the_scope_that_loads(tmp_path):
    # ASK-7011: the hint said nothing about scope and builders reached for
    # --scope project, which does not touch the user-scope copy consulting loads.
    home, skel, inst = _fleet(tmp_path, new=False)
    r = _run(home, skel, "--repo", str(inst))
    assert "fix: claude plugin update prd-os@kipi --scope user" in r.stdout
    ip = home / ".claude/plugins/installed_plugins.json"
    d = json.loads(ip.read_text())
    d["plugins"]["prd-os@kipi"].append({**d["plugins"]["prd-os@kipi"][0], "scope": "project",
                                        "projectPath": str(inst)})
    ip.write_text(json.dumps(d))
    r = _run(home, skel, "--repo", str(inst))
    assert f"fix: cd {inst} && claude plugin update prd-os@kipi --scope project" in r.stdout
    assert "fix: claude plugin update prd-os@kipi --scope user" not in r.stdout


def test_the_gate_refusal_carries_the_scoped_fix(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=False)
    _with_surfaces(inst)
    r = _gate(home, skel, inst, {})
    assert r.returncode == 2
    assert "fix: claude plugin update kipi-dsse@kipi --scope user" in r.stderr


def test_a_missing_or_markerless_plugin_still_gets_a_fix_line(tmp_path):
    # PR #1135 review minor 1: only a version lag printed a fix line.
    home, skel, inst = _fleet(tmp_path, new=True)
    _w(home / ".claude/plugins/cache/kipi/kipi-dsse/x/scripts/issue_findings.py", "")
    ip = home / ".claude/plugins/installed_plugins.json"
    d = json.loads(ip.read_text())
    del d["plugins"]["prd-os@kipi"]
    ip.write_text(json.dumps(d))
    r = _run(home, skel, "--repo", str(inst))
    assert "fix: claude plugin install prd-os@kipi --scope user" in r.stdout
    assert r.stdout.count("fix: claude plugin update kipi-dsse@kipi --scope user") == 1


# --- ASK-1250: a wired PreToolUse hook that is missing or not executable -------
# Scar: destructive-op-deny.sh is run by settings.json as a BARE PATH, so chmod -x
# disarms the guard and Claude Code reports nothing. Its own header asked a human
# to notice the file mode. These tests prove the daily check notices instead.

def _wire(home: Path, *commands: str, guard: bool = True) -> None:
    """Wire COMMANDS; also the required destructive-op guard at 0755 unless a command
    already runs it or guard=False."""
    if guard and not any("destructive-op-deny.sh" in c for c in commands):
        commands = (*commands, str(_hook(home, "destructive-op-deny.sh", 0o755)))
    _w(home / ".claude/settings.json", json.dumps({"hooks": {"PreToolUse": [
        {"matcher": "*", "hooks": [{"type": "command", "command": c} for c in commands]},
        {"matcher": "Bash", "hooks": [{"type": "command", "command": "exec_ticket_gate.py"}]}]}}))


def _hook(home: Path, name: str, mode: int) -> Path:
    p = home / ".claude/hooks" / name
    _w(p, "#!/bin/bash\nexit 0\n")
    p.chmod(mode)
    return p


def _stub(tmp: Path) -> tuple[Path, Path]:
    log = tmp / "notify.log"
    stub = tmp / "notify-stub.sh"
    _w(stub, f'printf "%s\\n" "$1" >> "{log}"\n')
    return stub, log


def _run_with(home: Path, skel: Path, notify: Path) -> subprocess.CompletedProcess:
    env = _env(KIPI_NEW_SETUP_HOME=str(home), KIPI_SKELETON=str(skel), KIPI_NEW_SETUP_NOTIFY=str(notify))
    return subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True, env=env)


def test_a_wired_hook_at_0644_fails_and_is_named(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=True)
    guard = _hook(home, "destructive-op-deny.sh", 0o644)
    _wire(home, str(guard))
    r = _run(home, skel)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "HOOKS FAIL" in r.stdout
    assert f"FAIL {guard}: not executable (mode 0644)" in r.stdout, r.stdout


def test_a_wired_hook_that_is_missing_fails(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=True)
    gone = home / ".claude/hooks/gone.sh"
    _wire(home, f'python3 "{gone}"')
    r = _run(home, skel)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"FAIL {gone}: missing" in r.stdout, r.stdout


def test_a_wired_hook_at_0755_passes(tmp_path):
    # Negative control: the same wiring with the bit set is green, so the red above
    # is the mode and not the fixture.
    home, skel, inst = _fleet(tmp_path, new=True)
    guard = _hook(home, "destructive-op-deny.sh", 0o755)
    _wire(home, str(guard), 'exec "$HOME/.claude/hooks/destructive-op-deny.sh" --x')
    r = _run(home, skel)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "HOOKS PASS" in r.stdout and f"ok   {guard}: executable" in r.stdout
    assert r.stdout.count(f"{guard}:") == 1, "one guard wired twice is judged once"


def test_an_interpreter_hook_needs_the_file_not_the_bit(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=True)
    guard = _hook(home, "g.py", 0o644)
    _wire(home, f"python3 -I {guard}", "python3 -c 'print(1)'",
          f'test -f "{home}/nope.py" && python3 "{home}/nope.py"')
    r = _run(home, skel)
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"ok   {guard}: present (run by python3)" in r.stdout


def test_a_prefix_command_does_not_hide_a_disarmed_guard(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=True)
    guard = _hook(home, "d.sh", 0o644)
    _wire(home, f"FOO=1 env BAR=2 timeout 5 {guard}")
    r = _run(home, skel)
    assert r.returncode == 1 and f"FAIL {guard}: not executable" in r.stdout, r.stdout


def test_a_repo_hook_resolves_claude_project_dir(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=True)
    _w(inst / ".claude/settings.json", json.dumps({"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [
        {"type": "command", "command": 'python3 "$CLAUDE_PROJECT_DIR/gone.py"'}]}]}}))
    r = _run(home, skel)
    assert r.returncode == 1 and f"FAIL {inst}/gone.py: missing" in r.stdout, r.stdout


def test_an_unreadable_settings_file_fails_as_unreadable(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=True)
    _w(home / ".claude/settings.json", "{not json")
    r = _run(home, skel)
    assert r.returncode == 1 and "cannot read" in r.stdout and "chmod" not in r.stdout, r.stdout


def test_the_alert_fires_once_per_state_change(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=True)
    stub, log = _stub(tmp_path)
    guard = _hook(home, "destructive-op-deny.sh", 0o644)
    _wire(home, str(guard))
    _run_with(home, skel, stub)
    _run_with(home, skel, stub)
    lines = log.read_text().splitlines()
    assert len(lines) == 1 and "destructive-op-deny.sh" in lines[0], lines
    guard.chmod(0o755)
    assert _run_with(home, skel, stub).returncode == 0
    assert len(log.read_text().splitlines()) == 1, "recovery is recorded, not filed"
    guard.chmod(0o644)
    _run_with(home, skel, stub)
    assert len(log.read_text().splitlines()) == 2, "broken again after a fix is a new state"


def test_a_failed_alert_is_retried_next_run(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=True)
    guard = _hook(home, "destructive-op-deny.sh", 0o644)
    _wire(home, str(guard))
    _run(home, skel)            # default env: the notifier does not exist, so it fails
    stub, log = _stub(tmp_path)
    _run_with(home, skel, stub)
    assert log.is_file() and len(log.read_text().splitlines()) == 1


def test_a_dropped_guard_entry_fails(tmp_path):
    # Judging only what is wired reads a deleted settings entry as one fewer green line.
    home, skel, inst = _fleet(tmp_path, new=True)
    _hook(home, "destructive-op-deny.sh", 0o755)
    _wire(home, guard=False)
    r = _run(home, skel)
    assert r.returncode == 1, r.stdout
    assert "FAIL destructive-op-deny.sh: not wired as a PreToolUse hook" in r.stdout, r.stdout
    # The not-wired line judged no path, so it is not counted (PR #1143 review round 2).
    assert "HOOKS FAIL (0 PreToolUse hook path(s) judged;" in r.stdout, r.stdout


def test_the_alert_names_files_never_paths(tmp_path):
    # PR #1143 review blocker: a repo path can carry a client's name, and the Linear
    # ticket the alert files cannot be deleted.
    home, skel, inst = _fleet(tmp_path, new=True)
    _w(inst / ".claude/settings.json", json.dumps({"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [
        {"type": "command", "command": 'python3 "$CLAUDE_PROJECT_DIR/gone_gate.py"'}]}]}}))
    stub, log = _stub(tmp_path)
    _run_with(home, skel, stub)
    sent = log.read_text()
    assert "gone_gate.py" in sent and str(tmp_path) not in sent and "/inst" not in sent, sent


def test_the_hooks_row_counts_what_it_did_not_judge(tmp_path):
    home, skel, inst = _fleet(tmp_path, new=True)
    _wire(home, "python3 -c 'print(1)'", 'test -f /x && python3 /x')
    r = _run(home, skel)
    # -c, test -f, and the fixture's bare "exec_ticket_gate.py" (not a path).
    assert "3 wired command(s) not judged" in r.stdout, r.stdout


def _plist_job(tmp: Path, check_body: str) -> str:
    """Run the plist's real shell line against a stub check and notifier; return
    what the notifier received."""
    import plistlib
    plist = SCRIPT.with_name("com.kipi.new-setup-check.plist")
    line = plistlib.loads(plist.read_bytes())["ProgramArguments"][2]
    s = tmp / "scripts"
    log = tmp / "plist-notify.log"
    _w(s / "new-setup-check.py", check_body)
    _w(s / "slack-notify.sh", f'printf "%s\\n" "$1" >> "{log}"\n')
    line = line.replace("__KIPI_REPO__/q-system/.q-system/scripts", str(s))
    subprocess.run(["/bin/bash", "-c", line], capture_output=True, text=True, env=_env())
    return log.read_text() if log.is_file() else ""


def test_plist_old_setup_line_fires_on_a_repo_fail_or_a_crash_not_on_hooks_only(tmp_path):
    hooks_only = 'print("PASS a (/a)"); print("HOOKS FAIL (1)"); raise SystemExit(1)\n'
    repo_fail = 'print("FAIL a (/a)"); raise SystemExit(1)\n'
    crash = 'raise SystemExit(2)\n'
    # An uncaught exception exits 1 with no row at all (PR #1143 review round 2).
    traceback_exit_1 = 'print("PASS a (/a)"); raise RuntimeError("boom")\n'
    assert _plist_job(tmp_path / "h", hooks_only) == ""
    assert "old setup" in _plist_job(tmp_path / "r", repo_fail)
    assert "old setup" in _plist_job(tmp_path / "c", crash), "exit 2 must still alert"
    assert "old setup" in _plist_job(tmp_path / "t", traceback_exit_1), "a crash must still alert"


def test_repo_mode_does_not_judge_hooks(tmp_path):
    # The Agent hook calls --repo on every spawn; widening that refusal is not this
    # ticket. The daily full run is where the hook check lives.
    home, skel, inst = _fleet(tmp_path, new=True)
    _wire(home, str(_hook(home, "d.sh", 0o644)))
    r = _run(home, skel, "--repo", str(inst))
    assert r.returncode == 0 and "HOOKS" not in r.stdout, r.stdout
