"""change-size.py picks the tests a diff earns, and the gate obeys it (ASK-1749).

Two halves. The classifier is a pure function, so most cases hand it a diff as
data. The gate half runs the SHIPPED capability-gate.py functions against a
throwaway git repo under tmp_path: no network, no live data path, and the only
"tests" it executes are two one-line scripts that drop a marker file.

Every decision point has a mutant at the bottom. Each mutant is the shipped
source with one guard rewritten, and each must make a named case fail. A guard
whose removal nothing notices is decoration.
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
CS_SRC = (HERE / "change-size.py").read_text()
GATE_SRC = (HERE / "capability-gate.py").read_text()


def load(src: str, name: str, tmp: Path):
    tmp.mkdir(parents=True, exist_ok=True)
    f = tmp / f"{name}.py"
    f.write_text(src)
    spec = importlib.util.spec_from_file_location(name, f)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def cs(tmp_path):
    return load(CS_SRC, "cs_under_test", tmp_path)


SCRIPT = "q-system/.q-system/scripts/widget.sh"
LIB = "q-system/.q-system/scripts/widget-lib.sh"
T_WIDGET = "q-system/.q-system/scripts/test/test-widget.sh"
T_OTHER = "q-system/.q-system/scripts/test/test-other.sh"
DECLARED = {T_WIDGET: 'bash "$HERE/../widget.sh" --selftest', T_OTHER: "echo unrelated"}
CODE = {SCRIPT: '. "$DIR/widget-lib.sh"\nrun', LIB: "helper() { :; }"}


# ------------------------------------------------------------ the classifier
def case_one_line(cs):
    v = cs.plan([(SCRIPT, 1)], DECLARED, CODE)
    assert (v["tier"], v["full_suite"], v["selected_tests"]) == ("S", False, [T_WIDGET])


def test_a_one_line_change_runs_the_one_test_that_names_it(cs):
    case_one_line(cs)


def case_escalator_beats_line_count(cs):
    # THE NEGATIVE SELF-TEST the issue asks for: one changed line, and still the
    # full suite, because the line is in the machinery that decides what runs.
    for path in ("q-system/.q-system/scripts/capability-gate.py",
                 "q-system/.q-system/scripts/change-size.py",
                 "q-system/.q-system/verify_select.py",
                 "plugins/kipi-core/voiceloop/requirements-authorship.txt",
                 "plugins/prd-os/tests/conftest.py", "pyproject.toml",
                 "pytest.ini", "tox.ini", "setup.cfg",
                 "q-system/.q-system/capability/declared_inert/x.json"):
        v = cs.plan([(path, 1)], DECLARED, CODE)
        assert v["full_suite"] and v["tier"] == "L", path


def test_an_escalator_is_never_reported_small(cs):
    case_escalator_beats_line_count(cs)


T_CI = "q-system/.q-system/tests/test_ci_owner.py"


def case_ci_files_run_their_own_tests(cs):
    # RULE-2026-10-01-A: a workflow, lefthook.yml or verify.sh is NOT machinery
    # that buys a full run. It runs the tests that name it, and only those.
    declared = dict(DECLARED, **{T_CI: "validate.yml verify.yml lefthook.yml verify.sh"})
    for path in (".github/workflows/validate.yml", ".github/workflows/verify.yml",
                 "lefthook.yml", "q-system/.q-system/verify.sh"):
        v = cs.plan([(path, 1)], declared, CODE)
        assert not v["full_suite"], (path, v["reasons"])
        assert v["selected_tests"] == [T_CI], (path, v["selected_tests"])


def test_a_ci_file_runs_only_the_tests_that_name_it(cs):
    case_ci_files_run_their_own_tests(cs)


def test_a_newly_declared_test_runs_on_the_pr_that_declares_it(cs):
    frag = "q-system/.q-system/capability/expected_tests/q-system__x.json"
    v = cs.plan([(frag, 4)], DECLARED, CODE, fragments={frag: T_OTHER})
    assert not v["full_suite"] and v["selected_tests"] == [T_OTHER]


def diff(path, *added):
    return f"+++ b/{path}\n" + "\n".join("+" + a for a in added) + "\n"


def case_import_scoping(cs):
    local = {"widget", "pipeline"}
    assert cs.third_party_imports(diff("app/x.py", "import torch"), local) == ["torch"]
    assert cs.third_party_imports(diff("app/x.py", "from transformers.models import Foo"), local) == ["transformers"]
    # A test file importing pytest is not a new dependency of the product.
    assert cs.third_party_imports(diff("app/test_x.py", "import pytest"), local) == []
    assert cs.third_party_imports(diff("app/tests/helper.py", "import pytest"), local) == []
    # Prose is not an import statement. Both of these were called dependencies
    # by the first cut, on real commits of main.
    assert cs.third_party_imports(diff("app/x.py", "    from that point on the run is dead"), local) == []
    assert cs.third_party_imports(diff("app/x.py", "    import THIS file into the fixture"), local) == []
    assert cs.third_party_imports(diff("app/x.py", "import json, os", "from pipeline import run"), local) == []
    # Every module on the line is read, not just the first.
    assert cs.third_party_imports(diff("app/x.py", "import json, torch as t"), local) == ["torch"]


def test_only_a_real_import_in_app_code_is_a_new_dependency(cs):
    case_import_scoping(cs)


def test_a_new_third_party_import_forces_the_full_suite(cs):
    v = cs.plan([(SCRIPT, 1)], DECLARED, CODE, diff("app/x.py", "import torch"), set())
    assert v["full_suite"] and "torch" in v["reasons"][0]


def case_hop(cs):
    # The lib is named by no test. The script that sources it is. One hop.
    v = cs.plan([(LIB, 3)], DECLARED, CODE)
    assert v["selected_tests"] == [T_WIDGET]


def test_a_sourced_lib_reaches_the_tests_of_the_script_that_sources_it(cs):
    case_hop(cs)


def case_callers_tests_run_even_when_the_file_has_its_own(cs):
    # codex, PR #377 round 2: a lib with its OWN unit test, and a caller whose test
    # breaks when the lib changes. Both run.
    declared = dict(DECLARED, **{"t/test-lib.sh": "source widget-lib.sh"})
    v = cs.plan([(LIB, 3)], declared, CODE)
    assert v["selected_tests"] == sorted(["t/test-lib.sh", T_WIDGET])


def test_a_lib_with_its_own_test_still_runs_its_callers_tests(cs):
    case_callers_tests_run_even_when_the_file_has_its_own(cs)


def case_comment_is_not_a_caller(cs):
    code = {SCRIPT: "# scar: widget-lib.sh once ate the ledger\nrun", LIB: "helper() { :; }"}
    v = cs.plan([(LIB, 3)], DECLARED, code)
    assert v["selected_tests"] == [] and not v["full_suite"]


def test_a_comment_that_talks_about_a_script_is_not_a_caller(cs):
    case_comment_is_not_a_caller(cs)


def test_the_walk_stops_one_step_out(cs):
    code = dict(CODE, **{"x/outer.sh": "bash widget.sh"})
    declared = dict(DECLARED, **{"t/test-outer.sh": "bash outer.sh"})
    assert cs.plan([(LIB, 3)], declared, code)["selected_tests"] == [T_WIDGET]


def test_an_executable_nothing_names_runs_nothing_rather_than_everything(cs):
    # "The full suite" means the DECLARED tests. None of them can see this file,
    # so running all 236 exercises it exactly as much as running none.
    v = cs.plan([("tools/orphan.py", 2)], DECLARED, CODE)
    assert not v["full_suite"] and v["tier"] == "S" and v["selected_tests"] == []


def test_a_two_line_change_in_a_repo_that_declares_no_tests_is_small(cs):
    # ASK-1749 acceptance row 1, from the corpus the issue names: a 2-line
    # read-site registration is S.
    assert cs.plan([("app/read_sites.py", 2)], {}, {})["tier"] == "S"


FIXTURE = "q-system/.q-system/scripts/test/fixtures/widget-cases/absent.json"
PLIST = "q-system/.q-system/launchd/com.kipi.widget.plist"


def case_fixture_reaches_its_owner(cs):
    # codex, PR #377 round 1, major 1: a PR that breaks only a tracked fixture ran
    # ZERO tests, because everything under fixtures/ was skipped before matching.
    declared = dict(DECLARED, **{T_WIDGET: 'FX="$HERE/fixtures/widget-cases"; bash widget.sh < "$FX/x"'})
    v = cs.plan([(FIXTURE, 3)], declared, CODE)
    assert v["selected_tests"] == [T_WIDGET] and not v["full_suite"]
    assert cs.owning_dirs(FIXTURE) == ["widget-cases"]          # not `fixtures`, not `test`


def test_a_changed_fixture_runs_the_test_that_owns_its_directory(cs):
    case_fixture_reaches_its_owner(cs)


def test_an_enumerated_input_reaches_its_test_through_the_scanner_floor(cs):
    # Same review, major 2: a test that globs its inputs never names them. The
    # answer is not a glob parser -- a test that enumerates also WALKS, so the
    # always-run floor has it. Round 1's 40-line parser chose nothing this does not.
    declared = dict(DECLARED, **{"t/test-install-jobs-coverage.py": 'for p in root.rglob("com.kipi.*.plist"): check(p)'})
    v = cs.plan([(PLIST, 2)], declared, CODE)
    assert v["selected_tests"] == ["t/test-install-jobs-coverage.py"] and not v["full_suite"]


SCANNER = "t/test-scans.py"
SCAN_FORMS = ("for p in d.iterdir(): check(p)", "for root,_,fs in os.walk(d): pass",
              "for n in os.listdir(d): pass", 'for f in "$DIR"/*.sh; do bash "$f"; done',
              "git ls-files | while read f; do :; done", 'find "$ROOT" -type f',
              # claude review of PR #377, minor 1: recursive grep is a tree-walker the
              # detector did not know, so the two declared tests below sat OFF the
              # always-run floor -- a scanner being skipped silently, which is the one
              # thing the floor exists to prevent. Both forms come from this repo.
              # Both forms are COPIED from declared tests in this repo, not invented:
              # test-zero-safe-count-idiom.sh:69 and test_token_guard_commit_forms.py:207.
              # Every recursive grep in the declared corpus is the shell spelling, in a
              # shell file or inside a python string; a subprocess LIST form
              # (["grep", "-rIl", ...]) occurs nowhere, so it is not a form this
              # pattern claims to see.
              'residual="$(grep -rn \'pattern\' "$TESTDIR"/*.sh 2>/dev/null)"',
              'check_blocks(11, "grep for the words", \'grep -r "git commit" .\')')


# The two REAL declared tests this gap hid, named so the case is about the repo and
# not about a fixture: an invented fixture tests my assumption, the corpus does not.
REAL_GREP_R_SCANNERS = ("q-system/.q-system/scripts/test/test-zero-safe-count-idiom.sh",
                        "q-system/.q-system/scripts/test/test-token-guard-hook-behavior.sh")


def case_recursive_grep_is_a_tree_walk(cs):
    repo_root = Path(__file__).resolve().parents[3]
    for rel in REAL_GREP_R_SCANNERS:
        text = (repo_root / rel).read_text(errors="ignore")
        # The grep pattern itself: both files know the root too, and that alone picks them.
        assert cs._SCAN_RE.search(text), rel
    # THE BOUNDARY, STATED AS A TEST. `rg` is NOT recognised, on purpose: zero
    # declared tests invoke it (measured 2026-09-20 over 278 fragments), and the
    # Not-doing line on ASK-1921 forbids widening a pattern for a shape the corpus
    # does not carry. When one does, this assertion is the thing to flip.
    assert not cs.scans_the_tree('out = run(["rg", "-l", "pattern", root])')


def test_a_test_that_walks_the_tree_with_recursive_grep_is_on_the_floor(cs):
    case_recursive_grep_is_a_tree_walk(cs)


def case_every_scanner_always_runs(cs):
    # THE CLASS, KILLED BY CONSTRUCTION (codex, PR #377 rounds 1-4). Four rounds
    # each named another spelling the pattern parser did not know. A test that
    # walks the tree reads files nobody named, so it runs on every diff, whatever
    # the spelling and whatever changed.
    for form in SCAN_FORMS:
        declared = dict(DECLARED, **{SCANNER: form})
        v = cs.plan([(SCRIPT, 1)], declared, CODE)
        assert SCANNER in v["selected_tests"], form
    # A test that walks nothing is not dragged in.
    declared = dict(DECLARED, **{SCANNER: "assert compute(2) == 4"})
    assert SCANNER not in cs.plan([(SCRIPT, 1)], declared, CODE)["selected_tests"]


def test_a_test_that_walks_the_tree_runs_on_every_diff(cs):
    case_every_scanner_always_runs(cs)


# What PR 1870 changed. It merged green and test_lean_tree.py was red on main with it, because the
# picker did not run it: that test calls git with a list, and the pattern knew one string only.
PR_1870 = ("q-system/.q-system/scripts/cut-change.py", "q-system/.q-system/scripts/cut_groups.py")
LEAN_TREE = "q-system/.q-system/tests/test_lean_tree.py"


def case_pr_1870_picks_the_test_that_was_red_on_main(cs):
    root = Path(__file__).resolve().parents[3]
    declared, fragments, covers = cs.read_declared(root)
    code, stems = cs.read_code(root)
    v = cs.plan([(p, 10) for p in PR_1870], declared, code, local_stems=stems, fragments=fragments, covers=covers)
    assert not v["full_suite"] and LEAN_TREE in v["selected_tests"]


def test_pr_1870_picks_the_test_that_was_red_on_main(cs):
    case_pr_1870_picks_the_test_that_was_red_on_main(cs)


# Each form is from a declared test of this repo.
GIT_LIST_FORMS = ('run(["git", "ls-files", "*.py"], cwd=top)', '_git(top, "ls-files", "lesson-candidates")',
                  'run(["git", "ls-tree", "-r", "--name-only", ref])', "git -C x ls-files -- y", "git grep -n word",
                  'run(["git", "grep", "-l", word])')
ROOT_FORMS = ("ROOT = Path(__file__).resolve().parents[3]\nrun([PY, 'lint.py', str(ROOT)])",
              "ROOT = Path(__file__).resolve().parent.parent.parent", "from paths import REPO_ROOT",
              'ROOT="$(cd "$HERE/../../.." && pwd)"; bash lint.sh "$ROOT"', 'ROOT="$(git rev-parse --show-toplevel)"')


# Review of PR 1880: declared tests that build the root in other ways, each from a real file.
STEP_FORMS = ('ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))',
              "REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))",
              "HERE = Path(__file__).resolve().parent\nDOTQ = HERE.parent\nQ = DOTQ.parent\nROOT = Q.parent")
DEEP = "a/b/c/test_scans.py"        # three folders under the root
REAL_ROOT_TESTS = ("q-system/.q-system/tests/test_ticket_admission.py", "q-system/.q-system/tests/test_ticket_consumer_gate.py",
                   "q-system/.q-system/scripts/test_voiceloop_migrate.py", "automation/test_voice_refresh_schedule.py",
                   "test_fleet_unblock.py", "test-kipi-update-target-gate-preflight.sh")


def picks(cs, text, path=DEEP):
    v = cs.plan([(SCRIPT, 1)], dict(DECLARED, **{path: text}), CODE)
    return path in v["selected_tests"]


def case_steps_up_reach_the_root(cs):
    for form in STEP_FORMS:
        assert picks(cs, form), form
    root = Path(__file__).resolve().parents[3]
    for rel in REAL_ROOT_TESTS:
        assert picks(cs, (root / rel).read_text(), rel), rel


def case_a_test_at_the_root_is_picked(cs):
    assert picks(cs, "assert compute(2) == 4", "test_top.py") and not picks(cs, "assert compute(2) == 4")


def case_git_lists_files_in_any_form(cs):
    for form in GIT_LIST_FORMS:
        assert picks(cs, form), form


def case_a_test_that_knows_the_root_is_picked(cs):
    for form in ROOT_FORMS:
        assert picks(cs, form), form
    # Its own folder is no root: a test that loads the script beside it stays off.
    assert not picks(cs, "HERE = Path(__file__).resolve().parent\nload(HERE / 'x.py')")
    assert not picks(cs, 'bash "$HERE/../x.sh"')


def case_a_root_test_with_covers_stays_off(cs):
    declared = dict(DECLARED, **{SCANNER: ROOT_FORMS[0]})
    pick = lambda path: cs.plan([(path, 1)], declared, CODE, covers={SCANNER: ["**/*.plist"]})["selected_tests"]
    assert SCANNER not in pick(SCRIPT) and SCANNER in pick(PLIST)


@pytest.mark.parametrize("case", (case_git_lists_files_in_any_form, case_a_test_that_knows_the_root_is_picked,
                                  case_steps_up_reach_the_root, case_a_test_at_the_root_is_picked,
                                  case_a_root_test_with_covers_stays_off))
def test_a_test_that_can_read_the_whole_repository(cs, case):
    case(cs)


# THE SLOW TESTS THAT SAY WHAT THEY COVER (ASK-3829). Each list is what the test really opened on a
# GitHub machine (strace and fatrace, 2026-12-30), plus what those scripts name in their code. Beside
# each test one file it reaches only through another script, which its own text would not give away.
# NOT here, on purpose: a test that copies or lists the whole repository (test-kipi-update-reach-preflight.sh
# and its kind), and the cap-ladder tests, whose scripts name half the fleet. They run on every change.
SCRIPTS = "q-system/.q-system/scripts/"
DSSE = "plugins/kipi-dsse/scripts/"
SLOW_TESTS = {
    DSSE + "test_issue_runner_verifiable_green.py": "plugins/prd-os/templates/issue.md",
    DSSE + "test_prd_road.py": "plugins/prd-os/scripts/one_job.py",
    DSSE + "test_ticket_passes.py": "plugins/prd-os/scripts/findings_xref.py",
    SCRIPTS + "test/test-kipi-update-post-sync-step.sh": "kipi-settings-merge.py",
    SCRIPTS + "test/test-review-cap-confirm-delta.sh": SCRIPTS + "ci_red.py",
    SCRIPTS + "test/test-review-delta-round.sh": DSSE + "issue_runner.py",
    SCRIPTS + "test/test-review-large-pr-local-diff.sh": "plugins/prd-os/scripts/review_discipline.py",
    SCRIPTS + "test/test-review-reopen-refused.sh": SCRIPTS + "linear_registry.py",
    SCRIPTS + "test/test-review-round-cap.sh": SCRIPTS + "reviewer-token-lib.sh",
}
# A library a script sources, imports, or opens beside itself.
_USES_RE = re.compile(r"""^\s*(?:\.|source)\s+[^\n#]*?/([\w.-]+\.sh)|^\s*(?:import|from)\s+(\w+)"""
                      r"""|\w\s*(?:/|,)\s*["']([\w.-]+\.(?:py|sh|json))["']""", re.M)


def test_a_slow_test_stays_off_a_change_that_cannot_reach_it(cs):
    root = Path(__file__).resolve().parents[3]
    declared, fragments, covers = cs.read_declared(root)
    code, stems = cs.read_code(root)
    v = cs.plan([("docs/SECURITY.md", 1)], declared, code, local_stems=stems, fragments=fragments, covers=covers)
    assert not v["full_suite"] and not set(SLOW_TESTS) & set(v["selected_tests"])


@pytest.mark.parametrize("test", SLOW_TESTS)
def test_a_slow_test_runs_when_what_it_reaches_changes(cs, test):
    # The hour the lists were measured, PR 1950 gave cap-ladder.py one more script to load. So a covered
    # script that starts to use a neighbour brings it into the list, or this is red on that same change.
    # Not asked when the picker's one step out finds the neighbour: the test names the script, and both are
    # code. For a test helper or a data file it takes no such step (review of PR 1961).
    root = Path(__file__).resolve().parents[3]
    declared, _, covers = cs.read_declared(root)
    covered = lambda path: path == test or any(cs.covers_matches(p, path) for p in covers.get(test, []))
    assert covered(SLOW_TESTS[test])
    missing = set()
    for script in (p for p in covers[test] if p.endswith((".sh", ".py")) and "*" not in p):
        one_step = cs.is_code(script) and cs.mentions(declared[test], script)
        for sourced, module, opened in _USES_RE.findall(cs.executable_text((root / script).read_text())):
            used = str(Path(script).with_name(sourced or opened or module + ".py"))
            if (root / used).is_file() and not covered(used) and not (one_step and cs.is_code(used)):
                missing.add(f"{script} uses {used}")
    assert not missing


PLIST_SCANNER = "t/test-install-plist.sh"
SCANNER_TEXT = 'for p in "$ROOT"/launchd/*.plist; do check "$p"; done'


def case_a_declared_scanner_leaves_the_floor(cs):
    # ASK-1918. A scanner runs on EVERY diff because nobody wrote down what it
    # covers. Measured 2026-09-19: the 73-artifact selected path cost 699s of the
    # full suite's 822s (runs 35488448685 / 35486006414), so 31% of the artifacts
    # carry 85% of the cost and no SELECTOR can get under that floor.
    #
    # Rounds 1-4 of PR #377 tried to INFER coverage by parsing globs out of the
    # test's own source. Each round named another spelling the parser did not
    # know; round 4 gave up and made every scanner always-run. The declaration
    # below is the same question asked of a human instead of a regex, so there is
    # no fifth spelling.
    declared = dict(DECLARED, **{PLIST_SCANNER: SCANNER_TEXT})
    covers = {PLIST_SCANNER: ["**/*.plist"]}
    # A python-only diff: the scanner cannot be affected, so it does not run.
    v = cs.plan([(SCRIPT, 1)], declared, CODE, covers=covers)
    assert PLIST_SCANNER not in v["selected_tests"], v["selected_tests"]
    # A plist diff: it runs.
    v = cs.plan([(PLIST, 1)], declared, CODE, covers=covers)
    assert PLIST_SCANNER in v["selected_tests"], v["selected_tests"]


def test_a_scanner_that_declares_its_coverage_runs_only_when_it_matches(cs):
    case_a_declared_scanner_leaves_the_floor(cs)


def case_an_undeclared_scanner_keeps_the_floor(cs):
    # THE NEGATIVE SELF-TEST. Zero declarations must reproduce today's behaviour
    # exactly, so this lands one fragment at a time with no flag day.
    declared = dict(DECLARED, **{PLIST_SCANNER: SCANNER_TEXT})
    for covers in ({}, {PLIST_SCANNER: []}, None):
        v = cs.plan([(SCRIPT, 1)], declared, CODE, covers=covers)
        assert PLIST_SCANNER in v["selected_tests"], covers


def test_a_scanner_with_no_declaration_still_runs_on_every_diff(cs):
    case_an_undeclared_scanner_keeps_the_floor(cs)


def case_covers_on_a_non_scanner_grants_nothing(cs):
    # `covers` may only take a test OFF the floor. It can never put one ON, or a
    # declaration would become a second way to select, which is new power a typo
    # could aim anywhere.
    declared = dict(DECLARED, **{"t/test-quiet.sh": "assert compute(2) == 4"})
    v = cs.plan([(PLIST, 1)], declared, CODE, covers={"t/test-quiet.sh": ["**/*.plist"]})
    assert "t/test-quiet.sh" not in v["selected_tests"]


def test_covers_on_a_non_scanner_grants_nothing(cs):
    case_covers_on_a_non_scanner_grants_nothing(cs)


# EVERY `**` POSITION, BOTH DIRECTIONS (ASK-1922). PR #385 found the same defect
# twice: round 1 that a LEADING `**/` missed all 39 root-level scripts, round 2
# that an INTERIOR `**/` missed depth zero the same way. Two rounds of one class
# means the fix SHAPE was wrong, so the third answer is not a third branch --
# `covers_matches` is one translator now, and this table is what holds it. A row
# per position, and a False row beside every True one, because a matcher that
# says yes to everything passes any table made only of matches.
DOUBLE_STAR_CASES = (
    # leading: at any depth, INCLUDING none (round 1, major)
    ("**/*.sh", "kipi-promote.sh", True),
    ("**/*.sh", "q-system/.q-system/scripts/x.sh", True),
    ("**/*.sh", "kipi-promote.py", False),
    ("**/*.py", "fix-voice-style.py", True),
    ("**/*.py", "a/b/c.py", True),
    # interior: the same defect one position over (round 2, minor)
    ("q-system/**/*.sh", "q-system/x.sh", True),
    ("q-system/**/*.sh", "q-system/a/b/x.sh", True),
    ("q-system/**/*.sh", "plugins/x.sh", False),
    ("q-system/**/*.sh", "q-system/x.py", False),
    # trailing: everything BELOW the directory, and nothing beside it
    ("launchd/**", "launchd/a.plist", True),
    ("launchd/**", "launchd/deep/a.plist", True),
    ("launchd/**", "other/a.plist", False),
    # doubled: still zero-or-more, not two-or-more
    ("**/**/*.py", "a.py", True),
    ("**/**/*.py", "a/b/c.py", True),
    ("**/**/*.py", "a/b/c.sh", False),
    # `*` IS ONE SEGMENT. That is what leaves `**` something to mean. fnmatch's
    # `*` crossed `/`, so the two spellings were synonyms and `**` was decoration.
    ("q-system/*/x.sh", "q-system/a/x.sh", True),
    ("q-system/*/x.sh", "q-system/a/b/x.sh", False),
    ("q-system/*/x.sh", "q-system/x.sh", False),
    # a slash-less pattern matches the BASENAME, the way `find -name` does
    ("kipi", "kipi", True),
    ("kipi", "sub/kipi", True),
    ("kipi", "kipi-promote.sh", False),
    ("*.plist", "launchd/a.plist", True),
    ("*.plist", "launchd/a.plst", False),
)


def case_double_star_matches_at_every_position(cs):
    for pat, path, want in DOUBLE_STAR_CASES:
        assert cs.covers_matches(pat, path) is want, (pat, path, want)


def test_a_double_star_glob_matches_at_every_position(cs):
    case_double_star_matches_at_every_position(cs)


def case_covers_is_read_even_when_the_changed_file_is_itself_a_test(cs):
    # claude review of PR #385, minor 2. The per-path loop `continue`d as soon as
    # the changed path was itself a declared test (it selects itself, correctly),
    # and that skip happened BEFORE `covers` was consulted -- so a scanner whose
    # declaration named another declared test's path never ran for it. Silent:
    # covers-lint could not see it either, because the glob does match a tracked
    # file. Both tests run here, the one that owns the file and the one that
    # declared it covered.
    scanner, other = PLIST_SCANNER, T_OTHER
    declared = dict(DECLARED, **{scanner: SCANNER_TEXT})
    v = cs.plan([(other, 1)], declared, CODE, covers={scanner: [other]})
    assert other in v["selected_tests"], v["selected_tests"]
    assert scanner in v["selected_tests"], v["selected_tests"]


def test_a_covers_glob_naming_another_declared_test_is_honoured(cs):
    case_covers_is_read_even_when_the_changed_file_is_itself_a_test(cs)


def case_a_malformed_covers_voids_the_whole_list(cs):
    import tempfile
    _read_declared_cases(cs, Path(tempfile.mkdtemp()))


def test_read_declared_drops_a_malformed_covers(cs, tmp_path):
    _read_declared_cases(cs, tmp_path)


def _read_declared_cases(cs, tmp_path):
    # THE ASYMMETRY: everything uncertain resolves upward. A declaration that is
    # not a list of non-empty strings is DROPPED, which leaves the test on the
    # always-run floor -- the expensive answer, and the safe one.
    #
    # `mixed` is the row the docstring always claimed and the code did not do
    # (claude review of PR #385, minor 3): the first cut kept the good entries
    # and dropped only the bad ones, so `["**/*.plist", None]` still took the
    # test OFF the floor on a declaration nobody could read. One bad entry now
    # voids the whole list, which is what the safe-by-default posture means.
    root = tmp_path / "r"
    frags = root / cs.EXPECTED_TESTS_DIR
    frags.mkdir(parents=True)
    (root / "t").mkdir()
    for name, covers in (("good", ["**/*.plist"]), ("str", "**/*.plist"),
                         ("empty", []), ("junk", [None, ""]),
                         ("mixed", ["**/*.plist", None]), ("absent", "OMIT")):
        rel = f"t/test-{name}.sh"
        (root / rel).write_text("echo hi\n")
        entry = {"path": rel, "runner": "bash"}
        if covers != "OMIT":
            entry["covers"] = covers
        (frags / f"{name}.json").write_text(json.dumps(entry))
    _declared, _frags, got = cs.read_declared(root)
    assert got == {"t/test-good.sh": ["**/*.plist"]}, got


def case_scanners_do_not_trip_the_width_cap(cs):
    # A fixed floor is not evidence that THIS diff is suite-wide.
    declared = dict(DECLARED, **{f"t/test-scan-{i}.py": "d.iterdir()" for i in range(70)})
    v = cs.plan([(SCRIPT, 1)], declared, CODE)
    assert not v["full_suite"] and len(v["selected_tests"]) > 60


def test_the_always_run_floor_does_not_force_a_full_suite(cs):
    case_scanners_do_not_trip_the_width_cap(cs)


def test_a_file_no_declared_test_names_is_not_swept_into_a_full_run(cs):
    # Rounds 1-3 were one class. The full suite = the DECLARED tests, so a file
    # none of them can see is not covered by running all of them. Escalating here
    # bought 17 minutes and no coverage, so it does not escalate.
    for path in (PLIST, FIXTURE, "config/routes.json", "docs/notes.md"):
        v = cs.plan([(path, 1)], DECLARED, CODE)
        assert not v["full_suite"] and v["selected_tests"] == [], path


def case_too_wide(cs):
    # ASK-2388, reproducer PR #362: 67 tests named the kipi CLI and the old cap at
    # 60 ran the whole suite. A wide change runs exactly its naming tests.
    naming = {f"t/test-{i}.sh": "bash widget.sh" for i in range(67)}
    bystanders = {f"t/test-other-{i}.sh": "bash other.sh" for i in range(250)}
    v = cs.plan([(SCRIPT, 1)], dict(naming, **bystanders), CODE)
    assert not v["full_suite"], v["reasons"]
    assert set(naming) <= set(v["selected_tests"])
    assert not set(bystanders) & set(v["selected_tests"])


def test_a_wide_change_runs_its_naming_tests_not_the_suite(cs):
    case_too_wide(cs)


def case_size_is_not_a_full_run(cs):
    # 304 lines that two tests name ran all 235 under the first cut, again on
    # every review round, because CI diffs the whole PR against main.
    v = cs.plan([(SCRIPT, 304)], DECLARED, CODE)
    assert v["tier"] == "L" and not v["full_suite"] and v["selected_tests"] == [T_WIDGET]


def test_a_large_diff_earns_review_not_the_whole_suite(cs):
    case_size_is_not_a_full_run(cs)


def test_a_name_matches_whole_names_only(cs):
    assert cs.mentions("bash converge.sh", "x/converge.sh")
    assert not cs.mentions("bash test-converge.sh", "x/converge.sh")
    assert not cs.mentions("bash converge.sh.bak", "x/converge.sh")
    assert cs.mentions("then it runs converge.sh. After that", "x/converge.sh")
    assert cs.mentions("from loops_path import resolve", "scripts/loops_path.py")  # ASK-517


def test_docs_and_fixtures_are_not_app_code(cs):
    v = cs.plan([("README.md", 400), (T_WIDGET, 90)], DECLARED, CODE)
    assert v["app_lines"] == 0 and v["tier"] == "S" and v["selected_tests"] == [T_WIDGET]


# ------------------------------------------------------------------ the gate
def git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t.invalid", *args],
                   check=True, capture_output=True)


@pytest.fixture()
def repo(tmp_path):
    root = tmp_path / "repo"
    scripts = root / "q-system/.q-system/scripts"
    (scripts / "test").mkdir(parents=True)
    frags = root / "q-system/.q-system/capability/expected_tests"
    frags.mkdir(parents=True)
    (root / "instance-registry.json").write_text("{}\n")  # skeleton-shaped: the machinery is its own
    (scripts / "widget.sh").write_text("echo 1\n")
    (scripts / "capability-gate.py").write_text("# stand-in\n")
    for name, body in (("test-widget.sh", "# names widget.sh\ntouch ran-widget\n"),
                       ("test-other.sh", "touch ran-other\n")):
        (scripts / "test" / name).write_text(body)
        rel = f"q-system/.q-system/scripts/test/{name}"
        (frags / (rel.replace("/", "__") + ".json")).write_text(json.dumps({"path": rel, "runner": "bash"}))
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    git(root, "branch", "base")
    return root


def manifest_of(root):
    frags = sorted((root / "q-system/.q-system/capability/expected_tests").glob("*.json"))
    return {"expected_tests": [json.loads(f.read_text()) for f in frags]}


@pytest.fixture()
def gate(tmp_path):
    # The gate loads change-size.py from beside ITSELF, so the copy under test
    # gets the shipped classifier beside it.
    (tmp_path / "change-size.py").write_text(CS_SRC)
    return load(GATE_SRC, "capability_gate_under_test", tmp_path)


def case_gate_runs_only_the_selection(gate, repo):
    (repo / "q-system/.q-system/scripts/widget.sh").write_text("echo 2\n")
    git(repo, "commit", "-q", "-am", "one line")
    notes, errors = [], []
    only = gate.select_for_diff(repo, "base", notes)
    assert only == {"q-system/.q-system/scripts/test/test-widget.sh"}, notes
    gate.run_tests(repo, manifest_of(repo), "skeleton", errors, notes, only)
    assert not errors
    assert (repo / "ran-widget").exists() and not (repo / "ran-other").exists()
    assert "not-selected-for-this-diff=1" in notes[-1]


def test_the_gate_runs_the_selection_and_nothing_else(gate, repo):
    case_gate_runs_only_the_selection(gate, repo)


def test_without_a_selection_the_gate_runs_everything_as_before(gate, repo):
    notes, errors = [], []
    gate.run_tests(repo, manifest_of(repo), "skeleton", errors, notes)
    assert (repo / "ran-widget").exists() and (repo / "ran-other").exists()
    assert "not-selected" not in notes[-1]


def case_gate_falls_back_to_everything(gate, repo):
    notes = []
    assert gate.select_for_diff(repo, "no-such-ref", notes) is None
    assert "FULL suite" in notes[-1]
    (repo / "q-system/.q-system/scripts/capability-gate.py").write_text("# changed\n")
    git(repo, "commit", "-q", "-am", "touch the gate")
    assert gate.select_for_diff(repo, "base", notes) is None
    assert "FULL suite" in notes[-1] and "decides what runs" in notes[-1]


def test_an_unreadable_diff_or_a_change_to_the_gate_runs_everything(gate, repo):
    case_gate_falls_back_to_everything(gate, repo)


class _EmptySelector:
    """A classifier that selects nothing. No producer in the repo emits this today --
    the scanner floor guarantees at least 72 -- which is the whole reason the case
    needs a stand-in: it is unreachable until ASK-1918's declarations shrink the floor,
    and it would be invisible on the day it becomes reachable."""
    @staticmethod
    def plan_for_repo(root, base):
        return {"tier": "S", "full_suite": False, "selected_tests": [],
                "declared_tests": 2, "app_lines": 1, "reasons": []}


def case_an_empty_selection_is_not_green(gate, repo, monkeypatch):
    # claude review of PR #377, nit 3. select_for_diff accepted set() and run_tests
    # then executed nothing and exited 0 -- a green gate over zero evidence.
    monkeypatch.setattr(gate.importlib.util, "module_from_spec", lambda spec: _EmptySelector)
    monkeypatch.setattr(gate.importlib.util, "spec_from_file_location",
                        lambda *a, **k: type("S", (), {"loader": type("L", (), {
                            "exec_module": staticmethod(lambda mod: None)})()})())
    notes = []
    assert gate.select_for_diff(repo, "base", notes) is None
    assert "selected ZERO" in notes[-1] and "FULL suite" in notes[-1]


def test_a_selection_that_runs_nothing_falls_back_to_everything(gate, repo, monkeypatch):
    case_an_empty_selection_is_not_green(gate, repo, monkeypatch)


def case_zero_executed_is_an_error(gate, repo):
    # The backstop, one layer below the guard above: whatever road leads to nothing,
    # a gate that executed no test never reports green in silence.
    notes, errors = [], []
    gate.run_tests(repo, manifest_of(repo), "skeleton", errors, notes, set())
    assert errors and "zero tests executed" in errors[0], (errors, notes)
    # A run that DID execute is untouched, and so is one that accounts for its silence.
    notes, errors = [], []
    gate.run_tests(repo, manifest_of(repo), "skeleton", errors, notes)
    assert not errors, errors


def test_a_run_that_executes_nothing_is_never_silently_green(gate, repo):
    case_zero_executed_is_an_error(gate, repo)


# --------------------------------------------------------------- the mutants
CS_MUTANTS = [
    ("git lists files in any form", r"\bls-(?:files|tree)\b", r"git\s+ls-files", case_git_lists_files_in_any_form),
    ("a test that knows the root is picked", " or knows_the_root(text, path)", "", case_a_test_that_knows_the_root_is_picked),
    ("steps on more lines are added up", """> path.count("/"))""", "> 99)", case_steps_up_reach_the_root),
    ("two steps on one line", ">= 2 for line in lines)", ">= 99 for line in lines)", case_a_test_that_knows_the_root_is_picked),
    ("a test in the root folder", ' or "/" not in path:', ":", case_a_test_at_the_root_is_picked),
    ("the machinery escalator", "        if why:\n            escalators.append(why)", "        if False:\n            escalators.append(why)", case_escalator_beats_line_count),
    ("imports scoped to app code", 'if line.startswith("+++") or is_test_path(current) or not own(current):', 'if line.startswith("+++"):', case_import_scoping),
    ("a comment is not an edge", 'if not l.lstrip().startswith("#"))', "if True)", case_comment_is_not_a_caller),
    ("the callers' tests run", "        for dep in dependents(path, live):", "        for dep in []:", None),
    ("a fixture is matched before it is skipped", "            if is_test_path(path):\n                direct |=", "            if False:\n                direct |=", case_fixture_reaches_its_owner),
    ("every scanner always runs", "    always = {t for t in scanners if t not in declared_covers}", "    always = set()", case_every_scanner_always_runs),
    ("recursive grep is a tree walk", r'    r"|\bgrep\s+(?:-\w+\s+)*-[A-Za-z]*r"' + "\n", "", case_recursive_grep_is_a_tree_walk),
    ("a declaration takes a scanner off the floor", "    always = {t for t in scanners if t not in declared_covers}", "    always = set(scanners)", case_a_declared_scanner_leaves_the_floor),
    ("covers never selects a non-scanner", "                     if t in scanners and any(covers_matches(p, path) for p in pats)}", "                     if any(covers_matches(p, path) for p in pats)}", case_covers_on_a_non_scanner_grants_nothing),
    ("a malformed covers voids the whole list", " and all(isinstance(p, str) and p for p in pats)", "", case_a_malformed_covers_voids_the_whole_list),
    ("** spans zero segments", 'out.append(".*" if last else "(?:[^/]+/)*")', 'out.append(".*" if last else "[^/]+/")', case_double_star_matches_at_every_position),
    ("* stops at a separator", 'out.append("[^/]*")', 'out.append(".*")', case_double_star_matches_at_every_position),
    ("covers is read for every changed path", "    for path, _ in changed:\n        selected |= {t for t, pats in declared_covers.items()", "    for path, _ in []:\n        selected |= {t for t, pats in declared_covers.items()", case_covers_is_read_even_when_the_changed_file_is_itself_a_test),
    # ASK-2388: the mutant RE-INTRODUCES a width cap; the wide case must catch it.
    ("no width cap", "    full_suite = bool(escalators)", "    full_suite = bool(escalators) or len(selected) > 60", case_too_wide),
    ("size is not a full run", "full_suite = bool(escalators)", "full_suite = bool(escalators) or app_lines > M_MAX_LINES", case_size_is_not_a_full_run),
]


def case_hop_mutant(cs):
    case_callers_tests_run_even_when_the_file_has_its_own(cs)


@pytest.mark.parametrize("label,old,new,case", CS_MUTANTS, ids=[m[0] for m in CS_MUTANTS])
def test_classifier_mutants_are_killed(label, old, new, case, tmp_path):
    assert old in CS_SRC, f"the mutant for '{label}' no longer matches the source"
    mutant = load(CS_SRC.replace(old, new, 1), "cs_mutant", tmp_path)
    with pytest.raises(AssertionError):
        (case or case_hop_mutant)(mutant)


GATE_MUTANTS = [
    ("the gate skips what was not selected", "if only is not None and path not in only:", "if False:", case_gate_runs_only_the_selection),
    ("zero executed is never green", "    if ran == 0 and quarantined == 0 and skipped == 0:", "    if False:", case_zero_executed_is_an_error),
    ("a failed classification means everything", "        return None\n    notes.append(f\"change-size vs {base}: tier", "        return set()\n    notes.append(f\"change-size vs {base}: tier", case_gate_falls_back_to_everything),
]


def test_the_empty_selection_guard_is_killed_by_its_mutant(tmp_path, repo, monkeypatch):
    # Its own test because the case needs monkeypatch, which the parametrized harness
    # below does not pass. Same contract: delete the guard, the case must fail.
    old = "        if not selected:"
    assert old in GATE_SRC, "the mutant for 'an empty selection is not green' no longer matches the source"
    (tmp_path / "change-size.py").write_text(CS_SRC)
    mutant = load(GATE_SRC.replace(old, "        if False:", 1), "gate_mutant_empty", tmp_path)
    with pytest.raises(AssertionError):
        case_an_empty_selection_is_not_green(mutant, repo, monkeypatch)


@pytest.mark.parametrize("label,old,new,case", GATE_MUTANTS, ids=[m[0] for m in GATE_MUTANTS])
def test_gate_mutants_are_killed(label, old, new, case, tmp_path, repo):
    assert old in GATE_SRC, f"the mutant for '{label}' no longer matches the source"
    (tmp_path / "change-size.py").write_text(CS_SRC)
    mutant = load(GATE_SRC.replace(old, new, 1), "gate_mutant", tmp_path)
    with pytest.raises(AssertionError):
        case(mutant, repo)


# ------------------------------------------- instance vs skeleton (ASK-4648)
def _repo(tmp: Path, skeleton: bool, files: dict[str, str], base_files=None) -> Path:
    """A real throwaway git repo: base commit on `main`, then `files` on a branch."""
    tmp.mkdir(parents=True, exist_ok=True)

    def git(*a):
        subprocess.run(["git", "-C", str(tmp), "-c", "user.email=t@t", "-c", "user.name=t", *a],
                       check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    (tmp / "README.md").write_text("x\n")
    if skeleton:
        (tmp / "instance-registry.json").write_text("{}\n")
    for rel, text in (base_files or {}).items():
        (tmp / rel).write_text(text)
    git("add", "-A"); git("commit", "-qm", "base"); git("checkout", "-qb", "feat")
    for rel, text in files.items():
        f = tmp / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    git("add", "-A"); git("commit", "-qm", "change")
    return tmp


SYNCED = {
    "plugins/kipi-core/kipi-mcp/tests/conftest.py": "import pytest\n",
    "q-system/.q-system/capability/declared_inert/control-file-propagate.py.json": "{}\n",
}
OWN5 = {"tools/own.py": "a = 1\nb = 2\nc = 3\nd = 4\ne = 5\n"}


def case_instance_ignores_synced_files(cs, tmp_path):
    v = cs.plan_for_repo(_repo(tmp_path, False, {**SYNCED, **OWN5}), "main")
    assert (v["tier"], v["full_suite"], v["app_lines"]) == ("S", False, 5), v


def case_skeleton_counts_synced_files(cs, tmp_path):
    v = cs.plan_for_repo(_repo(tmp_path, True, {**SYNCED, **OWN5}), "main")
    assert v["tier"] == "L" and v["full_suite"], v


def case_instance_own_lines_still_count(cs, tmp_path):
    v = cs.plan_for_repo(_repo(tmp_path, False, {"tools/own.py": "x = 1\n" * 200}), "main")
    assert v["tier"] == "L" and v["app_lines"] == 200, v


def case_instance_synced_code_is_not_app_lines(cs, tmp_path):
    v = cs.plan_for_repo(_repo(tmp_path, False, {"plugins/kipi-core/lib.py": "x = 1\n" * 200}), "main")
    assert v["tier"] == "S" and v["app_lines"] == 0, v


def case_instance_owned_subtree_stays_own(cs, tmp_path):
    # q-system/memory/ is excluded from the sync, so code there is the instance's.
    v = cs.plan_for_repo(_repo(tmp_path, False, {"q-system/memory/own.py": "x = 1\n" * 200}), "main")
    assert v["app_lines"] == 200 and v["tier"] == "L", v


def case_instance_synced_import_is_not_an_escalator(cs, tmp_path):
    v = cs.plan_for_repo(_repo(tmp_path, False, {"plugins/kipi-core/new.py": "import some_external_package\n"}), "main")
    assert v["tier"] == "S" and not v["full_suite"], v


def case_instance_edit_of_a_shipped_plugin_is_not_counted(cs, tmp_path):
    v = cs.plan_for_repo(_repo(tmp_path, False, {"plugins/prd-os/scripts/x.py": "x = 1\n" * 200}), "main")
    assert v["tier"] == "S" and v["app_lines"] == 0, v


def case_instance_own_plugin_is_sized(cs, tmp_path):
    v = cs.plan_for_repo(_repo(tmp_path, False, {"plugins/memory-lifecycle/lib.py": "x = 1\n" * 200}), "main")
    assert v["tier"] == "L" and v["app_lines"] == 200, v


def case_instance_own_plugin_conftest_is_machinery(cs, tmp_path):
    v = cs.plan_for_repo(_repo(tmp_path, False, {"plugins/memory-lifecycle/conftest.py": "import pytest\n"}), "main")
    assert v["full_suite"], v
    v = cs.plan_for_repo(_repo(tmp_path / "s", False, {"plugins/kipi-core/conftest.py": "import pytest\n"}), "main")
    assert not v["full_suite"], v


def test_shipped_plugins_match_the_skeleton_plugins_dir(cs):
    # Skeleton only: this file syncs to instances, where an own plugin makes the dir listing
    # differ on purpose. The skeleton is the repo that holds instance-registry.json.
    if not (HERE.parents[2] / "instance-registry.json").exists():
        pytest.skip("instance: the skeleton's plugins/ is the source, not this tree")
    # Same enumeration as kipi-update.sh managed_plugin_names(): bash */ skips dot dirs, pathlib's glob does not.
    root = HERE.parents[2] / "plugins"
    found = [p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")]
    assert tuple(sorted(found)) == tuple(sorted(cs.SHIPPED_PLUGINS))


@pytest.mark.parametrize("case", [case_instance_edit_of_a_shipped_plugin_is_not_counted, case_instance_own_plugin_is_sized, case_instance_own_plugin_conftest_is_machinery, case_instance_synced_import_is_not_an_escalator, case_instance_ignores_synced_files, case_skeleton_counts_synced_files,
                                  case_instance_own_lines_still_count, case_instance_synced_code_is_not_app_lines,
                                  case_instance_owned_subtree_stays_own])
def test_instance_vs_skeleton(cs, tmp_path, case):
    case(cs, tmp_path)


def test_owned_subtrees_match_kipi_update_sh(cs):
    import re
    sh = (HERE.parents[2] / "kipi-update.sh").read_text()
    body = re.search(r"^INSTANCE_OWNED_SUBTREES=\(\n(.*?)\n\)", sh, re.S | re.M).group(1)
    assert tuple(body.split()) == cs.INSTANCE_OWNED_SUBTREES


INST_MUTANTS = [
    ("machinery of a synced file", "machinery_reason(path) if own(path) else None", "machinery_reason(path)", case_instance_ignores_synced_files),
    ("app lines of a synced file", "if is_code(p) and own(p))", "if is_code(p))", case_instance_synced_code_is_not_app_lines),
    ("imports of a synced file", "or not own(current):", ":", case_instance_synced_import_is_not_an_escalator),
    ("skeleton is read from the registry", '(root / "instance-registry.json").exists()', "False", case_skeleton_counts_synced_files),
    ("an instance-owned subtree stays own", "for o in INSTANCE_OWNED_SUBTREES)", "for o in ())", case_instance_owned_subtree_stays_own),
    ("an own plugin is not synced", 'return path.split("/")[1] in SHIPPED_PLUGINS', "return True", case_instance_own_plugin_is_sized),
    ("a shipped plugin is synced", 'return path.split("/")[1] in SHIPPED_PLUGINS', "return False", case_instance_edit_of_a_shipped_plugin_is_not_counted),
    ("own plugin machinery fires", 'path.startswith("plugins/"):\n        return', 'path.startswith("plugins/"):\n        return True or', case_instance_own_plugin_conftest_is_machinery),
    ("only synced prefixes are synced", "    if not path.startswith(SYNCED_PREFIXES):\n        return False\n", "", case_instance_own_lines_still_count),
]


@pytest.mark.parametrize("label,old,new,case", INST_MUTANTS, ids=[m[0] for m in INST_MUTANTS])
def test_instance_mutants_are_killed(label, old, new, case, tmp_path):
    assert old in CS_SRC, f"the mutant for '{label}' no longer matches the source"
    mutant = load(CS_SRC.replace(old, new, 1), "cs_inst_mutant", tmp_path / "m")
    with pytest.raises(AssertionError):
        case(mutant, tmp_path / "r")


# ------------------------------------------------- speed without a changed verdict (ASK-4648 2c)
# THE ORACLE IS A COPY OF THE ORIGINAL REGEX, NOT cs.mentions. mentions() now has a
# substring prefilter and the index replaces it inside plan(); comparing the new code to
# itself would pass whatever either did.
import re as _re


def _oracle_mentions(text, path):
    p = Path(path)
    ns = [p.name] + ([p.stem] if p.suffix == ".py" and len(p.stem) >= 5 else [])
    return any(_re.search(r"(?<![\w.-])" + _re.escape(n) + r"(?![\w-]|\.\w)", text) for n in ns)


def _oracle_dir(text, d):
    return _re.search(r"(?<![\w.-])" + _re.escape(d) + r"(?![\w.-])", text) is not None


# Each text is a spelling the pattern must call right: end of sentence, a longer name,
# a path prefix, a dotted suffix, a hyphen on either side, a space inside a name.
_SPELLINGS = ["see widget.py.", "widget.py.bak", "widget.py-x", "x-widget.py", "widget.pyc",
              "(widget.py)", "a/widget.py", "widget.py", "widget.py.\nnext", "widget.py..",
              "widget.py.-", "my widget.py", "widget", "import widget", "widget.helper",
              "x.widget.py", "WIDGET.py", "widget_lib.py", "tests/", "fixtures/widget-case/x"]
_NAMES = ["scripts/widget.py", "scripts/my widget.py", "a/widget", "a/widget.py.bak",
          "a/widget-x.py", "scripts/widget_lib.py", "tests/widget-case/x.json", "x/widget.helper"]
_DIRS = ["widget", "widget-case", "my widget", "tests", "widget.py"]


def case_index_matches_the_regexes(cs):
    declared = {f"t{i}.sh": text for i, text in enumerate(_SPELLINGS)}
    idx = cs.mention_index(declared)
    for path in _NAMES:
        want = {t for t, x in declared.items() if _oracle_mentions(x, path)}
        got = cs.tests_mentioning(path, declared, idx)
        assert got == want, (path, sorted(got ^ want))
    for d in _DIRS:
        want = {t for t, x in declared.items() if _oracle_dir(x, d)}
        got = cs.tests_mentioning_dirs([d], declared, idx)
        assert got == want, (d, sorted(got ^ want))


def test_the_name_index_gives_the_regexes_answer(cs):
    case_index_matches_the_regexes(cs)


def test_the_substring_prefilter_gives_the_regexes_answer(cs):
    for path in _NAMES:
        for text in _SPELLINGS:
            assert cs.mentions(text, path) == _oracle_mentions(text, path), (path, text)
    for d in _DIRS:
        for text in _SPELLINGS:
            assert cs.mentions_dir(text, d) == _oracle_dir(text, d), (d, text)


def case_plan_uses_the_index_not_a_test_by_path_loop(cs):
    # A count, not a clock: 40 tests x 30 changed files must cost no per-test matcher
    # builds when every name is plain, which was 1,200 pattern builds before.
    calls = []
    real = cs.mention_matcher
    cs.mention_matcher = lambda *a, **k: calls.append(a) or real(*a, **k)
    declared = {f"q-system/.q-system/scripts/test/test-{i}.sh": f"echo case{i} lib{i}.sh" for i in range(40)}
    changed = [(f"q-system/.q-system/scripts/lib{i}.sh", 1) for i in range(30)]
    v = cs.plan(changed, declared, {p: "x" for p, _ in changed})
    assert not calls, f"{len(calls)} per-path matcher builds"
    assert len(v["selected_tests"]) == 30, v["selected_tests"]


def test_plan_asks_no_per_test_question_for_a_plain_name(cs):
    case_plan_uses_the_index_not_a_test_by_path_loop(cs)


def _git_ok(root, *a):
    r = subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def test_the_last_30_merged_ranges_classify_identically_to_origin_main(tmp_path):
    """Old path vs new path over this repo's own history. A ONE-SHOT PROOF, so it runs
    only when KIPI_PARITY_OLD_REF names a ref from before the speed change. Without it
    it would compare origin/main to itself and still cost 73s, over this file's 60s
    timeout (PR #771 validate, 2026-11-12). The unit oracle and the mutants are the
    standing guard. Rerun: KIPI_PARITY_OLD_REF=d1bc68a1 python3 -m pytest -q
    q-system/.q-system/scripts/test_change_size.py -k last_30"""
    ref = os.environ.get("KIPI_PARITY_OLD_REF")
    if not ref:
        pytest.skip("one-shot proof: set KIPI_PARITY_OLD_REF to a pre-change ref to run it")
    top = _git_ok(HERE, "rev-parse", "--show-toplevel")
    root = Path(top.strip()) if top else None
    rel = "q-system/.q-system/scripts/change-size.py"
    old_src = root and _git_ok(root, "show", f"{ref}:{rel}")
    if not old_src:
        pytest.skip(f"no {ref}:{rel} in this clone")
    commits = (_git_ok(root, "log", f"--first-parent", "-n", "30", "--format=%H", ref) or "").split()
    commits = [c for c in commits if _git_ok(root, "rev-parse", "--verify", "-q", f"{c}~1")]
    if len(commits) < 30:
        pytest.skip(f"only {len(commits)} usable ranges in this clone")
    old = load(old_src, "cs_old_from_git", tmp_path)
    new = load(CS_SRC, "cs_new", tmp_path)
    for c in commits:
        a, b = old.plan_for_repo(root, f"{c}~1", c), new.plan_for_repo(root, f"{c}~1", c)
        assert a == b, (c, {k: (a[k], b[k]) for k in a if a[k] != b.get(k)})


SPEED_MUTANTS = [
    ("the index reads a dotted suffix", 'if run[k] == "." and (k + 1 == len(run) or run[k + 1] in ".-"):', "if False:", case_index_matches_the_regexes),
    ("a name outside the run class keeps the regex", "        if _clean(n):\n            out |= index[0]", "        if True:\n            out |= index[0]", case_index_matches_the_regexes),
    ("a directory is a whole run", "            dirs.setdefault(run, set()).add(path)", "            pass", case_index_matches_the_regexes),
    ("plan reads the index", "        direct = tests_mentioning(path, declared, mention_idx)", "        direct = set()", case_one_line),
    ("plan does not rebuild per test", "        direct = tests_mentioning(path, declared, mention_idx)", "        direct = {t for t, x in declared.items() if mention_matcher(path)(x)}", case_plan_uses_the_index_not_a_test_by_path_loop),
]


@pytest.mark.parametrize("label,old,new,case", SPEED_MUTANTS, ids=[m[0] for m in SPEED_MUTANTS])
def test_speed_mutants_are_killed(label, old, new, case, tmp_path):
    assert CS_SRC.count(old) == 1, f"the mutant for '{label}' no longer matches exactly once"
    mutant = load(CS_SRC.replace(old, new, 1), "cs_speed_mutant", tmp_path)
    with pytest.raises(AssertionError):
        case(mutant)


# ------------------------------------------------------- PR size door (ASK-4617)


@pytest.mark.parametrize("app,want,files", [
    (200, "too-big", [["app/x.py", 200], ["tests/test_x.py", 150]]),
    (150, "fits", [["app/x.py", 150], ["tests/test_x.py", 150]]),
    (151, "too-big", [["app/x.py", 151], ["tests/test_x.py", 150]]),
])
def test_pr_door_limit_boundaries(cs, tmp_path, app, want, files):
    root = _repo(tmp_path, True, {"app/x.py": "x = 1\n" * app, "tests/test_x.py": "x = 1\n" * 150})
    v = cs.pr_door(root, "main")
    assert (v["answer"], v["lines"], v["files"]) == (want, app + 150, files)


def test_pr_size_skips_uncounted_deleted_and_moved_files(cs, tmp_path):
    uncounted = {rel: "x\n" * 500 for rel in (
        ".prd-os/x.json", "lesson-candidates/x.md", "q-system/lessons/x.md",
        "package-lock.json", "vendor/v.js", "node_modules/n.js", "vendored/v.js",
        "third_party/t.js", "a.min.js", "b.min.css", "c.map",
        "q-system/.q-system/test-seconds.json")}
    root = _repo(tmp_path, True, {"keep.txt": "k\n", **uncounted},
                 {"old.txt": "o\n" * 500, "gone.txt": "g\n" * 500})
    git(root, "mv", "old.txt", "moved.txt")
    git(root, "rm", "-q", "gone.txt")
    v = cs.pr_size(root, "main")
    assert (v["lines"], v["limit"], v["files"]) == (1, 300, [["keep.txt", 1]])
    with (root / "moved.txt").open("a") as fh:
        fh.write("one\ntwo\nthree\n")
    git(root, "commit", "-qam", "edit moved")
    v = cs.pr_size(root, "main")
    assert v["lines"] == 4 and v["files"][0] == ["moved.txt", 3], v


@pytest.mark.parametrize("skeleton,want", [(True, 10), (False, 0)])
def test_pr_size_q_system_depends_on_the_registry(cs, tmp_path, skeleton, want):
    root = _repo(tmp_path, skeleton, {"q-system/own.py": "x = 1\n" * 10})
    assert cs.pr_size(root, "main")["lines"] == want


# ASK-3829 size-data: the real path list of ASK-8258 with its line counts, 21,650 lines, no contents.
COCONUT = """
labs/data/lab3.records.json:1292 labs/tests/check_browser.py:953 labs/data/course.json:881
labs/data/lab2.records.json:862 labs/data/lab4.records.json:850 labs/data/lab3.answers.json:833
labs/data/lab5.records.json:797 labs/data/lab1.records.json:756 labs/data/lab5.answers.json:555
labs/tests/check_data.py:550 labs/app/css/app.css:524 labs/data/lab2.answers.json:498 labs/data/lab13.records.json:408
labs/data/lab1.answers.json:362 labs/data/lab7.records.json:356 labs/app/js/steps.js:353
labs/data/lab11.records.json:340 labs/data/lab6.records.json:339 labs/data/lab12.records.json:334
labs/data/lab9.records.json:318 labs/data/lab14.records.json:314 labs/BUILD-SPEC.md:312
labs/data/lab8.records.json:309 labs/app/js/engine.js:305 labs/data/lab10.records.json:301
labs/data/lab16.records.json:298 labs/data/lab15.records.json:295 labs/data/lesson-diamond.json:285
labs/data/lab4.answers.json:284 q-system/output/plans/threat-intel-labs-course-2026-12-30.md:267
labs/data/lesson-pivot.json:248 labs/data/lesson-actor.json:236 labs/data/lesson-scam.json:234
labs/data/lesson-ai.json:228 labs/data/lesson-chain.json:221 labs/data/lesson-supply.json:218
labs/data/lesson-malware.json:214 labs/data/lesson-pain.json:209 labs/data/lesson-crowd.json:203
labs/data/lesson-cluster.json:202 labs/data/lesson-record.json:199 labs/data/lesson-verify.json:197
labs/data/lesson-compete.json:192 labs/data/lesson-label.json:180 labs/app/js/evidence.js:176
labs/data/lesson-report.json:175 labs/app/js/board.js:159
q-system/output/research/coconut-technique-origins-2026-12-29.md:154
q-system/output/plans/threat-intel-labs-ryan-review-2026-12-30.md:153 labs/app/js/finish.js:140
labs/app/js/picture.js:136 labs/app/js/store.js:115 labs/app/js/main.js:112 labs/app/js/lab.js:112
labs/app/js/lesson.js:110 labs/README.md:108 labs/data/lab14.answers.json:105 labs/data/lab10.answers.json:105
labs/app/js/home.js:105 labs/app/js/walk.js:103 labs/SOURCES.md:103 labs/data/lab16.answers.json:99
labs/app/js/dom.js:95 labs/data/lab9.answers.json:89 q-system/output/plans/coconut-full-class-2026-12-29.md:88
labs/data/lab7.answers.json:88 labs/data/lab15.answers.json:87 labs/data/lab11.answers.json:87
labs/data/lab13.answers.json:81 labs/data/lab12.answers.json:81 labs/data/lab6.answers.json:77
q-system/output/research/threat-intel-labs-sources-2026-12-29.md:75 labs/data/lab8.answers.json:72
labs/app/js/brief.js:64 labs/release.py:60 labs/tests/run.py:52 labs/app/index.html:42
q-system/output/plans/threat-intel-labs-ryan-review-2-2026-12-29.md:37 labs/app/js/display.js:33
q-system/output/research/threat-intel-labs-founder-methods-2026-12-29.md:31 labs/app/img/coconut.svg:29
"""


def _filler(path, n):
    if path.endswith(".svg"):
        return "<svg>\n" + "x\n" * (n - 2) + "</svg>\n" if n > 1 else "<svg/>\n"
    return "[\n" + "1,\n" * (n - 2) + "1]\n" if path.endswith(".json") else "x = 1\n" * n


def test_the_real_import_counts_its_code_and_not_its_data(cs, tmp_path):
    rows = {p: int(n) for p, n in (row.rsplit(":", 1) for row in COCONUT.split())}
    assert sum(rows.values()) == 21650
    v = cs.pr_size(_repo(tmp_path, False, {p: _filler(p, n) for p, n in rows.items()}), "main")
    assert v["lines"] == 4538 and v["broken"] == []
    assert v["lines"] + sum(n for _, n in v["unread"]) == 21650
    assert not [p for p, _ in v["files"] if p.startswith("labs/data/")]


@pytest.mark.parametrize("path", [
    ".claude/rules/x.md", ".github/x.json", "plugins/p/data/x.json", "q-system/x.md", "CLAUDE.md", "docs/AGENTS.md",
    "site/SKILL.md", "bots/amber/notes.md", "docs/rules/tone.md", "docs/commands/go.md", "app/prompts/system.txt",
    "app/lib/system-prompt.md", "app/lib/settings.json", "app/lib/manifest.json", "web/app/package.json",
    "web/app/tsconfig.json", "web/app/vercel.json", "app/lib/theme.config.json", "app/lib/client-registry.json",
    "db/migrations/001.csv", "app/billable.json", "requirements/dev/requirements.txt", "firebase.json",
    "web/.hidden/x.json", "tests/fixtures/rows.csv", "app/tests/rows.json", "gtm/voice/dna.md", "a/b/allowlist.txt",
    "a/b/policies.json", "a/b/kb-switches.json", "app/x.py", "app/x.js", "a/b/x.yml", "A/B/Settings.JSON"])
def test_what_steers_a_machine_or_an_agent_still_counts(cs, path):
    assert not cs.pr_uncounted(path, True, "")


def test_data_texts_and_page_look_do_not_count_new_or_changed(cs, tmp_path):
    kinds = {f"site/data/x{end}": "1\n" * 400 for end in (".json", ".jsonl", ".csv", ".tsv", ".ndjson")}
    kinds["site/data/x.json"] = "[" + "1,\n" * 399 + "1]\n"
    kinds.update({f"site/look/x{end}": "<a>\n" + "b\n" * 398 + "</a>\n" for end in (
        ".xml", ".svg", ".md", ".txt", ".css", ".html")})
    root = _repo(tmp_path, True, {**kinds, "app/x.py": "x = 1\n" * 120})
    v = cs.pr_size(root, "main")
    assert (v["lines"], v["files"], len(v["unread"]), v["broken"]) == (120, [["app/x.py", 120]], len(kinds), [])
    (root / "site/look/x.md").write_text("changed\n" * 500)
    git(root, "commit", "-qam", "change")
    assert cs.pr_size(root, "feat~1")["lines"] == 0


@pytest.mark.parametrize("body", ["<script>\n" + "go();\n" * 90 + "</script>\n", "<p onclick='" + "go();" * 90 + "'>\n"])
@pytest.mark.parametrize("end", ["html", "svg"])
def test_a_page_or_picture_with_its_own_script_counts(cs, body, end):
    assert not cs.pr_uncounted(f"site/look/x.{end}", True, body)
    assert cs.pr_uncounted(f"site/look/x.{end}", True, "<script src='main.js'></script>\n" + "<p>\n" * 400)
    assert not cs.pr_uncounted(f"site/look/x.{end}", True)  # text not known: it counts


@pytest.mark.parametrize("name, body", [("x.json", "{"), ("x.jsonl", "{}\n{"), ("x.csv", 'a,"b\n'), ("x.xml", "<a>")])
def test_a_broken_data_file_is_named(cs, tmp_path, name, body):
    root = _repo(tmp_path, True, {f"site/data/{name}": body, f"site/evidence/{name}": body, f"site/tests/{name}": body})
    assert cs.pr_size(root, "main")["broken"] == [f"site/data/{name}"]
    v = cs.pr_door(root, "main")
    assert v["answer"] == "broken-data" and f"site/data/{name}" in v["why"]


def _diff(root):
    return subprocess.run(["git", "-C", str(root), "diff", "main...feat"], capture_output=True, text=True).stdout


def _shortened(root, tmp_path):
    out = tmp_path / "pr.diff"
    out.write_text(_diff(root))
    r = subprocess.run([sys.executable, Path(__file__).with_name("change-size.py"), "--shorten", str(out), "--repo-root", str(root)],
                       capture_output=True, text=True, check=True)
    return out.read_text(), [tuple(row.split("\t")) for row in r.stdout.splitlines()]


def test_a_reader_of_the_real_import_gets_all_code_and_only_the_names_of_the_data(cs, tmp_path):
    rows = {p: int(n) for p, n in (row.rsplit(":", 1) for row in COCONUT.split())}
    root = _repo(tmp_path / "r", False, {p: _filler(p, n) for p, n in rows.items()})
    text, named = _shortened(root, tmp_path)
    light = {p: n for p, n in rows.items() if cs.is_light(p, "")}
    assert dict((p, int(n)) for n, p in named) == light and len(light) == 55
    blocks = dict((b.split("\n")[0].rsplit(" b/", 1)[1], b) for b in ("\n" + text).split("\ndiff --git ")[1:])
    assert set(blocks) == set(rows)
    for path, n in rows.items():
        assert blocks[path].count("\n+") == (0 if path in light else n + 1), path
        assert (f"{path}: {n} changed lines, NOT READ" in blocks[path]) == (path in light)


def test_a_reader_still_gets_small_data_steering_files_and_a_renamed_rule(cs, tmp_path):
    root = _repo(tmp_path / "small", True, {"site/data/x.csv": "1\n" * 300})
    assert _shortened(root, tmp_path) == (_diff(root), [])
    root = _repo(tmp_path / "r", True, {"site/data/x.csv": "1\n" * 301, "docs/rules/tone.md": "r\n" * 400},
                 {"CLAUDE.md": "c\n" * 400, "old.html": "h\n" * 400,
                  "app.html": "<script>\n" + "go();\n" * 400 + "</script>\n"})
    git(root, "mv", "CLAUDE.md", "site/note.md")
    git(root, "rm", "-q", "old.html", "app.html")
    (root / "site/note.md").write_text("c\n" * 400 + "new order\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "more")
    text, named = _shortened(root, tmp_path)
    assert sorted(named) == [("301", "site/data/x.csv"), ("400", "old.html")]
    assert text.count("\n+r") == 400 and "+new order" in text and text.count("\n-go();") == 400


@pytest.mark.parametrize("base", ["no-such-ref", ""])
def test_pr_door_says_unknown_when_it_cannot_count(cs, tmp_path, base):
    v = cs.pr_door(_repo(tmp_path, True, {"app/tool.py": "x = 1\n" * 400}), base)
    assert v["answer"] == "unknown" and "could not count" in v["why"]
    assert cs.main(["--pr-door", "--base", base, "--repo-root", str(tmp_path)]) == 0


@pytest.mark.parametrize("how", ["squash", "merge", "copy"])
def test_pr_rule_start(cs, tmp_path, how):
    base_day = "2000-01-01T00:00:00Z"
    branch_day = "2000-01-02T00:00:00Z"
    main_day = "2000-01-03T00:00:00Z"

    def g(repo, *args, day):
        env = dict(os.environ, GIT_AUTHOR_DATE=day, GIT_COMMITTER_DATE=day)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t",
                        "-c", "user.email=t@t", *args],
                       check=True, capture_output=True, env=env)

    def init(repo):
        repo.mkdir(parents=True, exist_ok=True)
        g(repo, "init", "-q", "-b", "main", day=base_day)
        (repo / "README.md").write_text("x\n")
        (repo / "change-size.py").write_text("# the rule is not here yet\n")
        g(repo, "add", "-A", day=base_day)
        g(repo, "commit", "-qm", "base", day=base_day)

    src = tmp_path / how / "src"
    init(src)
    g(src, "checkout", "-qb", "feat", day=branch_day)
    (src / "change-size.py").write_text(CS_SRC)
    g(src, "add", "-A", day=branch_day)
    g(src, "commit", "-qm", "the rule on a branch", day=branch_day)
    g(src, "checkout", "-q", "main", day=branch_day)
    g(src, "update-ref", "refs/remotes/origin/main", "main", day=branch_day)
    assert cs.pr_rule_start(src / "change-size.py") is None

    target = src
    if how == "copy":
        target = tmp_path / how / "dest"
        init(target)
        (target / "change-size.py").write_text(CS_SRC)
        g(target, "add", "-A", day=main_day)
        g(target, "commit", "-qm", "a later sync copied the rule", day=main_day)
    elif how == "squash":
        g(src, "merge", "--squash", "feat", day=main_day)
        g(src, "commit", "-qm", "squash the rule", day=main_day)
    else:
        g(src, "merge", "--no-ff", "--no-edit", "-m", "merge the rule", "feat", day=main_day)
    g(target, "update-ref", "refs/remotes/origin/main", "HEAD", day=main_day)
    script = target / "change-size.py"
    assert cs.pr_rule_start(script) == 946857600

    clone = tmp_path / how / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", "main",
                    f"file://{target}", str(clone)], check=True, capture_output=True)
    assert cs.pr_rule_start(clone / "change-size.py") is None


@pytest.mark.parametrize("lines,want", [(400, "too-big"), (3, "fits")])
def test_pr_door_command_prints_one_line_and_logs_it(tmp_path, lines, want):
    root = _repo(tmp_path / "r", True, {"app/tool.py": "x = 1\n" * lines})
    r = subprocess.run([sys.executable, str(HERE / "change-size.py"), "--base", "main", "--repo-root", str(root),
                        "--pr-door", "--ledger", str(tmp_path / "l")], capture_output=True, text=True)
    assert r.stdout.split("\t")[:2] == [want, str(lines)], r
    logged = [json.loads(x)["answer"] for x in (tmp_path / "l").read_text().splitlines()] if (tmp_path / "l").exists() else []
    assert logged == [w for w in [want] if w != "fits"]


# ASK-3829 kinds: which change needs no test and no model read. OLD is a page with a tracker, like the real ones.
TRACK = "<script>" + "track();" * 80 + "</script>"
OLD = f"<html><head>{TRACK}</head><body><h1>a</h1></body></html>\n"
NEW, ORDER = OLD.replace("<h1>a", "<h1>b"), "---\nid: ASK-1\nrequired_checks:\n  - true\n---\n"


@pytest.fixture(scope="module")
def cs_kinds():
    """The file where it lies: it reads review-tier.py and work-rules.json beside it."""
    spec = importlib.util.spec_from_file_location("cs_kinds", HERE / "change-size.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _kind(cs, tmp_path, files, skeleton=True):
    base = {"page.html": OLD, "pic.svg": "<svg/>\n", "old.html": "<p>x</p>\n"}
    return cs.change_kind(_repo(tmp_path, skeleton, files, base), "main")


@pytest.mark.parametrize("files, want", [
    ({"page.html": NEW}, "page"),
    ({"page.html": NEW, "site/a.css": "a{}\n", "site/a.png": "x", ".prd-os/issues/ASK-1.md": ORDER}, "page"),
    ({"site/blog/post.md": "text\n"}, "page"),
    ({"site/new.html": "<h1>n</h1><script>go()</script>"}, "page"),
    ({"labs/data/rows.json": "{}\n"}, "data"),
    ({"q-system/output/rca/rca-merge-gate.md": "x\n"}, "notes"),
])
def test_page_data_and_notes_need_no_test_and_no_model_read(cs_kinds, tmp_path, files, want):
    v = _kind(cs_kinds, tmp_path, files)
    assert (v["kind"], v["test"], v["reads"]) == (want, False, 0), v


@pytest.mark.parametrize("files, want", [
    ({"page.html": NEW.replace("track();", "send();", 1)}, "code"),        # its script changed
    ({"page.html": NEW.replace("<h1>", "<h1 onclick='go()'>")}, "code"),
    ({"page.html": NEW.replace("<body>", "<body><script src='x.js'></script>")}, "code"),
    ({"pic.svg": "<svg onload='go()'/>\n"}, "code"),
    ({"site/new.html": "<script src='https://a.b/c.js'></script>"}, "code"),
    ({"page.html": NEW, "labs/app/js/steps.js": "go()\n"}, "code"),
    ({"page.html": NEW, "app/tests/test_page.py": "x = 1\n"}, "code"),
    ({"page.html": NEW, ".github/workflows/a.yml": "on: push\n"}, "steer"),
    ({"page.html": NEW, ".prd-os/issues/ASK-1.md": ORDER.replace("id:", "bypass_check: x\nid:")}, "code"),
    ({"page.html": NEW, ".prd-os/issues/ASK-1.md": ORDER.replace("id:", "  bypass_check:  ~/run.sh\nid:")}, "code"),
    ({"page.html": NEW, ".prd-os/config.json": "{}\n"}, "steer"),
    ({"page.html": NEW, "vercel.json": "{}\n"}, "code"),
    ({"labs/data/rows.json": "{\n"}, "code"),                               # it does not parse
    ({"labs/prompts/a.html": "<p>x</p>"}, "code"),
    ({"q-system/agents/planner.md": "x\n"}, "code"),
    ({"docs/tools/run.sh": "x\n"}, "code"),
    ({".prd-os/issues/ASK-1.md": ORDER}, "papers"),
])
def test_the_strictest_file_wins_and_unknown_is_code(cs_kinds, tmp_path, files, want):
    v = _kind(cs_kinds, tmp_path, files)
    assert (v["kind"], v["test"], v["reads"]) == (want, True, None), v


def test_a_deleted_page_a_link_and_a_synced_file_are_not_a_page(cs_kinds, tmp_path):
    root = _repo(tmp_path / "a", True, {"x.css": "a{}\n"}, {"page.html": OLD})
    git(root, "rm", "-q", "page.html"); git(root, "commit", "-qm", "gone")
    assert cs_kinds.change_kind(root, "main")["kind"] == "code"
    root = _repo(tmp_path / "b", True, {"x.css": "a{}\n"})
    (root / "y.css").symlink_to("x.css"); git(root, "add", "-A"); git(root, "commit", "-qm", "link")
    assert cs_kinds.change_kind(root, "main")["kind"] == "code"
    assert _kind(cs_kinds, tmp_path / "c", {"page.html": NEW, "q-system/docs/a.md": "x\n"}, False)["kind"] == "copy"
    # An order that is there already can be another change's: rewriting it is not this page's paper.
    root = _repo(tmp_path / "d", True, {".prd-os/issues/ASK-1.md": ORDER})
    (root / ".prd-os/issues/ASK-1.md").write_text(ORDER.replace("true", "false")); git(root, "commit", "-qam", "edit")
    assert cs_kinds.change_kind(root, "HEAD~1")["kind"] == "code"
    # A row that this change adds is its own; a row that is gone or rewritten was somebody's receipt.
    for how, text, want in (("e", "one\ntwo\nthree\n", "page"), ("f", "one\n", "code"), ("g", "one\n2\n", "code"),
                            ("h", "one\nmine\ntwo\n", "page"), ("i", "two\none\n", "code")):   # h: main taken in
        root = _repo(tmp_path / how, True, {".prd-os/receipts.jsonl": "one\ntwo\n"})
        (root / ".prd-os/receipts.jsonl").write_text(text); (root / "x.css").write_text("a{}")
        git(root, "add", "-A"); git(root, "commit", "-qm", "rows")
        assert cs_kinds.change_kind(root, "HEAD~1")["kind"] == want, how


@pytest.mark.parametrize("table", ["{", "{}", None])
def test_without_a_readable_table_everything_steers(cs_kinds, tmp_path, monkeypatch, table):
    broken = tmp_path / "rules.json"
    if table is not None:
        broken.write_text(table)
    monkeypatch.setattr(cs_kinds, "WORK_RULES", broken)
    v = _kind(cs_kinds, tmp_path / "r", {"page.html": NEW})
    assert (v["kind"], v["test"], v["reads"]) == ("steer", True, None) and "work-rules" in v["why"], v


@pytest.mark.parametrize("files, code, said", [
    ({"site/a.html": "<link rel=stylesheet href='a.css'><h1>a</h1>", "site/a.css": "a{}"}, 0, "2 of 2"),
    ({"site/a.html": "<h1>a</h1>", "site/a.png": "\x89PNG"}, 0, "2 of 2"),
    ({"site/a.html": "<h1>a</h1>", "site/a.css": None}, 0, "1 of 2"),              # named in the ticket, not needed
    ({"site/a.html": "<div></div>"}, 1, "shows nothing"),
    ({"site/a.html": None}, 1, "none of them"),
    ({"site/data/a.json": "{"}, 1, "does not parse"),
    ({"site/a.html": "<h1>a</h1>", "app/x.py": "x = 1"}, 1, "needs a test"),
])
def test_the_page_opens(tmp_path, files, code, said):
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        if text is not None:
            (tmp_path / rel).write_text(text, encoding="latin-1")
    r = subprocess.run([sys.executable, str(HERE / "change-size.py"), "--opens", *files], cwd=tmp_path,
                       capture_output=True, text=True)
    assert r.returncode == code and said in r.stdout, r.stdout + r.stderr


def test_a_script_that_came_into_the_page_later_needs_its_test(cs_kinds, tmp_path):
    root = _repo(tmp_path, True, {"page.html": NEW}, {"page.html": OLD})
    git(root, "update-ref", "refs/remotes/origin/main", "main")
    assert cs_kinds.opens(root, ["page.html"]) == (True, "1 of 1 files")
    (root / "page.html").write_text(NEW.replace("track();", "send();", 1)); git(root, "commit", "-qam", "script")
    assert cs_kinds.opens(root, ["page.html"]) == (False, "page.html needs a test: name one in the ticket")


@pytest.mark.parametrize("halves", [("conflict_round", "conflict_unsolved"), ("push_refused", "push_told"), ("last_verdict", "last_verdict_repairs")])
def test_a_change_that_picks_one_half_of_a_cut_test_file_picks_the_other(cs_kinds, halves):
    """A half without the names of the whole ran on no change of the scripts it tests (ASK-8014, PR 1998)."""
    root, picks = HERE.parents[2], []
    files = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True).stdout.splitlines()
    for half in halves:
        path = f"q-system/.q-system/tests/test_worker_{half}.py"
        text = (root / path).read_text()
        index = cs_kinds.mention_index({path: text})
        picks.append(cs_kinds.scans_the_tree(text, path) or {f for f in files if not Path(f).name.startswith("test_")
                                                            and cs_kinds.tests_mentioning(f, {path: text}, index)})
    assert picks[0] == picks[1]
