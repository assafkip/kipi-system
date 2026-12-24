"""_store_checks.load hands over a stored check's tests, and says so when there is none.

Every store here is made up in tmp_path: the real one is never read.
"""
import pytest

import _store_checks

CHECK = '''
def test_paths():
    assert (KIPI / "q-system").is_dir()
    assert ENFORCER_FILE.name == "test_sample.py"
    assert "RULE-SAMPLE" in ENFORCER_FILE.read_text()
'''


def _load(tmp_path, monkeypatch, check, text="RULE-SAMPLE"):
    monkeypatch.setenv("KIPI_PRIVATE_STORE", str(tmp_path / "store"))
    caller = tmp_path / "test_sample.py"
    caller.write_text(text)
    if check is not None:
        (tmp_path / "store" / "checks").mkdir(parents=True)
        (tmp_path / "store" / "checks" / "check_sample.py").write_text(check)
    into = {}
    _store_checks.load(str(caller), into)
    return into


def test_a_stored_check_runs_with_both_paths(tmp_path, monkeypatch):
    into = _load(tmp_path, monkeypatch, CHECK)
    assert list(into) == ["test_paths"]
    into["test_paths"]()


def test_a_stored_check_goes_red_when_the_caller_lost_its_rule(tmp_path, monkeypatch):
    into = _load(tmp_path, monkeypatch, CHECK, text="RULE-OTHER")
    with pytest.raises(AssertionError):
        into["test_paths"]()


def test_no_store_is_one_skip_that_says_nothing_was_checked(tmp_path, monkeypatch):
    into = _load(tmp_path, monkeypatch, None)
    assert list(into) == ["test_store_check"]
    with pytest.raises(pytest.skip.Exception, match="nothing was checked"):
        into["test_store_check"]()


def test_a_check_without_tests_is_refused(tmp_path, monkeypatch):
    with pytest.raises(AssertionError, match="holds no test"):
        _load(tmp_path, monkeypatch, "x = 1\n")
