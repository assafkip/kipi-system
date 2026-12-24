"""Every test file has one check that runs it, and a change to it picks it (ASK-7804).

Founder, 2026-12-23: "each of the two test checks assumed that the other one covered it.
We can't have that. Each test needs to have its own test check. It shouldn't be up to
choice." The capability gate (`validate` on GitHub) is that check. PR #1555 is the miss:
its red test lived in this folder, `validate` exempted the folder and `verify` only maps
a changed file inside a test's own suite.

What proves a picked test RAN is not here: gate_parts.py --join compares the plan with the
rows each part measured, on every run of `validate`.
"""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "q-system" / ".q-system" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import capability_manifest  # noqa: E402

_spec = importlib.util.spec_from_file_location("change_size", SCRIPTS / "change-size.py")
cs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cs)


def _ls(*globs):
    return subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", *globs], check=True,
                          capture_output=True, text=True).stdout.split("\0")[:-1]


def _picked(changed):
    declared, fragments, covers = cs.read_declared(ROOT)
    texts, _ = cs.read_code(ROOT)
    verdict = cs.plan([(p, 1) for p in changed], declared, texts, fragments=fragments, covers=covers)
    return set(declared) if verdict["full_suite"] else set(verdict["selected_tests"])


def test_every_tracked_test_file_is_in_the_picker():
    # Its own list, not the module's: a pattern that lost a spelling must show here.
    files = {p for p in _ls() if Path(p).name.startswith(("test_", "test-"))
             and p.endswith((".py", ".sh"))}
    assert len(files) > 800
    left = sorted(files - set(cs.read_declared(ROOT)[0]))
    assert not left, f"{len(left)} test file(s) no check can pick: {left[:10]}"


def test_a_test_that_scans_the_tree_says_what_reaches_it():
    """`covers`, or `always` with the reason. With neither, the set that runs on every change
    grew from 72 tests to 288 in three months and nobody had to say why (ASK-7719)."""
    entries = {e["path"]: e for e in capability_manifest.load(ROOT, [])["expected_tests"]}
    silent, both = [], []
    for path, text in cs.read_declared(ROOT)[0].items():
        if cs.scans_the_tree(text):
            e = entries.get(path, {})
            why = str(e.get("always") or "").strip()
            (both if why and e.get("covers") else silent if not why and not e.get("covers") else []).append(path)
    assert not silent, (f"{len(silent)} test(s) scan the tree and do not say what reaches them. Add to the "
                        f'declaration "covers": [globs], or "always": "why it runs on every change": {silent[:10]}')
    assert not both, f"covers and always exclude each other: {both[:10]}"


def test_a_change_to_a_test_picks_that_test():
    # One that had no declaration on 2026-12-23, in the folder PR #1555 fell through.
    mine = "q-system/.q-system/tests/test_disk_janitor_reclaim.py"
    assert mine in _picked([mine])


def test_a_change_to_a_script_picks_the_undeclared_test_that_drives_it():
    # The One Road acceptance line, and the janitor of PR #1555.
    assert "q-system/.q-system/tests/test_lean_call.py" in _picked(
        ["q-system/.q-system/scripts/linear-dor-drafter.py"])
    # test_memory_cause.py loads the janitor by path, so only its NAME in the text ties them;
    # PR #1552 turned it red with both checks green.
    got = _picked(["q-system/.q-system/scripts/disk_janitor.py"])
    for name in ("test_disk_janitor_reclaim.py", "test_memory_cause.py"):
        assert any(p.endswith("/" + name) for p in got), name


def test_the_skeleton_alone_derives_and_a_git_that_fails_is_loud(tmp_path):
    (tmp_path / "test_x.py").write_text("def test_a():\n    pass\n")
    for cmd in (["init", "-q"], ["add", "test_x.py"]):
        subprocess.run(["git", "-C", str(tmp_path), *cmd], check=True)
    assert capability_manifest.undeclared_tests(tmp_path, set()) == []  # an instance: its overlay's to say
    (tmp_path / "instance-registry.json").write_text("{}")
    assert capability_manifest.undeclared_tests(tmp_path, set()) == [{"path": "test_x.py", "runner": "pytest"}]
    (tmp_path / ".git" / "index").write_text("broken")
    with pytest.raises(RuntimeError, match="git ls-files failed"):
        capability_manifest.undeclared_tests(tmp_path, set())


def test_the_declaration_of_a_test_in_a_dot_folder_is_read(tmp_path):
    folder = tmp_path / capability_manifest.FRAGMENT_DIR / "expected_tests"
    folder.mkdir(parents=True)
    entry = {"path": ".d/test_x.py", "runner": "pytest"}
    (folder / capability_manifest.fragment_name("expected_tests", entry)).write_text(json.dumps(entry))
    (folder / ".DS_Store").write_text("x")
    (folder.parent / capability_manifest.META_FILE).write_text('{"schema_version": 1}')
    errors = []
    assert capability_manifest.load(tmp_path, errors)["expected_tests"] == [entry], errors


def test_the_runner_by_rule_is_the_runner_declared():
    """A wrong runner is a green that ran nothing (ASK-1145)."""
    for frag in (ROOT / capability_manifest.FRAGMENT_DIR / "expected_tests").glob("*.json"):
        e = json.loads(frag.read_text())
        got = capability_manifest.runner_for(e["path"], (ROOT / e["path"]).read_text(errors="replace"))
        assert got == e["runner"] or (got, e["runner"]) == ("pytest", "python3"), e["path"]


def test_every_tracked_shell_script_parses_with_bin_bash():
    bad = [p for p in _ls("*.sh") if (ROOT / p).is_file()
           and subprocess.run(["/bin/bash", "-n", str(ROOT / p)], capture_output=True).returncode]
    assert not bad, bad
