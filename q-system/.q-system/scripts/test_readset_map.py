"""Read-set map: what takes a scanner off change-size's floor, and the gate
check that keeps the map true (ASK-6651).

Three layers, each against a throwaway tree under tmp_path (no live data):
  * the decisions in readset_map.py, handed entries as data,
  * the recorder (readset/sitecustomize.py) run for real in a child Python,
  * capability-gate.py's run_tests recording a test and going RED when the
    test reads something its committed entry does not hold.
Each decision point has a named case that a one-line mutant of it fails.
"""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def _load(name, filename):
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))  # capability-gate imports capability_manifest
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def rs():
    return _load("readset_map_under_test", "readset_map.py")


T = "q-system/.q-system/tests/test_scan.py"
ENTRY = {"blob": "b1", "opaque": False, "why": [], "py": "%d.%d" % sys.version_info[:2],
         "files": [T, "q-system/lessons/a.md", "q-system/canonical/rules.md"],
         "missing": ["q-system/lessons/new"],
         "dirs": ["q-system/lessons"],
         "imports": ["q-system/.q-system/scripts"],
         "names": ["json", "lessons_index"]}


def blobs(t):
    return "b1"


# ------------------------------------------------------------ the decisions
def test_a_change_nothing_read_reaches_takes_the_scanner_off(rs):
    off = rs.off_the_floor({T}, ["plugins/x/y.py", "q-system/.q-system/scripts/other.py"], {T: ENTRY}, blobs)
    assert off == {T}


def test_a_changed_file_the_test_read_keeps_it(rs):
    # Outside every listed dir, so only the exact file match can keep it.
    assert rs.off_the_floor({T}, ["q-system/canonical/rules.md"], {T: ENTRY}, blobs) == set()


def test_a_path_added_under_a_listed_dir_keeps_it_at_any_depth(rs):
    assert rs.off_the_floor({T}, ["q-system/lessons/b.md"], {T: ENTRY}, blobs) == set()
    # The growth hole: a new SUBDIRECTORY's file is a new entry in the listing.
    assert rs.off_the_floor({T}, ["q-system/lessons/deep/c.md"], {T: ENTRY}, blobs) == set()


def test_a_path_added_at_or_under_a_missing_stat_keeps_it(rs):
    e = dict(ENTRY, dirs=[])
    assert rs.off_the_floor({T}, ["q-system/lessons/new/x.md"], {T: e}, blobs) == set()


def test_an_import_dir_touches_only_on_a_name_the_test_imported(rs):
    e = dict(ENTRY, dirs=[], missing=[])
    keep = ["q-system/.q-system/scripts/lessons_index.py"]
    leave = ["q-system/.q-system/scripts/unrelated_tool.py"]
    assert rs.off_the_floor({T}, keep, {T: e}, blobs) == set()
    assert rs.off_the_floor({T}, leave, {T: e}, blobs) == {T}


def test_an_opaque_entry_stays_on_the_floor(rs):
    assert rs.off_the_floor({T}, ["plugins/x/y.py"], {T: dict(ENTRY, opaque=True)}, blobs) == set()


def test_a_test_file_whose_blob_moved_stays_on_the_floor(rs):
    assert rs.off_the_floor({T}, ["plugins/x/y.py"], {T: ENTRY}, lambda t: "b2") == set()


def test_a_test_with_no_entry_stays_on_the_floor(rs):
    assert rs.off_the_floor({T}, ["plugins/x/y.py"], {"other": ENTRY}, blobs) == set()


def git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t.invalid", *args],
                   check=True, capture_output=True)


def _tracked_repo(tmp_path, paths):
    root = tmp_path / "tracked"
    for rel in paths:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("x")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root


def test_a_run_that_read_more_than_its_entry_is_stale_and_less_is_not(rs, tmp_path):
    root = _tracked_repo(tmp_path, [T, "q-system/lessons/a.md", "q-system/canonical/rules.md",
                                    "q-system/canonical/z.md"])
    rec = {k: set(ENTRY[k]) for k in rs._SETS}
    rec["why"] = set()
    assert rs.stale(ENTRY, rec, T, "b1", root) == []
    rec["files"] = set(ENTRY["files"]) - {"q-system/lessons/a.md"}
    assert rs.stale(ENTRY, rec, T, "b1", root) == []          # a smaller read set is safe
    rec["files"] = set(ENTRY["files"]) | {"q-system/canonical/z.md"}
    why = rs.stale(ENTRY, rec, T, "b1", root)
    assert why and "q-system/canonical/z.md" in why[0]


def test_one_filter_keeps_only_what_a_pr_can_touch(rs, tmp_path):
    # The map is tracked in the real repo, so it is tracked here: only the
    # map-dir rule can drop it.
    root = _tracked_repo(tmp_path, [T, "lib/mod_a.py", ".gitignore", rs.MAP_REL])
    (root / ".gitignore").write_text("*.log\n")
    git(root, "commit", "-q", "-am", "ignore logs")
    (root / ".pytest_cache").mkdir()
    (root / ".pytest_cache" / "README.md").write_text("x")       # exists, untracked: the run made it
    (root / "pytest-cache-files-ab12cd34").mkdir()
    rec = {"files": {T, ".pytest_cache/README.md", "absent.txt", "gone.log", rs.MAP_REL},
           "missing": {".pytest_cache", "lib/new_mod.py"},
           "dirs": {"pytest-cache-files-ab12cd34", "lib"},
           "imports": {"lib"}, "names": {"mod_a", "zstd", "_io_kqueue"}, "why": set()}
    kept = rs.inputs(rec, root)
    assert kept["files"] == {T, "absent.txt"}          # tracked, or absent and not ignored
    assert kept["missing"] == {"lib/new_mod.py"}
    assert kept["dirs"] == {"lib"}
    assert kept["names"] == {"mod_a", "zstd", "_io_kqueue"}   # whole: touches() needs them all
    # Build and check share the filter: an entry built from this run is not
    # stale against the same run plus fresh cache reads.
    # Made by the run and renamed away before the filter ran: absent, untracked,
    # not ignored, yet not an input (pytest's cold cache, PR #1062 major 2).
    gone = {"pytest-cache-files-zz99/README.md", "pytest-cache-files-zz99"}
    assert rs.inputs(dict(rec, files=rec["files"] | gone, created={"pytest-cache-files-zz99"}),
                     root)["files"] == {T, "absent.txt"}
    entry = rs.entry_from(rec, T, "b", root)
    rec2 = dict(rec, files=rec["files"] | {"pytest-cache-files-ab12cd34/CACHEDIR.TAG"})
    (root / "pytest-cache-files-ab12cd34" / "CACHEDIR.TAG").write_text("x")
    assert rs.stale(entry, rec2, T, "b", root) == []


# --------------------------------------------- change-size applies the map
def test_change_size_plan_takes_only_floor_scanners_off(rs):
    cs = _load("change_size_under_test", "change-size.py")
    named = "q-system/.q-system/tests/test_widget.py"
    declared = {T: "for p in Path('q-system/lessons').glob('*.md'): pass",
                named: "import widget  # glob the tree too\nfor p in x.glob('*'): pass"}
    changed = [("q-system/.q-system/scripts/widget.py", 1)]
    plan = lambda m: cs.plan(changed, declared, {}, readmap=m, blob_of=blobs)  # noqa: E731
    assert plan({})["selected_tests"] == sorted([T, named])
    # The map takes T off; `named` is selected by name, so its entry cannot.
    m = {T: ENTRY, named: dict(ENTRY, files=[named])}
    assert plan(m)["selected_tests"] == [named]
    # A PR that edits the map, or any readset machinery file, takes nothing off.
    for machine in rs.MACHINERY:
        edit = changed + [(machine, 3)]
        got = cs.plan(edit, declared, {}, readmap=m, blob_of=blobs)
        assert T in got["selected_tests"], machine


def test_a_name_resolving_outside_the_repo_still_touches(rs):
    # `json` resolves to the stdlib; a PR that adds json.py in an import dir
    # shadows it for this test.
    e = dict(ENTRY, files=[T], dirs=[], missing=[], imports=["lib"], names=["json"])
    assert rs.off_the_floor({T}, ["lib/json.py"], {T: e}, blobs) == set()
    assert rs.off_the_floor({T}, ["lib/other.py"], {T: e}, blobs) == {T}


def test_freshness_compares_only_names_a_repo_module_satisfies(rs, tmp_path):
    root = _tracked_repo(tmp_path, [T, "lib/mod_a.py", "lib/mod_b.py"])
    entry = dict(ENTRY, files=[T], dirs=[], missing=[], imports=["lib"], names=["mod_a"])
    rec = {"files": {T}, "missing": set(), "dirs": set(), "imports": {"lib"},
           "names": {"mod_a", "zstd", "_io_kqueue"}, "why": set(), "created": set()}
    assert rs.stale(entry, rec, T, "b1", root) == []           # platform noise is not a finding
    rec["names"] = rec["names"] | {"mod_b"}
    why = rs.stale(entry, rec, T, "b1", root)
    assert why and "mod_b" in why[0]


def test_a_git_failure_fails_the_check_closed(rs, tmp_path, monkeypatch):
    _tracked_repo(tmp_path, [T, "data/a.txt", "data/b.txt"])
    entry = dict(ENTRY, files=[T, "data/a.txt"], dirs=[], missing=[], imports=[], names=[])
    rec = {"files": {T, "data/a.txt", "data/b.txt"}, "missing": set(), "dirs": set(),
           "imports": set(), "names": set(), "why": set(), "created": set()}
    real = subprocess.run

    def broken(cmd, *a, **kw):
        if cmd[:1] == ["git"]:
            return subprocess.CompletedProcess(cmd, 128, "", "fatal: not a git repository")
        return real(cmd, *a, **kw)
    monkeypatch.setattr(rs.subprocess, "run", broken)
    why = rs.stale(entry, rec, T, "b1", tmp_path / "tracked" / ".")   # a root lru_cache has not seen
    assert why and "fails closed" in why[-1]


def test_an_entry_that_lists_the_repo_root_is_built_opaque(rs, tmp_path):
    root = _tracked_repo(tmp_path, [T])
    rec = {"files": {T}, "missing": set(), "dirs": {"."}, "imports": set(), "names": set(),
           "why": set(), "created": set()}
    e = rs.entry_from(rec, T, "b", root)
    assert e["opaque"] and "repo root" in e["why"][-1]


# ------------------------------------------------------- the recorder, live
def _record(rs, tmp_path, body):
    root = tmp_path / "repo"
    (root / "data" / "sub").mkdir(parents=True, exist_ok=True)
    (root / "data" / "a.txt").write_text("a")
    (root / "t.py").write_text(body)
    logs = tmp_path / "logs"
    env = rs.recorder_env({"PATH": "/usr/bin:/bin"}, root, "t.py", logs)
    subprocess.run([sys.executable, "t.py"], cwd=root, env=env, check=True, timeout=60)
    return rs.read_logs(logs, "t.py")


def test_the_recorder_sees_opens_listings_and_missing_stats(rs, tmp_path):
    rel = rs.MAP_REL
    rec = _record(rs, tmp_path, "import os\nopen('data/a.txt').read()\n"
                                "os.listdir('data')\nos.path.exists('data/nope')\n"
                                f"os.makedirs(os.path.dirname({rel!r}), exist_ok=True)\n"
                                f"open({rel!r}, 'w').write('{{}}')\nopen({rel!r}).read()\n")
    assert {"t.py", "data/a.txt"} <= rec["files"]
    assert not any(f.startswith("q-system/") for f in rec["files"])   # the map is not an input
    rec = _record(rs, tmp_path, "open('data/made.txt', 'w').write('x')\nopen('data/made.txt').read()\n")
    assert "data/made.txt" in rec["created"]
    assert "data" in rec["dirs"]
    assert "data/nope" in rec["missing"]
    assert not rec["why"]


def test_a_shell_child_in_the_repo_makes_the_test_opaque(rs, tmp_path):
    rec = _record(rs, tmp_path, "import subprocess\nsubprocess.run(['/bin/sh', '-c', 'cat data/a.txt'], capture_output=True)\n")
    assert rec["why"]
    git(tmp_path / "repo", "init", "-q")         # entry_from needs git's tracked list
    assert rs.entry_from(rec, "t.py", "b", tmp_path / "repo")["opaque"]


def test_a_python_child_that_drops_the_recorder_makes_the_test_opaque(rs, tmp_path):
    rec = _record(rs, tmp_path, "import subprocess, sys\n"
                                "subprocess.run([sys.executable, '-I', '-c', 'pass'])\n")
    assert rec["why"]


# --------------------------------------------------- the gate's freshness
def _gate_repo(rs, gate, tmp_path):
    """A git repo whose test reads a file named by another file (the growth
    case) and also reads the map when there is one (PR #1062 major 1)."""
    root = tmp_path / "repo"
    (root / "data").mkdir(parents=True)
    (root / "data" / "pick.txt").write_text("a.txt")
    (root / "data" / "a.txt").write_text("a")
    (root / "data" / "b.txt").write_text("b")
    (root / "data" / "other.txt").write_text("o")
    (root / "t.py").write_text(
        "import os\n"
        "name = open('data/pick.txt').read().strip()\n"
        "open('data/' + name).read()\n"
        f"if os.path.exists({rs.MAP_REL!r}): open({rs.MAP_REL!r}).read()\n")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "test")
    manifest = {"expected_tests": [{"path": "t.py", "runner": "python3"}]}
    recorded = {}
    gate.run_tests(root, manifest, "skeleton", [], [], {"t.py"}, record_into=recorded)
    assert not recorded["t.py"]["opaque"], recorded["t.py"]["why"]
    (root / rs.MAP_REL).parent.mkdir(parents=True)
    (root / rs.MAP_REL).write_text(json.dumps({"tests": recorded}))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "map")
    return root, manifest


@pytest.fixture()
def gate():
    return _load("capability_gate_under_test_rs", "capability-gate.py")


def test_the_gate_goes_red_with_the_refresh_command_when_a_read_set_grows(rs, gate, tmp_path):
    root, manifest = _gate_repo(rs, gate, tmp_path)
    errors, notes = [], []
    gate.run_tests(root, manifest, "skeleton", errors, notes, {"t.py"})
    assert errors == [], errors        # reading the map is not a stale read

    (root / "data" / "pick.txt").write_text("b.txt")
    errors = []
    gate.run_tests(root, manifest, "skeleton", errors, [], {"t.py"})
    assert len(errors) == 1 and errors[0].startswith("readset-stale")
    assert rs.REFRESH_CMD + " --test t.py" in errors[0]
    assert "data/b.txt" in errors[0]


def test_a_stale_entry_main_already_has_is_demoted_and_a_new_one_stays_red(rs, gate, tmp_path):
    root, manifest = _gate_repo(rs, gate, tmp_path)
    # Stale only on head: this change edits a file the entry holds.
    git(root, "branch", "base")
    (root / "data" / "pick.txt").write_text("b.txt")
    git(root, "commit", "-q", "-am", "head makes it stale")
    errors, notes = [], []
    gate.run_tests(root, manifest, "skeleton", errors, notes, {"t.py"})
    gate.demote_inherited_stale(root, "base", errors, notes)
    assert len(errors) == 1 and errors[0].startswith("readset-stale")

    # The same stale entry on base and head, and a change that does not touch it.
    git(root, "branch", "-f", "base", "HEAD")
    (root / "data" / "other.txt").write_text("o2")
    git(root, "commit", "-q", "-am", "unrelated")
    errors, notes = [], []
    gate.run_tests(root, manifest, "skeleton", errors, notes, {"t.py"})
    assert len(errors) == 1
    gate.demote_inherited_stale(root, "base", errors, notes)
    assert errors == []
    assert any(n.startswith("ON THE BASE ALREADY (base)") and "readset-stale" in n for n in notes)

    # The same, plus an UNCOMMITTED edit to a file the entry holds (a local
    # pre-push run): this change may be the cause, so it stays red.
    (root / "data" / "a.txt").write_text("a2")
    errors, notes = [], []
    gate.run_tests(root, manifest, "skeleton", errors, notes, {"t.py"})
    gate.demote_inherited_stale(root, "base", errors, notes)
    assert len(errors) == 1 and errors[0].startswith("readset-stale")
    git(root, "checkout", "--", "data/a.txt")

    # Same stale run, but this change also edited the entry: not main's finding.
    m = json.loads((root / rs.MAP_REL).read_text())
    m["tests"]["t.py"]["files"].append("data/zzz.txt")
    (root / rs.MAP_REL).write_text(json.dumps(m))
    git(root, "commit", "-q", "-am", "edit the entry")
    errors, notes = [], []
    gate.run_tests(root, manifest, "skeleton", errors, notes, {"t.py"})
    gate.demote_inherited_stale(root, "base", errors, notes)
    assert len(errors) == 1 and errors[0].startswith("readset-stale")

    # Inherited and untouched, but this change edits the recorder. The entries
    # exclude it, so touches() cannot clear it: nothing may be demoted.
    git(root, "branch", "-f", "base", "HEAD")
    rec_path = root / "q-system/.q-system/scripts/readset/sitecustomize.py"
    rec_path.write_text("# edited\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "edit the recorder")
    errors, notes = [], []
    gate.run_tests(root, manifest, "skeleton", errors, notes, {"t.py"})
    gate.demote_inherited_stale(root, "base", errors, notes)
    assert len(errors) == 1 and errors[0].startswith("readset-stale")


def test_an_opaque_entry_runs_without_the_recorder(rs, gate, tmp_path):
    root, manifest = _gate_repo(rs, gate, tmp_path)
    m = json.loads((root / rs.MAP_REL).read_text())
    m["tests"]["t.py"]["opaque"] = True
    (root / rs.MAP_REL).write_text(json.dumps(m))
    notes = []
    gate.run_tests(root, manifest, "skeleton", [], notes, {"t.py"})
    assert any(n.startswith("read sets: 0 test(s) ran with the recorder") for n in notes), notes


def test_an_opaque_entry_whose_test_moved_still_runs_without_the_recorder(rs, gate, tmp_path):
    # PR #1062 round 3 and its ladder delta: the first cut also required the
    # blob to match, so a moved test paid the recorder for a run whose result
    # stale() discards. Only refresh rewrites an entry.
    root, manifest = _gate_repo(rs, gate, tmp_path)
    m = json.loads((root / rs.MAP_REL).read_text())
    m["tests"]["t.py"]["opaque"] = True
    m["tests"]["t.py"]["blob"] = "0" * 40
    (root / rs.MAP_REL).write_text(json.dumps(m))
    notes = []
    gate.run_tests(root, manifest, "skeleton", [], notes, {"t.py"})
    assert any(n.startswith("read sets: 0 test(s) ran with the recorder") for n in notes), notes


# ---------------------------------------- PR #1070 review round 1 findings
def _pytest_repo(rs, gate, tmp_path):
    """A git repo whose test runs under the PYTEST runner and has sibling
    directories and files in its ancestor directories: the shape of 11 of the
    26 real usable entries. Every earlier fixture was one file run by python3,
    which could not show pytest's sibling probes (round 1, minor 2)."""
    root = tmp_path / "prepo"
    (root / "pkg" / "tests").mkdir(parents=True)
    (root / "pkg" / "other").mkdir()
    (root / "pkg" / "other" / "o.py").write_text("x = 1\n")
    (root / "pkg" / "sib.txt").write_text("s")
    (root / "pkg" / "tests" / "test_a.py").write_text(
        "def test_a():\n    assert open('pkg/sib.txt').read() == 's'\n")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "t")
    manifest = {"expected_tests": [{"path": "pkg/tests/test_a.py", "runner": "pytest"}]}
    recorded = {}
    gate.run_tests(root, manifest, "skeleton", [], [], {"pkg/tests/test_a.py"}, record_into=recorded)
    entry = recorded["pkg/tests/test_a.py"]
    assert not entry["opaque"], entry["why"]
    (root / rs.MAP_REL).parent.mkdir(parents=True)
    (root / rs.MAP_REL).write_text(json.dumps({"tests": recorded}))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "map")
    return root, manifest, entry


def test_a_pytest_entry_holds_no_sibling_probe_and_survives_an_added_file(rs, gate, tmp_path):
    root, manifest, entry = _pytest_repo(rs, gate, tmp_path)
    held = set(entry["files"]) | set(entry["missing"]) | set(entry["dirs"])
    assert not [p for p in held if p.endswith(("pyvenv.cfg", "conda-meta/history"))], held
    assert "pkg/other" not in held, held
    # A file added next to the test, and a new sibling dir: neither may stale it.
    (root / "pkg" / "NEW.md").write_text("n")
    (root / "pkg" / "newdir").mkdir()
    (root / "pkg" / "newdir" / "f.txt").write_text("n")
    errors, notes = [], []
    gate.run_tests(root, manifest, "skeleton", errors, notes, {"pkg/tests/test_a.py"})
    assert errors == [], errors
    assert any(n.startswith("read sets: 1 test(s) ran with the recorder") for n in notes), notes


def test_a_pytest_entry_still_goes_stale_on_a_real_input(rs, gate, tmp_path):
    # Negative control: the recorder still sees what the test itself reads.
    root, manifest, _entry = _pytest_repo(rs, gate, tmp_path)
    (root / "pkg" / "tests" / "test_a.py").write_text(
        "def test_a():\n    open('pkg/other/o.py').read()\n    assert open('pkg/sib.txt').read() == 's'\n")
    errors = []
    gate.run_tests(root, manifest, "skeleton", errors, [], {"pkg/tests/test_a.py"})
    assert len(errors) == 1 and errors[0].startswith("readset-stale"), errors


def test_a_demoted_finding_with_an_untracked_file_does_not_claim_the_base_has_it(rs, gate, tmp_path):
    root, manifest = _gate_repo(rs, gate, tmp_path)
    git(root, "branch", "base")
    (root / "data" / "pick.txt").write_text("b.txt")
    git(root, "commit", "-q", "-am", "stale on head")
    git(root, "branch", "-f", "base", "HEAD")
    (root / "scratch.md").write_text("untracked")
    errors, notes = [], []
    gate.run_tests(root, manifest, "skeleton", errors, notes, {"t.py"})
    gate.demote_inherited_stale(root, "base", errors, notes)
    assert errors == []
    stale_notes = [n for n in notes if "readset-stale" in n]
    assert stale_notes and not any("ON THE BASE ALREADY" in n for n in stale_notes), stale_notes
    assert "untracked" in stale_notes[0]


def test_a_map_entry_that_is_not_a_dict_does_not_crash_the_gate(rs, gate, tmp_path):
    root, manifest = _gate_repo(rs, gate, tmp_path)
    (root / rs.MAP_REL).write_text(json.dumps({"tests": {"t.py": "garbage"}}))
    gate.run_tests(root, manifest, "skeleton", [], [], {"t.py"})   # must not raise


def test_a_pytest_test_that_stats_a_sibling_itself_is_still_recorded(rs, gate, tmp_path):
    # Negative control for the probe filter: it drops what pytest's own
    # collection stats, never what the test body stats.
    root, manifest, entry = _pytest_repo(rs, gate, tmp_path)
    assert "pkg/tests" in entry["files"], entry["files"]   # the test's own ancestor stays
    t = root / "pkg" / "tests" / "test_a.py"
    t.write_text("import os\n\ndef test_a():\n    assert os.path.isdir('pkg/other')\n")
    recorded = {}
    gate.run_tests(root, manifest, "skeleton", [], [], {"pkg/tests/test_a.py"}, record_into=recorded)
    e = recorded["pkg/tests/test_a.py"]
    assert "pkg/other" in e["files"] + e["dirs"], recorded


# ---------------------------------------- PR #1070 review round 2 findings
def test_an_entry_from_another_python_is_not_usable_and_is_not_compared(rs, gate, tmp_path):
    other = dict(ENTRY, py="2.7")
    assert rs.usable(ENTRY, "b1") and not rs.usable(other, "b1")
    assert rs.off_the_floor({T}, ["plugins/x/y.py"], {T: other}, blobs) == set()
    assert "py" in rs.entry_from({"files": {T}}, T, "b1", Path("."))
    # At the gate: an entry stamped with another Python is not recorded, so it
    # cannot go stale (CI pins 3.12; the map was recorded on 3.14).
    root, manifest = _gate_repo(rs, gate, tmp_path)
    m = json.loads((root / rs.MAP_REL).read_text())
    m["tests"]["t.py"]["py"] = "2.7"
    (root / rs.MAP_REL).write_text(json.dumps(m))
    (root / "data" / "pick.txt").write_text("b.txt")        # would be stale if compared
    errors, notes = [], []
    gate.run_tests(root, manifest, "skeleton", errors, notes, {"t.py"})
    assert errors == [], errors
    assert any(n.startswith("read sets: 0 test(s) ran with the recorder") for n in notes), notes


def test_deleting_the_last_file_in_a_statted_directory_touches_the_entry(rs, gate, tmp_path):
    root = tmp_path / "drepo"
    (root / "data" / "sub").mkdir(parents=True)
    (root / "data" / "sub" / "x.txt").write_text("x")
    (root / "t.py").write_text("import os\nassert os.path.isdir('data/sub')\n")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "t")
    manifest = {"expected_tests": [{"path": "t.py", "runner": "python3"}]}
    recorded = {}
    gate.run_tests(root, manifest, "skeleton", [], [], {"t.py"}, record_into=recorded)
    e = recorded["t.py"]
    assert not e["opaque"] and "data/sub" in e["dirs"], e
    assert rs.touches(e, ["data/sub/x.txt"])        # the delete reaches it


def test_a_bash_runner_test_with_a_non_dict_entry_does_not_crash_the_gate(rs, gate, tmp_path):
    root, _manifest = _gate_repo(rs, gate, tmp_path)
    (root / "b.sh").write_text("exit 0\n")
    (root / rs.MAP_REL).write_text(json.dumps({"tests": {"b.sh": "garbage"}}))
    man = {"expected_tests": [{"path": "b.sh", "runner": "bash"}]}
    gate.run_tests(root, man, "skeleton", [], [], {"b.sh"})   # must not raise


def test_path_resolution_stats_are_not_directory_reads_but_isdir_is(rs, gate, tmp_path):
    # Negative control for the directory-stat rule: resolve() lstat()s every
    # component of a path, which is not a question asked of that directory.
    root = tmp_path / "irepo"
    (root / "lib").mkdir(parents=True)
    (root / "lib" / "mod_x.py").write_text("V = 1\n")
    (root / "chk").mkdir()
    (root / "chk" / "c.txt").write_text("c")
    (root / "t.py").write_text(
        "import os\nfrom pathlib import Path\n"
        "Path('lib/mod_x.py').resolve()\nassert os.path.isdir('chk')\n")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "t")
    recorded = {}
    gate.run_tests(root, {"expected_tests": [{"path": "t.py", "runner": "python3"}]},
                   "skeleton", [], [], {"t.py"}, record_into=recorded)
    e = recorded["t.py"]
    assert not e["opaque"] and "lib" not in e["dirs"] and "chk" in e["dirs"], e


def test_a_repo_helper_named_resolve_that_runs_isdir_is_a_directory_read(rs, gate, tmp_path):
    # PR #1070 round 3, minor: _resolving() matched a frame by NAME, so this
    # helper's real isdir() was dropped from `dirs` and adding a file under
    # chk/ could not reach the entry. The frame's file must be the stdlib's.
    root = tmp_path / "hrepo"
    (root / "chk").mkdir(parents=True)
    (root / "chk" / "c.txt").write_text("c")
    (root / "t.py").write_text(
        "import os\n"
        "def resolve(p):\n    return os.path.isdir(p)\n"
        "assert resolve('chk')\n")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "t")
    recorded = {}
    gate.run_tests(root, {"expected_tests": [{"path": "t.py", "runner": "python3"}]},
                   "skeleton", [], [], {"t.py"}, record_into=recorded)
    e = recorded["t.py"]
    assert not e["opaque"] and "chk" in e["dirs"], e
    assert rs.touches(e, ["chk/new.txt"])


# ---------------------------- RCA rca-ask6651-pr1070-three-rounds, items 1-2
def _pinned_repo(tmp_path, pin):
    root = tmp_path / "pinrepo"
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "validate.yml").write_text(
        f"jobs:\n  validate:\n    steps:\n      - with:\n          python-version: '{pin}'\n")
    return root


def test_ci_python_reads_the_single_pin_and_refuses_two(rs, tmp_path):
    root = _pinned_repo(tmp_path, "3.12")
    assert rs.ci_python(root) == "3.12"
    wf = root / ".github" / "workflows" / "validate.yml"
    wf.write_text(wf.read_text() + "          python-version: '3.13'\n")
    assert rs.ci_python(root) is None


def test_refresh_refuses_an_interpreter_the_validate_job_does_not_pin(rs, tmp_path):
    other = "2.7" if rs.PY_TAG != "2.7" else "2.6"
    with pytest.raises(SystemExit, match="pins " + other):
        rs.refresh(_pinned_repo(tmp_path, other), None)


def test_refresh_refuses_to_write_a_map_with_zero_usable_entries(rs, gate, tmp_path, monkeypatch):
    root = _pinned_repo(tmp_path, rs.PY_TAG)
    monkeypatch.setattr(rs, "_load_script", lambda name, fn: gate)
    monkeypatch.setattr(gate, "detect_mode", lambda r, e: "skeleton")
    monkeypatch.setattr(gate, "load_manifest", lambda r, e: {"expected_tests": []})
    monkeypatch.setattr(gate, "load_overlay", lambda r, m, e: None)
    monkeypatch.setattr(gate, "run_tests", lambda *a, record_into, **k: record_into.update(
        {"t.py": {"py": rs.PY_TAG, "opaque": True, "blob": "x"}}))
    with pytest.raises(SystemExit, match="0 of 1 entries are usable"):
        rs.refresh(root, ["t.py"])
    assert not (root / rs.MAP_REL).exists()


def test_the_shipped_map_has_usable_entries_under_the_ci_pin(rs):
    # The #1070 round-3 major as a check: a map refreshed on another
    # interpreter takes nothing off the floor in CI, and nothing said so.
    root = HERE.parents[2]
    pin = rs.ci_python(root)
    assert pin, "validate.yml must pin exactly one python-version"
    readmap = rs.load(root)
    assert readmap, "the shipped read-set map is empty or missing"
    assert rs.usable_count(readmap, pin) > 0, f"0 entries usable under python {pin}"
