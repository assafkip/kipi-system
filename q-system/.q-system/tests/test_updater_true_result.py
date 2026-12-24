#!/usr/bin/env python3
"""kipi-update.sh ends with one true line per registered project (ASK-7405).

The founder, 2026-12-23: fix the "success" issue. A project whose path was gone was a SKIP and
the run exited 0 (104 times in the live log), and a project was called updated because the step
had run, never because its files were read. Every repo here is made in a temp folder.
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = "q-system/.q-system/scripts/"
CARRIED = ("kipi-update.sh", "kipi-update-preserve-scan.py", "kipi-update-deletion-guard.py",
           "kipi-update-gitignore-block.py", "validate-separation.py", "fleet-reach-audit.py", ".gitignore",
           SCRIPTS + "propagation-leak-gate.py", SCRIPTS + "fleet-replica-divergence.py",
           SCRIPTS + "containment-targets.py", "q-system/hooks/auto-commit.py")
BASELINE = {"schema_version": 1, "classifier_sha256": None, "entries": [],
            "blocking_classes": ["case_proof_gap", "client_identity", "dated_interaction", "pricing",
                                 "relationship", "source_identity", "sourced_interaction"]}
RULE = ".claude/rules/demo.md"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t.t",
                           "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True).stdout


def put(path, text, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)


def repo(path, rule="old\n"):
    put(path / "q-system" / "tracked.md", rule)
    put(path / RULE, rule)
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.name", "t")
    git(path, "config", "user.email", "t@t.t")
    git(path, "add", "-A", "-f")
    git(path, "commit", "-q", "-m", "start")
    return path


def hook(path, name, body):
    put(path / ".git" / "hooks" / name, "#!/bin/bash\n" + body, 0o755)


class Fleet:
    def __init__(self, root):
        self.root, self.src, self.rows = root, root / "skel", []
        for f in CARRIED:
            (self.src / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / f, self.src / f)
        put(self.src / "q-system/.q-system/state/propagation-leak-baseline.json", json.dumps(BASELINE))
        put(self.src / SCRIPTS / "capability-gate.py", "raise SystemExit(0)\n")
        repo(self.src, "new\n")

    def add(self, name, make=True, **marks):
        path = self.root / name
        self.rows.append({"name": name, "path": str(path), "subtree_prefix": "q-system", "type": "subtree", **marks})
        return repo(path) if make else path

    def run(self, *args):
        (self.src / "instance-registry.json").write_text(json.dumps({"instances": self.rows}))
        env = {**os.environ, "HOME": str(self.root / "home"), "KIPI_FLEET_SWEEP_HISTORY": str(self.root / "history.jsonl")}
        r = subprocess.run(["bash", str(self.src / "kipi-update.sh"), *args], capture_output=True, text=True, env=env)
        self.out, self.code = r.stdout + r.stderr, r.returncode
        self.said = dict(re.findall(r"^  RESULT (\S+): (.+)$", self.out, re.M))
        return self

    def alert(self):
        """What lessons-daily.sh's alert says about this run."""
        return subprocess.run(["python3", str(ROOT / SCRIPTS / "fanout_failure_reason.py")], input=self.out,
                              capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture(scope="module")
def mixed(tmp_path_factory):
    f = Fleet(tmp_path_factory.mktemp("mixed"))
    f.add("fresh")
    hook(f.add("refused"), "pre-commit", "echo no; exit 1\n")
    # Every step succeeds and the project is on its old version again: only reading it shows that.
    hook(f.add("reverted"), "post-commit", "git update-ref HEAD HEAD~1\n")
    f.add("gone", make=False)
    f.add("parked", make=False, absent="kept on the other Mac")
    f.add("unmanaged", skeleton_managed=False, type="standalone")
    f.add("folded", make=False, status="merged into fresh")
    return f.run()


def test_every_registered_project_has_one_line(mixed):
    names = [n for n, _ in re.findall(r"^  RESULT (\S+): (.+)$", mixed.out, re.M)]
    assert sorted(names) == sorted(r["name"] for r in mixed.rows), mixed.out[-3000:]


@pytest.mark.parametrize("name,line", [
    ("fresh", r"updated"),
    ("refused", r"failed: .*commit.*"),   # the cause, not only "not on this version"
    ("reverted", r"failed: .*not on this version.*demo\.md"),
    ("gone", r"failed: .*does not exist.*absent.*"),
    ("parked", r"skipped: .*kept on the other Mac"),
    ("unmanaged", r"skipped: .+"),
    ("folded", r"skipped: merged into fresh"),
])
def test_the_line_is_what_happened(mixed, name, line):
    assert re.fullmatch(line, mixed.said.get(name, "")), (mixed.said, mixed.out[-3000:])


def test_a_project_without_the_version_fails_the_run_and_is_named(mixed):
    row = json.loads((mixed.root / "history.jsonl").read_text().splitlines()[-1])
    assert mixed.code == 1
    assert sorted(row["failed_names"]) == ["gone", "refused", "reverted"], row
    assert (row["updated"], row["failed"], row["skipped"]) == (1, 3, 3), row
    assert "NOT UPDATED" in mixed.out and "- reverted (" in mixed.out


def test_a_red_gate_fails_the_run_and_the_counts_say_what_the_line_says(tmp_path):
    f = Fleet(tmp_path)
    put(f.src / SCRIPTS / "capability-gate.py", "raise SystemExit(1)\n")
    git(f.src, "commit", "-q", "-am", "a gate that is red")
    f.add("fresh")
    assert f.run().code == 1 and re.match("updated: .*capability gate is red", f.said["fresh"]), f.out[-3000:]
    assert "Updated: 1\n  Failed:  0\n" in f.out, f.out[-3000:]
    assert f.alert() == f"fresh: {f.said['fresh'].removeprefix('updated: ')}"


def test_a_reading_that_breaks_is_a_failure(tmp_path):
    f = Fleet(tmp_path)
    f.add("fresh")
    scan = f.src / "kipi-update-preserve-scan.py"
    scan.write_text(scan.read_text().replace("def versions(argv):\n", "def versions(argv):\n    return 1\n"))
    git(f.src, "commit", "-q", "-am", "a reader that breaks")
    assert f.run().code == 1 and f.said == {} and "could not be read after the run" in f.out, f.out[-3000:]


def test_a_file_of_the_same_size_and_time_is_still_copied(tmp_path):
    f = Fleet(tmp_path)
    put(f.src / "plugins/demo/content.txt", "plugin v2\n")
    git(f.src, "add", "-A", "-f")
    git(f.src, "commit", "-q", "-m", "a plugin")
    p = f.add("fresh")
    put(p / "plugins/demo/content.txt", "plugin v1\n")
    git(p, "add", "-A", "-f")
    git(p, "commit", "-q", "-m", "its old copy")
    for side in (f.src, p):
        os.utime(side / "plugins/demo/content.txt", (1_700_000_000, 1_700_000_000))
    assert f.run().code == 0 and f.said["fresh"] == "updated", f.out[-3000:]
    assert (p / "plugins/demo/content.txt").read_text() == "plugin v2\n"


def test_a_dry_run_claims_no_update(tmp_path):
    f = Fleet(tmp_path)
    f.add("fresh")
    assert f.run("--dry-run").code == 0, f.out[-3000:]
    assert f.said == {"fresh": "skipped: dry run, nothing was written"}


def test_a_run_where_everybody_has_it_passes_and_says_who_already_did(tmp_path):
    f = Fleet(tmp_path)
    f.add("fresh")
    f.add("parked", make=False, absent="kept on the other Mac")
    assert f.run().code == 0, f.out[-3000:]
    assert f.said["fresh"] == "updated"
    f.add("second")
    assert f.run().code == 0, f.out[-3000:]
    assert f.said == {"fresh": "already level", "second": "updated", "parked": f.said["parked"]}
    assert f.run("--only", "second").code == 0 and f.said == {"second": "already level"}


def test_one_missing_path_alone_fails_the_run(tmp_path):
    f = Fleet(tmp_path)
    f.add("fresh")
    f.add("gone", make=False)
    assert f.run().code == 1, f.out[-3000:]


def test_a_direct_clone_is_read_against_the_origin_it_pulls(tmp_path):
    f = Fleet(tmp_path)
    put(tmp_path / "origin" / SCRIPTS / "capability-gate.py", "raise SystemExit(0)\n")
    origin = repo(tmp_path / "origin", "its own\n")
    clone = f.add("clone", make=False, type="direct-clone")
    subprocess.run(["git", "clone", "-q", "-c", "user.name=t", "-c", "user.email=t@t.t", str(origin), str(clone)], check=True)
    put(origin / RULE, "newer\n")
    git(origin, "commit", "-q", "-am", "newer")
    assert f.run().code == 0 and f.said["clone"] == "updated", f.out[-3000:]
    # a later step of the run puts the old commit back: the pull said OK, the version is gone
    put(origin / SCRIPTS / "capability-gate.py", "import os, sys\nos.system(f'git -C {sys.argv[2]} reset -q --keep origin/main~1')\n")
    git(origin, "commit", "-q", "-am", "newest")
    assert f.run().code == 1 and re.match("failed: not on this version.*origin/main", f.said["clone"]), f.out[-3000:]
    assert f.alert() == f"clone not updated ({f.said['clone'].removeprefix('failed: ')})"


def test_a_file_the_project_ignores_is_not_a_missing_version(tmp_path):
    f = Fleet(tmp_path)
    put(f.src / ".claude/rules/note.bak", "x\n")
    git(f.src, "add", "-A", "-f")
    git(f.src, "commit", "-q", "-m", "a backup file")
    p = f.add("fresh")
    put(p / ".gitignore", "*.bak\n")
    git(p, "add", "-A")
    git(p, "commit", "-q", "-m", "ignore")
    assert f.run().code == 0 and f.said["fresh"] == "updated", f.out[-3000:]
