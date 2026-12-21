"""ASK-7808: the phase-1 KTLYST sweeps name their files and honour only exact,
reasoned allowlist entries.

Scar: Nightly gates run 50762067318 failed both sweeps with "9 files" and
"15 files" and no paths, so finding the files was half the ticket. And the
ASK-6627 sweep was once gamed by splitting the token with string concatenation;
the allowlist is the open way to keep a file, and every entry says why.

Every case runs on a temp tree, never on the repo.
"""
import importlib.util
from pathlib import Path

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


def test_every_allowlist_entry_has_a_reason_and_exists():
    v = load_validator()
    repo = VALIDATOR.parent
    for rel, why in v.SEPARATION_ALLOWLIST.items():
        assert why and len(why) > 20, rel
        assert (repo / rel).is_file(), f"stale allowlist entry: {rel}"
