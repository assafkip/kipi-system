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
    _w(home / ".claude/settings.json", '{"hooks": {"PreToolUse": [{"command": "exec_ticket_gate.py"}]}}'
       if new else "{}")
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
    assert r.stdout.count("PASS ") == 2 and "FAIL" not in r.stdout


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
    # skeleton from its own path, so the kipi-system row always passed. Unpinned, the job
    # runs the script inside the skeleton checkout; prove that copy grades that checkout.
    table = json.loads((SCRIPT.parents[1] / "job-checkouts.json").read_text())
    assert "com.kipi.new-setup-check" not in table["pinned"]
    assert table["shared_exceptions"]["com.kipi.new-setup-check"]["ticket"] == "ASK-6893"
    home, skel, _inst = _fleet(tmp_path, new=False)
    copy = skel / "q-system/.q-system/scripts/new-setup-check.py"
    copy.write_text(SCRIPT.read_text())
    env = _env(KIPI_NEW_SETUP_HOME=str(home))
    env.pop("KIPI_SKELETON", None)
    r = subprocess.run([sys.executable, str(copy)], capture_output=True, text=True, env=env)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"FAIL kipi-system ({skel.resolve()})" in r.stdout, r.stdout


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
