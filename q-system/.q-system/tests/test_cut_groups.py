"""cut_groups.py: which files of a too big change land together, and in which order (ASK-3829)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import cut_groups  # noqa: E402


def cut(files, renames=(), limit=300):
    """files: {name: (lines, text)}. The answer as [({names}, after)]."""
    test = {f: f.startswith("test") for f in files}
    code = {f: not test[f] and f.endswith((".py", ".sh")) for f in files}
    got = cut_groups.group({f: n for f, (n, _) in files.items()}, {f: t for f, (_, t) in files.items()},
                           renames, limit, test, code)
    return [(set(own), after) for own, after in got]


def tool(name, lines=150, text=""):
    return {f"{name}.py": (lines, text), f"test_{name}.py": (30, f"import {name}")}


def test_code_lands_with_its_own_test_and_what_is_independent_lands_apart():
    assert cut({**tool("alpha"), **tool("beta")}) == [
        ({"alpha.py", "test_alpha.py"}, []), ({"beta.py", "test_beta.py"}, [])]


def test_what_another_part_needs_lands_first():
    assert cut({**tool("alpha", text="import zeta"), **tool("zeta")}) == [
        ({"zeta.py", "test_zeta.py"}, []), ({"alpha.py", "test_alpha.py"}, [1])]


def test_related_files_share_a_part_while_they_stay_under_the_limit():
    files = {**tool("alpha", text="import zeta"), **tool("zeta")}
    assert len(cut(files, limit=361)) == 1 and len(cut(files, limit=360)) == 2


def test_files_that_need_each_other_are_not_cut_apart():
    assert cut({**tool("alpha", text="import beta"), **tool("beta", text="import alpha")}) == [
        ({"alpha.py", "test_alpha.py", "beta.py", "test_beta.py"}, [])]


def test_what_only_uses_such_a_ring_stays_outside_it():
    files = {**tool("aaa", text="import beta"), **tool("beta", 100, "import gamma"), **tool("gamma", 100, "import beta")}
    assert [("aaa.py" in own, after) for own, after in cut(files)] == [(False, []), (True, [1])]


def test_code_over_the_limit_stays_whole_and_alone():
    assert cut({**tool("big", 290), **tool("alpha", text="import big")}) == [
        ({"big.py", "test_big.py"}, []), ({"alpha.py", "test_alpha.py"}, [1])]


def test_untested_code_and_small_things_share_the_last_part():
    files = {**tool("alpha"), "aaa.sh": (10, ""), "tiny.py": (2, ""), "test_tiny.py": (3, "import tiny")}
    assert cut(files) == [({"alpha.py", "test_alpha.py"}, []), ({"aaa.sh", "tiny.py", "test_tiny.py"}, [1])]


def test_a_setting_lands_with_the_script_it_names():
    files = {**tool("alpha"), **tool("run-me"), "hooks.json": (5, '"python3 x/run-me.py"')}
    assert ({"run-me.py", "test_run-me.py", "hooks.json"}, []) in cut(files)


def test_a_plain_word_is_no_link_and_an_import_is():
    prose, code = "print('the jobs wait')", "from pack import jobs"
    assert [after for _, after in cut({**tool("alpha", text=prose), **tool("jobs")})] == [[], []]
    assert [after for _, after in cut({**tool("alpha", text=code), **tool("jobs")})] == [[], [1]]


def test_a_comment_that_names_a_script_is_no_link():
    files = {**tool("alpha", text="  # beta.py calls this"), **tool("beta", text="import alpha")}
    assert [after for _, after in cut(files)] == [[], [1]]


def test_a_text_or_a_further_test_never_makes_a_part_too_big():
    note, more = {"why.md": (100, "alpha.py did it")}, {"test_alpha_edges.py": (130, "import alpha")}
    for extra in (note, more):
        name = next(iter(extra))
        code = {"alpha.py": (240, "# see " + name), "test_alpha.py": (30, "import alpha")}
        assert cut({**code, **extra}) == [({"alpha.py", "test_alpha.py"}, []), ({name}, [1])]
        assert len(cut({**code, **extra}, limit=401)) == 1


def test_code_never_lands_without_its_test():
    assert cut({"alpha.py": (200, ""), "test_alpha.py": (150, "import alpha")}) == [({"alpha.py", "test_alpha.py"}, [])]


def test_a_test_goes_with_the_code_it_uses_not_with_a_name_that_looks_alike():
    files = {**tool("gamma"), "run.py": (150, ""), "test_run_gamma.py": (60, "import gamma")}
    assert {"gamma.py", "test_gamma.py", "test_run_gamma.py"} in [own for own, _ in cut(files)]
    twins = {f"{d}/{n}": v for d in ("one", "two") for n, v in tool("alpha").items()}
    twins = {f.replace("/test_", "/tests/test_"): v for f, v in twins.items()}
    test, code = {f: "tests/" in f for f in twins}, {f: "tests/" not in f for f in twins}
    got = cut_groups.group({f: 150 for f in twins}, {f: t for f, (_, t) in twins.items()}, [], 301, test, code)
    assert {frozenset(own) for own, _ in got} == {frozenset({f"{d}/alpha.py", f"{d}/tests/test_alpha.py"})
                                                  for d in ("one", "two")}


def test_untested_code_waits_also_when_it_uses_tested_code():
    files = {**tool("alpha"), **tool("beta"), "gate.sh": (200, "python3 beta.py")}
    assert cut(files)[2] == ({"gate.sh"}, [1, 2])


def test_the_two_ends_of_a_rename_stay_together():
    files = {**tool("alpha"), "old.sh": (0, ""), "new.sh": (160, ""), "test_new.sh": (40, "bash new.sh")}
    assert {"old.sh", "new.sh", "test_new.sh"} in [own for own, _ in cut(files, [("old.sh", "new.sh")])]


def test_every_file_is_in_exactly_one_part():
    files = {**tool("alpha", text="import zeta"), **tool("zeta"), "notes.md": (4, "see zeta.py"), "x.sh": (400, "")}
    assert sorted(f for own, _ in cut(files) for f in own) == sorted(files)


def test_the_room_for_a_text_is_counted_after_code_that_lands_as_one():
    files = {**tool("alpha", 100, "import beta"), **tool("beta", 100, "import alpha"), "why.md": (60, "alpha.py")}
    assert cut(files) == [({"alpha.py", "test_alpha.py", "beta.py", "test_beta.py"}, []), ({"why.md"}, [1])]


def test_untested_code_lands_after_every_tested_part():
    files = {**tool("alpha"), "gate.sh": (200, "python3 alpha.py"), **tool("zeta")}
    assert cut(files)[2] == ({"gate.sh"}, [1, 2])


def test_a_deleted_test_does_not_take_the_place_of_the_new_one():
    files = {"alpha.py": (200, ""), "test_alpha_old.py": (0, ""), "test_alpha_new.py": (150, "import alpha"),
             **tool("beta")}
    assert {"alpha.py", "test_alpha_new.py"} <= cut(files)[0][0]
    del files["test_alpha_new.py"]
    assert "alpha.py" in cut(files)[-1][0]   # untested, so it lands last


def test_of_two_tests_the_one_that_fits_goes_with_the_code():
    files = {"alpha.py": (200, ""), "test_alpha_a.py": (250, "import alpha"), "test_alpha_b.py": (50, "import alpha")}
    assert cut(files) == [({"alpha.py", "test_alpha_b.py"}, []), ({"test_alpha_a.py"}, [1])]
