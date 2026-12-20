#!/usr/bin/env python3
import importlib.util
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
HEALTH = HERE.parents[1] / "fleet-health-daily.py"
AUDIT = HERE.parents[4] / "fleet-reach-audit.py"
UPDATER = HERE.parents[4] / "kipi-update.sh"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fh = load("fh", HEALTH)
audit = load("audit", AUDIT)


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "commit.gpgsign=false", *args],
        capture_output=True, text=True, check=True,
    ).stdout.strip()


def init(path):
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    git(path, "config", "user.email", "t@t.t")
    git(path, "config", "user.name", "t")


def write(repo, rel, text):
    full = repo / rel
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(text)


def commit(repo, message):
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", message)


def make_world():
    tmp = Path(tempfile.mkdtemp())
    skel = tmp / "skeleton"
    inst = tmp / "instance"
    init(skel)
    write(skel, "q-system/a.txt", "skeleton a\n")
    commit(skel, "skeleton base")
    init(inst)
    write(inst, "q-system/a.txt", "skeleton a\n")
    write(inst, "q-investigate/case.md", "founder v1\n")
    commit(inst, "instance base")
    return skel, inst


def audit_instance(skel, inst, owned=()):
    entry = {"name": "inst", "path": str(inst), "subtree_prefix": "q-system"}
    return audit.audit_instance(entry, list(owned), audit.SkeletonBlobs(skel),
                                skeleton=skel)


def run_updater_guard(repo):
    text = UPDATER.read_text()
    guard = text.index("# Refuse tracked work in progress.")
    start = text.index("    if ! git diff --cached --quiet", guard)
    end = text.index("\n\n    # Checkpoint HERE", start)
    script = '''set -u
prefix=q-system
MODEL_RUN=0
pathspec_owned_excludes() { :; }
abandon_instance() { echo "REFUSED: $*"; exit 91; }
cd "$1"
for once in 1; do
''' + text[start:end] + '''
done
echo "ALLOWED"
'''
    return subprocess.run(["/bin/bash", "-c", script, "guard", str(repo)],
                          capture_output=True, text=True)


def run_early_updater_guard(repo):
    text = UPDATER.read_text()
    marker = "# REFUSE OUT-OF-SCOPE STAGED WORK BEFORE ANY WRITE"
    assert marker in text, "updater has no early out-of-scope staged guard"
    start = text.index("    out_of_scope_staged=0", text.index(marker))
    end = text.index("\n\n    # Clean up git lock files", start)
    script = '''set -u
prefix=q-system
INSTANCE_OWNED_SUBTREES=(output)
abandon_instance() { echo "REFUSED: $*"; exit 91; }
cd "$1"
''' + text[start:end] + '''
echo "ALLOWED"
'''
    return subprocess.run(["/bin/bash", "-c", script, "guard", str(repo)],
                          capture_output=True, text=True)


def row(updated, failed, names, ts):
    return {"ts": ts, "mode": "real", "skeleton_sha": "abc", "updated": updated,
            "failed": failed, "skipped": 0, "only": "", "failed_names": names}


def regression_rows():
    return [row(21, 1, ["a"], "t1"), row(20, 2, ["a", "inst"], "t2")]


def test_out_of_scope_staged_is_founder_blocked():
    skel, inst = make_world()
    write(inst, "q-investigate/case.md", "founder v2\n")
    git(inst, "add", "q-investigate/case.md")
    result = audit_instance(skel, inst)
    assert result["verdict"] == "BLOCKED-FOUNDER", result
    assert [(r["path"], r["kind"], r["staged"]) for r in result["blocked_by"]] == [
        ("q-investigate/case.md", "founder", True)
    ], result


def test_unstaged_out_of_scope_does_not_block():
    skel, inst = make_world()
    write(inst, "q-investigate/case.md", "founder v2\n")
    result = audit_instance(skel, inst)
    assert result["verdict"] == "WOULD-SYNC", result
    assert result["blocked_by"] == [], result


def test_updater_guard_refuses_repo_wide_staged_work():
    skel, inst = make_world()
    write(inst, "q-investigate/case.md", "founder v2\n")
    git(inst, "add", "q-investigate/case.md")
    staged_before = git(inst, "rev-parse", ":q-investigate/case.md")
    result = run_updater_guard(inst)
    assert result.returncode == 91, result.stdout + result.stderr
    assert "dirty working tree" in result.stdout, result.stdout
    assert git(inst, "rev-parse", ":q-investigate/case.md") == staged_before
    assert (inst / "q-investigate/case.md").read_text() == "founder v2\n"


def test_updater_guard_allows_unstaged_out_of_scope_work():
    skel, inst = make_world()
    write(inst, "q-investigate/case.md", "founder v2\n")
    result = run_updater_guard(inst)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ALLOWED" in result.stdout, result.stdout


def test_classifier_claimed_out_of_scope_staged_is_refused_before_write():
    skel, inst = make_world()
    rel = "q-consult/memory/state.json"
    write(inst, rel, '{"state": 1}\n')
    git(inst, "add", rel)
    staged_before = git(inst, "rev-parse", f":{rel}")

    classifier = UPDATER.parent / "q-system/hooks/auto-commit.py"
    claimed = subprocess.run(
        [sys.executable, str(classifier), "--system-state"],
        input=rel + "\n", capture_output=True, text=True, check=True,
    )
    assert claimed.stdout.splitlines() == [rel], claimed.stdout

    result = run_early_updater_guard(inst)
    assert result.returncode == 91, result.stdout + result.stderr
    assert "outside the sync scope" in result.stdout, result.stdout
    assert git(inst, "rev-parse", f":{rel}") == staged_before
    assert (inst / rel).read_text() == '{"state": 1}\n'

    text = UPDATER.read_text()
    marker = "# REFUSE OUT-OF-SCOPE STAGED WORK BEFORE ANY WRITE"
    assert text.index(marker) < text.index(
        'GITIGNORE_BLOCK="$SCRIPT_DIR/kipi-update-gitignore-block.py"')
    assert text.index(marker) < text.index(
        'sys_classifier="$SCRIPT_DIR/q-system/hooks/auto-commit.py"')


def test_early_guard_refuses_instance_owned_subtree_staged():
    skel, inst = make_world()
    rel = "q-system/output/state.json"
    write(inst, rel, '{"state": 1}\n')
    git(inst, "add", rel)
    result = run_early_updater_guard(inst)
    assert result.returncode == 91, result.stdout + result.stderr
    assert "outside the sync scope" in result.stdout, result.stdout


def test_in_scope_staged_remains_a_fleet_blocker():
    skel, inst = make_world()
    write(inst, "q-system/a.txt", "instance staged this\n")
    git(inst, "add", "q-system/a.txt")
    result = audit_instance(skel, inst)
    assert result["verdict"] == "BLOCKED-FLEET", result
    assert [(r["path"], r["kind"]) for r in result["blocked_by"]] == [
        ("q-system/a.txt", "staged-only")
    ], result


def test_correct_refusal_is_not_a_regression():
    skel, inst = make_world()
    write(inst, "q-investigate/case.md", "founder v2\n")
    git(inst, "add", "q-investigate/case.md")
    result = audit_instance(skel, inst)
    assert fh._correct_refusal(result) is True, result
    findings = fh.sweep_findings(regression_rows(), reach={"inst": result})
    assert [f["subject"] for f in findings] == [], findings


def test_mixed_founder_and_updater_exhaust_is_still_filed():
    skel, inst = make_world()
    write(inst, "q-investigate/case.md", "founder v2\n")
    git(inst, "add", "q-investigate/case.md")
    write(inst, "q-system/a.txt", "instance staged this\n")
    git(inst, "add", "q-system/a.txt")
    result = audit_instance(skel, inst)
    assert fh._correct_refusal(result) is False, result
    findings = fh.sweep_findings(regression_rows(), reach={"inst": result})
    assert [f["subject"] for f in findings] == ["sweep-regressed-inst"], findings
    assert "q-investigate/case.md" in findings[0]["volatile"], findings[0]


TESTS = [
    test_out_of_scope_staged_is_founder_blocked,
    test_unstaged_out_of_scope_does_not_block,
    test_updater_guard_refuses_repo_wide_staged_work,
    test_updater_guard_allows_unstaged_out_of_scope_work,
    test_classifier_claimed_out_of_scope_staged_is_refused_before_write,
    test_early_guard_refuses_instance_owned_subtree_staged,
    test_in_scope_staged_remains_a_fleet_blocker,
    test_correct_refusal_is_not_a_regression,
    test_mixed_founder_and_updater_exhaust_is_still_filed,
]

if __name__ == "__main__":
    for test in TESTS:
        test()
        print(f"  ok: {test.__name__}")
    print(f"PASS: {len(TESTS)} staged-scope cases")
