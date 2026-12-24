"""ASK-7808: the phase-1 KTLYST sweeps name their files and honour only exact,
reasoned allowlist entries.

Scar: Nightly gates run 50762067318 failed both sweeps with "9 files" and
"15 files" and no paths, so finding the files was half the ticket. And the
ASK-6627 sweep was once gamed by splitting the token with string concatenation;
the allowlist is the open way to keep a file, and every entry says why.

Every case runs on a temp tree, never on the repo.
"""
import importlib.util
import py_compile
import re
import subprocess
import sys
from pathlib import Path

import pytest

VALIDATOR = Path(__file__).resolve().parents[4] / "validate-separation.py"
PATTERN = r"KTLYST|ktlyst|q-ktlyst|/Users/assafkip"


def load_validator():
    spec = importlib.util.spec_from_file_location("validate_separation_7808", VALIDATOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tree(tmp_path):
    root = tmp_path / "q-system"
    (root / "scripts").mkdir(parents=True)
    (root / "output").mkdir()
    (root / "scripts" / "clean.py").write_text("print('fine')\n")
    (root / "scripts" / "leak.py").write_text("# routed to ktlyst-saas-product\n")
    (root / "scripts" / "home.sh").write_text("cd /Users/assafkipnis/x\n")
    (root / "scripts" / "kept.json").write_text('{"name": "ktlyst"}\n')
    (root / "output" / "skipped.md").write_text("KTLYST\n")
    return root


def test_hits_are_named_by_path(tmp_path):
    v = load_validator()
    hits, allowed = v.ref_sweep(str(tree(tmp_path)), PATTERN, dir_excludes={"output"},
                                allowlist={}, repo_root=str(tmp_path))
    assert hits == ["q-system/scripts/home.sh", "q-system/scripts/kept.json",
                    "q-system/scripts/leak.py"]
    assert allowed == []


def test_allowlist_is_exact_path_not_substring(tmp_path):
    v = load_validator()
    root = str(tree(tmp_path))
    allow = {"q-system/scripts/kept.json": "fixture reason"}
    hits, allowed = v.ref_sweep(root, PATTERN, dir_excludes={"output"},
                                allowlist=allow, repo_root=str(tmp_path))
    assert allowed == ["q-system/scripts/kept.json"]
    assert "q-system/scripts/kept.json" not in hits
    # A substring of an allowlisted path keeps nothing else out.
    allow = {"kept": "substring is not a path"}
    hits, _ = v.ref_sweep(root, PATTERN, dir_excludes={"output"},
                          allowlist=allow, repo_root=str(tmp_path))
    assert "q-system/scripts/kept.json" in hits


def test_suffix_filter_matches_the_scripts_gate(tmp_path):
    v = load_validator()
    hits, _ = v.ref_sweep(str(tree(tmp_path)), r"KTLYST|ktlyst|q-ktlyst",
                          suffixes=(".py", ".sh"), allowlist={}, repo_root=str(tmp_path))
    assert hits == ["q-system/scripts/leak.py"]


def test_a_compiled_copy_is_not_a_finding_but_its_source_is(tmp_path):
    """Nightly run 51510360180: pytest ran first, and the sweep then failed on 6 .pyc files."""
    v, scripts = load_validator(), tmp_path / "q-system"
    scripts.mkdir()
    split = scripts / "split.py"
    split.write_text('X = "KT" + "LYST"\n')
    # Named by hand: PYTHONPYCACHEPREFIX would put it outside the swept tree, and the
    # test would then pass with the fix taken away.
    cache = scripts / "__pycache__" / "split.pyc"
    compiled = Path(py_compile.compile(str(split), cfile=str(cache)))
    assert b"KTLYST" in compiled.read_bytes()  # the bait is real
    assert v.full_sweep(repo_root=str(tmp_path))[0] == []
    (scripts / "plain.py").write_text('X = "KT' + 'LYST"\n')
    assert v.full_sweep(repo_root=str(tmp_path))[0] == ["q-system/plain.py"]


def test_every_allowlist_entry_has_a_reason_and_exists():
    v = load_validator()
    repo = VALIDATOR.parent
    for rel, why in v.SEPARATION_ALLOWLIST.items():
        assert why and len(why) > 20, rel
        assert (repo / rel).is_file(), f"stale allowlist entry: {rel}"


# --- ASK-7832: the same sweeps on a PR's own files. Red 13 of 14 nights because
# they ran only at night, so the PR that broke them merged green.
def changed_repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / "q-system/.q-system/tests").mkdir(parents=True)
    (repo / "q-system/.q-system/tests/old.py").write_text("# ktlyst on main\n")
    (repo / "q-system/.q-system/tests/ok.py").write_text("x = 1\n")

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", *args],
                       cwd=repo, check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    git("add", "-A")
    git("commit", "-q", "-m", "base")
    git("tag", "base")
    return repo, git


def commit_file(repo, git, rel, text):
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    git("add", "-A")
    git("commit", "-q", "-m", "change")


def test_changed_fails_on_a_reference_the_change_adds(tmp_path, capsys):
    repo, git = changed_repo(tmp_path)
    commit_file(repo, git, "q-system/.q-system/tests/new.py", "P = '~/ktlyst-saas'\n")
    assert load_validator().sweep_changed("base", str(repo)) == 1
    assert "hit q-system/.q-system/tests/new.py" in capsys.readouterr().out


def test_changed_fails_on_a_home_path_in_a_log_fixture(tmp_path):
    repo, git = changed_repo(tmp_path)
    commit_file(repo, git, "q-system/fixtures/run.log", "at /Users/assafkipnis/x\n")
    assert load_validator().sweep_changed("base", str(repo)) == 1


def test_changed_passes_a_clean_change_while_main_carries_a_hit(tmp_path):
    repo, git = changed_repo(tmp_path)
    commit_file(repo, git, "q-system/.q-system/tests/ok.py", "x = 2\n")
    assert load_validator().sweep_changed("base", str(repo)) == 0


def test_changed_notes_but_does_not_fail_an_older_hit_in_a_touched_file(tmp_path, capsys):
    repo, git = changed_repo(tmp_path)
    commit_file(repo, git, "q-system/.q-system/tests/old.py", "# ktlyst on main\nx = 2\n")
    assert load_validator().sweep_changed("base", str(repo)) == 0
    assert "note: q-system/.q-system/tests/old.py" in capsys.readouterr().out


@pytest.mark.parametrize("added", ["# ktlyst again\n", "P = '/Users/assafkipnis/x'\n"])
def test_changed_fails_on_a_new_reference_beside_an_older_one(tmp_path, added):
    repo, git = changed_repo(tmp_path)
    commit_file(repo, git, "q-system/.q-system/tests/old.py", "# ktlyst on main\n" + added)
    assert load_validator().sweep_changed("base", str(repo)) == 1


def test_a_byte_that_is_not_utf8_does_not_hide_a_reference(tmp_path):
    repo, git = changed_repo(tmp_path)
    log = repo / "q-system/.q-system/tests/run.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_bytes(b"caf\xe9 ktlyst\n")
    git("add", "-A")
    git("commit", "-qm", "log")
    assert load_validator().sweep_changed("base", str(repo)) == 1


def test_changed_refuses_a_base_git_cannot_read(tmp_path):
    repo, _ = changed_repo(tmp_path)
    assert load_validator().sweep_changed("no-such-ref", str(repo)) == 1


@pytest.mark.parametrize("text,code", [("P = '~/ktlyst-saas'\n", 1), ("x = 2\n", 0)])
def test_the_command_line_exits_with_the_verdict(tmp_path, text, code):
    # validate.yml sees only the exit code. A main() that dropped it passed every test above.
    repo, git = changed_repo(tmp_path)
    (repo / "validate-separation.py").write_text(VALIDATOR.read_text())
    commit_file(repo, git, "q-system/.q-system/tests/new.py", text)
    run = subprocess.run([sys.executable, "validate-separation.py", "--changed", "base"],
                         cwd=repo, capture_output=True, text=True)
    assert run.returncode == code, run.stdout + run.stderr


def test_validate_yml_runs_the_changed_sweep():
    text = (VALIDATOR.parent / ".github/workflows/validate.yml").read_text()
    assert re.search(r'^\s+python3 validate-separation\.py --changed "\$base"$', text, re.M)
