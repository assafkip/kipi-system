from __future__ import annotations

import pytest

from kipi_mcp.draft_scanner import DraftScanner


@pytest.fixture
def scanner():
    return DraftScanner()


def _wrap(text, field="text"):
    return {field: text}


class TestCleanText:
    def test_clean_text_passes(self, scanner):
        data = _wrap("This is a normal sentence about work.")
        result = scanner.scan(data)
        assert result["pass"] is True
        assert result["violation_count"] == 0
        assert result["fields_scanned"] == 1

    def test_empty_data_passes(self, scanner):
        result = scanner.scan({})
        assert result["pass"] is True
        assert result["fields_scanned"] == 0
        assert result["words_scanned"] == 0


class TestHisPhrasesOnly:
    def test_his_phrase_is_detected(self, scanner):
        result = scanner.scan(_wrap("Just checking in on the build."))
        assert result["pass"] is False
        assert [v["type"] for v in result["violations"]] == ["banned_phrase"]

    def test_the_made_up_lists_are_gone(self, scanner):
        """Founder ruling 2026-12-24 (ASK-6173): deleted, not a note."""
        result = scanner.scan(_wrap("We leverage the queue. Furthermore, it might perhaps be a game-changer. i did not utilize it. " * 10))
        assert result["violations"] == []


class TestEmdash:
    def test_emdash_detected(self, scanner):
        data = _wrap("This is important \u2014 very important.")
        result = scanner.scan(data)
        assert result["pass"] is False
        emdash_violations = [v for v in result["violations"] if v["type"] == "emdash"]
        assert len(emdash_violations) == 1


class TestNestedStructure:
    def test_nested_json_fields_scanned(self, scanner):
        data = {
            "items": [
                {"copy": "Circling back on this.", "title": "ignored title"},
                {"body": "This is clean."},
                {"nested": {"text": "Also clean content."}},
            ]
        }
        result = scanner.scan(data)
        assert result["fields_scanned"] == 3
        assert result["violation_count"] >= 1

    def test_non_copy_fields_ignored(self, scanner):
        data = {"title": "Circling back", "name": "just checking in"}
        result = scanner.scan(data)
        assert result["pass"] is True
        assert result["fields_scanned"] == 0


class TestResultShape:
    def test_result_has_expected_keys(self, scanner):
        result = scanner.scan(_wrap("clean text"))
        expected_keys = {"pass", "file", "fields_scanned", "words_scanned", "violation_count", "violations"}
        assert set(result.keys()) == expected_keys

    def test_violation_has_expected_keys(self, scanner):
        result = scanner.scan(_wrap("circling back to this"))
        assert len(result["violations"]) > 0
        v = result["violations"][0]
        assert set(v.keys()) == {"type", "word", "field", "context"}
